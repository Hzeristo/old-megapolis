from __future__ import annotations

import argparse
import json
import re
import struct
import zipfile
from pathlib import Path
from typing import Any

# Verified key-ID shift between 2018 4.07.22480 (`libaCity.so`) and 2026
# live-rev83782-sidechannel `city_items_2.bin` (`abba\x02`).
#
# Between 2018 and 2026, Social Quantum inserted an enum key between IDs 70 and
# 72, shifting the entire contiguous object property enum range 72..148 (both
# top-level fields and their nested container sub-keys) by +1 while leaving
# IDs 1..70 and 600..15000 unchanged.
#
# Key gameplay impacts fixed by remapping back to 4.07 IDs:
#   - 73->{74} -> 72->{73}: `sqc_city_object_info` kindred/replace type list
#   - 75 -> 74: `arr_09` on all 49,059 objects. Without remapping 75->74 and
#     76->{77} -> 75->{76}, `sqc_city_buildingplace_info::read_from` (0x13bdf9a)
#     attempts to read key 75 (`arr_09`) as a dict, throws 281+ C++ exceptions
#     (`[storage_read_stl_t::read_from] cannot read value`), and aborts BEFORE
#     reading x/y/id (keys 65/66/61) — making ALL map infrastructure disappear!
#   - 82 -> 81: `shop_department` ('houses', 'leisures', ...)
#   - 86 -> 85: `extra_exp` / build metadata integer
#   - 87 -> 86: `stage_length` (ms) on `house_base` (log_hut=300000, bungalow_new=900000)
#   - 90 -> 89: `type_id` (fixes `ERROR read data with id'89'!!!` spam)
#   - 94->{93:{91,92}} -> 93->{92:{90,91}}: `expand_base` territory bounds
#   - 95 -> 94: `water_consume`, 96 -> 95: `water_produce`, 97 -> 96: `width`
#   - 111->{112} -> 110->{111}: `features` list (43,144 items)
#   - 114..116 -> 113..115, 124 -> 123, 137..148 -> 136..147 (incl. 146->{147} -> 145->{146})
#   - 10436 = 1 (i32) injected on `auto_creatable_building_place` and
#     require-gated `building_place` objects: in 4.07 `sqc_city_buildingplace_info`
#     (`0x13be056` / `0x175cbe2`), `[this+1096]` defaults to 0 (`OR` mode:
#     `level <= player_level || requires_ok`). Rev-83782 removed key 10436,
#     causing 296 locked/event/endgame `auto_creatable_building_place` objects
#     with `level=1` (e.g. `ancient_tower_chimes`, `ges_cliona`, `biomass_plant`)
#     to ignore their `key 75`/`626` unlock requirements and auto-create at Level 1,
#     boosting new cities straight to Level 22! Setting `10436 = 1` restores `AND`
#     mode (`level <= player_level && requires_ok`).
BUILDING_PLACE_REQUIRE_MODE_KEY = 10436
BUILDING_PLACE_REQUIRE_MODE_AND = 1

# Post-4.07 (2019–2025) object superclasses present in rev-83782 `city_items_2.bin`
# that have NO C++ factory in 4.07 `libaCity.so` (`0x013c06cc`) and NO Lua class
# binding in `object_images.city@2x.zip`. Leaving them `shop_available = true`
# exposes green-tarp `"Will be available in the next version."` (`no_object_3x3.png`)
# placeholders (e.g. `apartments_honeycomb_stage1`, `snack_bar_stage1`,
# `chemical_factory`, `item10_infra_buildsite`). Hiding `key 82` (`shop_available`)
# keeps 4.07 shop tabs era-pure without touching valid 4.07 classes (such as
# `airport_plane_city_factory_base` or `custom_road`).
POST_407_UNSUPPORTED_SHOP_SUPERCLASSES: frozenset[str] = frozenset(
    {
        "residential_building_base",
        "commercial_building_base",
        "infrastructure_buildsite_base",
        "craft_mine_base",
        "craft_shop_base",
        "project_buildsite_base",
        "christmas_warehouse_base",
        "buildsite_terrain_santa_base",
        "ny2020_factory_base",
        "boosted_santa_factory_base",
        "research_prototype_buildsite_base",
        "truck_station_buildsite_base",
        "furniture_factory_base",
        "zeppelin_platform_factory_base",
        "neighborhood_room_buildsite_base",
        "neighborhood_room_port_orders_house_base",
        "ground_decor_object_base",
        "spruce_buildsite_base",
    }
)

# Canonical 2018 classic Lv.1–Lv.9 starter houses & city buildings that Social
# Quantum delisted in rev-83782 (stripping `key 82` shop_available & `key 10069`)
# when replacing them with post-4.07 `residential_building_base` /
# `commercial_building_base` buildings. Restoring `key 82 = True` and
# `key 10069 = True` makes the classic Lv.1–Lv.9 Shop complete and ensures
# every revived 2016–2018 quest `🔍 商店` jump link lands directly on its target.
CLASSIC_407_SHOP_RESTORE_ITEMS: frozenset[str] = frozenset(
    {
        "log_hut_new",
        "brick_house_new_art",
        "business_class_residential_building",
        "bungalow_new_art",
        "hotel_new",
        "bungalow_siena_new2",
        "big_family_home_new",
        "cottage_bosfor_new",
        "cottage_marika",
        "burger_joint_new",
        "qmart_new2",
        "gas_station_new",
        "police_station_new_art",
        "pizzeria_new",
        "bowling_new",
        "school_new2",
        "art_gallery_new_art",
    }
)
SHOP_AVAILABLE_407_KEY = 82
SHOP_VISIBLE_407_KEY = 10069

# Rev-83782 replaced 9 classic Room-0 map infrastructure sites with post-4.07
# `project_buildsite_base` clones (which have no C++ factory in 4.07 `libaCity.so`
# and render as `"该建筑物将在下一版本中可用"`), while leaving all 9 original
# 2018 classic multi-stage buildsite chains intact inside `city_items_2.bin`
# (complete with classic materials, power/water outputs, local textures, and
# classic quest references). Rewiring each `auto_creatable_building_place`'s
# spawn target (`key 6->{8}`), unlock requirement (`key 75`/`626`), and aligned
# footprint restores the full classic Megapolis infrastructure progression.
CLASSIC_407_MAP_PLACE_REWIRE: dict[str, dict[str, Any]] = {
    "hpc_hydroelectric_place": {
        "target": "hps_buildsite",
        "x": 25,
        "y": 48,
        "width": 4,
        "height": 6,
    },
    "water_sys_place": {
        "target": "water_system_buildsite",
        "req_replace": {"hpc_hydroelectric_stage15": "hps_hydroelectric6"},
        "x": 36,
        "y": 47,
        "width": 1,
        "height": 5,
    },
    "wwtp_new_place": {
        "target": "wwtp_buildsite",
        "req_replace": {"water_sys_stage5": "water_system_stage4"},
        "x": 32,
        "y": 49,
        "width": 3,
        "height": 4,
    },
    "water_stat_place": {
        "target": "water_station_buildsite",
        "req_replace": {"wwtp_new_stage7": "wwtp_stage4"},
        "x": 88,
        "y": 24,
        "width": 5,
        "height": 8,
    },
    "solar_farm_new_place": {
        "target": "solar_farm_buildsite",
        "req_replace": {"water_stat_stage19": "water_station_stage1"},
        "x": 90,
        "y": 32,
        "width": 4,
        "height": 6,
    },
    "tidal_power_stat_place": {
        "target": "tidal_power_station_buildsite",
        "req_replace": {"solar_farm_new_stage21": "solar_farm_stage1"},
        "x": 83,
        "y": 12,
        "width": 3,
        "height": 4,
    },
    "desalination_plant_new_place": {
        "target": "desalination_plant_buildsite",
        "req_replace": {"tidal_power_stat_stage12": "tidal_power_station_stage4"},
        "x": 78,
        "y": 12,
        "width": 3,
        "height": 4,
    },
    "new_marine_fort_place": {
        "target": "marine_fort_buildsite",
        "x": 132,
        "y": -35,
        "width": 9,
        "height": 9,
    },
    "new_lost_cove_place": {
        "target": "lost_cove_buildsite",
        "req_replace": {"new_marine_fort_stage18": "marine_fort_stage3"},
        "x": 109,
        "y": -35,
        "width": 10,
        "height": 7,
    },
    # Classic 2018 Road Junction -> Transport Overpass -> Ring Road (42 hubs,
    # bridges & tunnel exits). Rev-83782 replaced all 42 with token-gated
    # `*_project_buildsite` chains plus 20 intermediate `beltway_road1..14` /
    # `beltway_tunnel1..6` project places while keeping every 2018 classic
    # multi-stage buildsite chain intact. Rewiring each place's target and
    # collapsing requirements through the 20 disabled project stretches restores
    # the entire authentic 2018 Ring Road progression.
    "road_junction_place": {
        "target": "road_junction_buildsite",
        "image": "road_junction_new_11",
    },
    "transport_overpass_place": {
        "target": "transport_overpass_buildsite",
        "req_replace": {"road_junction_project_stage3": "road_junction"},
        "image": "transport_overpass_place3",
        "level": 11,
    },
    # 6 elevated overpass deck/crossing segments connecting `transport_overpass`
    # to `beltway_ring` once `transport_overpass` completes.
    "overpass_crossing3_place": {
        "req_replace": {"transport_overpass_project_stage4": "transport_overpass"},
    },
    "railway_crossing3_place": {
        "req_replace": {"transport_overpass_project_stage4": "transport_overpass"},
    },
    "transport_overpass_connect1": {
        "req_replace": {"transport_overpass_project_stage4": "transport_overpass"},
    },
    "transport_overpass_long": {
        "req_replace": {"transport_overpass_project_stage4": "transport_overpass"},
    },
    "transport_overpass_stub": {
        "req_replace": {"transport_overpass_project_stage4": "transport_overpass"},
    },
    "transport_overpass_stub2": {
        "req_replace": {"transport_overpass_project_stage4": "transport_overpass"},
    },
    "beltway_ring_place": {
        "target": "beltway_ring_buildsite",
        "req_replace": {"transport_overpass_project_stage4": "transport_overpass"},
        "level": 31,
    },
    "beltway_hoover_bridge_place": {
        "target": "beltway_hoover_bridge_buildsite",
        "req_replace": {"beltway_road6_project_stage8": "beltway_ring_stage3"},
    },
    "beltway_novum_place": {
        "target": "beltway_novum_buildsite",
        "req_replace": {"beltway_road5_project_stage8": "beltway_hoover_bridge_stage1"},
    },
    "beltway_guron_place": {
        "target": "beltway_guron_buildsite",
        "req_replace": {"beltway_novum_project_stage4": "beltway_novum_stage3"},
        "image": "beltway_guron_buildsite",
    },
    "beltway_krite_place": {
        "target": "beltway_krite_buildsite",
        "req_replace": {"beltway_road4_project_stage8": "beltway_guron_stage1"},
    },
    "beltway_ying_yang_place": {
        "target": "beltway_ying_yang_buildsite",
        "req_replace": {"beltway_krite_project_stage4": "beltway_krite_stage1"},
    },
    "beltway_costalis_place": {
        "target": "beltway_costalis_buildsite",
        "req_replace": {"beltway_road3_project_stage7": "beltway_ying_yang_stage3"},
        "image": "beltway_costalis_buildsite_new2",
    },
    "beltway_cobra_place": {
        "target": "beltway_cobra_buildsite",
        "req_replace": {"beltway_road2_project_stage7": "beltway_costalis_stage3"},
    },
    "beltway_solar_place": {
        "target": "beltway_solar_buildsite",
        "req_replace": {"beltway_road1_project_stage5": "beltway_cobra_stage1"},
    },
    "beltway_poloz_place": {
        "target": "beltway_poloz_buildsite",
        "req_replace": {"beltway_solar_project_stage4": "beltway_solar_stage3"},
    },
    "beltway_tunnel_exit1_place": {
        "target": "beltway_tunnel_exit1_buildsite",
        "req_replace": {"beltway_road14_project_stage8": "beltway_poloz_stage1"},
    },
    "beltway_entry_harbor_place": {
        "target": "beltway_entry_harbor_buildsite",
        "req_replace": {"beltway_tunnel6_project_stage8": "beltway_tunnel_exit1_stage1"},
    },
    "beltway_spiderboat_harbor_place": {
        "target": "beltway_spiderboat_harbor_buildsite",
        "req_replace": {"beltway_entry_harbor_project_stage4": "beltway_entry_harbor_stage1"},
    },
    "beltway_exit_harbor_place": {
        "target": "beltway_exit_harbor_buildsite",
        "req_replace": {"beltway_spiderboat_harbor_project_stage4": "beltway_spiderboat_harbor_stage1"},
    },
    "beltway_tunnel_exit2_place": {
        "target": "beltway_tunnel_exit2_buildsite",
        "req_replace": {"beltway_tunnel5_project_stage14": "beltway_exit_harbor_stage1"},
    },
    "beltway_arena_place": {
        "target": "beltway_arena_buildsite",
        "req_replace": {"beltway_tunnel_exit2_project_stage4": "beltway_tunnel_exit2_stage1"},
    },
    "tunnel_inlet_out_place": {
        "target": "tunnel_inlet_out_buildsite",
        "req_replace": {"beltway_arena_project_stage4": "beltway_arena_stage3"},
    },
    "tunnel_inlet_in_place": {
        "target": "tunnel_inlet_in_buildsite",
        "req_replace": {"beltway_tunnel4_project_stage7": "tunnel_inlet_out"},
    },
    "beltway_aquamarine_place": {
        "target": "beltway_aquamarine_buildsite",
        "req_replace": {"tunnel_inlet_in_project_stage4": "tunnel_inlet_in"},
    },
    "beltway_tunnel_exit5_place": {
        "target": "beltway_tunnel_exit5_buildsite",
        "req_replace": {"beltway_aquamarine_project_stage4": "beltway_aquamarine_stage3"},
    },
    "beltway_entry_aquapolis_place": {
        "target": "beltway_entry_aquapolis_buildsite",
        "req_replace": {"beltway_tunnel3_project_stage4": "beltway_tunnel_exit5_stage1"},
    },
    "beltway_aquapolis_place": {
        "target": "beltway_aquapolis_buildsite",
        "req_replace": {"beltway_entry_aquapolis_project_stage4": "beltway_entry_aquapolis_stage1"},
    },
    "beltway_exit_aquapolis_place": {
        "target": "beltway_exit_aquapolis_buildsite",
        "req_replace": {"beltway_aquapolis_project_stage4": "beltway_aquapolis_stage2"},
    },
    "coral_island_left_exit_place": {
        "target": "coral_island_left_exit_buildsite",
        "req_replace": {"beltway_tunnel2_project_stage4": "beltway_exit_aquapolis_stage1"},
    },
    "bridge_leviathan_place": {
        "target": "bridge_leviathan_buildsite",
        "req_replace": {"beltway_ring_project_stage4": "beltway_ring_stage3"},
    },
    "beltway_geo_quantum_place": {
        "target": "beltway_geo_quantum_buildsite",
        "req_replace": {"beltway_road7_project_stage8": "bridge_leviathan_stage1"},
    },
    "beltway_gelicon_place": {
        "target": "beltway_gelicon_buildsite",
        "req_replace": {"beltway_road8_project_stage5": "beltway_geo_quantum_stage3"},
    },
    "beltway_tiflops_place": {
        "target": "beltway_tiflops_buildsite",
        "req_replace": {"beltway_gelicon_project_stage4": "beltway_gelicon_stage3"},
    },
    "beltway_stone_tunnel_exit_place": {
        "target": "beltway_stone_tunnel_exit_buildsite",
        "req_replace": {"beltway_tiflops_project_stage4": "beltway_tiflops_stage1"},
    },
    "beltway_stone_tunnel_entry_place": {
        "target": "beltway_stone_tunnel_entry_buildsite",
        "req_replace": {"beltway_stone_tunnel_exit_project_stage4": "beltway_stone_tunnel_exit_stage1"},
    },
    "beltway_rinofis_place": {
        "target": "beltway_rinofis_buildsite",
        "req_replace": {"beltway_road9_project_stage5": "beltway_stone_tunnel_entry_stage1"},
    },
    "beltway_boomslang_place": {
        "target": "beltway_boomslang_buildsite",
        "req_replace": {"beltway_road10_project_stage7": "beltway_rinofis_stage1"},
    },
    "beltway_suspension_bridge_entry_place": {
        "target": "beltway_suspension_bridge_entry_buildsite",
        "req_replace": {"beltway_boomslang_project_stage4": "beltway_boomslang_stage1"},
    },
    "beltway_suspension_bridge_entry_buildsite": {
        "req_replace": {"beltway_suspension_bridge_stage1": "beltway_boomslang_stage1"},
    },
    "beltway_suspension_bridge_place": {
        "target": "beltway_suspension_bridge_buildsite",
        "req_replace": {"beltway_suspension_bridge_entry_project_stage4": "beltway_suspension_bridge_entry_stage1"},
    },
    "beltway_suspension_bridge_exit_place": {
        "target": "beltway_suspension_bridge_exit_buildsite",
        "req_replace": {"beltway_suspension_bridge_project_stage4": "beltway_suspension_bridge_stage1"},
    },
    "beltway_smart_place": {
        "target": "beltway_smart_buildsite",
        "req_replace": {"beltway_road11_project_stage4": "beltway_suspension_bridge_exit_stage1"},
    },
    "beltway_greip_bridge_place": {
        "target": "beltway_greip_bridge_buildsite",
        "req_replace": {"beltway_road12_project_stage7": "beltway_smart_stage3"},
        "height": 53,
    },
    "beltway_tunnel_exit4_place": {
        "target": "beltway_tunnel_exit4_buildsite",
        "req_replace": {"beltway_road13_project_stage8": "beltway_greip_bridge_stage2"},
    },
    "coral_island_right_exit_place": {
        "target": "coral_island_right_exit_buildsite",
        "req_replace": {"beltway_tunnel1_project_stage8": "beltway_tunnel_exit4_stage1"},
    },
    "beltway_coral_island_place": {
        "target": "beltway_coral_island_buildsite",
        "req_replace": {"coral_island_right_exit_project_stage4": "coral_island_right_exit_stage1"},
    },
}

