import json
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

from megapolis_local_service import LocalAuthority
from megapolis_local_service.abba_adapter import extract_catalog_from_abba2
from megapolis_local_service.legacy_xml import city_to_xml


class MiningRailwayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = Path(__file__).resolve().parents[1] / "data"
        items = data / "rev83782-test-static-root/city_items_2_407.bin"
        if not items.is_file():
            raise unittest.SkipTest("local 4.07 item table is unavailable")
        cls.objects = extract_catalog_from_abba2(items)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.now = 1700000000
        self.profile = "apk_mining_test"
        self.catalog = self.root / "catalog.json"
        names = (
            "mining_logistics_center_stage3", "mining_ore_station_stage3", "mining_wood_station_stage3",
            "ore_mining_equipment_stage1", "mining_warehouse_stage1", "central_warehouse_stage1",
            "cargo_port_stage1", "mining_train_transport0", "mining_train_transport7",
            "mining_train_transport14", "ore_res", "wood_res", "main_ore_res",
            "mining_warehouse_buildsite", "mining_warehouse_stage2", "mining_warehouse_stage3",
        )
        self.catalog.write_text(json.dumps({"objects": {n: self.objects[n] for n in names}}), encoding="utf-8")
        self.open_authority()
        with self.auth.repo.transaction():
            for oid, name, room in (
                ("logistics", names[0], 1), ("ore", names[1], 1), ("wood", names[2], 1),
                ("equipment", names[3], 1), ("mine_warehouse", names[4], 1),
                ("city_warehouse", names[5], 0), ("cargo_port", names[6], 0),
            ):
                self.auth.repo.upsert_object(
                    self.profile, oid, type_name=name, x=0, y=0, room_id=room, object_state="2",
                )
            self.auth.repo.add_profile_rewards(self.profile, coins_delta=200000, exp_delta=65000)

    def open_authority(self):
        self.auth = LocalAuthority(
            self.root / "city.db", legacy_catalog_path=self.catalog, clock_source=lambda: self.now,
        )
        self.addCleanup(self.auth.close)
        self.auth.open_legacy_session(self.profile)

    def command(self, command, *, room=1, **params):
        result = self.auth.apply_legacy_batch(
            self.profile, [{"command": command, "room_id": room, **params}], room_id=room,
        )
        return result["applied"][0] if result["applied"] else result

    def test_warehouse_capacity_follows_buildsite_and_stage(self):
        repo = self.auth.repo
        with repo.transaction():
            repo.delete_object(self.profile, "mine_warehouse")

        def assert_capacity(expected):
            xml = ET.fromstring(city_to_xml(self.auth.get_city(self.profile, room_id=1)))
            self.assertEqual(xml.get("mining_resource_capacity"), str(expected))
            self.assertEqual(self.auth.repo.get_resource(self.profile, "mining_resource_capacity"), 0)

        assert_capacity(0)
        with repo.transaction():
            repo.upsert_object(
                self.profile, "mine_warehouse", type_name="mining_warehouse_buildsite",
                x=127, y=-11, room_id=1, object_state="2",
            )
            repo.add_profile_rewards(self.profile, gold_delta=1000)
        assert_capacity(2000)

        for stage, expected in enumerate((3000, 4000, 5000), start=1):
            result = self.command("buy_all_materials", item_id="mine_warehouse")
            self.assertEqual(result["upgrade"]["to_type"], f"mining_warehouse_stage{stage}")
            assert_capacity(expected)

        self.auth.close()
        self.open_authority()
        assert_capacity(5000)

    def test_route_stock_and_warehouse_survive_restart(self):
        self.command("create_bus", item_id="logistics", bus_item_id=23501)
        self.now += 3600
        self.assertEqual(self.command("pick", item_id="ore")["status"], "rejected_empty_station")
        self.command(
            "regional_route", item_id="logistics", object_id=1,
            route="mining_logistics_center,mining_ore_station,mining_wood_station",
        )
        self.now += 3600
        self.command("regional_route", item_id="logistics", object_id=1, route="")
        self.auth.close()
        self.open_authority()
        self.now += 3600
        xml = ET.fromstring(city_to_xml(self.auth.get_city(self.profile, room_id=1)))
        self.assertEqual(xml.find("./field/mining_ore_station_stage3").get("resource_left"), "1")
        self.assertEqual(xml.get("mining_resource_capacity"), "3000")
        for item in ("ore", "wood"):
            result = self.command("pick", item_id=item)
            self.assertEqual(result["resource_gains"], {f"{item}_res": 1})
            self.assertEqual(result["coins_gain"], 650)
        self.assertEqual(self.auth.repo.get_resource(self.profile, "trains_passengers"), 0)
        self.assertEqual(self.command("pick", item_id="ore")["status"], "rejected_empty_station")

    def test_cargo_debit_delivery_and_sale_once(self):
        repo = self.auth.repo
        with repo.transaction():
            repo.set_resource(self.profile, "ore_res", 150)
            repo.set_resource(self.profile, "main_ore_res", 1099)
        train = self.command("create_bus", room=0, item_id="city_warehouse", bus_item_id=23507)["vehicle_id"]
        self.assertEqual(
            self.command("send_bus", room=0, item_id="city_warehouse", object_id=train, resources="23108:101")["status"],
            "rejected_cargo_capacity",
        )
        sent = self.command(
            "send_bus", room=0, item_id="city_warehouse", object_id=train, resources="23108:4,23108:6",
        )
        self.assertEqual((sent["spent_coins"], sent["total_time_sec"]), (1000, 21600))
        self.assertEqual(repo.get_resource(self.profile, "ore_res"), 140)
        self.auth.close()
        self.open_authority()
        repo = self.auth.repo
        self.now += 21600
        self.assertEqual(
            self.command("pick_bus", room=0, item_id="city_warehouse", object_id=train)["status"],
            "rejected_cargo_storage_full",
        )
        self.assertEqual(repo.get_resource(self.profile, "ore_res"), 140)
        with repo.transaction():
            repo.consume_resource(self.profile, "main_ore_res", 1099)
        result = self.command("pick_bus", room=0, item_id="city_warehouse", object_id=train, cmd_id=80)
        self.assertEqual(result["resource_gains"], {"main_ore_res": 10})
        self.assertEqual(self.command("pick_bus", room=0, item_id="city_warehouse", object_id=train, cmd_id=80)["skipped"], [80])
        ship = self.command("create_bus", room=0, item_id="cargo_port", bus_item_id=23513)["vehicle_id"]
        self.assertEqual(
            self.command("send_bus", room=0, item_id="cargo_port", object_id=ship, resources="23108:10")["status"],
            "rejected_cargo_manifest",
        )
        self.command("send_bus", room=0, item_id="cargo_port", object_id=ship, resources="23118:10")
        self.now += 21600
        self.assertEqual(
            self.command("pick_bus", room=0, item_id="cargo_port", object_id=ship)["coins_gain"], 1300,
        )
        self.assertEqual(repo.get_resource(self.profile, "main_ore_res"), 0)
        self.assertEqual(
            self.command("pick_bus", room=0, item_id="cargo_port", object_id=ship)["status"],
            "rejected_wrong_state",
        )
