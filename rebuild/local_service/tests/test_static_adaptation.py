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
    BUILDING_PLACE_REQUIRE_MODE_KEY,
    DISABLED_PLACE_LEVEL,
    DISABLED_PLACE_ROOM_ID,
    GLOBAL_CONFIG_ENV_KEY,
    GLOBAL_CONFIG_ROOT_KEY,
    GLOBAL_CONFIG_SOCNET_KEY,
    RECEIVED_GIFT_CONFIG_KEY,
    RECEIVED_GIFT_CONFIG_VERSION_KEY,
    ROOM1_CLASSIC_OPEN_LEVEL,
    ROOMS_COORDINATES_ROOT_KEY_407,
    ROOMS_COORDINATES_ROOT_KEY_REV83782,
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
    mats_of,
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

        src = self.root / "raw_items.bin"
        dst1 = self.root / "items_407_p1.bin"
        dst2 = self.root / "items_407_p2.bin"
        src.write_bytes(b.to_bytes())

        rep1 = adapt_city_items_for_407(src, dst1)
        self.assertGreaterEqual(rep1["keys_remapped"], 6)
        self.assertGreaterEqual(rep1["nested_keys_remapped"], 5)
        self.assertGreaterEqual(rep1["require_mode_injected"], 1)
        self.assertEqual(rep1["warehouse_material_actions_restored"], 1)

        objs, roots = parse_abba2(dst1, want_obj_keys=None, decode_extra_roots={GLOBAL_CONFIG_ROOT_KEY})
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

        env = roots[GLOBAL_CONFIG_ROOT_KEY][0][GLOBAL_CONFIG_SOCNET_KEY][0][GLOBAL_CONFIG_ENV_KEY][0]
        self.assertIn(10523, env)
        self.assertIn(ROOMS_COORDINATES_ROOT_KEY_407, env)
        self.assertEqual(env[RECEIVED_GIFT_CONFIG_KEY][0][RECEIVED_GIFT_CONFIG_VERSION_KEY], [1])

        # Pass-2 strict byte & report idempotency
        rep2 = adapt_city_items_for_407(dst1, dst2)
        self.assertEqual(rep2["unsupported_shop_hidden"], 0)
        self.assertEqual(rep2["classic_shop_restored"], 0)
        self.assertEqual(rep2["rooms_coordinates_keys_remapped"], 0)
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
            "  city_factory_base:\n"
            '    - "airport_plane_city_factory_base:22270"\n'
            "  board_orders_base:\n"
            '    - "airport_terminal_stage1"\n',
            encoding="utf-8",
        )
        d_src.write_text(
            "drawing:\n"
            "  auto_build_place:\n"
            '    - "demo_place"\n'
            "  passive:\n"
            '    - "first_furniture_workshop_place"\n'
            '    - "keep_me_passive"\n'
            "  complex_objects:\n"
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
        self.assertIn("    skinned_demo:\n      subitems:\n", h_txt)
        self.assertIn("- forest:", h_txt)
        self.assertNotIn("first_furniture_workshop_place", h_txt.split("  passive:\n", 1)[1].split("  complex_objects:\n", 1)[0])
        self.assertIn('"keep_me_passive"', h_txt)
        adapt_city_hierarchy_for_407(h_p1, h_p1, h_p2, quests_updates_path=qu_src)
        self.assertEqual(h_p1.read_bytes(), h_p2.read_bytes())

        # 2. Options: Gelicon fake_segments repair, classic zone_road_objects backfill, diagonal road guard
        o_src = self.root / "options.yml"
        o_p1 = self.root / "options_407.yml"
        o_p2 = self.root / "options_407_p2.yml"
        o_src.write_text(
            'roads:\n  "0":\n    zone_road_objects:\n      "1":\n        field_create_object_class: "city2_expand9_real"\n        objects:\n          - 100009\n'
            '    fake_segments:\n      - from: [72, 149] # Gelicon\n        to: [73, 148]\n'
            '        require:\n          - "beltway_gelicon_project_stage1"\n'
            '  "1":\n    segments:\n      - from: [-1, 0]\n        to: [-1, 0]\n',
            encoding="utf-8",
        )
        ro1 = adapt_city_options_for_407(o_src, o_p1)
        self.assertEqual(ro1["road_segments_repaired"], 1)
        self.assertGreater(ro1["zone_road_objects_restored"], 0)
        ro2 = adapt_city_options_for_407(o_p1, o_p2)
        self.assertEqual(ro2["road_segments_repaired"], 0)
        self.assertEqual(ro2["zone_road_objects_restored"], 0)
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
            "  show_reward:\n    complete:\n    - roll: 0\n      items:\n      - coins: {min_quantity: 10000}\n      - menara_tower: {min_quantity: 1}\n",
            encoding="utf-8",
        )
        rq1 = adapt_city_quests_for_407(q_src, q_p1, catalog={"token_modern": {"superclass": "project_token"}})
        self.assertGreaterEqual(rq1["promoted_show_rewards"], 1)
        q_txt = q_p1.read_text(encoding="utf-8")
        self.assertIn("&tmpl_blocked", q_txt)
        self.assertIn("<<: *tmpl_blocked", q_txt)
        self.assertNotEqual(len(q_p1.read_bytes()) % 8192, 0)
        adapt_city_quests_for_407(q_p1, q_p2, catalog={"token_modern": {"superclass": "project_token"}})
        self.assertEqual(q_p1.read_bytes(), q_p2.read_bytes())

        # 4. Earth: overlay variant map unwrapping, forest_tree_01 typo fix, % 8192 != 0 guard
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
        self.assertNotEqual(len(e_dst.read_bytes()) % 8192, 0)
        e_doc = json.loads(e_dst.read_bytes().decode("utf-8"))
        self.assertEqual(e_doc["descriptor"]["rooms"][0]["overlays"]["pit"]["variants"]["stage1"], ["0110", "1111"])
        self.assertEqual(e_doc["descriptor"]["rooms"][0]["flora"][0]["texture"], "forest_tree_1")

        # 5. Plist anchor patcher on explicit non-circular override dict + Pass-2 idempotency
        plist_p = self.root / "textures_2_png.plist"
        plist_p.write_bytes(build_abba3_plist({"demo_tex_v1": ((-10, 20), (64, 64)), "untouched_v1": ((5, 5), (32, 32))}))
        rp1 = patch_textures_plist_anchors(plist_p, anchor_overrides={"demo_tex_v1": (-110, 120)})
        self.assertEqual(rp1["patched"], 1)
        rp2 = patch_textures_plist_anchors(plist_p, anchor_overrides={"demo_tex_v1": (-110, 120)})
        self.assertEqual(rp2["patched"], 0)
        raw_pl = plist_p.read_bytes()
        anc_off = raw_pl.index(b"demo_tex_v1\x00") + len(b"demo_tex_v1\x00") + 4
        self.assertEqual(struct.unpack_from("<ii", raw_pl, anc_off), (-110, 120))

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
        rz1 = adapt_object_images_zip_for_407(zp)
        self.assertTrue(rz1["patched"])
        with zipfile.ZipFile(zp, "r") as zf:
            self.assertNotIn("beltway_map_dlg.lua", zf.namelist())
            self.assertIn("local get_table_size", zf.read("scripts2/airport_new_plane.lua").decode("utf-8"))
            self.assertIn("_cv:update_map_button()", zf.read("city_map_dlg_notification_scripting.lua").decode("utf-8"))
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
            'railroad:\n  "0":\n    map:\n      - <<: *free_railroad_template16\n        pos: [10, 10]\n'
            '  "1":\n    map:\n      - type: "building"\n        pos: [114, -10]\n        feature:\n          - "mining_transport"\n'
            '      - <<: *free_railroad_template16\n        pos: [119, -3]\n        require: "mining_road1_project_stage3"\n'
            '      - <<: *free_railroad_template21\n        pos: [124, 53]\n        require: "mining_tunnel1_project_stage3"\n'
            '      - <<: *free_railroad_template18\n        pos: [124, 29]\n        require: "mining_road3_project_buildsite"\n'
        )
        o_src, o_p1, o_p2 = self.root / "r1_opts.yml", self.root / "r1_opts_407.yml", self.root / "r1_opts_407_p2.yml"
        o_src.write_text(sample_opts, encoding="utf-8")
        ro1 = adapt_city_options_for_407(o_src, o_p1)
        self.assertEqual((ro1["room1_rail_templates_restored"], ro1["room1_rail_features_restored"], ro1["beltway_requires_rewired"]), (3, 1, 3))
        out_o = o_p1.read_text(encoding="utf-8")
        for tok in ("*mining_railroad_template16", 'require: "mining_logistics_center_stage1"', 'require: "mining_tunnel1"', 'require: "mining_train_works_stage1"'):
            self.assertIn(tok, out_o)
        self.assertNotIn("mining_transport", out_o)
        ro2 = adapt_city_options_for_407(o_p1, o_p2)
        self.assertEqual((ro2["room1_rail_templates_restored"], ro2["room1_rail_features_restored"]), (0, 0))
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
        adapt_city_earth_for_407(cls.inputs["raw_earth"], cls.p1_dir / "city_earth_407.dat")

        cls.raw_objs, _ = parse_abba2(cls.inputs["raw_items"])
        cls.adp_objs, cls.adp_roots = parse_abba2(cls.p1_dir / "city_items_2_407.bin")
        cls.cpp_tokens = {m.group(0).decode("ascii") for m in re.finditer(rb"[A-Za-z0-9_]{3,64}", cls.inputs["libacity_so"].read_bytes())}
        assert cls.cpp_tokens, "Failed to extract C++ class factory symbols from libaCity.so"

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.temp_dir is not None:
            cls.temp_dir.cleanup()

    def test_isolated_regeneration_pass2_idempotency_and_8192_chunk_guard(self) -> None:
        shutil.copy2(self.inputs["raw_requests"], self.p2_dir / "city_requests.yml")
        shutil.copy2(self.p1_dir / "city_hierarchy_407.yml", self.p2_dir / "city_hierarchy_407.yml")
        adapt_city_items_for_407(self.p1_dir / "city_items_2_407.bin", self.p2_dir / "city_items_2_407.bin")
        rh2 = adapt_city_hierarchy_for_407(
            self.p1_dir / "city_hierarchy_407.yml", self.p1_dir / "city_hierarchy_407.yml", self.p2_dir / "city_hierarchy_407.yml",
            quests_updates_path=self.inputs["raw_quests_updates"], city_items_bin_path=self.p2_dir / "city_items_2_407.bin",
        )
        ro2 = adapt_city_options_for_407(self.p1_dir / "city_options_407.yml", self.p2_dir / "city_options_407.yml")
        adapt_city_earth_for_407(self.p1_dir / "city_earth_407.dat", self.p2_dir / "city_earth_407.dat")

        cat_dict = extract_catalog_from_abba2(self.p1_dir / "city_items_2_407.bin", adapted_407=True)
        adapt_city_quests_for_407(self.inputs["raw_quests"], self.p1_dir / "city_quests_407.yml", catalog=cat_dict)
        adapt_city_quests_for_407(self.p1_dir / "city_quests_407.yml", self.p2_dir / "city_quests_407.yml", catalog=cat_dict)

        self.assertEqual((rh2["room1_abp_fixed"], rh2["complex_objects_cloned"], rh2["companion_entries_cloned"], ro2["room1_rail_templates_restored"]), (0, 0, 0, 0))
        for fname in ("city_items_2_407.bin", "city_hierarchy_407.yml", "city_options_407.yml", "city_quests_407.yml", "city_earth_407.dat"):
            b1 = (self.p1_dir / fname).read_bytes()
            b2 = (self.p2_dir / fname).read_bytes()
            self.assertNotEqual(len(b1) % 8192, 0, f"{fname} hit 8192-byte chunk boundary")
            self.assertEqual(b1, b2, f"Pass-2 drift on {fname}")
        self.assertNotEqual(len(self.inputs["textures_plist"].read_bytes()) % 8192, 0)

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
        hier_parents: dict[str, list[str]] = defaultdict(list)
        sec, sub = "", ""
        for ln in h_txt.splitlines():
            if ln and not ln[0].isspace() and not ln.startswith("#") and ":" in ln:
                sec, sub = ln.split(":", 1)[0].strip(), ""
            elif sec == "drawing":
                if ln.startswith("  ") and not ln.startswith("    ") and ":" in ln and not ln.lstrip().startswith("#"):
                    sub = ln.strip().split(":", 1)[0].strip()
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
        opts_txt = (self.p1_dir / "city_options_407.yml").read_text(encoding="utf-8", errors="replace")
        in_rr, cur_room, r1_bad_opts = False, "", []
        for ln in opts_txt.splitlines():
            if ln and not ln[0].isspace() and not ln.startswith("#") and ":" in ln:
                in_rr, cur_room = ln.split(":", 1)[0].strip() == "railroad", ""
            elif in_rr:
                m_rm = re.match(r'^  "(\d+)":\s*$', ln.strip() if False else ln)
                if m_rm:
                    cur_room = m_rm.group(1)
                elif cur_room == "1" and not ln.lstrip().startswith("#"):
                    if "*free_railroad_template" in ln or "mining_transport" in ln or "_project_" in ln:
                        r1_bad_opts.append(ln.strip())
        self.assertEqual(r1_bad_opts, [])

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
            self.inputs["textures_plist"], self.inputs["asset_cache_icity"],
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

        # Full CNF progression reachability across all classic rewired Room-1 landmarks from mining_unlock
        classic_places = {k: v for k, v in exp["expected"].items() if v["is_classic_rewired"]}
        self.assertTrue(classic_places)
        active_tags, built = {"mining_unlock"}, set()
        progressed = True
        while progressed:
            progressed = False
            for p_nm in sorted(classic_places):
                if p_nm in built:
                    continue
                if all(any(tok in active_tags for tok in cl) for cl in cnf_clauses_of(objs[p_nm])):
                    built.add(p_nm)
                    progressed = True
                    for st_nm in classic_places[p_nm]["expected_stages"]:
                        active_tags.add(st_nm)
                        active_tags.update(qtags_of(objs.get(st_nm, {})))
        self.assertEqual(set(classic_places) - built, set())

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
        self.assertGreater(reg.beltway_spec("beltway_aquamarine_stage1")["coins_limit"], 0)
        self.assertGreater(reg.telecom_spec("switching_center_stage1")["coins_limit"], 0)
        self.assertEqual(reg.pumping_spec("pumping_station_stage1")["pump_resource"], "petroleum_res")
        self.assertEqual(reg.drilling_spec("drilling_station_stage1")["drill_resource"], "drill_oil_res")


if __name__ == "__main__":
    unittest.main()