# Rev-83782 pairs the 7 classic mainland infrastructure places with
# `moutain_decor_base` background placeholders (`hydroelectric_power_station_back`,
# `water_system_back`, `wwtp_back`, `water_station_back`, `solar_farm_back`,
# `tidal_power_back`, `desalination_plant_back`) whose ABBA2 `753->{754->{755}}`
# hide-if-exists lists (natively read by 4.07 `sqc_city_object_info::read_from`
# at 0x01476d52..0x01476d7c) only name the post-4.07 `project_buildsite_base`
# stages. Without rewiring `753->{754->{755}}` to the 2018 classic stage names,
# the background decor stays spawned on top of the classic buildsite, drawing
# over it and intercepting taps with an empty non-interactive bubble.
CLASSIC_407_DECOR_HIDE_REWIRE: dict[str, tuple[str, ...]] = {
    "hydroelectric_power_station_back": (
        "hps_buildsite",
        "hps_buildsite_real",
        "hps_stage1",
        "hps_stage2",
        "hps_stage3",
        "hps_hydroelectric1",
        "hps_hydroelectric2",
        "hps_hydroelectric3",
        "hps_hydroelectric4",
        "hps_hydroelectric5",
        "hps_hydroelectric6",
    ),
    "water_system_back": (
        "water_system_buildsite",
        "water_system_stage1",
        "water_system_stage2",
        "water_system_stage3",
        "water_system_stage4",
    ),
    "wwtp_back": (
        "wwtp_buildsite",
        "wwtp_stage1",
        "wwtp_stage2",
        "wwtp_stage3",
        "wwtp_stage4",
    ),
    "water_station_back": (
        "water_station_buildsite",
        "water_station_buildsite_real",
        "water_station_stage1",
    ),
    "solar_farm_back": (
        "solar_farm_buildsite",
        "solar_farm_buildsite_real",
        "solar_farm_stage1",
    ),
    "tidal_power_back": (
        "tidal_power_station_buildsite",
        "tidal_power_station_stage1",
        "tidal_power_station_stage2",
        "tidal_power_station_stage3",
        "tidal_power_station_stage4",
    ),
    "desalination_plant_back": (
        "desalination_plant_buildsite",
        "desalination_plant_stage1",
        "desalination_plant_stage2",
        "desalination_plant_stage3",
        "desalination_plant_stage4",
    ),
    # 42 Road Junction / Transport Overpass / Ring Road companion `*_back` decors
    "road_junction_back": (
        "road_junction_buildsite",
        "road_junction_buildsite_real",
        "road_junction",
    ),
    "transport_overpass_back": (
        "transport_overpass_buildsite",
        "transport_overpass",
    ),
    "beltway_ring_back": (
        "beltway_ring_buildsite",
        "beltway_ring_stage1",
        "beltway_ring_stage2",
        "beltway_ring_stage3",
    ),
    "beltway_hoover_bridge_back": (
        "beltway_hoover_bridge_buildsite",
        "beltway_hoover_bridge_stage1",
    ),
    "beltway_novum_back": (
        "beltway_novum_buildsite",
        "beltway_novum_stage1",
        "beltway_novum_stage2",
        "beltway_novum_stage3",
    ),
    "beltway_guron_back": (
        "beltway_guron_buildsite",
        "beltway_guron_stage1",
    ),
    "beltway_krite_back": (
        "beltway_krite_buildsite",
        "beltway_krite_stage1",
    ),
    "beltway_ying_yang_back": (
        "beltway_ying_yang_buildsite",
        "beltway_ying_yang_stage1",
        "beltway_ying_yang_stage2",
        "beltway_ying_yang_stage3",
    ),
    "beltway_costalis_back": (
        "beltway_costalis_buildsite",
        "beltway_costalis_stage1",
        "beltway_costalis_stage2",
        "beltway_costalis_stage3",
    ),
    "beltway_cobra_back": (
        "beltway_cobra_buildsite",
        "beltway_cobra_stage1",
    ),
    "beltway_solar_back": (
        "beltway_solar_buildsite",
        "beltway_solar_stage1",
        "beltway_solar_stage2",
        "beltway_solar_stage3",
    ),
    "beltway_poloz_back": (
        "beltway_poloz_buildsite",
        "beltway_poloz_stage1",
    ),
    "beltway_tunnel_exit1_back": (
        "beltway_tunnel_exit1_buildsite",
        "beltway_tunnel_exit1_stage1",
    ),
    "beltway_entry_harbor_back": (
        "beltway_entry_harbor_buildsite",
        "beltway_entry_harbor_stage1",
    ),
    "beltway_spiderboat_harbor_project_back": (
        "beltway_spiderboat_harbor_buildsite",
        "beltway_spiderboat_harbor_stage1",
    ),
    "beltway_exit_harbor_back": (
        "beltway_exit_harbor_buildsite",
        "beltway_exit_harbor_stage1",
    ),
    "beltway_tunnel_exit2_back": (
        "beltway_tunnel_exit2_buildsite",
        "beltway_tunnel_exit2_stage1",
    ),
    "beltway_arena_back": (
        "beltway_arena_buildsite",
        "beltway_arena_stage1",
        "beltway_arena_stage2",
        "beltway_arena_stage3",
    ),
    "tunnel_inlet_out_back": (
        "tunnel_inlet_out_buildsite",
        "tunnel_inlet_out_buildsite_real",
        "tunnel_inlet_out",
    ),
    "tunnel_inlet_in_back": (
        "tunnel_inlet_in_buildsite",
        "tunnel_inlet_in_buildsite_real",
        "tunnel_inlet_in",
    ),
    "beltway_aquamarine_back": (
        "beltway_aquamarine_buildsite",
        "beltway_aquamarine_stage1",
        "beltway_aquamarine_stage2",
        "beltway_aquamarine_stage3",
    ),
    "beltway_tunnel_exit5_back": (
        "beltway_tunnel_exit5_buildsite",
        "beltway_tunnel_exit5_stage1",
    ),
    "beltway_entry_aquapolis_back": (
        "beltway_entry_aquapolis_buildsite",
        "beltway_entry_aquapolis_stage1",
    ),
    "beltway_aquapolis_back": (
        "beltway_aquapolis_buildsite",
        "beltway_aquapolis_stage1",
        "beltway_aquapolis_stage2",
    ),
    "beltway_exit_aquapolis_back": (
        "beltway_exit_aquapolis_buildsite",
        "beltway_exit_aquapolis_stage1",
    ),
    "coral_island_left_exit_back": (
        "coral_island_left_exit_buildsite",
        "coral_island_left_exit_stage1",
    ),
    "bridge_leviathan_back": (
        "bridge_leviathan_buildsite",
        "bridge_leviathan_stage1",
    ),
    "beltway_geo_quantum_back": (
        "beltway_geo_quantum_buildsite",
        "beltway_geo_quantum_stage1",
        "beltway_geo_quantum_stage2",
        "beltway_geo_quantum_stage3",
    ),
    "beltway_gelicon_back": (
        "beltway_gelicon_buildsite",
        "beltway_gelicon_stage1",
        "beltway_gelicon_stage2",
        "beltway_gelicon_stage3",
    ),
    "beltway_tiflops_back": (
        "beltway_tiflops_buildsite",
        "beltway_tiflops_stage1",
    ),
    "beltway_stone_tunnel_exit_back": (
        "beltway_stone_tunnel_exit_buildsite",
        "beltway_stone_tunnel_exit_stage1",
    ),
    "beltway_stone_tunnel_entry_back": (
        "beltway_stone_tunnel_entry_buildsite",
        "beltway_stone_tunnel_entry_stage1",
    ),
    "beltway_rinofis_back": (
        "beltway_rinofis_buildsite",
        "beltway_rinofis_stage1",
    ),
    "beltway_boomslang_back": (
        "beltway_boomslang_buildsite",
        "beltway_boomslang_stage1",
    ),
    "beltway_suspension_bridge_entry_back": (
        "beltway_suspension_bridge_entry_buildsite",
        "beltway_suspension_bridge_entry_stage1",
    ),
    "beltway_suspension_bridge_back": (
        "beltway_suspension_bridge_buildsite",
        "beltway_suspension_bridge_stage1",
    ),
    "beltway_suspension_bridge_exit_back": (
        "beltway_suspension_bridge_exit_buildsite",
        "beltway_suspension_bridge_exit_stage1",
    ),
    "beltway_smart_back": (
        "beltway_smart_buildsite",
        "beltway_smart_stage1",
        "beltway_smart_stage2",
        "beltway_smart_stage3",
    ),
    "beltway_greip_bridge_back": (
        "beltway_greip_bridge_buildsite",
        "beltway_greip_bridge_stage2",
    ),
    "beltway_tunnel_exit4_back": (
        "beltway_tunnel_exit4_buildsite",
        "beltway_tunnel_exit4_stage1",
    ),
    "coral_island_right_exit_back": (
        "coral_island_right_exit_buildsite",
        "coral_island_right_exit_stage1",
    ),
    "beltway_coral_island_back": (
        "beltway_coral_island_buildsite",
        "beltway_coral_island_stage1",
        "beltway_coral_island_stage2",
    ),
}

# Post-4.07 Room-0 map places & companion backgrounds belonging to systems
# absent in 4.07 (2020 Craft Warehouse, Cargo Truck/Train delivery, and the 20
# post-2020 token-gated `beltway_road1..14` / `beltway_tunnel1..6` Ring Road
# stretches whose connecting highway tiles in `city_options.yml` are rewired
# directly to the upstream classic Ring Road hub stages). Relocate to
# nonexistent room 99 and raise level gate to 99999 so they never auto-spawn,
# render broken tarps, or leave orphaned unclickable background art on Room 0.
POST_407_DISABLED_MAP_PLACES: frozenset[str] = frozenset(
    {
        "craft_materials_shed_place",
        "train_platform_place",
        "train_platform_back",
        "truck_station_place",
        "beltway_road1_place",
        "beltway_road2_place",
        "beltway_road3_place",
        "beltway_road4_place",
        "beltway_road5_place",
        "beltway_road6_place",
        "beltway_road7_place",
        "beltway_road8_place",
        "beltway_road9_place",
        "beltway_road10_place",
        "beltway_road11_place",
        "beltway_road12_place",
        "beltway_road13_place",
        "beltway_road14_place",
        "beltway_tunnel1_place",
        "beltway_tunnel2_place",
        "beltway_tunnel3_place",
        "beltway_tunnel4_place",
        "beltway_tunnel5_place",
        "beltway_tunnel6_place",
    }
)
DISABLED_PLACE_ROOM_ID = 99
DISABLED_PLACE_LEVEL = 99999

# Classic 2018 4.07 railroad & monorail track construction materials.
# Rev-83782 replaced classic `rails` (铁轨, 1 megabuck) + `sleeper` (枕木, 1 megabuck)
# on 67 `railroad_buildsite` segments and `carrying_rail` + `monorail_support`
# on 29 `monorail_buildsite` segments with post-2020 Craft Trade Center materials
# (`trade_center_metall` + `trade_center_wood`). Rewriting keys 11 & 53 back
# in-place restores the authentic 2018 railway/monorail construction economy.
CLASSIC_407_RAIL_MATERIAL_REWIRE: dict[str, dict[str, str]] = {
    "railroad_buildsite": {
        "trade_center_metall": "rails",
        "trade_center_wood": "sleeper",
    },
    "monorail_buildsite": {
        "trade_center_metall": "carrying_rail",
        "trade_center_wood": "monorail_support",
    },
}

# Active `require:` entries in `city_options.yml` (`railroad -> "0" -> map`)
# gating auto-built Ring Road highway & tunnel stretches behind post-2020
# `*_project_stage*` buildsites, collapsed to the upstream classic 2018 hub.
CLASSIC_407_OPTIONS_REQUIRE_REWIRE: dict[str, str] = {
    "beltway_road1_project_stage5": "beltway_cobra_stage1",
    "beltway_road2_project_stage7": "beltway_costalis_stage3",
    "beltway_road4_project_stage8": "beltway_guron_stage1",
    "beltway_road5_project_stage8": "beltway_hoover_bridge_stage1",
    "beltway_road6_project_stage8": "beltway_ring_stage3",
    "beltway_road7_project_stage8": "bridge_leviathan_stage1",
    "beltway_road8_project_stage5": "beltway_geo_quantum_stage3",
    "beltway_road9_project_stage5": "beltway_stone_tunnel_entry_stage1",
    "beltway_road10_project_stage7": "beltway_rinofis_stage1",
    "beltway_road12_project_stage7": "beltway_smart_stage3",
    "beltway_road13_project_stage8": "beltway_greip_bridge_stage2",
    "beltway_road14_project_stage8": "beltway_poloz_stage1",
    "beltway_tunnel2_project_stage4": "beltway_exit_aquapolis_stage1",
    "beltway_tunnel3_project_stage4": "beltway_tunnel_exit5_stage1",
    "beltway_tunnel4_project_stage7": "tunnel_inlet_out",
    "beltway_tunnel5_project_stage14": "beltway_exit_harbor_stage1",
    "beltway_tunnel6_project_stage8": "beltway_tunnel_exit1_stage1",
    "bridge_leviathan_project_stage4": "bridge_leviathan_stage1",
}

# Room-0 territory zone unlock `build_place_class:` entries in `city_hierarchy.yml`
# (`zone_1`, `zone_4`, `zone_8`, `zone_9`) updated from rev-83782 `*_project_buildsite`
# back to their classic 2018 unlock objects.
CLASSIC_407_HIERARCHY_ZONE_UNLOCK_REWIRE: dict[str, str] = {
    "road_junction_project_buildsite": "road_junction_place",
    "transport_overpass_project_buildsite": "transport_overpass_buildsite",
    "tunnel_inlet_out_project_buildsite": "tunnel_inlet_out_buildsite",
    "bridge_leviathan_project_buildsite": "bridge_leviathan_buildsite",
}

# Hierarchy aliases merged into `city_hierarchy_407.yml` so previously placed
# `residential_building_base` houses (e.g. `apartments_honeycomb_stage1`) and
# Ring Road Beltway final stages (`commercial_building_base`) render and behave
# natively in 4.07 instead of turning into brown `"next version"` tarps, while
# remaining hidden from the 4.07 Shop.
HIERARCHY_407_COMPAT_ALIASES: dict[str, tuple[str, ...]] = {
    "house_base": ("residential_building_base",),
    "leisure_base": ("commercial_building_base",),
    # Rev-83782 lists `craft_line_material_base` (superclass of `trade_center_metall`,
    # `trade_center_wood`, and all craft-line materials) under `craft_materials:`,
    # which is NOT registered in 4.07 `sqc_city_class_factory` (only `materials` at
    # 0x013c1168 is, and 4.07's ClassLoader only resolves 1-hop parent lookups).
    # Re-parenting `craft_line_material_base` directly under `materials:` lets 4.07
    # instantiate all rail/monorail/buildsite craft materials natively.
    "materials": ("craft_line_material_base",),
}

REV83782_TO_407_TOP_KEY_MAP: dict[int, int] = {
    72: 71,
    73: 72,
    75: 74,
    76: 75,
    78: 77,
    80: 79,
    81: 80,
    82: 81,
    83: 82,
    84: 83,
    85: 84,
    86: 85,
    87: 86,
    88: 87,
    89: 88,
    90: 89,
    94: 93,
    95: 94,
    96: 95,
    97: 96,
    105: 104,
    106: 105,
    107: 106,
    108: 107,
    109: 108,
    110: 109,
    111: 110,
    113: 112,
    114: 113,
    115: 114,
    116: 115,
    118: 117,
    119: 118,
    120: 119,
    121: 120,
    122: 121,
    124: 123,
    127: 126,
    133: 132,
    134: 131,  # icon_name str (avoids collision with 135 -> 134 i32)
    135: 134,
    136: 135,
    137: 136,
    138: 137,
    139: 138,
    140: 139,
    141: 140,
    143: 142,
    145: 144,
    146: 145,
    148: 147,
    # Verified transport vehicle & transport/research contract key shifts
    # (`sqc_city_bus_info_base::read_from` 0x0154cd4c &
    #  `sqc_city_transport_contract_info_base::read_from` 0x0154de7c):
    #   - 10509..10511 -> 10527..10529 (+18: transport contract metadata)
    #   - 10512 -> 10530 (+18: bus_transport/train_transport passenger/capacity stat)
    #   - 10538 -> 10556 (+18: produce_barn_item e.g. 'bus_transport1'; without this,
    #     city_transport_buy_bus_controller::fill_buses gets "" and leaves the Buy Bus dialog empty)
    #   - 10539..10542 -> 10557..10560 (+18: research/contract tier durations)
    #   - 10543..10546 -> 10561..10564 (+18: research/contract tier quantities)
    #   - 10550 -> 10568 (+18: research contract flag)
    #   - 11072 -> 11074 (+2: bus/train vehicle barn/global flag)
    #   - 11076..11079 -> 11078..11081 (+2: transport contract tier map)
    10509: 10527,
    10510: 10528,
    10511: 10529,
    10512: 10530,
    10538: 10556,
    10539: 10557,
    10543: 10561,
    10550: 10568,
    11072: 11074,
    11076: 11078,
    # Verified `sqc_railroad_buildsite_base_info::read_from_abba2` (0x0153c57a):
    #   - 11112 -> 11122 (+10: `railroad_tags` / `beltway_road_tags` / `pipe_tags`
    #     on 226 railroad/beltway/pipe buildsites; 11122 is unused in rev-83782).
    11112: 11122,
    # Verified Uber Telecom (`city_uber_telecom_info::read_from` 0x015947fc),
    # GSM upgrade (`city_population_picker_up_base_info::read_from` 0x01595c24),
    # and collection buff (`0x0140449c`) object property key shifts:
    #   - 11367 -> 11388 (+21: coins_limit on population_picker_base)
    #   - 11380 -> 11401 (+21: population_to_coins_ratio on population_picker_base)
    #   - 11381 -> 11402 (+21: gsm resource name on population_picker_base)
    #   - 11382 -> 11403 (+21: gsm resource count on population_picker_base)
    #   - 11383 -> 11404 (+21: population_picker_increase_limit on population_picker_up_base)
    #   - 11384 -> 11405 (+21: population_picker_increase_ratio on population_picker_up_base)
    #   - 11640 -> 11658 (+18: collection buff block on railway_up_base etc.)
    11367: 11388,
    11380: 11401,
    11381: 11402,
    11382: 11403,
    11383: 11404,
    11384: 11405,
    11640: 11658,
}

# Verified nested sub-key remappings keyed by original rev-83782 top-level key.
# Each entry maps old_child_key -> (new_child_key, optional_grandchild_map).
REV83782_TO_407_NESTED_KEY_SPEC: dict[int, dict[int, tuple[int, dict[int, int] | None]]] = {
    73: {74: (73, None)},
    76: {77: (76, None)},
    94: {93: (92, {91: 90, 92: 91})},
    111: {112: (111, None)},
    146: {147: (146, None)},
    10539: {10540: (10558, {10541: 10559, 10542: 10560})},
    10543: {10544: (10562, {10545: 10563, 10546: 10564})},
    11076: {11077: (11079, {11078: 11080, 11079: 11081})},
}

# Verified deep-nested subtree key remappings keyed by original rev-83782
# top-level object key (rewritten via REV83782_TO_407_TOP_KEY_MAP, keeping
# repeated passes strictly idempotent).
REV83782_TO_407_SUBTREE_KEY_SPEC: dict[int, dict[int, int]] = {
    # Collection buff tree (`0x0140449c`: 11640->11658 root, 11641..11647 -> 11659..11665)
    11640: {k: k + 18 for k in range(11641, 11648)},
}

# Verified key-ID shift inside global config (`root_key == 10200`) transport
# section (`10505` -> `10523`) between rev-83782 and Megapolis 4.07 (`libaCity.so`):
#   - `city_transport_config::read_from` (0x015c3fa8): 10505..10508 -> 10523..10526 (+18)
#   - `city_transport_config::read_regions_map` (0x015c2470): 10276..10279 -> 10266..10269 (-10)
#   - `sqc_city_bus_config::read_from` (0x015c3810) & helpers (0x015c2554..0x015c363c):
#     - 10264..10275 -> 10254..10265 (-10: default_region, distance_matrix, tier_multipliers)
#     - 10295 -> 10285 (-10: friend_expire_interval / repair_timeout)
#     - 10311 -> 10301 (-10: design_department)
#     - 11023..11026, 11034..11041: unchanged (+0)
#     - 11082 -> 11084 (+2: 8-byte transport flag array)
#     - 11106..11111 -> 11116..11121 (+10), 11148 -> 11158 (+10),
#       11152..11155 -> 11162..11165 (+10), 11286..11289 -> 11296..11299 (+10)
#     - 11346..11353 -> 11366..11373 (+20)
# Without remapping `10505 -> 10523`, 4.07 leaves its transport config map empty
# (`can't get transport config for transport type: 'bus'`), causing
# `city_transport_station_route_dlg::create_route_select_cell` (0x0113d590) to
# abort before creating the green `选择` route button on unselected friends.
GLOBAL_CONFIG_ROOT_KEY = 10200
GLOBAL_CONFIG_SOCNET_KEY = 10201
GLOBAL_CONFIG_ENV_KEY = 10203
TRANSPORT_CONFIG_ROOT_KEY_REV83782 = 10505
UNIQUE_COLLECTIONS_CONFIG_ROOT_KEY_REV83782 = 11356
UBER_TELECOM_CONFIG_ROOT_KEY_REV83782 = 11368

