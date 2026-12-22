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


if __name__ == "__main__":
    unittest.main()
