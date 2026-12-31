from __future__ import annotations

from collections import defaultdict
import importlib.util
import json
from pathlib import Path
import re
import shutil
import struct
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile

from megapolis_local_service.abba_adapter import (
    AIRPORT_OVERLAY_REBAKE_PREFIX,
    BELTWAY_COINS_LIMIT_407_KEY,
    BELTWAY_COINS_LIMIT_REV83782_KEY,
    BELTWAY_COINS_LIMIT_SCALE,
    BUILDING_PLACE_REQUIRE_MODE_KEY,
    DISABLED_PLACE_LEVEL,
    DISABLED_PLACE_ROOM_ID,
    GLOBAL_CONFIG_ENV_KEY,
    GLOBAL_CONFIG_ROOT_KEY,
    GLOBAL_CONFIG_SOCNET_KEY,
    INDUSTRIAL_CAPACITY_SCALE,
    RAILWAY_CAPACITY_SCALE,
    RAILWAY_COINS_CAPACITY_KEY,
    RAILWAY_PASSENGER_CAPACITY_KEY,
    RECEIVED_GIFT_CONFIG_KEY,
    RECEIVED_GIFT_CONFIG_VERSION_KEY,
    ROOM1_CLASSIC_OPEN_LEVEL,
    ROOMS_COORDINATES_ROOT_KEY_407,
    ROOMS_COORDINATES_ROOT_KEY_REV83782,
    SIGNAL_TOWER_COINS_LIMIT_407_KEY,
    SIGNAL_TOWER_COINS_LIMIT_REV83782_KEY,
    SIGNAL_TOWER_COINS_LIMIT_SCALE,
    _encode_abba2_dict,
    _read_png_rgb,
    _write_png,
    adapt_city_earth_for_407,
    adapt_city_hierarchy_for_407,
    adapt_city_items_for_407,
    adapt_city_options_for_407,
    adapt_city_quests_for_407,
    adapt_object_images_zip_for_407,
    extract_catalog_from_abba2,
    extract_global_configs_from_abba2,
    patch_textures_plist_anchors,
)
from megapolis_local_service.catalog import CatalogRegistry
from megapolis_local_service.gateway import sqa1_to_zip

from _abba_test_support import (
    Abba2Builder,
    F32,
    Repeat,
    audit_room1_outputs_independently,
    build_abba3_plist,
    build_independent_room1_expectations,
    build_minimal_room1_synthetic_fixture,
    cnf_clauses_of,
    hides_of,
    is_banned_post2018_mat,
    load_textures_plist_with_anchor_presence,
    make_tiny_png,
    mats_of,
    mutate_single_abba2_object,
    parse_abba2,
    parse_overlays_lua,
    qtags_of,
    rooms_of,
    targets_of,
)


class AbbaAdapterSyntheticTests(unittest.TestCase):
    """Zero-data-dependency unit regressions for ABBA2, YAML, Earth, Plist, and Lua static adapters."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_spaceport_lookup_finds_sites_without_unlocking_the_factory_early(self) -> None:
        b = Abba2Builder()
        parts = ["body1_prototype", "engine1_prototype"]
        sites = [name + "_buildsite" for name in parts]
        token_sites = ["body_new_prototype_buildsite", "engine_new_prototype_buildsite"]
        rocket = {11421: "cargo1", 11426: {11427: Repeat(parts)}}
        b.add_root(10200, {10201: {10202: "sqsocial", 10203: {10204: "prod", 11400: {11419: {11420: rocket}}}}})
        for x, (part, site, token) in enumerate(zip(parts, sites, token_sites), 1):
            b.add_object(part, "spaceport_prototype_buildsite_base", {73: b.qtags_raw(part)})
            b.add_object(site, "spaceport_prototype_buildsite_base", {65: x, 66: 8, 73: b.qtags_raw(site)})
            b.add_object(token, "spaceport_prototype_buildsite_base", {
                11: {12: "token_spaceport1"}, 69: token.removesuffix("_buildsite"),
            })
            b.add_object(token.removesuffix("_buildsite"), "spaceport_prototype_buildsite_base")
            b.add_object(token + "_place", "auto_creatable_building_place", {
                65: x, 66: 8, 6: b.targets(token),
            })
        stand = "locked_cargo_new_prototype_place"
        b.add_object(stand, "locked_spacecraft_prototype_place", {
            11426: {11427: Repeat(token_sites)}, 753: b.hide_if_raw("body_new_prototype", "body_new_prototype"),
        })
        b.add_object("un" + stand, "unlocked_spacecraft_prototype_place", {
            76: {77: Repeat(["body_new_prototype"] * 2)},
            626: {627: Repeat([{629: "body_new_prototype"}] * 2)},
        })
        src, dst = self.root / "raw.bin", self.root / "out.bin"
        src.write_bytes(b.to_bytes())
        adapt_city_items_for_407(src, dst)
        objs, _ = parse_abba2(dst)
        cfg = extract_global_configs_from_abba2(dst, adapted_407=True)["spaceport_config"]
        self.assertEqual(cfg["rockets"]["cargo1"]["part_prototypes"], sites)
        self.assertEqual(cnf_clauses_of(objs[stand]), [sites])
        self.assertEqual(hides_of(objs[stand]), parts)
        self.assertEqual(cnf_clauses_of(objs["un" + stand]), [[part] for part in parts])
        for part, site in zip(parts, sites):
            self.assertNotIn(part, qtags_of(objs[site]))
            self.assertIn(site, qtags_of(objs[part]))
            self.assertEqual(objs[site][680], [stand])
            self.assertEqual(objs[site][69], [part])

    def test_abba2_key_remapping_gates_actions_shop_and_global_configs_idempotently(self) -> None:
        b = Abba2Builder()
        # Global config rk=10200: transport (10505), gift-to-barn env (10203), rooms_coordinates (10564)
        b.add_root(GLOBAL_CONFIG_ROOT_KEY, {
            GLOBAL_CONFIG_SOCNET_KEY: {
                GLOBAL_CONFIG_ENV_KEY: {
                    10505: {10264: 7, 11082: 3},
                    ROOMS_COORDINATES_ROOT_KEY_REV83782: {
                        11105: {11106: 24, 11107: 49, 11108: F32(-1.0), 11109: F32(-0.5), 11110: 41, 11115: 9, 11116: 9},
                    },
                }
            }
        })
        # 1. Shifted container keys + untouched 12350 subtree + AND-gate 10436 injection
        b.add_object("demo_auto_place", "auto_creatable_building_place", {
            6: b.targets("demo_target"),
            73: b.qtags_raw("tag_a"),
            75: "place_require_val",
            76: {77: "req_a"},
            94: {93: {91: 1, 92: 2}},
            111: {112: "feat_a"},
            134: 10,
            135: 20,
            146: {147: "sub_147"},
            12350: {75: 999},
        })
        # 2. Warehouse material override action restoration (82='materials', 120=True -> 81='materials', 119=False)
        b.add_object("steel_beam_mat", "city_object_base", {82: "materials", 120: True})
        # 3. Regional train final stage_length backfill from predecessor
        b.add_object("train_transport12", "regional_train_item", {69: "train_transport13", 87: 21_600_000})
        b.add_object("train_transport13", "regional_train_item", {})
        # 4. Shop purity: post-4.07 residential hidden, delisted classic starter restored, train_platform_back disabled
        b.add_object("apartments_honeycomb_stage1", "residential_building_base", {82: "houses", 83: True, 10069: True})
        b.add_object("brick_house_new_art", "house_base", {82: "houses"})
        b.add_object("train_platform_back", "moutain_decor_base", {46: 1, 10070: b.rooms(0)})
        # 5. Productivity station (11124/11149 -> 11134/11159) and regional station collection keys (11541/11542 -> 11559/11560)
        b.add_object("demo_ore_equip", "productivity_station_base", {
            73: b.qtags_raw("ore_mining_equipment"),
            11149: {11150: "mining_ore_station"},
            11124: {
                11125: {
                    11126: Repeat([
                        {11127: "limit", 11128: "15"},
                        {11127: "productivity_limit", 11128: "0.0025"},
                        {11127: "type", 11128: "ore_res"},
                    ]),
                }
            },
        })
        b.add_object("demo_mining_station", "train_station_x_buildsite_base", {
            10101: "mining_trains",
            11118: "ore_res",
            11119: "ore_res",
            11124: {
                11125: {
                    11126: Repeat([
                        {11127: "limit", 11128: "40"},
                        {11127: "productivity_limit", 11128: ""},
                        {11127: "type", 11128: "ore_res"},
                    ]),
                }
            },
            11541: "mining_ore_resource",
            11542: "mining_collection",
        })
        b.add_object("demo_passenger_buildsite", "train_station_x_buildsite_base", {
            10101: "train",
            11019: "royal_station",
            RAILWAY_COINS_CAPACITY_KEY: 0,
            RAILWAY_PASSENGER_CAPACITY_KEY: 0,
            11124: {},
            11541: "",
            11542: "railway_collection",
        })
        b.add_object("demo_passenger_station", "train_station_x_buildsite_base", {
            10101: "train",
            11019: "royal_station",
            RAILWAY_COINS_CAPACITY_KEY: 80000,
            RAILWAY_PASSENGER_CAPACITY_KEY: 4000,
            11124: {
                11125: Repeat([
                    {
                        11126: Repeat([
                            {11127: "limit", 11128: "4000"},
                            {11127: "productivity_limit", 11128: "0.2099609375"},
                            {11127: "type", 11128: "passenger"},
                        ]),
                    },
                    {
                        11126: Repeat([
                            {11127: "limit", 11128: "80000"},
                            {11127: "productivity_limit", 11128: "4.19921875"},
                            {11127: "type", 11128: "coins"},
                        ]),
                    },
                ])
            },
            11541: "train_resource_royal",
            11542: "railway_collection",
        })
        # 6. Resource contract (11278..11281->11288..11291, 11318..11321->11338..11341)
        #    & room resource capacity list (11133/11134->11143/11144); 10576 stays unmapped
        #    to avoid duplicating a single left-side price icon on sqc_processing_plant_page.
        b.add_object("demo_steel_contract", "contract_base", {
            10576: "coal_res,ore_res",
            11278: {11279: Repeat([{11280: "coal_res", 11281: 15}, {11280: "ore_res", 11281: 15}])},
            11318: {11319: {11320: "steel_res", 11321: 12}},
        })
        b.add_object("demo_mining_cap", "city_object_base", {
            11133: {11134: Repeat(["coal_res", "ore_res", "steel_res"])},
        })
        # 6b. Room-1 Trade Port: resource 11322/11323 -> 11342/11343 (without touching
        #     non-resource objects), port cargo_ships_limit (638), ship dirty_length (11336) & category (11337).
        b.add_object("paper_res", "city_object_base", {
            11129: 0, 11130: 220, 11131: "mining_resource_capacity", 11132: "main_paper_res",
            11322: 900, 11323: 1000,
        })
        b.add_object("industrial_complex_port_stage2", "industrial_complex_port_base", {})
        b.add_object("industrial_complex_port_ship1", "industrial_complex_port_ship_base", {1: 3_600_000})
        b.add_object("non_resource_contract_with_11322", "contract_base", {11322: 7, 11323: 1})
        # 7. Restored industrial factory (`graphite_plant_stage3` migrated to craft_station_v2 in
        #    rev-83782): must regain `10101=mining_trains` / `10104=""` / `11019=graphite_plant`
        #    so 4.07 `sqc_city_resource_factory` (0x01490db0 -> 0x014542ae) finds mining_warehouse.
        b.add_object("graphite_plant_stage3", "craft_station_v2", {
            88: "craft_station_v2",
            46: 28,
        })
        # 8. Warehouse shared action rules (`root_key == 620`): both positive create/on_replace
        #    and negative on_destroy capacity deltas scale by INDUSTRIAL_CAPACITY_SCALE while
        #    non-capacity bonuses (e.g. bonus_wood_res) remain untouched.
        def _wh_rule(actions: list[tuple[str, list[tuple[str, str]]]]) -> dict[int, object]:
            return {
                620: {
                    621: {
                        616: {
                            617: Repeat([
                                {
                                    618: act,
                                    619: {
                                        606: {
                                            610: {
                                                611: Repeat([
                                                    {
                                                        609: item,
                                                        612: {613: {614: "min_quantity", 615: qty}},
                                                    }
                                                    for item, qty in deltas
                                                ])
                                            }
                                        }
                                    },
                                }
                                for act, deltas in actions
                            ])
                        }
                    }
                }
            }

        b.add_root(620, {
            621: {
                620: Repeat([
                    _wh_rule([
                        ("create", [("mining_resource_capacity", "2000"), ("bonus_wood_res", "100")]),
                        ("on_destroy", [("mining_resource_capacity", "-2000")]),
                    ]),
                    _wh_rule([
                        ("on_replace", [("transported_resource_capacity", "1100")]),
                        ("on_destroy", [("transported_resource_capacity", "-1100")]),
                    ]),
                    _wh_rule([
                        ("on_replace", [("trains_passengers_capacity", "6500"), ("bonus_trains_passengers", "600")]),
                        ("on_destroy", [("trains_passengers_capacity", "-6500")]),
                    ]),
                ])
            }
        })
        b.add_object("main_chips_res", "city_object_base", {
            11129: 0, 11130: 1340, 11131: "transported_resource_capacity",
        })
        b.add_object("mining_warehouse_buildsite", "resource_warehouse_base", {621: 1})
        b.add_object("central_warehouse_stage1", "train_station_terrain_base", {
            621: 2,
            10101: "mining_trains",
            11141: "transported_resource_capacity",
            11142: {11142: "plastic_res"},
        })
        b.add_object("train_station_global_stage1", "train_station_global_terrain_base", {
            621: 3,
            10101: "train",
            10104: "global",
        })
        b.add_object("demo_beltway_buildsite", "beltway_transportation_base", {
            10101: "beltway",
            BELTWAY_COINS_LIMIT_REV83782_KEY: 0,
            11180: "beltway_ring",
        })
        b.add_object("demo_beltway_stage1", "beltway_transportation_base", {
            10101: "beltway",
            BELTWAY_COINS_LIMIT_REV83782_KEY: 150000,
            11180: "beltway_ring",
        })
        b.add_object("demo_beltway_smart_stage1", "beltway_transportation_base", {
            10101: "beltway",
            BELTWAY_COINS_LIMIT_REV83782_KEY: 160000,
            11180: "beltway_smart",
            BELTWAY_COINS_LIMIT_407_KEY: {11190: "traffic_management"},
        })
        b.add_object("demo_signal_tower_buildsite", "population_picker_base", {
            SIGNAL_TOWER_COINS_LIMIT_REV83782_KEY: 0,
            11380: 0,
            11381: "",
            11382: 0,
        })
        b.add_object("demo_signal_tower_stage1", "population_picker_base", {
            SIGNAL_TOWER_COINS_LIMIT_REV83782_KEY: 35000,
            11380: 8,
            11381: "gsm_resource1",
            11382: 1,
        })
        b.add_object("demo_signal_tower_stage4", "population_picker_base", {
            SIGNAL_TOWER_COINS_LIMIT_REV83782_KEY: 150000,
            11380: 15,
            11381: "gsm_resource1",
            11382: 1,
        })
        b.add_object("demo_signal_tower_up_stage4", "population_picker_up_base", {
            11383: 50000,
            11384: 4,
        })

        src = self.root / "raw_items.bin"
        dst1 = self.root / "items_407_p1.bin"
        dst2 = self.root / "items_407_p2.bin"
        src.write_bytes(b.to_bytes())

        rep1 = adapt_city_items_for_407(src, dst1)
        self.assertGreaterEqual(rep1["keys_remapped"], 6)
        self.assertGreaterEqual(rep1["nested_keys_remapped"], 5)
        self.assertGreaterEqual(rep1["require_mode_injected"], 1)
        self.assertEqual(rep1["warehouse_material_actions_restored"], 1)

        objs, roots = parse_abba2(
            dst1, want_obj_keys=None, decode_extra_roots={620, GLOBAL_CONFIG_ROOT_KEY}
        )
        ap = objs["demo_auto_place"]
        self.assertEqual(ap[72][0][73], ["tag_a"])
        self.assertEqual(ap[74], ["place_require_val"])
        self.assertEqual(ap[75][0][76], ["req_a"])
        self.assertEqual(ap[131], [10])
        self.assertEqual(ap[134], [20])
        self.assertEqual(ap[12350][0][75], [999])
        self.assertEqual(ap[BUILDING_PLACE_REQUIRE_MODE_KEY], [1])

        self.assertEqual(objs["steel_beam_mat"][81], ["materials"])
        self.assertEqual(objs["steel_beam_mat"][119], [False])
        self.assertEqual(objs["train_transport13"][86], [21_600_000])
        self.assertFalse(objs["apartments_honeycomb_stage1"].get(82, [False])[0])
        self.assertTrue(objs["brick_house_new_art"][82][0])
        self.assertEqual(objs["brick_house_new_art"][81], ["houses"])
        self.assertEqual(objs["train_platform_back"][46], [DISABLED_PLACE_LEVEL])
        self.assertEqual(rooms_of(objs["train_platform_back"]), [DISABLED_PLACE_ROOM_ID])

        equip = objs["demo_ore_equip"]
        self.assertNotIn(11124, equip)
        self.assertNotIn(11149, equip)
        self.assertEqual(equip[11159][0][11160], ["mining_ore_station"])
        self.assertIn(11135, equip[11134][0])
        self.assertIn(11136, equip[11134][0][11135][0])
        m_st = objs["demo_mining_station"]
        self.assertNotIn(11541, m_st)
        self.assertNotIn(11542, m_st)
        self.assertEqual((m_st[11559], m_st[11560]), (["mining_ore_resource"], ["mining_collection"]))
        p_bs = objs["demo_passenger_buildsite"]
        self.assertNotIn(11124, p_bs)
        self.assertEqual(p_bs[RAILWAY_COINS_CAPACITY_KEY], [0])
        self.assertEqual(p_bs[RAILWAY_PASSENGER_CAPACITY_KEY], [0])
        self.assertEqual(p_bs[11134], [{}])
        p_st = objs["demo_passenger_station"]
        self.assertNotIn(11124, p_st)
        self.assertNotIn(11541, p_st)
        self.assertNotIn(11542, p_st)
        self.assertEqual((p_st[11559], p_st[11560]), (["train_resource_royal"], ["railway_collection"]))
        self.assertEqual(p_st[RAILWAY_COINS_CAPACITY_KEY], [80000 * RAILWAY_CAPACITY_SCALE])
        self.assertEqual(p_st[RAILWAY_PASSENGER_CAPACITY_KEY], [4000 * RAILWAY_CAPACITY_SCALE])
        p_st_limits = {
            {pair[11137][0]: pair[11138][0] for pair in entry[11136]}["type"]: {
                pair[11137][0]: pair[11138][0] for pair in entry[11136]
            }
            for entry in p_st[11134][0][11135]
        }
        self.assertEqual(p_st_limits["passenger"]["limit"], str(4000 * RAILWAY_CAPACITY_SCALE))
        self.assertEqual(p_st_limits["passenger"]["productivity_limit"], "0.2099609375")
        self.assertEqual(p_st_limits["coins"]["limit"], str(80000 * RAILWAY_CAPACITY_SCALE))
        self.assertEqual(p_st_limits["coins"]["productivity_limit"], "4.19921875")
        sc = objs["demo_steel_contract"]
        for old_k in (10594, 11278, 11318):
            self.assertNotIn(old_k, sc)
        self.assertEqual(sc[10576], ["coal_res,ore_res"])
        self.assertEqual(
            sc[11288][0][11289],
            [{11290: ["coal_res"], 11291: [15]}, {11290: ["ore_res"], 11291: [15]}],
        )
        self.assertEqual(sc[11338][0][11339], [{11340: ["steel_res"], 11341: [12]}])
        mc = objs["demo_mining_cap"]
        self.assertNotIn(11133, mc)
        self.assertEqual(mc[11143][0][11144], ["coal_res", "ore_res", "steel_res"])
        gp3 = objs["graphite_plant_stage3"]
        self.assertEqual(gp3[59], ["shipping_resources_factory_base"])
        self.assertEqual(gp3[10101], ["mining_trains"])
        self.assertEqual(gp3[10104], [""])
        self.assertEqual(gp3[11019], ["graphite_plant"])
        self.assertEqual(gp3[16][0][15], ["graphite_contract_level1", "graphite_contract_level2", "graphite_contract_level3"])
        syn_cat = extract_catalog_from_abba2(dst1, adapted_407=True)
        self.assertEqual(
            syn_cat["demo_ore_equip"]["mining_limits"]["ore_res"],
            {"limit": 15.0 * INDUSTRIAL_CAPACITY_SCALE, "productivity_limit": 0.0025},
        )
        self.assertEqual(
            syn_cat["demo_mining_station"]["mining_limits"]["ore_res"],
            {"limit": 40.0 * INDUSTRIAL_CAPACITY_SCALE},
        )
        self.assertEqual(
            syn_cat["mining_warehouse_buildsite"]["action_rules"][0]["create"],
            [
                {"item": "mining_resource_capacity", "qty": 2000 * INDUSTRIAL_CAPACITY_SCALE},
                {"item": "bonus_wood_res", "qty": 100},
            ],
        )
        self.assertEqual(
            syn_cat["central_warehouse_stage1"]["action_rules"][0]["on_replace"],
            [{"item": "transported_resource_capacity", "qty": 1100 * INDUSTRIAL_CAPACITY_SCALE}],
        )
        self.assertEqual(
            syn_cat["central_warehouse_stage1"]["mining_cargo_resources"],
            ["main_paper_res", "main_chips_res", "plastic_res"],
        )
        self.assertEqual(rep1["industrial_station_limits_scaled"], 2)
        self.assertEqual(rep1["industrial_warehouse_rules_scaled"], 4)
        self.assertEqual(rep1["railway_capacity_scale"], RAILWAY_CAPACITY_SCALE)
        self.assertEqual(rep1["railway_station_limits_scaled"], 4)
        self.assertEqual(rep1["railway_terminal_rules_scaled"], 2)
        self.assertEqual(syn_cat["demo_passenger_buildsite"]["railway_coins_capacity"], 0)
        self.assertEqual(syn_cat["demo_passenger_buildsite"]["railway_passenger_capacity"], 0)
        self.assertEqual(
            syn_cat["demo_passenger_station"]["railway_coins_capacity"],
            80000 * RAILWAY_CAPACITY_SCALE,
        )
        self.assertEqual(
            syn_cat["demo_passenger_station"]["railway_passenger_capacity"],
            4000 * RAILWAY_CAPACITY_SCALE,
        )
        self.assertEqual(
            syn_cat["train_station_global_stage1"]["action_rules"][0]["on_replace"],
            [
                {"item": "trains_passengers_capacity", "qty": 6500 * RAILWAY_CAPACITY_SCALE},
                {"item": "bonus_trains_passengers", "qty": 600},
            ],
        )
        term_rule3 = roots[620][0][621][0][620][2][620][0][621][0][616][0][617]
        term_destroy_items = next(
            act[619][0][606][0][610][0][611]
            for act in term_rule3
            if act.get(618) == ["on_destroy"]
        )
        self.assertEqual(
            term_destroy_items[0][612][0][613][0][615],
            [str(-6500 * RAILWAY_CAPACITY_SCALE)],
        )
        self.assertEqual(rep1["beltway_coins_limit_scale"], BELTWAY_COINS_LIMIT_SCALE)
        self.assertEqual(rep1["beltway_coins_limits_scaled"], 2)
        self.assertEqual(objs["demo_beltway_buildsite"][BELTWAY_COINS_LIMIT_407_KEY], [0])
        self.assertEqual(
            objs["demo_beltway_stage1"][BELTWAY_COINS_LIMIT_407_KEY],
            [150000 * BELTWAY_COINS_LIMIT_SCALE],
        )
        self.assertEqual(
            objs["demo_beltway_smart_stage1"][BELTWAY_COINS_LIMIT_407_KEY],
            [160000 * BELTWAY_COINS_LIMIT_SCALE],
        )
        self.assertEqual(objs["demo_beltway_smart_stage1"][11199], [{11190: ["traffic_management"]}])
        self.assertEqual(syn_cat["demo_beltway_buildsite"]["coins_limit"], 0)
        self.assertEqual(
            syn_cat["demo_beltway_stage1"]["coins_limit"],
            150000 * BELTWAY_COINS_LIMIT_SCALE,
        )
        self.assertEqual(
            syn_cat["demo_beltway_smart_stage1"]["coins_limit"],
            160000 * BELTWAY_COINS_LIMIT_SCALE,
        )
        self.assertEqual(rep1["signal_tower_coins_limit_scale"], SIGNAL_TOWER_COINS_LIMIT_SCALE)
        self.assertEqual(rep1["signal_tower_coins_limits_scaled"], 2)
        self.assertEqual(objs["demo_signal_tower_buildsite"][SIGNAL_TOWER_COINS_LIMIT_407_KEY], [0])
        self.assertEqual(
            objs["demo_signal_tower_stage1"][SIGNAL_TOWER_COINS_LIMIT_407_KEY],
            [35000 * SIGNAL_TOWER_COINS_LIMIT_SCALE],
        )
        self.assertEqual(
            objs["demo_signal_tower_stage4"][SIGNAL_TOWER_COINS_LIMIT_407_KEY],
            [150000 * SIGNAL_TOWER_COINS_LIMIT_SCALE],
        )
        self.assertEqual(objs["demo_signal_tower_up_stage4"][11404], [50000])
        self.assertEqual(objs["demo_signal_tower_up_stage4"][11405], [4])
        self.assertEqual(syn_cat["demo_signal_tower_buildsite"]["coins_limit"], 0)
        self.assertEqual(
            syn_cat["demo_signal_tower_stage1"]["coins_limit"],
            35000 * SIGNAL_TOWER_COINS_LIMIT_SCALE,
        )
        self.assertEqual(syn_cat["demo_signal_tower_stage1"]["population_to_coins_ratio"], 8)
        self.assertEqual(syn_cat["demo_signal_tower_stage1"]["gsm_resource"], "gsm_resource1")
        self.assertEqual(syn_cat["demo_signal_tower_stage1"]["gsm_resource_count"], 1)
        self.assertEqual(
            syn_cat["demo_signal_tower_stage4"]["coins_limit"],
            150000 * SIGNAL_TOWER_COINS_LIMIT_SCALE,
        )
        self.assertEqual(syn_cat["demo_signal_tower_up_stage4"]["picker_coins_limit"], 50000)
        self.assertEqual(syn_cat["demo_signal_tower_up_stage4"]["picker_ratio"], 4)
        self.assertEqual(syn_cat["demo_ore_equip"]["mining_tags"], ["ore_mining_equipment"])
        self.assertEqual(syn_cat["graphite_plant_stage3"]["transport_type"], "mining_trains")
        self.assertEqual(syn_cat["graphite_plant_stage3"]["railway_station_tag"], "graphite_plant")

        # Strict 1x baseline override must leave capacities, railway, beltway, & signal tower limits untouched
        dst_1x = self.root / "items_407_1x.bin"
        rep_1x = adapt_city_items_for_407(
            src,
            dst_1x,
            industrial_capacity_scale=1,
            railway_capacity_scale=1,
            beltway_coins_limit_scale=1,
            signal_tower_coins_limit_scale=1,
        )
        self.assertEqual(rep_1x["industrial_station_limits_scaled"], 0)
        self.assertEqual(rep_1x["industrial_warehouse_rules_scaled"], 0)
        self.assertEqual(rep_1x["railway_station_limits_scaled"], 0)
        self.assertEqual(rep_1x["railway_terminal_rules_scaled"], 0)
        self.assertEqual(rep_1x["beltway_coins_limits_scaled"], 0)
        self.assertEqual(rep_1x["signal_tower_coins_limits_scaled"], 0)
        cat_1x = extract_catalog_from_abba2(dst_1x, adapted_407=True)
        self.assertEqual(cat_1x["demo_ore_equip"]["mining_limits"]["ore_res"]["limit"], 15.0)
        self.assertEqual(cat_1x["demo_mining_station"]["mining_limits"]["ore_res"]["limit"], 40.0)
        self.assertEqual(cat_1x["mining_warehouse_buildsite"]["action_rules"][0]["create"][0]["qty"], 2000)
        self.assertEqual(cat_1x["central_warehouse_stage1"]["action_rules"][0]["on_replace"][0]["qty"], 1100)
        self.assertEqual(cat_1x["demo_passenger_station"]["railway_coins_capacity"], 80000)
        self.assertEqual(cat_1x["demo_passenger_station"]["railway_passenger_capacity"], 4000)
        self.assertEqual(cat_1x["train_station_global_stage1"]["action_rules"][0]["on_replace"][0]["qty"], 6500)
        self.assertEqual(cat_1x["demo_beltway_buildsite"]["coins_limit"], 0)
        self.assertEqual(cat_1x["demo_beltway_stage1"]["coins_limit"], 150000)
        self.assertEqual(cat_1x["demo_beltway_smart_stage1"]["coins_limit"], 160000)
        self.assertEqual(cat_1x["demo_signal_tower_buildsite"]["coins_limit"], 0)
        self.assertEqual(cat_1x["demo_signal_tower_stage1"]["coins_limit"], 35000)
        self.assertEqual(cat_1x["demo_signal_tower_stage4"]["coins_limit"], 150000)
        with self.assertRaises(ValueError):
            adapt_city_items_for_407(src, dst_1x, railway_capacity_scale=0)
        with self.assertRaises(ValueError):
            adapt_city_items_for_407(src, dst_1x, beltway_coins_limit_scale=0)
        with self.assertRaises(ValueError):
            adapt_city_items_for_407(src, dst_1x, signal_tower_coins_limit_scale=0)

        env = roots[GLOBAL_CONFIG_ROOT_KEY][0][GLOBAL_CONFIG_SOCNET_KEY][0][GLOBAL_CONFIG_ENV_KEY][0]
        self.assertIn(10523, env)
        self.assertIn(ROOMS_COORDINATES_ROOT_KEY_407, env)
        self.assertEqual(env[RECEIVED_GIFT_CONFIG_KEY][0][RECEIVED_GIFT_CONFIG_VERSION_KEY], [1])
        self.assertIn(11327, env)
        sr_cfg = env[11327][0]
        self.assertEqual(sr_cfg[11328], ["industrial"])
        self.assertEqual(
            sr_cfg[11330][0][11331],
            ["industrial_complex_port_ship1", "industrial_complex_port_ship2", "industrial_complex_port_ship3"],
        )
        res_bldg_map = {e[11333][0]: e[11334][0][11335] for e in sr_cfg[11332]}
        self.assertEqual(res_bldg_map["paper_res"], ["pulp_paper_mill"])
        self.assertEqual(res_bldg_map["jewelry_res"], ["jewelry_factory"])
        self.assertNotIn(11322, objs["paper_res"])
        self.assertEqual((objs["paper_res"][11342], objs["paper_res"][11343]), ([900], [1000]))
        self.assertEqual(objs["non_resource_contract_with_11322"][11322], [7])
        self.assertNotIn(11342, objs["non_resource_contract_with_11322"])
        self.assertEqual(objs["industrial_complex_port_stage2"][638], [2])
        self.assertEqual(objs["industrial_complex_port_ship1"][11337], ["industrial"])
        self.assertEqual(syn_cat["paper_res"]["cost_buy_real_num"], 900)
        self.assertEqual(syn_cat["paper_res"]["cost_buy_real_den"], 1000)
        self.assertEqual(syn_cat["industrial_complex_port_stage2"]["station_capacity"], 2)
        self.assertEqual(syn_cat["industrial_complex_port_ship1"]["dirty_length"], 3_600_000)

        # Pass-2 strict byte & report idempotency
        rep2 = adapt_city_items_for_407(dst1, dst2)
        self.assertEqual(rep2["unsupported_shop_hidden"], 0)
        self.assertEqual(rep2["classic_shop_restored"], 0)
        self.assertEqual(rep2["rooms_coordinates_keys_remapped"], 0)
        self.assertEqual(rep2["shipping_resources_config_injected"], 0)
        self.assertEqual(rep2["industrial_station_limits_scaled"], 0)
        self.assertEqual(rep2["industrial_warehouse_rules_scaled"], 0)
        self.assertEqual(rep2["railway_station_limits_scaled"], 0)
        self.assertEqual(rep2["railway_terminal_rules_scaled"], 0)
        self.assertEqual(rep2["beltway_coins_limits_scaled"], 0)
        self.assertEqual(rep2["signal_tower_coins_limits_scaled"], 0)
        self.assertEqual(dst1.read_bytes(), dst2.read_bytes())

    def test_buildmaterials_certificate_uses_limit_not_price(self) -> None:
        b = Abba2Builder()
        b.add_object("voucher", "city_object_base", {
            90: 501, 82: "buildmaterials_certificate", 20: 3, 120: True, 11266: 17,
        })
        b.add_object("restricted", "city_object_base", {90: 502, 82: "materials", 11354: False})
        raw, out, again = (self.root / name for name in ("raw.bin", "407.bin", "again.bin"))
        raw.write_bytes(b.to_bytes())
        adapt_city_items_for_407(raw, out)
        adapt_city_items_for_407(out, again)
        self.assertEqual(out.read_bytes(), again.read_bytes())
        self.assertEqual(parse_abba2(out)[0]["voucher"][119], [False])
        for path, adapted in ((raw, False), (out, True)):
            catalog = extract_catalog_from_abba2(path, adapted_407=adapted)
            self.assertEqual(catalog["voucher"]["certificate_limit"], 17)
            self.assertIs(catalog["restricted"]["is_replaceable_by_buildmaterials_certificate"], False)

    def test_petroleum_abba2_remapping_catalog_and_pass2_idempotency(self) -> None:
        b = Abba2Builder()

        def _cap_rule(actions: list[tuple[str, list[tuple[str, str]]]]) -> dict[int, object]:
            return {
                620: {
                    621: {
                        616: {
                            617: Repeat([
                                {
                                    618: act,
                                    619: {
                                        606: {
                                            610: {
                                                611: Repeat([
                                                    {609: item, 612: {613: {614: "min_quantity", 615: qty}}}
                                                    for item, qty in deltas
                                                ])
                                            }
                                        }
                                    },
                                }
                                for act, deltas in actions
                            ])
                        }
                    }
                }
            }

        b.add_root(620, {
            621: {
                620: Repeat([
                    _cap_rule([
                        ("create", [("petroleum_capacity", "25")]),
                        ("on_destroy", [("petroleum_capacity", "-25")]),
                    ]),
                    _cap_rule([
                        ("create", [("petroleum_capacity", "120")]),
                        ("on_destroy", [("petroleum_capacity", "-120")]),
                    ]),
                    _cap_rule([
                        ("create", [("drill_oil_capacity", "25")]),
                        ("on_destroy", [("drill_oil_capacity", "-25")]),
                    ]),
                ])
            }
        })
        b.add_object("petroleum_storage_stage1", "petroleum_storage_base", {
            621: 1,
            11282: {11283: {11284: "petroleum_res", 11285: "petroleum_capacity"}},
        })
        b.add_object("additional_petroleum_storage", "buildsite_terrain_base", {
            621: 2,
            11282: {11283: {11284: "petroleum_res", 11285: "petroleum_capacity"}},
        })
        b.add_object("reserve_terminal_stage1", "petroleum_storage_base", {
            621: 3,
            11282: {11283: {11284: "drill_oil_res", 11285: "drill_oil_capacity"}},
        })
        b.add_object("pipe_stage1", "pipe_buildsite_base", {
            11112: "pipe_tags",
            11271: "0.0033416748046875",
        })
        b.add_object("pumping_station_stage1", "pumping_station_object_base", {
            11270: "petroleum_res",
            11271: "0.0033416748046875",
            11273: "pipeline",
            11290: "1",
        })
        b.add_object("drilling_station_stage1", "drilling_station_base", {
            11275: "drill_oil_res",
        })
        b.add_object("oil_refinery_stage1", "oil_refinery_factory_base", {
            11272: "pumping_station_final",
            10507: "mining_trains",
        })
        b.add_object("oil_cargo_station_stage1", "oil_cargo_station_base", {
            11272: "",
            10507: "",
        })
        b.add_object("petroleum_res", "city_object_base", {
            11129: 0, 11130: 0, 11131: "petroleum_capacity", 11132: "", 11151: "",
            11276: {11277: Repeat(["oil_res", "drill_oil_res"])},
        })
        b.add_object("drill_oil_res", "city_object_base", {
            11129: 0, 11130: 0, 11131: "drill_oil_capacity", 11132: "", 11151: "",
        })
        b.add_object("petroleum_capacity", "city_object_base", {
            11129: 0, 11130: 0, 11131: "", 11132: "", 11151: "",
            11133: {11134: "petroleum_res"},
        })

        src = self.root / "pet_raw.bin"
        dst1 = self.root / "pet_p1.bin"
        dst2 = self.root / "pet_p2.bin"
        src.write_bytes(b.to_bytes())

        adapt_city_items_for_407(src, dst1)
        objs, _ = parse_abba2(dst1.read_bytes())

        for st_name, exp_res, exp_cap in (
            ("petroleum_storage_stage1", "petroleum_res", "petroleum_capacity"),
            ("additional_petroleum_storage", "petroleum_res", "petroleum_capacity"),
            ("reserve_terminal_stage1", "drill_oil_res", "drill_oil_capacity"),
        ):
            self.assertNotIn(11282, objs[st_name], st_name)
            self.assertEqual(
                objs[st_name][11292][0][11293][0],
                {11294: [exp_res], 11295: [exp_cap]},
                st_name,
            )
        self.assertNotIn(11271, objs["pipe_stage1"])
        self.assertEqual(objs["pipe_stage1"][11281], ["0.0033416748046875"])
        self.assertEqual(objs["pipe_stage1"][11122], ["pipe_tags"])
        ps = objs["pumping_station_stage1"]
        for old_k in (11270, 11271, 11273, 11290):
            self.assertNotIn(old_k, ps)
        self.assertEqual(
            (ps[11280], ps[11281], ps[11283], ps[11300]),
            (["petroleum_res"], ["0.0033416748046875"], ["pipeline"], ["1"]),
        )
        self.assertNotIn(11275, objs["drilling_station_stage1"])
        self.assertEqual(objs["drilling_station_stage1"][11285], ["drill_oil_res"])
        for fac in ("oil_refinery_stage1", "oil_cargo_station_stage1"):
            self.assertNotIn(11272, objs[fac], fac)
            self.assertNotIn(10507, objs[fac], fac)
            self.assertIn(11282, objs[fac], fac)
            self.assertIn(10525, objs[fac], fac)
        self.assertEqual(objs["oil_refinery_stage1"][11282], ["pumping_station_final"])
        self.assertEqual(objs["oil_refinery_stage1"][10525], ["mining_trains"])
        self.assertNotIn(11131, objs["petroleum_res"])
        self.assertEqual(objs["petroleum_res"][11141], ["petroleum_capacity"])
        self.assertNotIn(11276, objs["petroleum_res"])
        self.assertEqual(objs["petroleum_res"][11286][0][11287], ["oil_res", "drill_oil_res"])
        self.assertEqual(objs["drill_oil_res"][11141], ["drill_oil_capacity"])
        self.assertEqual(objs["petroleum_capacity"][11143][0][11144], ["petroleum_res"])

        cat = extract_catalog_from_abba2(dst1, adapted_407=True)
        self.assertEqual(cat["petroleum_storage_stage1"]["action_rules"][0]["create"], [{"item": "petroleum_capacity", "qty": 25}])
        self.assertEqual(cat["additional_petroleum_storage"]["action_rules"][0]["create"], [{"item": "petroleum_capacity", "qty": 120}])
        self.assertEqual(cat["reserve_terminal_stage1"]["action_rules"][0]["create"], [{"item": "drill_oil_capacity", "qty": 25}])
        self.assertEqual(cat["pumping_station_stage1"]["pump_resource"], "petroleum_res")
        self.assertEqual(cat["pumping_station_stage1"]["throughput"], "0.0033416748046875")
        self.assertEqual(cat["pipe_stage1"]["throughput"], "0.0033416748046875")
        self.assertEqual(cat["drilling_station_stage1"]["drill_resource"], "drill_oil_res")
        self.assertEqual(cat["petroleum_res"]["mining_storage"], "petroleum_capacity")
        self.assertEqual(cat["drill_oil_res"]["mining_storage"], "drill_oil_capacity")

        # Strict Pass-2 byte & counter idempotency
        rep2 = adapt_city_items_for_407(dst1, dst2)
        self.assertEqual(rep2["keys_remapped"], 0)
        self.assertEqual(rep2["nested_keys_remapped"], 0)
        self.assertEqual(dst1.read_bytes(), dst2.read_bytes())

    def test_contract_assistance_compiled_during_item_adaptation(self) -> None:
        b = Abba2Builder()
        b.add_object("demo_contract_hub", "contract_building_base", {46: 10})
        b.add_object("demo_contract_1", "contract", {46: 10, 70: 10_000})
        (self.root / "city_hierarchy_407.yml").write_text(
            'hierarchy:\n  contract_building_base:\n    - "demo_contract_hub"\n',
            encoding="utf-8",
        )
        (self.root / "city_requests.yml").write_text(
            'requests:\n  demo_req:\n    contracts:\n      - "demo_contract_1"\n    max_friends: 4\n',
            encoding="utf-8",
        )
        src = self.root / "city_items_2.bin"
        dst = self.root / "city_items_2_407.bin"
        src.write_bytes(b.to_bytes())
        adapt_city_items_for_407(src, dst)
        cat = extract_catalog_from_abba2(dst, adapted_407=True)
        self.assertIn("demo_contract_1", cat)

    def test_contract_assistance_prefixes_localization_titles_idempotently(self) -> None:
        from megapolis_local_service.contract_assistance import (
            CONTRACT_ASSISTANCE_TITLE_PREFIX,
            compile_contract_assistance,
            prefix_contract_assistance_titles,
        )

        b = Abba2Builder()
        b.add_object("demo_hub", "city_factory_base", {72: {73: "hub_tag"}})
        b.add_object(
            "assist_c",
            "slot_contract_base",
            {
                24: 200_000,
                10011: "slots",
                10020: {0: {10022: "demo_hub", 10023: 6, 10024: 0, 10025: 500}},
            },
        )
        b.add_object(
            "broken_c",
            "slot_contract_base",
            {
                24: 100_000,
                10011: "slots",
                10020: {0: {10022: "demo_hub", 10023: 4, 10024: 0, 10025: 500}},
            },
        )
        b.add_object("normal_c", "contract_base", {24: 50_000})

        items_path = self.root / "city_items_2_407.bin"
        hier_path = self.root / "city_hierarchy_407.yml"
        req_path = self.root / "city_requests.yml"
        cat_path = self.root / "catalog.json"
        loc_dir = self.root / "iCity" / "localization"
        loc_dir.mkdir(parents=True)

        items_path.write_bytes(b.to_bytes())
        hier_path.write_text(
            "contract_request_map:\n  assist_c: visit_assist_c\n",
            encoding="utf-8",
        )
        req_path.write_text(
            "requests:\n  visit_assist_c:\n    request_type: visit\n    subtype: help_contract\n",
            encoding="utf-8",
        )
        cat_path.write_text(
            json.dumps({"objects": {"assist_c": {}, "broken_c": {}, "normal_c": {}}, "configs": {}}),
            encoding="utf-8",
        )
        zh_path = loc_dir / "items.city.zh.strings"
        en_path = loc_dir / "items.city.en.strings"
        zh_path.write_text(
            '"assist_c:description" = "无屏\\"测试\\"合同";\n'
            '"assist_c:description_text" = "演示园区";\n'
            '"broken_c:description" = "缺映射合同";\n'
            '"normal_c:description" = "普通合同";\n',
            encoding="utf-8",
        )
        en_path.write_text(
            '"assist_c:description" = "Demo Assist";\n'
            '"normal_c:description" = "Demo Normal";\n',
            encoding="utf-8",
        )

        count = compile_contract_assistance(items_path, hier_path, req_path, cat_path)
        self.assertEqual(count, 1)
        catalog_data = json.loads(cat_path.read_text(encoding="utf-8"))
        self.assertEqual(catalog_data["configs"]["contract_assistance"]["assist_c"]["bonus_coins"], 30_000)

        zh_after_1 = zh_path.read_bytes()
        en_after_1 = en_path.read_bytes()
        self.assertIn(f'"assist_c:description" = "{CONTRACT_ASSISTANCE_TITLE_PREFIX}无屏\\"测试\\"合同";', zh_after_1.decode("utf-8"))
        self.assertIn('"assist_c:description_text" = "演示园区";', zh_after_1.decode("utf-8"))
        self.assertIn('"broken_c:description" = "缺映射合同";', zh_after_1.decode("utf-8"))
        self.assertIn('"normal_c:description" = "普通合同";', zh_after_1.decode("utf-8"))
        self.assertIn(f'"assist_c:description" = "{CONTRACT_ASSISTANCE_TITLE_PREFIX}Demo Assist";', en_after_1.decode("utf-8"))
        self.assertIn('"normal_c:description" = "Demo Normal";', en_after_1.decode("utf-8"))

        # Pass-2 idempotency: no double-prefixing and zero byte drift
        count2 = compile_contract_assistance(items_path, hier_path, req_path, cat_path)
        self.assertEqual(count2, 1)
        self.assertEqual(zh_path.read_bytes(), zh_after_1)
        self.assertEqual(en_path.read_bytes(), en_after_1)

        # 8,192 B chunk-read boundary guard on updated .strings output
        exact_dir = self.root / "exact8192"
        exact_dir.mkdir()
        exact_path = exact_dir / "items.city.zh.strings"
        line = '"assist_c:description" = "A";\n'
        target_after = len(f'"assist_c:description" = "{CONTRACT_ASSISTANCE_TITLE_PREFIX}A";\n'.encode("utf-8"))
        pad = "/* " + ("x" * (8192 - target_after - 7)) + " */\n"
        exact_path.write_bytes((line + pad).encode("utf-8"))
        self.assertEqual(len(exact_path.read_bytes()) + len(CONTRACT_ASSISTANCE_TITLE_PREFIX), 8192)
        self.assertEqual(prefix_contract_assistance_titles(exact_dir, {"assist_c"}), 1)
        self.assertNotEqual(len(exact_path.read_bytes()) % 8192, 0)
        first_exact = exact_path.read_bytes()
        self.assertEqual(prefix_contract_assistance_titles(exact_dir, {"assist_c"}), 0)
        self.assertEqual(exact_path.read_bytes(), first_exact)

    def test_contract_companion_shop_restore_and_pass2_idempotency(self) -> None:
        b = Abba2Builder()
        # A1: reward with sell-only -> host key-117 menu + sell*5 price
        b.add_object(
            "institute_hospitality_business",
            "leisure_base",
            {24: 89_000, 46: 1, 82: "leisures"},
        )
        # A1: delisted *_items entry with existing coin buy price -> keep buy price
        b.add_object(
            "astro_campus",
            "house_base",
            {17: 70_000, 24: 14_000, 46: 16, 82: "astro_train_center_items"},
        )
        # B1: reward without host key-117 -> main shop leisures/culture + sell*5
        b.add_object(
            "bavarian_national_museum",
            "leisure_base",
            {24: 235_000, 46: 1, 82: "leisures"},
        )
        # B1: Megabucks extra item -> main shop leisures/culture, coin price, drop key 20
        b.add_object(
            "fabulous_winter_palace",
            "leisure_base",
            {20: 8, 24: 800, 46: 9, 82: "extra", 11114: "competition_winter_event_item"},
        )

        # Host building with rev-83782 key 118 (-> 117) and existing key 10050 sub-shop whitelist
        b.add_object(
            "administration_hotel_complex_shima_stage1",
            "administration_hotel_complex_shima_factory_base",
            {
                118: "administration_hotel_complex_shima_items",
                10050: {10051: {10052: "office_developer_new", 10053: 5}},
            },
        )

        src = self.root / "comp_src.bin"
        dst1 = self.root / "comp_p1.bin"
        dst2 = self.root / "comp_p2.bin"
        src.write_bytes(b.to_bytes())

        rep1 = adapt_city_items_for_407(src, dst1)
        self.assertEqual(rep1["contract_companion_shop_restored"], 4)
        self.assertEqual(rep1["contract_companion_host_menus_patched"], 1)
        objs1, _ = parse_abba2(dst1, want_obj_keys=frozenset({17, 20, 24, 58, 59, 81, 82, 117, 10050, 10069, 11114}))
        cat1 = extract_catalog_from_abba2(dst1, adapted_407=True)

        host_menu = objs1["administration_hotel_complex_shima_stage1"][10050][0]
        menu_names = [entry[10052][0] for entry in host_menu[10051]]
        self.assertEqual(menu_names, ["office_developer_new", "institute_hospitality_business"])

        self.assertEqual(objs1["institute_hospitality_business"][81], ["administration_hotel_complex_shima_items"])
        self.assertEqual(objs1["institute_hospitality_business"][82], [True])
        self.assertEqual(objs1["institute_hospitality_business"][10069], [True])
        self.assertEqual(objs1["institute_hospitality_business"][17], [445_000])
        self.assertEqual(cat1["institute_hospitality_business"]["cost_buy_game"], 445_000)

        self.assertEqual(objs1["astro_campus"][81], ["astro_train_center_items"])
        self.assertEqual(objs1["astro_campus"][82], [True])
        self.assertEqual(objs1["astro_campus"][10069], [True])
        self.assertEqual(objs1["astro_campus"][17], [70_000])

        self.assertEqual(objs1["bavarian_national_museum"][81], ["leisures"])
        self.assertEqual(objs1["bavarian_national_museum"][11114], ["culture"])
        self.assertEqual(objs1["bavarian_national_museum"][17], [1_175_000])
        self.assertEqual(objs1["bavarian_national_museum"][82], [True])
        self.assertEqual(objs1["bavarian_national_museum"][10069], [True])

        self.assertEqual(objs1["fabulous_winter_palace"][81], ["leisures"])
        self.assertEqual(objs1["fabulous_winter_palace"][11114], ["culture"])
        self.assertEqual(objs1["fabulous_winter_palace"][17], [4_000])
        self.assertNotIn(20, objs1["fabulous_winter_palace"])
        self.assertIsNone(cat1["fabulous_winter_palace"].get("cost_buy_real"))
        self.assertEqual(cat1["fabulous_winter_palace"]["cost_buy_game"], 4_000)

        rep2 = adapt_city_items_for_407(dst1, dst2)
        self.assertEqual(rep2["contract_companion_shop_restored"], 0)
        self.assertEqual(rep2["contract_companion_host_menus_patched"], 0)
        self.assertEqual(dst1.read_bytes(), dst2.read_bytes())

        # Hierarchy `related_names:` injection for all 24 A1 sub-shop companions + Pass-2 idempotency
        h_rn_src = self.root / "hier_rn.yml"
        d_rn_src = self.root / "draw_rn.yml"
        h_rn_p1 = self.root / "hier_rn_p1.yml"
        h_rn_p2 = self.root / "hier_rn_p2.yml"
        h_rn_src.write_text(
            "hierarchy:\n  leisure_base:\n    - \"institute_hospitality_business\"\n\n"
            "related_names:\n"
            "  space_telescope_comm_center:\n"
            "    - \"space_telescope_comm_center\"\n"
            "    - \"space_telescope_comm_center_reb\"\n\n"
            "fortune_sets_expire_map: {}\n",
            encoding="utf-8",
        )
        d_rn_src.write_text("drawing:\n  passive: []\n", encoding="utf-8")
        hr1 = adapt_city_hierarchy_for_407(h_rn_src, d_rn_src, h_rn_p1)
        self.assertEqual(hr1["contract_companion_related_names_added"], 23)
        p1_txt = h_rn_p1.read_text(encoding="utf-8")
        self.assertIn('  institute_hospitality_business:\n    - "institute_hospitality_business"\n', p1_txt)
        self.assertIn('  martial_arts_museum:\n    - "martial_arts_museum"\n', p1_txt)
        self.assertIn('  sad_appeases:\n    - "sad_appeases"\n', p1_txt)
        hr2 = adapt_city_hierarchy_for_407(h_rn_p1, h_rn_p1, h_rn_p2)
        self.assertEqual(hr2["contract_companion_related_names_added"], 0)
        self.assertEqual(h_rn_p1.read_bytes(), h_rn_p2.read_bytes())

    def test_hierarchy_options_quests_earth_plist_and_lua_zip_adapters_idempotently(self) -> None:
        # 1. Hierarchy + drawings + quests_updates merge, skin unwrap, version stripping, Pass-2 idempotency
        h_src = self.root / "hierarchy.yml"
        d_src = self.root / "drawings.yml"
        qu_src = self.root / "quests_updates.yml"
        h_p1 = self.root / "city_hierarchy_407.yml"
        h_p2 = self.root / "city_hierarchy_407_p2.yml"

        h_src.write_text(
            "rooms:\n  room_0:\n    id: 0\n"
            "hierarchy:\n"
            "  terrain_base:\n"
            '    # - "bridge_leviathan_buildsite"\n'
            '    # - "bridge_leviathan_buildsite_real"\n'
            '    # - "bridge_leviathan_stage1"\n'
            "  city_buildsite_base:\n"
            '    # - "bridge_leviathan_buildsite:8010"\n'
            '    # - "bridge_leviathan_buildsite_real:8010"\n'
            "  city_factory_base:\n"
            '    - "airport_plane_city_factory_base:22270"\n'
            "  board_orders_base:\n"
            '    - "airport_terminal_stage1"\n',
            encoding="utf-8",
        )
        d_src.write_text(
            "drawing:\n"
            "  gui_features_groups:\n"
            "    bus_station:\n"
            '#      - "central_warehouse_stage1"\n'
            '#      - "central_warehouse_stage4"\n'
            "  auto_build_place:\n"
            '    - "demo_place"\n'
            '    - "beltway_geo_quantum_back"\n'
            '    - "beltway_geo_quantum_place"\n'
            '    - "beltway_hoover_bridge_place"\n'
            '    - "beltway_hoover_bridge_place:8000"\n'
            "  passive:\n"
            '    - "first_furniture_workshop_place"\n'
            '    - "beltway_geo_quantum_back"\n'
            '    - "keep_me_passive"\n'
            "  road_links:\n"
            "    bridge_leviathan_project_stage4: &bridge_leviathan_project_stage4\n"
            "      road_1:\n"
            "        x: 2\n"
            "        y: 18\n"
            "        flag: 1\n"
            "    beltway_geo_quantum_project_stage4:\n"
            "      road_1:\n"
            "        x: 21\n"
            "        y: 18\n"
            "        flag: 1\n"
            "  complex_objects:\n"
            "    bridge_leviathan_project_stage2:\n"
            "      subitems:\n"
            "        - main:\n"
            "            stage_textures:\n"
            '              - "bridge_leviathan_buildsite"\n'
            "    bridge_leviathan_project_stage4:\n"
            "      subitems:\n"
            "        - main:\n"
            "            stage_textures:\n"
            '              - "bridge_leviathan_stage1"\n'
            "    beltway_geo_quantum_project_stage2:\n"
            "      subitems:\n"
            "        - main:\n"
            "            stage_textures:\n"
            '              - "beltway_geo_quantum_stage1_v1_left"\n'
            "    skinned_demo:\n"
            "      skins:\n"
            "        default:\n"
            "          subitems:\n"
            "            - forest:\n"
            "                local_layer: -1\n"
            "                stage_textures:\n"
            '                  - "pine_bg"\n'
            "            - main:\n"
            "                stage_textures:\n"
            '                  - "skinned_demo_v1"\n',
            encoding="utf-8",
        )
        qu_src.write_text(
            "quests_goals_updates:\n"
            "  1001:\n"
            "    jump_to: demo_place\n"
            "live_events_updates:\n"
            "  9999:\n"
            "    skip: true\n",
            encoding="utf-8",
        )
        rh1 = adapt_city_hierarchy_for_407(h_src, d_src, h_p1, quests_updates_path=qu_src)
        self.assertTrue(rh1["appended_drawing_section"])
        h_txt = h_p1.read_text(encoding="utf-8")
        self.assertIn("use_new_quest_hints: true", h_txt)
        self.assertIn("quests_goals_updates:", h_txt)
        self.assertNotIn("live_events_updates:", h_txt)
        self.assertNotIn("airport_plane_city_factory_base:22270", h_txt)
        self.assertIn('    - "bridge_leviathan_stage1"\n', h_txt)
        self.assertIn('    - "bridge_leviathan_buildsite:8010"\n', h_txt)
        self.assertIn("    bridge_leviathan_stage1:\n      subitems:\n", h_txt)
        self.assertIn("    beltway_geo_quantum_buildsite:\n      subitems:\n", h_txt)
        self.assertIn('"beltway_geo_quantum_buildsite_v1_left"', h_txt)
        rl_part = h_txt.split("  road_links:\n", 1)[1].split("  complex_objects:\n", 1)[0]
        self.assertEqual(rl_part.count("&bridge_leviathan_project_stage4"), 1)
        self.assertIn("    bridge_leviathan_stage1:\n      road_1:\n", rl_part)
        self.assertIn("    beltway_geo_quantum_stage1:\n      road_1:\n", rl_part)
        self.assertIn("    skinned_demo:\n      subitems:\n", h_txt)
        self.assertIn("- forest:", h_txt)
        abp_part = h_txt.split("  auto_build_place:\n", 1)[1].split("  passive:\n", 1)[0]
        self.assertNotIn('"beltway_geo_quantum_back"', abp_part)
        self.assertIn('"beltway_geo_quantum_place"', abp_part)
        self.assertEqual(abp_part.count("beltway_hoover_bridge_place"), 1)
        passive_part = h_txt.split("  passive:\n", 1)[1].split("  road_links:\n", 1)[0]
        self.assertNotIn("first_furniture_workshop_place", passive_part)
        self.assertNotIn('"beltway_geo_quantum_back"', passive_part)
        self.assertIn('"keep_me_passive"', passive_part)
        gfg_block = h_txt.split("  gui_features_groups:\n", 1)[1].split("  auto_build_place:\n", 1)[0]
        self.assertIn('      - "central_warehouse_stage1"\n', gfg_block)
        self.assertIn('      - "central_warehouse_stage4"\n', gfg_block)
        self.assertNotIn('#      - "central_warehouse_stage1"', gfg_block)
        adapt_city_hierarchy_for_407(h_p1, h_p1, h_p2, quests_updates_path=qu_src)
        self.assertEqual(h_p1.read_bytes(), h_p2.read_bytes())

    def test_ring_road_single_object_building_place_and_rule_a_synthetic(self) -> None:
        b = Abba2Builder()
        # 1. Opening links: road_junction (bs=9, bsr=14->9) & transport_overpass (bs=11, bsr=1->9, st1=11->9)
        b.add_object("road_junction_place", "auto_creatable_building_place", {
            6: b.targets("road_junction_project_buildsite"), 44: "road_junction_old", 46: 9,
            73: b.qtags_raw("road_junction", "road_junction_place", "auto_creatable_building_place"),
            10070: b.rooms(0),
        })
        b.add_object("road_junction_back", "moutain_decor_base", {
            46: 1, 83: True, 10070: b.rooms(0), 753: b.hide_if_raw("road_junction_project_buildsite"),
        })
        b.add_object("road_junction_buildsite", "road_junction_buildsite_terrain_base", {
            17: 9000, 46: 9, 69: "road_junction", 82: "buildsite", 83: True, 10069: True, 10070: b.rooms(0),
        })
        b.add_object("road_junction_buildsite_real", "road_junction_buildsite_terrain_base", {
            20: 5, 46: 14, 69: "road_junction", 82: "buildsite", 83: True, 10069: True, 10070: b.rooms(0),
        })
        b.add_object("road_junction", "terrain_base", {46: 1, 10070: b.rooms(0)})
        b.add_object("transport_overpass_place", "auto_creatable_building_place", {
            6: b.targets("transport_overpass_project_buildsite"), 44: "old_ovp", 46: 9,
            73: b.qtags_raw("transport_overpass", "transport_overpass_place", "auto_creatable_building_place"),
            76: {77: "road_junction_project_stage3"},
            626: {627: {629: "road_junction_project_stage3"}},
            10070: b.rooms(0),
        })
        b.add_object("transport_overpass_back", "moutain_decor_base", {
            46: 1, 83: True, 10070: b.rooms(0), 753: b.hide_if_raw("transport_overpass_project_buildsite"),
        })
        b.add_object("transport_overpass_buildsite", "transport_overpass_buildsite_terrain_base", {
            17: 11300, 46: 11, 69: "transport_overpass", 82: "buildsite", 83: True, 10069: True, 10070: b.rooms(0),
        })
        b.add_object("transport_overpass_buildsite_real", "transport_overpass_buildsite_terrain_base", {
            20: 5, 46: 1, 69: "transport_overpass", 82: "buildsite", 83: True, 10069: True, 10070: b.rooms(0),
        })
        b.add_object("transport_overpass_stage1", "transport_overpass_buildsite_terrain_base", {
            46: 11, 69: "transport_overpass", 10070: b.rooms(0),
        })
        b.add_object("transport_overpass", "transport_overpass_terrain_base", {46: 1, 10070: b.rooms(0)})

        # 2. Ring Road hub (beltway_ring -> beltway_geo_quantum) + Leviathan bridge
        b.add_object("beltway_ring_stage1", "beltway_transportation_base", {46: 31, 69: "beltway_ring_stage2", 10070: b.rooms(0)})
        b.add_object("beltway_ring_stage2", "beltway_transportation_base", {46: 31, 69: "beltway_ring_stage3", 10070: b.rooms(0)})
        b.add_object("beltway_ring_stage3", "beltway_transportation_base", {
            46: 31, 109: struct.pack("<BBf", 0x49, 4, 0.24), 10070: b.rooms(0),
        })
        b.add_object("bridge_leviathan_place", "auto_creatable_building_place", {
            6: b.targets("bridge_leviathan_project_buildsite"), 46: 9,
            73: b.qtags_raw("bridge_leviathan", "bridge_leviathan_place", "auto_creatable_building_place"),
            626: {627: {629: "beltway_ring_project_stage4"}}, 10070: b.rooms(0),
        })
        b.add_object("bridge_leviathan_back", "moutain_decor_base", {46: 1, 83: True, 10070: b.rooms(0)})
        b.add_object("bridge_leviathan_buildsite", "buildsite_terrain_base", {
            17: 50000, 46: 28, 69: "bridge_leviathan_stage1", 626: {627: {629: "transport_overpass"}},
            82: "buildsite", 83: True, 10069: True, 10070: b.rooms(0),
        })
        b.add_object("bridge_leviathan_buildsite_real", "buildsite_terrain_base", {
            20: 3, 46: 28, 69: "bridge_leviathan_stage1", 626: {627: {629: "transport_overpass"}},
            82: "buildsite", 83: True, 10069: True, 10070: b.rooms(0),
        })
        b.add_object("bridge_leviathan_stage1", "terrain_base", {
            46: 28, 626: {627: {629: "transport_overpass"}}, 10070: b.rooms(0),
        })
        b.add_object("beltway_geo_quantum_place", "auto_creatable_building_place", {
            6: b.targets("beltway_geo_quantum_project_buildsite"), 46: 11,
            73: b.qtags_raw("beltway_geo_quantum_place", "auto_creatable_building_place"),
            626: {627: {629: "beltway_road7_project_stage8"}}, 10070: b.rooms(0),
        })
        b.add_object("beltway_geo_quantum_back", "moutain_decor_base", {
            46: 1, 73: b.qtags_raw("beltway_geo_quantum_back", "moutain_decor_base"),
            83: True, 10070: b.rooms(0),
        })
        b.add_object("beltway_geo_quantum_buildsite", "city_buildsite_base", {
            17: 100000, 46: 31, 69: "beltway_geo_quantum_stage1",
            82: "buildsite", 83: True, 10069: True, 10070: b.rooms(0),
        })
        b.add_object("beltway_geo_quantum_buildsite_real", "city_buildsite_base", {
            20: 3, 46: 31, 69: "beltway_geo_quantum_stage1",
            82: "buildsite", 83: True, 10069: True, 10070: b.rooms(0),
        })
        b.add_object("beltway_geo_quantum_stage1", "beltway_transportation_base", {46: 31, 69: "beltway_geo_quantum_stage2", 10070: b.rooms(0)})
        b.add_object("beltway_geo_quantum_stage2", "beltway_transportation_base", {46: 31, 69: "beltway_geo_quantum_stage3", 10070: b.rooms(0)})
        b.add_object("beltway_geo_quantum_stage3", "beltway_transportation_base", {
            46: 31, 109: struct.pack("<BBf", 0x49, 4, 0.34), 10070: b.rooms(0),
        })

        # 3. High-level Rule-A bridge (beltway_cobra Lv.78 -> bsr Lv.31, stage1 Lv.31) + circular prereq repair
        b.add_object("beltway_costalis_stage3", "beltway_transportation_base", {46: 31, 10070: b.rooms(0)})
        b.add_object("beltway_cobra_place", "auto_creatable_building_place", {
            6: b.targets("beltway_cobra_project_buildsite"), 46: 11,
            73: b.qtags_raw("beltway_cobra", "beltway_cobra_place", "auto_creatable_building_place"),
            626: {627: {629: "beltway_road2_project_stage7"}}, 10070: b.rooms(0),
        })
        b.add_object("beltway_cobra_back", "moutain_decor_base", {46: 1, 83: True, 10070: b.rooms(0)})
        b.add_object("beltway_cobra_buildsite", "buildsite_terrain_base", {
            17: 900000, 46: 78, 69: "beltway_cobra_stage1",
            82: "buildsite", 83: True, 10069: True, 10070: b.rooms(0),
        })
        b.add_object("beltway_cobra_buildsite_real", "buildsite_terrain_base", {
            20: 3, 46: 78, 69: "beltway_cobra_stage1",
            82: "buildsite", 83: True, 10069: True, 10070: b.rooms(0),
        })
        b.add_object("beltway_cobra_stage1", "terrain_base", {46: 78, 10070: b.rooms(0)})

        b.add_object("beltway_boomslang_stage1", "terrain_base", {46: 48, 10070: b.rooms(0)})
        b.add_object("beltway_suspension_bridge_entry_place", "auto_creatable_building_place", {
            6: b.targets("beltway_suspension_bridge_entry_project_buildsite"), 46: 11,
            73: b.qtags_raw("beltway_suspension_bridge_entry", "beltway_suspension_bridge_entry_place"),
            626: {627: {629: "beltway_boomslang_project_stage4"}}, 10070: b.rooms(0),
        })
        b.add_object("beltway_suspension_bridge_entry_buildsite", "buildsite_terrain_base", {
            17: 400000, 46: 49, 69: "beltway_suspension_bridge_entry_stage1",
            626: {627: {629: "beltway_suspension_bridge_stage1"}},
            82: "buildsite", 83: True, 10069: True, 10070: b.rooms(0),
        })
        b.add_object("beltway_suspension_bridge_entry_buildsite_real", "buildsite_terrain_base", {
            20: 3, 46: 49, 69: "beltway_suspension_bridge_entry_stage1",
            626: {627: {629: "beltway_suspension_bridge_stage1"}},
            82: "buildsite", 83: True, 10069: True, 10070: b.rooms(0),
        })
        b.add_object("beltway_suspension_bridge_entry_stage1", "terrain_base", {
            46: 49, 626: {627: {629: "beltway_suspension_bridge_stage1"}}, 10070: b.rooms(0),
        })

        src = self.root / "ring_road_syn.bin"
        p1 = self.root / "ring_road_syn_p1.bin"
        p2 = self.root / "ring_road_syn_p2.bin"
        src.write_bytes(b.to_bytes())
        adapt_city_items_for_407(src, p1)
        adapt_city_items_for_407(p1, p2)
        self.assertEqual(p1.read_bytes(), p2.read_bytes(), "Ring Road adaptation must be idempotent")

        objs, _ = parse_abba2(p1.read_bytes(), want_obj_keys=None)
        for pl, expected_qtags, expected_targets in (
            ("road_junction_place", {"road_junction_place", "building_place"}, ["road_junction_buildsite", "road_junction_buildsite_real"]),
            ("transport_overpass_place", {"transport_overpass_place", "building_place"}, ["transport_overpass_buildsite", "transport_overpass_buildsite_real"]),
            ("bridge_leviathan_place", {"bridge_leviathan_place", "building_place"}, ["bridge_leviathan_buildsite", "bridge_leviathan_buildsite_real"]),
            ("beltway_geo_quantum_place", {"beltway_geo_quantum", "beltway_geo_quantum_place", "building_place"}, ["beltway_geo_quantum_buildsite", "beltway_geo_quantum_buildsite_real"]),
            ("beltway_cobra_place", {"beltway_cobra_place", "building_place"}, ["beltway_cobra_buildsite", "beltway_cobra_buildsite_real"]),
            ("beltway_suspension_bridge_entry_place", {"beltway_suspension_bridge_entry_place", "building_place"}, ["beltway_suspension_bridge_entry_buildsite", "beltway_suspension_bridge_entry_buildsite_real"]),
        ):
            o = objs[pl]
            self.assertEqual(o[59], ["building_place"], pl)
            self.assertEqual(o[46], [1], pl)
            self.assertEqual(cnf_clauses_of(o), [], pl)
            self.assertNotIn(BUILDING_PLACE_REQUIRE_MODE_KEY, o, pl)
            self.assertEqual(targets_of(o), expected_targets, pl)
            self.assertEqual(qtags_of(o), expected_qtags, pl)

        for bk in ("road_junction_back", "transport_overpass_back", "bridge_leviathan_back", "beltway_geo_quantum_back", "beltway_cobra_back"):
            ob = objs[bk]
            self.assertEqual(ob[46], [DISABLED_PLACE_LEVEL], bk)
            self.assertEqual(rooms_of(ob), [DISABLED_PLACE_ROOM_ID], bk)
            self.assertEqual(ob[82], [False], bk)
            self.assertNotIn("beltway_geo_quantum", qtags_of(ob), bk)
            self.assertNotIn(108, ob, bk)

        # Classic 2013–2018 coin levels/prices + Rule-A early megabuck levels & sequential key 626 prerequisites
        self.assertEqual(objs["road_junction_buildsite"][46], [19])
        self.assertEqual(objs["road_junction_buildsite"][17], [300_000])
        self.assertEqual(objs["road_junction_buildsite_real"][46], [10])
        self.assertEqual(cnf_clauses_of(objs["road_junction_buildsite"]), [])
        self.assertEqual(objs["transport_overpass_buildsite"][46], [23])
        self.assertEqual(objs["transport_overpass_buildsite"][17], [600_000])
        self.assertEqual(objs["transport_overpass_buildsite_real"][46], [10])
        self.assertEqual(objs["transport_overpass_stage1"][46], [10])
        self.assertEqual(cnf_clauses_of(objs["transport_overpass_buildsite"]), [["road_junction"]])
        self.assertEqual(cnf_clauses_of(objs["transport_overpass_buildsite_real"]), [["road_junction"]])
        self.assertEqual(objs["bridge_leviathan_buildsite"][46], [55])
        self.assertEqual(objs["bridge_leviathan_buildsite"][17], [535_000])
        self.assertEqual(objs["bridge_leviathan_buildsite_real"][46], [31])
        self.assertEqual(objs["bridge_leviathan_stage1"][46], [31])
        self.assertEqual(
            cnf_clauses_of(objs["bridge_leviathan_buildsite"]),
            [["beltway_ring_stage1", "beltway_ring_stage2", "beltway_ring_stage3"]],
        )
        self.assertEqual(
            cnf_clauses_of(objs["bridge_leviathan_buildsite_real"]),
            [["beltway_ring_stage1", "beltway_ring_stage2", "beltway_ring_stage3"]],
        )
        self.assertEqual(
            cnf_clauses_of(objs["bridge_leviathan_stage1"]),
            [["beltway_ring_stage1", "beltway_ring_stage2", "beltway_ring_stage3"]],
        )
        self.assertEqual(cnf_clauses_of(objs["beltway_geo_quantum_buildsite"]), [["bridge_leviathan_stage1"]])
        self.assertEqual(cnf_clauses_of(objs["beltway_geo_quantum_buildsite_real"]), [["bridge_leviathan_stage1"]])
        self.assertEqual(objs["beltway_cobra_buildsite"][46], [31])
        self.assertEqual(objs["beltway_cobra_buildsite"][17], [30_000])
        self.assertEqual(objs["beltway_cobra_buildsite_real"][46], [31])
        self.assertEqual(objs["beltway_cobra_stage1"][46], [31])
        self.assertEqual(objs["beltway_cobra_stage1"][31], [700])
        self.assertEqual(cnf_clauses_of(objs["beltway_cobra_buildsite"]), [["beltway_costalis_stage3"]])
        self.assertEqual(cnf_clauses_of(objs["beltway_cobra_buildsite_real"]), [["beltway_costalis_stage3"]])
        for nm in (
            "beltway_suspension_bridge_entry_buildsite",
            "beltway_suspension_bridge_entry_buildsite_real",
            "beltway_suspension_bridge_entry_stage1",
        ):
            self.assertEqual(cnf_clauses_of(objs[nm]), [["beltway_boomslang_stage1"]], nm)

    def test_classic_2018_pricing_and_level_restoration_synthetic(self) -> None:
        b = Abba2Builder()
        # 1. Red Gate Bridge (inflated Lv.92 / 10,145,100 / exp 19,800; buildsite lacks key 31)
        b.add_object("bridge_red_gate_place", "building_place", {
            6: b.targets("bridge_red_gate_buildsite"), 46: 24, 61: -71187, 10070: b.rooms(0),
        })
        b.add_object("bridge_red_gate_buildsite", "railroad_bridge_object_base", {
            17: 10_145_100, 46: 92, 69: "bridge_red_gate", 10070: b.rooms(0),
        })
        b.add_object("bridge_red_gate_buildsite_real", "railroad_bridge_object_base", {
            20: 1, 46: 92, 69: "bridge_red_gate", 10070: b.rooms(0),
        })
        b.add_object("bridge_red_gate", "railroad_bridge_object_base", {
            31: 19_800, 46: 92, 10070: b.rooms(0),
        })
        # 2. Royal Station (inflated Lv.59 / 1,477,500)
        b.add_object("train_royal_station_buildsite", "train_station_x_buildsite_base", {
            17: 1_477_500, 31: 100, 46: 59, 69: "train_royal_station_stage1", 10070: b.rooms(0),
        })
        b.add_object("train_royal_station_buildsite_real", "train_station_x_buildsite_base", {
            20: 1, 31: 100, 46: 59, 69: "train_royal_station_stage1", 10070: b.rooms(0),
        })
        b.add_object("train_royal_station_stage4", "train_station_x_buildsite_base", {
            17: 1_477_500, 31: 1500, 46: 59, 10070: b.rooms(0),
        })
        # 3. Underground Railroad Tunnel Entrance (inflated 133,800 / Lv.1)
        b.add_object("railroad_tunnel1_place", "building_place", {
            6: b.targets("railroad_tunnel1_buildsite"), 46: 16, 61: -71191, 10070: b.rooms(0),
        })
        b.add_object("railroad_tunnel1_buildsite", "railroad_tunnel_object_base", {
            17: 133_800, 31: 100, 46: 1, 69: "railroad_tunnel1", 10070: b.rooms(0),
        })
        b.add_object("railroad_tunnel1_buildsite_real", "railroad_tunnel_object_base", {
            20: 1, 31: 100, 46: 1, 69: "railroad_tunnel1", 10070: b.rooms(0),
        })
        b.add_object("railroad_tunnel1", "railroad_tunnel_object_base", {
            17: 133_800, 31: 500, 46: 1, 10070: b.rooms(0),
        })
        # 4. Noah's Ark (inflated Lv.94 / 12,726,000 / exp 35,000; early MB stays Lv.28)
        b.add_object("noahs_ark_buildsite", "buildsite_terrain_base", {
            17: 12_726_000, 46: 94, 69: "noahs_ark_stage2", 10070: b.rooms(0),
        })
        b.add_object("noahs_ark_buildsite_real", "buildsite_terrain_base", {
            20: 13, 46: 28, 69: "noahs_ark_stage2", 10070: b.rooms(0),
        })
        b.add_object("noahs_ark_stage2", "terrain_base", {
            31: 35_000, 46: 1, 10070: b.rooms(0),
        })

        src = self.root / "pricing_syn.bin"
        p1 = self.root / "pricing_syn_p1.bin"
        p2 = self.root / "pricing_syn_p2.bin"
        src.write_bytes(b.to_bytes())
        s1 = adapt_city_items_for_407(src, p1)
        s2 = adapt_city_items_for_407(p1, p2)
        self.assertGreater(s1["classic_pricing_2018_restored"], 0)
        self.assertEqual(s2["classic_pricing_2018_restored"], 0)
        self.assertEqual(p1.read_bytes(), p2.read_bytes(), "Classic pricing adaptation must be idempotent")

        objs, _ = parse_abba2(p1.read_bytes(), want_obj_keys=None)
        self.assertEqual(objs["bridge_red_gate_buildsite"][46], [24])
        self.assertEqual(objs["bridge_red_gate_buildsite"][17], [41_000])
        self.assertEqual(objs["bridge_red_gate_buildsite"][31], [100])
        self.assertEqual(objs["bridge_red_gate_buildsite_real"][46], [24])
        self.assertEqual(objs["bridge_red_gate_buildsite_real"][20], [1])
        self.assertEqual(objs["bridge_red_gate"][46], [24])
        self.assertEqual(objs["bridge_red_gate"][31], [300])
        self.assertEqual(objs["train_royal_station_buildsite"][46], [24])
        self.assertEqual(objs["train_royal_station_buildsite"][17], [778_000])
        self.assertEqual(objs["train_royal_station_buildsite_real"][46], [24])
        self.assertEqual(objs["train_royal_station_stage4"][17], [778_000])
        self.assertEqual(objs["railroad_tunnel1_buildsite"][46], [24])
        self.assertEqual(objs["railroad_tunnel1_buildsite"][17], [36_000])
        self.assertEqual(objs["railroad_tunnel1"][17], [36_000])
        self.assertEqual(objs["railroad_tunnel1_place"][46], [1])
        self.assertEqual(objs["noahs_ark_buildsite"][46], [78])
        self.assertEqual(objs["noahs_ark_buildsite"][17], [3_400_000])
        self.assertEqual(objs["noahs_ark_buildsite_real"][46], [28])
        self.assertEqual(objs["noahs_ark_stage2"][31], [2_200])

    def test_spaceport_rail_gate_is_local_to_cargo_templates(self) -> None:
        src, dst = self.root / "raw.yml", self.root / "out.yml"
        old = "cargo_rocket_assembly_factor2_stage1"
        new = "cargo_rocket_assembly_factory_stage1"
        block = (
            '  - &spaceport_cargo3_railroad_template1\n    type: "fake"\n'
            '#    level: 30\n    require:\n      - "' + old + '"\n'
        )
        other = block.replace("cargo3", "manned3")
        src.write_text("railroad_templates:\n" + block + other, encoding="utf-8")
        adapt_city_options_for_407(src, dst)
        self.assertIn(block.replace(old, new) + other, dst.read_text(encoding="utf-8"))
        adapt_city_options_for_407(dst, src)
        self.assertEqual(src.read_bytes(), dst.read_bytes())

    def test_options_and_quests_and_earth_synthetic(self) -> None:
        o_src = self.root / "options.yml"
        o_p1 = self.root / "options_407.yml"
        o_p2 = self.root / "options_407_p2.yml"
        o_src.write_text(
            'railroad_templates:\n'
            '  - &beltway_road_template84\n'
            '    class: "beltway_road_buildsite84"\n'
            '    level: 31\n'
            '  - &beltway_road_template102\n'
            '    class: "beltway_road_buildsite102"\n'
            '    level: 9\n'
            '  - &beltway_road_template103\n'
            '    class: "beltway_road103"\n'
            '    type: "fake"\n'
            '    level: 9\n'
            '  - &beltway_road_template104\n'
            '    class: "beltway_road104"\n'
            '    type: "fake"\n'
            '    level: 9\n'
            '  - &beltway_uw_tunnel1_template\n'
            '    class: "beltway_uw_tunnel1_buildsite"\n'
            '    level: 9\n'
            '  - &beltway_uw_tunnel3_template\n'
            '    class: "beltway_uw_tunnel3_buildsite"\n'
            '    level: 9\n'
            '  - &beltway_vert_tunnel8_template\n'
            '    class: "beltway_vert_tunnel8_buildsite"\n'
            '    level: 9\n'
            '  - &beltway_vert_tunnel9_template\n'
            '    class: "beltway_vert_tunnel9_buildsite"\n'
            '    level: 9\n'
            '  - &template_vert_tunnel4_autobuild\n'
            '    class: "beltway_vert_tunnel4_autobuild"\n'
            '    feature:\n'
            '      - "atoll_release"\n'
            '  - &undersea_template\n'
            '    class: "undersea_tunnel_final"\n'
            '    type: "fake"\n'
            '  - &pipe_template1\n'
            '    class: "pipe_buildsite"\n'
            '    level: 47\n'
            'railroad:\n  "0":\n'
            '    map.train:\n'
            '#       - <<: *undersea_template\n'
            '#         pos: [83, -76]\n'
            '#         next_pos: [83, -78]\n'
            '#         prev_pos: [83, -75]\n'
            '#         tags: [undersea_tunnel_quest, beltway_aquamarine_arena]\n'
            '      - <<: *undersea_template\n'
            '        pos: [83, -78]\n'
            '        next_pos: [83, -79]\n'
            '        type: "start_point"\n'
            '        require: "beltway_tunnel4_project_stage7"\n'
            '        tags: [undersea_tunnel_quest, beltway_aquamarine_arena]\n'
            '      - class: "undersea_tunnel_final1"\n'
            '        pos: [83, -95]\n'
            '        type: "fake"\n'
            '        require: "tunnel_inlet_out"\n'
            '        tags: [undersea_tunnel_quest]\n'
            '      - <<: *pipe_template1\n'
            '        pos: [193, 183]\n'
            '        require: "pipeline_junction_stage1"\n'
            '        tags: ["pipeline"]\n'
            '    map:\n'
            '      - type: "building"\n'
            '        pos: [18, 172]\n'
            '        next_pos: [44, 176]\n'
            '        prev_pos: [2, 177]\n'
            '        tags: ["beltway_ring", "beltway_ring_gelicon", "beltway_novum_ring", "beltway_ring_geo_quantum"]\n'
            '      # - <<: *beltway_road_template84\n'
            '      #   pos: [10, 177]\n'
            '      #   next_pos: [9, 177]\n'
            '      #   prev_pos: [18, 172]\n'
            '      #   tags: ["railroad_novum_ring","beltway_novum_ring","beltway_road"]\n'
            '      - class: "beltway_road94_free"\n'
            '        pos: [2, 177]\n'
            '        next_pos: [-27, 163]\n'
            '        prev_pos: [18, 172]\n'
            '        tags: ["railroad_novum_ring","beltway_novum_ring","beltway_road"]\n'
            '        require: "beltway_road6_project_stage8"\n'
            '        type: "start_point"\n'
            '      # - <<: *beltway_road_template84\n'
            '      #   pos: [2, 177]\n'
            '      #   next_pos: [-22, 169]\n'
            '      #   prev_pos: [3, 177]\n'
            '      #   require: "beltway_ring6_project_stage8"\n'
            '      #   tags: ["railroad_novum_ring","beltway_novum_ring","beltway_road"]\n'
            '      # - type: "building" # HOOVER\n'
            '      #   pos: [-22, 169]\n'
            '      #   prev_pos: [2, 177]\n'
            '      #   next_pos: [-23, 168]\n'
            '      #   tags: ["railroad_novum_ring","beltway_novum_ring","beltway_road"]\n'
            '      # - <<: *beltway_road_template84\n'
            '      #   pos: [-26, 165]\n'
            '      #   prev_pos: [-25, 165]\n'
            '      #   next_pos: [-27, 164]\n'
            '      #   tags: ["railroad_novum_ring","beltway_novum_ring","beltway_road"]\n'
            '      - class: "beltway_road85_free"\n'
            '        pos: [-27, 163]\n'
            '        prev_pos: [2, 177]\n'
            '        next_pos: [-28, 163]\n'
            '        tags: ["railroad_novum_ring","beltway_novum_ring","beltway_road"]\n'
            '#      - <<: *beltway_road_template84\n'
            '#        pos: [-35, 155]\n'
            '#        tags: [beltway_novum_ring]\n'
            '#       - <<: *beltway_uw_tunnel1_template\n'
            '#         class: "beltway_uw_tunnel1_fake"\n'
            '#         pos: [106, -44]\n'
            '#         next_pos: [96, -47]\n'
            '# #        prev_pos: [107, -44]\n'
            '#         tags: ["beltway_smart_aquamarine","beltway_road"]\n'
            '#      - <<: *beltway_uw_tunnel1_template\n'
            '#        pos: [104, -44]\n'
            '#        tags: ["beltway_smart_aquamarine","beltway_road"]\n'
            '#      - <<: *beltway_vert_tunnel8_template\n'
            '#        pos: [-11, -104]\n'
            '#        tags: ["beltway_arena_solar"]\n'
            '      # - <<: *beltway_vert_tunnel9_template\n'
            '      #   pos: [-10, -105]\n'
            '      #   next_pos: [-8, -107]\n'
            '      #   prev_pos: [-15, -100]\n'
            '      #   tags: ["beltway_arena_solar"]\n'
            '      - <<: *beltway_road_template102\n'
            '        pos: [25, 216]\n'
            '        next_pos: [15, 215]\n'
            '        prev_pos: [23, 191]\n'
            '        require: "bridge_leviathan_project_stage4"\n'
            '        tags: ["beltway_ring_geo_quantum", "beltway_road"]\n'
            '      # - <<: *beltway_road_template104\n'
            '      #   pos: [23, 215]\n'
            '      #   next_pos: [22, 215]\n'
            '      #   prev_pos: [25, 216]\n'
            '      #   type: "start_point"\n'
            '      #   tags: ["beltway_ring_geo_quantum", "beltway_road"]\n'
            '      # - <<: *beltway_road_template103\n'
            '      #   pos: [16, 215]\n'
            '      #   next_pos: [15, 215]\n'
            '      #   prev_pos: [17, 215]\n'
            '      #   tags: ["beltway_ring_geo_quantum", "beltway_road"]\n'
            '      - <<: *beltway_road_template103\n'
            '        pos: [15, 215]\n'
            '        next_pos: [14, 215]\n'
            '        prev_pos: [25, 216]\n'
            '        require: "beltway_road7_project_stage8"\n'
            '        tags: ["beltway_ring_geo_quantum", "beltway_road"]\n'
            '      - class: "beltway_road84_free"\n'
            '        pos: [-100, 93]\n'
            '        type: "start_point"\n'
            '        require: "beltway_guron_stage1"\n'
            '        tags: ["beltway_ying_yang_novum", "beltway_road"]\n'
            '      - class: "beltway_crossing1_free"\n'
            '        pos: [-98, 95]\n'
            '        tags: ["beltway_ying_yang_novum", "beltway_road"]\n'
            '      - <<: *beltway_uw_tunnel1_template\n'
            '        class: "beltway_uw_tunnel1_fake"\n'
            '        pos: [-19, -98]\n'
            '        require: "beltway_exit_harbor_stage1"\n'
            '        tags: ["beltway_arena_solar"]\n'
            '      - <<: *template_vert_tunnel4_autobuild\n'
            '        pos: [-33, -82]\n'
            '        type: "start_point"\n'
            '        require: "beltway_tunnel_exit1_stage1"\n'
            '        tags: ["beltway_arena_solar"]\n'
            '      - class: "road_with_separator"\n'
            '        pos: [-97, 114]\n'
            '        type: "fake"\n'
            '        require:\n'
            '          - "beltway_crossing1_free"\n'
            'roads:\n  "0":\n    zone_road_objects:\n      "1":\n        field_create_object_class: "city2_expand9_real"\n        objects:\n          - 100009\n'
            '    fake_segments:\n      - from: [72, 149] # Gelicon\n        to: [73, 148]\n'
            '        require:\n          - "beltway_gelicon_project_stage1"\n'
            '      - from: [25, 209] # Leviathan\n        to: [25, 212]\n'
            '        require:\n          - "bridge_leviathan_project_stage1"\n          - "bridge_leviathan_project_stage2"\n          - "bridge_leviathan_project_stage3"\n          - "bridge_leviathan_project_stage4"\n'
            '      - from: [-2, 224] # Geoquantum\n        to: [1, 224]\n'
            '        require:\n          - "beltway_geo_quantum_project_stage1"\n          - "beltway_geo_quantum_project_stage4"\n'
            '      - from: [-37, 157]\n        to: [-37, 157]\n        class: \'road_with_separator3\'\n'
            '        require:\n          - "beltway_crossing2_free"\n'
            '  "1":\n    segments:\n      - from: [-1, 0]\n        to: [-1, 0]\n',
            encoding="utf-8",
        )
        ro1 = adapt_city_options_for_407(o_src, o_p1)
        self.assertEqual(ro1["road_segments_repaired"], 1)
        self.assertGreater(ro1["zone_road_objects_restored"], 0)
        self.assertEqual(ro1["room0_prebuilt_beltway_templates"], 7)
        self.assertEqual(ro1["room0_prebuilt_beltway_tiles"], 16)
        o_txt = o_p1.read_text(encoding="utf-8")
        self.assertNotIn("_project_", o_txt)
        # Beltway templates converted to finished classes + type: "fake"; non-beltway pipe untouched
        self.assertIn('  - &beltway_road_template84\n    class: "beltway_road84"\n    type: "fake"\n', o_txt)
        self.assertIn('  - &beltway_road_template102\n    class: "beltway_road_buildsite102"\n    type: "fake"\n', o_txt)
        self.assertIn('  - &beltway_uw_tunnel1_template\n    class: "beltway_uw_tunnel1"\n    type: "fake"\n', o_txt)
        self.assertIn('  - &beltway_vert_tunnel8_template\n    class: "beltway_vert_tunnel4"\n    type: "fake"\n', o_txt)
        self.assertIn('  - &beltway_vert_tunnel9_template\n    class: "beltway_vert_tunnel5"\n    type: "fake"\n', o_txt)
        self.assertIn('  - &template_vert_tunnel4_autobuild\n    class: "beltway_vert_tunnel4"\n    type: "fake"\n', o_txt)
        self.assertIn(
            '      - from: [-37, 157]\n        to: [-37, 157]\n        class: \'road_with_separator3\'\n'
            '        require:\n          - "road_spaceport_place"\n',
            o_txt,
        )
        self.assertIn('  - &pipe_template1\n    class: "pipe_buildsite"\n    level: 47\n', o_txt)
        # map.train undersea_tunnel_quest: restored tunnel4 tile keeps tunnel_inlet_out gate & links to [83, -78]
        self.assertIn(
            '      - <<: *undersea_template\n        pos: [83, -76]\n        next_pos: [83, -78]\n'
            '        prev_pos: [83, -75]\n        require: "tunnel_inlet_out"\n'
            '        tags: [undersea_tunnel_quest, beltway_aquamarine_arena]\n',
            o_txt,
        )
        self.assertIn('        pos: [83, -78]\n        next_pos: [83, -79]\n        prev_pos: [83, -76]\n', o_txt)
        self.assertIn('        require: "tunnel_inlet_out"\n        tags: [undersea_tunnel_quest, beltway_aquamarine_arena]\n', o_txt)
        self.assertIn('        pos: [193, 183]\n        require: "pipeline_junction_stage1"\n', o_txt)
        # Restored Ring Road sections: road6/hoover/road5 (synthesizing [9,177] & [-27,164]), tunnel3 shore tile -> uw_tunnel3, tunnel5
        self.assertIn('      - type: "building"\n        pos: [18, 172]\n        next_pos: [39, 176]\n        prev_pos: [10, 177]\n', o_txt)
        self.assertIn('      - class: "beltway_road94"\n        pos: [9, 177]\n        next_pos: [8, 177]\n        prev_pos: [10, 177]\n', o_txt)
        self.assertIn('      - type: "building" # HOOVER\n        pos: [-22, 169]\n        prev_pos: [2, 177]\n        next_pos: [-23, 168]\n', o_txt)
        self.assertIn('      - <<: *beltway_road_template84\n        pos: [-27, 164]\n        type: "fake"\n        prev_pos: [-26, 165]\n        next_pos: [-27, 163]\n', o_txt)
        self.assertIn('      - class: "beltway_road85"\n        pos: [-27, 163]\n        type: "fake"\n        prev_pos: [-27, 164]\n', o_txt)
        self.assertIn('      - <<: *beltway_uw_tunnel3_template\n        class: "beltway_uw_tunnel3"\n        pos: [106, -44]\n        type: "fake"\n        next_pos: [96, -47]\n        prev_pos: [107, -44]\n', o_txt)
        self.assertIn('      - <<: *beltway_vert_tunnel9_template\n        pos: [-10, -105]\n        type: "fake"\n', o_txt)
        # Pre-2020 `#      -` overlapping blocks must stay commented out
        self.assertIn('#      - <<: *beltway_road_template84\n#        pos: [-35, 155]\n', o_txt)
        self.assertIn('#      - <<: *beltway_uw_tunnel1_template\n#        pos: [104, -44]\n', o_txt)
        self.assertIn('#      - <<: *beltway_vert_tunnel8_template\n#        pos: [-11, -104]\n', o_txt)
        # Ring Road military road_with_separator stays intact
        self.assertIn('      - class: "road_with_separator"\n        pos: [-97, 114]\n        type: "fake"\n        require:\n          - "beltway_crossing1_free"\n', o_txt)
        # Ring Road road & tunnel tiles are all pre-built type: "fake" with links intact and requires stripped
        self.assertIn("next_pos: [23, 215]", o_txt)
        self.assertIn("prev_pos: [16, 215]", o_txt)
        self.assertIn('      - <<: *beltway_road_template104\n        pos: [23, 215]\n        next_pos: [22, 215]\n        prev_pos: [25, 216]\n        type: "fake"\n', o_txt)
        self.assertIn('      - class: "beltway_road84"\n        pos: [-100, 93]\n        type: "fake"\n', o_txt)
        self.assertIn('      - class: "beltway_crossing1_free"\n        pos: [-98, 95]\n        type: "fake"\n', o_txt)
        self.assertIn('      - <<: *beltway_uw_tunnel1_template\n        class: "beltway_uw_tunnel1"\n        pos: [-19, -98]\n        type: "fake"\n', o_txt)
        self.assertNotIn('type: "start_point"', o_txt.split("\n    map:\n", 1)[1])
        self.assertNotIn('require: "bridge_leviathan_stage1"', o_txt)
        self.assertNotIn('require: "beltway_guron_stage1"', o_txt)
        self.assertNotIn('require: "beltway_exit_harbor_stage1"', o_txt)
        self.assertNotIn('require: "beltway_tunnel_exit1_stage1"', o_txt)
        self.assertIn('- "bridge_leviathan_buildsite"', o_txt)
        self.assertIn('- "bridge_leviathan_stage1"', o_txt)
        self.assertIn('- "beltway_geo_quantum_stage3"', o_txt)
        ro2 = adapt_city_options_for_407(o_p1, o_p2)
        self.assertEqual(ro2["road_segments_repaired"], 0)
        self.assertEqual(ro2["zone_road_objects_restored"], 0)
        self.assertEqual(ro2["room0_prebuilt_beltway_templates"], 0)
        self.assertEqual(ro2["room0_prebuilt_beltway_tiles"], 0)
        self.assertEqual(o_p1.read_bytes(), o_p2.read_bytes())

        bad_opts = self.root / "bad_options.yml"
        bad_opts.write_text('roads:\n  "1":\n    segments:\n      - from: [-1, 0]\n        to: [0, -1]\n', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, r"roads room 1 segments"):
            adapt_city_options_for_407(bad_opts, self.root / "bad_out.yml")

        # 3. Quests: YAML &anchor preservation on blocked quests + show_reward promotion
        q_src = self.root / "quests.yml"
        q_p1 = self.root / "quests_407.yml"
        q_p2 = self.root / "quests_407_p2.yml"
        q_src.write_text(
            "airport_quest: &airport_quest\n  event: airport_event\n"
            "quest5001: &tmpl_blocked\n  id: 5001\n  require:\n  - {type: user, klass: level, count: 10}\n"
            "  goal:\n  - {type: field, action: create, klass: token_modern, count: 3}\n"
            "quest5002:\n  <<: *tmpl_blocked\n  id: 5002\n"
            "quest10076550:\n  id: 10076550\n  super_class: \"city_event_base\"\n"
            "  goal:\n  - {type: quest, action: \"completed\", klass: id, count: 10076562}\n"
            "  reward:\n    complete:\n    - roll: 0\n      items:\n      - menara_tower: {min_quantity: 1}\n"
            "quest10076562:\n  <<: *airport_quest\n  id: 10076562\n"
            "  reward:\n    complete:\n    - roll: 0\n      items:\n      - coins: {min_quantity: 10000}\n"
            "  show_reward:\n    complete:\n    - roll: 0\n      items:\n      - coins: {min_quantity: 10000}\n      - menara_tower: {min_quantity: 1}\n"
            "badge_close_timber_industrialist:\n  <<: *badge\n  id: 10076238\n  feature:\n  - \"industrial_complex_up\"\n"
            "  goal:\n  - {type: event, klass: woodworking_plant_project_stage3, action: picked_timber_res, count: 5000}\n"
            "quest10082280:\n  <<: *event\n  id: 10082280\n  swf_name: \"quest10082280.swf\"\n"
            "  start_begin_date: \"2023-02-23 10:00:00 +02:00\"\n  start_end_date: \"2023-03-02 10:00:00 +02:00\"\n"
            "  require:\n  - {type: user, klass: level, count: 30}\n"
            "  goal:\n  - {type: quest, action: \"completed\", klass: id, count: 10082292}\n"
            "  reward:\n    complete:\n    - roll: 0\n      items:\n      - processor_quantum_line_unlock: {min_quantity: 1}\n"
            "quest10082281:\n  <<: *quest_event\n  id: 10082281\n  event: robotization_industry\n"
            "  require:\n  - {type: quest, action: running, count: 10082280}\n"
            "quest10082292:\n  <<: *quest_event\n  id: 10082292\n  event: robotization_industry\n"
            "  require:\n  - {type: parent, klass: id, count: 10082291}\n"
            "  reward:\n    complete:\n    - roll: 0\n      items:\n      - coins: {min_quantity: 7520}\n",
            encoding="utf-8",
        )
        cat_syn = {"token_modern": {"superclass": "project_token"}, "woodworking_plant_stage1": {"superclass": "shipping_resources_factory_base"}}
        rq1 = adapt_city_quests_for_407(q_src, q_p1, catalog=cat_syn)
        self.assertGreaterEqual(rq1["promoted_show_rewards"], 2)
        self.assertEqual((rq1["rewired_room1_badges"], rq1["revived_room1_events"]), (1, 1))
        q_txt = q_p1.read_text(encoding="utf-8")
        self.assertIn("&tmpl_blocked", q_txt)
        self.assertIn("<<: *tmpl_blocked", q_txt)
        self.assertIn("klass: woodworking_plant_stage1", q_txt)
        self.assertNotIn("<<: *quest_event", q_txt)
        self.assertNotIn("event: robotization_industry", q_txt)
        self.assertIn("- {type: user, klass: level, count: 30}", q_txt.split("quest10082281:", 1)[1].split("quest10082292:", 1)[0])
        self.assertIn("processor_quantum_line_unlock: {min_quantity: 1}", q_txt.split("quest10082292:", 1)[1])
        self.assertNotEqual(len(q_p1.read_bytes()) % 8192, 0)
        rq2 = adapt_city_quests_for_407(q_p1, q_p2, catalog=cat_syn)
        self.assertEqual((rq2["rewired_room1_badges"], rq2["revived_room1_events"]), (0, 0))
        self.assertEqual(q_p1.read_bytes(), q_p2.read_bytes())

        # 4. Earth: overlay variant map unwrapping, forest_tree_01 typo fix, % 8192 != 0 guard,
        #    plus Room 0 airport overlay foreground extraction & +sourcePadding[1] rebaking.
        e_src = self.root / "city_earth.dat"
        e_dst = self.root / "city_earth_407.dat"
        e_src.write_text(json.dumps({
            "descriptor": {
                "rooms": [{
                    "flora": [{"texture": "forest_tree_01", "x": 1, "y": 2}],
                    "overlays": {"pit": {"variants": {"stage1": {"map": ["0110", "1111"]}}}},
                }]
            }
        }), encoding="utf-8")
        re_rep = adapt_city_earth_for_407(e_src, e_dst)
        self.assertEqual(re_rep["variants_unwrapped"], 1)
        self.assertFalse(re_rep["airport_overlay_rebaked"])
        self.assertNotEqual(len(e_dst.read_bytes()) % 8192, 0)
        e_doc = json.loads(e_dst.read_bytes().decode("utf-8"))
        self.assertEqual(e_doc["descriptor"]["rooms"][0]["overlays"]["pit"]["variants"]["stage1"], ["0110", "1111"])
        self.assertEqual(e_doc["descriptor"]["rooms"][0]["flora"][0]["texture"], "forest_tree_1")

        # 4b. Synthetic Room 0 airport overlay rebaking (zero external data): shifts foreground by +sourcePadding[1]
        #     onto unshifted base tiles under prefix 'z', builds exact RGBA mipmap, and is Pass-2 idempotent.
        syn_cache = self.root / "syn_earth_cache"
        syn_out_icity = self.root / "syn_out_icity"
        syn_tile = 16
        grass_px = bytes([115, 186, 77] * (syn_tile * syn_tile))
        # Coastal base tile at (row=2, col=2) has blue water on left half, grass on right half; (row=3, col=2) is sand.
        coast_row2 = bytearray(grass_px)
        for y in range(syn_tile):
            for x in range(6):
                k = (y * syn_tile + x) * 3
                coast_row2[k : k + 3] = bytes([70, 160, 220])
        sand_row3 = bytes([230, 210, 120] * (syn_tile * syn_tile))
        _write_png(syn_cache / "earth_0_2_2.png", syn_tile, syn_tile, bytes(coast_row2), color_type=2)
        _write_png(syn_cache / "earth_0_3_2.png", syn_tile, syn_tile, sand_row3, color_type=2)
        # Source overlay tiles (2x2 at rect=[1,1,2,2]): (0,0) & (1,0) pure grass; (0,1) has a red marker at y=6..9, x=6..9;
        # (1,1) matches coast_row2 except a dark concrete patch at y=2..5, x=8..11 (shifted +12 -> lands in row 2, y=0..1).
        _write_png(syn_cache / "earth_0_a_0_0_0.png", syn_tile, syn_tile, grass_px, color_type=2)
        _write_png(syn_cache / "earth_0_a_0_1_0.png", syn_tile, syn_tile, grass_px, color_type=2)
        ov01 = bytearray(grass_px)
        for y in range(6, 10):
            for x in range(6, 10):
                k = (y * syn_tile + x) * 3
                ov01[k : k + 3] = bytes([220, 40, 40])
        _write_png(syn_cache / "earth_0_a_0_0_1.png", syn_tile, syn_tile, bytes(ov01), color_type=2)
        ov11 = bytearray(coast_row2)
        for y in range(2, 6):
            for x in range(8, 12):
                k = (y * syn_tile + x) * 3
                ov11[k : k + 3] = bytes([205, 210, 215])
        _write_png(syn_cache / "earth_0_a_0_1_1.png", syn_tile, syn_tile, bytes(ov11), color_type=2)

        e_rb_src = self.root / "city_earth_rb.dat"
        e_rb_dst1 = self.root / "city_earth_rb_p1.dat"
        e_rb_dst2 = self.root / "city_earth_rb_p2.dat"
        e_rb_src.write_text(json.dumps({
            "descriptor": {
                "rooms": [{
                    "common": {"prefix": "earth_0", "tile": syn_tile, "mipSize": 4},
                    "map": ["00000", "00000", "00100", "00100", "00000"],
                    "overlays": {
                        "airport": {
                            "prefix": "a",
                            "rect": [1, 1, 2, 2],
                            "variants": {"data": {"map": ["11", "11"], "source_img": "Earth/overlay/flying_field.png"}},
                        }
                    },
                }]
            }
        }), encoding="utf-8")
        rb1 = adapt_city_earth_for_407(
            e_rb_src,
            e_rb_dst1,
            earth_asset_cache_dir=syn_cache,
            out_icity_dir=syn_out_icity,
            airport_shift_x=4,
            airport_shift_y=12,
        )
        self.assertTrue(rb1["airport_overlay_rebaked"])
        self.assertEqual(rb1["airport_overlay_prefix"], AIRPORT_OVERLAY_REBAKE_PREFIX)
        self.assertEqual(rb1["airport_overlay_rect"], [1, 1, 2, 3])
        self.assertEqual(rb1["airport_overlay_tiles_written"], 2)  # only (1,1) and (2,1) receive shifted fg!
        rb_doc = json.loads(e_rb_dst1.read_text(encoding="utf-8"))
        rb_ov = rb_doc["descriptor"]["rooms"][0]["overlays"]["airport"]
        self.assertEqual(rb_ov["prefix"], AIRPORT_OVERLAY_REBAKE_PREFIX)
        self.assertEqual(rb_ov["rect"], [1, 1, 2, 3])
        self.assertEqual(rb_ov["variants"]["data"], ["00", "01", "01"])
        self.assertFalse((syn_out_icity / "earth_0_z_0_0_1.png").exists())
        # Verify red marker moved from (r=0, y=6..9, x=6..9) by (+4, +12) -> (r=1, y=2..5, x=10..13) while blue water on left half of (1,1) stayed intact!
        tw, th, t11 = _read_png_rgb(syn_out_icity / "earth_0_z_0_1_1.png")
        self.assertEqual((tw, th), (syn_tile, syn_tile))
        self.assertEqual(tuple(t11[(3 * syn_tile + 11) * 3 : (3 * syn_tile + 11) * 3 + 3]), (220, 40, 40))
        self.assertEqual(tuple(t11[(3 * syn_tile + 2) * 3 : (3 * syn_tile + 2) * 3 + 3]), (70, 160, 220))
        # Verify concrete patch moved from (r=1, y=2..5, x=8..11) by (+4, +12) -> (r=1, y=14..15) and (r=2, y=0..1, x=12..15) on sand tile (2,1)
        _, _, t21 = _read_png_rgb(syn_out_icity / "earth_0_z_0_2_1.png")
        self.assertEqual(tuple(t21[(1 * syn_tile + 13) * 3 : (1 * syn_tile + 13) * 3 + 3]), (205, 210, 215))
        self.assertEqual(tuple(t21[(10 * syn_tile + 13) * 3 : (10 * syn_tile + 13) * 3 + 3]), (230, 210, 120))
        # Verify RGBA mipmap size (2*4 x 3*4 = 8x12) and Pass-2 idempotency
        mip_bytes = (syn_out_icity / "earth_0_z_0_mip.png").read_bytes()
        mw, mh, mbd, mct = struct.unpack(">IIBB", mip_bytes[16:26])
        self.assertEqual((mw, mh, mbd, mct), (8, 12, 8, 6))
        rb2 = adapt_city_earth_for_407(e_rb_dst1, e_rb_dst2, earth_asset_cache_dir=syn_cache, out_icity_dir=syn_out_icity)
        self.assertFalse(rb2["airport_overlay_rebaked"])
        self.assertEqual(e_rb_dst1.read_bytes(), e_rb_dst2.read_bytes())

        # 5. Plist anchor patcher (both overwriting existing key 19, inserting omitted key 19, and registering
        #    rebaked earth_0_z_0_* PNG records in sorted order) + Pass-2 idempotency
        plist_p = self.root / "textures_2_png.plist"
        no_k19_nb = b"back_no_anc\x00"
        # Animation metadata precedes dimensions even when the anchor is omitted.
        no_k19_rec = _encode_abba2_dict([
            (12, bytes([0x47, len(no_k19_nb)]) + no_k19_nb),
            (22, _encode_abba2_dict([(24, b"\x47\x06plist\x00")])),
            (20, struct.pack("<BBii", 0x49, 8, 80, 50)),
        ])
        base_pl = bytearray(build_abba3_plist({"demo_tex_v1": ((-10, 20), (64, 64)), "untouched_v1": ((5, 5), (32, 32))}))
        base_pl += struct.pack("<H", len(no_k19_rec)) + no_k19_rec
        plist_p.write_bytes(bytes(base_pl))
        rp1 = patch_textures_plist_anchors(
            plist_p,
            anchor_overrides={"demo_tex_v1": (-110, 120), "back_no_anc": (-95, 51)},
            earth_tiles_dir=syn_out_icity,
        )
        self.assertEqual(rp1["patched"], 5)  # 2 anchors + 2 earth tiles + 1 earth mip
        self.assertEqual(rp1["earth_records_added"], 3)
        p1_pl_bytes = plist_p.read_bytes()
        rp2 = patch_textures_plist_anchors(
            plist_p,
            anchor_overrides={"demo_tex_v1": (-110, 120), "back_no_anc": (-95, 51)},
            earth_tiles_dir=syn_out_icity,
        )
        self.assertEqual(rp2["patched"], 0)
        self.assertEqual(rp2["earth_records_added"], 0)
        self.assertEqual(plist_p.read_bytes(), p1_pl_bytes)
        parsed_pl, has_k19 = load_textures_plist_with_anchor_presence(plist_p)
        self.assertEqual(parsed_pl["demo_tex_v1"], ((-110, 120), (64, 64)))
        self.assertEqual(parsed_pl["back_no_anc"], ((-95, 51), (80, 50)))
        self.assertEqual(parsed_pl["earth_0_z_0_1_1"][1], (syn_tile, syn_tile))
        self.assertEqual(parsed_pl["earth_0_z_0_2_1"][1], (syn_tile, syn_tile))
        self.assertEqual(parsed_pl["earth_0_z_0_mip"][1], (8, 12))
        self.assertTrue({"demo_tex_v1", "back_no_anc", "untouched_v1"} <= has_k19)

        # 6. object_images.city@2x.zip Lua adaptation + repack_apk.patch_init_lua_zoom idempotency
        zp = self.root / "object_images.city@2x.zip"
        with zipfile.ZipFile(zp, "w") as zf:
            zf.writestr("scripts2/airport_new_plane.lua", "if get_table_size(t) > 0 then end\n")
            zf.writestr("scripts2/craft_helicopter.lua", 'local m = get_skins_manager():get_skin_for_item("craft_helicopter")\n')
            zf.writestr("city_map_dlg.lua", "require('city_map_dlg_buttons')\nif zone_btn then\n\tif framework:is_enable_map_warp_tool() then\n\t\tzone_btn.alpha = 0.5\n\tend\nend\n")
            zf.writestr("city_map_dlg_buttons.lua", "function get_fast_move_button()\n\treturn fast_move_button_ru\nend\n")
            zf.writestr("city_map_dlg_notification_scripting.lua", "function update_map_button()\n\tframework:country_view():update_hud_buttons()\nend\n")
            zf.writestr("regional_route_sounds_impl.lua", "local regional_route = {}\nreturn regional_route\n")
            zf.writestr("beltway_map_dlg.lua", "return beltway_params.collection_profit_percent\n")
            zf.writestr(
                "petroleum_pumping_station_page.lua",
                'framework:dialogs():show_msgbox_ex_dlg(c, t, "", fn, btn, milk.milk_dialog_theme_type.new)\n',
            )
            zf.writestr(
                "petroleum_pumping_station_bubble.lua",
                "\t\t\t\tframework:dialogs():show_show_not_enough_bucks_dialog( force_cost, 3 )\n",
            )
            zf.writestr(
                "collection_materials_page.lua",
                'framework:dialogs():show_msgbox_ex_dlg(c, t, "", nil, "*CityOk", milk.milk_dialog_theme_type.new )\n',
            )
            zf.writestr(
                "industrial_ship_activate_cmd.lua",
                "\t\tobject.process_end = object.order_time * 1000\n\t\tobject.order_activated_time = game:get_server_time_sec()\t\n",
            )
            zf.writestr(
                "city_industrial_ship_dlg.lua",
                (
                    "old_object_state = 0\n"
                    "    elseif object.object_state == sqc.sqc_object_state.object_state_standby and object.order_activated_time == 0 then\n"
                    "        activate_ship(object)\n"
                    "    local info_button = dialog:find_child('info_button_small', true, false)\n"
                    "        if object.object_state == sqc.sqc_object_state.object_state_standby and object.has_order and object.order_activated_time == 0 then\n"
                    "            activate_ship(object)\n"
                ),
            )
            zf.writestr("ship_waiting_bubble.lua", "\t\t\t\tframework:dialogs():show_show_not_enough_bucks_dialog( force_cost, 3 )\n")
            zf.writestr("industrial_buy_resource_dlg.lua", "        framework:dialogs():show_show_not_enough_bucks_dialog( price, 3 )\n")
        rz1 = adapt_object_images_zip_for_407(zp)
        self.assertTrue(rz1["patched"])
        with zipfile.ZipFile(zp, "r") as zf:
            self.assertNotIn("beltway_map_dlg.lua", zf.namelist())
            self.assertNotIn("petroleum_pumping_station_page.lua", zf.namelist())
            self.assertNotIn("petroleum_pumping_station_bubble.lua", zf.namelist())
            self.assertNotIn("milk_dialog_theme_type", zf.read("collection_materials_page.lua").decode("utf-8"))
            self.assertIn("local get_table_size", zf.read("scripts2/airport_new_plane.lua").decode("utf-8"))
            self.assertIn("_cv:update_map_button()", zf.read("city_map_dlg_notification_scripting.lua").decode("utf-8"))
            self.assertNotIn("order_activated_time", zf.read("industrial_ship_activate_cmd.lua").decode("utf-8"))
            dlg_lua = zf.read("city_industrial_ship_dlg.lua").decode("utf-8")
            self.assertIn("is_activated = false", dlg_lua)
            self.assertNotIn("order_activated_time", dlg_lua)
            self.assertIn("find_child('info_button', true, false)", dlg_lua)
            self.assertIn("show_show_not_enough_bucks_dialog(3)", zf.read("ship_waiting_bubble.lua").decode("utf-8"))
            self.assertIn("show_show_not_enough_bucks_dialog(3)", zf.read("industrial_buy_resource_dlg.lua").decode("utf-8"))
        rz2 = adapt_object_images_zip_for_407(zp)
        self.assertFalse(rz2["patched"])
        self.assertTrue(rz2["already_patched"])

        repack_path = Path(__file__).resolve().parents[1] / "tools" / "repack_apk.py"
        spec = importlib.util.spec_from_file_location("repack_apk", repack_path)
        assert spec is not None and spec.loader is not None
        repack_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(repack_mod)
        sample_lua = b"function get_zoom_data(config)\n\tlocal zooms = {\n\t\t{\n\t\t\tmodel = 'iPad',\n\t\t\tminimum = 0.25\n\t\t},\n\t}\n\treturn zooms\nend\n"
        self.assertEqual(repack_mod.patch_init_lua_zoom(sample_lua, 0.0), (sample_lua, False))
        patched_lua, did = repack_mod.patch_init_lua_zoom(sample_lua, 0.14, 0.85)
        self.assertTrue(did)
        self.assertIn("minimum = 0.1400", patched_lua.decode("utf-8"))
        self.assertEqual(repack_mod.patch_init_lua_zoom(patched_lua, 0.14, 0.85), (patched_lua, False))

    def test_ui_zip_theme_color_and_yaml_restoration_idempotently(self) -> None:
        apk_p = self.root / "baseline_407.apk"
        apk_cell = {
            "type": "milk_widget",
            "tag": "cell",
            "children": [
                {
                    "type": "milk_label",
                    "tag": "caption",
                    "text_shadow": True,
                    "shadow_color": [0, 0, 0, 100],
                    "shadow_size": [-1, 1],
                },
                {
                    "type": "milk_label",
                    "tag": "tick",
                    "color": [95, 178, 220, 255],
                    "text_shadow": True,
                    "shadow_color": [0, 0, 0, 76],
                    "shadow_size": [-1, 1],
                },
                {
                    "type": "milk_label",
                    "tag": "btn_label",
                    "caption_id": "*\u0421ityBusesCreateRouteTrain",
                },
            ],
        }
        apk_space = {
            "type": "milk_widget",
            "tag": "rocket_part",
            "children": [
                {"type": "milk_label", "tag": "rocket_name", "color": [117, 173, 202, 255]},
                {"type": "milk_label", "tag": "card_black", "color": [0, 0, 0, 255]},
            ],
        }
        apk_yaml = (
            "color: &color_white\n"
            "    r: \"1\"\n"
            "    g: \"1\"\n"
            "    b: \"1\"\n"
            "    a: \"1\"\n"
            "shadow_layout: &shadow_black_03\n"
            "    color: *color_black_03\n"
            "    point:\n"
            "        x: -1\n"
            "        y: 1\n"
            "label:\n"
            "    color:\n"
            "        <<: *color_white\n"
            "    shadow_layout:\n"
            "        <<: *shadow_black_03\n"
            "    layout_rect:\n"
            "        x: -9\n"
            "        y: 38\n"
            "    resource_id: \"*\u0421ityBusesChangeRoute\"\n"
        )
        with zipfile.ZipFile(apk_p, "w") as za:
            za.writestr("assets/cell_phone.json", json.dumps(apk_cell, indent=4))
            za.writestr("assets/space_cell_phone.json", json.dumps(apk_space, indent=4))
            za.writestr("assets/route_dlg.yaml", apk_yaml)

        zip_cell = {
            "type": "milk_widget",
            "tag": "cell",
            "children": [
                {
                    "type": "milk_label",
                    "tag": "caption",
                    "color": [68, 121, 163, 255],
                    "text_shadow": False,
                },
                {
                    "type": "milk_label",
                    "tag": "tick",
                    "color": [68, 121, 163, 255],
                    "text_shadow": False,
                    "shadow_color": [0, 0, 0, 76],
                    "shadow_size": [-1, 1],
                },
                {
                    "type": "milk_label",
                    "tag": "btn_label",
                    "caption_id": "*CityBusesCreateRouteTrain",
                },
                {"type": "milk_image", "tag": "extra_child_kept"},
            ],
        }
        zip_space = {
            "type": "milk_widget",
            "tag": "rocket_part",
            "children": [
                {"type": "milk_label", "tag": "rocket_name", "color": [102, 98, 94, 255]},
                {"type": "milk_label", "tag": "card_black", "color": [0, 0, 0, 255]},
            ],
        }
        zip_only = {
            "type": "milk_widget",
            "tag": "new_dlg",
            "children": [
                {"type": "milk_label", "tag": "title_label", "color": [68, 121, 163, 255], "text_shadow": False},
            ],
        }
        zip_yaml = (
            "color: &color_white\n"
            "    r: \"1\"\n"
            "    g: \"1\"\n"
            "    b: \"1\"\n"
            "    a: \"1\"\n"
            "\n"
            "color: &color_blue\n"
            "    r: \"0.267\"\n"
            "    g: \"0.475\"\n"
            "    b: \"0.639\"\n"
            "    a: \"1\"\n"
            "\n"
            "################ shadows ##############\n"
            "shadow_layout: &shadow_black_03\n"
            "    color: *color_black_03\n"
            "    point:\n"
            "        x: -1\n"
            "        y: 1\n"
            "label:\n"
            "    color:\n"
            "        <<: *color_blue\n"
            "    layout_rect:\n"
            "        x: -9\n"
            "        y: 18\n"
            "    resource_id: \"*CityBusesChangeRoute\"\n"
            "- image_button_layout:\n"
            "    name: \"buff_info_btn\"\n"
        )
        proc_yaml = (
            "spinboard_layout: &processing_plant_spinboard\n"
            '  name: "processing_plant_spinboard"\n'
            '  create: "no"\n'
            "theme_button_layout: &material_button\n"
            '    name: "material_button"\n'
            '    create: "no"\n'
            "label_layout: &material_button_label\n"
            '    name: "material_button_label"\n'
            '    create: "no"\n'
            "theme_button_layout: &material2_button\n"
            '    name: "material2_button"\n'
            '    create: "no"\n'
            "label_layout: &material2_button_label\n"
            '    name: "material2_button_label"\n'
            '    create: "no"\n'
            "forms:\n"
            "  - label_layout:\n"
            '      name: "label_description"\n'
            "      color:\n"
            "        r: 0.267\n"
            "        g: 0.475\n"
            "        b: 0.639\n"
            "  - label_layout:\n"
            '      name: "label_description"\n'
            '      resource_id: "*MningMaterialsProductionTextInfo"\n'
            "  - theme_button_layout:\n"
            "      <<: *material_button\n"
            "      layout_rect:\n"
            "        x: 35\n"
            "        y: 59\n"
            "        cx: 96\n"
            "        cy: 33\n"
            "  - label_layout:\n"
            "      <<: *material_button_label\n"
            "      layout_rect:\n"
            "        x: 0\n"
            "        y: 0\n"
            "        cx: 82\n"
            "        cy: 33\n"
            "  - theme_button_layout:\n"
            "      <<: *material2_button\n"
            "      layout_rect:\n"
            "        x: 140\n"
            "        y: 59\n"
            "        cx: 96\n"
            "        cy: 33\n"
            "  - label_layout:\n"
            "      <<: *material2_button_label\n"
            "      layout_rect:\n"
            "        x: 0\n"
            "        y: 0\n"
            "        cx: 82\n"
            "        cy: 33\n"
            "  - spinboard_layout:\n"
            "      <<: *processing_plant_spinboard\n"
            "      layout_rect:\n"
            "        x: 20\n"
            "        y: 28\n"
            "        cx: 440\n"
            "        cy: 186\n"
        )
        upd_zip = self.root / "client_images_update.zip"
        with zipfile.ZipFile(upd_zip, "w") as zf:
            zf.writestr("cell_phone.json", json.dumps(zip_cell, indent=4))
            zf.writestr("space_cell_phone.json", json.dumps(zip_space, indent=4))
            zf.writestr("zip_only_phone.json", json.dumps(zip_only, indent=4))
            zf.writestr("route_dlg.yaml", zip_yaml)
            zf.writestr("city_processing_plant_page.yaml", proc_yaml)

        r1 = adapt_object_images_zip_for_407(upd_zip, baseline_apk=apk_p)
        self.assertTrue(r1["patched"])
        self.assertEqual(r1["theme_json_files_patched"], 3)
        self.assertEqual(r1["theme_json_widgets_restored"], 4)
        self.assertEqual(r1["theme_yaml_files_patched"], 2)
        self.assertNotEqual(r1["size"] % 8192, 0)

        with zipfile.ZipFile(upd_zip, "r") as zf:
            out_cell = json.loads(zf.read("cell_phone.json").decode("utf-8"))
            c0, c1, c2, c3 = out_cell["children"]
            self.assertNotIn("color", c0)
            self.assertTrue(c0["text_shadow"])
            self.assertEqual(c0["shadow_color"], [0, 0, 0, 100])
            self.assertEqual(c0["shadow_size"], [-1, 1])
            self.assertEqual(c1["color"], [95, 178, 220, 255])
            self.assertTrue(c1["text_shadow"])
            self.assertEqual(c2["caption_id"], "*CityBusesCreateRouteTrain")
            self.assertEqual(c3["tag"], "extra_child_kept")

            out_space = json.loads(zf.read("space_cell_phone.json").decode("utf-8"))
            self.assertEqual(out_space["children"][0]["color"], [117, 173, 202, 255])
            self.assertEqual(out_space["children"][1]["color"], [0, 0, 0, 255])

            out_only = json.loads(zf.read("zip_only_phone.json").decode("utf-8"))
            t_lbl = out_only["children"][0]
            self.assertNotIn("color", t_lbl)
            self.assertTrue(t_lbl["text_shadow"])
            self.assertEqual(t_lbl["shadow_color"], [0, 0, 0, 100])
            self.assertEqual(t_lbl["shadow_size"], [-1, 1])

            out_yaml = zf.read("route_dlg.yaml").decode("utf-8")
            self.assertNotIn("0.267", out_yaml)
            self.assertNotIn("&color_blue", out_yaml)
            self.assertNotIn("*color_blue", out_yaml)
            self.assertIn("<<: *color_white", out_yaml)
            self.assertIn("shadow_layout:\n        <<: *shadow_black_03", out_yaml)
            self.assertIn('resource_id: "*CityBusesChangeRoute"', out_yaml)
            self.assertIn('name: "buff_info_btn"', out_yaml)
            self.assertIn("y: 18", out_yaml)

            out_proc = zf.read("city_processing_plant_page.yaml").decode("utf-8")
            self.assertNotIn("0.267", out_proc)
            self.assertEqual(out_proc.count('visible: "no"'), 6)
            for wname in (
                "material_button",
                "material_button_label",
                "material2_button",
                "material2_button_label",
                "label_description",
            ):
                self.assertRegex(out_proc, rf'name: "{wname}"\r?\n[ \t]+visible: "no"')
            for anchor in ("material_button", "material_button_label", "material2_button", "material2_button_label"):
                self.assertRegex(
                    out_proc,
                    rf"<<:\s*\*{anchor}\r?\n[ \t]+layout_rect:\r?\n[ \t]+x:\s*-2000\r?\n[ \t]+y:\s*-2000\r?\n[ \t]+cx:\s*0\r?\n[ \t]+cy:\s*0",
                )
            self.assertIn("cy: 186", out_proc)
            self.assertNotRegex(out_proc, r'name: "processing_plant_spinboard"\r?\n[ \t]+visible: "no"')

        pass1_bytes = upd_zip.read_bytes()
        r2 = adapt_object_images_zip_for_407(upd_zip, baseline_apk=apk_p)
        self.assertFalse(r2["patched"])
        self.assertIn("city_processing_plant_page.yaml", r2["already_patched_members"])
        self.assertEqual(r2["theme_json_files_patched"], 0)
        self.assertEqual(r2["theme_yaml_files_patched"], 0)
        self.assertEqual(upd_zip.read_bytes(), pass1_bytes)

        # Fallback mode without baseline_apk still eliminates slate blue in JSON and inline YAML
        fb_zip = self.root / "fallback_ui.zip"
        with zipfile.ZipFile(fb_zip, "w") as zf:
            zf.writestr("zip_only_phone.json", json.dumps(zip_only))
            zf.writestr("inline.yaml", "color:\n    r: 0.267\n    g: 0.475\n    b: 0.639\n    a: 1\n")
        rfb = adapt_object_images_zip_for_407(fb_zip)
        self.assertEqual(rfb["theme_json_files_patched"], 1)
        self.assertEqual(rfb["theme_yaml_files_patched"], 1)
        with zipfile.ZipFile(fb_zip, "r") as zf:
            self.assertNotIn("color", json.loads(zf.read("zip_only_phone.json").decode("utf-8"))["children"][0])
            in_y = zf.read("inline.yaml").decode("utf-8")
            self.assertNotIn("0.267", in_y)
            self.assertIn("r: 1\n    g: 1\n    b: 1\n", in_y)

    def test_airport_transport_contracts_remap_extract_and_lua_patch_idempotently(self) -> None:
        b = Abba2Builder()
        # Use exact ABBA2 key-620 drop_actions schema (`621 -> 616 -> 617 -> 618/619`).
        def _action_block(actions: list[tuple[str, list[tuple[str, str]]]]) -> dict[int, object]:
            return {
                621: {
                    616: {
                        617: Repeat([
                            {
                                618: act,
                                619: {
                                    606: {
                                        610: {
                                            611: Repeat([
                                                {609: item, 612: {613: {614: "min_quantity", 615: qty}}}
                                                for item, qty in deltas
                                            ])
                                        }
                                    }
                                },
                            }
                            for act, deltas in actions
                        ])
                    }
                }
            }

        b.add_object("demo_pax_flight", "transportation_contract_base", {
            11191: "transportation_passengers",
            11192: 6,
            11193: 0,
            11194: {},
            11197: "train",
            620: _action_block([
                ("put", [("trains_passengers", "-400")]),
                ("pick", [("exp", "200"), ("big_airport_time_resource", "14400")]),
                ("pick_passengers", [("coins", "5000")]),
                ("cancel", [("coins", "1000")]),
            ]),
        })
        b.add_object("demo_cargo_flight", "transportation_contract_base", {
            11191: "transportation_resources",
            11192: 0,
            11193: 48,
            11194: {11195: Repeat(["plastic_res", "fuel_res"])},
            11197: "mining_trains",
        })
        b.add_object("demo_collector", "mega_collector", {11201: 100, 11203: 5})
        b.add_object("demo_military", "military_base_object_base", {11207: "army"})
        src_bin = self.root / "airport_src.bin"
        dst1 = self.root / "airport_p1.bin"
        dst2 = self.root / "airport_p2.bin"
        src_bin.write_bytes(b.to_bytes())

        adapt_city_items_for_407(src_bin, dst1)
        adapt_city_items_for_407(dst1, dst2)
        self.assertEqual(dst1.read_bytes(), dst2.read_bytes())

        objs, _ = parse_abba2(dst1.read_bytes())
        pax = objs["demo_pax_flight"]
        cargo = objs["demo_cargo_flight"]
        for k_old in (11191, 11192, 11193, 11194, 11197):
            self.assertNotIn(k_old, pax)
            self.assertNotIn(k_old, cargo)
        self.assertEqual(pax[11201], ["transportation_passengers"])
        self.assertEqual(pax[11202], [6])
        self.assertEqual(pax[11207], ["train"])
        self.assertEqual(cargo[11201], ["transportation_resources"])
        self.assertEqual(cargo[11203], [48])
        self.assertEqual(cargo[11204][0][11205], ["plastic_res", "fuel_res"])
        self.assertEqual(cargo[11207], ["mining_trains"])
        self.assertEqual(objs["demo_collector"][11201], [100])
        self.assertEqual(objs["demo_collector"][11203], [5])
        self.assertEqual(objs["demo_military"][11207], ["army"])

        cat_objs = extract_catalog_from_abba2(dst1, adapted_407=True)
        self.assertEqual(cat_objs["demo_pax_flight"]["transport_contract_type"], "transportation_passengers")
        self.assertEqual(cat_objs["demo_pax_flight"]["max_stops"], 6)
        self.assertEqual(cat_objs["demo_pax_flight"]["contract_transport_type"], "train")
        self.assertNotIn("military_branch", cat_objs["demo_pax_flight"])
        cat_json = self.root / "airport_cat.json"
        cat_json.write_text(json.dumps({"objects": cat_objs}), encoding="utf-8")
        reg = CatalogRegistry(legacy_catalog_path=cat_json)
        pax_spec = reg.contract_spec("demo_pax_flight")
        self.assertEqual(pax_spec["pick_passengers_coins"], 5000)
        self.assertEqual(pax_spec["cancel_coins"], 1000)
        self.assertEqual(pax_spec["consume_resources"], {"trains_passengers": 400})
        self.assertEqual(pax_spec["reward_exp"], 200)
        self.assertEqual(cat_objs["demo_cargo_flight"]["transport_contract_type"], "transportation_resources")
        self.assertEqual(cat_objs["demo_cargo_flight"]["resource_capacity"], 48)
        self.assertEqual(cat_objs["demo_cargo_flight"]["transport_resources"], ["plastic_res", "fuel_res"])
        self.assertEqual(cat_objs["demo_cargo_flight"]["contract_transport_type"], "mining_trains")
        self.assertNotIn("military_branch", cat_objs["demo_cargo_flight"])
        self.assertEqual(cat_objs["demo_military"]["military_branch"], "army")

        # Synthetic UI zip patching for city_transit_dlg.lua and city_airport_transport_upgrade.lua
        ui_zip = self.root / "airport_ui.zip"
        transit_lua = (
            "function on_buff_info_pressed()\n"
            "\tframework:dialogs():show_airport_contract_buff_info_dlg(contract_info.type_name)\n"
            "end\n"
            "function on_init_dialog()\n"
            "\tif framework:scene_view():get_tool_context():is_action_scheduled(1) then return end\n"
            "\telseif transport_object_type == sqc.city.transport_object_type.plane_object then\n"
            '        collection_info = framework:object_factory():get_unique_collections_config():get_unique_collection_info("airport_collection")\n'
            "        if collection_info then\n"
            "            need_show_buff_info = true\n"
            "        end\n"
            "        local contract_info = framework:object_factory():get_object_info_by_type_id(vehicle.contract_id)\n"
            "        if contract_info and contract_info.buff_section_name then\n"
            "            local unique_buildings_controller = framework:game():get_unique_building_controller()\n"
            "            if unique_buildings_controller then\n"
            "                total_profit = unique_buildings_controller:increase_airport_contract_productivity(total_profit, contract_info.buff_section_name)\n"
            "            end\n"
            "        end\n"
            "        framework:dialogs():show_show_not_enough_bucks_dialog( send_cost_mining_resources, 2 )\n"
            '        framework:dialogs():show_msgbox_ex_dlg(error_caption, text_dlg, "", nil, "*CityOk")\n'
            "end\n"
        )
        upgrade_lua = "local t = object_info.buff_section_name\n"
        with zipfile.ZipFile(ui_zip, "w") as zf:
            zf.writestr("city_transit_dlg.lua", transit_lua)
            zf.writestr("city_airport_transport_upgrade.lua", upgrade_lua)

        rz1 = adapt_object_images_zip_for_407(ui_zip)
        self.assertTrue(rz1["patched"])
        with zipfile.ZipFile(ui_zip, "r") as zf:
            self.assertNotIn("city_airport_transport_upgrade.lua", zf.namelist())
            patched_lua = zf.read("city_transit_dlg.lua").decode("utf-8")
            self.assertIn("tool_context.is_action_scheduled", patched_lua)
            self.assertIn("need_show_buff_info = false", patched_lua)
            self.assertNotIn("need_show_buff_info = true", patched_lua)
            self.assertNotIn("buff_section_name", patched_lua)
            self.assertNotIn("increase_airport_contract_productivity", patched_lua)
            self.assertIn("show_show_not_enough_bucks_dialog(2)", patched_lua)
            self.assertIn('show_msgbox_ex_dlg(error_caption, text_dlg, "")', patched_lua)
            self.assertNotIn('nil, "*CityOk"', patched_lua)
        pass1_zip_bytes = ui_zip.read_bytes()
        rz2 = adapt_object_images_zip_for_407(ui_zip)
        self.assertFalse(rz2["patched"])
        self.assertIn("city_transit_dlg.lua", rz2["already_patched_members"])
        self.assertEqual(ui_zip.read_bytes(), pass1_zip_bytes)

    def test_city_hall_global_config_keys_and_automate_count_export(self) -> None:
        b = Abba2Builder()
        b.add_root(
            GLOBAL_CONFIG_ROOT_KEY,
            {
                GLOBAL_CONFIG_SOCNET_KEY: {
                    10202: "sqsocial",
                    GLOBAL_CONFIG_ENV_KEY: {
                        10204: "prod",
                        10474: {10475: "city_hall_new_art"},
                        10476: {10477: "tax_collector_new_art"},
                        11291: 50,
                    },
                }
            },
        )
        b.add_object(
            "city_automate30",
            "automate_base",
            {3: 30, 20: 1, 31: 1, 82: "automation", 83: True, 90: 11101},
        )
        b.add_object(
            "city_automate2500",
            "automate_base",
            {3: 2500, 20: 15, 31: 1, 82: "automation", 83: True, 90: 11106},
        )
        b.add_object(
            "city_hall_new_art",
            "city_hall_leisure_base",
            {5: 60000, 17: 25000, 31: 180, 46: 8, 82: "leisures", 83: True, 90: 40123},
        )
        src = self.root / "city_hall_raw.bin"
        p1 = self.root / "city_hall_p1.bin"
        p2 = self.root / "city_hall_p2.bin"
        src.write_bytes(b.to_bytes())

        rep1 = adapt_city_items_for_407(src, p1)
        self.assertEqual(rep1["city_hall_config_keys_remapped"], 5)
        self.assertEqual(
            rep1["remapped_city_hall_config_counts"],
            {
                "10474->10492": 1,
                "10475->10493": 1,
                "10476->10494": 1,
                "10477->10495": 1,
                "11291->11301": 1,
            },
        )
        rep2 = adapt_city_items_for_407(p1, p2)
        self.assertEqual(rep2["city_hall_config_keys_remapped"], 0)
        self.assertEqual(p1.read_bytes(), p2.read_bytes())

        # Verify raw 4.07 keys inside rk=10200 -> 10201 -> 10203 directly
        _, roots = parse_abba2(p1, decode_extra_roots=frozenset({GLOBAL_CONFIG_ROOT_KEY}))
        gc_prod = roots[GLOBAL_CONFIG_ROOT_KEY][0][GLOBAL_CONFIG_SOCNET_KEY][0][GLOBAL_CONFIG_ENV_KEY][0]
        self.assertEqual(gc_prod[10492][0][10493], ["city_hall_new_art"])
        self.assertEqual(gc_prod[10494][0][10495], ["tax_collector_new_art"])
        self.assertEqual(gc_prod[11301], [50])
        for old_key in (10474, 10476, 11291):
            self.assertNotIn(old_key, gc_prod)

        # Verify catalog and global config extractors
        cat = extract_catalog_from_abba2(p1, adapted_407=True)
        self.assertEqual(cat["city_automate30"]["automate_count"], 30)
        self.assertEqual(cat["city_automate2500"]["automate_count"], 2500)
        cfgs = extract_global_configs_from_abba2(p1, adapted_407=True)
        self.assertEqual(
            cfgs["city_hall_config"],
            {
                "city_hall_type": "city_hall_new_art",
                "tax_collector_type": "tax_collector_new_art",
                "city_hall_auto_present": 50,
            },
        )

        # Verify event:change_tax points at 4.07 tax_collector_new_art, not 2019+ city_hall_new
        opts_src = self.root / "city_options_raw.yml"
        opts_dst = self.root / "city_options_407.yml"
        opts_src.write_text("quests_options:\n  foo: bar\n", encoding="utf-8")
        adapt_city_options_for_407(opts_src, opts_dst)
        opts_text = opts_dst.read_text(encoding="utf-8")
        self.assertIn("object: tax_collector_new_art", opts_text)
        self.assertNotIn("object: city_hall_new", opts_text)


class Room1LandmarkSyntheticTests(unittest.TestCase):
    """Standalone Room-1 synthetic regressions & fault-injection detectors (zero local data dependency)."""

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
        sample_opts = (
            'railroad_templates:\n'
            '  - &free_railroad_template19\n'
            '    class: "free_railroad56"\n'
            '    frame: "1"\n'
            '    feature:\n'
            '      - "mining_transport"\n'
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
            '      # - <<: *free_railroad_template17\n'
            '      #   pos: [119, -3]\n'
            '      #   type: "fake"\n'
            '      #   prev_pos: [114, -10]\n'
            '      #   next_pos: [122, -3]\n'
            '      - <<: *free_railroad_template16\n'
            '        pos: [122, -3]\n'
            '        type: "fake"\n'
            '        prev_pos: [114, -10]\n'
            '        type: "start_point"\n'
            '        require: "mining_road1_project_stage3"\n'
            '      - type: "building"\n'
            '        pos: [124, 29]\n'
            '        prev_pos: [124, 26]\n'
            '        next_pos: [124, 30]\n'
            '      # - class: "free_railroad_turn1"\n'
            '      #   pos: [124, 30]\n'
            '      #   prev_pos: [124, 26]\n'
            '      #   next_pos: [124, 35]\n'
            '      #   type: "fake"\n'
            '      - class: "mining_crossing_buildsite"\n'
            '        pos: [124, 36]\n'
            '        require: "mining_train_works_stage1"\n'
            '      # - <<: *free_railroad_template17\n'
            '      #   pos: [118, 41]\n'
            '      - type: "building"\n'
            '        pos: [114, 86]\n'
            '        require: "mining_tunnel1_project_stage3"\n'
        )
        o_src, o_p1, o_p2 = self.root / "r1_opts.yml", self.root / "r1_opts_407.yml", self.root / "r1_opts_407_p2.yml"
        o_src.write_text(sample_opts, encoding="utf-8")
        ro1 = adapt_city_options_for_407(o_src, o_p1)
        self.assertEqual(
            (
                ro1["room1_prebuilt_rail_tiles"],
                ro1["room1_mining_road_shells_restored"],
                ro1["room1_commented_rail_tiles_restored"],
                ro1["room1_rail_features_restored"],
                ro1["beltway_requires_rewired"],
            ),
            (2, 1, 2, 2, 2),
        )
        out_o = o_p1.read_text(encoding="utf-8")
        for tok in (
            'class: "free_railroad56"\n    type: "fake"',
            '- <<: *free_railroad_template17\n        pos: [119, -3]\n        type: "fake"',
            'prev_pos: [121, -3]',
            '- <<: *free_railroad_template19\n        type: "fake"\n        pos: [124, 29]',
            '- class: "free_railroad_turn1"\n        pos: [124, 30]\n        prev_pos: [124, 29]\n        next_pos: [124, 35]\n        third_pos: [128, 31]\n        type: "fake"',
            '- class: "mining_crossing"\n        pos: [124, 36]\n        type: "fake"',
            '# - <<: *free_railroad_template17\n      #   pos: [118, 41]',
            'require: "mining_tunnel1"',
        ):
            self.assertIn(tok, out_o)
        for bad_tok in ("mining_transport", "mining_railroad_template", "mining_crossing_buildsite", 'type: "start_point"', "mining_train_works_stage1"):
            self.assertNotIn(bad_tok, out_o)
        ro2 = adapt_city_options_for_407(o_p1, o_p2)
        self.assertEqual(
            (
                ro2["room1_prebuilt_rail_tiles"],
                ro2["room1_mining_road_shells_restored"],
                ro2["room1_commented_rail_tiles_restored"],
                ro2["room1_rail_features_restored"],
            ),
            (0, 0, 0, 0),
        )
        self.assertEqual(o_p1.read_bytes(), o_p2.read_bytes())

        fx = build_minimal_room1_synthetic_fixture(self.root / "fx")
        exp = build_independent_room1_expectations(fx["raw_items"], fx["raw_hier"], fx["raw_draw"])
        self.assertEqual(sorted(exp["expected"].keys()), ["bridge_kutang_place", "solar_panel_demo_place", "water_well2_place"])

        p1, p2 = self.root / "p1", self.root / "p2"
        p1.mkdir()
        p2.mkdir()
        adapt_city_items_for_407(fx["raw_items"], p1 / "city_items_2_407.bin")
        rh1 = adapt_city_hierarchy_for_407(fx["raw_hier"], fx["raw_draw"], p1 / "city_hierarchy_407.yml", city_items_bin_path=p1 / "city_items_2_407.bin")
        audit1 = audit_room1_outputs_independently(
            exp, p1 / "city_items_2_407.bin", p1 / "city_hierarchy_407.yml", fx["plist"], fx["asset_dir"], allowed_cpp_classes=self.ALLOWED_SYNTHETIC_CPP
        )
        self.assertEqual(audit1["failures"], [])
        self.assertGreaterEqual(rh1["complex_objects_cloned"], 2)

        adapt_city_items_for_407(p1 / "city_items_2_407.bin", p2 / "city_items_2_407.bin")
        rh2 = adapt_city_hierarchy_for_407(
            p1 / "city_hierarchy_407.yml", p1 / "city_hierarchy_407.yml", p2 / "city_hierarchy_407.yml", city_items_bin_path=p2 / "city_items_2_407.bin"
        )
        audit2 = audit_room1_outputs_independently(
            exp, p2 / "city_items_2_407.bin", p2 / "city_hierarchy_407.yml", fx["plist"], fx["asset_dir"], allowed_cpp_classes=self.ALLOWED_SYNTHETIC_CPP
        )
        self.assertEqual(audit2["failures"], [])
        self.assertEqual((rh2["room1_abp_fixed"], rh2["complex_objects_cloned"], rh2["companion_entries_cloned"]), (0, 0, 0))
        self.assertEqual((p1 / "city_items_2_407.bin").read_bytes(), (p2 / "city_items_2_407.bin").read_bytes())
        self.assertEqual((p1 / "city_hierarchy_407.yml").read_bytes(), (p2 / "city_hierarchy_407.yml").read_bytes())

    def test_room1_fault_injections_on_isolated_pass1_copies(self) -> None:
        fx = build_minimal_room1_synthetic_fixture(self.root / "fx")
        exp = build_independent_room1_expectations(fx["raw_items"], fx["raw_hier"], fx["raw_draw"])
        p1 = self.root / "p1_clean"
        p1.mkdir()
        adapt_city_items_for_407(fx["raw_items"], p1 / "city_items_2_407.bin")
        adapt_city_hierarchy_for_407(fx["raw_hier"], fx["raw_draw"], p1 / "city_hierarchy_407.yml", city_items_bin_path=p1 / "city_items_2_407.bin")
        clean_raw_items_bytes = fx["raw_items"].read_bytes()
        clean_p1_hier_bytes = (p1 / "city_hierarchy_407.yml").read_bytes()

        def clone_and_audit(case_name: str, mutator) -> tuple[int, list[tuple[str, str, str]]]:
            dst = self.root / f"fault_{case_name}"
            shutil.copytree(p1, dst)
            mutator(dst)
            res = audit_room1_outputs_independently(
                exp, dst / "city_items_2_407.bin", dst / "city_hierarchy_407.yml", fx["plist"], fx["asset_dir"], allowed_cpp_classes=self.ALLOWED_SYNTHETIC_CPP
            )
            return res["expected_count"], [(f["object"], f["stage"], f["reason"]) for f in res["failures"]]

        # Fault 1: Missing *_place entrypoint
        self.assertEqual(
            clone_and_audit("f1", lambda d: (d / "city_hierarchy_407.yml").write_text((d / "city_hierarchy_407.yml").read_text("utf-8").replace('    - "bridge_kutang_place"\n', ""), "utf-8")),
            (3, [("bridge_kutang_place", "entrypoint", "missing_from_auto_build_place_room_1")]),
        )

        # Fault 2: Deleting an entire landmark keeps expected denominator fixed at 3
        def mut_f2(d: Path) -> None:
            txt = (d / "city_hierarchy_407.yml").read_text("utf-8").replace('    - "bridge_kutang_back"\n', "").replace('    - "bridge_kutang_place"\n', "")
            txt = re.sub(r"    bridge_kutang(?:_back|_place|_buildsite|_project_buildsite|_project_stage1|_project_stage3)?:.*?(?=    water_well1_buildsite:)", "", txt, flags=re.S)
            (d / "city_hierarchy_407.yml").write_text(txt, "utf-8")

        self.assertEqual(
            clone_and_audit("f2", mut_f2),
            (3, [
                ("bridge_kutang_place", "entrypoint", "missing_from_auto_build_place_room_1"),
                ("bridge_kutang_back", "entrypoint", "missing_back_from_auto_build_place_room_1"),
                ("bridge_kutang_place", "drawing", "missing_pre_spawn_place_and_back_drawing"),
                ("bridge_kutang_buildsite", "drawing", "missing_stage_drawing"),
                ("bridge_kutang", "drawing", "missing_stage_drawing"),
            ]),
        )

        # Fault 3: Clickable building_place trapped in drawing.passive
        self.assertEqual(
            clone_and_audit("f3", lambda d: (d / "city_hierarchy_407.yml").write_text((d / "city_hierarchy_407.yml").read_text("utf-8").replace("  passive:\n", '  passive:\n    - "solar_panel_demo_place"\n', 1), "utf-8")),
            (3, [("solar_panel_demo_place", "interactivity", "clickable_place_in_passive")]),
        )

        # Fault 4: UI-icon-only missing map texture + flat sprite in has_no_first_frame without animation
        self.assertEqual(
            clone_and_audit(
                "f4",
                lambda d: (d / "city_hierarchy_407.yml").write_text(
                    (d / "city_hierarchy_407.yml").read_text("utf-8")
                    .replace('"bridge_kutang_buildsite_left_v1"', '"bridge_kutang_buildsite_icon"')
                    .replace("  has_no_first_frame:\n", '  has_no_first_frame:\n    - "solar_panel_demo_stage1"\n', 1),
                    "utf-8",
                ),
            ),
            (3, [
                ("bridge_kutang_buildsite", "drawing", "unresolved_stage_texture"),
                ("solar_panel_demo_stage1", "drawing", "no_first_frame_missing_animation"),
                ("solar_panel_demo_stage1", "drawing", "missing_stage_drawing"),
            ]),
        )

        # Fault 5: Wrong stage binding (buildsite -> _place art, stage1 -> _buildsite alias)
        self.assertEqual(
            clone_and_audit(
                "f5",
                lambda d: (d / "city_hierarchy_407.yml").write_text(
                    (d / "city_hierarchy_407.yml").read_text("utf-8")
                    .replace('    bridge_kutang_buildsite:\n      subitems:\n        - main:\n            stage_textures:\n              - "bridge_kutang_buildsite_left_v1"',
                             '    bridge_kutang_buildsite:\n      subitems:\n        - main:\n            stage_textures:\n              - "bridge_kutang_place_left_v1"')
                    .replace("    water_well2_stage1:\n      <<: *water_well1_stage1_complex", "    water_well2_stage1:\n      <<: *water_well1_buildsite_complex"),
                    "utf-8",
                ),
            ),
            (3, [
                ("bridge_kutang_buildsite", "stage_binding", "stage_texture_mismatch"),
                ("water_well2_stage1", "stage_binding", "stage_texture_mismatch"),
            ]),
        )

        # Fault 6: Shared root[620] create action level conflict
        self.assertEqual(
            clone_and_audit("f6", lambda d: (d / "city_items_2_407.bin").write_bytes((d / "city_items_2_407.bin").read_bytes().replace(b"-28\x00", b"-45\x00"))),
            (3, [("bridge_kutang_buildsite", "creation", "create_action_level_conflict")]),
        )

        # Fault 6b: Earth overlay contract gap across landmark stages
        res_ov = audit_room1_outputs_independently(
            exp, p1 / "city_items_2_407.bin", p1 / "city_hierarchy_407.yml", fx["plist"], fx["asset_dir"],
            allowed_cpp_classes=self.ALLOWED_SYNTHETIC_CPP,
            room1_earth_overlays={"well_pit": {"qtags": {"water_well2_stage1"}, "variants": {"stage1"}}},
        )
        self.assertEqual(res_ov["expected_count"], 3)
        self.assertEqual([(f['object'], f['stage'], f['reason']) for f in res_ov['failures']], [
            ('water_well2_buildsite', 'earth_overlay', 'missing_overlay_qtag'),
            ('water_well2_buildsite', 'earth_overlay', 'invalid_overlay_progress'),
            ('water_well2_stage1', 'earth_overlay', 'invalid_overlay_progress'),
        ])

        # Fault 7: Empty expectations and unparsed inputs raise ValueError
        with self.assertRaises(ValueError):
            audit_room1_outputs_independently({"expected": {}}, p1 / "city_items_2_407.bin", p1 / "city_hierarchy_407.yml", fx["plist"], fx["asset_dir"])
        bad_hier = self.root / "unparsed.yml"
        bad_hier.write_text("not_a_hierarchy: true\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            audit_room1_outputs_independently(exp, p1 / "city_items_2_407.bin", bad_hier, fx["plist"], fx["asset_dir"])

        self.assertEqual(fx["raw_items"].read_bytes(), clean_raw_items_bytes)
        self.assertEqual((p1 / "city_hierarchy_407.yml").read_bytes(), clean_p1_hier_bytes)

    def test_room1_missing_registration_recovery_and_insufficient_source_errors(self) -> None:
        fx = build_minimal_room1_synthetic_fixture(self.root / "fx")
        exp = build_independent_room1_expectations(fx["raw_items"], fx["raw_hier"], fx["raw_draw"])
        rec_dir = self.root / "recovery"
        rec_dir.mkdir()
        draw_unreg = fx["raw_draw"].read_text("utf-8").replace('    - "bridge_kutang_back"\n    - "bridge_kutang_place"\n', "")
        draw_unreg_path = rec_dir / "drawings_unreg.yml"
        draw_unreg_path.write_text(draw_unreg, encoding="utf-8")

        adapt_city_items_for_407(fx["raw_items"], rec_dir / "city_items_2_407.bin")
        rep1 = adapt_city_hierarchy_for_407(fx["raw_hier"], draw_unreg_path, rec_dir / "city_hierarchy_407.yml", city_items_bin_path=rec_dir / "city_items_2_407.bin")
        self.assertEqual(rep1["room1_abp_fixed"], 2)
        self.assertEqual(
            audit_room1_outputs_independently(
                exp, rec_dir / "city_items_2_407.bin", rec_dir / "city_hierarchy_407.yml", fx["plist"], fx["asset_dir"], allowed_cpp_classes=self.ALLOWED_SYNTHETIC_CPP
            )["failures"],
            [],
        )

        rep2 = adapt_city_hierarchy_for_407(rec_dir / "city_hierarchy_407.yml", draw_unreg_path, rec_dir / "city_hierarchy_407_p2.yml", city_items_bin_path=rec_dir / "city_items_2_407.bin")
        self.assertEqual(rep2["room1_abp_fixed"], 0)
        self.assertEqual((rec_dir / "city_hierarchy_407.yml").read_bytes(), (rec_dir / "city_hierarchy_407_p2.yml").read_bytes())

        draw_insuf = rec_dir / "drawings_insuf.yml"
        draw_insuf.write_text(re.sub(r"    bridge_kutang_project_(?:buildsite|stage1|stage3):.*?(?=    water_well1_buildsite:)", "", draw_unreg, flags=re.S), "utf-8")
        with self.assertRaisesRegex(ValueError, "bridge_kutang_buildsite"):
            adapt_city_hierarchy_for_407(fx["raw_hier"], draw_insuf, rec_dir / "insuf.yml", city_items_bin_path=rec_dir / "city_items_2_407.bin")

        hier_bad_zu = rec_dir / "hier_bad_zu.yml"
        hier_bad_zu.write_text(fx["raw_hier"].read_text("utf-8").replace("bridge_kutang_project_place", "bridge_missing_project_place"), "utf-8")
        with self.assertRaisesRegex(ValueError, "bridge_missing_project_place"):
            adapt_city_hierarchy_for_407(hier_bad_zu, fx["raw_draw"], rec_dir / "bad_zu.yml", city_items_bin_path=rec_dir / "city_items_2_407.bin")

    def test_room1_five_counterexamples_and_controls_on_pass1_outputs(self) -> None:
        fx = build_minimal_room1_synthetic_fixture(self.root / "fx5")
        exp = build_independent_room1_expectations(fx["raw_items"], fx["raw_hier"], fx["raw_draw"])
        p1 = self.root / "p1_base"
        p1.mkdir()
        adapt_city_items_for_407(fx["raw_items"], p1 / "city_items_2_407.bin")
        adapt_city_hierarchy_for_407(fx["raw_hier"], fx["raw_draw"], p1 / "city_hierarchy_407.yml", city_items_bin_path=p1 / "city_items_2_407.bin")

        base_objs, _ = parse_abba2(p1 / "city_items_2_407.bin")
        base_audit = audit_room1_outputs_independently(
            exp, p1 / "city_items_2_407.bin", p1 / "city_hierarchy_407.yml", fx["plist"], fx["asset_dir"],
            allowed_cpp_classes=self.ALLOWED_SYNTHETIC_CPP,
        )
        # Baseline + water_well2 legal shared water_well1_* drawing positive case
        self.assertEqual(base_audit["failures"], [])
        self.assertEqual(set(base_audit["spawned_places"]), {"bridge_kutang_place", "solar_panel_demo_place", "water_well2_place"})

        def run_single_mutation(case_name: str, *, want_bin: list[str], want_co: list[str], mutator) -> list[tuple[str, str, str]]:
            dst = self.root / f"ce_{case_name}"
            shutil.copytree(p1, dst)
            mutator(dst)
            mut_objs, _ = parse_abba2(dst / "city_items_2_407.bin")
            changed_bin = sorted(k for k in set(base_objs) | set(mut_objs) if base_objs.get(k) != mut_objs.get(k))
            aud = audit_room1_outputs_independently(
                exp, dst / "city_items_2_407.bin", dst / "city_hierarchy_407.yml", fx["plist"], fx["asset_dir"],
                allowed_cpp_classes=self.ALLOWED_SYNTHETIC_CPP,
            )
            changed_co = sorted(k for k in set(base_audit["co_blocks"]) | set(aud["co_blocks"]) if base_audit["co_blocks"].get(k) != aud["co_blocks"].get(k))
            self.assertEqual(changed_bin, want_bin, f"{case_name}: unexpected binary diff")
            self.assertEqual(changed_co, want_co, f"{case_name}: unexpected complex_objects diff")
            return [(f["object"], f["stage"], f["reason"]) for f in aud["failures"]]

        def replace_once_in_hier(d: Path, old: str, new: str) -> None:
            txt = (d / "city_hierarchy_407.yml").read_text("utf-8")
            self.assertEqual(txt.count(old), 1)
            (d / "city_hierarchy_407.yml").write_text(txt.replace(old, new, 1), "utf-8")

        # Control A: bridge buildsite referencing foundation (_place) texture -> stage mismatch
        self.assertEqual(
            run_single_mutation(
                "ctrl_a",
                want_bin=[],
                want_co=["bridge_kutang_buildsite"],
                mutator=lambda d: replace_once_in_hier(
                    d,
                    '    bridge_kutang_buildsite:\n      subitems:\n        - main:\n            stage_textures:\n              - "bridge_kutang_buildsite_left_v1"',
                    '    bridge_kutang_buildsite:\n      subitems:\n        - main:\n            stage_textures:\n              - "bridge_kutang_place_left_v1"',
                ),
            ),
            [("bridge_kutang_buildsite", "stage_binding", "stage_texture_mismatch")],
        )

        # Control B: bridge_kutang_place requiring its own completed bridge_kutang -> unreachable
        self.assertEqual(
            run_single_mutation(
                "ctrl_b",
                want_bin=["bridge_kutang_place"],
                want_co=[],
                mutator=lambda d: mutate_single_abba2_object(
                    d / "city_items_2_407.bin",
                    "bridge_kutang_place",
                    lambda fs, sv: [(75, _encode_abba2_dict([(76, sv("bridge_kutang"))])) if fk == 75 else (fk, rb) for fk, rb in fs if fk != 626],
                ),
            ),
            [("bridge_kutang_place", "dependency", "unreachable_landmark_blocked")],
        )

        # Counterexample 1: bridge_kutang_buildsite main texture -> water_well1_buildsite_v1 (same stage, wrong building owner)
        self.assertEqual(
            run_single_mutation(
                "ce1",
                want_bin=[],
                want_co=["bridge_kutang_buildsite"],
                mutator=lambda d: replace_once_in_hier(
                    d,
                    '    bridge_kutang_buildsite:\n      subitems:\n        - main:\n            stage_textures:\n              - "bridge_kutang_buildsite_left_v1"',
                    '    bridge_kutang_buildsite:\n      subitems:\n        - main:\n            stage_textures:\n              - "water_well1_buildsite_v1"',
                ),
            ),
            [("bridge_kutang_buildsite", "drawing_owner", "wrong_landmark_texture_owner")],
        )

        # Counterexample 2: bridge_kutang_back distant texture -> water_well2_back (wrong landmark owner on back)
        self.assertEqual(
            run_single_mutation(
                "ce2",
                want_bin=[],
                want_co=["bridge_kutang_back"],
                mutator=lambda d: replace_once_in_hier(
                    d,
                    '    bridge_kutang_back:\n      subitems:\n        - main:\n            stage_textures:\n              - "bridge_kutang_back1"',
                    '    bridge_kutang_back:\n      subitems:\n        - main:\n            stage_textures:\n              - "water_well2_back"',
                ),
            ),
            [("bridge_kutang_back", "drawing_owner", "wrong_back_texture_owner")],
        )

        # Counterexample 3: bridge_kutang_place foundation main texture -> bridge_kutang_buildsite_left_v1 (wrong stage on place)
        self.assertEqual(
            run_single_mutation(
                "ce3",
                want_bin=[],
                want_co=["bridge_kutang_place"],
                mutator=lambda d: replace_once_in_hier(
                    d,
                    '    bridge_kutang_place:\n      subitems:\n        - main:\n            stage_textures:\n              - "bridge_kutang_place_left_v1"',
                    '    bridge_kutang_place:\n      subitems:\n        - main:\n            stage_textures:\n              - "bridge_kutang_buildsite_left_v1"',
                ),
            ),
            [("bridge_kutang_place", "stage_binding", "stage_texture_mismatch")],
        )

        # Counterexample 4: bridge_kutang_place prerequisite moved earlier from water_well2_stage1 to water_well2_buildsite (premature open)
        self.assertEqual(
            run_single_mutation(
                "ce4",
                want_bin=["bridge_kutang_place"],
                want_co=[],
                mutator=lambda d: mutate_single_abba2_object(
                    d / "city_items_2_407.bin",
                    "bridge_kutang_place",
                    lambda fs, sv: [(75, _encode_abba2_dict([(76, sv("water_well2_buildsite"))])) if fk == 75 else (fk, rb) for fk, rb in fs if fk != 626],
                ),
            ),
            [("bridge_kutang_place", "dependency", "premature_open_before_prerequisite_completed")],
        )

        # Counterexample 5: water_well2_buildsite upgrade target changed from water_well2_stage1 to itself (well cannot finish, bridge blocked)
        self.assertEqual(
            run_single_mutation(
                "ce5",
                want_bin=["water_well2_buildsite"],
                want_co=[],
                mutator=lambda d: mutate_single_abba2_object(
                    d / "city_items_2_407.bin",
                    "water_well2_buildsite",
                    lambda fs, sv: [(fk, sv("water_well2_buildsite") if fk == 69 else rb) for fk, rb in fs],
                ),
            ),
            [
                ("water_well2_buildsite", "upgrade_chain", "broken_stage_upgrade_target"),
                ("bridge_kutang_place", "dependency", "unreachable_landmark_blocked"),
            ],
        )

    def test_room1_clickable_building_place_recipe_unlock_and_single_object_rules(self) -> None:
        raw_dir = self.root / "r1_prog_raw"
        asset_dir = self.root / "r1_prog_assets"
        p1 = self.root / "r1_prog_p1"
        p2 = self.root / "r1_prog_p2"
        for d in (raw_dir, asset_dir, p1, p2):
            d.mkdir(parents=True, exist_ok=True)

        b = Abba2Builder()
        b.add_object("steel_girder", "materials", {82: "materials"})
        # Opening hub + quarry (stay auto_creatable_building_place)
        b.add_object("mining_train_works_place", "auto_creatable_building_place", {
            44: "mining_train_works_place", 46: 28, 65: 127, 66: 19,
            6: b.targets("mining_train_works_project_buildsite"), 10070: b.rooms(1),
        })
        b.add_object("mining_train_works_back", "moutain_decor_base", {
            44: "mining_train_works_back", 46: 1, 65: 126, 66: 19,
            753: b.hide_if_raw("mining_train_works_project_buildsite"), 10070: b.rooms(1),
        })
        b.add_object("mining_train_works_project_buildsite", "buildsite_terrain_base", [
            (46, 28), *b.materials_raw([("token_industrial1", 5)]), (10070, b.rooms(1)),
        ])
        b.add_object("mining_train_works_buildsite", "buildsite_terrain_base", [
            (7, True), (42, True), (44, "mining_train_works_buildsite"), (46, 45), (65, 127), (66, 19),
            (69, "mining_train_works_stage1"), (73, b.qtags_raw("mining_train_works_buildsite")),
            *b.materials_raw([("steel_girder", 4)]), (10070, b.rooms(1)),
        ])
        b.add_object("mining_train_works_stage1", "buildsite_terrain_base", {
            42: True, 44: "mining_train_works_stage1", 46: 45, 65: 127, 66: 19,
            73: b.qtags_raw("mining_train_works_stage1"), 10070: b.rooms(1),
        })
        # Quarry (moves from pulp_paper_mill to mining_train_works)
        b.add_object("mining_quarry_place", "auto_creatable_building_place", {
            44: "mining_quarry_place", 46: 28, 65: 90, 66: 54,
            6: b.targets("mining_quarry_project_buildsite"),
            76: {77: "mining_train_works_project_buildsite"}, 10070: b.rooms(1),
        })
        b.add_object("mining_quarry_back", "moutain_decor_base", {
            44: "mining_quarry_back", 46: 1, 65: 89, 66: 54,
            753: b.hide_if_raw("mining_quarry_project_buildsite"), 10070: b.rooms(1),
        })
        b.add_object("mining_quarry_project_buildsite", "buildsite_terrain_base", [
            (46, 28), *b.materials_raw([("token_industrial1", 5)]), (10070, b.rooms(1)),
        ])
        b.add_object("mining_quarry_buildsite", "productivity_station_base", [
            (7, True), (42, True), (44, "mining_quarry_buildsite"), (46, 45), (65, 90), (66, 54),
            (69, "mining_quarry_stage2"), (73, b.qtags_raw("mining_quarry_buildsite")),
            *b.materials_raw([("steel_girder", 4)]), (10070, b.rooms(1)),
        ])
        b.add_object("mining_quarry_stage2", "productivity_station_base", {
            42: True, 44: "mining_quarry_stage2", 46: 45, 65: 90, 66: 54,
            69: "mining_quarry_stage3", 73: b.qtags_raw("mining_quarry_stage2"), 10070: b.rooms(1),
        })
        b.add_object("mining_quarry_stage3", "productivity_station_base", {
            42: True, 44: "mining_quarry_stage3", 46: 45, 65: 90, 66: 54,
            73: b.qtags_raw("mining_quarry_stage3"), 10070: b.rooms(1),
        })

        # Two raw extractors: coal (Lv.30, keeps quarry_stage3) & gas (Lv.32, requires train_works)
        for st, res, xy, raw_cnf in (
            ("mining_coal_station", "coal_res", (96, 84), {627: {629: "mining_quarry_stage3"}}),
            ("mining_gas_station", "gas_res", (7, -9), None),
        ):
            b.add_object(f"{st}_place", "auto_creatable_building_place", {
                44: f"{st}_place", 46: 28, 65: xy[0], 66: xy[1],
                6: b.targets(f"{st}_project_buildsite"),
                73: b.qtags_raw(f"{st}_place", st, "mining_project", "auto_creatable_building_place"),
                10070: b.rooms(1),
            })
            b.add_object(f"{st}_back", "moutain_decor_base", {
                44: f"{st}_back", 46: 1, 65: xy[0] - 1, 66: xy[1],
                753: b.hide_if_raw(f"{st}_project_buildsite"), 10070: b.rooms(1),
            })
            b.add_object(f"{st}_project_buildsite", "buildsite_terrain_base", [
                (46, 28), *b.materials_raw([("token_industrial1", 5)]), (10070, b.rooms(1)),
            ])
            bs_fields: list[tuple[int, Any]] = [
                (7, True), (17, 260000), (42, True), (44, f"{st}_buildsite"), (46, 45),
                (65, xy[0]), (66, xy[1]), (69, f"{st}_stage1"), (82, "buildsite"), (83, True), (10069, True),
                (73, b.qtags_raw(f"{st}_buildsite")), *b.materials_raw([("steel_girder", 4)]), (10070, b.rooms(1)),
            ]
            br_fields: list[tuple[int, Any]] = [
                (7, True), (20, 1), (42, True), (44, f"{st}_buildsite"), (46, 45),
                (65, xy[0]), (66, xy[1]), (69, f"{st}_stage1"), (82, "buildsite"), (83, True), (10069, True),
                (73, b.qtags_raw(f"{st}_buildsite")), *b.materials_raw([("steel_girder", 4)]), (10070, b.rooms(1)),
            ]
            if raw_cnf is not None:
                bs_fields.append((626, raw_cnf))
                br_fields.append((626, raw_cnf))
            b.add_object(f"{st}_buildsite", "buildsite_terrain_base", bs_fields)
            b.add_object(f"{st}_buildsite_real", "buildsite_terrain_base", br_fields)
            b.add_object(f"{st}_stage1", "buildsite_terrain_base", {
                42: True, 44: f"{st}_stage1", 46: 45, 65: xy[0], 66: xy[1],
                73: b.qtags_raw(f"{st}_stage1"), 11120: res, 10070: b.rooms(1),
            })

        # Processing factory consuming BOTH coal_res + gas_res -> must unlock at Lv.32 with 2-clause AND CNF
        b.add_object("demo_synth_contract_level1", "contract_base", {
            626: {627: {629: "lng_plant_stage1"}},
            11278: {11279: Repeat([{11280: "coal_res"}, {11280: "gas_res"}])},
            11318: {11319: {11320: "liquefied_gas_res"}},
        })
        b.add_object("lng_plant_place", "auto_creatable_building_place", {
            44: "lng_plant_place", 46: 28, 65: 22, 66: -12,
            6: b.targets("lng_plant_project_buildsite"),
            73: b.qtags_raw("lng_plant_place", "lng_plant", "mining_project", "auto_creatable_building_place"),
            10070: b.rooms(1),
        })
        b.add_object("lng_plant_back", "moutain_decor_base", {
            44: "lng_plant_back", 46: 1, 65: 21, 66: -12,
            753: b.hide_if_raw("lng_plant_project_buildsite"), 10070: b.rooms(1),
        })
        b.add_object("lng_plant_project_buildsite", "buildsite_terrain_base", [
            (46, 28), *b.materials_raw([("token_industrial1", 5)]), (10070, b.rooms(1)),
        ])
        b.add_object("lng_plant_buildsite", "buildsite_terrain_base", [
            (7, True), (17, 200000), (42, True), (44, "lng_plant_buildsite"), (46, 48),
            (65, 22), (66, -12), (69, "lng_plant_stage1"), (82, "buildsite"), (83, True), (10069, True),
            (73, b.qtags_raw("lng_plant_buildsite")), *b.materials_raw([("steel_girder", 4)]), (10070, b.rooms(1)),
        ])
        b.add_object("lng_plant_buildsite_real", "buildsite_terrain_base", [
            (7, True), (20, 3), (42, True), (44, "lng_plant_buildsite"), (46, 48),
            (65, 22), (66, -12), (69, "lng_plant_stage1"), (82, "buildsite"), (83, True), (10069, True),
            (73, b.qtags_raw("lng_plant_buildsite")), *b.materials_raw([("steel_girder", 4)]), (10070, b.rooms(1)),
        ])
        b.add_object("lng_plant_stage1", "buildsite_terrain_base", {
            42: True, 44: "lng_plant_stage1", 46: 48, 65: 22, 66: -12,
            16: {15: "demo_synth_contract_level1"},
            73: b.qtags_raw("lng_plant_stage1"), 10070: b.rooms(1),
        })

        raw_items = raw_dir / "city_items_2.bin"
        raw_items.write_bytes(b.to_bytes())
        raw_hier = raw_dir / "hierarchy.yml"
        raw_hier.write_text(
            "room_zone_unlocks:\n  room_1: {}\n  room_2: {}\n"
            "hierarchy:\n  surrogate:\n    - \"dummy_surrogate\"\n"
            "  city_buildsite_base:\n    - \"buildsite_terrain_base\"\n    - \"productivity_station_base\"\n",
            encoding="utf-8",
        )
        raw_draw = raw_dir / "drawings.yml"
        raw_draw.write_text(
            "drawing:\n  auto_build_place_room_1:\n"
            '    - "mining_train_works_back"\n    - "mining_train_works_place"\n'
            '    - "mining_quarry_back"\n    - "mining_quarry_place"\n'
            '    - "mining_coal_station_back"\n    - "mining_coal_station_place"\n'
            '    - "mining_gas_station_back"\n    - "mining_gas_station_place"\n'
            '    - "lng_plant_back"\n    - "lng_plant_place"\n'
            "  complex_objects:\n"
            "    mining_train_works_back:\n      subitems:\n        - main:\n            stage_textures:\n              - \"mining_train_works_place_v1\"\n"
            "    mining_train_works_project_buildsite:\n      subitems:\n        - main:\n            stage_textures:\n              - \"mining_train_works_buildsite_v1\"\n"
            "    mining_quarry_back:\n      subitems:\n        - main:\n            stage_textures:\n              - \"mining_quarry_back_v1\"\n"
            "    mining_quarry_project_buildsite:\n      subitems:\n        - main:\n            stage_textures:\n              - \"mining_quarry_buildsite_v1\"\n"
            "    mining_coal_station_back:\n      subitems:\n        - main:\n            stage_textures:\n              - \"mining_coal_station_place_v1\"\n"
            "    mining_coal_station_project_buildsite:\n      subitems:\n        - main:\n            stage_textures:\n              - \"mining_coal_station_buildsite_v1\"\n"
            "    mining_gas_station_back:\n      subitems:\n        - main:\n            stage_textures:\n              - \"mining_gas_station_place_left_v1\"\n"
            "    mining_gas_station_project_buildsite:\n      subitems:\n        - main:\n            stage_textures:\n              - \"mining_gas_station_buildsite_v1\"\n"
            "    lng_plant_back:\n      subitems:\n        - main:\n            stage_textures:\n              - \"lng_plant_place_v1\"\n"
            "    lng_plant_project_buildsite:\n      subitems:\n        - main:\n            stage_textures:\n              - \"lng_plant_buildsite_v1\"\n",
            encoding="utf-8",
        )
        tex_names = [
            "mining_train_works_place_v1", "mining_train_works_buildsite_v1", "mining_train_works_stage1_v1",
            "mining_quarry_back_v1", "mining_quarry_buildsite_v1", "mining_quarry_stage2_v1", "mining_quarry_stage3_v1",
            "mining_coal_station_place_v1", "mining_coal_station_buildsite_v1", "mining_coal_station_stage1_v1",
            "mining_gas_station_place_left_v1", "mining_gas_station_buildsite_v1", "mining_gas_station_stage1_v1",
            "lng_plant_place_v1", "lng_plant_buildsite_v1", "lng_plant_stage1_v1",
        ]
        plist_path = asset_dir / "textures_2_png.plist"
        plist_path.write_bytes(build_abba3_plist({t: ((-50, 50), (100, 100)) for t in tex_names}))
        png_bytes = make_tiny_png()
        for t in tex_names:
            (asset_dir / f"{t}.png").write_bytes(png_bytes)

        exp = build_independent_room1_expectations(raw_items, raw_hier, raw_draw)
        adapt_city_items_for_407(raw_items, p1 / "city_items_2_407.bin")
        adapt_city_hierarchy_for_407(raw_hier, raw_draw, p1 / "city_hierarchy_407.yml", city_items_bin_path=p1 / "city_items_2_407.bin")
        audit1 = audit_room1_outputs_independently(
            exp, p1 / "city_items_2_407.bin", p1 / "city_hierarchy_407.yml", plist_path, asset_dir,
            allowed_cpp_classes=self.ALLOWED_SYNTHETIC_CPP,
        )
        self.assertEqual(audit1["failures"], [])
        objs = audit1["objs"]
        # Verify raw extractor levels, recipe-derived factory level (max(30, 32) = 32), Rule-A Megabucks (Lv.28 + same CNF), single-object _back drop
        self.assertEqual((objs["mining_coal_station_buildsite"][46][0], objs["mining_coal_station_buildsite_real"][46][0]), (30, 28))
        self.assertEqual((objs["mining_gas_station_buildsite"][46][0], objs["mining_gas_station_buildsite_real"][46][0]), (32, 28))
        self.assertEqual((objs["lng_plant_buildsite"][46][0], objs["lng_plant_buildsite_real"][46][0]), (32, 28))
        self.assertEqual(cnf_clauses_of(objs["lng_plant_buildsite"]), [["mining_coal_station_stage1"], ["mining_gas_station_stage1"]])
        self.assertEqual(cnf_clauses_of(objs["lng_plant_buildsite_real"]), [["mining_coal_station_stage1"], ["mining_gas_station_stage1"]])
        self.assertEqual(cnf_clauses_of(objs["mining_coal_station_buildsite"]), [["mining_quarry_stage3"]])
        self.assertEqual(cnf_clauses_of(objs["mining_gas_station_buildsite"]), [["mining_train_works_stage1"]])
        self.assertEqual(qtags_of(objs["lng_plant_place"]), {"lng_plant_place", "building_place"})
        h_txt = (p1 / "city_hierarchy_407.yml").read_text("utf-8")
        self.assertNotIn('- "lng_plant_back"', h_txt)
        self.assertNotIn('- "mining_coal_station_back"', h_txt)
        self.assertIn('- "mining_quarry_back"', h_txt)

        # Pass-2 byte-for-byte idempotency
        adapt_city_items_for_407(p1 / "city_items_2_407.bin", p2 / "city_items_2_407.bin")
        adapt_city_hierarchy_for_407(p1 / "city_hierarchy_407.yml", p1 / "city_hierarchy_407.yml", p2 / "city_hierarchy_407.yml", city_items_bin_path=p2 / "city_items_2_407.bin")
        self.assertEqual((p1 / "city_items_2_407.bin").read_bytes(), (p2 / "city_items_2_407.bin").read_bytes())
        self.assertEqual((p1 / "city_hierarchy_407.yml").read_bytes(), (p2 / "city_hierarchy_407.yml").read_bytes())

        # Negative fault injections:
        # (1) Re-introducing *_back on a clickable building_place must trigger clickable_place_back_conflict
        f_back = self.root / "r1_prog_f_back"
        shutil.copytree(p1, f_back)
        (f_back / "city_hierarchy_407.yml").write_text(
            (f_back / "city_hierarchy_407.yml").read_text("utf-8").replace('    - "lng_plant_place"\n', '    - "lng_plant_back"\n    - "lng_plant_place"\n', 1),
            "utf-8",
        )
        res_fb = audit_room1_outputs_independently(exp, f_back / "city_items_2_407.bin", f_back / "city_hierarchy_407.yml", plist_path, asset_dir, allowed_cpp_classes=self.ALLOWED_SYNTHETIC_CPP)
        self.assertEqual([(f["object"], f["stage"], f["reason"]) for f in res_fb["failures"]], [("lng_plant_back", "entrypoint", "clickable_place_back_conflict")])

        # (2) Dropping one required raw station from lng_plant_buildsite_real must trigger real_target_cnf_mismatch
        f_real = self.root / "r1_prog_f_real"
        shutil.copytree(p1, f_real)
        mutate_single_abba2_object(
            f_real / "city_items_2_407.bin",
            "lng_plant_buildsite_real",
            lambda fs, sv: [(626, _encode_abba2_dict([(627, _encode_abba2_dict([(629, sv("mining_coal_station_stage1"))]))])) if fk == 626 else (fk, rb) for fk, rb in fs],
        )
        res_fr = audit_room1_outputs_independently(exp, f_real / "city_items_2_407.bin", f_real / "city_hierarchy_407.yml", plist_path, asset_dir, allowed_cpp_classes=self.ALLOWED_SYNTHETIC_CPP)
        self.assertEqual([(f["object"], f["stage"], f["reason"]) for f in res_fr["failures"]], [("lng_plant_buildsite_real", "dependency", "real_target_cnf_mismatch")])

        # (3) Dropping the later coal_station prerequisite from BOTH coins & real targets must trigger missing_recipe_upstream_prereq + premature_open
        f_pre = self.root / "r1_prog_f_pre"
        shutil.copytree(p1, f_pre)
        for tnm in ("lng_plant_buildsite", "lng_plant_buildsite_real"):
            mutate_single_abba2_object(
                f_pre / "city_items_2_407.bin",
                tnm,
                lambda fs, sv: [(626, _encode_abba2_dict([(627, _encode_abba2_dict([(629, sv("mining_gas_station_stage1"))]))])) if fk == 626 else (fk, rb) for fk, rb in fs],
            )
        res_fp = audit_room1_outputs_independently(exp, f_pre / "city_items_2_407.bin", f_pre / "city_hierarchy_407.yml", plist_path, asset_dir, allowed_cpp_classes=self.ALLOWED_SYNTHETIC_CPP)
        self.assertEqual(
            [(f["object"], f["stage"], f["reason"]) for f in res_fp["failures"]],
            [
                ("lng_plant_buildsite", "dependency", "missing_recipe_upstream_prereq"),
                ("lng_plant_place", "dependency", "premature_open_before_prerequisite_completed"),
            ],
        )


class StaticSnapshotIntegrationTests(unittest.TestCase):
    """Unified real-snapshot integration gate: regenerates all 4.07 outputs in an isolated directory
    directly from read-only snapshot inputs and audits Room 0, Room 1, Earth overlays, and CatalogRegistry."""

    temp_dir: tempfile.TemporaryDirectory[str] | None = None
    p1_dir: Path
    p2_dir: Path
    inputs: dict[str, Path]
    raw_objs: dict[str, dict[int, list]]
    adp_objs: dict[str, dict[int, list]]
    adp_roots: dict[int, list]
    cpp_tokens: set[str]

    @classmethod
    def setUpClass(cls) -> None:
        service_root = Path(__file__).resolve().parents[1]
        repo_root = service_root.parent.parent
        data_root = service_root / "data"
        snap_dir = data_root / "cdn_rev83782_snapshot" / "unpacked"
        static_root = data_root / "rev83782-test-static-root"
        cls.inputs = {
            "raw_items": snap_dir / "city_items_2.bin",
            "raw_hier": snap_dir / "hierarchy.yml",
            "raw_draw": snap_dir / "drawings.yml",
            "raw_opts": snap_dir / "city_options.yml",
            "raw_quests": snap_dir / "city_quests.yml",
            "raw_quests_updates": snap_dir / "quests_updates.yml",
            "raw_requests": snap_dir / "city_requests.yml",
            "raw_earth": snap_dir / "city_earth.dat",
            "textures_plist": static_root / "iCity" / "textures_2_png.plist",
            "object_images_zip": static_root / "iCity" / "ui" / "object_images.city@2x.zip",
            "asset_cache_icity": data_root / "cdn_rev83782_asset_cache" / "iCity",
            "libacity_so": repo_root / "analysis" / "runtime" / "native-baseline" / "libaCity.so",
            "default_city_xml": repo_root / "analysis" / "decompiled" / "4.07b" / "resources" / "assets" / "default_city.xml",
        }
        missing = [
            f"{k}={p}" for k, p in cls.inputs.items()
            if not (p.is_dir() if k == "asset_cache_icity" else p.is_file())
        ]
        if missing:
            raise unittest.SkipTest("Missing required read-only snapshot/runtime inputs: " + ", ".join(missing))

        cls.temp_dir = tempfile.TemporaryDirectory()
        out_root = Path(cls.temp_dir.name)
        cls.p1_dir = out_root / "pass1"
        cls.p2_dir = out_root / "pass2"
        cls.p1_dir.mkdir()
        cls.p2_dir.mkdir()

        shutil.copy2(cls.inputs["raw_requests"], cls.p1_dir / "city_requests.yml")
        adapt_city_options_for_407(cls.inputs["raw_opts"], cls.p1_dir / "city_options_407.yml")
        # Build hierarchy first with raw items, then items (so contract assistance finds hierarchy + requests), then re-verify hierarchy with adapted items
        adapt_city_items_for_407(cls.inputs["raw_items"], cls.p1_dir / "city_items_2_407_pre.bin")
        adapt_city_hierarchy_for_407(
            cls.inputs["raw_hier"], cls.inputs["raw_draw"], cls.p1_dir / "city_hierarchy_407.yml",
            quests_updates_path=cls.inputs["raw_quests_updates"], city_items_bin_path=cls.p1_dir / "city_items_2_407_pre.bin",
        )
        (cls.p1_dir / "city_items_2_407_pre.bin").unlink()
        adapt_city_items_for_407(cls.inputs["raw_items"], cls.p1_dir / "city_items_2_407.bin")
        adapt_city_earth_for_407(
            cls.inputs["raw_earth"],
            cls.p1_dir / "city_earth_407.dat",
            earth_asset_cache_dir=cls.inputs["asset_cache_icity"],
            out_icity_dir=cls.p1_dir / "iCity",
        )
        shutil.copy2(cls.inputs["textures_plist"], cls.p1_dir / "textures_2_png.plist")
        patch_textures_plist_anchors(cls.p1_dir / "textures_2_png.plist", earth_tiles_dir=cls.p1_dir / "iCity")
        cat_dict = extract_catalog_from_abba2(cls.p1_dir / "city_items_2_407.bin", adapted_407=True)
        adapt_city_quests_for_407(cls.inputs["raw_quests"], cls.p1_dir / "city_quests_407.yml", catalog=cat_dict)

        cls.raw_objs, cls.raw_roots = parse_abba2(cls.inputs["raw_items"])
        cls.adp_objs, cls.adp_roots = parse_abba2(
            cls.p1_dir / "city_items_2_407.bin",
            decode_extra_roots=frozenset({620, GLOBAL_CONFIG_ROOT_KEY}),
        )
        cls.cpp_tokens = {m.group(0).decode("ascii") for m in re.finditer(rb"[A-Za-z0-9_]{3,64}", cls.inputs["libacity_so"].read_bytes())}
        assert cls.cpp_tokens, "Failed to extract C++ class factory symbols from libaCity.so"

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.temp_dir is not None:
            cls.temp_dir.cleanup()

    def test_isolated_regeneration_pass2_idempotency_and_8192_chunk_guard(self) -> None:
        shutil.copy2(self.inputs["raw_requests"], self.p2_dir / "city_requests.yml")
        shutil.copy2(self.p1_dir / "city_hierarchy_407.yml", self.p2_dir / "city_hierarchy_407.yml")
        shutil.copy2(self.p1_dir / "textures_2_png.plist", self.p2_dir / "textures_2_png.plist")
        adapt_city_items_for_407(self.p1_dir / "city_items_2_407.bin", self.p2_dir / "city_items_2_407.bin")
        rh2 = adapt_city_hierarchy_for_407(
            self.p1_dir / "city_hierarchy_407.yml", self.p1_dir / "city_hierarchy_407.yml", self.p2_dir / "city_hierarchy_407.yml",
            quests_updates_path=self.inputs["raw_quests_updates"], city_items_bin_path=self.p2_dir / "city_items_2_407.bin",
        )
        ro2 = adapt_city_options_for_407(self.p1_dir / "city_options_407.yml", self.p2_dir / "city_options_407.yml")
        re2 = adapt_city_earth_for_407(
            self.p1_dir / "city_earth_407.dat",
            self.p2_dir / "city_earth_407.dat",
            earth_asset_cache_dir=self.inputs["asset_cache_icity"],
            out_icity_dir=self.p2_dir / "iCity",
        )
        self.assertFalse(re2["airport_overlay_rebaked"])
        rp2 = patch_textures_plist_anchors(self.p2_dir / "textures_2_png.plist", earth_tiles_dir=self.p1_dir / "iCity")

        cat_dict = extract_catalog_from_abba2(self.p1_dir / "city_items_2_407.bin", adapted_407=True)
        adapt_city_quests_for_407(self.p1_dir / "city_quests_407.yml", self.p2_dir / "city_quests_407.yml", catalog=cat_dict)

        self.assertEqual(
            (
                rh2["room1_abp_fixed"],
                rh2["complex_objects_cloned"],
                rh2["companion_entries_cloned"],
                ro2["room1_prebuilt_rail_tiles"],
                ro2["room1_mining_road_shells_restored"],
                ro2["room1_commented_rail_tiles_restored"],
                ro2["room1_rail_features_restored"],
                rp2["patched"],
            ),
            (0, 0, 0, 0, 0, 0, 0, 0),
        )
        for fname in ("city_items_2_407.bin", "city_hierarchy_407.yml", "city_options_407.yml", "city_quests_407.yml", "city_earth_407.dat", "textures_2_png.plist"):
            b1 = (self.p1_dir / fname).read_bytes()
            b2 = (self.p2_dir / fname).read_bytes()
            self.assertNotEqual(len(b1) % 8192, 0, f"{fname} hit 8192-byte chunk boundary")
            self.assertEqual(b1, b2, f"Pass-2 drift on {fname}")

    def test_buildmaterials_certificate_limits_and_exclusions_from_snapshot(self) -> None:
        limits = {n: o[11266][0] for n, o in self.raw_objs.items() if 11266 in o}
        blocked = {n for n, o in self.raw_objs.items() if o.get(11354) == [False]}
        self.assertEqual(set(limits.values()), {10, 20, 50, 100})
        self.assertTrue(blocked)
        exported = extract_catalog_from_abba2(self.p1_dir / "city_items_2_407.bin")
        hierarchy = CatalogRegistry(city_hierarchy_path=self.p1_dir / "city_hierarchy_407.yml")
        hierarchy.legacy_objects = exported
        self.assertEqual({n: v["certificate_limit"] for n, v in exported.items()
                          if "certificate_limit" in v}, limits)
        self.assertEqual({n for n, v in exported.items()
                          if v.get("is_replaceable_by_buildmaterials_certificate") is False}, blocked)
        for name, limit in limits.items():
            self.assertEqual(hierarchy.resolve_native_class(name), "buildmaterials_certificate")
            self.assertEqual(self.adp_objs[name].get(119), [False])
            self.assertEqual(self.adp_objs[name].get(11276), [limit])
            self.assertNotIn(11266, self.adp_objs[name])
        for name in blocked:
            self.assertEqual(self.adp_objs[name].get(11374), [False])
            self.assertNotIn(11354, self.adp_objs[name])

    def test_spaceport_prototype_stands_and_cargo_factory_chain(self) -> None:
        path = self.p1_dir / "city_items_2_407.bin"
        reg_path = self.p1_dir / "spaceport.json"
        reg_path.write_text(json.dumps({
            "objects": extract_catalog_from_abba2(path, adapted_407=True),
            "configs": extract_global_configs_from_abba2(path, adapted_407=True),
        }), encoding="utf-8")
        hierarchy = self.p1_dir / "city_hierarchy_407.yml"
        reg = CatalogRegistry(legacy_catalog_path=reg_path, city_hierarchy_path=hierarchy)
        rockets = reg.global_configs["spaceport_config"]["rockets"]
        stands = {
            d[10551][0].removesuffix("_prototype"): name for name, d in self.raw_objs.items()
            if d.get(59) == ["locked_spacecraft_prototype_place"] and d.get(10551)
            and any("token_spaceport" in mat for site in d.get(11426, [{}])[0].get(11427, [])
                    for mat in mats_of(self.raw_objs[site]))
        }
        self.assertIn("cargo_rocket1", stands)
        self.assertEqual(set(rockets), set(stands))
        objs = self.adp_objs
        for rocket, stand in stands.items():
            sites = rockets[rocket]["part_prototypes"]
            self.assertEqual(len(sites), len(self.raw_objs[stand][11426][0][11427]))
            self.assertEqual(objs[stand][11457], [rocket])
            self.assertCountEqual(cnf_clauses_of(objs[stand])[0], sites)
            finished = [objs[site][69][0] for site in sites]
            self.assertCountEqual(hides_of(objs[stand]), finished)
            self.assertCountEqual(cnf_clauses_of(objs["un" + stand]), [[part] for part in finished])
            for site, part in zip(sites, finished):
                self.assertEqual(reg.resolve_native_class(site), "city_buildsite_base", site)
                self.assertEqual(objs[site][7], [True])
                self.assertEqual(objs[site][680], [stand])
                self.assertIn(site, qtags_of(objs[part]))
                self.assertNotIn(part, qtags_of(objs[site]))
        plist, anchors = load_textures_plist_with_anchor_presence(self.p1_dir / "textures_2_png.plist")
        drawings = hierarchy.read_text(encoding="utf-8")
        for mission in reg.global_configs["spaceport_config"]["missions"].values():
            for name in mission["prototypes"] + mission["buildings"]:
                self.assertIn(name, objs, name)
            for name in mission["prototypes"]:
                self.assertEqual(objs[name][59], ["unlocked_spacecraft_prototype_place"])
                self.assertTrue(re.search(rf"^    {re.escape(name)}: +\"[^\"]+\"", drawings, re.M), name)
        prereq = "space_research_center_buildsite"
        for place, native in (
            ("rocket_body_cs12_prototype_place", "city_buildsite_base"),
            ("cargo_rocket_airframe_factory_place", "spaceships_parts_factory"),
            ("rocket_engine_cs12_prototype_place", "city_buildsite_base"),
            ("cargo_rocket_engine_factory_place", "spaceships_parts_factory"),
            ("cargo_rocket_launch_pad_place", "spaceport_launching_pad"),
            ("cargo_rocket_assembly_factory_place", "rocket_assembly_factory"),
        ):
            self.assertEqual(cnf_clauses_of(objs[place]), [[prereq]], place)
            site, = targets_of(objs[place])
            self.assertEqual((objs[place][65], objs[place][66]), (objs[site][65], objs[site][66]))
            prereq, = objs[site][69]
            self.assertEqual(reg.resolve_native_class(prereq), native, prereq)
            if native != "city_buildsite_base":
                for name in (place, site, prereq):
                    texture = objs[name][44][0] + "_v1"
                    self.assertIn(texture, anchors, name)
                    self.assertTrue(texture in drawings, texture)
                    png = self.inputs["asset_cache_icity"] / (texture + ".png")
                    if not png.is_file():
                        self.skipTest(f"Missing read-only cargo texture: {png}")
                    with png.open("rb") as stream:
                        self.assertEqual(struct.unpack(">II", stream.read(24)[16:24]), plist[texture][1], name)
        self.assertEqual(reg.production_slot_grants(prereq, "on_replace"),
                         {"rocket_engine_production_slot": 1, "rocket_body_production_slot": 1})
        slot = reg.spaceport_slot("cargo_rocket_item1_contract")
        self.assertEqual(slot, "cargo_rocket_production_slot")
        self.assertIsNone(reg.spaceport_slot("chair_production"))
        self.assertIsNone(reg.spaceport_slot("atmospheric_sounders_item1_contract"))
        self.assertEqual(reg.production_slot_grants("cargo_rocket_launching_pad_stage1", "on_replace"), {slot: 1})
        self.assertEqual(reg.production_slot_grants("launch_cargo_rocket1_contract", "put"), {slot: 1})

    def test_spaceport_cargo_tracks_follow_the_assembly_chain_and_meet_the_overlay(self) -> None:
        raw_plist = self.inputs["raw_items"].parent / "iCity" / "textures_2.plist"
        if not raw_plist.is_file():
            self.skipTest(f"Missing read-only texture index: {raw_plist}")
        plist = self.p1_dir / "spaceport.plist"
        shutil.copyfile(raw_plist, plist)
        patch_textures_plist_anchors(plist)
        textures, anchors = load_textures_plist_with_anchor_presence(plist)
        before = self.inputs["raw_opts"].read_text(encoding="utf-8")
        after = (self.p1_dir / "city_options_407.yml").read_text(encoding="utf-8")
        hierarchy = (self.p1_dir / "city_hierarchy_407.yml").read_text(encoding="utf-8")
        custom = dict(re.findall(r'^    (spaceport_cargo\d_railroad\d): "(\w+)"', hierarchy, re.M))
        track = re.compile(r'<<: \*(spaceport_cargo[123]_railroad_template\d)\s+pos: \[(-?\d+),\s*(-?\d+)\]')
        tiles = track.findall(before)
        self.assertTrue(tiles)
        self.assertEqual(track.findall(after), tiles)
        place = "cargo_rocket_assembly_factory_place"
        site, = targets_of(self.adp_objs[place])
        stages = {place, site, site + "_real"}
        while self.adp_objs[site].get(69):
            site, = self.adp_objs[site][69]
            stages.add(site)
        sprites = {}
        for template in {name for name, _, _ in tiles}:
            block = after.split("&" + template + "\n", 1)[1].split("\n\n", 1)[0]
            gate = block.split("require:", 1)[1].split("feature:", 1)[0]
            self.assertEqual(set(re.findall(r'^\s*- "(\w+)"', gate, re.M)), stages, template)
            name = re.search(r'class: "(\w+)"', block)[1]
            self.assertEqual(self.adp_objs[name][59], ["spaceport_railroad"])
            sprites[template] = custom.get(name, self.adp_objs[name][44][0]) + "_v1"

        # A tile step along +X is (50,25) px. 2*y-x is invariant along
        # the rail centreline. Reference points are measured on the baked
        # cosmo strips in local overlay pixels, independent of plist anchors.
        room = json.loads((self.p1_dir / "city_earth_407.dat").read_bytes())["descriptor"]["rooms"][0]
        left, top, _, _ = room["overlays"]["cosmo"]["rect"]
        size = room["common"]["tile"]
        centres = {185: (935, 3460), 189: (1135, 3360), 187: (415, 3069)}
        paths = defaultdict(list)
        for template, x, y in tiles:
            sprite = sprites[template]
            self.assertIn(sprite, anchors)
            (ax, ay), (w, h) = textures[sprite]
            px, py = centres[int(y)]
            line = 2 * (top * size + py - 11439) - (left * size + px - 15653)
            self.assertAlmostEqual(-100 * int(y) + h - 2 * ay - w / 2 + ax, line, delta=4, msg=sprite)
            paths[int(y)].append(50 * (int(x) + int(y)) - ax + w / 2)
        self.assertEqual(set(paths), set(centres))
        for xs in paths.values():
            xs.sort()
            for left_x, right_x in zip(xs, xs[1:]):
                self.assertAlmostEqual(right_x - left_x, 50, delta=2)
        # The background's last two rail ties meet the start of the baked
        # strips. Test both axes so translating an entire track still fails.
        for stage in (1, 2, 3):
            factory = f"cargo_rocket_assembly_factory_stage{stage}"
            obj = self.adp_objs[factory]
            x, y = obj[65][0], obj[66][0]
            (ax, ay), (w, h) = textures[factory + "_bg"]
            for lane, dx, dy in ((185, 235, 20), (189, 35, 120)):
                px, py = centres[lane]
                self.assertAlmostEqual(50 * (x + y) - ax + w - dx, left * size + px - 15653, delta=3)
                self.assertAlmostEqual(25 * (x - y) - ay + h - dy, top * size + py - 11439, delta=3)
        pad = self.adp_objs["cargo_rocket_launching_pad_stage1"]
        (ax, ay), _ = textures["cargo_rocket_launching_pad_stage1_bg"]
        pad_exit = 50 * (pad[65][0] + pad[66][0]) - ax + 726
        self.assertAlmostEqual(paths[187][0] - 25, pad_exit, delta=3)
        self.assertGreater(paths[187][-1], left * size + centres[187][0] - 15653)

    def test_room0_independent_landmarks_factories_reachability_and_purity(self) -> None:
        objs = self.adp_objs
        raw_objs = self.raw_objs
        h_txt = (self.p1_dir / "city_hierarchy_407.yml").read_text(encoding="utf-8", errors="replace")
        raw_d_txt = self.inputs["raw_draw"].read_text(encoding="utf-8", errors="replace")

        def parse_draw_abp(txt: str) -> set[str]:
            out: set[str] = set()
            in_d, sub = False, ""
            for ln in txt.splitlines():
                if ln.startswith("drawing:"):
                    in_d, sub = True, ""
                elif in_d and ln and not ln[0].isspace() and not ln.startswith("#") and ":" in ln:
                    in_d = False
                elif in_d:
                    if ln.startswith("  ") and not ln.startswith("    ") and ":" in ln and not ln.lstrip().startswith("#"):
                        sub = ln.split("#", 1)[0].strip().rstrip(":")
                    elif sub == "auto_build_place" and ln.lstrip().startswith("- "):
                        v = ln.lstrip()[2:].split("#", 1)[0].strip().strip('"').strip("'").split(":", 1)[0].strip()
                        if v:
                            out.add(v)
            return out

        # Independent Room-0 denominator check: every Room-0 entry in read-only drawings.yml :: auto_build_place
        # must either remain in adapted auto_build_place OR be explicitly disabled (room 99 / level 99999), never silently dropped.
        raw_abp_r0 = {
            n for n in parse_draw_abp(raw_d_txt)
            if n in raw_objs and ((not rooms_of(raw_objs[n])) or (0 in rooms_of(raw_objs[n])))
        }
        self.assertTrue(raw_abp_r0)

        auto_build, passive, surrogates = set(), set(), set()
        gui_features: dict[str, set[str]] = defaultdict(set)
        hier_parents: dict[str, list[str]] = defaultdict(list)
        sec, sub, gfg_group = "", "", ""
        for ln in h_txt.splitlines():
            if ln and not ln[0].isspace() and not ln.startswith("#") and ":" in ln:
                sec, sub, gfg_group = ln.split(":", 1)[0].strip(), "", ""
            elif sec == "drawing":
                if ln.startswith("  ") and not ln.startswith("    ") and ":" in ln and not ln.lstrip().startswith("#"):
                    sub, gfg_group = ln.strip().split(":", 1)[0].strip(), ""
                elif sub == "gui_features_groups":
                    if ln.startswith("    ") and not ln.startswith("      ") and ":" in ln and not ln.lstrip().startswith("#"):
                        gfg_group = ln.strip().split(":", 1)[0].strip()
                    elif gfg_group and ln.lstrip().startswith("- "):
                        v = ln.lstrip()[2:].split("#", 1)[0].strip().strip('"').strip("'").split(":", 1)[0].strip()
                        if v:
                            gui_features[gfg_group].add(v)
                elif sub in {"auto_build_place", "passive"} and ln.lstrip().startswith("- "):
                    v = ln.lstrip()[2:].split("#", 1)[0].strip().strip('"').strip("'").split(":", 1)[0].strip()
                    if v:
                        (auto_build if sub == "auto_build_place" else passive).add(v)
            elif sec == "hierarchy":
                if ln.startswith("  ") and not ln.startswith("    ") and ":" in ln and not ln.lstrip().startswith("#"):
                    sub = ln.strip().split(":", 1)[0].strip()
                elif sub and ln.lstrip().startswith("- "):
                    v = ln.lstrip()[2:].split("#", 1)[0].strip().strip('"').strip("'").split(":", 1)[0].strip()
                    if v:
                        hier_parents[v].append(sub)
                        if sub == "surrogate":
                            surrogates.add(v)

        disabled_set = {
            n for n, dm in objs.items()
            if (dm.get(46) or [0])[0] == DISABLED_PLACE_LEVEL or DISABLED_PLACE_ROOM_ID in rooms_of(dm)
        }
        unaccounted_r0_drops = sorted(n for n in raw_abp_r0 if n not in auto_build and n not in disabled_set)
        self.assertEqual(unaccounted_r0_drops, [], f"Room-0 raw auto_build_place entries silently dropped: {unaccounted_r0_drops[:15]}")

        # Classic restored Room-0 landmarks verified directly on regenerated binary output (never on imported Python dicts)
        self.assertEqual((objs["water_sys_place"][65][0], objs["water_sys_place"][66][0], objs["water_sys_place"][96][0], objs["water_sys_place"][43][0]), (36, 47, 1, 5))
        for nm in ("wwtp_new_place", "wwtp_buildsite", "wwtp_buildsite_real", "wwtp_stage1", "wwtp_stage2", "wwtp_stage3", "wwtp_stage4"):
            self.assertEqual((objs[nm][65][0], objs[nm][66][0]), (30, 50), nm)
        self.assertIn("airport_back", auto_build)
        self.assertEqual((objs["airport_terminal_stage1"][65][0], objs["airport_terminal_stage1"][66][0]), (41, 74))
        for stage in range(1, 5):
            cw = f"central_warehouse_stage{stage}"
            self.assertIn("train_transit_station", hier_parents[cw], cw)
            self.assertIn(cw, gui_features["bus_station"], cw)
            self.assertIn(cw, gui_features["mining_resource_warehouse"], cw)

        active_r0 = [n for n in sorted(auto_build) if n in objs and ((not rooms_of(objs[n])) or (0 in rooms_of(objs[n]))) and n not in disabled_set]
        self.assertTrue(active_r0)
        self.assertEqual([n for n in active_r0 if n in surrogates], [])
        self.assertEqual([n for n in active_r0 if (objs[n].get(59) or [""])[0] in {"building_place", "restart_event_building_place"} and n in passive], [])

        def has_407_factory(name: str, seen: set[str] | None = None) -> bool:
            seen = seen or set()
            if name in seen:
                return False
            seen.add(name)
            if name in self.cpp_tokens:
                return True
            if name in objs:
                sc = (objs[name].get(59) or [""])[0]
                if sc and has_407_factory(sc, seen):
                    return True
            return any(p != "surrogate" and has_407_factory(p, seen) for p in hier_parents.get(name, ()))

        for n in active_r0:
            dm = objs[n]
            sc = (dm.get(59) or [""])[0]
            if sc in {"building_place", "restart_event_building_place"}:
                tgts = targets_of(dm)
                self.assertTrue(tgts, f"{n} has no targets")
                for t in tgts:
                    self.assertIn(t, objs)
                    self.assertNotIn(t, disabled_set, f"{n} -> {t} disabled")
                    tm = objs[t]
                    self.assertTrue((tm.get(82) or [False])[0] and (tm.get(10069) or [False])[0], f"{n} -> {t} not shop-buyable")
                    self.assertTrue(has_407_factory(t), f"{n} -> {t} lacks 4.07 C++ factory")
                    if (tm.get(42) or [False])[0]:
                        # In ABBA2, integer 0 coordinates are omitted as default 0.
                        self.assertEqual(
                            ((dm.get(65) or [0])[0], (dm.get(66) or [0])[0]),
                            ((tm.get(65) or [0])[0], (tm.get(66) or [0])[0]),
                            f"{n} -> {t} xy mismatch",
                        )
                    prod = (tm.get(69) or [""])[0]
                    if prod:
                        self.assertIn(prod, objs, f"{n} -> {t} broken produce {prod}")
            elif sc == "moutain_decor_base":
                for h in hides_of(dm):
                    self.assertIn(h, objs, f"decor {n} hide_if {h} missing")
                    self.assertNotIn(h, disabled_set, f"decor {n} hide_if {h} disabled")
                    self.assertNotIn("_project_", h, f"decor {n} hide_if {h} project stage")

        # Full CNF reachability from fresh Room-0 save (keep reachable_objs separate from overlay qtag aliases!)
        reachable_objs: set[str] = set()
        tags: set[str] = set()
        q: list[str] = []

        def enqueue(nm: str) -> None:
            if nm not in objs or nm in disabled_set or nm in reachable_objs:
                return
            reachable_objs.add(nm)
            tags.add(nm)
            tags.update(qtags_of(objs[nm]))
            q.append(nm)

        for item_el in ET.fromstring(self.inputs["default_city_xml"].read_text(encoding="utf-8")).findall("./field/*"):
            enqueue(item_el.tag)
        for tn, dm in objs.items():
            if tn not in disabled_set and ((not rooms_of(dm)) or (0 in rooms_of(dm))) and (dm.get(82) or [False])[0] and (dm.get(10069) or [False])[0]:
                if (dm.get(81) or [""])[0] not in {"", "buildsite"}:
                    enqueue(tn)

        cat_full = CatalogRegistry(legacy_catalog_path=None)
        raw_cfgs = extract_global_configs_from_abba2(self.p1_dir / "city_items_2_407.bin", adapted_407=True)
        for cfg_key in ("spaceport_config", "research_base_config"):
            for rspec in (raw_cfgs.get(cfg_key) or {}).get("rockets", {}).values():
                if isinstance(rspec, dict) and rspec.get("type_name"):
                    enqueue(rspec["type_name"])
        _ = cat_full

        built_places: set[str] = set()
        changed = True
        while changed:
            changed = False
            while q:
                cur = q.pop()
                nxt = (objs[cur].get(69) or [""])[0]
                if nxt:
                    enqueue(nxt)
            for n in active_r0:
                if n in built_places or (objs[n].get(59) or [""])[0] == "moutain_decor_base":
                    continue
                if all(any(o in tags for o in cl) for cl in cnf_clauses_of(objs[n])):
                    built_places.add(n)
                    changed = True
                    for t in targets_of(objs[n]):
                        enqueue(t)

        active_xy = {(objs[p].get(65, [None])[0], objs[p].get(66, [None])[0]) for p in built_places if not p.endswith("_action_place")}
        unreachable = [
            n for n in active_r0
            if (objs[n].get(59) or [""])[0] != "moutain_decor_base"
            and n not in built_places
            and not (n.endswith("_action_place") and (objs[n].get(65, [None])[0], objs[n].get(66, [None])[0]) in active_xy)
        ]
        self.assertEqual(unreachable, [], f"Unreachable Room-0 places: {unreachable[:10]}")

        # Key 121 quest-lock & post-2018 material purity across reachable Room-0 buildsite stages
        locked_121 = [
            t for t in sorted(reachable_objs)
            if (objs[t].get(7) or objs[t].get(69)) and (objs[t].get(121) or [0])[0] not in (0, None)
        ]
        self.assertEqual(locked_121, [], f"Reachable Room-0 stages locked by key 121: {locked_121[:10]}")

        bad_mats = [
            (tn, m) for tn in sorted(reachable_objs)
            for m in mats_of(objs[tn]) if is_banned_post2018_mat(m, objs)
        ]
        self.assertEqual(bad_mats, [], f"Banned post-2018 materials on reachable Room-0 stages: {bad_mats[:10]}")

        power_2025 = [
            tn for tn, dm in objs.items()
            if tn not in disabled_set and ((not rooms_of(dm)) or (0 in rooms_of(dm)))
            and (dm.get(82) or [False])[0] and (dm.get(10069) or [False])[0]
            and (dm.get(81) or [""])[0] == "power" and "2025" in str((dm.get(44) or [""])[0])
        ]
        self.assertEqual(power_2025, [])

    def test_room1_independent_landmarks_drawings_and_progression(self) -> None:
        def _parse_room1_rail_blocks(yml_text: str) -> list[dict[str, Any]]:
            in_rr, cur_room, in_map, item_indent = False, "", False, None
            blocks: list[dict[str, Any]] = []
            cur: dict[str, Any] | None = None
            for ln in yml_text.splitlines():
                stripped = ln.lstrip()
                indent = len(ln) - len(stripped)
                if ln and not ln[0].isspace() and not ln.startswith("#") and ":" in ln:
                    in_rr, cur_room, in_map, item_indent = ln.split(":", 1)[0].strip() == "railroad", "", False, None
                elif in_rr and stripped and not stripped.startswith("#"):
                    m_rm = re.match(r'^  "(\d+)":\s*$', ln)
                    if m_rm:
                        cur_room, in_map, item_indent = m_rm.group(1), False, None
                    elif cur_room == "1":
                        if indent == 4 and stripped.split("#", 1)[0].rstrip() == "map:":
                            in_map, item_indent = True, None
                        elif in_map and indent <= 4:
                            in_map, item_indent = False, None
                        elif in_map:
                            if item_indent is None and stripped.startswith("- "):
                                item_indent = indent
                            if item_indent is not None and indent == item_indent and stripped.startswith("- "):
                                cur = {"lines": [stripped], "pos": "", "is_fake": False, "tpl": ""}
                                blocks.append(cur)
                            elif cur is not None and indent > (item_indent or 0):
                                cur["lines"].append(stripped)
                            if cur is not None:
                                if (m_type := re.match(r'^(?:-\s+)?type:\s*(["\']?)([A-Za-z0-9_]+)\1(?:\s*(?:#.*)?)?$', stripped)):
                                    cur["is_fake"] = m_type.group(2) == "fake"
                                if (m_pos := re.match(r'^pos:\s*(\[[^\]]+\])', stripped)):
                                    cur["pos"] = m_pos.group(1)
                                if (m_tpl := re.search(r'\*((?:free|mining)_railroad_template\d+)\b', stripped)):
                                    cur["tpl"] = m_tpl.group(1)
            return blocks

        raw_r1_blocks = _parse_room1_rail_blocks(self.inputs["raw_opts"].read_text(encoding="utf-8", errors="replace"))
        ad_r1_blocks = _parse_room1_rail_blocks((self.p1_dir / "city_options_407.yml").read_text(encoding="utf-8", errors="replace"))
        raw_fake_tpl_by_pos = {
            b["pos"]: b["tpl"]
            for b in raw_r1_blocks
            if b["is_fake"] and b["tpl"].startswith("free_railroad_template")
        }
        self.assertGreater(len(raw_fake_tpl_by_pos), 0, "Read-only raw city_options.yml should contain Room-1 fake rail connectors")

        r1_bad_opts: list[str] = []
        ad_fake_tpl_by_pos: dict[str, str] = {}
        for blk in ad_r1_blocks:
            for stripped in blk["lines"]:
                if "*mining_railroad_template" in stripped or "mining_transport" in stripped or "_project_" in stripped:
                    r1_bad_opts.append(f"{blk['pos']}:{stripped}")
            if blk["is_fake"] and blk["tpl"].startswith("free_railroad_template"):
                ad_fake_tpl_by_pos[blk["pos"]] = blk["tpl"]
        self.assertEqual(r1_bad_opts, [])
        for raw_pos, raw_tpl in raw_fake_tpl_by_pos.items():
            self.assertEqual(ad_fake_tpl_by_pos.get(raw_pos), raw_tpl, f"Original fake connector lost at {raw_pos}")
        self.assertGreater(len(ad_fake_tpl_by_pos), len(raw_fake_tpl_by_pos))

        earth_doc = json.loads((self.p1_dir / "city_earth_407.dat").read_bytes().decode("utf-8"))
        with zipfile.ZipFile(self.inputs["object_images_zip"]) as zf:
            lua_staged, lua_static = parse_overlays_lua(zf.read("scripts2/overlays.lua").decode("utf-8", errors="replace"))
        lua_all = {**lua_staged, **lua_static}
        r1_earth_ovs = {
            ov_nm: {"qtags": set(lua_all[ov_nm]), "variants": set((ov_body.get("variants") or {}).keys())}
            for ov_nm, ov_body in (earth_doc["descriptor"]["rooms"][1].get("overlays") or {}).items()
            if ov_nm in lua_all
        }
        self.assertIn("quarry", r1_earth_ovs)

        exp = build_independent_room1_expectations(self.inputs["raw_items"], self.inputs["raw_hier"], self.inputs["raw_draw"])
        audit = audit_room1_outputs_independently(
            exp, self.p1_dir / "city_items_2_407.bin", self.p1_dir / "city_hierarchy_407.yml",
            self.p1_dir / "textures_2_png.plist", self.inputs["asset_cache_icity"],
            allowed_cpp_classes=self.cpp_tokens, room1_earth_overlays=r1_earth_ovs,
        )
        self.assertEqual(audit["failures"], [], f"Room-1 landmark audit failures: {audit['failures'][:10]}")

        objs = audit["objs"]
        self.assertNotIn("platinum_excavator", audit["has_no_ff"] | audit["has_anim"] | audit["sqf_tex"])
        self.assertNotIn("coal_mining_equipment_stage1", audit["co_blocks"])
        self.assertEqual(objs["coal_mining_equipment_stage1"][44], ["coal_mining_equipment_stage1"])
        self.assertIn("mining_quarry1", {s for sub in objs["mining_quarry_buildsite"].get(72, ()) if isinstance(sub, dict) for s in sub.get(73, ())})
        self.assertEqual(objs["mining_quarry_buildsite"].get(113), ["stage1"])
        for st_idx in (5, 6, 7):
            self.assertEqual(audit["custom_build_icons"].get(f"mining_quarry_stage{st_idx}"), f"mining_quarry_stage{st_idx}_icon")

        for rd_nm in [k for k, v in exp["excluded"].items() if v.get("category") == "post_2020_road_shell_disabled"]:
            self.assertEqual(rooms_of(objs[rd_nm]), [DISABLED_PLACE_ROOM_ID])
            self.assertEqual(objs[rd_nm][46][0], DISABLED_PLACE_LEVEL)

        # Verify step-by-step progression reaches all 40 classic + 2 solar + 12 clickable 2021 + bioenergy + platinum_excavator,
        # leaving only the 2 evidenced quest-chain *_unlock places gated behind their 12-step quests.
        classic_places = {k for k, v in exp["expected"].items() if v["is_classic_rewired"]}
        self.assertTrue((classic_places | {"bioenergy_power_plant_place", "platinum_excavator_place"}) <= set(audit["spawned_places"]))
        self.assertEqual(
            {item["place"] for item in audit["pending_unlocks"]},
            {"diamond_electric_generator_place", "processor_quantum_line_place"},
        )
        self.assertIsNone(audit["first_breakpoint"])

        # Spot-check Room-1 clickable building_place level ladder, contract-derived factory CNF, Rule-A Megabucks, and single-object _back drop
        self.assertEqual((objs["mining_coal_station_buildsite"][46][0], objs["mining_coal_station_buildsite_real"][46][0]), (30, 28))
        self.assertEqual((objs["mining_uranus_station_buildsite"][46][0], objs["mining_uranus_station_buildsite_real"][46][0]), (40, 28))
        self.assertEqual((objs["steel_plant_buildsite"][46][0], objs["steel_plant_buildsite_real"][46][0]), (30, 28))
        self.assertEqual((objs["high_tech_plant_buildsite"][46][0], objs["high_tech_plant_buildsite_real"][46][0]), (40, 28))
        self.assertEqual((objs["graphite_plant_buildsite"][46][0], objs["graphite_plant_buildsite_real"][46][0]), (30, 28))
        self.assertEqual(objs["bioenergy_power_plant_place"][59], ["building_place"])
        self.assertEqual(objs["bioenergy_power_plant"][46], [28])
        self.assertEqual(objs["bioenergy_power_plant"][17], [200000])
        self.assertEqual(len(cnf_clauses_of(objs["steel_plant_buildsite"])), 2)
        self.assertEqual(len(cnf_clauses_of(objs["high_tech_plant_buildsite"])), 2)
        self.assertEqual(len(cnf_clauses_of(objs["bioenergy_power_plant"])), 2)
        self.assertIn("mining_train_works_stage1", cnf_clauses_of(objs["mining_quarry_place"])[0])
        self.assertIn("mining_platinum_station_stage1", cnf_clauses_of(objs["platinum_excavator_place"])[0])

        # Audit Room-1 quest chains & industrial badges in city_quests_407.yml (independent of quests_updates.yml jump hints)
        q_lines = (self.p1_dir / "city_quests_407.yml").read_text(encoding="utf-8", errors="replace").splitlines()
        q_blocks: dict[str, str] = {}
        cur_qk, cur_qs = "", 0
        for q_idx, q_ln in enumerate(q_lines + ["END_SENTINEL:"]):
            if q_ln and not q_ln[0].isspace() and not q_ln.startswith("#"):
                if cur_qk:
                    q_blocks[cur_qk] = "\n".join(q_lines[cur_qs:q_idx])
                m_qh = re.match(r"^([A-Za-z0-9_]+):", q_ln)
                cur_qk, cur_qs = (m_qh.group(1) if m_qh else ""), q_idx

        # (a) All 12 industrial_complex_up processing badges must target classic 4.07 factories (zero *_project_*)
        r1_badge_leaks = [
            qk for qk, qtxt in q_blocks.items()
            if '"industrial_complex_up"' in qtxt and "_project_" in qtxt
        ]
        self.assertEqual(r1_badge_leaks, [], f"Room-1 badges still reference retired _project_ stages: {r1_badge_leaks}")

        # (b) Two evidenced Room-1 *_unlock chains (10082281..10082292 -> processor_quantum_line_unlock,
        # 10085021..10085032 -> diamond_electric_generator_unlock) must gate their expired `city_event_base`
        # wrappers, convert all 12 steps to visible `*quest`, start at Lv.30, and award the unlock on step 12.
        reg_quests = CatalogRegistry(
            Path(__file__).resolve().parents[1] / "content" / "catalog.json",
            city_quests_path=self.p1_dir / "city_quests_407.yml",
        )
        for root_qk, start_id, end_id, ev_name, unlock_tok in (
            ("quest10082280", 10082281, 10082292, "robotization_industry", "processor_quantum_line_unlock"),
            ("quest10085020", 10085021, 10085032, "power_crystal", "diamond_electric_generator_unlock"),
        ):
            self.assertIn("count: 99999", q_blocks[root_qk])
            for step_id in range(start_id, end_id + 1):
                s_blk = q_blocks[f"quest{step_id}"]
                self.assertIn("<<: *quest", s_blk)
                self.assertNotIn("<<: *quest_event", s_blk)
                self.assertNotIn(f"event: {ev_name}", s_blk)
                if step_id == start_id:
                    self.assertIn("- {type: user, klass: level, count: 30}", s_blk)
                else:
                    self.assertRegex(s_blk, rf"type:\s*parent,\s*klass:\s*id,\s*count:\s*{step_id - 1}\b")
            self.assertEqual(reg_quests.quest_reward_spec(str(end_id))[0].get(unlock_tok), 1)

    def test_earth_overlays_flora_and_extracted_catalog_contracts(self) -> None:
        earth_doc = json.loads((self.p1_dir / "city_earth_407.dat").read_bytes().decode("utf-8"))
        earth_ovs: dict[str, tuple[int, list[str]]] = {}
        flora_textures: set[str] = set()
        for ridx, rm in enumerate(earth_doc["descriptor"]["rooms"]):
            for fentry in rm.get("flora") or ():
                ftex = fentry.get("texture")
                if isinstance(ftex, str) and ftex:
                    flora_textures.add(ftex)
            for oname, ov in (rm.get("overlays") or {}).items():
                variants = ov.get("variants") or {}
                for vname, rows in variants.items():
                    self.assertIsInstance(rows, list, f"{oname}.{vname} must be unwrapped row list")
                earth_ovs[oname] = (ridx, sorted(variants.keys()))

        self.assertNotIn("forest_tree_01", flora_textures)
        cache_icity = self.inputs["asset_cache_icity"]
        missing_flora = sorted(t for t in flora_textures if not any((cache_icity / f"{t}{ext}").is_file() for ext in (".png", "@2x.png", ".jpg")))
        self.assertEqual(missing_flora, [], f"Missing flora textures in cache: {missing_flora}")

        # Room 0 New Airport ground overlay rebake contract (`prefix='z'`, `rect=[102,92,26,14]`,
        # shift=(+46,+54), exact tile/mip set, zero blue water leakage on left-bay shifted Pole 0, seamless perimeter)
        room0 = earth_doc["descriptor"]["rooms"][0]
        airport_ov = room0["overlays"]["airport"]
        self.assertEqual(airport_ov["prefix"], AIRPORT_OVERLAY_REBAKE_PREFIX)
        self.assertEqual(airport_ov["rect"], [102, 92, 26, 14])
        airport_rows = airport_ov["variants"]["data"]
        self.assertEqual(len(airport_rows), 14)
        self.assertTrue(all(len(row) == 26 for row in airport_rows))
        p1_icity = self.p1_dir / "iCity"
        expected_z_tiles = {
            f"earth_0_{AIRPORT_OVERLAY_REBAKE_PREFIX}_0_{r}_{c}.png"
            for r in range(14)
            for c in range(26)
            if airport_rows[r][c] == "1"
        }
        actual_z_tiles = {p.name for p in p1_icity.glob(f"earth_0_{AIRPORT_OVERLAY_REBAKE_PREFIX}_0_*.png") if not p.name.endswith("_mip.png")}
        self.assertEqual(actual_z_tiles, expected_z_tiles)
        self.assertGreater(len(actual_z_tiles), 200)
        for fn in sorted(actual_z_tiles):
            hdr = (p1_icity / fn).read_bytes()
            w_, h_, bd_, ct_ = struct.unpack(">IIBB", hdr[16:26])
            self.assertEqual((w_, h_, bd_, ct_), (128, 128, 8, 2), fn)
        mip_path = p1_icity / f"earth_0_{AIRPORT_OVERLAY_REBAKE_PREFIX}_0_mip.png"
        self.assertTrue(mip_path.is_file())
        mip_hdr = mip_path.read_bytes()
        self.assertEqual(struct.unpack(">IIBB", mip_hdr[16:26]), (208, 112, 8, 6))
        # Every rebaked earth_0_z_0_* tile + mipmap must be registered in textures_2_png.plist so 4.07 fetches .png (not .sqi)
        p1_plist, _ = load_textures_plist_with_anchor_presence(self.p1_dir / "textures_2_png.plist")
        for fn in sorted(actual_z_tiles):
            stem = fn[:-4]
            self.assertIn(stem, p1_plist, f"Missing {stem} in textures_2_png.plist")
            self.assertEqual(p1_plist[stem][1], (128, 128), stem)
        mip_stem = f"earth_0_{AIRPORT_OVERLAY_REBAKE_PREFIX}_0_mip"
        self.assertIn(mip_stem, p1_plist)
        self.assertEqual(p1_plist[mip_stem][1], (208, 112))
        # Shifted left-bay Pole 0 & fence (+46,+54) now live in tiles (7,1)-(8,1) while (7,0)-(8,0) stay native '0':
        # verify zero bay-water leakage on shifted Pole 0 tiles (8,1) and grass portion of (7,1)!
        self.assertEqual(airport_rows[7][0], "0")
        self.assertEqual(airport_rows[8][0], "0")
        _, _, t81_rgb = _read_png_rgb(p1_icity / f"earth_0_{AIRPORT_OVERLAY_REBAKE_PREFIX}_0_8_1.png")
        blue_water_leak_81 = sum(
            1 for i in range(0, len(t81_rgb), 3) if t81_rgb[i] < 160 and t81_rgb[i + 2] > t81_rgb[i + 1] + 15
        )
        self.assertEqual(blue_water_leak_81, 0, "Blue bay water leaked into shifted left-bay airport tile (8,1)")
        # Verify unshifted coastal perimeter continuity against neighboring native `earth_0` tiles
        bmap0 = room0["map"]
        rx0, ry0, rw0, rh0 = airport_ov["rect"]
        _, _, grass_ref = _read_png_rgb(cache_icity / "earth_0_a_0_0_1.png")
        seam_errs: list[float] = []
        for r in range(rh0):
            for c in range(rw0):
                if airport_rows[r][c] != "1":
                    continue
                _, _, cur_rgb = _read_png_rgb(p1_icity / f"earth_0_{AIRPORT_OVERLAY_REBAKE_PREFIX}_0_{r}_{c}.png")
                for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    nr, nc = r + dr, c + dc
                    if 0 <= nr < rh0 and 0 <= nc < rw0 and airport_rows[nr][nc] == "1":
                        continue
                    nb_rgb = (
                        _read_png_rgb(cache_icity / f"earth_0_{ry0 + nr}_{rx0 + nc}.png")[2]
                        if bmap0[ry0 + nr][rx0 + nc] == "1"
                        else grass_ref
                    )
                    err = 0
                    for k in range(128):
                        if dr == -1:
                            i1, i2 = k * 3, (127 * 128 + k) * 3
                        elif dr == 1:
                            i1, i2 = (127 * 128 + k) * 3, k * 3
                        elif dc == -1:
                            i1, i2 = (k * 128) * 3, (k * 128 + 127) * 3
                        else:
                            i1, i2 = (k * 128 + 127) * 3, (k * 128) * 3
                        err += abs(cur_rgb[i1] - nb_rgb[i2]) + abs(cur_rgb[i1 + 1] - nb_rgb[i2 + 1]) + abs(cur_rgb[i1 + 2] - nb_rgb[i2 + 2])
                    seam_errs.append(err / 128.0)
        self.assertGreater(len(seam_errs), 50)
        self.assertLess(sum(seam_errs) / len(seam_errs), 35.0)

        with zipfile.ZipFile(self.inputs["object_images_zip"]) as zf:
            lua_staged, _lua_static = parse_overlays_lua(zf.read("scripts2/overlays.lua").decode("utf-8", errors="replace"))

        by_tag: dict[str, list[str]] = defaultdict(list)
        for tn, props in self.adp_objs.items():
            for d72 in props.get(72, ()):
                if isinstance(d72, dict):
                    for t in d72.get(73, ()):
                        if isinstance(t, str):
                            by_tag[t].append(tn)

        self.assertIn("space_research_center_buildsite", by_tag["spaceport_mission_control_center_buildsite"])
        self.assertIn("research_base_center_place", by_tag["research_center_place"])
        self.assertIn("research_center_buildsite", by_tag["research_center"])

        checked_overlays = 0
        for ov_name, (ridx, variants) in sorted(earth_ovs.items()):
            if ridx not in (0, 1) or ov_name not in lua_staged:
                continue
            checked_overlays += 1
            matched = {o for t in lua_staged[ov_name] for o in by_tag.get(t, ()) if "_project" not in o}
            progs = {self.adp_objs[o][113][0] for o in matched if 113 in self.adp_objs[o]}
            self.assertEqual([v for v in variants if v not in progs], [], f"Overlay {ov_name!r} missing progress variants")
        self.assertGreater(checked_overlays, 0)

        # Freshly extracted CatalogRegistry & global_configs from regenerated Pass-1 binary
        cat_json = self.p1_dir / "catalog_407.json"
        objects = extract_catalog_from_abba2(self.p1_dir / "city_items_2_407.bin", adapted_407=True)
        configs = extract_global_configs_from_abba2(self.p1_dir / "city_items_2_407.bin", adapted_407=True)
        cat_json.write_text(json.dumps({"objects": objects, "configs": configs}), encoding="utf-8")
        reg = CatalogRegistry(legacy_catalog_path=cat_json)

        launch_spec = reg.contract_spec("launch_cargo_rocket1_contract")
        self.assertEqual(launch_spec["launch_rocket"], "cargo_rocket1")
        self.assertGreater(launch_spec["launch_coins"], 0)
        asm_spec = reg.contract_spec("cargo_rocket_item1_contract")
        self.assertEqual(asm_spec["produce_barn_items"].get("cargo_rocket1"), 1)
        self.assertTrue({"rocket_body1", "rocket_engine1"} <= set(asm_spec["consume_barn_items"]))

        for cfg_key in ("spaceport_config", "research_base_config"):
            cfg = reg.global_configs[cfg_key]
            self.assertTrue(cfg["missions"] and cfg["rockets"], cfg_key)
            rocket_keys = set(cfg["rockets"].keys())
            for mid, mspec in cfg["missions"].items():
                if isinstance(mspec, dict) and mspec.get("rocket"):
                    self.assertIn(str(mspec["rocket"]), rocket_keys, f"{cfg_key} mission {mid} dangling rocket")
        self.assertTrue(reg.military_enginery_pool())
        self.assertGreater(reg.military_skip_cooldown_price(), 0)
        self.assertGreater(reg.conveyor_spec("conveyor_air_defense_missiles")["queue_length"], 0)
        raw_beltway_hubs = [
            name for name, dm in self.raw_objs.items()
            if (dm.get(59) or [""])[0] == "beltway_transportation_base"
        ]
        self.assertEqual(len(raw_beltway_hubs), 50)
        nonzero_beltway_hubs = 0
        for name in raw_beltway_hubs:
            raw_limit = self.raw_objs[name][BELTWAY_COINS_LIMIT_REV83782_KEY][0]
            expected_limit = raw_limit * BELTWAY_COINS_LIMIT_SCALE if raw_limit > 0 else 0
            if raw_limit > 0:
                nonzero_beltway_hubs += 1
            self.assertNotIn(BELTWAY_COINS_LIMIT_REV83782_KEY, self.adp_objs[name], name)
            self.assertEqual(self.adp_objs[name][BELTWAY_COINS_LIMIT_407_KEY], [expected_limit], name)
            spec = reg.beltway_spec(name)
            self.assertEqual(spec["coins_limit"], expected_limit, name)
            expected_rate = max(1.0, (raw_limit / 14400.0) * 2) if raw_limit > 0 else 0.0
            self.assertAlmostEqual(spec["rate_per_sec"], expected_rate, places=6, msg=name)
        self.assertEqual(nonzero_beltway_hubs, 30)
        raw_r0_passenger_stations = [
            name for name, dm in self.raw_objs.items()
            if (dm.get(59) or [""])[0] == "train_station_x_buildsite_base"
            and (dm.get(10101) or [""])[0] == "train"
        ]
        self.assertEqual(len(raw_r0_passenger_stations), 83)
        nonzero_r0_passenger_stations = 0
        for name in raw_r0_passenger_stations:
            raw_dm, adp_dm = self.raw_objs[name], self.adp_objs[name]
            raw_coins = raw_dm[RAILWAY_COINS_CAPACITY_KEY][0]
            raw_pax = raw_dm[RAILWAY_PASSENGER_CAPACITY_KEY][0]
            exp_coins = raw_coins * RAILWAY_CAPACITY_SCALE if raw_coins > 0 else 0
            exp_pax = raw_pax * RAILWAY_CAPACITY_SCALE if raw_pax > 0 else 0
            self.assertNotIn(11124, adp_dm, name)
            self.assertEqual(adp_dm[RAILWAY_COINS_CAPACITY_KEY], [exp_coins], name)
            self.assertEqual(adp_dm[RAILWAY_PASSENGER_CAPACITY_KEY], [exp_pax], name)
            item_info = reg.get_item(name)
            self.assertEqual(item_info["railway_coins_capacity"], exp_coins, name)
            self.assertEqual(item_info["railway_passenger_capacity"], exp_pax, name)
            if raw_coins > 0 or raw_pax > 0:
                nonzero_r0_passenger_stations += 1
                adp_lim_map = {
                    {pair[11137][0]: pair[11138][0] for pair in entry[11136]}["type"]: {
                        pair[11137][0]: pair[11138][0] for pair in entry[11136]
                    }
                    for entry in adp_dm[11134][0][11135]
                }
                self.assertEqual(adp_lim_map["coins"]["limit"], str(exp_coins), name)
                self.assertEqual(adp_lim_map["passenger"]["limit"], str(exp_pax), name)
            else:
                self.assertEqual(adp_dm[11134], [{}], name)
        self.assertEqual(nonzero_r0_passenger_stations, 57)

        raw_cat_unscaled = extract_catalog_from_abba2(self.inputs["raw_items"], adapted_407=False)
        adp_rule_groups = self.adp_roots[620][0][621][0][620]
        raw_r0_global_terminals = [
            name for name, dm in self.raw_objs.items()
            if name.startswith("train_station_global_")
            and (dm.get(59) or [""])[0] == "train_station_global_terrain_base"
        ]
        self.assertEqual(len(raw_r0_global_terminals), 15)
        nonzero_r0_terminals = 0
        for name in raw_r0_global_terminals:
            raw_rules = (raw_cat_unscaled.get(name, {}).get("action_rules") or [{}])[0]
            raw_cap = next(
                (max(0, d["qty"]) for act in ("on_replace", "create")
                 for d in raw_rules.get(act, ()) if d["item"] == "trains_passengers_capacity"),
                0,
            )
            exp_cap = raw_cap * RAILWAY_CAPACITY_SCALE
            self.assertEqual(reg.railway_passenger_capacity(name), exp_cap, name)
            if raw_cap > 0:
                nonzero_r0_terminals += 1
                group_idx = self.adp_objs[name][621][0] - 1
                adp_actions = adp_rule_groups[group_idx][620][0][621][0][616][0][617]
                destroy_items = next(
                    act[619][0][606][0][610][0][611]
                    for act in adp_actions
                    if act.get(618) == ["on_destroy"]
                )
                destroy_qty_str = next(
                    item[612][0][613][0][615][0]
                    for item in destroy_items
                    if item.get(609) == ["trains_passengers_capacity"]
                )
                self.assertEqual(destroy_qty_str, str(-exp_cap), name)
        self.assertEqual(nonzero_r0_terminals, 13)
        self.assertEqual(reg.railway_passenger_capacity("train_station_global_stage7"), 700_000)
        self.assertEqual(
            next(
                d["qty"] for d in reg.get_item("train_station_global_stage1")["action_rules"][0]["on_replace"]
                if d["item"] == "bonus_trains_passengers"
            ),
            600,
        )
        raw_signal_towers = [
            name for name, dm in self.raw_objs.items()
            if (dm.get(59) or [""])[0] == "population_picker_base"
        ]
        self.assertEqual(len(raw_signal_towers), 61)
        zero_signal_towers = 0
        nonzero_signal_towers = 0
        for name in raw_signal_towers:
            raw_dm, adp_dm = self.raw_objs[name], self.adp_objs[name]
            if SIGNAL_TOWER_COINS_LIMIT_REV83782_KEY not in raw_dm:
                continue
            raw_limit = raw_dm[SIGNAL_TOWER_COINS_LIMIT_REV83782_KEY][0]
            expected_limit = raw_limit * SIGNAL_TOWER_COINS_LIMIT_SCALE if raw_limit > 0 else 0
            if raw_limit > 0:
                nonzero_signal_towers += 1
            else:
                zero_signal_towers += 1
            self.assertNotIn(SIGNAL_TOWER_COINS_LIMIT_REV83782_KEY, adp_dm, name)
            self.assertEqual(adp_dm[SIGNAL_TOWER_COINS_LIMIT_407_KEY], [expected_limit], name)
            st_spec = reg.signal_tower_spec(name)
            self.assertEqual(st_spec["coins_limit"], expected_limit, name)
            if raw_limit > 0:
                self.assertEqual(st_spec["ratio"], raw_dm[11380][0], name)
                self.assertEqual(st_spec["gsm_resource"], raw_dm[11381][0], name)
                self.assertEqual(st_spec["gsm_resource_count"], raw_dm[11382][0], name)
        self.assertEqual(zero_signal_towers, 20)
        self.assertEqual(nonzero_signal_towers, 40)
        raw_signal_ups = [
            name for name, dm in self.raw_objs.items()
            if (dm.get(59) or [""])[0] == "population_picker_up_base"
        ]
        self.assertEqual(len(raw_signal_ups), 30)
        for name in raw_signal_ups:
            raw_dm, adp_dm = self.raw_objs[name], self.adp_objs[name]
            up_spec = reg.signal_tower_up_spec(name)
            if 11383 in raw_dm:
                self.assertEqual(adp_dm[11404], raw_dm[11383], name)
                self.assertEqual(up_spec["increase_limit"], raw_dm[11383][0], name)
            if 11384 in raw_dm:
                self.assertEqual(adp_dm[11405], raw_dm[11384], name)
                self.assertEqual(up_spec["increase_ratio"], raw_dm[11384][0], name)
        self.assertGreater(reg.telecom_spec("switching_center_stage1")["coins_limit"], 0)
        self.assertEqual(reg.pumping_spec("pumping_station_stage1")["pump_resource"], "petroleum_res")
        self.assertEqual(reg.drilling_spec("drilling_station_stage1")["drill_resource"], "drill_oil_res")
        self.assertEqual(reg.drilling_spec("drilling_station_stage1")["yield_per_cycle"], 1)

        # Room-0 Petroleum Industry ABBA2 key remappings & catalog action_rules preservation
        # (independently enumerated from raw rev-83782 snapshot; never derived from adapter outputs).
        raw_pet_storages = [
            n for n, dm in self.raw_objs.items()
            if (dm.get(59) or [""])[0] == "petroleum_storage_base" or n == "additional_petroleum_storage"
        ]
        self.assertGreaterEqual(len(raw_pet_storages), 10)
        for name in raw_pet_storages:
            raw_dm, adp_dm = self.raw_objs[name], self.adp_objs[name]
            self.assertIn(11282, raw_dm, name)
            self.assertNotIn(11282, adp_dm, name)
            self.assertIn(11292, adp_dm, name)
            raw_inner = raw_dm[11282][0][11283][0]
            adp_inner = adp_dm[11292][0][11293][0]
            self.assertEqual((adp_inner[11294], adp_inner[11295]), (raw_inner[11284], raw_inner[11285]), name)
            rules = reg.get_item(name).get("action_rules") or []
            self.assertTrue(rules, f"{name} missing action_rules in catalog")
            self.assertTrue(
                any(
                    d["item"] in {"petroleum_capacity", "drill_oil_capacity"} and d["qty"] > 0
                    for act in ("create", "on_replace")
                    for d in rules[0].get(act, ())
                ),
                name,
            )
        raw_pipes = [
            n for n, dm in self.raw_objs.items()
            if (dm.get(59) or [""])[0] == "pipe_buildsite_base" and 11271 in dm
        ]
        self.assertGreaterEqual(len(raw_pipes), 30)
        for name in raw_pipes:
            self.assertNotIn(11271, self.adp_objs[name], name)
            self.assertEqual(self.adp_objs[name][11281], self.raw_objs[name][11271], name)
            self.assertEqual(reg.get_item(name).get("throughput"), self.raw_objs[name][11271][0], name)
        raw_pumps = [n for n, dm in self.raw_objs.items() if (dm.get(59) or [""])[0] == "pumping_station_object_base"]
        self.assertTrue(raw_pumps)
        for name in raw_pumps:
            for old_k, new_k in ((11270, 11280), (11271, 11281), (11273, 11283), (11290, 11300)):
                self.assertNotIn(old_k, self.adp_objs[name], f"{name}:{old_k}")
                self.assertEqual(self.adp_objs[name][new_k], self.raw_objs[name][old_k], f"{name}:{new_k}")
        raw_drills = [n for n, dm in self.raw_objs.items() if (dm.get(59) or [""])[0] == "drilling_station_base"]
        self.assertTrue(raw_drills)
        for name in raw_drills:
            self.assertNotIn(11275, self.adp_objs[name], name)
            self.assertEqual(self.adp_objs[name][11285], self.raw_objs[name][11275], name)
        raw_oil_facs = [
            n for n, dm in self.raw_objs.items()
            if (dm.get(59) or [""])[0] in {"oil_refinery_factory_base", "oil_cargo_station_base"}
        ]
        self.assertTrue(raw_oil_facs)
        for name in raw_oil_facs:
            for old_k, new_k in ((11272, 11282), (10507, 10525)):
                self.assertNotIn(old_k, self.adp_objs[name], f"{name}:{old_k}")
                self.assertEqual(self.adp_objs[name][new_k], self.raw_objs[name][old_k], f"{name}:{new_k}")
        for rname, exp_cap in (("petroleum_res", "petroleum_capacity"), ("drill_oil_res", "drill_oil_capacity")):
            self.assertNotIn(11131, self.adp_objs[rname], rname)
            self.assertEqual(self.adp_objs[rname][11141], [exp_cap], rname)
            self.assertEqual(reg.get_item(rname).get("mining_storage"), exp_cap, rname)
        self.assertNotIn(11276, self.adp_objs["petroleum_res"])
        self.assertEqual(
            self.adp_objs["petroleum_res"][11286][0][11287],
            self.raw_objs["petroleum_res"][11276][0][11277],
        )

        # Room-1 pre-built railroad graph integrity & turn texture checks
        plist_dims, _ = load_textures_plist_with_anchor_presence(self.p1_dir / "textures_2_png.plist")
        for turn_cls, expected_img in (
            ("railroad_turn21", "railroad_turn21_new"),
            ("railroad_turn23", "railroad_turn21_new"),
            ("railroad_turn32", "railroad_turn32"),
            ("railroad_turn33", "railroad_turn33"),
        ):
            self.assertEqual(self.adp_objs[turn_cls][44][0], expected_img)
            self.assertIn(f"{expected_img}_v1", plist_dims)
        for idx in range(15, 31):
            turn_cls = f"railroad_turn{idx}"
            self.assertEqual(self.adp_objs[turn_cls][59][0], "new_free_railroad", turn_cls)
        for hub_stg, stage1_tag in (
            ("mining_train_works_stage4", "mining_train_works_stage1"),
            ("mining_logistics_center_stage3", "mining_logistics_center_stage1"),
        ):
            self.assertIn(stage1_tag, qtags_of(self.adp_objs[hub_stg]))

        # Productivity stations (0x0154ed04: 11124->11134, 11149/11150->11159/11160) & regional station collection links (0x014012be: 11541/11542->11559/11560)
        raw_prod_stations = [
            name for name, dm in self.raw_objs.items()
            if (dm.get(59) or [""])[0] == "productivity_station_base"
        ]
        self.assertTrue(raw_prod_stations)
        for name in raw_prod_stations:
            raw_dm = self.raw_objs[name]
            adp_dm = self.adp_objs[name]
            if 11124 in raw_dm:
                self.assertNotIn(11124, adp_dm, name)
                self.assertIn(11134, adp_dm, name)
            if 11149 in raw_dm:
                self.assertNotIn(11149, adp_dm, name)
                self.assertIn(11159, adp_dm, name)
                if raw_dm[11149][0].get(11150):
                    self.assertEqual(adp_dm[11159][0].get(11160), raw_dm[11149][0][11150], name)
        for eq_name, res_key in (
            ("ore_mining_equipment_buildsite", "ore_res"),
            ("ore_mining_equipment_stage4", "ore_res"),
            ("coal_mining_equipment_buildsite", "coal_res"),
            ("coal_mining_equipment_stage6", "coal_res"),
        ):
            self.assertGreater(reg.get_item(eq_name)["mining_limits"][res_key]["productivity_limit"], 0, eq_name)
        self.assertEqual(
            reg.get_item("mining_quarry_stage7")["mining_limits"]["ore_res"]["limit"],
            60.0 * INDUSTRIAL_CAPACITY_SCALE,
        )
        self.assertEqual(
            reg.get_item("mining_quarry_stage7")["mining_limits"]["coal_res"]["limit"],
            60.0 * INDUSTRIAL_CAPACITY_SCALE,
        )
        self.assertEqual(
            reg.get_item("mining_quarry_stage7")["mining_limits"]["coins"]["limit"],
            38400.0 * INDUSTRIAL_CAPACITY_SCALE,
        )
        self.assertEqual(
            reg.get_item("mining_wood_station_stage3")["mining_limits"]["wood_res"]["limit"],
            200.0 * INDUSTRIAL_CAPACITY_SCALE,
        )
        self.assertEqual(
            reg.get_item("mining_wood_station_stage3")["mining_limits"]["coins"]["limit"],
            128000.0 * INDUSTRIAL_CAPACITY_SCALE,
        )
        self.assertEqual(
            reg.get_item("mining_warehouse_stage3")["action_rules"][0]["on_replace"],
            [{"item": "mining_resource_capacity", "qty": 5000 * INDUSTRIAL_CAPACITY_SCALE}],
        )
        self.assertEqual(
            reg.get_item("central_warehouse_stage4")["action_rules"][0]["on_replace"],
            [{"item": "transported_resource_capacity", "qty": 3500 * INDUSTRIAL_CAPACITY_SCALE}],
        )
        expected_room0_cargo = {
            name for name, item in reg.legacy_objects.items()
            if item.get("mining_storage") == "transported_resource_capacity"
        }
        expected_r1_destinations = {
            item["mining_destination"]
            for item in reg.legacy_objects.values()
            if item.get("mining_storage") == "mining_resource_capacity" and item.get("mining_destination")
        }
        self.assertTrue(expected_r1_destinations.issubset(expected_room0_cargo))
        self.assertIn("main_chips_res", expected_room0_cargo)
        for st_name in (
            "central_warehouse_stage1", "central_warehouse_stage2",
            "central_warehouse_stage3", "central_warehouse_stage4",
            "cargo_port_stage1", "cargo_port_stage2", "cargo_port_stage3",
        ):
            self.assertEqual(
                set(reg.get_item(st_name).get("mining_cargo_resources") or ()),
                expected_room0_cargo,
                st_name,
            )

        raw_reg_stations = [
            name for name, dm in self.raw_objs.items()
            if (dm.get(59) or [""])[0] == "train_station_x_buildsite_base"
            and (dm.get(10101) or [""])[0] in {"train", "mining_trains"}
            and (11541 in dm or 11542 in dm)
        ]
        self.assertTrue(raw_reg_stations)
        for name in raw_reg_stations:
            raw_dm = self.raw_objs[name]
            adp_dm = self.adp_objs[name]
            self.assertNotIn(11541, adp_dm, name)
            self.assertNotIn(11542, adp_dm, name)
            if 11541 in raw_dm:
                self.assertEqual(adp_dm[11559], raw_dm[11541], name)
            if 11542 in raw_dm:
                self.assertEqual(adp_dm[11560], raw_dm[11542], name)

        # Resource contracts (0x01404410/0x0140442e: 11278..11281->11288..11291,
        # 11318..11321->11338..11341) & resource capacity lists (0x01403a8c:
        # 11133/11134->11143/11144) — independently enumerated from read-only snapshot.
        # 10576 intentionally stays unmapped so sqc_processing_plant_page does not render
        # a redundant single-resource left icon alongside require_material_plate.
        raw_multi_in = [n for n, dm in self.raw_objs.items() if 10576 in dm]
        raw_req_res = [n for n, dm in self.raw_objs.items() if 11278 in dm]
        raw_prod_res = [n for n, dm in self.raw_objs.items() if 11318 in dm]
        raw_cap_res = [n for n, dm in self.raw_objs.items() if 11133 in dm]
        self.assertTrue(raw_multi_in and raw_req_res and raw_prod_res and raw_cap_res)
        for name in raw_multi_in:
            self.assertNotIn(10594, self.adp_objs[name], name)
            self.assertEqual(self.adp_objs[name][10576], self.raw_objs[name][10576], name)
        for name in raw_cap_res:
            self.assertNotIn(11133, self.adp_objs[name], name)
            self.assertIn(11143, self.adp_objs[name], name)
            raw_list = self.raw_objs[name][11133][0].get(11134)
            if raw_list:
                self.assertEqual(self.adp_objs[name][11143][0].get(11144), raw_list, name)
        for raw_names, old_top, new_top, old_c, new_c, old_s, new_s, old_q, new_q in (
            (raw_req_res, 11278, 11288, 11279, 11289, 11280, 11290, 11281, 11291),
            (raw_prod_res, 11318, 11338, 11319, 11339, 11320, 11340, 11321, 11341),
        ):
            for name in raw_names:
                self.assertNotIn(old_top, self.adp_objs[name], name)
                self.assertIn(new_top, self.adp_objs[name], name)
                raw_items = self.raw_objs[name][old_top][0].get(old_c, [])
                adp_items = self.adp_objs[name][new_top][0].get(new_c, [])
                self.assertEqual(
                    [(it.get(new_s), it.get(new_q)) for it in adp_items],
                    [(it.get(old_s), it.get(old_q)) for it in raw_items],
                    name,
                )
        for stale_k in (10594, 11133, 11278, 11318):
            self.assertEqual([n for n, dm in self.adp_objs.items() if stale_k in dm], [], f"stale key {stale_k}")

        # Every adapted Room-1 industrial processing plant (`shipping_resources_factory_base`,
        # including restored `graphite_plant_stage1..3`) must carry `10101='mining_trains'`,
        # `10104=''`, and `11019=<plant>` matching its raw buildsite's station tag, so 4.07's
        # warehouse-space check (`0x014903ac -> 0x01490db0 -> 0x014542ae`) never evaluates capacity 0.
        raw_r1_plants = {
            name.removesuffix("_buildsite"): (dm[10101][0], dm[11019][0])
            for name, dm in self.raw_objs.items()
            if name.endswith("_buildsite")
            and (dm.get(10101) or [""])[0] == "mining_trains"
            and (dm.get(11019) or [""])[0]
        }
        self.assertIn("graphite_plant", raw_r1_plants)
        adp_r1_factories = [
            (name, dm)
            for name, dm in self.adp_objs.items()
            if (dm.get(59) or [""])[0] == "shipping_resources_factory_base"
        ]
        self.assertGreaterEqual(len(adp_r1_factories), 50)
        for name, dm in adp_r1_factories:
            stem = next((p for p in raw_r1_plants if name.startswith(p + "_")), None)
            self.assertIsNotNone(stem, f"unexpected shipping_resources_factory_base {name}")
            exp_tr, exp_tag = raw_r1_plants[stem]
            self.assertEqual(dm.get(10101), [exp_tr], name)
            self.assertEqual(dm.get(10104), [""], name)
            self.assertEqual(dm.get(11019), [exp_tag], name)

        # Room-1 Trade Port static contract: 11327 shipping_resources_config,
        # port cargo_ships_limit (638 = 1..3), ship dirty_length (11336) & category (11337),
        # Room-1 resource buy_real_ex keys (11342/11343), and uncommented hierarchy.industrial_ship_base.
        for stage_n in (1, 2, 3):
            p_dm = self.adp_objs[f"industrial_complex_port_stage{stage_n}"]
            self.assertEqual(p_dm.get(638), [stage_n])
            s_dm = self.adp_objs[f"industrial_complex_port_ship{stage_n}"]
            self.assertEqual(s_dm.get(11337), ["industrial"])
            self.assertIn(11336, s_dm)
        for rname in ("paper_res", "wood_res", "jewelry_res"):
            raw_r = self.raw_objs[rname]
            adp_r = self.adp_objs[rname]
            self.assertEqual(adp_r.get(11342), raw_r.get(11322), rname)
            self.assertEqual(adp_r.get(11343), raw_r.get(11323), rname)
        adp_hier_txt = (self.p1_dir / "city_hierarchy_407.yml").read_text(encoding="utf-8")
        self.assertRegex(adp_hier_txt, r"(?m)^  industrial_ship_base:")
        self.assertIn('"industrial_complex_port_ship1:13000"', adp_hier_txt)
        for gc_root in self.adp_roots[GLOBAL_CONFIG_ROOT_KEY]:
            for sn in gc_root[GLOBAL_CONFIG_SOCNET_KEY]:
                for env in sn[GLOBAL_CONFIG_ENV_KEY]:
                    self.assertIn(11327, env)
                    self.assertEqual(env[11327][0][11328], ["industrial"])

        opt_lines = (self.p1_dir / "city_options_407.yml").read_text(encoding="utf-8").splitlines()
        in_rr = in_r1 = in_map = False
        r1_nodes: list[dict[str, Any]] = []
        cur_node: dict[str, Any] | None = None
        for ln in opt_lines:
            if ln.startswith("railroad:"):
                in_rr = True
                continue
            if in_rr and ln and not ln[0].isspace() and not ln.startswith("#"):
                break
            if in_rr and ln.startswith("  ") and not ln.startswith("    ") and ":" in ln and not ln.lstrip().startswith("#"):
                in_r1 = ln.strip().split(":", 1)[0].strip().strip('"').strip("'") == "1"
                in_map = False
                continue
            if not in_r1:
                continue
            if re.match(r"^    map:\s*(?:#.*)?$", ln):
                in_map = True
                continue
            if in_map and re.match(r"^    \S", ln):
                in_map = False
                continue
            if not in_map or not ln.strip() or ln.lstrip().startswith("#"):
                continue
            if re.match(r"^      -\s+", ln):
                if cur_node:
                    r1_nodes.append(cur_node)
                cur_node = {"pos": None, "links": [], "type": None, "class": "", "tpl": ""}
                rest = ln.strip()[2:].strip()
                if rest.startswith("<<:"):
                    cur_node["tpl"] = rest.split("*", 1)[1].split()[0]
                elif rest.startswith("class:"):
                    cur_node["class"] = rest.split(":", 1)[1].split("#")[0].strip().strip('"\'')
                elif rest.startswith("type:"):
                    cur_node["type"] = rest.split(":", 1)[1].split("#")[0].strip().strip('"\'')
            elif cur_node is not None:
                st = ln.strip()
                if st.startswith("<<:"):
                    cur_node["tpl"] = st.split("*", 1)[1].split()[0]
                elif st.startswith("class:"):
                    cur_node["class"] = st.split(":", 1)[1].split("#")[0].strip().strip('"\'')
                elif st.startswith("type:"):
                    cur_node["type"] = st.split(":", 1)[1].split("#")[0].strip().strip('"\'')
                elif st.startswith("pos:"):
                    m = re.search(r"\[\s*(-?\d+)\s*,\s*(-?\d+)\s*\]", st)
                    if m:
                        cur_node["pos"] = (int(m.group(1)), int(m.group(2)))
                elif any(st.startswith(k) for k in ("prev_pos:", "next_pos:", "third_pos:", "force_move:")):
                    m = re.search(r"\[\s*(-?\d+)\s*,\s*(-?\d+)\s*\]", st)
                    if m:
                        cur_node["links"].append((int(m.group(1)), int(m.group(2))))
        if cur_node:
            r1_nodes.append(cur_node)

        pos_set = {n["pos"] for n in r1_nodes if n["pos"] is not None}
        dangling = [(n["pos"], tgt) for n in r1_nodes for tgt in n["links"] if tgt not in pos_set]
        self.assertEqual(dangling, [], f"Dangling Room-1 rail links: {dangling[:10]}")
        self.assertEqual(
            [n for n in r1_nodes if n["type"] not in ("fake", "building")],
            [],
            "All non-building Room-1 rail tiles must be pre-built type: fake",
        )
        self.assertEqual(
            [n for n in r1_nodes if "buildsite" in n["class"] or "mining_railroad_template" in n["tpl"]],
            [],
            "No Room-1 rail buildsites should remain in city_options_407.yml",
        )
        # Verify all 12 stations are mutually reachable from logistics center (114, -10)
        adj: dict[tuple[int, int], set[tuple[int, int]]] = {}
        for n in r1_nodes:
            p = n["pos"]
            if p is None:
                continue
            for q in n["links"]:
                adj.setdefault(p, set()).add(q)
                adj.setdefault(q, set()).add(p)
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nb = (p[0] + dx, p[1] + dy)
                if nb in pos_set:
                    adj.setdefault(p, set()).add(nb)
                    adj.setdefault(nb, set()).add(p)
        visited = {(114, -10)}
        queue = [(114, -10)]
        while queue:
            u = queue.pop()
            for v in adj.get(u, ()):
                if v not in visited:
                    visited.add(v)
                    queue.append(v)
        for st_pos in ((114, -10), (124, 46), (69, 23), (7, -9), (23, 41), (96, 84), (24, 72), (-13, 11), (-13, 104), (2, 128), (70, 145), (99, 148)):
            self.assertIn(st_pos, visited, f"Room-1 station {st_pos} disconnected from logistics center")

    def test_client_images_update_ui_theme_adaptation_from_readonly_snapshot(self) -> None:
        service_root = Path(__file__).resolve().parents[1]
        repo_root = service_root.parent.parent
        raw_fb = service_root / "data" / "cdn_rev83782_snapshot" / "unpacked" / "iCity" / "ui" / "feature_bundle.client_images.city@2x.zip"
        baseline_apk = repo_root / "apks" / "Megapolis_4.07_22480.apk"
        missing = [f"{k}={p}" for k, p in (("raw_client_images", raw_fb), ("baseline_apk", baseline_apk)) if not p.is_file()]
        if missing:
            self.skipTest("Missing required read-only UI snapshot inputs: " + ", ".join(missing))

        p1_zip = self.p1_dir / "client_images_update.city32@2x.zip"
        p1_zip.write_bytes(sqa1_to_zip(raw_fb.read_bytes()))
        page = "spaceport_rocket_assembly_page.lua"
        with zipfile.ZipFile(p1_zip) as update, zipfile.ZipFile(baseline_apk) as apk:
            self.assertIn(b"boosters_utils", update.read(page))
            self.assertNotIn(b"boosters_utils", apk.read("assets/" + page))

        def _count_slate(zp: Path) -> tuple[int, int, int]:
            json_files = 0
            json_widgets = 0
            yaml_files = 0
            with zipfile.ZipFile(zp, "r") as zf:
                for name in zf.namelist():
                    if name.endswith(".json"):
                        doc = json.loads(zf.read(name).decode("utf-8"))
                        stack = [doc]
                        hits = 0
                        while stack:
                            node = stack.pop()
                            if isinstance(node, dict):
                                col = node.get("color")
                                if isinstance(col, list) and col[:3] == [68, 121, 163]:
                                    hits += 1
                                for ch in node.get("children", ()):
                                    stack.append(ch)
                        if hits:
                            json_files += 1
                            json_widgets += hits
                    elif name.endswith(".yaml"):
                        txt = zf.read(name).decode("utf-8", "replace")
                        if "0.267" in txt or "&color_blue" in txt or "*color_blue" in txt:
                            yaml_files += 1
            return json_files, json_widgets, yaml_files

        raw_jf, raw_jw, raw_yf = _count_slate(p1_zip)
        self.assertGreater(raw_jf, 50, "Expected raw rev-83782 client_images to contain slate-blue JSON overrides")
        self.assertGreater(raw_jw, 150)
        self.assertGreaterEqual(raw_yf, 11)

        r1 = adapt_object_images_zip_for_407(p1_zip, baseline_apk=baseline_apk)
        self.assertTrue(r1["patched"])
        self.assertGreaterEqual(r1["theme_json_files_patched"], raw_jf)
        self.assertGreaterEqual(r1["theme_json_widgets_restored"], raw_jw)
        self.assertEqual(r1["theme_yaml_files_patched"], raw_yf)
        self.assertNotEqual(p1_zip.stat().st_size % 8192, 0)

        after_jf, after_jw, after_yf = _count_slate(p1_zip)
        self.assertEqual((after_jf, after_jw, after_yf), (0, 0, 0))

        with zipfile.ZipFile(p1_zip, "r") as zf:
            names = set(zf.namelist())
            self.assertNotIn(page, names)
            self.assertIn(b"networks().is_available_share_requests", zf.read("space_mission_complete_dlg.lua"))
            self.assertNotIn("beltway_map_dlg.lua", names)
            self.assertNotIn("petroleum_pumping_station_page.lua", names)
            self.assertNotIn("petroleum_pumping_station_bubble.lua", names)
            self.assertNotIn("city_airport_transport_upgrade.lua", names)
            transit_lua = zf.read("city_transit_dlg.lua").decode("utf-8")
            self.assertNotIn("milk_dialog_theme_type", transit_lua)
            self.assertNotIn("milk_dialog_theme_type", zf.read("collection_materials_page.lua").decode("utf-8"))
            self.assertIn("is_action_scheduled", transit_lua)
            self.assertNotIn("need_show_buff_info = true", transit_lua)
            self.assertNotIn("buff_section_name", transit_lua)
            self.assertNotIn("increase_airport_contract_productivity", transit_lua)
            self.assertIn("show_show_not_enough_bucks_dialog(2)", transit_lua)
            self.assertNotIn('nil, "*CityOk"', transit_lua)
            self.assertIn("_407_fast_move_buttons", zf.read("city_map_dlg_buttons.lua").decode("utf-8"))
            self.assertNotIn("order_activated_time", zf.read("industrial_ship_activate_cmd.lua").decode("utf-8"))
            ship_dlg = zf.read("city_industrial_ship_dlg.lua").decode("utf-8")
            self.assertIn("is_activated = false", ship_dlg)
            self.assertNotIn("order_activated_time", ship_dlg)
            self.assertIn("find_child('info_button', true, false)", ship_dlg)
            self.assertIn("show_show_not_enough_bucks_dialog(3)", zf.read("ship_waiting_bubble.lua").decode("utf-8"))
            self.assertIn("show_show_not_enough_bucks_dialog(3)", zf.read("industrial_buy_resource_dlg.lua").decode("utf-8"))
            for member in r1["patched_members"]:
                if member in names:
                    payload = zf.read(member)
                    self.assertNotEqual(len(payload) % 8192, 0, f"{member} hit 8192-byte chunk edge")
                    if member.endswith(".json"):
                        json.loads(payload.decode("utf-8"))

            def _find_tag(doc: dict, tag: str) -> dict:
                stack = [doc]
                while stack:
                    cur = stack.pop()
                    if isinstance(cur, dict):
                        if cur.get("tag") == tag:
                            return cur
                        stack.extend(cur.get("children", ()))
                raise AssertionError(f"Tag {tag!r} not found")

            # Train & dock/port slot cells, cargo garage header, transit profit, spaceport cell
            for cell_name in (
                "city_transport_vehicle_page_cell_transit_phone.json",
                "city_transport_vehicle_page_cell_transit_port_phone.json",
                "city_transport_vehicle_page_cell_global_phone.json",
            ):
                cell_doc = json.loads(zf.read(cell_name).decode("utf-8"))
                for tag in ("caption", "vehicle_price", "time_label"):
                    lbl = _find_tag(cell_doc, tag)
                    self.assertNotIn("color", lbl, f"{cell_name}:{tag} must default to white")
                    self.assertTrue(lbl.get("text_shadow"), f"{cell_name}:{tag} must restore drop shadow")
            self.assertIn("*CityBusesCreateRouteTrain", zf.read("city_transport_vehicle_page_cell_global_phone.json").decode("utf-8"))

            wh_doc = json.loads(zf.read("warehouse_info_central_phone.json").decode("utf-8"))
            pc = _find_tag(wh_doc, "progress_caption")
            self.assertNotIn("color", pc)
            self.assertTrue(pc.get("text_shadow"))

            tr_doc = json.loads(zf.read("city_transit_dlg_phone.json").decode("utf-8"))
            pl = _find_tag(tr_doc, "profit_label")
            self.assertNotIn("color", pl)
            self.assertTrue(pl.get("text_shadow"))

            sp_doc = json.loads(zf.read("spaceport_rocket_assembly_cell_phone.json").decode("utf-8"))
            rn = _find_tag(sp_doc, "rocket_name_label")
            self.assertEqual(rn.get("color"), [117, 173, 202, 255])

            veh_yaml = zf.read("city_transport_station_vehicle_page.yaml").decode("utf-8")
            self.assertIn("*CityBusesChangeRoute", veh_yaml)
            self.assertIn("shadow_layout:", veh_yaml)
            route_yaml = zf.read("city_train_transport_station_route_dlg.yaml").decode("utf-8")
            self.assertIn('name: "buff_info_btn"', route_yaml)
            self.assertIn("<<: *color_white", route_yaml)

            proc_yaml = zf.read("city_processing_plant_page.yaml").decode("utf-8")
            self.assertEqual(proc_yaml.count('visible: "no"'), 6)
            for wname in (
                "material_button",
                "material_button_label",
                "material2_button",
                "material2_button_label",
                "label_description",
            ):
                self.assertRegex(proc_yaml, rf'name: "{wname}"\r?\n[ \t]+visible: "no"')
            for anchor in ("material_button", "material_button_label", "material2_button", "material2_button_label"):
                self.assertEqual(
                    len(
                        re.findall(
                            rf"<<:\s*\*{anchor}\r?\n[ \t]+layout_rect:\r?\n[ \t]+x:\s*-2000\r?\n[ \t]+y:\s*-2000\r?\n[ \t]+cx:\s*0\r?\n[ \t]+cy:\s*0",
                            proc_yaml,
                        )
                    ),
                    2,
                    f"Expected phone + tablet off-screen rect for *{anchor}",
                )
            self.assertNotRegex(proc_yaml, r'name: "processing_plant_spinboard"\r?\n[ \t]+visible: "no"')

        p2_zip = self.p2_dir / "client_images_update.city32@2x.zip"
        r2 = adapt_object_images_zip_for_407(p1_zip, p2_zip, baseline_apk=baseline_apk)
        self.assertFalse(r2["patched"])
        self.assertTrue(r2["already_patched"])
        self.assertIn("city_processing_plant_page.yaml", r2["already_patched_members"])
        for lua_name in (
            "industrial_ship_activate_cmd.lua",
            "city_industrial_ship_dlg.lua",
            "ship_waiting_bubble.lua",
            "industrial_buy_resource_dlg.lua",
        ):
            self.assertIn(lua_name, r2["already_patched_members"])
        self.assertEqual(r2["theme_json_files_patched"], 0)
        self.assertEqual(r2["theme_yaml_files_patched"], 0)

    def test_room0_beltway_render_road_links_and_great_lakes_route_contracts(self) -> None:
        objs = self.adp_objs
        raw_objs = self.raw_objs
        h_txt = (self.p1_dir / "city_hierarchy_407.yml").read_text(encoding="utf-8", errors="replace")
        o_txt = (self.p1_dir / "city_options_407.yml").read_text(encoding="utf-8", errors="replace")
        plist, _ = load_textures_plist_with_anchor_presence(self.p1_dir / "textures_2_png.plist")
        cache_dir = self.inputs["asset_cache_icity"]

        # 1. Independently discover all 42 Ring Road / Road Junction / Transport Overpass
        # single-object clickable `building_place` chains from raw rev-83782 `city_items_2.bin`
        # and verify zero companion `*_back` collisions, dual targets, Rule-A levels, and tags.
        ring_places = sorted(
            nm for nm, rm in raw_objs.items()
            if nm.endswith("_place")
            and (
                nm in {"road_junction_place", "transport_overpass_place"}
                or nm.startswith(("beltway_", "bridge_leviathan_", "coral_island_", "tunnel_inlet_"))
            )
            and not re.match(r"^beltway_(?:road|tunnel)\d+_place$", nm)
            and f"{nm[:-6]}_buildsite" in raw_objs
            and f"{nm[:-6]}_buildsite_real" in raw_objs
        )
        self.assertEqual(len(ring_places), 42, f"Expected 42 raw Ring Road places, found {len(ring_places)}")

        m_abp = re.search(r"(?ms)^  auto_build_place:[^\n]*\n(.*?)(?=^  [A-Za-z0-9_]+:|\Z)", h_txt)
        self.assertIsNotNone(m_abp)
        abp_bases = [
            it.split(":", 1)[0]
            for it in re.findall(r'(?m)^\s*-\s*"?([A-Za-z0-9_:]+)"?', m_abp.group(1))
        ]
        abp_counts = defaultdict(int)
        for nm in abp_bases:
            abp_counts[nm] += 1

        m_passive = re.search(r"(?ms)^  passive:\n(.*?)(?=^  [A-Za-z0-9_]+:|\Z)", h_txt)
        self.assertIsNotNone(m_passive)
        passive_items = set(re.findall(r'(?m)^\s*-\s*"?([A-Za-z0-9_]+)"?', m_passive.group(1)))

        hub_stations = {
            "beltway_ring", "beltway_ying_yang", "beltway_solar", "beltway_aquamarine",
            "beltway_gelicon", "beltway_smart", "beltway_novum", "beltway_costalis",
            "beltway_arena", "beltway_geo_quantum",
        }
        ring_issues: list[str] = []
        for pl in ring_places:
            base = pl[:-6]
            bs, bsr = f"{base}_buildsite", f"{base}_buildsite_real"
            bk = "beltway_spiderboat_harbor_project_back" if base == "beltway_spiderboat_harbor" else f"{base}_back"
            po, bso, bsro, bko = objs[pl], objs[bs], objs[bsr], objs[bk]
            if (po.get(59) or [""])[0] != "building_place" or (po.get(46) or [0])[0] != 1:
                ring_issues.append(f"{pl}: sc={po.get(59)} lv={po.get(46)}")
            req75_entries = [item for d in (po.get(75) or ()) if isinstance(d, dict) for item in d.values()]
            if cnf_clauses_of(po) or req75_entries or BUILDING_PLACE_REQUIRE_MODE_KEY in po:
                ring_issues.append(f"{pl}: leftover gate req626={cnf_clauses_of(po)} req75={req75_entries} rm={po.get(BUILDING_PLACE_REQUIRE_MODE_KEY)}")
            if targets_of(po) != [bs, bsr]:
                ring_issues.append(f"{pl}: targets={targets_of(po)}")
            expected_qtags = {base, pl, "building_place"} if base in hub_stations else {pl, "building_place"}
            if qtags_of(po) != expected_qtags:
                ring_issues.append(f"{pl}: qtags={sorted(qtags_of(po))} != {sorted(expected_qtags)}")
            if abp_counts[pl] != 1 or pl in passive_items:
                ring_issues.append(f"{pl}: abp_count={abp_counts[pl]} passive={pl in passive_items}")
            if (bko.get(46) or [0])[0] != DISABLED_PLACE_LEVEL or DISABLED_PLACE_ROOM_ID not in rooms_of(bko):
                ring_issues.append(f"{bk}: not disabled lv={bko.get(46)} rooms={rooms_of(bko)}")
            if abp_counts[bk] != 0 or bk in passive_items or base in qtags_of(bko):
                ring_issues.append(f"{bk}: active in abp={abp_counts[bk]} passive={bk in passive_items} qtags={sorted(qtags_of(bko))}")
            # Both coin & megabuck targets must enforce identical sequential prerequisites + Rule A levels
            bs_cnf, bsr_cnf = cnf_clauses_of(bso), cnf_clauses_of(bsro)
            if bs_cnf != bsr_cnf:
                ring_issues.append(f"{base}: bs/bsr cnf mismatch {bs_cnf} != {bsr_cnf}")
            if base != "road_junction" and not bs_cnf:
                ring_issues.append(f"{base}: missing prerequisite on targets")
            # Authentic 2013–2018 classic coin levels + Rule-A early megabuck caps
            expected_coin_lv = {
                "road_junction": 19,
                "transport_overpass": 23,
                "tunnel_inlet_in": 41,
                "tunnel_inlet_out": 41,
                "bridge_leviathan": 55,
            }.get(base, 31)
            if (bso.get(46) or [0])[0] != expected_coin_lv:
                ring_issues.append(f"{bs}: coin level {bso.get(46)} != {expected_coin_lv}")
            open_lv = 10 if base in {"road_junction", "transport_overpass"} else 31
            want_bsr_lv = open_lv
            if (bsro.get(46) or [0])[0] != want_bsr_lv:
                ring_issues.append(f"{bsr}: Rule-A level {bsro.get(46)} != {want_bsr_lv}")
            for st_nm in (f"{base}_stage1", f"{base}_stage2", f"{base}_stage3", base):
                if st_nm in objs and (objs[st_nm].get(46) or [1])[0] > want_bsr_lv:
                    ring_issues.append(f"{st_nm}: stage level {objs[st_nm].get(46)} > {want_bsr_lv}")
            for tgt_nm in (bs, bsr):
                to = objs[tgt_nm]
                if (to.get(81) or [""])[0] != "buildsite" or not (to.get(82) or [False])[0] or not (to.get(10069) or [False])[0]:
                    ring_issues.append(f"{tgt_nm}: shop flags dept={to.get(81)} avail={to.get(82)} vis={to.get(10069)}")
        self.assertEqual(ring_issues, [], f"Ring Road single-object / Rule-A contract failures: {ring_issues[:10]}")
        self.assertEqual(
            cnf_clauses_of(objs["bridge_leviathan_buildsite"]),
            [["beltway_ring_stage1", "beltway_ring_stage2", "beltway_ring_stage3"]],
        )
        self.assertEqual(
            cnf_clauses_of(objs["beltway_suspension_bridge_entry_buildsite_real"]),
            [["beltway_boomslang_stage1"]],
        )
        hier_sec = h_txt.split("hierarchy:\n", 1)[1].split("\ndrawing:\n", 1)[0]
        hier_children: dict[str, set[str]] = defaultdict(set)
        cur_p = ""
        for ln in hier_sec.splitlines():
            if ln.startswith("  ") and not ln.startswith("    ") and ":" in ln and not ln.lstrip().startswith("#"):
                cur_p = ln.strip().split(":", 1)[0].strip()
            elif cur_p and ln.lstrip().startswith("- "):
                hier_children[cur_p].add(ln.lstrip()[2:].split("#", 1)[0].strip().strip('"').strip("'").split(":", 1)[0].strip())
        self.assertEqual(set(ring_places) & hier_children["auto_creatable_building_place"], set())
        self.assertTrue({"bridge_leviathan_buildsite", "bridge_leviathan_buildsite_real", "bridge_leviathan_stage1"} <= hier_children["terrain_base"])
        self.assertTrue({"bridge_leviathan_buildsite", "bridge_leviathan_buildsite_real"} <= hier_children["city_buildsite_base"])

        # 2. Complex objects, authentic Geoquantum buildsite, and 4.07 _v1 texture contract across all classic beltway objects
        m_co = re.search(r"(?ms)^  complex_objects:\n(.*?)(?=^  [A-Za-z0-9_]+:|^[A-Za-z0-9_]+:|\Z)", h_txt)
        self.assertIsNotNone(m_co)
        co_blocks: dict[str, str] = {}
        cur_k, cur_ls = "", []
        for ln in m_co.group(1).splitlines():
            if ln.startswith("    ") and not ln.startswith("      ") and ":" in ln and not ln.lstrip().startswith("#"):
                if cur_k:
                    co_blocks[cur_k] = "\n".join(cur_ls)
                cur_k, cur_ls = ln.strip().split(":", 1)[0].strip(), [ln]
            elif cur_k:
                cur_ls.append(ln)
        if cur_k:
            co_blocks[cur_k] = "\n".join(cur_ls)

        for nm in ("bridge_leviathan_buildsite", "bridge_leviathan_buildsite_real", "bridge_leviathan_stage1"):
            self.assertIn(nm, co_blocks)
        for nm in ("beltway_geo_quantum_buildsite", "beltway_geo_quantum_buildsite_real"):
            self.assertIn(nm, co_blocks)
            self.assertIn('"beltway_geo_quantum_buildsite_v1_left"', co_blocks[nm])
            self.assertIn('"beltway_geo_quantum_buildsite_v1_right"', co_blocks[nm])
            self.assertIn('"beltway_geo_quantum_buildsite_bg_left"', co_blocks[nm])
            self.assertNotIn("*beltway_geo_quantum_place", co_blocks[nm])

        m_ci = re.search(r"(?ms)^  custom_images:\n(.*?)(?=^  [A-Za-z0-9_]+:|\Z)", h_txt)
        ci_map = dict(re.findall(r'(?m)^    ([A-Za-z0-9_]+):\s*"([^"]+)"', m_ci.group(1))) if m_ci else {}
        disabled_set = {
            n for n, dm in objs.items()
            if (dm.get(46) or [0])[0] == DISABLED_PLACE_LEVEL or DISABLED_PLACE_ROOM_ID in rooms_of(dm)
        }
        abstract_templates = {
            "beltway_road", "beltway_road_buildsite", "beltway_road20_buildsite", "beltway_road20_buildsite_template",
            "beltway_template", "beltway_template_back", "beltway_three_template", "beltway_tunnel_buildsite",
            "beltway_two_template", "beltway_uw_tunnel", "beltway_hor_tunnel2_fake", "beltway_uw_tunnel1_fake",
        }
        beltway_tex_failures: list[tuple[str, str]] = []
        for nm, dm in sorted(objs.items()):
            if (
                not any(nm.startswith(p) for p in ("beltway_", "bridge_leviathan", "tunnel_inlet_", "coral_island_"))
                or "_project_" in nm or nm in disabled_set or nm in abstract_templates
                or nm.endswith("_resource")
                or (dm.get(59) or [""])[0] in {"", "resource", "materials", "project_token", "city_object_base"}
            ):
                continue
            if nm in co_blocks:
                for tex in re.findall(r'stage_textures:\s*\n\s*-\s*"([^"]+)"', co_blocks[nm]):
                    if tex != "no_img" and (
                        tex not in plist
                        or not ((cache_dir / f"{tex}.png").is_file() or (cache_dir / f"{tex}.sqf").is_file())
                    ):
                        beltway_tex_failures.append((nm, tex))
            else:
                flat = f"{ci_map.get(nm, nm)}_v1"
                if flat not in plist or not (
                    (cache_dir / f"{flat}.png").is_file() or (cache_dir / f"{flat}.sqf").is_file()
                ):
                    beltway_tex_failures.append((nm, flat))
        self.assertEqual(beltway_tex_failures, [], f"Classic beltway 4.07 texture contract failures: {beltway_tex_failures[:10]}")

        # 3. road_links cloned cleanly without duplicate YAML anchors
        m_rl = re.search(r"(?ms)^  road_links:\n(.*?)(?=^  [A-Za-z0-9_]+:|\Z)", h_txt)
        self.assertIsNotNone(m_rl)
        rl_sec = m_rl.group(1)
        rl_keys = set(re.findall(r"(?m)^    ([A-Za-z0-9_]+):", rl_sec))
        rl_anchors = re.findall(r"&([A-Za-z0-9_]+)", rl_sec)
        self.assertEqual(len(rl_anchors), len(set(rl_anchors)), "Duplicate YAML anchors in drawing.road_links")
        self.assertTrue({"bridge_leviathan_buildsite", "bridge_leviathan_buildsite_real", "bridge_leviathan_stage1"} <= rl_keys)
        for hub in ("geo_quantum", "gelicon", "novum", "solar", "costalis", "smart", "arena"):
            self.assertTrue({f"beltway_{hub}_stage{s}" for s in (1, 2, 3)} <= rl_keys, hub)

        # 4. Great Lakes beltway_ring_geo_quantum chain continuity, Room-0 pre-built Ring Road invariants, and fake_segments purity
        rr_sec = o_txt.split("railroad:\n", 1)[1].split('\n  "1":', 1)[0]
        r0_map_sec = rr_sec.split("\n    map:\n", 1)[1]
        tpl_sec = o_txt.split("\nrailroad:\n", 1)[0]
        tpl_info: dict[str, tuple[str | None, str | None]] = {}
        for m_t in re.finditer(r'(?m)^  - &([A-Za-z0-9_]+)\r?\n((?:^    .*\r?\n|^#.*\r?\n)*)', tpl_sec):
            clean_t = "\n".join(l for l in m_t.group(2).splitlines() if not l.lstrip().startswith("#"))
            mc = re.search(r'(?m)^    class:\s*"?([^"\s#]+)"?', clean_t)
            mt = re.search(r'(?m)^    type:\s*"?([^"\s#]+)"?', clean_t)
            tpl_info[m_t.group(1)] = (mc.group(1) if mc else None, mt.group(1) if mt else None)

        gq_nodes: dict[tuple[int, int], dict[str, Any]] = {}
        prebuilt_bw_tiles: list[tuple[tuple[int, int] | None, str | None]] = []
        prebuilt_bw_buildings = 0
        prebuilt_bw_issues: list[str] = []
        active_r0_blocks: list[str] = []
        cur_blk: list[str] = []
        for ln in r0_map_sec.splitlines():
            s = ln.lstrip()
            if not s or s.startswith("#"):
                continue
            if re.match(r"^      -\s+", ln):
                if cur_blk:
                    active_r0_blocks.append("\n".join(cur_blk))
                cur_blk = [ln]
            elif cur_blk and (len(ln) - len(s)) >= 8:
                cur_blk.append(ln)
            else:
                if cur_blk:
                    active_r0_blocks.append("\n".join(cur_blk))
                    cur_blk = []
        if cur_blk:
            active_r0_blocks.append("\n".join(cur_blk))

        # Independently derive expected Room-0 Ring Road non-building tile positions from
        # read-only snapshot + all 20 restored 2018 Ring Road ground/tunnel sections (excluding
        # the 5 map.train Inlet tunnel4 tiles, verified separately below).
        raw_opts_txt = self.inputs["raw_opts"].read_text(encoding="utf-8", errors="replace")
        raw_r0_map = raw_opts_txt.split("railroad:\n", 1)[1].split('\n  "1":', 1)[0].split("\n    map:\n", 1)[1]
        raw_tpl_sec = raw_opts_txt.split("\nrailroad:\n", 1)[0]
        raw_tpl_cls: dict[str, str] = {}
        for m_rt in re.finditer(r'(?m)^  - &([A-Za-z0-9_]+)\r?\n((?:^    .*\r?\n|^#.*\r?\n)*)', raw_tpl_sec):
            c_rt = "\n".join(l for l in m_rt.group(2).splitlines() if not l.lstrip().startswith("#"))
            mc_rt = re.search(r'(?m)^    class:\s*"?([^"\s#]+)"?', c_rt)
            if mc_rt:
                raw_tpl_cls[m_rt.group(1)] = mc_rt.group(1)
        expected_bw_positions: set[tuple[int, int]] = (
            # road1..3, road7..8 (original 5 restored sections)
            {(-105, y) for y in (*range(18, 26), *range(55, 60))}
            | {(-87, 2), *((x, 2) for x in range(-69, -64))}
            | {(x, 176) for x in range(39, 44)}
            | {(x, 215) for x in range(16, 24)}
            # road4..6, road9..14, tunnel1..3, tunnel5..6 (14 map sections + synthesized (9,177) & (-27,164))
            | {(-74, 119), (-73, 120), (-72, 120), (-72, 121), (-71, 122), (-70, 122), (-70, 123)}
            | {(x, 177) for x in range(2, 11)}
            | {(-23, 168), (-23, 167), (-24, 167), (-25, 166), (-25, 165), (-26, 165), (-27, 164)}
            | {(134, 116), (135, 115), (136, 114), (137, 113), (138, 112)}
            | {(x, 90) for x in range(160, 168)}
            | {(210, 68), (210, 67), (210, 66)}
            | {(210, y) for y in range(31, 39)}
            | {(206, 2), (205, 2), (204, 1), (204, 0), (203, 0), (202, -1), (202, -2)}
            | {(-55, y) for y in range(-34, -26)}
            | {(188 - k, -17 - k) for k in range(9)}
            | {(148, -44), (146, -44), (145, -44), (144, -44)}
            | {(110, -44), (108, -44), (107, -44), (106, -44)}
            | {(-10, -105), (-8, -107), (-7, -108), (-6, -109), (-4, -111), (-3, -112)}
            | {(-41, -74), (-40, -75), (-38, -77), (-37, -78), (-36, -79), (-34, -81)}
        )
        raw_cur: list[str] = []
        raw_blocks: list[str] = []
        for ln in raw_r0_map.splitlines():
            s = ln.lstrip()
            if not s or s.startswith("#"):
                continue
            if re.match(r"^      -\s+", ln):
                if raw_cur:
                    raw_blocks.append("\n".join(raw_cur))
                raw_cur = [ln]
            elif raw_cur and (len(ln) - len(s)) >= 8:
                raw_cur.append(ln)
            else:
                if raw_cur:
                    raw_blocks.append("\n".join(raw_cur))
                    raw_cur = []
        if raw_cur:
            raw_blocks.append("\n".join(raw_cur))
        for rblk in raw_blocks:
            if re.search(r'(?m)^(?:      - |        )type:\s*"?building"?', rblk):
                continue
            mtpl = re.search(r"<<:\s*\*([A-Za-z0-9_]+)", rblk)
            mcls = re.search(r'(?m)^(?:      - |        )class:\s*"?([^"\s#]+)"?', rblk)
            rcls = mcls.group(1) if mcls else (raw_tpl_cls.get(mtpl.group(1), "") if mtpl else "")
            if rcls.startswith("beltway_"):
                pm = re.search(r"(?m)^        pos:\s*\[(-?\d+),\s*(-?\d+)\]", rblk)
                if pm:
                    expected_bw_positions.add((int(pm.group(1)), int(pm.group(2))))

        for blk in active_r0_blocks:
            pm = re.search(r"(?m)^        pos:\s*\[(-?\d+),\s*(-?\d+)\]", blk)
            xy = (int(pm.group(1)), int(pm.group(2))) if pm else None
            mtpl = re.search(r"<<:\s*\*([A-Za-z0-9_]+)", blk)
            mcls = re.search(r'(?m)^(?:      - |        )class:\s*"?([^"\s#]+)"?', blk)
            mtyp = re.search(r'(?m)^(?:      - |        )type:\s*"?([^"\s#]+)"?', blk)
            mrq = re.search(r'(?m)^        require:\s*"?([^"\s#]+)"?', blk)
            t_cls, t_typ = tpl_info.get(mtpl.group(1), (None, None)) if mtpl else (None, None)
            e_cls = mcls.group(1) if mcls else t_cls
            e_typ = mtyp.group(1) if mtyp else t_typ
            is_bw_road = bool(e_cls and e_cls.startswith("beltway_"))
            is_bw_bld = e_typ == "building" and "beltway_" in blk
            if "beltway_ring_geo_quantum" in blk and xy is not None:
                pr = re.search(r"(?m)^        prev_pos:\s*\[(-?\d+),\s*(-?\d+)\]", blk)
                nx = re.search(r"(?m)^        next_pos:\s*\[(-?\d+),\s*(-?\d+)\]", blk)
                gq_nodes[xy] = {
                    "prev": (int(pr.group(1)), int(pr.group(2))) if pr else None,
                    "next": (int(nx.group(1)), int(nx.group(2))) if nx else None,
                    "req": mrq.group(1) if mrq else None,
                    "type": e_typ,
                }
            if is_bw_bld:
                prebuilt_bw_buildings += 1
                continue
            if not is_bw_road:
                continue
            prebuilt_bw_tiles.append((xy, e_cls))
            if e_typ != "fake":
                prebuilt_bw_issues.append(f"{xy}: expected type=fake, got {e_typ!r} ({e_cls})")
            if mrq is not None:
                prebuilt_bw_issues.append(f"{xy}: leftover require={mrq.group(1)!r} ({e_cls})")
            if not e_cls or e_cls not in objs:
                prebuilt_bw_issues.append(f"{xy}: class {e_cls!r} missing from city_items_2_407.bin")
            elif (objs[e_cls].get(10405) or [False])[0] is not True:
                prebuilt_bw_issues.append(f"{xy}: class {e_cls!r} lacks railroad_complete (10405=True)")

        self.assertGreaterEqual(prebuilt_bw_buildings, 36)
        self.assertEqual(len(prebuilt_bw_tiles), len(expected_bw_positions), "Duplicate Room-0 Ring Road tile coordinates")
        self.assertEqual({xy for xy, _ in prebuilt_bw_tiles}, expected_bw_positions)
        self.assertEqual(prebuilt_bw_issues, [], f"Pre-built Room-0 Ring Road issues: {prebuilt_bw_issues[:10]}")
        self.assertEqual(tpl_info.get("beltway_vert_tunnel8_template"), ("beltway_vert_tunnel4", "fake"))
        self.assertEqual(tpl_info.get("beltway_vert_tunnel9_template"), ("beltway_vert_tunnel5", "fake"))

        # Verify bidirectional continuity across all 15 newly restored Ring Road ground & tunnel chains
        # (including Hoover Bridge at (-22, 169) and the shared map.train Inlet tunnel4 tiles).
        r0_train_sec = rr_sec.split("\n    map:\n", 1)[0]
        bw_graph: dict[tuple[int, int], set[tuple[int, int]]] = {}
        for sec in (r0_map_sec, r0_train_sec):
            for m_nb in re.finditer(r'(?ms)^      - [^\n]+\n.*?(?=^      - |^ {0,4}[\w\x22\x27]|\Z)', sec):
                nb_blk = m_nb.group(0)
                nb_pm = re.search(r"(?m)^        pos:\s*\[(-?\d+),\s*(-?\d+)\]", nb_blk)
                if not nb_pm:
                    continue
                nb_xy = (int(nb_pm.group(1)), int(nb_pm.group(2)))
                nbrs = bw_graph.setdefault(nb_xy, set())
                for fld in ("prev_pos", "next_pos", "third_pos"):
                    m_lk = re.search(rf"(?m)^        {fld}:\s*\[(-?\d+),\s*(-?\d+)\]", nb_blk)
                    if m_lk:
                        nbrs.add((int(m_lk.group(1)), int(m_lk.group(2))))
                for m_lk in re.finditer(r"(?m)^          - \[(-?\d+),\s*(-?\d+)\]", nb_blk):
                    nbrs.add((int(m_lk.group(1)), int(m_lk.group(2))))
        restored_chains = [
            [(-74, 118), (-74, 119), (-73, 120), (-72, 120), (-72, 121), (-71, 122), (-70, 122), (-70, 123), (-60, 130)],
            [(18, 172), *((x, 177) for x in range(10, 1, -1)), (-22, 169), (-23, 168), (-23, 167), (-24, 167), (-25, 166), (-25, 165), (-26, 165), (-27, 164), (-27, 163)],
            [(127, 121), (134, 116), (135, 115), (136, 114), (137, 113), (138, 112), (139, 111)],
            [(151, 98), *((x, 90) for x in range(160, 169))],
            [(209, 73), (210, 68), (210, 67), (210, 66), (206, 47), *((210, y) for y in range(38, 29, -1))],
            [(206, 3), (206, 2), (205, 2), (204, 1), (204, 0), (203, 0), (202, -1), (202, -2), (201, -2)],
            [(-57, -18), *((-55, y) for y in range(-27, -36, -1))],
            [(192, -13), *((188 - k, -17 - k) for k in range(9)), (172, -31)],
            [(149, -44), (148, -44), (146, -44), (145, -44), (144, -44), (135, -47)],
            [(111, -44), (110, -44), (108, -44), (107, -44), (106, -44), (96, -47)],
            [(83, -70), (83, -71), (83, -72), (83, -74), (83, -75), (83, -76), (83, -78)],
            [(-15, -100), (-10, -105), (-8, -107), (-7, -108), (-6, -109), (-4, -111), (-3, -112), (-2, -113)],
            [(-47, -71), (-41, -74), (-40, -75), (-38, -77), (-37, -78), (-36, -79), (-34, -81), (-33, -82), (-30, -88)],
        ]
        for chain in restored_chains:
            for a, b in zip(chain, chain[1:]):
                self.assertIn(b, bw_graph.get(a, set()), f"Missing Ring Road link {a} -> {b}")
                self.assertIn(a, bw_graph.get(b, set()), f"Missing Ring Road link {b} -> {a}")
        for y_inlet in (-71, -72, -74, -75, -76):
            self.assertRegex(
                r0_train_sec,
                rf"pos: \[83, {y_inlet}\][\s\S]{{0,180}}require: \"tunnel_inlet_out\"",
                f"Missing tunnel_inlet_out gate on restored Inlet tunnel tile (83, {y_inlet})",
            )

        expected_chain = [(23, 191), (25, 216), *((x, 215) for x in range(23, -6, -1)), (-20, 206)]
        for i, xy in enumerate(expected_chain):
            self.assertIn(xy, gq_nodes, f"Missing beltway_ring_geo_quantum tile {xy}")
            if i > 0:
                self.assertEqual(gq_nodes[xy]["prev"], expected_chain[i - 1], f"Broken prev_pos at {xy}")
            if i + 1 < len(expected_chain):
                self.assertEqual(gq_nodes[xy]["next"], expected_chain[i + 1], f"Broken next_pos at {xy}")
            if xy != (23, 191) and xy != (-20, 206):
                self.assertEqual(gq_nodes[xy]["type"], "fake", f"Expected pre-built fake tile at {xy}")
                self.assertIsNone(gq_nodes[xy]["req"], f"Unexpected require at {xy}")

        # Shared Business Island Inlet tunnel in map.train keeps its tunnel_inlet_out gate
        self.assertIn('require: "tunnel_inlet_out"\n        tags: [undersea_tunnel_quest, beltway_aquamarine_arena]', r0_train_sec)

        roads_r0 = o_txt.split("roads:\n", 1)[1].split('\n  "1":', 1)[0]
        leftover_beltway_proj = [
            ln.strip() for ln in roads_r0.splitlines()
            if "_project_" in ln and not ln.lstrip().startswith("#") and any(k in ln for k in ("beltway_", "leviathan"))
        ]
        self.assertEqual(leftover_beltway_proj, [], f"Active _project_ requires left in Room-0 roads: {leftover_beltway_proj[:10]}")
        # Spaceport spur (`(-37, 157..163)` & `(-37, 167..170)`) must require auto-placed `road_spaceport_place`,
        # never pre-built railroad fake `beltway_crossing2_free`.
        self.assertNotIn('"beltway_crossing2_free"', roads_r0)
        self.assertEqual(roads_r0.count('- "road_spaceport_place"'), 7)
        self.assertIn("road_spaceport_place", objs)

    def test_room0_prebuilt_pipeline_stage3_matches_readonly_options_and_assets(self) -> None:
        from megapolis_local_service.repository import CityRepository

        # Independently parse read-only rev-83782 `city_options.yml` (`pipe_template*` + `railroad -> "0" -> map` `tags: ["pipeline"]`)
        raw_opts = self.inputs["raw_opts"].read_text(encoding="utf-8", errors="replace")
        tpl_sec = raw_opts.split("railroad_templates:\n", 1)[1].split("\nrailroad:\n", 1)[0]
        tpl_class: dict[str, str] = {}
        cur_anchor: str | None = None
        for ln in tpl_sec.splitlines():
            ma = re.match(r"^\s*-\s*&(pipe_template\d+)\b", ln)
            if ma:
                cur_anchor = ma.group(1)
            elif re.match(r"^\s*-\s*&", ln):
                cur_anchor = None
            elif cur_anchor:
                mc = re.match(r'^\s*class:\s*"([^"]+)"', ln)
                if mc:
                    tpl_class[cur_anchor] = mc.group(1)
        self.assertGreaterEqual(len(tpl_class), 10)

        rr_r0 = raw_opts.split("railroad:\n", 1)[1].split('\n  "1":', 1)[0]
        expected_tiles: list[tuple[int, int, str]] = []
        for m in re.finditer(r'(?ms)^      - [^\n]+\n.*?(?=^      - |^ {0,4}[\w"\']|\Z)', rr_r0):
            blk = m.group(0)
            if not re.search(r'\btags:\s*\[\s*"?pipeline"?\s*\]', blk):
                continue
            pm = re.search(r"(?m)^        pos:\s*\[(-?\d+),\s*(-?\d+)\]", blk)
            self.assertIsNotNone(pm, f"Pipeline node missing pos: {blk!r}")
            mt = re.search(r"<<:\s*\*(pipe_template\d+)", blk)
            mc = re.search(r'class:\s*"([^"]+)"', blk)
            raw_cls = tpl_class[mt.group(1)] if mt else (mc.group(1) if mc else "")
            self.assertTrue(raw_cls.endswith("_buildsite"), f"Unexpected raw pipeline class {raw_cls!r}")
            expected_tiles.append((int(pm.group(1)), int(pm.group(2)), re.sub(r"_buildsite$", "_stage3", raw_cls)))

        self.assertEqual(len(expected_tiles), 81)
        self.assertEqual(len({(x, y) for x, y, _ in expected_tiles}), 81)
        self.assertEqual(list(CityRepository._ROOM0_PREBUILT_PIPELINE_STAGE3_TILES), expected_tiles)

        # Verify every stage3 class exists in adapted ABBA2 with 36/h throughput, stage1..3 qtags, no further produce, and plist + cached PNG
        plist, _ = load_textures_plist_with_anchor_presence(self.p1_dir / "textures_2_png.plist")
        cache_dir = self.inputs["asset_cache_icity"]
        for s3_cls in sorted({c for _, _, c in expected_tiles}):
            dm = self.adp_objs.get(s3_cls)
            self.assertIsNotNone(dm, f"Missing {s3_cls} in adapted city_items_2_407.bin")
            self.assertEqual((dm.get(59) or [None])[0], "pipe_buildsite_base")
            self.assertEqual((dm.get(11281) or [None])[0], "0.010009765625")
            self.assertIsNone((dm.get(69) or [None])[0])
            qtags = set((dm.get(72) or [{}])[0].get(73, []))
            self.assertTrue({"pipe_stage1", "pipe_stage2", "pipe_stage3"} <= qtags, f"{s3_cls} missing stage qtags: {qtags}")
            tex = f"{s3_cls}_v1"
            self.assertIn(tex, plist, f"Missing {tex} in textures_2_png.plist")
            self.assertTrue((cache_dir / f"{tex}.png").is_file(), f"Missing {tex}.png in asset cache")

    def test_room0_prebuilt_new_airport_planes_match_readonly_snapshot_and_assets(self) -> None:
        from megapolis_local_service.repository import CityRepository

        # Independently derive all Room-0 New Airport plane slots from adapted ABBA2.
        expected_slots: list[tuple[str, int, int, str, int]] = []
        for name, d in self.adp_objs.items():
            if (d.get(59) or [None])[0] != "airport_transport_place_base" or name.endswith("_template"):
                continue
            self.assertTrue(name.endswith("_place"), f"Unexpected place name: {name}")
            base = name[:-6]
            px = int((d.get(65) or [None])[0])
            py = int((d.get(66) or [None])[0])
            req_groups = (d.get(626) or [{}])[0].get(627, [])
            self.assertEqual(len(req_groups), 1, f"{name} unexpected key 626 groups: {req_groups}")
            req_names = list(req_groups[0].get(629, []))
            self.assertTrue(req_names, f"{name} missing key 626 terminal requirements")
            parsed_terms = []
            for rn in req_names:
                mt = re.fullmatch(r"(big_airport|cargo_terminal(?:_second|_third)?)_stage([1-4])", rn)
                self.assertIsNotNone(mt, f"{name} unexpected terminal req {rn!r}")
                parsed_terms.append((mt.group(1), int(mt.group(2))))
            term_prefixes = {t for t, _ in parsed_terms}
            self.assertEqual(len(term_prefixes), 1, f"{name} spans multiple terminals: {parsed_terms}")
            term_prefix = next(iter(term_prefixes))
            min_stage = min(st for _, st in parsed_terms)
            expected_slots.append((base, px, py, term_prefix, min_stage))

            # Buildsite must require runway + family's minimum terminal stage (2 for business_jet, 1 otherwise).
            bs = self.adp_objs[f"{base}_buildsite"]
            bs_reqs = {
                item
                for grp in (bs.get(626) or [{}])[0].get(627, [])
                for item in grp.get(629, [])
            }
            min_bs_stage = 2 if base.startswith("business_jet") else 1
            self.assertIn("big_airport_runway_stage1", bs_reqs, f"{base}_buildsite missing runway req")
            self.assertIn(f"{term_prefix}_stage{min_bs_stage}", bs_reqs, f"{base}_buildsite missing terminal req")
            if min_bs_stage > 1:
                self.assertNotIn(f"{term_prefix}_stage{min_bs_stage - 1}", bs_reqs)

        self.assertEqual(len(expected_slots), 34)
        self.assertEqual(len({(x, y) for _, x, y, _, _ in expected_slots}), 34)
        self.assertEqual(
            set(CityRepository._ROOM0_NEW_AIRPORT_PLANE_SLOTS),
            set(expected_slots),
        )
        self.assertEqual(len(CityRepository._ROOM0_NEW_AIRPORT_PLANE_SLOTS), 34)

        # Every stage5 plane must match coords, have zero build/pop/exp side effects,
        # carry cumulative qtags, and have a complex_objects entry + cached SQA\x01 3D model.
        hier_text = (self.p1_dir / "city_hierarchy_407.yml").read_text(encoding="utf-8", errors="replace")
        co_text = hier_text.split("complex_objects:", 1)[1]
        cache_dir = self.inputs["asset_cache_icity"]
        models_checked: set[str] = set()
        for base, px, py, _, _ in expected_slots:
            s5_name = f"{base}_stage5"
            dm = self.adp_objs.get(s5_name)
            self.assertIsNotNone(dm, f"Missing {s5_name} in adapted city_items_2_407.bin")
            self.assertEqual((dm.get(59) or [None])[0], "airport_transport_factory_base")
            self.assertEqual((int(dm[65][0]), int(dm[66][0])), (px, py))
            self.assertEqual(int((dm.get(70) or [0])[0]), 0)
            self.assertIsNone((dm.get(69) or [None])[0], f"{s5_name} must be terminal stage")
            self.assertFalse((dm.get(53) or [{}])[0], f"{s5_name} must have no upgrade materials")
            for k_side in (5, 31, 54, 64):
                self.assertEqual(int((dm.get(k_side) or [0])[0]), 0, f"{s5_name} key {k_side} non-zero")
            fam = re.sub(r"\d+$", "", base)
            qtags = set((dm.get(72) or [{}])[0].get(73, []))
            expected_qtags = {f"{fam}_buildsite", *(f"{fam}_stage{s}" for s in range(1, 6))}
            self.assertTrue(expected_qtags <= qtags, f"{s5_name} missing cumulative qtags: {expected_qtags - qtags}")

            m_co = re.search(rf"^    {re.escape(s5_name)}:\s*\r?\n((?:      .*(?:\r?\n|$))*)", co_text, re.M)
            self.assertIsNotNone(m_co, f"{s5_name} missing from city_hierarchy_407.yml complex_objects")
            m_3d = re.search(r'3d_model:\s*"([^"#]+)', m_co.group(1))
            self.assertIsNotNone(m_3d, f"{s5_name} missing 3d_model in complex_objects")
            model_name = m_3d.group(1)
            if model_name not in models_checked:
                model_path = cache_dir / "etc" / f"{model_name}.nqm"
                self.assertTrue(model_path.is_file(), f"Missing etc/{model_name}.nqm in asset cache")
                self.assertEqual(model_path.read_bytes()[:4], b"SQA\x01", f"{model_name}.nqm not SQA\\x01")
                models_checked.add(model_name)
        self.assertEqual(len(models_checked), 5)

    def test_new_airport_transportation_contracts_remapped_and_exported_from_snapshot(self) -> None:
        raw_tc = {
            name: d
            for name, d in self.raw_objs.items()
            if (d.get(59) or [None])[0] == "transportation_contract_base"
        }
        self.assertEqual(len(raw_tc), 42)
        cat_objs = extract_catalog_from_abba2(self.p1_dir / "city_items_2_407.bin", adapted_407=True)
        cat_path = self.p1_dir / "airport_contract_catalog.json"
        cat_path.write_text(json.dumps({"objects": cat_objs}), encoding="utf-8")
        reg = CatalogRegistry(legacy_catalog_path=cat_path)

        pax_count = 0
        cargo_count = 0
        for name, raw_d in sorted(raw_tc.items()):
            adp_d = self.adp_objs[name]
            for old_k in (11191, 11192, 11193, 11194, 11197):
                self.assertNotIn(old_k, adp_d, f"{name} still has unmapped key {old_k}")
            raw_mode = raw_d[11191][0]
            self.assertEqual(adp_d[11201], [raw_mode])
            self.assertEqual(adp_d[11202], raw_d[11192])
            self.assertEqual(adp_d[11203], raw_d[11193])
            self.assertEqual(adp_d[11207], raw_d[11197])
            self.assertNotIn("military_branch", cat_objs[name])

            spec = reg.contract_spec(name)
            self.assertEqual(spec["transport_contract_type"], raw_mode)
            self.assertEqual(spec["contract_transport_type"], raw_d[11197][0])
            if raw_mode == "transportation_passengers":
                pax_count += 1
                self.assertGreater(spec["max_stops"], 0)
                self.assertEqual(spec["max_stops"], raw_d[11192][0])
                self.assertGreater(spec["pick_passengers_coins"], 0, f"{name} missing pick_passengers coins")
                self.assertGreater(spec["consume_resources"].get("trains_passengers", 0), 0)
            else:
                self.assertEqual(raw_mode, "transportation_resources")
                cargo_count += 1
                expected_res = list(raw_d[11194][0][11195])
                self.assertEqual(adp_d[11204][0][11205], expected_res)
                self.assertEqual(spec["resource_capacity"], raw_d[11193][0])
                self.assertEqual(spec["transport_resources"], expected_res)
                self.assertGreater(spec["reward_coins"], 0)

        self.assertEqual((pax_count, cargo_count), (21, 21))
        # Collision guard: mega_collector (11201/11203) and military_base_object_base (11207) preserved
        for name, raw_d in self.raw_objs.items():
            sc = (raw_d.get(59) or [None])[0]
            if sc == "mega_collector" and 11201 in raw_d:
                self.assertEqual(self.adp_objs[name][11201], raw_d[11201])
            elif sc == "military_base_object_base" and 11207 in raw_d:
                self.assertEqual(self.adp_objs[name][11207], raw_d[11207])
                if raw_d[11207][0]:
                    self.assertEqual(cat_objs[name]["military_branch"], raw_d[11207][0])

    def test_commercial_and_house_native_hierarchy_classification_from_snapshot(self) -> None:
        h_path = self.p1_dir / "city_hierarchy_407.yml"
        cat_objs = extract_catalog_from_abba2(self.p1_dir / "city_items_2_407.bin", adapted_407=True)
        cat_path = self.p1_dir / "commercial_class_catalog.json"
        cat_path.write_text(json.dumps({"objects": cat_objs}), encoding="utf-8")
        reg = CatalogRegistry(legacy_catalog_path=cat_path, city_hierarchy_path=h_path)

        # Independently parse `hierarchy:` using 4.07 build 22480 precedence (0x019767b0 / 0x01977828).
        h_text = h_path.read_text(encoding="utf-8-sig")
        h_sec = re.search(r"^hierarchy:[ \t]*(?:#[^\n]*)?\n(.*?)(?=^[^\s#]|\Z)", h_text, re.M | re.S)
        self.assertIsNotNone(h_sec)
        h_map: dict[str, tuple[int, str]] = {}
        cur_cls = ""
        for line in h_sec.group(1).splitlines():
            mh = re.match(r"^  ([\w.-]+):", line)
            if mh:
                cur_cls = mh.group(1)
                continue
            me = re.fullmatch(
                r"""[ \t]+-[ \t]+(?P<q>["']?)(?P<n>[\w.-]+)[ \t]*(?::[ \t]*(?P<b>\d+)[ \t]*)?(?P=q)[ \t]*(?:#.*)?""",
                line,
            )
            if cur_cls and me:
                b = int(me.group("b") or 0)
                n = me.group("n")
                if h_map.get(n, (-1, ""))[0] < b <= 22480:
                    h_map[n] = (b, cur_cls)

        native_leisure_rtti = {
            "leisure_base",
            "leisure_buildsite_base",
            "leisure_buildsite_base_give_profit_immediately",
            "competition_leisure",
            "global_room_object_info",
            "new_year_leisure",
            "lost_island_leisure",
            "shop_department_leisure_base",
        }
        expected_leisure: set[str] = set()
        for tname, info in cat_objs.items():
            sc = str(info.get("superclass") or "")
            d = h_map.get(tname, (-1, ""))
            p = h_map.get(sc, (-1, ""))
            resolved = (p if p[0] > d[0] else d)[1] or sc
            if (
                resolved in native_leisure_rtti
                and int(info.get("extra_coins") or 0) > 0
                and int(info.get("abandoned_length") or 0) > 0
                and not any(info.get(k) for k in ("materials", "consumes", "contracts", "produce"))
            ):
                expected_leisure.add(tname)

        actual_leisure = {tname for tname in cat_objs if reg.is_leisure(tname)}
        self.assertEqual(actual_leisure, expected_leisure)
        self.assertGreater(len(expected_leisure), 9000)

        # Audited representative commercial stages must all be collectible.
        for name in (
            "bank_of_america",
            "taj_mahal_new_art",
            "ny2017_tree1",
            "boat_station_stage2",
            "gambling_phoenix_concert_hall_stage4",
            "gambling_game_center_drive_stage4",
            "gambling_shopping_center_cherry_stage4",
            "beyond_river_station_stage2",
            "alexander_nevsky_cathedral_real",
            "chrismas_liner_stage3",
            "liner_bon_voyage_stage2",
            "buche_flago_apts",
            "university_of_railway",
        ):
            self.assertTrue(reg.is_leisure(name), f"Audited commercial stage missed: {name}")

        # Audited exclusions (zero-coin services, project finals, intermediate stages, materials-without-produce) stay False.
        for name in (
            "hospital",
            "fire_station",
            "police_department",
            "oncologic_center",
            "absolute_world_stage14",
            "christmas_tree_stage3",
            "am_steinhof_church_chest_action",
            "abbey_of_cluny",
            "traffic_management",
            "chrismas_liner_stage2",
            "academy_mechanical_stage1",
            "house_of_fashion",
            "marina_stadium_stage1",
            "mbl_headquarters_stage1",
            "mbl_headquarters_reb_stage1",
            "speed_boat_repair_stage1",
        ):
            self.assertFalse(reg.is_leisure(name), f"Excluded stage falsely classified as leisure: {name}")

        # Audited residential stages remain houses and non-leisure.
        for name in ("beltway_aquapolis_stage2", "italian_villa_new2_real", "villa_be", "apartments_honeycomb_stage1"):
            self.assertTrue(reg.is_house(name), f"Audited house missed: {name}")
            self.assertFalse(reg.is_leisure(name), f"House misclassified as leisure: {name}")

    def test_room0_classic_2018_pricing_and_levels_from_snapshot(self) -> None:
        raw_objs = self.raw_objs
        adp_objs = self.adp_objs
        cat_objs = extract_catalog_from_abba2(self.p1_dir / "city_items_2_407.bin", adapted_407=True)

        # 1. Independently confirm raw rev-83782 contains Megapolis-2.0 exponential distortions
        # and adapted bin + exported catalog both restore 2013–2018 Wiki values.
        verified_anchors = [
            # (buildsite, finished, raw_lv, raw_coins, want_lv, want_coins, want_fin_exp)
            ("bridge_red_gate_buildsite", "bridge_red_gate", 92, 10_145_100, 24, 41_000, 300),
            ("egeon_bridge_buildsite", "egeon_bridge_stage1", 84, 6_447_400, 55, 430_000, 3_500),
            ("crossing_taipan_buildsite", "crossing_taipan_stage1", 80, 5_139_800, 55, 280_000, 2_000),
            ("forth_bridge_buildsite", "forth_bridge", 68, 2_603_900, 24, 36_000, 400),
            ("railway_junction_buildsite", "railway_junction_stage1", 66, 2_324_900, 24, 31_000, 300),
            ("hudson_bridge_buildsite", "hudson_bridge", 55, 939_000, 24, 31_000, 400),
            ("bridge_gustave_flaubert_buildsite", "bridge_gustave_flaubert", 51, 596_800, 24, 26_000, 200),
            ("longbow_bridge_buildsite", "longbow_bridge", 22, 35_200, 24, 5_000, 300),
            ("train_royal_station_buildsite", "train_royal_station_stage4", 59, 1_477_500, 24, 778_000, 1_500),
            ("railroad_tunnel1_buildsite", "railroad_tunnel1", 1, 133_800, 24, 36_000, 500),
            ("railroad_tunnel3_buildsite", "railroad_tunnel3", 1, 85_600, 24, 10_000, 100),
            ("underwater_rail_tunnel_in_buildsite", "underwater_rail_tunnel_in", 1, 209_100, 24, 32_000, 1_500),
            ("underwater_rail_tunnel_out_buildsite", "underwater_rail_tunnel_out", 1, 261_400, 24, 32_000, 1_500),
            ("beltway_cobra_buildsite", "beltway_cobra_stage1", 78, 4_589_100, 31, 30_000, 700),
            ("beltway_poloz_buildsite", "beltway_poloz_stage1", 70, 2_916_400, 31, 30_000, 700),
            ("beltway_entry_harbor_buildsite", "beltway_entry_harbor_stage1", 64, 3_043_900, 31, 10_000, 250),
            ("tunnel_inlet_in_buildsite", "tunnel_inlet_in", 37, 510_600, 41, 50_000, 2_600),
            ("bridge_leviathan_buildsite", "bridge_leviathan_stage1", 28, 61_900, 55, 535_000, 4_000),
            ("noahs_ark_buildsite", "noahs_ark_stage2", 94, 12_726_000, 78, 3_400_000, 2_200),
            ("bus_station_buildsite", "bus_station_stage3", 32, 86_900, 10, 120_000, 350),
            ("underwater_tunnel_buildsite", "underwater_tunnel_step5_stage2", 23, 35_200, 35, 400_000, 750),
            ("erasmus_bridge_buildsite", "erasmus_bridge", 10, 54_800, 35, 350_000, 1_250),
        ]
        for bs, fin, r_lv, r_c, w_lv, w_c, w_exp in verified_anchors:
            self.assertEqual((raw_objs[bs].get(46) or [None])[0], r_lv, f"{bs} raw level")
            self.assertEqual((raw_objs[bs].get(17) or [None])[0], r_c, f"{bs} raw coins")
            self.assertEqual((adp_objs[bs].get(46) or [None])[0], w_lv, f"{bs} adapted level")
            self.assertEqual((adp_objs[bs].get(17) or [None])[0], w_c, f"{bs} adapted coins")
            self.assertEqual(cat_objs[bs]["level"], w_lv, f"{bs} catalog level")
            self.assertEqual(cat_objs[bs]["cost_buy_game"], w_c, f"{bs} catalog coins")
            self.assertEqual((adp_objs[fin].get(31) or [None])[0], w_exp, f"{fin} adapted exp")
            self.assertEqual(cat_objs[fin].get("build_exp"), w_exp, f"{fin} catalog exp")

        # 2. Independently discover all Room-0 railroad bridge/tunnel/train-station buildsites
        # and all 42 Ring Road buildsites from raw_objs: zero formula-inflated non-500 prices remain,
        # zero bs.level < bsr.level inversions, and zero produced_stage.level > effective bsr.level traps.
        checked_buildsites: set[str] = set()
        for nm, rm in raw_objs.items():
            if not nm.endswith("_buildsite") or 0 not in rooms_of(rm):
                continue
            sc = (rm.get(59) or [""])[0]
            if sc in {"railroad_bridge_object_base", "railroad_tunnel_object_base", "underwater_tunnel_base"} or (
                nm.startswith(("beltway_", "bridge_leviathan_", "coral_island_", "tunnel_inlet_", "train_"))
                or nm in {"road_junction_buildsite", "transport_overpass_buildsite", "bus_station_buildsite", "noahs_ark_buildsite"}
            ):
                if (adp_objs[nm].get(46) or [0])[0] < DISABLED_PLACE_LEVEL:
                    checked_buildsites.add(nm)
        self.assertGreaterEqual(len(checked_buildsites), 70)

        issues: list[str] = []
        for bs in sorted(checked_buildsites):
            ao = adp_objs[bs]
            coins = (ao.get(17) or [0])[0]
            if coins > 0 and coins % 500 != 0:
                issues.append(f"{bs}: non-500 formula coin cost {coins}")
            bs_lv = (ao.get(46) or [1])[0]
            bsr = f"{bs}_real"
            if bsr in adp_objs:
                bsr_lv = (adp_objs[bsr].get(46) or [1])[0]
                if bs_lv < bsr_lv:
                    issues.append(f"{bs}: inverted bs.level={bs_lv} < bsr.level={bsr_lv}")
                prod = (ao.get(69) or [""])[0]
                if prod and prod in adp_objs:
                    prod_lv = (adp_objs[prod].get(46) or [1])[0]
                    if prod_lv > bsr_lv:
                        issues.append(f"{bs}->{prod}: stage level {prod_lv} > bsr.level={bsr_lv}")
        self.assertEqual(issues, [], f"Classic pricing/level invariants violated: {issues[:10]}")

    def test_snapshot_city_hall_configs_and_automate_packs(self) -> None:
        raw_k3_objs, raw_roots = parse_abba2(
            self.inputs["raw_items"],
            want_obj_keys=frozenset({3, 58, 59}),
            decode_extra_roots=frozenset({GLOBAL_CONFIG_ROOT_KEY}),
        )
        _, adp_roots = parse_abba2(
            self.p1_dir / "city_items_2_407.bin",
            want_obj_keys=frozenset({58}),
            decode_extra_roots=frozenset({GLOBAL_CONFIG_ROOT_KEY}),
        )

        def find_prod(roots: dict[int, list]) -> dict[int, list]:
            for gc in roots.get(GLOBAL_CONFIG_ROOT_KEY, ()):
                for soc in gc.get(GLOBAL_CONFIG_SOCNET_KEY, ()):
                    if (soc.get(10202) or [""])[0] == "sqsocial":
                        for env in soc.get(GLOBAL_CONFIG_ENV_KEY, ()):
                            if (env.get(10204) or [""])[0] == "prod":
                                return env
            self.fail("Missing sqsocial:prod entry under rk=10200")

        raw_prod = find_prod(raw_roots)
        adp_prod = find_prod(adp_roots)

        # Independently derive expected City Hall / Tax Collector / initial salary values from raw snapshot
        exp_ch = raw_prod[10474][0][10475][0]
        exp_tc = raw_prod[10476][0][10477][0]
        exp_present = raw_prod[11291][0]
        self.assertGreater(exp_present, 0)

        self.assertEqual(adp_prod[10492][0][10493][0], exp_ch)
        self.assertEqual(adp_prod[10494][0][10495][0], exp_tc)
        self.assertEqual(adp_prod[11301][0], exp_present)
        for stale_key in (10474, 10476, 11291):
            self.assertNotIn(stale_key, adp_prod)

        cfgs = extract_global_configs_from_abba2(self.p1_dir / "city_items_2_407.bin", adapted_407=True)
        self.assertEqual(
            cfgs["city_hall_config"],
            {
                "city_hall_type": exp_ch,
                "tax_collector_type": exp_tc,
                "city_hall_auto_present": exp_present,
            },
        )

        # Independently discover all automate_base packs from raw snapshot and verify catalog key-3 export
        raw_automate = {
            nm: (rm.get(3) or [0])[0]
            for nm, rm in raw_k3_objs.items()
            if (rm.get(59) or [""])[0] == "automate_base"
        }
        self.assertGreaterEqual(len(raw_automate), 7)
        cat = extract_catalog_from_abba2(self.p1_dir / "city_items_2_407.bin", adapted_407=True)
        for nm, expected_count in sorted(raw_automate.items()):
            self.assertGreater(expected_count, 0, nm)
            self.assertEqual(cat[nm].get("automate_count"), expected_count, nm)

    def test_snapshot_repeatable_quests_and_quest_tags(self) -> None:
        cat_path = self.p1_dir / "quest_tags_catalog.json"
        extracted = extract_catalog_from_abba2(self.p1_dir / "city_items_2_407.bin", adapted_407=True)
        cat_path.write_text(json.dumps({"objects": extracted}), encoding="utf-8")

        reg = CatalogRegistry(
            Path(__file__).resolve().parents[1] / "content" / "catalog.json",
            legacy_catalog_path=cat_path,
            city_quests_path=self.p1_dir / "city_quests_407.yml",
        )
        # Independently verify key-72 *_quest tags from adapted city_items_2_407.bin match catalog export
        expected_qtags: dict[str, list[str]] = {}
        for nm, props in self.adp_objs.items():
            tags = [
                s
                for d72 in props.get(72, ())
                if isinstance(d72, dict)
                for vals in d72.values()
                for s in vals
                if isinstance(s, str) and s.endswith("_quest")
            ]
            if tags:
                expected_qtags[nm] = tags
        self.assertGreater(len(expected_qtags), 200)
        for nm, tags in expected_qtags.items():
            self.assertEqual(list(reg.object_quest_tags(nm)), tags, nm)

        # Every enable_by_quest_tag referenced in 4.07 quest reward blocks must exist on at least one object
        all_exported_qtags = {t for tags in expected_qtags.values() for t in tags}
        referenced_qtags = {
            b["enable_by_quest_tag"]
            for secs in reg._quest_reward_blocks.values()
            for blks in secs.values()
            for b in blks
            if b.get("enable_by_quest_tag")
        }
        self.assertGreaterEqual(len(referenced_qtags), 80)
        self.assertEqual(referenced_qtags - all_exported_qtags, set())

        # Verify GSM, Train, and Beltway collection quests (direct & anchor-inherited)
        for qid in ("10076183", "10076184", "10076204", "10076205", "10076206", "1076214", "100925001", "100925010"):
            self.assertTrue(reg.is_repeatable_quest(qid), qid)
            blks = reg.quest_reward_blocks(qid)
            roll_blocks = [b for b in blks if b["roll"] > 0]
            reset_items = [
                it["item"]
                for b in blks
                for it in b["items"]
                if it.get("reset_quantity")
            ]
            self.assertGreaterEqual(len(roll_blocks), 1, qid)
            self.assertTrue(all(len(b["items"]) == 6 for b in roll_blocks), qid)
            self.assertEqual(len(reset_items), 1, qid)
            self.assertTrue(reg.is_room_resource(reset_items[0]), f"{qid}: {reset_items[0]}")
        # Post-4.07 'complete@72074' (where 599..650 was wifi_router) must NOT override 4.07 complete (cellular_phone)
        q183_stage4 = next(
            b for b in reg.quest_reward_blocks("10076183")
            if b.get("enable_by_quest_tag") == "population_picker1_stage4_quest"
        )
        top_bucket = next(it for it in q183_stage4["items"] if it.get("min_value") == 599 and it.get("max_value") == 650)
        self.assertEqual(top_bucket["item"], "cellular_phone")
        self.assertFalse(reg.is_repeatable_quest("10076264"))

    def test_snapshot_contract_assistance_titles_and_idempotency(self) -> None:
        from megapolis_local_service.abba_adapter import _extract_top_level_yaml_section
        from megapolis_local_service.contract_assistance import (
            CONTRACT_ASSISTANCE_TITLE_PREFIX,
            compile_contract_assistance,
        )

        snap_loc_dir = self.inputs["raw_items"].parent / "iCity" / "localization"
        src_files = [snap_loc_dir / f"items.city.{lang}.strings" for lang in ("zh", "en", "ru")]
        missing = [str(p) for p in src_files if not p.is_file()]
        if missing:
            raise unittest.SkipTest("Missing read-only snapshot localization files: " + ", ".join(missing))

        # Independently derive the configured assist contract IDs from adapted hierarchy, requests, and items.
        mapping = _extract_top_level_yaml_section(
            (self.p1_dir / "city_hierarchy_407.yml").read_text(encoding="utf-8-sig"),
            "contract_request_map",
        )
        invites = dict(re.findall(r'^  (\w+):\s*[\"\']?([\w]+)', mapping or "", re.M))
        req_blocks = re.split(
            r"^  (\w+):[^\n]*\n",
            (self.p1_dir / "city_requests.yml").read_text(encoding="utf-8-sig"),
            flags=re.M,
        )
        valid_visits = {
            name
            for name, body in zip(req_blocks[1::2], req_blocks[2::2], strict=True)
            if re.search(r"^    request_type: visit\s*$", body, re.M)
            and re.search(r"^    (?:<<: \*visit|subtype: help_contract)\s*$", body, re.M)
        }
        slot_objs, _ = parse_abba2(
            self.p1_dir / "city_items_2_407.bin",
            want_obj_keys=frozenset({24, 58, 59, 10011, 10020}),
        )
        expected_ids: set[str] = set()
        for name, props in slot_objs.items():
            if invites.get(name) not in valid_visits:
                continue
            if (props.get(59) or [""])[0] != "slot_contract_base" or (props.get(10011) or [""])[0] != "slots":
                continue
            reward = (props.get(24) or [0])[0]
            if not isinstance(reward, int) or reward <= 0 or 10020 not in props:
                continue
            variants_dicts = [v for v in props[10020] if isinstance(v, dict)]
            has_ref = any(
                isinstance(entry, dict) and (entry.get(10022) or [""])[0] in slot_objs
                for vd in variants_dicts
                for vals in vd.values()
                for entry in vals
            )
            if has_ref:
                expected_ids.add(name)
        self.assertGreater(len(expected_ids), 500)

        work = self.p1_dir / "contract_assist_iso"
        loc_out = work / "iCity" / "localization"
        loc_out.mkdir(parents=True, exist_ok=True)
        iso_items = work / "city_items_2_407.bin"
        shutil.copy2(self.p1_dir / "city_items_2_407.bin", iso_items)
        for src_f in src_files:
            shutil.copy2(src_f, loc_out / src_f.name)

        count1 = compile_contract_assistance(
            iso_items, self.p1_dir / "city_hierarchy_407.yml", self.p1_dir / "city_requests.yml"
        )
        self.assertEqual(count1, len(expected_ids))

        desc_re = re.compile(r'^"([^"]+):description"\s*=\s*"((?:[^"\\]|\\.)*)";\s*$')
        pass1_bytes: dict[str, bytes] = {}
        for src_f in src_files:
            out_f = loc_out / src_f.name
            raw_after = out_f.read_bytes()
            self.assertNotEqual(len(raw_after) % 8192, 0, src_f.name)
            pass1_bytes[src_f.name] = raw_after
            prefixed: set[str] = set()
            for line in raw_after.decode("utf-8").splitlines():
                m = desc_re.match(line)
                if m and m.group(2).startswith(CONTRACT_ASSISTANCE_TITLE_PREFIX):
                    prefixed.add(m.group(1))
                    self.assertFalse(
                        m.group(2).startswith(CONTRACT_ASSISTANCE_TITLE_PREFIX * 2),
                        f"double prefix on {m.group(1)}",
                    )
            self.assertEqual(prefixed, expected_ids, src_f.name)

        # Pass-2 byte idempotency on isolated copy
        items_p1 = iso_items.read_bytes()
        count2 = compile_contract_assistance(
            iso_items, self.p1_dir / "city_hierarchy_407.yml", self.p1_dir / "city_requests.yml"
        )
        self.assertEqual(count2, count1)
        self.assertEqual(iso_items.read_bytes(), items_p1)
        for name, b1 in pass1_bytes.items():
            self.assertEqual((loc_out / name).read_bytes(), b1, name)

    def test_snapshot_contract_companion_shop_restoration(self) -> None:
        from megapolis_local_service.abba_adapter import CONTRACT_ASSIST_COMPANION_SHOP_RESTORE

        raw_shop, _ = parse_abba2(
            self.inputs["raw_items"],
            want_obj_keys=frozenset({17, 20, 24, 42, 44, 58, 59, 82, 83, 118, 10069}),
        )
        adp_shop, _ = parse_abba2(
            self.p1_dir / "city_items_2_407.bin",
            want_obj_keys=frozenset({17, 20, 24, 42, 44, 58, 59, 81, 82, 117, 10050, 10069, 11114}),
        )
        cat = extract_catalog_from_abba2(self.p1_dir / "city_items_2_407.bin", adapted_407=True)
        host_menus_items: dict[str, list[set[str]]] = {}
        for props in adp_shop.values():
            if 117 in props and props[117] and isinstance(props[117][0], str):
                d117 = props[117][0]
                names_10050 = {
                    entry[10052][0]
                    for d10050 in props.get(10050, ())
                    if isinstance(d10050, dict)
                    for entry in d10050.get(10051, ())
                    if isinstance(entry, dict) and entry.get(10052)
                }
                host_menus_items.setdefault(d117, []).append(names_10050)
        plist_raw = (self.p1_dir / "textures_2_png.plist").read_bytes()
        hier_txt = (self.p1_dir / "city_hierarchy_407.yml").read_text(encoding="utf-8")
        rn_section = hier_txt.split("\nrelated_names:\n", 1)[1].split("\nfortune_sets_expire_map:", 1)[0]
        rn_entries = {
            ln.strip().rstrip(":").strip('"')
            for ln in rn_section.splitlines()
            if ln.startswith("  ") and not ln.startswith("    ") and ln.strip().endswith(":")
        }

        self.assertEqual(len(CONTRACT_ASSIST_COMPANION_SHOP_RESTORE), 39)
        for nm, (expected_dept, expected_subcat) in CONTRACT_ASSIST_COMPANION_SHOP_RESTORE.items():
            self.assertIn(nm, raw_shop, nm)
            self.assertIn(nm, adp_shop, nm)
            rp = raw_shop[nm]
            ap = adp_shop[nm]
            # Must be free-land (never fixed-coordinate) and have plist texture
            self.assertFalse((ap.get(42) or [False])[0], nm)
            img = (ap.get(44) or [nm])[0]
            self.assertTrue(
                f"{img}_v1".encode() in plist_raw or img.encode() in plist_raw,
                f"missing plist texture for {nm} ({img})",
            )
            # Shop department, availability, visibility, and coin price
            self.assertEqual((ap.get(81) or [""])[0], expected_dept, nm)
            self.assertEqual((ap.get(82) or [False])[0], True, nm)
            self.assertEqual((ap.get(10069) or [False])[0], True, nm)
            if expected_subcat is None:
                self.assertIn(expected_dept, host_menus_items, f"{nm} -> {expected_dept} not exposed by any host key 117")
                self.assertTrue(
                    all(nm in whitelist for whitelist in host_menus_items[expected_dept]),
                    f"{nm} missing from key 10050 whitelist on host(s) for {expected_dept}",
                )
                self.assertIn(nm, rn_entries, f"{nm} missing from city_hierarchy_407.yml related_names:")
            else:
                self.assertIn(expected_dept, ("leisures", "terrains"), nm)
                self.assertEqual((ap.get(11114) or [""])[0], expected_subcat, nm)
            raw_buy = (rp.get(17) or [0])[0]
            raw_sell = (rp.get(24) or [0])[0]
            expected_buy = raw_buy if raw_buy > 0 else raw_sell * 5
            self.assertGreater(expected_buy, 0, nm)
            self.assertEqual((ap.get(17) or [0])[0], expected_buy, nm)
            self.assertNotIn(20, ap, f"{nm} must not keep conflicting cost_buy_real")
            self.assertEqual(cat[nm]["cost_buy_game"], expected_buy, nm)
            self.assertTrue(cat[nm]["shop_available"], nm)
            self.assertEqual(cat[nm]["shop_department"], expected_dept, nm)


if __name__ == "__main__":
    unittest.main()
