import json
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

from megapolis_local_service import LocalAuthority
from megapolis_local_service.catalog import CatalogRegistry
from megapolis_local_service.gateway import parse_cached_commands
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


class LegacySyncAndTimerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.db_path = self.root / "megapolis.db"
        self.catalog = Path(__file__).parents[1] / "content" / "catalog.json"
        self.template = DEFAULT_CITY_XML.read_bytes()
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
        resp = self.authority.handle_command(
            {
                "command_id": f"load-{profile_id}",
                "profile_id": profile_id,
                "command": "profile_load",
                "params": {"display_name": profile_id},
            }
        )
        self.assertTrue(resp["ok"])

    def test_bus_station_relocation_preserves_saved_construction(self) -> None:
        profile_id = "apk_bus_station_relocation"
        self._ensure_apk_profile(profile_id)
        repo = self.authority.repo
        with repo.transaction():
            repo.upsert_object(
                profile_id, "8645701", type_name="bus_station_new_buildsite_real",
                x=-28, y=73, room_id=0, object_state="2", extra_attrs={"progress": "3"},
            )
            repo.upsert_object(
                profile_id, "8645702", type_name="bus_station_road", x=-26, y=70, room_id=0,
            )
        original = dict(repo.get_object(profile_id, "8645701"))

        self.authority.ensure_profile(profile_id)
        self.assertEqual(
            dict(repo.get_object(profile_id, "8645701")),
            {**original, "x": 30, "y": 73},
        )
        road = repo.get_object(profile_id, "8645702")
        self.assertEqual((road["x"], road["y"]), (32, 70))
        with repo.transaction():
            self.assertEqual(repo.migrate_legacy_unsupported_objects(profile_id)["migrated"], 0)

    def test_item_only_adaptation_preserves_contract_assistance_bonus(self) -> None:
        import struct
        from unittest.mock import patch

        from megapolis_local_service import abba_adapter

        pack_dict = abba_adapter._encode_abba2_dict
        names = (b"test_contract", b"slot_contract_base", b"slots", b"test_building")
        pool = b"\0".join(names) + b"\0"
        offsets = [0, *(sum(len(name) + 1 for name in names[:i]) for i in range(1, len(names)))]

        def integer(value: int) -> bytes:
            return struct.pack("<Bi", 4, value)

        def string(index: int) -> bytes:
            return struct.pack("<BI", 8, index)

        slots = pack_dict([(10022, string(3)), (10023, integer(8)),
                           (10024, integer(0)), (10025, integer(600))])
        contract = pack_dict([(58, string(0)), (59, string(1)), (24, integer(203000)),
                              (10011, string(2)), (10020, pack_dict([(10021, slots)]))])
        strings = pack_dict([
            (1, bytes([0x42, len(pool)]) + pool),
            (2, bytes([0x44, len(offsets)]) + struct.pack("<4I", *offsets)),
        ])
        source = self.root / "city_items_2.bin"
        adapted = self.root / "city_items_2_407.bin"
        source.write_bytes(b"abba\x02\x00\x00\x00" + pack_dict([
            (1, contract), (2, pack_dict([(58, string(3))])), (500, strings),
        ]))
        (self.root / "city_hierarchy_407.yml").write_text(
            "contract_request_map:\n  test_contract: visit_test_contract\n", encoding="utf-8",
        )
        (self.root / "city_requests.yml").write_text(
            "requests:\n  visit_test_contract:\n    request_type: visit\n    subtype: help_contract\n",
            encoding="utf-8",
        )
        with patch("sys.argv", ["abba_adapter", str(source), str(adapted)]), patch("sys.stdout"):
            abba_adapter.main()
        self.assertIn(struct.pack("<H", 10025) + integer(30450), adapted.read_bytes())

    def test_contract_assistance_survives_reload_and_pays_once(self) -> None:
        from megapolis_local_service.models import SOLO_NPC_ROSTER

        profile = "apk_test_player"
        factory = "8645157"
        contract = "dev_without_screen_displays"
        request = f"visit_{contract}"
        friends = [npc["user_id"] for npc in SOLO_NPC_ROSTER[:3]]
        catalog = self.root / "legacy.json"
        catalog.write_text(json.dumps({
            "objects": {
                contract: {"superclass": "slot_contract_base", "type_id": 10015124,
                           "cost_buy_game": 47000, "cost_sell_game": 203000,
                           "stage_length": 32400000},
                "machine_shop_new": {"contracts": [contract]},
            },
            "configs": {"contract_assistance": {
                contract: {"request": request, "variants": {"machine_shop_new": ["machine_shop", 2]},
                           "bonus_coins": 30450},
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
            return {"command": command, "cmd_id": cmd_id, "item_id": factory,
                    "uxtime": self.clock[0], **fields}

        reload_authority()
        self._ensure_apk_profile(profile)
        invite = cmd("send_request", 2, name=request, friend_ids=",".join([friends[0], friends[0], "bad", *friends[1:]]))
        result = self.authority.apply_legacy_batch(profile, [cmd("put", 1, klass=contract), invite])
        self.assertEqual(result["applied"][1]["accepted"], friends[:2])
        visitors = {factory: friends[:2]}
        ack = ET.fromstring(command_ack_to_xml(profile, self.clock[0], city=result["city"]))
        self.assertIsNone(ack.find("field"))
        self.assertEqual(json.loads(ack.get("visitors")), visitors)
        self.assertEqual(self.authority.apply_legacy_batch(profile, [invite])["skipped"], [2])
        reload_authority()
        city = self.authority.ensure_profile(profile)
        self.assertEqual(json.loads(ET.fromstring(city_to_xml(city)).get("visitors")), visitors)
        result = self.authority.apply_legacy_batch(profile, [cmd("send_request", 3, name=request, friend_ids=friends[2], room_id=1)])
        self.assertEqual(result["applied"][0]["status"], "object_not_found")
        self.assertEqual(result["city"]["visitors"], visitors)
        self.clock[0] += 32400
        before = self.authority.ensure_profile(profile)["profile"]["coins"]
        result = self.authority.apply_legacy_batch(profile, [cmd("pick", 4), cmd("pick", 5)])
        self.assertEqual(result["applied"][0]["coins_gain"], 263900)
        self.assertEqual(result["city"]["profile"]["coins"] - before, 263900)
        self.assertEqual(result["city"]["visitors"], {})

        result = self.authority.apply_legacy_batch(profile, [
            cmd("put", 6, klass=contract),
            cmd("send_request", 7, name=request, friend_ids=friends[2]),
            cmd("cancel", 8),
        ])
        self.assertEqual(result["applied"][1]["accepted"], friends[2:])
        self.assertEqual(result["applied"][2]["refund_coins"], 23500)
        self.assertEqual(result["city"]["visitors"], {})

    def test_apk_seed_and_log_hut_pick_cooldown_prevents_infinite_farming(self) -> None:
        self._ensure_apk_profile()
        city = self.authority.get_city("apk_test_player")
        self.assertEqual(len(city["objects"]), 54)
        self.assertEqual(city["profile"]["population"], 1115)
        self.assertEqual(city["profile"]["exp"], 6)

        # 1st pick succeeds -> +10 pop, +1 exp, state=3, 300s cooldown
        res1 = self.authority.apply_legacy_batch(
            "apk_test_player",
            [{"command": "pick", "cmd_id": "1", "item_id": "8645139", "uxtime": str(self.clock[0])}],
        )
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
        res2 = self.authority.apply_legacy_batch(
            "apk_test_player",
            [
                {"command": "mass_tick", "cmd_id": "2", "item_ids": "8645139", "uxtime": str(self.clock[0])},
                {"command": "pick", "cmd_id": "3", "item_id": "8645139", "uxtime": str(self.clock[0])},
            ],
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
        res3 = self.authority.apply_legacy_batch(
            "apk_test_player",
            [{"command": "pick", "cmd_id": "4", "item_id": "8645139", "uxtime": str(self.clock[0])}],
        )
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
            self.authority.repo.upsert_object(
                profile_id, villa_id, type_name="villa_be", x=46, y=51, object_state="2"
            )

        loaded = self.authority.open_legacy_session(profile_id)
        villa = ET.fromstring(city_to_xml(loaded, self.template)).find(f"./field/villa_be[@id='{villa_id}']")
        self.assertEqual(villa.get("output_fill"), "1800")
        self.assertEqual(loaded["profile"]["population"], 1115)

        pick = {"command": "pick", "cmd_id": 1, "item_id": villa_id}
        harvested = self.authority.apply_legacy_batch(profile_id, [pick])
        self.assertEqual(harvested["applied"][0]["status"], "picked")
        self.assertEqual(harvested["applied"][0]["population_gain"], 1800)
        self.assertEqual(harvested["applied"][0]["exp_gain"], 100)
        replay = self.authority.apply_legacy_batch(profile_id, [pick])
        self.assertEqual(replay["skipped"], [1])

        self.clock[0] += 1
        reloaded = self.authority.open_legacy_session(profile_id)
        villa = ET.fromstring(city_to_xml(reloaded, self.template)).find(f"./field/villa_be[@id='{villa_id}']")
        self.assertEqual(villa.get("state"), "3")
        self.assertEqual(villa.get("output_fill"), "0")
        self.assertEqual(villa.get("process_end"), "71999000")
        premature = self.authority.apply_legacy_batch(profile_id, [pick])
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
            self.authority.repo.upsert_object(
                pid, old_id, type_name=type_name, x=43, y=54, object_state="2"
            )
            self.authority.repo.add_barn_item(pid, type_name, 1, now_sec=self.clock[0])

        placed = self.authority.apply_legacy_batch(pid, [
            {"cmd_id": 1, "command": "receive_item_from_barn", "klass": type_name, "x": 47, "y": 52},
        ])
        new_id = placed["applied"][0]["object_id"]
        self.assertNotIn(type_name, placed["city"]["inventory"])
        self.assertEqual(self.authority.repo.get_object(pid, old_id)["object_state"], "5")
        self.assertEqual(self.authority.repo.get_object(pid, new_id)["object_state"], "1")
        initial = placed["city"]["profile"]

        self.clock[0] += 60
        batch = [
            {"cmd_id": 2, "command": "clean", "item_id": old_id},
            {"cmd_id": 3, "command": "clean", "item_id": new_id},
        ]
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
        self.assertEqual(
            [a["status"] for a in premature["applied"]], ["rejected_cooldown", "rejected_cooldown"]
        )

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
        self.assertEqual(len(reloaded["objects"]), 55)  # 54 starter + 1 created road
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
        # 54 + 2 new roads - 1 sold log_hut = 55; log_hut sell refund = +400 coins!
        self.assertEqual(len(res["city"]["objects"]), 55)
        self.assertEqual(res["city"]["profile"]["coins"], 41700)
        self.assertFalse(any(o["object_id"] == "8645140" for o in res["city"]["objects"]))

    def test_session_epoch_allows_cmd_id_reset_after_cold_restart(self) -> None:
        self._ensure_apk_profile()
        # Session 1 commits cmd_id=1 on log_hut 8645139
        r1 = self.authority.apply_legacy_batch(
            "apk_test_player",
            [{"command": "pick", "cmd_id": "1", "item_id": "8645139", "uxtime": str(self.clock[0])}],
        )
        self.assertEqual(r1["city"]["profile"]["population"], 1125)
        # Intra-session retry of cmd_id=1 is skipped
        r1_dup = self.authority.apply_legacy_batch(
            "apk_test_player",
            [{"command": "pick", "cmd_id": "1", "item_id": "8645139", "uxtime": str(self.clock[0])}],
        )
        self.assertEqual(r1_dup["skipped"], [1])

        # Cold restart calls /get_user_stat -> begin_legacy_session(), client resets cmd_id to 1!
        self.authority.begin_legacy_session("apk_test_player")
        self.clock[0] += 30
        r2 = self.authority.apply_legacy_batch(
            "apk_test_player",
            [{"command": "pick", "cmd_id": "1", "item_id": "8645140", "uxtime": str(self.clock[0])}],
        )
        self.assertEqual(r2["skipped"], [])
        self.assertEqual(r2["applied"][0]["status"], "picked")
        self.assertEqual(r2["city"]["profile"]["population"], 1135)

    def test_abba_adapter_remaps_building_place_and_nested_container_keys(self) -> None:
        import struct
        from megapolis_local_service.abba_adapter import adapt_city_items_for_407

        # Build a minimal synthetic abba v2 binary with one object carrying the
        # shifted container keys that previously broke sqc_city_buildingplace_info::read_from.
        def pack_str(idx: int) -> bytes:
            return b"\x08" + struct.pack("<I", idx)

        def pack_dict(entries: list[tuple[int, bytes]]) -> bytes:
            out = bytearray([0x40, len(entries)])
            for k, v in entries:
                out += struct.pack("<H", k) + v
            return bytes(out)

        obj_bytes = pack_dict([
            (73, pack_dict([(74, pack_str(0))])),
            (75, b"\x49\x04\x00\x00\x00\x00"),  # arr_09 len=4
            (76, pack_dict([(77, pack_str(1))])),
            (94, pack_dict([(93, pack_dict([(91, pack_str(2)), (92, pack_str(3))]))])),
            (111, pack_dict([(112, pack_str(4))])),
            (146, pack_dict([(147, pack_str(5))])),
            (12350, pack_dict([(75, pack_str(0))])),  # non-remapped subtree must remain untouched
        ])
        pool = b"a\x00b\x00c\x00d\x00e\x00f\x00"
        offs = struct.pack("<6I", 0, 2, 4, 6, 8, 10)
        str_node = pack_dict([
            (1, b"\x42" + bytes([len(pool)]) + pool),
            (2, b"\x44" + bytes([6]) + offs),
        ])
        root_bytes = b"abba" + struct.pack("<I", 2) + pack_dict([(1, obj_bytes), (500, str_node)])

        src = self.root / "raw.bin"
        dst = self.root / "adapted.bin"
        src.write_bytes(root_bytes)
        report = adapt_city_items_for_407(src, dst)
        self.assertEqual(report["size"], len(root_bytes))
        self.assertEqual(report["objects_scanned"], 1)
        self.assertEqual(report["keys_remapped"], 6)
        self.assertEqual(report["nested_keys_remapped"], 7)

        # Decode top-level and nested keys of object 1 to verify exact 4.07 IDs
        out = dst.read_bytes()
        # Skip header(8) + root tag/cnt(2) + root_key(2) + obj tag/cnt(2) = 14
        pos = 14
        k72 = struct.unpack_from("<H", out, pos)[0]
        self.assertEqual(k72, 72)
        ck73 = struct.unpack_from("<H", out, pos + 4)[0]
        self.assertEqual(ck73, 73)
        # Verify 12350 subtree key 75 stayed 75
        idx_12350 = out.index(struct.pack("<H", 12350))
        self.assertEqual(struct.unpack_from("<H", out, idx_12350 + 4)[0], 75)

    def test_abba_adapter_injects_key_10436_and_merges_hierarchy(self) -> None:
        import struct
        from megapolis_local_service.abba_adapter import (
            BUILDING_PLACE_REQUIRE_MODE_KEY,
            adapt_city_hierarchy_for_407,
            adapt_city_items_for_407,
        )

        def pack_str(idx: int) -> bytes:
            return b"\x08" + struct.pack("<I", idx)

        def pack_dict(entries: list[tuple[int, bytes]]) -> bytes:
            out = bytearray([0x40, len(entries)])
            for k, v in entries:
                out += struct.pack("<H", k) + v
            return bytes(out)

        # Strings: 0=auto_creatable_building_place, 1=building_place, 2=unlock_x
        pool = b"auto_creatable_building_place\x00building_place\x00unlock_x\x00"
        offs = struct.pack("<3I", 0, 30, 45)
        str_node = pack_dict([
            (1, b"\x42" + bytes([len(pool)]) + pool),
            (2, b"\x44" + bytes([3]) + offs),
        ])
        obj_auto = pack_dict([(59, pack_str(0)), (76, pack_dict([(77, pack_str(2))]))])
        obj_bp_req = pack_dict([(59, pack_str(1)), (76, pack_dict([(77, pack_str(2))]))])
        obj_bp_free = pack_dict([(59, pack_str(1)), (76, pack_dict([]))])
        root_bytes = b"abba" + struct.pack("<I", 2) + pack_dict([
            (1, obj_auto),
            (2, obj_bp_req),
            (3, obj_bp_free),
            (500, str_node),
        ])
        src = self.root / "bp_raw.bin"
        dst = self.root / "bp_407.bin"
        src.write_bytes(root_bytes)

        report = adapt_city_items_for_407(src, dst)
        self.assertEqual(report["require_mode_injected"], 2)
        out = dst.read_bytes()
        expected_kv = struct.pack("<HBi", BUILDING_PLACE_REQUIRE_MODE_KEY, 0x04, 1)
        self.assertEqual(out.count(expected_kv), 2)

        # Hierarchy + drawings merge
        h_yml = self.root / "city_hierarchy.yml"
        d_yml = self.root / "drawings.yml"
        m_yml = self.root / "city_hierarchy_407.yml"
        h_yml.write_text("hierarchy:\n  building_place: []\n", encoding="utf-8")
        d_yml.write_text("drawing:\n  auto_build_place:\n    - \"bridge_place\"\n", encoding="utf-8")
        h_report = adapt_city_hierarchy_for_407(h_yml, d_yml, m_yml)
        self.assertTrue(h_report["appended_drawing_section"])
        merged_txt = m_yml.read_text(encoding="utf-8")
        self.assertIn("hierarchy:", merged_txt)
        self.assertIn("drawing:", merged_txt)
        self.assertIn("bridge_place", merged_txt)

    def test_abba_adapter_restores_warehouse_construction_action_for_materials(self) -> None:
        import struct

        from megapolis_local_service.abba_adapter import (
            _encode_abba2_dict,
            _encode_array_header,
            adapt_city_items_for_407,
        )

        strings = (
            "materials", "craft_line_materials", "craft_materials", "houses",
            "city_object_base", "craft_line_material_base",
        )
        pool = bytearray()
        offsets = []
        for value in strings:
            offsets.append(len(pool))
            pool.extend(value.encode() + b"\0")
        string_table = _encode_abba2_dict([
            (1, _encode_array_header(0x09, len(pool)) + pool),
            (2, _encode_array_header(0x04, len(offsets)) + struct.pack("<6I", *offsets)),
        ])

        def objects(department_key: int, action_key: int, craft_dept: int, material_override: int) -> bytes:
            return _encode_abba2_dict([
                (60, _encode_abba2_dict([
                    (59, struct.pack("<BI", 8, superclass)),
                    (department_key, struct.pack("<BI", 8, department)),
                    (action_key, bytes((1, override))),
                ]))
                for department, superclass, override in (
                    (0, 4, material_override), (craft_dept, 5, material_override), (3, 4, 1),
                )
            ] + [(500, string_table)])

        src = self.root / "warehouse_raw.bin"
        dst = self.root / "warehouse_407.bin"
        header = b"abba\x02\x00\x00\x00"
        src.write_bytes(header + objects(82, 120, craft_dept=1, material_override=1))

        report = adapt_city_items_for_407(src, dst)

        self.assertEqual(report["warehouse_material_actions_restored"], 2)
        self.assertEqual(dst.read_bytes(), header + objects(81, 119, craft_dept=2, material_override=0))

    def test_buildsite_material_attachment_barn_xml_and_stage_upgrade_persistence(self) -> None:
        self._ensure_apk_profile()
        # 1) Add materials to barn and place bridge_buildsite (requires brick:4, rope:6, steel_girder:2 -> bridge)
        res_setup = self.authority.apply_legacy_batch(
            "apk_test_player",
            [
                {"command": "create_to_barn", "cmd_id": "1", "klass": "brick", "quantity": "4", "uxtime": str(self.clock[0])},
                {"command": "create_to_barn", "cmd_id": "2", "klass": "rope", "quantity": "2", "uxtime": str(self.clock[0])},
                {"command": "create", "cmd_id": "3", "klass": "bridge_buildsite", "x": "42", "y": "52", "item_id": "99001", "uxtime": str(self.clock[0])},
            ],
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
        res_attach = self.authority.apply_legacy_batch(
            "apk_test_player",
            [
                {"command": "apply_item_from_barn", "cmd_id": "4", "item_id": "99001", "barn_id": barn_brick_id, "klass": "brick", "uxtime": str(self.clock[0])},
                {"command": "apply_item", "cmd_id": "5", "item_id": "99001", "klass": "brick", "source": "barn", "uxtime": str(self.clock[0])},
                {"command": "apply", "cmd_id": "6", "item_id": "99001", "klass": "steel_girder", "uxtime": str(self.clock[0])},
            ],
        )
        self.assertFalse(res_attach["needs_resync"])
        self.assertEqual(res_attach["city"]["inventory"]["brick"], 2)
        bridge_bs = next(o for o in res_attach["city"]["objects"] if o["object_id"] == "99001")
        self.assertEqual(bridge_bs["input_fill"], "brick:2,steel_girder:1")

        # Premature complete_build MUST reject with missing materials and request resync!
        res_early = self.authority.apply_legacy_batch(
            "apk_test_player",
            [{"command": "complete_build", "cmd_id": "7", "item_id": "99001", "uxtime": str(self.clock[0])}],
        )
        self.assertTrue(res_early["needs_resync"])
        self.assertEqual(res_early["applied"][0]["status"], "rejected_missing_materials")
        self.assertEqual(res_early["applied"][0]["missing"], {"brick": 2, "rope": 6, "steel_girder": 1})

        # Cold restart SQLite -> attached input_fill & barn survive cleanly + XML emits 4.07 type_id:count!
        self.authority.close()
        self.authority = self._open_authority()
        reloaded = self.authority.get_city("apk_test_player")
        xml_mid = ET.fromstring(
            city_to_xml(
                reloaded,
                self.template,
                type_id_resolver=self.authority.type_id_for,
            )
        )
        bs_elem = xml_mid.find("./field/bridge_buildsite[@id='99001']")
        self.assertIsNotNone(bs_elem)
        brick_tid = self.authority.type_id_for("brick")
        girder_tid = self.authority.type_id_for("steel_girder")
        self.assertEqual(bs_elem.attrib["input_fill"], f"{brick_tid}:2,{girder_tid}:1")

        # 3) Buy all remaining materials -> auto-upgrades bridge_buildsite -> bridge (matching live 4.07 APK)
        self.authority.begin_legacy_session("apk_test_player")
        res_done = self.authority.apply_legacy_batch(
            "apk_test_player",
            [
                {"command": "buy_all_materials", "cmd_id": "1", "item_id": "99001", "uxtime": str(self.clock[0])},
            ],
        )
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
        res_sell = self.authority.apply_legacy_batch(
            "apk_test_player",
            [
                {"command": "sell_barn", "cmd_id": "3", "klass": "brick", "quantity": "2", "uxtime": str(self.clock[0])},
                {"command": "sell_barn", "cmd_id": "4", "klass": "rope", "quantity": "2", "uxtime": str(self.clock[0])},
            ],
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
        res1 = self.authority.apply_legacy_batch(
            "apk_test_player",
            [
                {"command": "create", "cmd_id": "1", "klass": "passenger_airplane1_buildsite", "x": "-1", "y": "-44", "uxtime": str(self.clock[0])},
                {"command": "put_contract", "cmd_id": "2", "item_id": "-998912", "klass": "air_walk1", "route": "city_a,city_b", "uxtime": str(self.clock[0])},
            ],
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
        res_early = self.authority.apply_legacy_batch(
            "apk_test_player",
            [{"command": "pick", "cmd_id": "3", "item_id": plane_id, "uxtime": str(self.clock[0])}],
        )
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
        xml_landed = ET.fromstring(
            city_to_xml(landed_city, self.template, type_id_resolver=self.authority.type_id_for)
        )
        plane_xml = xml_landed.find(f"./field/passenger_airplane1_buildsite[@id='{plane_id}']")
        self.assertIsNotNone(plane_xml)
        self.assertEqual(plane_xml.attrib["state"], "4")
        expected_cid = str(self.authority.type_id_for("air_walk1"))
        self.assertEqual(plane_xml.attrib["contract_output"], expected_cid)
        self.assertEqual(plane_xml.attrib["contract_id"], expected_cid)
        coins_before_pick = landed_city["profile"]["coins"]

        # 2) Collect landed 2-stop flight -> +27000 coins (13500 * 2) & +200 exp, then upgrade plane buildsite -> stage1 -> stage2!
        self.authority.begin_legacy_session("apk_test_player")
        res_pick_and_up = self.authority.apply_legacy_batch(
            "apk_test_player",
            [
                {"command": "pick", "cmd_id": "1", "item_id": plane_id, "uxtime": str(self.clock[0])},
                {"command": "buy_all_items", "cmd_id": "2", "item_id": plane_id, "uxtime": str(self.clock[0])},
                {"command": "complete_build_without_materials", "cmd_id": "3", "item_id": plane_id, "uxtime": str(self.clock[0])},
            ],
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

    def test_adapt_object_images_zip_patches_airport_lua_idempotently(self) -> None:
        import zipfile
        from megapolis_local_service.abba_adapter import adapt_object_images_zip_for_407

        zp = self.root / "object_images.city@2x.zip"
        with zipfile.ZipFile(zp, "w") as zf:
            zf.writestr("scripts2/airport_new_plane.lua", "if get_table_size(t) > 0 then end\n")
            zf.writestr(
                "scripts2/craft_helicopter.lua",
                'local model = get_skins_manager():get_skin_for_item("craft_helicopter")\n',
            )
            zf.writestr(
                "city_map_dlg.lua",
                "require('city_map_dlg_buttons')\nif zone_btn then\n\tif framework:is_enable_map_warp_tool() then\n\t\tzone_btn.alpha = 0.5\n\tend\nend\n",
            )
            zf.writestr(
                "city_map_dlg_buttons.lua",
                "function get_fast_move_button()\n\treturn fast_move_button_ru\nend\n",
            )
            zf.writestr(
                "city_map_dlg_notification_scripting.lua",
                "function update_map_button()\n\tframework:country_view():update_hud_buttons()\nend\n",
            )
            zf.writestr(
                "regional_route_sounds_impl.lua",
                "local regional_route = {}\nreturn regional_route\n",
            )
            zf.writestr("beltway_map_dlg.lua", "return beltway_params.collection_profit_percent\n")
            zf.writestr("other.txt", "hello")

        r1 = adapt_object_images_zip_for_407(zp)
        self.assertTrue(r1["patched"])
        self.assertFalse(r1["already_patched"])
        with zipfile.ZipFile(zp, "r") as zf:
            self.assertNotIn("beltway_map_dlg.lua", zf.namelist())
            patched_lua = zf.read("scripts2/airport_new_plane.lua").decode("utf-8")
            self.assertIn("local get_table_size", patched_lua)
            patched_heli = zf.read("scripts2/craft_helicopter.lua").decode("utf-8")
            self.assertIn("_sm and _sm:get_skin_for_item", patched_heli)
            patched_map = zf.read("city_map_dlg.lua").decode("utf-8")
            self.assertIn("framework.is_enable_map_warp_tool and framework:is_enable_map_warp_tool()", patched_map)
            self.assertNotIn("if framework:is_enable_map_warp_tool() then", patched_map)
            self.assertIn('name = "uber_telecom"', patched_map)
            self.assertIn('name = "train"', patched_map)
            patched_btns = zf.read("city_map_dlg_buttons.lua").decode("utf-8")
            self.assertIn('name = "uber_telecom"', patched_btns)
            self.assertIn('name = "train"', patched_btns)
            patched_notify = zf.read("city_map_dlg_notification_scripting.lua").decode("utf-8")
            self.assertIn("_cv:update_map_button()", patched_notify)
            self.assertNotIn("framework:country_view():update_hud_buttons()", patched_notify)
            sounds = zf.read("regional_route_sounds_impl.lua").decode("utf-8")
            self.assertIn("play_loop_impl = regional_route.play_loop_impl\n", sounds)
            self.assertIn("stop_loop_impl = regional_route.stop_loop_impl\n", sounds)
            self.assertTrue(sounds.strip().endswith("return regional_route"))
            self.assertEqual(zf.read("other.txt"), b"hello")

        # Second run is strictly idempotent
        r2 = adapt_object_images_zip_for_407(zp)
        self.assertFalse(r2["patched"])
        self.assertTrue(r2["already_patched"])

    def test_gateway_does_not_return_empty_fixture_for_missing_icity_plist(self) -> None:
        from megapolis_local_service.gateway import GatewayHandler

        static_root = self.root / "static"
        static_root.mkdir(parents=True, exist_ok=True)
        cache_dir = self.root / "cdn_cache"
        cache_dir.mkdir(parents=True, exist_ok=True)

        responses: list[tuple[int, bytes, str]] = []

        class DummyHandler(GatewayHandler):
            def __init__(self) -> None:
                pass

            def _write_bytes(self, status: int, encoded: bytes, content_type: str) -> None:
                responses.append((status, encoded, content_type))

        DummyHandler.static_root = static_root
        DummyHandler.cdn_cache_dir = cache_dir
        DummyHandler.cdn_upstream = None
        DummyHandler.static_audit_path = None
        DummyHandler.static_dump_dir = None

        h = DummyHandler()
        # Missing /iCity/*.plist must NOT return HTTP 200 empty <dict/> fixture
        self.assertFalse(h._serve_static("/iCity/missing_anim.plist"))
        self.assertEqual(responses, [])

        # Cached /iCity/*.plist is served cleanly from disk cache
        cached_plist = cache_dir / "iCity" / "cached_anim.plist"
        cached_plist.parent.mkdir(parents=True, exist_ok=True)
        cached_plist.write_bytes(b"<plist><dict><key>ok</key></dict></plist>")
        self.assertTrue(h._serve_static("/iCity/cached_anim.plist"))
        self.assertEqual(len(responses), 1)
        self.assertEqual(responses[0][0], 200)
        self.assertIn(b"<key>ok</key>", responses[0][1])

    def test_gateway_preserves_sqa1_for_nqm_and_converts_zip(self) -> None:
        import struct
        from unittest.mock import patch
        from megapolis_local_service.gateway import GatewayHandler

        # Build a minimal valid SQA\x01 archive containing one uncompressed file "info.xml"
        payload = b"<model/>"
        name_bytes = b"info.xml\x00"
        rec_sz = 16 + len(name_bytes)
        toc_size = rec_sz
        data_off = 16 + toc_size
        sqa1_bytes = (
            struct.pack("<4sIII", b"SQA\x01", data_off + len(payload), toc_size, 0)
            + struct.pack("<HHIII", rec_sz, 0, data_off, len(payload), len(payload))
            + name_bytes
            + payload
        )

        class FakeResp:
            headers = {}

            def read(self) -> bytes:
                return sqa1_bytes

            def __enter__(self) -> "FakeResp":
                return self

            def __exit__(self, *_args: object) -> bool:
                return False

        cache_dir = self.root / "cdn_cache_sqa1"
        cache_dir.mkdir(parents=True, exist_ok=True)

        class DummyHandler(GatewayHandler):
            def __init__(self) -> None:
                pass

        DummyHandler.cdn_cache_dir = cache_dir
        DummyHandler.cdn_upstream = "https://cdn.example.invalid"
        DummyHandler.cdn_negative_cache = set()
        h = DummyHandler()

        with patch("urllib.request.urlopen", return_value=FakeResp()):
            nqm_res = h._serve_cdn_cached("iCity/etc/test_plane.nqm")
            zip_res = h._serve_cdn_cached("iCity/ui/test_bundle.zip")

        self.assertIsNotNone(nqm_res)
        self.assertIsNotNone(zip_res)
        assert nqm_res is not None and zip_res is not None
        # .nqm MUST remain native SQA\x01 so 4.07's 3D GPU texture uploader succeeds
        self.assertEqual(nqm_res[0][:4], b"SQA\x01")
        self.assertEqual((cache_dir / "iCity/etc/test_plane.nqm").read_bytes()[:4], b"SQA\x01")
        # .zip UI bundles MUST be converted to standard PKZIP for sqc_zip_bundle
        self.assertEqual(zip_res[0][:4], b"PK\x03\x04")
        self.assertEqual((cache_dir / "iCity/ui/test_bundle.zip").read_bytes()[:4], b"PK\x03\x04")

    def test_adapt_city_earth_unwraps_overlay_variant_maps(self) -> None:
        import json
        from megapolis_local_service.abba_adapter import adapt_city_earth_for_407
        from megapolis_local_service.gateway import GatewayHandler

        src = self.root / "city_earth.dat"
        dst = self.root / "city_earth_407.dat"
        sample = {
            "descriptor": {
                "version": 1,
                "rooms": [
                    {
                        "common": {"prefix": "earth_0"},
                        "overlays": {
                            "airport": {
                                "prefix": "a",
                                "rect": [102, 92, 4, 2],
                                "variants": {
                                    "data": {
                                        "map": ["0110", "1111"],
                                        "source_img": "Earth/overlay/flying_field.png",
                                        "source_img_offset": [0, 0],
                                    }
                                },
                            }
                        },
                    }
                ],
            }
        }
        src.write_text(json.dumps(sample), encoding="utf-8")
        rep = adapt_city_earth_for_407(src, dst)
        self.assertEqual(rep["overlays_scanned"], 1)
        self.assertEqual(rep["variants_unwrapped"], 1)
        out = json.loads(dst.read_text(encoding="utf-8"))
        self.assertEqual(
            out["descriptor"]["rooms"][0]["overlays"]["airport"]["variants"]["data"],
            ["0110", "1111"],
        )

        # Verify gateway serves city_earth_407.dat when city_earth.dat is requested
        responses: list[tuple[int, bytes, str]] = []

        class DummyHandler(GatewayHandler):
            def __init__(self) -> None:
                pass

            def _write_bytes(self, status: int, encoded: bytes, content_type: str) -> None:
                responses.append((status, encoded, content_type))

        DummyHandler.static_root = self.root
        DummyHandler.cdn_cache_dir = None
        DummyHandler.cdn_upstream = None
        DummyHandler.static_audit_path = None
        DummyHandler.static_dump_dir = None
        h = DummyHandler()
        self.assertTrue(h._serve_static("/city_earth.dat"))
        self.assertEqual(responses[0][0], 200)
        served = json.loads(responses[0][1].decode("utf-8"))
        self.assertEqual(
            served["descriptor"]["rooms"][0]["overlays"]["airport"]["variants"]["data"],
            ["0110", "1111"],
        )
        self.assertNotEqual(dst.stat().st_size % 8192, 0)

        # Verify gateway also prefers iCity/textures_2_png.plist over iCity/textures_2.plist
        icity_dir = self.root / "iCity"
        icity_dir.mkdir(parents=True, exist_ok=True)
        (icity_dir / "textures_2.plist").write_bytes(b"RAW_SQI_PLIST")
        (icity_dir / "textures_2_png.plist").write_bytes(b"PNG_ADAPTED_PLIST")
        responses.clear()
        self.assertTrue(h._serve_static("/iCity/textures_2.plist"))
        self.assertEqual(responses[0][0], 200)
        self.assertEqual(responses[0][1], b"PNG_ADAPTED_PLIST")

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

        r1 = self.authority.apply_legacy_batch(
            pid,
            [{"cmd_id": 1, "command": "create", "klass": "city_expand11_acts", "uxtime": self.clock[0]}],
        )
        self.assertEqual(r1["applied"][0]["status"], "expanded")
        self.assertEqual(r1["applied"][0]["deeds_spent"], 2)
        self.assertTrue(r1["field_sync_required"])
        self.assertEqual(r1["city"]["inventory"].get("act_of_expanding", 0), 0)
        self.assertEqual(r1["city"]["room_state"]["bounds"]["size_x"], {"x": 44, "y": 44, "width": 11, "height": 11})

        # Expand 11 -> 13 via megabucks (`city_expand13_real`, cost_buy_real=3; starter gold=3).
        r2 = self.authority.apply_legacy_batch(
            pid,
            [{"cmd_id": 2, "command": "buy_expand", "klass": "city_expand13_real", "uxtime": self.clock[0]}],
        )
        self.assertEqual(r2["applied"][0]["status"], "expanded")
        self.assertEqual(r2["applied"][0]["gold_spent"], 3)
        self.assertEqual(r2["city"]["profile"]["gold"], 0)
        self.assertEqual(r2["city"]["room_state"]["bounds"]["size_x"], {"x": 43, "y": 43, "width": 13, "height": 13})

        # Verify persistence across cold SQLite restart and XML serialization (`<field>` bounds, NO synthetic `room_information`).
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
        self.assertNotIn("room_information", root.attrib)

    def test_multi_room_unlock_seed_isolation_and_persistence(self) -> None:
        pid = "apk_multi_room"
        self.authority.open_legacy_session(pid)

        # Room 1 (Mining Industry, Lv.28) is initially locked at Level 1.
        locked = self.authority.apply_legacy_batch(
            pid,
            [{"cmd_id": 1, "command": "change_room", "room_id": "1", "uxtime": self.clock[0]}],
        )
        self.assertEqual(locked["applied"][0]["status"], "room_locked")

        # Early-unlock Room 2 (Tourist Island) via `tourist_island_ulock_real` (5 gold).
        with self.authority.repo.transaction():
            self.authority.repo.add_profile_rewards(pid, gold_delta=10)
        unlk = self.authority.apply_legacy_batch(
            pid,
            [
                {"cmd_id": 2, "command": "create", "klass": "tourist_island_ulock_real", "uxtime": self.clock[0]},
                {"cmd_id": 3, "command": "change_room", "room_id": "2", "uxtime": self.clock[0]},
            ],
        )
        self.assertEqual(unlk["applied"][0]["status"], "room_unlocked")
        self.assertEqual(unlk["applied"][1]["status"], "room_changed")
        self.assertEqual(unlk["city"]["room_id"], 2)
        self.assertIn("tourist_island_unlock", unlk["city"]["profile"]["unlocked_items"])
        room2_initial_count = len(unlk["city"]["objects"])
        self.assertGreater(room2_initial_count, 5)

        # Place a house in Room 2 and verify strict Room 0 vs Room 2 object isolation.
        placed = self.authority.apply_legacy_batch(
            pid,
            [{"cmd_id": 4, "command": "create", "klass": "log_hut", "x": 45, "y": 45, "room_id": "2", "uxtime": self.clock[0]}],
        )
        self.assertEqual(len(placed["city"]["objects"]), room2_initial_count + 1)
        room0_city = self.authority.get_city(pid, room_id=0)
        self.assertEqual(len(room0_city["objects"]), 54)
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
        r1 = self.authority.apply_legacy_batch(
            pid,
            [
                {
                    "cmd_id": 1,
                    "command": "verify_purchase",
                    "product_id": "com.socialquantum.acity.sq.250mega",
                    "transaction": receipt,
                    "uxtime": self.clock[0],
                }
            ],
        )
        self.assertEqual(r1["applied"][0]["status"], "payment_verified")
        self.assertEqual(r1["city"]["profile"]["gold"], start_gold + 250)
        self.assertEqual(r1["payments"], [{"transaction_id": "LOCAL.1700000000.1", "status": "ok"}])

        ack_xml = command_ack_to_xml(
            pid,
            r1["server_time"],
            city=r1["city"],
            payments=r1["payments"],
        )
        ack_root = ET.fromstring(ack_xml)
        self.assertEqual(ack_root.attrib["gold"], str(start_gold + 250))
        pay_node = ack_root.find("./payments/payment")
        assert pay_node is not None
        self.assertEqual(pay_node.attrib["transaction_id"], "LOCAL.1700000000.1")
        self.assertEqual(pay_node.attrib["status"], "ok")

        # Duplicate transaction_id must NOT double-credit.
        r_dup = self.authority.apply_legacy_batch(
            pid,
            [
                {
                    "cmd_id": 2,
                    "command": "verify_purchase",
                    "product_id": "com.socialquantum.acity.sq.250mega",
                    "transaction": receipt,
                    "uxtime": self.clock[0],
                }
            ],
        )
        self.assertEqual(r_dup["applied"][0]["status"], "duplicate_payment")
        self.assertEqual(r_dup["city"]["profile"]["gold"], start_gold + 250)

        # Coin pack IAP + megabucks-to-coins exchange.
        r_coins = self.authority.apply_legacy_batch(
            pid,
            [
                {
                    "cmd_id": 3,
                    "command": "verify_purchase",
                    "product_id": "com.socialquantum.acity.1500000coins",
                    "transaction_id": "LOCAL.1700000000.2",
                    "uxtime": self.clock[0],
                },
                {
                    "cmd_id": 4,
                    "command": "buy_coins",
                    "gold": "10",
                    "uxtime": self.clock[0],
                },
            ],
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
        self.assertEqual(len(SOLO_NPC_ROSTER), 100)
        self.assertEqual(len(city_d1["friends"]), 100)
        self.assertEqual(len(city_d1["gifts"]), DAILY_NPC_GIFT_COUNT)

        # Re-opening on the same calendar day does NOT duplicate daily gifts.
        city_d1_again = self.authority.open_legacy_session(pid)
        self.assertEqual(len(city_d1_again["gifts"]), DAILY_NPC_GIFT_COUNT)

        # XML includes all 100 NPC friends and daily received gifts.
        xml_str = city_to_xml(city_d1, self.template, type_id_resolver=self.authority.type_id_for)
        root = ET.fromstring(xml_str)
        self.assertEqual(len(root.findall("./friends/friend")), 100)
        self.assertEqual(len(root.findall("./gifts/received/*")), DAILY_NPC_GIFT_COUNT)

        # Claim 1 gift via `apply_gift` and remaining via `all_gifts_to_barn`.
        first_gid = city_d1["gifts"][0]["gift_id"]
        r_claim = self.authority.apply_legacy_batch(
            pid,
            [
                {"cmd_id": 1, "command": "apply_gift", "gift_id": str(first_gid), "uxtime": self.clock[0]},
                {"cmd_id": 2, "command": "all_gifts_to_barn", "uxtime": self.clock[0]},
                {"cmd_id": 3, "command": "add_to_wishes", "klass": "steel_girder", "uxtime": self.clock[0]},
            ],
        )
        self.assertEqual(len(r_claim["city"]["gifts"]), 0)
        self.assertEqual(sum(r_claim["city"]["inventory"].values()), DAILY_NPC_GIFT_COUNT)
        self.assertEqual(r_claim["city"]["profile"]["wish_list"], ["steel_girder"])

        # Explicit friend list ask (`ask_material_gift`) delivers once per NPC per day.
        r_ask = self.authority.apply_legacy_batch(
            pid,
            [
                {
                    "cmd_id": 4,
                    "command": "ask_material_gift",
                    "klass": "steel_girder",
                    "ask_friends": "900001,900002,900003",
                    "uxtime": self.clock[0],
                },
                {
                    "cmd_id": 5,
                    "command": "ask_material_gift",
                    "klass": "steel_girder",
                    "ask_friends": "900001,900002,900003",
                    "uxtime": self.clock[0],
                },
            ],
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
        r_ask_wire = self.authority.apply_legacy_batch(
            pid,
            [
                {"cmd_id": 6, "command": "ask_friends", "item_id": str(steel_tid), "uxtime": self.clock[0]},
                {"cmd_id": 7, "command": "ask_friends", "item_id": str(brick_tid), "uxtime": self.clock[0]},
            ],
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
        self.assertEqual(len(city_backfilled["friends"]), 100)

        # Next calendar day (+86400s): fresh daily gifts delivered, weighted toward wish_list (`steel_girder`).
        self.clock[0] += 86400
        city_d2 = self.authority.open_legacy_session(pid)
        self.assertEqual(len(city_d2["gifts"]), expected_after_asks + DAILY_NPC_GIFT_COUNT)
        steel_gifts = [g for g in city_d2["gifts"] if g["item_type"] == "steel_girder"]
        self.assertGreaterEqual(len(steel_gifts), 15 + ASK_FRIENDS_REPLY_COUNT)

    def test_xml_contract_omits_room_information_and_populates_friends_and_available_gifts(self) -> None:
        pid = "apk_xml_contract"
        city = self.authority.open_legacy_session(pid)
        xml_str = city_to_xml(city, self.template, type_id_resolver=self.authority.type_id_for)
        root = ET.fromstring(xml_str)

        # `<country>` MUST NOT emit synthetic `room_information`, which clobbers
        # `sqc_field_bounds` in 4.07 (`libaCity.so` 0x17581e0) and hides Shop -> Expand.
        self.assertNotIn("room_information", root.attrib)

        field = root.find("./field")
        assert field is not None
        for attr in ("zero_x", "zero_y", "size_x", "size_y", "bounds"):
            self.assertIn(attr, field.attrib)

        friends = root.findall("./friends/friend")
        self.assertEqual(len(friends), 100)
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

    def test_gateway_http_rail_ack_balance_and_room_switch(self) -> None:
        import json
        import threading
        from http.server import ThreadingHTTPServer
        from urllib.parse import urlencode
        from urllib.request import Request, urlopen

        from megapolis_local_service.gateway import GatewayHandler

        handler_cls = type(
            "TestGatewayHandler",
            (GatewayHandler,),
            {
                "authority": self.authority,
                "request_log_path": self.root / "gateway-test.jsonl",
                "static_root": None,
                "revision_payload": None,
                "server_config_payload": None,
                "default_city_template": self.template,
                "cdn_upstream": None,
                "cdn_cache_dir": None,
                "cdn_negative_cache": set(),
                "static_audit_path": None,
                "static_dump_dir": None,
            },
        )
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def post_form(path: str, params: dict[str, str]) -> ET.Element:
            body = urlencode(params).encode("utf-8")
            req = Request(
                f"http://127.0.0.1:{port}{path}",
                data=body,
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                method="POST",
            )
            with urlopen(req, timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                return ET.fromstring(resp.read())

        try:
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
            boot_root = post_form(
                "/city_server_local/get_user_stat",
                {"user_id": pid, "room_id": "0", "first_request": "true"},
            )
            start_coins = int(boot_root.attrib["coins"])
            start_gold = int(boot_root.attrib["gold"])
            self.assertNotIn("room_information", boot_root.attrib)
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
            r1 = post_form(
                "/city_server_local/get_user_stat",
                {"user_id": pid, "room_id": "0", "change_room": "1", "view_room_id": "1"},
            )
            self.assertEqual(self.authority.repo.require_profile(pid)["active_room_id"], 1)
            f1 = r1.find("./field")
            assert f1 is not None
            self.assertEqual(f1.attrib["zero_x"], "115")

            # Switch 1 -> 0 (`change_room=1` is STILL "1", `view_room_id=0` MUST win!)
            r0 = post_form(
                "/city_server_local/get_user_stat",
                {"user_id": pid, "room_id": "1", "change_room": "1", "view_room_id": "0"},
            )
            self.assertEqual(self.authority.repo.require_profile(pid)["active_room_id"], 0)
            f0 = r0.find("./field")
            assert f0 is not None
            self.assertEqual(f0.attrib["zero_x"], "45")

            # Switch 0 -> 5 (Snow City / Rocky Mountains)
            r5 = post_form(
                "/city_server_local/get_user_stat",
                {"user_id": pid, "room_id": "0", "change_room": "1", "view_room_id": "5"},
            )
            self.assertEqual(self.authority.repo.require_profile(pid)["active_room_id"], 5)
            f5 = r5.find("./field")
            assert f5 is not None
            self.assertEqual(f5.attrib["zero_x"], "50")
        finally:
            server.shutdown()
            server.server_close()

    def test_gateway_decodes_utf8_and_percent_encoded_cyrillic_asset_paths(self) -> None:
        from megapolis_local_service.gateway import GatewayHandler, decode_request_path

        cyrillic_name = "сommercial_buy_quest_icon@2x.png"  # starts with Cyrillic U+0441
        # Simulate http.server latin-1 decoding of raw UTF-8 request bytes
        latin1_mojibake = f"/city_server_local/iCity/{cyrillic_name}".encode("utf-8").decode("latin-1")
        self.assertEqual(
            decode_request_path(latin1_mojibake),
            f"/city_server_local/iCity/{cyrillic_name}",
        )
        # Simulate percent-encoded UTF-8 request path
        self.assertEqual(
            decode_request_path("/city_server_local/iCity/%D1%81ommercial_buy_quest_icon@2x.png"),
            f"/city_server_local/iCity/{cyrillic_name}",
        )

        # Verify GatewayHandler serves the cached Cyrillic file cleanly
        static_root = self.root / "static_utf8"
        static_root.mkdir(parents=True, exist_ok=True)
        cache_dir = self.root / "cdn_utf8"
        target_file = cache_dir / "iCity" / cyrillic_name
        target_file.parent.mkdir(parents=True, exist_ok=True)
        target_file.write_bytes(b"\x89PNG\r\n\x1a\nCYRILLIC")

        responses: list[tuple[int, bytes, str]] = []

        class DummyHandler(GatewayHandler):
            def __init__(self) -> None:
                pass

            def _write_bytes(self, status: int, encoded: bytes, content_type: str) -> None:
                responses.append((status, encoded, content_type))

        DummyHandler.static_root = static_root
        DummyHandler.cdn_cache_dir = cache_dir
        DummyHandler.cdn_upstream = None
        DummyHandler.static_audit_path = None
        DummyHandler.static_dump_dir = None

        h = DummyHandler()
        decoded = decode_request_path(latin1_mojibake)[len("/city_server_local") :]
        self.assertTrue(h._serve_static(decoded))
        self.assertEqual(responses[0][0], 200)
        self.assertEqual(responses[0][1], b"\x89PNG\r\n\x1a\nCYRILLIC")

    def test_phase_c_bus_station_full_lifecycle_and_restart_persistence(self) -> None:
        pid = "apk_bus_lifecycle"
        self._ensure_apk_profile(pid)
        with self.authority.repo.transaction():
            self.authority.repo.add_profile_rewards(
                pid, coins_delta=500_000, gold_delta=20, max_population_delta=50_000
            )
            station_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(
                pid, station_id, type_name="bus_station_stage3", x=-28, y=73, object_state="2"
            )
            factory_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(
                pid, factory_id, type_name="motor_works_stage2", x=10, y=10, object_state="2"
            )

        # 1. Produce bus_transport1 via instant Motor Works contract -> barn
        coins_before = self.authority.repo.require_profile(pid)["coins"]
        res_prod = self.authority.apply_legacy_batch(
            pid,
            [
                {
                    "cmd_id": 1,
                    "command": "put",
                    "item_id": factory_id,
                    "contract_id": "bus_transport1_contract",
                    "uxtime": self.clock[0],
                },
                {
                    "cmd_id": 2,
                    "command": "pick",
                    "item_id": factory_id,
                    "uxtime": self.clock[0],
                },
            ],
        )
        self.assertEqual(res_prod["applied"][0]["status"], "contract_started")
        self.assertEqual(res_prod["applied"][0]["duration_ms"], 0)
        self.assertEqual(res_prod["applied"][1]["produced_barn_items"], {"bus_transport1": 1})
        self.assertEqual(res_prod["city"]["inventory"].get("bus_transport1"), 1)
        self.assertEqual(res_prod["city"]["profile"]["coins"], coins_before - 50_000)

        # 2. Place bus from barn into bus_station_stage3 (`put_object`) + attach crew (`apply_item`)
        res_put = self.authority.apply_legacy_batch(
            pid,
            [
                {
                    "cmd_id": 3,
                    "command": "put_object",
                    "item_id": station_id,
                    "klass": "bus_transport1",
                    "uxtime": self.clock[0],
                }
            ],
        )
        self.assertEqual(res_put["applied"][0]["status"], "bus_placed")
        self.assertTrue(res_put["field_sync_required"])
        bus_id = res_put["applied"][0]["vehicle_id"]
        self.assertEqual(bus_id, 1)
        self.assertNotIn("bus_transport1", res_put["city"]["inventory"])

        res_crew = self.authority.apply_legacy_batch(
            pid,
            [
                {
                    "cmd_id": 4,
                    "command": "apply_item",
                    "item_id": station_id,
                    "object_id": str(bus_id),
                    "klass": "driver",
                    "source": "shop",
                    "uxtime": self.clock[0],
                }
            ],
        )
        self.assertEqual(res_crew["applied"][0]["status"], "vehicle_material_applied")
        self.assertEqual(res_crew["applied"][0]["materials"], {"driver": 1})

        # 3. Assign 2-stop global route (`bus_route`) and dispatch (`send_bus`)
        res_send = self.authority.apply_legacy_batch(
            pid,
            [
                {
                    "cmd_id": 5,
                    "command": "bus_route",
                    "item_id": station_id,
                    "object_id": str(bus_id),
                    "route": "900001,900002",
                    "uxtime": self.clock[0],
                },
                {
                    "cmd_id": 6,
                    "command": "send_bus",
                    "item_id": station_id,
                    "object_id": str(bus_id),
                    "uxtime": self.clock[0],
                },
            ],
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
        self.assertEqual(
            bus_entry["route"],
            [{"id": "900001", "state": 0, "pay": False}, {"id": "900002", "state": 0, "pay": False}],
        )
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
        premature = self.authority.apply_legacy_batch(
            pid,
            [{"cmd_id": 10, "command": "pick_bus", "item_id": station_id, "object_id": str(bus_id), "uxtime": self.clock[0]}],
        )
        self.assertEqual(premature["applied"][0]["status"], "rejected_cooldown")
        self.assertTrue(premature["needs_resync"])

        # 5. Advance past completion -> auto-settle to READY (2), pick_bus awards 2*1000 coins & 2*7 pop
        self.clock[0] += 10801
        coins_pre_pick = self.authority.repo.require_profile(pid)["coins"]
        pop_pre_pick = self.authority.repo.require_profile(pid)["population"]
        picked = self.authority.apply_legacy_batch(
            pid,
            [{"cmd_id": 11, "command": "pick_bus", "item_id": station_id, "object_id": str(bus_id), "uxtime": self.clock[0]}],
        )
        self.assertEqual(picked["applied"][0]["status"], "bus_picked")
        self.assertEqual(picked["applied"][0]["coins_gain"], 2000)
        self.assertEqual(picked["applied"][0]["population_gain"], 14)
        self.assertEqual(picked["applied"][0]["next_state"], 0)
        self.assertEqual(picked["city"]["profile"]["coins"], coins_pre_pick + 2000)
        self.assertEqual(picked["city"]["profile"]["population"], pop_pre_pick + 14)

        # 6. Reach max_races (7) via force_bus + pick_bus -> enters state 3 (NEEDS_REPAIR) -> repair_bus -> sell_bus
        with self.authority.repo.transaction():
            self.authority.repo.update_transport_vehicle(pid, "buses2", station_id, bus_id, race=6)
        wear_res = self.authority.apply_legacy_batch(
            pid,
            [
                {"cmd_id": 12, "command": "send_bus", "item_id": station_id, "object_id": str(bus_id), "uxtime": self.clock[0]},
                {"cmd_id": 13, "command": "force_bus", "item_id": station_id, "object_id": str(bus_id), "uxtime": self.clock[0]},
                {"cmd_id": 14, "command": "pick_bus", "item_id": station_id, "object_id": str(bus_id), "uxtime": self.clock[0]},
            ],
        )
        self.assertEqual(wear_res["applied"][1]["status"], "bus_forced")
        self.assertEqual(wear_res["applied"][2]["next_state"], 3)  # NEEDS_REPAIR

        repair_res = self.authority.apply_legacy_batch(
            pid,
            [
                {"cmd_id": 15, "command": "repair_bus", "item_id": station_id, "object_id": str(bus_id), "uxtime": self.clock[0]},
                {"cmd_id": 16, "command": "sell_bus", "item_id": station_id, "object_id": str(bus_id), "uxtime": self.clock[0]},
            ],
        )
        self.assertEqual(repair_res["applied"][0]["status"], "bus_repaired")
        self.assertEqual(repair_res["applied"][0]["repair_count"], 1)
        self.assertEqual(repair_res["applied"][1]["status"], "bus_sold")
        self.assertEqual(repair_res["applied"][1]["refund_coins"], 10000)
        self.assertIn("sell_bus_transport1_unlock", repair_res["city"]["profile"]["unlocked_items"])
        self.assertEqual(repair_res["city"]["transport_fleets"]["buses2"]["items"], {})

        # 7. Buy Coach (`bus_transport2_contract`) via `create` (gold -> barn) then place via `create_bus(bus_item_id=26302)`
        gold_before_coach = self.authority.repo.require_profile(pid)["gold"]
        buy_coach = self.authority.apply_legacy_batch(
            pid,
            [
                {
                    "cmd_id": 17,
                    "command": "create",
                    "klass": "bus_transport2_contract",
                    "x": "0",
                    "y": "0",
                    "uxtime": self.clock[0],
                },
                {
                    "cmd_id": 18,
                    "command": "create_bus",
                    "item_id": station_id,
                    "bus_item_id": "26302",
                    "uxtime": self.clock[0],
                },
            ],
        )
        self.assertEqual(buy_coach["applied"][0]["status"], "contract_purchased")
        self.assertEqual(buy_coach["applied"][0]["spent_gold"], 15)
        self.assertEqual(buy_coach["applied"][1]["status"], "bus_created")
        self.assertEqual(buy_coach["applied"][1]["type_name"], "bus_transport2")
        self.assertEqual(buy_coach["city"]["profile"]["gold"], gold_before_coach - 15)
        self.assertNotIn("bus_transport2", buy_coach["city"]["inventory"])
        self.assertFalse(
            any(o["type_name"] == "bus_transport2_contract" for o in buy_coach["city"]["objects"])
        )
        coach_vid = buy_coach["applied"][1]["vehicle_id"]
        self.assertEqual(
            buy_coach["city"]["transport_fleets"]["buses2"]["items"][station_id]["list"][str(coach_vid)]["item_id"],
            26302,
        )

    def test_phase_c_bus_design_research_monorail_and_subway_contracts(self) -> None:
        pid = "apk_transport_contracts"
        self._ensure_apk_profile(pid)
        with self.authority.repo.transaction():
            self.authority.repo.add_profile_rewards(pid, coins_delta=500_000, gold_delta=10)
            design_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(
                pid, design_id, type_name="bus_design_department_stage2", x=12, y=12, object_state="2"
            )
            mono_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(
                pid, mono_id, type_name="north_station_final", x=-14, y=84, object_state="2"
            )
            subway_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(
                pid, subway_id, type_name="subway_train_a_stage1", x=61, y=79, object_state="2"
            )

        # 1. Bus Design Department multi-tier research (`car_mover`: tier 0 -> 60s -> car_mover_unlock1, tier 1 -> 7200s -> car_mover_unlock2)
        r_start = self.authority.apply_legacy_batch(
            pid,
            [
                {"cmd_id": 1, "command": "put", "item_id": design_id, "contract_id": "car_mover", "uxtime": self.clock[0]},
                {"cmd_id": 2, "command": "put", "item_id": mono_id, "contract_id": "monorail_maintenance", "uxtime": self.clock[0]},
                {"cmd_id": 3, "command": "put", "item_id": subway_id, "contract_id": "subway_weekend2", "uxtime": self.clock[0]},
            ],
        )
        self.assertEqual(r_start["applied"][0]["duration_ms"], 60_000)
        self.assertEqual(r_start["applied"][0]["tier_index"], 0)
        self.assertEqual(r_start["applied"][1]["duration_ms"], 21_600_000)
        self.assertEqual(r_start["applied"][2]["duration_ms"], 32_400_000)

        # Advance 61s -> collect car_mover tier 0 -> car_mover_unlock1 persisted
        self.clock[0] += 61
        r_t0 = self.authority.apply_legacy_batch(
            pid,
            [
                {"cmd_id": 4, "command": "pick", "item_id": design_id, "uxtime": self.clock[0]},
                {"cmd_id": 5, "command": "put", "item_id": design_id, "contract_id": "car_mover", "uxtime": self.clock[0]},
            ],
        )
        self.assertEqual(r_t0["applied"][0]["unlocked_items"], ["car_mover_unlock1"])
        self.assertIn("car_mover_unlock1", r_t0["city"]["profile"]["unlocked_items"])
        self.assertEqual(r_t0["applied"][1]["tier_index"], 1)
        self.assertEqual(r_t0["applied"][1]["duration_ms"], 7_200_000)

        # Advance past all contracts (32,400s) -> collect tier 1 research + monorail + subway extended contract
        self.clock[0] += 32_500
        coins_before = self.authority.repo.require_profile(pid)["coins"]
        r_done = self.authority.apply_legacy_batch(
            pid,
            [
                {"cmd_id": 6, "command": "pick", "item_id": design_id, "uxtime": self.clock[0]},
                {"cmd_id": 7, "command": "pick", "item_id": mono_id, "uxtime": self.clock[0]},
                {"cmd_id": 8, "command": "pick", "item_id": subway_id, "uxtime": self.clock[0]},
            ],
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
        xml_root = ET.fromstring(
            city_to_xml(self.authority.get_city(pid), type_id_resolver=self.authority.type_id_for)
        )
        unlocked_attr = xml_root.attrib.get("unlocked_items", "").split(",")
        self.assertIn("car_mover_unlock1", unlocked_attr)
        self.assertIn("car_mover_unlock2", unlocked_attr)

    def test_abba2_adapter_remaps_global_transport_config_idempotently(self) -> None:
        import struct

        from megapolis_local_service.abba_adapter import (
            _read_count,
            _skip_abba2_value,
            adapt_city_items_for_407,
            extract_catalog_from_abba2,
            extract_global_configs_from_abba2,
        )

        # Build a minimal valid abba v2 binary with string table (rk=500),
        # global config (rk=10200 -> 10201 -> 10203 -> 10505), and a transport
        # contract + bus vehicle mirroring rev-83782 shifted keys.
        strings = [
            "bus",
            "NorthAmerica",
            "United States",
            "168",
            "bus_design_department_building",
            "1",
            "bus_transport1_contract",
            "contract_base",
            "bus_transport1",
            "bus_transport_base",
            "train_station_stage3",
            "train_station_terrain_base",
            "train_transport0",
            "prod",
            "type",
            "trains_passengers_capacity",
        ]
        pool = bytearray()
        offsets: list[int] = []
        for s in strings:
            offsets.append(len(pool))
            pool += s.encode("utf-8") + b"\x00"

        def enc_dict(items: list[tuple[int, bytes]]) -> bytes:
            body = b"".join(struct.pack("<H", k) + v for k, v in items)
            return struct.pack("<BB", 0x40, len(items)) + body

        def enc_str(idx: int) -> bytes:
            return struct.pack("<BI", 0x08, idx)

        def enc_i32(val: int) -> bytes:
            return struct.pack("<Bi", 0x04, val)

        def enc_bool(val: bool) -> bytes:
            return struct.pack("<BB", 0x01, 1 if val else 0)

        def enc_bytes8(val: int = 60_000) -> bytes:
            return struct.pack("<BBq", 0x49, 8, val)

        rk500 = enc_dict(
            [
                (1, struct.pack("<BH", 0x89, len(pool)) + bytes(pool)),
                (2, struct.pack("<BB", 0x44, len(offsets)) + struct.pack(f"<{len(offsets)}I", *offsets)),
            ]
        )
        bus_cfg = enc_dict(
            [
                (10264, enc_str(1)),  # default_region -> 10254
                (10295, enc_str(3)),  # repair_timeout -> 10285
                (10311, enc_str(4)),  # design_dept -> 10301
                (
                    10265,
                    enc_dict(
                        [
                            (
                                10266,
                                enc_dict(
                                    [
                                        (10267, enc_str(1)),
                                        (
                                            10268,
                                            enc_dict(
                                                [(10269, enc_dict([(10270, enc_str(1)), (10271, enc_str(5))]))]
                                            ),
                                        ),
                                    ]
                                ),
                            )
                        ]
                    ),
                ),
                (10272, enc_dict([(10273, enc_dict([(10274, enc_str(5)), (10275, enc_i32(1))]))])),
                (11023, enc_dict([(11025, enc_i32(0))])),  # unchanged +0
                (11082, enc_bytes8()),  # -> 11084
                (11106, enc_dict([(11107, enc_i32(0))])),  # -> 11116, 11117
                (11346, enc_dict([(11347, enc_i32(0))])),  # -> 11366, 11367
            ]
        )
        tc_block = enc_dict(
            [
                (
                    10277,
                    enc_dict(
                        [
                            (10278, enc_str(1)),
                            (10276, enc_dict([(10279, enc_str(2))])),
                        ]
                    ),
                ),
                (10506, enc_dict([(10507, enc_str(0)), (10508, bus_cfg)])),
            ]
        )
        resources = enc_dict([(11136, enc_dict([(11137, enc_dict([
            (11138, enc_dict([(11139, enc_str(14)), (11140, enc_str(15))])),
        ]))]))])
        environment = enc_dict([(10204, enc_str(13)), (10505, tc_block), (11135, resources)])
        rk10200 = enc_dict([(10201, enc_dict([(10203, environment)]))])
        rk_contract = enc_dict(
            [
                (58, enc_str(6)),  # bus_transport1_contract
                (59, enc_str(7)),  # contract_base
                (10509, enc_str(0)),  # -> 10527
                (10538, enc_str(8)),  # produce_barn_item -> 10556
                (10539, enc_dict([(10540, enc_dict([(10541, enc_i32(0)), (10542, enc_bytes8(60_000))]))])),
                (10543, enc_dict([(10544, enc_dict([(10545, enc_i32(0)), (10546, enc_i32(1))]))])),
                (11076, enc_dict([])),
            ]
        )
        rk_bus = enc_dict(
            [
                (58, enc_str(8)),  # bus_transport1
                (59, enc_str(9)),  # bus_transport_base
                (10512, enc_i32(40)),  # -> 10530
                (11072, enc_bool(True)),  # -> 11074
            ]
        )
        rk_train_station = enc_dict([
            (58, enc_str(10)), (59, enc_str(11)),
            (11083, enc_bool(False)), (11081, enc_str(12)),
        ])
        raw_abba = (
            b"abba"
            + struct.pack("<I", 2)
            + enc_dict([(500, rk500), (10200, rk10200), (1, rk_contract), (2, rk_bus), (60, rk_train_station)])
        )

        src = Path(self.temp_dir.name) / "mini_city_items.bin"
        dst1 = Path(self.temp_dir.name) / "mini_city_items_407.bin"
        dst2 = Path(self.temp_dir.name) / "mini_city_items_407_pass2.bin"
        src.write_bytes(raw_abba)

        rep1 = adapt_city_items_for_407(src, dst1)
        self.assertGreater(rep1["transport_config_keys_remapped"], 20)
        self.assertEqual(rep1["remapped_transport_config_counts"].get("10505->10523"), 1)
        self.assertEqual(rep1["remapped_transport_config_counts"].get("10264->10254"), 1)
        self.assertEqual(rep1["remapped_transport_config_counts"].get("10277->10267"), 1)
        self.assertEqual(rep1["remapped_transport_config_counts"].get("11082->11084"), 1)
        self.assertEqual(rep1["remapped_transport_config_counts"].get("11106->11116"), 1)
        self.assertEqual(rep1["remapped_transport_config_counts"].get("11346->11366"), 1)
        self.assertEqual(rep1["remapped_counts"].get("10538"), 1)
        self.assertEqual(rep1["remapped_counts"].get("10512"), 1)
        self.assertEqual(rep1["remapped_counts"].get("11072"), 1)
        self.assertEqual(rep1["remapped_nested_counts"].get("10540->10558"), 1)
        self.assertEqual(rep1["remapped_nested_counts"].get("10542->10560"), 1)

        # Catalog extractor must read produce_barn_item, research_tier_ms, and bus_passengers from adapted binary
        cat = extract_catalog_from_abba2(dst1, adapted_407=True)
        self.assertEqual(cat["bus_transport1_contract"]["produce_barn_item"], "bus_transport1")
        self.assertEqual(cat["bus_transport1_contract"]["research_tier_ms"], [60_000])
        self.assertEqual(cat["bus_transport1"]["bus_passengers"], 40)
        self.assertEqual(cat["train_station_stage3"]["default_vehicle"], "train_transport0")
        configs = extract_global_configs_from_abba2(dst1)
        self.assertIn("trains_passengers_capacity", configs["room_resources"])

        # Collect all keys under rk=10200 in adapted binary
        adapted = dst1.read_bytes()
        seen_keys: set[int] = set()

        def collect_keys(pos: int) -> int:
            tag = adapted[pos]
            sb = tag & 0xC0
            bt = tag & 0x3F
            if bt != 0 or sb == 0:
                return _skip_abba2_value(adapted, pos)
            pos += 1
            cnt, pos = _read_count(adapted, pos, sb)
            for _ in range(cnt):
                k = struct.unpack_from("<H", adapted, pos)[0]
                pos += 2
                seen_keys.add(k)
                pos = collect_keys(pos)
            return pos

        p = 8
        rt = adapted[p]
        p += 1
        rc, p = _read_count(adapted, p, rt & 0xC0)
        for _ in range(rc):
            rk = struct.unpack_from("<H", adapted, p)[0]
            p += 2
            if rk == 10200:
                p = collect_keys(p)
            else:
                p = _skip_abba2_value(adapted, p)

        for expected in (10523, 10524, 10525, 10526, 10254, 10255, 10262, 10266, 10267, 10268, 10269, 10285, 10301, 11023, 11025, 11084, 11116, 11117, 11366, 11367):
            self.assertIn(expected, seen_keys)
        for stale in (10505, 10506, 10507, 10508, 10277, 10278, 10279, 10295, 10311, 11082, 11106, 11346):
            self.assertNotIn(stale, seen_keys)
        self.assertTrue(set(range(11145, 11151)) <= seen_keys)
        self.assertTrue(set(range(11135, 11141)).isdisjoint(seen_keys))

        # Pass 2 must be strictly idempotent (0 keys remapped, byte-for-byte identical)
        rep2 = adapt_city_items_for_407(dst1, dst2)
        self.assertEqual(rep2["transport_config_keys_remapped"], 0)
        self.assertEqual(rep2["keys_remapped"], 0)
        self.assertEqual(rep2["nested_keys_remapped"], 0)
        self.assertEqual(dst1.read_bytes(), dst2.read_bytes())

    def test_abba2_adapter_fills_missing_stage_length_for_final_regional_train(self) -> None:
        import struct

        from megapolis_local_service.abba_adapter import (
            _encode_abba2_dict,
            adapt_city_items_for_407,
            extract_catalog_from_abba2,
        )

        strings = ["train_transport13", "train_transport_base", "train", "train_transport14"]
        pool = bytearray()
        offsets: list[int] = []
        for name in strings:
            offsets.append(len(pool))
            pool.extend(name.encode("utf-8") + b"\x00")
        string_table = _encode_abba2_dict([
            (1, struct.pack("<BH", 0x89, len(pool)) + pool),
            (2, struct.pack("<BB4I", 0x44, len(offsets), *offsets)),
        ])
        regional_train = [
            (58, struct.pack("<BI", 0x08, 0)),
            (59, struct.pack("<BI", 0x08, 1)),
            (10101, struct.pack("<BI", 0x08, 2)),
        ]
        other_train = [(58, struct.pack("<BI", 0x08, 3)), *regional_train[1:]]
        src = self.root / "railway_items.bin"
        dst = self.root / "railway_items_407.bin"

        for source_duration, expected_duration in [(None, 21_600_000), (28_800_000, 28_800_000)]:
            with self.subTest(source_duration=source_duration):
                fields = regional_train.copy()
                if source_duration is not None:
                    fields.append((87, struct.pack("<Bi", 0x04, source_duration)))
                src.write_bytes(b"abba\x02\x00\x00\x00" + _encode_abba2_dict([
                    (500, string_table),
                    (1, _encode_abba2_dict(fields)),
                    (2, _encode_abba2_dict(other_train)),
                ]))

                adapt_city_items_for_407(src, dst)
                catalog = extract_catalog_from_abba2(dst)
                self.assertEqual(catalog["train_transport13"]["stage_length"], expected_duration)
                self.assertNotIn("stage_length", catalog["train_transport14"])

    def test_zoom_init_lua_patch_and_quest_jump_static_adapters(self) -> None:
        import importlib.util
        import threading
        from http.server import ThreadingHTTPServer
        from urllib.request import urlopen

        from megapolis_local_service.abba_adapter import (
            adapt_city_hierarchy_for_407,
            adapt_city_options_for_407,
        )
        from megapolis_local_service.gateway import GatewayHandler

        # 1. `repack_apk.patch_init_lua_zoom` injects `get_zoom_data` override idempotently
        repack_path = Path(__file__).resolve().parents[1] / "tools" / "repack_apk.py"
        spec = importlib.util.spec_from_file_location("repack_apk", repack_path)
        assert spec is not None and spec.loader is not None
        repack_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(repack_mod)

        sample_init_lua = (
            b"function get_zoom_data(config)\n"
            b"\tlocal zooms = {\n"
            b"\t\t{\n"
            b"\t\t\tmodel = 'iPad',\n"
            b"\t\t\tminimum = 0.25\n"
            b"\t\t},\n"
            b"\t}\n"
            b"\treturn zooms\n"
            b"end\n"
        )
        untouched, did_zero = repack_mod.patch_init_lua_zoom(sample_init_lua, 0.0)
        self.assertFalse(did_zero)
        self.assertEqual(untouched, sample_init_lua)

        patched_lua, did_patch = repack_mod.patch_init_lua_zoom(sample_init_lua, 0.14, 0.85)
        self.assertTrue(did_patch)
        patched_text = patched_lua.decode("utf-8")
        self.assertIn("model = '.*'", patched_text)
        self.assertIn("minimum = 0.1400", patched_text)
        self.assertIn("minimum_ratio = 0.8500", patched_text)
        patched_again, did_patch_again = repack_mod.patch_init_lua_zoom(patched_lua, 0.14, 0.85)
        self.assertFalse(did_patch_again)
        self.assertEqual(patched_again, patched_lua)

        # 2. `adapt_city_hierarchy_for_407` merges `quests_goals_updates:` (skipping live events)
        #    and enables `use_new_quest_hints: true` idempotently.
        h_src = self.root / "city_hierarchy.yml"
        d_src = self.root / "drawings.yml"
        qu_src = self.root / "quests_updates.yml"
        h_dst = self.root / "city_hierarchy_407.yml"
        h_dst2 = self.root / "city_hierarchy_407_pass2.yml"

        h_src.write_text(
            "rooms:\n  room_0:\n    id: 0\n"
            "transport:\n"
            "  train:\n"
            "    event_id: 73004\n"
            "    regional_event_id: 73003\n"
            "    regional_tutorial_quest_id: 55701\n"
            "  bus:\n"
            "    regional_event_id: 73003\n",
            encoding="utf-8",
        )
        d_src.write_text("drawing:\n  bridge:\n    image: bridge.png\n", encoding="utf-8")
        qu_src.write_text(
            "quests_goals_updates:\n"
            "  badge_engineer_1:\n"
            "    id: 102054\n"
            "    goals_updates:\n"
            "    - {executable_room: 0, button_type: find_in_field}\n"
            "can_start_events:\n"
            "  live_spam_event:\n"
            "    force_start: true\n",
            encoding="utf-8",
        )

        h_rep = adapt_city_hierarchy_for_407(h_src, d_src, h_dst, quests_updates_path=qu_src)
        self.assertTrue(h_rep["appended_drawing_section"])
        self.assertTrue(h_rep["appended_quests_goals_updates"])
        self.assertEqual(h_rep["quests_goals_updates_entries"], 1)
        self.assertTrue(h_rep["injected_use_new_quest_hints"])
        self.assertTrue(h_rep["regional_train_gate_removed"])
        h_text = h_dst.read_text(encoding="utf-8")
        self.assertIn("quests_goals_updates:", h_text)
        self.assertIn("badge_engineer_1:", h_text)
        self.assertIn("quests_updates: {}", h_text)
        self.assertIn("use_new_quest_hints: true", h_text)
        self.assertIn("    event_id: 73004\n    regional_event_id: 0\n", h_text)
        self.assertIn("  bus:\n    regional_event_id: 73003\n", h_text)
        self.assertNotIn("can_start_events:", h_text)
        self.assertNotIn("live_spam_event", h_text)

        h_rep2 = adapt_city_hierarchy_for_407(h_dst, d_src, h_dst2, quests_updates_path=qu_src)
        self.assertFalse(h_rep2["appended_drawing_section"])
        self.assertFalse(h_rep2["appended_quests_goals_updates"])
        self.assertFalse(h_rep2["injected_use_new_quest_hints"])
        self.assertFalse(h_rep2["regional_train_gate_removed"])
        self.assertEqual(h_dst.read_text(encoding="utf-8"), h_dst2.read_text(encoding="utf-8"))

        # 3. `adapt_city_options_for_407` injects `quest_goals_hints_templates:` idempotently.
        opt_src = self.root / "city_options.yml"
        opt_dst = self.root / "city_options_407.yml"
        opt_dst2 = self.root / "city_options_407_pass2.yml"
        opt_src.write_text("options:\n  version: 108\n", encoding="utf-8")

        o_rep = adapt_city_options_for_407(opt_src, opt_dst)
        self.assertTrue(o_rep["injected_quest_goals_hints_templates"])
        opt_text = opt_dst.read_text(encoding="utf-8")
        for expected_key in (
            "quest_goals_hints_templates:",
            "  field:",
            '  "field:create":',
            '  "event:put":',
            '  "event:picked_coins":',
            '  "event:change_tax":',
        ):
            self.assertIn(expected_key, opt_text)

        o_rep2 = adapt_city_options_for_407(opt_dst, opt_dst2)
        self.assertFalse(o_rep2["injected_quest_goals_hints_templates"])
        self.assertEqual(opt_dst.read_text(encoding="utf-8"), opt_dst2.read_text(encoding="utf-8"))

        # 4. Gateway static router automatically serves `city_options_407.yml` for `/city_options.yml`.
        handler_cls = type(
            "OptionsGatewayHandler",
            (GatewayHandler,),
            {
                "authority": self.authority,
                "request_log_path": self.root / "gateway-options-test.jsonl",
                "static_root": self.root,
                "revision_payload": None,
                "server_config_payload": None,
                "default_city_template": self.template,
                "cdn_upstream": None,
                "cdn_cache_dir": None,
                "cdn_negative_cache": set(),
                "static_audit_path": None,
                "static_dump_dir": None,
            },
        )
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with urlopen(f"http://127.0.0.1:{port}/city_options.yml") as resp:
                served = resp.read().decode("utf-8")
            self.assertIn("quest_goals_hints_templates:", served)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_classic_factory_fill_contract_xml_serialization_and_pick_lifecycle(self) -> None:
        pid = "apk_classic_factory_xml"
        self._ensure_apk_profile(pid)
        with self.authority.repo.transaction():
            self.authority.repo.add_profile_rewards(pid, coins_delta=50_000)
            fac_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(
                pid, fac_id, type_name="machine_shop_new", x=52, y=50, object_state="2", output_fill=0
            )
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
        self.authority.apply_legacy_batch(
            pid,
            [
                {"cmd_id": 1, "command": "put", "item_id": fac_id, "klass": "fresh_vegetables", "uxtime": self.clock[0]},
                {"cmd_id": 2, "command": "put", "item_id": plane_id, "klass": "air_walk1", "uxtime": self.clock[0]},
            ],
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
        picked = self.authority.apply_legacy_batch(
            pid,
            [{"cmd_id": 3, "command": "pick", "item_id": fac_id, "uxtime": self.clock[0]}],
        )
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

    def test_abba2_adapter_shop_purity_hides_post_407_and_restores_classic_starters(self) -> None:
        import struct

        from megapolis_local_service.abba_adapter import (
            adapt_city_items_for_407,
            extract_catalog_from_abba2,
        )

        strings = [
            "",
            "apartments_honeycomb_stage1",
            "residential_building_base",
            "houses",
            "brick_house_new_art",
            "house_base",
            "airport_plane1_buildsite",
            "airport_plane_city_factory_base",
            "buildsite",
            "booster_lab",
            "buildsite_terrain_base",
            "extra",
        ]
        pool = bytearray()
        offsets: list[int] = []
        for s in strings:
            offsets.append(len(pool))
            pool += s.encode("utf-8") + b"\x00"

        def enc_dict(items: list[tuple[int, bytes]]) -> bytes:
            body = b"".join(struct.pack("<H", k) + v for k, v in items)
            return struct.pack("<BB", 0x40, len(items)) + body

        def enc_str(idx: int) -> bytes:
            return struct.pack("<BI", 0x08, idx)

        def enc_bool(val: bool) -> bytes:
            return struct.pack("<BB", 0x01, 1 if val else 0)

        rk500 = enc_dict(
            [
                (1, struct.pack("<BH", 0x89, len(pool)) + bytes(pool)),
                (2, struct.pack("<BB", 0x44, len(offsets)) + struct.pack(f"<{len(offsets)}I", *offsets)),
            ]
        )
        # 1. Post-4.07 unsupported residential_building_base item (rev-83782: 82=shop_dept, 83=shop_avail)
        rk_honeycomb = enc_dict(
            [(58, enc_str(1)), (59, enc_str(2)), (82, enc_str(3)), (83, enc_bool(True))]
        )
        # 2. Classic delisted 2018 brick_house_new_art (missing key 83 and 10069)
        rk_brick = enc_dict([(58, enc_str(4)), (59, enc_str(5)), (82, enc_str(3))])
        # 3. Valid 4.07 airport_plane_city_factory_base item (must stay shop-available!)
        rk_plane = enc_dict(
            [(58, enc_str(6)), (59, enc_str(7)), (82, enc_str(8)), (83, enc_bool(True))]
        )
        # 4. Post-4.07 Booster Laboratory stub (`booster_lab`) reusing generic `buildsite_terrain_base`
        rk_booster = enc_dict(
            [(58, enc_str(9)), (59, enc_str(10)), (82, enc_str(11)), (83, enc_bool(True))]
        )

        raw_abba = (
            b"abba"
            + struct.pack("<I", 2)
            + enc_dict([(500, rk500), (1, rk_honeycomb), (2, rk_brick), (3, rk_plane), (4, rk_booster)])
        )
        src = Path(self.temp_dir.name) / "shop_purity_src.bin"
        dst1 = Path(self.temp_dir.name) / "shop_purity_407.bin"
        dst2 = Path(self.temp_dir.name) / "shop_purity_407_pass2.bin"
        src.write_bytes(raw_abba)

        rep1 = adapt_city_items_for_407(src, dst1)
        self.assertEqual(rep1["unsupported_shop_hidden"], 2)
        self.assertEqual(rep1["classic_shop_restored"], 1)

        cat = extract_catalog_from_abba2(dst1, adapted_407=True)
        self.assertFalse(cat["apartments_honeycomb_stage1"].get("shop_available"))
        self.assertFalse(cat["apartments_honeycomb_stage1"].get("shop_department"))
        self.assertFalse(cat["booster_lab"].get("shop_available"))
        self.assertFalse(cat["booster_lab"].get("shop_department"))
        self.assertTrue(cat["brick_house_new_art"].get("shop_available"))
        self.assertEqual(cat["brick_house_new_art"].get("shop_department"), "houses")
        self.assertTrue(cat["airport_plane1_buildsite"].get("shop_available"))
        self.assertEqual(cat["airport_plane1_buildsite"].get("shop_department"), "buildsite")

        # Deterministic re-run from raw source yields identical bytes, and shop purity
        # mutations do not double-apply on an already-adapted binary.
        rep_det = adapt_city_items_for_407(src, dst2)
        self.assertEqual(rep_det["unsupported_shop_hidden"], 2)
        self.assertEqual(rep_det["classic_shop_restored"], 1)
        self.assertEqual(dst1.read_bytes(), dst2.read_bytes())

        dst3 = Path(self.temp_dir.name) / "shop_purity_407_pass2_recheck.bin"
        rep2 = adapt_city_items_for_407(dst1, dst3)
        self.assertEqual(rep2["unsupported_shop_hidden"], 0)
        self.assertEqual(rep2["classic_shop_restored"], 0)

    def test_city_quests_407_adapter_and_gateway_routing(self) -> None:
        import threading
        from http.server import ThreadingHTTPServer
        from urllib.request import urlopen

        from megapolis_local_service.abba_adapter import adapt_city_quests_for_407
        from megapolis_local_service.gateway import GatewayHandler

        sample_quests = (
            "quest: &quest\n"
            "  id: -10000\n"
            "  super_class: \"city_quest_base\"\n"
            "quest20102:\n"
            "  <<: *quest\n"
            "  id: 20102\n"
            "  require:\n"
            "  - {type: parent, klass: id, count: 20101}\n"
            "  goal:\n"
            "  - {type: field, klass: brick_house, action: create, count: 1}\n"
            "quest30:\n"
            "  <<: *quest\n"
            "  id: 12030\n"
            "  require:\n"
            "  - {type: parent, klass: id, count: 99999}\n"
            "  goal:\n"
            "  - {type: field, klass: school, count: 1}\n"
            "airport_quest: &airport_quest\n"
            "  <<: *quest_event\n"
            "  id: -10076562\n"
            "  event: \"airport_event\"\n"
            "  person: airman\n"
            "quest10076551:\n"
            "  <<: *airport_quest\n"
            "  id: 10076551\n"
            "  require:\n"
            "  - {type: quest, action: running, count: 10076550}\n"
            "  - {type: user, klass: level, count: 999999}\n"
            "  goal:\n"
            "  - {type: field, klass: airport_terminal, count: 1}\n"
            "quest10076552:\n"
            "  <<: *airport_quest\n"
            "  id: 10076552\n"
            "  require:\n"
            "  - {type: parent, klass: id, count: 10076551}\n"
            "  - {type: user, klass: level, count: 999999}\n"
            "  goal:\n"
            "  - {type: field, klass: airport_terminal_stage1, count: 1}\n"
            "quest1020613: &q_anchor_preserved\n"
            "  <<: *quest\n"
            "  id: 1020613\n"
            "  require:\n"
            "  - {type: user, klass: level, count: 6}\n"
            "  goal:\n"
            "  - {type: field, klass: apartments_honeycomb_stage1, count: 1}\n"
            "quest10200005:\n"
            "  <<: *quest\n"
            "  id: 10200005\n"
            "  require:\n"
            "  - {type: user, klass: level, count: 5}\n"
            "  goal:\n"
            "  - {type: field, klass: bridge, count: 1}\n"
            "  goal_rewards:\n"
            "  - [{coins: {min_quantity: 100}}]\n"
            "quest21002:\n"
            "  <<: *quest\n"
            "  id: 21002\n"
            "  require:\n"
            "  - {type: user, klass: level, count: 7}\n"
            "quest999001:\n"
            "  <<: *quest\n"
            "  id: 999001\n"
            "  goal:\n"
            "  - {type: field, klass: chemical_factory, count: 1}\n"
            "quests_editing_field_tutors_tmp: &ed_tmp\n"
            "  <<: *quest\n"
            "  id: -10082000\n"
            "quests_editing_field_tutors_road1:\n"
            "  <<: *ed_tmp\n"
            "  id: 10082004\n"
            "  goal:\n"
            "  - {type: tutorial, klass: road_category, count: 1}\n"
            "season_pass_tutorial_quest:\n"
            "  <<: *quest\n"
            "  id: 10300209\n"
            "  require:\n"
            "  - {type: user, klass: level, count: 7}\n"
            "city_hall_tutorial_quest:\n"
            "  <<: *quest\n"
            "  id: 10300243\n"
            "  require:\n"
            "  - {type: user, klass: level, count: 4}\n"
            "badge_friend_count_1:\n"
            "  <<: *badge\n"
            "  id: 10000\n"
            "  goal:\n"
            "  - {type: user, klass: friends_count, count: 2}\n"
        )
        mini_catalog = {
            "chemical_factory": {"superclass": "craft_mine_base"},
            "apartments_honeycomb_stage1": {"superclass": "residential_building_base"},
        }
        q_src = self.root / "city_quests.yml"
        q_dst = self.root / "city_quests_407.yml"
        q_dst2 = self.root / "city_quests_407_pass2.yml"
        q_src.write_text(sample_quests, encoding="utf-8")

        rep1 = adapt_city_quests_for_407(q_src, q_dst, catalog=mini_catalog)
        self.assertEqual(rep1["gated_redesign"], 1)
        self.assertEqual(rep1["gated_post_407_tutorials"], 3)
        self.assertEqual(rep1["gated_goal_rewards"], 1)
        self.assertEqual(rep1["gated_obsolete_promo"], 1)
        self.assertEqual(rep1["gated_unsupported_class"], 1)
        self.assertEqual(rep1["revived_roots"], 3)
        self.assertEqual(rep1["revived_airport_followups"], 1)
        self.assertTrue(rep1["airport_anchor_adapted"])

        out_text = q_dst.read_text(encoding="utf-8")
        # YAML anchors on blocked quest & negative-ID template are preserved untouched
        self.assertIn("quest1020613: &q_anchor_preserved", out_text)
        self.assertIn("quests_editing_field_tutors_tmp: &ed_tmp\n  <<: *quest\n  id: -10082000\nquests_editing_field_tutors_road1:", out_text)
        self.assertIn("badge_friend_count_1:\n  <<: *badge\n  id: 10000\n  goal:", out_text)
        # Revived roots & airport anchor/followups cleaned properly
        self.assertIn("quest20102:\n  <<: *quest\n  id: 20102\n  require:\n  - {type: user, klass: level, count: 1}", out_text)
        self.assertIn("quest30:\n  <<: *quest\n  id: 12030\n  require:\n  - {type: user, klass: level, count: 7}", out_text)
        self.assertIn("airport_quest: &airport_quest\n  <<: *quest\n  id: -10076562\n  person: airman", out_text)
        self.assertNotIn('event: "airport_event"', out_text)
        self.assertIn("quest10076552:\n  <<: *airport_quest\n  id: 10076552\n  require:\n  - {type: parent, klass: id, count: 10076551}\n  goal:", out_text)
        # All 7 incompatible quests (including non-`quest*` tutorial/pass keys) received level 99999 gate
        self.assertEqual(out_text.count("count: 99999"), 7)

        # Pass 2 is strictly byte-for-byte idempotent
        rep2 = adapt_city_quests_for_407(q_dst, q_dst2, catalog=mini_catalog)
        self.assertEqual(rep2["gated_redesign"], 0)
        self.assertEqual(rep2["gated_post_407_tutorials"], 0)
        self.assertEqual(rep2["revived_roots"], 0)
        self.assertEqual(q_dst.read_bytes(), q_dst2.read_bytes())

        # Gateway static router serves `city_quests_407.yml` for `/city_quests.yml`
        handler_cls = type(
            "QuestsGatewayHandler",
            (GatewayHandler,),
            {
                "authority": self.authority,
                "request_log_path": self.root / "gateway-quests-test.jsonl",
                "static_root": self.root,
                "revision_payload": None,
                "server_config_payload": None,
                "default_city_template": self.template,
                "cdn_upstream": None,
                "cdn_cache_dir": None,
                "cdn_negative_cache": set(),
                "static_audit_path": None,
                "static_dump_dir": None,
            },
        )
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with urlopen(f"http://127.0.0.1:{port}/city_quests.yml") as resp:
                served = resp.read().decode("utf-8")
            self.assertIn("count: 99999", served)
            self.assertNotIn('event: "airport_event"', served)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_classic_map_place_rewire_disabled_places_and_hierarchy_compat(self) -> None:
        import struct

        from megapolis_local_service.abba_adapter import (
            DISABLED_PLACE_LEVEL,
            DISABLED_PLACE_ROOM_ID,
            _locate_string_table,
            _read_count,
            _skip_abba2_value,
            adapt_city_hierarchy_for_407,
            adapt_city_items_for_407,
            extract_catalog_from_abba2,
        )

        strings = [
            "",
            "hpc_hydroelectric_place",
            "auto_creatable_building_place",
            "hpc_hydroelectric_buildsite",
            "hps_buildsite",
            "water_sys_place",
            "water_sys_buildsite",
            "water_system_buildsite",
            "hpc_hydroelectric_stage15",
            "hps_hydroelectric6",
            "craft_materials_shed_place",
            "craft_materials_shed_stage1",
            "apartments_honeycomb_stage1",
            "residential_building_base",
            "beltway_aquamarine_project_stage4",
            "commercial_building_base",
            "houses",
            "hydroelectric_power_station_back",
            "moutain_decor_base",
            "hps_hydroelectric5",
            "road_junction_back",
            "road_junction_project_buildsite",
            "road_junction_project_stage3",
            "road_junction_buildsite",
            "road_junction_buildsite_real",
            "road_junction",
            "water_system_back",
        ]
        pool = bytearray()
        offsets: list[int] = []
        for s in strings:
            offsets.append(len(pool))
            pool += s.encode("utf-8") + b"\x00"
        sidx = {s: i for i, s in enumerate(strings)}

        def enc_kv_str(k: int, val: str) -> bytes:
            return struct.pack("<HBI", k, 0x08, sidx[val])

        def enc_kv_i32(k: int, val: int) -> bytes:
            return struct.pack("<HBi", k, 0x04, val)

        def enc_kv_bool(k: int, val: bool) -> bytes:
            return struct.pack("<HBB", k, 0x01, 1 if val else 0)

        def enc_dict(entries: list[bytes]) -> bytes:
            return struct.pack("<BB", 0x40, len(entries)) + b"".join(entries)

        pool_dict = enc_dict(
            [
                struct.pack("<HBB", 1, 0x49, len(pool)) if len(pool) <= 255 else struct.pack("<HBH", 1, 0x89, len(pool)) + bytes(pool),
                struct.pack("<HBB", 2, 0x44, len(offsets)) + struct.pack(f"<{len(offsets)}I", *offsets),
            ]
        )
        # Re-encode pool_dict cleanly for any pool length > 255
        if len(pool) <= 255:
            kv_pool = struct.pack("<HBB", 1, 0x49, len(pool)) + bytes(pool)
        else:
            kv_pool = struct.pack("<HBH", 1, 0x89, len(pool)) + bytes(pool)
        kv_offs = struct.pack("<HBB", 2, 0x44, len(offsets)) + struct.pack(f"<{len(offsets)}I", *offsets)
        pool_entry = struct.pack("<H", 500) + enc_dict([kv_pool, kv_offs])

        # Object 1: hpc_hydroelectric_place (auto_creatable -> clickable building_place with hps_buildsite/_real)
        obj1 = struct.pack("<H", 1) + enc_dict(
            [
                enc_kv_str(58, "hpc_hydroelectric_place"),
                enc_kv_str(59, "auto_creatable_building_place"),
                enc_kv_i32(46, 5),
                enc_kv_i32(65, 25),
                enc_kv_i32(66, 48),
                enc_kv_i32(97, 6),  # raw width -> 96
                enc_kv_i32(43, 4),  # height
                struct.pack("<H", 6) + enc_dict([enc_kv_str(8, "hpc_hydroelectric_buildsite")]),
                struct.pack("<H", 10070) + enc_dict([enc_kv_i32(10071, 0)]),
                enc_kv_i32(90, 136900),
            ]
        )
        # Object 2: water_sys_place (auto_creatable -> clickable building_place, cleared linear lock, classic art & (37,48))
        obj2 = struct.pack("<H", 2) + enc_dict(
            [
                enc_kv_str(58, "water_sys_place"),
                enc_kv_str(59, "auto_creatable_building_place"),
                enc_kv_str(44, "water_system_back"),
                enc_kv_i32(46, 1),
                enc_kv_i32(65, 34),
                enc_kv_i32(66, 48),
                enc_kv_i32(97, 4),
                enc_kv_i32(43, 5),
                struct.pack("<H", 6) + enc_dict([enc_kv_str(8, "water_sys_buildsite")]),
                struct.pack("<H", 76) + enc_dict([enc_kv_str(77, "hpc_hydroelectric_stage15")]),
                struct.pack("<H", 626) + enc_dict([struct.pack("<H", 627) + enc_dict([enc_kv_str(629, "hpc_hydroelectric_stage15")])]),
                struct.pack("<H", 10070) + enc_dict([enc_kv_i32(10071, 0)]),
                enc_kv_i32(90, 136918),
            ]
        )
        # Object 3: craft_materials_shed_place (disabled -> room 99, level 99999)
        obj3 = struct.pack("<H", 3) + enc_dict(
            [
                enc_kv_str(58, "craft_materials_shed_place"),
                enc_kv_str(59, "auto_creatable_building_place"),
                enc_kv_i32(46, 1),
                struct.pack("<H", 6) + enc_dict([enc_kv_str(8, "craft_materials_shed_stage1")]),
                struct.pack("<H", 10070) + enc_dict([enc_kv_i32(10071, 0)]),
                enc_kv_i32(90, 1022000),
            ]
        )
        # Object 4: apartments_honeycomb_stage1 (residential_building_base -> hidden in shop, gets house_base defaults)
        obj4 = struct.pack("<H", 4) + enc_dict(
            [
                enc_kv_str(58, "apartments_honeycomb_stage1"),
                enc_kv_str(59, "residential_building_base"),
                enc_kv_str(82, "houses"),
                enc_kv_bool(83, True),
                enc_kv_i32(46, 6),
                enc_kv_i32(97, 3),
                enc_kv_i32(43, 3),
                struct.pack("<H", 10070) + enc_dict([enc_kv_i32(10071, 0)]),
                enc_kv_i32(90, 10200182),
            ]
        )
        # Object 5: beltway_aquamarine_project_stage4 (commercial_building_base, fixed on map -> leisure defaults, not movable)
        obj5 = struct.pack("<H", 5) + enc_dict(
            [
                enc_kv_str(58, "beltway_aquamarine_project_stage4"),
                enc_kv_str(59, "commercial_building_base"),
                enc_kv_bool(42, True),
                enc_kv_i32(46, 1),
                enc_kv_i32(97, 11),
                enc_kv_i32(43, 11),
                struct.pack("<H", 10070) + enc_dict([enc_kv_i32(10071, 0)]),
                enc_kv_i32(90, 100481),
            ]
        )
        # Object 6: hydroelectric_power_station_back (2024 #ПП back decor -> disabled to room 99, level 99999)
        obj6 = struct.pack("<H", 6) + enc_dict(
            [
                enc_kv_str(58, "hydroelectric_power_station_back"),
                enc_kv_str(59, "moutain_decor_base"),
                enc_kv_i32(46, 1),
                struct.pack("<H", 10070) + enc_dict([enc_kv_i32(10071, 0)]),
                enc_kv_i32(90, 134000),
            ]
        )
        # Object 7: road_junction_back (kept active, key 753 hide-list rewired to classic road_junction stages)
        obj7 = struct.pack("<H", 7) + enc_dict(
            [
                enc_kv_str(58, "road_junction_back"),
                enc_kv_str(59, "moutain_decor_base"),
                enc_kv_i32(46, 1),
                struct.pack("<H", 753)
                + enc_dict(
                    [
                        struct.pack("<H", 754)
                        + enc_dict(
                            [
                                enc_kv_str(755, "road_junction_project_buildsite"),
                                enc_kv_str(755, "road_junction_project_stage3"),
                                enc_kv_str(755, "road_junction_project_stage3"),
                            ]
                        )
                    ]
                ),
                struct.pack("<H", 10070) + enc_dict([enc_kv_i32(10071, 0)]),
                enc_kv_i32(90, 134001),
            ]
        )

        raw_bin = b"abba" + struct.pack("<I", 2) + enc_dict([pool_entry, obj1, obj2, obj3, obj4, obj5, obj6, obj7])
        src_bin = self.root / "mini_map_places.bin"
        dst_bin = self.root / "mini_map_places_407.bin"
        src_bin.write_bytes(raw_bin)

        rep = adapt_city_items_for_407(src_bin, dst_bin)
        self.assertEqual(rep["classic_map_places_rewired"], 2)
        self.assertEqual(rep["classic_decor_hides_rewired"], 1)
        self.assertEqual(rep["post_407_places_disabled"], 2)
        self.assertEqual(rep["compat_house_leisure_patched"], 2)

        # Parse adapted binary to verify exact fields
        out = dst_bin.read_bytes()
        p_start, p_offs = _locate_string_table(out)

        def rstr(idx: int) -> str:
            s = p_start + p_offs[idx]
            return out[s : out.index(0, s)].decode("utf-8")

        def dec(pos: int) -> tuple[object, int]:
            start_pos = pos
            t = out[pos]
            pos += 1
            sb, bt = t & 0xC0, t & 0x3F
            if sb == 0:
                if bt == 0x01:
                    return bool(out[pos]), pos + 1
                if bt == 0x04:
                    return struct.unpack_from("<i", out, pos)[0], pos + 4
                if bt == 0x08:
                    return rstr(struct.unpack_from("<I", out, pos)[0]), pos + 4
                return None, _skip_abba2_value(out, start_pos)
            cnt, pos = _read_count(out, pos, sb)
            if bt == 0x00:
                d: dict[int, object] = {}
                for _ in range(cnt):
                    k = struct.unpack_from("<H", out, pos)[0]
                    v, pos = dec(pos + 2)
                    if k in d:
                        prev = d[k]
                        d[k] = prev + [v] if isinstance(prev, list) else [prev, v]
                    else:
                        d[k] = v
                return d, pos
            return None, _skip_abba2_value(out, start_pos)

        root_d, _ = dec(8)
        assert isinstance(root_d, dict)
        by_name = {v[58]: v for k, v in root_d.items() if k != 500 and isinstance(v, dict) and 58 in v}

        self.assertEqual(by_name["hpc_hydroelectric_place"][59], "building_place")
        self.assertEqual(by_name["hpc_hydroelectric_place"][46], 1)
        self.assertEqual(by_name["hpc_hydroelectric_place"][6][8], ["hps_buildsite", "hps_buildsite_real"])
        self.assertEqual((by_name["hpc_hydroelectric_place"][96], by_name["hpc_hydroelectric_place"][43]), (4, 6))
        self.assertEqual(by_name["water_sys_place"][59], "building_place")
        self.assertEqual(by_name["water_sys_place"][44], "water_system_place")
        self.assertEqual(by_name["water_sys_place"][6][8], ["water_system_buildsite", "water_system_buildsite_real"])
        self.assertEqual(by_name["water_sys_place"][75], {})
        self.assertEqual(by_name["water_sys_place"][626], {})
        self.assertEqual((by_name["water_sys_place"][65], by_name["water_sys_place"][66]), (36, 47))
        self.assertEqual(by_name["craft_materials_shed_place"][10070][10071], DISABLED_PLACE_ROOM_ID)
        self.assertEqual(by_name["craft_materials_shed_place"][46], DISABLED_PLACE_LEVEL)
        self.assertEqual(by_name["hydroelectric_power_station_back"][10070][10071], DISABLED_PLACE_ROOM_ID)
        self.assertEqual(by_name["hydroelectric_power_station_back"][46], DISABLED_PLACE_LEVEL)
        self.assertEqual(
            by_name["road_junction_back"][753][754][755],
            ["road_junction_buildsite", "road_junction_buildsite_real", "road_junction"],
        )
        self.assertEqual(by_name["road_junction_back"][10436], 1)

        # Honeycomb hidden from shop, but gets working house_base defaults
        hc = by_name["apartments_honeycomb_stage1"]
        self.assertFalse(hc[82])
        self.assertEqual(hc[81], "")
        self.assertEqual(hc[86], 3600000)
        self.assertEqual(hc[64], 150)
        self.assertTrue(hc[10])
        self.assertTrue(hc[28])
        # Beltway fixed landmark gets leisure defaults without can_move/can_sell
        bw = by_name["beltway_aquamarine_project_stage4"]
        self.assertEqual(bw[1], 3600000)
        self.assertEqual(bw[34], 500)
        self.assertEqual(bw[54], 1000)
        self.assertNotIn(10, bw)
        self.assertNotIn(28, bw)

        # Catalog export reflects patched stage_length & population_increase
        cat = extract_catalog_from_abba2(dst_bin, adapted_407=True)
        self.assertEqual(cat["apartments_honeycomb_stage1"]["stage_length"], 3600000)
        self.assertEqual(cat["apartments_honeycomb_stage1"]["population_increase"], 150)

        # Hierarchy adapter injects compatibility aliases idempotently
        h_src = self.root / "h_compat.yml"
        d_src = self.root / "d_compat.yml"
        h_dst1 = self.root / "h_compat_407.yml"
        h_dst2 = self.root / "h_compat_407_pass2.yml"
        h_src.write_text(
            "hierarchy:\n  house_base:\n    - \"log_hut\"\n  leisure_base:\n    - \"burger_joint\"\n",
            encoding="utf-8",
        )
        d_src.write_text("drawing:\n  a:\n    image: a.png\n", encoding="utf-8")
        hr1 = adapt_city_hierarchy_for_407(h_src, d_src, h_dst1)
        self.assertEqual(hr1["compat_aliases_injected"], 2)
        h_txt = h_dst1.read_text(encoding="utf-8")
        self.assertIn('  house_base:\n    - "residential_building_base"\n', h_txt)
        self.assertIn('  leisure_base:\n    - "commercial_building_base"\n', h_txt)
        hr2 = adapt_city_hierarchy_for_407(h_dst1, d_src, h_dst2)
        self.assertEqual(hr2["compat_aliases_injected"], 0)
        self.assertEqual(h_dst1.read_bytes(), h_dst2.read_bytes())

    def test_legacy_unsupported_object_save_migration_and_honeycomb_house_pick(self) -> None:
        profile_id = "apk_legacy_migrate_test"
        self.authority.ensure_profile(profile_id)
        with self.authority.repo.transaction():
            # Seed legacy post-4.07 objects like an existing pre-fix save
            self.authority.repo.upsert_object(
                profile_id, "8645306", type_name="craft_materials_shed_stage1", x=27, y=71, room_id=0
            )
            self.authority.repo.upsert_object(
                profile_id, "8645307", type_name="hpc_hydroelectric_buildsite", x=25, y=48, room_id=0
            )
            self.authority.repo.upsert_object(
                profile_id, "8645308", type_name="water_sys_buildsite", x=34, y=48, room_id=0
            )
            self.authority.repo.upsert_object(
                profile_id, "8645309", type_name="train_platform", x=40, y=91, room_id=0
            )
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
            self.authority.repo.upsert_object(
                profile_id, "8645999", type_name="hpc_hydroelectric_buildsite", x=25, y=48, room_id=0
            )
            mig = self.authority.repo.migrate_legacy_unsupported_objects(profile_id)
        self.assertEqual(mig, {"migrated": 0, "removed": 1})
        self.assertIsNone(self.authority.repo.get_object(profile_id, "8645999"))
        self.assertIsNotNone(self.authority.repo.get_object(profile_id, "8645307"))

        # Honeycomb apartment works as a normal timed house_base on pick!
        pop_before = int(self.authority.get_city(profile_id)["profile"]["population"])
        res = self.authority.apply_legacy_batch(
            profile_id,
            [{"command": "pick", "cmd_id": "1", "item_id": "8645310", "room_id": "0"}],
        )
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
        res_gift = self.authority.apply_legacy_batch(
            profile_id,
            [
                {"command": "apply_gift", "cmd_id": "2", "item_id": "8645307", "gift_id": str(g1), "klass": "blueprint", "room_id": "0"},
                {"command": "apply_gift", "cmd_id": "3", "item_id": "8645307", "gift_id": str(g2), "klass": "rebar", "room_id": "0"},
                {"command": "apply_gift", "cmd_id": "4", "item_id": "8645307", "gift_id": str(g3), "klass": "concrete_truck", "room_id": "0"},
            ],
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
            dup = auth.apply_legacy_batch(
                pid,
                [
                    {"cmd_id": 1, "command": "quest_list_accept", "ids": "10004,20998", "uxtime": self.clock[0]},
                    {"cmd_id": 2, "command": "quest_complete", "quest_id": "10004", "expired": "0", "uxtime": self.clock[0]},
                ],
            )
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

    def test_unconditional_gift_to_barn_abba_config_and_barn_gift_handler(self) -> None:
        import struct
        from megapolis_local_service.abba_adapter import (
            GLOBAL_CONFIG_ENV_KEY,
            GLOBAL_CONFIG_ROOT_KEY,
            GLOBAL_CONFIG_SOCNET_KEY,
            RECEIVED_GIFT_CONFIG_KEY,
            RECEIVED_GIFT_CONFIG_VERSION_KEY,
            _encode_dict_header,
            _read_count,
            _skip_abba2_value,
            adapt_city_items_for_407,
        )

        # 1. Build a minimal abba v2 file with string table (rk=500) + global config (rk=10200 -> 10201 -> 10203x2)
        strings = [b"", b"sqsocial", b"prod", b"dev"]
        pool = b""
        offs = []
        for s in strings:
            offs.append(len(pool))
            pool += s + b"\x00"
        rk500_val = (
            _encode_dict_header(2)
            + struct.pack("<H", 1)
            + struct.pack("<BI", 0xC9, len(pool))
            + pool
            + struct.pack("<H", 2)
            + struct.pack("<BI", 0xC4, len(offs))
            + struct.pack(f"<{len(offs)}I", *offs)
        )
        env_prod = _encode_dict_header(1) + struct.pack("<HBI", 10204, 0x08, 2)
        env_dev = _encode_dict_header(1) + struct.pack("<HBI", 10204, 0x08, 3)
        soc_dict = (
            _encode_dict_header(3)
            + struct.pack("<HBI", 10202, 0x08, 1)
            + struct.pack("<H", GLOBAL_CONFIG_ENV_KEY) + env_prod
            + struct.pack("<H", GLOBAL_CONFIG_ENV_KEY) + env_dev
        )
        rk10200_val = _encode_dict_header(1) + struct.pack("<H", GLOBAL_CONFIG_SOCNET_KEY) + soc_dict
        mini_abba = (
            b"abba"
            + struct.pack("<I", 2)
            + _encode_dict_header(2)
            + struct.pack("<H", 500) + rk500_val
            + struct.pack("<H", GLOBAL_CONFIG_ROOT_KEY) + rk10200_val
        )
        src_bin = self.root / "mini_gift_cfg.bin"
        dst_bin = self.root / "mini_gift_cfg_407.bin"
        dst_bin2 = self.root / "mini_gift_cfg_407_pass2.bin"
        src_bin.write_bytes(mini_abba)

        rep1 = adapt_city_items_for_407(src_bin, dst_bin)
        self.assertEqual(rep1["received_gift_config_injected"], 2)

        # Verify both 10203 dicts now contain 11114 -> {11115: i32(1)}
        out_raw = dst_bin.read_bytes()
        pos = 8
        rtag = out_raw[pos]
        rcnt, pos = _read_count(out_raw, pos + 1, rtag & 0xC0)
        versions = []
        for _ in range(rcnt):
            rk = struct.unpack_from("<H", out_raw, pos)[0]
            pos += 2
            if rk == GLOBAL_CONFIG_ROOT_KEY:
                gtag = out_raw[pos]
                gcnt, gp = _read_count(out_raw, pos + 1, gtag & 0xC0)
                for _ in range(gcnt):
                    gk = struct.unpack_from("<H", out_raw, gp)[0]
                    gp += 2
                    stag = out_raw[gp]
                    scnt, sp = _read_count(out_raw, gp + 1, stag & 0xC0)
                    for _ in range(scnt):
                        sk = struct.unpack_from("<H", out_raw, sp)[0]
                        sp += 2
                        if sk == GLOBAL_CONFIG_ENV_KEY:
                            etag = out_raw[sp]
                            ecnt, ep = _read_count(out_raw, sp + 1, etag & 0xC0)
                            for _ in range(ecnt):
                                ek = struct.unpack_from("<H", out_raw, ep)[0]
                                ep += 2
                                if ek == RECEIVED_GIFT_CONFIG_KEY:
                                    subcnt, subp = _read_count(out_raw, ep + 1, out_raw[ep] & 0xC0)
                                    self.assertEqual(subcnt, 1)
                                    self.assertEqual(struct.unpack_from("<H", out_raw, subp)[0], RECEIVED_GIFT_CONFIG_VERSION_KEY)
                                    self.assertEqual(out_raw[subp + 2], 0x04)
                                    versions.append(struct.unpack_from("<i", out_raw, subp + 3)[0])
                                ep = _skip_abba2_value(out_raw, ep)
                        sp = _skip_abba2_value(out_raw, sp)
                    gp = _skip_abba2_value(out_raw, gp)
                pos = gp
            else:
                pos = _skip_abba2_value(out_raw, pos)
        self.assertEqual(pos, len(out_raw))
        self.assertEqual(versions, [1, 1])

        # Strictly idempotent on pass 2
        rep2 = adapt_city_items_for_407(dst_bin, dst_bin2)
        self.assertEqual(rep2["received_gift_config_injected"], 0)
        self.assertEqual(dst_bin.read_bytes(), dst_bin2.read_bytes())

        # 2. Verify `barn_gift` moves single unneeded material into `<barn>` (NOT sending away!)
        #    and `all_gifts_to_barn` moves all remaining gifts into `<barn>`, while `gift_from_barn`
        #    still sends from `<barn>` to an NPC.
        pid = "apk_gift_barn_test"
        self.authority.open_legacy_session(pid)
        # Clear any seeded daily gifts so counts are deterministic
        with self.authority.repo.transaction():
            for existing in self.authority.repo.list_gifts(pid):
                self.authority.repo.consume_gift(pid, existing["gift_id"], existing["quantity"])
            g1 = self.authority.repo.add_gift(pid, "900001", "aviation_aluminum", 1, created_at=self.clock[0])
            g2 = self.authority.repo.add_gift(pid, "900002", "fuselage_panel", 2, created_at=self.clock[0])
            g3 = self.authority.repo.add_gift(pid, "900003", "wired_glass", 1, created_at=self.clock[0])

        res_single = self.authority.apply_legacy_batch(
            pid,
            [
                {
                    "cmd_id": 1,
                    "command": "barn_gift",
                    "item_id": str(g1),
                    "sender_user_id": "900001",
                    "klass": "aviation_aluminum",
                    "uxtime": self.clock[0],
                }
            ],
        )
        self.assertEqual(res_single["applied"][0]["status"], "gift_moved_to_barn")
        self.assertEqual(res_single["city"]["inventory"].get("aviation_aluminum"), 1)
        self.assertEqual(len(res_single["city"]["gifts"]), 2)

        res_all = self.authority.apply_legacy_batch(
            pid,
            [{"cmd_id": 2, "command": "all_gifts_to_barn", "uxtime": self.clock[0]}],
        )
        self.assertEqual(res_all["applied"][0]["status"], "all_gifts_claimed")
        self.assertEqual(res_all["city"]["inventory"].get("fuselage_panel"), 2)
        self.assertEqual(res_all["city"]["inventory"].get("wired_glass"), 1)
        self.assertEqual(res_all["city"]["gifts"], [])

        # `gift_from_barn` still consumes 1 from barn to send to NPC
        res_send = self.authority.apply_legacy_batch(
            pid,
            [
                {
                    "cmd_id": 3,
                    "command": "gift_from_barn",
                    "second_user_id": "900001",
                    "klass": "fuselage_panel",
                    "uxtime": self.clock[0],
                }
            ],
        )
        self.assertEqual(res_send["applied"][0]["status"], "gift_sent_to_npc")
        self.assertEqual(res_send["city"]["inventory"].get("fuselage_panel"), 1)

    def test_abba2_adapter_remaps_unique_collections_uber_telecom_and_hides_train_platform_back(self) -> None:
        import struct
        from megapolis_local_service.abba_adapter import (
            DISABLED_PLACE_LEVEL,
            DISABLED_PLACE_ROOM_ID,
            adapt_city_items_for_407,
            _locate_string_table,
            _read_count,
            _skip_abba2_value,
        )

        strings = [
            "sqsocial",
            "prod",
            "gsm_collection",
            "gsm_collection_icon",
            "switching_center_buildsite",
            "switching_center_group",
            "sim_card",
            "population_picker_increase_limit",
            "coins_limit",
            "railway_collection",
            "railway_collection_icon",
            "railway_supply_center_buildsite",
            "buildsites",
            "0",
            "1",
            "population_picker1_buildsite",
            "population_picker1_stage1",
            "population_picker_base",
            "gsm_resource1",
            "switching_center_stage1",
            "population_picker_up_base",
            "railway_supply_center_stage1",
            "railway_up_base",
            "coins",
            "productivity_limit",
            "0.029296875",
            "train_platform_back",
            "moutain_decor_base",
            "railroad_buildsite11",
            "railroad_buildsite",
            "railroad_tags",
            "trade_center_metall",
            "craft_line_material_base",
            "craft_line_materials",
            "craft_materials",
        ]
        s_idx = {s: i for i, s in enumerate(strings)}

        def enc_str(name: str) -> bytes:
            return b"\x08" + struct.pack("<I", s_idx[name])

        def enc_i32(v: int) -> bytes:
            return b"\x04" + struct.pack("<i", v)

        def enc_bool(v: bool) -> bytes:
            return b"\x01" + bytes([1 if v else 0])

        def enc_dict(entries: list[tuple[int, bytes]]) -> bytes:
            out = bytearray([0x40, len(entries)])
            for k, v in entries:
                out += struct.pack("<H", k) + v
            return bytes(out)

        pool = bytearray()
        offs: list[int] = []
        for s in strings:
            offs.append(len(pool))
            pool += s.encode("utf-8") + b"\x00"
        rk500 = enc_dict(
            [
                (1, b"\x82" + struct.pack("<H", len(pool)) + bytes(pool)),
                (2, b"\x44" + bytes([len(offs)]) + struct.pack(f"<{len(offs)}I", *offs)),
            ]
        )

        # Global config 10200 -> 10201 -> 10203 with rev-83782 11356 (unique_collections) and 11368 (uber_telecom)
        gsm_entry = enc_dict(
            [
                (11358, enc_str("gsm_collection")),
                (
                    11359,
                    enc_dict(
                        [
                            (11360, enc_str("gsm_collection_icon")),
                            (11361, enc_dict([(11362, enc_str("switching_center_buildsite"))])),
                            (11363, enc_dict([(11364, enc_str("switching_center_group"))])),
                            (11365, enc_dict([(11366, enc_str("sim_card"))])),
                            (
                                11385,
                                enc_dict(
                                    [
                                        (
                                            11386,
                                            enc_dict(
                                                [
                                                    (11387, enc_str("population_picker_increase_limit")),
                                                    (11388, enc_str("coins_limit")),
                                                    (11389, enc_str("coins_limit")),
                                                    (11390, enc_dict([(11391, enc_str("switching_center_group"))])),
                                                ]
                                            ),
                                        )
                                    ]
                                ),
                            ),
                        ]
                    ),
                ),
                (11539, enc_i32(4)),
                (11540, enc_bool(False)),
                (11649, enc_str("gsm_collection")),
                (11650, enc_str("gsm_collection_icon")),
                (11651, enc_str("gsm_collection")),
                (11652, enc_i32(39)),
            ]
        )
        rail_entry = enc_dict(
            [
                (11358, enc_str("railway_collection")),
                (
                    11359,
                    enc_dict(
                        [
                            (11360, enc_str("railway_collection_icon")),
                            (11361, enc_dict([(11362, enc_str("railway_supply_center_buildsite"))])),
                        ]
                    ),
                ),
                (11539, enc_i32(0)),
                (11540, enc_bool(False)),
                (11649, enc_str("railway_collection")),
                (11650, enc_str("railway_collection_icon")),
                (11651, enc_str("railway_collection")),
                (11652, enc_i32(24)),
            ]
        )
        uc_block = enc_dict([(11357, gsm_entry), (11648, rail_entry)])
        ut_block = enc_dict(
            [
                (
                    11369,
                    enc_dict(
                        [
                            (11371, enc_str("buildsites")),
                            (
                                11370,
                                enc_dict(
                                    [
                                        (
                                            11373,
                                            enc_dict(
                                                [
                                                    (11375, enc_str("0")),
                                                    (
                                                        11374,
                                                        enc_dict(
                                                            [
                                                                (
                                                                    11376,
                                                                    enc_dict(
                                                                        [
                                                                            (
                                                                                11377,
                                                                                enc_dict(
                                                                                    [
                                                                                        (11378, enc_str("1")),
                                                                                        (11379, enc_str("population_picker1_buildsite")),
                                                                                    ]
                                                                                ),
                                                                            )
                                                                        ]
                                                                    ),
                                                                )
                                                            ]
                                                        ),
                                                    ),
                                                ]
                                            ),
                                        )
                                    ]
                                ),
                            ),
                        ]
                    ),
                )
            ]
        )
        rk10200 = enc_dict(
            [
                (
                    10201,
                    enc_dict(
                        [
                            (10202, enc_str("sqsocial")),
                            (10203, enc_dict([(10204, enc_str("prod")), (11356, uc_block), (11368, ut_block)])),
                        ]
                    ),
                )
            ]
        )

        # Objects with rev-83782 Uber Telecom, GSM upgrade, railway_up buff, and train_platform_back decor
        obj_tower = enc_dict(
            [
                (58, enc_str("population_picker1_stage1")),
                (59, enc_str("population_picker_base")),
                (11367, enc_i32(35000)),
                (11380, enc_i32(8)),
                (11381, enc_str("gsm_resource1")),
                (11382, enc_i32(1)),
            ]
        )
        obj_gsm_up = enc_dict(
            [
                (58, enc_str("switching_center_stage1")),
                (59, enc_str("population_picker_up_base")),
                (11383, enc_i32(4500)),
                (11384, enc_i32(1)),
            ]
        )
        obj_rail_up = enc_dict(
            [
                (58, enc_str("railway_supply_center_stage1")),
                (59, enc_str("railway_up_base")),
                (
                    11640,
                    enc_dict(
                        [
                            (11647, enc_str("coins")),
                            (
                                11641,
                                enc_dict(
                                    [
                                        (11642, enc_str("coins")),
                                        (
                                            11643,
                                            enc_dict(
                                                [
                                                    (
                                                        11644,
                                                        enc_dict(
                                                            [
                                                                (11645, enc_str("productivity_limit")),
                                                                (11646, enc_str("0.029296875")),
                                                            ]
                                                        ),
                                                    )
                                                ]
                                            ),
                                        ),
                                    ]
                                ),
                            ),
                        ]
                    ),
                ),
            ]
        )
        obj_tp_back = enc_dict(
            [
                (58, enc_str("train_platform_back")),
                (59, enc_str("moutain_decor_base")),
                (46, enc_i32(4)),
                (10070, enc_dict([(10071, enc_i32(0))])),
            ]
        )
        obj_rail11 = enc_dict(
            [
                (58, enc_str("railroad_buildsite11")),
                (59, enc_str("railroad_buildsite")),
                (11112, enc_str("railroad_tags")),
            ]
        )
        raw_bin = (
            b"abba"
            + struct.pack("<I", 2)
            + enc_dict(
                [
                    (500, rk500),
                    (10200, rk10200),
                    (60, obj_tower),
                    (60, obj_gsm_up),
                    (60, obj_rail_up),
                    (60, obj_tp_back),
                    (60, obj_rail11),
                ]
            )
        )
        src = Path(self.temp_dir.name) / "uc_ut_raw.bin"
        dst1 = Path(self.temp_dir.name) / "uc_ut_407.bin"
        dst2 = Path(self.temp_dir.name) / "uc_ut_407_pass2.bin"
        src.write_bytes(raw_bin)

        rep1 = adapt_city_items_for_407(src, dst1)
        self.assertEqual(rep1["remapped_unique_collections_counts"].get("11356->11377"), 1)
        self.assertEqual(rep1["remapped_unique_collections_counts"].get("11357->11378"), 1)
        self.assertEqual(rep1["remapped_unique_collections_counts"].get("11648->11666"), 1)
        self.assertEqual(rep1["remapped_unique_collections_counts"].get("11385->11406"), 1)
        self.assertEqual(rep1["remapped_unique_collections_counts"].get("11391->11412"), 1)
        self.assertEqual(rep1["remapped_unique_collections_counts"].get("11539->11557"), 2)
        self.assertEqual(rep1["remapped_unique_collections_counts"].get("11652->11670"), 2)
        self.assertEqual(rep1["remapped_uber_telecom_config_counts"].get("11368->11389"), 1)
        self.assertEqual(rep1["remapped_uber_telecom_config_counts"].get("11371->11392"), 1)
        self.assertEqual(rep1["remapped_uber_telecom_config_counts"].get("11379->11400"), 1)
        self.assertEqual(rep1["remapped_counts"].get("11367"), 1)
        self.assertEqual(rep1["remapped_counts"].get("11380"), 1)
        self.assertEqual(rep1["remapped_counts"].get("11381"), 1)
        self.assertEqual(rep1["remapped_counts"].get("11382"), 1)
        self.assertEqual(rep1["remapped_counts"].get("11383"), 1)
        self.assertEqual(rep1["remapped_counts"].get("11384"), 1)
        self.assertEqual(rep1["remapped_counts"].get("11640"), 1)
        self.assertEqual(rep1["remapped_nested_counts"].get("11641->11659"), 1)
        self.assertEqual(rep1["remapped_nested_counts"].get("11646->11664"), 1)
        self.assertEqual(rep1["remapped_nested_counts"].get("11647->11665"), 1)
        self.assertEqual(rep1["post_407_places_disabled"], 1)

        # Decode adapted objects to confirm train_platform_back was relocated & gated
        out = dst1.read_bytes()
        pool_start, offsets = _locate_string_table(out)
        def _gs(idx: int) -> str:
            st = pool_start + offsets[idx]
            en = out.find(b"\x00", st)
            return out[st:en].decode("utf-8")
        def _rd(pos: int):
            tag = out[pos]
            if (tag & 0x3F) == 0 and (tag & 0xC0) != 0:
                cnt, p = _read_count(out, pos + 1, tag & 0xC0)
                d = {}
                for _ in range(cnt):
                    k = struct.unpack_from("<H", out, p)[0]; p += 2
                    v, p = _rd(p)
                    d[k] = v
                return d, p
            if tag == 0x04: return struct.unpack_from("<i", out, pos + 1)[0], pos + 5
            if tag == 0x08: return _gs(struct.unpack_from("<I", out, pos + 1)[0]), pos + 5
            return None, _skip_abba2_value(out, pos)
        rcnt, p = _read_count(out, 9, out[8] & 0xC0)
        objs_out = {}
        for _ in range(rcnt):
            rk = struct.unpack_from("<H", out, p)[0]; p += 2
            if rk == 60:
                d, p = _rd(p)
                objs_out[d[58]] = d
            else:
                p = _skip_abba2_value(out, p)
        self.assertEqual(objs_out["train_platform_back"][46], DISABLED_PLACE_LEVEL)
        self.assertEqual(objs_out["train_platform_back"][10070][10071], DISABLED_PLACE_ROOM_ID)
        self.assertEqual(objs_out["population_picker1_stage1"][11388], 35000)
        self.assertEqual(objs_out["population_picker1_stage1"][11401], 8)
        self.assertEqual(objs_out["population_picker1_stage1"][11402], "gsm_resource1")
        self.assertEqual(objs_out["population_picker1_stage1"][11403], 1)
        self.assertEqual(objs_out["switching_center_stage1"][11404], 4500)
        self.assertEqual(objs_out["switching_center_stage1"][11405], 1)
        self.assertIn(11658, objs_out["railway_supply_center_stage1"])
        self.assertEqual(objs_out["railway_supply_center_stage1"][11658][11665], "coins")
        self.assertEqual(objs_out["railroad_buildsite11"][11122], "railroad_tags")

        # Strict idempotency on pass 2 (all 11xxx/116xx keys & global sections)
        rep2 = adapt_city_items_for_407(dst1, dst2)
        self.assertEqual(rep2["unique_collections_keys_remapped"], 0)
        self.assertEqual(rep2["uber_telecom_config_keys_remapped"], 0)
        self.assertEqual(rep2["keys_remapped"], 0)
        self.assertEqual(rep2["nested_keys_remapped"], 0)
        self.assertEqual(rep2["post_407_places_disabled"], 0)
        self.assertEqual(dst1.read_bytes(), dst2.read_bytes())

        # Verify craft_line_material_base department rewrite ("craft_line_materials" -> "craft_materials")
        from megapolis_local_service.abba_adapter import extract_catalog_from_abba2

        obj_tc_metall = enc_dict(
            [
                (58, enc_str("trade_center_metall")),
                (59, enc_str("craft_line_material_base")),
                (82, enc_str("craft_line_materials")),
            ]
        )
        tc_src = Path(self.temp_dir.name) / "tc_raw.bin"
        tc_dst = Path(self.temp_dir.name) / "tc_407.bin"
        tc_src.write_bytes(b"abba" + struct.pack("<I", 2) + enc_dict([(500, rk500), (60, obj_tc_metall)]))
        adapt_city_items_for_407(tc_src, tc_dst)
        tc_cat = extract_catalog_from_abba2(tc_dst, adapted_407=True)
        self.assertEqual(tc_cat["trade_center_metall"]["shop_department"], "craft_materials")

        # Hierarchy compat re-parents `craft_line_material_base` from `craft_materials:` directly under `materials:` idempotently
        from megapolis_local_service.abba_adapter import adapt_city_hierarchy_for_407

        h_src = Path(self.temp_dir.name) / "h_mat.yml"
        d_src = Path(self.temp_dir.name) / "d_mat.yml"
        h_dst1 = Path(self.temp_dir.name) / "h_mat_407.yml"
        h_dst2 = Path(self.temp_dir.name) / "h_mat_407_p2.yml"
        h_src.write_text(
            'hierarchy:\n  materials:\n    - "blueprint"\n  craft_materials:\n    - "craft_line_material_base"\n    - "trade_center_metall"\n',
            encoding="utf-8",
        )
        d_src.write_text("drawing:\n  items: {}\n", encoding="utf-8")
        hr1 = adapt_city_hierarchy_for_407(h_src, d_src, h_dst1)
        self.assertEqual(hr1["compat_aliases_injected"], 1)
        h_out = h_dst1.read_text(encoding="utf-8")
        self.assertEqual(h_out.count('"craft_line_material_base"'), 1)
        self.assertIn('  materials:\n    - "craft_line_material_base"', h_out)
        hr2 = adapt_city_hierarchy_for_407(h_dst1, d_src, h_dst2)
        self.assertEqual(hr2["compat_aliases_injected"], 0)
        self.assertEqual(h_out, h_dst2.read_text(encoding="utf-8"))

    def test_classic_rail_materials_and_ring_road_rewire(self) -> None:
        import struct

        from megapolis_local_service.abba_adapter import (
            DISABLED_PLACE_LEVEL,
            DISABLED_PLACE_ROOM_ID,
            _locate_string_table,
            _read_count,
            _skip_abba2_value,
            adapt_city_items_for_407,
            adapt_city_options_for_407,
        )

        strings = [
            "",
            "railroad_buildsite11",
            "railroad_buildsite",
            "monorail_bridge_buildsite",
            "monorail_buildsite",
            "trade_center_metall",
            "trade_center_wood",
            "rails",
            "sleeper",
            "carrying_rail",
            "monorail_support",
            "auto_creatable_building_place",
            "moutain_decor_base",
            "buildsite_terrain_base",
            "road_junction_place",
            "road_junction_project_buildsite",
            "road_junction_project_place",
            "road_junction_project_stage3",
            "road_junction_buildsite",
            "road_junction_buildsite_real",
            "road_junction",
            "road_junction_new_11",
            "road_junction_back",
            "transport_overpass_place",
            "transport_overpass_project_buildsite",
            "transport_overpass_project_place",
            "transport_overpass_project_stage4",
            "transport_overpass_buildsite",
            "transport_overpass",
            "transport_overpass_place3",
            "transport_overpass_long",
            "overpass_long_base",
            "beltway_ring_place",
            "beltway_ring_project_buildsite",
            "beltway_ring_buildsite",
            "beltway_ring_stage1",
            "beltway_ring_stage3",
            "beltway_hoover_bridge_place",
            "beltway_hoover_bridge_project_buildsite",
            "beltway_hoover_bridge_buildsite",
            "beltway_road6_place",
            "beltway_road6_project_buildsite",
            "beltway_road6_project_stage8",
            "beltway_greip_bridge_place",
            "beltway_greip_bridge_project_buildsite",
            "beltway_greip_bridge_buildsite",
            "beltway_road12_project_stage7",
            "beltway_smart_stage3",
            "beltway_suspension_bridge_entry_buildsite",
            "beltway_suspension_bridge_stage1",
            "beltway_boomslang_stage1",
            "beltway_spiderboat_harbor_project_back",
            "beltway_spiderboat_harbor_buildsite",
            "beltway_spiderboat_harbor_stage1",
            "beltway_spiderboat_harbor_project_stage1",
            "beltway_spiderboat_harbor_project_stage2",
        ]
        s_idx = {s: i for i, s in enumerate(strings)}

        def enc_dict(items: list[tuple[int, bytes]]) -> bytes:
            out = bytearray([0x40, len(items)])
            for k, v in items:
                out += struct.pack("<H", k) + v
            return bytes(out)

        def enc_i32(val: int) -> bytes:
            return struct.pack("<Bi", 0x04, val)

        def enc_str(val: str) -> bytes:
            return struct.pack("<BI", 0x08, s_idx[val])

        pool = bytearray()
        offs: list[int] = []
        for s in strings:
            offs.append(len(pool))
            pool += s.encode("utf-8") + b"\x00"
        rk500 = enc_dict(
            [
                (1, b"\x82" + struct.pack("<H", len(pool)) + bytes(pool)),
                (2, b"\x44" + bytes([len(offs)]) + struct.pack(f"<{len(offs)}I", *offs)),
            ]
        )

        obj_rr = enc_dict(
            [
                (58, enc_str("railroad_buildsite11")),
                (59, enc_str("railroad_buildsite")),
                (11, enc_dict([(12, enc_str("trade_center_wood")), (12, enc_str("trade_center_metall"))])),
                (
                    53,
                    enc_dict(
                        [
                            (52, enc_dict([(50, enc_str("trade_center_metall")), (51, enc_i32(1))])),
                            (52, enc_dict([(50, enc_str("trade_center_wood")), (51, enc_i32(1))])),
                        ]
                    ),
                ),
            ]
        )
        obj_mono = enc_dict(
            [
                (58, enc_str("monorail_bridge_buildsite")),
                (59, enc_str("monorail_buildsite")),
                (11, enc_dict([(12, enc_str("trade_center_metall")), (12, enc_str("trade_center_wood"))])),
                (
                    53,
                    enc_dict(
                        [
                            (52, enc_dict([(50, enc_str("trade_center_metall")), (51, enc_i32(1))])),
                            (52, enc_dict([(50, enc_str("trade_center_wood")), (51, enc_i32(1))])),
                        ]
                    ),
                ),
            ]
        )
        obj_rj_place = enc_dict(
            [
                (58, enc_str("road_junction_place")),
                (59, enc_str("auto_creatable_building_place")),
                (44, enc_str("road_junction_project_place")),
                (46, enc_i32(9)),
                (6, enc_dict([(8, enc_str("road_junction_project_buildsite"))])),
            ]
        )
        obj_ov_place = enc_dict(
            [
                (58, enc_str("transport_overpass_place")),
                (59, enc_str("auto_creatable_building_place")),
                (44, enc_str("transport_overpass_project_place")),
                (46, enc_i32(9)),
                (6, enc_dict([(8, enc_str("transport_overpass_project_buildsite"))])),
                (76, enc_dict([(77, enc_str("road_junction_project_stage3"))])),
            ]
        )
        obj_ov_long = enc_dict(
            [
                (58, enc_str("transport_overpass_long")),
                (59, enc_str("overpass_long_base")),
                (626, enc_dict([(627, enc_dict([(629, enc_str("transport_overpass_project_stage4"))]))])),
            ]
        )
        obj_ring_place = enc_dict(
            [
                (58, enc_str("beltway_ring_place")),
                (59, enc_str("auto_creatable_building_place")),
                (46, enc_i32(9)),
                (6, enc_dict([(8, enc_str("beltway_ring_project_buildsite"))])),
                (76, enc_dict([(77, enc_str("transport_overpass_project_stage4"))])),
            ]
        )
        obj_hoover_place = enc_dict(
            [
                (58, enc_str("beltway_hoover_bridge_place")),
                (59, enc_str("auto_creatable_building_place")),
                (46, enc_i32(9)),
                (6, enc_dict([(8, enc_str("beltway_hoover_bridge_project_buildsite"))])),
                (626, enc_dict([(627, enc_dict([(629, enc_str("beltway_road6_project_stage8"))]))])),
            ]
        )
        obj_greip_place = enc_dict(
            [
                (58, enc_str("beltway_greip_bridge_place")),
                (59, enc_str("auto_creatable_building_place")),
                (43, enc_i32(24)),
                (6, enc_dict([(8, enc_str("beltway_greip_bridge_project_buildsite"))])),
                (76, enc_dict([(77, enc_str("beltway_road12_project_stage7"))])),
            ]
        )
        obj_susp_entry_bs = enc_dict(
            [
                (58, enc_str("beltway_suspension_bridge_entry_buildsite")),
                (59, enc_str("buildsite_terrain_base")),
                (626, enc_dict([(627, enc_dict([(629, enc_str("beltway_suspension_bridge_stage1"))]))])),
            ]
        )
        obj_road6_place = enc_dict(
            [
                (58, enc_str("beltway_road6_place")),
                (59, enc_str("auto_creatable_building_place")),
                (46, enc_i32(9)),
                (10070, enc_dict([(10071, enc_i32(0))])),
            ]
        )
        obj_rj_back = enc_dict(
            [
                (58, enc_str("road_junction_back")),
                (59, enc_str("moutain_decor_base")),
                (
                    753,
                    enc_dict(
                        [
                            (754, enc_dict([(755, enc_str("road_junction_project_buildsite"))])),
                            (754, enc_dict([(755, enc_str("road_junction_project_stage3"))])),
                            (754, enc_dict([(755, enc_str("road_junction_project_buildsite"))])),
                            (754, enc_dict([(755, enc_str("road_junction_project_stage3"))])),
                        ]
                    ),
                ),
            ]
        )
        obj_spider_back = enc_dict(
            [
                (58, enc_str("beltway_spiderboat_harbor_project_back")),
                (59, enc_str("moutain_decor_base")),
                (
                    753,
                    enc_dict(
                        [
                            (754, enc_dict([(755, enc_str("beltway_spiderboat_harbor_project_stage1"))])),
                            (754, enc_dict([(755, enc_str("beltway_spiderboat_harbor_project_stage2"))])),
                        ]
                    ),
                ),
            ]
        )
        raw_bin = (
            b"abba"
            + struct.pack("<I", 2)
            + enc_dict(
                [
                    (500, rk500),
                    (60, obj_rr),
                    (60, obj_mono),
                    (60, obj_rj_place),
                    (60, obj_ov_place),
                    (60, obj_ov_long),
                    (60, obj_ring_place),
                    (60, obj_hoover_place),
                    (60, obj_greip_place),
                    (60, obj_susp_entry_bs),
                    (60, obj_road6_place),
                    (60, obj_rj_back),
                    (60, obj_spider_back),
                ]
            )
        )

        src = Path(self.temp_dir.name) / "rr_beltway_raw.bin"
        dst1 = Path(self.temp_dir.name) / "rr_beltway_407.bin"
        dst2 = Path(self.temp_dir.name) / "rr_beltway_407_p2.bin"
        src.write_bytes(raw_bin)

        rep1 = adapt_city_items_for_407(src, dst1)
        self.assertEqual(rep1["classic_rail_materials_restored"], 2)
        self.assertEqual(rep1["classic_map_places_rewired"], 7)
        self.assertEqual(rep1["classic_decor_hides_rewired"], 2)
        self.assertEqual(rep1["post_407_places_disabled"], 1)

        out = dst1.read_bytes()
        pool_start, offsets = _locate_string_table(out)

        def _gs(idx: int) -> str:
            st = pool_start + offsets[idx]
            return out[st : out.find(b"\x00", st)].decode("utf-8")

        def _rd_list(pos: int):
            tag = out[pos]
            if (tag & 0x3F) == 0 and (tag & 0xC0) != 0:
                cnt, p = _read_count(out, pos + 1, tag & 0xC0)
                items = []
                for _ in range(cnt):
                    k = struct.unpack_from("<H", out, p)[0]
                    p += 2
                    v, p = _rd_list(p)
                    items.append((k, v))
                return items, p
            if tag == 0x04:
                return struct.unpack_from("<i", out, pos + 1)[0], pos + 5
            if tag == 0x08:
                return _gs(struct.unpack_from("<I", out, pos + 1)[0]), pos + 5
            return None, _skip_abba2_value(out, pos)

        rcnt, p = _read_count(out, 9, out[8] & 0xC0)
        objs_out: dict[str, list[tuple[int, object]]] = {}
        for _ in range(rcnt):
            rk = struct.unpack_from("<H", out, p)[0]
            p += 2
            if rk == 60:
                items, p = _rd_list(p)
                tn = dict(items)[58]
                objs_out[str(tn)] = items
            else:
                p = _skip_abba2_value(out, p)

        def _field(name: str, key: int):
            return dict(objs_out[name])[key]

        # Railroad & monorail materials restored in both key 11 & key 53
        self.assertEqual([v for _, v in _field("railroad_buildsite11", 11)], ["sleeper", "rails"])
        self.assertEqual([dict(entry)[50] for _, entry in _field("railroad_buildsite11", 53)], ["rails", "sleeper"])
        self.assertEqual([v for _, v in _field("monorail_bridge_buildsite", 11)], ["carrying_rail", "monorail_support"])
        self.assertEqual(
            [dict(entry)[50] for _, entry in _field("monorail_bridge_buildsite", 53)],
            ["carrying_rail", "monorail_support"],
        )

        # Ring Road places rewired with levels, images, collapsed reqs, and aligned footprint
        self.assertEqual(_field("road_junction_place", 6), [(8, "road_junction_buildsite")])
        self.assertEqual(_field("road_junction_place", 44), "road_junction_new_11")
        self.assertEqual(_field("transport_overpass_place", 6), [(8, "transport_overpass_buildsite")])
        self.assertEqual(_field("transport_overpass_place", 44), "transport_overpass_place3")
        self.assertEqual(_field("transport_overpass_place", 46), 11)
        self.assertEqual(_field("transport_overpass_place", 75), [(76, "road_junction")])
        self.assertEqual(_field("transport_overpass_long", 626), [(627, [(629, "transport_overpass")])])
        self.assertEqual(_field("beltway_ring_place", 6), [(8, "beltway_ring_buildsite")])
        self.assertEqual(_field("beltway_ring_place", 46), 31)
        self.assertEqual(_field("beltway_ring_place", 75), [(76, "transport_overpass")])
        self.assertEqual(_field("beltway_hoover_bridge_place", 59), "building_place")
        self.assertEqual(_field("beltway_hoover_bridge_place", 6), [(8, "beltway_hoover_bridge_buildsite")])
        self.assertEqual(_field("beltway_hoover_bridge_place", 626), [(627, [(629, "beltway_ring_stage1")])])
        self.assertEqual(_field("beltway_greip_bridge_place", 43), 53)
        self.assertEqual(_field("beltway_greip_bridge_place", 75), [(76, "beltway_smart_stage3")])
        self.assertEqual(
            _field("beltway_suspension_bridge_entry_buildsite", 626),
            [(627, [(629, "beltway_boomslang_stage1")])],
        )
        self.assertEqual(_field("beltway_road6_place", 46), DISABLED_PLACE_LEVEL)
        self.assertEqual(_field("beltway_road6_place", 10070), [(10071, DISABLED_PLACE_ROOM_ID)])
        self.assertEqual(
            [dict(entry)[755] for _, entry in _field("road_junction_back", 753)],
            ["road_junction_buildsite", "road_junction_buildsite_real", "road_junction", "road_junction_buildsite"],
        )
        self.assertEqual(
            [dict(entry)[755] for _, entry in _field("beltway_spiderboat_harbor_project_back", 753)],
            ["beltway_spiderboat_harbor_buildsite", "beltway_spiderboat_harbor_stage1"],
        )

        # Pass 2 must be strictly idempotent for all rewire/material/hide/disable passes
        rep2 = adapt_city_items_for_407(dst1, dst2)
        self.assertEqual(rep2["classic_rail_materials_restored"], 0)
        self.assertEqual(rep2["classic_map_places_rewired"], 0)
        self.assertEqual(rep2["classic_decor_hides_rewired"], 0)
        self.assertEqual(rep2["post_407_places_disabled"], 0)
        # Objects without single-pass 72..148 key shifts are byte-for-byte identical on pass 2
        idem_src = Path(self.temp_dir.name) / "rr_beltway_idem.bin"
        idem_dst1 = Path(self.temp_dir.name) / "rr_beltway_idem_1.bin"
        idem_dst2 = Path(self.temp_dir.name) / "rr_beltway_idem_2.bin"
        idem_src.write_bytes(
            b"abba"
            + struct.pack("<I", 2)
            + enc_dict(
                [
                    (500, rk500),
                    (60, obj_rr),
                    (60, obj_mono),
                    (60, obj_rj_place),
                    (60, obj_hoover_place),
                    (60, obj_susp_entry_bs),
                    (60, obj_road6_place),
                    (60, obj_rj_back),
                    (60, obj_spider_back),
                ]
            )
        )
        adapt_city_items_for_407(idem_src, idem_dst1)
        adapt_city_items_for_407(idem_dst1, idem_dst2)
        self.assertEqual(idem_dst1.read_bytes(), idem_dst2.read_bytes())

        # `adapt_city_options_for_407` rewires active Ring Road `require:` lines idempotently
        opt_src = Path(self.temp_dir.name) / "beltway_opts.yml"
        opt_dst1 = Path(self.temp_dir.name) / "beltway_opts_407.yml"
        opt_dst2 = Path(self.temp_dir.name) / "beltway_opts_407_p2.yml"
        opt_src.write_text(
            'railroad:\n'
            '  "0":\n'
            '    map:\n'
            '      - class: "beltway_road94_free"\n'
            '        require: "beltway_road6_project_stage8"\n'
            '      # - class: "commented_old"\n'
            '      #   require: "beltway_road6_project_stage8"\n'
            '      - class: "beltway_vert_tunnel4"\n'
            '        require: "beltway_tunnel6_project_stage8"\n'
            '      - class: "bridge_tile"\n'
            '        require: "bridge_leviathan_project_stage4"\n'
            'roads:\n'
            '  "0":\n'
            '    segments:\n'
            '      - from: [20, 53]\n'
            '        to: [20, 58]\n'
            '        require: # completion\n'
            '          - "road_junction_project_stage3" # source class\n'
            '          # - "transport_overpass_project_stage4"\n'
            '        feature:\n'
            '          - "road_junction_project_stage3"\n'
            '    fake_segments:\n'
            '      - from: [17, 96]\n'
            '        to: [21, 96]\n'
            '        require:\n'
            '          - "transport_overpass_project_stage4"\n'
            '          - "bridge_leviathan_project_stage4"\n'
            '      - from: [-18, 96]\n'
            '        to: [16, 96]\n'
            '        require:\n'
            '          - "logistics_center_stage2"\n'
            '  "1":\n'
            '    segments:\n'
            '      - from: [1, 3]\n'
            '        to: [1, 6]\n'
            '        require:\n'
            '          - "transport_overpass_project_stage4"\n',
            encoding="utf-8",
        )
        or1 = adapt_city_options_for_407(opt_src, opt_dst1)
        self.assertEqual(or1["beltway_requires_rewired"], 5)
        opt_out = opt_dst1.read_text(encoding="utf-8")
        self.assertIn('      - class: "beltway_road_buildsite94"\n', opt_out)
        self.assertIn('        require: "beltway_ring_stage1"\n', opt_out)
        self.assertIn('      #   require: "beltway_road6_project_stage8"\n', opt_out)
        self.assertIn('        require: "beltway_tunnel_exit1_stage1"\n', opt_out)
        self.assertIn('        require: "bridge_leviathan_stage1"\n', opt_out)
        self.assertIn('          - "road_junction" # source class\n', opt_out)
        self.assertIn('          - "transport_overpass"\n', opt_out)
        self.assertIn('          - "bridge_leviathan_project_stage4"\n', opt_out)
        self.assertIn('          # - "transport_overpass_project_stage4"\n', opt_out)
        self.assertIn('        feature:\n          - "road_junction_project_stage3"\n', opt_out)
        self.assertIn('        to: [1, 6]\n        require:\n          - "transport_overpass_project_stage4"\n', opt_out)
        self.assertIn(
            '      - from: [16, 97]\n        to: [16, 97]\n'
            '        feature:\n          - "city_fb_release_2014_01_10"\n'
            '        require:\n          - "logistics_center_stage2"\n',
            opt_out,
        )
        or2 = adapt_city_options_for_407(opt_dst1, opt_dst2)
        self.assertEqual(or2["beltway_requires_rewired"], 0)
        self.assertEqual(opt_out, opt_dst2.read_text(encoding="utf-8"))

        # `adapt_city_hierarchy_for_407` rewires Room-0 Ring Road zone unlock build_place_class idempotently
        from megapolis_local_service.abba_adapter import adapt_city_hierarchy_for_407

        hz_src = Path(self.temp_dir.name) / "hz_raw.yml"
        dz_src = Path(self.temp_dir.name) / "dz_raw.yml"
        hz_dst1 = Path(self.temp_dir.name) / "hz_407.yml"
        hz_dst2 = Path(self.temp_dir.name) / "hz_407_p2.yml"
        hz_src.write_text(
            "zones:\n"
            "  room_0:\n"
            "    zone_1:\n"
            "      unlock:\n"
            "        build_place_class: road_junction_project_buildsite\n"
            "    zone_4:\n"
            "      unlock:\n"
            "        build_place_class: transport_overpass_project_buildsite\n"
            "    zone_8:\n"
            "      unlock:\n"
            "        build_place_class: tunnel_inlet_out_project_buildsite\n"
            "    zone_9:\n"
            "      unlock:\n"
            "        build_place_class: bridge_leviathan_project_buildsite\n",
            encoding="utf-8",
        )
        dz_src.write_text("drawing:\n  items: {}\n", encoding="utf-8")
        hz1 = adapt_city_hierarchy_for_407(hz_src, dz_src, hz_dst1)
        self.assertEqual(hz1["zone_unlocks_rewired"], 4)
        hz_out = hz_dst1.read_text(encoding="utf-8")
        self.assertIn("build_place_class: road_junction_place", hz_out)
        self.assertIn("build_place_class: transport_overpass_place", hz_out)
        self.assertIn("build_place_class: tunnel_inlet_out_place", hz_out)
        self.assertIn("build_place_class: bridge_leviathan_place", hz_out)
        hz2 = adapt_city_hierarchy_for_407(hz_dst1, dz_src, hz_dst2)
        self.assertEqual(hz2["zone_unlocks_rewired"], 0)
        self.assertEqual(hz_out, hz_dst2.read_text(encoding="utf-8"))

    def test_city_options_407_repairs_gelicon_and_rejects_unknown_diagonal_roads(self) -> None:
        from megapolis_local_service.abba_adapter import adapt_city_options_for_407

        source = self.root / "options.yml"
        adapted = self.root / "options_407.yml"
        repeated = self.root / "options_407_repeated.yml"
        roads = (
            'roads:\n'
            '  "0":\n'
            '    fake_segments:\n'
            '      - from: [72, 149] # Gelicon\n'
            '        to: [73, 148]\n'
            '        require:\n'
            '          - "beltway_gelicon_project_stage1"\n'
            '      - from: [74, 149]\n'
            '        to: [72, 149]\n'
            '  "1":\n'
            '    segments:\n'
            '      - from: [-1, 0]\n'
            '        to: [-1, 0]\n'
        )
        source.write_text(roads, encoding="utf-8")
        self.assertEqual(adapt_city_options_for_407(source, adapted)["road_segments_repaired"], 1)
        self.assertTrue(adapted.read_text(encoding="utf-8").startswith(
            roads.replace("from: [72, 149] # Gelicon", "from: [73, 149] # Gelicon")
        ))
        self.assertEqual(adapt_city_options_for_407(adapted, repeated)["road_segments_repaired"], 0)
        self.assertEqual(adapted.read_bytes(), repeated.read_bytes())

        source.write_text(roads.replace("to: [-1, 0]", "to: [0, -1]"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, r"roads room 1 segments: 4\.07 cannot expand"):
            adapt_city_options_for_407(source, adapted)
        self.assertEqual(adapted.read_bytes(), repeated.read_bytes())

    def test_beltway_map_dialog_abba2_config_hub_keys_and_unbuilt_back_tags(self) -> None:
        import struct

        from megapolis_local_service.abba_adapter import (
            BELTWAY_COLLIDING_DICT_407_KEY,
            BELTWAY_COINS_LIMIT_407_KEY,
            BELTWAY_HUB_MAX_PROFIT_COEF,
            BELTWAY_PROFIT_COEF_407_KEY,
            BELTWAY_ROOM0_ROUTE_EDGES,
            BELTWAY_ROOM0_ZONE_STATIONS,
            BELTWAY_STATION_TAG_407_KEY,
            _locate_string_table,
            _read_count,
            _skip_abba2_value,
            adapt_city_items_for_407,
        )

        # Minimal rev-83782 string pool intentionally missing all 10 route tags
        # (`beltway_novum_ring`, etc.) and `"beltway"` to exercise rk=500 extension.
        strings = [
            "bus",
            "beltway_ring_stage1",
            "beltway_transportation_base",
            "beltway_ring",
            "beltway_smart_stage3",
            "beltway_smart",
            "traffic_management",
            "beltway_novum_back",
            "moutain_decor_base",
            "beltway_novum_place",
            "auto_creatable_building_place",
            "ring_road1",
            "beltway_novum",
        ]
        pool = bytearray()
        offsets: list[int] = []
        for s in strings:
            offsets.append(len(pool))
            pool += s.encode("utf-8") + b"\x00"
        sidx = {s: i for i, s in enumerate(strings)}

        def enc_dict(items: list[tuple[int, bytes]]) -> bytes:
            body = b"".join(struct.pack("<H", k) + v for k, v in items)
            return struct.pack("<BB", 0x40, len(items)) + body

        def enc_str(name: str) -> bytes:
            return struct.pack("<BI", 0x08, sidx[name])

        def enc_i32(val: int) -> bytes:
            return struct.pack("<Bi", 0x04, val)

        def enc_f32_arr(val: float) -> bytes:
            return struct.pack("<BBf", 0x49, 4, val)

        # Real city_items_2.bin uses 0x09 byte array for both sk=1 and sk=2
        offsets_bytes = struct.pack(f"<{len(offsets)}I", *offsets)
        rk500 = enc_dict(
            [
                (1, struct.pack("<BH", 0x89, len(pool)) + bytes(pool)),
                (2, struct.pack("<BB", 0x49, len(offsets_bytes)) + offsets_bytes),
            ]
        )
        tc_block = enc_dict(
            [
                (10506, enc_dict([(10507, enc_str("bus")), (10508, enc_dict([]))])),
            ]
        )
        rk10200 = enc_dict([(10201, enc_dict([(10203, enc_dict([(10505, tc_block)]))]))])

        obj_ring_s1 = enc_dict(
            [
                (58, enc_str("beltway_ring_stage1")),
                (59, enc_str("beltway_transportation_base")),
                (109, enc_f32_arr(0.14)),
                (11179, enc_i32(150_000)),
                (11180, enc_str("beltway_ring")),
            ]
        )
        obj_smart_s3 = enc_dict(
            [
                (58, enc_str("beltway_smart_stage3")),
                (59, enc_str("beltway_transportation_base")),
                (11189, enc_dict([(11190, enc_str("traffic_management"))])),
                (11179, enc_i32(250_000)),
                (11180, enc_str("beltway_smart")),
            ]
        )
        obj_novum_back = enc_dict(
            [
                (58, enc_str("beltway_novum_back")),
                (59, enc_str("moutain_decor_base")),
                (73, enc_dict([(74, enc_str("moutain_decor_base")), (74, enc_str("beltway_novum_back"))])),
            ]
        )
        obj_novum_place = enc_dict(
            [
                (58, enc_str("beltway_novum_place")),
                (59, enc_str("auto_creatable_building_place")),
                (
                    73,
                    enc_dict(
                        [
                            (74, enc_str("ring_road1")),
                            (74, enc_str("beltway_novum")),
                            (74, enc_str("beltway_novum_place")),
                        ]
                    ),
                ),
            ]
        )

        raw_abba = (
            b"abba"
            + struct.pack("<I", 2)
            + enc_dict(
                [
                    (500, rk500),
                    (10200, rk10200),
                    (60, obj_ring_s1),
                    (60, obj_smart_s3),
                    (60, obj_novum_back),
                    (60, obj_novum_place),
                ]
            )
        )

        src = Path(self.temp_dir.name) / "beltway_map_src.bin"
        dst1 = Path(self.temp_dir.name) / "beltway_map_407.bin"
        dst2 = Path(self.temp_dir.name) / "beltway_map_407_p2.bin"
        src.write_bytes(raw_abba)

        rep1 = adapt_city_items_for_407(src, dst1)
        self.assertEqual(rep1["beltway_transport_config_injected"], 1)
        self.assertEqual(rep1["beltway_hubs_remapped"], 2)
        self.assertEqual(rep1["beltway_back_places_patched"], 2)
        # Transport and route tags, plus the classic Hoover Bridge prerequisite.
        self.assertEqual(rep1["strings_appended"], 19)

        buf = dst1.read_bytes()
        pool_start, new_offsets = _locate_string_table(buf)

        def get_str(idx: int) -> str:
            st = pool_start + new_offsets[idx]
            en = buf.find(b"\x00", st)
            return buf[st:en].decode("utf-8", "replace")

        def decode_val(p: int) -> tuple[object, int]:
            tag = buf[p]
            sb = tag & 0xC0
            bt = tag & 0x3F
            if sb == 0:
                if bt == 0x04:
                    return struct.unpack_from("<i", buf, p + 1)[0], p + 5
                if bt == 0x08:
                    return get_str(struct.unpack_from("<I", buf, p + 1)[0]), p + 5
                if bt == 0x01:
                    return bool(buf[p + 1]), p + 2
                return f"scalar(0x{tag:02x})", _skip_abba2_value(buf, p)
            cnt, np = _read_count(buf, p + 1, sb)
            if bt == 0x00:
                items = []
                for _ in range(cnt):
                    ck = struct.unpack_from("<H", buf, np)[0]
                    np += 2
                    cv, np = decode_val(np)
                    items.append((ck, cv))
                return items, np
            if bt == 0x09 and cnt == 4:
                return ("f32_arr", struct.unpack_from("<f", buf, np)[0]), np + 4
            return f"arr(0x{tag:02x},{cnt})", _skip_abba2_value(buf, p)

        # Decode top-level entries
        pos = 8
        rt = buf[pos]
        pos += 1
        rc, pos = _read_count(buf, pos, rt & 0xC0)
        objs_by_name: dict[str, list[tuple[int, object]]] = {}
        gc_decoded: list[tuple[int, object]] | None = None
        for _ in range(rc):
            rk = struct.unpack_from("<H", buf, pos)[0]
            pos += 2
            if rk == 500:
                pos = _skip_abba2_value(buf, pos)
                continue
            val, pos = decode_val(pos)
            if rk == 10200:
                gc_decoded = val  # type: ignore[assignment]
            else:
                fields = val  # type: ignore[assignment]
                name = dict(fields).get(58)
                if isinstance(name, str):
                    objs_by_name[name] = fields

        # 1. Verify global transport config `"beltway"` section
        assert gc_decoded is not None
        env_dict = dict(dict(dict(gc_decoded)[10201])[10203])  # type: ignore[arg-type]
        tc_entries = env_dict[10523]  # type: ignore[index]
        beltway_bodies = [
            dict(entry)[10526]
            for ek, entry in tc_entries  # type: ignore[union-attr]
            if ek == 10524 and dict(entry).get(10525) == "beltway"
        ]
        self.assertEqual(len(beltway_bodies), 1)
        bw_cfg = dict(beltway_bodies[0])

        # 1a. rooms_locations (11177)
        rl_dict = dict(bw_cfg[11177])
        self.assertEqual(rl_dict[11178], 0)
        loc_pairs = [(dict(e)[11181], dict(e)[11182]) for ek, e in rl_dict[11179] if ek == 11180]
        self.assertEqual(loc_pairs, list(BELTWAY_ROOM0_ZONE_STATIONS))

        # 1b. zone_profit_coefs (11191) with 0x49 4-byte float arrays
        zpc_items = bw_cfg[11191]
        self.assertEqual(zpc_items[0], (11192, 0))
        zone_entries = [e for ek, e in zpc_items if ek == 11193]
        self.assertEqual(len(zone_entries), 10)
        z1_sizes = [
            (dict(se)[11197], dict(se)[11198])
            for sek, se in dict(zone_entries[0])[11195]
            if sek == 11196
        ]
        self.assertEqual(len(z1_sizes), 17)
        self.assertEqual(z1_sizes[0][0], 9)
        self.assertEqual(z1_sizes[-1][0], 41)
        self.assertEqual(z1_sizes[0][1][0], "f32_arr")
        self.assertEqual([int(v[1] * 100.0) for _, v in z1_sizes], list(range(1, 18)))

        # 1c. routes (11034) bidirectional graph
        routes_items = bw_cfg[11034]
        self.assertEqual(routes_items[0], (11035, 0))
        edges_found: set[tuple[str, str, str]] = set()
        for fk, fe in routes_items:
            if fk == 11036:
                fd = dict(fe)
                src_tag = fd[11037]
                for tk, te in fd[11038]:
                    if tk == 11039:
                        td = dict(te)
                        edges_found.add((src_tag, td[11040], td[11041]))
        self.assertEqual(len(edges_found), 2 * len(BELTWAY_ROOM0_ROUTE_EDGES))
        for a, b, rtag in BELTWAY_ROOM0_ROUTE_EDGES:
            self.assertIn((a, b, rtag), edges_found)
            self.assertIn((b, a, rtag), edges_found)

        # 2. Verify hub 11179/11180 -> 11189/11190 remap and beltway_smart_stage3 collision avoidance
        ring_d = dict(objs_by_name["beltway_ring_stage1"])
        self.assertEqual(ring_d[BELTWAY_COINS_LIMIT_407_KEY], 150_000)
        self.assertEqual(ring_d[BELTWAY_STATION_TAG_407_KEY], "beltway_ring")
        self.assertAlmostEqual(ring_d[BELTWAY_PROFIT_COEF_407_KEY][1], 0.14, places=5)

        smart_keys = [k for k, _ in objs_by_name["beltway_smart_stage3"]]
        self.assertEqual(smart_keys.count(BELTWAY_COINS_LIMIT_407_KEY), 1)
        smart_d = dict(objs_by_name["beltway_smart_stage3"])
        self.assertEqual(smart_d[BELTWAY_COINS_LIMIT_407_KEY], 250_000)
        self.assertEqual(smart_d[BELTWAY_STATION_TAG_407_KEY], "beltway_smart")
        self.assertEqual(smart_d[BELTWAY_COLLIDING_DICT_407_KEY], [(11190, "traffic_management")])

        # 3. Verify beltway_novum_back & beltway_novum_place have station_tag at quest_tags[0]
        back_d = dict(objs_by_name["beltway_novum_back"])
        back_tags = [v for k, v in back_d[72] if k == 73]
        self.assertEqual(back_tags, ["beltway_novum", "moutain_decor_base", "beltway_novum_back"])
        self.assertAlmostEqual(
            back_d[BELTWAY_PROFIT_COEF_407_KEY][1],
            BELTWAY_HUB_MAX_PROFIT_COEF["beltway_novum"],
            places=5,
        )

        place_d = dict(objs_by_name["beltway_novum_place"])
        place_tags = [v for k, v in place_d[72] if k == 73]
        self.assertEqual(place_tags[0], "beltway_novum")
        self.assertEqual(set(place_tags), {"beltway_novum", "ring_road1", "beltway_novum_place"})

        # 4. Pass 2 on global config + hub objects (without single-pass 72..148 keys) is byte-identical
        idem_src = Path(self.temp_dir.name) / "beltway_idem.bin"
        idem_d1 = Path(self.temp_dir.name) / "beltway_idem_1.bin"
        idem_d2 = Path(self.temp_dir.name) / "beltway_idem_2.bin"
        idem_src.write_bytes(
            b"abba"
            + struct.pack("<I", 2)
            + enc_dict([(500, rk500), (10200, rk10200), (60, obj_smart_s3)])
        )
        ir1 = adapt_city_items_for_407(idem_src, idem_d1)
        ir2 = adapt_city_items_for_407(idem_d1, idem_d2)
        self.assertEqual(ir1["beltway_transport_config_injected"], 1)
        self.assertEqual(ir2["beltway_transport_config_injected"], 0)
        self.assertEqual(ir2["beltway_hubs_remapped"], 0)
        self.assertEqual(ir2["strings_appended"], 0)
        self.assertEqual(idem_d1.read_bytes(), idem_d2.read_bytes())

    def test_old_airport_restored_places_and_early_wild_landmark_preview(self) -> None:
        import struct

        from megapolis_local_service.abba_adapter import (
            DISABLED_PLACE_LEVEL,
            DISABLED_PLACE_ROOM_ID,
            adapt_city_hierarchy_for_407,
            adapt_city_items_for_407,
            extract_catalog_from_abba2,
        )

        pool_strs: list[str] = [""]

        def sidx(s: str) -> int:
            if s not in pool_strs:
                pool_strs.append(s)
            return pool_strs.index(s)

        def enc_hdr(count: int) -> bytes:
            if count < 0x100:
                return struct.pack("<BB", 0x40, count)
            return struct.pack("<BH", 0x80, count)

        def enc_dict(items: list[tuple[int, bytes]]) -> bytes:
            return enc_hdr(len(items)) + b"".join(struct.pack("<H", k) + v for k, v in items)

        def enc_str(s: str) -> bytes:
            return struct.pack("<BI", 0x08, sidx(s))

        def enc_i32(v: int) -> bytes:
            return struct.pack("<Bi", 0x04, v)

        def enc_bool(v: bool) -> bytes:
            return struct.pack("<BB", 0x01, 1 if v else 0)

        def mk_obj(
            name: str,
            sc: str,
            *,
            lv: int = 1,
            oid: int | None = None,
            x: int | None = None,
            y: int | None = None,
            creates: tuple[str, ...] = (),
            produce: str | None = None,
            zone: str | None = None,
            req: tuple[str, ...] = (),
            room_id: int = 0,
            image: str | None = None,
        ) -> bytes:
            fields: list[tuple[int, bytes]] = [
                (58, enc_str(name)),
                (59, enc_str(sc)),
                (88, enc_str(sc)),  # rev-83782 key 88 -> 4.07 key 87
                (46, enc_i32(lv)),
                (10070, enc_dict([(10071, enc_i32(room_id))])),
            ]
            if image is not None:
                fields.append((44, enc_str(image)))
            if oid is not None:
                fields.append((61, enc_i32(oid)))
            if x is not None and y is not None:
                fields.extend([(65, enc_i32(x)), (66, enc_i32(y)), (97, enc_i32(2)), (43, enc_i32(2))])
            if creates:
                fields.append((6, enc_dict([(8, enc_str(c)) for c in creates])))
            if produce is not None:
                fields.append((69, enc_str(produce)))
            if zone is not None:
                fields.append((40, enc_str(zone)))
            if req:
                fields.append((76, enc_dict([(77, enc_str(r)) for r in req])))
            return enc_dict(fields)

        objs: list[tuple[int, bytes]] = [
            # Block 1: Old Airport existing objects + post-2020 airport_new_place
            (60, mk_obj("airport_new_place", "auto_creatable_building_place", lv=1, oid=-16803, x=45, y=74, creates=("airport_new_buildsite",), zone="size_x")),
            (60, mk_obj("airport_new_buildsite", "buildsite_terrain_base", lv=1, x=45, y=74)),
            (60, mk_obj("airport_terminal_place", "auto_creatable_building_place", lv=1, oid=-16889, x=37, y=78, creates=("airport_terminal_stage1",), zone="size_x")),
            (60, mk_obj("airport_terminal_buildsite", "buildsite_terrain_base", lv=1, x=37, y=78, produce="airport_terminal_stage1")),
            (60, mk_obj("airport_terminal_buildsite_real", "buildsite_terrain_base", lv=1, x=37, y=78, produce="airport_terminal_stage1")),
            (60, mk_obj("airport_terminal_stage1", "buildsite_terrain_base", lv=1, x=37, y=78, image="airport_terminal_stage1_new")),
            (60, mk_obj("airport_runway_buildsite", "buildsite_terrain_base", lv=1, x=53, y=72)),
            (60, mk_obj("airport_runway_buildsite_real", "buildsite_terrain_base", lv=1, x=53, y=72)),
            (60, mk_obj("airport_runway_stage1", "buildsite_terrain_base", lv=1, x=53, y=72)),
            (60, mk_obj("airport_runway_stage2", "buildsite_terrain_base", lv=1, x=53, y=72)),
            (60, mk_obj("airport_stage6_level1", "buildsite_terrain_base", lv=1, x=53, y=72)),
            (60, mk_obj("airport_repair_buildsite", "buildsite_terrain_base", lv=12, x=38, y=81, produce="airport_repair_stage3")),
            (60, mk_obj("airport_repair_buildsite_real", "buildsite_terrain_base", lv=3, x=38, y=81, produce="airport_repair_stage3")),
            (60, mk_obj("airport_repair_stage1", "buildsite_terrain_base", lv=12, x=38, y=81, produce="airport_repair_stage2")),
            (60, mk_obj("airport_plane1_buildsite", "airport_plane_city_factory_base", lv=3, x=39, y=75, produce="airport_plane1_stage1")),
            (60, mk_obj("airport_plane1_buildsite_real", "airport_plane_city_factory_base", lv=3, x=39, y=75, produce="airport_plane1_stage1")),
            # Block 2: Restored western furniture workshop + plasma arc
            (60, mk_obj("first_furniture_workshop_buildsite", "furniture_factory_base", lv=8, x=29, y=34, produce="first_furniture_workshop_stage1")),
            (60, mk_obj("plasma_arc_ec", "buildsite_terrain_base", lv=15, x=79, y=91)),
            # Scope B: Auto-derived military conveyor, water/solar module, and railroad tunnel 7
            (60, mk_obj("conveyor_light_tanks", "factory_with_queue_base", lv=10, x=-108, y=130, image="conveyor_light_tanks")),
            (60, mk_obj("additional_water_station_module_buildsite1", "additional_water_station_module_base", lv=12, x=93, y=22, image="additional_water_station_module1_1")),
            (60, mk_obj("additional_water_station_module_buildsite_real1", "additional_water_station_module_base", lv=15, x=93, y=22, image="additional_water_station_module1_1")),
            (60, mk_obj("railroad_tunnel7_buildsite", "railroad_tunnel_object_base", lv=16, x=22, y=78, image="railroad_tunnel7_buildsite")),
            # Block 3: Early-preview eligible & excluded landmarks + companion decors
            (60, mk_obj("big_airport_place", "building_place", lv=15, oid=-10060053, x=-5, y=-44, creates=("big_airport_buildsite",), zone="size_x")),
            (60, mk_obj("big_airport_buildsite", "buildsite_terrain_base", lv=37, x=-5, y=-44)),
            (60, mk_obj("ancient_monastery_place", "restart_event_building_place", lv=15, oid=-19060, x=104, y=67, creates=("ancient_monastery_buildsite",), zone="size_x")),
            (60, mk_obj("ancient_monastery_buildsite", "buildsite_leisure_base", lv=15, x=104, y=67)),
            (60, mk_obj("telecom_company_roads", "moutain_decor_base", lv=30, oid=-10052967, x=-194, y=103, zone="size_x", image="telecom_company_roads")),
            (60, mk_obj("avto_buoy1", "moutain_decor_base", lv=41, oid=-10052968, x=3, y=-70, zone="size_x", image="avto_buoy")),
            (60, mk_obj("mega_racers_headquarters_back", "moutain_decor_base", lv=30, oid=-10052969, x=86, y=142, zone="size_x", image="mega_racers_headquarters_back")),
            # Excluded: _action_place duplicate when sibling _place exists
            (60, mk_obj("coast_hotel_action_place", "restart_event_building_place", lv=15, oid=-19101, x=94, y=-13, creates=("coast_hotel_buildsite",), zone="size_x")),
            (60, mk_obj("coast_hotel_place", "restart_event_building_place", lv=15, oid=-19102, x=94, y=-13, creates=("coast_hotel_buildsite",), zone="size_x")),
            (60, mk_obj("coast_hotel_buildsite", "coast_hotel_city_factory_base", lv=15, x=94, y=-13)),
            # Excluded: unsupported target superclass
            (60, mk_obj("tikal_temple_place", "restart_event_building_place", lv=15, oid=-19103, x=120, y=50, creates=("tikal_temple_buildsite",), zone="size_x")),
            (60, mk_obj("tikal_temple_buildsite", "tikal_temple_leisure_base", lv=15, x=120, y=50)),
            # Excluded: target buildsite level <= 4 (rail tunnel)
            (60, mk_obj("railroad_tunnel1_place", "building_place", lv=16, oid=-19104, x=93, y=2, creates=("railroad_tunnel1_buildsite",), zone="size_x")),
            (60, mk_obj("railroad_tunnel1_buildsite", "railroad_tunnel_object_base", lv=1, x=93, y=2)),
            # Excluded: explicit uncached/overlapping exclude list
            (60, mk_obj("archons_villa_place", "restart_event_building_place", lv=30, oid=-19105, x=354, y=-102, creates=("archons_villa_buildsite",), zone="size_x")),
            (60, mk_obj("archons_villa_buildsite", "buildsite_leisure_base", lv=30, x=354, y=-102)),
            # Excluded: require-gated
            (60, mk_obj("bavarian_inn_place", "building_place", lv=15, oid=-19106, x=74, y=118, creates=("bavarian_inn_buildsite",), zone="size_x", req=("administration_of_festival_stage1",))),
            (60, mk_obj("bavarian_inn_buildsite", "buildsite_leisure_base", lv=15, x=74, y=118)),
        ]

        # Build string table (root key 500 at end, matching real city_items_2.bin)
        pool_blob = bytearray()
        pool_offs: list[int] = []
        for s in pool_strs:
            pool_offs.append(len(pool_blob))
            pool_blob += s.encode("utf-8") + b"\x00"
        k1 = struct.pack("<B", 0x89) + struct.pack("<H", len(pool_blob)) + bytes(pool_blob)
        k2 = struct.pack("<B", 0x45) + struct.pack("<B", len(pool_offs)) + b"".join(struct.pack("<I", o) for o in pool_offs)
        rk500 = enc_dict([(1, k1), (2, k2)])

        src = Path(self.temp_dir.name) / "old_airport_wild_src.bin"
        dst1 = Path(self.temp_dir.name) / "old_airport_wild_407_1.bin"
        dst2 = Path(self.temp_dir.name) / "old_airport_wild_407_2.bin"
        dst3 = Path(self.temp_dir.name) / "old_airport_wild_407_pass2.bin"
        src.write_bytes(b"abba" + struct.pack("<I", 2) + enc_dict(objs + [(500, rk500)]))

        rep1 = adapt_city_items_for_407(src, dst1)
        # 2 disabled post-4.07 places in fixture: airport_new_place + tikal_temple_place
        self.assertEqual(rep1["post_407_places_disabled"], 2)
        # 4 rewired airport_terminal_* objects (place, stage1, buildsite, buildsite_real -> (41, 74))
        self.assertEqual(rep1["classic_map_places_rewired"], 4)
        # 3 Old Airport places + 2 Block 2 + 3 Scope B (conveyor_light_tanks, water_module1, railroad_tunnel7)
        self.assertEqual(rep1["synthetic_map_places_injected"], 8)
        # 2 synthetic ground/road decors: airport_back (38, 72), airport_road (39, 70)
        self.assertEqual(rep1["synthetic_map_decors_injected"], 2)
        self.assertGreaterEqual(rep1["classic_item_chains_patched"], 12)
        # 3 eligible early preview places: big_airport_place, ancient_monastery_place, coast_hotel_place
        self.assertEqual(rep1["early_preview_places_lowered"], 3)
        # 1 eligible companion decor: telecom_company_roads (buoy & excluded skipped)
        self.assertEqual(rep1["early_preview_decors_lowered"], 1)

        cat = extract_catalog_from_abba2(dst1, adapted_407=True)
        # Block 1 assertions: default classic terminal at (41, 74) + concrete tarmac (38, 72) & road (39, 70)
        self.assertEqual(cat["airport_new_place"]["level"], DISABLED_PLACE_LEVEL)
        self.assertEqual(cat["airport_new_place"]["room_ids"], [DISABLED_PLACE_ROOM_ID])
        self.assertEqual(cat["airport_terminal_place"]["superclass"], "auto_creatable_building_place")
        self.assertEqual(cat["airport_terminal_buildsite"]["cost_buy_game"], 5000)
        self.assertTrue(cat["airport_terminal_buildsite"]["shop_available"])
        self.assertEqual(cat["airport_terminal_buildsite"]["shop_department"], "buildsite")
        self.assertEqual(cat["airport_terminal_buildsite_real"]["cost_buy_real"], 5)
        self.assertEqual(cat["airport_back"]["superclass"], "moutain_decor_base")
        self.assertEqual(cat["airport_back"]["level"], 1)
        self.assertEqual(cat["airport_road"]["superclass"], "moutain_decor_base")
        self.assertEqual(cat["airport_road"]["level"], 1)
        self.assertEqual(cat["airport_runway_place"]["superclass"], "building_place")
        self.assertEqual(cat["airport_runway_place"]["level"], 1)
        self.assertEqual(cat["airport_runway_buildsite"]["produce"], "airport_runway_stage1")
        self.assertEqual(cat["airport_runway_buildsite"]["cost_buy_game"], 15000)
        self.assertTrue(cat["airport_runway_buildsite"]["shop_available"])
        self.assertEqual(cat["airport_runway_buildsite"]["shop_department"], "buildsite")
        self.assertEqual(cat["airport_runway_stage1"]["produce"], "airport_runway_stage2")
        self.assertEqual(cat["airport_runway_stage2"]["produce"], "airport_stage6_level1")
        self.assertEqual(cat["airport_repair_buildsite"]["produce"], "airport_repair_stage1")
        self.assertTrue(cat["airport_repair_buildsite"]["shop_available"])
        self.assertEqual(cat["airport_repair_place"]["superclass"], "building_place")
        self.assertEqual(cat["airport_plane1_place"]["superclass"], "building_place")
        self.assertNotIn("airport_plane2_place", cat)  # target absent -> not injected
        # Block 2 + Scope B auto-derived assertions
        self.assertEqual(cat["first_furniture_workshop_place"]["superclass"], "building_place")
        self.assertTrue(cat["first_furniture_workshop_buildsite"]["shop_available"])
        self.assertEqual(cat["first_furniture_workshop_buildsite"]["shop_department"], "buildsite")
        self.assertEqual(cat["plasma_arc_ec_place"]["superclass"], "building_place")
        self.assertEqual(cat["plasma_arc_ec"]["cost_buy_game"], 250000)
        self.assertTrue(cat["plasma_arc_ec"]["shop_available"])
        self.assertEqual(cat["conveyor_light_tanks_place"]["superclass"], "building_place")
        self.assertEqual(cat["conveyor_light_tanks"]["cost_buy_game"], 25000)
        self.assertTrue(cat["conveyor_light_tanks"]["shop_available"])
        self.assertEqual(cat["additional_water_station_module_place1"]["superclass"], "building_place")
        self.assertEqual(cat["railroad_tunnel7_place"]["superclass"], "building_place")
        # Block 3 assertions (places + companion decors + disabled post-4.07 places)
        self.assertEqual(cat["big_airport_place"]["level"], 1)
        self.assertEqual(cat["big_airport_buildsite"]["level"], 37)  # buildsite unlock gate preserved!
        self.assertEqual(cat["ancient_monastery_place"]["level"], 1)
        self.assertEqual(cat["ancient_monastery_buildsite"]["level"], 15)
        self.assertEqual(cat["coast_hotel_place"]["level"], 1)
        self.assertEqual(cat["coast_hotel_action_place"]["level"], 15)  # duplicate kept hidden
        self.assertEqual(cat["tikal_temple_place"]["level"], DISABLED_PLACE_LEVEL)
        self.assertEqual(cat["tikal_temple_place"]["room_ids"], [DISABLED_PLACE_ROOM_ID])
        self.assertEqual(cat["railroad_tunnel1_place"]["level"], 16)  # lv<=4 target kept hidden
        self.assertEqual(cat["archons_villa_place"]["level"], 30)  # excluded kept hidden
        self.assertEqual(cat["bavarian_inn_place"]["level"], 15)  # require-gated kept hidden
        self.assertEqual(cat["telecom_company_roads"]["level"], 1)  # companion decor lowered
        self.assertEqual(cat["avto_buoy1"]["level"], 41)  # buoy skipped
        self.assertEqual(cat["mega_racers_headquarters_back"]["level"], 30)  # uncached excluded skipped

        # Determinism & pass-2 idempotency
        adapt_city_items_for_407(src, dst2)
        self.assertEqual(dst1.read_bytes(), dst2.read_bytes())
        rep2 = adapt_city_items_for_407(dst1, dst3)
        self.assertEqual(rep2["synthetic_map_places_injected"], 0)
        self.assertEqual(rep2["synthetic_map_decors_injected"], 0)
        self.assertEqual(rep2["classic_item_chains_patched"], 0)
        self.assertEqual(rep2["early_preview_places_lowered"], 0)
        self.assertEqual(rep2["early_preview_decors_lowered"], 0)
        self.assertEqual(rep2["classic_map_places_rewired"], 0)
        self.assertEqual(rep2["post_407_places_disabled"], 0)

        # Hierarchy `:22270` override stripping + classic Old Airport tarmac/terminal & furniture drawing restoration
        h_src = Path(self.temp_dir.name) / "hier_airport_src.yml"
        d_src = Path(self.temp_dir.name) / "draw_airport_src.yml"
        h_dst = Path(self.temp_dir.name) / "hier_airport_407.yml"
        h_src.write_text(
            "hierarchy:\n"
            "  board_orders_base:\n"
            '    - "airport_terminal_stage1"\n'
            "  metro_style_buildsite_factory:\n"
            '    - "airport_plane_city_factory_base"\n'
            "  city_small_airport_plane_factory_base:\n"
            '    - "airport_plane_city_factory_base:22270" #airport_collection\n',
            encoding="utf-8",
        )
        d_src.write_text(
            "drawing:\n"
            "  auto_build_place: #main\n"
            '    - "airport_road"\n'
            '    # - "airport_back"\n'
            "  popup_offset_correction:\n"
            "    airport_terminal_stage1:\n"
            "      x: -2\n"
            "      y: 2\n"
            "  layer_adjustment:\n"
            "#    airport_terminal_stage1: 3\n"
            "#    airport_back: -1\n"
            "  road_links:\n"
            "    airport_terminal_stage1:\n"
            "      road_west:\n"
            "        x: -2\n"
            "        y: -8\n"
            "    road_junction_project_stage3:\n"
            "      east_road:\n"
            "        x: 12\n"
            "        y: 11\n"
            "        flag: 1\n"
            "      overpassIn:\n"
            "        x: 1\n"
            "        y: 0\n"
            "        flag: 113\n"
            "    furniture_center_place: &painting_workshop\n"
            "      point:\n"
            "        x: 2\n"
            "  passive:\n"
            "    - first_furniture_workshop_place\n"
            "    - second_furniture_workshop_place\n"
            "    # - airport_back\n"
            "    - keep_me_passive\n"
            "  complex_objects:\n"
            "    first_furniture_workshop_place:\n"
            "      subitems:\n"
            "        - main:\n"
            "            stage_textures:\n"
            '              - "first_furniture_workshop_stage3_v1"\n'
            "    first_furniture_workshop_stage1:\n"
            "      subitems:\n"
            "        - forest:\n"
            "            stage_textures:\n"
            '              - "first_furniture_workshop_stage1_bg"\n'
            "    furniture_center_place:\n"
            "      subitems:\n"
            "        - main:\n"
            "            stage_textures:\n"
            '              - "furniture_center_place_v1"\n'
            "    furniture_center_buildsite:\n"
            "      subitems: []\n"
            "    furniture_center_stage1:\n"
            "      subitems: []\n"
            "    plasma_arc_ec_place:\n"
            "      subitems:\n"
            "        - plasma_arc_ec:\n"
            "            stage_textures:\n"
            '              - "plasma_arc_ec_place_v1"\n'
            "    airport_stage6_level1:\n"
            "      subitems:\n"
            "        - left:\n"
            "            stage_textures:\n"
            '              - "airport_runway_stage3_left_v1"\n'
            "    airport_terminal_stage1:\n"
            "      skins:\n"
            "        default:\n"
            "          subitems:\n"
            "            - helicopter_pad:\n"
            "                stage_textures:\n"
            '                  - "airport_terminal_stage1_sp4_retrofuture_skin"\n'
            "    postal_center:\n"
            "      skins:\n"
            "        default:\n"
            "          subitems:\n"
            "            - select:\n"
            "                stage_textures:\n"
            '                  - "postal_center_sp4_retrofuture_skin"\n'
            "            - bg:\n"
            "                stage_textures:\n"
            '                  - "postal_center_sp4_retrofuture_skin_bg"\n'
            "        postal_center_sp7_halloween_skin:\n"
            "          subitems:\n"
            "            - select:\n"
            "                stage_textures:\n"
            '                  - "postal_center_sp7_halloween_skin"\n'
            "    city_market:\n"
            "      skins:\n"
            "        default:\n"
            "          subitems:\n"
            "            - main:\n"
            "                stage_textures:\n"
            '                  - "city_market_sp4_retrofuture_skin"\n'
            "            - top:\n"
            "                stage_textures:\n"
            '                  - "city_market_sp4_retrofuture_skin_top"\n',
            encoding="utf-8",
        )
        h_rep = adapt_city_hierarchy_for_407(h_src, d_src, h_dst)
        h_out = h_dst.read_text(encoding="utf-8")
        self.assertIn('- "airport_plane_city_factory_base"', h_out)
        self.assertNotIn("airport_plane_city_factory_base:22270", h_out)
        # board_orders_base hijack of airport_terminal_stage1 stripped!
        self.assertNotIn('  board_orders_base:\n    - "airport_terminal_stage1"', h_out)
        # Missing/commented synthetic places, decors & Scope B existing decors injected into auto_build_place
        self.assertGreaterEqual(h_rep["auto_build_places_added"], 54)
        self.assertIn('    - "airport_back"\n', h_out)
        self.assertIn('    - "painting_workshop_place"\n', h_out)
        self.assertIn('    - "plasma_arc_ec_place"\n', h_out)
        self.assertNotIn('    - "sawmill_forest_place"\n', h_out)
        self.assertIn('    - "missile_base_road"\n', h_out)
        self.assertIn('    - "conveyor_light_tanks_place"\n', h_out)
        self.assertIn('    - "railroad_tunnel7_place"\n', h_out)
        self.assertEqual(h_rep["unpassived_places"], 2)
        self.assertNotIn("- first_furniture_workshop_place", h_out)
        self.assertNotIn("- second_furniture_workshop_place", h_out)
        self.assertIn("    - airport_back\n", h_out)
        self.assertIn("    airport_back: -1\n", h_out)
        self.assertIn("#    airport_terminal_stage1: 3\n", h_out)
        self.assertNotIn("\n    airport_terminal_stage1: 3\n", h_out)
        self.assertIn('"airport_back_left_v1"', h_out)
        self.assertIn('"airport_back_right_v1"', h_out)
        # Classic airport_terminal_stage1 uses direct subitems: (no 2020 skins: wrapper)
        self.assertIn("    airport_terminal_stage1:\n      subitems:\n", h_out)
        self.assertIn('"airport_terminal_stage1_v1"', h_out)
        self.assertIn('"airport_parking_v1"', h_out)
        self.assertNotIn('"airport_terminal_stage1_sp4_retrofuture_skin"', h_out)
        # popup_offset_correction preserved AND road_links y:-8 -> y:-4 aligned to airport_road (39, 70)
        self.assertIn("      x: -2\n      y: 2\n", h_out)
        self.assertIn("      road_west:\n        x: -2\n        y: -4\n", h_out)
        junction_links = (
            "      east_road:\n        x: 12\n        y: 11\n        flag: 1\n"
            "      overpassIn:\n        x: 1\n        y: 0\n        flag: 113\n"
        )
        self.assertIn("    road_junction_project_stage3:\n" + junction_links, h_out)
        self.assertIn("    road_junction:\n" + junction_links, h_out)
        self.assertEqual(h_rep["companion_entries_cloned"], 1)
        self.assertIn("- keep_me_passive", h_out)
        # Furniture Factory preserves pine forest layers & fixes +7-tile stage1 anchor bug
        self.assertIn('"first_furniture_workshop_place_v1"', h_out)
        self.assertIn('"first_furniture_workshop_buildsite_bg"', h_out)
        self.assertNotIn('"first_furniture_workshop_stage3_v1"', h_out)
        self.assertIn('"first_furniture_workshop_stage2_bg"', h_out)
        self.assertNotIn('"first_furniture_workshop_stage1_bg"', h_out)
        self.assertIn("    painting_workshop_place:", h_out)
        self.assertIn('"painting_workshop_place_v1"', h_out)
        self.assertIn('"painting_workshop_place_bg"', h_out)
        self.assertIn('"painting_workshop_road"', h_out)
        for stage in ("buildsite", "stage1"):
            name = f"painting_workshop_{stage}"
            block = h_out.split(f"    {name}:\n", 1)[1].split(f"    furniture_center_{stage}:\n", 1)[0]
            self.assertIn(f'- "{name}_v1"', block)
            self.assertIn(f'- "{name}_bg"\n            not_selectable: true\n            local_layer: -1\n', block)
            self.assertIn('- "painting_workshop_road"\n            not_selectable: true\n            local_layer: -3\n', block)
        self.assertIn('"plasma_arc_ec_v1"', h_out)
        self.assertNotIn('"plasma_arc_ec_place_v1"', h_out)
        # Universal skins: unwrapper converts postal_center & city_market to classic direct subitems
        self.assertEqual(h_rep["skins_blocks_unwrapped"], 2)
        self.assertIn("    postal_center:\n      subitems:\n", h_out)
        self.assertIn('"postal_center"', h_out)
        self.assertIn('"postal_center_bg"', h_out)
        self.assertNotIn("postal_center_sp7_halloween_skin", h_out)
        self.assertIn("    city_market:\n      subitems:\n", h_out)
        self.assertIn('"city_market"', h_out)
        self.assertIn('"city_market_top"', h_out)
        # Pass-2 idempotency on city_hierarchy adaptation!
        h_dst2 = Path(self.temp_dir.name) / "hier_airport_407_pass2.yml"
        h_rep2 = adapt_city_hierarchy_for_407(h_dst, h_dst, h_dst2)
        self.assertEqual(h_rep2["unpassived_places"], 0)
        self.assertEqual(h_rep2["drawing_blocks_restored"], 0)
        self.assertEqual(h_rep2["skins_blocks_unwrapped"], 0)
        self.assertEqual(h_rep2["auto_build_places_added"], 0)

        # Legacy save migration removes dead `airport_new_buildsite` AND relocates
        # shifted `airport_terminal_stage1` from (37, 78), (37, 72), or (41, 72) -> 0-pixel verified (41, 74) idempotently.
        profile_id = "legacy_airport_mig_profile"
        self.authority.ensure_profile(profile_id)
        with self.authority.repo.transaction():
            self.authority.repo.upsert_object(
                profile_id,
                "9999001",
                type_name="airport_new_buildsite",
                x=45,
                y=74,
                room_id=0,
            )
            self.authority.repo.upsert_object(
                profile_id,
                "9999002",
                type_name="airport_terminal_stage1",
                x=37,
                y=78,
                room_id=0,
            )
            self.authority.repo.upsert_object(
                profile_id,
                "9999003",
                type_name="airport_terminal_buildsite",
                x=37,
                y=72,
                room_id=0,
            )
            self.authority.repo.upsert_object(
                profile_id,
                "9999004",
                type_name="airport_terminal_stage1",
                x=41,
                y=72,
                room_id=0,
            )
            mig = self.authority.repo.migrate_legacy_unsupported_objects(profile_id)
            mig2 = self.authority.repo.migrate_legacy_unsupported_objects(profile_id)
        self.assertGreaterEqual(mig["removed"], 1)
        self.assertGreaterEqual(mig["migrated"], 3)
        self.assertEqual(mig2["migrated"], 0)
        self.assertIsNone(self.authority.repo.get_object(profile_id, "9999001"))
        relocated = self.authority.repo.get_object(profile_id, "9999002")
        assert relocated is not None
        self.assertEqual((relocated["x"], relocated["y"]), (41, 74))
        relocated2 = self.authority.repo.get_object(profile_id, "9999003")
        assert relocated2 is not None
        self.assertEqual((relocated2["x"], relocated2["y"]), (41, 74))
        relocated3 = self.authority.repo.get_object(profile_id, "9999004")
        assert relocated3 is not None
        self.assertEqual((relocated3["x"], relocated3["y"]), (41, 74))

    def test_step1_decors_and_step2_endgame_complex_rewiring_and_clones(self) -> None:
        """Verify Step 1 (Room-0 trees/decors/north_congress + clones) and Step 2
        (data-driven Military/Research/Spaceport classic rewiring, global req
        rewrites, superclass remaps, Spaceport prototype blueprint restoration,
        and strict Pass-2 idempotency).
        """
        import struct
        from megapolis_local_service.abba_adapter import (
            _encode_abba2_dict,
            _encode_array_header,
            _encode_dict_header,
            adapt_city_hierarchy_for_407,
            adapt_city_items_for_407,
            extract_catalog_from_abba2,
        )

        pool = bytearray()
        offsets: list[int] = []
        sidx: dict[str, int] = {}

        def add_s(text: str) -> int:
            if text in sidx:
                return sidx[text]
            idx = len(offsets)
            offsets.append(len(pool))
            pool.extend(text.encode("utf-8") + b"\x00")
            sidx[text] = idx
            return idx

        for s in (
            "",
            "auto_creatable_building_place",
            "building_place",
            "buildsite",
            "buildsite_terrain_base",
            "military_base_object_base",
            "factory_with_queue_base",
            "spaceport_factory_base",
            "research_prototype_buildsite_base",
            "spaceport_prototype_buildsite_base",
            "research_launching_pad_with_train_base",
            "research_base_launching_pad_base",
            "size_x",
            "token_military1",
            "token_research1",
            "token_spaceport1",
            "drawing_mining_draft",
            "drawing_mining_simple",
            "drawing_mining_standard",
            "air_forces_military_base_place",
            "air_forces_military_base_project_place",
            "air_forces_military_base_project_buildsite",
            "air_forces_military_base_project_stage3",
            "air_forces_military_base_buildsite",
            "air_forces_military_base_stage1",
            "af_mb_anim_a",
            "moutain_decor_base",
            "fuselages_craft_factory_place",
            "fuselages_craft_factory_buildsite",
            "fuselages_craft_factory_stage3",
            "fuselages_factory_place",
            "fuselages_factory_buildsite",
            "fuselages_factory_stage1",
            "fuselage_ap16_prototype_place",
            "fuselage_ap16_prototype_buildsite",
            "fuselage_ap16_prototype",
            "fuselage1_prototype_buildsite",
            "fuselage1_prototype",
            "bm_launching_pad_stage1",
            "rocket_body_cs12_prototype_place",
            "rocket_body_cs12_prototype_buildsite",
            "rocket_body_cs12_prototype",
            "rocket_body1_prototype_buildsite",
            "rocket_body1_prototype",
            "research_warehouse_place",
            "research_warehouse_buildsite",
            "research_warehouse_stage3",
            "atmospheric_sounders_launching_pad_stage1",
            "spaceport_prototype_null",
            "conveyor_tactical_bombers_place",
            "bomber_factory_buildsite",
            "conveyor_tactical_bombers",
            "conveyor_strategic_bombers",
        ):
            add_s(s)

        enc_s = lambda s: struct.pack("<BI", 0x08, add_s(s))
        enc_i = lambda v: struct.pack("<Bi", 0x04, int(v))
        enc_b = lambda v: struct.pack("<BB", 0x01, 1 if v else 0)
        enc_rooms0 = lambda: _encode_abba2_dict([(10071, enc_i(0))])
        enc_mats = lambda items: _encode_abba2_dict(
            [(52, _encode_abba2_dict([(50, enc_s(m)), (51, enc_i(q))])) for m, q in items]
        )
        enc_creates = lambda tgts: _encode_abba2_dict([(8, enc_s(t)) for t in tgts])
        enc_req = lambda rs: _encode_abba2_dict([(77, enc_s(r)) for r in rs])
        enc_qtags = lambda ts: _encode_abba2_dict([(74, enc_s(t)) for t in ts])

        def mk_obj(name: str, sc: str, x: int, y: int, *, w: int = 4, h: int = 4, img: str = "", level: int = 21,
                   targets: tuple[str, ...] = (), mats: tuple[tuple[str, int], ...] = (), produce: str = "",
                   reqs: tuple[str, ...] = ()) -> bytes:
            fields: list[tuple[int, bytes]] = [
                (58, enc_s(name)),
                (59, enc_s(sc)),
                (88, enc_s(sc)),
                (44, enc_s(img or name)),
                (46, enc_i(level)),
                (65, enc_i(x)),
                (66, enc_i(y)),
                (97, enc_i(w)),
                (43, enc_i(h)),
                (70, enc_i(0)),
                (73, enc_qtags((name, sc))),
                (10070, enc_rooms0()),
            ]
            if targets:
                fields.append((6, enc_creates(targets)))
            if mats:
                fields.append((53, enc_mats(mats)))
            if produce:
                fields.append((69, enc_s(produce)))
            if reqs:
                fields.append((76, enc_req(reqs)))
            return _encode_abba2_dict(fields)

        objects = [
            # Military base + ambient anim referencing retired stage
            mk_obj("air_forces_military_base_place", "auto_creatable_building_place", 240, 18,
                   img="air_forces_military_base_project_place", targets=("air_forces_military_base_project_buildsite",)),
            mk_obj("air_forces_military_base_project_buildsite", "buildsite_terrain_base", 240, 18,
                   mats=(("token_military1", 10),), produce="air_forces_military_base_project_stage3"),
            mk_obj("air_forces_military_base_project_stage3", "buildsite_terrain_base", 240, 18),
            mk_obj("air_forces_military_base_buildsite", "military_base_object_base", 240, 18,
                   produce="air_forces_military_base_stage1"),
            mk_obj("air_forces_military_base_stage1", "military_base_object_base", 240, 18),
            mk_obj("af_mb_anim_a", "moutain_decor_base", 240, 18, reqs=("air_forces_military_base_project_stage3",)),
            # Shifted tactical bomber conveyor + strategic bomber synthetic target
            mk_obj("conveyor_tactical_bombers_place", "auto_creatable_building_place", 274, -1, w=7, h=4,
                   targets=("bomber_factory_buildsite",)),
            mk_obj("bomber_factory_buildsite", "buildsite_terrain_base", 274, -1, w=7, h=4,
                   mats=(("token_military1", 50),)),
            mk_obj("conveyor_tactical_bombers", "factory_with_queue_base", 277, 6, w=7, h=4),
            mk_obj("conveyor_strategic_bombers", "factory_with_queue_base", 274, -2, w=4, h=7),
            # Research Base factory + prototype (superclass remap!) + disabled warehouse + fallback req
            mk_obj("fuselages_craft_factory_place", "auto_creatable_building_place", -132, -52,
                   targets=("fuselages_craft_factory_buildsite",), reqs=("research_warehouse_stage3",)),
            mk_obj("fuselages_craft_factory_buildsite", "buildsite_terrain_base", -132, -52,
                   mats=(("token_research1", 55),), produce="fuselages_craft_factory_stage3"),
            mk_obj("fuselages_craft_factory_stage3", "buildsite_terrain_base", -132, -52),
            mk_obj("fuselages_factory_buildsite", "spaceport_factory_base", -132, -52,
                   mats=(("drawing_mining_draft", 1),), produce="fuselages_factory_stage1"),
            mk_obj("fuselages_factory_stage1", "spaceport_factory_base", -132, -52),
            mk_obj("fuselage_ap16_prototype_place", "auto_creatable_building_place", -133, -41, w=1, h=1,
                   targets=("fuselage_ap16_prototype_buildsite",)),
            mk_obj("fuselage_ap16_prototype_buildsite", "spaceport_prototype_buildsite_base", -133, -41, w=1, h=1,
                   mats=(("token_research1", 5),), produce="fuselage_ap16_prototype"),
            mk_obj("fuselage_ap16_prototype", "spaceport_prototype_buildsite_base", -133, -41, w=1, h=1),
            mk_obj("fuselage1_prototype_buildsite", "research_prototype_buildsite_base", -133, -41, w=1, h=1,
                   mats=(("drawing_mining_draft", 1),), produce="fuselage1_prototype"),
            mk_obj("fuselage1_prototype", "research_prototype_buildsite_base", -133, -41, w=1, h=1),
            mk_obj("bm_launching_pad_stage1", "research_launching_pad_with_train_base", -74, -59),
            mk_obj("research_warehouse_place", "auto_creatable_building_place", -162, -105,
                   targets=("research_warehouse_buildsite",)),
            mk_obj("research_warehouse_buildsite", "buildsite_terrain_base", -162, -105,
                   mats=(("token_research1", 20),), produce="research_warehouse_stage3"),
            mk_obj("research_warehouse_stage3", "buildsite_terrain_base", -162, -105),
            mk_obj("atmospheric_sounders_launching_pad_stage1", "research_base_launching_pad_base", -176, -59),
            # Spaceport prototype (stripped materials & produce!)
            mk_obj("rocket_body_cs12_prototype_place", "auto_creatable_building_place", -56, 187, w=1, h=1,
                   targets=("rocket_body_cs12_prototype_buildsite",)),
            mk_obj("rocket_body_cs12_prototype_buildsite", "spaceport_prototype_buildsite_base", -56, 187, w=1, h=1,
                   mats=(("token_spaceport1", 13),), produce="rocket_body_cs12_prototype"),
            mk_obj("rocket_body_cs12_prototype", "spaceport_prototype_buildsite_base", -56, 187, w=1, h=1),
            mk_obj("rocket_body1_prototype_buildsite", "spaceport_prototype_buildsite_base", -56, 187, w=1, h=1,
                   img="spaceport_prototype_null"),
            mk_obj("rocket_body1_prototype", "spaceport_prototype_buildsite_base", -56, 187, w=1, h=1,
                   img="spaceport_prototype_null"),
            # Locked & unlocked spacecraft prototype display stands + classic contract
            _encode_abba2_dict(
                [
                    (58, enc_s("locked_cargo_rocket_cs12_prototype_place")),
                    (59, enc_s("locked_spacecraft_prototype_place")),
                    (88, enc_s("locked_spacecraft_prototype_place")),
                    (46, enc_i(42)),
                    (65, enc_i(-45)),
                    (66, enc_i(194)),
                    (10436, enc_i(1)),
                    (10551, enc_s("cargo_rocket1_prototype")),
                    (11436, enc_s("cargo_rocket_cs12")),
                    (753, _encode_abba2_dict([(754, _encode_abba2_dict([(755, enc_s("rocket_body_cs12_prototype"))]))])),
                    (626, _encode_abba2_dict([(627, _encode_abba2_dict([(629, enc_s("space_research_center_buildsite"))]))])),
                    (10070, enc_rooms0()),
                ]
            ),
            _encode_abba2_dict(
                [
                    (58, enc_s("unlocked_cargo_rocket_cs12_prototype_place")),
                    (59, enc_s("unlocked_spacecraft_prototype_place")),
                    (88, enc_s("unlocked_spacecraft_prototype_place")),
                    (46, enc_i(1)),
                    (65, enc_i(-45)),
                    (66, enc_i(195)),
                    (10551, enc_s("cargo_rocket1_prototype")),
                    (11436, enc_s("cargo_rocket_cs12")),
                    (76, enc_req(("rocket_body_cs12_prototype",))),
                    (10070, enc_rooms0()),
                ]
            ),
            _encode_abba2_dict(
                [
                    (58, enc_s("cargo_rocket_item1_contract")),
                    (59, enc_s("contract_base")),
                    (11392, _encode_abba2_dict([(11393, enc_s("rocket_body1"))])),
                    (11394, enc_s("cargo_rocket1")),
                    (11395, enc_s("cargo_rocket_production_slot")),
                    (11450, struct.pack("<BB", 0x01, 0)),
                    (11451, enc_s("")),
                ]
            ),
        ]

        sp_cfg = _encode_abba2_dict(
            [
                (
                    11419,
                    _encode_abba2_dict(
                        [
                            (
                                11420,
                                _encode_abba2_dict(
                                    [
                                        (11421, enc_s("cargo_rocket1")),
                                        (11424, _encode_abba2_dict([(11425, enc_s("space_mission0_unlock"))])),
                                        (11426, _encode_abba2_dict([(11427, enc_s("rocket_body1_prototype"))])),
                                    ]
                                ),
                            )
                        ]
                    ),
                )
            ]
        )
        rb_cfg = _encode_abba2_dict(
            [
                (
                    11419,
                    _encode_abba2_dict(
                        [
                            (
                                11420,
                                _encode_abba2_dict(
                                    [
                                        (11421, enc_s("atmospheric_sounder1")),
                                        (11426, _encode_abba2_dict([(11427, enc_s("fuselage1_prototype"))])),
                                    ]
                                ),
                            )
                        ]
                    ),
                )
            ]
        )
        rk10200 = _encode_abba2_dict(
            [
                (
                    10201,
                    _encode_abba2_dict(
                        [
                            (10202, enc_s("sqsocial")),
                            (10203, _encode_abba2_dict([(10204, enc_s("prod")), (11400, sp_cfg), (11653, rb_cfg)])),
                        ]
                    ),
                )
            ]
        )

        rk500 = _encode_abba2_dict(
            [
                (1, _encode_array_header(0x09, len(pool)) + bytes(pool)),
                (2, _encode_array_header(0x09, len(offsets) * 4) + b"".join(struct.pack("<I", o) for o in offsets)),
            ]
        )
        root_entries = [(500, rk500), (10200, rk10200)] + [(60, o) for o in objects]
        raw_abba = b"abba" + struct.pack("<I", 2) + _encode_abba2_dict(root_entries)

        src = Path(self.temp_dir.name) / "step2_src.bin"
        dst1 = Path(self.temp_dir.name) / "step2_407.bin"
        dst2 = Path(self.temp_dir.name) / "step2_407_p2.bin"
        src.write_bytes(raw_abba)

        rep1 = adapt_city_items_for_407(src, dst1)
        self.assertEqual(rep1["endgame_complex_places_rewired"], 5)
        self.assertEqual(rep1["classic_superclasses_remapped"], 3)  # fuselage1 buildsite/done + bm_launching_pad_stage1
        self.assertEqual(rep1["post_407_places_disabled"], 1)  # research_warehouse_place
        self.assertEqual(rep1["global_reqs_rewired"], 3)  # af_mb_anim_a + fuselages_craft_factory_place + unlocked_cs12
        self.assertEqual(rep1["classic_decor_hides_rewired"], 1)  # locked_cargo_rocket_cs12_prototype_place
        self.assertEqual(rep1["spacecraft_prototype_links_rewired"], 2)  # locked + unlocked cs12 -> cargo_rocket1
        self.assertGreater(rep1["spaceport_config_keys_remapped"], 10)
        self.assertEqual(rep1["remapped_spaceport_config_counts"].get("11400->11421"), 1)
        self.assertEqual(rep1["remapped_spaceport_config_counts"].get("11653->11671"), 1)
        self.assertEqual(rep1["remapped_counts"].get("11392"), 1)
        self.assertEqual(rep1["remapped_counts"].get("11436"), 2)
        self.assertEqual(rep1["synthetic_map_places_injected"], 1)  # conveyor_strategic_bombers_place

        # Verify locked/unlocked prototype stands decoded fields (k=11457, k=626, k=10436)
        from megapolis_local_service.abba_adapter import (
            _locate_string_table,
            _read_count,
            _skip_abba2_value,
        )
        out_b = dst1.read_bytes()
        ps2, offs2 = _locate_string_table(out_b)
        def _gs2(idx: int) -> str:
            st = ps2 + offs2[idx]
            en = out_b.find(b"\x00", st)
            return out_b[st:en].decode("utf-8")
        def _rd2(p0: int):
            tg = out_b[p0]
            if (tg & 0x3F) == 0 and (tg & 0xC0) != 0:
                c0, pp = _read_count(out_b, p0 + 1, tg & 0xC0)
                res = {}
                for _ in range(c0):
                    kk = struct.unpack_from("<H", out_b, pp)[0]; pp += 2
                    vv, pp = _rd2(pp)
                    res[kk] = vv
                return res, pp
            if tg == 0x04: return struct.unpack_from("<i", out_b, p0 + 1)[0], p0 + 5
            if tg == 0x08: return _gs2(struct.unpack_from("<I", out_b, p0 + 1)[0]), p0 + 5
            return None, _skip_abba2_value(out_b, p0)
        rc2, pp2 = _read_count(out_b, 9, out_b[8] & 0xC0)
        dec_objs = {}
        for _ in range(rc2):
            rk2 = struct.unpack_from("<H", out_b, pp2)[0]; pp2 += 2
            if rk2 == 60:
                dd, pp2 = _rd2(pp2)
                dec_objs[dd[58]] = dd
            else:
                pp2 = _skip_abba2_value(out_b, pp2)
        self.assertEqual(dec_objs["locked_cargo_rocket_cs12_prototype_place"][11457], "cargo_rocket1")
        self.assertEqual(dec_objs["locked_cargo_rocket_cs12_prototype_place"][753][754][755], "rocket_body1_prototype")
        self.assertEqual(dec_objs["locked_cargo_rocket_cs12_prototype_place"][626][627][629], "rocket_body1_prototype_buildsite")
        self.assertEqual(dec_objs["unlocked_cargo_rocket_cs12_prototype_place"][11457], "cargo_rocket1")
        self.assertEqual(dec_objs["unlocked_cargo_rocket_cs12_prototype_place"][10436], 1)
        self.assertEqual(dec_objs["cargo_rocket_item1_contract"][11413][11414], "rocket_body1")
        self.assertEqual(dec_objs["cargo_rocket_item1_contract"][11415], "cargo_rocket1")

        cat = extract_catalog_from_abba2(dst1)
        self.assertEqual(cat["fuselage1_prototype_buildsite"]["superclass"], "spaceport_prototype_buildsite_base")
        self.assertEqual(cat["fuselage1_prototype"]["superclass"], "spaceport_prototype_buildsite_base")
        self.assertEqual(cat["bm_launching_pad_stage1"]["superclass"], "research_base_launching_pad_base")
        self.assertEqual(cat["rocket_body1_prototype_buildsite"]["produce"], "rocket_body1_prototype")
        self.assertEqual(cat["rocket_body1_prototype_buildsite"]["materials"], {"drawing_mining_draft": 1})
        self.assertEqual(cat["conveyor_tactical_bombers"]["cost_buy_game"], 25000)
        self.assertEqual(cat["conveyor_strategic_bombers"]["cost_buy_game"], 25000)
        self.assertEqual(cat["research_warehouse_place"]["level"], 99999)
        self.assertEqual(cat["research_warehouse_place"]["room_ids"], [99])

        # Pass-2 strict idempotency on items
        rep2 = adapt_city_items_for_407(dst1, dst2)
        self.assertEqual(rep2["endgame_complex_places_rewired"], 0)
        self.assertEqual(rep2["classic_superclasses_remapped"], 0)
        self.assertEqual(rep2["global_reqs_rewired"], 0)
        self.assertEqual(rep2["classic_decor_hides_rewired"], 0)
        self.assertEqual(rep2["spacecraft_prototype_links_rewired"], 0)
        self.assertEqual(rep2["spaceport_config_keys_remapped"], 0)
        self.assertEqual(rep2["require_mode_injected"], 0)
        self.assertEqual(rep2["post_407_places_disabled"], 0)
        self.assertEqual(rep2["classic_item_chains_patched"], 0)
        self.assertEqual(rep2["synthetic_map_places_injected"], 0)

        # Verify hierarchy Step-1 activation + complex_objects_clones + spaceport_prototype alias + RB passive block
        h_src = Path(self.temp_dir.name) / "step2_h.yml"
        d_src = Path(self.temp_dir.name) / "step2_d.yml"
        h_dst1 = Path(self.temp_dir.name) / "step2_h407.yml"
        h_dst2 = Path(self.temp_dir.name) / "step2_h407_p2.yml"
        h_src.write_text(
            "hierarchy:\n  house_base:\n    - \"log_hut\"\n  city_buildsite_base:\n    # - \"spaceport_prototype_buildsite_base:15190\" #spaceport\n",
            encoding="utf-8",
        )
        d_src.write_text(
            "drawing:\n"
            "  auto_build_place:\n"
            "    - \"existing_place\"\n"
            "  passive:\n"
            "    # - fuselage1_prototype_buildsite #research_base start\n"
            "    # - fuselage1_prototype #research_base end\n"
            "  complex_objects:\n"
            "    bm_launch_pad_stage1: &bm_launching_pad_comp\n"
            "      subitems:\n"
            "        - bg_1:\n"
            "            stage_textures:\n"
            "              - \"bm_launching_pad_buildsite_left_bottom\"\n"
            "    railroad_tunnel7_buildsite:\n"
            "      subitems:\n"
            "        - main:\n"
            "            stage_textures:\n"
            "              - \"railroad_tunnel7_buildsite_v1\"\n"
            "        - bg:\n"
            "            stage_textures:\n"
            "              - \"railroad_tunnel7_buildsite_bg\"\n",
            encoding="utf-8",
        )
        hr1 = adapt_city_hierarchy_for_407(h_src, d_src, h_dst1)
        h_txt = h_dst1.read_text(encoding="utf-8")
        self.assertEqual(hr1["complex_objects_cloned"], 2)
        self.assertIn('    - "spaceport_prototype_buildsite_base"\n', h_txt)
        self.assertIn("    - fuselage1_prototype_buildsite #research_base start\n", h_txt)
        self.assertIn("    - fuselage1_prototype #research_base end\n", h_txt)
        self.assertIn("    bm_launching_pad_buildsite:\n      subitems:\n", h_txt)
        self.assertEqual(h_txt.count("&bm_launching_pad_comp"), 1)
        self.assertIn("    railroad_tunnel7_place:\n      subitems:\n", h_txt)
        self.assertNotIn('    - "atoll_palm_2_5"\n', h_txt)
        self.assertIn('    - "oasis_palm_1_2"\n', h_txt)
        self.assertIn('    - "oasis_palm_5_3"\n', h_txt)
        self.assertIn('    - "north_congress_place"\n', h_txt)
        self.assertIn('    - "conveyor_strategic_bombers_place"\n', h_txt)

        hr2 = adapt_city_hierarchy_for_407(h_dst1, h_dst1, h_dst2)
        self.assertEqual(hr2["complex_objects_cloned"], 0)
        self.assertEqual(hr2["auto_build_places_added"], 0)
        self.assertEqual(hr2["compat_aliases_injected"], 0)
        self.assertEqual(hr2["unsurrogated_objects"], 0)
        self.assertEqual(hr2["drawing_blocks_restored"], 0)

    def test_earth_overlay_contracts_and_four_layer_rendering_gate(self) -> None:
        """Four-Layer Rendering & Earth Overlay Contract Gate (synthetic + real static root)."""
        import re
        import struct
        import zipfile
        from megapolis_local_service.abba_adapter import (
            _encode_abba2_dict,
            _encode_array_header,
            _locate_string_table,
            _read_count,
            _skip_abba2_value,
            adapt_city_earth_for_407,
            adapt_city_items_for_407,
        )

        # Synthetic city_earth flora typo normalization (`forest_tree_01` -> `forest_tree_1`)
        syn_earth_src = Path(self.temp_dir.name) / "earth_src.dat"
        syn_earth_dst = Path(self.temp_dir.name) / "earth_407.dat"
        syn_earth_src.write_text(
            json.dumps(
                {
                    "descriptor": {
                        "rooms": [
                            {
                                "flora": [
                                    {"texture": "forest_tree_01", "fill": [{"type": "rect_size", "data": [-9, -11, 1, 1], "size": [12, 8]}]},
                                    {"texture": "elka_01", "fill": [{"type": "rect", "data": [1, 1, 2, 2, 1]}]},
                                ],
                                "overlays": {"demo": {"variants": {"data": {"map": ["11"]}}}},
                            }
                        ]
                    }
                }
            ),
            encoding="utf-8",
        )
        earth_rep = adapt_city_earth_for_407(syn_earth_src, syn_earth_dst)
        self.assertEqual(earth_rep["flora_textures_fixed"], 1)
        self.assertEqual(earth_rep["variants_unwrapped"], 1)
        syn_earth_out = json.loads(syn_earth_dst.read_text(encoding="utf-8"))
        self.assertEqual(syn_earth_out["descriptor"]["rooms"][0]["flora"][0]["texture"], "forest_tree_1")
        self.assertEqual(syn_earth_out["descriptor"]["rooms"][0]["flora"][1]["texture"], "elka_01")

        # Part A: Synthetic ABBA2 contract verification for all overlay patch primitives
        str_list: list[str] = [""]
        str_map: dict[str, int] = {"": 0}
        pool = bytearray(b"\x00")
        offsets: list[int] = [0]

        def sid(s: str) -> int:
            if s not in str_map:
                str_map[s] = len(str_list)
                str_list.append(s)
                offsets.append(len(pool))
                pool.extend(s.encode("utf-8") + b"\x00")
            return str_map[s]

        def enc_s(s: str) -> bytes:
            return struct.pack("<BI", 0x08, sid(s))

        def enc_i(v: int) -> bytes:
            return struct.pack("<Bi", 0x04, v)

        def enc_qtags(tags: tuple[str, ...]) -> bytes:
            return _encode_abba2_dict([(74, enc_s(t)) for t in tags])

        def enc_req(reqs: tuple[str, ...]) -> bytes:
            return _encode_abba2_dict([(77, enc_s(r)) for r in reqs])

        def enc_req626(reqs: tuple[str, ...]) -> bytes:
            return _encode_abba2_dict([(627, _encode_abba2_dict([(629, enc_s(r)) for r in reqs]))])

        def enc_rooms0() -> bytes:
            return _encode_abba2_dict([(10071, enc_i(0))])

        objects = [
            _encode_abba2_dict(
                [
                    (58, enc_s("space_research_center_buildsite")),
                    (59, enc_s("space_research_center_base")),
                    (73, enc_qtags(("space_research_center", "space_research_center_buildsite"))),
                    (114, enc_s("stage0")),
                    (10070, enc_rooms0()),
                ]
            ),
            _encode_abba2_dict(
                [
                    (58, enc_s("research_base_center_place")),
                    (59, enc_s("auto_creatable_building_place")),
                    (88, enc_s("auto_creatable_building_place")),
                    (46, enc_i(34)),
                    (73, enc_qtags(("research_base_center_place", "auto_creatable_building_place"))),
                    (76, enc_req(("atmospheric_sounders_assembly_craft_factory_stage3",))),
                    (626, enc_req626(("atmospheric_sounders_assembly_craft_factory_stage3",))),
                    (10070, enc_rooms0()),
                ]
            ),
            _encode_abba2_dict(
                [
                    (58, enc_s("air_forces_military_base_place")),
                    (59, enc_s("auto_creatable_building_place")),
                    (88, enc_s("auto_creatable_building_place")),
                    (46, enc_i(21)),
                    (73, enc_qtags(("air_forces_military_base_project", "air_forces_military_base_place", "auto_creatable_building_place"))),
                    (76, enc_req(("self_propelled_artillery3_prototype",))),
                    (10070, enc_rooms0()),
                ]
            ),
            _encode_abba2_dict(
                [
                    (58, enc_s("air_forces_military_base_stage4")),
                    (59, enc_s("military_base_object_base")),
                    (73, enc_qtags(("air_forces_military_base", "air_forces_military_base_stage4"))),
                    (114, enc_s("stage1")),
                    (10070, enc_rooms0()),
                ]
            ),
            _encode_abba2_dict(
                [
                    (58, enc_s("submarines_base_buildsite")),
                    (59, enc_s("military_base_object_base")),
                    (73, enc_qtags(("submarines_base", "submarines_base_buildsite"))),
                    (10070, enc_rooms0()),
                ]
            ),
            _encode_abba2_dict(
                [
                    (58, enc_s("military_spaceport_stage3")),
                    (59, enc_s("military_base_object_base")),
                    (73, enc_qtags(("military_spaceport", "military_spaceport_stage3"))),
                    (10070, enc_rooms0()),
                ]
            ),
        ]
        rk500 = _encode_abba2_dict(
            [
                (1, _encode_array_header(0x09, len(pool)) + bytes(pool)),
                (2, _encode_array_header(0x09, len(offsets) * 4) + b"".join(struct.pack("<I", o) for o in offsets)),
            ]
        )
        raw_abba = b"abba" + struct.pack("<I", 2) + _encode_abba2_dict([(500, rk500)] + [(60, o) for o in objects])
        src = Path(self.temp_dir.name) / "ov_src.bin"
        dst = Path(self.temp_dir.name) / "ov_407.bin"
        src.write_bytes(raw_abba)
        rep = adapt_city_items_for_407(src, dst)
        self.assertEqual(rep["earth_overlay_contracts_patched"], 6)

        def decode_abba_objs(bin_path: Path) -> dict[str, dict[int, list]]:
            buf = bin_path.read_bytes()
            ps, offs = _locate_string_table(buf)

            def gs(idx: int) -> str:
                st = ps + offs[idx]
                en = buf.find(b"\x00", st)
                return buf[st:en].decode("utf-8", "replace") if en != -1 else ""

            def dec(p0: int):
                tg = buf[p0]
                if tg == 0x08:
                    return gs(struct.unpack_from("<I", buf, p0 + 1)[0]), p0 + 5
                if tg == 0x04:
                    return struct.unpack_from("<i", buf, p0 + 1)[0], p0 + 5
                if (tg & 0x3F) == 0 and (tg & 0xC0) != 0:
                    c0, pp = _read_count(buf, p0 + 1, tg & 0xC0)
                    d: dict[int, list] = {}
                    for _ in range(c0):
                        kk = struct.unpack_from("<H", buf, pp)[0]
                        pp += 2
                        vv, pp = dec(pp)
                        d.setdefault(kk, []).append(vv)
                    return d, pp
                return None, _skip_abba2_value(buf, p0)

            rc, pp = _read_count(buf, 9, buf[8] & 0xC0)
            out_objs: dict[str, dict[int, list]] = {}
            for _ in range(rc):
                rk = struct.unpack_from("<H", buf, pp)[0]
                pp += 2
                if rk == 60:
                    dd, pp = dec(pp)
                    if isinstance(dd, dict) and 58 in dd:
                        out_objs[dd[58][0]] = dd
                else:
                    pp = _skip_abba2_value(buf, pp)
            return out_objs

        dec_syn = decode_abba_objs(dst)
        self.assertIn("spaceport_mission_control_center_buildsite", dec_syn["space_research_center_buildsite"][72][0][73])
        self.assertIn("research_center_place", dec_syn["research_base_center_place"][72][0][73])
        self.assertEqual(dec_syn["research_base_center_place"][75][0], {})
        self.assertEqual(dec_syn["research_base_center_place"][626][0], {})
        self.assertEqual(dec_syn["air_forces_military_base_place"][59][0], "building_place")
        self.assertEqual(dec_syn["air_forces_military_base_place"][113][0], "place")
        self.assertIn("air_forces_military_base", dec_syn["air_forces_military_base_place"][72][0][73])
        self.assertNotIn(10436, dec_syn["air_forces_military_base_place"])
        self.assertEqual(dec_syn["air_forces_military_base_stage4"][113][0], "stage4")
        self.assertEqual(dec_syn["submarines_base_buildsite"][113][0], "stage0")
        self.assertEqual(dec_syn["military_spaceport_stage3"][113][0], "stage3")

        # Part B: Real workspace 4-layer rendering & scripts2/overlays.lua contract gate
        static_root = Path(__file__).resolve().parents[1] / "data" / "rev83782-test-static-root"
        earth_407 = static_root / "city_earth_407.dat"
        items_407 = static_root / "city_items_2_407.bin"
        hier_407 = static_root / "city_hierarchy_407.yml"
        obj_zip = static_root / "iCity" / "ui" / "object_images.city@2x.zip"
        if not (earth_407.is_file() and items_407.is_file() and hier_407.is_file() and obj_zip.is_file()):
            return

        # Layer 1: city_earth_407.dat unwrapped variants + % 8192 != 0 guard + flora cache invariant
        earth_raw = earth_407.read_bytes()
        self.assertNotEqual(len(earth_raw) % 8192, 0)
        earth_doc = json.loads(earth_raw.decode("utf-8"))
        earth_ovs: dict[str, tuple[int, list[str]]] = {}
        flora_textures: set[str] = set()
        for ridx, rm in enumerate(earth_doc["descriptor"]["rooms"]):
            for fentry in rm.get("flora") or ():
                ftex = fentry.get("texture")
                if isinstance(ftex, str) and ftex:
                    flora_textures.add(ftex)
            for oname, ov in rm.get("overlays", {}).items():
                variants = ov.get("variants", {})
                for vname, rows in variants.items():
                    self.assertIsInstance(rows, list, f"earth overlay {oname}.{vname} must be unwrapped row list")
                earth_ovs[oname] = (ridx, sorted(variants.keys()))

        self.assertNotIn("forest_tree_01", flora_textures)
        cache_icity = Path(__file__).resolve().parents[1] / "data" / "cdn_rev83782_asset_cache" / "iCity"
        if cache_icity.is_dir():
            missing_flora = sorted(
                t for t in flora_textures
                if not any((cache_icity / f"{t}{ext}").is_file() for ext in (".png", "@2x.png", ".jpg"))
            )
            self.assertEqual(missing_flora, [], f"city_earth_407.dat flora missing cached textures: {missing_flora}")

        # Layer 2: scripts2/overlays.lua <-> city_items_2_407.bin key 72 & key 113 full contract
        with zipfile.ZipFile(obj_zip) as zf:
            ov_lua = zf.read("scripts2/overlays.lua").decode("utf-8", errors="replace")
        in_fn = None
        lua_staged: dict[str, list[str]] = {}
        lua_static: dict[str, list[str]] = {}
        for line in ov_lua.splitlines():
            if "function get_overlays()" in line:
                in_fn = "staged"
                continue
            if "function get_static_overlays()" in line:
                in_fn = "static"
                continue
            if line.strip() == "end":
                in_fn = None
                continue
            if in_fn:
                m = re.match(r"^\s*([a-zA-Z0-9_]+)\s*=\s*\{([^}]+)\}", line)
                if m:
                    tags = re.findall(r"'([^']+)'", m.group(2))
                    (lua_staged if in_fn == "staged" else lua_static)[m.group(1)] = tags

        dec_real = decode_abba_objs(items_407)
        by_tag: dict[str, list[str]] = {}
        for tn, props in dec_real.items():
            for d72 in props.get(72, ()):
                if isinstance(d72, dict):
                    for t in d72.get(73, ()):
                        by_tag.setdefault(t, []).append(tn)

        # Verify Spaceport & Research Base static overlays survive both _place and auto-created buildsite
        self.assertIn("space_research_center_buildsite", by_tag.get("spaceport_mission_control_center_buildsite", ()))
        self.assertIn("research_base_center_place", by_tag.get("research_center_place", ()))
        self.assertIn("research_center_buildsite", by_tag.get("research_center", ()))
        self.assertEqual(dec_real["research_base_center_place"][75][0], {})

        # Verify ALL Room-0 & Room-1 staged overlays present in both city_earth_407.dat
        # and scripts2/overlays.lua cover 100% of earth variants on classic objects.
        for ov_name, (ridx, variants) in sorted(earth_ovs.items()):
            if ridx not in (0, 1) or ov_name not in lua_staged:
                continue
            tags = lua_staged[ov_name]
            matched = {o for t in tags for o in by_tag.get(t, ()) if "_project" not in o}
            progs = {dec_real[o][113][0] for o in matched if 113 in dec_real[o]}
            missing = [v for v in variants if v not in progs]
            self.assertEqual(missing, [], f"overlay {ov_name!r} missing key 113 progress variants on classic chain: {missing}")

        self.assertNotEqual(len(hier_407.read_bytes()) % 8192, 0)

    def test_room0_endgame_catalog_and_global_configs(self) -> None:
        """Verify upgraded ABBA2 catalog resolves root[620] shared drop_actions and global configs."""
        from megapolis_local_service.catalog import CatalogRegistry

        cat_path = Path(__file__).resolve().parents[1] / "data" / "city_items_407_catalog.json"
        if not cat_path.is_file():
            self.skipTest("extracted 407 catalog JSON not present")

        reg = CatalogRegistry(legacy_catalog_path=cat_path)
        # 1. Root[620] 1-based resolution for Spaceport, Research Base & Military contracts
        launch_spec = reg.contract_spec("launch_cargo_rocket1_contract")
        self.assertEqual(launch_spec["launch_rocket"], "cargo_rocket1")
        self.assertGreater(launch_spec["launch_coins"], 0)
        asm_spec = reg.contract_spec("cargo_rocket_item1_contract")
        self.assertEqual(asm_spec["produce_barn_items"].get("cargo_rocket1"), 1)
        self.assertIn("rocket_body1", asm_spec["consume_barn_items"])
        self.assertIn("rocket_engine1", asm_spec["consume_barn_items"])

        rb_launch = reg.contract_spec("launch_atmospheric_sounder1_contract")
        self.assertEqual(rb_launch["launch_rocket"], "atmospheric_sounder1")
        self.assertGreater(rb_launch["launch_coins"], 0)

        mil_spec = reg.contract_spec("production_air_defense_missile1")
        self.assertEqual(mil_spec["produce_barn_items"].get("air_defense_missile1"), 1)
        self.assertGreater(mil_spec["pick_and_sell_coins"], 0)

        # 2. Global configs (Spaceport + Research Base missions/rockets, room resources, Pentagon)
        self.assertEqual(len(reg.global_configs["spaceport_config"]["missions"]), 81)
        self.assertEqual(len(reg.global_configs["spaceport_config"]["rockets"]), 27)
        self.assertEqual(len(reg.global_configs["research_base_config"]["missions"]), 72)
        self.assertEqual(len(reg.global_configs["research_base_config"]["rockets"]), 24)
        self.assertIsNotNone(reg.spaceport_rocket_for_launch_contract("launch_cargo_rocket1_contract"))
        self.assertIsNotNone(reg.spaceport_rocket_for_launch_contract("launch_atmospheric_sounder1_contract"))
        self.assertEqual(reg.military_skip_cooldown_price(), 2)
        self.assertEqual(reg.global_configs["military_orders_config"].get("cooldown_time"), 1800)
        self.assertEqual(reg.global_configs["military_orders_config"].get("skip_cooldown_price"), 2)
        self.assertGreater(len(reg.military_enginery_pool()), 30)

        # 3. Beltway, Telecom, Pumping, Drilling, Conveyor, Train Station specs
        self.assertEqual(reg.conveyor_spec("conveyor_air_defense_missiles")["queue_length"], 3)
        self.assertEqual(reg.beltway_spec("beltway_aquamarine_stage1")["coins_limit"], 150_000)
        self.assertEqual(reg.telecom_spec("switching_center_stage1")["coins_limit"], 4500)
        self.assertEqual(reg.pumping_spec("pumping_station_stage1")["pump_resource"], "petroleum_res")
        self.assertEqual(reg.drilling_spec("drilling_station_stage1")["drill_resource"], "drill_oil_res")

    def test_room0_endgame_trains_regional_station_hire_bot_and_resources(self) -> None:
        """Train Station passive accrual -> trains_passengers -> Regional & Global Trains + hire_bot."""
        pid = "apk_room0_trains"
        self.authority.ensure_profile(pid)
        with self.authority.repo.transaction():
            self.authority.repo.add_profile_rewards(pid, coins_delta=500_000, gold_delta=20)
            st_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(
                pid, st_id, type_name="train_station_stage1", x=5, y=76, object_state="2"
            )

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

        r_pick_st = self.authority.apply_legacy_batch(
            pid, [{"cmd_id": 1, "command": "pick", "item_id": st_id, "uxtime": self.clock[0]}]
        )
        self.assertEqual(r_pick_st["applied"][0]["status"], "regional_station_picked")
        pax_after_st = r_pick_st["city"]["resources"].get("trains_passengers", 0)
        self.assertGreater(pax_after_st, 0)

        # Create default regional train (train_transport0), assign regional_route, hire_bot, send, pick
        r_tr = self.authority.apply_legacy_batch(
            pid,
            [
                {"cmd_id": 2, "command": "create_bus", "item_id": st_id, "uxtime": self.clock[0]},
                {"cmd_id": 3, "command": "regional_route", "item_id": st_id, "object_id": "1", "route": "station_a,station_b", "uxtime": self.clock[0]},
                {"cmd_id": 4, "command": "hire_bot", "item_id": st_id, "object_id": "1", "position": "0", "uxtime": self.clock[0]},
                {"cmd_id": 5, "command": "send_bus", "item_id": st_id, "object_id": "1", "uxtime": self.clock[0]},
            ],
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
        r_pick_tr = self.authority.apply_legacy_batch(
            pid,
            [{"cmd_id": 6, "command": "pick_bus", "item_id": st_id, "object_id": "1", "uxtime": self.clock[0]}],
        )
        self.assertEqual(r_pick_tr["applied"][0]["status"], "bus_picked")
        self.assertEqual(r_pick_tr["applied"][0]["resource_gains"].get("trains_passengers"), 30)

        # Create global train (`train_transport10`, needs 50 trains_passengers per stop)
        r_gl = self.authority.apply_legacy_batch(
            pid,
            [
                {"cmd_id": 7, "command": "create_bus", "item_id": st_id, "klass": "train_transport10", "uxtime": self.clock[0]},
                {"cmd_id": 8, "command": "route_bus", "item_id": st_id, "object_id": "2", "route": "900001", "uxtime": self.clock[0]},
                {"cmd_id": 9, "command": "send_bus", "item_id": st_id, "object_id": "2", "uxtime": self.clock[0]},
            ],
        )
        self.assertEqual(r_gl["applied"][2]["status"], "bus_sent")
        pax_after_gl = r_gl["city"]["resources"]["trains_passengers"]
        self.assertEqual(pax_after_gl, pax_after_st + 30 - 50)

        # Cold restart XML verifies `<country trains_passengers="..."/>` and `train` JSON persist
        self.authority.close()
        self.authority = self._open_authority()
        xml_root = ET.fromstring(
            city_to_xml(self.authority.get_city(pid), type_id_resolver=self.authority.type_id_for)
        )
        self.assertEqual(int(xml_root.attrib.get("trains_passengers", "0")), pax_after_gl)
        self.assertEqual(json.loads(xml_root.attrib["train"])["id_seq"], 2)

    def test_vehicle_buy_all_uses_current_stage_and_client_vehicle_id(self) -> None:
        pid = "apk_train_buy_all"
        self.authority.ensure_profile(pid)
        with self.authority.repo.transaction():
            self.authority.repo.add_profile_rewards(pid, coins_delta=50_000, gold_delta=100)
            station = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(
                pid, station, type_name="train_station_stage1", x=5, y=76, object_state="2"
            )
        root = ET.fromstring(city_to_xml(self.authority.open_legacy_session(pid)))
        client_id = json.loads(root.attrib["train"])["id_seq"] + 1
        result = self.authority.apply_legacy_batch(
            pid,
            [
                {"cmd_id": 1, "command": "create_bus", "item_id": station, "bus_item_id": "710010"},
                {"cmd_id": 2, "command": "buy_all_items", "item_id": station,
                 "object_id": str(client_id), "klass": "train_transport0"},
                {"cmd_id": 3, "command": "buy_all_items", "item_id": station,
                 "object_id": str(client_id), "klass": "train_transport10"},
                {"cmd_id": 4, "command": "buy_all_items", "item_id": station,
                 "object_id": str(client_id + 1), "klass": "train_transport0"},
            ],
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
        self.assertIsNone(ET.fromstring(city_to_xml(self.authority.open_legacy_session(pid))).find(
            "./quests/quest[@id='73000']"
        ))
        level_up = self.authority.apply_legacy_batch(pid, [{"cmd_id": 1, "command": "level_up"}])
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
        result = self.authority.apply_legacy_batch(pid, [
            {"cmd_id": 1, "command": "buy_all_materials", "item_id": station, "klass": first},
        ])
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
        self.authority.legacy_catalog[terminal] = {
            "action_rules": [{"create": [{"item": "trains_passengers_capacity", "qty": 6500}]}],
        }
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
        self.authority.apply_legacy_batch(pid, [
            {**route, "cmd_id": 1, "route": "central_station,busan_station"},
        ])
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
        upgrade = self.authority.apply_legacy_batch(pid, [
            {"cmd_id": 1, "command": "buy_all_materials", "item_id": management_id},
        ])
        self.assertEqual(upgrade["applied"][0]["upgrade"]["to_type"], upgraded)

        # No gateway requests while the game is closed. Reopen the same database.
        self.clock[0] += 512
        restart()
        city = self.authority.open_legacy_session(pid, room_id=0)
        wire = ET.fromstring(city_to_xml(city))
        self.assertEqual(wire.find(f"field/*[@id='{busan_id}']").get("coins_left"), "895")
        self.assertEqual(wire.find(f"field/*[@id='{unity_id}']").get("coins_left"), "720")
        result = self.authority.apply_legacy_batch(pid, [
            {"cmd_id": 1, "command": "pick", "item_id": busan_id, "coins": 1810, "passengers": 91},
            {"cmd_id": 2, "command": "pick", "item_id": unity_id, "coins": 1440, "passengers": 72},
        ])
        self.assertEqual(
            [(pick["coins_gain"], pick["passengers_gain"]) for pick in result["applied"]],
            [(1810, 91), (1440, 72)],
        )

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
                objects[foundation] = {
                    "superclass": objects[stage]["superclass"],
                    "materials": {"brick": 1},
                    "produce": stage,
                    **cap,
                }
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
        picks = self.authority.apply_legacy_batch(pid, [
            {"cmd_id": 1, "command": "pick", "item_id": item_id, "coins": "150000"},
            {"cmd_id": 2, "command": "multi_pick_object", "picker_up_ids": second_id},
        ])
        self.assertEqual([result["coins_gain"] for result in picks["applied"]], [0, 0])
        self.assertTrue(all(result["needs_resync"] for result in picks["applied"]))
        self.assertEqual(picks["city"]["profile"]["coins"], city["profile"]["coins"])

        result = self.authority.apply_legacy_batch(pid, [
            {"cmd_id": 3, "command": "buy_all_materials", "item_id": item_id},
        ])
        self.assertEqual(result["applied"][0]["upgrade"]["to_type"], stage)
        self.authority.get_city(pid, room_id=0)
        self.clock[0] += 14400
        city = self.authority.get_city(pid, room_id=0)
        upgraded = next(obj for obj in city["objects"] if obj["object_id"] == item_id)
        second = next(obj for obj in city["objects"] if obj["object_id"] == second_id)
        self.assertEqual(upgraded["extra_attrs"]["coins_left"], "150000")
        self.assertEqual(second["extra_attrs"], {"custom_attr": "preserved"})

    def test_room0_endgame_beltway_telecom_multi_pick_tax_shed_collections(self) -> None:
        """Beltway + Uber Telecom accrual, multi_pick_object, change_tax, shed/capacity, collections."""
        pid = "apk_room0_civic"
        self.authority.ensure_profile(pid)
        with self.authority.repo.transaction():
            self.authority.repo.add_profile_rewards(pid, coins_delta=100_000, gold_delta=20, max_population_delta=5000)
            bw_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(
                pid, bw_id, type_name="beltway_ring_stage1", x=50, y=50, object_state="2"
            )
            tel_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(
                pid, tel_id, type_name="switching_center_stage1", x=55, y=55, object_state="2"
            )
            wh_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(
                pid, wh_id, type_name="machine_shop_new", x=48, y=48, object_state="2"
            )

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
        r = self.authority.apply_legacy_batch(
            pid,
            [
                {"cmd_id": 1, "command": "multi_pick_object", "owner_picker_id": tel_id, "picker_up_ids": f"{bw_id},{tel_id}", "uxtime": self.clock[0]},
                {"cmd_id": 2, "command": "change_tax", "item_id": "0", "new_tax": "18", "uxtime": self.clock[0]},
                {"cmd_id": 3, "command": "upgrade_shed", "capacity": "1005", "gold": "2", "uxtime": self.clock[0]},
                {"cmd_id": 4, "command": "upgrade_capacity", "item_id": wh_id, "gold": "1", "uxtime": self.clock[0]},
                {"cmd_id": 5, "command": "complete_collection", "klass": "gsm_collection", "quantity": "1", "uxtime": self.clock[0]},
                {"cmd_id": 6, "command": "lock_resource", "item_id": wh_id, "resource": "oil_res", "uxtime": self.clock[0]},
                {"cmd_id": 7, "command": "force_resource_tick", "item_id": wh_id, "gold": "1", "uxtime": self.clock[0]},
            ],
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
            self.authority.repo.upsert_object(
                pid, asm_id, type_name="cargo_rocket_assembly_factory_stage1", x=15, y=10, object_state="2"
            )
            pad_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(
                pid, pad_id, type_name="spaceport_launching_pad_stage1", x=20, y=10, object_state="2"
            )

        # Stage 1: Produce rocket_body1 -> barn
        r1 = self.authority.apply_legacy_batch(
            pid,
            [{"cmd_id": 1, "command": "put", "item_id": parts_id, "klass": "rocket_body_item1_contract", "uxtime": self.clock[0]}],
        )
        self.assertEqual(r1["applied"][0]["status"], "contract_started")
        self.clock[0] += 605
        r2 = self.authority.apply_legacy_batch(
            pid, [{"cmd_id": 2, "command": "pick", "item_id": parts_id, "uxtime": self.clock[0]}]
        )
        self.assertEqual(r2["city"]["inventory"].get("rocket_body1"), 1)
        self.assertTrue(r2["barn_sync_required"])

        # Stage 2: Assembly rejects without rocket_engine1; once supplied, consumes both parts -> produces cargo_rocket1
        r_bad = self.authority.apply_legacy_batch(
            pid,
            [{"cmd_id": 3, "command": "put", "item_id": asm_id, "klass": "cargo_rocket_item1_contract", "uxtime": self.clock[0]}],
        )
        self.assertEqual(r_bad["applied"][0]["status"], "rejected_missing_barn_item")
        self.assertEqual(r_bad["applied"][0]["missing_item"], "rocket_engine1")

        with self.authority.repo.transaction():
            self.authority.repo.add_barn_item(pid, "rocket_engine1", 1, now_sec=self.clock[0])

        r_asm = self.authority.apply_legacy_batch(
            pid,
            [{"cmd_id": 4, "command": "put", "item_id": asm_id, "klass": "cargo_rocket_item1_contract", "uxtime": self.clock[0]}],
        )
        self.assertEqual(r_asm["applied"][0]["status"], "contract_started")
        self.assertNotIn("rocket_body1", r_asm["city"]["inventory"])
        self.assertNotIn("rocket_engine1", r_asm["city"]["inventory"])

        self.clock[0] += 1805
        r_asm_pick = self.authority.apply_legacy_batch(
            pid, [{"cmd_id": 5, "command": "pick", "item_id": asm_id, "uxtime": self.clock[0]}]
        )
        self.assertEqual(r_asm_pick["city"]["inventory"].get("cargo_rocket1"), 1)

        # Stage 3: Launching pad consumes cargo_rocket1 -> awards launch coins + unlocks space_mission0_unlock (100%)
        coins_before = r_asm_pick["city"]["profile"]["coins"]
        r_launch = self.authority.apply_legacy_batch(
            pid,
            [{"cmd_id": 6, "command": "put", "item_id": pad_id, "klass": "launch_cargo_rocket1_contract", "uxtime": self.clock[0]}],
        )
        self.assertEqual(r_launch["applied"][0]["status"], "rocket_launched")
        self.assertEqual(r_launch["applied"][0]["mission_completed"], "space_mission0_unlock")
        self.assertNotIn("cargo_rocket1", r_launch["city"]["inventory"])
        self.assertEqual(r_launch["city"]["profile"]["coins"], coins_before + 32_000)
        self.assertIn("space_mission0_unlock", r_launch["city"]["profile"]["unlocked_items"])
        self.assertIn("unlocked_cargo_rocket2_prototype_place", r_launch["city"]["profile"]["unlocked_items"])

        # Second launch without rocket in barn is cleanly rejected
        r_empty = self.authority.apply_legacy_batch(
            pid,
            [{"cmd_id": 7, "command": "put", "item_id": pad_id, "klass": "launch_cargo_rocket1_contract", "uxtime": self.clock[0]}],
        )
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
            self.authority.repo.upsert_object(
                pid, conv_id, type_name="conveyor_air_defense_missiles", x=-100, y=-10, object_state="2"
            )

        # Queue 3 contracts; 4th rejected as queue full
        r_q = self.authority.apply_legacy_batch(
            pid,
            [
                {"cmd_id": 1, "command": "put", "item_id": conv_id, "klass": "production_air_defense_missile1", "uxtime": self.clock[0]},
                {"cmd_id": 2, "command": "put", "item_id": conv_id, "klass": "production_air_defense_missile1", "uxtime": self.clock[0]},
                {"cmd_id": 3, "command": "put", "item_id": conv_id, "klass": "production_air_defense_missile1", "uxtime": self.clock[0]},
                {"cmd_id": 4, "command": "put", "item_id": conv_id, "klass": "production_air_defense_missile1", "uxtime": self.clock[0]},
            ],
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

        # Cancel slot 2 (refunds 39,000), force slot 0 (2->3, slot 1 becomes 2), advance 5405s -> slot 1 becomes 3
        r_cf = self.authority.apply_legacy_batch(
            pid,
            [
                {"cmd_id": 5, "command": "cancel", "item_id": conv_id, "index": "2", "uxtime": self.clock[0]},
                {"cmd_id": 6, "command": "force_contract", "item_id": conv_id, "gold": "2", "uxtime": self.clock[0]},
            ],
        )
        self.assertEqual(r_cf["applied"][0]["refund_coins"], 39_000)
        self.assertEqual(r_cf["applied"][1]["status"], "conveyor_forced")
        conv_mid = next(o for o in r_cf["city"]["objects"] if o["object_id"] == conv_id)
        self.assertEqual(conv_mid["extra_attrs"].get("queue"), "1060416:3,1060416:2")

        self.clock[0] += 5405
        city_ready = self.authority.get_city(pid)
        conv_ready = next(o for o in city_ready["objects"] if o["object_id"] == conv_id)
        self.assertEqual(conv_ready["state"], "4")
        self.assertEqual(conv_ready["extra_attrs"].get("queue"), "1060416:3,1060416:3")

        # Pick slot 0 into barn (`air_defense_missile1`), pick_and_sell remaining slot 0 (`+45000` coins)
        coins_before_sell = self.authority.repo.require_profile(pid)["coins"]
        r_pk = self.authority.apply_legacy_batch(
            pid,
            [
                {"cmd_id": 7, "command": "pick", "item_id": conv_id, "index": "0", "uxtime": self.clock[0]},
                {"cmd_id": 8, "command": "pick_and_sell", "item_id": conv_id, "index": "0", "uxtime": self.clock[0]},
            ],
        )
        self.assertEqual(r_pk["applied"][0]["status"], "conveyor_picked")
        self.assertEqual(r_pk["city"]["inventory"].get("air_defense_missile1"), 1)
        self.assertEqual(r_pk["applied"][1]["status"], "conveyor_picked_and_sold")
        self.assertEqual(r_pk["city"]["profile"]["coins"], coins_before_sell + 45_000)

        # Pentagon Military Board: get_orders -> complete_order -> cancel_order -> skip_cooldown
        r_mo = self.authority.apply_legacy_batch(
            pid,
            [{"cmd_id": 9, "command": "military_get_orders", "only_head": "1", "military_orders": "1", "uxtime": self.clock[0]}],
        )
        self.assertTrue(r_mo["military_orders_sync_required"])
        self.assertEqual(len(r_mo["city"]["military_orders"]), 9)

        ack_xml = ET.fromstring(
            command_ack_to_xml(
                pid,
                r_mo["server_time"],
                city=r_mo["city"],
                include_military_orders=True,
            )
        )
        mo_node = ack_xml.find("military_orders")
        self.assertIsNotNone(mo_node)
        parsed_orders = json.loads(mo_node.text or "[]")
        self.assertEqual(len(parsed_orders), 9)
        self.assertGreater(len(parsed_orders[0]["models"]), 0)

        r_comp = self.authority.apply_legacy_batch(
            pid,
            [
                {"cmd_id": 10, "command": "military_complete_order", "order_index": "0", "head_with_barn": "1", "military_orders": "1", "uxtime": self.clock[0]},
                {"cmd_id": 11, "command": "military_cancel_order", "order_index": "1", "uxtime": self.clock[0]},
                {"cmd_id": 12, "command": "military_skip_cooldown", "order_index": "1", "only_head": "1", "military_orders": "1", "uxtime": self.clock[0]},
            ],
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
        from http.server import ThreadingHTTPServer
        from urllib.parse import urlencode
        from urllib.request import Request, urlopen
        from megapolis_local_service.gateway import GatewayHandler

        handler_cls = type(
            "MilitaryMixedProcessHandler",
            (GatewayHandler,),
            {
                "authority": self.authority,
                "request_log_path": self.root / "gateway-military-mixed.jsonl",
                "static_root": self.root,
                "revision_payload": None,
                "server_config_payload": None,
                "default_city_template": self.template,
                "cdn_upstream": None,
                "cdn_cache_dir": None,
                "cdn_negative_cache": set(),
                "static_audit_path": None,
                "static_dump_dir": None,
            },
        )
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            body = urlencode(
                {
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
                }
            ).encode("utf-8")
            req = Request(
                f"http://127.0.0.1:{port}/process",
                data=body,
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            with urlopen(req) as resp:
                self.assertEqual(resp.status, 200)
                mixed_xml = ET.fromstring(resp.read().decode("utf-8"))
            mo_mixed = mixed_xml.find("military_orders")
            self.assertIsNotNone(mo_mixed)
            parsed_mixed = json.loads(mo_mixed.text or "[]")
            self.assertEqual(len(parsed_mixed), 9)
            # Slot 2 was canceled by cached[0] and returned with cooldown > 0 AND pre-generated models!
            self.assertGreater(parsed_mixed[2].get("t", 0), 0)
            self.assertGreater(len(parsed_mixed[2].get("models", [])), 0)
            # Active slot 3 omits "t" so 4.07 sets is_undef_time=true
            self.assertNotIn("t", parsed_mixed[3])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

        # Cold restart XML verifies owner_military_points, military_points, and <military_orders>
        self.authority.close()
        self.authority = self._open_authority()
        xml_reload = ET.fromstring(
            city_to_xml(self.authority.get_city(pid), type_id_resolver=self.authority.type_id_for)
        )
        self.assertEqual(
            int(xml_reload.attrib.get("owner_military_points", "0")),
            r_comp["applied"][0]["military_points_total"],
        )
        self.assertEqual(
            int(xml_reload.attrib.get("military_points", "0")),
            r_comp["applied"][0]["military_points_total"],
        )
        self.assertIsNotNone(xml_reload.find("military_orders"))

    def test_room0_endgame_petroleum_drilling_and_pumping_pipeline(self) -> None:
        """Drilling station produces drill_oil_res; Pumping station transfers oil -> petroleum_res via timer & force_pump."""
        pid = "apk_room0_petroleum"
        self.authority.ensure_profile(pid)
        with self.authority.repo.transaction():
            self.authority.repo.add_profile_rewards(pid, gold_delta=20)
            drill_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(
                pid, drill_id, type_name="drilling_station_stage1", x=135, y=186, object_state="2"
            )
            pump_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(
                pid, pump_id, type_name="pumping_station_stage1", x=130, y=180, object_state="2"
            )

        # Prime drilling station and advance 2 cycles (2400s -> +50 drill_oil_res)
        self.authority.get_city(pid)
        self.clock[0] += 2400
        city_oil = self.authority.get_city(pid)
        self.assertEqual(city_oil["resources"].get("drill_oil_res"), 50)

        # Reject pumping more oil than available
        r_too_much = self.authority.apply_legacy_batch(
            pid,
            [{"cmd_id": 1, "command": "put", "item_id": pump_id, "pump_data": "drill_oil_res:100", "throughput": "0.01", "uxtime": self.clock[0]}],
        )
        self.assertEqual(r_too_much["applied"][0]["status"], "rejected_not_enough_resource")

        # Pump 20 units at 0.01/sec (2000s) -> force_pump -> credits 20 petroleum_res
        r_p1 = self.authority.apply_legacy_batch(
            pid,
            [
                {"cmd_id": 2, "command": "put", "item_id": pump_id, "pump_data": "drill_oil_res:20", "throughput": "0.01", "uxtime": self.clock[0]},
                {"cmd_id": 3, "command": "force_pump", "item_id": pump_id, "gold": "2", "uxtime": self.clock[0]},
            ],
        )
        self.assertEqual(r_p1["applied"][0]["status"], "pump_started")
        self.assertEqual(r_p1["applied"][1]["status"], "pump_forced")
        self.assertEqual(r_p1["city"]["resources"].get("drill_oil_res"), 30)
        self.assertEqual(r_p1["city"]["resources"].get("petroleum_res"), 20)

        # Pump remaining 30 units at 0.05/sec (600s) -> settle naturally over wall clock
        r_p2 = self.authority.apply_legacy_batch(
            pid,
            [{"cmd_id": 4, "command": "put", "item_id": pump_id, "pump_data": "drill_oil_res:30", "throughput": "0.05", "uxtime": self.clock[0]}],
        )
        self.assertEqual(r_p2["applied"][0]["duration_sec"], 600)
        xml_mid = ET.fromstring(city_to_xml(r_p2["city"], type_id_resolver=self.authority.type_id_for))
        pump_elem = xml_mid.find(f"./field/pumping_station_stage1[@id='{pump_id}']")
        self.assertEqual(pump_elem.attrib.get("state"), "3")
        self.assertEqual(pump_elem.attrib.get("oil_count"), "30")

        self.clock[0] += 605
        city_done = self.authority.get_city(pid)
        self.assertEqual(city_done["resources"].get("petroleum_res"), 50)
        pump_done = next(o for o in city_done["objects"] if o["object_id"] == pump_id)
        self.assertEqual(pump_done["state"], "2")

    def test_room0_build_entrypoints_reachability_invariant(self) -> None:
        """Pure engine-invariant gate for Room 0 & Room 1: zero surrogate/passive
        traps, valid clickable targets & 4.07 C++ factories, healthy hide_if chains,
        100% CNF reachability, zero key-121 quest locks, zero post-2018 materials,
        and consistent 3rd-gen art + animation plist availability."""
        import re
        import struct
        from collections import defaultdict
        from megapolis_local_service.abba_adapter import (
            CLASSIC_407_3RD_GEN_ART_OVERRIDES,
            DISABLED_PLACE_LEVEL,
            DISABLED_PLACE_ROOM_ID,
            POST_407_UNSUPPORTED_SHOP_SUPERCLASSES,
            _locate_string_table,
            _read_count,
            _skip_abba2_value,
        )

        data_root = Path(__file__).resolve().parents[1] / "data"
        static_root = data_root / "rev83782-test-static-root"
        bin_407 = static_root / "city_items_2_407.bin"
        hier_407 = static_root / "city_hierarchy_407.yml"
        opt_407 = static_root / "city_options_407.yml"
        cat_407 = data_root / "city_items_407_catalog.json"
        if not (bin_407.is_file() and hier_407.is_file() and opt_407.is_file() and cat_407.is_file()):
            self.skipTest("Adapted static assets not present")

        buf = bin_407.read_bytes()
        self.assertNotEqual(len(buf) % 8192, 0)
        ps, offs = _locate_string_table(buf)

        def gs(idx: int) -> str:
            s = ps + offs[idx]
            return buf[s : buf.index(0, s)].decode("utf-8", "replace")

        def pd(p: int) -> tuple[list[tuple[int, object]], int]:
            t = buf[p]
            c, p = _read_count(buf, p + 1, t & 0xC0)
            out: list[tuple[int, object]] = []
            for _ in range(c):
                k = struct.unpack_from("<H", buf, p)[0]
                p += 2
                vt = buf[p]
                if vt == 0x08:
                    out.append((k, gs(struct.unpack_from("<I", buf, p + 1)[0])))
                    p += 5
                elif vt == 0x04:
                    out.append((k, struct.unpack_from("<i", buf, p + 1)[0]))
                    p += 5
                elif vt == 0x01:
                    out.append((k, bool(buf[p + 1])))
                    p += 2
                elif (vt & 0x3F) == 0x00 and (vt & 0xC0) != 0:
                    sub, p = pd(p)
                    out.append((k, sub))
                else:
                    p = _skip_abba2_value(buf, p)
            return out, p

        pos = 12 if buf[8:12] == b"\x00\x00\x00\x00" else 8
        rc, pos = _read_count(buf, pos + 1, buf[pos] & 0xC0)
        objs: dict[str, dict[int, object]] = {}
        for _ in range(rc):
            rk = struct.unpack_from("<H", buf, pos)[0]
            pos += 2
            if rk != 60:
                pos = _skip_abba2_value(buf, pos)
                continue
            d, pos = pd(pos)
            dm = dict(d)
            tn = dm.get(58)
            if isinstance(tn, str) and tn:
                objs[tn] = dm

        def get_rooms(dm: dict[int, object]) -> list[int]:
            return [v for k, v in (dm.get(10070) or []) if k == 10071 and isinstance(v, int)]

        def is_room0(dm: dict[int, object]) -> bool:
            rooms = get_rooms(dm)
            return (not rooms) or (0 in rooms)

        def get_targets(dm: dict[int, object]) -> list[str]:
            return [v for k, v in (dm.get(6) or []) if k == 8 and isinstance(v, str)]

        def get_qtags(dm: dict[int, object]) -> list[str]:
            return [v for _k, v in (dm.get(72) or []) if isinstance(v, str)]

        def get_hide_if(dm: dict[int, object]) -> list[str]:
            out: list[str] = []
            for _k, v in (dm.get(753) or []):
                if isinstance(v, list):
                    out.extend(v2 for _k2, v2 in v if isinstance(v2, str))
                elif isinstance(v, str):
                    out.append(v)
            return out

        def get_req_cnf(dm: dict[int, object]) -> list[list[str]]:
            sub626 = dm.get(626)
            if isinstance(sub626, list) and sub626:
                clauses: list[list[str]] = []
                for k, v in sub626:
                    if k == 627 and isinstance(v, list):
                        opts = [v2 for k2, v2 in v if k2 == 629 and isinstance(v2, str)]
                        if opts:
                            clauses.append(opts)
                if clauses:
                    return clauses
            sub75 = dm.get(75)
            if isinstance(sub75, list) and sub75:
                opts = [v for k, v in sub75 if k == 76 and isinstance(v, str)]
                if opts:
                    return [[o] for o in opts]
            return []

        def cnf_ok(clauses: list[list[str]], tags: set[str]) -> bool:
            return all(any(o in tags for o in cl) for cl in clauses)

        h_txt = hier_407.read_text(encoding="utf-8", errors="replace")
        self.assertNotEqual(len(h_txt.encode("utf-8")) % 8192, 0)
        auto_build: set[str] = set()
        passive: set[str] = set()
        surrogates: set[str] = set()
        hier_parents: dict[str, list[str]] = defaultdict(list)
        sec = ""
        sub = ""
        for ln in h_txt.splitlines():
            if ln and not ln[0].isspace() and not ln.startswith("#") and ":" in ln:
                sec = ln.split(":", 1)[0].strip()
                sub = ""
                continue
            if sec == "drawing":
                if ln.startswith("  ") and not ln.startswith("    ") and ":" in ln and not ln.lstrip().startswith("#"):
                    sub = ln.strip().split(":", 1)[0].strip()
                elif sub in ("auto_build_place", "passive") and ln.lstrip().startswith("- "):
                    val = ln.lstrip()[2:].split("#", 1)[0].strip().strip('"').strip("'").split(":", 1)[0].strip()
                    if val:
                        (auto_build if sub == "auto_build_place" else passive).add(val)
            elif sec == "hierarchy":
                if ln.startswith("  ") and not ln.startswith("    ") and ":" in ln and not ln.lstrip().startswith("#"):
                    sub = ln.strip().split(":", 1)[0].strip()
                elif sub and ln.lstrip().startswith("- "):
                    val = ln.lstrip()[2:].split("#", 1)[0].strip().strip('"').strip("'").split(":", 1)[0].strip()
                    if val:
                        hier_parents[val].append(sub)
                        if sub == "surrogate":
                            surrogates.add(val)

        disabled_set = {
            n for n, dm in objs.items()
            if dm.get(46) == DISABLED_PLACE_LEVEL or DISABLED_PLACE_ROOM_ID in get_rooms(dm)
        }
        active_r0 = [n for n in sorted(auto_build) if n in objs and is_room0(objs[n]) and n not in disabled_set]

        # Fixed 2024 landmarks have a separate shop target. The office is
        # auto-created by the Mail Center and must also be unavailable.
        for target in ("city_market", "postal_center", "distribution_postal_point", "quarry"):
            place = target + "_place"
            self.assertEqual(get_rooms(objs[place]), [DISABLED_PLACE_ROOM_ID], place)
            self.assertEqual(objs[place][46], DISABLED_PLACE_LEVEL, place)
            self.assertNotIn(place, active_r0)
        for target in ("booster_lab", "industry_academy", "city_market", "postal_center",
                       "distribution_postal_point", "quarry"):
            self.assertFalse(objs[target].get(82), target)
            self.assertFalse(objs[target].get(10069), target)
            self.assertFalse(objs[target].get(81), target)
        self.assertTrue(objs["leeds_city_market"][82])
        self.assertEqual(get_rooms(objs["mining_quarry_place"]), [1])

        # Invariant 1: Active Room-0 auto_build_place MUST NOT overlap hierarchy.surrogate
        self.assertEqual([n for n in active_r0 if n in surrogates], [])

        # Invariant 2: Active Room-0 clickable building_place MUST NOT be trapped in drawing.passive
        bp_in_passive = [
            n for n in active_r0
            if objs[n].get(59) in ("building_place", "restart_event_building_place") and n in passive
        ]
        self.assertEqual(bp_in_passive, [])

        # Invariant 3: All active Room-0 building_place / restart_event_building_place targets
        # are valid, buyable (82/10069), coord-aligned, non-disabled, and produce-intact.
        lib_so = Path(__file__).resolve().parents[3] / "analysis" / "runtime" / "native-baseline" / "libaCity.so"
        so_bytes = lib_so.read_bytes() if lib_so.is_file() else b""

        def has_407_factory(name: str, seen: set[str] | None = None) -> bool:
            if not so_bytes:
                return True
            if seen is None:
                seen = set()
            if name in seen:
                return False
            seen.add(name)
            if (b"\x00" + name.encode("ascii", "ignore") + b"\x00") in so_bytes:
                return True
            return any(
                has_407_factory(p, seen)
                for p in hier_parents.get(name, ())
                if p != "surrogate"
            )

        for n in active_r0:
            dm = objs[n]
            sc = dm.get(59)
            if sc not in ("building_place", "restart_event_building_place"):
                continue
            tgts = get_targets(dm)
            self.assertTrue(tgts, f"{n} has no targets")
            for t in tgts:
                self.assertIn(t, objs, f"{n} target {t} missing in bin")
                self.assertNotIn(t, disabled_set, f"{n} target {t} is disabled")
                tm = objs[t]
                self.assertTrue(tm.get(82), f"{n} -> {t} missing shop_available(82)")
                self.assertTrue(tm.get(10069), f"{n} -> {t} missing shop_visible(10069)")
                tsc = str(tm.get(59) or "")
                self.assertTrue(
                    has_407_factory(tsc) or has_407_factory(t),
                    f"{n} -> {t} ({tsc}) has no 4.07 C++ factory",
                )
                if tm.get(42) and tm.get(65) is not None and tm.get(66) is not None:
                    self.assertEqual((dm.get(65), dm.get(66)), (tm.get(65), tm.get(66)), f"{n} -> {t} xy mismatch")
                prod = tm.get(69)
                if isinstance(prod, str) and prod:
                    self.assertIn(prod, objs, f"{n} -> {t} broken produce {prod}")

        # Invariant 4: No active Room-0 moutain_decor_base references dead/post-407 hide_if targets
        for n in active_r0:
            dm = objs[n]
            if dm.get(59) != "moutain_decor_base":
                continue
            for h in get_hide_if(dm):
                self.assertIn(h, objs, f"decor {n} hide_if {h} missing")
                self.assertNotIn(h, disabled_set, f"decor {n} hide_if {h} disabled")
                self.assertNotIn("_project_", h, f"decor {n} hide_if {h} still points to project stage")
                self.assertFalse(h.startswith("token_") or h.endswith("_craft"), f"decor {n} hide_if {h} poisoned")

        # Invariant 5: Full CNF dependency-graph reachability from fresh Room-0 save
        reachable_objs: set[str] = set()
        reachable_tags: set[str] = {"mining_unlock"}

        def add_obj(name: str) -> bool:
            if name not in objs or name in disabled_set or name in reachable_objs:
                return False
            reachable_objs.add(name)
            reachable_tags.add(name)
            for qt in get_qtags(objs[name]):
                reachable_tags.add(qt)
            return True

        default_xml = DEFAULT_CITY_XML.read_text(encoding="utf-8", errors="replace")
        for m in re.findall(r"<([a-zA-Z0-9_]+)\s+id=", default_xml):
            if m in objs:
                add_obj(m)
        for n, dm in objs.items():
            if not is_room0(dm) or n in disabled_set:
                continue
            if dm.get(82) and dm.get(10069) and dm.get(81) != "buildsite" and not dm.get(42):
                add_obj(n)
        opt_tokens = set(re.findall(r"[a-zA-Z0-9_]+", opt_407.read_text(encoding="utf-8", errors="replace")))
        for n, dm in objs.items():
            if not is_room0(dm) or n in disabled_set:
                continue
            if n in opt_tokens and dm.get(59) not in POST_407_UNSUPPORTED_SHOP_SUPERCLASSES:
                if n.startswith((
                    "railroad_", "monorail_", "airport_plane", "big_airport_",
                    "subway_", "bus_", "beltway_", "oil_", "gsm_", "train_station_", "central_station",
                )):
                    add_obj(n)
        cat_data = json.loads(cat_407.read_text(encoding="utf-8"))
        for cfg_name in ("spaceport_config", "research_base_config"):
            cfg = (cat_data.get("configs") or {}).get(cfg_name) or {}
            for rv in (cfg.get("rockets") or {}).values():
                if isinstance(rv, dict):
                    for m in rv.get("missions") or ():
                        reachable_tags.add(str(m))
                    for p in rv.get("part_prototypes") or ():
                        if p in objs:
                            add_obj(str(p))
                    if rv.get("prototype") in objs:
                        add_obj(str(rv["prototype"]))
            for mk, mv in (cfg.get("missions") or {}).items():
                reachable_tags.add(str(mk))
                if isinstance(mv, dict):
                    for k2 in ("prototypes", "buildings"):
                        for x in mv.get(k2) or ():
                            if x in objs:
                                add_obj(str(x))
                            reachable_tags.add(str(x))

        place_scs = {
            "building_place", "auto_creatable_building_place", "restart_event_building_place",
            "locked_spacecraft_prototype_place", "unlocked_spacecraft_prototype_place",
            "eight_room_open_place", "subway_platform_place_base", "subway_train_place_base",
            "gas_power_station_building_place_base", "train_building_place",
        }
        changed = True
        while changed:
            changed = False
            for n in list(reachable_objs):
                prod = objs[n].get(69)
                if isinstance(prod, str) and prod in objs and add_obj(prod):
                    changed = True
            for n in active_r0:
                dm = objs[n]
                if dm.get(59) not in place_scs:
                    continue
                if cnf_ok(get_req_cnf(dm), reachable_tags):
                    for t in get_targets(dm):
                        if t in objs and t not in disabled_set and cnf_ok(get_req_cnf(objs[t]), reachable_tags):
                            if add_obj(t):
                                changed = True

        unreachable_places: list[tuple[str, object]] = []
        for n in active_r0:
            dm = objs[n]
            if dm.get(59) not in place_scs:
                continue
            p_cnf = get_req_cnf(dm)
            tgts = get_targets(dm)
            if not cnf_ok(p_cnf, reachable_tags):
                # Allow dormant `*_action_place` timed-event twin ONLY if permanent twin at
                # identical (x, y) is active and reachable.
                if n.endswith("_action_place"):
                    perm = n[: -len("_action_place")] + "_place"
                    if perm in objs and (objs[perm].get(65), objs[perm].get(66)) == (dm.get(65), dm.get(66)):
                        if any(t in reachable_objs for t in get_targets(objs[perm])):
                            continue
                unreachable_places.append((n, p_cnf))
            else:
                for t in tgts:
                    if t in objs and t not in reachable_objs:
                        unreachable_places.append((f"{n}->{t}", get_req_cnf(objs[t])))
        self.assertEqual(unreachable_places, [], f"Unreachable Room-0 places: {unreachable_places[:10]}")

        # Invariant 6: Zero reachable Room-0 buildsite stages may retain a non-zero
        # ABBA2 key 121 (`sqc_buildsite_base::is_locked_by_quest` `0x014b8f80`), which
        # silently disables the build materials dialog when a legacy event quest is inactive.
        quest_locked_stages = sorted(
            (n, int(objs[n][121]))
            for n in reachable_objs
            if n in objs
            and (objs[n].get(7) or objs[n].get(69))
            and isinstance(objs[n].get(121), int)
            and int(objs[n][121]) != 0
        )
        self.assertEqual(
            quest_locked_stages,
            [],
            f"Reachable Room-0 objects carry non-zero key-121 quest lock: {quest_locked_stages}",
        )

        # Invariant 7: Zero reachable Room-0 (map + shop) or active Room-1 buildsites
        # may reference post-2018 materials (`blueprint`/`rebar`/`concrete_truck`,
        # craft/trade-center/token/neighborhood materials) in ABBA2 `key 11` or `key 53`;
        # and all `COMMON_SOLO_GIFT_MATERIALS` must exist cleanly in the classic catalog.
        from megapolis_local_service.models import COMMON_SOLO_GIFT_MATERIALS

        banned_trio = {"blueprint", "rebar", "concrete_truck"}

        def get_k11_k53_mats(dm: dict[int, object]) -> dict[str, int]:
            out: dict[str, int] = {}
            for _k, v in (dm.get(11) or []):
                if isinstance(v, str) and v:
                    out.setdefault(v, 0)
            for _k, v in (dm.get(53) or []):
                if isinstance(v, list):
                    kv = dict(v)
                    mn = kv.get(50)
                    mq = kv.get(51)
                    if isinstance(mn, str) and mn:
                        out[mn] = int(mq) if isinstance(mq, int) else 1
            return out

        def is_banned_modern_mat(mat_name: str) -> bool:
            if mat_name in banned_trio:
                return True
            if mat_name.endswith("_craft") or mat_name.startswith(("craft_", "trade_center_", "token_", "neighborhood_material")):
                return True
            mo = objs.get(mat_name)
            if mo and mo.get(59) in ("craft_line_material_base", "pseudo_object_base", "project_token"):
                return True
            return False

        # Collect active Room-0 buildable objects (auto_build_place targets + Room-0
        # Shop visible + default_city + spaceport/research configs + non-project
        # city_options classic tracks) and active Room-1 buildable objects.
        r0_buildable: set[str] = set()
        for n in active_r0:
            dm = objs[n]
            if dm.get(59) in place_scs:
                for t in get_targets(dm):
                    if t in objs and t not in disabled_set:
                        r0_buildable.add(t)
        for m in re.findall(r"<([a-zA-Z0-9_]+)\s+id=", default_xml):
            if m in objs and m not in disabled_set:
                r0_buildable.add(m)
        for n, dm in objs.items():
            if not is_room0(dm) or n in disabled_set:
                continue
            if dm.get(82) and dm.get(10069) and dm.get(81) != "buildsite" and not dm.get(42):
                r0_buildable.add(n)
            elif n in opt_tokens and "_project_" not in n and dm.get(59) not in POST_407_UNSUPPORTED_SHOP_SUPERCLASSES:
                if n.startswith((
                    "railroad_", "monorail_", "airport_plane", "big_airport_",
                    "subway_", "bus_", "beltway_", "oil_", "gsm_", "train_station_", "central_station",
                )):
                    r0_buildable.add(n)
        q_r0 = list(r0_buildable)
        while q_r0:
            cur = q_r0.pop()
            prod = objs[cur].get(69)
            if isinstance(prod, str) and prod in objs and prod not in disabled_set and prod not in r0_buildable:
                r0_buildable.add(prod)
                q_r0.append(prod)

        # Collect active Room-1 place targets + produce chains too
        r1_reachable: set[str] = set()
        for n, dm in objs.items():
            if n in disabled_set:
                continue
            rooms = get_rooms(dm)
            if 1 in rooms and 0 not in rooms and dm.get(59) in ("building_place", "auto_creatable_building_place", "restart_event_building_place"):
                for t in get_targets(dm):
                    if t in objs and t not in disabled_set:
                        r1_reachable.add(t)
        q_r1 = list(r1_reachable)
        while q_r1:
            cur = q_r1.pop()
            prod = objs[cur].get(69)
            if isinstance(prod, str) and prod in objs and prod not in disabled_set and prod not in r1_reachable:
                r1_reachable.add(prod)
                q_r1.append(prod)

        modern_mat_leaks: list[tuple[str, list[str]]] = []
        for n in sorted(r0_buildable | r1_reachable):
            if n not in objs or n in disabled_set:
                continue
            mats = get_k11_k53_mats(objs[n])
            bad = sorted(m for m in mats if is_banned_modern_mat(m))
            if bad:
                modern_mat_leaks.append((n, bad))
        self.assertEqual(
            modern_mat_leaks,
            [],
            f"Reachable Room-0/Room-1 objects still use post-2018 materials: {modern_mat_leaks[:20]}",
        )
        for gm in COMMON_SOLO_GIFT_MATERIALS:
            self.assertIn(gm, objs, f"COMMON_SOLO_GIFT_MATERIALS missing from catalog: {gm}")
            self.assertFalse(is_banned_modern_mat(gm), f"COMMON_SOLO_GIFT_MATERIALS contains banned modern material: {gm}")

        # Invariant 8: Zero Room-0 power/water shop items retain 2025 single-orientation
        # art, and every 3rd-gen reskinned object whose hierarchy entry requests animation
        # stages must have matching `.plist` files on disk in local cache.
        power_2025_leaks = sorted(
            (n, dm.get(44))
            for n, dm in objs.items()
            if is_room0(dm)
            and dm.get(82)
            and dm.get(10069)
            and dm.get(81) == "power"
            and isinstance(dm.get(44), str)
            and "2025" in dm[44]
        )
        self.assertEqual(
            power_2025_leaks,
            [],
            f"Room-0 power/water shop items still using 2025 4th-gen art: {power_2025_leaks}",
        )
        cache_icity = data_root / "cdn_rev83782_asset_cache" / "iCity"
        if cache_icity.is_dir():
            in_d = False
            sub_d = ""
            ha_items: set[str] = set()
            cas_stages: dict[str, list[str]] = defaultdict(list)
            cur_cas = ""
            for ln in h_txt.splitlines():
                if ln.startswith("drawing:"):
                    in_d, sub_d = True, ""
                    continue
                if in_d and ln and not ln[0].isspace() and not ln.startswith("#") and ":" in ln:
                    in_d, sub_d = False, ""
                if in_d and ln.startswith("  ") and not ln.startswith("    ") and ":" in ln and not ln.lstrip().startswith("#"):
                    sub_d = ln.split("#", 1)[0].strip().rstrip(":")
                    cur_cas = ""
                    continue
                if in_d and sub_d == "has_animation" and ln.lstrip().startswith("- "):
                    ha_items.add(ln.lstrip()[2:].split("#", 1)[0].strip().strip('"').strip("'"))
                elif in_d and sub_d == "custom_animated_stages":
                    if ln.startswith("    ") and not ln.startswith("      ") and ln.rstrip().endswith(":"):
                        cur_cas = ln.strip()[:-1]
                    elif cur_cas and ln.startswith("      - "):
                        cas_stages[cur_cas].append(ln.strip()[2:].strip())
            missing_anim_plists: list[tuple[str, str, str]] = []
            for obj_nm, expected_img in CLASSIC_407_3RD_GEN_ART_OVERRIDES.items():
                self.assertEqual(objs[obj_nm].get(44), expected_img, obj_nm)
                stages = cas_stages.get(obj_nm) or (["2"] if obj_nm in ha_items else [])
                for st in stages:
                    if not (cache_icity / f"{expected_img}_0_{st}_animation.plist").is_file():
                        missing_anim_plists.append((obj_nm, expected_img, st))
            self.assertEqual(missing_anim_plists, [], f"Missing animation plists for 3rd-gen overrides: {missing_anim_plists}")

    def test_classic_2018_material_overrides_replace_and_idempotent(self) -> None:
        """adapt_city_items_for_407 must replace existing rev-83782 trio key-11/key-53
        dicts with verified 2018 classic materials and remain byte-identical on Pass 2."""
        import struct
        from megapolis_local_service.abba_adapter import (
            _encode_abba2_dict,
            _locate_string_table,
            _read_count,
            _skip_abba2_value,
            adapt_city_items_for_407,
            extract_catalog_from_abba2,
        )

        strings = [
            "",
            "hps_buildsite",
            "hps_buildsite_terrain_base",
            "hps_stage1",
            "heliport_buildsite",
            "heliport_city_factory_base",
            "heliport_stage1",
            "blueprint",
            "rebar",
            "concrete_truck",
            "brick",
            "steel_girder",
            "compactor",
            "grass_grid",
            "powder_extinguishers",
        ]
        s_idx = {s: i for i, s in enumerate(strings)}
        pool = bytearray()
        offs_list: list[int] = []
        for s in strings:
            offs_list.append(len(pool))
            pool += s.encode("utf-8") + b"\x00"

        def enc_str(val: str) -> bytes:
            return struct.pack("<BI", 0x08, s_idx[val])

        def enc_i32(val: int) -> bytes:
            return struct.pack("<Bi", 0x04, val)

        def enc_bool(val: bool) -> bytes:
            return struct.pack("<BB", 0x01, 1 if val else 0)

        rk500 = _encode_abba2_dict(
            [
                (1, b"\x82" + struct.pack("<H", len(pool)) + bytes(pool)),
                (2, b"\x44" + bytes([len(offs_list)]) + struct.pack(f"<{len(offs_list)}I", *offs_list)),
            ]
        )

        def make_trio_obj(name: str, sc: str, prod: str, q_bp: int, q_rb: int, q_ct: int) -> bytes:
            k11 = _encode_abba2_dict(
                [(12, enc_str("blueprint")), (12, enc_str("rebar")), (12, enc_str("concrete_truck"))]
            )
            k53 = _encode_abba2_dict(
                [
                    (52, _encode_abba2_dict([(50, enc_str("blueprint")), (51, enc_i32(q_bp))])),
                    (52, _encode_abba2_dict([(50, enc_str("rebar")), (51, enc_i32(q_rb))])),
                    (52, _encode_abba2_dict([(50, enc_str("concrete_truck")), (51, enc_i32(q_ct))])),
                ]
            )
            return _encode_abba2_dict(
                [
                    (58, enc_str(name)),
                    (59, enc_str(sc)),
                    (7, enc_bool(True)),
                    (11, k11),
                    (53, k53),
                    (69, enc_str(prod)),
                ]
            )

        raw_bin = (
            b"abba"
            + struct.pack("<I", 2)
            + _encode_abba2_dict(
                [
                    (500, rk500),
                    (60, make_trio_obj("hps_buildsite", "hps_buildsite_terrain_base", "hps_stage1", 1, 1, 1)),
                    (60, make_trio_obj("heliport_buildsite", "heliport_city_factory_base", "heliport_stage1", 23, 24, 18)),
                ]
            )
        )

        src = Path(self.temp_dir.name) / "trio_raw.bin"
        dst1 = Path(self.temp_dir.name) / "trio_407_p1.bin"
        dst2 = Path(self.temp_dir.name) / "trio_407_p2.bin"
        src.write_bytes(raw_bin)

        rep1 = adapt_city_items_for_407(src, dst1)
        self.assertEqual(rep1["classic_materials_2018_restored"], 2)

        rep2 = adapt_city_items_for_407(dst1, dst2)
        self.assertEqual(rep2["classic_materials_2018_restored"], 0)

        cat1 = extract_catalog_from_abba2(dst1)
        cat2 = extract_catalog_from_abba2(dst2)
        self.assertEqual(cat1["hps_buildsite"]["materials"], {"brick": 15, "steel_girder": 15})
        self.assertEqual(
            cat1["heliport_buildsite"]["materials"],
            {"compactor": 10, "grass_grid": 10, "powder_extinguishers": 10},
        )
        self.assertEqual(cat1["hps_buildsite"]["materials"], cat2["hps_buildsite"]["materials"])
        self.assertEqual(
            cat1["heliport_buildsite"]["materials"],
            cat2["heliport_buildsite"]["materials"],
        )

        # Decode key 11 directly from dst1 to confirm both key 11 and key 53 were replaced
        out = dst1.read_bytes()
        ps, offs = _locate_string_table(out)

        def gs(i: int) -> str:
            st = ps + offs[i]
            return out[st : out.index(0, st)].decode("utf-8")

        def pd(p: int) -> tuple[list[tuple[int, object]], int]:
            t = out[p]
            c, p = _read_count(out, p + 1, t & 0xC0)
            res: list[tuple[int, object]] = []
            for _ in range(c):
                k = struct.unpack_from("<H", out, p)[0]
                p += 2
                vt = out[p]
                if vt == 0x08:
                    res.append((k, gs(struct.unpack_from("<I", out, p + 1)[0])))
                    p += 5
                elif vt == 0x04:
                    res.append((k, struct.unpack_from("<i", out, p + 1)[0]))
                    p += 5
                elif (vt & 0x3F) == 0x00 and (vt & 0xC0) != 0:
                    sub, p = pd(p)
                    res.append((k, sub))
                else:
                    p = _skip_abba2_value(out, p)
            return res, p

        pos = 12 if out[8:12] == b"\x00\x00\x00\x00" else 8
        rc, pos = _read_count(out, pos + 1, out[pos] & 0xC0)
        decoded: dict[str, dict[int, object]] = {}
        for _ in range(rc):
            rk = struct.unpack_from("<H", out, pos)[0]
            pos += 2
            if rk != 60:
                pos = _skip_abba2_value(out, pos)
                continue
            d, pos = pd(pos)
            dm = dict(d)
            decoded[str(dm[58])] = dm
        self.assertEqual([v for _k, v in decoded["hps_buildsite"][11]], ["brick", "steel_girder"])
        self.assertEqual(
            [v for _k, v in decoded["heliport_buildsite"][11]],
            ["compactor", "grass_grid", "powder_extinguishers"],
        )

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
        expected_items = {
            e["item"]
            for e in spec["entries"]
            if e["min_value"] <= expected_roll <= e["max_value"]
        }
        self.assertEqual(len(expected_items), 2)  # <building> + <building>_pseudo

        batch = self.authority.apply_legacy_batch(
            pid,
            [
                {
                    "cmd_id": "1",
                    "command": "spin",
                    "item_id": "10012626",
                    "discount": "0",
                    "head_with_barn": "1",
                }
            ],
        )
        self.assertTrue(batch["barn_sync_required"])
        outcome = batch["applied"][0]
        self.assertEqual(outcome["status"], "spun")
        self.assertEqual(outcome["roll"], expected_roll)
        self.assertEqual(outcome["roll_counter"], 1)
        self.assertEqual(outcome["spent_gold"], 1)
        self.assertEqual(set(outcome["rewards"].keys()), expected_items)

        # Verify command ack XML emits roll_counter="1", deducted gold, and <barn> prizes
        ack_xml = command_ack_to_xml(
            pid,
            batch["server_time"],
            city=batch["city"],
            include_barn=bool(batch["barn_sync_required"]),
        )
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
        batch2 = self.authority.apply_legacy_batch(
            pid,
            [{"cmd_id": "2", "command": "spin", "item_id": "10012626", "discount": "0"}],
        )
        self.assertEqual(batch2["applied"][0]["roll"], expected_roll_2)
        self.assertEqual(batch2["applied"][0]["roll_counter"], 2)

    def test_quest_reward_buildings_show_reward_promotion_barn_sync_and_backfill(self) -> None:
        from megapolis_local_service.abba_adapter import adapt_city_quests_for_407

        # Build a minimal synthetic quests YAML mirroring `quest10076550` (disabled wrapper)
        # + `quest10076562` (airport finale with menara_tower in show_reward)
        # + `quest10076470` (`complete_on_time` vs `complete_with_expired`)
        # + `badge_set_sample` (`complete_goal_1` negative pseudo consumption)
        raw_quests = "\n".join(
            [
                "airport_quest: &airport_quest",
                "  <<: *quest_event",
                "  event: airport_event",
                "quest10076550:",
                "  id: 10076550",
                "  super_class: \"city_event_base\"",
                "  require:",
                "  - {type: user, klass: level, count: 999999}",
                "  - {type: social, klass: [], client: flash}",
                "  goal:",
                "  - {type: quest, action: \"completed\", klass: id, count: 10076562}",
                "  reward:",
                "    complete:",
                "    - roll: 0",
                "      items:",
                "      - menara_tower: {min_quantity: 1}",
                "quest10076562:",
                "  <<: *airport_quest",
                "  id: 10076562",
                "  require:",
                "  - {type: user, klass: level, count: 999999}",
                "  - {type: parent, klass: id, count: 10076561}",
                "  reward:",
                "    complete:",
                "    - roll: 0",
                "      items:",
                "      - exp: {min_quantity: 250}",
                "      - coins: {min_quantity: 10000}",
                "  show_reward:",
                "    complete:",
                "    - roll: 0",
                "      items:",
                "      - exp: {min_quantity: 250}",
                "      - coins: {min_quantity: 10000}",
                "      - menara_tower: {min_quantity: 1}",
                "quest10076470:",
                "  id: 10076470",
                "  reward:",
                "    complete:",
                "    - roll: 0",
                "      items: []",
                "    complete_on_time:",
                "    - roll: 0",
                "      items:",
                "      - menara_tower: {min_quantity: 1}",
                "    complete_with_expired:",
                "    - roll: 0",
                "      items:",
                "      - don_mariano_house: {min_quantity: 1}",
                "badge_abandoned_castles_set:",
                "  <<: *badge_hidden",
                "  id: 20729",
                "  reward:",
                "    complete:",
                "    - roll: 0",
                "      items:",
                "      - menara_tower: {min_quantity: 1}",
                "      - menara_tower_unlock: {min_quantity: 1}",
                "    complete_goal_1:",
                "    - roll: 0",
                "      items:",
                "      - don_mariano_house_pseudo: {min_quantity: -1}",
                "",
            ]
        )
        src_q = Path(self.temp_dir.name) / "raw_quests.yml"
        dst_q = Path(self.temp_dir.name) / "adapted_quests.yml"
        src_q.write_text(raw_quests, encoding="utf-8")
        rep = adapt_city_quests_for_407(src_q, dst_q)
        self.assertGreaterEqual(rep["promoted_show_rewards"], 1)
        self.assertNotEqual(rep["size"] % 8192, 0)

        db_q = Path(self.temp_dir.name) / "quest_rewards.db"
        with LocalAuthority(db_q, city_quests_path=dst_q) as auth:
            pid = "apk_quest_bldg"
            auth.ensure_profile(pid)

            # 1. Completing 10076562 grants menara_tower into <barn> and sets barn_sync_required=True
            res = auth.apply_legacy_batch(
                pid, [{"cmd_id": "1", "command": "quest_complete", "quest_id": "10076562"}]
            )
            self.assertTrue(res["barn_sync_required"])
            self.assertEqual(res["city"]["inventory"].get("menara_tower"), 1)

            # Verify `<barn><menara_tower id="<type_id>"/>` emits 4.07 type_id (100111625)
            # so `sqc_city_object_base::local_proc_move_from_barn` finds the item locally!
            barn_xml = ET.fromstring(
                command_ack_to_xml(
                    pid,
                    res["server_time"],
                    city=res["city"],
                    include_barn=True,
                    type_id_resolver=auth.type_id_for,
                )
            )
            mt_elem = barn_xml.find("barn/menara_tower")
            self.assertIsNotNone(mt_elem)
            self.assertEqual(mt_elem.attrib.get("id"), "100111625")

            # Place menara_tower from Warehouse onto map via receive_item_from_barn using type_id
            place_res = auth.apply_legacy_batch(
                pid,
                [
                    {
                        "cmd_id": "2",
                        "command": "receive_item_from_barn",
                        "item_id": "100111625",
                        "x": "48",
                        "y": "48",
                        "rotation": "0",
                    }
                ],
            )
            self.assertEqual(place_res["applied"][0]["status"], "placed_from_barn")
            self.assertNotIn("menara_tower", place_res["city"]["inventory"])
            self.assertTrue(any(o["type_name"] == "menara_tower" for o in place_res["city"]["objects"]))

            # 2. complete_on_time vs complete_with_expired
            res_exp = auth.apply_legacy_batch(
                pid,
                [{"cmd_id": "3", "command": "quest_complete", "quest_id": "10076470", "expired": "1"}],
            )
            self.assertTrue(res_exp["barn_sync_required"])
            self.assertEqual(res_exp["city"]["inventory"].get("don_mariano_house"), 1)

            # 3. Fortune Set completion badge grants grand prize AND consumes *_pseudo via complete_goal_1
            with auth.repo.transaction():
                auth.repo.add_barn_item(pid, "don_mariano_house_pseudo", 1)
            res_set = auth.apply_legacy_batch(
                pid, [{"cmd_id": "4", "command": "quest_complete", "quest_id": "20729"}]
            )
            self.assertTrue(res_set["barn_sync_required"])
            self.assertNotIn("don_mariano_house_pseudo", res_set["city"]["inventory"])
            self.assertEqual(res_set["city"]["inventory"].get("menara_tower"), 1)
            self.assertIn("menara_tower_unlock", res_set["city"]["profile"]["unlocked_items"])

            # 4. Idempotent backfill for an older save that completed 10076562 without menara_tower
            pid_old = "apk_old_save_backfill"
            auth.ensure_profile(pid_old)
            with auth.repo.transaction():
                auth.repo.complete_quest(pid_old, "10076562", 1000)
                auth.repo.record_legacy_cmd(
                    pid_old,
                    1,
                    102,
                    "quest_complete",
                    1000,
                    1000,
                    {"quest_id": "10076562", "rewards": {"coins": 10000, "exp": 250}, "status": "quest_completed"},
                )
            bf_city = auth.ensure_profile(pid_old)
            self.assertEqual(bf_city["inventory"].get("menara_tower"), 1)
            # Consume it and ensure subsequent ensure_profile NEVER re-grants it
            with auth.repo.transaction():
                self.assertTrue(auth.repo.consume_barn_item(pid_old, "menara_tower", 1))
            bf_city2 = auth.ensure_profile(pid_old)
            self.assertNotIn("menara_tower", bf_city2["inventory"])

    def test_currency_never_enters_barn_and_contract_coins_not_stored_as_barn_item(self) -> None:
        # 1. contract_spec must never put "coins" into produce_barn_items even when reward_coins > 0
        cat = self.authority.catalog_registry
        cat.legacy_objects["test_flight_dual_coins"] = {
            "superclass": "contract_base",
            "cost_sell_game": 50000,
            "stage_length": 60000,
            "action_rules": [
                {
                    "pick": [
                        {"item": "coins", "qty": 50000},
                        {"item": "exp", "qty": 10},
                        {"item": "brick", "qty": 1},
                    ]
                }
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

    def test_water_system_and_wwtp_alignment_anchors_and_coord_migration(self) -> None:
        import struct

        from megapolis_local_service.abba_adapter import (
            CLASSIC_407_MAP_PLACE_REWIRE,
            CLASSIC_407_TEXTURES_PLIST_ANCHOR_PATCHES,
            patch_textures_plist_anchors,
        )

        # 1. Water Supply System stays at classic (36, 47) 1x5; WWTP chain aligns to (30, 50) 3x4
        ws_place = CLASSIC_407_MAP_PLACE_REWIRE["water_sys_place"]
        self.assertEqual((ws_place["x"], ws_place["y"], ws_place["width"], ws_place["height"]), (36, 47, 1, 5))
        wwtp_place = CLASSIC_407_MAP_PLACE_REWIRE["wwtp_new_place"]
        self.assertEqual((wwtp_place["x"], wwtp_place["y"], wwtp_place["width"], wwtp_place["height"]), (30, 50, 3, 4))
        for nm in (
            "wwtp_buildsite",
            "wwtp_buildsite_real",
            "wwtp_buildsite_sale",
            "wwtp_stage1",
            "wwtp_stage2",
            "wwtp_stage3",
            "wwtp_stage4",
        ):
            self.assertEqual(
                (CLASSIC_407_MAP_PLACE_REWIRE[nm]["x"], CLASSIC_407_MAP_PLACE_REWIRE[nm]["y"]),
                (30, 50),
                f"{nm} must align to (30, 50)",
            )

        # 2. patch_textures_plist_anchors idempotently patches all rev-83782 rework anchors
        # (Water System, WWTP, Water Station & Solar Farm modules, Overpass crossings, Military factories)
        def _mk_rec(name: str, ax: int, ay: int) -> bytes:
            nb = name.encode("utf-8") + b"\x00"
            body = (
                bytes((0x40, 2))
                + struct.pack("<HB", 12, 0x47)
                + bytes((len(nb),))
                + nb
                + struct.pack("<HB", 19, 0x49)
                + bytes((8,))
                + struct.pack("<ii", ax, ay)
            )
            return struct.pack("<H", len(body)) + body

        self.assertGreaterEqual(len(CLASSIC_407_TEXTURES_PLIST_ANCHOR_PATCHES), 50)
        # Ensure untouched native `additional_water_station_module3_0_v1` is NOT overwritten
        self.assertNotIn("additional_water_station_module3_0_v1", CLASSIC_407_TEXTURES_PLIST_ANCHOR_PATCHES)
        for key in (
            "water_system_stage4_new_v1",
            "wwtp_stage3_0_2_animation",
            "additional_water_station_module1_0_v1",
            "additional_water_station_module4_3_v1",
            "additional_solar_farm_module1_null_v1",
            "additional_solar_farm_module4_2_v1",
            "overpass_crossing3_place_v1",
            "railway_crossing_place2_v1",
            "military_and_space_factory_buildsite_v1",
            "submarines_factory_stage3_1",
            "military_navy_factory_stage4_anim3_d_animation",
        ):
            self.assertIn(key, CLASSIC_407_TEXTURES_PLIST_ANCHOR_PATCHES)

        plist_path = self.root / "rework_anchors_textures_2.plist"
        plist_bytes = b"abba\x03\x00\x00\x00" + b"".join(
            _mk_rec(tex_name, ex + 100, ey - 50)
            for tex_name, (ex, ey) in CLASSIC_407_TEXTURES_PLIST_ANCHOR_PATCHES.items()
        )
        plist_path.write_bytes(plist_bytes)
        r1 = patch_textures_plist_anchors(plist_path)
        self.assertEqual(r1["matched"], len(CLASSIC_407_TEXTURES_PLIST_ANCHOR_PATCHES))
        self.assertEqual(r1["patched"], len(CLASSIC_407_TEXTURES_PLIST_ANCHOR_PATCHES))
        self.assertEqual(r1["size"], len(plist_bytes))
        r2 = patch_textures_plist_anchors(plist_path)
        self.assertEqual(r2["patched"], 0)
        # Verify restored bytes contain exact expected anchor pairs
        out_raw = plist_path.read_bytes()
        for tex_name, (ex, ey) in CLASSIC_407_TEXTURES_PLIST_ANCHOR_PATCHES.items():
            idx = out_raw.find(tex_name.encode("utf-8") + b"\x00")
            self.assertGreater(idx, 0, tex_name)
            anc_off = idx + len(tex_name) + 1 + 4  # key19(2) + ft(1) + len(1)
            self.assertEqual(struct.unpack_from("<ii", out_raw, anc_off), (ex, ey), tex_name)

        # 3. Overlay uses classic individual Air Forces conveyor blocks (no shifted factory clones)
        #    and clones road_junction_project_stage2/3 for classic road_junction stages.
        from megapolis_local_service.abba_adapter import _ROOM0_OVERLAY, adapt_city_hierarchy_for_407

        drawings_cfg = _ROOM0_OVERLAY["drawings_patches"]
        clones = drawings_cfg["complex_objects_clones"]
        for bad_k in (
            "conveyor_attack_helicopters",
            "conveyor_attack_helicopters_place",
            "conveyor_tactical_bombers",
            "conveyor_tactical_bombers_place",
        ):
            self.assertNotIn(bad_k, clones)
        self.assertEqual(clones["road_junction_buildsite"], "road_junction_project_stage2")
        self.assertEqual(clones["road_junction_buildsite_real"], "road_junction_project_stage2")
        self.assertEqual(clones["road_junction"], "road_junction_project_stage3")

        inj_keys = {e["key"] for e in drawings_cfg["complex_objects_inject_if_missing"]}
        for k in (
            "conveyor_attack_helicopters",
            "conveyor_attack_helicopters_place",
            "conveyor_tactical_bombers",
            "conveyor_tactical_bombers_place",
        ):
            self.assertIn(k, inj_keys)

        # Verify adapt_city_hierarchy_for_407 emits both injected conveyors and road_junction clones
        h_in = self.root / "h_rework.yml"
        d_in = self.root / "d_rework.yml"
        h_out = self.root / "h_rework_out.yml"
        h_in.write_text("root:\n  a: 1\n", encoding="utf-8")
        d_in.write_text(
            "drawing:\n"
            "  complex_objects:\n"
            "    road_junction_project_stage2:\n"
            "      subitems:\n"
            "        - ramp:\n"
            "            stage_textures:\n"
            "              - \"overpass_in5\"\n"
            "    road_junction_project_stage3:\n"
            "      subitems:\n"
            "        - top:\n"
            "            stage_textures:\n"
            "              - \"road_junction_top\"\n"
            "    beltway_ring_project_stage4:\n"
            "      subitems:\n"
            "        - left:\n"
            "            stage_textures:\n"
            "              - \"beltway_ring_stage3_left\"\n"
            "    conveyor_strategic_bombers_place:\n"
            "      subitems:\n"
            "        - t1:\n"
            "            stage_textures:\n"
            "              - \"conveyor_strategic_bombers_1\"\n",
            encoding="utf-8",
        )
        adapt_city_hierarchy_for_407(h_in, d_in, h_out)
        merged_txt = h_out.read_text(encoding="utf-8")
        for expected in (
            "    conveyor_attack_helicopters:\n",
            "    conveyor_attack_helicopters_place:\n",
            "    conveyor_tactical_bombers:\n",
            "    conveyor_tactical_bombers_place:\n",
            "\"conveyor_tactical_bombers_top\"",
            "    road_junction_buildsite:\n",
            "    road_junction_buildsite_real:\n",
            "    road_junction:\n",
            '    beltway_ring_stage3:\n      subitems:\n        - left:\n'
            '            stage_textures:\n              - "beltway_ring_stage3_left"\n',
        ):
            self.assertIn(expected, merged_txt)

        # 4. Legacy saved wwtp_* at (32, 49) relocates to (30, 50) via migration
        pid = "apk_wwtp_coord_migrate"
        self.authority.ensure_profile(pid)
        with self.authority.repo.transaction():
            self.authority.repo.upsert_object(pid, "770001", type_name="wwtp_stage2", x=32, y=49, room_id=0)
            res = self.authority.repo.migrate_legacy_unsupported_objects(pid)
        self.assertGreaterEqual(res["migrated"], 1)
        obj = self.authority.repo.get_object(pid, "770001")
        assert obj is not None
        self.assertEqual((int(obj["x"]), int(obj["y"])), (30, 50))

    def test_gelicon_407_clones_classic_stage_drawings(self) -> None:
        from megapolis_local_service.abba_adapter import adapt_city_hierarchy_for_407

        hierarchy = self.root / "gelicon_hierarchy.yml"
        drawings = self.root / "gelicon_drawings.yml"
        adapted = self.root / "gelicon_hierarchy_407.yml"
        hierarchy.write_text("root: {}\n", encoding="utf-8")
        layers = (
            "      subitems:\n"
            "        - road:\n"
            "            stage_textures:\n"
            '              - "beltway_gelicon_stage_road"\n'
            "            layer: -1\n"
        )
        sources = {
            "place": "project_buildsite",
            "buildsite": "project_stage1",
            "buildsite_real": "project_stage1",
            "stage1": "project_stage2",
            "stage2": "project_stage3",
            "stage3": "project_stage4",
        }
        blocks = {
            source: layers.replace("beltway_gelicon_stage_road", f"{source}_road")
            for source in sources.values()
        }
        drawings.write_text(
            "drawing:\n  complex_objects:\n"
            + "".join(
                f"    beltway_gelicon_{source}:{' &foundation' if source == 'project_stage1' else ''}\n{body}"
                for source, body in blocks.items()
            ),
            encoding="utf-8",
        )

        adapt_city_hierarchy_for_407(hierarchy, drawings, adapted)

        result = adapted.read_text(encoding="utf-8")
        for stage, source in sources.items():
            with self.subTest(stage=stage):
                self.assertIn(f"    beltway_gelicon_{stage}:\n{blocks[source]}", result)
        self.assertEqual(result.count("&foundation"), 1)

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
            self.authority.repo._conn.execute(
                "UPDATE profiles SET shed_capacity = 50 WHERE profile_id = ?",
                (pid,),
            )
            self.authority.repo.add_profile_rewards(
                pid, coins_delta=200_000, gold_delta=50, max_population_delta=5000
            )
            house_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(
                pid, house_id, type_name="log_hut", x=48, y=48, object_state="2", room_id=0
            )
            building_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(
                pid, building_id, type_name="log_hut", x=49, y=48, object_state="1", room_id=0
            )
            leisure_id = self.authority.repo.allocate_object_id(pid)
            self.authority.repo.upsert_object(
                pid, leisure_id, type_name="burger_joint", x=50, y=48, object_state="5", room_id=0
            )

        # 1. Initial XML carries native shed switches and empty shed attribute.
        city0 = self.authority.get_city(pid)
        self.assertEqual(city0["profile"]["shed_capacity"], DEFAULT_SHED_CAPACITY)
        xml0 = ET.fromstring(city_to_xml(city0, type_id_resolver=self.authority.type_id_for))
        self.assertEqual(xml0.attrib.get("support_shed_functionality"), "true")
        self.assertEqual(xml0.attrib.get("support_shed_at_shop"), "true")
        self.assertEqual(xml0.attrib.get("shed"), "")

        # 2. Warehouse prerequisite constraint: move_to_shed rejected when no warehouse exists.
        r_no_wh = self.authority.apply_legacy_batch(
            pid,
            [{"cmd_id": 1, "command": "move_to_shed", "item_id": house_id, "uxtime": self.clock[0]}],
        )
        self.assertEqual(r_no_wh["applied"][0]["status"], "rejected_no_warehouse")
        self.assertTrue(r_no_wh["needs_resync"])
        self.assertIsNotNone(self.authority.repo.get_object(pid, house_id))

        # 3. Build warehouse_buildsite_new -> warehouse_staff_buildsite_new -> warehouse_new
        r_create_wh = self.authority.apply_legacy_batch(
            pid,
            [{
                "cmd_id": 2,
                "command": "create",
                "klass": "warehouse_buildsite_new",
                "x": "46",
                "y": "46",
                "rotation": "0",
                "uxtime": self.clock[0],
            }],
        )
        wh_id = r_create_wh["applied"][0]["object_id"]
        r_stage1 = self.authority.apply_legacy_batch(
            pid,
            [{"cmd_id": 3, "command": "buy_all_materials", "item_id": wh_id, "uxtime": self.clock[0]}],
        )
        self.assertEqual(r_stage1["applied"][0]["status"], "upgraded")
        self.assertEqual(r_stage1["applied"][0]["upgrade"]["to_type"], "warehouse_staff_buildsite_new")

        # Complete staff stage via hire_bot for both roles (`security`, `storekeeper`)
        r_staff1 = self.authority.apply_legacy_batch(
            pid,
            [{"cmd_id": 4, "command": "hire_bot", "item_id": wh_id, "position": "security", "uxtime": self.clock[0]}],
        )
        self.assertEqual(r_staff1["applied"][0]["status"], "bot_hired")
        r_staff2 = self.authority.apply_legacy_batch(
            pid,
            [{"cmd_id": 5, "command": "hire_bot", "item_id": wh_id, "position": "storekeeper", "uxtime": self.clock[0]}],
        )
        self.assertEqual(r_staff2["applied"][0]["status"], "upgraded")
        self.assertEqual(r_staff2["applied"][0]["upgrade"]["to_type"], "warehouse_new")
        self.assertTrue(r_staff2["field_sync_required"])

        xml_wh = ET.fromstring(city_to_xml(r_staff2["city"], type_id_resolver=self.authority.type_id_for))
        wh_el = xml_wh.find(f"./field/warehouse_new[@id='{wh_id}']")
        self.assertIsNotNone(wh_el)
        assert wh_el is not None
        self.assertEqual(wh_el.attrib.get("output_fill"), str(DEFAULT_SHED_CAPACITY))

        # 4. State constraint & self-store block preserved
        r_constraints = self.authority.apply_legacy_batch(
            pid,
            [
                {"cmd_id": 6, "command": "move_to_shed", "item_id": building_id, "uxtime": self.clock[0]},
                {"cmd_id": 7, "command": "move_to_shed", "item_id": wh_id, "uxtime": self.clock[0]},
            ],
        )
        self.assertEqual(r_constraints["applied"][0]["status"], "rejected_invalid_state")
        self.assertEqual(r_constraints["applied"][1]["status"], "rejected_disallow_move_to_shed")

        # 5. Move finished house & leisure into shed (verify stored in shed, NOT barn, max_pop drops)
        max_pop_before = self.authority.repo.require_profile(pid)["max_population"]
        leisure_max_pop = int(self.authority.catalog_registry.get_item("burger_joint").get("max_population_increase") or 0)
        self.assertGreater(leisure_max_pop, 0)
        r_store = self.authority.apply_legacy_batch(
            pid,
            [
                {"cmd_id": 8, "command": "move_to_shed", "item_id": house_id, "uxtime": self.clock[0]},
                {"cmd_id": 9, "command": "move_to_shed", "item_id": leisure_id, "uxtime": self.clock[0]},
            ],
        )
        self.assertEqual(r_store["applied"][0]["status"], "moved_to_shed")
        self.assertEqual(r_store["applied"][1]["status"], "moved_to_shed")
        self.assertIsNone(self.authority.repo.get_object(pid, house_id))
        self.assertIsNone(self.authority.repo.get_object(pid, leisure_id))
        self.assertEqual(r_store["city"]["shed"], {"burger_joint": 1, "log_hut": 1})
        self.assertNotIn("log_hut", r_store["city"]["inventory"])
        self.assertNotIn("burger_joint", r_store["city"]["inventory"])
        self.assertEqual(
            r_store["city"]["profile"]["max_population"],
            max(0, max_pop_before - leisure_max_pop),
        )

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
        r_place = self.authority.apply_legacy_batch(
            pid,
            [
                {
                    "cmd_id": 10,
                    "command": "move_from_shed",
                    "item_id": str(house_tid),
                    "x": "51",
                    "y": "49",
                    "rotation": "1",
                    "uxtime": self.clock[0],
                },
                {
                    "cmd_id": 11,
                    "command": "move_from_shed",
                    "item_id": str(leisure_tid),
                    "x": "52",
                    "y": "49",
                    "rotation": "0",
                    "uxtime": self.clock[0],
                },
            ],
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
        r_empty = self.authority.apply_legacy_batch(
            pid,
            [{
                "cmd_id": 12,
                "command": "move_from_shed",
                "item_id": str(house_tid),
                "x": "53",
                "y": "49",
                "rotation": "0",
                "uxtime": self.clock[0],
            }],
        )
        self.assertEqual(r_empty["applied"][0]["status"], "rejected_missing_shed_item")
        self.assertTrue(r_empty["needs_resync"])

        # 8. Upgrading shed capacity updates both profile and warehouse_new's output_fill.
        r_upg = self.authority.apply_legacy_batch(
            pid,
            [{"cmd_id": 13, "command": "upgrade_shed", "capacity": str(DEFAULT_SHED_CAPACITY + 1), "gold": "1", "uxtime": self.clock[0]}],
        )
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
        r_locked = self.authority.apply_legacy_batch(
            pid,
            [
                {"cmd_id": 1, "command": "create", "klass": "city2_expand11_real", "uxtime": self.clock[0]},
                {"cmd_id": 2, "command": "create", "klass": "city3_expand9_real", "uxtime": self.clock[0]},
                {"cmd_id": 3, "command": "create", "klass": "city_expand13_real", "uxtime": self.clock[0]},
                {"cmd_id": 4, "command": "create", "klass": "city_expand17_level", "uxtime": self.clock[0]},
            ],
        )
        self.assertEqual(r_locked["applied"][0]["status"], "rejected_zone_locked")
        self.assertEqual(r_locked["applied"][1]["status"], "rejected_zone_locked")
        self.assertEqual(r_locked["applied"][2]["status"], "rejected_expand_out_of_order")
        self.assertEqual(r_locked["applied"][3]["status"], "rejected_level_too_low")
        self.assertTrue(r_locked["needs_resync"])
        self.assertEqual(self.authority.repo.require_profile(pid)["gold"], gold_before)

        # 2. Build `road_junction_buildsite` -> `road_junction`: auto-unlocks `size_x_2` at exact (15, 45, 9x9).
        r_rj_create = self.authority.apply_legacy_batch(
            pid,
            [{"cmd_id": 5, "command": "create", "klass": "road_junction_buildsite", "x": "19", "y": "59", "uxtime": self.clock[0]}],
        )
        rj_id = r_rj_create["applied"][0]["object_id"]
        self.assertNotIn("size_x_2", r_rj_create["city"]["room_state"]["bounds"])
        self.assertIsNone(self.authority.repo.find_object_at(pid, 20, 53, room_id=0))

        r_rj_done = self.authority.apply_legacy_batch(
            pid,
            [{"cmd_id": 6, "command": "buy_all_materials", "item_id": rj_id, "uxtime": self.clock[0]}],
        )
        self.assertEqual(r_rj_done["applied"][0]["status"], "upgraded")
        self.assertTrue(r_rj_done["field_sync_required"])
        self.assertEqual(
            r_rj_done["city"]["room_state"]["bounds"]["size_x_2"],
            {"x": 15, "y": 45, "width": 9, "height": 9},
        )
        self.assertEqual(
            [(obj["x"], obj["y"]) for obj in r_rj_done["city"]["objects"]
             if obj["type_name"] == "free_road" and obj["x"] == 20 and 53 <= obj["y"] <= 58],
            [(20, y) for y in range(53, 59)],
        )

        # 3. Client follow-up `create(city2_expand9_real)` is idempotent with zero cost,
        #    and `city2_expand11_acts` expands `size_x_2` to exact (13, 44, 11x11).
        self.authority.repo.add_barn_item(pid, "act_of_expanding", 2, now_sec=self.clock[0])
        gold_before_exp = self.authority.repo.require_profile(pid)["gold"]
        r_exp = self.authority.apply_legacy_batch(
            pid,
            [
                {"cmd_id": 7, "command": "create", "klass": "city2_expand9_real", "uxtime": self.clock[0]},
                {"cmd_id": 8, "command": "create", "klass": "city2_expand11_acts", "uxtime": self.clock[0]},
            ],
        )
        self.assertEqual(r_exp["applied"][0]["status"], "already_expanded")
        self.assertEqual(r_exp["applied"][0]["gold_spent"], 0)
        self.assertEqual(r_exp["applied"][1]["status"], "expanded")
        self.assertEqual(r_exp["applied"][1]["deeds_spent"], 2)
        self.assertEqual(r_exp["applied"][1]["rect"], {"x": 13, "y": 44, "width": 11, "height": 11})
        self.assertEqual(self.authority.repo.require_profile(pid)["gold"], gold_before_exp)

        # 4. Completing `underwater_tunnel_buildsite` unlocks `size_x_4` at exact (52, -6, 13x13)
        #    and spawns `business_sculpture` (57,1) & `business_coast_park` (57,4).
        r_ut_create = self.authority.apply_legacy_batch(
            pid,
            [{"cmd_id": 9, "command": "create", "klass": "underwater_tunnel_buildsite", "x": "55", "y": "8", "uxtime": self.clock[0]}],
        )
        ut_id = r_ut_create["applied"][0]["object_id"]
        r_ut_done = self.authority.apply_legacy_batch(
            pid,
            [{"cmd_id": 10, "command": "buy_all_materials", "item_id": ut_id, "uxtime": self.clock[0]}],
        )
        self.assertEqual(
            r_ut_done["city"]["room_state"]["bounds"]["size_x_4"],
            {"x": 52, "y": -6, "width": 13, "height": 13},
        )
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
        self.assertEqual(
            reloaded["room_state"]["bounds"]["size_x_7"],
            {"x": 13, "y": 97, "width": 9, "height": 9},
        )
        for y in (98, 99):
            self.assertIsNotNone(
                self.authority.repo.find_object_at(pid, 16, y, type_name="free_road", room_id=0)
            )
        self.assertIsNone(self.authority.repo.find_object_at(pid, 16, 97, type_name="free_road", room_id=0))
        xml_str = city_to_xml(reloaded, self.template, type_id_resolver=self.authority.type_id_for)
        field = ET.fromstring(xml_str).find("./field")
        assert field is not None
        xml_bounds = json.loads(field.attrib["bounds"])
        self.assertEqual(xml_bounds["size_x_7"], {"x": 13, "y": 97, "width": 9, "height": 9})

        # 6. Room 1 (Mining Industry): building `bridge_kutang` unlocks `size_x_2` at (31, 0, 9x9),
        #    and `city2_room1_expand11_real` grows it to exact (29, 0, 11x11).
        self.authority.repo.mark_room_unlocked(pid, 1)
        r_r1_enter = self.authority.apply_legacy_batch(
            pid,
            [
                {"cmd_id": 1, "command": "change_room", "room_id": "1", "uxtime": self.clock[0]},
                {"cmd_id": 2, "command": "create", "klass": "city2_room1_expand11_real", "room_id": "1", "uxtime": self.clock[0]},
            ],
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
        self.assertEqual(
            r_bk_done["city"]["room_state"]["bounds"]["size_x_2"],
            {"x": 29, "y": 0, "width": 11, "height": 11},
        )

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
            repo.upsert_object(
                pid, building_id, type_name="don_mariano_house", x=33, y=96, rotation=1,
            )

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

    def test_abba_rooms_coordinates_and_zone_road_objects_adaptation(self) -> None:
        import struct

        from megapolis_local_service.abba_adapter import (
            ROOMS_COORDINATES_ROOT_KEY_407,
            ROOMS_COORDINATES_ROOT_KEY_REV83782,
            _encode_abba2_dict,
            adapt_city_items_for_407,
            adapt_city_options_for_407,
            extract_global_configs_from_abba2,
        )

        # 1. Build a minimal synthetic rev-83782 ABBA v2 payload containing `10200 -> 10201 -> 10203 -> 10564`.
        strings = ["", "sqsocial", "prod"]
        pool = bytearray()
        offs: list[int] = []
        for s in strings:
            offs.append(len(pool))
            pool.extend(s.encode("utf-8") + b"\x00")
        offs_bytes = b"".join(struct.pack("<I", o) for o in offs)
        rk500_val = _encode_abba2_dict(
            [
                (1, struct.pack("<BB", 0x49, len(pool)) + bytes(pool)),
                (2, struct.pack("<BB", 0x49, len(offs_bytes)) + offs_bytes),
            ]
        )

        def _i32(v: int) -> bytes:
            return struct.pack("<Bi", 0x04, v)

        def _f32_bin(v: float) -> bytes:
            return struct.pack("<BBf", 0x49, 4, v)

        def _str(idx: int) -> bytes:
            return struct.pack("<BI", 0x08, idx)

        zone2_entry = _encode_abba2_dict(
            [
                (10568, _i32(2)),
                (10569, _i32(24)),
                (10570, _i32(49)),
                (10571, _f32_bin(-1.0)),
                (10572, _f32_bin(-0.5)),
                (11013, _i32(41)),
                (11014, _i32(41)),
                (11115, _i32(9)),
                (11116, _i32(9)),
            ]
        )
        room0_entry = _encode_abba2_dict([(10566, _i32(0)), (10567, zone2_entry)])
        rc_dict = _encode_abba2_dict([(10565, room0_entry)])
        env_dict = _encode_abba2_dict([(10204, _str(2)), (ROOMS_COORDINATES_ROOT_KEY_REV83782, rc_dict)])
        soc_dict = _encode_abba2_dict([(10202, _str(1)), (10203, env_dict)])
        gc_dict = _encode_abba2_dict([(10201, soc_dict)])
        root_dict = _encode_abba2_dict([(500, rk500_val), (10200, gc_dict)])
        raw_bin = b"abba" + struct.pack("<I", 2) + root_dict

        src_bin = Path(self.temp_dir.name) / "rc_raw.bin"
        dst1_bin = Path(self.temp_dir.name) / "rc_407.bin"
        dst2_bin = Path(self.temp_dir.name) / "rc_407_p2.bin"
        src_bin.write_bytes(raw_bin)

        rep1 = adapt_city_items_for_407(src_bin, dst1_bin)
        self.assertGreaterEqual(rep1["rooms_coordinates_keys_remapped"], 11)
        self.assertEqual(rep1["remapped_rooms_coordinates_counts"].get(f"{ROOMS_COORDINATES_ROOT_KEY_REV83782}->{ROOMS_COORDINATES_ROOT_KEY_407}"), 1)
        self.assertEqual(rep1["remapped_rooms_coordinates_counts"].get("11115->11125"), 1)
        self.assertEqual(rep1["remapped_rooms_coordinates_counts"].get("11116->11126"), 1)

        cfgs = extract_global_configs_from_abba2(dst1_bin, adapted_407=True)
        z2 = cfgs["rooms_coordinates"]["0"]["size_x_2"]
        self.assertEqual((z2["x0"], z2["y0"], z2["fx"], z2["fy"]), (24, 49, -1.0, -0.5))
        self.assertEqual((z2["max_x"], z2["default_x"], z2["default_y"]), (41, 9, 9))

        rep2 = adapt_city_items_for_407(dst1_bin, dst2_bin)
        self.assertEqual(rep2["rooms_coordinates_keys_remapped"], 0)

        # 2. `adapt_city_options_for_407` injects missing classic 4.07 `zone_road_objects` IDs idempotently.
        opt_src = Path(self.temp_dir.name) / "opt_zro_raw.yml"
        opt_dst1 = Path(self.temp_dir.name) / "opt_zro_407.yml"
        opt_dst2 = Path(self.temp_dir.name) / "opt_zro_407_p2.yml"
        opt_src.write_text(
            'roads:\n'
            '  "0":\n'
            '    zone_road_objects:\n'
            '      "1":\n'
            '        field_create_object_class: "city2_expand9_real"\n'
            '        objects:\n'
            '          - 100009 # road_junction_project_stage3\n'
            '      "8":\n'
            '        field_create_object_class: "city9_expand9_real"\n'
            '        objects:\n'
            '          - 100462 # tunnel_inlet_out_project_stage4\n'
            '      "9":\n'
            '        field_create_object_class: "city10_expand9_real"\n'
            '        objects:\n'
            '          - 100200 # bridge_leviathan_project_stage4\n'
            '  "1":\n'
            '    zone_road_objects:\n'
            '      "1":\n'
            '        field_create_object_class: "city2_room1_expand9_real"\n'
            '        objects:\n'
            '          - 110187\n'
            '      "2":\n'
            '        field_create_object_class: "city3_room1_expand9_real"\n'
            '        objects:\n'
            '          - 110386\n'
            '      "3":\n'
            '        field_create_object_class: "city4_room1_expand9_real"\n'
            '        objects:\n'
            '          - 110256\n',
            encoding="utf-8",
        )
        or1 = adapt_city_options_for_407(opt_src, opt_dst1)
        self.assertEqual(or1["zone_road_objects_restored"], 11)
        txt1 = opt_dst1.read_text(encoding="utf-8")
        for expected_id in ("11515", "72113", "10030040", "23204", "23212", "23208", "23200", "23220", "23216"):
            self.assertIn(f"- {expected_id} #", txt1)
        or2 = adapt_city_options_for_407(opt_dst1, opt_dst2)
        self.assertEqual(or2["zone_road_objects_restored"], 0)
        self.assertEqual(txt1, opt_dst2.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Standalone Room-1 Landmark Expectation Builder, Output Auditor & Regressions
# ---------------------------------------------------------------------------
def _load_preview_textures_plist(plist_path: Path) -> dict:
    import importlib.util

    tool_path = Path(__file__).resolve().parents[1] / "tools" / "preview_layout.py"
    spec = importlib.util.spec_from_file_location("_preview_layout_test_helper", tool_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.load_textures_plist(plist_path)


def _parse_abba2_for_room1_audit(bin_path: Path) -> tuple[dict[str, dict[int, list]], dict[int, list] | None]:
    import struct
    from megapolis_local_service.abba_adapter import (
        _locate_string_table,
        _read_count,
        _skip_abba2_value,
    )

    if not bin_path.is_file():
        raise ValueError(f"Missing ABBA2 file: {bin_path}")
    buf = bin_path.read_bytes()
    if len(buf) < 12 or buf[:4] != b"abba":
        raise ValueError(f"Invalid ABBA2 header: {bin_path}")
    ps, offs = _locate_string_table(buf)

    def gs(idx: int) -> str:
        st = ps + offs[idx]
        en = buf.find(b"\x00", st)
        return buf[st:en].decode("utf-8", "replace") if en != -1 else ""

    def dec(p0: int):
        tg = buf[p0]
        if tg == 0x08:
            return gs(struct.unpack_from("<I", buf, p0 + 1)[0]), p0 + 5
        if tg == 0x04:
            return struct.unpack_from("<i", buf, p0 + 1)[0], p0 + 5
        if tg == 0x01:
            return bool(buf[p0 + 1]), p0 + 2
        if (tg & 0x3F) == 0 and (tg & 0xC0) != 0:
            c0, pp = _read_count(buf, p0 + 1, tg & 0xC0)
            d: dict[int, list] = {}
            for _ in range(c0):
                kk = struct.unpack_from("<H", buf, pp)[0]
                pp += 2
                vv, pp = dec(pp)
                d.setdefault(kk, []).append(vv)
            return d, pp
        return None, _skip_abba2_value(buf, p0)

    pos = 12 if buf[8:12] == b"\x00\x00\x00\x00" else 8
    rc, pos = _read_count(buf, pos + 1, buf[pos] & 0xC0)
    objs: dict[str, dict[int, list]] = {}
    shared = None
    want = {
        6, 7, 11, 42, 43, 44, 46, 53, 58, 59, 65, 66, 69, 72, 73, 75, 76,
        81, 82, 83, 96, 97, 113, 121, 122, 616, 621, 626, 753, 10069,
        10070, 10436, 11133, 11151, 11152,
    }
    for _ in range(rc):
        rk = struct.unpack_from("<H", buf, pos)[0]
        pos += 2
        if rk == 60:
            tg = buf[pos]
            c0, pp = _read_count(buf, pos + 1, tg & 0xC0)
            dd: dict[int, list] = {}
            for _ in range(c0):
                kk = struct.unpack_from("<H", buf, pp)[0]
                pp += 2
                if kk in want:
                    vv, pp = dec(pp)
                    dd.setdefault(kk, []).append(vv)
                else:
                    pp = _skip_abba2_value(buf, pp)
            pos = pp
            if 58 in dd:
                objs[dd[58][0]] = dd
        elif rk == 620:
            shared, pos = dec(pos)
        else:
            pos = _skip_abba2_value(buf, pos)
    if not objs:
        raise ValueError(f"Empty object table in {bin_path}")
    return objs, shared


def _build_independent_room1_expectations(
    raw_items_path: Path,
    raw_hierarchy_path: Path,
    raw_drawings_path: Path,
) -> dict:
    """Build expected Room-1 fixed landmark set strictly from read-only inputs
    (union of raw Room-1 object definitions, `room_zone_unlocks.room_1`, and
    `drawing.auto_build_place_room_1`, without deriving expectations from adapted
    `*_back` or adapter output lists)."""
    import re

    raw_objs, _ = _parse_abba2_for_room1_audit(raw_items_path)
    if not raw_hierarchy_path.is_file() or not raw_drawings_path.is_file():
        raise ValueError("Missing raw hierarchy or drawings YAML")
    h_txt = raw_hierarchy_path.read_text(encoding="utf-8", errors="replace")
    d_txt = raw_drawings_path.read_text(encoding="utf-8", errors="replace")
    if "drawing:" not in d_txt:
        raise ValueError("raw drawings YAML missing 'drawing:' section")

    def rooms_of(dd: dict[int, list]) -> list[int]:
        return [v for sub in dd.get(10070, ()) if isinstance(sub, dict) for v in sub.get(10071, ()) if isinstance(v, int)]

    def targets_of(dd: dict[int, list]) -> list[str]:
        return [s for sub in dd.get(6, ()) if isinstance(sub, dict) for s in sub.get(8, ()) if isinstance(s, str)]

    def mats_of(dd: dict[int, list]) -> list[str]:
        out = [s for sub in dd.get(11, ()) if isinstance(sub, dict) for s in sub.get(12, ()) if isinstance(s, str)]
        for sub in dd.get(53, ()):
            if isinstance(sub, dict):
                for c52 in sub.get(52, ()):
                    if isinstance(c52, dict):
                        out.extend(s for s in c52.get(50, ()) if isinstance(s, str))
        return out

    def is_modern_mat(m: str) -> bool:
        return (
            m in {"blueprint", "rebar", "concrete_truck"}
            or m.startswith(("token_", "craft_", "trade_center_"))
            or m.endswith("_craft")
        )

    src_bin_places: set[str] = set()
    for nm, dd in raw_objs.items():
        rm = rooms_of(dd)
        sc = (dd.get(59) or [""])[0]
        tgts = targets_of(dd)
        in_r1_only = 1 in rm and 0 not in rm
        tgt_r1_only = any(1 in rooms_of(raw_objs.get(t, {})) and 0 not in rooms_of(raw_objs.get(t, {})) for t in tgts)
        if (in_r1_only or tgt_r1_only) and (
            sc in {"auto_creatable_building_place", "building_place", "restart_event_building_place"} or tgts
        ):
            src_bin_places.add(nm)

    src_abp_active: set[str] = set()
    src_abp_commented: set[str] = set()
    in_d, sub = False, ""
    for ln in d_txt.splitlines():
        if ln.startswith("drawing:"):
            in_d, sub = True, ""
            continue
        if in_d and ln and not ln[0].isspace() and not ln.startswith("#") and ":" in ln:
            break
        if in_d:
            if ln.startswith("  ") and not ln.startswith("    ") and ":" in ln and not ln.lstrip().startswith("#"):
                sub = ln.split("#", 1)[0].strip().rstrip(":")
            elif sub == "auto_build_place_room_1":
                s = ln.strip()
                if s.startswith("- "):
                    v = s[2:].split("#", 1)[0].strip().strip('"').strip("'").split(":", 1)[0].strip()
                    if v:
                        src_abp_active.add(v)
                elif re.match(r"^#\s*-\s*", s):
                    v = re.sub(r"^#\s*-\s*", "", s).split("#", 1)[0].strip().strip('"').strip("'").split(":", 1)[0].strip()
                    if v:
                        src_abp_commented.add(v)

    src_zone_unlocks: set[str] = set()
    in_zu, in_r1 = False, False
    for ln in h_txt.splitlines():
        if ln and not ln[0].isspace() and not ln.startswith("#") and ":" in ln:
            in_zu = ln.split(":", 1)[0].strip() == "room_zone_unlocks"
            in_r1 = False
            continue
        if in_zu:
            if ln.startswith("  ") and not ln.startswith("    ") and ":" in ln and not ln.lstrip().startswith("#"):
                in_r1 = ln.strip().split(":", 1)[0].strip() == "room_1"
            elif in_r1 and "build_place_class:" in ln and not ln.lstrip().startswith("#"):
                v = ln.split("build_place_class:", 1)[1].split("#", 1)[0].strip().strip('"').strip("'")
                if v:
                    src_zone_unlocks.add(v)

    union_raw = sorted(src_bin_places | src_abp_active | src_abp_commented | src_zone_unlocks)
    expected: dict[str, dict] = {}
    excluded: dict[str, dict] = {}
    unresolved: dict[str, dict] = {}

    canonical_from_alias: set[str] = set()
    for item in union_raw:
        if item.endswith("_project_place") and item not in raw_objs:
            cand_place = item[: -len("_project_place")] + "_place"
            excluded[item] = {"category": "zone_unlock_project_alias", "maps_to": cand_place}
            if cand_place in raw_objs:
                canonical_from_alias.add(cand_place)
            else:
                unresolved[item] = {"reason": "zone_unlock_alias_target_missing_in_raw_bin", "maps_to": cand_place}

    all_place_candidates = sorted((set(union_raw) - set(excluded)) | canonical_from_alias)
    for item in all_place_candidates:
        if item.endswith("_back"):
            base_pl = item[:-5] + "_place"
            if base_pl in raw_objs:
                excluded[item] = {"category": "companion_back_decor", "landmark": base_pl}
                continue
        dd = raw_objs.get(item)
        if dd is None:
            if item in src_abp_active:
                excluded[item] = {"category": "single_sided_missing_in_raw_bin_must_drop"}
            else:
                unresolved[item] = {"reason": "commented_only_missing_in_raw_bin"}
            continue
        sc = (dd.get(59) or [""])[0]
        if sc == "moutain_decor_base":
            excluded[item] = {"category": "passive_ambient_decor"}
            continue
        raw_tgts = targets_of(dd)
        base = item[:-6] if item.endswith("_place") else item
        if (
            item.startswith("mining_road")
            and raw_tgts
            and raw_tgts[0].endswith("_project_buildsite")
            and f"{base}_buildsite" not in raw_objs
        ):
            excluded[item] = {"category": "post_2020_road_shell_disabled", "raw_target": raw_tgts[0]}
            continue

        is_classic_rewired = False
        if (
            sc == "auto_creatable_building_place"
            and raw_tgts
            and raw_tgts[0].endswith("_project_buildsite")
            and any(is_modern_mat(m) for m in mats_of(raw_objs.get(raw_tgts[0], {})))
            and f"{base}_buildsite" in raw_objs
        ):
            exp_targets = [f"{base}_buildsite"]
            is_classic_rewired = True
        else:
            exp_targets = list(raw_tgts)

        exp_stages: list[str] = []
        seen_s: set[str] = set()
        q = list(exp_targets)
        while q:
            cur = q.pop(0)
            if cur in seen_s or cur not in raw_objs:
                continue
            seen_s.add(cur)
            exp_stages.append(cur)
            nxt = (raw_objs[cur].get(69) or [""])[0]
            if nxt and nxt in raw_objs and "_project_" not in nxt:
                q.append(nxt)
        if is_classic_rewired:
            for suf in ("stage1", "stage2", "stage3", "stage4", "stage5", "stage6", "stage7", "buildsite_real"):
                sn = f"{base}_{suf}"
                if sn in raw_objs and sn not in seen_s:
                    seen_s.add(sn)
                    exp_stages.append(sn)
            if base in raw_objs and base not in seen_s:
                seen_s.add(base)
                exp_stages.append(base)

        raw_reqs = [s for sub in dd.get(76, ()) if isinstance(sub, dict) for s in sub.get(77, ()) if isinstance(s, str)]
        back_nm = f"{base}_back" if f"{base}_back" in raw_objs else None
        expected[item] = {
            "place": item,
            "base": base,
            "raw_superclass": sc,
            "is_classic_rewired": is_classic_rewired,
            "expected_targets": exp_targets,
            "expected_stages": exp_stages,
            "expected_back": back_nm,
            "raw_reqs": raw_reqs,
        }

    if not expected:
        raise ValueError("Expected Room-1 landmark set is empty")
    return {
        "expected": expected,
        "excluded": excluded,
        "unresolved": unresolved,
        "zone_unlock_raw": sorted(src_zone_unlocks),
    }


def _audit_room1_outputs_independently(
    expectations: dict,
    adapted_items_path: Path,
    adapted_hierarchy_path: Path,
    textures_plist_path: Path,
    asset_dir: Path,
    *,
    allowed_cpp_classes: set[str] | None = None,
    room1_earth_overlays: dict[str, dict[str, set[str]]] | None = None,
) -> dict:
    """Independently audit adapted 4.07 items, hierarchy/drawings, and real sprite index."""
    import re
    from collections import Counter
    from megapolis_local_service.abba_adapter import (
        DISABLED_PLACE_LEVEL,
        DISABLED_PLACE_ROOM_ID,
        ROOM1_CLASSIC_OPEN_LEVEL,
    )

    if not expectations or not expectations.get("expected"):
        raise ValueError("Expectations cannot be empty")
    objs, shared = _parse_abba2_for_room1_audit(adapted_items_path)
    if not adapted_hierarchy_path.is_file():
        raise ValueError(f"Missing adapted hierarchy: {adapted_hierarchy_path}")
    plist = _load_preview_textures_plist(textures_plist_path)
    if not plist:
        raise ValueError(f"Empty textures plist: {textures_plist_path}")

    h_txt = adapted_hierarchy_path.read_text(encoding="utf-8", errors="replace")
    if "drawing:" not in h_txt or "hierarchy:" not in h_txt:
        raise ValueError("Adapted hierarchy missing 'hierarchy:' or 'drawing:' section")
    lines = h_txt.splitlines()

    abp_r1_list: list[str] = []
    passive_set: set[str] = set()
    has_no_ff: set[str] = set()
    has_anim: set[str] = set()
    sqf_tex: set[str] = set()
    co_blocks: dict[str, list[str]] = {}
    co_key_counts: Counter[str] = Counter()
    co_anchors: dict[str, tuple[str, int, list[str]]] = {}
    custom_build_icons: dict[str, str] = {}
    zone_unlocks_r1: list[str] = []

    best_parent: dict[str, tuple[int, int, str]] = {}
    surrogates: set[str] = set()
    h_order = 0
    h_cls_re = re.compile(r"^  ([\w.-]+):")
    h_ent_re = re.compile(
        r"""^[ \t]+-[ \t]+(?P<q>["']?)(?P<n>[\w.-]+)[ \t]*(?::[ \t]*(?P<b>\d+)[ \t]*)?(?P=q)[ \t]*(?:#.*)?$"""
    )

    sec, sub, in_r1_zu = "", "", False
    i, n = 0, len(lines)
    while i < n:
        ln = lines[i]
        if ln and not ln[0].isspace() and not ln.startswith("#") and ":" in ln:
            sec = ln.split(":", 1)[0].strip()
            sub = ""
            in_r1_zu = False
            i += 1
            continue
        if sec == "room_zone_unlocks":
            if ln.startswith("  ") and not ln.startswith("    ") and ":" in ln and not ln.lstrip().startswith("#"):
                in_r1_zu = ln.strip().split(":", 1)[0].strip() == "room_1"
            elif in_r1_zu and "build_place_class:" in ln and not ln.lstrip().startswith("#"):
                zone_unlocks_r1.append(
                    ln.split("build_place_class:", 1)[1].split("#", 1)[0].strip().strip('"').strip("'")
                )
        elif sec == "hierarchy":
            mc = h_cls_re.match(ln)
            if mc:
                sub = mc.group(1)
            elif sub:
                me = h_ent_re.match(ln)
                if me:
                    nm = me.group("n")
                    b_num = int(me.group("b")) if me.group("b") else 0
                    if b_num <= 22480:
                        if sub == "surrogate":
                            surrogates.add(nm)
                        else:
                            h_order += 1
                            prev = best_parent.get(nm)
                            if prev is None or (b_num, h_order) >= (prev[0], prev[1]):
                                best_parent[nm] = (b_num, h_order, sub)
        elif sec == "drawing":
            if (
                ln.startswith("  ")
                and not ln.startswith("    ")
                and ":" in ln
                and not ln.lstrip().startswith("#")
                and not ln.lstrip().startswith("-")
            ):
                sub = ln.split("#", 1)[0].strip().rstrip(":")
            elif sub == "auto_build_place_room_1" and ln.lstrip().startswith("- "):
                v = ln.lstrip()[2:].split("#", 1)[0].strip().strip('"').strip("'").split(":", 1)[0].strip()
                if v:
                    abp_r1_list.append(v)
            elif sub in {"passive", "has_no_first_frame", "has_animation", "sqf_texture"} and ln.lstrip().startswith("- "):
                v = ln.lstrip()[2:].split("#", 1)[0].strip().strip('"').strip("'").split(":", 1)[0].strip()
                if v:
                    {
                        "passive": passive_set,
                        "has_no_first_frame": has_no_ff,
                        "has_animation": has_anim,
                        "sqf_texture": sqf_tex,
                    }[sub].add(v)
            elif (
                sub == "custom_build_icons"
                and ln.startswith("    ")
                and not ln.startswith("      ")
                and ":" in ln
                and not ln.lstrip().startswith("#")
            ):
                ck, cv = ln.strip().split(":", 1)
                custom_build_icons[ck.strip()] = cv.split("#", 1)[0].strip().strip('"').strip("'")
            elif (
                sub == "complex_objects"
                and ln.startswith("    ")
                and not ln.startswith("      ")
                and ":" in ln
                and not ln.lstrip().startswith("#")
            ):
                ck = ln.strip().split(":", 1)[0].strip()
                co_key_counts[ck] += 1
                end_i = i + 1
                while end_i < n:
                    el = lines[end_i]
                    if el and not el.lstrip().startswith("#") and not el.startswith("      "):
                        break
                    end_i += 1
                blk = lines[i:end_i]
                co_blocks[ck] = blk
                for bi, bl in enumerate(blk):
                    if bl.lstrip().startswith("#"):
                        continue
                    ma = re.search(r"(?:^|\s)&([A-Za-z0-9_]+)(?:\s|$)", bl.split("#", 1)[0])
                    if ma:
                        anc_nm = ma.group(1)
                        anc_ind = len(bl) - len(bl.lstrip())
                        se = bi + 1
                        while se < len(blk):
                            sbl = blk[se]
                            if sbl.strip() and not sbl.lstrip().startswith("#") and (len(sbl) - len(sbl.lstrip())) <= anc_ind:
                                break
                            se += 1
                        co_anchors[anc_nm] = (ck, anc_ind, blk[bi:se])
                i = end_i
                continue
        i += 1

    abp_r1_counts = Counter(abp_r1_list)
    abp_r1_set = set(abp_r1_list)
    eff_parent = {k: v[2] for k, v in best_parent.items()}

    def has_factory(obj_nm: str, sc: str) -> bool:
        if allowed_cpp_classes is None:
            return True
        if obj_nm in eff_parent:
            return eff_parent[obj_nm] in allowed_cpp_classes
        if obj_nm in allowed_cpp_classes or sc in allowed_cpp_classes:
            return True
        if sc in eff_parent:
            return eff_parent[sc] in allowed_cpp_classes
        return False

    def resolve_co(blk_lines: list[str], seen_anc: set[str] | None = None) -> dict:
        if seen_anc is None:
            seen_anc = set()
        texs, anims, unres, res_al = [], [], [], []
        selectable = False
        mode, mode_ind, cur_not_sel, cur_tex = "", 0, False, []
        for bl in blk_lines:
            rs = bl.split("#", 1)[0]
            if not rs.strip():
                continue
            ind = len(rs) - len(rs.lstrip())
            s = rs.strip()
            mal = re.match(r"<<:\s*\*([A-Za-z0-9_]+)", s)
            if mal:
                anc = mal.group(1)
                if anc not in co_anchors:
                    unres.append(anc)
                elif anc not in seen_anc:
                    res_al.append((anc, co_anchors[anc][0]))
                    sub_r = resolve_co(co_anchors[anc][2][1:], seen_anc | {anc})
                    texs.extend(sub_r["textures"])
                    anims.extend(sub_r["anims"])
                    unres.extend(sub_r["unresolved_aliases"])
                    res_al.extend(sub_r["resolved_aliases"])
                    if sub_r["selectable"]:
                        selectable = True
                continue
            if ind == 8 and s.startswith("- ") and s.endswith(":"):
                if cur_tex and not cur_not_sel and any(t != "no_img" for t in cur_tex):
                    selectable = True
                cur_not_sel, cur_tex, mode = False, [], ""
                continue
            if "not_selectable" in s and "true" in s.lower():
                cur_not_sel = True
            if mode and ind <= mode_ind:
                mode = ""
            if s.startswith("stage_textures:"):
                mode, mode_ind = "st", ind
                continue
            if s.startswith("use_custom_animation:"):
                mode, mode_ind = "an", ind
                continue
            if mode and s.startswith("- "):
                v = s[2:].strip().strip('"').strip("'")
                if v:
                    if mode == "st":
                        texs.append(v)
                        cur_tex.append(v)
                    else:
                        anims.append(v)
        if cur_tex and not cur_not_sel and any(t != "no_img" for t in cur_tex):
            selectable = True
        return {
            "textures": texs,
            "anims": anims,
            "unresolved_aliases": unres,
            "resolved_aliases": res_al,
            "selectable": selectable,
        }

    def sprite_exists(tex: str, *, is_flat: bool) -> bool:
        if tex == "no_img":
            return True
        cands = [f"{tex}_v1", tex, f"{tex}_1_v1", f"{tex}_0_1"] if is_flat else [tex, f"{tex}_v1"]
        for c in cands:
            if c in plist and any(
                (asset_dir / f"{c}{ext}").is_file()
                for ext in ("@2x.png", ".png", "@2x.jpg", ".jpg", ".sqf", "@2x.sqf", ".plist", ".png4")
            ):
                return True
        return any(
            (asset_dir / f"{tex}{ext}").is_file()
            for ext in (".sqf", "@2x.sqf", "_d_animation.plist", "_0_1_animation.plist")
        )

    def anim_exists(an: str) -> bool:
        in_p = any(k in plist for k in (f"{an}_d_animation", f"/{an}_d_animation", an))
        in_f = any(
            (asset_dir / f"{an}{ext}").is_file()
            for ext in ("_d_animation.plist", "_d_animation.png4", "_0_1_animation.plist", "_animation.plist", ".plist", ".sqf")
        )
        return in_p and in_f

    def rooms_of(dd: dict[int, list]) -> list[int]:
        return [v for sub in dd.get(10070, ()) if isinstance(sub, dict) for v in sub.get(10071, ()) if isinstance(v, int)]

    def targets_of(dd: dict[int, list]) -> list[str]:
        return [s for sub in dd.get(6, ()) if isinstance(sub, dict) for s in sub.get(8, ()) if isinstance(s, str)]

    def hides_of(dd: dict[int, list]) -> list[str]:
        return [
            s for sub in dd.get(753, ()) if isinstance(sub, dict)
            for c754 in sub.get(754, ()) if isinstance(c754, dict)
            for s in c754.get(755, ()) if isinstance(s, str)
        ]

    def reqs_of(dd: dict[int, list]) -> list[str]:
        r75 = [s for sub in dd.get(75, ()) if isinstance(sub, dict) for s in sub.get(76, ()) if isinstance(s, str)]
        r626 = [
            s for sub in dd.get(626, ()) if isinstance(sub, dict)
            for c627 in sub.get(627, ()) if isinstance(c627, dict)
            for s in c627.get(629, ()) if isinstance(s, str)
        ]
        return r75 + r626

    rules_list = shared[621][0][620] if (shared and 621 in shared) else []

    def create_rule_level(dd: dict[int, list]) -> int | None:
        containers = []
        g = (dd.get(621) or [0])[0]
        if g and 1 <= g <= len(rules_list):
            for r620 in rules_list[g - 1].get(620, ()):
                for r621 in r620.get(621, ()):
                    containers.extend(r621.get(616, ()))
        containers.extend(dd.get(616, ()))
        for c616 in containers:
            if not isinstance(c616, dict):
                continue
            for act in c616.get(617, ()):
                if isinstance(act, dict) and act.get(618) == ["create"]:
                    for c619 in act.get(619, ()):
                        for d606 in c619.get(606, ()):
                            for d610 in d606.get(610, ()):
                                for it in d610.get(611, ()):
                                    if it.get(609) == ["level"]:
                                        for d612 in it.get(612, ()):
                                            for d613 in d612.get(613, ()):
                                                v = (d613.get(615) or [None])[0]
                                                if v is not None:
                                                    return -int(v)
        return None

    failures: list[dict[str, str]] = []
    pending_unlocks: list[dict] = []

    def fail(obj: str, stage: str, reason: str, detail: str = "") -> None:
        failures.append({"object": obj, "stage": stage, "reason": reason, "detail": detail})

    for zu in zone_unlocks_r1:
        if "_project_" in zu:
            fail(zu, "entrypoint", "zone_unlock_retains_project_alias", zu)

    for nm, cnt in sorted(abp_r1_counts.items()):
        if cnt > 1:
            fail(nm, "entrypoint", "duplicate_auto_build_place_entry", f"count={cnt}")

    for nm, cnt in sorted(co_key_counts.items()):
        if cnt > 1 and any(nm.startswith(exp["base"]) for exp in expectations["expected"].values()):
            fail(nm, "drawing", "duplicate_complex_object_key", f"count={cnt}")

    for nm in sorted(abp_r1_set):
        if nm not in objs:
            fail(nm, "entrypoint", "dangling_auto_build_place_missing_in_bin", nm)

    for place_nm, exp in sorted(expectations["expected"].items()):
        back_nm = exp["expected_back"]
        p_dd = objs.get(place_nm)
        if p_dd is None:
            fail(place_nm, "entrypoint", "missing_object_in_bin")
            continue
        if place_nm not in abp_r1_set:
            fail(place_nm, "entrypoint", "missing_from_auto_build_place_room_1")
        if back_nm and back_nm not in abp_r1_set:
            fail(back_nm, "entrypoint", "missing_back_from_auto_build_place_room_1")

        p_sc = (p_dd.get(59) or [""])[0]
        p_lv = int((p_dd.get(46) or [1])[0])
        p_rooms = rooms_of(p_dd)
        if p_lv >= DISABLED_PLACE_LEVEL or DISABLED_PLACE_ROOM_ID in p_rooms:
            fail(place_nm, "entrypoint", "expected_landmark_disabled", f"lv={p_lv},rooms={p_rooms}")
            continue

        if place_nm in surrogates or p_sc in surrogates:
            fail(place_nm, "interactivity", "trapped_in_surrogate")
        if p_sc in {"building_place", "restart_event_building_place"} and place_nm in passive_set:
            fail(place_nm, "interactivity", "clickable_place_in_passive")
        if not has_factory(place_nm, p_sc):
            fail(place_nm, "creation", "unresolved_407_cpp_factory", p_sc)

        actual_tgts = targets_of(p_dd)
        if p_sc == "auto_creatable_building_place":
            if len(actual_tgts) != 1:
                fail(place_nm, "creation", "invalid_auto_place_target_count", str(actual_tgts))
            if (p_dd.get(10436) or [0])[0] != 1:
                fail(place_nm, "creation", "missing_and_require_mode_10436")
        if actual_tgts != exp["expected_targets"]:
            fail(place_nm, "creation", "target_mismatch", f"got={actual_tgts},expected={exp['expected_targets']}")
        if exp["is_classic_rewired"] and p_lv > ROOM1_CLASSIC_OPEN_LEVEL:
            fail(place_nm, "creation", "level_exceeds_room1_open_level", str(p_lv))

        p_reqs = reqs_of(p_dd)
        if any("_project_" in r for r in p_reqs):
            fail(place_nm, "creation", "place_requires_project_stage", str(p_reqs))
        elif p_reqs and all(r.endswith("_unlock") and r != "mining_unlock" for r in p_reqs):
            pending_unlocks.append({"place": place_nm, "unlock_tokens": sorted(set(p_reqs))})

        def check_obj_drawing(onm: str, odd: dict[int, list], *, need_selectable: bool) -> bool:
            if onm in co_blocks:
                co = resolve_co(co_blocks[onm][1:])
                if co["unresolved_aliases"]:
                    fail(onm, "drawing", "unresolved_yaml_alias", str(co["unresolved_aliases"]))
                    return False
                real_t = [t for t in co["textures"] if t != "no_img"]
                if not real_t:
                    fail(onm, "drawing", "empty_complex_stage_textures")
                    return False
                bad_t = [t for t in real_t if not sprite_exists(t, is_flat=False)]
                if bad_t:
                    fail(onm, "drawing", "unresolved_stage_texture", str(bad_t))
                    return False
                bad_a = [a for a in co["anims"] if not anim_exists(a)]
                if bad_a:
                    fail(onm, "drawing", "unresolved_custom_animation", str(bad_a))
                    return False
                if need_selectable and not co["selectable"]:
                    fail(onm, "interactivity", "no_selectable_subitem_hitbox")
                    return False
                return True
            flat_img = (odd.get(44) or [""])[0]
            if not flat_img or not sprite_exists(flat_img, is_flat=True):
                return False
            if onm in has_no_ff or onm in sqf_tex or onm in has_anim:
                has_any_anim_asset = any(
                    (asset_dir / f"{flat_img}{ext}").is_file()
                    for ext in (".sqf", "@2x.sqf", "_0_1_animation.plist", "_0_2_animation.plist", "_d_animation.plist")
                )
                if not has_any_anim_asset:
                    fail(onm, "drawing", "no_first_frame_missing_animation", flat_img)
                    return False
            return True

        p_has_draw = check_obj_drawing(
            place_nm, p_dd, need_selectable=(p_sc in {"building_place", "restart_event_building_place"})
        )
        b_has_draw = False
        if back_nm and back_nm in objs:
            b_dd = objs[back_nm]
            if back_nm in surrogates:
                fail(back_nm, "interactivity", "trapped_in_surrogate")
            b_has_draw = (back_nm in abp_r1_set) and check_obj_drawing(back_nm, b_dd, need_selectable=False)
            hides = hides_of(b_dd)
            missing_h = [st for st in exp["expected_stages"] if not st.endswith("_real") and st not in hides]
            if not hides or any("_project_" in h for h in hides) or missing_h:
                fail(back_nm, "decor_hide", "incomplete_back_hide_if", f"missing={missing_h},hides={hides}")

        if not p_has_draw:
            if p_sc in {"building_place", "restart_event_building_place"}:
                fail(place_nm, "drawing", "missing_clickable_place_drawing")
            elif not b_has_draw:
                fail(place_nm, "drawing", "missing_pre_spawn_place_and_back_drawing")

        if p_sc in {"building_place", "restart_event_building_place"}:
            buyable = [
                t for t in actual_tgts
                if t in objs and (objs[t].get(82) or [False])[0] and (objs[t].get(10069) or [False])[0]
            ]
            if not buyable:
                fail(place_nm, "interactivity", "clickable_target_not_buyable", str(actual_tgts))

        def qtags_of(odd: dict[int, list]) -> set[str]:
            return {
                s
                for sub in odd.get(72, ())
                if isinstance(sub, dict)
                for s in sub.get(73, ())
                if isinstance(s, str)
            }

        active_landmark_overlays: list[tuple[str, set[str], set[str]]] = []
        if room1_earth_overlays:
            probe_objs = [objs[n] for n in ([back_nm] if back_nm else []) + list(exp["expected_stages"]) if n in objs]
            union_qtags = set().union(*(qtags_of(od) for od in probe_objs)) if probe_objs else set()
            for ov_name, ov_spec in sorted(room1_earth_overlays.items()):
                ov_qtags = set(ov_spec.get("qtags") or ())
                ov_variants = set(ov_spec.get("variants") or ())
                if ov_qtags and (union_qtags & ov_qtags):
                    active_landmark_overlays.append((ov_name, ov_qtags, ov_variants))

        for st_nm in exp["expected_stages"]:
            s_dd = objs.get(st_nm)
            if s_dd is None:
                fail(st_nm, "creation", "missing_stage_in_bin")
                continue
            s_sc = (s_dd.get(59) or [""])[0]
            s_lv = int((s_dd.get(46) or [1])[0])
            if st_nm in surrogates or s_sc in surrogates:
                fail(st_nm, "interactivity", "trapped_in_surrogate")
            if not has_factory(st_nm, s_sc):
                fail(st_nm, "creation", "unresolved_407_cpp_factory", s_sc)
            if exp["is_classic_rewired"] and s_lv > ROOM1_CLASSIC_OPEN_LEVEL:
                fail(st_nm, "creation", "level_exceeds_room1_open_level", str(s_lv))
            cr_lv = create_rule_level(s_dd)
            if cr_lv is not None and cr_lv > s_lv:
                fail(st_nm, "creation", "create_action_level_conflict", f"obj_lv={s_lv},rule_lv={cr_lv}")
            qlock = (s_dd.get(121) or [0])[0]
            if isinstance(qlock, int) and qlock != 0:
                fail(st_nm, "interactivity", "locked_by_quest_key_121", str(qlock))
            for ov_name, ov_qtags, ov_variants in active_landmark_overlays:
                st_qtags = qtags_of(s_dd)
                if not (st_qtags & ov_qtags):
                    fail(st_nm, "earth_overlay", "missing_overlay_qtag", f"overlay={ov_name},need_any={sorted(ov_qtags)}")
                st_prog = str((s_dd.get(113) or [""])[0])
                if ov_variants and st_prog not in ov_variants:
                    fail(st_nm, "earth_overlay", "invalid_overlay_progress", f"overlay={ov_name},progress={st_prog}")

            if not check_obj_drawing(st_nm, s_dd, need_selectable=True):
                if st_nm not in co_blocks:
                    fail(st_nm, "drawing", "missing_stage_drawing", f"icon_only={custom_build_icons.get(st_nm)}")
            elif st_nm in co_blocks:
                co = resolve_co(co_blocks[st_nm][1:])
                real_t = [t for t in co["textures"] if t != "no_img"]
                first_t = real_t[0] if real_t else ""
                m_want = re.search(r"_(buildsite|stage\d+)(?:_real)?$", st_nm)
                want_tok = m_want.group(1) if m_want else "completed"
                m_got = re.search(r"_(place|buildsite|stage\d+)(?:_|$)", first_t)
                got_tok = m_got.group(1) if m_got else "completed"
                if want_tok == "buildsite" and got_tok in {"place", "completed"}:
                    fail(st_nm, "stage_binding", "stage_texture_mismatch", f"want={want_tok},got_tex={first_t}")
                elif want_tok == "completed" and got_tok in {"place", "buildsite"}:
                    fail(st_nm, "stage_binding", "stage_texture_mismatch", f"want={want_tok},got_tex={first_t}")
                elif want_tok.startswith("stage") and got_tok in {"place", "buildsite"}:
                    fail(st_nm, "stage_binding", "stage_texture_mismatch", f"want={want_tok},got_tex={first_t}")

    return {
        "expected_count": len(expectations["expected"]),
        "failures": failures,
        "pending_unlocks": pending_unlocks,
        "objs": objs,
        "shared": shared,
        "co_blocks": co_blocks,
        "custom_build_icons": custom_build_icons,
        "has_no_ff": has_no_ff,
        "has_anim": has_anim,
        "sqf_tex": sqf_tex,
    }


def _build_minimal_room1_synthetic_fixture(base_dir: Path) -> dict[str, Path]:
    """Minimal standalone Room-1 synthetic fixture (zero local data dependency):
      1) `bridge_kutang`: classic Room-1 bridge hijacked by `bridge_kutang_project_buildsite`,
         explicitly declaring registration, stage references, shared `root[620]` create rule,
         and allowed map textures (while `bridge_kutang_buildsite_icon` is UI-only).
      2) `water_well2`: positive control with pure-logical-trigger `water_well2_place`
         (indirectly drawn pre-spawn by `water_well2_back`) and shared YAML alias drawings
         (`<<: *water_well1_buildsite_complex`, `<<: *water_well1_stage1_complex`).
      3) `solar_panel_demo`: clickable Room-1 `building_place` positive control using flat sprites.
    """
    import struct
    import zlib
    from megapolis_local_service.abba_adapter import _encode_abba2_dict

    raw_dir = base_dir / "raw_inputs"
    asset_dir = base_dir / "assets_iCity"
    raw_dir.mkdir(parents=True, exist_ok=True)
    asset_dir.mkdir(parents=True, exist_ok=True)

    def make_tiny_png(w: int = 32, h: int = 32) -> bytes:
        def chunk(tag: bytes, data: bytes) -> bytes:
            return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

        rows = b"".join(b"\x00" + (b"\x80\x80\x80\xff" * w) for _ in range(h))
        return (
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows))
            + chunk(b"IEND", b"")
        )

    def build_abba3_plist(entries: dict[str, tuple[tuple[int, int], tuple[int, int]]]) -> bytes:
        out = bytearray(b"abba\x03\x00\x00\x00")
        for name, (anc, sz) in entries.items():
            nb = name.encode("utf-8") + b"\x00"
            rec = bytearray([0x40, 3])
            rec += struct.pack("<HB", 12, 0x47) + bytes([len(nb)]) + nb
            rec += struct.pack("<HBBii", 19, 0x49, 8, anc[0], anc[1])
            rec += struct.pack("<HBBii", 20, 0x49, 8, sz[0], sz[1])
            out += struct.pack("<H", len(rec)) + rec
        if len(out) % 8192 == 0:
            out += b"\x00"
        return bytes(out)

    strings = [
        "",
        "bridge_kutang_place",
        "auto_creatable_building_place",
        "bridge_kutang_project_buildsite",
        "bridge_kutang_project_stage1",
        "bridge_kutang_buildsite",
        "bridge_kutang",
        "railroad_bridge_object_base",
        "bridge_kutang_back",
        "moutain_decor_base",
        "token_industrial1",
        "steel_girder",
        "buildsite_terrain_base",
        "materials",
        "create",
        "level",
        "coins",
        "min_quantity",
        "-45",
        "-110000",
        "water_well2_place",
        "water_well2_project_buildsite",
        "water_well2_buildsite",
        "water_well2_stage1",
        "water_well1_buildsite",
        "water_well1_stage1",
        "water_well2_back",
        "productivity_station_base",
        "solar_panel_demo_place",
        "building_place",
        "solar_panel_demo_buildsite",
        "solar_panel_demo_stage1",
        "power_base",
        "buildsite",
    ]
    s_idx = {s: i for i, s in enumerate(strings)}
    pool = bytearray()
    offs: list[int] = []
    for s in strings:
        offs.append(len(pool))
        pool += s.encode("utf-8") + b"\x00"

    def es(val: str) -> bytes:
        return struct.pack("<BI", 0x08, s_idx[val])

    def ei(val: int) -> bytes:
        return struct.pack("<Bi", 0x04, val)

    def eb(val: bool) -> bytes:
        return struct.pack("<BB", 0x01, 1 if val else 0)

    def erooms(r_list: list[int]) -> bytes:
        return _encode_abba2_dict([(10071, ei(r)) for r in r_list])

    def emats_raw(mat_pairs: list[tuple[str, int]]) -> list[tuple[int, bytes]]:
        return [
            (11, _encode_abba2_dict([(12, es(m)) for m, _ in mat_pairs])),
            (53, _encode_abba2_dict([(52, _encode_abba2_dict([(50, es(m)), (51, ei(q))])) for m, q in mat_pairs])),
        ]

    def eqtags_raw(tags: list[str]) -> bytes:
        return _encode_abba2_dict([(74, es(t)) for t in tags])

    def ehide_raw(targets: list[str]) -> bytes:
        return _encode_abba2_dict([(754, _encode_abba2_dict([(755, es(t)) for t in targets]))])

    create_items = _encode_abba2_dict([
        (611, _encode_abba2_dict([(609, es("level")), (612, _encode_abba2_dict([(613, _encode_abba2_dict([(614, es("min_quantity")), (615, es("-45"))]))]))])),
        (611, _encode_abba2_dict([(609, es("coins")), (612, _encode_abba2_dict([(613, _encode_abba2_dict([(614, es("min_quantity")), (615, es("-110000"))]))]))])),
    ])
    rule1 = _encode_abba2_dict([
        (620, _encode_abba2_dict([
            (621, _encode_abba2_dict([
                (616, _encode_abba2_dict([
                    (617, _encode_abba2_dict([
                        (618, es("create")),
                        (619, _encode_abba2_dict([(606, _encode_abba2_dict([(610, create_items)]))])),
                    ])),
                ])),
            ])),
        ])),
    ])
    rk620 = _encode_abba2_dict([(621, _encode_abba2_dict([(620, rule1)]))])
    rk500 = _encode_abba2_dict([
        (1, b"\x82" + struct.pack("<H", len(pool)) + bytes(pool)),
        (2, b"\x44" + bytes([len(offs)]) + struct.pack(f"<{len(offs)}I", *offs)),
    ])

    objs = [
        _encode_abba2_dict([(58, es("steel_girder")), (59, es("materials")), (82, es("materials"))]),
        _encode_abba2_dict([
            (58, es("bridge_kutang_place")),
            (59, es("auto_creatable_building_place")),
            (44, es("bridge_kutang_place")),
            (46, ei(28)),
            (65, ei(50)),
            (66, ei(-3)),
            (6, _encode_abba2_dict([(8, es("bridge_kutang_project_buildsite"))])),
            (76, _encode_abba2_dict([(77, es("water_well2_project_buildsite"))])),
            (10070, erooms([1])),
        ]),
        _encode_abba2_dict([
            (58, es("bridge_kutang_back")),
            (59, es("moutain_decor_base")),
            (44, es("bridge_kutang_back")),
            (46, ei(1)),
            (65, ei(50)),
            (66, ei(-3)),
            (753, ehide_raw(["bridge_kutang_project_buildsite"])),
            (10070, erooms([1])),
        ]),
        _encode_abba2_dict([
            (58, es("bridge_kutang_project_buildsite")),
            (59, es("buildsite_terrain_base")),
            (46, ei(28)),
            (69, es("bridge_kutang_project_stage1")),
            *emats_raw([("token_industrial1", 10)]),
            (10070, erooms([1])),
        ]),
        _encode_abba2_dict([
            (58, es("bridge_kutang_project_stage1")),
            (59, es("buildsite_terrain_base")),
            (46, ei(28)),
            (10070, erooms([1])),
        ]),
        _encode_abba2_dict([
            (58, es("bridge_kutang_buildsite")),
            (59, es("railroad_bridge_object_base")),
            (7, eb(True)),
            (42, eb(True)),
            (44, es("bridge_kutang_buildsite")),
            (46, ei(45)),
            (65, ei(50)),
            (66, ei(-3)),
            (69, es("bridge_kutang")),
            (73, eqtags_raw(["bridge_kutang_buildsite"])),
            *emats_raw([("steel_girder", 8)]),
            (621, ei(1)),
            (10070, erooms([1])),
        ]),
        _encode_abba2_dict([
            (58, es("bridge_kutang")),
            (59, es("railroad_bridge_object_base")),
            (42, eb(True)),
            (44, es("bridge_kutang")),
            (46, ei(45)),
            (65, ei(50)),
            (66, ei(-3)),
            (73, eqtags_raw(["bridge_kutang"])),
            (10070, erooms([1])),
        ]),
        _encode_abba2_dict([
            (58, es("water_well2_place")),
            (59, es("auto_creatable_building_place")),
            (44, es("water_well2_place")),
            (46, ei(28)),
            (65, ei(87)),
            (66, ei(-9)),
            (6, _encode_abba2_dict([(8, es("water_well2_project_buildsite"))])),
            (10070, erooms([1])),
        ]),
        _encode_abba2_dict([
            (58, es("water_well2_back")),
            (59, es("moutain_decor_base")),
            (44, es("water_well2_back")),
            (46, ei(1)),
            (65, ei(87)),
            (66, ei(-9)),
            (753, ehide_raw(["water_well2_project_buildsite"])),
            (10070, erooms([1])),
        ]),
        _encode_abba2_dict([
            (58, es("water_well2_project_buildsite")),
            (59, es("buildsite_terrain_base")),
            (46, ei(28)),
            *emats_raw([("token_industrial1", 5)]),
            (10070, erooms([1])),
        ]),
        _encode_abba2_dict([
            (58, es("water_well2_buildsite")),
            (59, es("productivity_station_base")),
            (7, eb(True)),
            (42, eb(True)),
            (44, es("water_well1_buildsite")),
            (46, ei(28)),
            (65, ei(87)),
            (66, ei(-9)),
            (69, es("water_well2_stage1")),
            (73, eqtags_raw(["water_well2_buildsite"])),
            *emats_raw([("steel_girder", 4)]),
            (10070, erooms([1])),
        ]),
        _encode_abba2_dict([
            (58, es("water_well2_stage1")),
            (59, es("productivity_station_base")),
            (42, eb(True)),
            (44, es("water_well1_stage1")),
            (46, ei(28)),
            (65, ei(87)),
            (66, ei(-9)),
            (73, eqtags_raw(["water_well2_stage1"])),
            (10070, erooms([1])),
        ]),
        _encode_abba2_dict([
            (58, es("solar_panel_demo_place")),
            (59, es("building_place")),
            (44, es("solar_panel_demo_place")),
            (46, ei(1)),
            (65, ei(19)),
            (66, ei(162)),
            (6, _encode_abba2_dict([(8, es("solar_panel_demo_buildsite"))])),
            (10070, erooms([1])),
        ]),
        _encode_abba2_dict([
            (58, es("solar_panel_demo_buildsite")),
            (59, es("buildsite_terrain_base")),
            (7, eb(True)),
            (42, eb(True)),
            (44, es("solar_panel_demo_buildsite")),
            (46, ei(45)),
            (65, ei(19)),
            (66, ei(162)),
            (69, es("solar_panel_demo_stage1")),
            (82, es("buildsite")),
            (83, eb(True)),
            (10069, eb(True)),
            *emats_raw([("steel_girder", 5)]),
            (10070, erooms([1])),
        ]),
        _encode_abba2_dict([
            (58, es("solar_panel_demo_stage1")),
            (59, es("power_base")),
            (42, eb(True)),
            (44, es("solar_panel_demo_stage1")),
            (46, ei(45)),
            (65, ei(19)),
            (66, ei(162)),
            (10070, erooms([1])),
        ]),
    ]

    raw_items_path = raw_dir / "city_items_2.bin"
    raw_items_path.write_bytes(
        b"abba" + struct.pack("<I", 2) + _encode_abba2_dict([(500, rk500), (620, rk620), *((60, o) for o in objs)])
    )

    raw_hier_path = raw_dir / "hierarchy.yml"
    raw_hier_path.write_text(
        "room_zone_unlocks:\n"
        "  room_1:\n"
        "    zone_1:\n"
        "      unlock:\n"
        "        build_place_class: bridge_kutang_project_place\n"
        "  room_2: {}\n"
        "hierarchy:\n"
        "  surrogate:\n"
        "    - \"dummy_surrogate_obj\"\n"
        "  city_buildsite_base:\n"
        "    - \"railroad_bridge_object_base\"\n"
        "    - \"productivity_station_base\"\n"
        "    - \"buildsite_terrain_base\"\n",
        encoding="utf-8",
    )

    raw_draw_path = raw_dir / "drawings.yml"
    raw_draw_path.write_text(
        "drawing:\n"
        "  auto_build_place_room_1:\n"
        "    - \"bridge_kutang_back\"\n"
        "    - \"bridge_kutang_place\"\n"
        "    - \"water_well2_back\"\n"
        "    - \"water_well2_place\"\n"
        "    - \"solar_panel_demo_place\"\n"
        "  passive:\n"
        "    - \"bridge_kutang_back\"\n"
        "    - \"water_well2_back\"\n"
        "  has_no_first_frame:\n"
        "    - \"dummy_no_ff\"\n"
        "  custom_build_icons:\n"
        "    bridge_kutang_project_buildsite: \"bridge_kutang_buildsite_icon\"\n"
        "  complex_objects:\n"
        "    bridge_kutang_back:\n"
        "      subitems:\n"
        "        - main:\n"
        "            stage_textures:\n"
        "              - \"bridge_kutang_back1\"\n"
        "    bridge_kutang_project_buildsite:\n"
        "      subitems:\n"
        "        - main:\n"
        "            stage_textures:\n"
        "              - \"bridge_kutang_place_left_v1\"\n"
        "    bridge_kutang_project_stage1: &bridge_kutang_buildsite_complex\n"
        "      subitems:\n"
        "        - main:\n"
        "            stage_textures:\n"
        "              - \"bridge_kutang_buildsite_left_v1\"\n"
        "    bridge_kutang_project_stage3:\n"
        "      subitems:\n"
        "        - main:\n"
        "            stage_textures:\n"
        "              - \"bridge_kutang_left_v1\"\n"
        "    water_well1_buildsite: &water_well1_buildsite_complex\n"
        "      subitems:\n"
        "        - main:\n"
        "            stage_textures:\n"
        "              - \"water_well1_buildsite_v1\"\n"
        "    water_well1_stage1: &water_well1_stage1_complex\n"
        "      subitems:\n"
        "        - main:\n"
        "            stage_textures:\n"
        "              - \"water_well1_stage1_v1\"\n"
        "    water_well2_back:\n"
        "      subitems:\n"
        "        - main:\n"
        "            stage_textures:\n"
        "              - \"water_well2_back\"\n"
        "    water_well2_buildsite:\n"
        "      <<: *water_well1_buildsite_complex\n"
        "    water_well2_stage1:\n"
        "      <<: *water_well1_stage1_complex\n",
        encoding="utf-8",
    )

    allowed_textures = {
        "bridge_kutang_back1": ((-100, 50), (200, 120)),
        "bridge_kutang_place_left_v1": ((-100, 50), (200, 120)),
        "bridge_kutang_buildsite_left_v1": ((-100, 50), (200, 120)),
        "bridge_kutang_left_v1": ((-100, 50), (200, 120)),
        "water_well2_back": ((-80, 40), (160, 100)),
        "water_well1_buildsite_v1": ((-80, 40), (160, 100)),
        "water_well1_stage1_v1": ((-80, 40), (160, 100)),
        "solar_panel_demo_place_v1": ((-60, 30), (120, 80)),
        "solar_panel_demo_buildsite_v1": ((-60, 30), (120, 80)),
        "solar_panel_demo_stage1_v1": ((-60, 30), (120, 80)),
    }
    plist_path = asset_dir / "textures_2_png.plist"
    plist_path.write_bytes(build_abba3_plist(allowed_textures))
    png_bytes = make_tiny_png()
    for tex_nm in allowed_textures:
        (asset_dir / f"{tex_nm}.png").write_bytes(png_bytes)

    return {
        "raw_items": raw_items_path,
        "raw_hier": raw_hier_path,
        "raw_draw": raw_draw_path,
        "plist": plist_path,
        "asset_dir": asset_dir,
    }


class Room1LandmarkSyntheticTests(unittest.TestCase):
    """Standalone Room-1 synthetic regressions (runs with zero local template or asset data)."""

    ALLOWED_SYNTHETIC_CPP = {
        "auto_creatable_building_place",
        "building_place",
        "moutain_decor_base",
        "city_buildsite_base",
        "power_base",
        "materials",
    }

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_room1_options_and_hierarchy_synthetic_adaptation_and_pass2(self) -> None:
        from megapolis_local_service.abba_adapter import (
            adapt_city_hierarchy_for_407,
            adapt_city_items_for_407,
            adapt_city_options_for_407,
        )

        # 1. Room-1 railroad options adaptation + Pass-2 byte idempotency
        sample_opts = (
            'railroad:\n'
            '  "0":\n'
            '    map:\n'
            '      - <<: *free_railroad_template16\n'
            '        pos: [10, 10]\n'
            '  "1":\n'
            '    map:\n'
            '      - type: "building"\n'
            '        pos: [114, -10]\n'
            '        feature:\n'
            '          - "mining_transport"\n'
            '      - <<: *free_railroad_template16\n'
            '        pos: [119, -3]\n'
            '        require: "mining_road1_project_stage3"\n'
            '      - <<: *free_railroad_template21\n'
            '        pos: [124, 53]\n'
            '        require: "mining_tunnel1_project_stage3"\n'
            '      - <<: *free_railroad_template18\n'
            '        pos: [124, 29]\n'
            '        require: "mining_road3_project_buildsite"\n'
        )
        o_src = self.root / "r1_opts.yml"
        o_dst1 = self.root / "r1_opts_407.yml"
        o_dst2 = self.root / "r1_opts_407_p2.yml"
        o_src.write_text(sample_opts, encoding="utf-8")
        ro1 = adapt_city_options_for_407(o_src, o_dst1)
        self.assertEqual(ro1["room1_rail_templates_restored"], 3)
        self.assertEqual(ro1["room1_rail_features_restored"], 1)
        self.assertEqual(ro1["beltway_requires_rewired"], 3)
        out_o = o_dst1.read_text(encoding="utf-8")
        self.assertIn('  "0":\n    map:\n      - <<: *free_railroad_template16\n', out_o)
        self.assertIn("*mining_railroad_template16", out_o)
        self.assertIn('require: "mining_logistics_center_stage1"', out_o)
        self.assertIn('require: "mining_tunnel1"', out_o)
        self.assertIn('require: "mining_train_works_stage1"', out_o)
        self.assertNotIn("mining_transport", out_o)
        ro2 = adapt_city_options_for_407(o_dst1, o_dst2)
        self.assertEqual(ro2["room1_rail_templates_restored"], 0)
        self.assertEqual(ro2["room1_rail_features_restored"], 0)
        self.assertEqual(o_dst1.read_bytes(), o_dst2.read_bytes())

        # 2. Clean synthetic Pass-1 adaptation (including shared YAML alias & indirect *_back positive control)
        fx = _build_minimal_room1_synthetic_fixture(self.root / "fx")
        exp = _build_independent_room1_expectations(fx["raw_items"], fx["raw_hier"], fx["raw_draw"])
        self.assertEqual(
            sorted(exp["expected"].keys()),
            ["bridge_kutang_place", "solar_panel_demo_place", "water_well2_place"],
        )

        p1 = self.root / "p1"
        p2 = self.root / "p2"
        p1.mkdir()
        p2.mkdir()
        adapt_city_items_for_407(fx["raw_items"], p1 / "city_items_2_407.bin")
        rh1 = adapt_city_hierarchy_for_407(
            fx["raw_hier"],
            fx["raw_draw"],
            p1 / "city_hierarchy_407.yml",
            city_items_bin_path=p1 / "city_items_2_407.bin",
        )
        audit1 = _audit_room1_outputs_independently(
            exp,
            p1 / "city_items_2_407.bin",
            p1 / "city_hierarchy_407.yml",
            fx["plist"],
            fx["asset_dir"],
            allowed_cpp_classes=self.ALLOWED_SYNTHETIC_CPP,
        )
        self.assertEqual(audit1["failures"], [])
        self.assertGreaterEqual(rh1["complex_objects_cloned"], 2)

        # 3. Separate Pass-2 adaptation: semantic equivalence, exact bytes, zero duplicate registrations
        adapt_city_items_for_407(p1 / "city_items_2_407.bin", p2 / "city_items_2_407.bin")
        rh2 = adapt_city_hierarchy_for_407(
            p1 / "city_hierarchy_407.yml",
            p1 / "city_hierarchy_407.yml",
            p2 / "city_hierarchy_407.yml",
            city_items_bin_path=p2 / "city_items_2_407.bin",
        )
        audit2 = _audit_room1_outputs_independently(
            exp,
            p2 / "city_items_2_407.bin",
            p2 / "city_hierarchy_407.yml",
            fx["plist"],
            fx["asset_dir"],
            allowed_cpp_classes=self.ALLOWED_SYNTHETIC_CPP,
        )
        self.assertEqual(audit2["failures"], [])
        self.assertEqual(rh2["room1_abp_fixed"], 0)
        self.assertEqual(rh2["complex_objects_cloned"], 0)
        self.assertEqual(rh2["companion_entries_cloned"], 0)
        self.assertEqual((p1 / "city_items_2_407.bin").read_bytes(), (p2 / "city_items_2_407.bin").read_bytes())
        self.assertEqual((p1 / "city_hierarchy_407.yml").read_bytes(), (p2 / "city_hierarchy_407.yml").read_bytes())

    def test_room1_fault_injections_on_isolated_pass1_copies(self) -> None:
        import shutil
        from megapolis_local_service.abba_adapter import (
            adapt_city_hierarchy_for_407,
            adapt_city_items_for_407,
        )

        fx = _build_minimal_room1_synthetic_fixture(self.root / "fx")
        exp = _build_independent_room1_expectations(fx["raw_items"], fx["raw_hier"], fx["raw_draw"])
        p1 = self.root / "p1_clean"
        p1.mkdir()
        adapt_city_items_for_407(fx["raw_items"], p1 / "city_items_2_407.bin")
        adapt_city_hierarchy_for_407(
            fx["raw_hier"],
            fx["raw_draw"],
            p1 / "city_hierarchy_407.yml",
            city_items_bin_path=p1 / "city_items_2_407.bin",
        )
        clean_raw_items_bytes = fx["raw_items"].read_bytes()
        clean_p1_hier_bytes = (p1 / "city_hierarchy_407.yml").read_bytes()

        def clone_p1(case_name: str) -> Path:
            dst = self.root / f"fault_{case_name}"
            shutil.copytree(p1, dst)
            return dst

        def audit_case(case_dir: Path) -> tuple[int, list[tuple[str, str, str]]]:
            res = _audit_room1_outputs_independently(
                exp,
                case_dir / "city_items_2_407.bin",
                case_dir / "city_hierarchy_407.yml",
                fx["plist"],
                fx["asset_dir"],
                allowed_cpp_classes=self.ALLOWED_SYNTHETIC_CPP,
            )
            triples = [(f["object"], f["stage"], f["reason"]) for f in res["failures"]]
            return res["expected_count"], triples

        # Fault 1: Missing *_place entrypoint in auto_build_place_room_1
        d1 = clone_p1("missing_place_entry")
        (d1 / "city_hierarchy_407.yml").write_text(
            (d1 / "city_hierarchy_407.yml").read_text(encoding="utf-8").replace('    - "bridge_kutang_place"\n', ""),
            encoding="utf-8",
        )
        denom1, f1 = audit_case(d1)
        self.assertEqual(denom1, 3)
        self.assertEqual(f1, [("bridge_kutang_place", "entrypoint", "missing_from_auto_build_place_room_1")])

        # Fault 2: Deleting an entire landmark's hierarchy/drawing output keeps the expected denominator fixed at 3
        import re as _re

        d2 = clone_p1("deleted_entire_landmark")
        h2_txt = (
            (d2 / "city_hierarchy_407.yml")
            .read_text(encoding="utf-8")
            .replace('    - "bridge_kutang_back"\n', "")
            .replace('    - "bridge_kutang_place"\n', "")
        )
        h2_txt = _re.sub(
            r"    bridge_kutang(?:_back|_place|_buildsite|_project_buildsite|_project_stage1|_project_stage3)?:.*?(?=    water_well1_buildsite:)",
            "",
            h2_txt,
            flags=_re.S,
        )
        (d2 / "city_hierarchy_407.yml").write_text(h2_txt, encoding="utf-8")
        denom2, f2 = audit_case(d2)
        self.assertEqual(denom2, 3)
        self.assertEqual(
            f2,
            [
                ("bridge_kutang_place", "entrypoint", "missing_from_auto_build_place_room_1"),
                ("bridge_kutang_back", "entrypoint", "missing_back_from_auto_build_place_room_1"),
                ("bridge_kutang_place", "drawing", "missing_pre_spawn_place_and_back_drawing"),
                ("bridge_kutang_buildsite", "drawing", "missing_stage_drawing"),
                ("bridge_kutang", "drawing", "missing_stage_drawing"),
            ],
        )

        # Fault 3: Clickable building_place trapped in drawing.passive (`可见但点不开`)
        d3 = clone_p1("clickable_in_passive")
        (d3 / "city_hierarchy_407.yml").write_text(
            (d3 / "city_hierarchy_407.yml")
            .read_text(encoding="utf-8")
            .replace("  passive:\n", '  passive:\n    - "solar_panel_demo_place"\n', 1),
            encoding="utf-8",
        )
        denom3, f3 = audit_case(d3)
        self.assertEqual(denom3, 3)
        self.assertEqual(f3, [("solar_panel_demo_place", "interactivity", "clickable_place_in_passive")])

        # Fault 4: Missing/unresolvable map texture even though custom_build_icons UI icon exists,
        # plus flat sprite listed in has_no_first_frame without animation (`生成成功但不可见`)
        d4 = clone_p1("missing_map_drawing_with_icon")
        (d4 / "city_hierarchy_407.yml").write_text(
            (d4 / "city_hierarchy_407.yml")
            .read_text(encoding="utf-8")
            .replace('"bridge_kutang_buildsite_left_v1"', '"bridge_kutang_buildsite_icon"')
            .replace("  has_no_first_frame:\n", '  has_no_first_frame:\n    - "solar_panel_demo_stage1"\n', 1),
            encoding="utf-8",
        )
        denom4, f4 = audit_case(d4)
        self.assertEqual(denom4, 3)
        self.assertEqual(
            f4,
            [
                ("bridge_kutang_buildsite", "drawing", "unresolved_stage_texture"),
                ("solar_panel_demo_stage1", "drawing", "no_first_frame_missing_animation"),
                ("solar_panel_demo_stage1", "drawing", "missing_stage_drawing"),
            ],
        )

        # Fault 5: Wrong stage binding (`错绑阶段`: buildsite bound to _place art, completed stage bound to _buildsite art)
        d5 = clone_p1("wrong_stage_binding")
        (d5 / "city_hierarchy_407.yml").write_text(
            (d5 / "city_hierarchy_407.yml")
            .read_text(encoding="utf-8")
            .replace(
                '    bridge_kutang_buildsite:\n      subitems:\n        - main:\n            stage_textures:\n              - "bridge_kutang_buildsite_left_v1"',
                '    bridge_kutang_buildsite:\n      subitems:\n        - main:\n            stage_textures:\n              - "bridge_kutang_place_left_v1"',
            )
            .replace(
                "    water_well2_stage1:\n      <<: *water_well1_stage1_complex",
                "    water_well2_stage1:\n      <<: *water_well1_buildsite_complex",
            ),
            encoding="utf-8",
        )
        denom5, f5 = audit_case(d5)
        self.assertEqual(denom5, 3)
        self.assertEqual(
            f5,
            [
                ("bridge_kutang_buildsite", "stage_binding", "stage_texture_mismatch"),
                ("water_well2_stage1", "stage_binding", "stage_texture_mismatch"),
            ],
        )

        # Fault 6: Shared root[620] create action level conflict (`创建被拒`)
        d6 = clone_p1("create_level_conflict")
        (d6 / "city_items_2_407.bin").write_bytes(
            (d6 / "city_items_2_407.bin").read_bytes().replace(b"-28\x00", b"-45\x00")
        )
        denom6, f6 = audit_case(d6)
        self.assertEqual(denom6, 3)
        self.assertEqual(f6, [("bridge_kutang_buildsite", "creation", "create_action_level_conflict")])

        # Fault 6b: Earth overlay contract gap (`生成成功但地形覆盖层消失`: stage1 carries overlay qtag, buildsite lacks qtag & valid progress)
        res_ov = _audit_room1_outputs_independently(
            exp,
            p1 / "city_items_2_407.bin",
            p1 / "city_hierarchy_407.yml",
            fx["plist"],
            fx["asset_dir"],
            allowed_cpp_classes=self.ALLOWED_SYNTHETIC_CPP,
            room1_earth_overlays={
                "well_pit": {
                    "qtags": {"water_well2_stage1"},
                    "variants": {"stage1"},
                }
            },
        )
        self.assertEqual(res_ov["expected_count"], 3)
        self.assertEqual(
            [(f["object"], f["stage"], f["reason"]) for f in res_ov["failures"]],
            [
                ("water_well2_buildsite", "earth_overlay", "missing_overlay_qtag"),
                ("water_well2_buildsite", "earth_overlay", "invalid_overlay_progress"),
                ("water_well2_stage1", "earth_overlay", "invalid_overlay_progress"),
            ],
        )

        # Fault 7: Empty expectations and unparsed inputs cannot pass silently
        with self.assertRaises(ValueError):
            _audit_room1_outputs_independently(
                {"expected": {}},
                p1 / "city_items_2_407.bin",
                p1 / "city_hierarchy_407.yml",
                fx["plist"],
                fx["asset_dir"],
            )
        unparsed_hier = self.root / "unparsed_hier.yml"
        unparsed_hier.write_text("not_a_hierarchy: true\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            _audit_room1_outputs_independently(
                exp,
                p1 / "city_items_2_407.bin",
                unparsed_hier,
                fx["plist"],
                fx["asset_dir"],
            )

        # Original raw inputs and clean Pass-1 sample remain untouched
        self.assertEqual(fx["raw_items"].read_bytes(), clean_raw_items_bytes)
        self.assertEqual((p1 / "city_hierarchy_407.yml").read_bytes(), clean_p1_hier_bytes)

    def test_room1_missing_registration_recovery_and_insufficient_source_errors(self) -> None:
        import re
        from megapolis_local_service.abba_adapter import (
            adapt_city_hierarchy_for_407,
            adapt_city_items_for_407,
        )

        fx = _build_minimal_room1_synthetic_fixture(self.root / "fx")
        exp = _build_independent_room1_expectations(fx["raw_items"], fx["raw_hier"], fx["raw_draw"])

        # 1. Remove bridge_kutang registrations from input drawings.yml while retaining
        #    independent point evidence in city_items_2.bin + room_zone_unlocks.room_1 + _project_ drawings
        rec_dir = self.root / "recovery"
        rec_dir.mkdir()
        draw_unreg = fx["raw_draw"].read_text(encoding="utf-8").replace(
            '    - "bridge_kutang_back"\n    - "bridge_kutang_place"\n', ""
        )
        draw_unreg_path = rec_dir / "drawings_unreg.yml"
        draw_unreg_path.write_text(draw_unreg, encoding="utf-8")

        adapt_city_items_for_407(fx["raw_items"], rec_dir / "city_items_2_407.bin")
        rep1 = adapt_city_hierarchy_for_407(
            fx["raw_hier"],
            draw_unreg_path,
            rec_dir / "city_hierarchy_407.yml",
            city_items_bin_path=rec_dir / "city_items_2_407.bin",
        )
        self.assertEqual(rep1["room1_abp_fixed"], 2)
        audit_rec = _audit_room1_outputs_independently(
            exp,
            rec_dir / "city_items_2_407.bin",
            rec_dir / "city_hierarchy_407.yml",
            fx["plist"],
            fx["asset_dir"],
            allowed_cpp_classes=self.ALLOWED_SYNTHETIC_CPP,
        )
        self.assertEqual(audit_rec["failures"], [])

        # Pass 2 on recovered output: no duplicate registrations
        rep2 = adapt_city_hierarchy_for_407(
            rec_dir / "city_hierarchy_407.yml",
            draw_unreg_path,
            rec_dir / "city_hierarchy_407_p2.yml",
            city_items_bin_path=rec_dir / "city_items_2_407.bin",
        )
        self.assertEqual(rep2["room1_abp_fixed"], 0)
        self.assertEqual(
            (rec_dir / "city_hierarchy_407.yml").read_bytes(),
            (rec_dir / "city_hierarchy_407_p2.yml").read_bytes(),
        )

        # 2. Insufficient source evidence (missing _project_ drawing sources for classic buildsite) -> explicit ValueError
        draw_insuf_path = rec_dir / "drawings_insuf.yml"
        draw_insuf_path.write_text(
            re.sub(
                r"    bridge_kutang_project_(?:buildsite|stage1|stage3):.*?(?=    water_well1_buildsite:)",
                "",
                draw_unreg,
                flags=re.S,
            ),
            encoding="utf-8",
        )
        with self.assertRaisesRegex(ValueError, "bridge_kutang_buildsite"):
            adapt_city_hierarchy_for_407(
                fx["raw_hier"],
                draw_insuf_path,
                rec_dir / "city_hierarchy_insuf.yml",
                city_items_bin_path=rec_dir / "city_items_2_407.bin",
            )

        # 3. Insufficient source evidence (zone unlock references landmark missing from bin) -> explicit ValueError
        hier_bad_zu = rec_dir / "hier_bad_zu.yml"
        hier_bad_zu.write_text(
            fx["raw_hier"].read_text(encoding="utf-8").replace(
                "bridge_kutang_project_place", "bridge_missing_project_place"
            ),
            encoding="utf-8",
        )
        with self.assertRaisesRegex(ValueError, "bridge_missing_project_place"):
            adapt_city_hierarchy_for_407(
                hier_bad_zu,
                fx["raw_draw"],
                rec_dir / "city_hierarchy_bad_zu.yml",
                city_items_bin_path=rec_dir / "city_items_2_407.bin",
            )


class Room1LandmarkIntegrationTests(unittest.TestCase):
    """Real-data Room-1 integration verification on freshly regenerated isolated outputs."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.out_root = Path(self.temp_dir.name)
        service_root = Path(__file__).resolve().parents[1]
        repo_root = service_root.parent.parent
        data_root = service_root / "data"
        snap_dir = data_root / "cdn_rev83782_snapshot" / "unpacked"
        static_root = data_root / "rev83782-test-static-root"
        self.required_inputs = {
            "raw_items": snap_dir / "city_items_2.bin",
            "raw_hier": snap_dir / "hierarchy.yml",
            "raw_draw": snap_dir / "drawings.yml",
            "raw_opts": snap_dir / "city_options.yml",
            "raw_quests_updates": snap_dir / "quests_updates.yml",
            "textures_plist": static_root / "iCity" / "textures_2_png.plist",
            "city_earth_407": static_root / "city_earth_407.dat",
            "object_images_zip": static_root / "iCity" / "ui" / "object_images.city@2x.zip",
            "asset_cache_icity": data_root / "cdn_rev83782_asset_cache" / "iCity",
            "libacity_so": repo_root / "analysis" / "runtime" / "native-baseline" / "libaCity.so",
        }
        missing = [
            f"{k}={p}"
            for k, p in self.required_inputs.items()
            if not (p.is_dir() if k == "asset_cache_icity" else p.is_file())
        ]
        if missing:
            self.skipTest("Missing required local Room-1 integration inputs: " + ", ".join(missing))

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_room1_real_data_isolated_regeneration_audit_and_pass2(self) -> None:
        import re
        from megapolis_local_service.abba_adapter import (
            DISABLED_PLACE_LEVEL,
            DISABLED_PLACE_ROOM_ID,
            adapt_city_hierarchy_for_407,
            adapt_city_items_for_407,
            adapt_city_options_for_407,
        )

        p1_dir = self.out_root / "pass1"
        p2_dir = self.out_root / "pass2"
        p1_dir.mkdir()
        p2_dir.mkdir()

        items_p1 = p1_dir / "city_items_2_407.bin"
        hier_p1 = p1_dir / "city_hierarchy_407.yml"
        opts_p1 = p1_dir / "city_options_407.yml"
        self.assertFalse(items_p1.exists())
        self.assertFalse(hier_p1.exists())
        self.assertFalse(opts_p1.exists())

        adapt_city_items_for_407(self.required_inputs["raw_items"], items_p1)
        adapt_city_hierarchy_for_407(
            self.required_inputs["raw_hier"],
            self.required_inputs["raw_draw"],
            hier_p1,
            quests_updates_path=self.required_inputs["raw_quests_updates"],
            city_items_bin_path=items_p1,
        )
        adapt_city_options_for_407(self.required_inputs["raw_opts"], opts_p1)

        # Confirm the audited artifacts are the freshly generated isolated files
        for generated in (items_p1, hier_p1, opts_p1):
            self.assertTrue(generated.is_file())
            self.assertEqual(generated.parent, p1_dir)
            self.assertGreater(generated.stat().st_size, 0)
            self.assertNotEqual(generated.stat().st_size % 8192, 0)

        # 1. Room-1 railroad options check on freshly generated options
        in_rail, in_r1 = False, False
        r1_bad_opts: list[str] = []
        r1_classic_rail_cnt = 0
        for ln in opts_p1.read_text(encoding="utf-8", errors="replace").splitlines():
            if ln.startswith("railroad:"):
                in_rail, in_r1 = True, False
                continue
            if in_rail and ln and not ln[0].isspace() and not ln.startswith("#") and ":" in ln:
                break
            if in_rail and ln.startswith("  ") and not ln.startswith("    ") and ":" in ln and not ln.lstrip().startswith("#"):
                in_r1 = ln.strip().split(":", 1)[0].strip().strip('"') == "1"
                continue
            if in_r1 and not ln.lstrip().startswith("#"):
                if "*mining_railroad_template" in ln:
                    r1_classic_rail_cnt += 1
                if any(bad in ln for bad in ("free_railroad_template", "mining_transport", "_project_")):
                    r1_bad_opts.append(ln.strip())
        self.assertGreater(r1_classic_rail_cnt, 0)
        self.assertEqual(r1_bad_opts, [])

        # 2. Independent expected landmark union vs freshly generated outputs
        expectations = _build_independent_room1_expectations(
            self.required_inputs["raw_items"],
            self.required_inputs["raw_hier"],
            self.required_inputs["raw_draw"],
        )
        import json
        import zipfile

        earth_doc = json.loads(self.required_inputs["city_earth_407"].read_text(encoding="utf-8"))
        r1_raw_overlays = (earth_doc.get("descriptor", {}).get("rooms") or [{}, {}])[1].get("overlays") or {}
        with zipfile.ZipFile(self.required_inputs["object_images_zip"]) as ozf:
            overlays_lua = ozf.read("scripts2/overlays.lua").decode("utf-8", errors="replace")
        lua_overlay_tags: dict[str, set[str]] = {}
        for m_ov in re.finditer(r"([A-Za-z0-9_]+)\s*=\s*\{([^}]*)\}", overlays_lua):
            ov_k = m_ov.group(1)
            ov_tags = {t.strip().strip("'").strip('"') for t in m_ov.group(2).split(",") if t.strip()}
            if ov_tags:
                lua_overlay_tags[ov_k] = ov_tags
        room1_earth_overlays = {
            ov_k: {
                "qtags": lua_overlay_tags.get(ov_k, set()),
                "variants": set((ov_v.get("variants") or {}).keys()),
            }
            for ov_k, ov_v in r1_raw_overlays.items()
        }
        self.assertIn("quarry", room1_earth_overlays)

        so_bytes = self.required_inputs["libacity_so"].read_bytes()
        so_idents = {
            m.group(1).decode("ascii")
            for m in re.finditer(b"\x00([A-Za-z_][A-Za-z0-9_]{2,64})(?=\x00)", so_bytes)
        }
        audit1 = _audit_room1_outputs_independently(
            expectations,
            items_p1,
            hier_p1,
            self.required_inputs["textures_plist"],
            self.required_inputs["asset_cache_icity"],
            allowed_cpp_classes=so_idents,
            room1_earth_overlays=room1_earth_overlays,
        )
        self.assertEqual(audit1["failures"], [])

        objs = audit1["objs"]
        shared = audit1["shared"]
        co_blocks = audit1["co_blocks"]

        # Verify specific bug-fix regressions on real outputs:
        # (a) coal_mining_equipment_stage1 uses its authentic stage1_v1 flat sprite, not buildsite complex art
        self.assertNotIn("coal_mining_equipment_stage1", co_blocks)
        self.assertEqual(objs["coal_mining_equipment_stage1"][44], ["coal_mining_equipment_stage1"])
        # (b) platinum_excavator is stripped from no-first-frame / animation / sqf lists
        self.assertNotIn("platinum_excavator", audit1["has_no_ff"])
        self.assertNotIn("platinum_excavator", audit1["has_anim"])
        self.assertNotIn("platinum_excavator", audit1["sqf_tex"])
        # (b2) mining_quarry_buildsite preserves Room-1 quarry Earth overlay contract & stage5..7 icons
        mq_bs_qtags = {
            s
            for sub in objs["mining_quarry_buildsite"].get(72, ())
            if isinstance(sub, dict)
            for s in sub.get(73, ())
        }
        self.assertIn("mining_quarry1", mq_bs_qtags)
        self.assertEqual(objs["mining_quarry_buildsite"].get(113), ["stage1"])
        for mq_st in (5, 6, 7):
            self.assertEqual(
                audit1["custom_build_icons"].get(f"mining_quarry_stage{mq_st}"),
                f"mining_quarry_stage{mq_st}_icon",
            )
        # (c) mining_wood_station_buildsite & _real shared root[620] create rules match capped level
        for wood_nm in ("mining_wood_station_buildsite", "mining_wood_station_buildsite_real"):
            wood_site = objs[wood_nm]
            group = wood_site[621][0]
            actions = shared[621][0][620][group - 1][620][0][621][0][616][0][617]
            create = next(a for a in actions if a[618] == ["create"])
            quantities = {
                it[609][0]: it[612][0][613][0][615][0]
                for drop in create[619][0][606]
                for it in drop[610][0][611]
            }
            self.assertEqual(quantities["level"], str(-wood_site[46][0]))
        # (d) mining_warehouse resource capacity links preserved
        warehouse_resources = objs["mining_resource_capacity"][11133][0][11134]
        self.assertIn("ore_res", warehouse_resources)
        for wh_nm in (
            "mining_warehouse_buildsite",
            "mining_warehouse_stage1",
            "mining_warehouse_stage2",
            "mining_warehouse_stage3",
        ):
            self.assertEqual(objs[wh_nm][11151], ["mining_resource_capacity"])
            self.assertEqual(objs[wh_nm][11152][0][11152], warehouse_resources)
        # (e) disabled post-2020 mining_road*_place shells remain disabled
        disabled_roads = [
            k for k, v in expectations["excluded"].items() if v.get("category") == "post_2020_road_shell_disabled"
        ]
        self.assertTrue(disabled_roads)
        for rd_nm in disabled_roads:
            rd = objs[rd_nm]
            rd_rooms = [r for d10070 in rd.get(10070, ()) if isinstance(d10070, dict) for r in d10070.get(10071, ())]
            self.assertEqual(rd_rooms, [DISABLED_PLACE_ROOM_ID])
            self.assertEqual(rd[46][0], DISABLED_PLACE_LEVEL)

        # (f) Full CNF progression reachability across all classic rewired Room-1 landmarks
        satisfied: set[str] = {"mining_unlock"}
        built_classic_places: set[str] = set()
        classic_places = {
            p: e for p, e in expectations["expected"].items() if e["is_classic_rewired"]
        }
        self.assertTrue(classic_places)
        progressed = True
        while progressed:
            progressed = False
            for place_nm, exp in sorted(classic_places.items()):
                if place_nm in built_classic_places:
                    continue
                p_dd = objs[place_nm]
                cnf_clauses: list[list[str]] = [
                    [s] for sub in p_dd.get(75, ()) if isinstance(sub, dict) for s in sub.get(76, ()) if isinstance(s, str)
                ]
                for sub in p_dd.get(626, ()):
                    if isinstance(sub, dict):
                        for c627 in sub.get(627, ()):
                            if isinstance(c627, dict):
                                clause = [s for s in c627.get(629, ()) if isinstance(s, str)]
                                if clause:
                                    cnf_clauses.append(clause)
                if all(any(tok in satisfied for tok in cl) for cl in cnf_clauses):
                    built_classic_places.add(place_nm)
                    progressed = True
                    for st_nm in exp["expected_stages"]:
                        if st_nm.endswith("_real") or st_nm not in objs:
                            continue
                        satisfied.add(st_nm)
                        for sub in objs[st_nm].get(72, ()):
                            if isinstance(sub, dict):
                                satisfied.update(s for s in sub.get(73, ()) if isinstance(s, str))
        self.assertEqual(set(classic_places.keys()) - built_classic_places, set())

        # 3. Separate Pass-2 verification on real generated outputs
        items_p2 = p2_dir / "city_items_2_407.bin"
        hier_p2 = p2_dir / "city_hierarchy_407.yml"
        opts_p2 = p2_dir / "city_options_407.yml"
        adapt_city_items_for_407(items_p1, items_p2)
        rh2 = adapt_city_hierarchy_for_407(
            hier_p1,
            hier_p1,
            hier_p2,
            quests_updates_path=self.required_inputs["raw_quests_updates"],
            city_items_bin_path=items_p2,
        )
        ro2 = adapt_city_options_for_407(opts_p1, opts_p2)
        audit2 = _audit_room1_outputs_independently(
            expectations,
            items_p2,
            hier_p2,
            self.required_inputs["textures_plist"],
            self.required_inputs["asset_cache_icity"],
            allowed_cpp_classes=so_idents,
            room1_earth_overlays=room1_earth_overlays,
        )
        self.assertEqual(audit2["failures"], [])
        self.assertEqual(rh2["room1_abp_fixed"], 0)
        self.assertEqual(rh2["complex_objects_cloned"], 0)
        self.assertEqual(rh2["companion_entries_cloned"], 0)
        self.assertEqual(ro2["room1_rail_templates_restored"], 0)
        self.assertEqual(items_p1.read_bytes(), items_p2.read_bytes())
        self.assertEqual(hier_p1.read_bytes(), hier_p2.read_bytes())
        self.assertEqual(opts_p1.read_bytes(), opts_p2.read_bytes())


if __name__ == "__main__":
    unittest.main()
