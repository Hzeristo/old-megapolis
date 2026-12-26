from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

from megapolis_local_service import LocalAuthority
from megapolis_local_service.legacy_xml import city_to_xml


def _build_synthetic_airport_catalog() -> dict:
    return {
        "version": "synthetic-new-airport-test",
        "objects": {
            "big_airport_stage4": {
                "superclass": "big_airport_terminal",
                "type_id": 10090001,
                "room_ids": [0],
            },
            "passenger_airplane1_stage5": {
                "superclass": "airport_transport_factory_base",
                "type_id": 10090010,
                "room_ids": [0],
                "contracts": ["economy_class_flight1"],
            },
            "cargo_airplane1_stage5": {
                "superclass": "airport_transport_factory_base",
                "type_id": 10090011,
                "room_ids": [0],
                "contracts": ["res_express_delivery1"],
            },
            "economy_class_flight1": {
                "superclass": "transportation_contract_base",
                "type_id": 10090101,
                "stage_length": 14_400_000,
                "transport_contract_type": "transportation_passengers",
                "max_stops": 6,
                "contract_transport_type": "train",
                "action_rules": [
                    {
                        "put": [{"item": "trains_passengers", "qty": -400}],
                        "pick": [
                            {"item": "exp", "qty": 200},
                            {"item": "big_airport_time_resource", "qty": 14400},
                        ],
                        "pick_passengers": [{"item": "coins", "qty": 5000}],
                        "cancel": [{"item": "coins", "qty": 1000}],
                    }
                ],
            },
            "res_express_delivery1": {
                "superclass": "transportation_contract_base",
                "type_id": 10090102,
                "stage_length": 14_400_000,
                "transport_contract_type": "transportation_resources",
                "resource_capacity": 16,
                "transport_resources": ["plastic_res", "fuel_res"],
                "contract_transport_type": "mining_trains",
                "action_rules": [
                    {
                        "pick": [
                            {"item": "exp", "qty": 260},
                            {"item": "coins", "qty": 27000},
                            {"item": "big_airport_time_resource", "qty": 14400},
                        ],
                        "cancel": [{"item": "coins", "qty": 5400}],
                    }
                ],
            },
            "plastic_res": {
                "superclass": "city_object_base",
                "type_id": 10080510,
                "mining_sell_value": 950,
                "mining_storage": "transported_resource_capacity",
            },
            "fuel_res": {
                "superclass": "city_object_base",
                "type_id": 10080506,
                "mining_sell_value": 1250,
                "mining_storage": "transported_resource_capacity",
            },
            "ore_res": {
                "superclass": "city_object_base",
                "type_id": 10080001,
                "mining_sell_value": 100,
                "mining_storage": "mining_resource_capacity",
            },
        },
    }


