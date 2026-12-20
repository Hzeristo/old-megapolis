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
    _encode_abba2_dict,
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

        # 5. Plist anchor patcher (both overwriting existing key 19 and inserting omitted key 19) + Pass-2 idempotency
        plist_p = self.root / "textures_2_png.plist"
        no_k19_nb = b"back_no_anc\x00"
        no_k19_rec = bytearray([0x40, 2]) + struct.pack("<HB", 12, 0x47) + bytes([len(no_k19_nb)]) + no_k19_nb + struct.pack("<HBBii", 20, 0x49, 8, 80, 50)
        base_pl = bytearray(build_abba3_plist({"demo_tex_v1": ((-10, 20), (64, 64)), "untouched_v1": ((5, 5), (32, 32))}))
        base_pl += struct.pack("<H", len(no_k19_rec)) + no_k19_rec
        plist_p.write_bytes(bytes(base_pl))
        rp1 = patch_textures_plist_anchors(plist_p, anchor_overrides={"demo_tex_v1": (-110, 120), "back_no_anc": (-95, 51)})
        self.assertEqual(rp1["patched"], 2)
        p1_pl_bytes = plist_p.read_bytes()
        rp2 = patch_textures_plist_anchors(plist_p, anchor_overrides={"demo_tex_v1": (-110, 120), "back_no_anc": (-95, 51)})
        self.assertEqual(rp2["patched"], 0)
        self.assertEqual(plist_p.read_bytes(), p1_pl_bytes)
        parsed_pl, has_k19 = load_textures_plist_with_anchor_presence(plist_p)
        self.assertEqual(parsed_pl["demo_tex_v1"], ((-110, 120), (64, 64)))
        self.assertEqual(parsed_pl["back_no_anc"], ((-95, 51), (80, 50)))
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
        adapt_city_earth_for_407(cls.inputs["raw_earth"], cls.p1_dir / "city_earth_407.dat")
        shutil.copy2(cls.inputs["textures_plist"], cls.p1_dir / "textures_2_png.plist")
        patch_textures_plist_anchors(cls.p1_dir / "textures_2_png.plist")
        cat_dict = extract_catalog_from_abba2(cls.p1_dir / "city_items_2_407.bin", adapted_407=True)
        adapt_city_quests_for_407(cls.inputs["raw_quests"], cls.p1_dir / "city_quests_407.yml", catalog=cat_dict)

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
        shutil.copy2(self.p1_dir / "textures_2_png.plist", self.p2_dir / "textures_2_png.plist")
        adapt_city_items_for_407(self.p1_dir / "city_items_2_407.bin", self.p2_dir / "city_items_2_407.bin")
        rh2 = adapt_city_hierarchy_for_407(
            self.p1_dir / "city_hierarchy_407.yml", self.p1_dir / "city_hierarchy_407.yml", self.p2_dir / "city_hierarchy_407.yml",
            quests_updates_path=self.inputs["raw_quests_updates"], city_items_bin_path=self.p2_dir / "city_items_2_407.bin",
        )
        ro2 = adapt_city_options_for_407(self.p1_dir / "city_options_407.yml", self.p2_dir / "city_options_407.yml")
        adapt_city_earth_for_407(self.p1_dir / "city_earth_407.dat", self.p2_dir / "city_earth_407.dat")
        rp2 = patch_textures_plist_anchors(self.p2_dir / "textures_2_png.plist")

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


if __name__ == "__main__":
    unittest.main()
