from __future__ import annotations

import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from megapolis_local_service.domain import LocalAuthority
from megapolis_local_service.legacy_xml import city_to_xml, command_ack_to_xml


def _synthetic_trade_port_catalog() -> dict:
    """Minimal self-contained catalog for Room-1 Trade Port & High-Tech Plant tests."""
    return {
        "objects": {
            "industrial_complex_port_buildsite": {
                "superclass": "industrial_complex_port_base",
                "type_id": 10010002,
                "room_ids": [1],
                "produce": "industrial_complex_port_stage1",
                "materials": {"steel": 2},
            },
            "industrial_complex_port_stage1": {
                "superclass": "industrial_complex_port_base",
                "type_id": 10010004,
                "room_ids": [1],
                "station_capacity": 1,
                "produce": "industrial_complex_port_stage2",
                "materials": {"industrial_complex_license": 10},
            },
            "industrial_complex_port_stage2": {
                "superclass": "industrial_complex_port_base",
                "type_id": 10010005,
                "room_ids": [1],
                "station_capacity": 2,
                "produce": "industrial_complex_port_stage3",
                "materials": {"industrial_complex_license": 20},
            },
            "industrial_complex_port_stage3": {
                "superclass": "industrial_complex_port_base",
                "type_id": 10010006,
                "room_ids": [1],
                "station_capacity": 3,
            },
            "industrial_complex_port_ship1": {
                "superclass": "industrial_complex_port_ship_base",
                "type_id": 10010011,
                "room_ids": [1],
                "abandoned_length": 3_600_000,
                "dirty_length": 3_600_000,
            },
            "industrial_complex_port_ship2": {
                "superclass": "industrial_complex_port_ship_base",
                "type_id": 10010013,
                "room_ids": [1],
                "abandoned_length": 3_600_000,
                "dirty_length": 3_600_000,
            },
            "industrial_complex_port_ship3": {
                "superclass": "industrial_complex_port_ship_base",
                "type_id": 10010015,
                "room_ids": [1],
                "abandoned_length": 3_600_000,
                "dirty_length": 3_600_000,
            },
            "industrial_complex_license": {
                "superclass": "city_object_base",
                "type_id": 1015885,
                "cost_buy_real": 10,
                "shop_department": "materials",
            },
            "paper_res": {
                "superclass": "city_object_base",
                "type_id": 10010016,
                "mining_sell_value": 220,
                "mining_storage": "mining_resource_capacity",
                "cost_buy_real_num": 900,
                "cost_buy_real_den": 1000,
            },
            "graphite_res": {
                "superclass": "city_object_base",
                "type_id": 10010017,
                "mining_sell_value": 250,
                "mining_storage": "mining_resource_capacity",
                "cost_buy_real_num": 990,
                "cost_buy_real_den": 1000,
            },
            "timber_res": {
                "superclass": "city_object_base",
                "type_id": 10010018,
                "mining_sell_value": 310,
                "mining_storage": "mining_resource_capacity",
                "cost_buy_real_num": 1015,
                "cost_buy_real_den": 1000,
            },
            "chips_res": {
                "superclass": "city_object_base",
                "type_id": 10010023,
                "mining_sell_value": 1340,
                "mining_storage": "mining_resource_capacity",
                "cost_buy_real_num": 1890,
                "cost_buy_real_den": 1000,
            },
            "microchips_res": {
                "superclass": "city_object_base",
                "type_id": 10010027,
                "mining_sell_value": 3450,
                "mining_storage": "mining_resource_capacity",
                "cost_buy_real_num": 0,
                "cost_buy_real_den": 0,
            },
            "pulp_paper_mill_stage1": {
                "superclass": "shipping_resources_factory_base",
                "type_id": 23337,
                "room_ids": [1],
            },
            "graphite_plant_stage2": {
                "superclass": "shipping_resources_factory_base",
                "type_id": 23344,
                "room_ids": [1],
            },
            "woodworking_plant_stage3": {
                "superclass": "shipping_resources_factory_base",
                "type_id": 23351,
                "room_ids": [1],
            },
            "high_tech_plant_stage3": {
                "superclass": "shipping_resources_factory_base",
                "type_id": 23405,
                "room_ids": [1],
                "contracts": ["microchips_contract_level1"],
            },
            "microchips_contract_level1": {
                "superclass": "contract_base",
                "type_id": 23440,
                "stage_length": 18_000_000,
                "build_exp": 520,
                "action_rules": [
                    {
                        "put": [
                            {"item": "chips_res", "qty": -10},
                            {"item": "industrial_complex_license", "qty": -2},
                        ],
                        "pick": [
                            {"item": "microchips_res", "qty": 8},
                            {"item": "exp", "qty": 520},
                        ],
                    }
                ],
            },
        },
        "configs": {},
    }