class NewAirportTransportTests(unittest.TestCase):
    """Zero-dependency regressions for New Airport passenger & cargo plane flights."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.now = 1_750_000_000
        self.profile = "new_airport_test_player"
        self.catalog_path = self.root / "catalog.json"
        self.catalog_path.write_text(
            json.dumps(_build_synthetic_airport_catalog()),
            encoding="utf-8",
        )
        self._open_authority()
        with self.auth.repo.transaction():
            self.auth.repo.upsert_object(
                self.profile, "9001", type_name="passenger_airplane1_stage5",
                x=-10, y=-40, room_id=0, object_state="2",
            )
            self.auth.repo.upsert_object(
                self.profile, "9002", type_name="cargo_airplane1_stage5",
                x=-15, y=-40, room_id=0, object_state="2",
            )
            self.auth.repo.add_resource(self.profile, "trains_passengers", 1000)
            self.auth.repo.add_resource(self.profile, "plastic_res", 20)
            self.auth.repo.add_resource(self.profile, "fuel_res", 10)
            self.auth.repo.add_resource(self.profile, "ore_res", 50)

    def _open_authority(self) -> None:
        self.auth = LocalAuthority(
            self.root / "city.db",
            legacy_catalog_path=self.catalog_path,
            clock_source=lambda: self.now,
        )
        self.addCleanup(self.auth.close)
        self.auth.open_legacy_session(self.profile)

    def _cmd(self, command: str, **params: object) -> dict:
        res = self.auth.apply_legacy_batch(
            self.profile,
            [{"command": command, "room_id": 0, "uxtime": str(self.now), **params}],
            room_id=0,
        )
        return res["applied"][0] if res["applied"] else res

    def _plane_xml(self, type_name: str, oid: str) -> ET.Element:
        city = self.auth.get_city(self.profile, room_id=0)
        xml = ET.fromstring(city_to_xml(city, type_id_resolver=self.auth.type_id_for))
        node = xml.find(f"./field/{type_name}[@id='{oid}']")
        self.assertIsNotNone(node)
        return node

    def test_passenger_plane_validation_single_passenger_deduction_xml_and_payout(self) -> None:
        # Empty route and over-limit stops (>6) are rejected without spending passengers.
        r_empty = self._cmd("put", item_id="9001", klass="economy_class_flight1")
        self.assertEqual(r_empty["status"], "rejected_invalid_route")
        r_over = self._cmd(
            "put", item_id="9001", klass="economy_class_flight1",
            route="1,2,3,4,5,6,7",
        )
        self.assertEqual(r_over["status"], "rejected_invalid_route")
        self.assertEqual(self.auth.repo.get_resource(self.profile, "trains_passengers"), 1000)

        # Dispatch 4-stop route: consumes 400 trains_passengers once (NOT 4 * 400).
        r_put = self._cmd(
            "put", item_id="9001", klass="economy_class_flight1",
            route="900001,900002,900003,900004",
        )
        self.assertEqual(r_put["status"], "flight_dispatched")
        self.assertEqual(r_put["route_stops"], 4)
        self.assertEqual(self.auth.repo.get_resource(self.profile, "trains_passengers"), 600)

        # Cold restart mid-flight preserves route_length="4" on XML wire format.
        self.auth.close()
        self.now += 7200
        self._open_authority()
        p_mid = self._plane_xml("passenger_airplane1_stage5", "9001")
        self.assertEqual(p_mid.attrib["state"], "3")
        self.assertEqual(p_mid.attrib["route_length"], "4")
        self.assertNotIn("route_stops", p_mid.attrib)

        # Landed pick pays pick_passengers(5000) * 4 = 20000 coins and 1x 200 exp.
        coins_before = self.auth.get_city(self.profile, room_id=0)["profile"]["coins"]
        exp_before = self.auth.get_city(self.profile, room_id=0)["profile"]["exp"]
        self.now += 7200
        r_pick = self._cmd("pick", item_id="9001")
        self.assertEqual(r_pick["status"], "flight_picked")
        self.assertEqual(r_pick["coins_gain"], 20_000)
        self.assertEqual(r_pick["exp_gain"], 200)
        self.assertEqual(r_pick["route_stops"], 4)

        city_after = self.auth.get_city(self.profile, room_id=0)
        self.assertEqual(city_after["profile"]["coins"], coins_before + 20_000)
        self.assertEqual(city_after["profile"]["exp"], exp_before + 200)
        self.assertEqual(self.auth.repo.get_resource(self.profile, "big_airport_time_resource"), 14_400)
        p_idle = self._plane_xml("passenger_airplane1_stage5", "9001")
        self.assertEqual(p_idle.attrib["state"], "2")
        self.assertNotIn("route_length", p_idle.attrib)

        # Insufficient trains_passengers rejects cleanly.
        with self.auth.repo.transaction():
            self.auth.repo.consume_resource(self.profile, "trains_passengers", 300)
        r_low = self._cmd("put", item_id="9001", klass="economy_class_flight1", route="900001")
        self.assertEqual(r_low["status"], "rejected_not_enough_resource")
        self.assertEqual(self.auth.repo.get_resource(self.profile, "trains_passengers"), 300)

    def test_cargo_plane_validation_resource_deduction_xml_and_sell_payout(self) -> None:
        # Missing, disallowed (ore_res), over-capacity (>16), and insufficient stock reject cleanly.
        self.assertEqual(
            self._cmd("put", item_id="9002", klass="res_express_delivery1")["status"],
            "rejected_invalid_cargo",
        )
        self.assertEqual(
            self._cmd("put", item_id="9002", klass="res_express_delivery1", resources="10080001:5")["status"],
            "rejected_invalid_cargo",
        )
        self.assertEqual(
            self._cmd("put", item_id="9002", klass="res_express_delivery1", resources="10080510:17")["status"],
            "rejected_invalid_cargo",
        )
        self.assertEqual(
            self._cmd("put", item_id="9002", klass="res_express_delivery1", resources="10080506:11")["status"],
            "rejected_not_enough_resource",
        )
        self.assertEqual(self.auth.repo.get_resource(self.profile, "plastic_res"), 20)
        self.assertEqual(self.auth.repo.get_resource(self.profile, "fuel_res"), 10)

        # Dispatch with 4.07 wire numeric type_id:qty payload (10 plastic + 6 fuel = 16 cap).
        r_put = self._cmd(
            "put", item_id="9002", klass="res_express_delivery1",
            resources="10080510:10,10080506:6",
        )
        self.assertEqual(r_put["status"], "flight_dispatched")
        self.assertEqual(r_put["loaded_resources"], {"plastic_res": 10, "fuel_res": 6})
        self.assertEqual(self.auth.repo.get_resource(self.profile, "plastic_res"), 10)
        self.assertEqual(self.auth.repo.get_resource(self.profile, "fuel_res"), 4)

        # Cold restart preserves numeric wire `resources` attribute in XML.
        self.auth.close()
        self.now += 7200
        self._open_authority()
        c_mid = self._plane_xml("cargo_airplane1_stage5", "9002")
        self.assertEqual(c_mid.attrib["state"], "3")
        self.assertEqual(c_mid.attrib["resources"], "10080506:6,10080510:10")

        # Landed pick pays base(27000) + 10*950 + 6*1250 = 44000 coins and 260 exp.
        coins_before = self.auth.get_city(self.profile, room_id=0)["profile"]["coins"]
        exp_before = self.auth.get_city(self.profile, room_id=0)["profile"]["exp"]
        self.now += 7200
        r_pick = self._cmd("pick", item_id="9002")
        self.assertEqual(r_pick["status"], "flight_picked")
        self.assertEqual(r_pick["cargo_coins"], 17_000)
        self.assertEqual(r_pick["coins_gain"], 44_000)
        self.assertEqual(r_pick["exp_gain"], 260)

        city_after = self.auth.get_city(self.profile, room_id=0)
        self.assertEqual(city_after["profile"]["coins"], coins_before + 44_000)
        self.assertEqual(city_after["profile"]["exp"], exp_before + 260)
        self.assertEqual(self.auth.repo.get_resource(self.profile, "big_airport_time_resource"), 14_400)
        c_idle = self._plane_xml("cargo_airplane1_stage5", "9002")
        self.assertEqual(c_idle.attrib["state"], "2")
        self.assertNotIn("resources", c_idle.attrib)

    def test_cancel_active_airport_transport_flight_refunds_cancel_coins_and_clears_attrs(self) -> None:
        self.assertEqual(
            self._cmd("put", item_id="9001", klass="economy_class_flight1", route="900001,900002")["status"],
            "flight_dispatched",
        )
        self.assertEqual(
            self._cmd("put", item_id="9002", klass="res_express_delivery1", resources="10080510:4")["status"],
            "flight_dispatched",
        )
        coins_before = self.auth.get_city(self.profile, room_id=0)["profile"]["coins"]

        r_cancel_pax = self._cmd("cancel", item_id="9001")
        r_cancel_cargo = self._cmd("cancel", item_id="9002")
        self.assertEqual(r_cancel_pax["status"], "contract_canceled")
        self.assertEqual(r_cancel_pax["refund_coins"], 1000)
        self.assertEqual(r_cancel_cargo["status"], "contract_canceled")
        self.assertEqual(r_cancel_cargo["refund_coins"], 5400)

        self.assertEqual(
            self.auth.get_city(self.profile, room_id=0)["profile"]["coins"],
            coins_before + 6400,
        )
        self.assertNotIn("route_length", self._plane_xml("passenger_airplane1_stage5", "9001").attrib)
        self.assertNotIn("resources", self._plane_xml("cargo_airplane1_stage5", "9002").attrib)


class NewAirportPlaneAutoMaxTests(unittest.TestCase):
    """Zero-dependency regressions for Room-0 New Airport plane pre-build & auto-max."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.now = 1_750_000_000
        cat = _build_synthetic_airport_catalog()
        cat["objects"].update(
            {
                "big_airport_stage1": {"superclass": "buildsite_terrain_base", "type_id": 10090002, "produce": "big_airport_stage2", "room_ids": [0]},
                "big_airport_stage2": {"superclass": "buildsite_terrain_base", "type_id": 10090003, "produce": "big_airport_stage3", "room_ids": [0]},
                "big_airport_stage3": {"superclass": "buildsite_terrain_base", "type_id": 10090004, "produce": "big_airport_stage4", "room_ids": [0]},
                "big_airport_runway_stage1": {"superclass": "airport_runway_base", "type_id": 10090005, "room_ids": [0]},
                "big_airport_runway_stage4": {"superclass": "airport_runway_base", "type_id": 10090006, "room_ids": [0]},
                "cargo_terminal_stage4": {"superclass": "buildsite_terrain_base", "type_id": 10090007, "room_ids": [0]},
                "cargo_terminal_second_stage4": {"superclass": "buildsite_terrain_base", "type_id": 10090008, "room_ids": [0]},
                "cargo_terminal_third_stage4": {"superclass": "buildsite_terrain_base", "type_id": 10090009, "room_ids": [0]},
                "passenger_airplane4_buildsite_real": {"superclass": "airport_transport_factory_base", "type_id": 10090020, "cost_buy_real": 3, "produce": "passenger_airplane4_stage1", "room_ids": [0]},
                "passenger_airplane4_stage5": {"superclass": "airport_transport_factory_base", "type_id": 10090025, "room_ids": [0]},
                "passenger_airplane2_stage1": {"superclass": "airport_transport_factory_base", "type_id": 10090026, "room_ids": [0], "contracts": ["economy_class_flight1"]},
                "passenger_airplane5_stage2": {"superclass": "airport_transport_factory_base", "type_id": 10090027, "room_ids": [0], "contracts": ["economy_class_flight1"]},
                "cargo_airplane1_stage2": {"superclass": "airport_transport_factory_base", "type_id": 10090028, "room_ids": [0], "contracts": ["res_express_delivery1"]},
                "business_jet3_buildsite": {"superclass": "airport_transport_factory_base", "type_id": 10090030, "cost_buy_game": 100_000, "produce": "business_jet3_stage1", "room_ids": [0]},
                "business_jet3_stage5": {"superclass": "airport_transport_factory_base", "type_id": 10090035, "cost_sell_game": 20_000, "room_ids": [0]},
                "business_jet4_buildsite_real": {"superclass": "airport_transport_factory_base", "type_id": 10090036, "cost_buy_real": 3, "produce": "business_jet4_stage1", "room_ids": [0]},
                "business_jet4_stage5": {"superclass": "airport_transport_factory_base", "type_id": 10090041, "cost_sell_game": 20_000, "room_ids": [0]},
                "vip_jet": {"superclass": "airport_transport_factory_base", "type_id": 10071416, "room_ids": [0]},
            }
        )
        self.catalog_path = self.root / "catalog.json"
        self.catalog_path.write_text(json.dumps(cat), encoding="utf-8")
        self.template = b'<country gold="100" coins="500000"><field/></country>'
        self._open()

    def _open(self) -> None:
        self.auth = LocalAuthority(
            self.root / "city.db",
            legacy_catalog_path=self.catalog_path,
            clock_source=lambda: self.now,
            default_city_template=self.template,
        )
        self.addCleanup(self.auth.close)

    def _r0_planes(self, pid: str) -> dict[str, dict]:
        from megapolis_local_service.repository import CityRepository

        city = self.auth.get_city(pid, room_id=0)
        return {
            o["type_name"]: o
            for o in city["objects"]
            if o["type_name"] in CityRepository._ROOM0_NEW_AIRPORT_PLANE_ALL_TYPES_TO_BASE
        }

    def test_progressive_unlock_preserves_inflight_and_promotes_on_landing(self) -> None:
        pid = "apk_new_airport_prog"
        self.auth.open_legacy_session(pid)
        coins_start = self.auth.get_city(pid, room_id=0)["profile"]["coins"]

        # Without runway, big_airport_stage1 alone spawns nothing.
        with self.auth.repo.transaction():
            self.auth.repo.upsert_object(pid, "7001", type_name="big_airport_stage1", x=-5, y=-44, room_id=0, object_state="2")
        self.auth.open_legacy_session(pid)
        self.assertEqual(self._r0_planes(pid), {})

        # Adding runway unlocks ONLY big_airport_stage1 slots (passenger_airplane3 & 4) for free.
        with self.auth.repo.transaction():
            self.auth.repo.upsert_object(pid, "7002", type_name="big_airport_runway_stage1", x=3, y=-56, room_id=0, object_state="2")
        self.auth.open_legacy_session(pid)
        p_s1 = self._r0_planes(pid)
        self.assertEqual(set(p_s1), {"passenger_airplane3_stage5", "passenger_airplane4_stage5"})
        self.assertEqual((p_s1["passenger_airplane3_stage5"]["x"], p_s1["passenger_airplane3_stage5"]["y"], p_s1["passenger_airplane3_stage5"]["level"]), (-1, -40, 6))
        self.assertEqual((p_s1["passenger_airplane4_stage5"]["x"], p_s1["passenger_airplane4_stage5"]["y"], p_s1["passenger_airplane4_stage5"]["level"]), (-1, -36, 6))
        self.assertEqual(self.auth.get_city(pid, room_id=0)["profile"]["coins"], coins_start)

        # Live upgrade big_airport_stage1 -> stage2 immediately pre-builds stage2 slots & flags field sync.
        up = self.auth.apply_legacy_batch(
            pid,
            [{"command": "complete_build_without_materials", "cmd_id": "1", "item_id": "7001", "room_id": 0, "uxtime": str(self.now)}],
            room_id=0,
        )
        self.assertTrue(up["field_sync_required"])
        self.assertEqual(
            set(self._r0_planes(pid)),
            {
                "passenger_airplane3_stage5",
                "passenger_airplane4_stage5",
                "passenger_airplane8_stage5",
                "passenger_airplane9_stage5",
                "business_jet1_stage5",
            },
        )

        # Full stage4 airport with existing in-flight stage5, idle buildsite_real, in-flight non-maxed cargo, and vip_jet.
        pid2 = "apk_new_airport_full"
        self.auth.open_legacy_session(pid2)
        with self.auth.repo.transaction():
            self.auth.repo.upsert_object(pid2, "8001", type_name="big_airport_stage4", x=-5, y=-44, room_id=0, object_state="2")
            self.auth.repo.upsert_object(pid2, "8002", type_name="big_airport_runway_stage4", x=3, y=-56, room_id=0, object_state="2")
            self.auth.repo.upsert_object(pid2, "8003", type_name="cargo_terminal_stage4", x=13, y=-24, room_id=0, object_state="2")
            self.auth.repo.upsert_object(pid2, "8004", type_name="cargo_terminal_second_stage4", x=32, y=-37, room_id=0, object_state="2")
            self.auth.repo.upsert_object(pid2, "8005", type_name="cargo_terminal_third_stage4", x=14, y=-44, room_id=0, object_state="2")
            self.auth.repo.upsert_object(
                pid2, "8101", type_name="passenger_airplane1_stage5", x=-1, y=-44, room_id=0,
                level=6, object_state="3", contract_id="economy_class_flight1",
                process_end_ms=(self.now + 7200) * 1000,
                extra_attrs={"route_length": "4", "route_stops": 4},
            )
            self.auth.repo.upsert_object(
                pid2, "8102", type_name="passenger_airplane4_buildsite_real", x=-1, y=-36, room_id=0,
                level=1, object_state="2",
            )
            self.auth.repo.upsert_object(
                pid2, "8103", type_name="cargo_airplane1_stage2", x=8, y=-23, room_id=0,
                level=3, object_state="3", contract_id="res_express_delivery1",
                process_end_ms=(self.now + 7200) * 1000,
                extra_attrs={"resources": "10080510:5"},
            )
            self.auth.repo.upsert_object(
                pid2, "8104", type_name="vip_jet", x=7, y=-28, room_id=0,
                level=1, object_state="3", contract_id="royal_flight",
                process_end_ms=(self.now + 7200) * 1000,
            )

        coins_before_mig = self.auth.get_city(pid2, room_id=0)["profile"]["coins"]
        self.auth.open_legacy_session(pid2)
        planes = self._r0_planes(pid2)
        self.assertEqual(len(planes), 34)
        self.assertEqual(self.auth.get_city(pid2, room_id=0)["profile"]["coins"], coins_before_mig)

        # Existing in-flight stage5 preserved untouched.
        p1 = planes["passenger_airplane1_stage5"]
        self.assertEqual(p1["object_id"], "8101")
        self.assertEqual(p1["state"], "3")
        self.assertEqual(p1["contract_id"], "economy_class_flight1")
        self.assertEqual(p1["extra_attrs"]["route_length"], "4")

        # Existing idle buildsite_real upgraded in-place preserving object_id.
        p4 = planes["passenger_airplane4_stage5"]
        self.assertEqual(p4["object_id"], "8102")
        self.assertEqual(p4["level"], 6)
        self.assertEqual(p4["state"], "2")

        # Existing in-flight non-maxed cargo_airplane1_stage2 preserved until landing.
        self.assertIn("cargo_airplane1_stage2", planes)
        self.assertNotIn("cargo_airplane1_stage5", planes)
        self.assertEqual(planes["cargo_airplane1_stage2"]["object_id"], "8103")
        self.assertEqual(planes["cargo_airplane1_stage2"]["state"], "3")

        # vip_jet preserved untouched.
        vip = next(o for o in self.auth.get_city(pid2, room_id=0)["objects"] if o["object_id"] == "8104")
        self.assertEqual((vip["type_name"], vip["state"], vip["contract_id"]), ("vip_jet", "3", "royal_flight"))

        # Land cargo_airplane1_stage2 and pick -> pays out and immediately promotes in-place to stage5.
        self.now += 7200
        pick_res = self.auth.apply_legacy_batch(
            pid2,
            [{"command": "pick", "cmd_id": "1", "item_id": "8103", "room_id": 0, "uxtime": str(self.now)}],
            room_id=0,
        )
        self.assertTrue(pick_res["field_sync_required"])
        self.assertEqual(pick_res["applied"][0]["status"], "flight_picked")
        self.assertEqual(pick_res["applied"][0]["coins_gain"], 27_000 + 5 * 950)
        self.assertEqual(pick_res["applied"][0]["upgraded_to"], "cargo_airplane1_stage5")

        planes_after = self._r0_planes(pid2)
        self.assertEqual(len(planes_after), 34)
        self.assertTrue(all(k.endswith("_stage5") for k in planes_after))
        self.assertEqual(planes_after["cargo_airplane1_stage5"]["object_id"], "8103")
        self.assertEqual(planes_after["cargo_airplane1_stage5"]["level"], 6)

    def test_idempotency_sell_no_respawn_manual_rebuy_and_cancel_or_clean_promote(self) -> None:
        pid = "apk_new_airport_sell"
        self.auth.open_legacy_session(pid)
        with self.auth.repo.transaction():
            self.auth.repo.upsert_object(pid, "8201", type_name="big_airport_stage4", x=-5, y=-44, room_id=0, object_state="2")
            self.auth.repo.upsert_object(pid, "8202", type_name="big_airport_runway_stage4", x=3, y=-56, room_id=0, object_state="2")
            self.auth.repo.upsert_object(pid, "8203", type_name="cargo_terminal_stage4", x=13, y=-24, room_id=0, object_state="2")
            self.auth.repo.upsert_object(pid, "8204", type_name="cargo_terminal_second_stage4", x=32, y=-37, room_id=0, object_state="2")
            self.auth.repo.upsert_object(pid, "8205", type_name="cargo_terminal_third_stage4", x=14, y=-44, room_id=0, object_state="2")
            # In-flight and abandoned non-maxed planes to verify cancel & clean promotion.
            self.auth.repo.upsert_object(
                pid, "8210", type_name="passenger_airplane2_stage1", x=-1, y=-42, room_id=0,
                level=2, object_state="3", contract_id="economy_class_flight1",
                process_end_ms=(self.now + 7200) * 1000,
                extra_attrs={"route_length": "2", "route_stops": 2},
            )
            self.auth.repo.upsert_object(
                pid, "8211", type_name="passenger_airplane5_stage2", x=1, y=-37, room_id=0,
                level=3, object_state="5", contract_id="economy_class_flight1",
                process_end_ms=0,
            )

        self.auth.open_legacy_session(pid)
        first_ids = {k: v["object_id"] for k, v in self._r0_planes(pid).items()}
        self.assertEqual(len(first_ids), 34)
        self.assertIn("passenger_airplane2_stage1", first_ids)
        self.assertIn("passenger_airplane5_stage2", first_ids)

        # Cancel & clean promote their respective planes to stage5 immediately.
        r_cc = self.auth.apply_legacy_batch(
            pid,
            [
                {"command": "cancel", "cmd_id": "1", "item_id": "8210", "room_id": 0, "uxtime": str(self.now)},
                {"command": "clean", "cmd_id": "2", "item_id": "8211", "room_id": 0, "uxtime": str(self.now)},
            ],
            room_id=0,
        )
        self.assertTrue(r_cc["field_sync_required"])
        self.assertEqual(r_cc["applied"][0]["upgraded_to"], "passenger_airplane2_stage5")
        self.assertEqual(r_cc["applied"][1]["upgraded_to"], "passenger_airplane5_stage5")

        # Repeat login is idempotent.
        self.auth.open_legacy_session(pid)
        planes_34 = self._r0_planes(pid)
        self.assertEqual(len(planes_34), 34)
        self.assertTrue(all(k.endswith("_stage5") for k in planes_34))

        # Selling two planes persists across cold restart (sold slots do not resurrect).
        bj3_id = planes_34["business_jet3_stage5"]["object_id"]
        bj4_id = planes_34["business_jet4_stage5"]["object_id"]
        self.auth.apply_legacy_batch(
            pid,
            [
                {"command": "sell", "cmd_id": "1", "item_id": bj3_id, "room_id": 0, "uxtime": str(self.now)},
                {"command": "sell", "cmd_id": "2", "item_id": bj4_id, "room_id": 0, "uxtime": str(self.now)},
            ],
            room_id=0,
        )
        self.auth.close()
        self._open()
        self.auth.open_legacy_session(pid)
        planes_32 = self._r0_planes(pid)
        self.assertEqual(len(planes_32), 32)
        self.assertNotIn("business_jet3_stage5", planes_32)
        self.assertNotIn("business_jet4_stage5", planes_32)

        # Manual re-buy via coins or megabucks charges normal purchase price and lands directly at stage5.
        prof_before = self.auth.get_city(pid, room_id=0)["profile"]
        rebuy = self.auth.apply_legacy_batch(
            pid,
            [
                {"command": "create", "cmd_id": "1", "klass": "business_jet3_buildsite", "x": "-1", "y": "-22", "room_id": 0, "uxtime": str(self.now)},
                {"command": "create", "cmd_id": "2", "klass": "business_jet4_buildsite_real", "x": "2", "y": "-25", "room_id": 0, "uxtime": str(self.now)},
            ],
            room_id=0,
        )
        self.assertTrue(rebuy["field_sync_required"])
        self.assertEqual(rebuy["applied"][0]["type_name"], "business_jet3_stage5")
        self.assertEqual(rebuy["applied"][1]["type_name"], "business_jet4_stage5")
        prof_after = self.auth.get_city(pid, room_id=0)["profile"]
        self.assertEqual(prof_after["coins"], prof_before["coins"] - 100_000)
        self.assertEqual(prof_after["gold"], prof_before["gold"] - 3)
        planes_back = self._r0_planes(pid)
        self.assertEqual(len(planes_back), 34)
        self.assertEqual(planes_back["business_jet3_stage5"]["level"], 6)
        self.assertEqual(planes_back["business_jet4_stage5"]["level"], 6)


if __name__ == "__main__":
    unittest.main()