# Verified key-ID shifts inside global config (`10200 -> 10201 -> 10203`) for
# unique collections (`gsm_collection` + `railway_collection`) and Uber Telecom
# (`population_pick_config` 10-zone cellular signal tower mapping):
#   - `unique_collections_config::read_from` (0x015a6e70),
#     `read_gsm_collection_from` (0x015a786c), `read_railway_collection_from`
#     (0x015a829c), `read_common_collection_section_from` (0x015a8890):
#       11356..11366 -> 11377..11387 (+21), 11385..11391 -> 11406..11412 (+21),
#       11539..11540 -> 11557..11558 (+18), 11648..11652 -> 11666..11670 (+18).
#     Without remapping, 4.07 logs `[ unique_collections_config::read_from ]
#     can't open collections config section for sqsocial:prod` and leaves both
#     `gsm_collection` (Lv.39) and `railway_collection` (Lv.24) unconfigured.
#   - `sqc_uber_telecom_config::read_from` (0x01594f38..0x01595042):
#       11368..11371 -> 11389..11392 (+21), 11373..11379 -> 11394..11400 (+21).
#     Without remapping, 4.07 leaves its 10-zone signal-tower mapping empty.
REV83782_TO_407_UNIQUE_COLLECTIONS_KEY_MAP: dict[int, int] = {
    **{k: k + 21 for k in range(11356, 11367)},
    **{k: k + 21 for k in range(11385, 11392)},
    11539: 11557,
    11540: 11558,
    **{k: k + 18 for k in range(11648, 11653)},
}

REV83782_TO_407_UBER_TELECOM_CONFIG_KEY_MAP: dict[int, int] = {
    **{k: k + 21 for k in range(11368, 11372)},
    **{k: k + 21 for k in range(11373, 11380)},
}

# `city_received_gift_config::read_from` (`libaCity.so` 0x013f696c..0x013f6a3e)
# reads `key 11114 -> { key 11115: i32(version) }` inside each `10200 -> 10201 -> 10203`
# global config dict. `city_abstract_page_dlg::on_init_dialog` (0x00f593fc..0x00f5941c)
# enables unconditional move-to-barn mode in `新礼物` (`city_received_dlg`, button
# type 15 `city_cell_button_move_to_barn` -> `barn_gift`, plus bottom `Move all to
# barn` -> `all_gifts_to_barn`) iff `1 <= version <= 22480` (4.07 APK build number).
# Rev-83782 removed key 11114, causing version to default to 0 and greying out
# materials not needed by an active buildsite (`*CityNoBuildsiteToApplyToErr`).
RECEIVED_GIFT_CONFIG_KEY = 11114
RECEIVED_GIFT_CONFIG_VERSION_KEY = 11115
RECEIVED_GIFT_CONFIG_407_VERSION = 1

# Authentic 2018 4.07 Ring Road (Beltway) global transport config (`rk=10200 ->
# 10201 -> 10203 -> 10523 -> 10524 -> {10525: "beltway", 10526: {...}}`).
# Rev-83782 removed the `"beltway"` entry from `city_transport_config` (leaving
# only `bus`, `train`, `gambling_train`, `mining_trains`), causing 4.07's
# `city_beltways_controller` (`0x01166486`) to abort immediately and render all
# 10 Ring Road hub pills, zone labels, and progress totals blank.
TRANSPORT_CONFIG_ROOT_KEY_407 = 10523
TRANSPORT_CONFIG_ENTRY_KEY_407 = 10524
TRANSPORT_CONFIG_TYPE_KEY_407 = 10525
TRANSPORT_CONFIG_BODY_KEY_407 = 10526
BELTWAY_TRANSPORT_TYPE = "beltway"

BELTWAY_ROOMS_LOCATIONS_KEY = 11177
BELTWAY_ROOM_ID_KEY = 11178
BELTWAY_LOCATIONS_LIST_KEY = 11179
BELTWAY_LOCATION_ENTRY_KEY = 11180
BELTWAY_ZONE_ID_KEY = 11181
BELTWAY_STATION_TAG_KEY = 11182

BELTWAY_PROFIT_COEFS_KEY = 11191
BELTWAY_PROFIT_ROOM_ID_KEY = 11192
BELTWAY_PROFIT_ZONE_ENTRY_KEY = 11193
BELTWAY_PROFIT_ZONE_ID_KEY = 11194
BELTWAY_PROFIT_SIZES_LIST_KEY = 11195
BELTWAY_PROFIT_SIZE_ENTRY_KEY = 11196
BELTWAY_PROFIT_BOUND_SIZE_KEY = 11197
BELTWAY_PROFIT_COEF_VALUE_KEY = 11198  # wire tag 0x49 (4-byte LE float array)

BELTWAY_ROUTES_ROOM_KEY = 11034
BELTWAY_ROUTES_ROOM_ID_KEY = 11035
BELTWAY_ROUTES_FROM_ENTRY_KEY = 11036
BELTWAY_ROUTES_FROM_TAG_KEY = 11037
BELTWAY_ROUTES_TO_LIST_KEY = 11038
BELTWAY_ROUTES_TO_ENTRY_KEY = 11039
BELTWAY_ROUTES_TO_TAG_KEY = 11040
BELTWAY_ROUTES_ROAD_TAG_KEY = 11041

# 10 Room-0 Ring Road zones (`zone_id` 1..10 -> `station_tag`), cross-verified
# against `beltway_map_dlg.lua :: scheme_zone_association`,
# `beltway_map_dlg_tablet.json`, and `city_hierarchy_407.yml :: room_0`.
BELTWAY_ROOM0_ZONE_STATIONS: tuple[tuple[int, str], ...] = (
    (1, "beltway_ring"),
    (2, "beltway_ying_yang"),
    (3, "beltway_solar"),
    (4, "beltway_aquamarine"),
    (5, "beltway_gelicon"),
    (6, "beltway_smart"),
    (7, "beltway_novum"),
    (8, "beltway_costalis"),
    (9, "beltway_arena"),
    (10, "beltway_geo_quantum"),
)

# Max stage (`stage3`) hub `profit_coef` (`key 109->108`, `[info+648]`) per
# station, injected onto unbuilt `beltway_<hub>_back` decors so
# `maximum_profit_coef` in `city_beltways_controller` reflects all 10 hubs
# accurately before unlock.
BELTWAY_HUB_MAX_PROFIT_COEF: dict[str, float] = {
    "beltway_ring": 0.24,
    "beltway_ying_yang": 0.24,
    "beltway_solar": 0.34,
    "beltway_aquamarine": 0.36,
    "beltway_gelicon": 0.24,
    "beltway_smart": 0.34,
    "beltway_novum": 0.25,
    "beltway_costalis": 0.34,
    "beltway_arena": 0.34,
    "beltway_geo_quantum": 0.34,
}

# Room-0 zone expansion profit bonuses (`bound_size` 9..41 step 2 -> +1%..+17%).
# Small +1e-4 bias prevents IEEE-754 float32 * 100.0f from truncating down by 1%
# in `vcvt.s32.f32` (`city_beltways_controller` 0x011669dc).
BELTWAY_ROOM0_ZONE_PROFIT_COEFS: tuple[tuple[int, float], ...] = tuple(
    (size, round((idx + 1) * 0.01 + 0.0001, 4))
    for idx, size in enumerate(range(9, 43, 2))
)

# All 10 bidirectional Ring Road highway segments verified from `city_options.yml`.
BELTWAY_ROOM0_ROUTE_EDGES: tuple[tuple[str, str, str], ...] = (
    ("beltway_solar", "beltway_costalis", "beltway_solar_costalis"),
    ("beltway_costalis", "beltway_ying_yang", "beltway_costalis_ying_yang"),
    ("beltway_ying_yang", "beltway_novum", "beltway_ying_yang_novum"),
    ("beltway_novum", "beltway_ring", "beltway_novum_ring"),
    ("beltway_ring", "beltway_gelicon", "beltway_ring_gelicon"),
    ("beltway_gelicon", "beltway_smart", "beltway_gelicon_smart"),
    ("beltway_smart", "beltway_aquamarine", "beltway_smart_aquamarine"),
    ("beltway_aquamarine", "beltway_arena", "beltway_aquamarine_arena"),
    ("beltway_arena", "beltway_solar", "beltway_arena_solar"),
    ("beltway_ring", "beltway_geo_quantum", "beltway_ring_geo_quantum"),
)

# `sqc::info::city_beltway_info::read_from` (`0x0154f45c`) reads `coins_limit`
# from key 11189 (`i32`) and `station_tag` from key 11190 (`str`), shifted +10
# from rev-83782's 11179 / 11180 on all 50 `beltway_transportation_base`
# objects. On `beltway_smart_stage1..3`, rev-83782 already uses dict key 11189
# (`[(11190, 'traffic_management')]`); relocate that dict key to unused 11199
# before remapping scalar 11179->11189 and 11180->11190.
BELTWAY_COINS_LIMIT_REV83782_KEY = 11179
BELTWAY_COINS_LIMIT_407_KEY = 11189
BELTWAY_STATION_TAG_REV83782_KEY = 11180
BELTWAY_STATION_TAG_407_KEY = 11190
BELTWAY_COLLIDING_DICT_407_KEY = 11199
BELTWAY_PROFIT_COEF_407_KEY = 108

BELTWAY_BACK_TO_STATION: dict[str, str] = {
    f"{tag}_back": tag for _zid, tag in BELTWAY_ROOM0_ZONE_STATIONS
}
BELTWAY_PLACE_TO_STATION: dict[str, str] = {
    f"{tag}_place": tag for _zid, tag in BELTWAY_ROOM0_ZONE_STATIONS
}

REV83782_TO_407_TRANSPORT_CONFIG_KEY_MAP: dict[int, int] = {
    10505: 10523,
    10506: 10524,
    10507: 10525,
    10508: 10526,
    **{k: k - 10 for k in range(10264, 10280)},
    10295: 10285,
    10311: 10301,
    11082: 11084,
    **{k: k + 10 for k in range(11106, 11112)},
    11148: 11158,
    **{k: k + 10 for k in range(11152, 11156)},
    **{k: k + 10 for k in range(11286, 11290)},
    **{k: k + 20 for k in range(11346, 11354)},
}

_SCALAR_SIZES: dict[int, int] = {
    0x01: 1,  # bool
    0x02: 1,  # u8
    0x04: 4,  # i32
    0x05: 4,  # f32
    0x06: 8,  # i64
    0x08: 4,  # string index (u32)
    0x09: 1,  # byte
    0x10: 8,  # f64
}


def _read_count(buf: memoryview | bytes | bytearray, pos: int, size_bits: int) -> tuple[int, int]:
    if size_bits == 0x40:
        return buf[pos], pos + 1
    if size_bits == 0x80:
        return struct.unpack_from("<H", buf, pos)[0], pos + 2
    return struct.unpack_from("<I", buf, pos)[0], pos + 4


def _skip_abba2_value(buf: memoryview | bytes | bytearray, pos: int) -> int:
    tag = buf[pos]
    pos += 1
    size_bits = tag & 0xC0
    base_type = tag & 0x3F
    if size_bits == 0:
        size = _SCALAR_SIZES.get(base_type)
        if size is None:
            raise ValueError(f"Unknown abba v2 scalar tag 0x{tag:02x} at offset {pos - 1}")
        return pos + size
    cnt, pos = _read_count(buf, pos, size_bits)
    if base_type == 0x00:
        for _ in range(cnt):
            pos += 2  # u16 key
            pos = _skip_abba2_value(buf, pos)
        return pos
    elem_size = _SCALAR_SIZES.get(base_type)
    if elem_size is None:
        raise ValueError(f"Unknown abba v2 array tag 0x{tag:02x} at offset {pos - 1}")
    return pos + cnt * elem_size


def _locate_string_table(buf: bytes | bytearray) -> tuple[int, list[int]]:
    """Locate the abba v2 string pool and offset array inside root key 500."""
    if len(buf) < 12 or buf[:4] != b"abba" or struct.unpack_from("<I", buf, 4)[0] != 2:
        raise ValueError("Input is not an abba v2 binary")
    pos = 8
    tag = buf[pos]
    pos += 1
    if (tag & 0x3F) != 0x00 or (tag & 0xC0) == 0:
        raise ValueError("Root node of abba v2 is not a dictionary")
    cnt, pos = _read_count(buf, pos, tag & 0xC0)
    pool_start: int | None = None
    offsets: list[int] | None = None
    for _ in range(cnt):
        key = struct.unpack_from("<H", buf, pos)[0]
        pos += 2
        if key == 500:
            sub_tag = buf[pos]
            pos += 1
            sub_cnt, pos = _read_count(buf, pos, sub_tag & 0xC0)
            for _ in range(sub_cnt):
                sk = struct.unpack_from("<H", buf, pos)[0]
                pos += 2
                vtag = buf[pos]
                pos += 1
                vcnt, pos = _read_count(buf, pos, vtag & 0xC0)
                if sk == 1:
                    pool_start = pos
                    pos += vcnt
                elif sk == 2:
                    elem_sz = _SCALAR_SIZES[vtag & 0x3F]
                    total_bytes = vcnt * elem_sz
                    offsets = list(struct.unpack_from(f"<{total_bytes // 4}I", buf, pos))
                    pos += total_bytes
                else:
                    pos = _skip_abba2_value(buf, pos - 1)
            break
        pos = _skip_abba2_value(buf, pos)
    if pool_start is None or offsets is None:
        raise ValueError("Could not locate string pool (key 500) in abba v2 binary")
    return pool_start, offsets


def _remap_nested_dict_keys(
    raw: bytearray,
    pos: int,
    spec: dict[int, tuple[int, dict[int, int] | None]],
    remapped_nested: dict[str, int],
) -> tuple[int, int]:
    """Remap known shifted sub-keys inside a dict value in-place, returning (new_pos, count)."""
    tag = raw[pos]
    size_bits = tag & 0xC0
    base_type = tag & 0x3F
    if base_type != 0x00 or size_bits == 0:
        return _skip_abba2_value(raw, pos), 0
    pos += 1
    cnt, pos = _read_count(raw, pos, size_bits)
    remapped = 0
    for _ in range(cnt):
        ck_off = pos
        ck = struct.unpack_from("<H", raw, ck_off)[0]
        pos += 2
        rule = spec.get(ck)
        if rule is not None:
            new_ck, grand_map = rule
            struct.pack_into("<H", raw, ck_off, new_ck)
            remapped += 1
            tag_name = f"{ck}->{new_ck}"
            remapped_nested[tag_name] = remapped_nested.get(tag_name, 0) + 1
            if grand_map is not None:
                grand_spec = {gk: (gnk, None) for gk, gnk in grand_map.items()}
                pos, sub_remapped = _remap_nested_dict_keys(raw, pos, grand_spec, remapped_nested)
                remapped += sub_remapped
                continue
        pos = _skip_abba2_value(raw, pos)
    return pos, remapped


def _remap_abba2_subtree_keys(
    raw: bytearray,
    pos: int,
    key_map: dict[int, int],
    remapped_counts: dict[str, int],
) -> tuple[int, int]:
    """Recursively remap dictionary keys inside an abba v2 value in-place."""
    tag = raw[pos]
    size_bits = tag & 0xC0
    base_type = tag & 0x3F
    if base_type != 0x00 or size_bits == 0:
        return _skip_abba2_value(raw, pos), 0
    pos += 1
    cnt, pos = _read_count(raw, pos, size_bits)
    remapped = 0
    for _ in range(cnt):
        ck_off = pos
        ck = struct.unpack_from("<H", raw, ck_off)[0]
        pos += 2
        new_ck = key_map.get(ck)
        if new_ck is not None and new_ck != ck:
            struct.pack_into("<H", raw, ck_off, new_ck)
            remapped += 1
            tag_name = f"{ck}->{new_ck}"
            remapped_counts[tag_name] = remapped_counts.get(tag_name, 0) + 1
        pos, sub_remapped = _remap_abba2_subtree_keys(raw, pos, key_map, remapped_counts)
        remapped += sub_remapped
    return pos, remapped


def _remap_global_config_sections(
    raw: bytearray,
    pos: int,
    remapped_transport: dict[str, int],
    remapped_collections: dict[str, int],
    remapped_uber_telecom: dict[str, int],
) -> tuple[int, int, int, int]:
    """Remap shifted rev-83782 global config sections inside `10200 -> 10201 -> 10203`.

    Handles three sentinel-headed sections in-place:
      - `10505 -> 10523`: `city_transport_config`
      - `11356 -> 11377`: `unique_collections_config` (`gsm_collection`, `railway_collection`)
      - `11368 -> 11389`: `sqc_uber_telecom_config` (`population_pick_config`)

    Strictly scoped to direct children of `10200 -> 10201 -> 10203` and keyed
    by rev-83782 sentinel root IDs that are rewritten on pass 1, keeping
    repeated runs strictly idempotent.
    """
    tag = raw[pos]
    size_bits = tag & 0xC0
    base_type = tag & 0x3F
    if base_type != 0x00 or size_bits == 0:
        return _skip_abba2_value(raw, pos), 0, 0, 0
    cnt, p = _read_count(raw, pos + 1, size_bits)
    n_tc = 0
    n_uc = 0
    n_ut = 0
    for _ in range(cnt):
        k = struct.unpack_from("<H", raw, p)[0]
        p += 2
        if k != GLOBAL_CONFIG_SOCNET_KEY:
            p = _skip_abba2_value(raw, p)
            continue
        stag = raw[p]
        if (stag & 0x3F) != 0x00 or (stag & 0xC0) == 0:
            p = _skip_abba2_value(raw, p)
            continue
        scnt, p = _read_count(raw, p + 1, stag & 0xC0)
        for _ in range(scnt):
            sk = struct.unpack_from("<H", raw, p)[0]
            p += 2
            if sk != GLOBAL_CONFIG_ENV_KEY:
                p = _skip_abba2_value(raw, p)
                continue
            etag = raw[p]
            if (etag & 0x3F) != 0x00 or (etag & 0xC0) == 0:
                p = _skip_abba2_value(raw, p)
                continue
            ecnt, p = _read_count(raw, p + 1, etag & 0xC0)
            for _ in range(ecnt):
                ek_off = p
                ek = struct.unpack_from("<H", raw, ek_off)[0]
                p += 2
                if ek == TRANSPORT_CONFIG_ROOT_KEY_REV83782:
                    new_ek = REV83782_TO_407_TRANSPORT_CONFIG_KEY_MAP[ek]
                    struct.pack_into("<H", raw, ek_off, new_ek)
                    tag_name = f"{ek}->{new_ek}"
                    remapped_transport[tag_name] = remapped_transport.get(tag_name, 0) + 1
                    p, sub = _remap_abba2_subtree_keys(
                        raw, p, REV83782_TO_407_TRANSPORT_CONFIG_KEY_MAP, remapped_transport
                    )
                    n_tc += 1 + sub
                elif ek == UNIQUE_COLLECTIONS_CONFIG_ROOT_KEY_REV83782:
                    new_ek = REV83782_TO_407_UNIQUE_COLLECTIONS_KEY_MAP[ek]
                    struct.pack_into("<H", raw, ek_off, new_ek)
                    tag_name = f"{ek}->{new_ek}"
                    remapped_collections[tag_name] = remapped_collections.get(tag_name, 0) + 1
                    p, sub = _remap_abba2_subtree_keys(
                        raw, p, REV83782_TO_407_UNIQUE_COLLECTIONS_KEY_MAP, remapped_collections
                    )
                    n_uc += 1 + sub
                elif ek == UBER_TELECOM_CONFIG_ROOT_KEY_REV83782:
                    new_ek = REV83782_TO_407_UBER_TELECOM_CONFIG_KEY_MAP[ek]
                    struct.pack_into("<H", raw, ek_off, new_ek)
                    tag_name = f"{ek}->{new_ek}"
                    remapped_uber_telecom[tag_name] = remapped_uber_telecom.get(tag_name, 0) + 1
                    p, sub = _remap_abba2_subtree_keys(
                        raw, p, REV83782_TO_407_UBER_TELECOM_CONFIG_KEY_MAP, remapped_uber_telecom
                    )
                    n_ut += 1 + sub
                else:
                    p = _skip_abba2_value(raw, p)
    return p, n_tc, n_uc, n_ut


def _encode_dict_header(count: int) -> bytes:
    if count <= 0xFF:
        return struct.pack("<BB", 0x40, count)
    if count <= 0xFFFF:
        return struct.pack("<BH", 0x80, count)
    return struct.pack("<BI", 0xC0, count)


def _encode_array_header(base_type: int, count: int) -> bytes:
    bt = base_type & 0x3F
    if count <= 0xFF:
        return struct.pack("<BB", 0x40 | bt, count)
    if count <= 0xFFFF:
        return struct.pack("<BH", 0x80 | bt, count)
    return struct.pack("<BI", 0xC0 | bt, count)


