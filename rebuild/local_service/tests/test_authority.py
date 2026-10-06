import json
import tempfile
import unittest
from pathlib import Path

from megapolis_local_service import LocalAuthority


class AuthorityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        root = Path(self.temp_dir.name)
        catalog = Path(__file__).parents[1] / "content" / "catalog.json"
        self.authority = LocalAuthority(root / "city.db", root / "profiles", catalog)

    def tearDown(self) -> None:
        self.authority.close()
        self.temp_dir.cleanup()

    def command(self, command_id: str, command: str, params=None, profile_id="p1"):
        return self.authority.handle_command(
            {
                "command_id": command_id,
                "profile_id": profile_id,
                "command": command,
                "params": params or {},
            }
        )

    def test_profile_and_city_seed(self):
        result = self.command("load-1", "profile_load", {"display_name": "Memory"})
        self.assertTrue(result["ok"])
        city = result["city"]
        self.assertEqual(city["profile"]["coins"], 41300)
        self.assertEqual({row["npc_id"] for row in city["npc_relations"]}, {"npc_01", "npc_02", "npc_03"})
        self.assertEqual(len(city["objects"]), 2)

    def test_build_produce_collect_and_idempotency(self):
        self.command("load-1", "profile_load")
        placed = self.command("place-1", "building_place", {"type_name": "vegetable_farm", "x": 10, "y": 10})
        self.assertTrue(placed["ok"])
        object_id = placed["object"]["object_id"]
        repeated = self.command("place-1", "building_place", {"type_name": "vegetable_farm", "x": 10, "y": 10})
        self.assertEqual(repeated, placed)

        started = self.command("start-1", "production_start", {"object_id": object_id})
        self.assertTrue(started["ok"])
        early = self.command("collect-early", "production_collect", {"object_id": object_id})
        self.assertFalse(early["ok"])
        self.assertEqual(early["error"]["code"], "production_not_ready")

        self.assertTrue(self.command("advance-1", "clock_advance", {"seconds": 60})["ok"])
        collected = self.command("collect-1", "production_collect", {"object_id": object_id})
        self.assertTrue(collected["ok"])
        city = self.authority.get_city("p1")
        self.assertEqual(city["inventory"]["vegetable"], 10)

    def test_npc_state_is_local_to_profile(self):
        self.command("load-p1", "profile_load", profile_id="p1")
        self.command("load-p2", "profile_load", profile_id="p2")
        self.assertTrue(self.command("visit-p1", "npc_visit", {"npc_id": "npc_01"}, "p1")["ok"])
        city_p1 = self.authority.get_city("p1")
        city_p2 = self.authority.get_city("p2")
        visits_p1 = {row["npc_id"]: row["visits"] for row in city_p1["npc_relations"]}
        visits_p2 = {row["npc_id"]: row["visits"] for row in city_p2["npc_relations"]}
        self.assertEqual(visits_p1["npc_01"], 1)
        self.assertEqual(visits_p2["npc_01"], 0)

    def test_snapshot_is_written(self):
        self.command("load-1", "profile_load")
        result = self.command("save-1", "save_snapshot")
        self.assertTrue(result["ok"])
        snapshot = Path(result["snapshot_path"])
        self.assertTrue(snapshot.exists())
        self.assertEqual(json.loads(snapshot.read_text(encoding="utf-8"))["profile"]["profile_id"], "p1")

    def test_clock_uses_local_timestamp_and_does_not_go_back(self):
        observed = [1000]
        self.authority.clock_source = lambda: observed[0]
        self.command("load-clock", "profile_load", profile_id="clock")
        self.assertEqual(self.authority.get_city("clock")["profile"]["logical_time"], 1000)
        observed[0] = 900
        self.assertEqual(self.authority.get_city("clock")["profile"]["logical_time"], 1000)
        observed[0] = 1100
        self.assertEqual(self.authority.get_city("clock")["profile"]["logical_time"], 1100)


if __name__ == "__main__":
    unittest.main()
