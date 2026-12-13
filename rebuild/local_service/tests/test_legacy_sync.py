import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

from megapolis_local_service import LocalAuthority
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
                {"command": "put_contract", "cmd_id": "2", "item_id": "-1044088", "klass": "air_walk1", "route": "city_a,city_b", "uxtime": str(self.clock[0])},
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
                "if zone_btn then\n\tif framework:is_enable_map_warp_tool() then\n\t\tzone_btn.alpha = 0.5\n\tend\nend\n",
            )
            zf.writestr("other.txt", "hello")

        r1 = adapt_object_images_zip_for_407(zp)
        self.assertTrue(r1["patched"])
        self.assertFalse(r1["already_patched"])
        with zipfile.ZipFile(zp, "r") as zf:
            patched_lua = zf.read("scripts2/airport_new_plane.lua").decode("utf-8")
            self.assertIn("local get_table_size", patched_lua)
            patched_heli = zf.read("scripts2/craft_helicopter.lua").decode("utf-8")
            self.assertIn("_sm and _sm:get_skin_for_item", patched_heli)
            patched_map = zf.read("city_map_dlg.lua").decode("utf-8")
            self.assertIn("framework.is_enable_map_warp_tool and framework:is_enable_map_warp_tool()", patched_map)
            self.assertNotIn("if framework:is_enable_map_warp_tool() then", patched_map)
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

        # Leveling up to Lv.28 automatically unlocks Room 5 (Lv.25) and Room 1 (Lv.28).
        with self.authority.repo.transaction():
            self.authority.repo.add_profile_rewards(pid, exp_delta=25000)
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
        pid = "apk_social_test"
        city_d1 = self.authority.open_legacy_session(pid)
        self.assertEqual(len(city_d1["friends"]), 30)
        self.assertEqual(len(city_d1["gifts"]), 20)

        # Re-opening on the same calendar day does NOT duplicate daily gifts.
        city_d1_again = self.authority.open_legacy_session(pid)
        self.assertEqual(len(city_d1_again["gifts"]), 20)

        # XML includes all 30 NPC friends and 20 received gifts.
        xml_str = city_to_xml(city_d1, self.template, type_id_resolver=self.authority.type_id_for)
        root = ET.fromstring(xml_str)
        self.assertEqual(len(root.findall("./friends/friend")), 30)
        self.assertEqual(len(root.findall("./gifts/received/*")), 20)

        # Claim 1 gift via `apply_gift` and remaining 19 via `all_gifts_to_barn`.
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
        self.assertEqual(sum(r_claim["city"]["inventory"].values()), 20)
        self.assertEqual(r_claim["city"]["profile"]["wish_list"], ["steel_girder"])

        # Asking NPCs for a material delivers requested gifts once per NPC per day.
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
        self.assertEqual(len(r_ask["city"]["gifts"]), 3)

        # Next calendar day (+86400s): 20 fresh gifts delivered, weighted toward wish_list (`steel_girder`).
        self.clock[0] += 86400
        city_d2 = self.authority.open_legacy_session(pid)
        self.assertEqual(len(city_d2["gifts"]), 23)
        steel_gifts = [g for g in city_d2["gifts"] if g["item_type"] == "steel_girder"]
        self.assertGreaterEqual(len(steel_gifts), 5)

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
        self.assertEqual(len(friends), 30)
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

    def test_gateway_http_process_check_android_balance_and_get_user_stat_room_switch(self) -> None:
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


if __name__ == "__main__":
    unittest.main()
