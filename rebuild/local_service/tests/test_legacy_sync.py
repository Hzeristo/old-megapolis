from __future__ import annotations

from contextlib import contextmanager
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import struct
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.request import urlopen
from xml.etree import ElementTree as ET

from megapolis_local_service import LocalAuthority
from megapolis_local_service.catalog import CatalogRegistry
from megapolis_local_service.gateway import GatewayHandler, decode_request_path, parse_cached_commands
from megapolis_local_service.legacy_xml import city_to_xml, command_ack_to_xml


DEFAULT_CITY_XML = (
    Path(__file__).resolve().parents[3]
    / "analysis"
    / "decompiled"
    / "4.07b"
    / "resources"
    / "assets"
    / "default_city.xml"
)

FALLBACK_CITY_XML = (
    b'<country owner_id="" level="1" exp="6" current_level_exp="0" next_level_exp="50" '
    b'gold="3" coins="41300" spent_coins="" auto="" quest_flag="0" version="" adv_counter="0" '
    b'population="1115" max_population="2125" tax="0" request_reward_count="0" next_limited_request="0" '
    b'wish_list="" shed="" staff="{}" staff_all="{}" respect="0" respect_level="1" '
    b'visitors="" new_visitors="0" accelerated_items="" advance_items="{}" new_bonus="" bonus="">'
    b'<field zero_x="45" zero_y="45" size_x="54" size_y="54" '
    b'bounds=\x27{"size_x":{"x":45,"y":45,"width":9,"height":9}}\x27>'
    b'<log_hut id="8645139" x="46" y="50" output_fill="10" state="2"/>'
    b'<log_hut id="8645140" x="48" y="50" output_fill="10" state="2"/>'
    b'<bungalow_new id="8645141" x="47" y="50" output_fill="15" state="2"/>'
    b'<wind_power id="8645152" x="49" y="52" state="2"/>'
    b'<wind_power id="8645153" x="48" y="52" state="2"/>'
    b'<wind_power id="8645160" x="47" y="52" state="2"/>'
    b'<burger_joint id="8645154" x="45" y="48" output_fill="250" state="5" rotation="true"/>'
    b'<tree_poplar id="8645155" x="50" y="52" output_fill="100" state="2"/>'
    b'<tree_oak id="8645156" x="45" y="50" output_fill="125" state="2"/>'
    b'<machine_shop_new id="8645157" x="52" y="50" state="2"/>'
    b'<blamco_inc_new id="8645158" x="50" y="50" state="2"/>'
    b'<water_tower_was id="8645159" x="48" y="51" output_fill="550" state="2"/>'
    b'</field><barn/><quests/><gifts><received/><available/></gifts><friends/>'
    b'<neighbors max_neighbors="9" last_suggest_neighbors_date="0"><new_neighbors/></neighbors>'
    b'<messages/></country>'
)


class LegacySyncAndTimerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.db_path = self.root / "megapolis.db"
        service_root = Path(__file__).resolve().parents[1]
        self.catalog = service_root / "content" / "catalog.json"
        self.expected_npc_count = len(json.loads((service_root / "content" / "npc_roster.json").read_text(encoding="utf-8")))
        self.template = DEFAULT_CITY_XML.read_bytes() if DEFAULT_CITY_XML.is_file() else FALLBACK_CITY_XML
        self.seed_count = len(ET.fromstring(self.template).findall("./field/*"))
        self.clock = [1_700_000_000]
        self.authority = self._open_authority()

    def _open_authority(self) -> LocalAuthority:
        return LocalAuthority(
            self.db_path,
            self.root / "profiles",
            self.catalog,
            clock_source=lambda: self.clock[0],
            default_city_template=self.template,
        )

    def tearDown(self) -> None:
        self.authority.close()
        self.temp_dir.cleanup()

    def _ensure_apk_profile(self, profile_id: str = "apk_test_player") -> None:
        self.authority.handle_command({
            "command_id": f"load-{profile_id}",
            "profile_id": profile_id,
            "command": "profile_load",
            "params": {"display_name": profile_id},
        })

    def _batch(self, profile_id: str, *cmds: dict) -> dict:
        return self.authority.apply_legacy_batch(profile_id, list(cmds))

    def _cmd(self, profile_id: str, cmd_id: int | str, command: str, **params) -> dict:
        payload = {"cmd_id": cmd_id, "command": command, **params}
        if "uxtime" not in payload:
            payload["uxtime"] = self.clock[0]
        return self.authority.apply_legacy_batch(profile_id, [payload])

    @contextmanager
    def _gateway_server(self, static_root: Path | None, cdn_cache_dir: Path | None = None):
        handler_cls = type("TestGatewayHandler", (GatewayHandler,), {
            "authority": self.authority,
            "request_log_path": self.root / "gateway-test.jsonl",
            "static_root": static_root,
            "revision_payload": None,
            "server_config_payload": None,
            "default_city_template": self.template,
            "cdn_upstream": None,
            "cdn_cache_dir": cdn_cache_dir,
            "cdn_negative_cache": set(),
            "static_audit_path": None,
            "static_dump_dir": None,
        })
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_address[1]}"
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_gateway_static_routing_407_overrides_sqa1_404_and_cyrillic_paths(self) -> None:
        static_root = self.root / "static"
        cache_dir = self.root / "cdn_cache"
        (static_root / "iCity").mkdir(parents=True)
        (cache_dir / "iCity").mkdir(parents=True)
        (static_root / "city_earth_407.dat").write_text('{"earth":407}', encoding="utf-8")
        (static_root / "city_options_407.yml").write_text("quest_goals_hints_templates: true\n", encoding="utf-8")
        (static_root / "city_quests_407.yml").write_text("quests_407: true\n", encoding="utf-8")
        (static_root / "iCity" / "textures_2.plist").write_bytes(b"RAW_SQI")
        (static_root / "iCity" / "textures_2_png.plist").write_bytes(b"PNG_407")
        (cache_dir / "iCity" / "cached_anim.plist").write_bytes(b"<plist><dict><key>ok</key></dict></plist>")

        cyrillic_name = "\u0441ommercial_buy_quest_icon@2x.png"
        (cache_dir / "iCity" / cyrillic_name).write_bytes(b"\x89PNG\r\n\x1a\nCYRILLIC")
        latin1_mojibake = f"/city_server_local/iCity/{cyrillic_name}".encode("utf-8").decode("latin-1")
        self.assertEqual(decode_request_path(latin1_mojibake), f"/city_server_local/iCity/{cyrillic_name}")
        self.assertEqual(decode_request_path("/city_server_local/iCity/%D1%81ommercial_buy_quest_icon@2x.png"), f"/city_server_local/iCity/{cyrillic_name}")

        with self._gateway_server(static_root, cache_dir) as base_url:
            self.assertEqual(urlopen(f"{base_url}/city_earth.dat").read(), b'{"earth":407}')
            self.assertEqual(urlopen(f"{base_url}/iCity/textures_2.plist").read(), b"PNG_407")
            self.assertIn(b"quest_goals_hints_templates:", urlopen(f"{base_url}/city_options.yml").read())
            self.assertIn(b"quests_407:", urlopen(f"{base_url}/city_quests.yml").read())
            self.assertIn(b"<key>ok</key>", urlopen(f"{base_url}/iCity/cached_anim.plist").read())
            self.assertEqual(urlopen(f"{base_url}/iCity/%D1%81ommercial_buy_quest_icon@2x.png").read(), b"\x89PNG\r\n\x1a\nCYRILLIC")

        class DummyHandler(GatewayHandler):
            def __init__(self) -> None:
                pass

        DummyHandler.static_root = static_root
        DummyHandler.cdn_cache_dir = cache_dir
        DummyHandler.cdn_upstream = "https://cdn.example.invalid"
        DummyHandler.cdn_negative_cache = set()
        DummyHandler.static_audit_path = None
        DummyHandler.static_dump_dir = None
        h = DummyHandler()
        self.assertFalse(h._serve_static("/iCity/missing_anim.plist"))

        payload, name_b = b"<model/>", b"info.xml\x00"
        rec_sz = 16 + len(name_b)
        data_off = 16 + rec_sz
        sqa1 = struct.pack("<4sIII", b"SQA\x01", data_off + len(payload), rec_sz, 0) + struct.pack("<HHIII", rec_sz, 0, data_off, len(payload), len(payload)) + name_b + payload

        class FakeResp:
            headers = {}
            def read(self) -> bytes: return sqa1
            def __enter__(self): return self
            def __exit__(self, *_a) -> bool: return False

        with patch("urllib.request.urlopen", return_value=FakeResp()):
            nqm_res = h._serve_cdn_cached("iCity/etc/test_plane.nqm")
            zip_res = h._serve_cdn_cached("iCity/ui/test_bundle.zip")
        assert nqm_res is not None and zip_res is not None
        self.assertEqual(nqm_res[0][:4], b"SQA\x01")
        self.assertEqual(zip_res[0][:4], b"PK\x03\x04")

    def test_landmark_coordinate_save_migrations_are_idempotent(self) -> None:
        pid = "apk_coord_migrations"
        self._ensure_apk_profile(pid)
        repo = self.authority.repo
        with repo.transaction():
            repo.upsert_object(pid, "8645701", type_name="bus_station_new_buildsite_real", x=-28, y=73, room_id=0, object_state="2", extra_attrs={"progress": "3"})
            repo.upsert_object(pid, "8645702", type_name="bus_station_road", x=-26, y=70, room_id=0)
            repo.upsert_object(pid, "9999001", type_name="airport_new_buildsite", x=45, y=74, room_id=0)
            repo.upsert_object(pid, "9999002", type_name="airport_terminal_stage1", x=37, y=78, room_id=0)
            repo.upsert_object(pid, "9999003", type_name="airport_terminal_buildsite", x=37, y=72, room_id=0)
            repo.upsert_object(pid, "9999004", type_name="airport_terminal_stage1", x=41, y=72, room_id=0)
            repo.upsert_object(pid, "770001", type_name="wwtp_stage2", x=32, y=49, room_id=0)
            orig_bus = dict(repo.get_object(pid, "8645701"))
            mig1 = repo.migrate_legacy_unsupported_objects(pid)
            mig2 = repo.migrate_legacy_unsupported_objects(pid)

        self.assertGreaterEqual(mig1["removed"], 1)
        self.assertGreaterEqual(mig1["migrated"], 6)
        self.assertEqual(mig2["migrated"], 0)
        self.assertIsNone(repo.get_object(pid, "9999001"))
        self.assertEqual(dict(repo.get_object(pid, "8645701")), {**orig_bus, "x": 30, "y": 73})
        self.assertEqual((repo.get_object(pid, "8645702")["x"], repo.get_object(pid, "8645702")["y"]), (32, 70))
        for oid in ("9999002", "9999003", "9999004"):
            self.assertEqual((repo.get_object(pid, oid)["x"], repo.get_object(pid, oid)["y"]), (41, 74))
        self.assertEqual((repo.get_object(pid, "770001")["x"], repo.get_object(pid, "770001")["y"]), (30, 50))

        # Room-1 pre-built railroad one-shot migration removes superseded Room-1 rail
        # tiles/turns/crossings while preserving Room-1 stations and Room-0 objects.
        r1_pid = "apk_r1_rail_migration"
        with repo.transaction():
            repo.create_profile(r1_pid, r1_pid, self.clock[0])
            repo.upsert_object(r1_pid, "91001", type_name="mining_railroad_buildsite16", x=128, y=31, room_id=1)
            repo.upsert_object(r1_pid, "91002", type_name="mining_railroad21", x=124, y=39, room_id=1)
            repo.upsert_object(r1_pid, "91003", type_name="railroad_turn20", x=124, y=42, room_id=1)
            repo.upsert_object(r1_pid, "91004", type_name="railway_crossing1", x=124, y=26, room_id=1)
            repo.upsert_object(r1_pid, "91005", type_name="mining_wood_station_stage2", x=124, y=46, room_id=1)
            repo.upsert_object(r1_pid, "91006", type_name="mining_railroad_buildsite16", x=10, y=10, room_id=0)
            r1_m1 = repo.migrate_legacy_unsupported_objects(r1_pid)
            r1_m2 = repo.migrate_legacy_unsupported_objects(r1_pid)
        self.assertEqual(r1_m1["removed"], 4)
        self.assertEqual(r1_m2["removed"], 0)
        for dead_oid in ("91001", "91002", "91003", "91004"):
            self.assertIsNone(repo.get_object(r1_pid, dead_oid))
        self.assertIsNotNone(repo.get_object(r1_pid, "91005"))
        self.assertIsNotNone(repo.get_object(r1_pid, "91006"))

    def test_barn_gift_and_all_gifts_to_barn_handlers(self) -> None:
        pid = "apk_gift_barn_test"
        self.authority.open_legacy_session(pid)
        with self.authority.repo.transaction():
            for existing in self.authority.repo.list_gifts(pid):
                self.authority.repo.consume_gift(pid, existing["gift_id"], existing["quantity"])
            g1 = self.authority.repo.add_gift(pid, "900001", "aviation_aluminum", 1, created_at=self.clock[0])
            self.authority.repo.add_gift(pid, "900002", "fuselage_panel", 2, created_at=self.clock[0])
            self.authority.repo.add_gift(pid, "900003", "wired_glass", 1, created_at=self.clock[0])

        res_single = self._cmd(pid, 1, 'barn_gift', item_id=str(g1), sender_user_id='900001', klass='aviation_aluminum')
        self.assertEqual(res_single["applied"][0]["status"], "gift_moved_to_barn")
        self.assertEqual(res_single["city"]["inventory"].get("aviation_aluminum"), 1)
        self.assertEqual(len(res_single["city"]["gifts"]), 2)

        res_all = self._cmd(pid, 2, 'all_gifts_to_barn')
        self.assertEqual(res_all["applied"][0]["status"], "all_gifts_claimed")
        self.assertEqual((res_all["city"]["inventory"].get("fuselage_panel"), res_all["city"]["inventory"].get("wired_glass")), (2, 1))
        self.assertEqual(res_all["city"]["gifts"], [])

        res_send = self._cmd(pid, 3, 'gift_from_barn', second_user_id='900001', klass='fuselage_panel')
        self.assertEqual(res_send["applied"][0]["status"], "gift_sent_to_npc")
        self.assertEqual(res_send["city"]["inventory"].get("fuselage_panel"), 1)

    def test_quest_reward_buildings_barn_sync_and_backfill(self) -> None:
        quests_yml = self.root / "adapted_quests.yml"
        quests_yml.write_text(
            "quest10076562:\n  id: 10076562\n  reward:\n    complete:\n    - roll: 0\n      items:\n      - coins: {min_quantity: 10000}\n      - exp: {min_quantity: 250}\n      - menara_tower: {min_quantity: 1}\n"
            "quest10076470:\n  id: 10076470\n  reward:\n    complete:\n    - roll: 0\n      items: []\n    complete_on_time:\n    - roll: 0\n      items:\n      - menara_tower: {min_quantity: 1}\n    complete_with_expired:\n    - roll: 0\n      items:\n      - don_mariano_house: {min_quantity: 1}\n"
            "badge_abandoned_castles_set:\n  id: 20729\n  reward:\n    complete:\n    - roll: 0\n      items:\n      - menara_tower: {min_quantity: 1}\n      - menara_tower_unlock: {min_quantity: 1}\n    complete_goal_1:\n    - roll: 0\n      items:\n      - don_mariano_house_pseudo: {min_quantity: -1}\n",
            encoding="utf-8",
        )
        with LocalAuthority(self.root / "quest_rewards.db", city_quests_path=quests_yml) as auth:
            pid = "apk_quest_bldg"
            auth.ensure_profile(pid)
            res = auth.apply_legacy_batch(pid, [{"cmd_id": "1", "command": "quest_complete", "quest_id": "10076562"}])
            self.assertTrue(res["barn_sync_required"])
            self.assertEqual(res["city"]["inventory"].get("menara_tower"), 1)

            mt_tid = str(auth.type_id_for("menara_tower") or "100111625")
            barn_xml = ET.fromstring(command_ack_to_xml(pid, res["server_time"], city=res["city"], include_barn=True, type_id_resolver=auth.type_id_for))
            mt_elem = barn_xml.find("barn/menara_tower")
            self.assertIsNotNone(mt_elem)
            self.assertEqual(mt_elem.attrib.get("id"), mt_tid)

            place_res = auth.apply_legacy_batch(pid, [
                {"cmd_id": "2", "command": "receive_item_from_barn", "item_id": mt_tid, "x": "48", "y": "48", "rotation": "0"},
            ])
            self.assertEqual(place_res["applied"][0]["status"], "placed_from_barn")
            self.assertNotIn("menara_tower", place_res["city"]["inventory"])

            res_exp = auth.apply_legacy_batch(pid, [{"cmd_id": "3", "command": "quest_complete", "quest_id": "10076470", "expired": "1"}])
            self.assertTrue(res_exp["barn_sync_required"])
            self.assertEqual(res_exp["city"]["inventory"].get("don_mariano_house"), 1)

            with auth.repo.transaction():
                auth.repo.add_barn_item(pid, "don_mariano_house_pseudo", 1)
            res_set = auth.apply_legacy_batch(pid, [{"cmd_id": "4", "command": "quest_complete", "quest_id": "20729"}])
            self.assertNotIn("don_mariano_house_pseudo", res_set["city"]["inventory"])
            self.assertEqual(res_set["city"]["inventory"].get("menara_tower"), 1)
            self.assertIn("menara_tower_unlock", res_set["city"]["profile"]["unlocked_items"])

            pid_old = "apk_old_save_backfill"
            auth.ensure_profile(pid_old)
            with auth.repo.transaction():
                auth.repo.complete_quest(pid_old, "10076562", 1000)
                auth.repo.record_legacy_cmd(pid_old, 1, 102, "quest_complete", 1000, 1000, {"quest_id": "10076562", "rewards": {"coins": 10000, "exp": 250}, "status": "quest_completed"})
            self.assertEqual(auth.ensure_profile(pid_old)["inventory"].get("menara_tower"), 1)
            with auth.repo.transaction():
                self.assertTrue(auth.repo.consume_barn_item(pid_old, "menara_tower", 1))
            self.assertNotIn("menara_tower", auth.ensure_profile(pid_old)["inventory"])

    def test_contract_assistance_survives_reload_and_pays_once(self) -> None:
        from megapolis_local_service.models import SOLO_NPC_ROSTER

        profile = "apk_test_player"
        factory = "8645157"
        contract = "dev_without_screen_displays"
        request = f"visit_{contract}"
        expand_contract = "dev_mid_expand"
        expand_request = f"visit_{expand_contract}"
        friends = [npc["user_id"] for npc in SOLO_NPC_ROSTER[:4]]
        catalog = self.root / "legacy.json"
        catalog.write_text(json.dumps({
            "objects": {
                contract: {"superclass": "slot_contract_base", "type_id": 10015124,
                           "cost_buy_game": 47000, "cost_sell_game": 203000,
                           "stage_length": 32400000},
                expand_contract: {"superclass": "slot_contract_base", "type_id": 10015125,
                                  "cost_buy_game": 1000, "cost_sell_game": 10000,
                                  "stage_length": 3600000},
                "machine_shop_new": {"contracts": [contract, expand_contract]},
                "companion_tower": {"superclass": "city_object_base", "type_id": 10015126},
            },
            "configs": {"contract_assistance": {
                contract: {"request": request, "variants": {"machine_shop_new": ["machine_shop", 2]},
                           "bonus_coins": 30450},
                expand_contract: {"request": expand_request, "variants": {"companion_tower": ["tower", 2]},
                                  "bonus_coins": 1500},
            }},
        }), encoding="utf-8")

        def reload_authority() -> None:
            self.authority.close()
            self.authority = LocalAuthority(
                self.db_path, self.root / "profiles", self.catalog,
                clock_source=lambda: self.clock[0], default_city_template=self.template,
                legacy_catalog_path=catalog,
            )

        def cmd(command: str, cmd_id: int, **fields: object) -> dict:
            return {'command': command, 'cmd_id': cmd_id, 'item_id': factory, 'uxtime': self.clock[0], **fields}

        reload_authority()
        self._ensure_apk_profile(profile)
        # Starting a friend-assisted contract auto-fills open NPC seats without needing send_request.
        result = self._batch(profile, cmd('put', 1, klass=contract))
        visitors = {factory: friends[:2]}
        self.assertEqual(result["applied"][0]["auto_assisted"], friends[:2])
        self.assertEqual(result["applied"][0]["assistance_slots"], 2)
        ack = ET.fromstring(command_ack_to_xml(profile, self.clock[0], city=result["city"]))
        self.assertIsNone(ack.find("field"))
        self.assertEqual(json.loads(ack.get("visitors")), visitors)

        # Redundant manual invite when already full is a safe no-op; replay skips duplicate cmd_id.
        invite = cmd("send_request", 2, name=request, friend_ids=",".join([friends[0], friends[0], "bad", *friends[1:]]))
        result = self._batch(profile, invite)
        self.assertEqual(result["applied"][0]["accepted"], [])
        self.assertEqual(result["city"]["visitors"], visitors)
        self.assertEqual(self.authority.apply_legacy_batch(profile, [invite])["skipped"], [2])

        reload_authority()
        city = self.authority.ensure_profile(profile)
        self.assertEqual(json.loads(ET.fromstring(city_to_xml(city)).get("visitors")), visitors)
        result = self._batch(profile, cmd('send_request', 3, name=request, friend_ids=friends[2], room_id=1))
        self.assertEqual(result["applied"][0]["status"], "object_not_found")
        self.assertEqual(result["city"]["visitors"], visitors)
        self.clock[0] += 32400
        before = self.authority.ensure_profile(profile)["profile"]["coins"]
        result = self._batch(profile, cmd('pick', 4), cmd('pick', 5))
        self.assertEqual(result["applied"][0]["coins_gain"], 263900)
        self.assertEqual(result["city"]["profile"]["coins"] - before, 263900)
        self.assertEqual(result["city"]["visitors"], {})

        # Starting then canceling auto-fills on put and clears visitors on cancel.
        result = self._batch(profile, cmd('put', 6, klass=contract), cmd('cancel', 7))
        self.assertEqual(result["applied"][0]["auto_assisted"], friends[:2])
        self.assertEqual(result["applied"][1]["refund_coins"], 23500)
        self.assertEqual(result["city"]["visitors"], {})

        # When companion building is absent at put time (0 open seats), no visitors are added,
        # and a later send_request after building it fills the newly unlocked seats.
        result = self._batch(profile, cmd('put', 8, klass=expand_contract))
        self.assertNotIn("auto_assisted", result["applied"][0])
        self.assertEqual(result["city"]["visitors"], {})
        with self.authority.repo.transaction():
            self.authority.repo.upsert_object(profile, "9900001", type_name="companion_tower", x=10, y=10, room_id=0)
        result = self._batch(
            profile,
            cmd("send_request", 9, name=expand_request, friend_ids=",".join([friends[2], friends[2], "bad", friends[3]])),
        )
        self.assertEqual(result["applied"][0]["accepted"], friends[2:4])
        self.assertEqual(result["city"]["visitors"], {factory: friends[2:4]})
        self.clock[0] += 3600
        result = self._batch(profile, cmd('pick', 10))
        self.assertEqual(result["applied"][0]["coins_gain"], 13000)
        self.assertEqual(result["city"]["visitors"], {})

    def test_apk_seed_and_log_hut_pick_cooldown_prevents_infinite_farming(self) -> None:
        self._ensure_apk_profile()
        city = self.authority.get_city("apk_test_player")
        self.assertGreater(self.seed_count, 0)
        self.assertEqual(len(city["objects"]), self.seed_count)
        self.assertEqual(city["profile"]["population"], 1115)
        self.assertEqual(city["profile"]["exp"], 6)

        # 1st pick succeeds -> +10 pop, +1 exp, state=3, 300s cooldown
        res1 = self._cmd('apk_test_player', '1', 'pick', item_id='8645139', uxtime=str(self.clock[0]))
        self.assertFalse(res1["needs_resync"])
        self.assertEqual(res1["applied"][0]["status"], "picked")
        self.assertEqual(res1["city"]["profile"]["population"], 1125)
        self.assertEqual(res1["city"]["profile"]["exp"], 7)

        hut = next(o for o in res1["city"]["objects"] if o["object_id"] == "8645139")
        self.assertEqual(hut["state"], "3")
        self.assertEqual(hut["output_fill"], 0)
        self.assertEqual(hut["remaining_ms"], 300_000)

        # Premature mass_tick + second pick 1 second later MUST NOT reset or add population!
        self.clock[0] += 1
        res2 = self._batch('apk_test_player',
            {'command': 'mass_tick', 'cmd_id': '2', 'item_ids': '8645139', 'uxtime': str(self.clock[0])},
            {'command': 'pick', 'cmd_id': '3', 'item_id': '8645139', 'uxtime': str(self.clock[0])},
        )
        self.assertTrue(res2["needs_resync"])
        self.assertEqual(res2["applied"][0]["not_ready"], ["8645139"])
        self.assertEqual(res2["applied"][1]["status"], "rejected_cooldown")
        self.assertEqual(res2["city"]["profile"]["population"], 1125)
        self.assertEqual(res2["city"]["profile"]["exp"], 7)

        # Mid-cooldown XML serialization emits exact remaining process_end in ms!
        self.clock[0] += 119  # total +120s elapsed -> 180s = 180000ms left
        xml_mid = city_to_xml(self.authority.get_city("apk_test_player"), self.template)
        root_mid = ET.fromstring(xml_mid)
        self.assertEqual(root_mid.attrib["population"], "1125")
        self.assertEqual(root_mid.attrib["exp"], "7")
        hut_elem = root_mid.find("./field/log_hut[@id='8645139']")
        self.assertIsNotNone(hut_elem)
        self.assertEqual(hut_elem.attrib["state"], "3")
        self.assertEqual(hut_elem.attrib["process_end"], "180000")

        # After full 300s elapse, lazy settlement restores state=2 and output_fill=10!
        self.clock[0] += 180  # total +300s
        settled_city = self.authority.get_city("apk_test_player")
        hut_ready = next(o for o in settled_city["objects"] if o["object_id"] == "8645139")
        self.assertEqual(hut_ready["state"], "2")
        self.assertEqual(hut_ready["output_fill"], 10)
        self.assertEqual(hut_ready["remaining_ms"], 0)

        # Second genuine pick now succeeds (+10 pop -> 1135)
        res3 = self._cmd('apk_test_player', '4', 'pick', item_id='8645139', uxtime=str(self.clock[0]))
        self.assertFalse(res3["needs_resync"])
        self.assertEqual(res3["city"]["profile"]["population"], 1135)

    def test_legacy_collection_house_restores_output_and_persists_harvest(self) -> None:
        profile_id = "apk_test_player"
        villa_id = "8645456"
        self.authority.catalog_registry.legacy_objects["villa_be"] = {
            "superclass": "house_set_item_base",
            "population_increase": 1800,
            "stage_length": 72_000_000,
            "exp": 100,
        }
        self._ensure_apk_profile(profile_id)
        with self.authority.repo.transaction():
            self.authority.repo.add_profile_rewards(profile_id, max_population_delta=2000)
            self.authority.repo.upsert_object(profile_id, villa_id, type_name='villa_be', x=46, y=51, object_state='2')

        loaded = self.authority.open_legacy_session(profile_id)
        villa = ET.fromstring(city_to_xml(loaded, self.template)).find(f"./field/villa_be[@id='{villa_id}']")
        self.assertEqual(villa.get("output_fill"), "1800")
        self.assertEqual(loaded["profile"]["population"], 1115)

        pick = {"command": "pick", "cmd_id": 1, "item_id": villa_id}
        harvested = self._batch(profile_id, pick)
        self.assertEqual(harvested["applied"][0]["status"], "picked")
        self.assertEqual(harvested["applied"][0]["population_gain"], 1800)
        self.assertEqual(harvested["applied"][0]["exp_gain"], 100)
        replay = self._batch(profile_id, pick)
        self.assertEqual(replay["skipped"], [1])

        self.clock[0] += 1
        reloaded = self.authority.open_legacy_session(profile_id)
        villa = ET.fromstring(city_to_xml(reloaded, self.template)).find(f"./field/villa_be[@id='{villa_id}']")
        self.assertEqual(villa.get("state"), "3")
        self.assertEqual(villa.get("output_fill"), "0")
        self.assertEqual(villa.get("process_end"), "71999000")
        premature = self._batch(profile_id, pick)
        self.assertEqual(premature["applied"][0]["status"], "rejected_cooldown")
        self.assertEqual(premature["city"]["profile"]["population"], 2915)

        self.clock[0] += 71_999
        ready = self.authority.get_city(profile_id)
        villa = ET.fromstring(city_to_xml(ready, self.template)).find(f"./field/villa_be[@id='{villa_id}']")
        self.assertEqual(villa.get("state"), "2")
        self.assertEqual(villa.get("output_fill"), "1800")
        self.assertIsNone(villa.get("process_end"))

    def test_collection_leisure_placement_and_legacy_income_persist(self) -> None:
        pid = "apk_test_player"
        type_name = "buche_flago_apts"
        item = {
            "superclass": "leisure_set_item_base",
            "time_build_length": 60_000,
            "max_population_increase": 4600,
            "extra_coins": 210,
            "exp": 10,
            "abandoned_length": 18_000_000,
        }
        self.authority.catalog_registry.legacy_objects[type_name] = item
        self._ensure_apk_profile(pid)
        with self.authority.repo.transaction():
            self.authority.repo.set_tax(pid, 5)
            self.authority.repo.add_profile_rewards(pid, max_population_delta=4600)
            old_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, old_id, type_name=type_name, x=43, y=54, object_state='2')
            self.authority.repo.add_barn_item(pid, type_name, 1, now_sec=self.clock[0])

        placed = self._cmd(pid, 1, 'receive_item_from_barn', klass=type_name, x=47, y=52)
        new_id = placed["applied"][0]["object_id"]
        self.assertNotIn(type_name, placed["city"]["inventory"])
        self.assertEqual(self.authority.repo.get_object(pid, old_id)["object_state"], "5")
        self.assertEqual(self.authority.repo.get_object(pid, new_id)["object_state"], "1")
        initial = placed["city"]["profile"]

        self.clock[0] += 60
        batch = [{'cmd_id': 2, 'command': 'clean', 'item_id': old_id}, {'cmd_id': 3, 'command': 'clean', 'item_id': new_id}]
        collected = self.authority.apply_legacy_batch(pid, batch)
        self.assertEqual([a["status"] for a in collected["applied"]], ["cleaned", "cleaned"])
        self.assertEqual([a["coins_gain"] for a in collected["applied"]], [220, 220])
        self.assertEqual(self.authority.apply_legacy_batch(pid, batch)["skipped"], [2, 3])

        self.authority.close()
        self.clock[0] += 1
        self.authority = self._open_authority()
        self.authority.catalog_registry.legacy_objects[type_name] = item
        reloaded = self.authority.open_legacy_session(pid)
        self.assertEqual(reloaded["profile"]["coins"], initial["coins"] + 440)
        self.assertEqual(reloaded["profile"]["exp"], initial["exp"] + 20)
        self.assertEqual(reloaded["profile"]["max_population"], 2125 + 2 * 4600)
        field = ET.fromstring(city_to_xml(reloaded, self.template)).find("field")
        for object_id, x, y in [(old_id, "43", "54"), (new_id, "47", "52")]:
            obj = field.find(f"{type_name}[@id='{object_id}']")
            self.assertEqual((obj.get("x"), obj.get("y")), (x, y))
            self.assertEqual(obj.get("state"), "4")
            self.assertEqual(obj.get("process_end"), "17999000")
        premature = self.authority.apply_legacy_batch(pid, batch)
        self.assertEqual([a['status'] for a in premature['applied']], ['rejected_cooldown', 'rejected_cooldown'])

        self.clock[0] += 17_999
        ready = self.authority.get_city(pid)
        recovered = {o["object_id"]: o for o in ready["objects"] if o["type_name"] == type_name}
        self.assertEqual(set(recovered), {old_id, new_id})
        for obj in recovered.values():
            self.assertEqual(obj["state"], "5")
            self.assertEqual(obj["output_fill"], 4600)

    def test_leisure_buildsite_class_uses_hierarchy_version_and_stage_fields(self) -> None:
        hierarchy = self.root / "city_hierarchy_407.yml"
        hierarchy.write_text(
            "hierarchy:\n"
            "  city_buildsite_base:\n"
            "    - 'buildsite_leisure_base: 2010'\n"
            "    - 'duplicate:5600'\n"
            "    - 'mapped_parent_item'\n"
            "    - 'recent:22481'\n"
            "  leisure_buildsite_base:\n"
            '   - "direct:2010"# tie with its directory parent\n'
            "   - 'shadowed:2009'\n"
            "   - 'duplicate:5600'\n"
            "   - 'mapped_parent:2010'\n"
            "   - recent\n"
            "   - material_stage\n"
            "   - contract_stage\n"
            "   - upgrade_stage\n"
            "   - input_stage\n"
            "   - no_cooldown\n"
            "   - no_income\n"
            "drawing:\n"
            "  leisure_buildsite_base:\n"
            "   - drawing_only\n",
            encoding="utf-8-sig",
        )
        catalog = CatalogRegistry(city_hierarchy_path=hierarchy)
        income = {"superclass": "terrain_base", "extra_coins": 200, "abandoned_length": 300_000}
        cases = {
            "direct": ({"superclass": "buildsite_leisure_base"}, True),
            "shadowed": ({"superclass": "buildsite_leisure_base"}, False),
            "mapped_parent_item": ({"superclass": "mapped_parent"}, True),
            "duplicate": ({}, False),
            "recent": ({}, True),
            "material_stage": ({"materials": {"brick": 1}}, False),
            "contract_stage": ({"contracts": ["contract"]}, False),
            "upgrade_stage": ({"produce": "next_stage"}, False),
            "input_stage": ({"consumes": {"brick": 1}}, False),
            "no_cooldown": ({"abandoned_length": 0}, False),
            "no_income": ({"extra_coins": 0}, False),
            "drawing_only": ({}, False),
        }
        for name, (fields, expected) in cases.items():
            with self.subTest(name=name):
                catalog.legacy_objects[name] = {**income, **fields}
                self.assertEqual(catalog.is_leisure(name), expected)

    def test_commercial_hierarchy_classes_upgrade_tax_cooldown_and_exclusions(self) -> None:
        hierarchy = self.root / "city_hierarchy_407.yml"
        hierarchy.write_text(
            "hierarchy:\n"
            "  city_buildsite_base:\n"
            "    - 'buildsite_leisure_base'\n"
            "  terrain_base:\n"
            "    - 'gambling_phoenix_concert_hall_stage4'\n"
            "    - 'beltway_aquapolis_stage2'\n"
            "  leisure_base:\n"
            "    - 'bank_of_america'\n"
            "    - 'taj_mahal_leisure_base'\n"
            "    - 'ny_tree_leisure_base'\n"
            "    - 'hospital_leisure_base'\n"
            "    - 'boat_station_stage2'\n"
            "    - 'gambling_phoenix_concert_hall_stage4: 5600'\n"
            "    - 'absolute_world_stage14'\n"
            "  leisure_buildsite_base:\n"
            "    - 'house_of_fashion'\n"
            "  competition_leisure:\n"
            "    - 'asian_dragon_leisure_base'\n"
            "  global_room_object_info:\n"
            "    - 'chrismas_liner_base'\n"
            "  house_base:\n"
            "    - 'italian_villa_house_base'\n"
            "    - 'beltway_aquapolis_stage2: 8000'\n",
            encoding="utf-8-sig",
        )
        items = {
            "gambling_phoenix_concert_hall_stage3": {
                "superclass": "buildsite_leisure_base",
                "materials": {"ceramic_tile": 1},
                "produce": "gambling_phoenix_concert_hall_stage4",
            },
            "gambling_phoenix_concert_hall_stage4": {
                "superclass": "buildsite_leisure_base",
                "extra_coins": 11_000,
                "abandoned_length": 72_000_000,
                "max_population_increase": 22_000,
                "exp": 300,
            },
            "boat_station_stage1": {
                "superclass": "buildsite_terrain_base",
                "materials": {"anchor": 1},
                "produce": "boat_station_stage2",
            },
            "boat_station_stage2": {
                "superclass": "buildsite_leisure_base",
                "extra_coins": 3_100,
                "abandoned_length": 36_000_000,
                "max_population_increase": 15_800,
                "exp": 100,
            },
            "bank_of_america": {
                "superclass": "bank_of_america_leisure_base",
                "extra_coins": 800,
                "abandoned_length": 21_600_000,
                "max_population_increase": 17_500,
                "exp": 50,
            },
            "taj_mahal_new_art": {
                "superclass": "taj_mahal_leisure_base",
                "extra_coins": 8_000,
                "abandoned_length": 50_400_000,
                "max_population_increase": 28_000,
                "exp": 150,
            },
            "ny2017_tree1": {
                "superclass": "ny_tree_leisure_base",
                "extra_coins": 130,
                "abandoned_length": 10_800_000,
                "max_population_increase": 4_600,
                "exp": 6,
            },
            "alexander_nevsky_cathedral_real": {
                "superclass": "asian_dragon_leisure_base",
                "extra_coins": 420,
                "abandoned_length": 28_800_000,
                "max_population_increase": 8_000,
                "exp": 20,
            },
            "chrismas_liner_stage2": {
                "superclass": "chrismas_liner_base",
                "extra_coins": 700,
                "abandoned_length": 10_800_000,
                "materials": {"steel": 1},
                "produce": "chrismas_liner_stage3",
            },
            "chrismas_liner_stage3": {
                "superclass": "chrismas_liner_base",
                "extra_coins": 870,
                "abandoned_length": 10_800_000,
                "max_population_increase": 5_000,
                "exp": 25,
            },
            "hospital": {
                "superclass": "hospital_leisure_base",
                "max_population_increase": 12_000,
            },
            "absolute_world_stage14": {
                "superclass": "project_buildsite_base",
                "max_population_increase": 40_000,
            },
            "house_of_fashion": {
                "superclass": "buildsite_leisure_base",
                "extra_coins": 3_000,
                "abandoned_length": 36_000_000,
                "materials": {"glass": 10},
            },
            "italian_villa_new2_real": {
                "superclass": "italian_villa_house_base",
                "population_increase": 550,
                "stage_length": 18_000_000,
                "exp": 28,
            },
            "beltway_aquapolis_stage2": {
                "superclass": "terrain_base",
                "population_increase": 3_900,
                "stage_length": 28_800_000,
                "exp": 170,
            },
        }
        self.authority.close()
        self.authority = LocalAuthority(
            self.db_path,
            self.root / "profiles",
            self.catalog,
            clock_source=lambda: self.clock[0],
            default_city_template=self.template,
            city_hierarchy_path=hierarchy,
        )
        self.authority.catalog_registry.legacy_objects.update(items)
        reg = self.authority.catalog_registry

        for name in (
            "gambling_phoenix_concert_hall_stage4",
            "boat_station_stage2",
            "bank_of_america",
            "taj_mahal_new_art",
            "ny2017_tree1",
            "alexander_nevsky_cathedral_real",
            "chrismas_liner_stage3",
        ):
            self.assertTrue(reg.is_leisure(name), f"Expected collectible commercial: {name}")
        for name in (
            "gambling_phoenix_concert_hall_stage3",
            "boat_station_stage1",
            "chrismas_liner_stage2",
            "hospital",
            "absolute_world_stage14",
            "house_of_fashion",
            "italian_villa_new2_real",
            "beltway_aquapolis_stage2",
        ):
            self.assertFalse(reg.is_leisure(name), f"Expected non-collectible leisure: {name}")
        self.assertTrue(reg.is_house("italian_villa_new2_real"))
        self.assertTrue(reg.is_house("beltway_aquapolis_stage2"))

        pid = "commercial_audit_player"
        self._ensure_apk_profile(pid)
        with self.authority.repo.transaction():
            self.authority.repo.set_tax(pid, 5)
            self.authority.repo.add_profile_rewards(pid, gold_delta=20, max_population_delta=50_000)
            phoenix_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(
                pid, phoenix_id, type_name="gambling_phoenix_concert_hall_stage3", x=40, y=50, object_state="2"
            )
            boat_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(
                pid, boat_id, type_name="boat_station_stage1", x=44, y=50, object_state="2"
            )
            seeded_ids: dict[str, str] = {}
            for idx, tname in enumerate(
                (
                    "bank_of_america",
                    "taj_mahal_new_art",
                    "ny2017_tree1",
                    "alexander_nevsky_cathedral_real",
                    "chrismas_liner_stage3",
                    "hospital",
                    "italian_villa_new2_real",
                    "beltway_aquapolis_stage2",
                )
            ):
                oid = self.authority.repo.allocate_object_id(pid)
                self.authority.repo.upsert_object(
                    pid, oid, type_name=tname, x=50 + idx * 2, y=50, object_state="2"
                )
                seeded_ids[tname] = oid

        # Re-open heals legacy state=2 commercial buildings to state=5 without touching hospital.
        self.authority.open_legacy_session(pid)
        for tname in ("bank_of_america", "taj_mahal_new_art", "ny2017_tree1", "alexander_nevsky_cathedral_real", "chrismas_liner_stage3"):
            self.assertEqual(self.authority.repo.get_object(pid, seeded_ids[tname])["object_state"], "5")
        self.assertEqual(self.authority.repo.get_object(pid, seeded_ids["hospital"])["object_state"], "2")
        self.assertEqual(self.authority.repo.get_object(pid, seeded_ids["italian_villa_new2_real"])["output_fill"], 550)
        self.assertEqual(self.authority.repo.get_object(pid, seeded_ids["beltway_aquapolis_stage2"])["output_fill"], 3900)

        # Finish last material on Phoenix & Boat Station -> immediate state=5 and first taxable clean.
        up_res = self.authority.apply_legacy_batch(
            pid,
            [
                {"cmd_id": 1, "command": "buy_all_materials", "item_id": phoenix_id},
                {"cmd_id": 2, "command": "buy_all_materials", "item_id": boat_id},
            ],
        )
        self.assertEqual([a["status"] for a in up_res["applied"]], ["upgraded", "upgraded"])
        self.assertEqual(self.authority.repo.get_object(pid, phoenix_id)["object_state"], "5")
        self.assertEqual(self.authority.repo.get_object(pid, phoenix_id)["output_fill"], 22_000)
        self.assertEqual(self.authority.repo.get_object(pid, boat_id)["object_state"], "5")

        coins_before = int(self.authority.repo.require_profile(pid)["coins"])
        pop_before = int(self.authority.repo.require_profile(pid)["population"])
        clean_targets = [
            (phoenix_id, 11_550),
            (boat_id, 3_255),
            (seeded_ids["bank_of_america"], 840),
            (seeded_ids["taj_mahal_new_art"], 8_400),
            (seeded_ids["ny2017_tree1"], 136),
            (seeded_ids["alexander_nevsky_cathedral_real"], 441),
            (seeded_ids["chrismas_liner_stage3"], 913),
        ]
        batch = [
            {"cmd_id": 10 + i, "command": "clean", "item_id": oid}
            for i, (oid, _) in enumerate(clean_targets)
        ] + [
            {"cmd_id": 20, "command": "clean", "item_id": seeded_ids["hospital"]},
            {"cmd_id": 21, "command": "pick", "item_id": seeded_ids["italian_villa_new2_real"]},
            {"cmd_id": 22, "command": "pick", "item_id": seeded_ids["beltway_aquapolis_stage2"]},
        ]
        res = self.authority.apply_legacy_batch(pid, batch)
        for i, (_, expected_coins) in enumerate(clean_targets):
            self.assertEqual(res["applied"][i]["status"], "cleaned")
            self.assertEqual(res["applied"][i]["coins_gain"], expected_coins)
        self.assertEqual(res["applied"][len(clean_targets)]["status"], "rejected_cooldown")
        self.assertEqual(res["applied"][len(clean_targets)]["state"], "2")
        self.assertEqual(res["applied"][len(clean_targets) + 1]["population_gain"], 550)
        self.assertEqual(res["applied"][len(clean_targets) + 2]["population_gain"], 3_900)

        # Cold restart preserves taxed coins, population, state=4 commercial cooldowns & state=3 house cooldowns.
        self.authority.close()
        self.clock[0] += 1
        self.authority = LocalAuthority(
            self.db_path,
            self.root / "profiles",
            self.catalog,
            clock_source=lambda: self.clock[0],
            default_city_template=self.template,
            city_hierarchy_path=hierarchy,
        )
        self.authority.catalog_registry.legacy_objects.update(items)
        reloaded = self.authority.open_legacy_session(pid)
        self.assertEqual(reloaded["profile"]["coins"], coins_before + sum(c for _, c in clean_targets))
        self.assertEqual(reloaded["profile"]["population"], pop_before + 550 + 3_900)
        field = ET.fromstring(city_to_xml(reloaded, self.template)).find("field")
        self.assertEqual(field.find(f"bank_of_america[@id='{seeded_ids['bank_of_america']}']").get("state"), "4")
        self.assertEqual(field.find(f"hospital[@id='{seeded_ids['hospital']}']").get("state"), "2")
        self.assertIsNone(field.find(f"hospital[@id='{seeded_ids['hospital']}']").get("process_end"))

        # Advance past longest cooldown (72,000 s) -> all commercial return to state=5 & re-collect with tax; houses return to state=2.
        self.clock[0] += 72_000
        settled = self.authority.get_city(pid)
        by_id = {o["object_id"]: o for o in settled["objects"]}
        for oid, _ in clean_targets:
            self.assertEqual(by_id[oid]["state"], "5")
        self.assertEqual(by_id[seeded_ids["hospital"]]["state"], "2")
        self.assertEqual(by_id[seeded_ids["italian_villa_new2_real"]]["state"], "2")
        self.assertEqual(by_id[seeded_ids["italian_villa_new2_real"]]["output_fill"], 550)

        recollect = self.authority.apply_legacy_batch(
            pid,
            [
                {"cmd_id": 30 + i, "command": "clean", "item_id": oid}
                for i, (oid, _) in enumerate(clean_targets)
            ] + [{"cmd_id": 40, "command": "pick", "item_id": seeded_ids["italian_villa_new2_real"]}],
        )
        for i, (_, expected_coins) in enumerate(clean_targets):
            self.assertEqual(recollect["applied"][i]["status"], "cleaned")
            self.assertEqual(recollect["applied"][i]["coins_gain"], expected_coins)
        self.assertEqual(recollect["applied"][-1]["status"], "picked")
        self.assertEqual(recollect["applied"][-1]["population_gain"], 550)

    def test_burger_joint_clean_idempotent_replay_and_sqlite_restart_persistence(self) -> None:
        self._ensure_apk_profile()
        batch = [
            {"command": "clean", "cmd_id": "10", "item_id": "8645154", "uxtime": str(self.clock[0])},
            {"command": "create", "cmd_id": "11", "klass": "road", "x": "46", "y": "48", "rotation": "0", "uxtime": str(self.clock[0])},
            {"command": "quest_list_accept", "cmd_id": "12", "ids": "10020,10021", "uxtime": str(self.clock[0])},
            {"command": "save_settings", "cmd_id": "13", "settings": '{"sound":1}', "uxtime": str(self.clock[0])},
        ]
        res1 = self.authority.apply_legacy_batch("apk_test_player", batch)
        self.assertEqual(res1["city"]["profile"]["coins"], 41305)
        self.assertEqual(res1["city"]["profile"]["exp"], 7)

        # Replay identical batch -> all cmd_ids skipped, zero duplicate rewards!
        res_dup = self.authority.apply_legacy_batch("apk_test_player", batch)
        self.assertEqual(res_dup["applied"], [])
        self.assertEqual(res_dup["skipped"], [10, 11, 12, 13])
        self.assertEqual(res_dup["city"]["profile"]["coins"], 41305)

        # Close SQLite and reopen -> everything persists + timer advances by 60s!
        self.authority.close()
        self.clock[0] += 60
        self.authority = self._open_authority()
        reloaded = self.authority.get_city("apk_test_player")
        self.assertEqual(reloaded["profile"]["coins"], 41305)
        self.assertEqual(reloaded["profile"]["exp"], 7)
        self.assertEqual(reloaded["profile"]["settings"], {"sound": 1})
        self.assertEqual(len(reloaded["objects"]), self.seed_count + 1)
        burger = next(o for o in reloaded["objects"] if o["object_id"] == "8645154")
        self.assertEqual(burger["state"], "4")
        self.assertEqual(burger["remaining_ms"], 240_000)

        # Verify XML ack format matches 4.07 parser expectations
        ack = ET.fromstring(command_ack_to_xml("apk_test_player", self.clock[0]))
        self.assertEqual(ack.tag, "country")
        self.assertEqual(ack.attrib["user_id"], "apk_test_player")
        self.assertEqual(ack.attrib["is_response_to_command"], "true")
        self.assertIsNone(ack.find("error"))
        self.assertIsNone(ack.find("field"))

    def test_parse_cached_commands_and_mass_create_move_sell(self) -> None:
        self._ensure_apk_profile()
        cmds = parse_cached_commands(
            {
                "user_id": "apk_test_player",
                "cached[1][command]": "sell",
                "cached[1][cmd_id]": "21",
                "cached[1][item_id]": "8645140",
                "cached[0][command]": "mass_create",
                "cached[0][cmd_id]": "20",
                "cached[0][klasses]": "free_road,free_road",
                "cached[0][coords]": "54,49;55,49",
                "cached[0][rotations]": "0,1",
            }
        )
        self.assertEqual([c["command"] for c in cmds], ["mass_create", "sell"])
        res = self.authority.apply_legacy_batch("apk_test_player", cmds)
        self.assertEqual(len(res["city"]["objects"]), self.seed_count + 1)
        self.assertEqual(res["city"]["profile"]["coins"], 41700)
        self.assertFalse(any(o["object_id"] == "8645140" for o in res["city"]["objects"]))

    def test_session_epoch_allows_cmd_id_reset_after_cold_restart(self) -> None:
        self._ensure_apk_profile()
        # Session 1 commits cmd_id=1 on log_hut 8645139
        r1 = self._cmd('apk_test_player', '1', 'pick', item_id='8645139', uxtime=str(self.clock[0]))
        self.assertEqual(r1["city"]["profile"]["population"], 1125)
        # Intra-session retry of cmd_id=1 is skipped
        r1_dup = self._cmd('apk_test_player', '1', 'pick', item_id='8645139', uxtime=str(self.clock[0]))
        self.assertEqual(r1_dup["skipped"], [1])

        # Cold restart calls /get_user_stat -> begin_legacy_session(), client resets cmd_id to 1!
        self.authority.begin_legacy_session("apk_test_player")
        self.clock[0] += 30
        r2 = self._cmd('apk_test_player', '1', 'pick', item_id='8645140', uxtime=str(self.clock[0]))
        self.assertEqual(r2["skipped"], [])
        self.assertEqual(r2["applied"][0]["status"], "picked")
        self.assertEqual(r2["city"]["profile"]["population"], 1135)

    def _certificate_site(self) -> tuple[str, str, str]:
        profile, site, cert = "apk_certificate", "99001", "buildmaterials_certificate"
        catalog = self.root / "certificates.json"
        catalog.write_text(json.dumps({"objects": {
            cert: {"type_id": 1333000010, "shop_department": "buildmaterials_certificate",
                   "certificate_limit": 10, "cost_buy_real": 17},
            "foundation": {"produce": "deck", "materials": {"permit": 1, "brick": 6, "steel": 5}},
            "deck": {"produce": "finished", "materials": {"steel": 1}, "build_exp": 4},
            "finished": {"build_exp": 7},
            "permit": {"shop_department": "materials", "is_replaceable_by_buildmaterials_certificate": False},
            "steel": {"shop_department": "materials", "cost_buy_real": 1},
            "brick": {"shop_department": "materials", "cost_buy_game": 75},
        }}), encoding="utf-8")
        self.authority.close()
        self.template = FALLBACK_CITY_XML
        self.authority = LocalAuthority(
            self.db_path, self.root / "profiles", self.catalog, legacy_catalog_path=catalog,
            clock_source=lambda: self.clock[0], default_city_template=self.template,
        )
        self._ensure_apk_profile(profile)
        repo = self.authority.repo
        repo.upsert_object(profile, site, type_name="foundation", x=42, y=52, input_fill="permit:1,brick:1")
        repo.add_barn_item(profile, cert, 2)
        repo.add_barn_item(profile, "steel", 3)
        return profile, site, cert

    def test_buildmaterials_certificate_http_retry_and_reload(self) -> None:
        from urllib.parse import urlencode

        profile, site, cert = self._certificate_site()
        before = self.authority.repo.require_profile(profile)
        form = urlencode({
            "user_id": profile, "room_id": 0, "cached[0][cmd_id]": 1,
            "cached[0][command]": "apply_item_from_barn", "cached[0][item_id]": site,
            "cached[0][klass]": cert, "cached[0][barn_id]": 1333000010,
        }).encode()
        with self._gateway_server(None) as base:
            for _ in range(2):
                with urlopen(base + "/city_server_local/check_and_perform", form, timeout=5) as response:
                    ack = ET.fromstring(response.read())
                self.assertIsNotNone(ack.find(f"./field/deck[@id='{site}']"))
                self.assertIsNotNone(ack.find(f"./barn/{cert}[@id='1333000010'][@quantity='1']"))
        self.authority.close()
        self.authority = self._open_authority()
        repo = self.authority.repo
        after = repo.require_profile(profile)
        self.assertEqual([after[k] - before[k] for k in ("coins", "gold", "exp")], [0, 0, 4])
        self.assertEqual(repo.get_barn_item(profile, cert)["quantity"], 1)
        self.assertEqual(repo.get_barn_item(profile, "steel")["quantity"], 3)
        row = repo.require_object(profile, site)
        self.assertEqual((row["type_name"], row["level"], row["input_fill"]), ("deck", 2, None))

    def test_buildmaterials_certificate_rejections_and_direct_gift(self) -> None:
        profile, site, cert = self._certificate_site()
        repo = self.authority.repo
        for seq, (fill, reason) in enumerate((
            ("permit:1", "limit"), ("brick:6", "material"), ("permit:1,brick:6,steel:5", "limit"),
        ), 1):
            repo.update_object(profile, site, input_fill=fill)
            result = self._cmd(profile, seq, "apply_item", source="barn", item_id=site, klass=cert)
            self.assertEqual(result["applied"][0]["status"], "rejected_certificate_" + reason)
            self.assertTrue(result["needs_resync"] and result["barn_sync_required"])
            self.assertEqual(repo.get_barn_item(profile, cert)["quantity"], 2)
            self.assertEqual(repo.require_object(profile, site)["input_fill"], fill)

        gid = repo.add_gift(profile, "npc", cert, 2)
        bad = self._cmd(profile, 4, "apply_gift", item_id=site, gift_id=gid, klass="steel")
        self.assertTrue(bad["needs_resync"])
        self.assertEqual(repo.get_gift(profile, gid)["quantity"], 2)
        repo.update_object(profile, site, input_fill="permit:1,brick:6")
        good = self._cmd(profile, 5, "apply_gift", item_id=site, gift_id=gid, quantity=2)
        self.assertEqual(good["applied"][0]["added"], {"steel": 5})
        self.assertEqual(repo.get_gift(profile, gid)["quantity"], 1)
        self.assertEqual(repo.get_barn_item(profile, cert)["quantity"], 2)
        self.assertEqual(repo.require_object(profile, site)["type_name"], "deck")
        repeat = self._cmd(profile, 5, "apply_gift", item_id=site, gift_id=gid)
        self.assertTrue(repeat["gifts_sync_required"] and repeat["field_sync_required"])
        self.assertEqual(repo.get_gift(profile, gid)["quantity"], 1)

    def test_buildmaterials_certificate_identity_and_stock(self) -> None:
        profile, site, cert = self._certificate_site()
        repo = self.authority.repo
        for seq, fields in enumerate((
            {"barn_id": 1333000011}, {"room_id": 1}, {"item_id": "99999999"},
        ), 1):
            result = self._cmd(profile, seq, "apply_item_from_barn", klass=cert, **{"item_id": site, **fields})
            self.assertTrue(result["needs_resync"])
        self.assertEqual(repo.get_barn_item(profile, cert)["quantity"], 2)
        self.assertEqual(repo.require_object(profile, site)["input_fill"], "permit:1,brick:1")
        repo.consume_barn_item(profile, cert, 2)
        missing = self._cmd(profile, 4, "apply_item_from_barn", item_id=site, barn_id=1333000010)
        self.assertEqual(missing["applied"][0]["status"], "rejected_missing_barn_item")
        self.assertEqual(repo.require_object(profile, site)["type_name"], "foundation")

    def test_buildsite_material_attachment_barn_xml_and_stage_upgrade_persistence(self) -> None:
        self._ensure_apk_profile()
        # 1) Add materials to barn and place bridge_buildsite (requires brick:4, rope:6, steel_girder:2 -> bridge)
        res_setup = self._batch('apk_test_player',
            {'command': 'create_to_barn', 'cmd_id': '1', 'klass': 'brick', 'quantity': '4', 'uxtime': str(self.clock[0])},
            {'command': 'create_to_barn', 'cmd_id': '2', 'klass': 'rope', 'quantity': '2', 'uxtime': str(self.clock[0])},
            {'command': 'create', 'cmd_id': '3', 'klass': 'bridge_buildsite', 'x': '42', 'y': '52', 'item_id': '99001', 'uxtime': str(self.clock[0])},
        )
        self.assertFalse(res_setup["needs_resync"])
        self.assertEqual(res_setup["city"]["inventory"]["brick"], 4)
        self.assertEqual(res_setup["city"]["inventory"]["rope"], 2)

        # Verify exact 4.07 <barn> XML format: <brick id="..." quantity="4" updated_at="..."/>
        xml_before = ET.fromstring(city_to_xml(res_setup["city"], self.template))
        barn_brick = xml_before.find("./barn/brick")
        self.assertIsNotNone(barn_brick)
        self.assertEqual(barn_brick.attrib["quantity"], "4")
        self.assertTrue(barn_brick.attrib["id"].isdigit())

        # 2) Attach 2 bricks from barn (apply_item_from_barn with barn_id & apply_item source=barn) and 1 steel_girder from shop (apply)
        barn_brick_id = str(next(b["id"] for b in res_setup["city"]["barn"] if b["type_name"] == "brick"))
        res_attach = self._batch('apk_test_player',
            {'command': 'apply_item_from_barn', 'cmd_id': '4', 'item_id': '99001', 'barn_id': barn_brick_id, 'klass': 'brick', 'uxtime': str(self.clock[0])},
            {'command': 'apply_item', 'cmd_id': '5', 'item_id': '99001', 'klass': 'brick', 'source': 'barn', 'uxtime': str(self.clock[0])},
            {'command': 'apply', 'cmd_id': '6', 'item_id': '99001', 'klass': 'steel_girder', 'uxtime': str(self.clock[0])},
        )
        self.assertFalse(res_attach["needs_resync"])
        self.assertEqual(res_attach["city"]["inventory"]["brick"], 2)
        bridge_bs = next(o for o in res_attach["city"]["objects"] if o["object_id"] == "99001")
        self.assertEqual(bridge_bs["input_fill"], "brick:2,steel_girder:1")

        # Premature complete_build MUST reject with missing materials and request resync!
        res_early = self._cmd('apk_test_player', '7', 'complete_build', item_id='99001', uxtime=str(self.clock[0]))
        self.assertTrue(res_early["needs_resync"])
        self.assertEqual(res_early["applied"][0]["status"], "rejected_missing_materials")
        self.assertEqual(res_early["applied"][0]["missing"], {"brick": 2, "rope": 6, "steel_girder": 1})

        # Cold restart SQLite -> attached input_fill & barn survive cleanly + XML emits 4.07 type_id:count!
        self.authority.close()
        self.authority = self._open_authority()
        reloaded = self.authority.get_city("apk_test_player")
        xml_mid = ET.fromstring(city_to_xml(reloaded, self.template, type_id_resolver=self.authority.type_id_for))
        bs_elem = xml_mid.find("./field/bridge_buildsite[@id='99001']")
        self.assertIsNotNone(bs_elem)
        brick_tid = self.authority.type_id_for("brick")
        girder_tid = self.authority.type_id_for("steel_girder")
        self.assertEqual(bs_elem.attrib["input_fill"], f"{brick_tid}:2,{girder_tid}:1")

        # 3) Buy all remaining materials -> auto-upgrades bridge_buildsite -> bridge (matching live 4.07 APK)
        self.authority.begin_legacy_session("apk_test_player")
        res_done = self._cmd('apk_test_player', '1', 'buy_all_materials', item_id='99001', uxtime=str(self.clock[0]))
        self.assertFalse(res_done["needs_resync"])
        self.assertEqual(res_done["applied"][0]["status"], "upgraded")
        self.assertEqual(res_done["applied"][0]["upgrade"]["to_type"], "bridge")
        bridge = next(o for o in res_done["city"]["objects"] if o["object_id"] == "99001")
        self.assertEqual(bridge["type_name"], "bridge")
        self.assertEqual(bridge["level"], 2)
        self.assertIsNone(bridge["input_fill"])
        # bridge grants +8500 max_population (2125 -> 10625)
        self.assertEqual(res_done["city"]["profile"]["max_population"], 10625)

        # Emptying barn clears <barn> completely in XML (no stale template nodes)
        res_sell = self._batch('apk_test_player',
            {'command': 'sell_barn', 'cmd_id': '3', 'klass': 'brick', 'quantity': '2', 'uxtime': str(self.clock[0])},
            {'command': 'sell_barn', 'cmd_id': '4', 'klass': 'rope', 'quantity': '2', 'uxtime': str(self.clock[0])},
        )
        self.assertEqual(res_sell["city"]["inventory"], {})
        xml_empty_barn = ET.fromstring(city_to_xml(res_sell["city"], self.template))
        self.assertEqual(list(xml_empty_barn.find("barn")), [])

    def test_buy_plane_multi_stage_upgrade_and_flight_dispatch_lifecycle(self) -> None:
        self._ensure_apk_profile()
        # Give player enough coins to buy a 100k passenger plane + dispatch flights
        with self.authority.repo.transaction():
            self.authority.repo.add_profile_rewards("apk_test_player", coins_delta=200000)

        # 1) Buy passenger_airplane1_buildsite (triggers field_sync_required for real server IDs)
        #    and dispatch a 2-stop flight (`air_walk1`: cost 3000, 3h, payout 13500/100exp)
        res1 = self._batch('apk_test_player',
            {'command': 'create', 'cmd_id': '1', 'klass': 'passenger_airplane1_buildsite', 'x': '-1', 'y': '-44', 'uxtime': str(self.clock[0])},
            {'command': 'put_contract', 'cmd_id': '2', 'item_id': '-998912', 'klass': 'air_walk1', 'route': 'city_a,city_b', 'uxtime': str(self.clock[0])},
        )
        self.assertFalse(res1["needs_resync"])
        self.assertTrue(res1["field_sync_required"])
        plane_id = res1["applied"][0]["object_id"]
        self.assertEqual(res1["applied"][1]["status"], "flight_dispatched")
        self.assertEqual(res1["applied"][1]["item_id"], plane_id)
        self.assertEqual(res1["applied"][1]["route_stops"], 2)
        plane = next(o for o in res1["city"]["objects"] if o["object_id"] == plane_id)
        self.assertEqual(plane["state"], "3")
        self.assertEqual(plane["contract_id"], "air_walk1")
        self.assertEqual(plane["remaining_ms"], 10_800_000)

        # Premature pick while airborne MUST reject and trigger resync
        self.clock[0] += 600
        res_early = self._cmd('apk_test_player', '3', 'pick', item_id=plane_id, uxtime=str(self.clock[0]))
        self.assertTrue(res_early["needs_resync"])
        self.assertEqual(res_early["applied"][0]["status"], "rejected_cooldown")

        # Cold restart mid-flight -> remaining flight time persists accurately!
        self.authority.close()
        self.clock[0] += 10_200  # total 10,800s = 3h -> landed!
        self.authority = self._open_authority()
        landed_city = self.authority.get_city("apk_test_player")
        plane_landed = next(o for o in landed_city["objects"] if o["object_id"] == plane_id)
        self.assertEqual(plane_landed["state"], "4")
        self.assertEqual(plane_landed["remaining_ms"], 0)
        xml_landed = ET.fromstring(city_to_xml(landed_city, self.template, type_id_resolver=self.authority.type_id_for))
        plane_xml = xml_landed.find(f"./field/passenger_airplane1_buildsite[@id='{plane_id}']")
        self.assertIsNotNone(plane_xml)
        self.assertEqual(plane_xml.attrib["state"], "4")
        expected_cid = str(self.authority.type_id_for("air_walk1"))
        self.assertEqual(plane_xml.attrib["contract_output"], expected_cid)
        self.assertEqual(plane_xml.attrib["contract_id"], expected_cid)
        coins_before_pick = landed_city["profile"]["coins"]

        # 2) Collect landed 2-stop flight -> +27000 coins (13500 * 2) & +200 exp, then upgrade plane buildsite -> stage1 -> stage2!
        self.authority.begin_legacy_session("apk_test_player")
        res_pick_and_up = self._batch('apk_test_player',
            {'command': 'pick', 'cmd_id': '1', 'item_id': plane_id, 'uxtime': str(self.clock[0])},
            {'command': 'buy_all_items', 'cmd_id': '2', 'item_id': plane_id, 'uxtime': str(self.clock[0])},
            {'command': 'complete_build_without_materials', 'cmd_id': '3', 'item_id': plane_id, 'uxtime': str(self.clock[0])},
        )
        self.assertFalse(res_pick_and_up["needs_resync"])
        self.assertEqual(res_pick_and_up["applied"][0]["status"], "flight_picked")
        self.assertEqual(res_pick_and_up["applied"][0]["coins_gain"], 27000)
        self.assertEqual(res_pick_and_up["applied"][1]["upgrade"]["to_type"], "passenger_airplane1_stage1")
        self.assertEqual(res_pick_and_up["applied"][2]["to_type"], "passenger_airplane1_stage2")
        self.assertEqual(res_pick_and_up["city"]["profile"]["coins"], coins_before_pick + 27000)
        plane_final = next(o for o in res_pick_and_up["city"]["objects"] if o["object_id"] == plane_id)
        self.assertEqual(plane_final["type_name"], "passenger_airplane1_stage2")
        self.assertEqual(plane_final["level"], 3)
        self.assertEqual(plane_final["state"], "2")

    def test_expand_via_deeds_and_megabucks_and_bounds_persistence(self) -> None:
        import json

        pid = "apk_expand_test"
        city0 = self.authority.open_legacy_session(pid)
        self.assertEqual(city0["room_state"]["zero_x"], 45)
        self.assertEqual(city0["room_state"]["size_x"], 54)
        self.assertEqual(city0["room_state"]["bounds"]["size_x"], {"x": 45, "y": 45, "width": 9, "height": 9})

        # Grant 2 expansion deeds (`act_of_expanding`) into barn and expand 9 -> 11 via deeds.
        with self.authority.repo.transaction():
            self.authority.repo.add_barn_item(pid, "act_of_expanding", 2, now_sec=self.clock[0])

        r1 = self._cmd(pid, 1, 'create', klass='city_expand11_acts')
        self.assertEqual(r1["applied"][0]["status"], "expanded")
        self.assertEqual(r1["applied"][0]["deeds_spent"], 2)
        self.assertTrue(r1["field_sync_required"])
        self.assertEqual(r1["city"]["inventory"].get("act_of_expanding", 0), 0)
        self.assertEqual(r1["city"]["room_state"]["bounds"]["size_x"], {"x": 44, "y": 44, "width": 11, "height": 11})

        # Expand 11 -> 13 via megabucks (`city_expand13_real`, cost_buy_real=3; starter gold=3).
        r2 = self._cmd(pid, 2, 'buy_expand', klass='city_expand13_real')
        self.assertEqual(r2["applied"][0]["status"], "expanded")
        self.assertEqual(r2["applied"][0]["gold_spent"], 3)
        self.assertEqual(r2["city"]["profile"]["gold"], 0)
        self.assertEqual(r2["city"]["room_state"]["bounds"]["size_x"], {"x": 43, "y": 43, "width": 13, "height": 13})

        # Verify persistence across cold SQLite restart and XML serialization (`<field>` bounds + full `room_information`).
        self.authority.close()
        self.authority = self._open_authority()
        reloaded = self.authority.open_legacy_session(pid)
        xml_str = city_to_xml(reloaded, self.template, type_id_resolver=self.authority.type_id_for)
        root = ET.fromstring(xml_str)
        field = root.find("field")
        assert field is not None
        self.assertEqual(field.attrib["zero_x"], "43")
        self.assertEqual(field.attrib["zero_y"], "43")
        self.assertEqual(field.attrib["size_x"], "56")
        self.assertEqual(field.attrib["size_y"], "56")
        bounds = json.loads(field.attrib["bounds"])
        self.assertEqual(bounds["size_x"], {"x": 43, "y": 43, "width": 13, "height": 13})
        room_info = json.loads(root.attrib["room_information"])
        self.assertEqual(room_info["rooms"]["room_0"], {"available": True, "size_x": 13, "size_y": 13})
        self.assertFalse(room_info["rooms"]["room_1"]["available"])

    def test_multi_room_unlock_seed_isolation_and_persistence(self) -> None:
        pid = "apk_multi_room"
        self.authority.open_legacy_session(pid)

        # Room 1 (Mining Industry, Lv.28) is initially locked at Level 1.
        locked = self._cmd(pid, 1, 'change_room', room_id='1')
        self.assertEqual(locked["applied"][0]["status"], "room_locked")

        # Early-unlock Room 2 (Tourist Island) via `tourist_island_ulock_real` (5 gold).
        with self.authority.repo.transaction():
            self.authority.repo.add_profile_rewards(pid, gold_delta=10)
        unlk = self._batch(pid,
            {'cmd_id': 2, 'command': 'create', 'klass': 'tourist_island_ulock_real', 'uxtime': self.clock[0]},
            {'cmd_id': 3, 'command': 'change_room', 'room_id': '2', 'uxtime': self.clock[0]},
        )
        self.assertEqual(unlk["applied"][0]["status"], "room_unlocked")
        self.assertEqual(unlk["applied"][1]["status"], "room_changed")
        self.assertEqual(unlk["city"]["room_id"], 2)
        self.assertIn("tourist_island_unlock", unlk["city"]["profile"]["unlocked_items"])
        room2_initial_count = len(unlk["city"]["objects"])
        self.assertGreater(room2_initial_count, 5)

        # Place a house in Room 2 and verify strict Room 0 vs Room 2 object isolation.
        placed = self._cmd(pid, 4, 'create', klass='log_hut', x=45, y=45, room_id='2')
        self.assertEqual(len(placed["city"]["objects"]), room2_initial_count + 1)
        room0_city = self.authority.get_city(pid, room_id=0)
        self.assertEqual(len(room0_city["objects"]), self.seed_count)
        self.assertTrue(room0_city["objects"])
        self.assertTrue(all(o["room_id"] == 0 for o in room0_city["objects"]))

        # Leveling up to Lv.28 (65,000 EXP in native 4.07 curve) automatically unlocks Room 5 (Lv.25) and Room 1 (Lv.28).
        with self.authority.repo.transaction():
            self.authority.repo.add_profile_rewards(pid, exp_delta=65000)
        c_lv = self.authority.get_city(pid, room_id=0)
        self.assertGreaterEqual(c_lv["profile"]["level"], 28)
        self.assertTrue(c_lv["room_states"][1]["unlocked"])
        self.assertTrue(c_lv["room_states"][5]["unlocked"])

    def test_bank_iap_verify_purchase_idempotency_and_buy_coins(self) -> None:
        import json

        pid = "apk_bank_test"
        start = self.authority.open_legacy_session(pid)
        start_coins = start["profile"]["coins"]
        start_gold = start["profile"]["gold"]

        receipt = json.dumps(
            {
                "orderId": "LOCAL.1700000000.1",
                "signedData": json.dumps({"orderId": "LOCAL.1700000000.1", "productId": "com.socialquantum.acity.sq.250mega"}),
                "signedData_signature": "local_offline_sig",
            }
        )
        r1 = self._cmd(pid, 1, 'verify_purchase', product_id='com.socialquantum.acity.sq.250mega', transaction=receipt)
        self.assertEqual(r1["applied"][0]["status"], "payment_verified")
        self.assertEqual(r1["city"]["profile"]["gold"], start_gold + 250)
        self.assertEqual(r1["payments"], [{"transaction_id": "LOCAL.1700000000.1", "status": "ok"}])

        ack_xml = command_ack_to_xml(pid, r1['server_time'], city=r1['city'], payments=r1['payments'])
        ack_root = ET.fromstring(ack_xml)
        self.assertEqual(ack_root.attrib["gold"], str(start_gold + 250))
        pay_node = ack_root.find("./payments/payment")
        assert pay_node is not None
        self.assertEqual(pay_node.attrib["transaction_id"], "LOCAL.1700000000.1")
        self.assertEqual(pay_node.attrib["status"], "ok")

        # Duplicate transaction_id must NOT double-credit.
        r_dup = self._cmd(pid, 2, 'verify_purchase', product_id='com.socialquantum.acity.sq.250mega', transaction=receipt)
        self.assertEqual(r_dup["applied"][0]["status"], "duplicate_payment")
        self.assertEqual(r_dup["city"]["profile"]["gold"], start_gold + 250)

        # Coin pack IAP + megabucks-to-coins exchange.
        r_coins = self._batch(pid,
            {'cmd_id': 3, 'command': 'verify_purchase', 'product_id': 'com.socialquantum.acity.1500000coins', 'transaction_id': 'LOCAL.1700000000.2', 'uxtime': self.clock[0]},
            {'cmd_id': 4, 'command': 'buy_coins', 'gold': '10', 'uxtime': self.clock[0]},
        )
        self.assertEqual(r_coins["city"]["profile"]["coins"], start_coins + 1_500_000 + 150_000)
        self.assertEqual(r_coins["city"]["profile"]["gold"], start_gold + 240)

    def test_solo_npcs_daily_gifts_wish_list_claim_and_next_day_refresh(self) -> None:
        from megapolis_local_service.models import (
            ASK_FRIENDS_REPLY_COUNT,
            DAILY_NPC_GIFT_COUNT,
            SOLO_NPC_ROSTER,
        )

        pid = "apk_social_test"
        city_d1 = self.authority.open_legacy_session(pid)
        self.assertEqual(len(SOLO_NPC_ROSTER), self.expected_npc_count)
        self.assertEqual(len(city_d1["friends"]), self.expected_npc_count)
        self.assertEqual(len(city_d1["gifts"]), DAILY_NPC_GIFT_COUNT)

        # Re-opening on the same calendar day does NOT duplicate daily gifts.
        city_d1_again = self.authority.open_legacy_session(pid)
        self.assertEqual(len(city_d1_again["gifts"]), DAILY_NPC_GIFT_COUNT)

        # XML includes all 100 NPC friends and daily received gifts.
        xml_str = city_to_xml(city_d1, self.template, type_id_resolver=self.authority.type_id_for)
        root = ET.fromstring(xml_str)
        self.assertEqual(len(root.findall("./friends/friend")), self.expected_npc_count)
        self.assertEqual(len(root.findall("./gifts/received/*")), DAILY_NPC_GIFT_COUNT)

        # Claim 1 gift via `apply_gift` and remaining via `all_gifts_to_barn`.
        first_gid = city_d1["gifts"][0]["gift_id"]
        r_claim = self._batch(pid,
            {'cmd_id': 1, 'command': 'apply_gift', 'gift_id': str(first_gid), 'uxtime': self.clock[0]},
            {'cmd_id': 2, 'command': 'all_gifts_to_barn', 'uxtime': self.clock[0]},
            {'cmd_id': 3, 'command': 'add_to_wishes', 'klass': 'steel_girder', 'uxtime': self.clock[0]},
        )
        self.assertEqual(len(r_claim["city"]["gifts"]), 0)
        self.assertEqual(sum(r_claim["city"]["inventory"].values()), DAILY_NPC_GIFT_COUNT)
        self.assertEqual(r_claim["city"]["profile"]["wish_list"], ["steel_girder"])

        # Explicit friend list ask (`ask_material_gift`) delivers once per NPC per day.
        r_ask = self._batch(pid,
            {'cmd_id': 4, 'command': 'ask_material_gift', 'klass': 'steel_girder', 'ask_friends': '900001,900002,900003', 'uxtime': self.clock[0]},
            {'cmd_id': 5, 'command': 'ask_material_gift', 'klass': 'steel_girder', 'ask_friends': '900001,900002,900003', 'uxtime': self.clock[0]},
        )
        self.assertEqual(r_ask["applied"][0]["delivered"], 3)
        self.assertEqual(r_ask["applied"][1]["delivered"], 0)
        self.assertTrue(r_ask["gifts_sync_required"])
        self.assertEqual(len(r_ask["city"]["gifts"]), 3)

        # Native 4.07 wire `ask_friends` with numeric `item_id=<type_id>` and no explicit
        # friend list picks the next un-asked NPCs (ASK_FRIENDS_REPLY_COUNT per click)
        # across consecutive material requests on the same day, syncing `<gifts>` in ACK.
        steel_tid = self.authority.type_id_for("steel_girder")
        brick_tid = self.authority.type_id_for("brick")
        assert steel_tid is not None and brick_tid is not None
        r_ask_wire = self._batch(pid,
            {'cmd_id': 6, 'command': 'ask_friends', 'item_id': str(steel_tid), 'uxtime': self.clock[0]},
            {'cmd_id': 7, 'command': 'ask_friends', 'item_id': str(brick_tid), 'uxtime': self.clock[0]},
        )
        self.assertEqual(r_ask_wire["applied"][0]["status"], "ask_material_fulfilled")
        self.assertEqual(r_ask_wire["applied"][0]["delivered"], ASK_FRIENDS_REPLY_COUNT)
        self.assertEqual(r_ask_wire["applied"][1]["status"], "ask_material_fulfilled")
        self.assertEqual(r_ask_wire["applied"][1]["delivered"], ASK_FRIENDS_REPLY_COUNT)
        self.assertTrue(r_ask_wire["gifts_sync_required"])
        self.assertTrue(r_ask_wire["field_sync_required"])
        expected_after_asks = 3 + 2 * ASK_FRIENDS_REPLY_COUNT
        self.assertEqual(len(r_ask_wire["city"]["gifts"]), expected_after_asks)

        ack_xml = command_ack_to_xml(
            pid,
            r_ask_wire["server_time"],
            city=r_ask_wire["city"],
            include_field=False,
            include_gifts=bool(r_ask_wire["gifts_sync_required"]),
            type_id_resolver=self.authority.type_id_for,
        )
        ack_root = ET.fromstring(ack_xml)
        self.assertEqual(len(ack_root.findall("./gifts/received/*")), expected_after_asks)
        self.assertEqual(len(ack_root.findall("./gifts/received/brick")), ASK_FRIENDS_REPLY_COUNT)

        # Legacy 30-NPC save backfill: removing npc_31..npc_100 and re-opening refills all 100.
        with self.authority.repo.transaction():
            self.authority.repo._conn.execute(
                "DELETE FROM npc_relations WHERE profile_id = ? AND npc_id NOT IN ("
                + ",".join(f"'npc_{i:02d}'" for i in range(1, 31))
                + ")",
                (pid,),
            )
        city_backfilled = self.authority.open_legacy_session(pid)
        self.assertEqual(len(city_backfilled["friends"]), self.expected_npc_count)

        # Next calendar day (+86400s): fresh daily gifts delivered, weighted toward wish_list (`steel_girder`).
        self.clock[0] += 86400
        city_d2 = self.authority.open_legacy_session(pid)
        self.assertEqual(len(city_d2["gifts"]), expected_after_asks + DAILY_NPC_GIFT_COUNT)
        steel_gifts = [g for g in city_d2["gifts"] if g["item_type"] == "steel_girder"]
        self.assertGreaterEqual(len(steel_gifts), 15 + ASK_FRIENDS_REPLY_COUNT)

    def test_xml_contract_emits_room_information_and_populates_friends_and_available_gifts(self) -> None:
        pid = "apk_xml_contract"
        city = self.authority.open_legacy_session(pid)
        xml_str = city_to_xml(city, self.template, type_id_resolver=self.authority.type_id_for)
        root = ET.fromstring(xml_str)

        # `<country room_information>` carries all rooms' availability and unlocked bounds
        # (`libaCity.so` 0x01a1f01c -> country+892); native patch `0011` (`0x0175820a`)
        # preserves `<field bounds=...>` as authoritative for Shop -> Expand.
        room_info = json.loads(root.attrib["room_information"])
        self.assertEqual(set(room_info["rooms"]), {"room_0", "room_1", "room_2", "room_4", "room_5"})
        self.assertEqual(room_info["rooms"]["room_0"], {"available": True, "size_x": 9, "size_y": 9})
        for locked_rk in ("room_1", "room_2", "room_4", "room_5"):
            self.assertEqual(room_info["rooms"][locked_rk], {"available": False, "size_x": 9, "size_y": 9})

        field = root.find("./field")
        assert field is not None
        for attr in ("zero_x", "zero_y", "size_x", "size_y", "bounds"):
            self.assertIn(attr, field.attrib)

        friends = root.findall("./friends/friend")
        self.assertEqual(len(friends), self.expected_npc_count)
        seen_names: set[str] = set()
        for friend in friends:
            fname = friend.attrib.get("first_name", "")
            self.assertTrue(fname and fname.isascii() and " " not in fname, f"unexpected NPC handle: {fname!r}")
            self.assertNotIn(fname, seen_names)
            seen_names.add(fname)
            self.assertIn("last_name", friend.attrib)
            self.assertEqual(friend.attrib.get("full_name"), fname)
            self.assertEqual(friend.attrib.get("alias"), fname)
            self.assertEqual(friend.attrib.get("respect_level"), "1")
            self.assertEqual(friend.attrib.get("active"), "true")

        avail = list(root.findall("./gifts/available/*"))
        self.assertGreaterEqual(len(avail), 1)
        for node in avail:
            self.assertEqual(node.attrib.get("quantity"), "1")
            self.assertEqual(node.attrib.get("new"), "false")

        # Keep FALLBACK_CITY_XML aligned with 4.07 starter premises even when default_city.xml is present.
        fb_auth = LocalAuthority(
            self.root / "fallback.db", self.root / "fb_profiles", self.catalog,
            clock_source=lambda: self.clock[0], default_city_template=FALLBACK_CITY_XML,
        )
        try:
            fb_city = fb_auth.open_legacy_session("apk_fallback_contract")
            self.assertEqual(
                (fb_city["profile"]["coins"], fb_city["profile"]["gold"], fb_city["profile"]["population"], fb_city["profile"]["max_population"]),
                (41300, 3, 1115, 2125),
            )
            self.assertLessEqual({"8645139", "8645140", "8645154", "8645157"}, {o["object_id"] for o in fb_city["objects"]})
            fb_root = ET.fromstring(city_to_xml(fb_city, FALLBACK_CITY_XML, type_id_resolver=fb_auth.type_id_for))
            fb_room_info = json.loads(fb_root.attrib["room_information"])
            self.assertEqual(fb_room_info["rooms"]["room_0"], {"available": True, "size_x": 9, "size_y": 9})
            self.assertFalse(fb_room_info["rooms"]["room_1"]["available"])
            fb_field = fb_root.find("./field")
            assert fb_field is not None
            self.assertEqual(json.loads(fb_field.attrib["bounds"])["size_x"], {"x": 45, "y": 45, "width": 9, "height": 9})
        finally:
            fb_auth.close()

    def test_gateway_http_rail_ack_balance_and_room_switch(self) -> None:
        from urllib.parse import urlencode
        from urllib.request import Request

        with self._gateway_server(None) as base_url:
            def post_form(path: str, params: dict[str, str]) -> ET.Element:
                req = Request(
                    f"{base_url}{path}",
                    data=urlencode(params).encode("utf-8"),
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                    method="POST",
                )
                with urlopen(req, timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    return ET.fromstring(resp.read())

            rail_profile = "apk_rail_ack_test"
            create_rail = {
                "user_id": rail_profile,
                "room_id": "0",
                "cached[0][command]": "create",
                "cached[0][cmd_id]": "1",
                "cached[0][klass]": "railroad_buildsite36",
                "cached[0][x]": "150",
                "cached[0][y]": "88",
            }
            ack_path = "/city_server_local/check_and_perform"
            field = post_form(ack_path, create_rail).find("field")
            assert field is not None
            self.assertEqual(field.get("all"), "false")
            self.assertEqual([obj.tag for obj in field], ["railroad_buildsite36"])
            object_id = field[0].attrib["id"]
            self.assertEqual(self.authority.repo.get_object(rail_profile, object_id)["type_name"], field[0].tag)

            retry_field = post_form(ack_path, create_rail).find("field")
            assert retry_field is not None
            self.assertEqual(retry_field.get("all"), "true")
            self.assertEqual(len(retry_field.findall(f"railroad_buildsite36[@id='{object_id}']")), 1)

            mixed = {
                **create_rail,
                "cached[0][cmd_id]": "2",
                "cached[0][klass]": "railroad_buildsite35",
                "cached[0][y]": "89",
                "cached[1][command]": "apply_item_from_barn",
                "cached[1][cmd_id]": "3",
                "cached[1][item_id]": "-922410",
                "cached[1][klass]": "sleeper",
            }
            correction = post_form(ack_path, mixed).find("field")
            assert correction is not None
            self.assertEqual(correction.get("all"), "true")
            self.assertIsNotNone(correction.find("railroad_buildsite35"))

            pid = "apk_http_wire_test"
            # 1. Cold boot GET/POST `/get_user_stat` with `room_id=0`
            boot_root = post_form('/city_server_local/get_user_stat', {'user_id': pid, 'room_id': '0', 'first_request': 'true'})
            start_coins = int(boot_root.attrib["coins"])
            start_gold = int(boot_root.attrib["gold"])
            boot_room_info = json.loads(boot_root.attrib["room_information"])
            self.assertEqual(boot_room_info["rooms"]["room_0"], {"available": True, "size_x": 9, "size_y": 9})
            self.assertFalse(boot_room_info["rooms"]["room_1"]["available"])
            self.assertIsNotNone(boot_root.find("./field"))

            # 2. Bank IAP via 4.07's actual wire endpoint: `POST /process?command=check_android_balance`
            tx_coins = json.dumps({"orderId": "LOCAL.HTTP.1", "signedData": "{}"})
            pay1 = post_form(
                "/city_server_local/process",
                {
                    "user_id": pid,
                    "command": "check_android_balance",
                    "product_id": "com.socialquantum.acity.50000coins",
                    "transaction": tx_coins,
                },
            )
            self.assertEqual(int(pay1.attrib["coins"]), start_coins + 50_000)
            self.assertIsNone(pay1.find("./field"))
            p1 = pay1.find("./payments/payment")
            assert p1 is not None
            self.assertEqual(p1.attrib["transaction_id"], "LOCAL.HTTP.1")
            self.assertEqual(p1.attrib["status"], "ok")

            # Duplicate replay must return `status="duplicate"` without double-crediting.
            pay1_dup = post_form(
                "/city_server_local/process",
                {
                    "user_id": pid,
                    "command": "check_android_balance",
                    "product_id": "com.socialquantum.acity.50000coins",
                    "transaction": tx_coins,
                },
            )
            self.assertEqual(int(pay1_dup.attrib["coins"]), start_coins + 50_000)
            p1d = pay1_dup.find("./payments/payment")
            assert p1d is not None
            self.assertEqual(p1d.attrib["status"], "duplicate")

            # Megabucks pack via `POST /process?command=check_android_balance`
            tx_gold = json.dumps({"orderId": "LOCAL.HTTP.2", "signedData": "{}"})
            pay2 = post_form(
                "/city_server_local/process",
                {
                    "user_id": pid,
                    "command": "check_android_balance",
                    "product_id": "com.socialquantum.acity.sq.50mega",
                    "transaction": tx_gold,
                },
            )
            self.assertEqual(int(pay2.attrib["gold"]), start_gold + 50)
            p2 = pay2.find("./payments/payment")
            assert p2 is not None
            self.assertEqual(p2.attrib["status"], "ok")

            # 3. Multi-room switching via 4.07's actual wire protocol:
            #    `room_id=<current>&change_room=1&view_room_id=<target>`
            #    where `change_room=1` is a boolean flag, NOT the target room ID!
            with self.authority.repo.transaction():
                self.authority.repo.add_profile_rewards(pid, exp_delta=500_000)

            # Switch 0 -> 1
            r1 = post_form('/city_server_local/get_user_stat', {'user_id': pid, 'room_id': '0', 'change_room': '1', 'view_room_id': '1'})
            self.assertEqual(self.authority.repo.require_profile(pid)["active_room_id"], 1)
            f1 = r1.find("./field")
            assert f1 is not None
            self.assertEqual(f1.attrib["zero_x"], "115")

            # Switch 1 -> 0 (`change_room=1` is STILL "1", `view_room_id=0` MUST win!)
            r0 = post_form('/city_server_local/get_user_stat', {'user_id': pid, 'room_id': '1', 'change_room': '1', 'view_room_id': '0'})
            self.assertEqual(self.authority.repo.require_profile(pid)["active_room_id"], 0)
            f0 = r0.find("./field")
            assert f0 is not None
            self.assertEqual(f0.attrib["zero_x"], "45")

            # Switch 0 -> 5 (Snow City / Rocky Mountains)
            r5 = post_form('/city_server_local/get_user_stat', {'user_id': pid, 'room_id': '0', 'change_room': '1', 'view_room_id': '5'})
            self.assertEqual(self.authority.repo.require_profile(pid)["active_room_id"], 5)
            f5 = r5.find("./field")
            assert f5 is not None
            self.assertEqual(f5.attrib["zero_x"], "50")

    def test_phase_c_bus_station_full_lifecycle_and_restart_persistence(self) -> None:
        pid = "apk_bus_lifecycle"
        self._ensure_apk_profile(pid)
        with self.authority.repo.transaction():
            self.authority.repo.add_profile_rewards(pid, coins_delta=500000, gold_delta=20, max_population_delta=50000)
            station_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, station_id, type_name='bus_station_stage3', x=-28, y=73, object_state='2')
            factory_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, factory_id, type_name='motor_works_stage2', x=10, y=10, object_state='2')

        # 1. Produce bus_transport1 via instant Motor Works contract -> barn
        coins_before = self.authority.repo.require_profile(pid)["coins"]
        res_prod = self._batch(pid,
            {'cmd_id': 1, 'command': 'put', 'item_id': factory_id, 'contract_id': 'bus_transport1_contract', 'uxtime': self.clock[0]},
            {'cmd_id': 2, 'command': 'pick', 'item_id': factory_id, 'uxtime': self.clock[0]},
        )
        self.assertEqual(res_prod["applied"][0]["status"], "contract_started")
        self.assertEqual(res_prod["applied"][0]["duration_ms"], 0)
        self.assertEqual(res_prod["applied"][1]["produced_barn_items"], {"bus_transport1": 1})
        self.assertEqual(res_prod["city"]["inventory"].get("bus_transport1"), 1)
        self.assertEqual(res_prod["city"]["profile"]["coins"], coins_before - 50_000)

        # 2. Place bus from barn into bus_station_stage3 (`put_object`) + attach crew (`apply_item`)
        res_put = self._cmd(pid, 3, 'put_object', item_id=station_id, klass='bus_transport1')
        self.assertEqual(res_put["applied"][0]["status"], "bus_placed")
        self.assertTrue(res_put["field_sync_required"])
        bus_id = res_put["applied"][0]["vehicle_id"]
        self.assertEqual(bus_id, 1)
        self.assertNotIn("bus_transport1", res_put["city"]["inventory"])

        res_crew = self._cmd(pid, 4, 'apply_item', item_id=station_id, object_id=str(bus_id), klass='driver', source='shop')
        self.assertEqual(res_crew["applied"][0]["status"], "vehicle_material_applied")
        self.assertEqual(res_crew["applied"][0]["materials"], {"driver": 1})

        # 3. Assign 2-stop global route (`bus_route`) and dispatch (`send_bus`)
        res_send = self._batch(pid,
            {'cmd_id': 5, 'command': 'bus_route', 'item_id': station_id, 'object_id': str(bus_id), 'route': '900001,900002', 'uxtime': self.clock[0]},
            {'cmd_id': 6, 'command': 'send_bus', 'item_id': station_id, 'object_id': str(bus_id), 'uxtime': self.clock[0]},
        )
        self.assertEqual(res_send["applied"][0]["stops"], ["900001", "900002"])
        self.assertEqual(res_send["applied"][1]["status"], "bus_sent")
        self.assertEqual(res_send["applied"][1]["total_time_sec"], 14400)  # 2 stops * 7200s
        self.assertEqual(res_send["applied"][1]["spent_coins"], 1120)  # 2 * 560

        # 4. Advance clock by 3600s and simulate cold restart -> verify `<country buses2='...'>`
        #    and `<friend bus_region='...' social_params='...'>` XML contract.
        self.clock[0] += 3600
        self.authority.close()
        self.authority = self._open_authority()
        city = self.authority.get_city(pid)
        xml_str = city_to_xml(city, type_id_resolver=self.authority.type_id_for)
        root = ET.fromstring(xml_str)
        self.assertEqual(root.attrib.get("bus_region"), "NorthAmerica")
        buses2 = json.loads(root.attrib["buses2"])
        bus_entry = buses2["items"][station_id]["list"][str(bus_id)]
        self.assertEqual(bus_entry["item_id"], 26301)
        self.assertEqual(bus_entry["state"], 1)  # WORK
        self.assertEqual(bus_entry["total_time"], 14400)
        self.assertEqual(bus_entry["process_end"], 10800)  # 14400 - 3600 seconds remaining
        self.assertEqual(bus_entry["race"], 1)
        self.assertEqual(bus_entry["materials"], {"driver": 1})
        self.assertEqual(bus_entry['route'], [{'id': '900001', 'state': 0, 'pay': False}, {'id': '900002', 'state': 0, 'pay': False}])
        friends = root.findall("./friends/friend")
        self.assertGreaterEqual(len(friends), 3)
        regions_seen = {f.attrib.get("bus_region") for f in friends}
        countries_seen = {f.attrib.get("country_name") for f in friends}
        self.assertEqual(len(regions_seen), 8)
        self.assertIn("United Kingdom", countries_seen)
        self.assertIn("Singapore", countries_seen)
        for flag in ("have_bus_station", "have_train_station", "have_international_port", "have_big_airport"):
            self.assertEqual(friends[0].attrib.get(flag), "true")
        sp = json.loads(friends[0].attrib["social_params"])
        self.assertEqual(sp.get("have_bus_station"), 1)

        # Premature pick_bus must reject with cooldown
        premature = self._cmd(pid, 10, 'pick_bus', item_id=station_id, object_id=str(bus_id))
        self.assertEqual(premature["applied"][0]["status"], "rejected_cooldown")
        self.assertTrue(premature["needs_resync"])

        # 5. Advance past completion -> auto-settle to READY (2), pick_bus awards 2*1000 coins & 2*7 pop
        self.clock[0] += 10801
        coins_pre_pick = self.authority.repo.require_profile(pid)["coins"]
        pop_pre_pick = self.authority.repo.require_profile(pid)["population"]
        picked = self._cmd(pid, 11, 'pick_bus', item_id=station_id, object_id=str(bus_id))
        self.assertEqual(picked["applied"][0]["status"], "bus_picked")
        self.assertEqual(picked["applied"][0]["coins_gain"], 2000)
        self.assertEqual(picked["applied"][0]["population_gain"], 14)
        self.assertEqual(picked["applied"][0]["next_state"], 0)
        self.assertEqual(picked["city"]["profile"]["coins"], coins_pre_pick + 2000)
        self.assertEqual(picked["city"]["profile"]["population"], pop_pre_pick + 14)

        # 6. Reach max_races (7) via force_bus + pick_bus -> enters state 3 (NEEDS_REPAIR) -> repair_bus -> sell_bus
        with self.authority.repo.transaction():
            self.authority.repo.update_transport_vehicle(pid, "buses2", station_id, bus_id, race=6)
        wear_res = self._batch(pid,
            {'cmd_id': 12, 'command': 'send_bus', 'item_id': station_id, 'object_id': str(bus_id), 'uxtime': self.clock[0]},
            {'cmd_id': 13, 'command': 'force_bus', 'item_id': station_id, 'object_id': str(bus_id), 'uxtime': self.clock[0]},
            {'cmd_id': 14, 'command': 'pick_bus', 'item_id': station_id, 'object_id': str(bus_id), 'uxtime': self.clock[0]},
        )
        self.assertEqual(wear_res["applied"][1]["status"], "bus_forced")
        self.assertEqual(wear_res["applied"][2]["next_state"], 3)  # NEEDS_REPAIR

        repair_res = self._batch(pid,
            {'cmd_id': 15, 'command': 'repair_bus', 'item_id': station_id, 'object_id': str(bus_id), 'uxtime': self.clock[0]},
            {'cmd_id': 16, 'command': 'sell_bus', 'item_id': station_id, 'object_id': str(bus_id), 'uxtime': self.clock[0]},
        )
        self.assertEqual(repair_res["applied"][0]["status"], "bus_repaired")
        self.assertEqual(repair_res["applied"][0]["repair_count"], 1)
        self.assertEqual(repair_res["applied"][1]["status"], "bus_sold")
        self.assertEqual(repair_res["applied"][1]["refund_coins"], 10000)
        self.assertIn("sell_bus_transport1_unlock", repair_res["city"]["profile"]["unlocked_items"])
        self.assertEqual(repair_res["city"]["transport_fleets"]["buses2"]["items"], {})

        # 7. Buy Coach (`bus_transport2_contract`) via `create` (gold -> barn) then place via `create_bus(bus_item_id=26302)`
        gold_before_coach = self.authority.repo.require_profile(pid)["gold"]
        buy_coach = self._batch(pid,
            {'cmd_id': 17, 'command': 'create', 'klass': 'bus_transport2_contract', 'x': '0', 'y': '0', 'uxtime': self.clock[0]},
            {'cmd_id': 18, 'command': 'create_bus', 'item_id': station_id, 'bus_item_id': '26302', 'uxtime': self.clock[0]},
        )
        self.assertEqual(buy_coach["applied"][0]["status"], "contract_purchased")
        self.assertEqual(buy_coach["applied"][0]["spent_gold"], 15)
        self.assertEqual(buy_coach["applied"][1]["status"], "bus_created")
        self.assertEqual(buy_coach["applied"][1]["type_name"], "bus_transport2")
        self.assertEqual(buy_coach["city"]["profile"]["gold"], gold_before_coach - 15)
        self.assertNotIn("bus_transport2", buy_coach["city"]["inventory"])
        self.assertFalse(any((o['type_name'] == 'bus_transport2_contract' for o in buy_coach['city']['objects'])))
        coach_vid = buy_coach["applied"][1]["vehicle_id"]
        self.assertEqual(buy_coach['city']['transport_fleets']['buses2']['items'][station_id]['list'][str(coach_vid)]['item_id'], 26302)

    def test_phase_c_bus_design_research_monorail_and_subway_contracts(self) -> None:
        pid = "apk_transport_contracts"
        self._ensure_apk_profile(pid)
        with self.authority.repo.transaction():
            self.authority.repo.add_profile_rewards(pid, coins_delta=500_000, gold_delta=10)
            design_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, design_id, type_name='bus_design_department_stage2', x=12, y=12, object_state='2')
            mono_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, mono_id, type_name='north_station_final', x=-14, y=84, object_state='2')
            subway_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, subway_id, type_name='subway_train_a_stage1', x=61, y=79, object_state='2')

        # 1. Bus Design Department multi-tier research (`car_mover`: tier 0 -> 60s -> car_mover_unlock1, tier 1 -> 7200s -> car_mover_unlock2)
        r_start = self._batch(pid,
            {'cmd_id': 1, 'command': 'put', 'item_id': design_id, 'contract_id': 'car_mover', 'uxtime': self.clock[0]},
            {'cmd_id': 2, 'command': 'put', 'item_id': mono_id, 'contract_id': 'monorail_maintenance', 'uxtime': self.clock[0]},
            {'cmd_id': 3, 'command': 'put', 'item_id': subway_id, 'contract_id': 'subway_weekend2', 'uxtime': self.clock[0]},
        )
        self.assertEqual(r_start["applied"][0]["duration_ms"], 60_000)
        self.assertEqual(r_start["applied"][0]["tier_index"], 0)
        self.assertEqual(r_start["applied"][1]["duration_ms"], 21_600_000)
        self.assertEqual(r_start["applied"][2]["duration_ms"], 32_400_000)

        # Advance 61s -> collect car_mover tier 0 -> car_mover_unlock1 persisted
        self.clock[0] += 61
        r_t0 = self._batch(pid,
            {'cmd_id': 4, 'command': 'pick', 'item_id': design_id, 'uxtime': self.clock[0]},
            {'cmd_id': 5, 'command': 'put', 'item_id': design_id, 'contract_id': 'car_mover', 'uxtime': self.clock[0]},
        )
        self.assertEqual(r_t0["applied"][0]["unlocked_items"], ["car_mover_unlock1"])
        self.assertIn("car_mover_unlock1", r_t0["city"]["profile"]["unlocked_items"])
        self.assertEqual(r_t0["applied"][1]["tier_index"], 1)
        self.assertEqual(r_t0["applied"][1]["duration_ms"], 7_200_000)

        # Advance past all contracts (32,400s) -> collect tier 1 research + monorail + subway extended contract
        self.clock[0] += 32_500
        coins_before = self.authority.repo.require_profile(pid)["coins"]
        r_done = self._batch(pid,
            {'cmd_id': 6, 'command': 'pick', 'item_id': design_id, 'uxtime': self.clock[0]},
            {'cmd_id': 7, 'command': 'pick', 'item_id': mono_id, 'uxtime': self.clock[0]},
            {'cmd_id': 8, 'command': 'pick', 'item_id': subway_id, 'uxtime': self.clock[0]},
        )
        self.assertEqual(r_done["applied"][0]["unlocked_items"], ["car_mover_unlock2"])
        self.assertEqual(r_done["applied"][1]["coins_gain"], 79_400)
        self.assertEqual(r_done["applied"][1]["exp_gain"], 240)
        self.assertEqual(r_done["applied"][2]["coins_gain"], 4_750)
        self.assertEqual(r_done["applied"][2]["exp_gain"], 14)
        self.assertEqual(r_done["city"]["profile"]["coins"], coins_before + 79_400 + 4_750)

        # Cold restart XML verifies unlocked_items persists cleanly
        self.authority.close()
        self.authority = self._open_authority()
        xml_root = ET.fromstring(city_to_xml(self.authority.get_city(pid), type_id_resolver=self.authority.type_id_for))
        unlocked_attr = xml_root.attrib.get("unlocked_items", "").split(",")
        self.assertIn("car_mover_unlock1", unlocked_attr)
        self.assertIn("car_mover_unlock2", unlocked_attr)

    def test_classic_factory_fill_contract_xml_serialization_and_pick_lifecycle(self) -> None:
        pid = "apk_classic_factory_xml"
        self._ensure_apk_profile(pid)
        with self.authority.repo.transaction():
            self.authority.repo.add_profile_rewards(pid, coins_delta=50_000)
            fac_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, fac_id, type_name='machine_shop_new', x=52, y=50, object_state='2', output_fill=0)
            plane_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(
                pid,
                plane_id,
                type_name="passenger_airplane1_stage1",
                x=70,
                y=70,
                object_state="2",
                input_fill="paint:2",
            )

        # Idle classic factory with stale output_fill=0 must NOT emit output_fill="0"
        idle_root = ET.fromstring(
            city_to_xml(
                self.authority.get_city(pid),
                type_id_resolver=self.authority.type_id_for,
                fill_contract_checker=self.authority.uses_fill_contract_attrs,
            )
        )
        fac_idle = idle_root.find(f"./field/machine_shop_new[@id='{fac_id}']")
        self.assertIsNotNone(fac_idle)
        self.assertNotIn("output_fill", fac_idle.attrib)
        self.assertNotIn("input_fill", fac_idle.attrib)

        # Start contracts on BOTH classic factory and complex plane
        self._batch(pid,
            {'cmd_id': 1, 'command': 'put', 'item_id': fac_id, 'klass': 'fresh_vegetables', 'uxtime': self.clock[0]},
            {'cmd_id': 2, 'command': 'put', 'item_id': plane_id, 'klass': 'air_walk1', 'uxtime': self.clock[0]},
        )
        working_root = ET.fromstring(
            city_to_xml(
                self.authority.get_city(pid),
                type_id_resolver=self.authority.type_id_for,
                fill_contract_checker=self.authority.uses_fill_contract_attrs,
            )
        )
        fac_work = working_root.find(f"./field/machine_shop_new[@id='{fac_id}']")
        self.assertIsNotNone(fac_work)
        self.assertEqual(fac_work.attrib["state"], "3")
        self.assertEqual(fac_work.attrib["input_fill"], "10501")
        self.assertEqual(fac_work.attrib["contract_input"], "10501")
        self.assertNotIn("output_fill", fac_work.attrib)

        # Complex plane keeps material input_fill untouched and uses contract_input only
        plane_work = working_root.find(f"./field/passenger_airplane1_stage1[@id='{plane_id}']")
        self.assertIsNotNone(plane_work)
        self.assertEqual(plane_work.attrib["state"], "3")
        self.assertEqual(plane_work.attrib["contract_input"], "10015679")
        self.assertEqual(plane_work.attrib["input_fill"], "paint:2")
        self.assertNotIn("output_fill", plane_work.attrib)

        # Advance clock past fresh_vegetables (180s) -> state='4' emits output_fill and omits input_fill
        self.clock[0] += 200
        ready_root = ET.fromstring(
            city_to_xml(
                self.authority.get_city(pid),
                type_id_resolver=self.authority.type_id_for,
                fill_contract_checker=self.authority.uses_fill_contract_attrs,
            )
        )
        fac_ready = ready_root.find(f"./field/machine_shop_new[@id='{fac_id}']")
        self.assertIsNotNone(fac_ready)
        self.assertEqual(fac_ready.attrib["state"], "4")
        self.assertEqual(fac_ready.attrib["output_fill"], "10501")
        self.assertEqual(fac_ready.attrib["contract_output"], "10501")
        self.assertNotIn("input_fill", fac_ready.attrib)

        # Pick clears state back to '2' and leaves output_fill=None (omitted from XML)
        coins_pre = self.authority.repo.require_profile(pid)["coins"]
        picked = self._cmd(pid, 3, 'pick', item_id=fac_id)
        self.assertEqual(picked["applied"][0]["status"], "picked_generic")
        self.assertEqual(picked["city"]["profile"]["coins"], coins_pre + 2200)
        done_root = ET.fromstring(
            city_to_xml(
                picked["city"],
                type_id_resolver=self.authority.type_id_for,
                fill_contract_checker=self.authority.uses_fill_contract_attrs,
            )
        )
        fac_done = done_root.find(f"./field/machine_shop_new[@id='{fac_id}']")
        self.assertEqual(fac_done.attrib["state"], "2")
        self.assertNotIn("output_fill", fac_done.attrib)
        self.assertNotIn("input_fill", fac_done.attrib)

    def test_general_contract_cancel_refund_rules_and_guards(self) -> None:
        pid = "general_contract_cancel_test"
        self.authority.ensure_profile(pid)
        cat = self.authority.catalog_registry.legacy_objects
        cat["test_carbon_fiber_contract"] = {
            "superclass": "contract_base",
            "type_id": 990011,
            "stage_length": 600_000,
            "action_rules": [
                {
                    "put": [{"item": "petroleum_res", "qty": -8}],
                    "cancel": [{"item": "coins", "qty": 1}],
                    "pick": [{"item": "coins", "qty": 500}],
                }
            ],
        }
        cat["test_coast_hotel_stage1"] = {
            "superclass": "coast_hotel_city_factory_base",
            "type_id": 990012,
        }
        with self.authority.repo.transaction():
            self.authority.repo.add_profile_rewards(pid, coins_delta=200_000)
            self.authority.repo.add_resource(pid, "petroleum_res", 20)
            self.authority.repo.add_unlocked_item(pid, "car_mover_unlock1")
            fac_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, fac_id, type_name="machine_shop_new", x=52, y=50, object_state="2")
            plane_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, plane_id, type_name="passenger_airplane1_stage1", x=60, y=50, object_state="2")
            mono_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, mono_id, type_name="north_station_final", x=64, y=50, object_state="2")
            sub_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, sub_id, type_name="subway_train_a_stage1", x=68, y=50, object_state="2")
            design_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, design_id, type_name="bus_design_department_stage2", x=72, y=50, object_state="2")
            hotel_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(
                pid, hotel_id, type_name="test_coast_hotel_stage1", x=76, y=50, object_state="3",
                contract_id="fresh_vegetables", process_end_ms=(self.clock[0] + 180) * 1000,
            )

        # Start classic factory, old plane, monorail, subway, and tier-1 research contracts
        start = self._batch(
            pid,
            {"cmd_id": 1, "command": "put", "item_id": fac_id, "klass": "fresh_vegetables", "uxtime": self.clock[0]},
            {"cmd_id": 2, "command": "put_contract", "item_id": plane_id, "klass": "air_walk1", "route": "city_a,city_b", "uxtime": self.clock[0]},
            {"cmd_id": 3, "command": "put", "item_id": mono_id, "contract_id": "monorail_maintenance", "uxtime": self.clock[0]},
            {"cmd_id": 4, "command": "put", "item_id": sub_id, "contract_id": "subway_weekend2", "uxtime": self.clock[0]},
            {"cmd_id": 5, "command": "put", "item_id": design_id, "contract_id": "car_mover", "uxtime": self.clock[0]},
        )
        self.assertEqual(start["applied"][4]["tier_index"], 1)

        # Cancel all five: each refunds 50% of its active cost_coins and resets to state='2'
        coins_before = self.authority.repo.require_profile(pid)["coins"]
        canceled = self._batch(
            pid,
            {"cmd_id": 6, "command": "cancel", "item_id": fac_id, "uxtime": self.clock[0]},
            {"cmd_id": 7, "command": "cancel", "item_id": plane_id, "uxtime": self.clock[0]},
            {"cmd_id": 8, "command": "cancel", "item_id": mono_id, "uxtime": self.clock[0]},
            {"cmd_id": 9, "command": "cancel", "item_id": sub_id, "uxtime": self.clock[0]},
            {"cmd_id": 10, "command": "cancel", "item_id": design_id, "uxtime": self.clock[0]},
        )
        expected_refunds = [
            ("fresh_vegetables", 600),
            ("air_walk1", 1500),
            ("monorail_maintenance", 9150),
            ("subway_weekend2", 925),
            ("car_mover", 10_000),
        ]
        for idx, (exp_cid, exp_refund) in enumerate(expected_refunds):
            self.assertEqual(canceled["applied"][idx]["status"], "contract_canceled")
            self.assertEqual(canceled["applied"][idx]["contract_id"], exp_cid)
            self.assertEqual(canceled["applied"][idx]["refund_coins"], exp_refund)
        self.assertFalse(canceled["needs_resync"])
        self.assertEqual(
            canceled["city"]["profile"]["coins"],
            coins_before + sum(r for _, r in expected_refunds),
        )
        objs_by_id = {o["object_id"]: o for o in canceled["city"]["objects"]}
        for oid in (fac_id, plane_id, mono_id, sub_id, design_id):
            self.assertEqual(objs_by_id[oid]["state"], "2")
            self.assertIsNone(objs_by_id[oid]["contract_id"])
            self.assertEqual(objs_by_id[oid]["extra_attrs"], {})
        xml_after = ET.fromstring(
            city_to_xml(
                canceled["city"],
                type_id_resolver=self.authority.type_id_for,
                fill_contract_checker=self.authority.uses_fill_contract_attrs,
            )
        )
        fac_elem = xml_after.find(f"./field/machine_shop_new[@id='{fac_id}']")
        self.assertIsNotNone(fac_elem)
        self.assertEqual(fac_elem.attrib["state"], "2")
        self.assertNotIn("input_fill", fac_elem.attrib)
        self.assertNotIn("contract_input", fac_elem.attrib)

        # Explicit action_rules["cancel"] overrides 50% and does NOT refund consumed resources
        coins_pre_cf = self.authority.repo.require_profile(pid)["coins"]
        res_cf = self._batch(
            pid,
            {"cmd_id": 11, "command": "put", "item_id": fac_id, "klass": "test_carbon_fiber_contract", "uxtime": self.clock[0]},
            {"cmd_id": 12, "command": "cancel", "item_id": fac_id, "uxtime": self.clock[0]},
        )
        self.assertEqual(res_cf["applied"][1]["status"], "contract_canceled")
        self.assertEqual(res_cf["applied"][1]["refund_coins"], 1)
        self.assertEqual(res_cf["city"]["profile"]["coins"], coins_pre_cf + 1)
        self.assertEqual(self.authority.repo.get_resource(pid, "petroleum_res"), 12)

        # Guards: idle, coast_hotel (non-cancelable), wrong room, and already-settled contracts reject
        r_guards = self._batch(
            pid,
            {"cmd_id": 13, "command": "cancel", "item_id": fac_id, "uxtime": self.clock[0]},
            {"cmd_id": 14, "command": "cancel", "item_id": hotel_id, "uxtime": self.clock[0]},
            {"cmd_id": 15, "command": "put", "item_id": fac_id, "klass": "fresh_vegetables", "uxtime": self.clock[0]},
            {"cmd_id": 16, "command": "cancel", "item_id": fac_id, "room_id": 1, "uxtime": self.clock[0]},
        )
        self.assertEqual(r_guards["applied"][0]["status"], "rejected_inactive_contract")
        self.assertEqual(r_guards["applied"][1]["status"], "rejected_non_cancelable")
        self.assertEqual(r_guards["applied"][3]["status"], "object_not_found")
        self.assertTrue(r_guards["needs_resync"])
        self.clock[0] += 200
        r_settled = self._cmd(pid, 17, "cancel", item_id=fac_id)
        self.assertEqual(r_settled["applied"][0]["status"], "rejected_inactive_contract")
        self.assertTrue(r_settled["needs_resync"])

    def test_legacy_unsupported_object_save_migration_and_honeycomb_house_pick(self) -> None:
        profile_id = "apk_legacy_migrate_test"
        self.authority.ensure_profile(profile_id)
        with self.authority.repo.transaction():
            # Seed legacy post-4.07 objects like an existing pre-fix save
            self.authority.repo.upsert_object(profile_id, '8645306', type_name='craft_materials_shed_stage1', x=27, y=71, room_id=0)
            self.authority.repo.upsert_object(profile_id, '8645307', type_name='hpc_hydroelectric_buildsite', x=25, y=48, room_id=0)
            self.authority.repo.upsert_object(profile_id, '8645308', type_name='water_sys_buildsite', x=34, y=48, room_id=0)
            self.authority.repo.upsert_object(profile_id, '8645309', type_name='train_platform', x=40, y=91, room_id=0)
            self.authority.repo.upsert_object(
                profile_id, "8645310", type_name="apartments_honeycomb_stage1", x=42, y=50, room_id=0, object_state="2"
            )

        # Register honeycomb in test authority catalog as residential_building_base with house defaults
        self.authority.catalog_registry.legacy_objects["apartments_honeycomb_stage1"] = {
            "superclass": "residential_building_base",
            "type_id": 10200182,
            "stage_length": 3600000,
            "population_increase": 150,
            "cost_sell_game": 155,
        }
        self.assertTrue(self.authority.catalog_registry.is_house("apartments_honeycomb_stage1"))

        # Re-opening profile triggers automatic idempotent migration
        city = self.authority.ensure_profile(profile_id)
        by_id = {o["object_id"]: o for o in city["objects"]}
        self.assertNotIn("8645306", by_id)  # craft_materials_shed_stage1 removed
        self.assertNotIn("8645309", by_id)  # train_platform removed
        self.assertEqual(by_id["8645307"]["type_name"], "hps_buildsite")
        self.assertEqual((by_id["8645307"]["x"], by_id["8645307"]["y"]), (25, 48))
        self.assertEqual(by_id["8645308"]["type_name"], "water_system_buildsite")
        self.assertEqual((by_id["8645308"]["x"], by_id["8645308"]["y"]), (36, 47))
        # Placed honeycomb apartment is preserved!
        self.assertEqual(by_id["8645310"]["type_name"], "apartments_honeycomb_stage1")

        # Duplicate migration safety: if hpc_hydroelectric_buildsite reappears while hps_buildsite exists, delete duplicate
        with self.authority.repo.transaction():
            self.authority.repo.upsert_object(profile_id, '8645999', type_name='hpc_hydroelectric_buildsite', x=25, y=48, room_id=0)
            mig = self.authority.repo.migrate_legacy_unsupported_objects(profile_id)
        self.assertEqual(mig, {"migrated": 0, "removed": 1})
        self.assertIsNone(self.authority.repo.get_object(profile_id, "8645999"))
        self.assertIsNotNone(self.authority.repo.get_object(profile_id, "8645307"))

        # Honeycomb apartment works as a normal timed house_base on pick!
        pop_before = int(self.authority.get_city(profile_id)["profile"]["population"])
        res = self._cmd(profile_id, '1', 'pick', item_id='8645310', room_id='0')
        self.assertEqual(res["applied"][0]["status"], "picked")
        city_after = self.authority.get_city(profile_id)
        self.assertEqual(int(city_after["profile"]["population"]), pop_before + 150)
        hc_after = next(o for o in city_after["objects"] if o["object_id"] == "8645310")
        self.assertEqual(hc_after["state"], "3")
        self.assertGreater(int(hc_after["remaining_ms"]), 3500000)

        # Direct gift-to-buildsite attachment (`apply_gift` with gift_id + item_id) attaches
        # materials and auto-upgrades `hps_buildsite` -> `hps_hydroelectric5` in SQLite!
        self.authority.catalog_registry.legacy_objects["hps_buildsite"] = {
            "superclass": "hps_buildsite_terrain_base",
            "type_id": 10708,
            "produce": "hps_hydroelectric5",
            "materials": {"blueprint": 1, "rebar": 1, "concrete_truck": 1},
        }
        self.authority.catalog_registry.legacy_objects["hps_hydroelectric5"] = {
            "superclass": "hps_buildsite_terrain_base",
            "type_id": 10718,
            "produce": "hps_hydroelectric6",
            "build_exp": 86,
            "max_population_increase": 55800,
            "materials": {"blueprint": 5, "rebar": 6, "concrete_truck": 6},
        }
        with self.authority.repo.transaction():
            g1 = self.authority.repo.add_gift(profile_id, "npc_01", "blueprint", 1, created_at=self.clock[0])
            g2 = self.authority.repo.add_gift(profile_id, "npc_02", "rebar", 1, created_at=self.clock[0])
            g3 = self.authority.repo.add_gift(profile_id, "npc_03", "concrete_truck", 1, created_at=self.clock[0])
        res_gift = self._batch(profile_id,
            {'command': 'apply_gift', 'cmd_id': '2', 'item_id': '8645307', 'gift_id': str(g1), 'klass': 'blueprint', 'room_id': '0'},
            {'command': 'apply_gift', 'cmd_id': '3', 'item_id': '8645307', 'gift_id': str(g2), 'klass': 'rebar', 'room_id': '0'},
            {'command': 'apply_gift', 'cmd_id': '4', 'item_id': '8645307', 'gift_id': str(g3), 'klass': 'concrete_truck', 'room_id': '0'},
        )
        self.assertEqual(res_gift["applied"][0]["status"], "material_applied")
        self.assertEqual(res_gift["applied"][1]["status"], "material_applied")
        self.assertEqual(res_gift["applied"][2]["status"], "upgraded")
        dam_after = self.authority.repo.get_object(profile_id, "8645307")
        assert dam_after is not None
        self.assertEqual(dam_after["type_name"], "hps_hydroelectric5")
        self.assertIsNone(dam_after["input_fill"])

    def test_quest_persistence_xml_serialization_rewards_order_settings_and_level_up(self) -> None:
        from megapolis_local_service.domain import LocalAuthority

        quests_yml = self.root / "mini_city_quests_407.yml"
        quests_yml.write_text(
            "badge_friend_count_4:\n"
            "  id: 10004\n"
            "  reward:\n"
            "    complete:\n"
            "    - roll: 0\n"
            "      items:\n"
            "      - exp: {min_quantity: 1200}\n"
            "      - population: {min_quantity: 170}\n"
            "      - tube: {min_quantity: 3}\n"
            "quest20998:\n"
            "  id: 20998\n"
            "  reward:\n"
            "    complete:\n"
            "    - roll: 0\n"
            "      items:\n"
            "      - unlock_for_badge_tour_isl_exp: {min_quantity: 1}\n"
            "quest20216:\n"
            "  id: 20216\n"
            "  reward:\n"
            "    complete:\n"
            "    - roll: 0\n"
            "      items:\n"
            "      - exp: {min_quantity: 150}\n"
            "      - coins: {min_quantity: 2500}\n",
            encoding="utf-8",
        )
        auth = LocalAuthority(
            self.root / "quest_persist.db",
            self.root / "quest_profiles",
            clock_source=lambda: self.clock[0],
            default_city_template=self.authority.default_city_template,
            city_quests_path=quests_yml,
        )
        try:
            pid = "apk_quest_persist_test"
            start = auth.open_legacy_session(pid)
            start_coins = int(start["profile"]["coins"])
            start_gold = int(start["profile"]["gold"])
            start_exp = int(start["profile"]["exp"])
            start_pop = int(start["profile"]["population"])

            # Accept, track counters, complete 10004 (+1200 exp -> Lv.5 at 930, next Lv.6 at 1370)
            # and 20998 (unlock), set sidebar order, level up, and save settings.
            res = auth.apply_legacy_batch(
                pid,
                [
                    {"cmd_id": 1, "command": "quest_list_accept", "ids": "10004,20998,20216", "uxtime": self.clock[0]},
                    {"cmd_id": 2, "command": "quest_inc_counter", "quest_id": "20216", "counter": "1", "count": "3", "uxtime": self.clock[0]},
                    {"cmd_id": 3, "command": "quest_complete", "quest_id": "10004", "expired": "0", "uxtime": self.clock[0]},
                    {"cmd_id": 4, "command": "quest_complete", "quest_id": "20998", "expired": "0", "uxtime": self.clock[0]},
                    # Native client sends 4 level_up commands for Lv.1 -> Lv.2 -> Lv.3 -> Lv.4 -> Lv.5
                    {"cmd_id": 5, "command": "level_up", "uxtime": self.clock[0]},
                    {"cmd_id": 6, "command": "level_up", "uxtime": self.clock[0]},
                    {"cmd_id": 7, "command": "level_up", "uxtime": self.clock[0]},
                    {"cmd_id": 8, "command": "level_up", "uxtime": self.clock[0]},
                    {"cmd_id": 9, "command": "set_quest_order", "order": "20216:4,10004:1", "uxtime": self.clock[0]},
                    {
                        "cmd_id": 10,
                        "command": "save_settings",
                        "settings": '{"m_next_level_checker_@_last_level_test":5}',
                        "uxtime": self.clock[0],
                    },
                ],
            )
            self.assertEqual(res["applied"][2]["status"], "quest_completed")
            self.assertEqual(res["applied"][8]["status"], "quest_order_saved")
            city = res["city"]
            prof = city["profile"]
            self.assertEqual(prof["exp"], start_exp + 1200)
            # Must land cleanly on Lv.5 (NOT double-leveled to Lv.9!)
            self.assertEqual(prof["level"], 5)
            self.assertEqual(prof["current_level_exp"], 930)
            self.assertEqual(prof["next_level_exp"], 1370)
            # Level-up rewards for Lv.2+Lv.3+Lv.4+Lv.5 = (2+3+4+5)*1000 = 14000 coins & +4 gold
            self.assertEqual(prof["coins"], start_coins + 14000)
            self.assertEqual(prof["gold"], start_gold + 4)
            self.assertEqual(prof["population"], start_pop + 170)
            self.assertEqual(city["inventory"].get("tube"), 3)
            self.assertIn("unlock_for_badge_tour_isl_exp", prof["unlocked_items"])

            # Re-sending quest_list_accept and quest_complete on a new session MUST be strictly idempotent!
            auth.open_legacy_session(pid)
            dup = auth.apply_legacy_batch(pid, [
                {'cmd_id': 1, 'command': 'quest_list_accept', 'ids': '10004,20998', 'uxtime': self.clock[0]},
                {'cmd_id': 2, 'command': 'quest_complete', 'quest_id': '10004', 'expired': '0', 'uxtime': self.clock[0]},
            ])
            self.assertEqual(dup["applied"][1]["status"], "quest_already_completed")
            self.assertEqual(dup["city"]["profile"]["exp"], start_exp + 1200)
            self.assertEqual(dup["city"]["inventory"].get("tube"), 3)

            # Verify `<quests><quest .../></quests>` AND `<country settings="...">` in BOTH XML paths!
            reloaded = auth.open_legacy_session(pid)
            for tpl in (self.authority.default_city_template, None):
                xml_str = city_to_xml(reloaded, tpl)
                root = ET.fromstring(xml_str)
                self.assertEqual(root.attrib.get("level"), "5")
                self.assertEqual(root.attrib.get("exp"), str(start_exp + 1200))
                self.assertIn('"m_next_level_checker_@_last_level_test":5', root.attrib.get("settings") or "")
                quests_node = root.find("quests")
                self.assertIsNotNone(quests_node)
                q_by_id = {elem.attrib["id"]: elem.attrib for elem in quests_node.findall("quest")}
                self.assertEqual(q_by_id["10004"].get("completed"), "1")
                self.assertTrue(int(q_by_id["10004"].get("completed_at") or "0") > 0)
                self.assertEqual(q_by_id["10004"].get("order"), "1")
                self.assertEqual(q_by_id["20998"].get("completed"), "1")
                self.assertNotIn("completed", q_by_id["20216"])
                self.assertEqual(q_by_id["20216"].get("counters"), "0,3")
                self.assertEqual(q_by_id["20216"].get("order"), "4")
        finally:
            auth.close()

    def test_room0_endgame_trains_regional_station_hire_bot_and_resources(self) -> None:
        """Train Station passive accrual -> trains_passengers -> Regional & Global Trains + hire_bot."""
        pid = "apk_room0_trains"
        self.authority.ensure_profile(pid)
        with self.authority.repo.transaction():
            self.authority.repo.add_profile_rewards(pid, coins_delta=500_000, gold_delta=20)
            st_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, st_id, type_name='train_station_stage1', x=5, y=76, object_state='2')

        # First sync initializes last_pick_time; advance 1 hour -> regional station accrues coins & passengers
        initial = ET.fromstring(city_to_xml(self.authority.open_legacy_session(pid)))
        initial_fleet = json.loads(initial.attrib["train"])
        self.assertEqual(initial_fleet["items"][st_id], {"list": {}})
        self.assertEqual(initial_fleet["id_seq"], 0)
        self.clock[0] += 3600
        city_acc = self.authority.get_city(pid)
        st_obj = next(o for o in city_acc["objects"] if o["object_id"] == st_id)
        self.assertGreater(int(st_obj["extra_attrs"].get("passenger_left", "0")), 0)
        self.assertGreater(int(st_obj["extra_attrs"].get("coins_left", "0")), 0)

        r_pick_st = self._cmd(pid, 1, 'pick', item_id=st_id)
        self.assertEqual(r_pick_st["applied"][0]["status"], "regional_station_picked")
        pax_after_st = r_pick_st["city"]["resources"].get("trains_passengers", 0)
        self.assertGreater(pax_after_st, 0)

        # Create default regional train (train_transport0), assign regional_route, hire_bot, send, pick
        r_tr = self._batch(pid,
            {'cmd_id': 2, 'command': 'create_bus', 'item_id': st_id, 'uxtime': self.clock[0]},
            {'cmd_id': 3, 'command': 'regional_route', 'item_id': st_id, 'object_id': '1', 'route': 'station_a,station_b', 'uxtime': self.clock[0]},
            {'cmd_id': 4, 'command': 'hire_bot', 'item_id': st_id, 'object_id': '1', 'position': '0', 'uxtime': self.clock[0]},
            {'cmd_id': 5, 'command': 'send_bus', 'item_id': st_id, 'object_id': '1', 'uxtime': self.clock[0]},
        )
        self.assertEqual(r_tr["applied"][0]["type_name"], "train_transport0")
        self.assertEqual(r_tr["applied"][0]["vehicle_id"], initial_fleet["id_seq"] + 1)
        self.assertEqual(r_tr["applied"][0]["spent_coins"], 30_000)
        self.assertEqual(r_tr["city"]["profile"]["exp"], r_pick_st["city"]["profile"]["exp"] + 100)
        self.assertEqual(r_tr["applied"][1]["status"], "route_updated")
        self.assertEqual(r_tr["applied"][2]["status"], "bot_hired")
        self.assertEqual(r_tr["applied"][3]["status"], "bus_sent")

        # Advance 400s (2 stops * 180s = 360s) -> collect regional train -> earns coins + trains_passengers
        self.clock[0] += 400
        r_pick_tr = self._cmd(pid, 6, 'pick_bus', item_id=st_id, object_id='1')
        self.assertEqual(r_pick_tr["applied"][0]["status"], "bus_picked")
        self.assertEqual(r_pick_tr["applied"][0]["resource_gains"].get("trains_passengers"), 30)

        # Create global train (`train_transport10`, needs 50 trains_passengers per stop)
        r_gl = self._batch(pid,
            {'cmd_id': 7, 'command': 'create_bus', 'item_id': st_id, 'klass': 'train_transport10', 'uxtime': self.clock[0]},
            {'cmd_id': 8, 'command': 'route_bus', 'item_id': st_id, 'object_id': '2', 'route': '900001', 'uxtime': self.clock[0]},
            {'cmd_id': 9, 'command': 'send_bus', 'item_id': st_id, 'object_id': '2', 'uxtime': self.clock[0]},
        )
        self.assertEqual(r_gl["applied"][2]["status"], "bus_sent")
        pax_after_gl = r_gl["city"]["resources"]["trains_passengers"]
        self.assertEqual(pax_after_gl, pax_after_st + 30 - 50)

        # Cold restart XML verifies `<country trains_passengers="..."/>` and `train` JSON persist
        self.authority.close()
        self.authority = self._open_authority()
        xml_root = ET.fromstring(city_to_xml(self.authority.get_city(pid), type_id_resolver=self.authority.type_id_for))
        self.assertEqual(int(xml_root.attrib.get("trains_passengers", "0")), pax_after_gl)
        self.assertEqual(json.loads(xml_root.attrib["train"])["id_seq"], 2)

    def test_vehicle_buy_all_uses_current_stage_and_client_vehicle_id(self) -> None:
        pid = "apk_train_buy_all"
        self.authority.ensure_profile(pid)
        with self.authority.repo.transaction():
            self.authority.repo.add_profile_rewards(pid, coins_delta=50_000, gold_delta=100)
            station = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, station, type_name='train_station_stage1', x=5, y=76, object_state='2')
        root = ET.fromstring(city_to_xml(self.authority.open_legacy_session(pid)))
        client_id = json.loads(root.attrib["train"])["id_seq"] + 1
        result = self._batch(pid,
            {'cmd_id': 1, 'command': 'create_bus', 'item_id': station, 'bus_item_id': '710010'},
            {'cmd_id': 2, 'command': 'buy_all_items', 'item_id': station, 'object_id': str(client_id), 'klass': 'train_transport0'},
            {'cmd_id': 3, 'command': 'buy_all_items', 'item_id': station, 'object_id': str(client_id), 'klass': 'train_transport10'},
            {'cmd_id': 4, 'command': 'buy_all_items', 'item_id': station, 'object_id': str(client_id + 1), 'klass': 'train_transport0'},
        )
        created, bought, wrong_stage, missing = result["applied"]
        self.assertEqual(created["vehicle_id"], client_id)
        self.assertEqual(bought["status"], "vehicle_materials_bought")
        self.assertEqual(bought["materials"], {"driver": 1})
        self.assertEqual(wrong_stage["status"], "rejected_stage_mismatch")
        self.assertEqual(missing["status"], "vehicle_not_found")

    def test_railway_event_starts_at_level_24_and_survives_reload(self) -> None:
        repo = self.authority.repo
        for pid in ("apk_railway_level_up", "apk_railway_existing"):
            self.authority.ensure_profile(pid)
        with repo.transaction() as conn:
            conn.execute("UPDATE profiles SET level = 23, rewarded_level = 23 WHERE profile_id = 'apk_railway_level_up'")
            conn.execute("UPDATE profiles SET level = 31 WHERE profile_id = 'apk_railway_existing'")

        pid = "apk_railway_level_up"
        self.assertIsNone(ET.fromstring(city_to_xml(self.authority.open_legacy_session(pid))).find("./quests/quest[@id='73000']"))
        level_up = self._cmd(pid, 1, 'level_up')
        self.assertTrue(level_up["field_sync_required"])
        self.assertEqual(level_up["city"]["quests"][0]["quest_id"], "73000")

        existing = "apk_railway_existing"
        started = self.authority.open_legacy_session(existing)["quests"][0]
        self.assertEqual((started["quest_id"], started["status"]), ("73000", "active"))
        self.clock[0] += 100
        self.assertEqual(self.authority.open_legacy_session(existing)["quests"], [started])
        with repo.transaction():
            repo.complete_quest(existing, "73000", self.clock[0])
        self.assertEqual(self.authority.open_legacy_session(existing)["quests"][0]["status"], "completed")

    def test_international_station_capacity_follows_the_saved_stage(self) -> None:
        pid = "apk_international_station"
        self.authority.ensure_profile(pid)
        first = "train_station_global_v2_stage1"
        second = "train_station_global_v2_stage2"
        for name, action, capacity in ((first, "create", 6500), (second, "on_replace", 16500)):
            self.authority.legacy_catalog[name] = {
                "superclass": "train_station_global_terrain_base", "transport_type": "train",
                "action_rules": [{action: [{"item": "trains_passengers_capacity", "qty": capacity}]}],
            }
        self.authority.legacy_catalog[first].update(materials={"brick": 1}, produce=second)

        repo = self.authority.repo
        with repo.transaction():
            station = repo.allocate_object_id(pid)
            repo.upsert_object(pid, station, type_name=first, x=-5, y=75)
        before = ET.fromstring(city_to_xml(self.authority.open_legacy_session(pid)))
        self.assertEqual(before.get("trains_passengers_capacity"), "6500")
        result = self._cmd(pid, 1, 'buy_all_materials', item_id=station, klass=first)
        self.assertEqual(result["applied"][0]["upgrade"]["to_type"], second)
        after = ET.fromstring(city_to_xml(self.authority.open_legacy_session(pid)))
        self.assertEqual(after.get("trains_passengers_capacity"), "16500")
        self.assertEqual(json.loads(after.attrib["train"])["items"][station], {"list": {}})

    def test_international_train_dispatch_persists_one_trip_cost_and_timer(self) -> None:
        pid = "apk_international_dispatch"
        self.authority.ensure_profile(pid)
        station_type = "train_station_global_stage7"
        vehicle_type = "train_transport14"
        catalog = self.root / "international-trains.json"
        catalog.write_text(json.dumps({
            "objects": {
                station_type: {"superclass": "train_station_global_terrain_base", "transport_type": "train"},
                vehicle_type: {
                    "superclass": "train_transport_base", "vehicle_mode": "global",
                    "stage_length": 21_600_000, "max_route_points": 14,
                    "action_rules": [{
                        "send_train": [{"item": "trains_passengers", "qty": -14_000}],
                        "pick": [{"item": "coins", "qty": 12_000}],
                    }],
                },
            }
        }), encoding="utf-8")

        def open_authority() -> LocalAuthority:
            return LocalAuthority(
                self.db_path, self.root / "profiles", self.catalog, legacy_catalog_path=catalog,
                clock_source=lambda: self.clock[0], default_city_template=self.template,
            )

        self.authority.close()
        self.authority = open_authority()
        repo = self.authority.repo
        with repo.transaction():
            station = repo.allocate_object_id(pid)
            repo.upsert_object(pid, station, type_name=station_type, x=-5, y=75, object_state="2")
            for vehicle_id in (3, 4):
                repo.insert_transport_vehicle(
                    pid, "train", station, type_name=vehicle_type, item_id=10_060_171,
                    vehicle_id=vehicle_id, total_time=21_600,
                )
            repo.add_resource(pid, "trains_passengers", 22_251)
        self.authority.open_legacy_session(pid)
        route = ",".join(str(900001 + i) for i in range(14))
        self.authority.apply_gateway_legacy_batch(pid, [
            {"cmd_id": 1, "command": "bus_route", "item_id": station, "object_id": "3", "route": route},
            {"cmd_id": 2, "command": "bus_route", "item_id": station, "object_id": "4", "route": route},
        ])
        send = {"cmd_id": 3, "command": "send_bus", "item_id": station, "object_id": "3"}
        result = self.authority.apply_gateway_legacy_batch(pid, [send])
        self.assertEqual(result["applied"][0]["status"], "bus_sent")
        self.assertFalse(result["needs_resync"])
        self.authority.apply_gateway_legacy_batch(pid, [send])
        rejected = self.authority.apply_gateway_legacy_batch(pid, [{**send, "cmd_id": 4, "object_id": "4"}])
        self.assertEqual(rejected["applied"][0]["status"], "rejected_not_enough_resource")
        self.assertEqual(rejected["applied"][0]["required"], 14_000)

        self.authority.close()
        self.authority = open_authority()
        self.clock[0] += 60
        city = self.authority.open_legacy_session(pid)
        country = ET.fromstring(city_to_xml(city))
        self.assertEqual(country.get("trains_passengers"), "8251")
        fleet = json.loads(country.attrib["train"])["items"][station]["list"]
        self.assertEqual((fleet["3"]["state"], fleet["3"]["race"], fleet["4"]["state"]), (1, 1, 0))
        self.assertEqual(fleet["3"]["total_time"], 21_600)
        self.assertEqual(fleet["3"]["process_end"], 21_540)
        self.assertEqual([stop["id"] for stop in fleet["3"]["route"]], route.split(","))

        self.clock[0] += 21_540
        picked = self.authority.apply_gateway_legacy_batch(pid, [
            {"cmd_id": 1, "command": "pick_bus", "item_id": station, "object_id": "3"},
        ])
        self.assertEqual(picked["applied"][0]["status"], "bus_picked")
        self.assertEqual(picked["applied"][0]["coins_gain"], 168_000)

    def test_railway_route_accrues_and_collects_busan_stock(self) -> None:
        pid = "apk_railway_route"
        self.authority.ensure_profile(pid)
        repo = self.authority.repo
        busan = "train_station_busan_v2_stage4"
        terminal = "train_station_global_v2_stage1"
        self.authority.legacy_catalog[busan] = {
            "superclass": "train_station_x_buildsite_base", "transport_type": "train",
            "railway_station_tag": "busan_station",
            "railway_passenger_capacity": 2200, "railway_passenger_rate_limit": 0.1259765625,
            "railway_coins_capacity": 44000, "railway_coins_rate_limit": 2.51953125,
        }
        self.authority.legacy_catalog[terminal] = {'action_rules': [{'create': [{'item': 'trains_passengers_capacity', 'qty': 6500}]}]}
        self.authority.legacy_catalog["train_transport2"] = {
            "superclass": "train_transport_base", "vehicle_mode": "regional",
            "railway_passenger_rate": 0.03125, "railway_coins_rate": 0.625,
        }
        with repo.transaction():
            station = repo.allocate_object_id(pid)
            repo.upsert_object(pid, station, type_name=busan, x=87, y=74)
            repo.upsert_object(pid, repo.allocate_object_id(pid), type_name=terminal, x=-5, y=75)
            repo.insert_transport_vehicle(pid, "train", "central", type_name="train_transport2", item_id=71042)
            repo.add_resource(pid, "trains_passengers", 6499)

        started = ET.fromstring(city_to_xml(self.authority.open_legacy_session(pid)))
        self.assertEqual(started.find(f"./field/{busan}").get("last_pick_time"), str(self.clock[0]))
        self.clock[0] += 3600
        route = {"command": "transport_route", "item_id": "central", "object_id": 1}
        self.authority.apply_legacy_batch(pid, [{**route, 'cmd_id': 1, 'route': 'central_station,busan_station'}])
        self.clock[0] += 120
        self.authority.apply_legacy_batch(pid, [{**route, "cmd_id": 2, "route": ""}])
        self.clock[0] += 3600
        state = self.authority.get_city(pid)
        stock = next(obj["extra_attrs"] for obj in state["objects"] if obj["object_id"] == station)
        self.assertEqual((stock["passenger_left"], stock["coins_left"]), ("4", "75"))

        pick = {"cmd_id": 3, "command": "pick", "item_id": station, "passengers": 4, "coins": 75}
        collected = self.authority.apply_legacy_batch(pid, [pick])["applied"][0]
        self.assertEqual((collected["passengers_gain"], collected["coins_gain"]), (1, 18))
        self.assertEqual(self.authority.apply_legacy_batch(pid, [pick])["skipped"], [3])
        reloaded = ET.fromstring(city_to_xml(self.authority.open_legacy_session(pid)))
        self.assertEqual(reloaded.get("trains_passengers"), "6500")
        self.assertEqual(reloaded.find(f"./field/{busan}").get("passenger_left"), "3")
        self.assertEqual(reloaded.find(f"./field/{busan}").get("coins_left"), "57")

    def test_railway_offline_stock_uses_collection_bonuses_at_each_stage(self) -> None:
        pid = "apk_railway_bonuses"
        busan = "train_station_busan_v2_stage4"
        unity = "train_station_megapolis_unity_stage2"
        management = "railway_station_management_stage3"
        upgraded = "railway_station_management_stage4"
        station = {
            "superclass": "train_station_x_buildsite_base", "transport_type": "train",
            "railway_coins_capacity": 44000, "railway_passenger_capacity": 2200,
        }
        catalog = self.root / "railway.json"
        catalog.write_text(json.dumps({"objects": {
            busan: {
                **station, "railway_station_tag": "busan_station",
                "railway_coins_rate_limit": 2.51953125, "railway_passenger_rate_limit": 0.1259765625,
            },
            unity: {
                **station, "railway_station_tag": "station_megapolis_unity",
                "railway_coins_rate_limit": 1.25, "railway_passenger_rate_limit": 0.0625,
            },
            management: {
                "superclass": "railway_up_base", "produce": upgraded, "materials": {"brick": 1},
                "railway_productivity": {"coins": 0.0341796875, "passenger": 0.001708984375},
            },
            upgraded: {
                "superclass": "railway_up_base",
                "railway_productivity": {"coins": 0.0537109375, "passenger": 0.002685546875},
            },
            "railway_train_management_stage2": {
                "superclass": "railway_up_base",
                "railway_productivity_limit": {"coins": 0.15625, "passenger": 0.0078125},
            },
            "train_transport13": {
                "superclass": "train_transport_base", "vehicle_mode": "regional",
                "railway_coins_rate": 0.83984375, "railway_passenger_rate": 0.0419921875,
            },
            "train_station_global_v2_stage1": {
                "action_rules": [{"create": [{"item": "trains_passengers_capacity", "qty": 6500}]}],
            },
        }}), encoding="utf-8")

        def restart() -> None:
            self.authority.close()
            self.authority = LocalAuthority(
                self.db_path, self.root / "profiles", self.catalog,
                clock_source=lambda: self.clock[0], default_city_template=self.template,
                legacy_catalog_path=catalog,
            )

        restart()
        self.authority.ensure_profile(pid)
        repo = self.authority.repo
        with repo.transaction():
            busan_id = repo.allocate_object_id(pid)
            unity_id = repo.allocate_object_id(pid)
            management_id = repo.allocate_object_id(pid)
            for object_id, name, x in (
                (busan_id, busan, 10), (unity_id, unity, 20), (management_id, management, 30),
                (repo.allocate_object_id(pid), "railway_train_management_stage2", 40),
                (repo.allocate_object_id(pid), "train_station_global_v2_stage1", 50),
            ):
                repo.upsert_object(pid, object_id, type_name=name, x=x, y=50)
            for _ in range(2):
                repo.insert_transport_vehicle(
                    pid, "train", "central", type_name="train_transport13", item_id=10060170,
                    route=["central_station", "busan_station", "station_megapolis_unity"],
                )
        self.authority.open_legacy_session(pid)
        self.clock[0] += 512
        upgrade = self._cmd(pid, 1, 'buy_all_materials', item_id=management_id)
        self.assertEqual(upgrade["applied"][0]["upgrade"]["to_type"], upgraded)

        # No gateway requests while the game is closed. Reopen the same database.
        self.clock[0] += 512
        restart()
        city = self.authority.open_legacy_session(pid, room_id=0)
        wire = ET.fromstring(city_to_xml(city))
        self.assertEqual(wire.find(f"field/*[@id='{busan_id}']").get("coins_left"), "895")
        self.assertEqual(wire.find(f"field/*[@id='{unity_id}']").get("coins_left"), "720")
        result = self._batch(pid,
            {'cmd_id': 1, 'command': 'pick', 'item_id': busan_id, 'coins': 1810, 'passengers': 91},
            {'cmd_id': 2, 'command': 'pick', 'item_id': unity_id, 'coins': 1440, 'passengers': 72},
        )
        self.assertEqual([(pick['coins_gain'], pick['passengers_gain']) for pick in result['applied']], [(1810, 91), (1440, 72)])

    def test_beltway_foundations_clear_legacy_revenue_and_still_upgrade(self) -> None:
        pid = "apk_beltway_foundations"
        self.authority.ensure_profile(pid)
        stage = "beltway_ring_stage1"
        stale_attrs = {
            "coins_left": "150000",
            "last_pick_time": "1699990000",
            "last_accrual_time": "1699995000",
            "custom_attr": "preserved",
        }
        objects = self.authority.legacy_catalog
        foundation_ids = []
        with self.authority.repo.transaction():
            for index, cap in enumerate(({"coins_limit": 0}, {})):
                foundation = f"test_beltway_foundation_{index}"
                objects[foundation] = {'superclass': objects[stage]['superclass'], 'materials': {'brick': 1}, 'produce': stage, **cap}
                item_id = self.authority.repo.allocate_object_id(pid)
                foundation_ids.append(item_id)
                self.authority.repo.upsert_object(
                    pid, item_id, type_name=foundation, x=51 + index, y=50, object_state="2",
                    extra_attrs=stale_attrs,
                )

        self.clock[0] += 14400
        city = self.authority.get_city(pid, room_id=0)
        wire = ET.fromstring(city_to_xml(city))
        for item_id in foundation_ids:
            obj = next(obj for obj in city["objects"] if obj["object_id"] == item_id)
            self.assertEqual(obj["extra_attrs"], {"custom_attr": "preserved"})
            elem = wire.find(f"field/*[@id='{item_id}']")
            self.assertIsNotNone(elem)
            self.assertNotIn("coins_left", elem.attrib)
            self.assertNotIn("last_pick_time", elem.attrib)

        item_id, second_id = foundation_ids
        picks = self._batch(pid,
            {'cmd_id': 1, 'command': 'pick', 'item_id': item_id, 'coins': '150000'},
            {'cmd_id': 2, 'command': 'multi_pick_object', 'picker_up_ids': second_id},
        )
        self.assertEqual([result["coins_gain"] for result in picks["applied"]], [0, 0])
        self.assertTrue(picks["applied"])
        self.assertTrue(all(result["needs_resync"] for result in picks["applied"]))
        self.assertEqual(picks["city"]["profile"]["coins"], city["profile"]["coins"])

        result = self._cmd(pid, 3, 'buy_all_materials', item_id=item_id)
        self.assertEqual(result["applied"][0]["upgrade"]["to_type"], stage)
        self.authority.get_city(pid, room_id=0)
        # 4h (14,400s) accrues at 2x the original 1x rate (150k * 2 = 300k), well below the 10x cap (1.5M)
        self.clock[0] += 14400
        city = self.authority.get_city(pid, room_id=0)
        upgraded = next(obj for obj in city["objects"] if obj["object_id"] == item_id)
        second = next(obj for obj in city["objects"] if obj["object_id"] == second_id)
        self.assertEqual(upgraded["extra_attrs"]["coins_left"], "300000")
        self.assertEqual(second["extra_attrs"], {"custom_attr": "preserved"})
        # Remaining 16h (total 20h = 72,000s) reaches and caps at 1,500,000
        self.clock[0] += 57600
        city_full = self.authority.get_city(pid, room_id=0)
        upgraded_full = next(obj for obj in city_full["objects"] if obj["object_id"] == item_id)
        self.assertEqual(upgraded_full["extra_attrs"]["coins_left"], "1500000")
        self.clock[0] += 3600
        city_capped = self.authority.get_city(pid, room_id=0)
        upgraded_capped = next(obj for obj in city_capped["objects"] if obj["object_id"] == item_id)
        self.assertEqual(upgraded_capped["extra_attrs"]["coins_left"], "1500000")

    def test_room0_endgame_beltway_telecom_multi_pick_tax_shed_collections(self) -> None:
        """Beltway + Uber Telecom accrual, multi_pick_object, change_tax, shed/capacity, collections."""
        pid = "apk_room0_civic"
        self.authority.ensure_profile(pid)
        with self.authority.repo.transaction():
            self.authority.repo.add_profile_rewards(pid, coins_delta=100_000, gold_delta=20, max_population_delta=5000)
            bw_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, bw_id, type_name='beltway_ring_stage1', x=50, y=50, object_state='2')
            tel_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, tel_id, type_name='switching_center_stage1', x=55, y=55, object_state='2')
            wh_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, wh_id, type_name='machine_shop_new', x=48, y=48, object_state='2')

        # Prime accrual timestamps, advance 2 hours -> both hubs accumulate coins
        self.authority.get_city(pid)
        self.clock[0] += 7200
        city_acc = self.authority.get_city(pid)
        bw_obj = next(o for o in city_acc["objects"] if o["object_id"] == bw_id)
        tel_obj = next(o for o in city_acc["objects"] if o["object_id"] == tel_id)
        bw_coins = int(bw_obj["extra_attrs"].get("coins_left", "0"))
        tel_coins = int(tel_obj["extra_attrs"].get("coins_left", "0"))
        self.assertGreater(bw_coins, 10_000)
        self.assertEqual(tel_coins, 4500)  # capped at picker_coins_limit=4500

        # multi_pick_object collects both hubs atomically + change_tax + upgrade_shed + upgrade_capacity + complete_collection + lock_resource
        coins_before = self.authority.repo.require_profile(pid)["coins"]
        r = self._batch(pid,
            {'cmd_id': 1, 'command': 'multi_pick_object', 'owner_picker_id': tel_id, 'picker_up_ids': f'{bw_id},{tel_id}', 'uxtime': self.clock[0]},
            {'cmd_id': 2, 'command': 'change_tax', 'item_id': '0', 'new_tax': '18', 'uxtime': self.clock[0]},
            {'cmd_id': 3, 'command': 'upgrade_shed', 'capacity': '1005', 'gold': '2', 'uxtime': self.clock[0]},
            {'cmd_id': 4, 'command': 'upgrade_capacity', 'item_id': wh_id, 'gold': '1', 'uxtime': self.clock[0]},
            {'cmd_id': 5, 'command': 'complete_collection', 'klass': 'gsm_collection', 'quantity': '1', 'uxtime': self.clock[0]},
            {'cmd_id': 6, 'command': 'lock_resource', 'item_id': wh_id, 'resource': 'oil_res', 'uxtime': self.clock[0]},
            {'cmd_id': 7, 'command': 'force_resource_tick', 'item_id': wh_id, 'gold': '1', 'uxtime': self.clock[0]},
        )
        self.assertEqual(r["applied"][0]["status"], "multi_picked")
        self.assertEqual(r["applied"][0]["coins_gain"], bw_coins + tel_coins)
        self.assertEqual(r["city"]["profile"]["coins"], coins_before + bw_coins + tel_coins)
        self.assertEqual(r["city"]["profile"]["tax"], 18)
        self.assertEqual(r["city"]["profile"]["shed_capacity"], 1005)
        self.assertEqual(r["applied"][3]["capacity"], 2)
        self.assertIn("gsm_collection_completed", r["city"]["profile"]["unlocked_items"])
        self.assertEqual(r["city"]["resources"].get("oil_res"), 1)

        xml_root = ET.fromstring(city_to_xml(r["city"], type_id_resolver=self.authority.type_id_for))
        self.assertEqual(xml_root.attrib.get("tax"), "18")
        self.assertEqual(xml_root.attrib.get("shed_capacity"), "1005")

    def test_signal_tower_house_accrual_100x_cap_and_pick_persistence(self) -> None:
        """Signal tower accrues from house picks up to 100x base cap + modifier, persists in XML, and picks cleanly."""
        pid = "apk_signal_tower_100x"
        self.authority.ensure_profile(pid)
        with self.authority.repo.transaction():
            # Put city at max_population so population_gain == 0 while house output_fill > 0
            prof = self.authority.repo.require_profile(pid)
            self.authority.repo.add_profile_rewards(
                pid, population_value=int(prof["max_population"])
            )
            tower_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(
                pid, tower_id, type_name="population_picker1_stage1", x=29, y=55, object_state="2"
            )
            up_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(
                pid, up_id, type_name="switching_center_stage1", x=39, y=98, object_state="2"
            )
            h1_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(
                pid, h1_id, type_name="log_hut", x=20, y=50, object_state="2", output_fill=200_000
            )
            h2_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(
                pid, h2_id, type_name="log_hut", x=22, y=50, object_state="2", output_fill=300_000
            )

        # Base cap 35_000 * 100 = 3_500_000, ratio 8; switching_center_stage1 adds +4_500 limit, +1 ratio -> 3_504_500 cap, ratio 9.
        # Pick 1: 200_000 * 9 = 1_800_000 (> old 35_000+4_500 cap!), even when city population is maxed.
        r1 = self._batch(
            pid,
            {
                "cmd_id": 1,
                "command": "pick",
                "item_id": h1_id,
                "owner_picker_id": tower_id,
                "picker_up_ids": up_id,
                "uxtime": self.clock[0],
            },
        )
        self.assertEqual(r1["applied"][0]["population_gain"], 0)
        self.assertEqual(r1["applied"][0]["signal_tower_credit"]["coins_left"], 1_800_000)
        self.assertEqual(r1["applied"][0]["signal_tower_credit"]["population_left"], 200_000)

        # Pick 2: +2_700_000 -> capped cleanly at 3_504_500; XML carries both coins_left and population_left.
        r2 = self._batch(
            pid,
            {
                "cmd_id": 2,
                "command": "pick",
                "item_id": h2_id,
                "owner_picker_id": tower_id,
                "picker_up_ids": up_id,
                "uxtime": self.clock[0],
            },
        )
        self.assertEqual(r2["applied"][0]["signal_tower_credit"]["coins_left"], 3_504_500)
        self.assertEqual(r2["applied"][0]["signal_tower_credit"]["population_left"], 500_000)
        wire = ET.fromstring(city_to_xml(r2["city"], type_id_resolver=self.authority.type_id_for))
        tower_elem = wire.find(f"./field/*[@id='{tower_id}']")
        self.assertIsNotNone(tower_elem)
        self.assertEqual(tower_elem.attrib.get("coins_left"), "3504500")
        self.assertEqual(tower_elem.attrib.get("population_left"), "500000")

        # Collect from signal tower WITHOUT `coins` param (single-tap status icon path):
        # awards full 3_504_500 coins, credits gsm_resource1 += 500_000, leaves exp unchanged, resets to 0.
        prof_before = self.authority.repo.require_profile(pid)
        coins_before, exp_before = int(prof_before["coins"]), int(prof_before["exp"])
        r3 = self._batch(
            pid,
            {
                "cmd_id": 3,
                "command": "pick",
                "item_id": tower_id,
                "owner_picker_id": tower_id,
                "picker_up_ids": up_id,
                "uxtime": self.clock[0],
            },
        )
        self.assertEqual(r3["applied"][0]["status"], "signal_tower_picked")
        self.assertEqual(r3["applied"][0]["coins_gain"], 3_504_500)
        self.assertEqual(r3["applied"][0]["gsm_resource"], "gsm_resource1")
        self.assertEqual(r3["applied"][0]["gsm_resource_gain"], 500_000)
        self.assertEqual(r3["city"]["profile"]["coins"], coins_before + 3_504_500)
        self.assertEqual(r3["city"]["profile"]["exp"], exp_before)
        self.assertEqual(r3["city"]["resources"].get("gsm_resource1"), 500_000)
        tower_after = next(o for o in r3["city"]["objects"] if o["object_id"] == tower_id)
        self.assertEqual(tower_after["extra_attrs"].get("coins_left"), "0")
        self.assertEqual(tower_after["extra_attrs"].get("population_left"), "0")

    def test_spaceport_slot_lifecycle_through_build_pick_launch_and_reopen(self) -> None:
        from urllib.parse import urlencode

        pid = "apk_spaceport_slots"
        catalog = self.root / "spaceport.json"
        component = {"item": "part_slot", "qty": 1}
        payload = {"item": "rocket_slot", "qty": 1}
        catalog.write_text(json.dumps({"objects": {
            "part_slot": {"type_id": 7001}, "rocket_slot": {"type_id": 7002},
            "factory": {"superclass": "spaceport_factory_base", "contracts": ["make_part"]},
            "assembly_site": {"materials": {"brick": 1}, "produce": "assembly"},
            "pad_site": {"materials": {"brick": 1}, "produce": "pad"},
            "assembly": {"superclass": "spaceport_assembly_factory_base", "contracts": ["assemble"],
                         "action_rules": [{"on_replace": [component, {"item": "other", "qty": 1}]}]},
            "pad": {"superclass": "launching_pad_base", "contracts": ["launch"],
                    "action_rules": [{"on_replace": [payload]}]},
            "make_part": {"type_id": 7011, "produce_item": "part", "production_slot": "part_slot",
                          "stage_length": 1000, "action_rules": [{"pick": [{"item": "part_slot", "qty": -1}]}]},
            "assemble": {"type_id": 7012, "consume_items": ["part"], "produce_item": "rocket",
                         "production_slot": "rocket_slot", "stage_length": 1000,
                         "action_rules": [{"pick": [component, {"item": "rocket_slot", "qty": -1}]}]},
            "launch": {"launch_rocket": "rocket", "action_rules": [{"put": [payload]}]},
            "other_contract": {"produce_item": "chair", "production_slot": "other"},
        }, "configs": {"spaceport_config": {"rockets": {
            "rocket": {"assembly_contract": "assemble", "launch_contract": "launch"},
        }}}}), encoding="utf-8")

        def reopen():
            self.authority.close()
            self.authority = LocalAuthority(
                self.db_path, self.root / "profiles", self.catalog, legacy_catalog_path=catalog,
                clock_source=lambda: self.clock[0], default_city_template=FALLBACK_CITY_XML,
            )
            city = self.authority.open_legacy_session(pid)
            return ET.fromstring(city_to_xml(city, type_id_resolver=self.authority.type_id_for))

        reopen()
        self.assertIsNone(self.authority.catalog_registry.spaceport_slot("other_contract"))
        repo = self.authority.repo
        with repo.transaction():
            for index, name in enumerate(("factory", "assembly_site", "pad_site"), 1):
                repo.upsert_object(pid, str(9900 + index), type_name=name, x=index, y=4, object_state="2")
        self._cmd(pid, 1, "put", item_id="9901", klass="7011")
        self.clock[0] += 2
        blocked = self._cmd(pid, 2, "pick", item_id="9901")
        self.assertEqual(blocked["applied"][0]["status"], "rejected_missing_production_slot")
        self.assertNotIn("part", blocked["city"]["inventory"])
        busy = self._cmd(pid, 3, "put", item_id="9901", klass="make_part")
        self.assertEqual(busy["applied"][0]["status"], "rejected_uncollected_contract")
        self.assertEqual(reopen().find("./field/factory").get("contract_output"), "7011")
        with self._gateway_server(None) as base:
            for cmd_id, (target, slot) in enumerate((("9902", "part_slot"), ("9903", "rocket_slot")), 1):
                form = urlencode({
                    "user_id": pid, "cached[0][cmd_id]": cmd_id,
                    "cached[0][command]": "buy_all_materials", "cached[0][item_id]": target,
                }).encode()
                for _ in range(2):
                    with urlopen(base + "/city_server_local/check_and_perform", form, timeout=5) as response:
                        ack = ET.fromstring(response.read())
                    self.assertIsNotNone(ack.find(f"./barn/{slot}[@quantity='1']"))
                    self.assertIsNone(ack.find("./barn/other"))
        xml = reopen()
        self.assertEqual(xml.find("./barn/part_slot").get("id"), "7001")
        self.assertEqual(xml.find("./barn/rocket_slot").get("quantity"), "1")
        picked = self._cmd(pid, 1, "pick", item_id="9901")["city"]["inventory"]
        self.assertEqual(picked["part"], 1)
        self.assertNotIn("part_slot", picked)
        self._cmd(pid, 2, "put", item_id="9902", klass="assemble")
        self.assertEqual(reopen().find("./field/assembly").get("contract_input"), "7012")
        self.clock[0] += 2
        assembled = self._cmd(pid, 1, "pick", item_id="9902")["city"]["inventory"]
        self.assertEqual((assembled["rocket"], assembled["part_slot"]), (1, 1))
        self.assertNotIn("rocket_slot", assembled)
        self.assertNotIn("part", assembled)
        self._cmd(pid, 2, "put", item_id="9903", klass="launch")
        denied = self._cmd(pid, 3, "put", item_id="9903", klass="launch")
        self.assertEqual(denied["applied"][0]["status"], "rejected_missing_barn_item")
        xml = reopen()
        self.assertEqual(xml.find("./barn/rocket_slot").get("quantity"), "1")
        self.assertIsNone(xml.find("./barn/rocket"))

    def test_room0_endgame_spaceport_full_3stage_pipeline_and_persistence(self) -> None:
        """Spaceport 3-stage pipeline: parts factory -> assembly (barn consume) -> launching pad + mission unlock."""
        pid = "apk_room0_spaceport"
        self.authority.ensure_profile(pid)
        with self.authority.repo.transaction():
            self.authority.repo.add_profile_rewards(pid, coins_delta=500_000, gold_delta=10)
            parts_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(
                pid, parts_id, type_name="cargo_rocket_airframe_factory_stage1", x=10, y=10, object_state="2"
            )
            asm_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, asm_id, type_name='cargo_rocket_assembly_factory_stage1', x=15, y=10, object_state='2')
            pad_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, pad_id, type_name='spaceport_launching_pad_stage1', x=20, y=10, object_state='2')

        # Stage 1: Produce rocket_body1 -> barn
        r1 = self._cmd(pid, 1, 'put', item_id=parts_id, klass='rocket_body_item1_contract')
        self.assertEqual(r1["applied"][0]["status"], "contract_started")
        self.clock[0] += 605
        r2 = self._cmd(pid, 2, 'pick', item_id=parts_id)
        self.assertEqual(r2["city"]["inventory"].get("rocket_body1"), 1)
        self.assertTrue(r2["barn_sync_required"])

        # Stage 2: Assembly rejects without rocket_engine1; once supplied, consumes both parts -> produces cargo_rocket1
        r_bad = self._cmd(pid, 3, 'put', item_id=asm_id, klass='cargo_rocket_item1_contract')
        self.assertEqual(r_bad["applied"][0]["status"], "rejected_missing_barn_item")
        self.assertEqual(r_bad["applied"][0]["missing_item"], "rocket_engine1")

        with self.authority.repo.transaction():
            self.authority.repo.add_barn_item(pid, "rocket_engine1", 1, now_sec=self.clock[0])

        r_asm = self._cmd(pid, 4, 'put', item_id=asm_id, klass='cargo_rocket_item1_contract')
        self.assertEqual(r_asm["applied"][0]["status"], "contract_started")
        self.assertNotIn("rocket_body1", r_asm["city"]["inventory"])
        self.assertNotIn("rocket_engine1", r_asm["city"]["inventory"])

        self.clock[0] += 1805
        r_asm_pick = self._cmd(pid, 5, 'pick', item_id=asm_id)
        self.assertEqual(r_asm_pick["city"]["inventory"].get("cargo_rocket1"), 1)

        # Stage 3: Launching pad consumes cargo_rocket1 -> awards launch coins + unlocks space_mission0_unlock (100%)
        coins_before = r_asm_pick["city"]["profile"]["coins"]
        r_launch = self._cmd(pid, 6, 'put', item_id=pad_id, klass='launch_cargo_rocket1_contract')
        self.assertEqual(r_launch["applied"][0]["status"], "rocket_launched")
        self.assertEqual(r_launch["applied"][0]["mission_completed"], "space_mission0_unlock")
        self.assertNotIn("cargo_rocket1", r_launch["city"]["inventory"])
        self.assertEqual(r_launch["city"]["profile"]["coins"], coins_before + 32_000)
        self.assertIn("space_mission0_unlock", r_launch["city"]["profile"]["unlocked_items"])
        self.assertIn("unlocked_cargo_rocket2_prototype_place", r_launch["city"]["profile"]["unlocked_items"])

        # Second launch without rocket in barn is cleanly rejected
        r_empty = self._cmd(pid, 7, 'put', item_id=pad_id, klass='launch_cargo_rocket1_contract')
        self.assertEqual(r_empty["applied"][0]["status"], "rejected_missing_barn_item")

        # Cold restart verifies unlocked missions & pad state persist
        self.authority.close()
        self.authority = self._open_authority()
        city_reload = self.authority.get_city(pid)
        self.assertIn("space_mission0_unlock", city_reload["profile"]["unlocked_items"])
        pad_obj = next(o for o in city_reload["objects"] if o["object_id"] == pad_id)
        self.assertEqual(pad_obj["state"], "2")
        self.assertEqual(pad_obj["extra_attrs"].get("rocket"), "cargo_rocket1")

    def test_room0_endgame_military_conveyor_queue_and_pentagon_orders_xml(self) -> None:
        """Military Conveyor 3-slot queue (1=new,2=work,3=ready) + Pentagon orders board XML & persistence."""
        pid = "apk_room0_military"
        self.authority.ensure_profile(pid)
        with self.authority.repo.transaction():
            self.authority.repo.add_profile_rewards(pid, coins_delta=500_000, gold_delta=50)
            conv_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, conv_id, type_name='conveyor_air_defense_missiles', x=-100, y=-10, object_state='2')

        # Queue 3 contracts; 4th rejected as queue full
        r_q = self._batch(pid,
            {'cmd_id': 1, 'command': 'put', 'item_id': conv_id, 'klass': 'production_air_defense_missile1', 'uxtime': self.clock[0]},
            {'cmd_id': 2, 'command': 'put', 'item_id': conv_id, 'klass': 'production_air_defense_missile1', 'uxtime': self.clock[0]},
            {'cmd_id': 3, 'command': 'put', 'item_id': conv_id, 'klass': 'production_air_defense_missile1', 'uxtime': self.clock[0]},
            {'cmd_id': 4, 'command': 'put', 'item_id': conv_id, 'klass': 'production_air_defense_missile1', 'uxtime': self.clock[0]},
        )
        self.assertEqual(r_q["applied"][0]["status"], "conveyor_queued")
        self.assertEqual(r_q["applied"][2]["queue_size"], 3)
        self.assertEqual(r_q["applied"][3]["status"], "rejected_queue_full")

        # Verify exact 4.07 wire format `queue="1060416:2,1060416:1,1060416:1"`
        xml_q = ET.fromstring(city_to_xml(r_q["city"], type_id_resolver=self.authority.type_id_for))
        conv_elem = xml_q.find(f"./field/conveyor_air_defense_missiles[@id='{conv_id}']")
        self.assertIsNotNone(conv_elem)
        self.assertEqual(conv_elem.attrib.get("queue"), "1060416:2,1060416:1,1060416:1")
        self.assertEqual(conv_elem.attrib.get("state"), "3")

        # Reject canceling active WORK slot 0; cancel queued NEW slot 2 (refunds 50% = 19,500),
        # force slot 0 (2->3, slot 1 becomes 2), advance 5405s -> slot 1 becomes 3
        coins_before_cancel = self.authority.repo.require_profile(pid)["coins"]
        r_bad_cancel = self._cmd(pid, 5, 'cancel', item_id=conv_id, index='0')
        self.assertEqual(r_bad_cancel["applied"][0]["status"], "rejected_not_queued")
        self.assertTrue(r_bad_cancel["needs_resync"])
        self.assertEqual(r_bad_cancel["city"]["profile"]["coins"], coins_before_cancel)

        r_cf = self._batch(pid,
            {'cmd_id': 6, 'command': 'cancel', 'item_id': conv_id, 'index': '2', 'uxtime': self.clock[0]},
            {'cmd_id': 7, 'command': 'force_contract', 'item_id': conv_id, 'gold': '2', 'uxtime': self.clock[0]},
        )
        self.assertEqual(r_cf["applied"][0]["refund_coins"], 19_500)
        self.assertEqual(r_cf["city"]["profile"]["coins"], coins_before_cancel + 19_500)
        self.assertEqual(r_cf["applied"][1]["status"], "conveyor_forced")
        conv_mid = next(o for o in r_cf["city"]["objects"] if o["object_id"] == conv_id)
        self.assertEqual(conv_mid["extra_attrs"].get("queue"), "1060416:3,1060416:2")

        self.clock[0] += 5405
        city_ready = self.authority.get_city(pid)
        conv_ready = next(o for o in city_ready["objects"] if o["object_id"] == conv_id)
        self.assertEqual(conv_ready["state"], "4")
        self.assertEqual(conv_ready["extra_attrs"].get("queue"), "1060416:3,1060416:3")

        # Reject canceling READY slot 0 without deleting finished unit
        r_ready_cancel = self._cmd(pid, 8, 'cancel', item_id=conv_id, index='0')
        self.assertEqual(r_ready_cancel["applied"][0]["status"], "rejected_not_queued")
        self.assertTrue(r_ready_cancel["needs_resync"])

        # Pick slot 0 into barn (`air_defense_missile1`), pick_and_sell remaining slot 0 (`+45000` coins)
        coins_before_sell = self.authority.repo.require_profile(pid)["coins"]
        r_pk = self._batch(pid,
            {'cmd_id': 9, 'command': 'pick', 'item_id': conv_id, 'index': '0', 'uxtime': self.clock[0]},
            {'cmd_id': 10, 'command': 'pick_and_sell', 'item_id': conv_id, 'index': '0', 'uxtime': self.clock[0]},
        )
        self.assertEqual(r_pk["applied"][0]["status"], "conveyor_picked")
        self.assertEqual(r_pk["city"]["inventory"].get("air_defense_missile1"), 1)
        self.assertEqual(r_pk["applied"][1]["status"], "conveyor_picked_and_sold")
        self.assertEqual(r_pk["city"]["profile"]["coins"], coins_before_sell + 45_000)

        # Pentagon Military Board: get_orders -> complete_order -> cancel_order -> skip_cooldown
        r_mo = self._cmd(pid, 11, 'military_get_orders', only_head='1', military_orders='1')
        self.assertTrue(r_mo["military_orders_sync_required"])
        self.assertEqual(len(r_mo["city"]["military_orders"]), 9)

        ack_xml = ET.fromstring(command_ack_to_xml(pid, r_mo['server_time'], city=r_mo['city'], include_military_orders=True))
        mo_node = ack_xml.find("military_orders")
        self.assertIsNotNone(mo_node)
        parsed_orders = json.loads(mo_node.text or "[]")
        self.assertEqual(len(parsed_orders), 9)
        self.assertGreater(len(parsed_orders[0]["models"]), 0)

        r_comp = self._batch(pid,
            {'cmd_id': 12, 'command': 'military_complete_order', 'order_index': '0', 'head_with_barn': '1', 'military_orders': '1', 'uxtime': self.clock[0]},
            {'cmd_id': 13, 'command': 'military_cancel_order', 'order_index': '1', 'uxtime': self.clock[0]},
            {'cmd_id': 14, 'command': 'military_skip_cooldown', 'order_index': '1', 'only_head': '1', 'military_orders': '1', 'uxtime': self.clock[0]},
        )
        self.assertEqual(r_comp["applied"][0]["status"], "military_order_completed")
        self.assertGreater(r_comp["applied"][0]["military_points_gain"], 0)
        self.assertEqual(r_comp["applied"][1]["status"], "military_order_canceled")
        self.assertEqual(r_comp["applied"][2]["status"], "military_cooldown_skipped")
        self.assertGreater(r_comp["city"]["military_orders"][0]["t"], 0)
        # Cooldown slots MUST still carry pre-generated models (`slots_count > 0`) for 4.07 `military_skip_cooldown_cmd.lua`
        self.assertGreater(len(r_comp["city"]["military_orders"][0]["models"]), 0)
        self.assertNotIn("t", r_comp["city"]["military_orders"][1])
        self.assertGreater(len(r_comp["city"]["military_orders"][1]["models"]), 0)

        # Gateway `/process` mixed payload: executes BOTH `cached[0]` AND top-level `command` in one POST
        import threading
        from urllib.parse import urlencode
        from urllib.request import Request

        with self._gateway_server(self.root) as base_url:
            body = urlencode({
                "user_id": pid,
                "cached[0][command]": "military_cancel_order",
                "cached[0][order_index]": "2",
                "cached[0][cmd_id]": "20",
                "cached[0][uxtime]": str(self.clock[0]),
                "command": "military_get_orders",
                "only_head": "1",
                "military_orders": "1",
                "cmd_id": "21",
                "uxtime": str(self.clock[0]),
            }).encode("utf-8")
            req = Request(f"{base_url}/process", data=body, headers={"Content-Type": "application/x-www-form-urlencoded"})
            with urlopen(req) as resp:
                self.assertEqual(resp.status, 200)
                mixed_xml = ET.fromstring(resp.read().decode("utf-8"))
            mo_mixed = mixed_xml.find("military_orders")
            self.assertIsNotNone(mo_mixed)
            parsed_mixed = json.loads(mo_mixed.text or "[]")
            self.assertEqual(len(parsed_mixed), 9)
            self.assertGreater(parsed_mixed[2].get("t", 0), 0)
            self.assertGreater(len(parsed_mixed[2].get("models", [])), 0)
            self.assertNotIn("t", parsed_mixed[3])

        # Cold restart XML verifies owner_military_points, military_points, and <military_orders>
        self.authority.close()
        self.authority = self._open_authority()
        xml_reload = ET.fromstring(city_to_xml(self.authority.get_city(pid), type_id_resolver=self.authority.type_id_for))
        self.assertEqual(int(xml_reload.attrib.get('owner_military_points', '0')), r_comp['applied'][0]['military_points_total'])
        self.assertEqual(int(xml_reload.attrib.get('military_points', '0')), r_comp['applied'][0]['military_points_total'])
        self.assertIsNotNone(xml_reload.find("military_orders"))

    def test_room0_endgame_petroleum_drilling_and_pumping_pipeline(self) -> None:
        """Petroleum storage/reserve capacity persistence, clamped +1 drilling ticks, pumping capacity guard, and pipe partial ack."""
        from megapolis_local_service.gateway import _rail_build_site_for_ack

        pid = "apk_room0_petroleum"
        self.authority.ensure_profile(pid)
        with self.authority.repo.transaction():
            self.authority.repo.add_profile_rewards(pid, gold_delta=50)
            self.authority.repo.add_barn_item(pid, "bracket", 5, now_sec=self.clock[0])
            drill_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, drill_id, type_name="drilling_station_stage1", x=135, y=186, object_state="2")
            term_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, term_id, type_name="reserve_terminal_stage1", x=170, y=185, object_state="2")
            stor_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, stor_id, type_name="petroleum_storage_stage1", x=236, y=93, object_state="2")
            pump_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, pump_id, type_name="pumping_station_stage1", x=227, y=121, object_state="2")
            pipe_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, pipe_id, type_name="pipe_buildsite", x=193, y=183, object_state="2")

        # 1. Room 0 XML must emit petroleum_capacity & drill_oil_capacity, and migrate legacy drilling state='2' -> '3'
        city0 = self.authority.get_city(pid)
        xml0 = ET.fromstring(city_to_xml(city0, type_id_resolver=self.authority.type_id_for))
        self.assertEqual(xml0.attrib.get("petroleum_capacity"), "25")
        self.assertEqual(xml0.attrib.get("drill_oil_capacity"), "25")
        drill_elem0 = xml0.find(f"./field/drilling_station_stage1[@id='{drill_id}']")
        self.assertIsNotNone(drill_elem0)
        self.assertEqual(drill_elem0.attrib.get("state"), "3")
        self.assertEqual(int(drill_elem0.attrib.get("process_end", "0")), 1_200_000)

        # 2. Partial material attach on petroleum_storage_stage1 persists across reload; upgrade -> stage2 updates capacity 25 -> 95
        r_mat = self._cmd(pid, 1, "apply_item_from_barn", item_id=stor_id, klass="bracket")
        self.assertEqual(r_mat["applied"][0]["status"], "material_applied")
        city_mid = self.authority.get_city(pid)
        self.assertEqual(city_mid["resources"].get("petroleum_capacity"), 25)
        stor_mid = next(o for o in city_mid["objects"] if o["object_id"] == stor_id)
        self.assertEqual(stor_mid["input_fill"], "bracket:1")

        r_upg = self._cmd(pid, 2, "buy_all_materials", item_id=stor_id, gold="10")
        self.assertEqual(r_upg["applied"][0]["status"], "upgraded")
        self.assertEqual(r_upg["applied"][0]["upgrade"]["to_type"], "petroleum_storage_stage2")
        self.assertEqual(r_upg["city"]["resources"].get("petroleum_capacity"), 95)
        xml_reloaded = ET.fromstring(city_to_xml(self.authority.get_city(pid), type_id_resolver=self.authority.type_id_for))
        self.assertEqual(xml_reloaded.attrib.get("petroleum_capacity"), "95")
        self.assertIsNotNone(xml_reloaded.find(f"./field/petroleum_storage_stage2[@id='{stor_id}']"))

        # 3. Drilling station yields +1 per 1200s cycle via wall-clock settlement & mass_tick, clamped at drill_oil_capacity (25)
        self.clock[0] += 2400
        city_2cyc = self.authority.get_city(pid)
        self.assertEqual(city_2cyc["resources"].get("drill_oil_res"), 2)
        self.clock[0] += 1200
        r_tick = self._cmd(pid, 3, "mass_tick", item_ids=drill_id)
        self.assertEqual(r_tick["applied"][0]["status"], "ticked")
        self.assertEqual(r_tick["city"]["resources"].get("drill_oil_res"), 3)
        self.clock[0] += 1200 * 40
        city_capped = self.authority.get_city(pid)
        self.assertEqual(city_capped["resources"].get("drill_oil_res"), 25)

        # 4. Reject pumping more than available OR exceeding petroleum_capacity (without consuming drill_oil_res)
        r_too_much = self._cmd(pid, 4, "put", item_id=pump_id, pump_data="drill_oil_res:30", throughput="0.01")
        self.assertEqual(r_too_much["applied"][0]["status"], "rejected_not_enough_resource")
        with self.authority.repo.transaction():
            self.authority.repo.set_resource(pid, "petroleum_res", 90)
        r_over_cap = self._cmd(pid, 5, "put", item_id=pump_id, pump_data="drill_oil_res:10", throughput="0.01")
        self.assertEqual(r_over_cap["applied"][0]["status"], "rejected_not_enough_capacity")
        self.assertEqual(self.authority.repo.get_resource(pid, "drill_oil_res"), 25)
        with self.authority.repo.transaction():
            self.authority.repo.set_resource(pid, "petroleum_res", 0)

        # 5. Pump 10 units -> force_pump -> credits 10 petroleum_res; pump 15 units -> settle naturally with XML reload check
        r_p1 = self._batch(
            pid,
            {"cmd_id": 6, "command": "put", "item_id": pump_id, "pump_data": "drill_oil_res:10", "throughput": "0.01", "uxtime": self.clock[0]},
            {"cmd_id": 7, "command": "force_pump", "item_id": pump_id, "gold": "2", "uxtime": self.clock[0]},
        )
        self.assertEqual(r_p1["applied"][0]["status"], "pump_started")
        self.assertEqual(r_p1["applied"][1]["status"], "pump_forced")
        self.assertEqual(r_p1["city"]["resources"].get("drill_oil_res"), 15)
        self.assertEqual(r_p1["city"]["resources"].get("petroleum_res"), 10)

        r_p2 = self._cmd(pid, 8, "put", item_id=pump_id, pump_data="drill_oil_res:15", throughput="0.05")
        self.assertEqual(r_p2["applied"][0]["duration_sec"], 300)
        xml_mid = ET.fromstring(city_to_xml(r_p2["city"], type_id_resolver=self.authority.type_id_for))
        pump_elem = xml_mid.find(f"./field/pumping_station_stage1[@id='{pump_id}']")
        self.assertEqual(pump_elem.attrib.get("state"), "3")
        self.assertEqual(pump_elem.attrib.get("oil_count"), "15")

        self.clock[0] += 305
        city_done = self.authority.get_city(pid)
        self.assertEqual(city_done["resources"].get("petroleum_res"), 25)
        pump_done = next(o for o in city_done["objects"] if o["object_id"] == pump_id)
        self.assertEqual(pump_done["state"], "2")

        # 6. Pipeline segment completion + next pipe*_buildsite spawn uses fast partial <field all="false"> merge
        r_pipe = self._batch(
            pid,
            {"cmd_id": 9, "command": "buy_all_materials", "item_id": pipe_id, "gold": "1", "uxtime": self.clock[0]},
            {"cmd_id": 10, "command": "create", "klass": "pipe2_buildsite", "x": "193", "y": "182", "uxtime": self.clock[0]},
        )
        partial = _rail_build_site_for_ack(r_pipe)
        self.assertIsNotNone(partial)
        self.assertEqual(partial["type_name"], "pipe2_buildsite")

    def test_petroleum_downstream_factories_flush_pumped_oil_and_persist(self) -> None:
        """Downstream oil_refinery/polymer/composite factories flush streamed pumped_oil mid-pump and persist exact oil_count."""
        from megapolis_local_service.handlers.endgame_ops import compute_pumped_oil

        pid = "apk_petroleum_midpump_flush"
        self.authority.ensure_profile(pid)

        def _register_petroleum_items() -> None:
            cat = self.authority.catalog_registry.legacy_objects
            cat["petroleum_storage_stage4"] = {
                "superclass": "petroleum_storage_base",
                "type_id": 10080031,
                "action_rules": [{"on_replace": [{"item": "petroleum_capacity", "qty": 550}]}],
            }
            cat["additional_petroleum_storage"] = {
                "superclass": "buildsite_terrain_base",
                "type_id": 10080219,
                "action_rules": [{"create": [{"item": "petroleum_capacity", "qty": 120}]}],
            }
            cat["pumping_station_stage2"] = {
                "superclass": "pumping_station_object_base",
                "type_id": 10080007,
                "pump_resource": "petroleum_res",
                "throughput": "0.0061187744140625",
                "materials": {"bracket": 1},
                "produce": "pumping_station_stage3",
            }
            cat["pumping_station_stage3"] = {
                "superclass": "pumping_station_object_base",
                "type_id": 10080008,
                "pump_resource": "petroleum_res",
                "throughput": "0.010009765625",
            }
            cat["oil_refinery_stage4"] = {"superclass": "oil_refinery_factory_base", "type_id": 10080064}
            cat["polymer_factory_stage4"] = {"superclass": "oil_refinery_factory_base", "type_id": 10080063}
            cat["composite_factory_stage4"] = {"superclass": "oil_refinery_factory_base", "type_id": 10080065}
            cat["solar_panels_contract_level3"] = {
                "superclass": "contract_base",
                "type_id": 10080217,
                "stage_length": 72_000_000,
                "action_rules": [{"put": [{"item": "petroleum_res", "qty": -235}], "pick": [{"item": "solar_panels_res", "qty": 140}, {"item": "exp", "qty": 2700}]}],
            }
            cat["plastic_contract_level2"] = {
                "superclass": "contract_base",
                "type_id": 10080205,
                "stage_length": 28_800_000,
                "action_rules": [{"put": [{"item": "petroleum_res", "qty": -65}], "pick": [{"item": "plastic_res", "qty": 45}, {"item": "exp", "qty": 1000}]}],
            }
            cat["motor_oil_contract_level1"] = {
                "superclass": "contract_base",
                "type_id": 10080197,
                "stage_length": 18_000_000,
                "action_rules": [{"put": [{"item": "petroleum_res", "qty": -25}], "pick": [{"item": "motor_oil_res", "qty": 9}, {"item": "exp", "qty": 500}]}],
            }

        _register_petroleum_items()

        with self.authority.repo.transaction():
            self.authority.repo.add_profile_rewards(pid, gold_delta=50)
            self.authority.repo.set_resource(pid, "petroleum_res", 211)
            self.authority.repo.set_resource(pid, "drill_oil_res", 45)
            self.authority.repo.set_resource(pid, "oil_res", 184)
            stor_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, stor_id, type_name="petroleum_storage_stage4", x=236, y=93, object_state="2")
            add_stor_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, add_stor_id, type_name="additional_petroleum_storage", x=266, y=100, object_state="2")
            pump_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, pump_id, type_name="pumping_station_stage3", x=227, y=121, object_state="2")
            ref_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, ref_id, type_name="oil_refinery_stage4", x=247, y=69, object_state="2")
            poly_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, poly_id, type_name="polymer_factory_stage4", x=232, y=69, object_state="2")
            comp_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, comp_id, type_name="composite_factory_stage4", x=266, y=80, object_state="2")

        tp = "0.010009765625"
        start_t = self.clock[0]
        r_start = self._cmd(pid, 1, "put", item_id=pump_id, throughput=tp, pump_data="drill_oil_res:45,oil_res:184")
        self.assertEqual(r_start["applied"][0]["status"], "pump_started")
        self.assertEqual(r_start["applied"][0]["duration_sec"], 22877)
        expected_end_ms = (start_t + 22877) * 1000

        # 1. Immediately after start (0 pumped): 211 < 235 must reject without mutating pump or petroleum_res
        r_early = self._cmd(pid, 2, "put", item_id=comp_id, klass="solar_panels_contract_level3", pump_id=pump_id)
        self.assertEqual(r_early["applied"][0]["status"], "rejected_not_enough_resource")
        self.assertEqual(self.authority.repo.get_resource(pid, "petroleum_res"), 211)
        self.assertEqual(json.loads(self.authority.repo.get_object(pid, pump_id)["extra_attrs_json"])["oil_count"], "229")

        # 2. After 9581s (pumped=95 -> 211+95=306 >= 235): composite_factory flushes 95, starts cleanly without resync
        self.clock[0] += 9581
        r_comp = self._cmd(pid, 3, "put", item_id=comp_id, klass="solar_panels_contract_level3", pump_id=pump_id)
        self.assertEqual(r_comp["applied"][0]["status"], "contract_started")
        self.assertEqual(r_comp["applied"][0]["pumped_oil_flushed"], 95)
        self.assertFalse(r_comp["needs_resync"])
        self.assertFalse(r_comp["field_sync_required"])
        self.assertEqual(self.authority.repo.get_resource(pid, "petroleum_res"), 71)
        pump_row = self.authority.repo.get_object(pid, pump_id)
        self.assertEqual(pump_row["object_state"], "3")
        self.assertEqual(int(pump_row["process_end_ms"]), expected_end_ms)
        self.assertEqual(json.loads(pump_row["extra_attrs_json"])["oil_count"], "134")
        self.assertEqual(compute_pumped_oil(134, float(tp), expected_end_ms - self.clock[0] * 1000), 0)

        # 3. Stored balance already sufficient (71 >= 65): polymer_factory skips flush (matches native 0x0159681a)
        self.clock[0] += 1800
        r_poly = self._cmd(pid, 4, "put", item_id=poly_id, klass="plastic_contract_level2", pump_id=pump_id)
        self.assertEqual(r_poly["applied"][0]["status"], "contract_started")
        self.assertNotIn("pumped_oil_flushed", r_poly["applied"][0])
        self.assertEqual(self.authority.repo.get_resource(pid, "petroleum_res"), 6)
        self.assertEqual(json.loads(self.authority.repo.get_object(pid, pump_id)["extra_attrs_json"])["oil_count"], "134")

        # 4. After another 1800s (3600s since first flush -> pumped=36, 6+36=42 >= 25): oil_refinery flushes even without pump_id
        self.clock[0] += 1800
        r_ref = self._cmd(pid, 5, "put", item_id=ref_id, klass="motor_oil_contract_level1")
        self.assertEqual(r_ref["applied"][0]["status"], "contract_started")
        self.assertEqual(r_ref["applied"][0]["pumped_oil_flushed"], 36)
        self.assertEqual(self.authority.repo.get_resource(pid, "petroleum_res"), 17)
        self.assertEqual(json.loads(self.authority.repo.get_object(pid, pump_id)["extra_attrs_json"])["oil_count"], "98")

        # 5. Cold reload preserves all 3 factories in state=3, petroleum_res=17, and pump oil_count=98
        self.authority.close()
        self.authority = self._open_authority()
        _register_petroleum_items()
        reloaded_city = self.authority.get_city(pid)
        self.assertEqual(reloaded_city["resources"]["petroleum_res"], 17)
        xml_reload = ET.fromstring(city_to_xml(reloaded_city, type_id_resolver=self.authority.type_id_for))
        self.assertEqual(xml_reload.attrib.get("petroleum_res"), "17")
        pump_xml = xml_reload.find(f"./field/pumping_station_stage3[@id='{pump_id}']")
        self.assertIsNotNone(pump_xml)
        self.assertEqual(pump_xml.attrib.get("state"), "3")
        self.assertEqual(pump_xml.attrib.get("oil_count"), "98")
        for tag, oid in (("composite_factory_stage4", comp_id), ("polymer_factory_stage4", poly_id), ("oil_refinery_stage4", ref_id)):
            el = xml_reload.find(f"./field/{tag}[@id='{oid}']")
            self.assertIsNotNone(el)
            self.assertEqual(el.attrib.get("state"), "3")

        # 6. Natural completion credits ONLY remaining 98 (total: 211 + 229 - 235 - 65 - 25 = 115)
        self.clock[0] = start_t + 22878
        done_city = self.authority.get_city(pid)
        self.assertEqual(done_city["resources"]["petroleum_res"], 115)
        pump_done = next(o for o in done_city["objects"] if o["object_id"] == pump_id)
        self.assertEqual(pump_done["state"], "2")

        # 7. force_pump after partial flush credits only remaining oil_count; clock-skew grace prevents false reject; upgrade preserves pump
        with self.authority.repo.transaction():
            self.authority.repo.set_resource(pid, "petroleum_res", 20)
            self.authority.repo.set_resource(pid, "oil_res", 20)
            self.authority.repo.update_object(pid, ref_id, object_state="2", contract_id=None, process_end_ms=0)
            self.authority.repo.update_object(pid, pump_id, type_name="pumping_station_stage2", object_state="2", process_end_ms=0, extra_attrs_json="{}")
        r_p2 = self._cmd(pid, 6, "put", item_id=pump_id, throughput=tp, pump_data="oil_res:20")
        self.assertEqual(r_p2["applied"][0]["status"], "pump_started")
        # Mid-pump upgrade stage2 -> stage3 keeps pumping active
        r_upg = self._cmd(pid, 7, "buy_all_materials", item_id=pump_id, gold="1")
        self.assertEqual(r_upg["applied"][0]["status"], "upgraded")
        self.assertEqual(self.authority.repo.get_object(pid, pump_id)["object_state"], "3")
        # 498s elapsed = 2s shy of 5th barrel (5/tp = 499.5s); 5s grace allows 20+5=25 without negative elapsed on reload
        self.clock[0] += 498
        r_grace = self._cmd(pid, 8, "put", item_id=ref_id, klass="motor_oil_contract_level1", pump_id=pump_id)
        self.assertEqual(r_grace["applied"][0]["status"], "contract_started")
        self.assertEqual(r_grace["applied"][0]["pumped_oil_flushed"], 5)
        self.assertEqual(self.authority.repo.get_resource(pid, "petroleum_res"), 0)
        p_after_grace = self.authority.repo.get_object(pid, pump_id)
        rem_after_grace = int(p_after_grace["process_end_ms"]) - self.clock[0] * 1000
        self.assertLessEqual(rem_after_grace, int(15 / float(tp)) * 1000)
        self.assertEqual(compute_pumped_oil(15, float(tp), rem_after_grace), 0)
        # force_pump credits remaining 15 only
        r_fp = self._cmd(pid, 9, "force_pump", item_id=pump_id, gold="1")
        self.assertEqual(r_fp["applied"][0]["status"], "pump_forced")
        self.assertEqual(r_fp["applied"][0]["oil_count"], 15)
        self.assertEqual(self.authority.repo.get_resource(pid, "petroleum_res"), 15)

    def test_room0_prebuilt_pipeline_stage3_migration_and_idempotency(self) -> None:
        """Lv.47+ Room 0 profiles auto-build/upgrade all 81 pipeline tiles (including prior stage2 saves) to stage3 once while preserving existing stage3 & non-pipe tiles."""
        from megapolis_local_service.repository import CityRepository

        pid = "apk_room0_pipe_stage3_mig"
        self.authority.ensure_profile(pid)
        with self.authority.repo.transaction():
            self.authority.repo._conn.execute(
                "UPDATE profiles SET level = 46 WHERE profile_id = ?", (pid,)
            )
            # Simulate a save that already ran the superseded stage2 migration
            self.authority.repo.mark_migration_applied(pid, "room0_prebuilt_pipeline_stage2_v1")
            id_bs = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(
                pid, id_bs, type_name="pipe_buildsite", x=193, y=183, room_id=0, object_state="2"
            )
            self.authority.repo._conn.execute(
                "UPDATE objects SET input_fill = 'drawing_mining_draft:1' WHERE profile_id = ? AND object_id = ?",
                (pid, id_bs),
            )
            id_s1 = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(
                pid, id_s1, type_name="pipe2_stage1", x=193, y=182, room_id=0, object_state="2"
            )
            id_s2 = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(
                pid, id_s2, type_name="pipe3_stage2", x=193, y=179, room_id=0, object_state="2"
            )
            self.authority.repo._conn.execute(
                "UPDATE objects SET input_fill = 'butterfly_valve:2' WHERE profile_id = ? AND object_id = ?",
                (pid, id_s2),
            )
            id_s3 = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(
                pid, id_s3, type_name="pipe6_stage3", x=220, y=127, room_id=0, object_state="2"
            )
            id_other = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(
                pid, id_other, type_name="apartments_honeycomb_stage1", x=195, y=127, room_id=0, object_state="2"
            )

        # Below Lv.47: migration must NOT run or mark itself applied
        city_lv46 = self.authority.open_legacy_session(pid, room_id=0)
        by_id_46 = {o["object_id"]: o for o in city_lv46["objects"]}
        self.assertEqual(by_id_46[id_bs]["type_name"], "pipe_buildsite")
        self.assertEqual(by_id_46[id_s1]["type_name"], "pipe2_stage1")
        self.assertEqual(by_id_46[id_s2]["type_name"], "pipe3_stage2")
        self.assertEqual(sum(1 for o in city_lv46["objects"] if o["type_name"].startswith("pipe")), 4)

        # Promote to Lv.47 -> upgrades buildsite/stage1/stage2 in place, preserves stage3 & non-pipe, spawns remaining 76 stage3 tiles
        with self.authority.repo.transaction():
            self.authority.repo._conn.execute(
                "UPDATE profiles SET level = 47 WHERE profile_id = ?", (pid,)
            )
        city_lv47 = self.authority.open_legacy_session(pid, room_id=0)
        by_pos = {(o["x"], o["y"]): o for o in city_lv47["objects"]}
        self.assertEqual(by_pos[(193, 183)]["object_id"], id_bs)
        self.assertEqual(by_pos[(193, 183)]["type_name"], "pipe_stage3")
        self.assertIsNone(by_pos[(193, 183)].get("input_fill"))
        self.assertEqual(by_pos[(193, 182)]["object_id"], id_s1)
        self.assertEqual(by_pos[(193, 182)]["type_name"], "pipe2_stage3")
        self.assertEqual(by_pos[(193, 179)]["object_id"], id_s2)
        self.assertEqual(by_pos[(193, 179)]["type_name"], "pipe3_stage3")
        self.assertIsNone(by_pos[(193, 179)].get("input_fill"))
        self.assertEqual(by_pos[(220, 127)]["object_id"], id_s3)
        self.assertEqual(by_pos[(220, 127)]["type_name"], "pipe6_stage3")
        self.assertEqual(by_pos[(195, 127)]["object_id"], id_other)
        self.assertEqual(by_pos[(195, 127)]["type_name"], "apartments_honeycomb_stage1")

        expected_s3_count = 0
        for px, py, s3_type in CityRepository._ROOM0_PREBUILT_PIPELINE_STAGE3_TILES:
            if (px, py) == (195, 127):
                continue
            obj = by_pos.get((px, py))
            self.assertIsNotNone(obj, f"Missing migrated pipeline tile at {(px, py)}")
            self.assertEqual(obj["type_name"], s3_type)
            self.assertEqual(obj["rotation"], 0)
            self.assertEqual(obj["state"], "2")
            expected_s3_count += 1
        self.assertEqual(expected_s3_count, 80)

        # Idempotent on second session open (no duplicate tiles or state drift)
        ver_before = int(self.authority.repo.require_profile(pid)["state_version"])
        city_again = self.authority.open_legacy_session(pid, room_id=0)
        self.assertEqual(int(self.authority.repo.require_profile(pid)["state_version"]), ver_before)
        self.assertEqual(len(city_again["objects"]), len(city_lv47["objects"]))
        xml_s3 = ET.fromstring(city_to_xml(city_again, type_id_resolver=self.authority.type_id_for))
        self.assertIsNotNone(xml_s3.find(f"./field/pipe_stage3[@id='{id_bs}']"))

    def test_room0_prebuilt_beltway_roads_cleanup_migration_and_idempotency(self) -> None:
        """One-shot Room-0 pre-built Ring Road migration removes legacy per-tile road/tunnel/crossing rows while preserving hubs/bridges and Room-1 objects."""
        pid = "apk_room0_bw_road_cleanup"
        self.authority.ensure_profile(pid)
        stale_tiles = [
            ("beltway_road93", 41, 176),
            ("beltway_road94", 39, 176),
            ("beltway_road_buildsite102", 25, 216),
            ("beltway_road_buildsite103", 15, 215),
            ("beltway_road_buildsite104", 23, 215),
            ("beltway_uw_tunnel1_buildsite", -19, -98),
            ("beltway_vert_tunnel4_buildsite", -33, -82),
            ("beltway_crossing1_free", -98, 95),
        ]
        keep_landmarks = [
            ("beltway_ring_stage3", 18, 172, 0),
            ("beltway_gelicon_stage1", 72, 159, 0),
            ("bridge_leviathan_stage1", 23, 191, 0),
            ("beltway_hoover_bridge_buildsite", -26, 166, 0),
            ("beltway_road93", 41, 176, 1),  # room 1 must not be touched by room 0 cleanup
        ]
        stale_ids: list[str] = []
        keep_ids: list[str] = []
        with self.authority.repo.transaction():
            # Simulate a pre-existing save created before room0_prebuilt_beltway_roads_v1
            self.authority.repo._conn.execute(
                "DELETE FROM applied_migrations WHERE profile_id = ? AND migration_key = ?",
                (pid, "room0_prebuilt_beltway_roads_v1"),
            )
            for tname, x, y in stale_tiles:
                oid = self.authority.repo.allocate_object_id(pid)
                self.authority.repo.upsert_object(pid, oid, type_name=tname, x=x, y=y, room_id=0, object_state="2")
                stale_ids.append(oid)
            for tname, x, y, room in keep_landmarks:
                oid = self.authority.repo.allocate_object_id(pid)
                self.authority.repo.upsert_object(pid, oid, type_name=tname, x=x, y=y, room_id=room, object_state="2")
                keep_ids.append(oid)

        city = self.authority.open_legacy_session(pid, room_id=0)
        r0_ids = {o["object_id"] for o in city["objects"]}
        for oid in stale_ids:
            self.assertNotIn(oid, r0_ids)
        for oid in keep_ids[:4]:
            self.assertIn(oid, r0_ids)
        r1_rows = {o["object_id"] for o in self.authority.open_legacy_session(pid, room_id=1)["objects"]}
        self.assertIn(keep_ids[4], r1_rows)

        # Idempotent on second session open (no extra version bump, does not re-run)
        ver_before = int(self.authority.repo.require_profile(pid)["state_version"])
        self.authority.open_legacy_session(pid, room_id=0)
        self.assertEqual(int(self.authority.repo.require_profile(pid)["state_version"]), ver_before)

    def test_fortune_spin_deterministic_persistence_and_set_completion(self) -> None:
        from megapolis_local_service.models import sqc_roll_in_range

        pid = "apk_spin_test"
        self.authority.ensure_profile(pid)
        with self.authority.repo.transaction():
            self.authority.repo.add_profile_rewards(pid, gold_delta=20)
        start_gold = self.authority.get_city(pid)["profile"]["gold"]

        # Predict exact first roll using the 4.07 bit-exact MD5+XOR formula
        expected_roll = sqc_roll_in_range(1, 1000, 0, pid)
        spec = self.authority.catalog_registry.spin_spec(10012626)
        self.assertIsNotNone(spec)
        expected_items = {e['item'] for e in spec['entries'] if e['min_value'] <= expected_roll <= e['max_value']}
        self.assertEqual(len(expected_items), 2)  # <building> + <building>_pseudo

        batch = self._cmd(pid, '1', 'spin', item_id='10012626', discount='0', head_with_barn='1')
        self.assertTrue(batch["barn_sync_required"])
        outcome = batch["applied"][0]
        self.assertEqual(outcome["status"], "spun")
        self.assertEqual(outcome["roll"], expected_roll)
        self.assertEqual(outcome["roll_counter"], 1)
        self.assertEqual(outcome["spent_gold"], 1)
        self.assertEqual(set(outcome["rewards"].keys()), expected_items)

        # Verify command ack XML emits roll_counter="1", deducted gold, and <barn> prizes
        ack_xml = command_ack_to_xml(pid, batch['server_time'], city=batch['city'], include_barn=bool(batch['barn_sync_required']))
        ack_root = ET.fromstring(ack_xml)
        self.assertEqual(ack_root.attrib.get("roll_counter"), "1")
        self.assertEqual(ack_root.attrib.get("gold"), str(start_gold - 1))
        barn_tags = {child.tag for child in ack_root.find("barn")}
        self.assertTrue(expected_items.issubset(barn_tags))

        # Verify persistence across full reload (`city_to_xml`)
        reloaded = self.authority.get_city(pid)
        self.assertEqual(reloaded["profile"]["roll_counter"], 1)
        self.assertEqual(reloaded["profile"]["gold"], start_gold - 1)
        for item_name in expected_items:
            self.assertEqual(reloaded["inventory"].get(item_name), 1)
        full_root = ET.fromstring(city_to_xml(reloaded))
        self.assertEqual(full_root.attrib.get("roll_counter"), "1")

        # Second spin uses roll_counter=1 -> becomes 2
        expected_roll_2 = sqc_roll_in_range(1, 1000, 1, pid)
        batch2 = self._cmd(pid, '2', 'spin', item_id='10012626', discount='0')
        self.assertEqual(batch2["applied"][0]["roll"], expected_roll_2)
        self.assertEqual(batch2["applied"][0]["roll_counter"], 2)

    def test_currency_never_enters_barn_and_contract_coins_not_stored_as_barn_item(self) -> None:
        # 1. contract_spec must never put "coins" into produce_barn_items even when reward_coins > 0
        cat = self.authority.catalog_registry
        cat.legacy_objects["test_flight_dual_coins"] = {
            "superclass": "contract_base",
            "cost_sell_game": 50000,
            "stage_length": 60000,
            "action_rules": [
                {'pick': [{'item': 'coins', 'qty': 50000}, {'item': 'exp', 'qty': 10}, {'item': 'brick', 'qty': 1}]}
            ],
        }
        spec = cat.contract_spec("test_flight_dual_coins")
        self.assertEqual(spec["reward_coins"], 50000)
        self.assertNotIn("coins", spec["produce_barn_items"])
        self.assertEqual(spec["produce_barn_items"], {"brick": 1})

        # 2. add_barn_item and city_to_xml reject currency keys, and migration cleans stale rows
        pid = "apk_currency_barn_guard"
        self.authority.ensure_profile(pid)
        with self.authority.repo.transaction():
            self.assertEqual(self.authority.repo.add_barn_item(pid, "coins", 9999), 0)
            self.authority.repo._conn.execute(
                "INSERT OR REPLACE INTO inventory(profile_id, item_type, quantity, barn_id, updated_at) "
                "VALUES (?, 'coins', 492500, 9000019, 0)",
                (pid,),
            )
        city = self.authority.get_city(pid)
        self.assertNotIn("coins", city["inventory"])
        self.assertNotIn("<coins ", city_to_xml(city))
        # Re-opening DB cleans the stale row permanently
        self.authority.repo._migrate_schema()
        stale = self.authority.repo._conn.execute(
            "SELECT quantity FROM inventory WHERE profile_id = ? AND item_type = 'coins'", (pid,)
        ).fetchone()
        self.assertIsNone(stale)

    def test_native_building_storehouse_shed_lifecycle_and_relaxed_capacity(self) -> None:
        """Native 4.07 building storehouse (`warehouse_new` + `/country/@shed`) full lifecycle.

        Verifies:
        - `<country>` emits `support_shed_functionality="true"`, `support_shed_at_shop="true"`,
          and `/country/@shed` (`type_id:count,...`).
        - Building constraint preserved: `move_to_shed` rejected without a built warehouse.
        - Building `warehouse_buildsite_new -> warehouse_staff_buildsite_new -> warehouse_new`
          via `buy_all_materials` + `hire_bot` sets relaxed capacity (`output_fill=999`).
        - State constraint preserved: `object_state="1"` (under construction) rejected.
        - Built house & leisure move cleanly into `shed_items` (NOT `<barn>`), adjust
          `max_population`, persist cleanly, and return via `move_from_shed` (`item_id=type_id`)
          already finished with zero cost, zero construction timer, and zero duplicate XP.
        - Legacy profiles with `shed_capacity=50` auto-relax to `DEFAULT_SHED_CAPACITY` (999).
        """
        from megapolis_local_service.models import DEFAULT_SHED_CAPACITY

        pid = "apk_native_shed_lifecycle"
        self.authority.ensure_profile(pid)
        with self.authority.repo.transaction():
            # Simulate a legacy save with the old shed_capacity=50 row.
            self.authority.repo._conn.execute('UPDATE profiles SET shed_capacity = 50 WHERE profile_id = ?', (pid,))
            self.authority.repo.add_profile_rewards(pid, coins_delta=200000, gold_delta=50, max_population_delta=5000)
            house_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, house_id, type_name='log_hut', x=48, y=48, object_state='2', room_id=0)
            building_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, building_id, type_name='log_hut', x=49, y=48, object_state='1', room_id=0)
            leisure_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(pid, leisure_id, type_name='burger_joint', x=50, y=48, object_state='5', room_id=0)

        # 1. Initial XML carries native shed switches and empty shed attribute.
        city0 = self.authority.get_city(pid)
        self.assertEqual(city0["profile"]["shed_capacity"], DEFAULT_SHED_CAPACITY)
        xml0 = ET.fromstring(city_to_xml(city0, type_id_resolver=self.authority.type_id_for))
        self.assertEqual(xml0.attrib.get("support_shed_functionality"), "true")
        self.assertEqual(xml0.attrib.get("support_shed_at_shop"), "true")
        self.assertEqual(xml0.attrib.get("shed"), "")

        # 2. Warehouse prerequisite constraint: move_to_shed rejected when no warehouse exists.
        r_no_wh = self._cmd(pid, 1, 'move_to_shed', item_id=house_id)
        self.assertEqual(r_no_wh["applied"][0]["status"], "rejected_no_warehouse")
        self.assertTrue(r_no_wh["needs_resync"])
        self.assertIsNotNone(self.authority.repo.get_object(pid, house_id))

        # 3. Build warehouse_buildsite_new -> warehouse_staff_buildsite_new -> warehouse_new
        r_create_wh = self._cmd(pid, 2, 'create', klass='warehouse_buildsite_new', x='46', y='46', rotation='0')
        wh_id = r_create_wh["applied"][0]["object_id"]
        r_stage1 = self._cmd(pid, 3, 'buy_all_materials', item_id=wh_id)
        self.assertEqual(r_stage1["applied"][0]["status"], "upgraded")
        self.assertEqual(r_stage1["applied"][0]["upgrade"]["to_type"], "warehouse_staff_buildsite_new")

        # Complete staff stage via hire_bot for both roles (`security`, `storekeeper`)
        r_staff1 = self._cmd(pid, 4, 'hire_bot', item_id=wh_id, position='security')
        self.assertEqual(r_staff1["applied"][0]["status"], "bot_hired")
        r_staff2 = self._cmd(pid, 5, 'hire_bot', item_id=wh_id, position='storekeeper')
        self.assertEqual(r_staff2["applied"][0]["status"], "upgraded")
        self.assertEqual(r_staff2["applied"][0]["upgrade"]["to_type"], "warehouse_new")
        self.assertTrue(r_staff2["field_sync_required"])

        xml_wh = ET.fromstring(city_to_xml(r_staff2["city"], type_id_resolver=self.authority.type_id_for))
        wh_el = xml_wh.find(f"./field/warehouse_new[@id='{wh_id}']")
        self.assertIsNotNone(wh_el)
        assert wh_el is not None
        self.assertEqual(wh_el.attrib.get("output_fill"), str(DEFAULT_SHED_CAPACITY))

        # 4. State constraint & self-store block preserved
        r_constraints = self._batch(pid,
            {'cmd_id': 6, 'command': 'move_to_shed', 'item_id': building_id, 'uxtime': self.clock[0]},
            {'cmd_id': 7, 'command': 'move_to_shed', 'item_id': wh_id, 'uxtime': self.clock[0]},
        )
        self.assertEqual(r_constraints["applied"][0]["status"], "rejected_invalid_state")
        self.assertEqual(r_constraints["applied"][1]["status"], "rejected_disallow_move_to_shed")

        # 5. Move finished house & leisure into shed (verify stored in shed, NOT barn, max_pop drops)
        max_pop_before = self.authority.repo.require_profile(pid)["max_population"]
        leisure_max_pop = int(self.authority.catalog_registry.get_item("burger_joint").get("max_population_increase") or 0)
        self.assertGreater(leisure_max_pop, 0)
        r_store = self._batch(pid,
            {'cmd_id': 8, 'command': 'move_to_shed', 'item_id': house_id, 'uxtime': self.clock[0]},
            {'cmd_id': 9, 'command': 'move_to_shed', 'item_id': leisure_id, 'uxtime': self.clock[0]},
        )
        self.assertEqual(r_store["applied"][0]["status"], "moved_to_shed")
        self.assertEqual(r_store["applied"][1]["status"], "moved_to_shed")
        self.assertIsNone(self.authority.repo.get_object(pid, house_id))
        self.assertIsNone(self.authority.repo.get_object(pid, leisure_id))
        self.assertEqual(r_store["city"]["shed"], {"burger_joint": 1, "log_hut": 1})
        self.assertNotIn("log_hut", r_store["city"]["inventory"])
        self.assertNotIn("burger_joint", r_store["city"]["inventory"])
        self.assertEqual(r_store['city']['profile']['max_population'], max(0, max_pop_before - leisure_max_pop))

        # Verify wire `/country/@shed` format (`type_id:count,...`) in BOTH full XML & lightweight ACK
        house_tid = self.authority.type_id_for("log_hut")
        leisure_tid = self.authority.type_id_for("burger_joint")
        assert house_tid is not None and leisure_tid is not None
        ack_root = ET.fromstring(
            command_ack_to_xml(
                pid,
                r_store["server_time"],
                city=r_store["city"],
                include_field=False,
                type_id_resolver=self.authority.type_id_for,
            )
        )
        self.assertEqual(ack_root.attrib.get("support_shed_functionality"), "true")
        shed_tokens = set((ack_root.attrib.get("shed") or "").split(","))
        self.assertEqual(shed_tokens, {f"{house_tid}:1", f"{leisure_tid}:1"})

        # 6. Place both back via `move_from_shed` using 4.07 wire `item_id=<type_id>`:
        #    zero cost, zero build XP, immediate finished state (`2` for house, `5` for leisure),
        #    max_population restored, and `field_sync_required=True`.
        coins_before = r_store["city"]["profile"]["coins"]
        exp_before = r_store["city"]["profile"]["exp"]
        r_place = self._batch(pid,
            {'cmd_id': 10, 'command': 'move_from_shed', 'item_id': str(house_tid), 'x': '51', 'y': '49', 'rotation': '1', 'uxtime': self.clock[0]},
            {'cmd_id': 11, 'command': 'move_from_shed', 'item_id': str(leisure_tid), 'x': '52', 'y': '49', 'rotation': '0', 'uxtime': self.clock[0]},
        )
        self.assertEqual(r_place["applied"][0]["status"], "placed_from_shed")
        self.assertEqual(r_place["applied"][1]["status"], "placed_from_shed")
        self.assertTrue(r_place["field_sync_required"])
        self.assertEqual(r_place["city"]["shed"], {})
        self.assertEqual(r_place["city"]["profile"]["coins"], coins_before)
        self.assertEqual(r_place["city"]["profile"]["exp"], exp_before)
        self.assertEqual(r_place["city"]["profile"]["max_population"], max_pop_before)

        placed_house = self.authority.repo.get_object(pid, r_place["applied"][0]["object_id"])
        placed_leisure = self.authority.repo.get_object(pid, r_place["applied"][1]["object_id"])
        assert placed_house is not None and placed_leisure is not None
        self.assertEqual(str(placed_house["object_state"]), "2")
        self.assertEqual(int(placed_house["process_end_ms"]), 0)
        self.assertEqual(int(placed_house["rotation"]), 1)
        self.assertEqual(str(placed_leisure["object_state"]), "5")

        # 7. Placing again when shed is empty is rejected cleanly.
        r_empty = self._cmd(pid, 12, 'move_from_shed', item_id=str(house_tid), x='53', y='49', rotation='0')
        self.assertEqual(r_empty["applied"][0]["status"], "rejected_missing_shed_item")
        self.assertTrue(r_empty["needs_resync"])

        # 8. Upgrading shed capacity updates both profile and warehouse_new's output_fill.
        r_upg = self._cmd(pid, 13, 'upgrade_shed', capacity=str(DEFAULT_SHED_CAPACITY + 1), gold='1')
        self.assertEqual(r_upg["city"]["profile"]["shed_capacity"], DEFAULT_SHED_CAPACITY + 1)
        wh_after = self.authority.repo.get_object(pid, wh_id)
        assert wh_after is not None
        self.assertEqual(int(wh_after["output_fill"]), DEFAULT_SHED_CAPACITY + 1)

    def test_territory_zone_unlock_conditions_and_exact_geometry(self) -> None:
        import json
        import xml.etree.ElementTree as ET

        pid = "apk_zone_unlock_wiring"
        self.authority.open_legacy_session(pid)
        self.authority.repo.add_profile_rewards(pid, coins_delta=500000, gold_delta=500)

        # 1. Locked sub-zone expand MUST be rejected without deducting megabucks.
        gold_before = self.authority.repo.require_profile(pid)["gold"]
        r_locked = self._batch(pid,
            {'cmd_id': 1, 'command': 'create', 'klass': 'city2_expand11_real', 'uxtime': self.clock[0]},
            {'cmd_id': 2, 'command': 'create', 'klass': 'city3_expand9_real', 'uxtime': self.clock[0]},
            {'cmd_id': 3, 'command': 'create', 'klass': 'city_expand13_real', 'uxtime': self.clock[0]},
            {'cmd_id': 4, 'command': 'create', 'klass': 'city_expand17_level', 'uxtime': self.clock[0]},
        )
        self.assertEqual(r_locked["applied"][0]["status"], "rejected_zone_locked")
        self.assertEqual(r_locked["applied"][1]["status"], "rejected_zone_locked")
        self.assertEqual(r_locked["applied"][2]["status"], "rejected_expand_out_of_order")
        self.assertEqual(r_locked["applied"][3]["status"], "rejected_level_too_low")
        self.assertTrue(r_locked["needs_resync"])
        self.assertEqual(self.authority.repo.require_profile(pid)["gold"], gold_before)

        # 2. Build `road_junction_buildsite` -> `road_junction`: auto-unlocks `size_x_2` at exact (15, 45, 9x9).
        r_rj_create = self._cmd(pid, 5, 'create', klass='road_junction_buildsite', x='19', y='59')
        rj_id = r_rj_create["applied"][0]["object_id"]
        self.assertNotIn("size_x_2", r_rj_create["city"]["room_state"]["bounds"])
        self.assertIsNone(self.authority.repo.find_object_at(pid, 20, 53, room_id=0))

        r_rj_done = self._cmd(pid, 6, 'buy_all_materials', item_id=rj_id)
        self.assertEqual(r_rj_done["applied"][0]["status"], "upgraded")
        self.assertTrue(r_rj_done["field_sync_required"])
        self.assertEqual(r_rj_done['city']['room_state']['bounds']['size_x_2'], {'x': 15, 'y': 45, 'width': 9, 'height': 9})
        self.assertEqual(
            [(obj["x"], obj["y"]) for obj in r_rj_done["city"]["objects"]
             if obj["type_name"] == "free_road" and obj["x"] == 20 and 53 <= obj["y"] <= 58],
            [(20, y) for y in range(53, 59)],
        )

        # 3. Client follow-up `create(city2_expand9_real)` is idempotent with zero cost,
        #    and `city2_expand11_acts` expands `size_x_2` to exact (13, 44, 11x11).
        self.authority.repo.add_barn_item(pid, "act_of_expanding", 2, now_sec=self.clock[0])
        gold_before_exp = self.authority.repo.require_profile(pid)["gold"]
        r_exp = self._batch(pid,
            {'cmd_id': 7, 'command': 'create', 'klass': 'city2_expand9_real', 'uxtime': self.clock[0]},
            {'cmd_id': 8, 'command': 'create', 'klass': 'city2_expand11_acts', 'uxtime': self.clock[0]},
        )
        self.assertEqual(r_exp["applied"][0]["status"], "already_expanded")
        self.assertEqual(r_exp["applied"][0]["gold_spent"], 0)
        self.assertEqual(r_exp["applied"][1]["status"], "expanded")
        self.assertEqual(r_exp["applied"][1]["deeds_spent"], 2)
        self.assertEqual(r_exp["applied"][1]["rect"], {"x": 13, "y": 44, "width": 11, "height": 11})
        self.assertEqual(self.authority.repo.require_profile(pid)["gold"], gold_before_exp)

        # 4. Completing `underwater_tunnel_buildsite` unlocks `size_x_4` at exact (52, -6, 13x13)
        #    and spawns `business_sculpture` (57,1) & `business_coast_park` (57,4).
        r_ut_create = self._cmd(pid, 9, 'create', klass='underwater_tunnel_buildsite', x='55', y='8')
        ut_id = r_ut_create["applied"][0]["object_id"]
        r_ut_done = self._cmd(pid, 10, 'buy_all_materials', item_id=ut_id)
        self.assertEqual(r_ut_done['city']['room_state']['bounds']['size_x_4'], {'x': 52, 'y': -6, 'width': 13, 'height': 13})
        self.assertIsNotNone(self.authority.repo.find_object_at(pid, 57, 1, type_name="business_sculpture", room_id=0))
        self.assertIsNotNone(self.authority.repo.find_object_at(pid, 57, 4, type_name="business_coast_park", room_id=0))

        # 5. Existing-save reconciliation: pre-built `logistics_center_stage2` unlocks `size_x_7`
        #    at exact (13, 97, 9x9) upon next `open_legacy_session` and serializes to `<field bounds>`.
        self.assertIsNone(self.authority.repo.find_object_at(pid, 16, 98, room_id=0))
        lc_id = self.authority.repo.allocate_object_id(pid)
        self.authority.repo.upsert_object(
            pid, lc_id, room_id=0, type_name="logistics_center_stage2", x=0, y=83, level=2, object_state="3"
        )
        reloaded = self.authority.open_legacy_session(pid)
        self.assertEqual(reloaded['room_state']['bounds']['size_x_7'], {'x': 13, 'y': 97, 'width': 9, 'height': 9})
        for y in (98, 99):
            self.assertIsNotNone(self.authority.repo.find_object_at(pid, 16, y, type_name='free_road', room_id=0))
        self.assertIsNone(self.authority.repo.find_object_at(pid, 16, 97, type_name="free_road", room_id=0))
        xml_str = city_to_xml(reloaded, self.template, type_id_resolver=self.authority.type_id_for)
        field = ET.fromstring(xml_str).find("./field")
        assert field is not None
        xml_bounds = json.loads(field.attrib["bounds"])
        self.assertEqual(xml_bounds["size_x_7"], {"x": 13, "y": 97, "width": 9, "height": 9})

        # 6. Room 1 (Mining Industry): building `bridge_kutang` unlocks `size_x_2` at (31, 0, 9x9),
        #    and `city2_room1_expand11_real` grows it to exact (29, 0, 11x11).
        self.authority.repo.mark_room_unlocked(pid, 1)
        r_r1_enter = self._batch(pid,
            {'cmd_id': 1, 'command': 'change_room', 'room_id': '1', 'uxtime': self.clock[0]},
            {'cmd_id': 2, 'command': 'create', 'klass': 'city2_room1_expand11_real', 'room_id': '1', 'uxtime': self.clock[0]},
        )
        self.assertEqual(r_r1_enter["applied"][1]["status"], "rejected_zone_locked")
        r_bk = self.authority.apply_legacy_batch(
            pid,
            [{"cmd_id": 3, "command": "create", "klass": "bridge_kutang_buildsite", "x": "42", "y": "5", "uxtime": self.clock[0]}],
            room_id=1,
        )
        bk_id = r_bk["applied"][0]["object_id"]
        r_bk_done = self.authority.apply_legacy_batch(
            pid,
            [
                {"cmd_id": 4, "command": "buy_all_materials", "item_id": bk_id, "uxtime": self.clock[0]},
                {"cmd_id": 5, "command": "create", "klass": "city2_room1_expand11_real", "room_id": "1", "uxtime": self.clock[0]},
            ],
            room_id=1,
        )
        self.assertEqual(r_bk_done["applied"][0]["status"], "upgraded")
        self.assertEqual(r_bk_done["applied"][1]["status"], "expanded")
        self.assertEqual(r_bk_done['city']['room_state']['bounds']['size_x_2'], {'x': 29, 'y': 0, 'width': 11, 'height': 11})

        # Cross-room & head_only ACK `room_information` contract: while active in Room 1,
        # `<country room_information>` still publishes Room 0's unlocked zones (size_x_2/4/7),
        # Room 1's expanded size_x_2 (11x11), omits locked zones (e.g. size_x_10, room_1 size_x_3),
        # and marks locked rooms unavailable — both on full XML and lightweight `head_only` ACKs.
        r1_xml = ET.fromstring(city_to_xml(r_bk_done["city"], self.template, type_id_resolver=self.authority.type_id_for))
        r1_info = json.loads(r1_xml.attrib["room_information"])["rooms"]
        self.assertTrue(r1_info["room_0"]["available"])
        self.assertEqual((r1_info["room_0"]["size_x_2"], r1_info["room_0"]["size_y_2"]), (11, 11))
        self.assertEqual((r1_info["room_0"]["size_x_4"], r1_info["room_0"]["size_y_4"]), (13, 13))
        self.assertEqual((r1_info["room_0"]["size_x_7"], r1_info["room_0"]["size_y_7"]), (9, 9))
        self.assertNotIn("size_x_10", r1_info["room_0"])
        self.assertTrue(r1_info["room_1"]["available"])
        self.assertEqual((r1_info["room_1"]["size_x_2"], r1_info["room_1"]["size_y_2"]), (11, 11))
        self.assertNotIn("size_x_3", r1_info["room_1"])
        self.assertFalse(r1_info["room_2"]["available"])

        head_city = self.authority.repo.build_city_payload(pid, room_id=1, head_only=True)
        ack_xml = ET.fromstring(
            command_ack_to_xml(
                pid, head_city["profile"]["logical_time"], city=head_city,
                type_id_resolver=self.authority.type_id_for,
            )
        )
        ack_info = json.loads(ack_xml.attrib["room_information"])["rooms"]
        self.assertEqual(ack_info, r1_info)

    def test_rev113_junction_save_backfills_the_approach_once(self) -> None:
        pid = "apk_existing_junction_access"
        self.authority.open_legacy_session(pid)
        repo = self.authority.repo
        state = repo.get_room_state(pid, 0)
        bounds = {**state["bounds"], "size_x_2": {"x": 15, "y": 45, "width": 9, "height": 9}}
        with repo.transaction():
            repo.update_room_bounds(
                pid, 0, zero_x=state["zero_x"], zero_y=state["zero_y"],
                size_x=state["size_x"], size_y=state["size_y"], bounds=bounds,
            )
            repo.upsert_object(pid, repo.allocate_object_id(pid), type_name="road_junction", x=19, y=59)
            repo.mark_migration_applied(pid, "zone_access_roads:0:size_x_2")
            road_id = repo.allocate_object_id(pid)
            repo.upsert_object(pid, road_id, type_name="road", x=20, y=55)

        def approach(city):
            return {
                obj["y"]: obj["object_id"] for obj in city["objects"]
                if obj["type_name"] == "free_road" and obj["x"] == 20 and 53 <= obj["y"] <= 58
            }

        roads = approach(self.authority.open_legacy_session(pid))
        self.assertEqual(set(roads), {54, 56, 57, 58})
        self.assertEqual(repo.require_object(pid, road_id)["type_name"], "road")
        self.assertEqual(approach(self.authority.open_legacy_session(pid)), roads)
        with repo.transaction():
            repo.delete_object(pid, roads.pop(54))
        self.assertEqual(approach(self.authority.open_legacy_session(pid)), roads)

    def test_existing_overpass_zone_backfills_only_unoccupied_access_tiles_once(self) -> None:
        pid = "apk_existing_overpass_access"
        self.authority.open_legacy_session(pid)
        repo = self.authority.repo
        state = repo.get_room_state(pid, 0)
        bounds = {**state["bounds"], "size_x_5": {"x": 31, "y": 97, "width": 9, "height": 9}}
        with repo.transaction():
            repo.update_room_bounds(
                pid, 0, zero_x=state["zero_x"], zero_y=state["zero_y"],
                size_x=state["size_x"], size_y=state["size_y"], bounds=bounds,
            )
            overpass_id = repo.allocate_object_id(pid)
            repo.upsert_object(pid, overpass_id, type_name="transport_overpass", x=25, y=72)
            road_id = repo.allocate_object_id(pid)
            repo.upsert_object(pid, road_id, type_name="road", x=31, y=97)
            building_id = repo.allocate_object_id(pid)
            repo.upsert_object(pid, building_id, type_name='don_mariano_house', x=33, y=96, rotation=1)

        def access_roads(city):
            return {
                obj["x"]: obj["object_id"] for obj in city["objects"]
                if obj["type_name"] == "free_road" and obj["y"] == 97 and 31 <= obj["x"] <= 40
            }

        reloaded = self.authority.open_legacy_session(pid)
        self.assertEqual(reloaded["room_state"]["bounds"], bounds)
        roads = access_roads(reloaded)
        self.assertEqual(set(roads), {32, 34, 35, 36, 37, 38, 39})
        self.assertEqual(repo.require_object(pid, road_id)["type_name"], "road")
        self.assertEqual(repo.require_object(pid, building_id)["rotation"], 1)
        self.assertEqual(access_roads(self.authority.open_legacy_session(pid)), roads)
        with repo.transaction():
            repo.delete_object(pid, roads.pop(32))
        self.assertEqual(access_roads(self.authority.open_legacy_session(pid)), roads)

    def test_city_hall_salary_hiring_autocollect_and_phantom_cleanup(self) -> None:
        cat_path = self.root / "city_hall_catalog.json"
        cat_path.write_text(
            json.dumps(
                {
                    "objects": {
                        "city_hall_new_art": {
                            "superclass": "city_hall_leisure_base",
                            "type_id": 40123,
                            "time_build_length": 60000,
                            "cost_buy_game": 25000,
                            "build_exp": 180,
                        },
                        "city_hall_gambling": {
                            "superclass": "city_hall_leisure_base",
                            "type_id": 40313,
                            "time_build_length": 60000,
                            "cost_buy_game": 230000,
                            "build_exp": 890,
                        },
                        "city_automate30": {
                            "superclass": "automate_base",
                            "type_id": 11101,
                            "cost_buy_real": 1,
                            "build_exp": 1,
                            "automate_count": 30,
                        },
                        "city_automate2500": {
                            "superclass": "automate_base",
                            "type_id": 11106,
                            "cost_buy_real": 15,
                            "build_exp": 1,
                            "automate_count": 2500,
                        },
                        "log_hut": {
                            "superclass": "house_base",
                            "type_id": 1001,
                            "population_increase": 10,
                            "stage_length": 60000,
                            "exp": 1,
                        },
                        "burger_joint": {
                            "superclass": "leisure_base",
                            "type_id": 1002,
                            "extra_coins": 50,
                            "abandoned_length": 60000,
                            "max_population_increase": 250,
                            "exp": 2,
                        },
                    },
                    "configs": {
                        "city_hall_config": {
                            "city_hall_type": "city_hall_new_art",
                            "tax_collector_type": "tax_collector_new_art",
                            "city_hall_auto_present": 50,
                        }
                    },
                }
            ),
            encoding="utf-8",
        )
        db_path = self.root / "city_hall_test.db"
        auth = LocalAuthority(
            db_path,
            self.root / "profiles_ch",
            self.catalog,
            clock_source=lambda: self.clock[0],
            default_city_template=self.template,
            legacy_catalog_path=cat_path,
        )
        try:
            pid = "apk_city_hall_player"
            city0 = auth.open_legacy_session(pid)
            xml0 = ET.fromstring(city_to_xml(city0, self.template))
            self.assertNotIn("auto", xml0.attrib)
            with auth.repo.transaction():
                auth.repo.add_profile_rewards(pid, coins_delta=500000, gold_delta=100)

            # 1. Create City Hall -> force_build -> one-time 50 initial salary ops granted
            res_create = auth.apply_legacy_batch(
                pid, [{"cmd_id": 1, "command": "create", "klass": "city_hall_new_art", "x": 57, "y": 53, "uxtime": self.clock[0]}]
            )
            ch_id = res_create["applied"][0]["object_id"]
            self.assertEqual(auth.repo.require_profile(pid)["auto_operations"], 0)
            res_finish = auth.apply_legacy_batch(
                pid, [{"cmd_id": 2, "command": "force_build", "item_id": ch_id, "uxtime": self.clock[0]}]
            )
            self.assertEqual(res_finish["applied"][0]["status"], "force_built")
            self.assertEqual(auth.repo.require_profile(pid)["auto_operations"], 50)
            xml_after_build = ET.fromstring(city_to_xml(auth.open_legacy_session(pid), self.template))
            self.assertEqual(xml_after_build.attrib.get("auto"), "50")

            # Building a second City Hall must NOT re-grant the one-time bonus
            res_ch2 = auth.apply_legacy_batch(
                pid, [{"cmd_id": 3, "command": "create", "klass": "city_hall_gambling", "x": 60, "y": 53, "uxtime": self.clock[0]}]
            )
            auth.apply_legacy_batch(
                pid, [{"cmd_id": 4, "command": "force_build", "item_id": res_ch2["applied"][0]["object_id"], "uxtime": self.clock[0]}]
            )
            self.assertEqual(auth.repo.require_profile(pid)["auto_operations"], 50)

            # 2. Hire NPC bots via set_io (`in` -> input_fill, `out` -> output_fill), reject duplicates, partial keep
            res_io1 = auth.apply_legacy_batch(
                pid, [{"cmd_id": 5, "command": "set_io", "item_id": ch_id, "in": "-1", "out": "0", "uxtime": self.clock[0]}]
            )
            self.assertEqual(res_io1["applied"][0]["status"], "io_updated")
            self.assertFalse(res_io1["field_sync_required"])
            res_io2 = auth.apply_legacy_batch(
                pid, [{"cmd_id": 6, "command": "set_io", "item_id": ch_id, "in": "", "out": "-2", "uxtime": self.clock[0]}]
            )
            self.assertEqual(res_io2["applied"][0]["in"], "-1")
            self.assertEqual(res_io2["applied"][0]["out"], "-2")
            res_dup = auth.apply_legacy_batch(
                pid, [{"cmd_id": 7, "command": "set_io", "item_id": ch_id, "in": "npc_01", "out": "npc_01", "uxtime": self.clock[0]}]
            )
            self.assertEqual(res_dup["applied"][0]["status"], "rejected_duplicate_agent")

            # Verify cold-reload XML serialization preserves exact input_fill="-1", output_fill="-2"
            xml_hired = ET.fromstring(city_to_xml(auth.open_legacy_session(pid), self.template))
            ch_el = next(el for el in xml_hired.findall("./field/city_hall_new_art") if el.attrib.get("id") == ch_id)
            self.assertEqual(ch_el.attrib.get("input_fill"), "-1")
            self.assertEqual(ch_el.attrib.get("output_fill"), "-2")

            # Also verify non-numeric friend ID survives output_fill persistence & XML round-trip
            auth.apply_legacy_batch(
                pid, [{"cmd_id": 8, "command": "set_io", "item_id": ch_id, "in": "-1", "out": "npc_01", "uxtime": self.clock[0]}]
            )
            xml_friend = ET.fromstring(city_to_xml(auth.open_legacy_session(pid), self.template))
            ch_el_f = next(el for el in xml_friend.findall("./field/city_hall_new_art") if el.attrib.get("id") == ch_id)
            self.assertEqual(ch_el_f.attrib.get("output_fill"), "npc_01")

            # 3. Buy salary pack via `create city_automate2500`: credits auto, deducts gold, zero field rows, no field_sync
            gold_before = int(auth.repo.require_profile(pid)["gold"])
            count_before = len(auth.get_city(pid, room_id=0)["objects"])
            res_buy = auth.apply_legacy_batch(
                pid, [{"cmd_id": 9, "command": "create", "klass": "city_automate2500", "x": 0, "y": 0, "uxtime": self.clock[0]}]
            )
            self.assertEqual(res_buy["applied"][0]["status"], "automate_purchased")
            self.assertEqual(res_buy["applied"][0]["auto_gain"], 2500)
            self.assertFalse(res_buy["field_sync_required"])
            self.assertEqual(int(auth.repo.require_profile(pid)["gold"]), gold_before - 15)
            self.assertEqual(int(auth.repo.require_profile(pid)["auto_operations"]), 2550)
            self.assertEqual(len(auth.get_city(pid, room_id=0)["objects"]), count_before)
            ack_xml = ET.fromstring(
                command_ack_to_xml(pid, res_buy["server_time"], city=res_buy["city"], include_field=False)
            )
            self.assertEqual(ack_xml.attrib.get("auto"), "2550")

            # 4. Auto-collect clean (commercial) and pick (house) deduct `auto`, rejected cooldown does not
            objs = auth.get_city(pid, room_id=0)["objects"]
            burger_id = next(str(r["object_id"]) for r in objs if r["type_name"] == "burger_joint")
            house_id = next(str(r["object_id"]) for r in objs if r["type_name"] == "log_hut")
            res_auto = auth.apply_legacy_batch(
                pid,
                [
                    {"cmd_id": 10, "command": "clean", "item_id": burger_id, "auto": "2", "uxtime": self.clock[0]},
                    {"cmd_id": 11, "command": "pick", "item_id": house_id, "auto": "2", "uxtime": self.clock[0]},
                    # Duplicate immediately on cooldown must NOT deduct salary
                    {"cmd_id": 12, "command": "clean", "item_id": burger_id, "auto": "2", "uxtime": self.clock[0]},
                    {"cmd_id": 13, "command": "pick", "item_id": house_id, "auto": "2", "uxtime": self.clock[0]},
                ],
            )
            self.assertEqual(res_auto["applied"][0]["status"], "cleaned")
            self.assertEqual(res_auto["applied"][1]["status"], "picked")
            self.assertEqual(res_auto["applied"][2]["status"], "rejected_cooldown")
            self.assertEqual(res_auto["applied"][3]["status"], "rejected_cooldown")
            self.assertEqual(int(auth.repo.require_profile(pid)["auto_operations"]), 2546)

            # 5. Draining auto_operations to 0 omits `<country auto=...>` cleanly
            with auth.repo.transaction():
                auth.repo.adjust_auto_operations(pid, -2546)
            xml_zero = ET.fromstring(city_to_xml(auth.open_legacy_session(pid), self.template))
            self.assertNotIn("auto", xml_zero.attrib)

            # 6. Legacy phantom `city_automate2500` rows are deleted and credited idempotently on session open
            with auth.repo.transaction():
                for phantom_id in ("990001", "990002"):
                    auth.repo.upsert_object(
                        pid, phantom_id, room_id=0, type_name="city_automate2500", x=0, y=0, object_state="2"
                    )
            reloaded = auth.open_legacy_session(pid)
            self.assertEqual(reloaded["profile"]["auto_operations"], 5000)
            self.assertFalse(any(o["type_name"].startswith("city_automate") for o in reloaded["objects"]))
            xml_clean = ET.fromstring(city_to_xml(reloaded, self.template))
            self.assertEqual(xml_clean.attrib.get("auto"), "5000")
            self.assertEqual(xml_clean.findall("./field/city_automate2500"), [])
            # Second session open is an idempotent no-op
            reloaded2 = auth.open_legacy_session(pid)
            self.assertEqual(reloaded2["profile"]["auto_operations"], 5000)
        finally:
            auth.close()

    def test_repeatable_collection_quest_roll_reset_and_restart(self) -> None:
        """Repeatable quests (GSM/Train/Beltway) roll via roll_counter, reset resource to 0, and re-accept."""
        quests_yml = self.root / "repeatable_quests.yml"
        quests_yml.write_text(
            "quest10076264:\n"
            "  id: 10076264\n"
            "  reward:\n"
            "    complete:\n"
            "    - roll: 0\n"
            "      items:\n"
            "      - sim_card: {min_quantity: 1}\n"
            "      - gsm_resource1: {min_quantity: -1, reset_quantity: true}\n"
            "quest10076183: &gsm_quests_first\n"
            "  id: 10076183\n"
            "  restart_after_complete: true\n"
            "  auto_restart: true\n"
            "  reward:\n"
            "    complete:\n"
            "    - roll: 1000\n"
            "      enable_by_quest_tag: \"population_picker1_stage1_quest\"\n"
            "      items: &gsm_quests_drop1\n"
            "      - sim_card: {min_value: 1, max_value: 113, min_quantity: 1}\n"
            "      - usb_modem: {min_value: 314, max_value: 400, min_quantity: 1}\n"
            "    - roll: 1000\n"
            "      enable_by_quest_tag: \"population_picker1_stage4_quest\"\n"
            "      items: &gsm_quests_drop4\n"
            "      - sim_card: {min_value: 1, max_value: 146, min_quantity: 1}\n"
            "      - usb_modem: {min_value: 407, max_value: 520, min_quantity: 1}\n"
            "      - wifi_router: {min_value: 521, max_value: 598, min_quantity: 1}\n"
            "      - cellular_phone: {min_value: 599, max_value: 650, min_quantity: 1}\n"
            "    - roll: 0\n"
            "      items:\n"
            "      - gsm_resource1: {min_quantity: -5000, reset_quantity: true}\n"
            "    'complete@72074':\n"
            "    - roll: 1000\n"
            "      enable_by_quest_tag: \"population_picker1_stage4_quest\"\n"
            "      items:\n"
            "      - wifi_router: {min_value: 599, max_value: 650, min_quantity: 1}\n"
            "quest10076184: &gsm_quests\n"
            "  <<: *gsm_quests_first\n"
            "  id: 10076184\n"
            "  reward:\n"
            "    complete:\n"
            "    - roll: 0\n"
            "      items:\n"
            "      - gsm_resource2: {min_quantity: -5000, reset_quantity: true}\n"
            "    - roll: 1000\n"
            "      enable_by_quest_tag: \"population_picker1_stage4_quest\"\n"
            "      items: *gsm_quests_drop4\n"
            "quest9990001:\n"
            "  id: 9990001\n"
            "  reward:\n"
            "    complete:\n"
            "    - roll: 0\n"
            "      enable_by: test_tier2_unlock\n"
            "      items:\n"
            "      - brick: {min_quantity: 3, unlocker: test_tier3_unlock}\n",
            encoding="utf-8",
        )
        auth = LocalAuthority(self.root / "repeat_quests.db", city_quests_path=quests_yml)
        try:
            pid = "apk_e41557d7-54f8-424a-8b8d-22dd40158a06"
            auth.open_legacy_session(pid)
            self.assertTrue(auth.catalog_registry.is_repeatable_quest("10076183"))
            self.assertTrue(auth.catalog_registry.is_repeatable_quest("10076184"))
            self.assertFalse(auth.catalog_registry.is_repeatable_quest("10076264"))

            # Stage the exact stuck live-save scenario: stage4 tower on field, roll_counter=589,
            # gsm_resource1=28375, and 10076183 + 10076184 + non-repeatable 10076264 already completed.
            with auth.repo.transaction():
                auth.repo.upsert_object(
                    pid, "8645780", room_id=0, type_name="population_picker1_stage4", x=46, y=46, object_state="2"
                )
                auth.repo.set_roll_counter(pid, 589)
                auth.repo.set_resource(pid, "gsm_resource1", 28375)
                auth.repo.complete_quest(pid, "10076183", self.clock[0])
                auth.repo.complete_quest(pid, "10076184", self.clock[0])
                auth.repo.complete_quest(pid, "10076264", self.clock[0])

            # 1. quest_list_accept reactivates completed repeatable quests (10076184) without
            #    reactivating non-repeatable completed quests (10076264).
            res_acc = auth.apply_legacy_batch(
                pid,
                [{"cmd_id": 1, "command": "quest_list_accept", "ids": "10076184,10076264", "uxtime": self.clock[0]}],
            )
            q_statuses = {q["quest_id"]: q["status"] for q in res_acc["city"]["quests"]}
            self.assertEqual(q_statuses["10076184"], "active")
            self.assertEqual(q_statuses["10076264"], "completed")

            # 2. Completing 10076183 (even from legacy stuck completed state) + auto quest_accept in one batch:
            #    roll(1..1000, rc=589) == 508 -> usb_modem (407..520), gsm_resource1 resets 28375 -> 0,
            #    roll_counter advances strictly by +1 (disabled stage1 block does NOT burn a roll).
            res1 = auth.apply_legacy_batch(
                pid,
                [
                    {"cmd_id": 2, "command": "quest_complete", "quest_id": "10076183", "roll_counter": "589", "expired": "0", "uxtime": self.clock[0]},
                    {"cmd_id": 3, "command": "quest_accept", "quest_id": "10076183", "uxtime": self.clock[0]},
                ],
            )
            self.assertEqual(res1["applied"][0]["status"], "quest_completed")
            self.assertEqual(res1["applied"][0]["rewards"], {"usb_modem": 1})
            self.assertEqual(res1["applied"][0]["reset_resources"], {"gsm_resource1": 28375})
            self.assertEqual(res1["applied"][0]["roll_counter"], 590)
            self.assertTrue(res1["barn_sync_required"])
            self.assertEqual(res1["city"]["inventory"].get("usb_modem"), 1)
            self.assertEqual(res1["city"]["resources"].get("gsm_resource1"), 0)
            self.assertEqual(res1["city"]["profile"]["roll_counter"], 590)
            q_after1 = {q["quest_id"]: q for q in res1["city"]["quests"]}
            self.assertEqual(q_after1["10076183"]["status"], "active")
            self.assertEqual(q_after1["10076183"]["completed_at"], 0)

            # Verify command ACK XML exposes roll_counter=590, gsm_resource1=0, and usb_modem in <barn>
            ack1 = ET.fromstring(
                command_ack_to_xml(
                    pid, res1["server_time"], city=res1["city"], include_barn=res1["barn_sync_required"]
                )
            )
            self.assertEqual(ack1.attrib.get("roll_counter"), "590")
            self.assertEqual(ack1.attrib.get("gsm_resource1"), "0")
            self.assertIsNotNone(ack1.find("barn/usb_modem"))

            # 3. Second cycle: roll(1..1000, rc=590) == 623 -> cellular_phone (599..650 in 4.07 complete,
            #    NOT wifi_router from ignored post-4.07 'complete@72074').
            with auth.repo.transaction():
                auth.repo.set_resource(pid, "gsm_resource1", 5200)
            res2 = auth.apply_legacy_batch(
                pid,
                [
                    {"cmd_id": 4, "command": "quest_complete", "quest_id": "10076183", "roll_counter": "590", "expired": "0", "uxtime": self.clock[0]},
                    {"cmd_id": 5, "command": "quest_accept", "quest_id": "10076183", "uxtime": self.clock[0]},
                ],
            )
            self.assertEqual(res2["applied"][0]["status"], "quest_completed")
            self.assertEqual(res2["applied"][0]["rewards"], {"cellular_phone": 1})
            self.assertEqual(res2["city"]["inventory"].get("cellular_phone"), 1)
            self.assertEqual(res2["city"]["inventory"].get("wifi_router", 0), 0)
            self.assertEqual(res2["city"]["resources"].get("gsm_resource1"), 0)
            self.assertEqual(res2["city"]["profile"]["roll_counter"], 591)

            # 4. Non-repeatable quest with enable_by/unlocker gating
            with auth.repo.transaction():
                auth.repo.add_unlocked_item(pid, "test_tier2_unlock")
            res_eb = auth.apply_legacy_batch(
                pid, [{"cmd_id": 6, "command": "quest_complete", "quest_id": "9990001", "uxtime": self.clock[0]}]
            )
            self.assertEqual(res_eb["applied"][0]["rewards"], {"brick": 3})
            # Re-completing non-repeatable quest still returns quest_already_completed
            res_dup = auth.apply_legacy_batch(
                pid, [{"cmd_id": 7, "command": "quest_complete", "quest_id": "9990001", "uxtime": self.clock[0]}]
            )
            self.assertEqual(res_dup["applied"][0]["status"], "quest_already_completed")
        finally:
            auth.close()


if __name__ == "__main__":
    unittest.main()
