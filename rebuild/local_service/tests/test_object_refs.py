"""4.07 field references, independent of the player's database and downloaded assets."""

import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

from megapolis_local_service import LocalAuthority
from megapolis_local_service.legacy_xml import city_to_xml, command_ack_to_xml


def command(number, name, **fields):
    return {"cmd_id": number, "command": name, **fields}


def create(number, klass, x=44, y=44, **fields):
    return command(number, "create", klass=klass, x=x, y=y, **fields)


class FieldReferenceTests(unittest.TestCase):
    pid = "apk_refs"
    ref = "-1044088"  # (44, 44)

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "isolated.db"
        self.open_db()
        self.auth.open_legacy_session(self.pid)

    def open_db(self):
        self.auth = LocalAuthority(
            self.path, clock_source=lambda: 1700000000,
            default_city_template=b'<country gold="500" coins="500000"><field/></country>',
        )
        self.addCleanup(self.auth.close)

    def send(self, *commands):
        return self.auth.apply_legacy_batch(self.pid, list(commands))

    def test_same_batch_upgrades_retry_and_xml(self):
        commands = [
            create(1, "passenger_airplane1_buildsite"),
            command(2, "buy_all_materials", item_id=self.ref, klass="passenger_airplane1_buildsite"),
            command(3, "buy_all_materials", item_id=self.ref, klass="passenger_airplane1_stage1"),
        ]
        result = self.send(*reversed(commands))
        self.assertEqual([a["status"] for a in result["applied"]], ["created", "upgraded", "upgraded"])
        oid = result["applied"][0]["object_id"]
        self.assertEqual(commands[1]["item_id"], self.ref)
        self.assertFalse(result["needs_resync"])
        retry = self.send(*commands)
        self.assertEqual(retry["skipped"], [1, 2, 3])
        self.assertEqual(retry["city"]["profile"]["gold"], result["city"]["profile"]["gold"])
        self.assertEqual(retry["city"]["profile"]["exp"], result["city"]["profile"]["exp"])
        xml = command_ack_to_xml(self.pid, retry["server_time"], city=retry["city"],
                                 include_field=retry["field_sync_required"])
        self.assertEqual(ET.fromstring(xml).find("./field/passenger_airplane1_stage2").get("id"), oid)

    def test_ship_departure_clears_the_berth_and_awards_one_lighthouse(self):
        oid = "8645497"
        self.auth.repo.upsert_object(self.pid, oid, type_name="ship_event_stage4", x=64, y=18, level=7)
        confirmation = command(1, "replace", item_id=oid, klass="ship_event_stage4", x=64, y=18)
        first = self.send(confirmation)
        self.assertEqual(first["applied"][0]["status"], "ship_departed")
        self.assertEqual(first["city"]["inventory"].get("mayak"), 1)

        replay = self.send(confirmation)
        self.assertEqual(replay["skipped"], [1])
        xml = command_ack_to_xml(
            self.pid, replay["server_time"], city=replay["city"], include_field=replay["field_sync_required"],
            type_id_resolver={"mayak": 12489}.get,
        )
        country = ET.fromstring(xml)
        self.assertEqual(country.find("./barn/mayak[@id='12489']").get("quantity"), "1")
        self.assertIsNone(country.find("./field/ship_event_stage4"))
        self.assertEqual(country.find("./field/ship_event_departed").get("id"), oid)

        self.auth.close()
        self.open_db()
        self.auth.begin_legacy_session(self.pid)
        stale_create = create(2, "ship_event_stage1", 64, 18)
        result = self.send(confirmation, stale_create)
        self.assertEqual([a["status"] for a in result["applied"]], ["ship_already_departed"] * 2)
        self.assertEqual(result["city"]["inventory"].get("mayak"), 1)

        # The 4.07 barn tool can send a drag location instead of the fixed anchor.
        repo = self.auth.repo
        repo.upsert_object(self.pid, "8645510", type_name="free_road", x=69, y=18)
        blocked = self.send(command(3, "receive_item_from_barn", klass="mayak", x=60, y=37))
        self.assertEqual(blocked["applied"][0]["status"], "fixed_site_unavailable")
        self.assertEqual(blocked["city"]["inventory"]["mayak"], 1)
        repo.delete_object(self.pid, "8645510")

        placement = command(4, "receive_item_from_barn", klass="mayak", x=60, y=37, rotation=1)
        placed = self.send(placement)
        self.assertEqual(placed["applied"][0]["status"], "placed_from_barn")
        self.assertNotIn("mayak", placed["city"]["inventory"])
        lighthouse_id = placed["applied"][0]["object_id"]
        self.assertEqual(self.send(placement)["skipped"], [4])
        self.assertEqual(self.send(command(5, "move", item_id=lighthouse_id, x=60, y=37))["applied"][0]["status"],
                         "fixed_position")

        # A save made with the previous barn behavior is corrected on load.
        repo.update_object(self.pid, lighthouse_id, x=60, y=37, rotation=1)
        self.auth.close()
        self.open_db()
        self.auth.open_legacy_session(self.pid)
        lighthouse = self.auth.repo.get_object(self.pid, lighthouse_id)
        self.assertEqual((lighthouse["room_id"], lighthouse["x"], lighthouse["y"], lighthouse["rotation"]),
                         (0, 68, 17, 0))

    def test_shared_material_goes_to_original_site(self):
        result = self.send(
            create(1, "bridge_buildsite"), create(2, "bridge_buildsite", 45, 44),
            command(3, "apply", item_id=self.ref, klass="brick"),
        )
        first, second, applied = result["applied"]
        self.assertEqual(applied["item_id"], first["object_id"])
        self.assertIsNone(self.auth.repo.get_object(self.pid, second["object_id"])["input_fill"])
        self.assertEqual(result["city"]["profile"]["gold"], 499)

    def test_flight_chain_and_competing_plane(self):
        r = self.send(
            create(1, "passenger_airplane1_buildsite", -1, -44),
            create(2, "passenger_airplane1_buildsite"),
            command(3, "put", item_id="-998912", klass="air_walk1"),
            command(4, "force_contract", item_id="-998912"),
            command(5, "pick", item_id="-998912"),
        )
        first, _, put, force, pick = r["applied"]
        self.assertEqual([a["status"] for a in (put, force, pick)],
                         ["flight_dispatched", "contract_forced", "flight_picked"])
        self.assertTrue(all(a["item_id"] == first["object_id"] for a in (put, force, pick)))
        self.assertTrue(all(o["remaining_ms"] == 0 for o in r["city"]["objects"]))

    def test_cross_batch_reopen_move_reuse_and_epoch(self):
        first = self.send(create(1, "bridge_buildsite"))
        oid = first["applied"][0]["object_id"]
        self.auth.close()
        self.open_db()
        self.send(command(2, "move", item_id=self.ref, x=39, y=43))
        self.assertEqual(self.auth.repo.get_object(self.pid, oid)["x"], 39)
        result = self.send(command(3, "apply", object_id=self.ref, klass="brick"))
        self.assertEqual(result["applied"][0]["item_id"], oid)
        # Two generations with the same wire identity cannot be disambiguated.
        result = self.send(create(4, "bridge_buildsite"), command(5, "sell", item_id=self.ref))
        self.assertTrue(result["needs_resync"])
        self.assertEqual(len(result["city"]["objects"]), 2)
        self.auth.begin_legacy_session(self.pid)
        result = self.send(command(1, "apply", item_id=self.ref, klass="rope"))
        self.assertTrue(result["needs_resync"])
        self.assertEqual(result["city"]["profile"]["gold"], 499)

    def test_unknown_refs_cannot_consume_gifts_or_modify_a_similar_building(self):
        gift = self.auth.repo.add_gift(self.pid, "900001", "brick")
        self.send(create(1, "bridge_buildsite", 40, 40))
        cmds = [command(2, "apply_gift", gift_id=gift, item_id=self.ref, klass="brick"),
                command(3, "move", item_id=self.ref, x=5, y=6)]
        result = self.send(*cmds)
        self.assertTrue(all(a.get("needs_resync") for a in result["applied"]))
        self.assertIsNotNone(self.auth.repo.get_gift(self.pid, gift))
        self.assertTrue(self.send(*cmds)["needs_resync"])
        self.assertEqual(self.send(command(4, "apply_gift", gift_id=gift))["applied"][0]["status"],
                         "gift_applied")

    def test_room_profile_and_removed_object_isolation(self):
        self.auth.open_legacy_session("apk_other")
        self.send(create(1, "bridge_buildsite"))
        wrong_profile = self.auth.apply_legacy_batch(
            "apk_other", [command(2, "sell", item_id=self.ref)])
        self.assertTrue(wrong_profile["needs_resync"])
        self.assertTrue(self.send(command(2, "sell", item_id=self.ref, room_id=1))["needs_resync"])
        result = self.send(command(3, "sell", item_id=self.ref), command(4, "move", item_id=self.ref))
        self.assertEqual(result["applied"][0]["status"], "sold")
        self.assertTrue(result["applied"][1]["needs_resync"])
        self.assertEqual(result["city"]["objects"], [])
        self.send(create(5, "bridge_buildsite"))
        reused = self.send(command(6, "sell", item_id=self.ref))
        self.assertEqual(reused["applied"][0]["status"], "ambiguous_object_reference")
        self.assertEqual(len(reused["city"]["objects"]), 1)

    def test_identical_origins_in_different_rooms_and_out_of_order_reference(self):
        rows = self.send(create(10, "road", room_id=0), create(11, "road", room_id=1))
        first, second = [e["object_id"] for e in rows["applied"]]
        self.assertTrue(self.send(command(5, "sell", item_id=self.ref))["needs_resync"])
        r = self.auth.apply_legacy_batch(self.pid, [
            command(12, "move", item_id=self.ref, room_id=0, x=51, y=52),
            command(13, "move", item_id=self.ref, x=52, y=51),
        ], room_id=1)
        self.assertEqual([a["item_id"] for a in r["applied"]], [first, second])

    def test_explicit_negative_handles_and_distinct_vehicle_namespace(self):
        self.auth.repo.add_barn_item(self.pid, "bus_transport1", 1, now_sec=1700000000)
        r = self.send(
            create(1, "road", new_id="-31"),
            create(2, "road", 45, 44, item_id="-32"),
            command(3, "put_object", item_id="-31", object_id="-32"),
            create(4, "bus_station_stage3", 46, 44, new_id="-33"),
            command(5, "put_object", item_id="-33", object_id="-32", klass="bus_transport1"),
        )
        first, second, link, station, bus = r["applied"]
        self.assertTrue(all(o["object_id"].isdigit() for o in r["city"]["objects"]))
        self.assertEqual(link["item_id"], first["object_id"])
        self.assertEqual(link["object_id"], second["object_id"])
        self.assertEqual(bus["station_id"], station["object_id"])
        self.assertEqual(bus["vehicle_id"], 1)

    def test_barn_placement_after_restart_and_material_specific_purchase(self):
        self.auth.repo.add_barn_item(self.pid, "bridge_buildsite", 1, now_sec=1700000000)
        r = self.send(command(1, "receive_item_from_barn", klass="bridge_buildsite", x=44, y=44))
        oid = r["applied"][0]["object_id"]
        self.auth.close()
        self.open_db()
        r = self.send(command(2, "buy_all_materials", item_id=self.ref, klass="brick"))
        self.assertEqual(r["applied"][0]["added"], {"brick": 4})
        self.assertEqual(r["applied"][0]["item_id"], oid)
        self.assertEqual(r["city"]["objects"][0]["type_name"], "bridge_buildsite")

    def test_mass_create_and_list_preflight(self):
        self.send(command(1, "mass_create", coords="44,44;45,44", klasses="log_hut,log_hut"))
        r = self.send(command(2, "force_build", item_id=self.ref),
                      command(3, "force_build", item_id="-1045088"))
        self.assertEqual([a["status"] for a in r["applied"]], ["force_built", "force_built"])
        before = r["city"]["profile"]["population"]
        r = self.send(command(4, "multi_pick_object", picker_up_ids=self.ref + ";-9999"))
        self.assertTrue(r["needs_resync"])
        self.assertEqual(r["city"]["profile"]["population"], before)
        r = self.send(command(5, "multi_pick_object", picker_up_ids=self.ref + ";-1045088"))
        self.assertEqual(r["city"]["profile"]["population"], before + 20)

    def test_repeated_stage_cannot_buy_the_next_stage(self):
        r = self.send(create(1, "passenger_airplane1_buildsite"))
        oid = r["applied"][0]["object_id"]
        self.send(command(2, "buy_all_materials", item_id=self.ref, klass="passenger_airplane1_buildsite"))
        r = self.send(command(3, "buy_all_materials", item_id=oid, klass="passenger_airplane1_buildsite"))
        self.assertTrue(r["needs_resync"])
        self.assertEqual(r["city"]["objects"][0]["type_name"], "passenger_airplane1_stage1")

    def test_retry_with_missing_creation_and_next_stage_after_reload(self):
        first = create(1, "passenger_airplane1_buildsite")
        second = command(2, "buy_all_materials", item_id=self.ref, klass=first["klass"])
        r = self.send(first, second)
        self.auth.close()
        self.open_db()
        next_stage = command(3, "buy_all_materials", item_id=self.ref, klass="passenger_airplane1_stage1")
        after = self.send(second, next_stage)
        self.assertEqual(after["skipped"], [2])
        self.assertEqual(after["applied"][0]["item_id"], r["applied"][0]["object_id"])
        self.assertEqual(after["city"]["objects"][0]["type_name"], "passenger_airplane1_stage2")
        self.assertEqual(after["city"]["profile"]["exp"], r["city"]["profile"]["exp"]
                         + after["applied"][0]["upgrade"]["exp_gain"])

    def test_zone_unlock_echo_does_not_duplicate_extras(self):
        r = self.send(
            create(1, "underwater_tunnel_buildsite", 63, 7),
            command(2, "buy_all_materials", item_id="-1063014", klass="underwater_tunnel_buildsite"),
            create(3, "city4_expand13_real", 0, 0),
            create(4, "business_sculpture", 57, 1), create(5, "business_coast_park", 57, 4),
        )
        self.assertFalse(r["needs_resync"])
        self.assertIn("size_x_4", r["city"]["room_state"]["bounds"])
        self.assertCountEqual([o["type_name"] for o in r["city"]["objects"]],
                              ["underwater_tunnel_step5_stage2", "business_sculpture", "business_coast_park"])

    def test_stale_client_cannot_create_orphaned_mail_office(self):
        commands = [
            command(172, "force_build", item_id="-1029178"),
            create(173, "distribution_postal_point", 30, 93),
            command(174, "force_build", item_id="-1032186"),
        ]
        r = self.send(*commands)
        self.assertEqual([a["status"] for a in r["applied"]],
                         ["object_not_found", "unsupported_object", "object_not_found"])
        self.assertEqual(r["city"]["objects"], [])
        self.assertEqual(r["city"]["profile"]["gold"], 500)
        self.assertTrue(self.send(*commands)["needs_resync"])

    def test_hidden_buildings_do_not_shift_valid_mass_placement_ids(self):
        r = self.send(
            create(1, "industry_academy"),
            command(2, "mass_create", coords="29,89;44,44;70,50", ids="-31,-32,-33",
                    klasses="city_market,leeds_city_market,quarry"),
            command(3, "move", item_id="-32", x=50, y=50),
            command(4, "replace", item_id="-32", klass="postal_center"),
        )
        first, mass, move, replace = r["applied"]
        self.assertEqual(first["status"], "unsupported_object")
        self.assertEqual(mass["rejected_types"], ["city_market", "quarry"])
        self.assertTrue(mass["needs_resync"])
        self.assertEqual(mass["placements"][0]["object_id"], move["item_id"])
        self.assertEqual(replace["status"], "unsupported_object")
        self.assertEqual([(o["type_name"], o["x"]) for o in r["city"]["objects"]],
                         [("leeds_city_market", 50)])

    def test_saved_hidden_buildings_remain_in_storage_but_not_legacy_xml(self):
        repo = self.auth.repo
        repo.upsert_object(self.pid, "841", type_name="distribution_postal_point", x=30, y=93)
        repo.upsert_object(self.pid, "842", type_name="mining_quarry_buildsite", x=90, y=54)
        repo.add_barn_item(self.pid, "postal_center", 1, now_sec=1700000000)
        repo.add_shed_item(self.pid, "booster_lab")
        city = self.auth.open_legacy_session(self.pid)
        r = self.send(command(1, "force_build", item_id="841", gold=5),
                      command(2, "move_from_barn", klass="postal_center"),
                      command(3, "move_from_shed", klass="booster_lab"),
                      command(4, "create_to_barn", klass="industry_academy"))
        self.assertTrue(all(a["status"] == "unsupported_object" for a in r["applied"]))
        self.assertEqual(r["city"]["profile"]["gold"], 500)
        self.assertEqual(repo.get_barn_item(self.pid, "postal_center")["quantity"], 1)
        self.assertEqual(repo.list_shed_items(self.pid), {"booster_lab": 1})
        self.assertEqual(repo.get_object(self.pid, "841")["type_name"], "distribution_postal_point")
        for xml in (city_to_xml(city, type_id_resolver=lambda _: 123),
                    command_ack_to_xml(self.pid, r["server_time"], city=r["city"],
                                       include_field=True, type_id_resolver=lambda _: 123)):
            root = ET.fromstring(xml)
            self.assertEqual([e.tag for e in root.find("field")], ["mining_quarry_buildsite"])
            self.assertIsNone(root.find("./barn/postal_center"))
            self.assertEqual(root.get("shed"), "")