class IndustrialTradePortTests(unittest.TestCase):
    """Zero-dependency synthetic mechanism tests for Room-1 Trade Port bulk carriers."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "trade_port.db"
        self.cat_path = self.root / "catalog.json"
        self.cat_path.write_text(json.dumps(_synthetic_trade_port_catalog()), encoding="utf-8")
        self.clock = [1_700_000_000]
        self.authority = self._open_authority()

    def tearDown(self) -> None:
        self.authority.close()
        self._tmp.cleanup()

    def _open_authority(self) -> LocalAuthority:
        return LocalAuthority(
            self.db_path,
            legacy_catalog_path=self.cat_path,
            clock_source=lambda: self.clock[0],
        )

    def _cmd(self, pid: str, cmd_id: int, command: str, **params: object) -> dict:
        return self.authority.apply_gateway_legacy_batch(
            pid,
            [{"cmd_id": cmd_id, "command": command, "uxtime": self.clock[0], "room_id": "1", **params}],
            room_id=1,
        )

    def _seed_room1_port_and_factories(self, pid: str, port_type: str = "industrial_complex_port_stage1") -> dict[str, str]:
        self.authority.ensure_profile(pid)
        ids: dict[str, str] = {}
        with self.authority.repo.transaction():
            self.authority.repo.mark_room_unlocked(pid, 1)
            self.authority.repo.set_active_room(pid, 1)
            self.authority.repo.add_profile_rewards(pid, coins_delta=500_000, gold_delta=500)
            for key, tname, x, y in (
                ("port", port_type, -18, 38),
                ("paper", "pulp_paper_mill_stage1", 118, 41),
                ("graphite", "graphite_plant_stage2", 126, 96),
                ("wood", "woodworking_plant_stage3", 148, 38),
                ("hightech", "high_tech_plant_stage3", 32, 125),
            ):
                oid = self.authority.repo.allocate_object_id(pid)
                self.authority.repo.upsert_object(
                    pid, oid, type_name=tname, x=x, y=y, room_id=1, object_state="2"
                )
                ids[key] = oid
        return ids

    def test_port_upgrade_and_legacy_save_spawn_bulk_carriers(self) -> None:
        pid = "apk_port_spawn"
        ids = self._seed_room1_port_and_factories(pid, port_type="industrial_complex_port_buildsite")

        # Buildsite has no ships yet.
        city0 = self.authority.ensure_profile(pid, room_id=1)
        self.assertEqual([o for o in city0["objects"] if "port_ship" in o["type_name"]], [])

        # Upgrade buildsite -> stage1 spawns ship1 at (-29, 40) with field_sync_required.
        r1 = self._cmd(pid, 1, "complete_build_without_materials", item_id=ids["port"])
        self.assertEqual(r1["applied"][0]["to_type"], "industrial_complex_port_stage1")
        self.assertEqual(r1["applied"][0]["spawned_ships"], ["industrial_complex_port_ship1"])
        self.assertTrue(r1["field_sync_required"])

        # Upgrade stage1 -> stage2 -> stage3 spawns ship2 and ship3 at exact ABBA2 coordinates.
        r2 = self._cmd(pid, 2, "complete_build_without_materials", item_id=ids["port"])
        self.assertEqual(r2["applied"][0]["spawned_ships"], ["industrial_complex_port_ship2"])
        r3 = self._cmd(pid, 3, "complete_build_without_materials", item_id=ids["port"])
        self.assertEqual(r3["applied"][0]["spawned_ships"], ["industrial_complex_port_ship3"])

        ships = {
            o["type_name"]: (o["x"], o["y"], o["state"])
            for o in self.authority.get_city(pid, room_id=1)["objects"]
            if o["type_name"].startswith("industrial_complex_port_ship")
        }
        self.assertEqual(
            ships,
            {
                "industrial_complex_port_ship1": (-29, 40, "2"),
                "industrial_complex_port_ship2": (-29, 46, "2"),
                "industrial_complex_port_ship3": (-29, 51, "2"),
            },
        )

        # Older save already at stage3 receives all 3 ships idempotently on ensure_profile.
        pid_old = "apk_port_legacy_stage3"
        self._seed_room1_port_and_factories(pid_old, port_type="industrial_complex_port_stage3")
        city_old = self.authority.ensure_profile(pid_old, room_id=1)
        ship_names = sorted(
            o["type_name"] for o in city_old["objects"] if o["type_name"].startswith("industrial_complex_port_ship")
        )
        self.assertEqual(
            ship_names,
            [
                "industrial_complex_port_ship1",
                "industrial_complex_port_ship2",
                "industrial_complex_port_ship3",
            ],
        )
        # Second ensure_profile must not duplicate ships.
        city_old2 = self.authority.ensure_profile(pid_old, room_id=1)
        self.assertEqual(
            len([o for o in city_old2["objects"] if o["type_name"].startswith("industrial_complex_port_ship")]),
            3,
        )

    def test_full_order_load_send_license_to_hightech_and_cold_restart(self) -> None:
        pid = "apk_port_full_loop"
        ids = self._seed_room1_port_and_factories(pid, port_type="industrial_complex_port_stage1")
        city = self.authority.ensure_profile(pid, room_id=1)
        ship = next(o for o in city["objects"] if o["type_name"] == "industrial_complex_port_ship1")
        ship_id = ship["object_id"]

        # 1. Generate order -> ACK XML carries <shipping_resources>{...}</shipping_resources>
        # and full city XML never leaks internal shipping_order attr onto <industrial_complex_port_ship1>.
        r_gen = self._cmd(
            pid, 1, "shipping_resources_generate",
            item_id=ship_id, ship_name="industrial_complex_port_ship1", shipping_resources="1",
        )
        self.assertEqual(r_gen["applied"][0]["status"], "shipping_order_generated")
        self.assertTrue(r_gen["shipping_resources_sync_required"])
        ack_gen = ET.fromstring(
            command_ack_to_xml(
                pid,
                r_gen["server_time"],
                city=r_gen["city"],
                include_shipping_resources=r_gen["shipping_resources_sync_required"],
                type_id_resolver=self.authority.type_id_for,
            )
        )
        sr_el = ack_gen.find("./shipping_resources")
        self.assertIsNotNone(sr_el)
        assert sr_el is not None and sr_el.text is not None
        orders = json.loads(sr_el.text)
        order = orders["industrial_complex_port_ship1"]
        self.assertEqual(order["type"], "industrial")
        self.assertEqual(order["time"], 43_200)
        self.assertEqual(len(order["slots"]), 3)
        expected_lic = int(order["rewards"]["industrial_complex_license"])
        expected_exp = int(order["rewards"]["exp"])
        self.assertGreaterEqual(expected_lic, 3)
        self.assertGreater(expected_exp, 0)

        full_xml = ET.fromstring(
            city_to_xml(self.authority.get_city(pid, room_id=1), type_id_resolver=self.authority.type_id_for)
        )
        ship_el = full_xml.find(f"./field/industrial_complex_port_ship1[@id='{ship_id}']")
        self.assertIsNotNone(ship_el)
        assert ship_el is not None
        self.assertNotIn("shipping_order", ship_el.attrib)
        self.assertNotIn("shipping_order_seq", ship_el.attrib)

        # 2. Activate ship -> state 2 -> 3 with 12h countdown.
        r_act = self._cmd(pid, 2, "industrial_ship_activate", item_id=ship_id, shipping_resources="1")
        self.assertEqual(r_act["applied"][0]["status"], "industrial_ship_activated")
        self.assertEqual(self.authority.repo.require_object(pid, ship_id)["object_state"], "3")
        self.assertEqual(
            int(self.authority.repo.require_object(pid, ship_id)["process_end_ms"]),
            (self.clock[0] + 43_200) * 1000,
        )

        # Seed resources: full stock for slot 0 & 2, partial shortage (3 missing) for slot 1.
        slot_names = [self.authority.catalog_registry.resolve_type_name(s["item_id"]) for s in order["slots"]]
        slot_qtys = [int(s["quantity"]) for s in order["slots"]]
        with self.authority.repo.transaction():
            self.authority.repo.set_resource(pid, slot_names[0], slot_qtys[0] + 5)
            self.authority.repo.set_resource(pid, slot_names[1], max(0, slot_qtys[1] - 3))
            self.authority.repo.set_resource(pid, slot_names[2], slot_qtys[2])
            self.authority.repo.set_resource(pid, "chips_res", 20)

        # 3a. Load slot 0 using resources (buy_real=0) -> deducts resource, credits coins.
        coins_before = int(self.authority.repo.require_profile(pid)["coins"])
        r_load0 = self._cmd(
            pid, 3, "shipping_resources_load",
            ship_id=ship_id, slot="0", buy_real="0", shipping_resources="1",
        )
        self.assertEqual(r_load0["applied"][0]["status"], "shipping_slot_loaded")
        self.assertEqual(self.authority.repo.get_resource(pid, slot_names[0]), 5)
        expected_coins0 = slot_qtys[0] * self.authority.catalog_registry.resource_pick_cost(slot_names[0])
        self.assertEqual(int(self.authority.repo.require_profile(pid)["coins"]), coins_before + expected_coins0)

        # 3b. Wrong buy_real on slot 1 rejected without mutating gold/resource/ok.
        missing1 = slot_qtys[1] - self.authority.repo.get_resource(pid, slot_names[1])
        expected_gold1 = self.authority.catalog_registry.cost_buy_real_ex(slot_names[1], missing1)
        self.assertGreater(expected_gold1, 0)
        r_bad = self._cmd(
            pid, 4, "shipping_resources_load",
            ship_id=ship_id, slot="1", buy_real="0", shipping_resources="1",
        )
        self.assertEqual(r_bad["applied"][0]["status"], "rejected_buy_real_mismatch")
        self.assertTrue(r_bad["needs_resync"])

        # 3c. Correct buy_real on slot 1 succeeds, consumes available stock + gold, awards coins.
        gold_before = int(self.authority.repo.require_profile(pid)["gold"])
        r_load1 = self._cmd(
            pid, 5, "shipping_resources_load",
            ship_id=ship_id, slot="1", buy_real=str(expected_gold1), shipping_resources="1",
        )
        self.assertEqual(r_load1["applied"][0]["status"], "shipping_slot_loaded")
        self.assertEqual(int(self.authority.repo.require_profile(pid)["gold"]), gold_before - expected_gold1)
        self.assertEqual(self.authority.repo.get_resource(pid, slot_names[1]), 0)

        # Cannot skip once at least one slot is loaded.
        r_skip_fail = self._cmd(pid, 6, "industrial_ship_skip", item_id=ship_id, shipping_resources="1")
        self.assertEqual(r_skip_fail["applied"][0]["status"], "rejected_ship_slots_not_empty")

        # Cold restart mid-loading preserves loaded slot flags (`ok=1,1,0`).
        self.authority.close()
        self.authority = self._open_authority()
        reloaded_order = self.authority.get_city(pid, room_id=1)["shipping_resources"]["industrial_complex_port_ship1"]
        self.assertEqual([s["ok"] for s in reloaded_order["slots"]], [1, 1, 0])

        # 3d. Load slot 2 -> all 3 slots ok=1.
        r_load2 = self._cmd(
            pid, 7, "shipping_resources_load",
            ship_id=ship_id, slot="2", buy_real="0", shipping_resources="1",
        )
        self.assertEqual(r_load2["applied"][0]["status"], "shipping_slot_loaded")

        # 4. Send ship (`industrial_ship_start`) -> awards licenses to barn + exp, state 3 -> 4 (1h).
        exp_before = int(self.authority.repo.require_profile(pid)["exp"])
        r_start = self._cmd(pid, 8, "industrial_ship_start", item_id=ship_id, shipping_resources="1")
        self.assertEqual(r_start["applied"][0]["status"], "industrial_ship_started")
        self.assertTrue(r_start["applied"][0]["order_complete"])
        self.assertEqual(r_start["applied"][0]["license_gain"], expected_lic)
        self.assertTrue(r_start["barn_sync_required"])
        self.assertEqual(int(self.authority.repo.require_profile(pid)["exp"]), exp_before + expected_exp)
        self.assertEqual(self.authority.repo.require_object(pid, ship_id)["object_state"], "4")
        self.assertEqual(self.authority.get_city(pid, room_id=1)["shipping_resources"], {})

        ack_start = ET.fromstring(
            command_ack_to_xml(
                pid,
                r_start["server_time"],
                city=r_start["city"],
                include_barn=r_start["barn_sync_required"],
                include_shipping_resources=r_start["shipping_resources_sync_required"],
                type_id_resolver=self.authority.type_id_for,
            )
        )
        lic_barn_el = ack_start.find("./barn/industrial_complex_license[@id='1015885']")
        self.assertIsNotNone(lic_barn_el)
        assert lic_barn_el is not None
        self.assertEqual(lic_barn_el.attrib.get("quantity"), str(expected_lic))

        # 5. End-to-end payoff: High-Tech Plant starts `microchips_contract_level1`
        # consuming 2 earned licenses from barn + 10 chips_res with 0 gold spent.
        gold_before_ht = int(self.authority.repo.require_profile(pid)["gold"])
        r_ht = self._cmd(
            pid, 9, "put",
            item_id=ids["hightech"], contract_id="microchips_contract_level1",
        )
        self.assertEqual(r_ht["applied"][0]["status"], "contract_started")
        self.assertEqual(int(self.authority.repo.require_profile(pid)["gold"]), gold_before_ht)
        self.assertEqual(
            int(self.authority.repo.get_barn_item(pid, "industrial_complex_license")["quantity"]),
            expected_lic - 2,
        )
        self.assertEqual(self.authority.repo.get_resource(pid, "chips_res"), 10)

    def test_skip_force_partial_send_and_timer_expiries(self) -> None:
        pid = "apk_port_timers"
        self._seed_room1_port_and_factories(pid, port_type="industrial_complex_port_stage1")
        ship = next(
            o for o in self.authority.ensure_profile(pid, room_id=1)["objects"]
            if o["type_name"] == "industrial_complex_port_ship1"
        )
        ship_id = ship["object_id"]

        # Skip when empty -> state 5 (dirty, 1h cooldown).
        self._cmd(pid, 1, "shipping_resources_generate", item_id=ship_id, ship_name="industrial_complex_port_ship1")
        self._cmd(pid, 2, "industrial_ship_activate", item_id=ship_id)
        r_skip = self._cmd(pid, 3, "industrial_ship_skip", item_id=ship_id, shipping_resources="1")
        self.assertEqual(r_skip["applied"][0]["status"], "industrial_ship_skipped")
        self.assertEqual(self.authority.repo.require_object(pid, ship_id)["object_state"], "5")

        # Force return from state 5 -> deducts contract_force gold, state -> 2.
        gold_before = int(self.authority.repo.require_profile(pid)["gold"])
        r_force = self._cmd(pid, 4, "industrial_ship_force", item_id=ship_id)
        self.assertEqual(r_force["applied"][0]["status"], "industrial_ship_forced")
        self.assertGreater(r_force["applied"][0]["gold_spent"], 0)
        self.assertEqual(
            int(self.authority.repo.require_profile(pid)["gold"]),
            gold_before - r_force["applied"][0]["gold_spent"],
        )
        self.assertEqual(self.authority.repo.require_object(pid, ship_id)["object_state"], "2")

        # Partial load (1 of 3) + send -> state 4, NO license reward.
        self._cmd(pid, 5, "shipping_resources_generate", item_id=ship_id, ship_name="industrial_complex_port_ship1")
        self._cmd(pid, 6, "industrial_ship_activate", item_id=ship_id)
        order = self.authority.get_city(pid, room_id=1)["shipping_resources"]["industrial_complex_port_ship1"]
        res0 = self.authority.catalog_registry.resolve_type_name(order["slots"][0]["item_id"])
        with self.authority.repo.transaction():
            self.authority.repo.set_resource(pid, res0, int(order["slots"][0]["quantity"]))
        self._cmd(pid, 7, "shipping_resources_load", ship_id=ship_id, slot="0", buy_real="0")
        r_part = self._cmd(pid, 8, "industrial_ship_start", item_id=ship_id)
        self.assertEqual(r_part["applied"][0]["status"], "industrial_ship_started")
        self.assertFalse(r_part["applied"][0]["order_complete"])
        self.assertEqual(r_part["applied"][0]["license_gain"], 0)
        self.assertIsNone(self.authority.repo.get_barn_item(pid, "industrial_complex_license"))

        # Pre-generation during state 4 cooldown keeps state=4 & timer intact, and
        # the pre-generated order survives the 4 -> 2 dock arrival transition.
        r_pregen = self._cmd(
            pid, 80, "shipping_resources_generate",
            item_id=ship_id, ship_name="industrial_complex_port_ship1", shipping_resources="1",
        )
        self.assertEqual(r_pregen["applied"][0]["status"], "shipping_order_generated")
        self.assertEqual(self.authority.repo.require_object(pid, ship_id)["object_state"], "4")
        self.assertIn("industrial_complex_port_ship1", self.authority.get_city(pid, room_id=1)["shipping_resources"])

        # Advance 1h -> state 4 expires cleanly to state 2 keeping pre-generated order.
        self.clock[0] += 3600
        self.authority.ensure_profile(pid, room_id=1)
        self.assertEqual(self.authority.repo.require_object(pid, ship_id)["object_state"], "2")
        self.assertIn("industrial_complex_port_ship1", self.authority.get_city(pid, room_id=1)["shipping_resources"])

        # Incomplete state 3 expires after 12h -> state 5 (1h remaining), then +1h -> state 2.
        self._cmd(pid, 9, "shipping_resources_generate", item_id=ship_id, ship_name="industrial_complex_port_ship1")
        self._cmd(pid, 10, "industrial_ship_activate", item_id=ship_id)
        self.clock[0] += 43_200 + 600
        self.authority.ensure_profile(pid, room_id=1)
        row_dirty = self.authority.repo.require_object(pid, ship_id)
        self.assertEqual(row_dirty["object_state"], "5")
        self.assertEqual(self.authority.get_city(pid, room_id=1)["shipping_resources"], {})
        self.clock[0] += 3600
        self.authority.ensure_profile(pid, room_id=1)
        self.assertEqual(self.authority.repo.require_object(pid, ship_id)["object_state"], "2")

        # Fully loaded state 3 expires after 12h -> auto-grants licenses to barn & moves to state 4!
        self._cmd(pid, 11, "shipping_resources_generate", item_id=ship_id, ship_name="industrial_complex_port_ship1")
        self._cmd(pid, 12, "industrial_ship_activate", item_id=ship_id)
        order2 = self.authority.get_city(pid, room_id=1)["shipping_resources"]["industrial_complex_port_ship1"]
        expected_lic2 = int(order2["rewards"]["industrial_complex_license"])
        for idx, slot in enumerate(order2["slots"]):
            rname = self.authority.catalog_registry.resolve_type_name(slot["item_id"])
            with self.authority.repo.transaction():
                self.authority.repo.set_resource(pid, rname, int(slot["quantity"]))
            self._cmd(pid, 13 + idx, "shipping_resources_load", ship_id=ship_id, slot=str(idx), buy_real="0")
        self.clock[0] += 43_200 + 600
        self.authority.ensure_profile(pid, room_id=1)
        self.assertEqual(self.authority.repo.require_object(pid, ship_id)["object_state"], "4")
        self.assertEqual(
            int(self.authority.repo.get_barn_item(pid, "industrial_complex_license")["quantity"]),
            expected_lic2,
        )


if __name__ == "__main__":
    unittest.main()