def _encode_abba2_dict(items: list[tuple[int, bytes]]) -> bytes:
    body = b"".join(struct.pack("<H", k) + v for k, v in items)
    return _encode_dict_header(len(items)) + body


def _extend_string_table_entry(
    raw: bytes | bytearray,
    entry_start: int,
    entry_end: int,
    extra_strings: list[str],
) -> bytes:
    """Append new UTF-8 strings to root key 500 while preserving all existing indices."""
    if not extra_strings:
        return bytes(raw[entry_start:entry_end])
    pos = entry_start
    root_key = struct.unpack_from("<H", raw, pos)[0]
    pos += 2
    if root_key != 500:
        raise ValueError(f"Expected root key 500 at {entry_start}, got {root_key}")
    sub_tag = raw[pos]
    pos += 1
    sub_cnt, pos = _read_count(raw, pos, sub_tag & 0xC0)

    pool_bytes: bytearray | None = None
    pool_bt = 0x09
    offsets_raw: bytearray | None = None
    offsets_bt = 0x09
    other_children: list[tuple[int, bytes]] = []

    for _ in range(sub_cnt):
        sk = struct.unpack_from("<H", raw, pos)[0]
        pos += 2
        v_start = pos
        vtag = raw[pos]
        pos += 1
        vcnt, pos = _read_count(raw, pos, vtag & 0xC0)
        bt = vtag & 0x3F
        if sk == 1:
            pool_bt = bt
            pool_bytes = bytearray(raw[pos : pos + vcnt])
            pos += vcnt
        elif sk == 2:
            offsets_bt = bt
            elem_sz = _SCALAR_SIZES[bt]
            total_bytes = vcnt * elem_sz
            offsets_raw = bytearray(raw[pos : pos + total_bytes])
            pos += total_bytes
        else:
            v_end = _skip_abba2_value(raw, v_start)
            other_children.append((sk, bytes(raw[v_start:v_end])))
            pos = v_end

    if pool_bytes is None or offsets_raw is None:
        raise ValueError("Malformed root key 500 string table")

    for s in extra_strings:
        new_off = len(pool_bytes)
        pool_bytes += s.encode("utf-8") + b"\x00"
        offsets_raw += struct.pack("<I", new_off)

    offsets_elem_sz = _SCALAR_SIZES[offsets_bt]
    rebuilt_children: list[tuple[int, bytes]] = [
        (1, _encode_array_header(pool_bt, len(pool_bytes)) + bytes(pool_bytes)),
        (2, _encode_array_header(offsets_bt, len(offsets_raw) // offsets_elem_sz) + bytes(offsets_raw)),
    ]
    rebuilt_children.extend(other_children)
    return struct.pack("<H", 500) + _encode_abba2_dict(rebuilt_children)


def _build_beltway_transport_config_entry(ensure_str_idx: Any) -> bytes:
    """Encode the 4.07 `"beltway"` entry (`10524 -> {10525, 10526}`) for `city_transport_config`."""
    enc_i32 = lambda v: struct.pack("<Bi", 0x04, int(v))
    enc_str = lambda s: struct.pack("<BI", 0x08, int(ensure_str_idx(s)))
    enc_f32_arr = lambda f: struct.pack("<BBf", 0x49, 4, float(f))

    # 1. `11177` rooms_locations (`0x015c2a0c` -> `0x014756fc`): room 0 -> 10 zones
    loc_entries = [
        (
            BELTWAY_LOCATION_ENTRY_KEY,
            _encode_abba2_dict(
                [
                    (BELTWAY_ZONE_ID_KEY, enc_i32(zone_id)),
                    (BELTWAY_STATION_TAG_KEY, enc_str(station_tag)),
                ]
            ),
        )
        for zone_id, station_tag in BELTWAY_ROOM0_ZONE_STATIONS
    ]
    rooms_locations_val = _encode_abba2_dict(
        [
            (BELTWAY_ROOM_ID_KEY, enc_i32(0)),
            (BELTWAY_LOCATIONS_LIST_KEY, _encode_abba2_dict(loc_entries)),
        ]
    )

    # 2. `11191` zone_profit_coefs (`0x015c2cb4` -> `0x015c54cc`): room 0 -> 10 zones x sizes 9..41
    sizes_dict_bytes = _encode_abba2_dict(
        [
            (
                BELTWAY_PROFIT_SIZE_ENTRY_KEY,
                _encode_abba2_dict(
                    [
                        (BELTWAY_PROFIT_BOUND_SIZE_KEY, enc_i32(sz)),
                        (BELTWAY_PROFIT_COEF_VALUE_KEY, enc_f32_arr(coef)),
                    ]
                ),
            )
            for sz, coef in BELTWAY_ROOM0_ZONE_PROFIT_COEFS
        ]
    )
    profit_room_items: list[tuple[int, bytes]] = [(BELTWAY_PROFIT_ROOM_ID_KEY, enc_i32(0))]
    for zone_id, _station_tag in BELTWAY_ROOM0_ZONE_STATIONS:
        profit_room_items.append(
            (
                BELTWAY_PROFIT_ZONE_ENTRY_KEY,
                _encode_abba2_dict(
                    [
                        (BELTWAY_PROFIT_ZONE_ID_KEY, enc_i32(zone_id)),
                        (BELTWAY_PROFIT_SIZES_LIST_KEY, sizes_dict_bytes),
                    ]
                ),
            )
        )
    zone_profit_coefs_val = _encode_abba2_dict(profit_room_items)

    # 3. `11034` routes (`0x015c346c`): room 0 bidirectional Ring Road adjacency graph
    adj: dict[str, list[tuple[str, str]]] = {tag: [] for _zid, tag in BELTWAY_ROOM0_ZONE_STATIONS}
    for a, b, road_tag in BELTWAY_ROOM0_ROUTE_EDGES:
        adj[a].append((b, road_tag))
        adj[b].append((a, road_tag))
    routes_room_items: list[tuple[int, bytes]] = [(BELTWAY_ROUTES_ROOM_ID_KEY, enc_i32(0))]
    for _zid, from_tag in BELTWAY_ROOM0_ZONE_STATIONS:
        to_entries = [
            (
                BELTWAY_ROUTES_TO_ENTRY_KEY,
                _encode_abba2_dict(
                    [
                        (BELTWAY_ROUTES_TO_TAG_KEY, enc_str(to_tag)),
                        (BELTWAY_ROUTES_ROAD_TAG_KEY, enc_str(road_tag)),
                    ]
                ),
            )
            for to_tag, road_tag in adj[from_tag]
        ]
        routes_room_items.append(
            (
                BELTWAY_ROUTES_FROM_ENTRY_KEY,
                _encode_abba2_dict(
                    [
                        (BELTWAY_ROUTES_FROM_TAG_KEY, enc_str(from_tag)),
                        (BELTWAY_ROUTES_TO_LIST_KEY, _encode_abba2_dict(to_entries)),
                    ]
                ),
            )
        )
    routes_val = _encode_abba2_dict(routes_room_items)

    beltway_body = _encode_abba2_dict(
        [
            (BELTWAY_ROOMS_LOCATIONS_KEY, rooms_locations_val),
            (BELTWAY_PROFIT_COEFS_KEY, zone_profit_coefs_val),
            (BELTWAY_ROUTES_ROOM_KEY, routes_val),
        ]
    )
    return struct.pack("<H", TRANSPORT_CONFIG_ENTRY_KEY_407) + _encode_abba2_dict(
        [
            (TRANSPORT_CONFIG_TYPE_KEY_407, enc_str(BELTWAY_TRANSPORT_TYPE)),
            (TRANSPORT_CONFIG_BODY_KEY_407, beltway_body),
        ]
    )


def _transport_config_has_type(
    raw: bytearray,
    tc_val_start: int,
    get_str: Any,
    target_type: str,
) -> bool:
    tag = raw[tc_val_start]
    if (tag & 0x3F) != 0x00 or (tag & 0xC0) == 0:
        return False
    cnt, pos = _read_count(raw, tc_val_start + 1, tag & 0xC0)
    for _ in range(cnt):
        k = struct.unpack_from("<H", raw, pos)[0]
        pos += 2
        v_end = _skip_abba2_value(raw, pos)
        if k == TRANSPORT_CONFIG_ENTRY_KEY_407:
            etag = raw[pos]
            if (etag & 0x3F) == 0x00 and (etag & 0xC0) != 0:
                ecnt, epos = _read_count(raw, pos + 1, etag & 0xC0)
                for _ in range(ecnt):
                    sk = struct.unpack_from("<H", raw, epos)[0]
                    epos += 2
                    if sk == TRANSPORT_CONFIG_TYPE_KEY_407 and raw[epos] == 0x08:
                        s_idx = struct.unpack_from("<I", raw, epos + 1)[0]
                        if get_str(s_idx) == target_type:
                            return True
                    epos = _skip_abba2_value(raw, epos)
        pos = v_end
    return False


def _inject_global_config_additions(
    raw: bytearray,
    gc_val_start: int,
    gc_val_end: int,
    *,
    get_str: Any,
    ensure_str_idx: Any,
) -> tuple[bytes, int, int]:
    """Ensure every `10200 -> 10201 -> 10203` dict contains:

    1. `11114 -> {11115: i32(1)}` (`city_received_gift_config` move-to-barn).
    2. `"beltway"` entry inside `10523` (`city_transport_config`) when `10523`
       is present and lacks `"beltway"`.

    Strictly idempotent on repeated passes.
    """
    tag = raw[gc_val_start]
    if (tag & 0x3F) != 0x00 or (tag & 0xC0) == 0:
        return bytes(raw[gc_val_start:gc_val_end]), 0, 0
    cnt, pos = _read_count(raw, gc_val_start + 1, tag & 0xC0)
    out = bytearray(raw[gc_val_start:pos])
    gift_injected = 0
    beltway_injected = 0
    gift_cfg_kv = struct.pack(
        "<HBBHBi",
        RECEIVED_GIFT_CONFIG_KEY,
        0x40,
        1,
        RECEIVED_GIFT_CONFIG_VERSION_KEY,
        0x04,
        RECEIVED_GIFT_CONFIG_407_VERSION,
    )
    beltway_entry_kv: bytes | None = None

    for _ in range(cnt):
        k = struct.unpack_from("<H", raw, pos)[0]
        pos += 2
        val_start = pos
        val_end = _skip_abba2_value(raw, val_start)
        pos = val_end
        out += struct.pack("<H", k)
        if k != GLOBAL_CONFIG_SOCNET_KEY:
            out += raw[val_start:val_end]
            continue
        stag = raw[val_start]
        if (stag & 0x3F) != 0x00 or (stag & 0xC0) == 0:
            out += raw[val_start:val_end]
            continue
        scnt, spos = _read_count(raw, val_start + 1, stag & 0xC0)
        out += raw[val_start:spos]
        for _ in range(scnt):
            sk = struct.unpack_from("<H", raw, spos)[0]
            spos += 2
            sval_start = spos
            sval_end = _skip_abba2_value(raw, sval_start)
            spos = sval_end
            out += struct.pack("<H", sk)
            if sk != GLOBAL_CONFIG_ENV_KEY:
                out += raw[sval_start:sval_end]
                continue
            etag = raw[sval_start]
            if (etag & 0x3F) != 0x00 or (etag & 0xC0) == 0:
                out += raw[sval_start:sval_end]
                continue
            ecnt, epos = _read_count(raw, sval_start + 1, etag & 0xC0)
            has_gift_cfg = False
            env_modified = False
            env_body = bytearray()
            for _ in range(ecnt):
                ek = struct.unpack_from("<H", raw, epos)[0]
                epos += 2
                ev_start = epos
                ev_end = _skip_abba2_value(raw, ev_start)
                epos = ev_end
                if ek == RECEIVED_GIFT_CONFIG_KEY:
                    has_gift_cfg = True
                if (
                    ek == TRANSPORT_CONFIG_ROOT_KEY_407
                    and (raw[ev_start] & 0x3F) == 0x00
                    and (raw[ev_start] & 0xC0) != 0
                    and not _transport_config_has_type(raw, ev_start, get_str, BELTWAY_TRANSPORT_TYPE)
                ):
                    tcnt, tfields_start = _read_count(raw, ev_start + 1, raw[ev_start] & 0xC0)
                    if beltway_entry_kv is None:
                        beltway_entry_kv = _build_beltway_transport_config_entry(ensure_str_idx)
                    env_body += struct.pack("<H", ek)
                    env_body += _encode_dict_header(tcnt + 1)
                    env_body += raw[tfields_start:ev_end]
                    env_body += beltway_entry_kv
                    beltway_injected += 1
                    env_modified = True
                else:
                    env_body += struct.pack("<H", ek)
                    env_body += raw[ev_start:ev_end]
            if has_gift_cfg and not env_modified:
                out += raw[sval_start:sval_end]
            else:
                new_ecnt = ecnt + (0 if has_gift_cfg else 1)
                out += _encode_dict_header(new_ecnt)
                out += env_body
                if not has_gift_cfg:
                    out += gift_cfg_kv
                    gift_injected += 1
    return bytes(out), gift_injected, beltway_injected


def adapt_city_items_for_407(src_path: str | Path, dst_path: str | Path) -> dict[str, Any]:
    """Rewrite shifted rev-83782 object property IDs (top-level & nested) for 4.07.

    Also injects `key 10436 = 1` (AND-mode requirement/level gate) on
    `auto_creatable_building_place` and require-gated `building_place` objects
    so locked post-2018 event/endgame landmarks do not bypass `key 75`/`626`.
    """
    raw = bytearray(Path(src_path).read_bytes())
    if len(raw) < 12 or raw[:4] != b"abba" or struct.unpack_from("<I", raw, 4)[0] != 2:
        raise ValueError(f"{src_path} is not a valid abba v2 city_items_2.bin file")

    pool_start, offsets = _locate_string_table(raw)

    def get_str(idx: int) -> str:
        if idx < 0 or idx >= len(offsets):
            return ""
        start = pool_start + offsets[idx]
        end = raw.find(b"\x00", start)
        if end == -1:
            end = start
        return raw[start:end].decode("utf-8", "replace")

    empty_str_idx: int | None = None
    needed_pool_strs: set[str] = {"craft_materials", BELTWAY_TRANSPORT_TYPE}
    for _zid, stag in BELTWAY_ROOM0_ZONE_STATIONS:
        needed_pool_strs.add(stag)
    for _a, _b, rtag in BELTWAY_ROOM0_ROUTE_EDGES:
        needed_pool_strs.add(rtag)
    for spec in CLASSIC_407_MAP_PLACE_REWIRE.values():
        if "target" in spec:
            needed_pool_strs.add(str(spec["target"]))
        if "image" in spec:
            needed_pool_strs.add(str(spec["image"]))
        for repl in spec.get("req_replace", {}).values():
            needed_pool_strs.add(str(repl))
    for hide_names in CLASSIC_407_DECOR_HIDE_REWIRE.values():
        needed_pool_strs.update(hide_names)
    for mat_map in CLASSIC_407_RAIL_MATERIAL_REWIRE.values():
        needed_pool_strs.update(mat_map.values())
    str_to_idx: dict[str, int] = {}
    for idx, off in enumerate(offsets):
        b0 = raw[pool_start + off]
        if b0 == 0:
            if empty_str_idx is None:
                empty_str_idx = idx
            continue
        if len(str_to_idx) < len(needed_pool_strs):
            s_val = get_str(idx)
            if s_val in needed_pool_strs and s_val not in str_to_idx:
                str_to_idx[s_val] = idx

    next_str_idx = len(offsets)
    appended_strings: list[str] = []

    def ensure_str_idx(s_val: str) -> int:
        nonlocal next_str_idx
        existing = str_to_idx.get(s_val)
        if existing is not None:
            return existing
        # Fall back to scanning the full pool once before appending, in case a
        # dynamically requested string (e.g. a quest tag) was not pre-listed.
        for pool_idx, off in enumerate(offsets):
            if get_str(pool_idx) == s_val:
                str_to_idx[s_val] = pool_idx
                return pool_idx
        new_idx = next_str_idx
        next_str_idx += 1
        str_to_idx[s_val] = new_idx
        appended_strings.append(s_val)
        return new_idx

    def _collect_nested_str_offs(
        dict_pos: int, target_keys: tuple[int, ...], *, nested_child_key: int | None = None
    ) -> list[tuple[int, str]]:
        hits: list[tuple[int, str]] = []
        dtag = raw[dict_pos]
        if (dtag & 0x3F) != 0x00 or (dtag & 0xC0) == 0:
            return hits
        dcnt, dpos = _read_count(raw, dict_pos + 1, dtag & 0xC0)
        for _ in range(dcnt):
            ck = struct.unpack_from("<H", raw, dpos)[0]
            dpos += 2
            if nested_child_key is not None and ck == nested_child_key:
                hits.extend(_collect_nested_str_offs(dpos, target_keys))
            elif nested_child_key is None and ck in target_keys and raw[dpos] == 0x08:
                s_idx = struct.unpack_from("<I", raw, dpos + 1)[0]
                hits.append((dpos + 1, get_str(s_idx)))
            dpos = _skip_abba2_value(raw, dpos)
        return hits

    def _collect_nested_i32_offs(dict_pos: int, target_key: int) -> list[int]:
        hits: list[int] = []
        dtag = raw[dict_pos]
        if (dtag & 0x3F) != 0x00 or (dtag & 0xC0) == 0:
            return hits
        dcnt, dpos = _read_count(raw, dict_pos + 1, dtag & 0xC0)
        for _ in range(dcnt):
            ck = struct.unpack_from("<H", raw, dpos)[0]
            dpos += 2
            if ck == target_key and raw[dpos] == 0x04:
                hits.append(dpos + 1)
            dpos = _skip_abba2_value(raw, dpos)
        return hits

    pos = 8
    root_tag = raw[pos]
    pos += 1
    root_cnt, pos = _read_count(raw, pos, root_tag & 0xC0)

    out = bytearray(raw[:pos])
    rk500_raw_span: tuple[int, int] | None = None
    rk500_out_span: tuple[int, int] | None = None
    objects_scanned = 0
    keys_remapped = 0
    nested_keys_remapped = 0
    transport_config_keys_remapped = 0
    unique_collections_keys_remapped = 0
    uber_telecom_config_keys_remapped = 0
    received_gift_config_injected = 0
    beltway_transport_config_injected = 0
    beltway_hubs_remapped = 0
    beltway_back_places_patched = 0
    require_mode_injected = 0
    unsupported_shop_hidden = 0
    classic_shop_restored = 0
    classic_map_places_rewired = 0
    classic_decor_hides_rewired = 0
    post_407_places_disabled = 0
    classic_rail_materials_restored = 0
    compat_house_leisure_patched = 0
    remapped_by_id: dict[int, int] = {}
    remapped_nested: dict[str, int] = {}
    remapped_transport: dict[str, int] = {}
    remapped_collections: dict[str, int] = {}
    remapped_uber_telecom: dict[str, int] = {}

    injected_kv = struct.pack("<HBi", BUILDING_PLACE_REQUIRE_MODE_KEY, 0x04, BUILDING_PLACE_REQUIRE_MODE_AND)
    shop_avail_true_kv = struct.pack("<HBB", SHOP_AVAILABLE_407_KEY, 0x01, 1)
    shop_vis_true_kv = struct.pack("<HBB", SHOP_VISIBLE_407_KEY, 0x01, 1)
    compat_house_defaults: tuple[tuple[int, bytes], ...] = (
        (86, struct.pack("<HBi", 86, 0x04, 3600000)),  # stage_length = 1h
        (64, struct.pack("<HBi", 64, 0x04, 150)),  # population_increase
        (10, struct.pack("<HBB", 10, 0x01, 1)),  # can_move
        (28, struct.pack("<HBB", 28, 0x01, 1)),  # can_sell
        (104, struct.pack("<HBB", 104, 0x01, 1)),
        (105, struct.pack("<HBB", 105, 0x01, 1)),
    )
    compat_leisure_defaults: tuple[tuple[int, bytes], ...] = (
        (1, struct.pack("<HBi", 1, 0x04, 3600000)),  # tax_length = 1h
        (34, struct.pack("<HBi", 34, 0x04, 500)),  # tax_coins
        (54, struct.pack("<HBi", 54, 0x04, 1000)),  # max_population_increase
    )
    compat_movable_defaults: tuple[tuple[int, bytes], ...] = (
        (10, struct.pack("<HBB", 10, 0x01, 1)),
        (28, struct.pack("<HBB", 28, 0x01, 1)),
    )

    for _ in range(root_cnt):
        entry_start = pos
        root_key = struct.unpack_from("<H", raw, pos)[0]
        pos += 2
        if root_key == 500:
            pos = _skip_abba2_value(raw, pos)
            rk500_raw_span = (entry_start, pos)
            rk500_out_start = len(out)
            out += raw[entry_start:pos]
            rk500_out_span = (rk500_out_start, len(out))
            continue
        if root_key == GLOBAL_CONFIG_ROOT_KEY:
            gc_val_start = pos
            pos, n_tc, n_uc, n_ut = _remap_global_config_sections(
                raw, pos, remapped_transport, remapped_collections, remapped_uber_telecom
            )
            transport_config_keys_remapped += n_tc
            unique_collections_keys_remapped += n_uc
            uber_telecom_config_keys_remapped += n_ut
            gc_bytes, n_gc, n_bw = _inject_global_config_additions(
                raw,
                gc_val_start,
                pos,
                get_str=get_str,
                ensure_str_idx=ensure_str_idx,
            )
            received_gift_config_injected += n_gc
            beltway_transport_config_injected += n_bw
            out += struct.pack("<H", root_key)
            out += gc_bytes
            continue
        obj_tag = raw[pos]
        pos += 1
        if (obj_tag & 0x3F) != 0x00 or (obj_tag & 0xC0) == 0:
            pos = _skip_abba2_value(raw, pos - 1)
            out += raw[entry_start:pos]
            continue
        obj_cnt, pos = _read_count(raw, pos, obj_tag & 0xC0)
        fields_start = pos
        objects_scanned += 1

        type_name = ""
        superclass = ""
        has_requires = False
        has_require_mode = False
        is_fixed_on_map = False
        shop_avail_val_off: int | None = None
        shop_vis_val_off: int | None = None
        shop_dept_val_off: int | None = None
        shop_dept_str = ""
        img_val_off: int | None = None
        img_str = ""
        i32_val_offs: dict[int, int] = {}
        spawn_target_offs: list[tuple[int, str]] = []
        req_str_offs: list[tuple[int, str]] = []
        hide_str_offs: list[tuple[int, str]] = []
        mat_str_offs: list[tuple[int, str]] = []
        room_id_offs: list[int] = []
        beltway_key_locs: list[tuple[int, int, int]] = []
        qtags_val_span: tuple[int, int] | None = None
        qtags_strs: list[str] = []
        present_407_keys: set[int] = set()

        for _ in range(obj_cnt):
            k_off = pos
            k = struct.unpack_from("<H", raw, k_off)[0]
            pos += 2
            vtag = raw[pos]
            new_k = REV83782_TO_407_TOP_KEY_MAP.get(k)
            eff_k = new_k if new_k is not None else k
            present_407_keys.add(eff_k)
            if k in (
                BELTWAY_COINS_LIMIT_REV83782_KEY,
                BELTWAY_STATION_TAG_REV83782_KEY,
                BELTWAY_COINS_LIMIT_407_KEY,
            ):
                beltway_key_locs.append((k_off, k, vtag))

            if k == 58 and vtag == 0x08:
                type_name = get_str(struct.unpack_from("<I", raw, pos + 1)[0])
            elif k == 59 and vtag == 0x08:
                superclass = get_str(struct.unpack_from("<I", raw, pos + 1)[0])
            elif k == 42 and vtag == 0x01 and raw[pos + 1] != 0:
                is_fixed_on_map = True
            elif k == 44 and vtag == 0x08:
                img_val_off = pos + 1
                img_str = get_str(struct.unpack_from("<I", raw, pos + 1)[0])
            elif k in (81, 82) and vtag == 0x08:
                shop_dept_val_off = pos + 1
                shop_dept_str = get_str(struct.unpack_from("<I", raw, pos + 1)[0])
            elif k in (82, 83) and vtag == 0x01:
                shop_avail_val_off = pos + 1
            elif k == SHOP_VISIBLE_407_KEY and vtag == 0x01:
                shop_vis_val_off = pos + 1
            elif eff_k in (43, 46, 65, 66, 96) and vtag == 0x04:
                i32_val_offs[eff_k] = pos + 1
            elif k == 6 and (vtag & 0x3F) == 0x00 and (vtag & 0xC0) != 0:
                spawn_target_offs.extend(_collect_nested_str_offs(pos, (8,)))
            elif k == 11 and (vtag & 0x3F) == 0x00 and (vtag & 0xC0) != 0:
                mat_str_offs.extend(_collect_nested_str_offs(pos, (12,)))
            elif k == 53 and (vtag & 0x3F) == 0x00 and (vtag & 0xC0) != 0:
                mat_str_offs.extend(_collect_nested_str_offs(pos, (50,), nested_child_key=52))
            elif k in (75, 76) and (vtag & 0x3F) == 0x00 and (vtag & 0xC0) != 0:
                sub_cnt, _ = _read_count(raw, pos + 1, vtag & 0xC0)
                if sub_cnt > 0:
                    has_requires = True
                    req_str_offs.extend(_collect_nested_str_offs(pos, (76, 77)))
            elif k == 626 and (vtag & 0x3F) == 0x00 and (vtag & 0xC0) != 0:
                sub_cnt, _ = _read_count(raw, pos + 1, vtag & 0xC0)
                if sub_cnt > 0:
                    has_requires = True
                    req_str_offs.extend(_collect_nested_str_offs(pos, (629,), nested_child_key=627))
            elif k == 753 and (vtag & 0x3F) == 0x00 and (vtag & 0xC0) != 0:
                hide_str_offs.extend(_collect_nested_str_offs(pos, (755,), nested_child_key=754))
            elif k == 10070 and (vtag & 0x3F) == 0x00 and (vtag & 0xC0) != 0:
                room_id_offs.extend(_collect_nested_i32_offs(pos, 10071))
            elif (eff_k == 72 or (k == 72 and qtags_val_span is None)) and (vtag & 0x3F) == 0x00 and (vtag & 0xC0) != 0:
                qtags_val_start = pos
                qtags_strs = [s for _o, s in _collect_nested_str_offs(pos, (73, 74))]
                qtags_val_span = (qtags_val_start, _skip_abba2_value(raw, pos))
            elif k == BUILDING_PLACE_REQUIRE_MODE_KEY:
                has_require_mode = True

            if new_k is not None:
                struct.pack_into("<H", raw, k_off, new_k)
                keys_remapped += 1
                remapped_by_id[k] = remapped_by_id.get(k, 0) + 1
            nested_spec = REV83782_TO_407_NESTED_KEY_SPEC.get(k)
            subtree_spec = REV83782_TO_407_SUBTREE_KEY_SPEC.get(k)
            if nested_spec is not None:
                pos, n_sub = _remap_nested_dict_keys(raw, pos, nested_spec, remapped_nested)
                nested_keys_remapped += n_sub
            elif subtree_spec is not None:
                pos, n_sub = _remap_abba2_subtree_keys(raw, pos, subtree_spec, remapped_nested)
                nested_keys_remapped += n_sub
            else:
                pos = _skip_abba2_value(raw, pos)

        rewire_spec = CLASSIC_407_MAP_PLACE_REWIRE.get(type_name)
        if rewire_spec is not None:
            rewired_any = False
            if "target" in rewire_spec:
                tgt_name = str(rewire_spec["target"])
                tgt_idx = str_to_idx.get(tgt_name)
                if tgt_idx is not None:
                    for s_off, cur_s in spawn_target_offs:
                        if cur_s != tgt_name:
                            struct.pack_into("<I", raw, s_off, tgt_idx)
                            rewired_any = True
            req_replace = rewire_spec.get("req_replace") or {}
            if req_replace:
                for s_off, cur_s in req_str_offs:
                    repl_s = req_replace.get(cur_s)
                    if repl_s and repl_s in str_to_idx:
                        struct.pack_into("<I", raw, s_off, str_to_idx[repl_s])
                        rewired_any = True
            if "image" in rewire_spec and img_val_off is not None:
                img_name = str(rewire_spec["image"])
                img_idx = str_to_idx.get(img_name)
                if img_idx is not None and img_str != img_name:
                    struct.pack_into("<I", raw, img_val_off, img_idx)
                    rewired_any = True
            for field_key, spec_key in ((46, "level"), (65, "x"), (66, "y"), (96, "width"), (43, "height")):
                if spec_key in rewire_spec and field_key in i32_val_offs:
                    v_off = i32_val_offs[field_key]
                    desired = int(rewire_spec[spec_key])
                    if struct.unpack_from("<i", raw, v_off)[0] != desired:
                        struct.pack_into("<i", raw, v_off, desired)
                        rewired_any = True
            if rewired_any:
                classic_map_places_rewired += 1

        rail_mat_map = CLASSIC_407_RAIL_MATERIAL_REWIRE.get(superclass)
        if rail_mat_map and mat_str_offs:
            restored_rail_mats = False
            for s_off, cur_s in mat_str_offs:
                repl_s = rail_mat_map.get(cur_s)
                if repl_s and repl_s in str_to_idx:
                    struct.pack_into("<I", raw, s_off, str_to_idx[repl_s])
                    restored_rail_mats = True
            if restored_rail_mats:
                classic_rail_materials_restored += 1

        hide_targets = CLASSIC_407_DECOR_HIDE_REWIRE.get(type_name)
        if hide_targets and hide_str_offs:
            resolved_hide = [str_to_idx[s] for s in hide_targets if s in str_to_idx]
            if resolved_hide:
                rewired_hide = False
                for i, (s_off, _cur_s) in enumerate(hide_str_offs):
                    desired_idx = resolved_hide[i] if i < len(resolved_hide) else resolved_hide[0]
                    if struct.unpack_from("<I", raw, s_off)[0] != desired_idx:
                        struct.pack_into("<I", raw, s_off, desired_idx)
                        rewired_hide = True
                if rewired_hide:
                    classic_decor_hides_rewired += 1

        if type_name in POST_407_DISABLED_MAP_PLACES:
            disabled_any = False
            for r_off in room_id_offs:
                if struct.unpack_from("<i", raw, r_off)[0] != DISABLED_PLACE_ROOM_ID:
                    struct.pack_into("<i", raw, r_off, DISABLED_PLACE_ROOM_ID)
                    disabled_any = True
            if 46 in i32_val_offs:
                lvl_off = i32_val_offs[46]
                if struct.unpack_from("<i", raw, lvl_off)[0] != DISABLED_PLACE_LEVEL:
                    struct.pack_into("<i", raw, lvl_off, DISABLED_PLACE_LEVEL)
                    disabled_any = True
            if shop_avail_val_off is not None and raw[shop_avail_val_off] != 0:
                raw[shop_avail_val_off] = 0
                disabled_any = True
            if disabled_any:
                post_407_places_disabled += 1

        if superclass == "craft_line_material_base":
            # Rev-83782 moved trade-center / craft-line materials to department
            # `"craft_line_materials"`, whereas 4.07 (`0x0147aa7c`, `0x01479a58`)
            # only recognizes `"craft_materials"` / `"materials"` for icons,
            # barn storage, and buildsite material dialogs.
            cm_idx = str_to_idx.get("craft_materials")
            if cm_idx is not None and shop_dept_val_off is not None and shop_dept_str == "craft_line_materials":
                struct.pack_into("<I", raw, shop_dept_val_off, cm_idx)

        if superclass in POST_407_UNSUPPORTED_SHOP_SUPERCLASSES:
            hid_any = False
            if shop_avail_val_off is not None and raw[shop_avail_val_off] != 0:
                raw[shop_avail_val_off] = 0
                hid_any = True
            if (
                empty_str_idx is not None
                and shop_dept_val_off is not None
                and shop_dept_str != ""
            ):
                struct.pack_into("<I", raw, shop_dept_val_off, empty_str_idx)
                hid_any = True
            if hid_any:
                unsupported_shop_hidden += 1

        extra_kvs: list[bytes] = []
        if superclass == "residential_building_base":
            added_compat = False
            for k_id, kv_bytes in compat_house_defaults:
                if k_id not in present_407_keys:
                    extra_kvs.append(kv_bytes)
                    added_compat = True
            if added_compat:
                compat_house_leisure_patched += 1
        elif superclass == "commercial_building_base":
            added_compat = False
            for k_id, kv_bytes in compat_leisure_defaults:
                if k_id not in present_407_keys:
                    extra_kvs.append(kv_bytes)
                    added_compat = True
            if not is_fixed_on_map:
                for k_id, kv_bytes in compat_movable_defaults:
                    if k_id not in present_407_keys:
                        extra_kvs.append(kv_bytes)
                        added_compat = True
            if added_compat:
                compat_house_leisure_patched += 1

        if type_name in CLASSIC_407_SHOP_RESTORE_ITEMS:
            restored_any = False
            if shop_avail_val_off is not None:
                if raw[shop_avail_val_off] == 0:
                    raw[shop_avail_val_off] = 1
                    restored_any = True
            else:
                extra_kvs.append(shop_avail_true_kv)
                restored_any = True
            if shop_vis_val_off is not None:
                if raw[shop_vis_val_off] == 0:
                    raw[shop_vis_val_off] = 1
                    restored_any = True
            else:
                extra_kvs.append(shop_vis_true_kv)
                restored_any = True
            if restored_any:
                classic_shop_restored += 1

        if superclass == "beltway_transportation_base" and beltway_key_locs:
            # First relocate colliding rev-83782 dict key 11189 (on
            # `beltway_smart_stage1..3`) to unused 11199, then remap scalar
            # 11179 (coins_limit i32) -> 11189 and 11180 (station_tag str) -> 11190.
            bw_changed = False
            for bk_off, bk, bvtag in beltway_key_locs:
                if (
                    bk == BELTWAY_COINS_LIMIT_407_KEY
                    and (bvtag & 0x3F) == 0x00
                    and (bvtag & 0xC0) != 0
                ):
                    struct.pack_into("<H", raw, bk_off, BELTWAY_COLLIDING_DICT_407_KEY)
                    keys_remapped += 1
                    remapped_by_id[bk] = remapped_by_id.get(bk, 0) + 1
                    bw_changed = True
            for bk_off, bk, bvtag in beltway_key_locs:
                if bk == BELTWAY_COINS_LIMIT_REV83782_KEY and bvtag == 0x04:
                    struct.pack_into("<H", raw, bk_off, BELTWAY_COINS_LIMIT_407_KEY)
                    keys_remapped += 1
                    remapped_by_id[bk] = remapped_by_id.get(bk, 0) + 1
                    bw_changed = True
                elif bk == BELTWAY_STATION_TAG_REV83782_KEY and bvtag == 0x08:
                    struct.pack_into("<H", raw, bk_off, BELTWAY_STATION_TAG_407_KEY)
                    keys_remapped += 1
                    remapped_by_id[bk] = remapped_by_id.get(bk, 0) + 1
                    bw_changed = True
            if bw_changed:
                beltway_hubs_remapped += 1

        qtags_replacement: tuple[int, int, bytes] | None = None
        bw_station_for_back = BELTWAY_BACK_TO_STATION.get(type_name)
        bw_station_for_place = BELTWAY_PLACE_TO_STATION.get(type_name)
        bw_target_station = bw_station_for_back or bw_station_for_place
        if bw_target_station is not None:
            patched_bw_site = False
            if qtags_val_span is not None and (not qtags_strs or qtags_strs[0] != bw_target_station):
                new_tags = [bw_target_station] + [t for t in qtags_strs if t != bw_target_station]
                new_qtags_bytes = _encode_dict_header(len(new_tags)) + b"".join(
                    struct.pack("<HBI", 73, 0x08, ensure_str_idx(t)) for t in new_tags
                )
                qtags_replacement = (qtags_val_span[0], qtags_val_span[1], new_qtags_bytes)
                patched_bw_site = True
            if (
                bw_station_for_back is not None
                and BELTWAY_PROFIT_COEF_407_KEY not in present_407_keys
                and bw_station_for_back in BELTWAY_HUB_MAX_PROFIT_COEF
            ):
                extra_kvs.append(
                    struct.pack(
                        "<HBBf",
                        BELTWAY_PROFIT_COEF_407_KEY,
                        0x49,
                        4,
                        BELTWAY_HUB_MAX_PROFIT_COEF[bw_station_for_back],
                    )
                )
                patched_bw_site = True
            if patched_bw_site:
                beltway_back_places_patched += 1

        should_inject = (not has_require_mode) and (
            superclass == "auto_creatable_building_place"
            or (superclass == "building_place" and has_requires)
            or bool(hide_str_offs)
        )
        if should_inject:
            extra_kvs.append(injected_kv)
            require_mode_injected += 1

        if extra_kvs or qtags_replacement is not None:
            out += struct.pack("<H", root_key)
            out += _encode_dict_header(obj_cnt + len(extra_kvs))
            if qtags_replacement is not None:
                qs, qe, qbytes = qtags_replacement
                out += raw[fields_start:qs]
                out += qbytes
                out += raw[qe:pos]
            else:
                out += raw[fields_start:pos]
            for kv in extra_kvs:
                out += kv
        else:
            out += raw[entry_start:pos]

    if pos != len(raw):
        raise ValueError(f"Parse ended at {pos} != file length {len(raw)}")

    if appended_strings:
        if rk500_raw_span is None or rk500_out_span is None:
            raise ValueError("Cannot append strings without root key 500")
        new_rk500 = _extend_string_table_entry(
            raw, rk500_raw_span[0], rk500_raw_span[1], appended_strings
        )
        out[rk500_out_span[0] : rk500_out_span[1]] = new_rk500

    dst = Path(dst_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(out)
    return {
        "src": str(src_path),
        "dst": str(dst),
        "size": len(out),
        "objects_scanned": objects_scanned,
        "keys_remapped": keys_remapped,
        "nested_keys_remapped": nested_keys_remapped,
        "transport_config_keys_remapped": transport_config_keys_remapped,
        "unique_collections_keys_remapped": unique_collections_keys_remapped,
        "uber_telecom_config_keys_remapped": uber_telecom_config_keys_remapped,
        "received_gift_config_injected": received_gift_config_injected,
        "beltway_transport_config_injected": beltway_transport_config_injected,
        "beltway_hubs_remapped": beltway_hubs_remapped,
        "beltway_back_places_patched": beltway_back_places_patched,
        "strings_appended": len(appended_strings),
        "require_mode_injected": require_mode_injected,
        "unsupported_shop_hidden": unsupported_shop_hidden,
        "classic_shop_restored": classic_shop_restored,
        "classic_map_places_rewired": classic_map_places_rewired,
        "classic_decor_hides_rewired": classic_decor_hides_rewired,
        "post_407_places_disabled": post_407_places_disabled,
        "classic_rail_materials_restored": classic_rail_materials_restored,
        "compat_house_leisure_patched": compat_house_leisure_patched,
        "remapped_counts": {str(k): v for k, v in sorted(remapped_by_id.items())},
        "remapped_nested_counts": dict(sorted(remapped_nested.items())),
        "remapped_transport_config_counts": dict(sorted(remapped_transport.items())),
        "remapped_unique_collections_counts": dict(sorted(remapped_collections.items())),
        "remapped_uber_telecom_config_counts": dict(sorted(remapped_uber_telecom.items())),
    }


DEFAULT_QUEST_GOALS_HINTS_TEMPLATES_YAML = """
# 4.07 quest goal jump-to-building / shop / barn hint templates
# (reconstructed from libaCity.so options_loader::load_quest_hints_templates 0x01487c8c,
# sqc_quest_goal_helper 0x01cc9658..0x01cc9964, and city_quest_goal_helper 0x01376f2c..0x0137cf08)
quest_goals_hints_templates:
  field:
    - {source: field, state: building}
    - {source: field}
    - {source: barn}
    - {source: shop}
    - {source: visit_room}
  "field:create":
    - {source: barn}
    - {source: shop}
    - {source: field}
    - {source: visit_room}
  "event:put":
    - {source: field_craft, state: standby}
    - {source: field_craft}
    - {source: field}
    - {source: shop}
    - {source: visit_room}
  "event:craft_put_contract":
    - {source: field_craft, state: standby}
    - {source: field_craft}
    - {source: field}
    - {source: shop}
    - {source: visit_room}
  "event:craft_pick_contract":
    - {source: field_craft, state: working}
    - {source: field_craft}
    - {source: field}
    - {source: visit_room}
  "event:pick":
    - {source: field_craft}
    - {source: field}
    - {source: shop}
    - {source: visit_room}
  "event:pick_house":
    - {source: field, action: center}
    - {source: shop, shop_category: houses}
  "event:pick_leisure":
    - {source: field, action: center}
    - {source: shop, shop_category: business}
  "event:complete":
    - {source: field, state: building}
    - {source: field}
    - {source: shop}
    - {source: visit_room}
  "event:complete_order":
    - {source: field}
    - {source: visit_room}
  "event:board_order_complete":
    - {source: field}
    - {source: visit_room}
  "event:ship_sent":
    - {source: field}
    - {source: visit_room}
  "event:pick_bus_passangers":
    - {source: field}
    - {source: visit_room}
  "event:picked_passengers":
    - {source: field}
    - {source: visit_room}
  "event:picked_coins":
    - {source: field, action: center}
    - {source: visit_room}
  "event:change_tax":
    - {source: field, object: city_hall_new}
    - {source: field}
  "event:tourists_collect":
    - {source: field}
    - {source: visit_room}
  "event:put_tourists":
    - {source: field}
    - {source: visit_room}
  "event:send":
    - {source: field}
    - {source: visit_room}
  "event:touch":
    - {source: field}
    - {source: visit_room}
  "event:create":
    - {source: barn}
    - {source: shop}
    - {source: field}
    - {source: visit_room}
  "event:apply":
    - {source: field, state: building}
    - {source: field}
    - {source: material}
    - {source: barn}
  "event:mine_dig":
    - {source: field}
    - {source: visit_room}
  "event:mine_reward":
    - {source: field}
    - {source: visit_room}
  "event:collect_clicker":
    - {source: field, action: center}
    - {source: visit_room}
  "event:get_click_reward":
    - {source: field, action: center}
    - {source: visit_room}
  "event:open_chest":
    - {source: field}
    - {source: barn}
  "event:buy_automate":
    - {source: field}
  barn:
    - {source: barn}
    - {source: material}
    - {source: shop}
  "barn:unique":
    - {source: barn}
    - {source: field}
    - {source: shop}
  user:
    - {source: field}
    - {source: shop}
    - {source: visit_room}
  unlock:
    - {source: require}
    - {source: field}
    - {source: shop}
    - {source: visit_room}
"""


def _extract_top_level_yaml_section(text: str, key: str) -> str | None:
    """Extract a top-level YAML block starting with `<key>:` up to the next top-level key."""
    lines = text.splitlines(keepends=True)
    start_idx: int | None = None
    for idx, line in enumerate(lines):
        if line.startswith(f"{key}:"):
            start_idx = idx
            break
    if start_idx is None:
        return None
    end_idx = len(lines)
    for idx in range(start_idx + 1, len(lines)):
        line = lines[idx]
        if line and not line[0].isspace() and not line.startswith("#") and ":" in line:
            end_idx = idx
            break
    return "".join(lines[start_idx:end_idx]).rstrip() + "\n"


def adapt_city_hierarchy_for_407(
    hierarchy_path: str | Path,
    drawings_path: str | Path,
    dst_path: str | Path,
    *,
    quests_updates_path: str | Path | None = None,
    enable_new_quest_hints: bool = True,
) -> dict[str, Any]:
    """Merge rev-83782 `drawings.yml` & quest jump metadata back into `city_hierarchy.yml` for 4.07.

    Megapolis 4.07 parses `drawing:` (`sqc_city_drawing_provider`),
    `quests_goals_updates:` (`sqc_city_framework::load_quests_goals_update`, `0x00c20f9c`),
    and `use_new_quest_hints:` (`sqc_city_quests_processor::load_quests_updates`, `0x01368468`)
    directly inside `city_hierarchy.yml`, whereas later CDN revisions split them out
    into separate `drawings.yml` and `quests_updates.yml` files.
    """
    h_src = Path(hierarchy_path)
    d_src = Path(drawings_path)
    h_txt = h_src.read_text(encoding="utf-8")
    d_txt = d_src.read_text(encoding="utf-8")

    has_drawing_in_h = any(line.startswith("drawing:") for line in h_txt.splitlines())
    has_drawing_in_d = any(line.startswith("drawing:") for line in d_txt.splitlines())
    if not has_drawing_in_d:
        raise ValueError(f"{d_src} does not contain a top-level 'drawing:' section")

    if has_drawing_in_h:
        merged = h_txt
        appended = False
    else:
        merged = h_txt.rstrip() + "\n\n" + d_txt.lstrip()
        if not merged.endswith("\n"):
            merged += "\n"
        appended = True

    # Merge `quests_goals_updates:` from rev-83782 `quests_updates.yml` when supplied
    # (deliberately skipping `can_start_events:` / live-event `force_start` entries).
    appended_goals_updates = False
    goals_updates_entries = 0
    if quests_updates_path is not None:
        qu_src = Path(quests_updates_path)
        if qu_src.is_file():
            qu_txt = qu_src.read_text(encoding="utf-8", errors="replace")
            has_goals_updates = any(line.startswith("quests_goals_updates:") for line in merged.splitlines())
            if not has_goals_updates:
                section = _extract_top_level_yaml_section(qu_txt, "quests_goals_updates")
                if section:
                    goals_updates_entries = sum(
                        1 for line in section.splitlines() if line.startswith("    goals_updates:")
                    )
                    merged = merged.rstrip() + "\n\n" + section
                    appended_goals_updates = True

    # Enable 4.07's universal `quest_goal_helper` jump-to-building / shop system
    # (`sqc_city_quests_processor::load_quests_updates` 0x01368468 reads `use_new_quest_hints`
    # from the root of `city_hierarchy.yml`, checked by `city_quest_goals_dlg` at 0x01092a60).
    injected_new_quest_hints = False
    if enable_new_quest_hints:
        merged_lines = merged.splitlines()
        if not any(line.startswith("quests_updates:") for line in merged_lines):
            merged = merged.rstrip() + "\n\nquests_updates: {}\n"
        if not any(line.startswith("use_new_quest_hints:") for line in merged_lines):
            merged = merged.rstrip() + "\n\nuse_new_quest_hints: true\n"
            injected_new_quest_hints = True

    # Offline single-player compatibility for Room 2 (Tourist Island):
    # Rev-83782 gated room_2 behind live event 20949 (`open_by: "event"`), which
    # never fires offline. Replace with `open_by_level: 33` (matching its
    # `need_anonse.level`) while preserving early buy unlocks from city_options.
    room2_event_block = (
        '  room_2:\n'
        '    lock: "tourist_island_unlock"\n'
        '    open_by: "event"\n'
        '    associated_event: 20949\n'
    )
    room2_offline_block = (
        '  room_2:\n'
        '    lock: "tourist_island_unlock"\n'
        '    open_by_level: 33\n'
    )
    room2_adapted = False
    if room2_event_block in merged:
        merged = merged.replace(room2_event_block, room2_offline_block, 1)
        room2_adapted = True
    elif room2_event_block.replace("\n", "\r\n") in merged:
        merged = merged.replace(
            room2_event_block.replace("\n", "\r\n"),
            room2_offline_block.replace("\n", "\r\n"),
            1,
        )
        room2_adapted = True

    # Rewrite Room-0 territory zone unlock `build_place_class:` lines referencing
    # post-2020 Ring Road `*_project_buildsite` objects back to classic 4.07 objects.
    zone_unlocks_rewired = 0
    zone_re = re.compile(r'^(\s*build_place_class:\s*)(["\']?)([A-Za-z0-9_]+)(\2)(.*)$')
    zone_rebuilt: list[str] = []
    for ln in merged.splitlines(keepends=True):
        if "build_place_class:" in ln and not ln.lstrip().startswith("#"):
            eol = "\r\n" if ln.endswith("\r\n") else ("\n" if ln.endswith("\n") else "")
            body = ln[: len(ln) - len(eol)] if eol else ln
            m = zone_re.match(body)
            if m:
                repl = CLASSIC_407_HIERARCHY_ZONE_UNLOCK_REWIRE.get(m.group(3))
                if repl is not None:
                    ln = f"{m.group(1)}{m.group(2)}{repl}{m.group(4)}{m.group(5)}{eol}"
                    zone_unlocks_rewired += 1
        zone_rebuilt.append(ln)
    if zone_unlocks_rewired:
        merged = "".join(zone_rebuilt)

    # Inject / re-parent 4.07 hierarchy compatibility aliases directly under
    # registered 4.07 factory parents inside `hierarchy:` (4.07 ClassLoader resolves
    # only 1-hop parent lookups, and later entries overwrite earlier ones).
    compat_aliases_injected = 0
    alias_child_to_parent: dict[str, str] = {
        child_cls: parent_cls
        for parent_cls, children in HIERARCHY_407_COMPAT_ALIASES.items()
        for child_cls in children
    }
    merged_lines = merged.splitlines(keepends=True)
    parent_existing_children: dict[str, set[str]] = {}
    in_h_scan = False
    cur_h_parent: str | None = None
    for ln in merged_lines:
        if ln.startswith("hierarchy:"):
            in_h_scan = True
            cur_h_parent = None
            continue
        if in_h_scan and ln and not ln[0].isspace() and not ln.startswith("#") and ":" in ln:
            break
        if not in_h_scan:
            continue
        if ln.startswith("  ") and not ln.startswith("    ") and ":" in ln and not ln.lstrip().startswith("#"):
            cur_h_parent = ln.strip().split(":", 1)[0].strip()
        elif cur_h_parent is not None and ln.lstrip().startswith("- "):
            item_val = ln.lstrip()[2:].split("#", 1)[0].strip().strip('"').strip("'")
            parent_existing_children.setdefault(cur_h_parent, set()).add(item_val)

    in_hierarchy_sec = False
    cur_h_parent = None
    rebuilt_lines: list[str] = []
    for ln in merged_lines:
        stripped = ln.strip()
        if ln.startswith("hierarchy:"):
            in_hierarchy_sec = True
            cur_h_parent = None
        elif in_hierarchy_sec and ln and not ln[0].isspace() and not ln.startswith("#") and ":" in ln:
            in_hierarchy_sec = False
            cur_h_parent = None
        if in_hierarchy_sec:
            if ln.startswith("  ") and not ln.startswith("    ") and ":" in ln and not stripped.startswith("#"):
                cur_h_parent = stripped.split(":", 1)[0].strip()
            elif cur_h_parent is not None and ln.lstrip().startswith("- "):
                item_val = ln.lstrip()[2:].split("#", 1)[0].strip().strip('"').strip("'")
                desired_parent = alias_child_to_parent.get(item_val)
                if desired_parent is not None and cur_h_parent != desired_parent:
                    continue
        rebuilt_lines.append(ln)
        if in_hierarchy_sec and cur_h_parent is not None and stripped == f"{cur_h_parent}:":
            children = HIERARCHY_407_COMPAT_ALIASES.get(cur_h_parent)
            if children:
                eol = "\r\n" if ln.endswith("\r\n") else "\n"
                existing_here = parent_existing_children.get(cur_h_parent, set())
                for child_cls in children:
                    if child_cls not in existing_here:
                        rebuilt_lines.append(f'    - "{child_cls}"{eol}')
                        compat_aliases_injected += 1
    if compat_aliases_injected or len(rebuilt_lines) != len(merged_lines):
        merged = "".join(rebuilt_lines)

    encoded = merged.encode("utf-8")
    if len(encoded) % 8192 == 0:
        encoded += b"\n"
    dst = Path(dst_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(encoded)
    return {
        "hierarchy_src": str(h_src),
        "drawings_src": str(d_src),
        "quests_updates_src": str(quests_updates_path) if quests_updates_path is not None else None,
        "dst": str(dst),
        "appended_drawing_section": appended,
        "appended_quests_goals_updates": appended_goals_updates,
        "quests_goals_updates_entries": goals_updates_entries,
        "injected_use_new_quest_hints": injected_new_quest_hints,
        "compat_aliases_injected": compat_aliases_injected,
        "zone_unlocks_rewired": zone_unlocks_rewired,
        "room2_offline_adapted": room2_adapted,
        "size": len(encoded),
    }


def adapt_city_options_for_407(
    src_path: str | Path,
    dst_path: str | Path,
) -> dict[str, Any]:
    """Adapt rev-83782 `city_options.yml` for Megapolis 4.07.

    1. Restores `quest_goals_hints_templates:` (`options_loader::load_quest_hints_templates`,
       `0x01487c8c`) so every quest goal gets a working jump-to-building / shop / barn button.
    2. Rewires active Ring Road `require:` lines referencing post-2020
       `beltway_road*_project_stage*` / `beltway_tunnel*_project_stage*` /
       `bridge_leviathan_project_stage4` stages back to the upstream classic 2018
       Ring Road hub stages.
    """
    src = Path(src_path)
    dst = Path(dst_path)
    text = src.read_text(encoding="utf-8")

    req_re = re.compile(r'^(\s*require:\s*)(["\']?)([A-Za-z0-9_]+)(\2)(.*)$')
    beltway_requires_rewired = 0
    rebuilt_lines: list[str] = []
    for line in text.splitlines(keepends=True):
        stripped = line.lstrip()
        if not stripped.startswith("#") and "require:" in stripped:
            eol = "\r\n" if line.endswith("\r\n") else ("\n" if line.endswith("\n") else "")
            body = line[: len(line) - len(eol)] if eol else line
            m = req_re.match(body)
            if m:
                repl = CLASSIC_407_OPTIONS_REQUIRE_REWIRE.get(m.group(3))
                if repl is not None:
                    line = f"{m.group(1)}{m.group(2)}{repl}{m.group(4)}{m.group(5)}{eol}"
                    beltway_requires_rewired += 1
        rebuilt_lines.append(line)
    out = "".join(rebuilt_lines)

    has_templates = any(line.startswith("quest_goals_hints_templates:") for line in out.splitlines())
    if has_templates:
        injected = False
    else:
        out = out.rstrip() + "\n" + DEFAULT_QUEST_GOALS_HINTS_TEMPLATES_YAML.lstrip("\n")
        if not out.endswith("\n"):
            out += "\n"
        injected = True
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(out, encoding="utf-8")
    return {
        "src": str(src),
        "dst": str(dst),
        "injected_quest_goals_hints_templates": injected,
        "beltway_requires_rewired": beltway_requires_rewired,
        "size": dst.stat().st_size,
    }


def extract_catalog_from_abba2(
    city_items_path: str | Path, *, adapted_407: bool = True
) -> dict[str, dict[str, Any]]:
    """Extract gameplay-relevant object stats from an abba v2 city_items_2.bin."""
    buf = Path(city_items_path).read_bytes()
    pool_start, offsets = _locate_string_table(buf)

    def get_str(idx: int) -> str:
        if idx < 0 or idx >= len(offsets):
            return ""
        start = pool_start + offsets[idx]
        end = buf.find(b"\x00", start)
        if end == -1:
            end = start
        return buf[start:end].decode("utf-8", "replace")

    if adapted_407:
        k_stage_len = 86
        k_shop_dept = 81
        k_shop_avail = 82
        k_type_id = 89
        k_water_consume = 94
        k_water_produce = 95
        k_width = 96
        k_bus_passengers = 10530
        k_produce_barn = 10556
        k_rt_root, k_rt_entry, k_rt_idx, k_rt_ms = 10557, 10558, 10559, 10560
    else:
        k_stage_len = 87
        k_shop_dept = 82
        k_shop_avail = 83
        k_type_id = 90
        k_water_consume = 95
        k_water_produce = 96
        k_width = 97
        k_bus_passengers = 10512
        k_produce_barn = 10538
        k_rt_root, k_rt_entry, k_rt_idx, k_rt_ms = 10539, 10540, 10541, 10542

    wanted_int_keys = {
        1: "abandoned_length",
        5: "time_build_length",
        17: "cost_buy_game",
        20: "cost_buy_real",
        22: "expand_invites",
        24: "cost_sell_game",
        31: "build_exp",
        34: "extra_coins",
        35: "exp",
        43: "height",
        46: "level",
        49: "expand_size",
        54: "max_population_increase",
        64: "population_increase",
        67: "power_consume",
        68: "power_produce",
        k_stage_len: "stage_length",
        k_type_id: "type_id",
        k_water_consume: "water_consume",
        k_water_produce: "water_produce",
        k_width: "width",
        621: "expand_acts_group",
        638: "station_capacity",
        10095: "expand_acts",
        10410: "max_route_points",
        10411: "max_races",
        10415: "crew_slots",
        k_bus_passengers: "bus_passengers",
    }
    wanted_str_keys = {
        40: "expand_zone",
        58: "type_name",
        59: "superclass",
        69: "produce",
        k_shop_dept: "shop_department",
        10101: "transport_type",
        k_produce_barn: "produce_barn_item",
        11022: "vehicle_mode",
    }
    wanted_bool_keys = {
        k_shop_avail: "shop_available",
        11029: "needs_repair",
    }

    def decode_i64_bytes(pos: int) -> tuple[int | None, int]:
        """Decode either scalar i64 (tag 0x06) or 8-byte array (tag 0x42/0x49) into ms int."""
        tag = buf[pos]
        sb = tag & 0xC0
        bt = tag & 0x3F
        if sb == 0 and bt == 0x06:
            return struct.unpack_from("<q", buf, pos + 1)[0], pos + 9
        if sb != 0 and bt in (0x01, 0x02, 0x09):
            cnt, npos = _read_count(buf, pos + 1, sb)
            raw_bytes = bytes(buf[npos : npos + cnt])
            npos += cnt
            if len(raw_bytes) == 8:
                return struct.unpack("<q", raw_bytes)[0], npos
            return None, npos
        return None, _skip_abba2_value(buf, pos)

    def decode_research_tiers_container(pos: int) -> tuple[list[int], int]:
        """Decode research tier times (`10539` raw / `10557` adapted)."""
        tag = buf[pos]
        if (tag & 0x3F) != 0x00 or (tag & 0xC0) == 0:
            return [], _skip_abba2_value(buf, pos)
        pos += 1
        cnt, pos = _read_count(buf, pos, tag & 0xC0)
        tiers: list[tuple[int, int]] = []
        for _ in range(cnt):
            ck = struct.unpack_from("<H", buf, pos)[0]
            pos += 2
            vtag = buf[pos]
            if ck == k_rt_entry and (vtag & 0x3F) == 0x00 and (vtag & 0xC0) != 0:
                pos += 1
                scnt, pos = _read_count(buf, pos, vtag & 0xC0)
                t_idx = len(tiers)
                t_ms = 0
                for _ in range(scnt):
                    sk = struct.unpack_from("<H", buf, pos)[0]
                    pos += 2
                    if sk == k_rt_idx and buf[pos] == 0x04:
                        t_idx = struct.unpack_from("<i", buf, pos + 1)[0]
                        pos += 5
                    elif sk == k_rt_ms:
                        val_ms, pos = decode_i64_bytes(pos)
                        if val_ms is not None:
                            t_ms = max(0, int(val_ms))
                    else:
                        pos = _skip_abba2_value(buf, pos)
                tiers.append((t_idx, t_ms))
            else:
                pos = _skip_abba2_value(buf, pos)
        tiers.sort(key=lambda pair: pair[0])
        return [ms for _idx, ms in tiers], pos

    def decode_extended_variants_container(pos: int) -> tuple[list[dict[str, Any]], int]:
        """Decode key 10012 (`extended_contract_base` station cost/reward variants)."""
        tag = buf[pos]
        if (tag & 0x3F) != 0x00 or (tag & 0xC0) == 0:
            return [], _skip_abba2_value(buf, pos)
        pos += 1
        cnt, pos = _read_count(buf, pos, tag & 0xC0)
        variants: list[dict[str, Any]] = []
        for _ in range(cnt):
            ck = struct.unpack_from("<H", buf, pos)[0]
            pos += 2
            vtag = buf[pos]
            if ck == 10013 and (vtag & 0x3F) == 0x00 and (vtag & 0xC0) != 0:
                pos += 1
                scnt, pos = _read_count(buf, pos, vtag & 0xC0)
                var: dict[str, Any] = {}
                for _ in range(scnt):
                    sk = struct.unpack_from("<H", buf, pos)[0]
                    pos += 2
                    stag = buf[pos]
                    if sk == 10014 and stag == 0x08:
                        var["station"] = get_str(struct.unpack_from("<I", buf, pos + 1)[0])
                        pos += 5
                    elif sk == 17 and stag == 0x04:
                        var["cost_buy_game"] = struct.unpack_from("<i", buf, pos + 1)[0]
                        pos += 5
                    elif sk == 24 and stag == 0x04:
                        var["cost_sell_game"] = struct.unpack_from("<i", buf, pos + 1)[0]
                        pos += 5
                    elif sk == 31 and stag == 0x04:
                        var["build_exp"] = struct.unpack_from("<i", buf, pos + 1)[0]
                        pos += 5
                    else:
                        pos = _skip_abba2_value(buf, pos)
                if var:
                    variants.append(var)
            else:
                pos = _skip_abba2_value(buf, pos)
        return variants, pos

    _KEEP_ACTION_NAMES = frozenset(
        {
            "create",
            "put",
            "pick",
            "force",
            "create_bus",
            "send_bus",
            "sell_bus",
            "create_train",
            "send_train",
            "create_gambling_train",
            "send_gambling_train",
            "create_mining_trains",
            "send_mining_trains",
        }
    )

    def decode_action_rules_container(pos: int) -> tuple[list[dict[str, list[dict[str, Any]]]], int]:
        """Decode key 620 (`action_rules`) into compact per-tier action item deltas."""
        tag = buf[pos]
        if (tag & 0x3F) != 0x00 or (tag & 0xC0) == 0:
            return [], _skip_abba2_value(buf, pos)
        pos += 1
        cnt, pos = _read_count(buf, pos, tag & 0xC0)
        tiers: list[dict[str, list[dict[str, Any]]]] = []
        for _ in range(cnt):
            bk = struct.unpack_from("<H", buf, pos)[0]
            pos += 2
            btag = buf[pos]
            if bk != 621 or (btag & 0x3F) != 0x00 or (btag & 0xC0) == 0:
                pos = _skip_abba2_value(buf, pos)
                continue
            pos += 1
            bcnt, pos = _read_count(buf, pos, btag & 0xC0)
            tier_actions: dict[str, list[dict[str, Any]]] = {}
            for _ in range(bcnt):
                sk = struct.unpack_from("<H", buf, pos)[0]
                pos += 2
                stag = buf[pos]
                if sk != 616 or (stag & 0x3F) != 0x00 or (stag & 0xC0) == 0:
                    pos = _skip_abba2_value(buf, pos)
                    continue
                pos += 1
                acnt, pos = _read_count(buf, pos, stag & 0xC0)
                for _ in range(acnt):
                    ak = struct.unpack_from("<H", buf, pos)[0]
                    pos += 2
                    atag = buf[pos]
                    if ak != 617 or (atag & 0x3F) != 0x00 or (atag & 0xC0) == 0:
                        pos = _skip_abba2_value(buf, pos)
                        continue
                    pos += 1
                    fcnt, pos = _read_count(buf, pos, atag & 0xC0)
                    aname = ""
                    deltas: list[dict[str, Any]] = []
                    for _ in range(fcnt):
                        fk = struct.unpack_from("<H", buf, pos)[0]
                        pos += 2
                        ftag = buf[pos]
                        if fk == 618 and ftag == 0x08:
                            aname = get_str(struct.unpack_from("<I", buf, pos + 1)[0])
                            pos += 5
                        elif fk == 619 and (ftag & 0x3F) == 0x00 and (ftag & 0xC0) != 0:
                            pos += 1
                            ccnt, pos = _read_count(buf, pos, ftag & 0xC0)
                            for _ in range(ccnt):
                                ck = struct.unpack_from("<H", buf, pos)[0]
                                pos += 2
                                ctag = buf[pos]
                                if ck != 606 or (ctag & 0x3F) != 0x00 or (ctag & 0xC0) == 0:
                                    pos = _skip_abba2_value(buf, pos)
                                    continue
                                pos += 1
                                rcnt, pos = _read_count(buf, pos, ctag & 0xC0)
                                for _ in range(rcnt):
                                    rk = struct.unpack_from("<H", buf, pos)[0]
                                    pos += 2
                                    rtag = buf[pos]
                                    if rk != 610 or (rtag & 0x3F) != 0x00 or (rtag & 0xC0) == 0:
                                        pos = _skip_abba2_value(buf, pos)
                                        continue
                                    pos += 1
                                    icnt, pos = _read_count(buf, pos, rtag & 0xC0)
                                    for _ in range(icnt):
                                        ik = struct.unpack_from("<H", buf, pos)[0]
                                        pos += 2
                                        itag = buf[pos]
                                        if ik != 611 or (itag & 0x3F) != 0x00 or (itag & 0xC0) == 0:
                                            pos = _skip_abba2_value(buf, pos)
                                            continue
                                        pos += 1
                                        pcnt, pos = _read_count(buf, pos, itag & 0xC0)
                                        iname = ""
                                        qty_str = ""
                                        unlocker = ""
                                        for _ in range(pcnt):
                                            pk = struct.unpack_from("<H", buf, pos)[0]
                                            pos += 2
                                            ptag = buf[pos]
                                            if pk == 609 and ptag == 0x08:
                                                iname = get_str(struct.unpack_from("<I", buf, pos + 1)[0])
                                                pos += 5
                                            elif pk == 612 and (ptag & 0x3F) == 0x00 and (ptag & 0xC0) != 0:
                                                pos += 1
                                                qcnt, pos = _read_count(buf, pos, ptag & 0xC0)
                                                for _ in range(qcnt):
                                                    qk = struct.unpack_from("<H", buf, pos)[0]
                                                    pos += 2
                                                    qtag = buf[pos]
                                                    if qk != 613 or (qtag & 0x3F) != 0x00 or (qtag & 0xC0) == 0:
                                                        pos = _skip_abba2_value(buf, pos)
                                                        continue
                                                    pos += 1
                                                    xcnt, pos = _read_count(buf, pos, qtag & 0xC0)
                                                    p_key = ""
                                                    p_val = ""
                                                    for _ in range(xcnt):
                                                        xk = struct.unpack_from("<H", buf, pos)[0]
                                                        pos += 2
                                                        xtag = buf[pos]
                                                        if xk == 614 and xtag == 0x08:
                                                            p_key = get_str(struct.unpack_from("<I", buf, pos + 1)[0])
                                                            pos += 5
                                                        elif xk == 615 and xtag == 0x08:
                                                            p_val = get_str(struct.unpack_from("<I", buf, pos + 1)[0])
                                                            pos += 5
                                                        else:
                                                            pos = _skip_abba2_value(buf, pos)
                                                    if p_key == "min_quantity":
                                                        qty_str = p_val
                                                    elif p_key == "unlocker":
                                                        unlocker = p_val
                                            else:
                                                pos = _skip_abba2_value(buf, pos)
                                        if iname:
                                            item_rec: dict[str, Any] = {"item": iname}
                                            if qty_str:
                                                try:
                                                    item_rec["qty"] = int(qty_str)
                                                except ValueError:
                                                    item_rec["qty"] = qty_str
                                            if unlocker:
                                                item_rec["unlocker"] = unlocker
                                            deltas.append(item_rec)
                        else:
                            pos = _skip_abba2_value(buf, pos)
                    if aname in _KEEP_ACTION_NAMES and deltas:
                        tier_actions[aname] = deltas
            if tier_actions:
                tiers.append(tier_actions)
        return tiers, pos

    def decode_room_ids_container(pos: int) -> tuple[list[int], int]:
        """Decode key 10070 (`{10071: room_id, ...}`)."""
        tag = buf[pos]
        if (tag & 0x3F) != 0x00 or (tag & 0xC0) == 0:
            return [], _skip_abba2_value(buf, pos)
        pos += 1
        cnt, pos = _read_count(buf, pos, tag & 0xC0)
        rooms: list[int] = []
        for _ in range(cnt):
            ck = struct.unpack_from("<H", buf, pos)[0]
            pos += 2
            vtag = buf[pos]
            if ck == 10071 and vtag == 0x04:
                rooms.append(struct.unpack_from("<i", buf, pos + 1)[0])
                pos += 5
            else:
                pos = _skip_abba2_value(buf, pos)
        return rooms, pos

    def decode_contracts_container(pos: int) -> tuple[list[str], int]:
        """Decode key 16 (`{15: contract_name | [contract_names...]}`)."""
        tag = buf[pos]
        if (tag & 0x3F) != 0x00 or (tag & 0xC0) == 0:
            return [], _skip_abba2_value(buf, pos)
        pos += 1
        cnt, pos = _read_count(buf, pos, tag & 0xC0)
        contracts: list[str] = []
        for _ in range(cnt):
            ck = struct.unpack_from("<H", buf, pos)[0]
            pos += 2
            vtag = buf[pos]
            if ck == 15 and vtag == 0x08:
                name = get_str(struct.unpack_from("<I", buf, pos + 1)[0])
                if name:
                    contracts.append(name)
                pos += 5
            else:
                pos = _skip_abba2_value(buf, pos)
        return contracts, pos

    def decode_materials_container(pos: int) -> tuple[dict[str, int], int]:
        """Decode key 53 (`{52: {50: material_name, 51: count}, ...}`)."""
        tag = buf[pos]
        if (tag & 0x3F) != 0x00 or (tag & 0xC0) == 0:
            return {}, _skip_abba2_value(buf, pos)
        pos += 1
        cnt, pos = _read_count(buf, pos, tag & 0xC0)
        materials: dict[str, int] = {}
        for _ in range(cnt):
            ck = struct.unpack_from("<H", buf, pos)[0]
            pos += 2
            vtag = buf[pos]
            if ck == 52 and (vtag & 0x3F) == 0x00 and (vtag & 0xC0) != 0:
                pos += 1
                sub_cnt, pos = _read_count(buf, pos, vtag & 0xC0)
                mat_name = ""
                mat_qty = 0
                for _ in range(sub_cnt):
                    sk = struct.unpack_from("<H", buf, pos)[0]
                    pos += 2
                    stag = buf[pos]
                    if sk == 50 and stag == 0x08:
                        mat_name = get_str(struct.unpack_from("<I", buf, pos + 1)[0])
                        pos += 5
                    elif sk == 51 and stag == 0x04:
                        mat_qty = struct.unpack_from("<i", buf, pos + 1)[0]
                        pos += 5
                    else:
                        pos = _skip_abba2_value(buf, pos)
                if mat_name and mat_qty > 0:
                    materials[mat_name] = materials.get(mat_name, 0) + mat_qty
            else:
                pos = _skip_abba2_value(buf, pos)
        return materials, pos

    pos = 8
    root_tag = buf[pos]
    pos += 1
    root_cnt, pos = _read_count(buf, pos, root_tag & 0xC0)

    objects: dict[str, dict[str, Any]] = {}
    for _ in range(root_cnt):
        root_key = struct.unpack_from("<H", buf, pos)[0]
        pos += 2
        if root_key == 500:
            pos = _skip_abba2_value(buf, pos)
            continue
        obj_tag = buf[pos]
        pos += 1
        if (obj_tag & 0x3F) != 0x00 or (obj_tag & 0xC0) == 0:
            pos = _skip_abba2_value(buf, pos - 1)
            continue
        obj_cnt, pos = _read_count(buf, pos, obj_tag & 0xC0)
        entry: dict[str, Any] = {}
        for _ in range(obj_cnt):
            k = struct.unpack_from("<H", buf, pos)[0]
            pos += 2
            vtag = buf[pos]
            if k in wanted_int_keys and vtag == 0x04:
                val_int = struct.unpack_from("<i", buf, pos + 1)[0]
                # Omit zero values on sparse expand-only fields to keep catalog compact.
                if val_int != 0 or k not in (22, 49, 621, 10095):
                    entry[wanted_int_keys[k]] = val_int
                pos += 5
            elif k in wanted_bool_keys and vtag == 0x01:
                entry[wanted_bool_keys[k]] = bool(buf[pos + 1])
                pos += 2
            elif k in wanted_str_keys and vtag == 0x08:
                val_str = get_str(struct.unpack_from("<I", buf, pos + 1)[0])
                if val_str:
                    entry[wanted_str_keys[k]] = val_str
                pos += 5
            elif k == 16:
                contracts, pos = decode_contracts_container(pos)
                if contracts:
                    entry["contracts"] = contracts
            elif k == 53:
                materials, pos = decode_materials_container(pos)
                if materials:
                    entry["materials"] = materials
            elif k == 620:
                action_rules, pos = decode_action_rules_container(pos)
                if action_rules:
                    entry["action_rules"] = action_rules
            elif k == 10012:
                ext_vars, pos = decode_extended_variants_container(pos)
                if ext_vars:
                    entry["extended_variants"] = ext_vars
            elif k == 10070:
                room_ids, pos = decode_room_ids_container(pos)
                if room_ids:
                    entry["room_ids"] = room_ids
            elif k == 10412:
                repair_ms, pos = decode_i64_bytes(pos)
                if repair_ms is not None and repair_ms > 0:
                    entry["repair_length_ms"] = int(repair_ms)
            elif k == k_rt_root:
                tier_ms, pos = decode_research_tiers_container(pos)
                if tier_ms:
                    entry["research_tier_ms"] = tier_ms
            else:
                pos = _skip_abba2_value(buf, pos)
        # Keep `action_rules` only on transport/contract/research items to keep JSON compact.
        if "action_rules" in entry:
            sc = str(entry.get("superclass") or "")
            keep_rules = (
                "transport" in sc
                or "contract" in sc
                or "research" in sc
                or bool(entry.get("transport_type"))
                or bool(entry.get("produce_barn_item"))
            )
            if not keep_rules:
                entry.pop("action_rules", None)
        if "extended_variants" in entry:
            first_var = entry["extended_variants"][0]
            if "cost_buy_game" not in entry and "cost_buy_game" in first_var:
                entry["cost_buy_game"] = first_var["cost_buy_game"]
            if "cost_sell_game" not in entry and "cost_sell_game" in first_var:
                entry["cost_sell_game"] = first_var["cost_sell_game"]
            if "build_exp" not in entry and "build_exp" in first_var:
                entry["build_exp"] = first_var["build_exp"]
        type_name = entry.pop("type_name", None)
        if type_name:
            objects[type_name] = entry
    return objects


_AIRPORT_LUA_SHIM_MARKER = "-- [407-compat] get_table_size shim"
_AIRPORT_LUA_SHIM = (
    f"{_AIRPORT_LUA_SHIM_MARKER}\n"
    "local get_table_size = get_table_size or function(t)\n"
    "    local n = 0\n"
    "    if type(t) == 'table' then\n"
    "        for _ in pairs(t) do n = n + 1 end\n"
    "    end\n"
    "    return n\n"
    "end\n\n"
)


_CRAFT_HELICOPTER_OLD = 'local model = get_skins_manager():get_skin_for_item("craft_helicopter")'
_CRAFT_HELICOPTER_NEW = (
    'local _sm = get_skins_manager(); '
    'local model = (_sm and _sm:get_skin_for_item("craft_helicopter")) or "craft_helicopter"'
)
_CITY_MAP_WARP_OLD = "if framework:is_enable_map_warp_tool() then"
_CITY_MAP_WARP_NEW = "if framework.is_enable_map_warp_tool and framework:is_enable_map_warp_tool() then"
_CITY_MAP_NOTIFY_OLD = "framework:country_view():update_hud_buttons()"
_CITY_MAP_NOTIFY_NEW = (
    "local _cv = framework:country_view(); "
    "if _cv then if _cv.update_hud_buttons then _cv:update_hud_buttons() "
    "elseif _cv.update_map_button then _cv:update_map_button() end end"
)
_CITY_MAP_BUTTONS_REQUIRE = "require('city_map_dlg_buttons')"
_CITY_MAP_FAST_MOVE_MARKER = "-- [407-compat] international fast_move buttons"
_CITY_MAP_FAST_MOVE_SHIM = (
    f"{_CITY_MAP_FAST_MOVE_MARKER}\n"
    "local _407_fast_move_buttons = {\n"
    '\t{ btn_list = { {name = "military", level = 27, can_notify = false}, '
    '{name = "uber_telecom", level = 39, can_notify = true}, '
    '{name = "ringroad", level = 31, can_notify = false}, '
    '{name = "rapid_collection", level = 27, can_notify = true}, '
    '{name = "train", level = 24, can_notify = false} } },\n'
    '\t{ btn_list = { {name = "trolley", level = 45, can_notify = false} } },\n'
    "\t{ btn_list = {} },\n"
    "\t{ btn_list = {} },\n"
    '\t{ btn_list = { {name = "monorail", level = 40, can_notify = false} } },\n'
    "\t{ btn_list = {} }\n"
    "}\n"
    "function get_fast_move_button()\n"
    "\treturn _407_fast_move_buttons\n"
    "end\n"
)


def adapt_object_images_zip_for_407(
    src_zip: str | Path, dst_zip: str | Path | None = None
) -> dict[str, Any]:
    """Patch post-4.07 Lua scripts inside UI update zips for 4.07 compatibility.

    1. `scripts2/airport_new_plane.lua`: injects local fallback for `get_table_size`
       (added after 4.07).
    2. `scripts2/craft_helicopter.lua`: guards `get_skins_manager()` nil dereference
       when 4.07 lacks `lua_mechanics_manager`.
    3. `city_map_dlg.lua`: guards 6 unguarded `framework:is_enable_map_warp_tool()`
       calls inside `build_zone()` (method added after 4.07; unguarded calls abort
       `draw_map()` mid-loop, leaving the World Map half-scaled and missing outer rooms),
       and overrides `get_fast_move_button()` with the full 4.07 international button
       list (`military`, `uber_telecom`, `ringroad`, `rapid_collection`, `train`,
       `trolley`, `monorail`) so RU-base 4.07 APKs (`is_international == false`) do
       not hide the GSM cellular tower (`uber_telecom`) and railway (`train`) entries.
    4. `city_map_dlg_buttons.lua` (present in `client_images_update.*.zip`): applies
       the same `get_fast_move_button()` override so notification badges also match.
    """
    src = Path(src_zip)
    dst = Path(dst_zip) if dst_zip is not None else src
    patched_members: list[str] = []
    already_patched_members: list[str] = []

    tmp_dst = dst.with_suffix(dst.suffix + ".tmp")
    with zipfile.ZipFile(src, "r") as zin, zipfile.ZipFile(tmp_dst, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            raw = zin.read(info.filename)
            if info.filename == "scripts2/airport_new_plane.lua":
                text = raw.decode("utf-8", "replace")
                if _AIRPORT_LUA_SHIM_MARKER in text:
                    already_patched_members.append(info.filename)
                else:
                    raw = (_AIRPORT_LUA_SHIM + text).encode("utf-8")
                    patched_members.append(info.filename)
            elif info.filename == "scripts2/craft_helicopter.lua":
                text = raw.decode("utf-8", "replace")
                if _CRAFT_HELICOPTER_NEW in text:
                    already_patched_members.append(info.filename)
                elif _CRAFT_HELICOPTER_OLD in text:
                    raw = text.replace(_CRAFT_HELICOPTER_OLD, _CRAFT_HELICOPTER_NEW, 1).encode("utf-8")
                    patched_members.append(info.filename)
            elif info.filename == "city_map_dlg.lua":
                text = raw.decode("utf-8", "replace")
                changed = False
                if _CITY_MAP_WARP_OLD in text:
                    text = text.replace(_CITY_MAP_WARP_OLD, _CITY_MAP_WARP_NEW)
                    changed = True
                if _CITY_MAP_BUTTONS_REQUIRE in text and _CITY_MAP_FAST_MOVE_MARKER not in text:
                    text = text.replace(
                        _CITY_MAP_BUTTONS_REQUIRE,
                        f"{_CITY_MAP_BUTTONS_REQUIRE}\n{_CITY_MAP_FAST_MOVE_SHIM}",
                        1,
                    )
                    changed = True
                if changed:
                    raw = text.encode("utf-8")
                    patched_members.append(info.filename)
                elif _CITY_MAP_WARP_NEW in text or _CITY_MAP_FAST_MOVE_MARKER in text:
                    already_patched_members.append(info.filename)
            elif info.filename == "city_map_dlg_buttons.lua":
                text = raw.decode("utf-8", "replace")
                if _CITY_MAP_FAST_MOVE_MARKER in text:
                    already_patched_members.append(info.filename)
                else:
                    raw = (text.rstrip() + "\n\n" + _CITY_MAP_FAST_MOVE_SHIM).encode("utf-8")
                    patched_members.append(info.filename)
            elif info.filename == "city_map_dlg_notification_scripting.lua":
                text = raw.decode("utf-8", "replace")
                if _CITY_MAP_NOTIFY_OLD in text:
                    raw = text.replace(_CITY_MAP_NOTIFY_OLD, _CITY_MAP_NOTIFY_NEW).encode("utf-8")
                    patched_members.append(info.filename)
                elif _CITY_MAP_NOTIFY_NEW in text:
                    already_patched_members.append(info.filename)
            zout.writestr(info, raw)
    tmp_dst.replace(dst)
    return {
        "src": str(src),
        "dst": str(dst),
        "patched": bool(patched_members),
        "already_patched": bool(already_patched_members) and not patched_members,
        "patched_members": patched_members,
        "already_patched_members": already_patched_members,
        "size": dst.stat().st_size,
    }


def adapt_city_earth_for_407(src_dat: str | Path, dst_dat: str | Path) -> dict[str, Any]:
    """Adapt rev-83782 city_earth.dat overlays for Megapolis 4.07.

    4.07's `earth_descriptor_room` JSON loader (libaCity.so `0xd277c0..0xd27814`)
    expects each `overlays.<name>.variants.<variant>` value to be a JSON array of
    row strings directly. Rev-83782 wrapped each variant into an object
    `{"map": [...], "source_img": "...", "source_img_offset": [...]}` across all
    rooms, causing 4.07 to index index [1] (`"source_img"`) as row 1 and skip all
    other rows (breaking the international airport concrete flying field and all
    other earth overlays).
    """
    src = Path(src_dat)
    dst = Path(dst_dat)
    doc = json.loads(src.read_text(encoding="utf-8"))
    rooms = doc.get("descriptor", {}).get("rooms", [])
    overlays_scanned = 0
    variants_unwrapped = 0
    for room in rooms:
        overlays = room.get("overlays")
        if not isinstance(overlays, dict):
            continue
        for ov in overlays.values():
            if not isinstance(ov, dict):
                continue
            overlays_scanned += 1
            variants = ov.get("variants")
            if not isinstance(variants, dict):
                continue
            for vname, vval in list(variants.items()):
                if isinstance(vval, dict) and isinstance(vval.get("map"), list):
                    variants[vname] = vval["map"]
                    variants_unwrapped += 1
    dst.parent.mkdir(parents=True, exist_ok=True)
    encoded = (json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    # 4.07's read_stream_to_string() (libaCity.so 0x1f6a324) reads 8192-byte chunks and
    # returns false if read() yields 0 before eof() is flagged — i.e., any file whose
    # exact byte length is a multiple of 8192 fails to load!
    if len(encoded) % 8192 == 0:
        encoded += b"\n"
    tmp = dst.with_suffix(dst.suffix + ".tmp")
    tmp.write_bytes(encoded)
    tmp.replace(dst)
    return {
        "src": str(src),
        "dst": str(dst),
        "rooms_scanned": len(rooms),
        "overlays_scanned": overlays_scanned,
        "variants_unwrapped": variants_unwrapped,
        "size": dst.stat().st_size,
    }


# 2016–2018 classic main questline roots in rev-83782 `city_quests.yml` that
# Social Quantum sealed behind `level: 99999/999999` or stringless starter parents
# when introducing the 2024 Megapolis 2.0 `quest10204xx..10209xx` redesign.
# Every quest in these chains has verified Chinese localization (`:name`,
# `:description_text`, `:goal_0`), 100% locally cached goal thumbnails, and
# 100% 4.07-native buildings.
CLASSIC_407_QUEST_ROOT_LEVELS: dict[str, int] = {
    "quest20102": 1,     # 城市正在不断发展！(-> 20103 -> 20104 -> 20109, 20110)
    "quest20202": 1,     # 绿色植物 (-> 20203_fb)
    "quest20204_fb": 2,  # 基础设施和物流 (-> 20205_fb -> 20206)
    "quest20208": 2,     # 零售店 (-> 20209 -> 20107 -> 20108, 20210, 20211 -> 20213 -> 22018)
    "quest20116": 3,     # 为城市提供商品 (-> 20117 -> 20118)
    "quest20021": 3,     # 城市物流 (停车场 + 白杨)
    "quest20214": 4,     # 能源之都 (发电厂 + 电力上限 150)
    "quest20105": 4,     # 生产部门 (装配线)
    "quest27": 5,        # 现代化房屋
    "quest20216": 6,     # 新领域 13x13 (-> 20217 -> 58..61)
    "quest28": 6,        # 豪华小别墅
    "quest30": 7,        # 教育和文化 (学校 + 艺术画廊)
    "quest36": 7,        # 欢乐时光 (收税 + 保龄球馆)
    "quest10076551": 8,  # 航天业的经营并非儿戏 (经典老机场 12 连任务 10076551..10076562)
}

CLASSIC_407_AIRPORT_CHAIN_FOLLOWUPS: frozenset[str] = frozenset(
    f"quest{qid}" for qid in range(10076552, 10076563)
)

# Obsolete online-only / cross-platform promo quests that cannot complete offline.
OBSOLETE_ONLINE_PROMO_QUESTS: frozenset[str] = frozenset(
    {
        "quest21002",   # 正在注册 SQ 网络
        "quest70108",   # 在 iPad 上连接 Facebook
        "quest70288",   # 跨平台同步提示
        "quest71025",   # 在移动设备上进行游戏
        "quest71026",
        "quest71027",
        "quest71028",
        "quest1076097", # 新手工具箱促销
    }
)

_QUEST_BLOCK_HEADER_RE = re.compile(r"^([a-zA-Z0-9_]+):(?:\s*&[^\s]+)?\s*$")
_QUEST_ID_RE = re.compile(r"^\s+id:\s*(-?\d+)\s*$", re.MULTILINE)
_QUEST_GOAL_KLASS_RE = re.compile(r"\bklass:\s*([a-zA-Z0-9_]+)\b")
_QUEST_LEVEL_GATE_LINE = "  - {type: user, klass: level, count: 99999}"


def _extract_require_span(block_lines: list[str]) -> tuple[int, int] | None:
    """Locate `[start, end)` line indices of the `  require:` section inside a quest block."""
    req_start: int | None = None
    for idx, line in enumerate(block_lines):
        if re.match(r"^  require:\s*$", line):
            req_start = idx
            break
    if req_start is None:
        return None
    req_end = len(block_lines)
    for idx in range(req_start + 1, len(block_lines)):
        line = block_lines[idx]
        if re.match(r"^  [a-zA-Z0-9_]+:", line):
            req_end = idx
            break
    return req_start, req_end


def _gate_quest_block(block_lines: list[str]) -> tuple[list[str], bool]:
    """Ensure a quest block carries a level-99999 require gate without deleting YAML anchors."""
    span = _extract_require_span(block_lines)
    if span is not None:
        s, e = span
        req_slice = block_lines[s:e]
        if any("count: 99999" in line for line in req_slice):
            return block_lines, False
        # Insert before trailing blank/comment lines inside the require slice.
        insert_at = e
        while insert_at > s + 1 and (
            not block_lines[insert_at - 1].strip()
            or block_lines[insert_at - 1].lstrip().startswith("#")
        ):
            insert_at -= 1
        updated = block_lines[:insert_at] + [_QUEST_LEVEL_GATE_LINE] + block_lines[insert_at:]
        return updated, True

    insert_at = 1
    for idx, line in enumerate(block_lines[1:], start=1):
        if re.match(r"^  (?:<<|id):", line):
            insert_at = idx + 1
        elif re.match(r"^  (?:goal|reward):", line):
            break
    updated = (
        block_lines[:insert_at]
        + ["  require:", _QUEST_LEVEL_GATE_LINE]
        + block_lines[insert_at:]
    )
    return updated, True


def _replace_quest_require_level(block_lines: list[str], level: int) -> tuple[list[str], bool]:
    """Replace a quest block's `require:` list with a clean single level threshold."""
    target_line = f"  - {{type: user, klass: level, count: {int(level)}}}"
    span = _extract_require_span(block_lines)
    if span is None:
        insert_at = 1
        for idx, line in enumerate(block_lines[1:], start=1):
            if re.match(r"^  (?:<<|id):", line):
                insert_at = idx + 1
            elif re.match(r"^  (?:goal|reward):", line):
                break
        return (
            block_lines[:insert_at]
            + ["  require:", target_line]
            + block_lines[insert_at:],
            True,
        )
    s, e = span
    trailing: list[str] = []
    trim_end = e
    while trim_end > s + 1 and (
        not block_lines[trim_end - 1].strip()
        or block_lines[trim_end - 1].lstrip().startswith("#")
    ):
        trailing.append(block_lines[trim_end - 1])
        trim_end -= 1
    trailing.reverse()
    new_req = ["  require:", target_line] + trailing
    if block_lines[s:e] == new_req:
        return block_lines, False
    return block_lines[:s] + new_req + block_lines[e:], True


def _strip_dummy_level_gate(block_lines: list[str]) -> tuple[list[str], bool]:
    """Remove `count: 999999` / `count: 99999` level gates from a quest block's `require:` list."""
    span = _extract_require_span(block_lines)
    if span is None:
        return block_lines, False
    s, e = span
    new_slice = [
        line
        for line in block_lines[s:e]
        if not ("klass: level" in line and ("count: 999999" in line or "count: 99999" in line))
    ]
    if len(new_slice) == e - s:
        return block_lines, False
    return block_lines[:s] + new_slice + block_lines[e:], True


def _block_targets_unsupported_superclass(
    block_text: str,
    catalog: dict[str, dict[str, Any]] | None,
) -> bool:
    if not catalog:
        return False
    in_goal = False
    for line in block_text.splitlines():
        if re.match(r"^  goal:\s*$", line):
            in_goal = True
            continue
        if in_goal:
            if re.match(r"^  [a-zA-Z0-9_]+:", line):
                break
            for m in _QUEST_GOAL_KLASS_RE.finditer(line):
                klass = m.group(1)
                entry = catalog.get(klass)
                if entry and str(entry.get("superclass") or "") in POST_407_UNSUPPORTED_SHOP_SUPERCLASSES:
                    return True
    return False


def adapt_city_quests_for_407(
    src_path: str | Path,
    dst_path: str | Path,
    *,
    catalog: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Adapt rev-83782 `city_quests.yml` for 2018 Megapolis 4.07 era purity.

    Preserves 100% of YAML anchors (`&...`) by gating incompatible quests via
    `require: level >= 99999` instead of deleting blocks:
    - Blocks 2024 Megapolis 2.0 redesign quests (`id` in `1020400..1020999`)
      whose `:goal_0` strings and thumbnails are absent in 4.07.
    - Blocks all `goal_rewards:` quests (post-4.07 schema that SEGV-crashes
      4.07's `city_quest_success_controller::prepare_awards`).
    - Blocks non-badge quests whose `goal:` references unsupported post-4.07
      building superclasses (when `catalog` is provided), plus obsolete online
      registration/cross-platform promo quests.
    - Revives the intact 2016–2018 classic main questline (Lv.1–Lv.8, including
      the 12-step classic airport chain `quest10076551..10076562`) with verified
      Chinese text, locally cached thumbnails, and 4.07-native buildings.
    """
    src = Path(src_path)
    dst = Path(dst_path)
    lines = src.read_text(encoding="utf-8").splitlines()

    # Partition file into top-level blocks preserving preamble and trailing lines verbatim.
    spans: list[tuple[str | None, int, int]] = []
    cur_key: str | None = None
    cur_start = 0
    for idx, line in enumerate(lines):
        if line and not line[0].isspace() and not line.startswith("#"):
            m = _QUEST_BLOCK_HEADER_RE.match(line)
            if idx > cur_start:
                spans.append((cur_key, cur_start, idx))
            cur_key = m.group(1) if m else None
            cur_start = idx
    if cur_start < len(lines):
        spans.append((cur_key, cur_start, len(lines)))

    gated_redesign = 0
    gated_post_407_tutorials = 0
    gated_goal_rewards = 0
    gated_unsupported_class = 0
    gated_obsolete_promo = 0
    revived_roots = 0
    revived_airport_followups = 0
    airport_anchor_adapted = False

    out_lines: list[str] = []
    for key, start, end in spans:
        blk = lines[start:end]
        if key == "airport_quest":
            new_blk: list[str] = []
            changed = False
            for line in blk:
                if line.strip() == "<<: *quest_event":
                    new_blk.append("  <<: *quest")
                    changed = True
                elif re.match(r'^  event:\s*["\']?airport_event["\']?\s*$', line):
                    changed = True
                    continue
                else:
                    new_blk.append(line)
            airport_anchor_adapted = changed
            out_lines.extend(new_blk)
            continue

        if key is None:
            out_lines.extend(blk)
            continue

        if key in CLASSIC_407_QUEST_ROOT_LEVELS:
            new_blk, changed = _replace_quest_require_level(blk, CLASSIC_407_QUEST_ROOT_LEVELS[key])
            if changed:
                revived_roots += 1
            out_lines.extend(new_blk)
            continue

        if key in CLASSIC_407_AIRPORT_CHAIN_FOLLOWUPS:
            new_blk, changed = _strip_dummy_level_gate(blk)
            if changed:
                revived_airport_followups += 1
            out_lines.extend(new_blk)
            continue

        blk_text = "\n".join(blk)
        qid_m = _QUEST_ID_RE.search(blk_text)
        qid = int(qid_m.group(1)) if qid_m else -1
        # Skip YAML template anchors and negative-ID abstract base blocks.
        if qid <= 0:
            out_lines.extend(blk)
            continue

        is_badge = (
            key.startswith("badge_")
            or "_badge_" in key
            or "<<: *badge" in blk_text
            or "badge: true" in blk_text
            or "quest_type: badge" in blk_text
        )
        if is_badge:
            out_lines.extend(blk)
            continue

        reason: str | None = None
        if 1020400 <= qid <= 1020999:
            reason = "redesign"
        elif 10300000 <= qid <= 10399999 or key.startswith("quests_editing_field_tutors_"):
            reason = "post_407_tutorials"
        elif "goal_rewards:" in blk_text:
            reason = "goal_rewards"
        elif key in OBSOLETE_ONLINE_PROMO_QUESTS:
            reason = "obsolete_promo"
        elif _block_targets_unsupported_superclass(blk_text, catalog):
            reason = "unsupported_class"

        if reason is not None:
            new_blk, changed = _gate_quest_block(blk)
            if changed:
                if reason == "redesign":
                    gated_redesign += 1
                elif reason == "post_407_tutorials":
                    gated_post_407_tutorials += 1
                elif reason == "goal_rewards":
                    gated_goal_rewards += 1
                elif reason == "obsolete_promo":
                    gated_obsolete_promo += 1
                elif reason == "unsupported_class":
                    gated_unsupported_class += 1
            out_lines.extend(new_blk)
        else:
            out_lines.extend(blk)

    encoded = ("\n".join(out_lines) + "\n").encode("utf-8")
    if len(encoded) % 8192 == 0:
        encoded += b"\n"
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(dst.suffix + ".tmp")
    tmp.write_bytes(encoded)
    tmp.replace(dst)
    return {
        "src": str(src),
        "dst": str(dst),
        "gated_redesign": gated_redesign,
        "gated_post_407_tutorials": gated_post_407_tutorials,
        "gated_goal_rewards": gated_goal_rewards,
        "gated_unsupported_class": gated_unsupported_class,
        "gated_obsolete_promo": gated_obsolete_promo,
        "revived_roots": revived_roots,
        "revived_airport_followups": revived_airport_followups,
        "airport_anchor_adapted": airport_anchor_adapted,
        "size": dst.stat().st_size,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Adapt rev-83782 city_items_2.bin key IDs for Megapolis 4.07")
    parser.add_argument("src", type=Path, help="Input rev-83782 city_items_2.bin")
    parser.add_argument("dst", type=Path, help="Output 4.07-adapted city_items_2.bin")
    parser.add_argument(
        "--export-catalog",
        type=Path,
        default=None,
        help="Optional path to export extracted gameplay catalog JSON",
    )
    parser.add_argument(
        "--merge-hierarchy",
        nargs=3,
        metavar=("HIERARCHY_YML", "DRAWINGS_YML", "DST_YML"),
        type=Path,
        default=None,
        help="Optional: also merge drawings.yml (and --quests-updates if supplied) into city_hierarchy.yml for 4.07",
    )
    parser.add_argument(
        "--quests-updates",
        type=Path,
        default=None,
        help="Optional: rev-83782 quests_updates.yml to merge quests_goals_updates into --merge-hierarchy",
    )
    parser.add_argument(
        "--adapt-city-options",
        nargs=2,
        metavar=("SRC_OPTIONS_YML", "DST_OPTIONS_YML"),
        type=Path,
        default=None,
        help="Optional: inject 4.07 quest_goals_hints_templates into city_options.yml",
    )
    parser.add_argument(
        "--patch-object-images-zip",
        type=Path,
        default=None,
        help="Optional: patch scripts2/airport_new_plane.lua get_table_size in-place inside an object_images zip",
    )
    parser.add_argument(
        "--adapt-city-earth",
        nargs=2,
        metavar=("SRC_DAT", "DST_DAT"),
        type=Path,
        default=None,
        help="Optional: unwrap rev-83782 city_earth.dat overlay variant objects into 4.07 row arrays",
    )
    parser.add_argument(
        "--adapt-city-quests",
        nargs=2,
        metavar=("SRC_QUESTS_YML", "DST_QUESTS_YML"),
        type=Path,
        default=None,
        help="Optional: adapt rev-83782 city_quests.yml for 4.07 era purity (block 2024 redesign/goal_rewards, revive 2016-2018 classic quests)",
    )
    args = parser.parse_args()
    report = adapt_city_items_for_407(args.src, args.dst)
    print(json.dumps(report, indent=2))
    extracted_catalog: dict[str, dict[str, Any]] | None = None
    if args.export_catalog or args.adapt_city_quests:
        extracted_catalog = extract_catalog_from_abba2(args.dst, adapted_407=True)
    if args.export_catalog and extracted_catalog is not None:
        args.export_catalog.parent.mkdir(parents=True, exist_ok=True)
        args.export_catalog.write_text(
            json.dumps({"version": "abba2-407-adapted", "objects": extracted_catalog}, ensure_ascii=False),
            encoding="utf-8",
        )
        print(f"Exported {len(extracted_catalog)} objects to {args.export_catalog}")
    if args.merge_hierarchy:
        h_report = adapt_city_hierarchy_for_407(
            *args.merge_hierarchy,
            quests_updates_path=args.quests_updates,
        )
        print(json.dumps(h_report, indent=2))
    if args.adapt_city_options:
        o_report = adapt_city_options_for_407(*args.adapt_city_options)
        print(json.dumps(o_report, indent=2))
    if args.patch_object_images_zip:
        z_report = adapt_object_images_zip_for_407(args.patch_object_images_zip)
        print(json.dumps(z_report, indent=2))
    if args.adapt_city_earth:
        e_report = adapt_city_earth_for_407(*args.adapt_city_earth)
        print(json.dumps(e_report, indent=2))
    if args.adapt_city_quests:
        q_report = adapt_city_quests_for_407(
            *args.adapt_city_quests,
            catalog=extracted_catalog,
        )
        print(json.dumps(q_report, indent=2))


if __name__ == "__main__":
    main()
