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


if __name__ == "__main__":
    unittest.main()
