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
            zf.writestr("other.txt", "hello")

        r1 = adapt_object_images_zip_for_407(zp)
        self.assertTrue(r1["patched"])
        self.assertFalse(r1["already_patched"])
        with zipfile.ZipFile(zp, "r") as zf:
            patched_lua = zf.read("scripts2/airport_new_plane.lua").decode("utf-8")
            self.assertIn("local get_table_size", patched_lua)
            patched_heli = zf.read("scripts2/craft_helicopter.lua").decode("utf-8")
            self.assertIn("_sm and _sm:get_skin_for_item", patched_heli)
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


if __name__ == "__main__":
    unittest.main()
