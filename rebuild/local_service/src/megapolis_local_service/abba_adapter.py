from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import re
import struct
import sys
import zipfile
import zlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

if __package__:
    from .classic_407 import BUS_STATION_RELOCATIONS, POST_407_FIXED_PLACES, POST_407_UNSUPPORTED_SHOP_ITEMS
    from .models import BELTWAY_COINS_LIMIT_SCALE, RAILWAY_CAPACITY_SCALE, SIGNAL_TOWER_COINS_LIMIT_SCALE
else:  # Also support direct invocation of abba_adapter.py.
    from classic_407 import BUS_STATION_RELOCATIONS, POST_407_FIXED_PLACES, POST_407_UNSUPPORTED_SHOP_ITEMS
    from models import BELTWAY_COINS_LIMIT_SCALE, RAILWAY_CAPACITY_SCALE, SIGNAL_TOWER_COINS_LIMIT_SCALE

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
        # Classic Lv.15 city factory required by the 6-castle Room-0 landmark chain
        # (`swallow_nest` -> `castle_de_haar` -> `peles_castle` -> `castle_drachenburg`
        # -> `castle_de_la_pena` -> `castle_neuschwanstein`), delisted in rev-83782.
        "institute_of_history_buildsite",
    }
)
SHOP_AVAILABLE_407_KEY = 82
SHOP_VISIBLE_407_KEY = 10069
SHOP_ACTION_OVERRIDE_407_KEY = 119
SHOP_SUBCATEGORY_407_KEY = 11114

# Free-land companion buildings required by friend-assisted contracts that were
# originally timed-event quest rewards (`shop_available=False`, `cost_buy_game=0`)
# or delisted from their host's `key 117` (`sub_shop_department`) menu / hidden
# in `extra`. Each entry maps `type_name -> (shop_department, main_shop_subcat)`:
# - Group A1 (24 unique items; host already exposes a `key 117` `*_items` menu):
#   placed directly into the host's existing `*_items` menu without cluttering
#   the main shop (`main_shop_subcat=None`). `cipriani_hotel_rome` is omitted so
#   `rains_palace_items` does not show two identical `cipriani_hotel` cards.
# - Group B1 (15 items; host has no `key 117` menu, plus `fabulous_winter_palace`):
#   placed into standard main shop `leisures`/`terrains` tabs with coin pricing
#   (keeping existing `cost_buy_game > 0`, otherwise deriving `cost_sell_game * 5`
#   and dropping conflicting `cost_buy_real`).
CONTRACT_ASSIST_COMPANION_SHOP_RESTORE: dict[str, tuple[str, str | None]] = {
    # Group A1: host already has `key 117` (`*_items`) menu
    "astro_campus": ("astro_train_center_items", None),
    "space_telescope_comm_center": ("space_science_center_items", None),
    "automobile_museum_rome": ("fairgrounds_items", None),
    "basketball_monument": ("basketball_dev_league_items", None),
    "cipriani_hotel": ("rains_palace_items", None),
    "department_natural_resources": ("base_hydrotechnicians_items", None),
    "dyno_park": ("hotel_complex_items", None),
    "experimental_solar_powerplant": ("center_environmental_studies_items", None),
    "flight_school": ("club_pilots_items", None),
    "gold_museum": ("gold_mining_company_items", None),
    "installation_the_snake": ("statue_burning_man_items", None),
    "institute_hospitality_business": ("administration_hotel_complex_shima_items", None),
    "martial_arts_museum": ("school_martial_arts_items", None),
    "monument_knight": ("club_military_reconstruction_items", None),
    "museum_history_polo_lond": ("polo_club_items", None),
    "night_club_pulse_berlin": ("open_air_playground_items", None),
    "planetarium2": ("astro_train_center_items", None),
    "pyramid_arena": ("basketball_dev_league_items", None),
    "royal_chapel_wash": ("faneuil_hall_items", None),
    "sacred_heart_hospital": ("youth_welfare_center_items", None),
    "sad_appeases": ("school_martial_arts_items", None),
    "saint_mark_lion": ("rains_palace_items", None),
    "school_sommelier_par": ("grape_farm_items", None),
    "windsor_castle_lond": ("uaythollsky_palace_items", None),
    # Group B1: free-land companions without host `key 117` menu -> main shop
    "abandoned_manor": ("leisures", "culture"),
    "abandoned_skyscraper": ("leisures", "culture"),
    "bavaria_statue": ("terrains", "flower_beds"),
    "bavarian_national_museum": ("leisures", "culture"),
    "biathlon_statue": ("terrains", "flower_beds"),
    "blimp_base": ("leisures", "culture"),
    "fabulous_winter_palace": ("leisures", "culture"),
    "holographic_movie_theater": ("leisures", "culture"),
    "hunters_club": ("leisures", "culture"),
    "lounge_cafe": ("leisures", "culture"),
    "museum_of_world_ocean": ("leisures", "culture"),
    "pavilion_for_rest": ("terrains", "flower_beds"),
    "pumpkin_bazaar": ("leisures", "culture"),
    "rock_n_roll_king_statue": ("terrains", "flower_beds"),
    "wax_museum": ("leisures", "culture"),
}
SUB_SHOP_DEPT_407_KEY = 117
SUB_SHOP_ITEMS_407_KEY = 10050
CONTRACT_ASSIST_HOST_MENU_APPEND: dict[str, tuple[str, ...]] = {}
for _comp_nm, (_comp_dept, _comp_subcat) in CONTRACT_ASSIST_COMPANION_SHOP_RESTORE.items():
    if _comp_subcat is None:
        CONTRACT_ASSIST_HOST_MENU_APPEND[_comp_dept] = (
            *CONTRACT_ASSIST_HOST_MENU_APPEND.get(_comp_dept, ()),
            _comp_nm,
        )

_ROOM0_OVERLAY_PATH = Path(__file__).resolve().parent / "content" / "classic_407_room0_overlay.json"
_CLASSIC_MATERIALS_2018_PATH = (
    Path(__file__).resolve().parent / "content" / "classic_407_materials_2018.json"
)
_CLASSIC_PRICING_2018_PATH = (
    Path(__file__).resolve().parent / "content" / "classic_407_pricing_2018.json"
)


def _load_room0_overlay() -> dict[str, Any]:
    with _ROOM0_OVERLAY_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _load_classic_materials_2018() -> dict[str, tuple[tuple[str, int], ...]]:
    with _CLASSIC_MATERIALS_2018_PATH.open("r", encoding="utf-8") as fh:
        payload = json.load(fh)
    raw_overrides = payload.get("overrides") or {}
    result: dict[str, tuple[tuple[str, int], ...]] = {}
    for obj_name, mat_dict in raw_overrides.items():
        pairs = tuple((str(m_name), int(m_qty)) for m_name, m_qty in sorted(mat_dict.items()))
        if pairs:
            result[str(obj_name)] = pairs
    return result


def _load_classic_pricing_2018() -> dict[str, dict[str, int]]:
    with _CLASSIC_PRICING_2018_PATH.open("r", encoding="utf-8") as fh:
        payload = json.load(fh)
    raw_overrides = payload.get("overrides") or {}
    result: dict[str, dict[str, int]] = {}
    for obj_name, fields in raw_overrides.items():
        clean: dict[str, int] = {}
        for k in ("level", "cost_buy_game", "build_exp"):
            if k in fields and fields[k] is not None:
                clean[k] = int(fields[k])
        if clean:
            result[str(obj_name)] = clean
    return result


_ROOM0_OVERLAY: dict[str, Any] = _load_room0_overlay()
CLASSIC_407_CLASSIC_MATERIAL_OVERRIDES: dict[str, tuple[tuple[str, int], ...]] = (
    _load_classic_materials_2018()
)
CLASSIC_407_CLASSIC_PRICING_OVERRIDES: dict[str, dict[str, int]] = (
    _load_classic_pricing_2018()
)

# Unified 2019 3rd-gen art style (`*_new_art` / `*_new2` / `*_new3` / `*_new`
# realistic warm-toned art with full dual-orientation `v1`/`v2` sprites and
# matching animations). Upgrades:
#   1. All 7 `default_city.xml` / legacy-save starter buildings (so existing
#      saves and new cities match the Shop's 3rd-gen art with zero save edits);
#   2. All 6 water/power utilities that rev-83782 overwrote with 2025 4th-gen
#      single-orientation (`v1`-only, non-animated) `*2025` textures, restoring
#      their cohesive 2019 3rd-gen `v1`/`v2` sprites and dual-orientation
#      animations (`solar_power_new`, `thermal_power_new`, `advanced_atomic_power_new`);
#   3. The 2 remaining Shop stragglers (`transport_tower_reb`, `sculpture_lotus`).
CLASSIC_407_3RD_GEN_ART_OVERRIDES: dict[str, str] = {
    # Starter factories & buildings (`default_city.xml` + legacy saves)
    "machine_shop": "machine_shop_new2_art",
    "machine_shop_new": "machine_shop_new2_art",
    "blamco_inc": "blamco_inc_new_2_art",
    "blamco_inc_new": "blamco_inc_new_2_art",
    "log_hut": "woods_house_new",
    "burger_joint": "burger_new2",
    "bungalow_new": "bungalow_new_art",
    "wind_power": "wind_power_new3",
    "water_tower_was": "water_tower_base_new2",
    # Water towers (unify 2025 4th-gen & 1st-gen -> 2019 3rd-gen)
    "water_tower_was_new": "water_tower_base_new2",
    "improved_water_tower_was": "water_tower_new2",
    "improved_water_tower_was_real": "water_tower_new2",
    "improved_water_tower_was_new": "water_tower_new2",
    "improved_water_tower_was_real_new": "water_tower_new2",
    "advanced_water_tower1_was": "water_tower_2_new2",
    "advanced_water_tower1_was_real": "water_tower_2_new2",
    "advanced_water_tower1_was_new": "water_tower_2_new2",
    "advanced_water_tower1_was_real_new": "water_tower_2_new2",
    "advanced_water_tower2_was": "water_tower_1_new2",
    "advanced_water_tower2_was_real": "water_tower_1_new2",
    # Power plants (unify 2025 4th-gen & 1st-gen -> 2019 3rd-gen animated art)
    "solar_power": "solar_power_new",
    "solar_power_real": "solar_power_new",
    "solar_power_new": "solar_power_new",
    "solar_power_real_new": "solar_power_new",
    "thermal_power": "thermal_power_new",
    "thermal_power_real": "thermal_power_new",
    "thermal_power_new": "thermal_power_new",
    "thermal_power_real_new": "thermal_power_new",
    "atomic_power": "atomic_power_new",
    "atomic_power_real": "atomic_power_new",
    "advanced_atomic_power": "advanced_atomic_power_new",
    "advanced_atomic_power_real": "advanced_atomic_power_new",
    "advanced_atomic_power_new": "advanced_atomic_power_new",
    "advanced_atomic_power_real_new": "advanced_atomic_power_new",
    # Shop stragglers
    "transport_tower_reb": "transport_tower_new_art",
    "transport_tower_reb_real": "transport_tower_new_art",
    "sculpture_lotus": "sculpture_lotus_new",
}
_AIRPORT_TERM_X = int(_ROOM0_OVERLAY["airport_terminal_relocation"]["x"])
_AIRPORT_TERM_Y = int(_ROOM0_OVERLAY["airport_terminal_relocation"]["y"])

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
BELTWAY_PLACE_TO_STATION: dict[str, str] = {
    f"{tag}_place": tag for _zid, tag in BELTWAY_ROOM0_ZONE_STATIONS
}

# Classic 2018 Room-0 Road Junction -> Transport Overpass -> Ring Road
# single-object clickable `building_place` progression (42 foundations: 2
# opening highway links + 10 hubs + 30 bridges/tunnels/interchanges/harbors).
# Mirrors Room-1 Rule A (`ROOM1_CLASSIC_OPEN_LEVEL`):
# - Each `*_place` is a `level=1` clickable `building_place` with cleared
#   `key 75`/`626` locks, dual targets `(*_buildsite, *_buildsite_real)`, and
#   clean `qtags` (10 hubs keep their bare hub tag so `city_beltways_controller`
#   resolves each unbuilt hub uniquely to `*_place` and reads max `profit_coef`
#   natively from `stage3`; 32 non-hub places strip bare `<base>` tags).
# - All 42 companion `*_back` decors are disabled and stripped from
#   `drawing.auto_build_place` (eliminating both unclickable passive locked
#   foundations and dual-`qtag` FIFO collisions on unlocked hubs).
# - Sequential `key 626` prerequisites move onto BOTH `*_buildsite` (authentic
#   coin-card level) and `*_buildsite_real` (Rule-A early megabuck level: Lv.9
#   for Road Junction / Transport Overpass, Lv.31 for Ring Road, Lv.28 for
#   Leviathan Bridge, with stage levels capped to match so early builds advance
#   cleanly).
ROAD_JUNCTION_CLASSIC_OPEN_LEVEL = 10
RING_ROAD_CLASSIC_OPEN_LEVEL = 31

CLASSIC_407_RING_ROAD_SPECS: dict[str, dict[str, Any]] = {
    "road_junction_place": {
        "req": None,
        "open_level": ROAD_JUNCTION_CLASSIC_OPEN_LEVEL,
        "image": "road_junction_new_11",
    },
    "transport_overpass_place": {
        "req": "road_junction",
        "open_level": ROAD_JUNCTION_CLASSIC_OPEN_LEVEL,
        "image": "transport_overpass_place3",
    },
    "beltway_ring_place": {
        "req": "transport_overpass",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "beltway_hoover_bridge_place": {
        "req": "beltway_ring_stage1",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "beltway_novum_place": {
        "req": "beltway_hoover_bridge_stage1",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "beltway_guron_place": {
        "req": "beltway_novum_stage1",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
        "image": "beltway_guron_buildsite",
    },
    "beltway_krite_place": {
        "req": "beltway_guron_stage1",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "beltway_ying_yang_place": {
        "req": "beltway_krite_stage1",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "beltway_costalis_place": {
        "req": "beltway_ying_yang_stage3",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
        "image": "beltway_costalis_buildsite_new2",
    },
    "beltway_cobra_place": {
        "req": "beltway_costalis_stage3",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "beltway_solar_place": {
        "req": "beltway_cobra_stage1",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "beltway_poloz_place": {
        "req": "beltway_solar_stage3",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "beltway_tunnel_exit1_place": {
        "req": "beltway_poloz_stage1",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "beltway_entry_harbor_place": {
        "req": "beltway_tunnel_exit1_stage1",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "beltway_spiderboat_harbor_place": {
        "req": "beltway_entry_harbor_stage1",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
        "back": "beltway_spiderboat_harbor_project_back",
    },
    "beltway_exit_harbor_place": {
        "req": "beltway_spiderboat_harbor_stage1",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "beltway_tunnel_exit2_place": {
        "req": "beltway_exit_harbor_stage1",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "beltway_arena_place": {
        "req": "beltway_tunnel_exit2_stage1",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "tunnel_inlet_out_place": {
        "req": "beltway_arena_stage3",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "tunnel_inlet_in_place": {
        "req": "tunnel_inlet_out",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "beltway_aquamarine_place": {
        "req": "tunnel_inlet_in",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "beltway_tunnel_exit5_place": {
        "req": "beltway_aquamarine_stage3",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "beltway_entry_aquapolis_place": {
        "req": "beltway_tunnel_exit5_stage1",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "beltway_aquapolis_place": {
        "req": "beltway_entry_aquapolis_stage1",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "beltway_exit_aquapolis_place": {
        "req": "beltway_aquapolis_stage2",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "coral_island_left_exit_place": {
        "req": "beltway_exit_aquapolis_stage1",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "bridge_leviathan_place": {
        "req": "beltway_ring_stage1",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "beltway_geo_quantum_place": {
        "req": "bridge_leviathan_stage1",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "beltway_gelicon_place": {
        # The classic Ring Road event builds Gelicon immediately after Nephilim.
        "req": "beltway_ring_stage1",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "beltway_tiflops_place": {
        "req": "beltway_gelicon_stage1",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "beltway_stone_tunnel_exit_place": {
        "req": "beltway_tiflops_stage1",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "beltway_stone_tunnel_entry_place": {
        "req": "beltway_stone_tunnel_exit_stage1",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "beltway_rinofis_place": {
        "req": "beltway_stone_tunnel_entry_stage1",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "beltway_boomslang_place": {
        "req": "beltway_rinofis_stage1",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "beltway_suspension_bridge_entry_place": {
        "req": "beltway_boomslang_stage1",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "beltway_suspension_bridge_place": {
        "req": "beltway_suspension_bridge_entry_stage1",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "beltway_suspension_bridge_exit_place": {
        "req": "beltway_suspension_bridge_stage1",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "beltway_smart_place": {
        "req": "beltway_suspension_bridge_exit_stage1",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "beltway_greip_bridge_place": {
        "req": "beltway_smart_stage3",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
        "height": 53,
    },
    "beltway_tunnel_exit4_place": {
        "req": "beltway_greip_bridge_stage2",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "coral_island_right_exit_place": {
        "req": "beltway_tunnel_exit4_stage1",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
    "beltway_coral_island_place": {
        "req": "coral_island_right_exit_stage1",
        "open_level": RING_ROAD_CLASSIC_OPEN_LEVEL,
    },
}
CLASSIC_407_RING_ROAD_PLACES: frozenset[str] = frozenset(CLASSIC_407_RING_ROAD_SPECS)
CLASSIC_407_BELTWAY_BUILD_PLACES: frozenset[str] = CLASSIC_407_RING_ROAD_PLACES
CLASSIC_407_RING_ROAD_BACK_DECORS: frozenset[str] = frozenset(
    str(spec.get("back") or f"{place_nm[:-6]}_back")
    for place_nm, spec in CLASSIC_407_RING_ROAD_SPECS.items()
)

# Rev-83782 replaced 9 classic Room-0 map infrastructure sites (`#ПП Энергия
# города` — 7 water/power landmarks — and `#ПП Lost Bay` — Marine Fort & Lost
# Cove) with post-4.07 `project_buildsite_base` clones, ugly 2024/2026
# excavation-pit `*_back` decors (`moutain_decor_base`), and forced linear
# `auto_creatable_building_place` locks that hid their clickable build
# entrypoints, while leaving all 9 original 2018 classic multi-stage buildsite
# chains and 2018 unbuilt artwork intact inside `city_items_2.bin` and the CDN
# cache. Restoring all 9 to native clickable `building_place` entries (with
# `level=1`, cleared linear locks, authentic 2018 unbuilt sprites, and both
# coin + megabuck `_real` buildsite targets) and disabling the 7 2026 `*_back`
# pits brings back the authentic 2018 Room-0 infrastructure progression.
CLASSIC_407_MAP_PLACE_REWIRE: dict[str, dict[str, Any]] = {
    **{
        name: {"x": x, "y": y}
        for names, _, (x, y) in BUS_STATION_RELOCATIONS
        for name in names
    },
    # Northern Classic Old Airport default terminal: keep `auto_creatable_building_place`
    # spawning `airport_terminal_stage1` by default, relocated from rev-83782's shifted
    # `(37, 78)` to 0-pixel verified `(41, 74)` with its classic image
    # (`airport_terminal_stage1` -> curved glass terminal + parking lot) flush with
    # `airport_terminal_a/b` (`y=77`, `74+3=77`), `airport_back (38, 72)`,
    # `airport_road (39, 70)`, and city highway `free_road (38, 70)`.
    "airport_terminal_place": {
        "superclass": "auto_creatable_building_place",
        "targets": ("airport_terminal_stage1",),
        "x": _AIRPORT_TERM_X,
        "y": _AIRPORT_TERM_Y,
    },
    "airport_terminal_stage1": {
        "x": _AIRPORT_TERM_X,
        "y": _AIRPORT_TERM_Y,
        "image": "airport_terminal_stage1",
    },
    "airport_terminal_buildsite": {
        "x": _AIRPORT_TERM_X,
        "y": _AIRPORT_TERM_Y,
    },
    "airport_terminal_buildsite_real": {
        "x": _AIRPORT_TERM_X,
        "y": _AIRPORT_TERM_Y,
    },
    "hpc_hydroelectric_place": {
        "superclass": "building_place",
        "targets": ("hps_buildsite", "hps_buildsite_real"),
        "image": "hydroelectric_power_station_0_v3",
        "level": 1,
        "clear_requires": True,
        "x": 25,
        "y": 48,
        "width": 4,
        "height": 6,
    },
    "water_sys_place": {
        "superclass": "building_place",
        "targets": ("water_system_buildsite", "water_system_buildsite_real"),
        "image": "water_system_place",
        "level": 1,
        "clear_requires": True,
        # Exact 2018 `(36, 47, 1x5)` matches `water_system_buildsite..stage4`,
        # `road_links (1, 4) -> (37, 51)` flush with city highway `(38, 51)`,
        # untouched `water_system_place_v1 (-89, 181)`, `*_no_ff`, and
        # `water_system_stage2_new_0_2_animation (-145, 184)`.
        "x": 36,
        "y": 47,
        "width": 1,
        "height": 5,
    },
    # Classic Water Treatment Station (WWTP): rev-83782 shifted all `wwtp_*_v1`
    # sprite anchors to `(30, 50)` for `#ПП Энергия города` (tucked cleanly
    # between `hps (25, 48)` and `water_system (36, 47)`). Aligning the entire
    # classic `wwtp_new_place` + `wwtp_buildsite..stage4` chain to `(30, 50)`
    # (`3x4`, zero footprint overlap with `hps (25..28)` or `water_system (36)`)
    # eliminates overlap with `water_system` across every stage and matches
    # all native `wwtp_*_v1` + `wwtp_stage4` anchors to 0 pixels.
    "wwtp_new_place": {
        "superclass": "building_place",
        "targets": ("wwtp_buildsite", "wwtp_buildsite_real"),
        "image": "wwtp_place",
        "level": 1,
        "clear_requires": True,
        "x": 30,
        "y": 50,
        "width": 3,
        "height": 4,
    },
    "wwtp_buildsite": {
        "x": 30,
        "y": 50,
    },
    "wwtp_buildsite_real": {
        "x": 30,
        "y": 50,
    },
    "wwtp_buildsite_sale": {
        "x": 30,
        "y": 50,
    },
    "wwtp_stage1": {
        "x": 30,
        "y": 50,
    },
    "wwtp_stage2": {
        "x": 30,
        "y": 50,
    },
    "wwtp_stage3": {
        "x": 30,
        "y": 50,
    },
    "wwtp_stage4": {
        "x": 30,
        "y": 50,
    },
    "water_stat_place": {
        "superclass": "building_place",
        "targets": ("water_station_buildsite", "water_station_buildsite_real"),
        "image": "water_station_null",
        "level": 1,
        "clear_requires": True,
        "x": 88,
        "y": 24,
        "width": 5,
        "height": 8,
    },
    "solar_farm_new_place": {
        "superclass": "building_place",
        "targets": ("solar_farm_buildsite", "solar_farm_buildsite_real"),
        "image": "solar_farm_null",
        "level": 1,
        "clear_requires": True,
        "x": 90,
        "y": 32,
        "width": 4,
        "height": 6,
    },
    "tidal_power_stat_place": {
        "superclass": "building_place",
        "targets": ("tidal_power_station_buildsite", "tidal_power_station_buildsite_real"),
        "image": "tidal_power_null_new",
        "level": 1,
        "clear_requires": True,
        "x": 83,
        "y": 12,
        "width": 3,
        "height": 4,
    },
    "desalination_plant_new_place": {
        "superclass": "building_place",
        "targets": ("desalination_plant_buildsite", "desalination_plant_buildsite_real"),
        "image": "desalination_plant_null_new",
        "level": 1,
        "clear_requires": True,
        "x": 78,
        "y": 12,
        "width": 3,
        "height": 4,
    },
    "new_marine_fort_place": {
        "superclass": "building_place",
        "targets": ("marine_fort_buildsite", "marine_fort_buildsite_real"),
        "image": "marine_fort_place_new",
        "level": 1,
        "clear_requires": True,
        "x": 132,
        "y": -35,
        "width": 9,
        "height": 9,
    },
    "new_lost_cove_place": {
        "superclass": "building_place",
        "targets": ("lost_cove_buildsite", "lost_cove_buildsite_real"),
        "image": "lost_cove_0",
        "level": 1,
        "clear_requires": True,
        "x": 109,
        "y": -35,
        "width": 10,
        "height": 7,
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
    # Room-1 junction texture fixes: `railroad_turn21`/`railroad_turn23` pointed to
    # missing `railroad_turn24` (not in `textures_2_png.plist` or cache); `railroad_turn23`
    # sits at the 4-way junction `(114, 95)` matching `railroad_turn21_new_v1.png`.
    # `railroad_turn32`/`railroad_turn33` similarly pointed to missing `railroad_turn21/22`
    # while their own `railroad_turn32_v1.png`/`railroad_turn33_v1.png` ship in the plist.
    "railroad_turn21": {"image": "railroad_turn21_new"},
    "railroad_turn23": {"image": "railroad_turn21_new"},
    "railroad_turn32": {"image": "railroad_turn32"},
    "railroad_turn33": {"image": "railroad_turn33"},
    # All 42 Room-0 Road Junction / Transport Overpass / Ring Road foundations
    # unified into single-object clickable `building_place` entries (dual coin +
    # megabuck targets; sequential prerequisites & Rule-A levels enforced on
    # targets via `_compute_classic_ring_road_chain_patches`).
    **{
        place_nm: {
            "superclass": "building_place",
            "level": 1,
            "clear_requires": True,
            "targets": (f"{place_nm[:-6]}_buildsite", f"{place_nm[:-6]}_buildsite_real"),
            "set_qtags": (
                (BELTWAY_PLACE_TO_STATION[place_nm], place_nm, "building_place")
                if place_nm in BELTWAY_PLACE_TO_STATION
                else (place_nm, "building_place")
            ),
            **{k: spec[k] for k in ("image", "height") if k in spec},
        }
        for place_nm, spec in CLASSIC_407_RING_ROAD_SPECS.items()
    },
}

# Static Room-0 decor hide-list rewires (currently empty: all 42 Ring Road
# companion `*_back` decors are disabled in `POST_407_DISABLED_MAP_PLACES` and
# dropped from `drawing.auto_build_place`, while Room-1 non-clickable auto-place
# companions compute their hide lists dynamically in `_compute_classic_room1_rewires`).
CLASSIC_407_DECOR_HIDE_REWIRE: dict[str, tuple[str, ...]] = {}

# Post-4.07 Room-0 map places & companion backgrounds belonging to systems
# absent in 4.07 (2020 Craft Warehouse, Cargo Truck/Train delivery, and the 20
# post-2020 token-gated `beltway_road1..14` / `beltway_tunnel1..6` Ring Road
# stretches whose connecting highway tiles in `city_options.yml` are rewired
# directly to the upstream classic Ring Road hub stages). Relocate to
# nonexistent room 99 and raise level gate to 99999 so they never auto-spawn,
# render broken tarps, or leave orphaned unclickable background art on Room 0.
POST_407_DISABLED_MAP_PLACES: frozenset[str] = frozenset(
    {
        *POST_407_FIXED_PLACES,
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
        # Post-2020 Cargo/Forklift Airport rework at (45,74) 10x8 (`rebalance2`);
        # overlaps restored classic northern Old Airport runway, Terminal B, and
        # plane slots 6..10, and uses forklift/container mechanics absent in 4.07.
        "airport_new_place",
        # Post-2024 `#ПП Энергия города` excavation-pit / concrete-terrace
        # `*_back` background decors replaced by authentic 2018 clickable
        # `building_place` unbuilt artwork on all 7 classic water/power sites.
        "hydroelectric_power_station_back",
        "water_system_back",
        "wwtp_back",
        "water_station_back",
        "solar_farm_back",
        "tidal_power_back",
        "desalination_plant_back",
        # 42 Road Junction / Transport Overpass / Ring Road companion `*_back`
        # decors replaced by single-object clickable `building_place` entries.
        *CLASSIC_407_RING_ROAD_BACK_DECORS,
        # Post-4.07 Room-0 building places targeting unsupported superclasses
        # (loaded from `content/classic_407_room0_overlay.json`).
        *(str(nm) for nm in _ROOM0_OVERLAY.get("post_407_disabled_map_places_extra", ())),
    }
)
DISABLED_PLACE_ROOM_ID = 99
DISABLED_PLACE_LEVEL = 99999

# Declarative Room-0 classic 4.07 restoration data loaded from
# `content/classic_407_room0_overlay.json`:
# - `CLASSIC_407_SYNTHETIC_MAP_PLACES`: 48 stripped classic `building_place`
#   entries (14 Old Airport, 10 classic core sites, 15 Military Base conveyors,
#   8 additional Water/Solar modules, 1 Railroad Tunnel 7). Geometry (`x`, `y`,
#   `width`, `height`, `offset_x`, `offset_y`, and default `image`) is
#   auto-derived at adapt-time from `targets[0]` inside `city_items_2.bin`.
# - `CLASSIC_407_SYNTHETIC_MAP_DECORS`: 2 deleted Old Airport ground/road decors
#   (`airport_back (38, 72)` and `airport_road (39, 70)`), 0-pixel verified via
#   `tools/preview_layout.py`.
# - `CLASSIC_407_ACTIVATE_EXISTING_AUTO_BUILD_PLACES`: 6 unspawned Room-0 decors
#   already inside `city_items_2.bin` (`sawmill_forest_place`, `missile_base_road`,
#   overpass/railway crossings & stubs) missing from `drawing.auto_build_place`.
# - `CLASSIC_407_DRAWINGS_PATCHES`: structural `drawings.yml` layer/anchor/skin
#   restoration rules.
CLASSIC_407_SYNTHETIC_MAP_PLACES: tuple[dict[str, Any], ...] = tuple(
    {
        **entry,
        "targets": tuple(str(t) for t in entry["targets"]),
    }
    for entry in _ROOM0_OVERLAY["synthetic_map_places"]
)
CLASSIC_407_SYNTHETIC_MAP_DECORS: tuple[dict[str, Any], ...] = tuple(
    dict(entry) for entry in _ROOM0_OVERLAY["synthetic_map_decors"]
)
CLASSIC_407_ACTIVATE_EXISTING_AUTO_BUILD_PLACES: tuple[str, ...] = tuple(
    str(nm) for nm in _ROOM0_OVERLAY.get("activate_existing_auto_build_places", ())
)
CLASSIC_407_COMPLEX_REWIRE_DISABLED_REQ_FALLBACKS: dict[str, str] = {
    str(k): str(v) for k, v in _ROOM0_OVERLAY.get("complex_rewire_disabled_req_fallbacks", {}).items()
}
CLASSIC_407_EARTH_OVERLAY_CONTRACT_PATCHES: dict[str, dict[str, Any]] = {
    **{
        str(k): dict(v)
        for k, v in _ROOM0_OVERLAY.get("earth_overlay_contract_patches", {}).items()
    },
    # `mining_quarry_back` and `mining_quarry_stage2..7` carry `mining_quarry1`
    # (`scripts2/overlays.lua :: quarry`) with `progress = stage1..stage6`
    # (`city_earth_407.dat :: descriptor.rooms[1].overlays.quarry.variants`),
    # whereas `mining_quarry_buildsite` lacked `mining_quarry1` and carried
    # `progress = stage0`, triggering `Overlay "quarry" removed` on spawn.
    "mining_quarry_buildsite": {
        "add_qtags": ("mining_quarry1",),
        "progress": "stage1",
    },
    # Higher stages of Room-1 opening hubs dropped their `*_stage1` qtag in rev-83782,
    # breaking any rule or quest requiring `mining_train_works_stage1` /
    # `mining_logistics_center_stage1` once upgraded.
    "mining_train_works_stage2": {"add_qtags": ("mining_train_works_stage1",)},
    "mining_train_works_stage3": {"add_qtags": ("mining_train_works_stage1",)},
    "mining_train_works_stage4": {"add_qtags": ("mining_train_works_stage1",)},
    "mining_logistics_center_stage2": {"add_qtags": ("mining_logistics_center_stage1",)},
    "mining_logistics_center_stage3": {"add_qtags": ("mining_logistics_center_stage1",)},
    # Room-1 junctions rendered via `type: "fake"` in `city_options_407.yml` must use
    # `new_free_railroad` (matching `railroad_turn22` and `free_railroad_turn1`); raw
    # `railroad_object_base` without `complex_objects` falls back to a dashed placeholder box.
    **{
        f"railroad_turn{idx}": {"superclass": "new_free_railroad"}
        for idx in range(15, 31)
        if idx != 22
    },
}
CLASSIC_407_DRAWINGS_PATCHES: dict[str, Any] = {
    **dict(_ROOM0_OVERLAY.get("drawings_patches", {})),
    "complex_objects_overrides": {
        **dict(_ROOM0_OVERLAY.get("drawings_patches", {}).get("complex_objects_overrides", {})),
        # `drawings.yml` wrongly assigned `quarry_4_1_anim` (a `mining_quarry` stage-4
        # excavator animation) to `diamond_mining_equipment_back`, while its own two-part
        # distant-view PNGs (`diamond_mining_equipment_back1/2`, MD5-identical to
        # `diamond_mining_equipment_buildsite_1/2_v1`) ship in `textures_2_png.plist`.
        "diamond_mining_equipment_back": (
            "    diamond_mining_equipment_back:\n"
            "      subitems:\n"
            "        - t1:\n"
            "            stage_textures:\n"
            '              - "diamond_mining_equipment_back1"\n'
            "        - t2:\n"
            "            stage_textures:\n"
            '              - "diamond_mining_equipment_back2"\n'
        ),
    },
}

# 2018 classic Research Base superclasses renamed or split after 4.07 that map
# cleanly 1-to-1 onto registered native 4.07 C++ factories (`libaCity.so`).
CLASSIC_407_SUPERCLASS_REMAP: dict[str, str] = {
    "research_prototype_buildsite_base": "spaceport_prototype_buildsite_base",
    "research_launching_pad_with_train_base": "research_base_launching_pad_base",
}

# Repair stripped buildsite progression (`produce`, `is_buildsite`, `materials`,
# `cost_buy_game`/`cost_buy_real`) on restored classic Old Airport & Block 2
# objects whose upgrade metadata was cleared when rev-83782 deprecated them.
# Note: `airport_stage6_level1` (tid=16902, img=airport_runway_stage3, qtag
# `airport_runway_stage3`) is the native 4.07 Stage 3 Runway required by both
# `quest10076561` and `airport_plane1..10_stage4/5` (`key 626`).
CLASSIC_407_ITEM_CHAIN_PATCHES: dict[str, dict[str, Any]] = {
    "airport_terminal_buildsite": {
        "cost_buy_game": 5000,
    },
    "airport_terminal_buildsite_real": {
        "cost_buy_real": 5,
    },
    "airport_terminal_a_buildsite": {
        "is_buildsite": True,
        "produce": "airport_terminal_a_stage1",
        "materials": (("asphalt", 4), ("concrete_solution", 5), ("glass", 6), ("steel_girder", 6)),
    },
    "airport_terminal_a_buildsite_real": {
        "is_buildsite": True,
        "produce": "airport_terminal_a_stage1",
        "materials": (("asphalt", 4), ("concrete_solution", 5), ("glass", 6), ("steel_girder", 6)),
    },
    "airport_terminal_b_buildsite": {
        "is_buildsite": True,
        "produce": "airport_terminal_b_stage1",
        "materials": (("asphalt", 5), ("concrete_solution", 6), ("glass", 8), ("steel_girder", 8)),
    },
    "airport_terminal_b_buildsite_real": {
        "is_buildsite": True,
        "produce": "airport_terminal_b_stage1",
        "materials": (("asphalt", 5), ("concrete_solution", 6), ("glass", 8), ("steel_girder", 8)),
    },
    "airport_runway_buildsite": {
        "is_buildsite": True,
        "cost_buy_game": 15000,
        "produce": "airport_runway_stage1",
        "materials": (("asphalt", 5), ("concrete_solution", 4), ("signal_lights", 4)),
    },
    "airport_runway_buildsite_real": {
        "is_buildsite": True,
        "cost_buy_real": 5,
        "produce": "airport_runway_stage1",
        "materials": (("asphalt", 5), ("concrete_solution", 4), ("signal_lights", 4)),
    },
    "airport_runway_stage1": {
        "is_buildsite": True,
        "produce": "airport_runway_stage2",
        "materials": (("asphalt", 8), ("concrete_solution", 6), ("signal_lights", 6), ("steel_girder", 4)),
    },
    "airport_runway_stage2": {
        "is_buildsite": True,
        "produce": "airport_stage6_level1",
        "materials": (("asphalt", 12), ("concrete_solution", 10), ("signal_lights", 8), ("steel_girder", 6)),
    },
    "airport_repair_buildsite": {
        "produce": "airport_repair_stage1",
    },
    "airport_repair_buildsite_real": {
        "produce": "airport_repair_stage1",
    },
    "plasma_arc_ec": {
        "cost_buy_game": 250000,
    },
    "air_forces_military_factory_buildsite": {
        "cost_buy_game": 150000,
    },
    "military_and_space_factory_buildsite": {
        "cost_buy_game": 150000,
    },
    "military_navy_factory_buildsite": {
        "cost_buy_game": 150000,
    },
    "missile_military_factory_buildsite": {
        "cost_buy_game": 150000,
    },
    "submarines_factory_buildsite": {
        "cost_buy_game": 150000,
    },
    # Room 0 classic 2018 Water & Power multi-stage chains shortened in rev-83782
    # (skipping `stage1..3` straight to final stage, breaking classic quests/badges).
    "hps_buildsite": {
        "produce": "hps_stage1",
    },
    "hps_buildsite_real": {
        "produce": "hps_stage1",
    },
    "water_system_buildsite": {
        "produce": "water_system_stage1",
    },
    "water_system_buildsite_real": {
        "produce": "water_system_stage1",
    },
    "wwtp_buildsite": {
        "produce": "wwtp_stage1",
    },
    "wwtp_buildsite_real": {
        "produce": "wwtp_stage1",
    },
    "wwtp_stage1": {
        "produce": "wwtp_stage2",
    },
    "wwtp_stage2": {
        "produce": "wwtp_stage3",
    },
    "tidal_power_station_buildsite": {
        "produce": "tidal_power_station_stage1",
    },
    "tidal_power_station_buildsite_real": {
        "produce": "tidal_power_station_stage1",
    },
    "desalination_plant_buildsite": {
        "produce": "desalination_plant_stage1",
    },
    "desalination_plant_buildsite_real": {
        "produce": "desalination_plant_stage1",
    },
    # Room 0 classic 4-stage Heliport (`heliport_place (117,20)` was trapped in
    # `hierarchy.surrogate` and rev-83782 skipped `heliport_stage1..3` straight
    # to `heliport_stage4`).
    "heliport_buildsite": {
        "produce": "heliport_stage1",
    },
    "heliport_buildsite_real": {
        "produce": "heliport_stage1",
    },
    # Room 0 classic Cruise Ship Rescue (`ship_event_stage1..5`) carried dead
    # timed-event quest locks in ABBA2 key 121 (raw 122: 20317/20319/20322),
    # which made `sqc_buildsite_base::is_locked_by_quest` (`0x014b8f80`) suppress
    # the build materials dialog when tapped in pure-offline mode.
    "ship_event_stage1": {
        "clear_quest_lock": True,
    },
    "ship_event_stage2": {
        "clear_quest_lock": True,
    },
    "ship_event_stage3": {
        "clear_quest_lock": True,
    },
    "ship_event_stage4": {
        "clear_quest_lock": True,
    },
    "ship_event_stage5": {
        "clear_quest_lock": True,
    },
    "weather_control_center_stage2": {
        "clear_quest_lock": True,
    },
    # Room 1 (Mining Valley / Industrial Complex) classic 2018 chains whose
    # upgrade links, contracts, or buildsite materials were stripped when
    # rev-83782 replaced them with post-2020 `*_project_*` / `factory_v2` shells.
    "mining_quarry_buildsite": {
        # `mining_quarry_stage1` was deleted in rev-83782 while `stage2..7`
        # carry `key 113 = stage1..stage6`, matching `city_earth_407.dat :: quarry`.
        "is_buildsite": True,
        "produce": "mining_quarry_stage2",
    },
    "graphite_plant_buildsite": {
        "superclass": "shipping_resources_factory_base",
    },
    "graphite_plant_stage1": {
        "superclass": "shipping_resources_factory_base",
        "is_buildsite": True,
        "produce": "graphite_plant_stage2",
        "transport_type": "mining_trains",
        "transport_scope": "",
        "railway_station_tag": "graphite_plant",
        "materials": (
            ("concrete_plates", 10),
            ("disc_cutter", 15),
            ("industrial_complex_license", 10),
            ("sand", 10),
            ("steel", 10),
        ),
        "contracts": (
            "graphite_contract_level1",
            "graphite_contract_level2",
            "graphite_contract_level3",
        ),
    },
    "graphite_plant_stage2": {
        "superclass": "shipping_resources_factory_base",
        "is_buildsite": True,
        "produce": "graphite_plant_stage3",
        "transport_type": "mining_trains",
        "transport_scope": "",
        "railway_station_tag": "graphite_plant",
        "materials": (
            ("conveyer_belt", 12),
            ("disc_cutter", 20),
            ("industrial_complex_license", 20),
            ("lubricating_stuff", 10),
            ("paint", 12),
            ("transformator", 3),
        ),
        "contracts": (
            "graphite_contract_level1",
            "graphite_contract_level2",
            "graphite_contract_level3",
        ),
    },
    "graphite_plant_stage3": {
        "superclass": "shipping_resources_factory_base",
        "transport_type": "mining_trains",
        "transport_scope": "",
        "railway_station_tag": "graphite_plant",
        "contracts": (
            "graphite_contract_level1",
            "graphite_contract_level2",
            "graphite_contract_level3",
        ),
    },
    "industrial_complex_port_buildsite": {
        "is_buildsite": True,
        "produce": "industrial_complex_port_stage1",
        "materials": (
            ("concrete_plates", 10),
            ("drawing_mining_detailed", 1),
            ("steel", 10),
            ("steel_reinforcing", 10),
        ),
    },
    "industrial_complex_port_stage1": {
        "is_buildsite": True,
        "produce": "industrial_complex_port_stage2",
        "materials": (
            ("concrete_ring", 10),
            ("drainage_device", 10),
            ("industrial_complex_license", 10),
            ("loader", 10),
            ("water_pump", 10),
        ),
    },
    "industrial_complex_port_stage2": {
        "is_buildsite": True,
        "produce": "industrial_complex_port_stage3",
        "materials": (
            ("asphalt", 12),
            ("industrial_complex_license", 20),
            ("platforms", 12),
            ("steel_girder", 12),
            ("waterproofing", 12),
        ),
    },
}
for _synth_entry in CLASSIC_407_SYNTHETIC_MAP_PLACES:
    if _synth_entry.get("ensure_target_cost_buy_game") is not None:
        CLASSIC_407_ITEM_CHAIN_PATCHES.setdefault(str(_synth_entry["targets"][0]), {})[
            "cost_buy_game"
        ] = int(_synth_entry["ensure_target_cost_buy_game"])

# Target buildsites spawned by `CLASSIC_407_SYNTHETIC_MAP_PLACES` (plus rewired
# `airport_terminal_place`) must carry `shop_department="buildsite"`,
# `shop_available=True` (`key 82`), and `shop_visible=True` (`key 10069`) so
# `sqc_city_building_place_dlg` renders their purchase cards without leaking
# fixed map buildsites into regular Shop tabs.
CLASSIC_407_PLACE_TARGET_BUILDSITES: frozenset[str] = frozenset(
    {
        "airport_terminal_buildsite",
        "airport_terminal_buildsite_real",
        *(str(t) for spec in CLASSIC_407_SYNTHETIC_MAP_PLACES for t in spec["targets"]),
        *(
            str(t)
            for spec in CLASSIC_407_MAP_PLACE_REWIRE.values()
            if spec.get("superclass") == "building_place"
            for t in (spec.get("targets") or ())
        ),
    }
)

# Block 3: Room-0 scenic landmark early-preview exclusions.
# Lowering ONLY the `building_place` / `restart_event_building_place` silhouette
# level (`key 46`) to 1 (while keeping every target `*_buildsite` at its original
# Lv.15..55 unlock gate) restores the classic dense Megapolis skyline early on.
# Exclude places with missing textures, Atlantis overlaps, or unsupported 4.07
# target superclasses.
CLASSIC_407_EARLY_PREVIEW_EXCLUDE: frozenset[str] = frozenset(
    {
        "archons_villa_place",  # Lv.30 New Atlantis 28x24 island; keep authentic Lv.30 unlock
        "mega_racers_headquarters_back",  # uncached companion decor sprite
        "whirlpool_anim",  # uncached companion decor sprite
        "mysterious_funnel",  # uncached / standalone event decor
    }
)

# 7 Room-0 classic event/theme landmarks that rev-83782 neutered into passive
# `moutain_decor_base` scenery (clearing `key 6` targets and adding them to
# `drawing.passive`) while leaving all 7 full buildings / multi-stage buildsites
# and their authentic unbuilt `*_place`/`*_back` art intact in `city_items_2.bin`.
CLASSIC_407_NEUTERED_DECOR_PLACES: dict[str, str] = {
    "chrystal_shopping_mall_place": "chrystal_shopping_mall",
    "enchanted_mills_place": "enchanted_mills",
    "ghost_ship_place": "ghost_ship",
    "halloween_old_castle_place": "halloween_old_castle_buildsite",
    "halloween_old_mine_place": "halloween_old_mine_buildsite",
    "loona_park_place": "loona_park_buildsite",
    "rain_tower_gard_back": "rain_tower_gard",
}
CLASSIC_407_EARLY_PREVIEW_DECOR_SKIP_PREFIXES: tuple[str, ...] = (
    "avto_buoy",
    "railroad_buoy",
    "petroleum_post",
    "mining_railroad_post",
    "milestones_",
    "free_pipe",
    "new_year",
    "road_inlet_",
)
CLASSIC_407_UNSUPPORTED_PLACE_TARGET_SUPERCLASSES: frozenset[str] = frozenset(
    {
        "vikings_camp_object_base",
        "business_incubator_factory_base",
        "center_ancient_languages_leisure_base",
        "center_pond_studies_leisure_base",
        "former_galleon_leisure_base",
        "lifting_system_leisure_base",
        "ministry_water_bioresources_leisure_base",
        "tikal_temple_leisure_base",
    }
)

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

# Room 0 road segments use exact completed object classes in their `require:` lists.
CLASSIC_407_ROAD_SEGMENT_REQUIRE_REWIRE: dict[str, str] = {
    "road_junction_project_stage3": "road_junction",
    "transport_overpass_project_stage4": "transport_overpass",
    "bridge_leviathan_project_stage1": "bridge_leviathan_buildsite",
    "bridge_leviathan_project_stage2": "bridge_leviathan_buildsite_real",
    "bridge_leviathan_project_stage3": "bridge_leviathan_stage1",
    "bridge_leviathan_project_stage4": "bridge_leviathan_stage1",
    # `beltway_crossing2_free` is converted to a pre-built `railroad` `type: "fake"`
    # tile, which `roads -> "0" -> fake_segments` `require:` does not match. Rewire
    # the Spaceport spur (`(-37, 157..163)` & `(-37, 167..170)`) to its paired
    # auto-placed `road_spaceport_place` (`626: beltway_crossing2_free`, `spaceport`
    # feature), matching the `missile_base_road` spur pattern right below it.
    "beltway_crossing2_free": "road_spaceport_place",
    **{
        f"beltway_{hub}_{src}": f"beltway_{hub}_{dst}"
        for hub in ("geo_quantum", "gelicon", "novum", "solar", "costalis", "smart")
        for src, dst in (
            ("project_buildsite", "buildsite_real"),
            ("project_stage1", "buildsite"),
            ("project_stage2", "stage1"),
            ("project_stage3", "stage2"),
            ("project_stage4", "stage3"),
        )
    },
}

# Active scalar `require:` entries in `city_options.yml` (`railroad -> "0" -> map`)
# gating auto-built Ring Road highway & tunnel stretches behind post-2020
# `*_project_stage*` buildsites, collapsed to the upstream classic 2018 hub.
CLASSIC_407_OPTIONS_REQUIRE_REWIRE: dict[str, str] = {
    **CLASSIC_407_ROAD_SEGMENT_REQUIRE_REWIRE,
    "beltway_road1_project_stage5": "beltway_cobra_stage1",
    "beltway_road2_project_stage7": "beltway_costalis_stage3",
    "beltway_road4_project_stage8": "beltway_guron_stage1",
    "beltway_road5_project_stage8": "beltway_hoover_bridge_stage1",
    "beltway_road6_project_stage8": "beltway_ring_stage1",
    "beltway_road7_project_stage8": "bridge_leviathan_stage1",
    "beltway_road8_project_stage5": "beltway_ring_stage1",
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
    # Room-1 (Mining Valley) active `require:` entries in `railroad -> "1" -> map`
    # referencing post-2020 `mining_road*_project_*` / `mining_tunnel1_project_*`.
    "mining_road1_project_stage3": "mining_logistics_center_stage1",
    "mining_tunnel1_project_stage3": "mining_tunnel1",
    "mining_road3_project_buildsite": "mining_train_works_stage1",
}

# Room-0 & Room-1 territory zone unlock `build_place_class:` entries in
# `city_hierarchy.yml` updated from rev-83782 `*_project_*` back to classic 4.07.
CLASSIC_407_HIERARCHY_ZONE_UNLOCK_REWIRE: dict[str, str] = {
    "road_junction_project_buildsite": "road_junction_place",
    "transport_overpass_project_buildsite": "transport_overpass_place",
    "tunnel_inlet_out_project_buildsite": "tunnel_inlet_out_place",
    "bridge_leviathan_project_buildsite": "bridge_leviathan_place",
    "bridge_kutang_project_place": "bridge_kutang_place",
    "bridge_mont_blanc_project_place": "bridge_mont_blanc_place",
    "bridge_everest_project_place": "bridge_everest_place",
    "bridge_diamir_project_place": "bridge_diamir_place",
    "mining_tunnel1_project_place": "mining_tunnel1_place",
    "mining_tunnel2_project_place": "mining_tunnel2_place",
}

# Classic 4.07 landmark `type_id`s missing from rev-83782 `city_options.yml`
# `roads -> "<room_id>" -> zone_road_objects -> "<zone_idx>" -> objects:` lists
# (rev-83782 replaced classic buildsites with `*_project_stage3/4` IDs, causing
# 4.07's `sqc_city_object_base::vfunc[95]` (`0x01498f98`) to miss classic built
# landmarks like `road_junction` (`11515`) when unlocking territory sub-zones).
CLASSIC_407_ZONE_ROAD_OBJECT_EXTRAS: dict[tuple[str, str], tuple[tuple[int, str], ...]] = {
    ("0", "1"): ((11515, "road_junction"),),
    ("0", "8"): ((72113, "tunnel_inlet_out"),),
    ("0", "9"): ((10030040, "bridge_leviathan_stage1"),),
    ("1", "1"): (
        (23204, "bridge_kutang"),
        (23212, "bridge_everest"),
        (23208, "bridge_mont_blanc"),
    ),
    ("1", "2"): (
        (23212, "bridge_everest"),
        (23200, "bridge_diamir"),
    ),
    ("1", "3"): (
        (23220, "mining_tunnel2"),
        (23216, "mining_tunnel1"),
        (23200, "bridge_diamir"),
    ),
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
    # Rev-83782 adds a `:22270` version override moving `airport_plane_city_factory_base`
    # under `city_small_airport_plane_factory_base`, which is absent in 4.07's 238
    # registered C++ factories (build 22480 >= 22270 would pick the broken override).
    # Keeping it strictly under `metro_style_buildsite_factory` preserves all 10
    # northern Old Airport plane slots natively.
    "metro_style_buildsite_factory": ("airport_plane_city_factory_base",),
    # Rev-83782 commented out `spaceport_prototype_buildsite_base:15190` under
    # `city_buildsite_base:` when retiring classic Spaceport/Research prototypes
    # for token craft, and commented out `mining_train_works_buildsite..stage4:7000`
    # when retiring classic Room-1 Mining Valley landmarks.
    "city_buildsite_base": (
        "spaceport_prototype_buildsite_base:15190",  # outrank direct terrain_base entries
        "mining_train_works_buildsite:7000",
        "mining_train_works_buildsite_real:7000",
        "mining_train_works_stage1:7000",
        "mining_train_works_stage2:7000",
        "mining_train_works_stage3:7000",
        "mining_train_works_stage4:7000",
    ),
    # Rev-83782 commented out `mining_wood_station_buildsite..stage3:7000` under
    # `train_station_x_buildsite_base:` (leaving the other 10 resource stations active).
    "train_station_x_buildsite_base": (
        "mining_wood_station_buildsite:7000",
        "mining_wood_station_buildsite_real:7000",
        "mining_wood_station_stage1:7000",
        "mining_wood_station_stage2:7000",
        "mining_wood_station_stage3:7000",
    ),
    # Re-parent the 9 `#ПП Энергия города` & `#ПП Lost Bay` sites from
    # `auto_creatable_building_place` back into native clickable `building_place`.
    "building_place": (
        "hpc_hydroelectric_place",
        "water_sys_place",
        "wwtp_new_place",
        "water_stat_place",
        "solar_farm_new_place",
        "tidal_power_stat_place",
        "desalination_plant_new_place",
        "new_marine_fort_place",
        "new_lost_cove_place",
    ),
    # Rev-83782 moved `graphite_plant_stage1..3:13000` into post-4.07 `craft_station_v2:`
    # while leaving `graphite_plant_buildsite:13000` and all 10 other Industrial Complex
    # plants under native 4.07 `industrial_factory_base:`.
    "industrial_factory_base": (
        "graphite_plant_stage1:13000",
        "graphite_plant_stage2:13000",
        "graphite_plant_stage3:13000",
    ),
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
    # Verified resource contract & room resource capacity key shifts in 4.07:
    #   - `sqc_room_resource_info::read_from` (0x01403a8c): 11133->11143 (+10, nested 11134->11144,
    #     capacity-to-resources list on mining/petroleum/transported capacity items).
    #   - `sqc_city_resource_contract_info::read_from` (0x01404410 / 0x0140442e):
    #     11278->11288 (+10, require_resources: 11279..11281 -> 11289..11291; drives 4.07
    #     `city_shop_contract_cell` multi-resource `require_material_plate` at 0x017a0fa8) and
    #     11318->11338 (+20, produce_resources: 11319..11321 -> 11339..11341).
    #   Note: intentionally do NOT remap 10576->10594 (`sqc_city_item_info+736`), because
    #   `sqc_processing_plant_page::process_contract_item` (0x010788ba) only supports a single
    #   left-side price icon and overwrites the first input with the second, duplicating one
    #   resource alongside `require_material_plate`.
    11072: 11074,
    11076: 11078,
    # Verified `sqc_railroad_buildsite_base_info::read_from_abba2` (0x0153c57a):
    #   - 11112 -> 11122 (+10: `railroad_tags` / `beltway_road_tags` / `pipe_tags`
    #     on 226 railroad/beltway/pipe buildsites; 11122 is unused in rev-83782).
    11112: 11122,
    11133: 11143,
    # sqc_buildmaterials_certificate_info (0x013c047e, i32) and
    # sqc_material_info (0x013befc6, bool, defaults to true at 0x013becce).
    # The unrelated petroleum_res 11276 container is remapped separately.
    11266: 11276,
    11354: 11374,
    11278: 11288,
    11318: 11338,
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
    # Verified Spaceport & Research Base object property +21 key shifts in 4.07:
    #   - `sqc_city_spaceport_contract_info::read_from` (0x015bbd78, shared by
    #     `sqc_city_research_base_contract_info`): 11392->11413 (nested 11393->11414),
    #     11394->11415, 11395->11416, 11450->11471, 11451->11472.
    #   - Spaceport / Research Base assembly plant & launch-pad links (0x01459f66):
    #     11396->11417 (nested 11397->11418), 11398->11419 (nested 11399->11420).
    #   - `sqc_city_spacecraft_prototype_place_info::read_from` (0x015bc074):
    #     11436->11457 (spacecraft / research vessel name for config lookup).
    11392: 11413,
    11394: 11415,
    11395: 11416,
    11396: 11417,
    11398: 11419,
    11436: 11457,
    11450: 11471,
    11451: 11472,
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
    11133: {11134: (11144, None)},
    11278: {11279: (11289, {11280: 11290, 11281: 11291})},
    11318: {11319: (11339, {11320: 11340, 11321: 11341})},
    11392: {11393: (11414, None)},
    11396: {11397: (11418, None)},
    11398: {11399: (11420, None)},
}

# Verified deep-nested subtree key remappings keyed by original rev-83782
# top-level object key (rewritten via REV83782_TO_407_TOP_KEY_MAP, keeping
# repeated passes strictly idempotent).
REV83782_TO_407_SUBTREE_KEY_SPEC: dict[int, dict[int, int]] = {
    # Collection buff tree (`0x0140449c`: 11640->11658 root, 11641..11647 -> 11659..11665)
    11640: {k: k + 18 for k in range(11641, 11648)},
}

# String fields read by the 4.07 station info loader (0x01400848).
RAIL_STATION_STRING_KEYS_407 = {11081: 11083, 11120: 11130, 11121: 11131}
# 4.07 regional station/vehicle/productivity readers at 0x014010b4, 0x0154d2f0, and 0x0154ed04.
RAIL_ROUTE_FIELDS_407 = {
    "train_station_x_buildsite_base": {
        11118: 11128, 11119: 11129, 11124: 11134, 11541: 11559, 11542: 11560,
    },
    "train_transport_base": {11144: 11154},
    "productivity_station_base": {11124: 11134, 11149: 11159},
}
RAIL_ROUTE_SUBTREES_407 = {
    11124: range(11125, 11129),
    11144: range(11145, 11148),
    11149: (11150,),
}
RAIL_FIELD_KEYS = frozenset(
    key
    for mapping in (RAIL_STATION_STRING_KEYS_407, *RAIL_ROUTE_FIELDS_407.values())
    for key in (*mapping, *mapping.values())
)
MINING_RESOURCE_FIELDS_407 = {
    11129: 11139,
    11130: 11140,
    11131: 11141,
    11132: 11142,
    11151: 11161,
    # `sqc_object_info::read_from` (0x019716a8 / 0x01972770) reads `get_cost_buy_real_ex`
    # numerator at 11342 (`[this+40]`) and denominator at 11343 (`[this+36]`), shifted +20
    # from rev-83782's 11322/11323. Remapped only on Room-1 `*_res` items (never globally,
    # since 55 contract objects in rev-83782 already use 11342 for another field).
    11322: 11342,
    11323: 11343,
}
MINING_RESOURCE_FIELD_KEYS = frozenset(MINING_RESOURCE_FIELDS_407) | frozenset(MINING_RESOURCE_FIELDS_407.values())
MINING_WAREHOUSE_FIELDS_407 = {11141: 11151, 11142: 11152, 11159: 11169}

# 4.07 Petroleum Industry ABBA2 field remappings (verified via libaCity.so vfunc[90] read_from):
# - `sqc_city_petroleum_storage_info` (0x0159c998): 11282->11292 (nested 11283..11285 -> 11293..11295)
# - `sqc_pipe_buildsite_base_info` (0x0159cdc8): 11271->11281 (`throughput`)
# - `sqc_city_pumping_station_info` (0x0159bea0): 11270->11280 (`pump_resource`),
#   11271->11281 (`throughput`), 11273->11283 (`way_tag`), 11290->11300 (`put_override`)
# - `sqc_city_drilling_station_info` (0x0159c270): 11275->11285 (`drill_resource`)
# - `sqc_city_petroleum_factory_info` (0x0159bb34): 11272->11282 (`pumping_station_final`),
#   10507->10525 (`mining_trains`)
# - `sqc_city_petroleum_resource_info` (0x0159c5b0): inherits `sqc_room_resource_info` (11129..11132,
#   11151 -> +10) plus 11276->11286 (nested 11277->11287 `pump_sources`)
PETROLEUM_STORAGE_FIELDS_407 = {11282: 11292}
PETROLEUM_STORAGE_SUBTREE_407 = {11283: 11293, 11284: 11294, 11285: 11295}
PETROLEUM_RESOURCE_TYPES_407 = frozenset({
    "petroleum_res",
    "drill_oil_res",
    "bonus_petroleum_res",
    "bonus_drill_oil_res",
    "petroleum_capacity",
    "drill_oil_capacity",
})
PETROLEUM_RESOURCE_SOURCES_407 = {11276: 11286}
PETROLEUM_RESOURCE_SOURCES_SUBTREE_407 = {11277: 11287}
PETROLEUM_CLASS_FIELDS_407: dict[str, dict[int, int]] = {
    "pipe_buildsite_base": {11271: 11281},
    "pumping_station_object_base": {
        11270: 11280,
        11271: 11281,
        11273: 11283,
        11290: 11300,
    },
    "drilling_station_base": {11275: 11285},
    "oil_refinery_factory_base": {11272: 11282, 10507: 10525},
    "oil_cargo_station_base": {11272: 11282, 10507: 10525},
}
PETROLEUM_FIELD_KEYS = frozenset(
    key
    for mapping in (
        PETROLEUM_STORAGE_FIELDS_407,
        PETROLEUM_RESOURCE_SOURCES_407,
        *PETROLEUM_CLASS_FIELDS_407.values(),
    )
    for key in (*mapping, *mapping.values())
)

# 4.07 New Airport transportation contracts (`sqc_airport_transport_contract_info::read_from`
# @ 0x0154f7a4): rev-83782 stores the 5 contract fields at 11191..11194 (nested 11195) and
# 11197 (-10 from 4.07's 11201..11204 / 11205 / 11207). Remapped strictly on
# `transportation_contract_base` because 11201/11203 are used by `mega_collector` and 11207
# by `military_base_object_base`.
AIRPORT_TRANSPORT_CONTRACT_FIELDS_407: dict[int, int] = {
    11191: 11201,
    11192: 11202,
    11193: 11203,
    11194: 11204,
    11197: 11207,
}
AIRPORT_TRANSPORT_CONTRACT_SUBTREE_407: dict[int, int] = {11195: 11205}
AIRPORT_TRANSPORT_CONTRACT_FIELD_KEYS = frozenset(AIRPORT_TRANSPORT_CONTRACT_FIELDS_407) | frozenset(
    AIRPORT_TRANSPORT_CONTRACT_FIELDS_407.values()
)

# Room-1 Trade Port (`sqc_city_industrial_port_info::read_from` @ 0x015a0c34) reads
# `cargo_ships_limit` at key 638 (int32: 1/2/3 across stage1..3).
# Bulk carriers (`sqc_city_industrial_ship_info::read_from` @ 0x015a0780) read
# `dirty_length` (int64 ms, skip/timeout cooldown) at 11336 and shipping category string
# `"industrial"` at 11337.
INDUSTRIAL_PORT_SHIPS_LIMIT_KEY_407 = 638
INDUSTRIAL_PORT_CARGO_SHIPS_LIMIT_407: dict[str, int] = {
    "industrial_complex_port_stage1": 1,
    "industrial_complex_port_stage2": 2,
    "industrial_complex_port_stage3": 3,
}
INDUSTRIAL_SHIP_DIRTY_LENGTH_KEY_407 = 11336
INDUSTRIAL_SHIP_TYPE_KEY_407 = 11337
INDUSTRIAL_SHIP_DIRTY_LENGTH_MS_407 = 3_600_000
INDUSTRIAL_SHIP_CATEGORY_407 = "industrial"
INDUSTRIAL_SHIP_TYPES_407: tuple[str, ...] = (
    "industrial_complex_port_ship1",
    "industrial_complex_port_ship2",
    "industrial_complex_port_ship3",
)
ROOM1_WAREHOUSE_TYPES = frozenset({
    "mining_warehouse_buildsite", "mining_warehouse_stage1",
    "mining_warehouse_stage2", "mining_warehouse_stage3",
})
# Local-play QOL capacity multiplier for the Industrial Complex storage loop:
# Room 1 mineral stations + mining_quarry limit bonuses (`11134`), Room 1
# `mining_resource_capacity` warehouse stages, and Room 0 `central_warehouse`
# (`transported_resource_capacity`) stages. Pass `--industrial-capacity-scale 1`
# (or set to 1) for strict 2018 baseline capacities.
INDUSTRIAL_CAPACITY_SCALE = 5
INDUSTRIAL_WAREHOUSE_CAPACITY_RESOURCES = frozenset({
    "mining_resource_capacity",
    "transported_resource_capacity",
})
RAILWAY_COINS_CAPACITY_KEY = 11017
RAILWAY_PASSENGER_CAPACITY_KEY = 11018
RAILWAY_TERMINAL_CAPACITY_RESOURCES = frozenset({
    "trains_passengers_capacity",
})
CLASSIC_MINING_CARGO = (
    "main_platinum_res", "main_coal_res", "main_diamonds_res", "main_uranus_res",
    "main_oil_res", "main_silicon_res", "main_gold_res", "main_ore_res", "main_gas_res", "main_wood_res",
    "main_paper_res", "main_graphite_res", "main_timber_res", "main_steel_res", "main_liquefied_gas_res",
    "main_catalysts_res", "main_optical_fiber_res", "main_chips_res", "main_fuel_pellets_res", "main_jewelry_res",
    "main_nuclear_fuel_res", "main_microchips_res",
)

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
CITY_HALL_CONFIG_ROOT_KEY_REV83782 = 10474
CITY_HALL_CONFIG_ROOT_KEY_407 = 10492
TAX_COLLECTOR_CONFIG_ROOT_KEY_REV83782 = 10476
TAX_COLLECTOR_CONFIG_ROOT_KEY_407 = 10494
CITY_HALL_AUTO_PRESENT_KEY_REV83782 = 11291
CITY_HALL_AUTO_PRESENT_KEY_407 = 11301
# Verified `scq_city_hall_config_info` (0x013f5150), `scq_city_tax_collector_config_info`
# (0x013f53f0), and `city_hall_auto_present` (0x013f3330 -> country_config+424 -> 0x013e45e0)
# key-ID shifts inside global config (`10200 -> 10201 -> 10203`):
#   - `10474 -> 10492`, `10475 -> 10493` (+18): default City Hall type (`city_hall_new_art`)
#   - `10476 -> 10494`, `10477 -> 10495` (+18): default Tax Office type (`tax_collector_new_art`)
#   - `11291 -> 11301` (+10): initial free City Hall salary operations (`50`) granted on completion
REV83782_TO_407_CITY_HALL_CONFIG_KEY_MAP: dict[int, int] = {
    10474: 10492,
    10475: 10493,
    10476: 10494,
    10477: 10495,
    11291: 11301,
}
TRANSPORT_CONFIG_ROOT_KEY_REV83782 = 10505
ROOM_RESOURCES_ROOT_KEY_REV83782 = 11135
ROOM_RESOURCES_ROOT_KEY_407 = 11145
REV83782_TO_407_ROOM_RESOURCES_KEY_MAP = {key: key + 10 for key in range(11135, 11141)}
ROOMS_COORDINATES_ROOT_KEY_REV83782 = 10564
ROOMS_COORDINATES_ROOT_KEY_407 = 10582
UNIQUE_COLLECTIONS_CONFIG_ROOT_KEY_REV83782 = 11356
UBER_TELECOM_CONFIG_ROOT_KEY_REV83782 = 11368
SPACEPORT_CONFIG_ROOT_KEY_REV83782 = 11400
RESEARCH_BASE_CONFIG_ROOT_KEY_REV83782 = 11653

# Verified `rooms_coordinates` key-ID shift inside global config (`10200 -> 10201 -> 10203`):
# `sqc_base_rooms_coordinates_serializer::vfunc[3]` (`libaCity.so` 0x01a4a908..0x01a4ac78)
# reads `10582..10590` (root/room/room_id/zone/zone_id/x0/y0/fx/fy, rev-83782 `10564..10572` + 18),
# `11013..11014` (`max_x`/`max_y`, unchanged), and `11125..11126` (`default_size_y`/`default_size_x`,
# rev-83782 `11115..11116` + 10). Without remapping, 4.07 misses all 120 zone coordinate records and
# falls back to its 15-entry hardcoded table (`0x0177459c`), breaking expansion geometry for Room 0
# zones 10+ and Room 1/2/4/5 sub-zones.
REV83782_TO_407_ROOMS_COORDINATES_KEY_MAP: dict[int, int] = {
    **{k: k + 18 for k in range(10564, 10573)},
    11115: 11125,
    11116: 11126,
}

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

# Verified `spaceport_config` (root `11400->11421`, `0x015b2eaa`) and
# `research_base_config` (root `11653->11671`, `0x015bcc3e`) key shifts inside
# `10200 -> 10201 -> 10203`: both share `spaceport_config::read_from`
# (`0x015b0340..0x015b190c`) reading child keys `11422..11476` = rev-83782
# `11401..11455` + 21 (factories, missions, rocket/vessel prototypes, unlocks).
REV83782_TO_407_SPACEPORT_CONFIG_KEY_MAP: dict[int, int] = {
    SPACEPORT_CONFIG_ROOT_KEY_REV83782: 11421,
    RESEARCH_BASE_CONFIG_ROOT_KEY_REV83782: 11671,
    **{k: k + 21 for k in range(11401, 11456)},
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

# `sqc_city_military_orders_config::read_from_abba2` (`libaCity.so` 0x0158bdc8..0x0158c288)
# reads `key 11239` inside each `10200 -> 10201 -> 10203` global config dict:
#   - `11240`: 8-byte binary int64 (`0x49, len=8`, LE `<q`) cooldown_time in SECONDS
#              (`city_military_board::get_cooldown_time` @ 0x01333028 multiplies by 1000 -> ms)
#   - `11260`: int32 (`0x04`) skip_cooldown_price in Megabucks (`0x013331b0`)
#   - `11241` / `11246`: empty dicts so `read_from_abba2` completes with return value 1.
# Rev-83782 removed key 11239 completely, causing `orders_dlg.lua` to clamp the
# displayed cooldown timer to `min(order.time, 0) = 0s` and price to `0`.
MILITARY_ORDERS_CONFIG_KEY = 11239
MILITARY_ORDERS_COOLDOWN_TIME_KEY = 11240
MILITARY_ORDERS_BY_LEVELS_KEY = 11241
MILITARY_ORDERS_TYPES_KEY = 11246
MILITARY_ORDERS_SKIP_COOLDOWN_PRICE_KEY = 11260
MILITARY_ORDERS_COOLDOWN_SEC_407 = 1800
MILITARY_ORDERS_SKIP_COOLDOWN_PRICE_407 = 2

# `sqc_shipping_resources_config::read_from` (`libaCity.so` 0x015a1274..0x015a1376) &
# `sqc_shipping_resource_info::read_from` (`0x015a0dd4..0x015a0ea6`) read repeated key
# `11327` inside each `10200 -> 10201 -> 10203` global config dict:
#   - `11328`: category string (`"industrial"`)
#   - `11329`: int64 (`0x49, len=8`, LE `<q`) `stimulated_order_time` (seconds)
#   - `11330`: dict of repeated `11331` ship `type_name` strings
#   - `11332` (repeated): dict `{11333: res_type_name, 11334: {11335: building_quest_tag, ...}}`
# Rev-83782 deleted `11327`, leaving `get_shipping_resource_info("industrial")` nil so
# `city_industrial_ship_dlg.lua :: is_built_station()` always returned false.
SHIPPING_RESOURCES_CONFIG_KEY = 11327
SHIPPING_RESOURCES_NAME_KEY = 11328
SHIPPING_RESOURCES_STIMULATED_TIME_KEY = 11329
SHIPPING_RESOURCES_SHIPS_LIST_KEY = 11330
SHIPPING_RESOURCES_SHIP_ITEM_KEY = 11331
SHIPPING_RESOURCES_RESOURCE_ENTRY_KEY = 11332
SHIPPING_RESOURCES_RESOURCE_NAME_KEY = 11333
SHIPPING_RESOURCES_BUILDINGS_LIST_KEY = 11334
SHIPPING_RESOURCES_BUILDING_TAG_KEY = 11335
SHIPPING_RESOURCES_STIMULATED_TIME_407 = 43200
INDUSTRIAL_SHIPPING_RESOURCE_BUILDINGS_407: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("paper_res", ("pulp_paper_mill",)),
    ("graphite_res", ("graphite_plant",)),
    ("timber_res", ("woodworking_plant",)),
    ("steel_res", ("steel_plant",)),
    ("liquefied_gas_res", ("lng_plant",)),
    ("catalysts_res", ("catalysts_plant",)),
    ("optical_fiber_res", ("fiber_plant",)),
    ("chips_res", ("microfabrication_plant",)),
    ("fuel_pellets_res", ("uranium_enrichment_plant",)),
    ("jewelry_res", ("jewelry_factory",)),
    ("nuclear_fuel_res", ("high_tech_plant",)),
    ("microchips_res", ("high_tech_plant",)),
    ("wood_res", ("mining_wood_station",)),
    ("coal_res", ("mining_coal_station",)),
    ("oil_res", ("mining_oil_station1", "mining_oil_station2")),
    ("ore_res", ("mining_ore_station",)),
    ("gas_res", ("mining_gas_station",)),
    ("silicon_res", ("mining_silicon_station",)),
    ("gold_res", ("mining_gold_station",)),
    ("platinum_res", ("mining_platinum_station",)),
    ("diamonds_res", ("mining_diamond_station",)),
    ("uranus_res", ("mining_uranium_station",)),
)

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
# Local-play QOL multiplier (`BELTWAY_COINS_LIMIT_SCALE` imported from `models.py`)
# for Ring Road hub base `coins_limit` (`11189` on `beltway_transportation_base`
# stage1..3 objects). Pass `--beltway-coins-limit-scale 1` for strict 2018 baseline caps.
BELTWAY_STATION_TAG_REV83782_KEY = 11180
BELTWAY_STATION_TAG_407_KEY = 11190
BELTWAY_COLLIDING_DICT_407_KEY = 11199
BELTWAY_PROFIT_COEF_407_KEY = 108

# `sqc::info::city_uber_telecom_info::read_from` (`0x015947fc`) reads `coins_limit`
# from key 11388 (`i32`, shifted +21 from rev-83782's 11367 on `population_picker_base`).
# Local-play QOL multiplier (`SIGNAL_TOWER_COINS_LIMIT_SCALE` from `models.py`) scales
# positive `stage1..4` base ceilings (`35k/50k/85k/150k` -> `3.5M/5M/8.5M/15M`) while
# leaving `0` buildsite foundations and `population_picker_up_base` modifiers untouched.
SIGNAL_TOWER_COINS_LIMIT_REV83782_KEY = 11367
SIGNAL_TOWER_COINS_LIMIT_407_KEY = 11388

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
    remapped_spaceport: dict[str, int] | None = None,
    remapped_rooms_coordinates: dict[str, int] | None = None,
    remapped_city_hall: dict[str, int] | None = None,
) -> tuple[int, int, int, int, int, int, int]:
    """Remap shifted rev-83782 global config sections inside `10200 -> 10201 -> 10203`.

    Handles sentinel-headed sections in-place:
      - `10474 -> 10492`, `10476 -> 10494`, `11291 -> 11301`: City Hall, Tax Collector, and `city_hall_auto_present`
      - `10505 -> 10523`: `city_transport_config`
      - `10564 -> 10582`: `rooms_coordinates` (all room/zone anchor & expansion formulas)
      - `11135 -> 11145`: `room_resources` (4.07 room resource loader at 0x013303aa)
      - `11356 -> 11377`: `unique_collections_config` (`gsm_collection`, `railway_collection`)
      - `11368 -> 11389`: `sqc_uber_telecom_config` (`population_pick_config`)
      - `11400 -> 11421`: `spaceport_config` (all 37 rockets, 81 missions, factories)
      - `11653 -> 11671`: `research_base_config` (all 32 vessels, missions, factories)

    Strictly scoped to direct children of `10200 -> 10201 -> 10203` and keyed
    by rev-83782 sentinel root IDs that are rewritten on pass 1, keeping
    repeated runs strictly idempotent.
    """
    tag = raw[pos]
    size_bits = tag & 0xC0
    base_type = tag & 0x3F
    if base_type != 0x00 or size_bits == 0:
        return _skip_abba2_value(raw, pos), 0, 0, 0, 0, 0, 0
    cnt, p = _read_count(raw, pos + 1, size_bits)
    n_tc = 0
    n_rc = 0
    n_uc = 0
    n_ut = 0
    n_sp = 0
    n_ch = 0
    sp_counts = remapped_spaceport if remapped_spaceport is not None else {}
    rc_counts = remapped_rooms_coordinates if remapped_rooms_coordinates is not None else {}
    ch_counts = remapped_city_hall if remapped_city_hall is not None else {}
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
                if ek in (
                    CITY_HALL_CONFIG_ROOT_KEY_REV83782,
                    TAX_COLLECTOR_CONFIG_ROOT_KEY_REV83782,
                ):
                    new_ek = REV83782_TO_407_CITY_HALL_CONFIG_KEY_MAP[ek]
                    struct.pack_into("<H", raw, ek_off, new_ek)
                    tag_name = f"{ek}->{new_ek}"
                    ch_counts[tag_name] = ch_counts.get(tag_name, 0) + 1
                    p, sub = _remap_abba2_subtree_keys(
                        raw, p, REV83782_TO_407_CITY_HALL_CONFIG_KEY_MAP, ch_counts
                    )
                    n_ch += 1 + sub
                elif ek == CITY_HALL_AUTO_PRESENT_KEY_REV83782:
                    new_ek = CITY_HALL_AUTO_PRESENT_KEY_407
                    struct.pack_into("<H", raw, ek_off, new_ek)
                    tag_name = f"{ek}->{new_ek}"
                    ch_counts[tag_name] = ch_counts.get(tag_name, 0) + 1
                    p = _skip_abba2_value(raw, p)
                    n_ch += 1
                elif ek == TRANSPORT_CONFIG_ROOT_KEY_REV83782:
                    new_ek = REV83782_TO_407_TRANSPORT_CONFIG_KEY_MAP[ek]
                    struct.pack_into("<H", raw, ek_off, new_ek)
                    tag_name = f"{ek}->{new_ek}"
                    remapped_transport[tag_name] = remapped_transport.get(tag_name, 0) + 1
                    p, sub = _remap_abba2_subtree_keys(
                        raw, p, REV83782_TO_407_TRANSPORT_CONFIG_KEY_MAP, remapped_transport
                    )
                    n_tc += 1 + sub
                elif ek == ROOM_RESOURCES_ROOT_KEY_REV83782:
                    struct.pack_into("<H", raw, ek_off, ROOM_RESOURCES_ROOT_KEY_407)
                    p, _ = _remap_abba2_subtree_keys(raw, p, REV83782_TO_407_ROOM_RESOURCES_KEY_MAP, {})
                elif ek == ROOMS_COORDINATES_ROOT_KEY_REV83782:
                    new_ek = REV83782_TO_407_ROOMS_COORDINATES_KEY_MAP[ek]
                    struct.pack_into("<H", raw, ek_off, new_ek)
                    tag_name = f"{ek}->{new_ek}"
                    rc_counts[tag_name] = rc_counts.get(tag_name, 0) + 1
                    p, sub = _remap_abba2_subtree_keys(
                        raw, p, REV83782_TO_407_ROOMS_COORDINATES_KEY_MAP, rc_counts
                    )
                    n_rc += 1 + sub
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
                elif ek in (
                    SPACEPORT_CONFIG_ROOT_KEY_REV83782,
                    RESEARCH_BASE_CONFIG_ROOT_KEY_REV83782,
                ):
                    new_ek = REV83782_TO_407_SPACEPORT_CONFIG_KEY_MAP[ek]
                    struct.pack_into("<H", raw, ek_off, new_ek)
                    tag_name = f"{ek}->{new_ek}"
                    sp_counts[tag_name] = sp_counts.get(tag_name, 0) + 1
                    p, sub = _remap_abba2_subtree_keys(
                        raw, p, REV83782_TO_407_SPACEPORT_CONFIG_KEY_MAP, sp_counts
                    )
                    n_sp += 1 + sub
                else:
                    p = _skip_abba2_value(raw, p)
    return p, n_tc, n_uc, n_ut, n_sp, n_rc, n_ch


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


def _build_industrial_shipping_resources_config_entry(ensure_str_idx: Any) -> bytes:
    """Encode 4.07 `11327` (`sqc_shipping_resources_config`) entry for `'industrial'`."""
    enc_str = lambda s: struct.pack("<BI", 0x08, int(ensure_str_idx(s)))
    enc_i64 = lambda v: struct.pack("<BBq", 0x49, 8, int(v))

    ships_dict = _encode_abba2_dict(
        [(SHIPPING_RESOURCES_SHIP_ITEM_KEY, enc_str(ship)) for ship in INDUSTRIAL_SHIP_TYPES_407]
    )
    items: list[tuple[int, bytes]] = [
        (SHIPPING_RESOURCES_NAME_KEY, enc_str(INDUSTRIAL_SHIP_CATEGORY_407)),
        (SHIPPING_RESOURCES_STIMULATED_TIME_KEY, enc_i64(SHIPPING_RESOURCES_STIMULATED_TIME_407)),
        (SHIPPING_RESOURCES_SHIPS_LIST_KEY, ships_dict),
    ]
    for res_name, bldg_tags in INDUSTRIAL_SHIPPING_RESOURCE_BUILDINGS_407:
        bldg_dict = _encode_abba2_dict(
            [(SHIPPING_RESOURCES_BUILDING_TAG_KEY, enc_str(tag)) for tag in bldg_tags]
        )
        items.append(
            (
                SHIPPING_RESOURCES_RESOURCE_ENTRY_KEY,
                _encode_abba2_dict(
                    [
                        (SHIPPING_RESOURCES_RESOURCE_NAME_KEY, enc_str(res_name)),
                        (SHIPPING_RESOURCES_BUILDINGS_LIST_KEY, bldg_dict),
                    ]
                ),
            )
        )
    return struct.pack("<H", SHIPPING_RESOURCES_CONFIG_KEY) + _encode_abba2_dict(items)


def _inject_global_config_additions(
    raw: bytearray,
    gc_val_start: int,
    gc_val_end: int,
    *,
    get_str: Any,
    ensure_str_idx: Any,
) -> tuple[bytes, int, int, int, int]:
    """Ensure every `10200 -> 10201 -> 10203` dict contains:

    1. `11114 -> {11115: i32(1)}` (`city_received_gift_config` move-to-barn).
    2. `"beltway"` entry inside `10523` (`city_transport_config`) when `10523`
       is present and lacks `"beltway"`.
    3. `11239 -> {11240: bin64(1800), 11260: i32(2), 11241: {}, 11246: {}}`
       (`sqc_city_military_orders_config` Pentagon cooldown timer & skip price).
    4. `11327 -> {11328: "industrial", 11329: bin64(43200), 11330: {...}, 11332: ...}`
       (`sqc_shipping_resources_config` Room-1 Trade Port ship & factory mapping).

    Strictly idempotent on repeated passes.
    """
    tag = raw[gc_val_start]
    if (tag & 0x3F) != 0x00 or (tag & 0xC0) == 0:
        return bytes(raw[gc_val_start:gc_val_end]), 0, 0, 0, 0
    cnt, pos = _read_count(raw, gc_val_start + 1, tag & 0xC0)
    out = bytearray(raw[gc_val_start:pos])
    gift_injected = 0
    beltway_injected = 0
    military_orders_injected = 0
    shipping_resources_injected = 0
    gift_cfg_kv = struct.pack(
        "<HBBHBi",
        RECEIVED_GIFT_CONFIG_KEY,
        0x40,
        1,
        RECEIVED_GIFT_CONFIG_VERSION_KEY,
        0x04,
        RECEIVED_GIFT_CONFIG_407_VERSION,
    )
    military_orders_cfg_kv = (
        struct.pack("<HBB", MILITARY_ORDERS_CONFIG_KEY, 0x40, 4)
        + struct.pack("<HBBq", MILITARY_ORDERS_COOLDOWN_TIME_KEY, 0x49, 8, MILITARY_ORDERS_COOLDOWN_SEC_407)
        + struct.pack("<HBi", MILITARY_ORDERS_SKIP_COOLDOWN_PRICE_KEY, 0x04, MILITARY_ORDERS_SKIP_COOLDOWN_PRICE_407)
        + struct.pack("<HBB", MILITARY_ORDERS_BY_LEVELS_KEY, 0x40, 0)
        + struct.pack("<HBB", MILITARY_ORDERS_TYPES_KEY, 0x40, 0)
    )
    shipping_resources_cfg_kv: bytes | None = None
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
            has_military_orders_cfg = False
            has_shipping_resources_cfg = False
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
                elif ek == MILITARY_ORDERS_CONFIG_KEY:
                    has_military_orders_cfg = True
                elif ek == SHIPPING_RESOURCES_CONFIG_KEY:
                    has_shipping_resources_cfg = True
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
            if has_gift_cfg and has_military_orders_cfg and has_shipping_resources_cfg and not env_modified:
                out += raw[sval_start:sval_end]
            else:
                add_cnt = (
                    (0 if has_gift_cfg else 1)
                    + (0 if has_military_orders_cfg else 1)
                    + (0 if has_shipping_resources_cfg else 1)
                )
                out += _encode_dict_header(ecnt + add_cnt)
                out += env_body
                if not has_gift_cfg:
                    out += gift_cfg_kv
                    gift_injected += 1
                if not has_military_orders_cfg:
                    out += military_orders_cfg_kv
                    military_orders_injected += 1
                if not has_shipping_resources_cfg:
                    if shipping_resources_cfg_kv is None:
                        shipping_resources_cfg_kv = _build_industrial_shipping_resources_config_entry(ensure_str_idx)
                    out += shipping_resources_cfg_kv
                    shipping_resources_injected += 1
    return bytes(out), gift_injected, beltway_injected, military_orders_injected, shipping_resources_injected


def _build_synthetic_building_place_entry(
    spec: dict[str, Any],
    *,
    ensure_str_idx: Any,
) -> bytes:
    """Build a native 4.07 `root key=60` `building_place` ABBA2 entry."""
    type_name = str(spec["type_name"])
    targets = tuple(str(t) for t in spec["targets"])
    room_id = int(spec.get("room_id", 0))
    creates_val = _encode_dict_header(len(targets)) + b"".join(
        struct.pack("<HBI", 8, 0x08, ensure_str_idx(t)) for t in targets
    )
    qtags = (type_name, "building_place")
    qtags_val = _encode_dict_header(len(qtags)) + b"".join(
        struct.pack("<HBI", 73, 0x08, ensure_str_idx(tag)) for tag in qtags
    )
    rooms_val = _encode_dict_header(1) + struct.pack("<HBi", 10071, 0x04, room_id)
    empty_dict = _encode_dict_header(0)
    fields: list[tuple[int, bytes]] = [
        (6, creates_val),
        (31, struct.pack("<Bi", 0x04, 1)),  # build_exp
        (40, struct.pack("<BI", 0x08, ensure_str_idx(str(spec.get("expand_zone", "size_x"))))),
        (43, struct.pack("<Bi", 0x04, int(spec["height"]))),
        (44, struct.pack("<BI", 0x08, ensure_str_idx(str(spec["image"])))),
        (46, struct.pack("<Bi", 0x04, int(spec.get("level", 1)))),
        (58, struct.pack("<BI", 0x08, ensure_str_idx(type_name))),
        (59, struct.pack("<BI", 0x08, ensure_str_idx("building_place"))),
        (61, struct.pack("<Bi", 0x04, int(spec["oid"]))),
        (62, struct.pack("<BB", 0x01, 1)),  # is_place
        (65, struct.pack("<Bi", 0x04, int(spec["x"]))),
        (66, struct.pack("<Bi", 0x04, int(spec["y"]))),
        (70, struct.pack("<Bi", 0x04, room_id)),
        (72, qtags_val),
        (74, b"\x49\x04\x00\x00\x00\x00"),
        (75, empty_dict),
        (81, struct.pack("<BI", 0x08, ensure_str_idx("buildsite"))),
        (87, struct.pack("<BI", 0x08, ensure_str_idx("building_place"))),
        (89, struct.pack("<Bi", 0x04, int(spec["type_id"]))),
        (96, struct.pack("<Bi", 0x04, int(spec["width"]))),
        (605, struct.pack("<BB", 0x01, 1)),
        (10070, rooms_val),
        (10577, struct.pack("<BB", 0x01, 1)),
    ]
    if exclusions := spec.get("exclude_objects"):
        excluded = _encode_abba2_dict([
            (755, struct.pack("<BI", 0x08, ensure_str_idx(name))) for name in exclusions
        ])
        fields.extend([
            (753, _encode_abba2_dict([(754, excluded)])),
            (BUILDING_PLACE_REQUIRE_MODE_KEY, struct.pack("<Bi", 0x04, BUILDING_PLACE_REQUIRE_MODE_AND)),
        ])
    if "offset_x" in spec and spec["offset_x"] is not None:
        fields.append((11002, struct.pack("<Bi", 0x04, int(spec["offset_x"]))))
    if "offset_y" in spec and spec["offset_y"] is not None:
        fields.append((11003, struct.pack("<Bi", 0x04, int(spec["offset_y"]))))
    return struct.pack("<H", 60) + _encode_abba2_dict(fields)


def _build_synthetic_decor_entry(
    spec: dict[str, Any],
    *,
    ensure_str_idx: Any,
) -> bytes:
    """Build a native 4.07 `root key=60` `moutain_decor_base` ABBA2 entry."""
    type_name = str(spec["type_name"])
    room_id = int(spec.get("room_id", 0))
    qtags = ("moutain_decor_base", type_name)
    qtags_val = _encode_dict_header(len(qtags)) + b"".join(
        struct.pack("<HBI", 73, 0x08, ensure_str_idx(tag)) for tag in qtags
    )
    rooms_val = _encode_dict_header(1) + struct.pack("<HBi", 10071, 0x04, room_id)
    fields: list[tuple[int, bytes]] = [
        (31, struct.pack("<Bi", 0x04, 1)),  # build_exp
        (40, struct.pack("<BI", 0x08, ensure_str_idx(str(spec.get("expand_zone", "size_x"))))),
        (43, struct.pack("<Bi", 0x04, int(spec.get("height", 1)))),
        (44, struct.pack("<BI", 0x08, ensure_str_idx(str(spec["image"])))),
        (46, struct.pack("<Bi", 0x04, int(spec.get("level", 1)))),
        (58, struct.pack("<BI", 0x08, ensure_str_idx(type_name))),
        (59, struct.pack("<BI", 0x08, ensure_str_idx("moutain_decor_base"))),
        (61, struct.pack("<Bi", 0x04, int(spec["oid"]))),
        (62, struct.pack("<BB", 0x01, 1)),  # is_place
        (65, struct.pack("<Bi", 0x04, int(spec["x"]))),
        (66, struct.pack("<Bi", 0x04, int(spec["y"]))),
        (70, struct.pack("<Bi", 0x04, room_id)),
        (72, qtags_val),
        (74, b"\x49\x04\x00\x00\x00\x00"),
        (81, struct.pack("<BI", 0x08, ensure_str_idx("buildsite"))),
        (87, struct.pack("<BI", 0x08, ensure_str_idx("moutain_decor_base"))),
        (89, struct.pack("<Bi", 0x04, int(spec["type_id"]))),
        (96, struct.pack("<Bi", 0x04, int(spec.get("width", 1)))),
        (605, struct.pack("<BB", 0x01, 1)),
        (10070, rooms_val),
        (10577, struct.pack("<BB", 0x01, 1)),
    ]
    if "offset_x" in spec and spec["offset_x"] is not None:
        fields.append((11002, struct.pack("<Bi", 0x04, int(spec["offset_x"]))))
    if "offset_y" in spec and spec["offset_y"] is not None:
        fields.append((11003, struct.pack("<Bi", 0x04, int(spec["offset_y"]))))
    return struct.pack("<H", 60) + _encode_abba2_dict(fields)


def _compute_classic_endgame_complex_rewires(
    pre_obj_meta: dict[str, dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], dict[str, str], dict[str, dict[str, Any]], set[str]]:
    """Auto-discover rev-83782 token/craft-hijacked Room-0 Military, Research, and
    Spaceport places and derive their 2018 classic 4.07 rewiring plans.

    Returns:
      - `dynamic_rewires`: `{place_name: rewire_spec}` (targets, coords, image)
      - `global_req_replace`: `{retired_stage_name: classic_stage_name}`
      - `dynamic_chain_patches`: `{item_name: chain_patch}` (Spaceport prototype
        materials/produce restoration + classic conveyor coin costs)
      - `dynamic_target_buildsites`: classic non-prototype targets needing
        `shop_department="buildsite"`, `shop_available=True`, `shop_visible=True`
    """
    dynamic_rewires: dict[str, dict[str, Any]] = {}
    global_req_replace: dict[str, str] = {}
    dynamic_chain_patches: dict[str, dict[str, Any]] = {}
    dynamic_target_buildsites: set[str] = set()

    def _is_poisoned(obj_name: str) -> bool:
        meta = pre_obj_meta.get(obj_name)
        if not meta:
            return False
        return any(
            m.startswith("token_") or m.endswith("_craft") or m.startswith("craft_")
            for m in meta.get("materials", ())
        )

    # Index non-poisoned Room-0 candidate targets by `(x, y)` for O(1) lookup.
    by_xy: dict[tuple[int, int], list[str]] = {}
    for k, m in pre_obj_meta.items():
        x, y = m.get("x"), m.get("y")
        if x is None or y is None or _is_poisoned(k):
            continue
        by_xy.setdefault((x, y), []).append(k)

    # Explicit classic image fixes for Military/Spaceport places whose rev-83782
    # `*_project_place` / `*_mission_control_center_place` sprite names were
    # retired or diverge from classic 2018 assets.
    explicit_place_images: dict[str, str] = {
        "air_forces_military_base_place": "air_forces_military_base_buildsite",
        "military_pentagon_base_place": "military_pentagon_buildsite_new",
        "military_spaceport_place": "military_spaceport_buildsite",
        "spaceport_mission_control_center_place": "space_research_center_place",
    }
    proto_tier_re = re.compile(r"^.+?([1-6])_prototype_buildsite$")

    for place_name, pm in pre_obj_meta.items():
        if pm.get("superclass") != "auto_creatable_building_place":
            continue
        if place_name in POST_407_DISABLED_MAP_PLACES or place_name in CLASSIC_407_MAP_PLACE_REWIRE:
            continue
        if pm.get("level", 1) >= DISABLED_PLACE_LEVEL:
            continue
        rooms = pm.get("rooms") or ()
        if rooms and 0 not in rooms:
            continue
        px, py = pm.get("x"), pm.get("y")
        if px is None or py is None or (px == 0 and py == 0):
            continue
        if place_name.endswith(("_template", "_templ", "_templ_up1", "_template_up1")):
            continue
        p_targets = pm.get("targets") or ()
        if not p_targets:
            continue
        old_tgt = p_targets[0]
        old_meta = pre_obj_meta.get(old_tgt)
        if not old_meta:
            continue
        toks = [m for m in old_meta.get("materials", ()) if m.startswith("token_")]
        if not toks:
            continue
        tok = toks[0]
        if tok.startswith("token_military"):
            comp = "MIL"
        elif tok.startswith("token_research"):
            comp = "RES"
        elif tok.startswith("token_spaceport"):
            comp = "SPC"
        else:
            continue

        is_proto = "prototype" in place_name
        cand: str | None = None
        if comp == "MIL":
            base = place_name[:-6] if place_name.endswith("_place") else place_name
            for c in (base + "_buildsite", base, base.replace("_base", "") + "_buildsite"):
                if c in pre_obj_meta and c != old_tgt and not _is_poisoned(c):
                    cand = c
                    break
        elif comp == "RES":
            xy_cands = by_xy.get((px, py), ())
            if is_proto:
                matches = [
                    k for k in xy_cands
                    if k != place_name and k != old_tgt and k.endswith("_prototype_buildsite")
                ]
            else:
                matches = [
                    k for k in xy_cands
                    if k != place_name
                    and k != old_tgt
                    and k.endswith("_buildsite")
                    and "craft" not in k
                    and "launch_pad" not in k
                    and "base_center" not in k
                ]
            cand = sorted(matches)[0] if matches else None
        elif comp == "SPC":
            xy_cands = by_xy.get((px, py), ())
            if is_proto:
                matches = [
                    k for k in xy_cands
                    if k != place_name and k != old_tgt and k.endswith("_prototype_buildsite")
                ]
            else:
                matches = [
                    k for k in xy_cands
                    if k != place_name
                    and k != old_tgt
                    and k.endswith("_buildsite")
                    and "craft" not in k
                    and "2_buildsite" not in k
                    and "launch_pad" not in k
                ]
                if not matches:
                    stem = (
                        place_name.replace("_craft_place", "_factory_buildsite")
                        .replace("_launch_pad_place", "_launching_pad_buildsite")
                        .replace("_place", "_buildsite")
                    )
                    if stem in pre_obj_meta and stem != old_tgt and not _is_poisoned(stem):
                        matches = [stem]
            cand = sorted(matches)[0] if matches else None

        if not cand:
            continue

        cm = pre_obj_meta[cand]
        # Native 4.07 `auto_creatable_building_place` ALWAYS carries exactly 1 target
        # in `key 6` (`{1: 744, 0: 5}` across rev-83782); adding a `_real` second
        # target suppresses auto-creation on places like `spaceport_mission_control_center_place`.
        desired_targets = (cand,)
        spec: dict[str, Any] = {"targets": desired_targets}

        # Align shifted rev-83782 coordinates back to classic target geometry
        # (notably `conveyor_fighters_place` -> (267,6), `conveyor_tactical_bombers_place`
        # -> (277,6) freeing (274,-2) for `conveyor_strategic_bombers_place`, and
        # `cargo_rocket_airframe_factory_place` -> (-42,184)).
        cx, cy = cm.get("x"), cm.get("y")
        if cx is not None and cy is not None and (cx != px or cy != py):
            spec["x"] = cx
            spec["y"] = cy

        if not is_proto:
            dynamic_target_buildsites.update(desired_targets)
            if cand.startswith("conveyor_") and cm.get("cost_buy_game") is None:
                dynamic_chain_patches.setdefault(cand, {})["cost_buy_game"] = 25000

            if place_name in explicit_place_images:
                spec["image"] = explicit_place_images[place_name]
            elif cand.startswith("conveyor_"):
                spec["image"] = cand
            elif comp == "MIL" and place_name.endswith("_base_place"):
                spec["image"] = place_name
            else:
                cp = (cand[:-10] + "_place") if cand.endswith("_buildsite") else (cand + "_place")
                cur_img = pm.get("image") or ""
                if (cp != place_name or cur_img.endswith("_craft_place")) and (
                    "craft" in cur_img or "project" in cur_img or "launch_pad" in cur_img or cur_img == place_name
                ):
                    spec["image"] = cp

        dynamic_rewires[place_name] = spec

        # Compute classic equivalent stage for global `key 75`/`626` rewrites:
        # - prototypes -> completed `*_prototype`
        # - multi-stage bases/factories -> first completed stage (`stage1`), which
        #   automatically satisfies `stage1..stageN` via `key 72` kindred tags
        # - single-stage facilities -> `cand` directly
        if is_proto:
            classic_req_stage = cand[:-10] if cand.endswith("_buildsite") else cand
        else:
            first_prod = cm.get("produce") or ""
            classic_req_stage = first_prod if (first_prod and first_prod in pre_obj_meta) else cand

        cur_old = old_tgt
        seen_old: set[str] = set()
        while cur_old and cur_old not in seen_old and cur_old in pre_obj_meta:
            seen_old.add(cur_old)
            global_req_replace[cur_old] = classic_req_stage
            cur_old = pre_obj_meta[cur_old].get("produce") or ""

        # Restore stripped `key 11` / `key 53` (classic blueprints) + `key 69` (`produce`)
        # on the 102 classic Spaceport prototype buildsites.
        if comp == "SPC" and is_proto and not cm.get("materials") and not cm.get("produce"):
            m_tier = proto_tier_re.match(cand)
            done_proto = cand[:-10] if cand.endswith("_buildsite") else ""
            if m_tier and done_proto and done_proto in pre_obj_meta:
                tier = int(m_tier.group(1))
                if tier <= 2:
                    mat_name, mat_qty = "drawing_mining_draft", tier
                elif tier <= 4:
                    mat_name, mat_qty = "drawing_mining_simple", tier - 2
                else:
                    mat_name, mat_qty = "drawing_mining_standard", tier - 4
                dynamic_chain_patches[cand] = {
                    "is_buildsite": True,
                    "produce": done_proto,
                    "materials": ((mat_name, mat_qty),),
                }

    if dynamic_rewires:
        for old_k, repl_v in CLASSIC_407_COMPLEX_REWIRE_DISABLED_REQ_FALLBACKS.items():
            if repl_v in pre_obj_meta:
                global_req_replace.setdefault(old_k, repl_v)

    return dynamic_rewires, global_req_replace, dynamic_chain_patches, dynamic_target_buildsites


ROOM1_CLASSIC_OPEN_LEVEL = 28


# Room 1 (Mining Valley / Industrial Complex) raw-material level progression
# and classic clickable `building_place` sets (see `notes/gameplay/ROOM1-INDUSTRIAL-PROGRESSION.md`).
ROOM1_RAW_EXTRACTOR_LEVELS: dict[str, int] = {
    "mining_wood_station": 28,
    "mining_ore_station": 30,
    "mining_coal_station": 30,
    "mining_oil_station1": 32,
    "mining_oil_station2": 32,
    "mining_gas_station": 32,
    "mining_silicon_station": 34,
    "mining_gold_station": 34,
    "mining_diamonds_station": 36,
    "mining_platinum_station": 38,
    "mining_uranus_station": 40,
}

ROOM1_CLASSIC_CLICKABLE_INFRA: frozenset[str] = frozenset(
    {
        "industrial_complex_port",
        "bridge_kutang",
        "bridge_mont_blanc",
        "bridge_diamir",
        "bridge_everest",
        "mining_tunnel1",
        "mining_tunnel2",
        "water_well1",
        "water_well2",
    }
)


def _compute_classic_room1_rewires(
    pre_obj_meta: dict[str, dict[str, Any]],
) -> tuple[
    dict[str, dict[str, Any]],
    dict[str, str],
    dict[str, tuple[str, ...]],
    set[str],
    dict[str, int],
    dict[str, dict[str, Any]],
    set[str],
]:
    """Auto-discover rev-83782 `token_industrial*` / `*_project_buildsite` hijacks
    in Room 1 (Mining Valley / Industrial Complex) and derive classic 2018 4.07
    restoration + clickable dual-target `building_place` progression plans
    (raw-material level ladder + contract-derived factory prerequisites + Rule-A
    Megabuck early level unlock).

    Returns:
      - `r1_rewires`: place-level rewires (clickable `building_place` + auto-chain)
      - `r1_req_replace`: `{retired_project_stage: classic_completed_stage}` (covers
        all 40 classic landmarks + transitive collapse of the 23 disabled `mining_road*`)
      - `r1_decor_hides`: `{<base>_back: (classic_buildsite, ..., final_stage)}`
      - `r1_disabled_places`: `{mining_road1..3,6..25_place}` (23 post-2020 road shells)
      - `r1_level_caps`: exact per-object level caps for classic Room-1 buildsites/stages
      - `r1_chain_patches`: per-target `set_requires_cnf` / `level` / `cost_buy_game` patches
      - `r1_target_buildsites`: Room-1 `building_place` targets requiring `shop_department=buildsite`
    """
    r1_rewires: dict[str, dict[str, Any]] = {}
    r1_req_replace: dict[str, str] = {}
    r1_decor_hides: dict[str, tuple[str, ...]] = {}
    r1_disabled_places: set[str] = set()
    r1_level_caps: dict[str, int] = {}
    r1_chain_patches: dict[str, dict[str, Any]] = {}
    r1_target_buildsites: set[str] = set()

    def _is_poisoned(obj_name: str) -> bool:
        meta = pre_obj_meta.get(obj_name)
        if not meta:
            return False
        return any(
            m.startswith("token_") or m.endswith("_craft") or m.startswith("craft_")
            for m in meta.get("materials", ())
        )

    pending_roads: list[tuple[str, str, tuple[str, ...]]] = []
    discovered_classic: dict[str, dict[str, Any]] = {}

    for place_name, pm in pre_obj_meta.items():
        if pm.get("superclass") != "auto_creatable_building_place":
            continue
        if place_name in POST_407_DISABLED_MAP_PLACES or place_name in CLASSIC_407_MAP_PLACE_REWIRE:
            continue
        if pm.get("level", 1) >= DISABLED_PLACE_LEVEL:
            continue
        rooms = pm.get("rooms") or ()
        if 1 not in rooms:
            continue
        p_targets = pm.get("targets") or ()
        if not p_targets:
            continue
        old_tgt = p_targets[0]
        if not old_tgt.endswith("_project_buildsite"):
            continue
        if not _is_poisoned(old_tgt):
            continue

        if place_name.startswith("mining_road") and place_name.endswith("_place"):
            r1_disabled_places.add(place_name)
            pending_roads.append((place_name, old_tgt, pm.get("reqs") or ()))
            continue

        if not place_name.endswith("_place"):
            continue
        base = place_name[:-6]
        classic_bs = f"{base}_buildsite"
        if classic_bs not in pre_obj_meta or _is_poisoned(classic_bs):
            continue

        # Collect the full classic stage chain (following `produce`, plus known
        # restored stages for quarry / graphite / port / bridges / tunnels).
        classic_stages: list[str] = []
        seen_c: set[str] = set()
        cur_c: str | None = classic_bs
        while cur_c and cur_c in pre_obj_meta and cur_c not in seen_c:
            seen_c.add(cur_c)
            classic_stages.append(cur_c)
            patch_prod = (CLASSIC_407_ITEM_CHAIN_PATCHES.get(cur_c) or {}).get("produce")
            cur_c = str(patch_prod) if patch_prod else (pre_obj_meta[cur_c].get("produce") or "")
        for extra_suf in ("stage1", "stage2", "stage3", "stage4", "stage5", "stage6", "stage7"):
            extra_nm = f"{base}_{extra_suf}"
            if extra_nm in pre_obj_meta and extra_nm not in seen_c:
                seen_c.add(extra_nm)
                classic_stages.append(extra_nm)
        if base in pre_obj_meta and base not in seen_c:
            seen_c.add(base)
            classic_stages.append(base)

        if len(classic_stages) >= 2:
            classic_req_stage = classic_stages[1]
        else:
            classic_req_stage = classic_bs

        hide_and_cap_stages = list(classic_stages)
        classic_bs_real = f"{base}_buildsite_real"
        has_real = (
            classic_bs_real in pre_obj_meta
            and classic_bs_real not in seen_c
            and not _is_poisoned(classic_bs_real)
        )
        if has_real:
            hide_and_cap_stages.append(classic_bs_real)

        cur_old = old_tgt
        seen_old: set[str] = set()
        while cur_old and cur_old not in seen_old and cur_old in pre_obj_meta:
            seen_old.add(cur_old)
            r1_req_replace[cur_old] = classic_req_stage
            cur_old = pre_obj_meta[cur_old].get("produce") or ""

        back_name = f"{base}_back"
        if back_name in pre_obj_meta:
            r1_decor_hides[back_name] = tuple(hide_and_cap_stages)

        discovered_classic[base] = {
            "place_name": place_name,
            "classic_bs": classic_bs,
            "classic_bs_real": classic_bs_real if has_real else None,
            "classic_stages": classic_stages,
            "hide_and_cap_stages": hide_and_cap_stages,
        }

    def _completed_stages(base_name: str) -> tuple[str, ...]:
        info = discovered_classic.get(base_name)
        if info is not None and len(info["classic_stages"]) >= 2:
            return tuple(info["classic_stages"][1:])
        found = [
            f"{base_name}_stage{n}"
            for n in range(1, 8)
            if f"{base_name}_stage{n}" in pre_obj_meta
        ]
        if found:
            return tuple(found)
        if base_name in pre_obj_meta:
            return (base_name,)
        return ()

    # Derive Room-1 raw-material producers (`key 11120`) and processing-factory
    # contract recipes (`key 16` -> `contract_base` `key 11278` / `key 11318`).
    res_to_producers: dict[str, set[str]] = {}
    factory_input_res: dict[str, set[str]] = {}
    for base, info in discovered_classic.items():
        st1 = f"{base}_stage1"
        st1_meta = pre_obj_meta.get(st1) or {}
        mres = st1_meta.get("mining_resource") or ""
        if mres:
            res_to_producers.setdefault(mres, set()).add(base)
        contracts = (
            st1_meta.get("contracts")
            or (CLASSIC_407_ITEM_CHAIN_PATCHES.get(st1) or {}).get("contracts")
            or ()
        )
        if contracts:
            in_set: set[str] = set()
            for cname in contracts:
                cmeta = pre_obj_meta.get(cname) or {}
                for out_r in cmeta.get("contract_outputs") or ():
                    res_to_producers.setdefault(out_r, set()).add(base)
                for in_r in cmeta.get("contract_inputs") or ():
                    in_set.add(in_r)
            if in_set:
                factory_input_res[base] = in_set

    factory_upstreams: dict[str, tuple[str, ...]] = {}
    for base, in_res_set in factory_input_res.items():
        ups: set[str] = set()
        for rname in in_res_set:
            prods = res_to_producers.get(rname)
            if not prods:
                continue
            for p_base in prods:
                if p_base != base:
                    ups.add(p_base)
        factory_upstreams[base] = tuple(sorted(ups))

    # Resolve processing-factory unlock levels as max(upstream unlock levels).
    unlock_levels: dict[str, int] = dict(ROOM1_RAW_EXTRACTOR_LEVELS)
    changed_lv = True
    while changed_lv:
        changed_lv = False
        for base, ups in factory_upstreams.items():
            if not ups:
                continue
            if all(u in unlock_levels for u in ups):
                cand_lv = max(unlock_levels[u] for u in ups)
                if unlock_levels.get(base) != cand_lv:
                    unlock_levels[base] = cand_lv
                    changed_lv = True

    train_works_done = (
        _completed_stages("mining_train_works")
        if "mining_train_works_stage1" in pre_obj_meta
        else ()
    )

    for base, info in discovered_classic.items():
        place_name = info["place_name"]
        classic_bs = info["classic_bs"]
        classic_bs_real = info["classic_bs_real"]
        classic_stages = info["classic_stages"]
        hide_and_cap_stages = info["hide_and_cap_stages"]

        is_clickable_bp = (
            classic_bs_real is not None
            and (
                base in ROOM1_RAW_EXTRACTOR_LEVELS
                or base in factory_upstreams
                or base in ROOM1_CLASSIC_CLICKABLE_INFRA
            )
        )
        if is_clickable_bp:
            place_spec: dict[str, Any] = {
                "superclass": "building_place",
                "level": 1,
                "clear_requires": True,
                "set_qtags": (place_name, "building_place"),
                "targets": (classic_bs, classic_bs_real),
            }
            if place_name == "water_well2_place" and "water_well1_place" in pre_obj_meta:
                place_spec["image"] = "water_well1_place"
            r1_rewires[place_name] = place_spec
            r1_target_buildsites.add(classic_bs)
            r1_target_buildsites.add(classic_bs_real)

            target_lv = unlock_levels.get(base, ROOM1_CLASSIC_OPEN_LEVEL)
            bs_raw_lv = int(pre_obj_meta[classic_bs].get("level", 1) or 1)
            r1_level_caps[classic_bs] = min(bs_raw_lv, target_lv)
            if bs_raw_lv < target_lv:
                r1_chain_patches.setdefault(classic_bs, {})["level"] = target_lv

            br_raw_lv = int(pre_obj_meta[classic_bs_real].get("level", 1) or 1)
            r1_level_caps[classic_bs_real] = min(br_raw_lv, ROOM1_CLASSIC_OPEN_LEVEL)
            for st_nm in classic_stages[1:]:
                st_lv = int(pre_obj_meta[st_nm].get("level", 1) or 1)
                r1_level_caps[st_nm] = min(st_lv, ROOM1_CLASSIC_OPEN_LEVEL)

            # Preserve authentic 2018 `key 626` prerequisites already present on the
            # classic buildsite (quarry depth on ore/coal/diamonds, tunnel/bridge topology);
            # otherwise derive factory recipe AND clauses or opening-hub prerequisite.
            if not (pre_obj_meta[classic_bs].get("reqs_626") or ()):
                cnf_clauses: list[tuple[str, ...]] = []
                if base in factory_upstreams and factory_upstreams[base]:
                    for up_base in factory_upstreams[base]:
                        up_stages = _completed_stages(up_base)
                        if up_stages:
                            cnf_clauses.append(up_stages)
                elif train_works_done:
                    cnf_clauses.append(train_works_done)
                if cnf_clauses:
                    cnf_tuple = tuple(cnf_clauses)
                    r1_chain_patches.setdefault(classic_bs, {})["set_requires_cnf"] = cnf_tuple
                    r1_chain_patches.setdefault(classic_bs_real, {})["set_requires_cnf"] = cnf_tuple
        else:
            place_spec = {"targets": (classic_bs,)}
            if place_name == "mining_quarry_place" and train_works_done:
                place_spec["set_requires_any"] = train_works_done
            elif (
                place_name == "mining_warehouse_place"
                and "mining_logistics_center_stage1" in pre_obj_meta
            ):
                place_spec["set_requires_any"] = _completed_stages("mining_logistics_center")
            r1_rewires[place_name] = place_spec
            for st_nm in hide_and_cap_stages:
                st_lv = int(pre_obj_meta[st_nm].get("level", 1) or 1)
                r1_level_caps[st_nm] = min(st_lv, ROOM1_CLASSIC_OPEN_LEVEL)

    # Close the two formerly orphaned Room-1 `*_unlock` reward buildings cleanly:
    # 1) `bioenergy_power_plant`: clickable `building_place` unlocked after both
    #    basic wood-processing plants (`woodworking_plant` AND `pulp_paper_mill`).
    bio_pm = pre_obj_meta.get("bioenergy_power_plant_place")
    if (
        bio_pm is not None
        and "bioenergy_power_plant" in pre_obj_meta
        and "woodworking_plant_stage1" in pre_obj_meta
        and "pulp_paper_mill_stage1" in pre_obj_meta
        and (
            "bioenergy_power_plant_unlock" in (bio_pm.get("reqs") or ())
            or "bioenergy_power_plant_unlock" in (bio_pm.get("reqs_626") or ())
        )
    ):
        r1_rewires["bioenergy_power_plant_place"] = {
            "superclass": "building_place",
            "level": 1,
            "clear_requires": True,
            "set_qtags": ("bioenergy_power_plant_place", "building_place"),
            "targets": ("bioenergy_power_plant",),
        }
        r1_chain_patches["bioenergy_power_plant"] = {
            "level": ROOM1_CLASSIC_OPEN_LEVEL,
            "cost_buy_game": 200_000,
            "set_requires_cnf": (
                _completed_stages("woodworking_plant"),
                _completed_stages("pulp_paper_mill"),
            ),
        }
        r1_target_buildsites.add("bioenergy_power_plant")

    # 2) `platinum_excavator`: auto-spawns once `mining_platinum_station` completes stage1+.
    plat_pm = pre_obj_meta.get("platinum_excavator_place")
    if (
        plat_pm is not None
        and "platinum_excavator" in pre_obj_meta
        and "mining_platinum_station_stage1" in pre_obj_meta
        and (
            "platinum_excavator_unlock" in (plat_pm.get("reqs") or ())
            or "platinum_excavator_unlock" in (plat_pm.get("reqs_626") or ())
        )
    ):
        r1_rewires["platinum_excavator_place"] = {
            "set_requires_any": _completed_stages("mining_platinum_station"),
        }

    # Fixed-point transitive collapse for the 23 disabled `mining_road*_place` stretches:
    # map every `mining_roadN_project_*` stage to its upstream classic hub stage regardless of dict order.
    unresolved_roads = list(pending_roads)
    road_progressed = True
    while road_progressed and unresolved_roads:
        road_progressed = False
        remaining_roads: list[tuple[str, str, tuple[str, ...]]] = []
        for road_entry in unresolved_roads:
            _road_place, old_road_tgt, road_reqs = road_entry
            upstream_classic = ""
            for req_s in road_reqs:
                if req_s in r1_req_replace:
                    upstream_classic = r1_req_replace[req_s]
                    break
            if not upstream_classic:
                remaining_roads.append(road_entry)
                continue
            road_progressed = True
            cur_r = old_road_tgt
            seen_r: set[str] = set()
            while cur_r and cur_r not in seen_r and cur_r in pre_obj_meta:
                seen_r.add(cur_r)
                r1_req_replace[cur_r] = upstream_classic
                cur_r = pre_obj_meta[cur_r].get("produce") or ""
        unresolved_roads = remaining_roads

    return (
        r1_rewires,
        r1_req_replace,
        r1_decor_hides,
        r1_disabled_places,
        r1_level_caps,
        r1_chain_patches,
        r1_target_buildsites,
    )


def _compute_classic_ring_road_chain_patches(
    pre_obj_meta: dict[str, dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], dict[str, int]]:
    """Derive sequential `key 626` prerequisites and Rule-A early megabuck
    levels for all 42 unified Room-0 Road Junction / Transport Overpass / Ring
    Road `building_place` chains (`*_buildsite`, `*_buildsite_real`, stages)."""
    chain_patches: dict[str, dict[str, Any]] = {}
    level_caps: dict[str, int] = {}

    def _stage_chain_from(start_stage: str) -> tuple[str, ...]:
        if start_stage not in pre_obj_meta:
            return (start_stage,)
        out: list[str] = []
        seen: set[str] = set()
        cur: str | None = start_stage
        while cur and cur in pre_obj_meta and cur not in seen:
            seen.add(cur)
            out.append(cur)
            cur = pre_obj_meta[cur].get("produce") or ""
        return tuple(out) if out else (start_stage,)

    for place_nm, spec in CLASSIC_407_RING_ROAD_SPECS.items():
        base = place_nm[:-6]
        bs = f"{base}_buildsite"
        bsr = f"{base}_buildsite_real"
        req_stage = spec.get("req")
        open_lv = int(spec["open_level"])
        cnf_tuple = (_stage_chain_from(str(req_stage)),) if req_stage else None

        if bs in pre_obj_meta and cnf_tuple is not None:
            chain_patches.setdefault(bs, {})["set_requires_cnf"] = cnf_tuple

        if bsr in pre_obj_meta:
            bsr_raw_lv = int(pre_obj_meta[bsr].get("level", 1) or 1)
            rule_a_bsr_lv = open_lv if base == "transport_overpass" else min(bsr_raw_lv, open_lv)
            chain_patches.setdefault(bsr, {})["level"] = rule_a_bsr_lv
            if cnf_tuple is not None:
                chain_patches[bsr]["set_requires_cnf"] = cnf_tuple
        else:
            rule_a_bsr_lv = open_lv

        completed_stages: list[str] = []
        seen_st: set[str] = set()
        cur_st: str | None = (pre_obj_meta.get(bs) or {}).get("produce") or ""
        while cur_st and cur_st in pre_obj_meta and cur_st not in seen_st:
            seen_st.add(cur_st)
            completed_stages.append(cur_st)
            cur_st = pre_obj_meta[cur_st].get("produce") or ""
        for suf in ("stage1", "stage2", "stage3"):
            cand = f"{base}_{suf}"
            if cand in pre_obj_meta and cand not in seen_st:
                seen_st.add(cand)
                completed_stages.append(cand)
        if base in pre_obj_meta and base not in seen_st:
            seen_st.add(base)
            completed_stages.append(base)

        for st_nm in completed_stages:
            level_caps[st_nm] = rule_a_bsr_lv
            if cnf_tuple is not None and (pre_obj_meta[st_nm].get("reqs_626") or ()):
                chain_patches.setdefault(st_nm, {})["set_requires_cnf"] = cnf_tuple

    return chain_patches, level_caps


def _estimate_classic_landmark_coin_cost(meta: dict[str, Any], min_level: int = 1) -> int:
    """Compute a deterministic, balanced coin purchase price (`25k..500k`) for
    restored Room-0 event landmarks whose targets originally auto-spawned for
    free behind server-only `*_unlock` tokens."""
    sell_cost = meta.get("cost_sell_game") or 0
    if sell_cost > 0:
        est = sell_cost * 2
    else:
        lvl = max(int(meta.get("level") or 1), int(min_level))
        w = int(meta.get("width") or 1)
        h = int(meta.get("height") or 1)
        power = int(meta.get("power_produce") or 0)
        water = int(meta.get("water_produce") or 0)
        pop = int(meta.get("pop_cap") or 0)
        est = max(
            25_000,
            lvl * 2_500 + (w * h) * 1_500,
            power * 40,
            water * 40,
            pop * 15,
        )
    est = max(25_000, min(500_000, int(est)))
    return int(round(est / 5_000) * 5_000)


def _compute_classic_room0_unlock_and_decor_rewires(
    pre_obj_meta: dict[str, dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], set[str]]:
    """Convert unreachable Room-0 event-unlock (`*_unlock`), neutered
    `moutain_decor_base`, and population-unlock (`unlock_pop_*`) landmarks into
    clickable 4.07 `building_place` entries with balanced coin purchase cards.

    Preserves dynamic gameplay unlocks (`space_mission*_unlock`,
    `research_mission*_unlock`, `mining_unlock`) untouched.
    """
    rewires: dict[str, dict[str, Any]] = {}
    chain_patches: dict[str, dict[str, Any]] = {}
    target_buildsites: set[str] = set()

    def _is_room0_active(meta: dict[str, Any]) -> bool:
        if meta.get("level", 1) >= DISABLED_PLACE_LEVEL:
            return False
        rooms = meta.get("rooms") or ()
        return (not rooms) or (0 in rooms)

    def _is_static_event_unlock(tag: str) -> bool:
        return (
            tag.endswith("_unlock")
            and not tag.startswith("space_mission")
            and not tag.startswith("research_mission")
            and tag != "mining_unlock"
        )

    def _ensure_target_buyable(target_name: str, place_level: int) -> None:
        t_meta = pre_obj_meta.get(target_name)
        if not t_meta:
            return
        target_buildsites.add(target_name)
        patch = chain_patches.setdefault(target_name, {})
        desired_lvl = max(int(t_meta.get("level") or 1), int(place_level))
        if desired_lvl > int(t_meta.get("level") or 1):
            patch["level"] = desired_lvl
        if t_meta.get("cost_buy_game") is None and t_meta.get("cost_buy_real") is None:
            patch["cost_buy_game"] = _estimate_classic_landmark_coin_cost(t_meta, desired_lvl)
        t_reqs = tuple(dict.fromkeys((*t_meta.get("reqs", ()), *t_meta.get("reqs_626", ()))))
        if t_reqs and all(_is_static_event_unlock(r) for r in t_reqs):
            patch["clear_requires"] = True

    # 1. All Room-0 `auto_creatable_building_place` entries gated purely behind
    #    offline-unobtainable timed-event `*_unlock` tokens (77 unique landmarks).
    for place_name, pm in sorted(pre_obj_meta.items()):
        if pm.get("superclass") != "auto_creatable_building_place":
            continue
        if place_name in POST_407_DISABLED_MAP_PLACES or place_name in CLASSIC_407_MAP_PLACE_REWIRE:
            continue
        if not _is_room0_active(pm):
            continue
        targets = pm.get("targets") or ()
        if not targets:
            continue
        all_reqs = tuple(dict.fromkeys((*pm.get("reqs", ()), *pm.get("reqs_626", ()))))
        if not all_reqs or not all(_is_static_event_unlock(r) for r in all_reqs):
            continue
        target_name = targets[0]
        if target_name not in pre_obj_meta:
            continue

        spec: dict[str, Any] = {
            "superclass": "building_place",
            "level": 1,
            "targets": (target_name,),
            # Strip target/alias qtags (e.g. `desert_tear_moisture_collector`,
            # `control_department_ecological_center`) that originally lived on
            # hidden `auto_creatable_building_place` entries so unbuilt places
            # never prematurely trigger completed-building badges at Lv.1.
            "set_qtags": (place_name, "building_place"),
        }
        if place_name == "palace_atlanta_place":
            # Sits inside New Atlantis (`archons_villa_place` 28x24); gate on
            # `archons_villa_*` just like its 3 Atlantis siblings so it appears
            # cleanly once Atlantis construction starts with zero hitbox overlap.
            spec["set_requires_any"] = (
                "archons_villa_buildsite",
                "archons_villa_stage1",
                "archons_villa_stage2",
            )
        else:
            spec["clear_requires"] = True
        if place_name == "vip_jet_place":
            # `vip_jet` uses a 3D `.nqm` model without a 2D `vip_jet_v1.png`;
            # bind the place to its cached `vip_jet_parking_place_v1.png`.
            spec["image"] = "vip_jet_parking_place"

        rewires[place_name] = spec
        _ensure_target_buyable(target_name, int(pm.get("level") or 1))

    # 2. The 7 Room-0 classic landmarks neutered into passive `moutain_decor_base`.
    for place_name, target_name in sorted(CLASSIC_407_NEUTERED_DECOR_PLACES.items()):
        pm = pre_obj_meta.get(place_name)
        tm = pre_obj_meta.get(target_name)
        if not pm or not tm or not _is_room0_active(pm):
            continue
        rewires[place_name] = {
            "superclass": "building_place",
            "level": 1,
            "targets": (target_name,),
            "clear_requires": True,
            "set_qtags": (place_name, "building_place"),
        }
        _ensure_target_buyable(target_name, int(tm.get("level") or 1))

    # 3. Clear offline-unobtainable `*_unlock` on synthetic classic orphan targets
    #    (e.g., `shuttlecraft_unlock`, `ship_event_unlock`) and unblock Room-0
    #    `unlock_pop_*` megastructures (`congress_hall_diamond`, `drifting_islands`,
    #    `it_park_diamond`) while keeping their authentic level & coin/megabuck gates.
    for synth_spec in CLASSIC_407_SYNTHETIC_MAP_PLACES:
        for t_nm in synth_spec.get("targets") or ():
            tm = pre_obj_meta.get(str(t_nm))
            if not tm:
                continue
            t_reqs = tuple(dict.fromkeys((*tm.get("reqs", ()), *tm.get("reqs_626", ()))))
            if t_reqs and all(_is_static_event_unlock(r) for r in t_reqs):
                chain_patches.setdefault(str(t_nm), {})["clear_requires"] = True

    for obj_name, om in sorted(pre_obj_meta.items()):
        if not _is_room0_active(om):
            continue
        all_reqs = tuple(dict.fromkeys((*om.get("reqs", ()), *om.get("reqs_626", ()))))
        if all_reqs and all(r.startswith("unlock_pop_") for r in all_reqs):
            chain_patches.setdefault(obj_name, {})["clear_requires"] = True

    return rewires, chain_patches, target_buildsites


def _scan_adapted_room1_landmarks(bin_path: str | Path) -> dict[str, Any]:
    """Scan an adapted `abba\\x02` `city_items_2.bin` once for clickable places
    and active Room-1 fixed landmarks (`1 in rooms`, `0 not in rooms`, not disabled)
    so hierarchy adaptation can recover missing `auto_build_place_room_1`
    registrations and reject insufficient inputs."""
    p = Path(bin_path)
    if not p.is_file():
        raise ValueError(f"Missing city_items_bin_path: {p}")
    raw = p.read_bytes()
    if len(raw) < 12 or raw[:4] != b"abba":
        raise ValueError(f"{p} is not a valid abba v2 city_items_2.bin file")
    pool_start, offsets = _locate_string_table(raw)

    def _gs(idx: int) -> str:
        if idx < 0 or idx >= len(offsets):
            return ""
        s = pool_start + offsets[idx]
        e = raw.find(b"\x00", s)
        return raw[s : (s if e == -1 else e)].decode("utf-8", "replace")

    def _nested_strs(
        dict_pos: int, target_keys: tuple[int, ...], *, child_key: int | None = None
    ) -> list[str]:
        out_s: list[str] = []
        dtag = raw[dict_pos]
        if (dtag & 0x3F) != 0x00 or (dtag & 0xC0) == 0:
            return out_s
        dcnt, dpos = _read_count(raw, dict_pos + 1, dtag & 0xC0)
        for _ in range(dcnt):
            ck = struct.unpack_from("<H", raw, dpos)[0]
            dpos += 2
            if child_key is not None and ck == child_key:
                out_s.extend(_nested_strs(dpos, target_keys))
            elif child_key is None and ck in target_keys and raw[dpos] == 0x08:
                out_s.append(_gs(struct.unpack_from("<I", raw, dpos + 1)[0]))
            dpos = _skip_abba2_value(raw, dpos)
        return out_s

    def _nested_ints(dict_pos: int, target_key: int) -> list[int]:
        out_i: list[int] = []
        dtag = raw[dict_pos]
        if (dtag & 0x3F) != 0x00 or (dtag & 0xC0) == 0:
            return out_i
        dcnt, dpos = _read_count(raw, dict_pos + 1, dtag & 0xC0)
        for _ in range(dcnt):
            ck = struct.unpack_from("<H", raw, dpos)[0]
            dpos += 2
            if ck == target_key and raw[dpos] == 0x04:
                out_i.append(struct.unpack_from("<i", raw, dpos + 1)[0])
            dpos = _skip_abba2_value(raw, dpos)
        return out_i

    pos = 12 if raw[8:12] == b"\x00\x00\x00\x00" else 8
    rc, pos = _read_count(raw, pos + 1, raw[pos] & 0xC0)
    objs: dict[str, dict[str, Any]] = {}
    building_places: set[str] = set()
    clickable_places: set[str] = set()
    for _ in range(rc):
        rk = struct.unpack_from("<H", raw, pos)[0]
        pos += 2
        if rk != 60:
            pos = _skip_abba2_value(raw, pos)
            continue
        otag = raw[pos]
        if (otag & 0x3F) != 0x00 or (otag & 0xC0) == 0:
            pos = _skip_abba2_value(raw, pos)
            continue
        ocnt, pos = _read_count(raw, pos + 1, otag & 0xC0)
        tn = ""
        sc = ""
        lv = 1
        img = ""
        prod = ""
        tgts: list[str] = []
        hides: list[str] = []
        rooms: list[int] = []
        for _ in range(ocnt):
            fk = struct.unpack_from("<H", raw, pos)[0]
            pos += 2
            ft = raw[pos]
            if fk == 58 and ft == 0x08:
                tn = _gs(struct.unpack_from("<I", raw, pos + 1)[0])
                pos += 5
            elif fk == 59 and ft == 0x08:
                sc = _gs(struct.unpack_from("<I", raw, pos + 1)[0])
                pos += 5
            elif fk == 44 and ft == 0x08:
                img = _gs(struct.unpack_from("<I", raw, pos + 1)[0])
                pos += 5
            elif fk == 46 and ft == 0x04:
                lv = struct.unpack_from("<i", raw, pos + 1)[0]
                pos += 5
            elif fk == 69 and ft == 0x08:
                prod = _gs(struct.unpack_from("<I", raw, pos + 1)[0])
                pos += 5
            elif fk == 6 and (ft & 0x3F) == 0x00 and (ft & 0xC0) != 0:
                tgts.extend(_nested_strs(pos, (8,)))
                pos = _skip_abba2_value(raw, pos)
            elif fk == 753 and (ft & 0x3F) == 0x00 and (ft & 0xC0) != 0:
                hides.extend(_nested_strs(pos, (755,), child_key=754))
                pos = _skip_abba2_value(raw, pos)
            elif fk == 10070 and (ft & 0x3F) == 0x00 and (ft & 0xC0) != 0:
                rooms.extend(_nested_ints(pos, 10071))
                pos = _skip_abba2_value(raw, pos)
            else:
                pos = _skip_abba2_value(raw, pos)
        if not tn:
            continue
        objs[tn] = {
            "superclass": sc,
            "level": lv,
            "image": img,
            "produce": prod,
            "targets": tuple(tgts),
            "hides": tuple(hides),
            "rooms": tuple(rooms),
        }
        if lv < DISABLED_PLACE_LEVEL:
            if sc == "building_place":
                building_places.add(tn)
                clickable_places.add(tn)
            elif sc == "restart_event_building_place":
                clickable_places.add(tn)

    r1_places: dict[str, dict[str, Any]] = {}
    r1_backs: dict[str, str] = {}
    for tn, meta in sorted(objs.items()):
        rooms = meta["rooms"]
        if 1 not in rooms or 0 in rooms or DISABLED_PLACE_ROOM_ID in rooms:
            continue
        if meta["level"] >= DISABLED_PLACE_LEVEL:
            continue
        sc = meta["superclass"]
        if (
            sc in {"auto_creatable_building_place", "building_place", "restart_event_building_place"}
            or meta["targets"]
        ):
            r1_places[tn] = meta
            if tn.endswith("_place"):
                back_nm = f"{tn[:-6]}_back"
                b_meta = objs.get(back_nm)
                if (
                    b_meta is not None
                    and 1 in b_meta["rooms"]
                    and DISABLED_PLACE_ROOM_ID not in b_meta["rooms"]
                    and b_meta["level"] < DISABLED_PLACE_LEVEL
                ):
                    r1_backs[tn] = back_nm

    return {
        "objs": objs,
        "building_places": building_places,
        "clickable_places": clickable_places,
        "r1_places": r1_places,
        "r1_backs": r1_backs,
    }


def _scan_adapted_building_places(bin_path: str | Path) -> set[str]:
    """Return every active (`level < DISABLED_PLACE_LEVEL`) `building_place`
    type_name present in an adapted `abba\\x02` `city_items_2.bin`."""
    p = Path(bin_path)
    if not p.is_file():
        return set()
    raw = p.read_bytes()
    if len(raw) < 12 or raw[:4] != b"abba":
        return set()
    return set(_scan_adapted_room1_landmarks(p)["building_places"])


def adapt_city_items_for_407(
    src_path: str | Path,
    dst_path: str | Path,
    *,
    industrial_capacity_scale: int = INDUSTRIAL_CAPACITY_SCALE,
    railway_capacity_scale: int = RAILWAY_CAPACITY_SCALE,
    beltway_coins_limit_scale: int = BELTWAY_COINS_LIMIT_SCALE,
    signal_tower_coins_limit_scale: int = SIGNAL_TOWER_COINS_LIMIT_SCALE,
) -> dict[str, Any]:
    """Rewrite shifted rev-83782 object property IDs (top-level & nested) for 4.07.

    Also injects `key 10436 = 1` (AND-mode requirement/level gate) on
    `auto_creatable_building_place` and require-gated `building_place` objects
    so locked post-2018 event/endgame landmarks do not bypass `key 75`/`626`.
    """
    if industrial_capacity_scale < 1:
        raise ValueError(f"industrial_capacity_scale must be >= 1, got {industrial_capacity_scale}")
    if railway_capacity_scale < 1:
        raise ValueError(f"railway_capacity_scale must be >= 1, got {railway_capacity_scale}")
    if beltway_coins_limit_scale < 1:
        raise ValueError(f"beltway_coins_limit_scale must be >= 1, got {beltway_coins_limit_scale}")
    if signal_tower_coins_limit_scale < 1:
        raise ValueError(
            f"signal_tower_coins_limit_scale must be >= 1, got {signal_tower_coins_limit_scale}"
        )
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
    needed_pool_strs: set[str] = {
        "craft_materials",
        "building_place",
        "auto_creatable_building_place",
        "moutain_decor_base",
        "buildsite",
        "size_x",
        "drawing_mining_draft",
        "drawing_mining_simple",
        "drawing_mining_standard",
        *CLASSIC_MINING_CARGO,
        BELTWAY_TRANSPORT_TYPE,
        *CLASSIC_407_SUPERCLASS_REMAP.values(),
        *CLASSIC_407_COMPLEX_REWIRE_DISABLED_REQ_FALLBACKS.values(),
    }
    for _zid, stag in BELTWAY_ROOM0_ZONE_STATIONS:
        needed_pool_strs.add(stag)
    for _a, _b, rtag in BELTWAY_ROOM0_ROUTE_EDGES:
        needed_pool_strs.add(rtag)
    for spec in CLASSIC_407_MAP_PLACE_REWIRE.values():
        if "target" in spec:
            needed_pool_strs.add(str(spec["target"]))
        for t_nm in spec.get("targets", ()):
            needed_pool_strs.add(str(t_nm))
        if "superclass" in spec:
            needed_pool_strs.add(str(spec["superclass"]))
        if "image" in spec:
            needed_pool_strs.add(str(spec["image"]))
        for repl in spec.get("req_replace", {}).values():
            needed_pool_strs.add(str(repl))
    for synth in CLASSIC_407_SYNTHETIC_MAP_PLACES:
        needed_pool_strs.add(str(synth["type_name"]))
        if synth.get("image"):
            needed_pool_strs.add(str(synth["image"]))
        for t_nm in synth["targets"]:
            needed_pool_strs.add(str(t_nm))
    for dspec in CLASSIC_407_SYNTHETIC_MAP_DECORS:
        needed_pool_strs.add(str(dspec["type_name"]))
        needed_pool_strs.add(str(dspec["image"]))
    for cpatch in CLASSIC_407_ITEM_CHAIN_PATCHES.values():
        for str_field in ("produce", "transport_type", "railway_station_tag"):
            if str_field in cpatch and cpatch[str_field]:
                needed_pool_strs.add(str(cpatch[str_field]))
        for m_name, _m_qty in cpatch.get("materials", ()):
            needed_pool_strs.add(str(m_name))
    for hide_names in CLASSIC_407_DECOR_HIDE_REWIRE.values():
        needed_pool_strs.update(hide_names)
    for mat_map in CLASSIC_407_RAIL_MATERIAL_REWIRE.values():
        needed_pool_strs.update(mat_map.values())
    for mat_pairs in CLASSIC_407_CLASSIC_MATERIAL_OVERRIDES.values():
        for m_name, _m_qty in mat_pairs:
            needed_pool_strs.add(m_name)
    needed_pool_strs.update(CLASSIC_407_3RD_GEN_ART_OVERRIDES.values())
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
    full_pool_indexed = False

    def ensure_str_idx(s_val: str) -> int:
        nonlocal next_str_idx, full_pool_indexed
        existing = str_to_idx.get(s_val)
        if existing is not None:
            return existing
        # Build full string-table reverse index once on demand so dynamic
        # rewiring never pays O(N*M) repeated linear scans.
        if not full_pool_indexed:
            for pool_idx in range(len(offsets)):
                sv = get_str(pool_idx)
                if sv not in str_to_idx:
                    str_to_idx[sv] = pool_idx
            full_pool_indexed = True
            existing = str_to_idx.get(s_val)
            if existing is not None:
                return existing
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

    def _dict_values(dict_pos: int, key: int) -> Iterator[int]:
        tag = raw[dict_pos]
        if (tag & 0x3F) != 0 or not tag & 0xC0:
            return
        count, value_pos = _read_count(raw, dict_pos + 1, tag & 0xC0)
        for _ in range(count):
            field_key = struct.unpack_from("<H", raw, value_pos)[0]
            value_pos += 2
            if field_key == key:
                yield value_pos
            value_pos = _skip_abba2_value(raw, value_pos)

    def _cap_create_level(rule_set: int, level: int) -> None:
        positions = [rule_set]
        for key in (620, 621, 616, 617):
            positions = [value for parent in positions for value in _dict_values(parent, key)]
        for action in positions:
            if not any(name == "create" for _, name in _collect_nested_str_offs(action, (618,))):
                continue
            items = [action]
            for key in (619, 606, 610, 611):
                items = [value for parent in items for value in _dict_values(parent, key)]
            for item in items:
                if not any(name == "level" for _, name in _collect_nested_str_offs(item, (609,))):
                    continue
                for params in _dict_values(item, 612):
                    for param in _dict_values(params, 613):
                        if not any(name == "min_quantity" for _, name in _collect_nested_str_offs(param, (614,))):
                            continue
                        for offset, quantity in _collect_nested_str_offs(param, (615,)):
                            if quantity.startswith("-") and quantity[1:].isdigit() and int(quantity) < -level:
                                struct.pack_into("<I", raw, offset, ensure_str_idx(str(-level)))

    def _scale_warehouse_capacity_rules(
        rule_set: int,
        scale: int,
        resource_names: frozenset[str] = INDUSTRIAL_WAREHOUSE_CAPACITY_RESOURCES,
    ) -> int:
        scaled = 0
        positions = [rule_set]
        for key in (620, 621, 616, 617):
            positions = [value for parent in positions for value in _dict_values(parent, key)]
        for action in positions:
            if not any(
                name in ("create", "on_replace", "on_destroy")
                for _, name in _collect_nested_str_offs(action, (618,))
            ):
                continue
            items = [action]
            for key in (619, 606, 610, 611):
                items = [value for parent in items for value in _dict_values(parent, key)]
            for item in items:
                if not any(
                    name in resource_names
                    for _, name in _collect_nested_str_offs(item, (609,))
                ):
                    continue
                for params in _dict_values(item, 612):
                    for param in _dict_values(params, 613):
                        if not any(name == "min_quantity" for _, name in _collect_nested_str_offs(param, (614,))):
                            continue
                        for offset, quantity in _collect_nested_str_offs(param, (615,)):
                            stripped = quantity.strip()
                            sign = -1 if stripped.startswith("-") else 1
                            digits = stripped[1:] if stripped[:1] in "+-" else stripped
                            if digits.isdigit():
                                qty = sign * int(digits)
                                if qty != 0:
                                    struct.pack_into("<I", raw, offset, ensure_str_idx(str(qty * scale)))
                                    scaled += 1
        return scaled

    def _scale_resource_limits(limits_pos: int, scale: int) -> int:
        scaled = 0
        for item_pos in _dict_values(limits_pos, 11135):
            for prop_pos in _dict_values(item_pos, 11136):
                if not any(name == "limit" for _, name in _collect_nested_str_offs(prop_pos, (11137,))):
                    continue
                for offset, raw_val in _collect_nested_str_offs(prop_pos, (11138,)):
                    val = raw_val.strip()
                    if not val:
                        continue
                    try:
                        amount = float(val)
                    except ValueError:
                        continue
                    if not (0 < amount < float("inf")):
                        continue
                    new_amount = amount * scale
                    new_text = str(int(round(new_amount))) if new_amount.is_integer() else f"{new_amount:g}"
                    struct.pack_into("<I", raw, offset, ensure_str_idx(new_text))
                    scaled += 1
        return scaled

    def _collect_mat53_pairs(dict_pos: int) -> list[tuple[str, int]]:
        pairs: list[tuple[str, int]] = []
        dtag = raw[dict_pos]
        if (dtag & 0x3F) != 0x00 or (dtag & 0xC0) == 0:
            return pairs
        dcnt, dpos = _read_count(raw, dict_pos + 1, dtag & 0xC0)
        for _ in range(dcnt):
            ck = struct.unpack_from("<H", raw, dpos)[0]
            dpos += 2
            if ck == 52 and (raw[dpos] & 0x3F) == 0x00 and (raw[dpos] & 0xC0) != 0:
                ecnt, epos = _read_count(raw, dpos + 1, raw[dpos] & 0xC0)
                m_nm = ""
                m_q = 0
                for _ in range(ecnt):
                    ek = struct.unpack_from("<H", raw, epos)[0]
                    epos += 2
                    if ek == 50 and raw[epos] == 0x08:
                        m_nm = get_str(struct.unpack_from("<I", raw, epos + 1)[0])
                    elif ek == 51 and raw[epos] == 0x04:
                        m_q = struct.unpack_from("<i", raw, epos + 1)[0]
                    epos = _skip_abba2_value(raw, epos)
                if m_nm:
                    pairs.append((m_nm, m_q))
            dpos = _skip_abba2_value(raw, dpos)
        return pairs

    pos = 8
    root_tag = raw[pos]
    pos += 1
    root_cnt, pos = _read_count(raw, pos, root_tag & 0xC0)
    root_entries_start = pos

    # Pass 0: lightweight metadata pre-scan (`type_name -> dict` with level,
    # superclass, x, y, width, height, offset_x, offset_y, image) so synthetic
    # `building_place` injection auto-derives exact geometry from surviving
    # targets in `city_items_2.bin` and Block 3 early-preview checks know every
    # object before streaming the adapted output.
    pre_obj_meta: dict[str, dict[str, Any]] = {}
    stand_sites: dict[str, list[str]] = {}
    room1_warehouse_resources: list[str] = []
    shared_rule_owners: dict[int, list[str]] = {}
    already_shifted_407 = False
    scan_pos = root_entries_start
    for _ in range(root_cnt):
        rk = struct.unpack_from("<H", raw, scan_pos)[0]
        scan_pos += 2
        if rk in (500, GLOBAL_CONFIG_ROOT_KEY):
            scan_pos = _skip_abba2_value(raw, scan_pos)
            continue
        otag = raw[scan_pos]
        if (otag & 0x3F) != 0x00 or (otag & 0xC0) == 0:
            scan_pos = _skip_abba2_value(raw, scan_pos)
            continue
        ocnt, scan_pos = _read_count(raw, scan_pos + 1, otag & 0xC0)
        p_tn = ""
        p_sc = ""
        p_lv = 1
        p_x: int | None = None
        p_y: int | None = None
        p_w97: int | None = None
        p_w96: int | None = None
        p_h: int | None = None
        p_ox: int | None = None
        p_oy: int | None = None
        p_img = ""
        p_prod = ""
        p_sites: list[str] = []
        p_cost_game: int | None = None
        p_cost_real: int | None = None
        p_cost_sell: int | None = None
        p_power: int | None = None
        p_water95: int | None = None
        p_water96: int | None = None
        p_pop34: int | None = None
        p_targets: list[str] = []
        p_mats: list[str] = []
        p_rooms: list[int] = []
        p_reqs: list[str] = []
        p_reqs626: list[str] = []
        p_warehouse_resources: list[str] = []
        p_action_group = 0
        p_mining_res = ""
        p_contracts: list[str] = []
        p_contract_in: list[str] = []
        p_contract_out: list[str] = []
        p_has_wh_407_key = False
        for _ in range(ocnt):
            fk = struct.unpack_from("<H", raw, scan_pos)[0]
            scan_pos += 2
            ft = raw[scan_pos]
            if fk in (11151, 11152):
                p_has_wh_407_key = True
            if not already_shifted_407 and (
                fk in (71, BUILDING_PLACE_REQUIRE_MODE_KEY, 11134, 11457)
                or (fk == 81 and ft == 0x08)
                or (fk == 82 and ft == 0x01)
                or (fk == 72 and (ft & 0x3F) == 0x00 and (ft & 0xC0) != 0)
            ):
                already_shifted_407 = True
            if fk == 58 and ft == 0x08:
                p_tn = get_str(struct.unpack_from("<I", raw, scan_pos + 1)[0])
                scan_pos += 5
            elif fk == 59 and ft == 0x08:
                p_sc = get_str(struct.unpack_from("<I", raw, scan_pos + 1)[0])
                scan_pos += 5
            elif fk == 44 and ft == 0x08:
                p_img = get_str(struct.unpack_from("<I", raw, scan_pos + 1)[0])
                scan_pos += 5
            elif fk == 69 and ft == 0x08:
                p_prod = get_str(struct.unpack_from("<I", raw, scan_pos + 1)[0])
                scan_pos += 5
            elif fk == 11426:
                p_sites = [name for _, name in _collect_nested_str_offs(scan_pos, (11427,))]
                scan_pos = _skip_abba2_value(raw, scan_pos)
            elif fk == 17 and ft == 0x04:
                p_cost_game = struct.unpack_from("<i", raw, scan_pos + 1)[0]
                scan_pos += 5
            elif fk == 20 and ft == 0x04:
                p_cost_real = struct.unpack_from("<i", raw, scan_pos + 1)[0]
                scan_pos += 5
            elif fk == 54 and ft == 0x04:
                p_cost_sell = struct.unpack_from("<i", raw, scan_pos + 1)[0]
                scan_pos += 5
            elif fk == 68 and ft == 0x04:
                p_power = struct.unpack_from("<i", raw, scan_pos + 1)[0]
                scan_pos += 5
            elif fk == 95 and ft == 0x04:
                p_water95 = struct.unpack_from("<i", raw, scan_pos + 1)[0]
                scan_pos += 5
            elif fk == 96 and ft == 0x04:
                p_w96 = struct.unpack_from("<i", raw, scan_pos + 1)[0]
                p_water96 = p_w96
                scan_pos += 5
            elif fk == 34 and ft == 0x04:
                p_pop34 = struct.unpack_from("<i", raw, scan_pos + 1)[0]
                scan_pos += 5
            elif fk == 46 and ft == 0x04:
                p_lv = struct.unpack_from("<i", raw, scan_pos + 1)[0]
                scan_pos += 5
            elif fk == 65 and ft == 0x04:
                p_x = struct.unpack_from("<i", raw, scan_pos + 1)[0]
                scan_pos += 5
            elif fk == 66 and ft == 0x04:
                p_y = struct.unpack_from("<i", raw, scan_pos + 1)[0]
                scan_pos += 5
            elif fk == 97 and ft == 0x04:
                p_w97 = struct.unpack_from("<i", raw, scan_pos + 1)[0]
                scan_pos += 5
            elif fk == 43 and ft == 0x04:
                p_h = struct.unpack_from("<i", raw, scan_pos + 1)[0]
                scan_pos += 5
            elif fk == 11002 and ft == 0x04:
                p_ox = struct.unpack_from("<i", raw, scan_pos + 1)[0]
                scan_pos += 5
            elif fk == 11003 and ft == 0x04:
                p_oy = struct.unpack_from("<i", raw, scan_pos + 1)[0]
                scan_pos += 5
            elif fk == 6 and (ft & 0x3F) == 0x00 and (ft & 0xC0) != 0:
                p_targets.extend(s for _o, s in _collect_nested_str_offs(scan_pos, (8,)))
                scan_pos = _skip_abba2_value(raw, scan_pos)
            elif fk == 11 and (ft & 0x3F) == 0x00 and (ft & 0xC0) != 0:
                p_mats.extend(s for _o, s in _collect_nested_str_offs(scan_pos, (12,)))
                scan_pos = _skip_abba2_value(raw, scan_pos)
            elif fk == 53 and (ft & 0x3F) == 0x00 and (ft & 0xC0) != 0:
                p_mats.extend(s for _o, s in _collect_nested_str_offs(scan_pos, (50,), nested_child_key=52))
                scan_pos = _skip_abba2_value(raw, scan_pos)
            elif fk in (75, 76) and (ft & 0x3F) == 0x00 and (ft & 0xC0) != 0:
                p_reqs.extend(s for _o, s in _collect_nested_str_offs(scan_pos, (76, 77)))
                scan_pos = _skip_abba2_value(raw, scan_pos)
            elif fk == 626 and (ft & 0x3F) == 0x00 and (ft & 0xC0) != 0:
                p_reqs626.extend(s for _o, s in _collect_nested_str_offs(scan_pos, (629,), nested_child_key=627))
                scan_pos = _skip_abba2_value(raw, scan_pos)
            elif fk == 10070 and (ft & 0x3F) == 0x00 and (ft & 0xC0) != 0:
                p_rooms.extend(
                    struct.unpack_from("<i", raw, ro)[0]
                    for ro in _collect_nested_i32_offs(scan_pos, 10071)
                )
                scan_pos = _skip_abba2_value(raw, scan_pos)
            elif fk in (11133, 11143):
                p_warehouse_resources.extend(
                    name for _, name in _collect_nested_str_offs(scan_pos, (11134, 11144)) if name
                )
                scan_pos = _skip_abba2_value(raw, scan_pos)
            elif fk == 16 and (ft & 0x3F) == 0x00 and (ft & 0xC0) != 0:
                p_contracts.extend(s for _o, s in _collect_nested_str_offs(scan_pos, (15,)))
                scan_pos = _skip_abba2_value(raw, scan_pos)
            elif fk == 11120 and ft == 0x08:
                p_mining_res = get_str(struct.unpack_from("<I", raw, scan_pos + 1)[0])
                scan_pos += 5
            elif fk in (11278, 11288) and (ft & 0x3F) == 0x00 and (ft & 0xC0) != 0:
                child_k, str_k = (11279, 11280) if fk == 11278 else (11289, 11290)
                p_contract_in.extend(
                    s for _o, s in _collect_nested_str_offs(scan_pos, (str_k,), nested_child_key=child_k)
                )
                scan_pos = _skip_abba2_value(raw, scan_pos)
            elif fk in (11318, 11338) and (ft & 0x3F) == 0x00 and (ft & 0xC0) != 0:
                child_k, str_k = (11319, 11320) if fk == 11318 else (11339, 11340)
                p_contract_out.extend(
                    s for _o, s in _collect_nested_str_offs(scan_pos, (str_k,), nested_child_key=child_k)
                )
                scan_pos = _skip_abba2_value(raw, scan_pos)
            elif fk == 621 and ft == 0x04:
                p_action_group = struct.unpack_from("<i", raw, scan_pos + 1)[0]
                scan_pos += 5
            else:
                scan_pos = _skip_abba2_value(raw, scan_pos)
        if p_has_wh_407_key and p_sc in (
            "resource_warehouse_base", "train_station_terrain_base", "train_station_with_parts",
        ):
            already_shifted_407 = True
        if p_tn == "mining_resource_capacity":
            room1_warehouse_resources = list(dict.fromkeys(p_warehouse_resources))
        if p_tn:
            if p_sc == "locked_spacecraft_prototype_place" and p_sites:
                stand_sites[p_tn] = p_sites
            if p_action_group > 0:
                shared_rule_owners.setdefault(p_action_group, []).append(p_tn)
            pre_obj_meta[p_tn] = {
                "level": p_lv,
                "superclass": p_sc,
                "x": p_x,
                "y": p_y,
                "width": p_w97 if p_w97 is not None else p_w96,
                "height": p_h,
                "offset_x": p_ox,
                "offset_y": p_oy,
                "image": p_img,
                "produce": p_prod,
                "cost_buy_game": p_cost_game,
                "cost_buy_real": p_cost_real,
                "cost_sell_game": p_cost_sell,
                "power_produce": p_power,
                "water_produce": p_water96 if p_w97 is not None else p_water95,
                "pop_cap": p_pop34,
                "targets": tuple(p_targets),
                "materials": tuple(dict.fromkeys(p_mats)),
                "rooms": tuple(p_rooms),
                "reqs": tuple(dict.fromkeys(p_reqs)),
                "reqs_626": tuple(dict.fromkeys(p_reqs626)),
                "mining_resource": p_mining_res,
                "contracts": tuple(dict.fromkeys(p_contracts)),
                "contract_inputs": tuple(dict.fromkeys(p_contract_in)),
                "contract_outputs": tuple(dict.fromkeys(p_contract_out)),
            }

    for p_nm, p_ov in CLASSIC_407_CLASSIC_PRICING_OVERRIDES.items():
        pm = pre_obj_meta.get(p_nm)
        if pm is None:
            continue
        if "level" in p_ov:
            pm["level"] = p_ov["level"]
        if "cost_buy_game" in p_ov:
            pm["cost_buy_game"] = p_ov["cost_buy_game"]

    (
        dynamic_complex_rewires,
        global_req_replace,
        dynamic_chain_patches,
        dynamic_target_buildsites,
    ) = _compute_classic_endgame_complex_rewires(pre_obj_meta)
    # spacecraft_prototype_dlg looks up a part while it is still a buildsite.
    # Only the finished object may satisfy the factory's completion prerequisite.
    # The mission page follows the part's link_class back to the actual stand.
    spaceport_parts: dict[str, str] = {}
    part_stands: dict[str, str] = {}
    stand_parts: dict[str, list[str]] = {}
    mission_places: dict[str, str] = {}
    for stand, sites in stand_sites.items():
        parts = [global_req_replace.get(site, "") for site in sites]
        if not all(dynamic_chain_patches.get(f"{part}_buildsite", {}).get("produce") == part for part in parts):
            continue
        stand_parts[stand] = parts
        unlocked = "un" + stand
        image = pre_obj_meta.get(unlocked, {}).get("image", "")
        if image.endswith("_prototype_buildsite"):
            mission_places[image.removesuffix("_buildsite") + "_place"] = unlocked
        for part in parts:
            site = f"{part}_buildsite"
            spaceport_parts[part] = site
            part_stands[site] = part_stands[part] = stand
    for place in dynamic_complex_rewires:
        if place.endswith("_launch_pad_place"):
            mission_places[place.removesuffix("_launch_pad_place") + "_launching_pad_place"] = place
    (
        room1_rewires,
        room1_req_replace,
        room1_decor_hides,
        room1_disabled_places,
        room1_level_caps,
        room1_chain_patches,
        room1_target_buildsites,
    ) = _compute_classic_room1_rewires(pre_obj_meta)
    room1_level_rule_groups: dict[int, int] = {}
    for group, owners in shared_rule_owners.items():
        if not any(owner in room1_level_caps for owner in owners):
            continue
        if not all((pre_obj_meta.get(owner, {}).get("rooms") or ()) == (1,) for owner in owners):
            continue
        eff_owner_levels = [
            room1_level_caps.get(owner, int(pre_obj_meta.get(owner, {}).get("level", 1) or 1))
            for owner in owners
        ]
        if eff_owner_levels:
            room1_level_rule_groups[group] = max(eff_owner_levels)
    if room1_rewires:
        dynamic_complex_rewires.update(room1_rewires)
    if room1_req_replace:
        global_req_replace.update(room1_req_replace)
    for k_cp, v_cp in room1_chain_patches.items():
        existing_cp = dynamic_chain_patches.setdefault(k_cp, {})
        for f_k, f_v in v_cp.items():
            existing_cp.setdefault(f_k, f_v)
    dynamic_target_buildsites.update(room1_target_buildsites)
    (
        room0_unlock_rewires,
        room0_unlock_chain_patches,
        room0_unlock_target_buildsites,
    ) = _compute_classic_room0_unlock_and_decor_rewires(pre_obj_meta)
    for k_rw, v_rw in room0_unlock_rewires.items():
        dynamic_complex_rewires.setdefault(k_rw, v_rw)
    for k_cp, v_cp in room0_unlock_chain_patches.items():
        existing_cp = dynamic_chain_patches.setdefault(k_cp, {})
        for f_k, f_v in v_cp.items():
            existing_cp.setdefault(f_k, f_v)
    dynamic_target_buildsites.update(room0_unlock_target_buildsites)
    ring_chain_patches, ring_level_caps = _compute_classic_ring_road_chain_patches(pre_obj_meta)
    for k_cp, v_cp in ring_chain_patches.items():
        existing_cp = dynamic_chain_patches.setdefault(k_cp, {})
        for f_k, f_v in v_cp.items():
            existing_cp.setdefault(f_k, f_v)
    effective_level_caps: dict[str, int] = {
        **ring_level_caps,
        **room1_level_caps,
    }
    effective_disabled_places = POST_407_DISABLED_MAP_PLACES | room1_disabled_places
    effective_decor_hides: dict[str, tuple[str, ...]] = {
        **room1_decor_hides,
        **CLASSIC_407_DECOR_HIDE_REWIRE,
    }
    effective_target_buildsites = CLASSIC_407_PLACE_TARGET_BUILDSITES | dynamic_target_buildsites
    effective_top_key_map = (
        {k_id: v_id for k_id, v_id in REV83782_TO_407_TOP_KEY_MAP.items() if k_id >= 1000}
        if already_shifted_407
        else REV83782_TO_407_TOP_KEY_MAP
    )
    effective_nested_key_spec = (
        {k_id: spec for k_id, spec in REV83782_TO_407_NESTED_KEY_SPEC.items() if k_id >= 1000}
        if already_shifted_407
        else REV83782_TO_407_NESTED_KEY_SPEC
    )

    body = bytearray()
    rk500_raw_span: tuple[int, int] | None = None
    rk500_body_span: tuple[int, int] | None = None
    objects_scanned = 0
    keys_remapped = 0
    nested_keys_remapped = 0
    transport_config_keys_remapped = 0
    rooms_coordinates_keys_remapped = 0
    city_hall_config_keys_remapped = 0
    unique_collections_keys_remapped = 0
    uber_telecom_config_keys_remapped = 0
    spaceport_config_keys_remapped = 0
    spacecraft_prototype_links_rewired = 0
    received_gift_config_injected = 0
    beltway_transport_config_injected = 0
    military_orders_config_injected = 0
    shipping_resources_config_injected = 0
    beltway_hubs_remapped = 0
    beltway_back_places_patched = 0
    require_mode_injected = 0
    warehouse_material_actions_restored = 0
    unsupported_shop_hidden = 0
    classic_shop_restored = 0
    contract_companion_shop_restored = 0
    contract_companion_host_menus_patched = 0
    classic_map_places_rewired = 0
    endgame_complex_places_rewired = 0
    global_reqs_rewired = 0
    classic_superclasses_remapped = 0
    earth_overlay_contracts_patched = 0
    classic_decor_hides_rewired = 0
    post_407_places_disabled = 0
    classic_rail_materials_restored = 0
    classic_materials_2018_restored = 0
    classic_pricing_2018_restored = 0
    classic_3rd_gen_art_unified = 0
    compat_house_leisure_patched = 0
    classic_item_chains_patched = 0
    synthetic_map_places_injected = 0
    synthetic_map_decors_injected = 0
    early_preview_places_lowered = 0
    early_preview_decors_lowered = 0
    industrial_station_limits_scaled = 0
    industrial_warehouse_rules_scaled = 0
    railway_station_limits_scaled = 0
    railway_terminal_rules_scaled = 0
    beltway_coins_limits_scaled = 0
    signal_tower_coins_limits_scaled = 0
    remapped_by_id: dict[int, int] = {}
    remapped_nested: dict[str, int] = {}
    remapped_transport: dict[str, int] = {}
    remapped_rooms_coordinates: dict[str, int] = {}
    remapped_city_hall: dict[str, int] = {}
    remapped_collections: dict[str, int] = {}
    remapped_uber_telecom: dict[str, int] = {}
    remapped_spaceport: dict[str, int] = {}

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
            rk500_body_start = len(body)
            body += raw[entry_start:pos]
            rk500_body_span = (rk500_body_start, len(body))
            continue
        if root_key == 620 and (
            room1_level_rule_groups
            or (
                (industrial_capacity_scale != 1 or railway_capacity_scale != 1)
                and not already_shifted_407
            )
        ):
            for group, rule in enumerate(
                (rule for table in _dict_values(pos, 621) for rule in _dict_values(table, 620)), start=1,
            ):
                if group in room1_level_rule_groups:
                    _cap_create_level(rule, room1_level_rule_groups[group])
                if not already_shifted_407:
                    if industrial_capacity_scale != 1:
                        industrial_warehouse_rules_scaled += _scale_warehouse_capacity_rules(
                            rule, industrial_capacity_scale, INDUSTRIAL_WAREHOUSE_CAPACITY_RESOURCES
                        )
                    if railway_capacity_scale != 1:
                        railway_terminal_rules_scaled += _scale_warehouse_capacity_rules(
                            rule, railway_capacity_scale, RAILWAY_TERMINAL_CAPACITY_RESOURCES
                        )
        if root_key == GLOBAL_CONFIG_ROOT_KEY:
            gc_val_start = pos
            pos, n_tc, n_uc, n_ut, n_sp, n_rc, n_ch = _remap_global_config_sections(
                raw,
                pos,
                remapped_transport,
                remapped_collections,
                remapped_uber_telecom,
                remapped_spaceport,
                remapped_rooms_coordinates,
                remapped_city_hall,
            )
            transport_config_keys_remapped += n_tc
            rooms_coordinates_keys_remapped += n_rc
            city_hall_config_keys_remapped += n_ch
            unique_collections_keys_remapped += n_uc
            uber_telecom_config_keys_remapped += n_ut
            spaceport_config_keys_remapped += n_sp
            # 0x015b0d28 reads the parts. The mission rewards dialog separately
            # resolves each unlocked place by exact name, not by quest tag.
            for path, replacements in (
                ((11440, 11441, 11447, 11448), spaceport_parts),
                ((11425, 11426, 11428, 11429), mission_places),
                ((11425, 11426, 11430, 11431), mission_places),
            ):
                if replacements:
                    positions = [gc_val_start]
                    for key in (GLOBAL_CONFIG_SOCNET_KEY, GLOBAL_CONFIG_ENV_KEY, 11421, *path[:-1]):
                        positions = [value for parent in positions for value in _dict_values(parent, key)]
                    for container in positions:
                        for offset, name in _collect_nested_str_offs(container, (path[-1],)):
                            if name in replacements:
                                struct.pack_into("<I", raw, offset, ensure_str_idx(replacements[name]))
            gc_bytes, n_gc, n_bw, n_mo, n_sr = _inject_global_config_additions(
                raw,
                gc_val_start,
                pos,
                get_str=get_str,
                ensure_str_idx=ensure_str_idx,
            )
            received_gift_config_injected += n_gc
            beltway_transport_config_injected += n_bw
            military_orders_config_injected += n_mo
            shipping_resources_config_injected += n_sr
            body += struct.pack("<H", root_key)
            body += gc_bytes
            continue
        obj_tag = raw[pos]
        pos += 1
        if (obj_tag & 0x3F) != 0x00 or (obj_tag & 0xC0) == 0:
            pos = _skip_abba2_value(raw, pos - 1)
            body += raw[entry_start:pos]
            continue
        obj_cnt, pos = _read_count(raw, pos, obj_tag & 0xC0)
        fields_start = pos
        objects_scanned += 1

        type_name = ""
        superclass = ""
        transport_type = ""
        superclass_val_off: int | None = None
        base_superclass_val_off: int | None = None
        base_superclass_str = ""
        expand_zone_str = ""
        produce_val_off: int | None = None
        produce_str = ""
        obj_oid: int | None = None
        has_requires = False
        has_require_mode = False
        require_mode_val_off: int | None = None
        is_fixed_on_map = False
        shop_avail_val_off: int | None = None
        shop_vis_val_off: int | None = None
        shop_action_override_val_off: int | None = None
        shop_dept_val_off: int | None = None
        shop_dept_str = ""
        shop_subcat_val_off: int | None = None
        shop_subcat_str = ""
        sub_shop_dept_str = ""
        sub_shop_10050_span: tuple[int, int, int, int] | None = None
        sub_shop_10050_names: set[str] = set()
        cost_real_kv_span: tuple[int, int] | None = None
        removed_key_count = 0
        img_val_off: int | None = None
        img_str = ""
        progress_val_off: int | None = None
        progress_str = ""
        spacecraft_name_val_off: int | None = None
        spacecraft_name_str = ""
        linked_proto_str = ""
        link_class_off: int | None = None
        i32_val_offs: dict[int, int] = {}
        creates_val_span: tuple[int, int] | None = None
        contracts16_val_span: tuple[int, int] | None = None
        contracts16_strs: list[str] = []
        req75_val_span: tuple[int, int] | None = None
        req75_sub_cnt = 0
        req626_val_span: tuple[int, int] | None = None
        req626_sub_cnt = 0
        req626_cur_strs: list[str] = []
        spawn_target_offs: list[tuple[int, str]] = []
        req_str_offs: list[tuple[int, str]] = []
        hide753_val_span: tuple[int, int] | None = None
        hide_str_offs: list[tuple[int, str]] = []
        mat_str_offs: list[tuple[int, str]] = []
        mat11_val_span: tuple[int, int] | None = None
        mat11_strs: list[str] = []
        mat53_val_span: tuple[int, int] | None = None
        mat53_pairs: list[tuple[str, int]] = []
        room_id_offs: list[int] = []
        beltway_key_locs: list[tuple[int, int, int]] = []
        signal_tower_limit_val_off: int | None = None
        railway_cap_val_offs: dict[int, int] = {}
        qtags_val_span: tuple[int, int] | None = None
        qtags_str_offs: list[tuple[int, str]] = []
        qtags_strs: list[str] = []
        present_407_keys: set[int] = set()
        railway_fields: dict[int, tuple[int, int]] = {}
        mining_resource_fields: dict[int, tuple[int, int]] = {}
        mining_bonus_fields: list[int] = []
        petroleum_fields: dict[int, tuple[int, int]] = {}
        airport_transport_fields: dict[int, tuple[int, int]] = {}

        for _ in range(obj_cnt):
            k_off = pos
            k = struct.unpack_from("<H", raw, k_off)[0]
            pos += 2
            vtag = raw[pos]
            new_k = effective_top_key_map.get(k)
            eff_k = new_k if new_k is not None else k
            present_407_keys.add(eff_k)
            if k in RAIL_FIELD_KEYS:
                railway_fields[k] = (k_off, _skip_abba2_value(raw, pos))
            if k in MINING_RESOURCE_FIELD_KEYS or k in {11159, 11152, 11169}:
                mining_resource_fields[k] = (k_off, _skip_abba2_value(raw, pos))
            if k == 11160 and vtag & 0x3F == 0 and vtag & 0xC0:
                mining_bonus_fields.append(k_off)
            if k in PETROLEUM_FIELD_KEYS:
                petroleum_fields[k] = (k_off, _skip_abba2_value(raw, pos))
            if k in AIRPORT_TRANSPORT_CONTRACT_FIELD_KEYS:
                airport_transport_fields[k] = (k_off, _skip_abba2_value(raw, pos))
            if k in (
                BELTWAY_COINS_LIMIT_REV83782_KEY,
                BELTWAY_STATION_TAG_REV83782_KEY,
                BELTWAY_COINS_LIMIT_407_KEY,
            ):
                beltway_key_locs.append((k_off, k, vtag))
            if k == SIGNAL_TOWER_COINS_LIMIT_REV83782_KEY and vtag == 0x04:
                signal_tower_limit_val_off = pos + 1
            if k in (RAILWAY_COINS_CAPACITY_KEY, RAILWAY_PASSENGER_CAPACITY_KEY) and vtag == 0x04:
                railway_cap_val_offs[k] = pos + 1

            if k == 58 and vtag == 0x08:
                type_name = get_str(struct.unpack_from("<I", raw, pos + 1)[0])
            elif k == 59 and vtag == 0x08:
                superclass_val_off = pos + 1
                superclass = get_str(struct.unpack_from("<I", raw, pos + 1)[0])
            elif k == 10101 and vtag == 0x08:
                transport_type = get_str(struct.unpack_from("<I", raw, pos + 1)[0])
            elif eff_k == 87 and vtag == 0x08:
                base_superclass_val_off = pos + 1
                base_superclass_str = get_str(struct.unpack_from("<I", raw, pos + 1)[0])
            elif k == 40 and vtag == 0x08:
                expand_zone_str = get_str(struct.unpack_from("<I", raw, pos + 1)[0])
            elif k == 61 and vtag == 0x04:
                obj_oid = struct.unpack_from("<i", raw, pos + 1)[0]
            elif k == 69 and vtag == 0x08:
                produce_val_off = pos + 1
                produce_str = get_str(struct.unpack_from("<I", raw, pos + 1)[0])
            elif k == 42 and vtag == 0x01 and raw[pos + 1] != 0:
                is_fixed_on_map = True
            elif k == 44 and vtag == 0x08:
                img_val_off = pos + 1
                img_str = get_str(struct.unpack_from("<I", raw, pos + 1)[0])
            elif eff_k == 113 and vtag == 0x08:
                progress_val_off = pos + 1
                progress_str = get_str(struct.unpack_from("<I", raw, pos + 1)[0])
            elif eff_k == 11457 and vtag == 0x08:
                spacecraft_name_val_off = pos + 1
                spacecraft_name_str = get_str(struct.unpack_from("<I", raw, pos + 1)[0])
            elif k == 10551 and vtag == 0x08:
                linked_proto_str = get_str(struct.unpack_from("<I", raw, pos + 1)[0])
            elif k == 680 and vtag == 0x08:
                link_class_off = pos + 1
            elif k in (81, 82) and vtag == 0x08:
                shop_dept_val_off = pos + 1
                shop_dept_str = get_str(struct.unpack_from("<I", raw, pos + 1)[0])
            elif k in (82, 83) and vtag == 0x01:
                shop_avail_val_off = pos + 1
            elif k == SHOP_VISIBLE_407_KEY and vtag == 0x01:
                shop_vis_val_off = pos + 1
            elif eff_k == SHOP_ACTION_OVERRIDE_407_KEY and vtag == 0x01:
                shop_action_override_val_off = pos + 1
            elif eff_k == SHOP_SUBCATEGORY_407_KEY and vtag == 0x08:
                shop_subcat_val_off = pos + 1
                shop_subcat_str = get_str(struct.unpack_from("<I", raw, pos + 1)[0])
            elif eff_k == SUB_SHOP_DEPT_407_KEY and vtag == 0x08:
                sub_shop_dept_str = get_str(struct.unpack_from("<I", raw, pos + 1)[0])
            elif k == SUB_SHOP_ITEMS_407_KEY and (vtag & 0x3F) == 0x00 and (vtag & 0xC0) != 0:
                s_cnt, s_entries_start = _read_count(raw, pos + 1, vtag & 0xC0)
                s_end = _skip_abba2_value(raw, pos)
                sub_shop_10050_span = (pos, s_entries_start, s_end, s_cnt)
                sub_shop_10050_names.update(
                    nm for _o, nm in _collect_nested_str_offs(pos, (10052,), nested_child_key=10051)
                )
            elif eff_k in (17, 20, 24, 31, 43, 46, 65, 66, 96, 121) and vtag == 0x04:
                i32_val_offs[eff_k] = pos + 1
                if eff_k == 20:
                    cost_real_kv_span = (k_off, pos + 5)
            elif k == 6 and (vtag & 0x3F) == 0x00 and (vtag & 0xC0) != 0:
                creates_val_span = (pos, _skip_abba2_value(raw, pos))
                spawn_target_offs.extend(_collect_nested_str_offs(pos, (8,)))
            elif k == 11 and (vtag & 0x3F) == 0x00 and (vtag & 0xC0) != 0:
                mat11_val_span = (pos, _skip_abba2_value(raw, pos))
                m11_offs = _collect_nested_str_offs(pos, (12,))
                mat_str_offs.extend(m11_offs)
                mat11_strs = [s for _o, s in m11_offs]
            elif k == 16 and (vtag & 0x3F) == 0x00 and (vtag & 0xC0) != 0:
                contracts16_val_span = (pos, _skip_abba2_value(raw, pos))
                contracts16_strs = [s for _o, s in _collect_nested_str_offs(pos, (15,))]
            elif k == 53 and (vtag & 0x3F) == 0x00 and (vtag & 0xC0) != 0:
                mat53_val_span = (pos, _skip_abba2_value(raw, pos))
                mat_str_offs.extend(_collect_nested_str_offs(pos, (50,), nested_child_key=52))
                mat53_pairs = _collect_mat53_pairs(pos)
            elif k in (75, 76) and (vtag & 0x3F) == 0x00 and (vtag & 0xC0) != 0:
                req75_val_span = (pos, _skip_abba2_value(raw, pos))
                sub_cnt, _ = _read_count(raw, pos + 1, vtag & 0xC0)
                req75_sub_cnt = sub_cnt
                if sub_cnt > 0:
                    has_requires = True
                    req_str_offs.extend(_collect_nested_str_offs(pos, (76, 77)))
            elif k == 626 and (vtag & 0x3F) == 0x00 and (vtag & 0xC0) != 0:
                req626_val_span = (pos, _skip_abba2_value(raw, pos))
                sub_cnt, _ = _read_count(raw, pos + 1, vtag & 0xC0)
                req626_sub_cnt = sub_cnt
                if sub_cnt > 0:
                    has_requires = True
                    r626_offs = _collect_nested_str_offs(pos, (629,), nested_child_key=627)
                    req_str_offs.extend(r626_offs)
                    req626_cur_strs = [s for _o, s in r626_offs]
            elif k == 753 and (vtag & 0x3F) == 0x00 and (vtag & 0xC0) != 0:
                hide753_val_span = (pos, _skip_abba2_value(raw, pos))
                hide_str_offs.extend(_collect_nested_str_offs(pos, (755,), nested_child_key=754))
            elif k == 10070 and (vtag & 0x3F) == 0x00 and (vtag & 0xC0) != 0:
                room_id_offs.extend(_collect_nested_i32_offs(pos, 10071))
            elif (eff_k == 72 or (k == 72 and qtags_val_span is None)) and (vtag & 0x3F) == 0x00 and (vtag & 0xC0) != 0:
                qtags_val_start = pos
                qtags_str_offs = _collect_nested_str_offs(pos, (73, 74))
                qtags_strs = [s for _o, s in qtags_str_offs]
                qtags_val_span = (qtags_val_start, _skip_abba2_value(raw, pos))
            elif k == BUILDING_PLACE_REQUIRE_MODE_KEY:
                has_require_mode = True
                if vtag == 0x04:
                    require_mode_val_off = pos + 1

            if new_k is not None:
                struct.pack_into("<H", raw, k_off, new_k)
                keys_remapped += 1
                remapped_by_id[k] = remapped_by_id.get(k, 0) + 1
            nested_spec = effective_nested_key_spec.get(k)
            subtree_spec = REV83782_TO_407_SUBTREE_KEY_SPEC.get(k)
            if nested_spec is not None:
                pos, n_sub = _remap_nested_dict_keys(raw, pos, nested_spec, remapped_nested)
                nested_keys_remapped += n_sub
            elif subtree_spec is not None:
                pos, n_sub = _remap_abba2_subtree_keys(raw, pos, subtree_spec, remapped_nested)
                nested_keys_remapped += n_sub
            else:
                pos = _skip_abba2_value(raw, pos)

        span_replacements: list[tuple[int, int, bytes]] = []
        extra_kvs: list[bytes] = []
        if type_name == "train_transport13" and 86 not in present_407_keys:
            # 4.07 needs a nonzero stage_length when upgrading a train in service.
            # Use the same six-hour duration as its predecessor, train_transport5.
            extra_kvs.append(struct.pack("<HBi", 86, 0x04, 21_600_000))
        if (
            type_name in INDUSTRIAL_PORT_CARGO_SHIPS_LIMIT_407
            and INDUSTRIAL_PORT_SHIPS_LIMIT_KEY_407 not in present_407_keys
        ):
            extra_kvs.append(
                struct.pack(
                    "<HBi",
                    INDUSTRIAL_PORT_SHIPS_LIMIT_KEY_407,
                    0x04,
                    INDUSTRIAL_PORT_CARGO_SHIPS_LIMIT_407[type_name],
                )
            )
            present_407_keys.add(INDUSTRIAL_PORT_SHIPS_LIMIT_KEY_407)
        if type_name in INDUSTRIAL_SHIP_TYPES_407:
            if INDUSTRIAL_SHIP_DIRTY_LENGTH_KEY_407 not in present_407_keys:
                extra_kvs.append(
                    struct.pack(
                        "<HBBq",
                        INDUSTRIAL_SHIP_DIRTY_LENGTH_KEY_407,
                        0x49,
                        8,
                        INDUSTRIAL_SHIP_DIRTY_LENGTH_MS_407,
                    )
                )
                present_407_keys.add(INDUSTRIAL_SHIP_DIRTY_LENGTH_KEY_407)
            if INDUSTRIAL_SHIP_TYPE_KEY_407 not in present_407_keys:
                extra_kvs.append(
                    struct.pack(
                        "<HBI",
                        INDUSTRIAL_SHIP_TYPE_KEY_407,
                        0x08,
                        ensure_str_idx(INDUSTRIAL_SHIP_CATEGORY_407),
                    )
                )
                present_407_keys.add(INDUSTRIAL_SHIP_TYPE_KEY_407)
        storage = mining_resource_fields.get(11131)
        if superclass == "city_object_base" and (
            (
                type_name.endswith("_res")
                and storage is not None and raw[storage[0] + 2] == 0x08
                and get_str(struct.unpack_from("<I", raw, storage[0] + 3)[0])
                in {"mining_resource_capacity", "transported_resource_capacity"}
            )
            or type_name in PETROLEUM_RESOURCE_TYPES_407
        ):
            # sqc_room_resource_info reads the prices and warehouse/capacity links at 11139..11142 & 11161.
            for source_key, target_key in MINING_RESOURCE_FIELDS_407.items():
                source = mining_resource_fields.get(source_key)
                if source is not None and target_key not in mining_resource_fields:
                    struct.pack_into("<H", raw, source[0], target_key)
                    keys_remapped += 1
                    remapped_by_id[source_key] = remapped_by_id.get(source_key, 0) + 1
        if superclass == "petroleum_storage_base" or type_name == "additional_petroleum_storage":
            for source_key, target_key in PETROLEUM_STORAGE_FIELDS_407.items():
                source = petroleum_fields.get(source_key)
                if source is not None and target_key not in petroleum_fields:
                    struct.pack_into("<H", raw, source[0], target_key)
                    keys_remapped += 1
                    remapped_by_id[source_key] = remapped_by_id.get(source_key, 0) + 1
                    _, remapped = _remap_abba2_subtree_keys(
                        raw, source[0] + 2, PETROLEUM_STORAGE_SUBTREE_407, remapped_nested
                    )
                    nested_keys_remapped += remapped
        if type_name == "petroleum_res" and superclass == "city_object_base":
            for source_key, target_key in PETROLEUM_RESOURCE_SOURCES_407.items():
                source = petroleum_fields.get(source_key)
                if source is not None and target_key not in petroleum_fields:
                    struct.pack_into("<H", raw, source[0], target_key)
                    keys_remapped += 1
                    remapped_by_id[source_key] = remapped_by_id.get(source_key, 0) + 1
                    _, remapped = _remap_abba2_subtree_keys(
                        raw, source[0] + 2, PETROLEUM_RESOURCE_SOURCES_SUBTREE_407, remapped_nested
                    )
                    nested_keys_remapped += remapped
        if petroleum_class_map := PETROLEUM_CLASS_FIELDS_407.get(superclass):
            for source_key, target_key in petroleum_class_map.items():
                source = petroleum_fields.get(source_key)
                if source is not None and target_key not in petroleum_fields:
                    struct.pack_into("<H", raw, source[0], target_key)
                    keys_remapped += 1
                    remapped_by_id[source_key] = remapped_by_id.get(source_key, 0) + 1
        if superclass == "transportation_contract_base":
            for source_key, target_key in AIRPORT_TRANSPORT_CONTRACT_FIELDS_407.items():
                source = airport_transport_fields.get(source_key)
                if source is not None and target_key not in airport_transport_fields:
                    struct.pack_into("<H", raw, source[0], target_key)
                    keys_remapped += 1
                    remapped_by_id[source_key] = remapped_by_id.get(source_key, 0) + 1
                    if source_key == 11194:
                        _, remapped = _remap_abba2_subtree_keys(
                            raw, source[0] + 2, AIRPORT_TRANSPORT_CONTRACT_SUBTREE_407, remapped_nested
                        )
                        nested_keys_remapped += remapped
        if type_name in ROOM1_WAREHOUSE_TYPES and room1_warehouse_resources:
            # 4.07's resource_warehouse_base reads the capacity key and item list
            # from the warehouse itself. rev-83782 keeps the list on the capacity item.
            if 11151 not in mining_resource_fields:
                extra_kvs.append(struct.pack("<HBI", 11151, 0x08, ensure_str_idx("mining_resource_capacity")))
            if 11152 not in mining_resource_fields:
                extra_kvs.append(struct.pack("<H", 11152) + _encode_abba2_dict([
                    (11152, struct.pack("<BI", 0x08, ensure_str_idx(name)))
                    for name in room1_warehouse_resources
                ]))
        if transport_type == "mining_trains" and superclass in {
            "train_station_terrain_base", "train_station_with_parts",
        }:
            # Warehouse info readers at 0x0144bec0 and 0x0144cae0 use these keys.
            for source_key, target_key in MINING_WAREHOUSE_FIELDS_407.items():
                source = mining_resource_fields.get(source_key)
                if source is None or target_key in mining_resource_fields:
                    continue
                struct.pack_into("<H", raw, source[0], target_key)
                keys_remapped += 1
                remapped_by_id[source_key] = remapped_by_id.get(source_key, 0) + 1
                if source_key == 11142:
                    value = source[0] + 2
                    existing = _collect_nested_str_offs(value, (11142,))
                    entries = dict.fromkeys((*CLASSIC_MINING_CARGO, *(name for _, name in existing)))
                    entries = {name: str_to_idx[name] for name in entries if name in str_to_idx}
                    span_replacements.append((
                        value, source[1], _encode_abba2_dict([
                            (11152, struct.pack("<BI", 0x08, idx)) for idx in entries.values()
                        ]),
                    ))
        route_fields = RAIL_ROUTE_FIELDS_407.get(superclass, {})
        if transport_type == "mining_trains" and superclass == "train_station_x_buildsite_base":
            for offset in mining_bonus_fields:
                struct.pack_into("<H", raw, offset, 11170)
                keys_remapped += 1
                remapped_by_id[11160] = remapped_by_id.get(11160, 0) + 1
                _, remapped = _remap_abba2_subtree_keys(
                    raw, offset + 2, {11161: 11171, 11162: 11172, 11163: 11173}, remapped_nested
                )
                nested_keys_remapped += remapped
        if transport_type in {"train", "mining_trains"} or superclass == "productivity_station_base":
            for source_key, target_key in route_fields.items():
                source = railway_fields.get(source_key)
                if source is None or target_key in railway_fields:
                    continue
                struct.pack_into("<H", raw, source[0], target_key)
                keys_remapped += 1
                remapped_by_id[source_key] = remapped_by_id.get(source_key, 0) + 1
                nested_keys = RAIL_ROUTE_SUBTREES_407.get(source_key)
                if nested_keys:
                    _, remapped = _remap_abba2_subtree_keys(
                        raw, source[0] + 2, {key: key + 10 for key in nested_keys}, remapped_nested
                    )
                    nested_keys_remapped += remapped
                if (
                    industrial_capacity_scale != 1
                    and source_key == 11124
                    and (transport_type == "mining_trains" or superclass == "productivity_station_base")
                ):
                    industrial_station_limits_scaled += _scale_resource_limits(
                        source[0] + 2, industrial_capacity_scale
                    )
                elif (
                    railway_capacity_scale != 1
                    and source_key == 11124
                    and superclass == "train_station_x_buildsite_base"
                    and transport_type == "train"
                ):
                    railway_station_limits_scaled += _scale_resource_limits(
                        source[0] + 2, railway_capacity_scale
                    )
                    for cap_off in railway_cap_val_offs.values():
                        old_cap = struct.unpack_from("<i", raw, cap_off)[0]
                        if old_cap > 0:
                            struct.pack_into("<i", raw, cap_off, old_cap * railway_capacity_scale)
                            railway_station_limits_scaled += 1
        if superclass in {
            "train_station_terrain_base", "train_station_global_terrain_base", "train_station_with_parts",
        } or (superclass == "train_station_x_buildsite_base" and transport_type in {"train", "mining_trains"}):
            for source_key, target_key in RAIL_STATION_STRING_KEYS_407.items():
                source = railway_fields.get(source_key)
                target = railway_fields.get(target_key)
                if source is None or raw[source[0] + 2] != 0x08:
                    continue
                if target is not None and raw[target[0] + 2] == 0x08:
                    continue
                field = struct.pack("<H", target_key) + raw[source[0] + 2 : source[1]]
                if target is None:
                    extra_kvs.append(field)
                else:
                    span_replacements.append((*target, field))
        remapped_sc = CLASSIC_407_SUPERCLASS_REMAP.get(superclass)
        if remapped_sc is not None:
            old_sc = superclass
            new_sc_idx = ensure_str_idx(remapped_sc)
            sc_changed = False
            if superclass_val_off is not None and superclass != remapped_sc:
                struct.pack_into("<I", raw, superclass_val_off, new_sc_idx)
                superclass = remapped_sc
                sc_changed = True
            if base_superclass_val_off is not None and base_superclass_str == old_sc:
                struct.pack_into("<I", raw, base_superclass_val_off, new_sc_idx)
                base_superclass_str = remapped_sc
                sc_changed = True
            for q_off, q_str in qtags_str_offs:
                if q_str == old_sc:
                    struct.pack_into("<I", raw, q_off, new_sc_idx)
                    sc_changed = True
            if sc_changed:
                classic_superclasses_remapped += 1

        static_rewire = CLASSIC_407_MAP_PLACE_REWIRE.get(type_name)
        dyn_rewire = dynamic_complex_rewires.get(type_name) if static_rewire is None else None
        rewire_spec = static_rewire if static_rewire is not None else dyn_rewire
        if rewire_spec is not None:
            rewired_any = False
            if "superclass" in rewire_spec:
                old_sc = superclass
                sc_name = str(rewire_spec["superclass"])
                sc_idx = ensure_str_idx(sc_name)
                if superclass_val_off is not None and superclass != sc_name:
                    struct.pack_into("<I", raw, superclass_val_off, sc_idx)
                    superclass = sc_name
                    rewired_any = True
                if base_superclass_val_off is not None and base_superclass_str != sc_name:
                    struct.pack_into("<I", raw, base_superclass_val_off, sc_idx)
                    base_superclass_str = sc_name
                    rewired_any = True
                if old_sc != sc_name and old_sc in qtags_strs:
                    for q_off, q_str in qtags_str_offs:
                        if q_str == old_sc:
                            struct.pack_into("<I", raw, q_off, sc_idx)
                    qtags_strs = [sc_name if t == old_sc else t for t in qtags_strs]
                    rewired_any = True
            if "set_qtags" in rewire_spec:
                desired_qtags_rw = [str(t) for t in rewire_spec["set_qtags"]]
                if qtags_strs != desired_qtags_rw:
                    new_qtags_bytes = _encode_dict_header(len(desired_qtags_rw)) + b"".join(
                        struct.pack("<HBI", 73, 0x08, ensure_str_idx(t)) for t in desired_qtags_rw
                    )
                    if qtags_val_span is not None:
                        span_replacements.append((qtags_val_span[0], qtags_val_span[1], new_qtags_bytes))
                    elif 72 not in present_407_keys:
                        extra_kvs.append(struct.pack("<H", 72) + new_qtags_bytes)
                        present_407_keys.add(72)
                    qtags_strs = desired_qtags_rw
                    rewired_any = True
            if rewire_spec.get("clear_requires"):
                if req75_val_span is not None and req75_sub_cnt > 0:
                    span_replacements.append((req75_val_span[0], req75_val_span[1], _encode_dict_header(0)))
                    req75_sub_cnt = 0
                    rewired_any = True
                if req626_val_span is not None and req626_sub_cnt > 0:
                    span_replacements.append((req626_val_span[0], req626_val_span[1], _encode_dict_header(0)))
                    req626_sub_cnt = 0
                    rewired_any = True
                has_requires = False
                req_str_offs.clear()
            if "set_requires_any" in rewire_spec:
                req_opts = [str(r) for r in rewire_spec["set_requires_any"]]
                if req_opts:
                    desired_75 = _encode_abba2_dict(
                        [(76, struct.pack("<BI", 0x08, ensure_str_idx(req_opts[0])))]
                    )
                    desired_626 = _encode_abba2_dict(
                        [
                            (
                                627,
                                _encode_abba2_dict(
                                    [
                                        (629, struct.pack("<BI", 0x08, ensure_str_idx(r)))
                                        for r in req_opts
                                    ]
                                ),
                            )
                        ]
                    )
                    cur_75_strs = (
                        [s for _o, s in req_str_offs if req75_val_span[0] <= _o < req75_val_span[1]]
                        if req75_val_span is not None
                        else []
                    )
                    if req75_val_span is not None:
                        if cur_75_strs != [req_opts[0]]:
                            span_replacements.append((req75_val_span[0], req75_val_span[1], desired_75))
                            rewired_any = True
                    elif 75 not in present_407_keys:
                        extra_kvs.append(struct.pack("<H", 75) + desired_75)
                        present_407_keys.add(75)
                        rewired_any = True
                    if req626_val_span is not None:
                        if req626_cur_strs != req_opts:
                            span_replacements.append((req626_val_span[0], req626_val_span[1], desired_626))
                            rewired_any = True
                    elif 626 not in present_407_keys:
                        extra_kvs.append(struct.pack("<H", 626) + desired_626)
                        present_407_keys.add(626)
                        rewired_any = True
                    has_requires = True
                    req_str_offs.clear()
            if "targets" in rewire_spec:
                desired_targets = [str(t) for t in rewire_spec["targets"]]
                new_creates_bytes = _encode_dict_header(len(desired_targets)) + b"".join(
                    struct.pack("<HBI", 8, 0x08, ensure_str_idx(t)) for t in desired_targets
                )
                if creates_val_span is not None:
                    cur_targets = [s for _o, s in spawn_target_offs]
                    if cur_targets != desired_targets:
                        span_replacements.append((creates_val_span[0], creates_val_span[1], new_creates_bytes))
                        rewired_any = True
                elif 6 not in present_407_keys:
                    extra_kvs.append(struct.pack("<H", 6) + new_creates_bytes)
                    present_407_keys.add(6)
                    rewired_any = True
            elif "target" in rewire_spec:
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
                    if repl_s and repl_s in str_to_idx and repl_s != cur_s:
                        struct.pack_into("<I", raw, s_off, str_to_idx[repl_s])
                        rewired_any = True
            if "image" in rewire_spec and img_val_off is not None:
                img_name = str(rewire_spec["image"])
                img_idx = ensure_str_idx(img_name)
                if img_str != img_name:
                    struct.pack_into("<I", raw, img_val_off, img_idx)
                    img_str = img_name
                    rewired_any = True
            for field_key, spec_key in ((46, "level"), (65, "x"), (66, "y"), (96, "width"), (43, "height")):
                if spec_key in rewire_spec and field_key in i32_val_offs:
                    v_off = i32_val_offs[field_key]
                    desired = int(rewire_spec[spec_key])
                    if struct.unpack_from("<i", raw, v_off)[0] != desired:
                        struct.pack_into("<i", raw, v_off, desired)
                        rewired_any = True
            if rewired_any:
                if dyn_rewire is not None:
                    endgame_complex_places_rewired += 1
                else:
                    classic_map_places_rewired += 1

        ov_patch = CLASSIC_407_EARTH_OVERLAY_CONTRACT_PATCHES.get(type_name)
        if type_name in part_stands:
            stand_idx = ensure_str_idx(part_stands[type_name])
            if link_class_off is not None:
                struct.pack_into("<I", raw, link_class_off, stand_idx)
            elif 680 not in present_407_keys:
                extra_kvs.append(struct.pack("<HBI", 680, 0x08, stand_idx))
            if type_name in spaceport_parts:
                ov_patch = {**(ov_patch or {}), "add_qtags": (spaceport_parts[type_name],)}
        # The ms13 stand repeats the booster in place of the nose. Use the
        # complete roster from 11426 for both hide and unlock, retaining the
        # source's AND groups and leaving the locked stand's opening gate alone.
        if type_name in stand_parts and len(hide_str_offs) == len(stand_parts[type_name]):
            hide_str_offs = [(off, part) for (off, _), part in zip(hide_str_offs, stand_parts[type_name])]
            for off, part in hide_str_offs:
                struct.pack_into("<I", raw, off, ensure_str_idx(part))
        if superclass == "unlocked_spacecraft_prototype_place":
            parts = stand_parts.get(type_name.removeprefix("un"))
            if parts:
                for span in (req75_val_span, req626_val_span):
                    if span:
                        refs = [(off, s) for off, s in req_str_offs if span[0] <= off < span[1]]
                        if len(refs) == len(parts):
                            for (off, _), part in zip(refs, parts):
                                struct.pack_into("<I", raw, off, ensure_str_idx(part))
                            req_str_offs = [ref for ref in req_str_offs if ref not in refs]
        if (
            global_req_replace
            and req_str_offs
            and type_name not in effective_disabled_places
            and not (ov_patch and ov_patch.get("clear_requires"))
        ):
            rewrote_global_req = False
            for s_off, cur_s in req_str_offs:
                repl_s = global_req_replace.get(cur_s)
                if repl_s and repl_s != cur_s:
                    struct.pack_into("<I", raw, s_off, ensure_str_idx(repl_s))
                    rewrote_global_req = True
            if rewrote_global_req:
                global_reqs_rewired += 1

        # Rewire `locked_*_prototype_place` & `unlocked_*_prototype_place` key 11457
        # (remapped from rev-83782 key 11436) from post-2020 craft contract names
        # (e.g. `cargo_rocket_cs12`, `atmospheric_sounders_ap16`) back to the classic
        # 2018 spacecraft/vessel keys (`cargo_rocket1`, `atmospheric_sounder1`)
        # referenced by `spaceport_config` (11421) and `research_base_config` (11671).
        if (
            spacecraft_name_val_off is not None
            and spacecraft_name_str
            and linked_proto_str.endswith("_prototype")
        ):
            classic_craft = linked_proto_str[: -len("_prototype")]
            if classic_craft and classic_craft != spacecraft_name_str and classic_craft in str_to_idx:
                struct.pack_into("<I", raw, spacecraft_name_val_off, str_to_idx[classic_craft])
                spacecraft_prototype_links_rewired += 1

        rail_mat_map = (
            None
            if type_name in CLASSIC_407_CLASSIC_MATERIAL_OVERRIDES
            else CLASSIC_407_RAIL_MATERIAL_REWIRE.get(superclass)
        )
        if rail_mat_map and mat_str_offs:
            restored_rail_mats = False
            for s_off, cur_s in mat_str_offs:
                repl_s = rail_mat_map.get(cur_s)
                if repl_s and repl_s in str_to_idx:
                    struct.pack_into("<I", raw, s_off, str_to_idx[repl_s])
                    restored_rail_mats = True
            if restored_rail_mats:
                classic_rail_materials_restored += 1

        hide_targets = effective_decor_hides.get(type_name)
        if hide_targets and hide_str_offs:
            resolved_hide_names = [s for s in hide_targets if s in pre_obj_meta or s in str_to_idx]
            if resolved_hide_names:
                cur_hide_names = [cur_s for _o, cur_s in hide_str_offs]
                if len(resolved_hide_names) > len(hide_str_offs) and hide753_val_span is not None:
                    if cur_hide_names != resolved_hide_names:
                        new_hide_bytes = _encode_abba2_dict(
                            [
                                (
                                    754,
                                    _encode_abba2_dict(
                                        [
                                            (755, struct.pack("<BI", 0x08, ensure_str_idx(s)))
                                            for s in resolved_hide_names
                                        ]
                                    ),
                                )
                            ]
                        )
                        span_replacements.append(
                            (hide753_val_span[0], hide753_val_span[1], new_hide_bytes)
                        )
                        classic_decor_hides_rewired += 1
                else:
                    resolved_hide = [ensure_str_idx(s) for s in resolved_hide_names]
                    rewired_hide = False
                    for i, (s_off, _cur_s) in enumerate(hide_str_offs):
                        desired_idx = resolved_hide[i] if i < len(resolved_hide) else resolved_hide[0]
                        if struct.unpack_from("<I", raw, s_off)[0] != desired_idx:
                            struct.pack_into("<I", raw, s_off, desired_idx)
                            rewired_hide = True
                    if rewired_hide:
                        classic_decor_hides_rewired += 1
        elif global_req_replace and hide_str_offs and type_name not in effective_disabled_places:
            rewired_hide = False
            for s_off, cur_s in hide_str_offs:
                repl_s = global_req_replace.get(cur_s)
                if repl_s and repl_s != cur_s:
                    struct.pack_into("<I", raw, s_off, ensure_str_idx(repl_s))
                    rewired_hide = True
            if rewired_hide:
                classic_decor_hides_rewired += 1

        locked_proto_626_bss: list[str] = []
        if superclass == "locked_spacecraft_prototype_place" and hide_str_offs:
            for _s_off, cur_s in hide_str_offs:
                eff_h = global_req_replace.get(cur_s, cur_s)
                bs_nm = f"{eff_h}_buildsite"
                if bs_nm in pre_obj_meta and bs_nm not in locked_proto_626_bss:
                    locked_proto_626_bss.append(bs_nm)

        if type_name in effective_disabled_places:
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
                shop_dept_str = "craft_materials"

        # 4.07 reads key 119 into the shop-action override (0x01476fa0).
        # When set, the shop returns action 4 (0x013a39d6) and the warehouse
        # skips its construction picker, which requires action 2 (0x00ca955c).
        if (
            shop_dept_str in ("materials", "craft_materials", "buildmaterials_certificate")
            and shop_action_override_val_off is not None
            and raw[shop_action_override_val_off]
        ):
            raw[shop_action_override_val_off] = 0
            warehouse_material_actions_restored += 1

        if (
            superclass in POST_407_UNSUPPORTED_SHOP_SUPERCLASSES
            or type_name in POST_407_UNSUPPORTED_SHOP_ITEMS
        ):
            hid_any = False
            if shop_avail_val_off is not None and raw[shop_avail_val_off] != 0:
                raw[shop_avail_val_off] = 0
                hid_any = True
            if shop_vis_val_off is not None and raw[shop_vis_val_off] != 0:
                raw[shop_vis_val_off] = 0
                hid_any = True
            if (
                empty_str_idx is not None
                and shop_dept_val_off is not None
                and shop_dept_str != ""
            ):
                struct.pack_into("<I", raw, shop_dept_val_off, empty_str_idx)
                shop_dept_str = ""
                hid_any = True
            if hid_any:
                unsupported_shop_hidden += 1

        # Restore classic 2018 `key 626` (`requires`) on all 51
        # `locked_spacecraft_prototype_place` stands to list their component
        # `*_prototype_buildsite`s so 4.07 `spaceport_utils.lua::is_require_buildsites`
        # returns true and opens the locked `建造` -> `spacecraft_prototype_dlg` UI.
        if locked_proto_626_bss:
            desired_626_bytes = _encode_abba2_dict(
                [
                    (
                        627,
                        _encode_abba2_dict(
                            [
                                (629, struct.pack("<BI", 0x08, ensure_str_idx(bs_nm)))
                                for bs_nm in locked_proto_626_bss
                            ]
                        ),
                    )
                ]
            )
            if req626_val_span is not None:
                if req626_cur_strs != locked_proto_626_bss:
                    span_replacements.append(
                        (req626_val_span[0], req626_val_span[1], desired_626_bytes)
                    )
            elif 626 not in present_407_keys:
                extra_kvs.append(struct.pack("<H", 626) + desired_626_bytes)
                present_407_keys.add(626)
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

        companion_shop_spec = CONTRACT_ASSIST_COMPANION_SHOP_RESTORE.get(type_name)
        if companion_shop_spec is not None:
            target_dept, target_subcat = companion_shop_spec
            restored_comp = False
            dept_idx = ensure_str_idx(target_dept)
            if shop_dept_val_off is not None:
                if shop_dept_str != target_dept:
                    struct.pack_into("<I", raw, shop_dept_val_off, dept_idx)
                    shop_dept_str = target_dept
                    restored_comp = True
            elif 81 not in present_407_keys:
                extra_kvs.append(struct.pack("<HBI", 81, 0x08, dept_idx))
                present_407_keys.add(81)
                restored_comp = True
            if target_subcat is not None:
                subcat_idx = ensure_str_idx(target_subcat)
                if shop_subcat_val_off is not None:
                    if shop_subcat_str != target_subcat:
                        struct.pack_into("<I", raw, shop_subcat_val_off, subcat_idx)
                        shop_subcat_str = target_subcat
                        restored_comp = True
                elif SHOP_SUBCATEGORY_407_KEY not in present_407_keys:
                    extra_kvs.append(struct.pack("<HBI", SHOP_SUBCATEGORY_407_KEY, 0x08, subcat_idx))
                    present_407_keys.add(SHOP_SUBCATEGORY_407_KEY)
                    restored_comp = True
            if shop_avail_val_off is not None:
                if raw[shop_avail_val_off] == 0:
                    raw[shop_avail_val_off] = 1
                    restored_comp = True
            elif SHOP_AVAILABLE_407_KEY not in present_407_keys:
                extra_kvs.append(shop_avail_true_kv)
                present_407_keys.add(SHOP_AVAILABLE_407_KEY)
                restored_comp = True
            if shop_vis_val_off is not None:
                if raw[shop_vis_val_off] == 0:
                    raw[shop_vis_val_off] = 1
                    restored_comp = True
            elif SHOP_VISIBLE_407_KEY not in present_407_keys:
                extra_kvs.append(shop_vis_true_kv)
                present_407_keys.add(SHOP_VISIBLE_407_KEY)
                restored_comp = True
            cur_buy = struct.unpack_from("<i", raw, i32_val_offs[17])[0] if 17 in i32_val_offs else 0
            if cur_buy <= 0:
                cur_sell = struct.unpack_from("<i", raw, i32_val_offs[24])[0] if 24 in i32_val_offs else 0
                if cur_sell > 0:
                    derived_buy = cur_sell * 5
                    if 17 in i32_val_offs:
                        struct.pack_into("<i", raw, i32_val_offs[17], derived_buy)
                    elif 17 not in present_407_keys:
                        extra_kvs.append(struct.pack("<HBi", 17, 0x04, derived_buy))
                        present_407_keys.add(17)
                    cur_buy = derived_buy
                    restored_comp = True
            if cur_buy > 0 and cost_real_kv_span is not None:
                span_replacements.append((cost_real_kv_span[0], cost_real_kv_span[1], b""))
                removed_key_count += 1
                restored_comp = True
            if restored_comp:
                contract_companion_shop_restored += 1

        host_menu_additions = CONTRACT_ASSIST_HOST_MENU_APPEND.get(sub_shop_dept_str)
        if host_menu_additions:
            missing_menu_items = [
                nm for nm in host_menu_additions if nm not in sub_shop_10050_names
            ]
            if missing_menu_items:
                appended_10051 = b"".join(
                    struct.pack("<H", 10051)
                    + _encode_abba2_dict(
                        [
                            (10052, struct.pack("<BI", 0x08, ensure_str_idx(add_nm))),
                            (10053, struct.pack("<Bi", 0x04, 5)),
                        ]
                    )
                    for add_nm in missing_menu_items
                )
                if sub_shop_10050_span is not None:
                    s_val_start, s_entries_start, s_val_end, s_old_cnt = sub_shop_10050_span
                    rebuilt_10050 = (
                        _encode_dict_header(s_old_cnt + len(missing_menu_items))
                        + bytes(raw[s_entries_start:s_val_end])
                        + appended_10051
                    )
                    span_replacements.append((s_val_start, s_val_end, rebuilt_10050))
                elif SUB_SHOP_ITEMS_407_KEY not in present_407_keys:
                    extra_kvs.append(
                        struct.pack("<H", SUB_SHOP_ITEMS_407_KEY)
                        + _encode_dict_header(len(missing_menu_items))
                        + appended_10051
                    )
                    present_407_keys.add(SUB_SHOP_ITEMS_407_KEY)
                contract_companion_host_menus_patched += 1

        if type_name in effective_target_buildsites:
            patched_target_shop = False
            bs_idx = ensure_str_idx("buildsite")
            if shop_dept_val_off is not None:
                if shop_dept_str != "buildsite":
                    struct.pack_into("<I", raw, shop_dept_val_off, bs_idx)
                    shop_dept_str = "buildsite"
                    patched_target_shop = True
            elif 81 not in present_407_keys:
                extra_kvs.append(struct.pack("<HBI", 81, 0x08, bs_idx))
                present_407_keys.add(81)
                patched_target_shop = True
            if shop_avail_val_off is not None:
                if raw[shop_avail_val_off] == 0:
                    raw[shop_avail_val_off] = 1
                    patched_target_shop = True
            elif SHOP_AVAILABLE_407_KEY not in present_407_keys:
                extra_kvs.append(shop_avail_true_kv)
                present_407_keys.add(SHOP_AVAILABLE_407_KEY)
                patched_target_shop = True
            if shop_vis_val_off is not None:
                if raw[shop_vis_val_off] == 0:
                    raw[shop_vis_val_off] = 1
                    patched_target_shop = True
            elif SHOP_VISIBLE_407_KEY not in present_407_keys:
                extra_kvs.append(shop_vis_true_kv)
                present_407_keys.add(SHOP_VISIBLE_407_KEY)
                patched_target_shop = True
            if patched_target_shop:
                classic_item_chains_patched += 1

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
                    if beltway_coins_limit_scale != 1:
                        old_limit = struct.unpack_from("<i", raw, bk_off + 3)[0]
                        if old_limit > 0:
                            struct.pack_into(
                                "<i", raw, bk_off + 3, old_limit * beltway_coins_limit_scale
                            )
                            beltway_coins_limits_scaled += 1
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

        if (
            superclass == "population_picker_base"
            and signal_tower_limit_val_off is not None
            and signal_tower_coins_limit_scale != 1
        ):
            old_limit = struct.unpack_from("<i", raw, signal_tower_limit_val_off)[0]
            if old_limit > 0:
                struct.pack_into(
                    "<i",
                    raw,
                    signal_tower_limit_val_off,
                    old_limit * signal_tower_coins_limit_scale,
                )
                signal_tower_coins_limits_scaled += 1

        bw_station_for_place = BELTWAY_PLACE_TO_STATION.get(type_name)
        if (
            bw_station_for_place is not None
            and qtags_val_span is not None
            and (not qtags_strs or qtags_strs[0] != bw_station_for_place)
        ):
            new_tags = [bw_station_for_place] + [t for t in qtags_strs if t != bw_station_for_place]
            new_qtags_bytes = _encode_dict_header(len(new_tags)) + b"".join(
                struct.pack("<HBI", 73, 0x08, ensure_str_idx(t)) for t in new_tags
            )
            span_replacements.append((qtags_val_span[0], qtags_val_span[1], new_qtags_bytes))
            qtags_strs = new_tags
            beltway_back_places_patched += 1

        if ov_patch is not None:
            patched_ov = False
            desired_qtags = list(qtags_strs)
            qtags_dirty = False
            if "superclass" in ov_patch:
                old_sc = superclass
                new_sc = str(ov_patch["superclass"])
                new_sc_idx = ensure_str_idx(new_sc)
                if superclass_val_off is not None and superclass != new_sc:
                    struct.pack_into("<I", raw, superclass_val_off, new_sc_idx)
                    superclass = new_sc
                    patched_ov = True
                if base_superclass_val_off is not None and base_superclass_str != new_sc:
                    struct.pack_into("<I", raw, base_superclass_val_off, new_sc_idx)
                    base_superclass_str = new_sc
                    patched_ov = True
                if old_sc != new_sc and old_sc in desired_qtags:
                    desired_qtags = [new_sc if t == old_sc else t for t in desired_qtags]
                    qtags_dirty = True
            for tag_s in ov_patch.get("add_qtags") or ():
                tag_str = str(tag_s)
                if tag_str not in desired_qtags:
                    desired_qtags.append(tag_str)
                    qtags_dirty = True
            if qtags_dirty:
                new_qtags_bytes = _encode_dict_header(len(desired_qtags)) + b"".join(
                    struct.pack("<HBI", 73, 0x08, ensure_str_idx(t)) for t in desired_qtags
                )
                if qtags_val_span is not None:
                    span_replacements.append((qtags_val_span[0], qtags_val_span[1], new_qtags_bytes))
                elif 72 not in present_407_keys:
                    extra_kvs.append(struct.pack("<H", 72) + new_qtags_bytes)
                    present_407_keys.add(72)
                qtags_strs = desired_qtags
                patched_ov = True
            if "progress" in ov_patch:
                desired_prog = str(ov_patch["progress"])
                prog_idx = ensure_str_idx(desired_prog)
                if progress_val_off is not None:
                    if progress_str != desired_prog:
                        struct.pack_into("<I", raw, progress_val_off, prog_idx)
                        progress_str = desired_prog
                        patched_ov = True
                elif 113 not in present_407_keys:
                    extra_kvs.append(struct.pack("<HBI", 113, 0x08, prog_idx))
                    present_407_keys.add(113)
                    progress_str = desired_prog
                    patched_ov = True
            if ov_patch.get("clear_requires"):
                if req75_val_span is not None and req75_sub_cnt > 0:
                    span_replacements.append((req75_val_span[0], req75_val_span[1], _encode_dict_header(0)))
                    req75_sub_cnt = 0
                    patched_ov = True
                if req626_val_span is not None and req626_sub_cnt > 0:
                    span_replacements.append((req626_val_span[0], req626_val_span[1], _encode_dict_header(0)))
                    req626_sub_cnt = 0
                    patched_ov = True
                has_requires = False
            if "require_mode" in ov_patch:
                desired_rm = int(ov_patch["require_mode"])
                if require_mode_val_off is not None:
                    if struct.unpack_from("<i", raw, require_mode_val_off)[0] != desired_rm:
                        struct.pack_into("<i", raw, require_mode_val_off, desired_rm)
                        patched_ov = True
                elif desired_rm != 0 and not has_require_mode:
                    extra_kvs.append(
                        struct.pack("<HBi", BUILDING_PLACE_REQUIRE_MODE_KEY, 0x04, desired_rm)
                    )
                    has_require_mode = True
                    patched_ov = True
            if patched_ov:
                earth_overlay_contracts_patched += 1

        static_cp = CLASSIC_407_ITEM_CHAIN_PATCHES.get(type_name)
        dyn_cp = dynamic_chain_patches.get(type_name)
        if static_cp is not None and dyn_cp is not None:
            chain_patch = {**dyn_cp, **static_cp}
        else:
            chain_patch = static_cp if static_cp is not None else dyn_cp
        # Restore authentic 2013–2018 Megapolis unlock levels, coin costs, and
        # completion XP on the 73 Room-0 landmark/infrastructure groups that
        # rev-83782 rewrote onto the 2024 Megapolis 2.0 `1.12^n` / `1.25^k` ladder.
        # Runs before `chain_patch` and `effective_level_caps` so Ring Road
        # Rule-A early-megabuck caps remain authoritative on `_real`/stages.
        classic_pricing_override = CLASSIC_407_CLASSIC_PRICING_OVERRIDES.get(type_name)
        if classic_pricing_override:
            restored_2018_pricing = False
            for field_nm, abba_key in (
                ("level", 46),
                ("cost_buy_game", 17),
                ("build_exp", 31),
            ):
                if field_nm not in classic_pricing_override:
                    continue
                desired_val = int(classic_pricing_override[field_nm])
                if abba_key in i32_val_offs:
                    if struct.unpack_from("<i", raw, i32_val_offs[abba_key])[0] != desired_val:
                        struct.pack_into("<i", raw, i32_val_offs[abba_key], desired_val)
                        restored_2018_pricing = True
                elif abba_key not in present_407_keys:
                    extra_kvs.append(struct.pack("<HBi", abba_key, 0x04, desired_val))
                    present_407_keys.add(abba_key)
                    restored_2018_pricing = True
            if restored_2018_pricing:
                classic_pricing_2018_restored += 1

        if chain_patch is not None:
            patched_chain = False
            if chain_patch.get("clear_requires"):
                if req75_val_span is not None and req75_sub_cnt > 0:
                    span_replacements.append((req75_val_span[0], req75_val_span[1], _encode_dict_header(0)))
                    req75_sub_cnt = 0
                    patched_chain = True
                if req626_val_span is not None and req626_sub_cnt > 0:
                    span_replacements.append((req626_val_span[0], req626_val_span[1], _encode_dict_header(0)))
                    req626_sub_cnt = 0
                    patched_chain = True
                has_requires = False
                req_str_offs.clear()
            cnf_clauses = chain_patch.get("set_requires_cnf")
            if cnf_clauses:
                desired_clauses = [[str(r) for r in cl] for cl in cnf_clauses if cl]
                if desired_clauses:
                    desired_626 = _encode_abba2_dict(
                        [
                            (
                                627,
                                _encode_abba2_dict(
                                    [
                                        (629, struct.pack("<BI", 0x08, ensure_str_idx(r)))
                                        for r in cl
                                    ]
                                ),
                            )
                            for cl in desired_clauses
                        ]
                    )
                    if req626_val_span is not None:
                        if bytes(raw[req626_val_span[0] : req626_val_span[1]]) != desired_626:
                            span_replacements.append((req626_val_span[0], req626_val_span[1], desired_626))
                            patched_chain = True
                    elif 626 not in present_407_keys:
                        extra_kvs.append(struct.pack("<H", 626) + desired_626)
                        present_407_keys.add(626)
                        patched_chain = True
                    has_requires = True
                    req_str_offs.clear()
            if "level" in chain_patch and 46 in i32_val_offs:
                desired_lv = int(chain_patch["level"])
                if struct.unpack_from("<i", raw, i32_val_offs[46])[0] != desired_lv:
                    struct.pack_into("<i", raw, i32_val_offs[46], desired_lv)
                    patched_chain = True
            if chain_patch.get("clear_quest_lock") and 121 in i32_val_offs:
                if struct.unpack_from("<i", raw, i32_val_offs[121])[0] != 0:
                    struct.pack_into("<i", raw, i32_val_offs[121], 0)
                    patched_chain = True
            if "superclass" in chain_patch:
                old_sc = superclass
                new_sc = str(chain_patch["superclass"])
                new_sc_idx = ensure_str_idx(new_sc)
                if superclass_val_off is not None and superclass != new_sc:
                    struct.pack_into("<I", raw, superclass_val_off, new_sc_idx)
                    superclass = new_sc
                    patched_chain = True
                if base_superclass_val_off is not None and base_superclass_str != new_sc:
                    struct.pack_into("<I", raw, base_superclass_val_off, new_sc_idx)
                    base_superclass_str = new_sc
                    patched_chain = True
                if old_sc != new_sc:
                    for q_off, q_str in qtags_str_offs:
                        if q_str == old_sc:
                            struct.pack_into("<I", raw, q_off, new_sc_idx)
                            patched_chain = True
            if "produce" in chain_patch:
                desired_prod = str(chain_patch["produce"])
                if produce_val_off is not None:
                    if produce_str != desired_prod:
                        struct.pack_into("<I", raw, produce_val_off, ensure_str_idx(desired_prod))
                        patched_chain = True
                elif 69 not in present_407_keys:
                    extra_kvs.append(struct.pack("<HBI", 69, 0x08, ensure_str_idx(desired_prod)))
                    present_407_keys.add(69)
                    patched_chain = True
            for str_field, abba_key in (
                ("transport_type", 10101),
                ("transport_scope", 10104),
                ("railway_station_tag", 11019),
            ):
                if str_field in chain_patch and abba_key not in present_407_keys:
                    extra_kvs.append(
                        struct.pack("<HBI", abba_key, 0x08, ensure_str_idx(str(chain_patch[str_field])))
                    )
                    present_407_keys.add(abba_key)
                    patched_chain = True
            if chain_patch.get("is_buildsite") and 7 not in present_407_keys:
                extra_kvs.append(struct.pack("<HBB", 7, 0x01, 1))
                present_407_keys.add(7)
                patched_chain = True
            if "cost_buy_game" in chain_patch and 17 not in present_407_keys:
                extra_kvs.append(struct.pack("<HBi", 17, 0x04, int(chain_patch["cost_buy_game"])))
                present_407_keys.add(17)
                patched_chain = True
            if "cost_buy_real" in chain_patch and 20 not in present_407_keys:
                extra_kvs.append(struct.pack("<HBi", 20, 0x04, int(chain_patch["cost_buy_real"])))
                present_407_keys.add(20)
                patched_chain = True
            contracts_spec = chain_patch.get("contracts")
            if contracts_spec:
                desired_contracts = [str(c) for c in contracts_spec]
                desired_k16_bytes = _encode_abba2_dict(
                    [(15, struct.pack("<BI", 0x08, ensure_str_idx(c))) for c in desired_contracts]
                )
                if contracts16_val_span is not None:
                    if contracts16_strs != desired_contracts:
                        span_replacements.append(
                            (contracts16_val_span[0], contracts16_val_span[1], desired_k16_bytes)
                        )
                        patched_chain = True
                elif 16 not in present_407_keys:
                    extra_kvs.append(struct.pack("<H", 16) + desired_k16_bytes)
                    present_407_keys.add(16)
                    patched_chain = True
            mats_spec = chain_patch.get("materials")
            if mats_spec:
                if 11 not in present_407_keys:
                    k11_val = _encode_dict_header(len(mats_spec)) + b"".join(
                        struct.pack("<HBI", 12, 0x08, ensure_str_idx(str(m_nm)))
                        for m_nm, _m_q in mats_spec
                    )
                    extra_kvs.append(struct.pack("<H", 11) + k11_val)
                    present_407_keys.add(11)
                    patched_chain = True
                if 53 not in present_407_keys:
                    mat_entries = [
                        (
                            52,
                            _encode_abba2_dict(
                                [
                                    (50, struct.pack("<BI", 0x08, ensure_str_idx(str(m_nm)))),
                                    (51, struct.pack("<Bi", 0x04, int(m_q))),
                                ]
                            ),
                        )
                        for m_nm, m_q in mats_spec
                    ]
                    extra_kvs.append(struct.pack("<H", 53) + _encode_abba2_dict(mat_entries))
                    present_407_keys.add(53)
                    patched_chain = True
            if patched_chain:
                classic_item_chains_patched += 1

        # Restore authentic 2014–2018 Megapolis Wiki classic construction materials
        # on the 75 Room-0 landmark/infrastructure groups (214 objects including
        # suffix clones) whose rev-83782 `key 11` / `key 53` were overwritten in
        # place with post-2020 universal trio items (`blueprint`/`rebar`/`concrete_truck`).
        classic_mat_override = CLASSIC_407_CLASSIC_MATERIAL_OVERRIDES.get(type_name)
        if classic_mat_override:
            desired_m11_names = [m_nm for m_nm, _m_q in classic_mat_override]
            desired_m53_pairs = [(m_nm, int(m_q)) for m_nm, m_q in classic_mat_override]
            restored_2018_mats = False
            desired_k11_val = _encode_dict_header(len(desired_m11_names)) + b"".join(
                struct.pack("<HBI", 12, 0x08, ensure_str_idx(m_nm))
                for m_nm in desired_m11_names
            )
            if mat11_val_span is not None:
                if mat11_strs != desired_m11_names:
                    span_replacements.append((mat11_val_span[0], mat11_val_span[1], desired_k11_val))
                    restored_2018_mats = True
            elif 11 not in present_407_keys:
                extra_kvs.append(struct.pack("<H", 11) + desired_k11_val)
                present_407_keys.add(11)
                restored_2018_mats = True
            desired_k53_val = _encode_abba2_dict(
                [
                    (
                        52,
                        _encode_abba2_dict(
                            [
                                (50, struct.pack("<BI", 0x08, ensure_str_idx(m_nm))),
                                (51, struct.pack("<Bi", 0x04, int(m_q))),
                            ]
                        ),
                    )
                    for m_nm, m_q in desired_m53_pairs
                ]
            )
            if mat53_val_span is not None:
                if mat53_pairs != desired_m53_pairs:
                    span_replacements.append((mat53_val_span[0], mat53_val_span[1], desired_k53_val))
                    restored_2018_mats = True
            elif 53 not in present_407_keys:
                extra_kvs.append(struct.pack("<H", 53) + desired_k53_val)
                present_407_keys.add(53)
                restored_2018_mats = True
            if restored_2018_mats:
                classic_materials_2018_restored += 1

        desired_3rd_art = CLASSIC_407_3RD_GEN_ART_OVERRIDES.get(type_name)
        if desired_3rd_art is not None and img_val_off is not None and img_str != desired_3rd_art:
            struct.pack_into("<I", raw, img_val_off, ensure_str_idx(desired_3rd_art))
            img_str = desired_3rd_art
            classic_3rd_gen_art_unified += 1

        # Align classic Room-1 buildsites/stages and Ring Road Rule-A stages so
        # early megabuck builds never hit higher stage-level gates on upgrade.
        stage_cap = effective_level_caps.get(type_name)
        if stage_cap is not None and 46 in i32_val_offs:
            lvl_off = i32_val_offs[46]
            if struct.unpack_from("<i", raw, lvl_off)[0] > stage_cap:
                struct.pack_into("<i", raw, lvl_off, stage_cap)

        # Block 3: Lower map-silhouette display level (`key 46`) to 1 on safe,
        # non-overlapping Room-0 `building_place` & `restart_event_building_place`
        # landmarks whose target buildsites still enforce `level > 4`, so the
        # outer mainland is visibly populated early while keeping buildsite
        # progression gates intact.
        if (
            superclass in ("building_place", "restart_event_building_place")
            and obj_oid is not None
            and obj_oid < 0
            and not has_requires
            and expand_zone_str in ("", "size_x")
            and type_name not in POST_407_DISABLED_MAP_PLACES
            and type_name not in CLASSIC_407_MAP_PLACE_REWIRE
            and type_name not in CLASSIC_407_EARLY_PREVIEW_EXCLUDE
            and not (
                type_name.endswith("_action_place")
                and (type_name[:-13] + "_place") in pre_obj_meta
            )
            and 46 in i32_val_offs
            and spawn_target_offs
        ):
            cur_place_lvl = struct.unpack_from("<i", raw, i32_val_offs[46])[0]
            if cur_place_lvl > 1:
                obj_rooms = (
                    [struct.unpack_from("<i", raw, r_off)[0] for r_off in room_id_offs]
                    if room_id_offs
                    else [0]
                )
                if 0 in obj_rooms:
                    all_targets_gated = True
                    for _s_off, t_nm in spawn_target_offs:
                        t_meta = pre_obj_meta.get(t_nm)
                        if (
                            t_meta is None
                            or t_meta["level"] <= 4
                            or t_meta["superclass"] in CLASSIC_407_UNSUPPORTED_PLACE_TARGET_SUPERCLASSES
                        ):
                            all_targets_gated = False
                            break
                    if all_targets_gated:
                        struct.pack_into("<i", raw, i32_val_offs[46], 1)
                        early_preview_places_lowered += 1
        elif (
            superclass == "moutain_decor_base"
            and obj_oid is not None
            and obj_oid < 0
            and not has_requires
            and not hide_str_offs
            and expand_zone_str in ("", "size_x")
            and type_name not in POST_407_DISABLED_MAP_PLACES
            and type_name not in CLASSIC_407_EARLY_PREVIEW_EXCLUDE
            and not type_name.startswith(CLASSIC_407_EARLY_PREVIEW_DECOR_SKIP_PREFIXES)
            and 46 in i32_val_offs
        ):
            cur_decor_lvl = struct.unpack_from("<i", raw, i32_val_offs[46])[0]
            if 15 <= cur_decor_lvl < DISABLED_PLACE_LEVEL:
                obj_rooms = (
                    [struct.unpack_from("<i", raw, r_off)[0] for r_off in room_id_offs]
                    if room_id_offs
                    else [0]
                )
                if 0 in obj_rooms:
                    struct.pack_into("<i", raw, i32_val_offs[46], 1)
                    early_preview_decors_lowered += 1

        explicit_rm_zero = ov_patch is not None and ov_patch.get("require_mode") == 0
        should_inject = (not has_require_mode) and (not explicit_rm_zero) and (
            superclass == "auto_creatable_building_place"
            or (
                superclass in ("building_place", "unlocked_spacecraft_prototype_place")
                and has_requires
            )
            or bool(hide_str_offs)
        )
        if should_inject:
            extra_kvs.append(injected_kv)
            require_mode_injected += 1

        if extra_kvs or span_replacements:
            body += struct.pack("<H", root_key)
            body += _encode_dict_header(obj_cnt + len(extra_kvs) - removed_key_count)
            if span_replacements:
                span_replacements.sort(key=lambda item: item[0])
                cursor = fields_start
                for rs, re_end, rbytes in span_replacements:
                    body += raw[cursor:rs]
                    body += rbytes
                    cursor = re_end
                body += raw[cursor:pos]
            else:
                body += raw[fields_start:pos]
            for kv in extra_kvs:
                body += kv
        else:
            body += raw[entry_start:pos]

    if pos != len(raw):
        raise ValueError(f"Parse ended at {pos} != file length {len(raw)}")

    synthetic_bytes = bytearray()
    for synth_spec in CLASSIC_407_SYNTHETIC_MAP_PLACES:
        s_name = str(synth_spec["type_name"])
        s_targets = tuple(str(t) for t in synth_spec["targets"])
        if s_name in pre_obj_meta:
            continue
        if not all(t in pre_obj_meta for t in s_targets):
            continue
        # Auto-derive `x`, `y`, `width`, `height`, `offset_x`, `offset_y`, and
        # default `image` directly from `targets[0]` in `city_items_2.bin` so
        # synthetic places can never drift from their surviving buildsites.
        t0 = pre_obj_meta[s_targets[0]]
        derived_x = synth_spec.get("x") if synth_spec.get("x") is not None else t0["x"]
        derived_y = synth_spec.get("y") if synth_spec.get("y") is not None else t0["y"]
        if derived_x is None or derived_y is None:
            continue
        resolved_spec = dict(synth_spec)
        resolved_spec["x"] = int(derived_x)
        resolved_spec["y"] = int(derived_y)
        resolved_spec["width"] = int(
            synth_spec.get("width")
            if synth_spec.get("width") is not None
            else (t0["width"] if t0["width"] is not None else 1)
        )
        resolved_spec["height"] = int(
            synth_spec.get("height")
            if synth_spec.get("height") is not None
            else (t0["height"] if t0["height"] is not None else 1)
        )
        resolved_spec["image"] = str(
            synth_spec.get("image") or t0["image"] or s_targets[0]
        )
        if "offset_x" not in resolved_spec and t0["offset_x"] is not None:
            resolved_spec["offset_x"] = t0["offset_x"]
        if "offset_y" not in resolved_spec and t0["offset_y"] is not None:
            resolved_spec["offset_y"] = t0["offset_y"]
        synthetic_bytes += _build_synthetic_building_place_entry(
            resolved_spec,
            ensure_str_idx=ensure_str_idx,
        )
        synthetic_map_places_injected += 1

    for dspec in CLASSIC_407_SYNTHETIC_MAP_DECORS:
        d_name = str(dspec["type_name"])
        d_req = str(dspec.get("requires_present", ""))
        if d_name in pre_obj_meta:
            continue
        if d_req and d_req not in pre_obj_meta:
            continue
        synthetic_bytes += _build_synthetic_decor_entry(
            dspec,
            ensure_str_idx=ensure_str_idx,
        )
        synthetic_map_decors_injected += 1

    if appended_strings:
        if rk500_raw_span is None or rk500_body_span is None:
            raise ValueError("Cannot append strings without root key 500")
        new_rk500 = _extend_string_table_entry(
            raw, rk500_raw_span[0], rk500_raw_span[1], appended_strings
        )
        body[rk500_body_span[0] : rk500_body_span[1]] = new_rk500

    if synthetic_bytes:
        if rk500_body_span is not None and rk500_body_span[0] > 0:
            body[rk500_body_span[0] : rk500_body_span[0]] = synthetic_bytes
        else:
            body += synthetic_bytes

    final_root_cnt = root_cnt + synthetic_map_places_injected + synthetic_map_decors_injected
    out = b"abba" + struct.pack("<I", 2) + _encode_dict_header(final_root_cnt) + bytes(body)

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
        "rooms_coordinates_keys_remapped": rooms_coordinates_keys_remapped,
        "city_hall_config_keys_remapped": city_hall_config_keys_remapped,
        "unique_collections_keys_remapped": unique_collections_keys_remapped,
        "uber_telecom_config_keys_remapped": uber_telecom_config_keys_remapped,
        "spaceport_config_keys_remapped": spaceport_config_keys_remapped,
        "spacecraft_prototype_links_rewired": spacecraft_prototype_links_rewired,
        "received_gift_config_injected": received_gift_config_injected,
        "beltway_transport_config_injected": beltway_transport_config_injected,
        "military_orders_config_injected": military_orders_config_injected,
        "shipping_resources_config_injected": shipping_resources_config_injected,
        "beltway_hubs_remapped": beltway_hubs_remapped,
        "beltway_back_places_patched": beltway_back_places_patched,
        "strings_appended": len(appended_strings),
        "require_mode_injected": require_mode_injected,
        "warehouse_material_actions_restored": warehouse_material_actions_restored,
        "unsupported_shop_hidden": unsupported_shop_hidden,
        "classic_shop_restored": classic_shop_restored,
        "contract_companion_shop_restored": contract_companion_shop_restored,
        "contract_companion_host_menus_patched": contract_companion_host_menus_patched,
        "classic_map_places_rewired": classic_map_places_rewired,
        "endgame_complex_places_rewired": endgame_complex_places_rewired,
        "global_reqs_rewired": global_reqs_rewired,
        "classic_superclasses_remapped": classic_superclasses_remapped,
        "earth_overlay_contracts_patched": earth_overlay_contracts_patched,
        "classic_decor_hides_rewired": classic_decor_hides_rewired,
        "post_407_places_disabled": post_407_places_disabled,
        "classic_rail_materials_restored": classic_rail_materials_restored,
        "classic_materials_2018_restored": classic_materials_2018_restored,
        "classic_pricing_2018_restored": classic_pricing_2018_restored,
        "classic_3rd_gen_art_unified": classic_3rd_gen_art_unified,
        "compat_house_leisure_patched": compat_house_leisure_patched,
        "classic_item_chains_patched": classic_item_chains_patched,
        "synthetic_map_places_injected": synthetic_map_places_injected,
        "synthetic_map_decors_injected": synthetic_map_decors_injected,
        "early_preview_places_lowered": early_preview_places_lowered,
        "early_preview_decors_lowered": early_preview_decors_lowered,
        "industrial_capacity_scale": industrial_capacity_scale,
        "industrial_station_limits_scaled": industrial_station_limits_scaled,
        "industrial_warehouse_rules_scaled": industrial_warehouse_rules_scaled,
        "railway_capacity_scale": railway_capacity_scale,
        "railway_station_limits_scaled": railway_station_limits_scaled,
        "railway_terminal_rules_scaled": railway_terminal_rules_scaled,
        "beltway_coins_limit_scale": beltway_coins_limit_scale,
        "beltway_coins_limits_scaled": beltway_coins_limits_scaled,
        "signal_tower_coins_limit_scale": signal_tower_coins_limit_scale,
        "signal_tower_coins_limits_scaled": signal_tower_coins_limits_scaled,
        "remapped_counts": {str(k): v for k, v in sorted(remapped_by_id.items())},
        "remapped_nested_counts": dict(sorted(remapped_nested.items())),
        "remapped_transport_config_counts": dict(sorted(remapped_transport.items())),
        "remapped_rooms_coordinates_counts": dict(sorted(remapped_rooms_coordinates.items())),
        "remapped_city_hall_config_counts": dict(sorted(remapped_city_hall.items())),
        "remapped_unique_collections_counts": dict(sorted(remapped_collections.items())),
        "remapped_uber_telecom_config_counts": dict(sorted(remapped_uber_telecom.items())),
        "remapped_spaceport_config_counts": dict(sorted(remapped_spaceport.items())),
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
    - {source: field, object: tax_collector_new_art}
    - {source: field, object: tax_collector}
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
    city_items_bin_path: str | Path | None = None,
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

    # While 73003 is active, the stock station UI tries to start tutorial 55701.
    # Rev-83782's tutorial data fails to load in 4.07, so the button never opens
    # the editor. Use the normal route editor while keeping quest 73003 itself.
    transport = _extract_top_level_yaml_section(merged, "transport")
    regional_train_gate_removed = 0
    if transport is not None:
        adapted_transport, regional_train_gate_removed = re.subn(
            r'(?m)^(  train:\n(?:    [^\n]*\n)*?    regional_event_id: )73003(?=[ \t]*(?:#|$))',
            r'\g<1>0',
            transport,
            count=1,
        )
        if regional_train_gate_removed:
            merged = merged.replace(transport, adapted_transport, 1)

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

    r1_scan: dict[str, Any] | None = (
        _scan_adapted_room1_landmarks(city_items_bin_path)
        if city_items_bin_path is not None
        else None
    )

    # Rewrite Room-0 & Room-1 territory zone unlock `build_place_class:` lines referencing
    # post-2020 `*_project_*` objects back to classic 4.07 objects.
    zone_unlocks_rewired = 0
    r1_zone_unlock_places: list[str] = []
    zone_re = re.compile(r'^(\s*build_place_class:\s*)(["\']?)([A-Za-z0-9_]+)(\2)(.*)$')
    zone_rebuilt: list[str] = []
    in_zu_sec = False
    in_r1_zu = False
    for ln in merged.splitlines(keepends=True):
        if ln and not ln[0].isspace() and not ln.startswith("#") and ":" in ln:
            in_zu_sec = ln.split(":", 1)[0].strip() == "room_zone_unlocks"
            in_r1_zu = False
        elif in_zu_sec and ln.startswith("  ") and not ln.startswith("    ") and ":" in ln and not ln.lstrip().startswith("#"):
            in_r1_zu = ln.strip().split(":", 1)[0].strip() == "room_1"
        elif "build_place_class:" in ln and not ln.lstrip().startswith("#"):
            eol = "\r\n" if ln.endswith("\r\n") else ("\n" if ln.endswith("\n") else "")
            body = ln[: len(ln) - len(eol)] if eol else ln
            m = zone_re.match(body)
            if m:
                raw_zu_cls = m.group(3)
                repl = CLASSIC_407_HIERARCHY_ZONE_UNLOCK_REWIRE.get(raw_zu_cls)
                if repl is None and in_r1_zu and r1_scan is not None:
                    for suf in ("_project_place", "_project_buildsite"):
                        if raw_zu_cls.endswith(suf):
                            cand_zu = raw_zu_cls[: -len(suf)] + "_place"
                            if cand_zu in r1_scan["r1_places"]:
                                repl = cand_zu
                            break
                eff_zu_cls = repl if repl is not None else raw_zu_cls
                if repl is not None:
                    ln = f"{m.group(1)}{m.group(2)}{repl}{m.group(4)}{m.group(5)}{eol}"
                    zone_unlocks_rewired += 1
                if in_r1_zu and eff_zu_cls not in r1_zone_unlock_places:
                    r1_zone_unlock_places.append(eff_zu_cls)
        zone_rebuilt.append(ln)
    if zone_unlocks_rewired:
        merged = "".join(zone_rebuilt)

    # Inject / re-parent 4.07 hierarchy compatibility aliases directly under
    # registered 4.07 factory parents inside `hierarchy:` (4.07 ClassLoader resolves
    # only 1-hop parent lookups, and later entries overwrite earlier ones).
    compat_aliases_injected = 0
    unsurrogated_objects = 0
    adapted_building_places: set[str] = (
        set(r1_scan["building_places"]) if r1_scan is not None else set()
    )
    adapted_clickable_places: set[str] = (
        set(r1_scan["clickable_places"]) if r1_scan is not None else set()
    )
    classic_unsurrogate_set = frozenset(
        str(x) for x in CLASSIC_407_DRAWINGS_PATCHES.get("unsurrogate_objects", ())
    )
    merged_lines = merged.splitlines(keepends=True)
    parent_existing_children: dict[str, set[str]] = {}
    parent_existing_bases: dict[str, set[str]] = {}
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
            parent_existing_bases.setdefault(cur_h_parent, set()).add(item_val.split(":", 1)[0].strip())

    dynamic_bp_children: list[str] = list(HIERARCHY_407_COMPAT_ALIASES.get("building_place", ()))
    dynamic_bp_extra: set[str] = set(CLASSIC_407_NEUTERED_DECOR_PLACES.keys())
    dynamic_bp_extra.update(str(sp["type_name"]) for sp in CLASSIC_407_SYNTHETIC_MAP_PLACES)
    for _stale_parent in ("auto_creatable_building_place", "moutain_decor_base", "not_implemented"):
        dynamic_bp_extra.update(
            (adapted_building_places | CLASSIC_407_RING_ROAD_PLACES)
            & parent_existing_bases.get(_stale_parent, set())
        )
    for _bp_nm in sorted(dynamic_bp_extra):
        if _bp_nm not in dynamic_bp_children:
            dynamic_bp_children.append(_bp_nm)
    effective_compat_aliases: dict[str, tuple[str, ...]] = {
        **HIERARCHY_407_COMPAT_ALIASES,
        "building_place": tuple(dynamic_bp_children),
    }
    alias_child_to_parent: dict[str, str] = {
        child_cls: parent_cls
        for parent_cls, children in effective_compat_aliases.items()
        for child_cls in children
    }

    in_hierarchy_sec = False
    cur_h_parent = None
    uncomment_h_parents = {"resource_warehouse_base", "industrial_complex_port", "industrial_ship_base"}
    uncomment_h_children: dict[str, set[str]] = {
        "terrain_base": {
            "bridge_leviathan_buildsite",
            "bridge_leviathan_buildsite_real",
            "bridge_leviathan_stage1",
        },
        "city_buildsite_base": {
            "bridge_leviathan_buildsite",
            "bridge_leviathan_buildsite_real",
        },
    }
    uncommenting_h_parent: str | None = None
    uncommented_h_lines = 0
    rebuilt_lines: list[str] = []
    for ln in merged_lines:
        stripped = ln.strip()
        if ln.startswith("hierarchy:"):
            in_hierarchy_sec = True
            cur_h_parent = None
            uncommenting_h_parent = None
        elif in_hierarchy_sec and ln and not ln[0].isspace() and not ln.startswith("#") and ":" in ln:
            in_hierarchy_sec = False
            cur_h_parent = None
            uncommenting_h_parent = None
        if in_hierarchy_sec:
            if uncommenting_h_parent is not None:
                m_uc_child = re.match(r"^\s*#\s*(-\s+.+)$", ln)
                if m_uc_child:
                    eol = "\r\n" if ln.endswith("\r\n") else "\n"
                    rebuilt_lines.append(f"    {m_uc_child.group(1).rstrip()}{eol}")
                    uncommented_h_lines += 1
                    continue
                uncommenting_h_parent = None
            m_uc_parent = re.match(r"^  #\s*([A-Za-z0-9_]+)\s*:(.*)$", ln)
            if m_uc_parent and m_uc_parent.group(1) in uncomment_h_parents:
                p_name = m_uc_parent.group(1)
                if p_name not in parent_existing_children:
                    eol = "\r\n" if ln.endswith("\r\n") else "\n"
                    rebuilt_lines.append(f"  {p_name}:{m_uc_parent.group(2).rstrip()}{eol}")
                    cur_h_parent = p_name
                    uncommenting_h_parent = p_name
                    uncommented_h_lines += 1
                    continue
            if ln.startswith("  ") and not ln.startswith("    ") and ":" in ln and not stripped.startswith("#"):
                cur_h_parent = stripped.split(":", 1)[0].strip()
            elif cur_h_parent in uncomment_h_children and stripped.startswith("#"):
                m_uc_item = re.match(r"^\s*#\s*(-\s+.+)$", ln)
                if m_uc_item:
                    uc_val = m_uc_item.group(1)[2:].split("#", 1)[0].strip().strip('"').strip("'")
                    uc_base = uc_val.split(":", 1)[0].strip()
                    if uc_base in uncomment_h_children[cur_h_parent] and uc_base not in parent_existing_bases.get(cur_h_parent, set()):
                        eol = "\r\n" if ln.endswith("\r\n") else "\n"
                        rebuilt_lines.append(f"    {m_uc_item.group(1).rstrip()}{eol}")
                        parent_existing_bases.setdefault(cur_h_parent, set()).add(uc_base)
                        uncommented_h_lines += 1
                        continue
            elif cur_h_parent is not None and ln.lstrip().startswith("- "):
                item_val = ln.lstrip()[2:].split("#", 1)[0].strip().strip('"').strip("'")
                item_val_base = item_val.split(":", 1)[0].strip()
                # Rev-83782 hijacked classic `airport_terminal_stage1` under
                # `board_orders_base` (the 2020 Helicopter Craft Orders Board),
                # overriding its classic `buildsite_terrain_base` class and drawing
                # a floating helicopter on the highway. Strip that hijack so 4.07
                # instantiates the classic curved glass terminal natively.
                if cur_h_parent == "board_orders_base" and item_val_base == "airport_terminal_stage1":
                    continue
                if cur_h_parent == "surrogate" and item_val_base in classic_unsurrogate_set:
                    unsurrogated_objects += 1
                    continue
                desired_parent = alias_child_to_parent.get(item_val) or alias_child_to_parent.get(item_val_base)
                if desired_parent is not None and cur_h_parent != desired_parent:
                    continue
        rebuilt_lines.append(ln)
        if in_hierarchy_sec and cur_h_parent is not None and stripped.split("#", 1)[0].strip() == f"{cur_h_parent}:":
            children = effective_compat_aliases.get(cur_h_parent)
            if children:
                eol = "\r\n" if ln.endswith("\r\n") else "\n"
                existing_here = parent_existing_children.get(cur_h_parent, set())
                existing_bases_here = parent_existing_bases.get(cur_h_parent, set())
                for child_cls in children:
                    child_base = child_cls.split(":", 1)[0].strip()
                    if child_cls not in existing_here and child_base not in existing_bases_here:
                        rebuilt_lines.append(f'    - "{child_cls}"{eol}')
                        compat_aliases_injected += 1
    if compat_aliases_injected or uncommented_h_lines or len(rebuilt_lines) != len(merged_lines):
        merged = "".join(rebuilt_lines)

    # Restore interactivity, classic unbuilt place textures, pine forests,
    # Old Airport ground/terminal art, and 4.07-incompatible `skins:` blocks
    # driven declaratively from `content/classic_407_room0_overlay.json`:
    # 1. Remove `first_furniture_workshop_place` & `second_furniture_workshop_place`
    #    from `drawing.passive` so 4.07 hit-testing and bulldozer bubbles work;
    #    uncomment `- airport_back` in `drawing.passive` & layer offsets for
    #    `airport_back` (-1) and `airport_repair_*` (1).
    # 2. Align `airport_terminal_stage1` `road_links` (`road_west: y: -4`) to
    #    `airport_road (39, 70)` and restore classic multi-layer `complex_objects`
    #    for Airport & Western Furniture Factory (preserving `- forest:` & `- road:`
    #    layers and fixing +7-tile anchor bugs on `*_furniture_workshop_stage1_bg`).
    # 3. Universally unwrap post-4.07 `skins: default: subitems:` blocks inside
    #    `drawing.complex_objects` (`postal_center`, `distribution_postal_point`,
    #    `city_market`, etc.) to direct `subitems:` with authentic classic art.
    # 4. Activate all 48 synthetic places + 2 synthetic decors + 6 existing
    #    unspawned Room-0 decors in `drawing.auto_build_place`.
    unpassived_places = 0
    passive_decors_added = 0
    drawing_blocks_restored = 0
    skins_blocks_unwrapped = 0
    dp = CLASSIC_407_DRAWINGS_PATCHES
    classic_unpassive_set = (
        frozenset(str(x) for x in dp.get("unpassive_places", ()))
        | frozenset(CLASSIC_407_NEUTERED_DECOR_PLACES.keys())
        | CLASSIC_407_RING_ROAD_PLACES
        | CLASSIC_407_RING_ROAD_BACK_DECORS
        | adapted_building_places
        | adapted_clickable_places
    )
    classic_uncomment_lines: dict[str, str] = {
        str(k): str(v) for k, v in dp.get("uncomment_lines", {}).items()
    }
    road_links_overrides: dict[str, str] = {
        str(k): str(v) for k, v in dp.get("road_links_overrides", {}).items()
    }
    road_links_clones: dict[str, str] = {
        str(dst_k): str(src_k) for dst_k, src_k in dp.get("road_links_clones", {}).items()
    }
    complex_objects_overrides: dict[str, str] = {
        str(k): str(v) for k, v in dp.get("complex_objects_overrides", {}).items()
    }
    complex_objects_texture_swaps: dict[str, dict[str, str]] = {
        str(k): {str(sk): str(sv) for sk, sv in v.items()}
        for k, v in dp.get("complex_objects_texture_swaps", {}).items()
    }
    complex_objects_inject_if_missing: list[dict[str, str]] = [
        {
            "key": str(item["key"]),
            "before_key": str(item["before_key"]),
            "block": str(item["block"]),
        }
        for item in dp.get("complex_objects_inject_if_missing", ())
    ]
    skins_classic_textures: dict[str, str] = {
        str(k): str(v) for k, v in dp.get("skins_unwrap_classic_textures", {}).items()
    }
    complex_objects_clones: dict[str, str] = {
        str(dst_k): str(src_k) for dst_k, src_k in dp.get("complex_objects_clones", {}).items()
    }

    # Pre-scan `drawing.complex_objects` and `drawing.auto_build_place` so
    # idempotency checks never collide with same-named keys in other sections.
    required_auto_build_places: tuple[str, ...] = tuple(
        dict.fromkeys(
            [
                *(str(sp["type_name"]) for sp in CLASSIC_407_SYNTHETIC_MAP_PLACES),
                *(str(sp["type_name"]) for sp in CLASSIC_407_SYNTHETIC_MAP_DECORS if sp.get("auto_build", True)),
                *CLASSIC_407_ACTIVATE_EXISTING_AUTO_BUILD_PLACES,
            ]
        )
    )
    active_auto_build_places: set[str] = set()
    active_r1_auto_build_places: set[str] = set()
    active_passive_entries: set[str] = set()
    has_r1_abp_subsec = False
    existing_complex_keys: set[str] = set()
    r1_project_complex_blocks: dict[str, list[str]] = {}
    companion_single_secs = ("custom_build_icons", "custom_buy_build_icons", "layer_adjustment")
    companion_block_secs = ("popup_offset_correction", "road_links")
    existing_companion_keys: dict[str, set[str]] = {
        sec: set() for sec in (*companion_single_secs, *companion_block_secs)
    }
    companion_last_src_line: dict[str, dict[str, int]] = {
        sec: {} for sec in (*companion_single_secs, *companion_block_secs)
    }
    companion_single_vals: dict[str, dict[str, str]] = {
        sec: {} for sec in companion_single_secs
    }
    _scan_in_drawing = False
    _scan_subsec = ""
    _scan_proj_key = ""
    _scan_back_key = ""
    r1_back_complex_blocks: dict[str, list[str]] = {}
    draw_lines = merged.splitlines(keepends=True)
    for _li, _ln in enumerate(draw_lines):
        if _ln.startswith("drawing:"):
            _scan_in_drawing = True
            _scan_subsec = ""
            _scan_proj_key = ""
            _scan_back_key = ""
            continue
        if _scan_in_drawing and _ln and not _ln[0].isspace() and not _ln.startswith("#") and ":" in _ln:
            _scan_in_drawing = False
            _scan_subsec = ""
            _scan_proj_key = ""
            _scan_back_key = ""
            continue
        if _scan_in_drawing:
            if _ln.startswith("  ") and not _ln.startswith("    ") and ":" in _ln and not _ln.lstrip().startswith("#") and not _ln.lstrip().startswith("-"):
                _scan_subsec = _ln.split("#", 1)[0].strip().rstrip(":")
                if _scan_subsec == "auto_build_place_room_1":
                    has_r1_abp_subsec = True
                _scan_proj_key = ""
                _scan_back_key = ""
            elif _scan_subsec == "auto_build_place":
                _s = _ln.strip()
                if _s.startswith("- "):
                    _abp_nm = _s[2:].split("#", 1)[0].strip().strip('"').strip("'").split(":", 1)[0]
                    if _abp_nm:
                        active_auto_build_places.add(_abp_nm)
            elif _scan_subsec == "auto_build_place_room_1":
                _s = _ln.strip()
                if _s.startswith("- "):
                    _abp_nm = _s[2:].split("#", 1)[0].strip().strip('"').strip("'").split(":", 1)[0]
                    if _abp_nm:
                        active_r1_auto_build_places.add(_abp_nm)
            elif _scan_subsec == "passive":
                _s = _ln.strip()
                if _s.startswith("- "):
                    _p_nm = _s[2:].split("#", 1)[0].strip().strip('"').strip("'").split(":", 1)[0]
                    if _p_nm:
                        active_passive_entries.add(_p_nm)
            elif _scan_subsec == "complex_objects":
                if (
                    _ln.startswith("    ")
                    and not _ln.startswith("      ")
                    and ":" in _ln
                    and not _ln.lstrip().startswith("#")
                ):
                    _ck = _ln.strip().split(":", 1)[0].strip()
                    existing_complex_keys.add(_ck)
                    if "_project_" in _ck:
                        _scan_proj_key = _ck
                        _scan_back_key = ""
                        r1_project_complex_blocks[_ck] = [_ln]
                    elif _ck.endswith("_back"):
                        _scan_back_key = _ck
                        _scan_proj_key = ""
                        r1_back_complex_blocks[_ck] = [_ln]
                    else:
                        _scan_proj_key = ""
                        _scan_back_key = ""
                elif _scan_proj_key:
                    r1_project_complex_blocks[_scan_proj_key].append(_ln)
                elif _scan_back_key:
                    r1_back_complex_blocks[_scan_back_key].append(_ln)
            elif _scan_subsec in existing_companion_keys:
                if (
                    _ln.startswith("    ")
                    and not _ln.startswith("      ")
                    and ":" in _ln
                    and not _ln.lstrip().startswith("#")
                ):
                    _ck, _rest = _ln.strip().split(":", 1)
                    _ck = _ck.strip()
                    existing_companion_keys[_scan_subsec].add(_ck)
                    if (
                        "_project_" in _ck
                        or _scan_subsec == "road_links"
                        or (_scan_subsec == "custom_build_icons" and (
                            _ck == "mining_quarry_stage4" or _ck.startswith("unlocked_")
                        ))
                    ):
                        companion_last_src_line[_scan_subsec][_ck] = _li
                        if _scan_subsec in companion_single_vals:
                            companion_single_vals[_scan_subsec][_ck] = _rest.strip()
    missing_auto_build_places = [
        nm for nm in required_auto_build_places if nm not in active_auto_build_places
    ]
    missing_passive_decors = [
        nm for nm in CLASSIC_407_DECOR_HIDE_REWIRE
        if nm in active_auto_build_places and nm not in active_passive_entries
    ]
    inject_by_before: dict[str, list[dict[str, str]]] = {}
    for item in complex_objects_inject_if_missing:
        if item["key"] not in existing_complex_keys:
            inject_by_before.setdefault(item["before_key"], []).append(item)

    # Data-driven Room-1 stage-aligned `complex_objects` & companion-section cloning:
    # rev-83782 renamed Room-1 classic stages to `<base>_project_buildsite..stage3`,
    # shifting stage indices (+1 for logistics center/bridges/tunnels where
    # `project_buildsite` holds `_place` art and `project_stage1` holds `_buildsite`
    # + `object_places:`; -1 for stations/train_works/platinum; -2 for water_well1/2;
    # YAML aliases for oil_station2/water_well2). Infer each `_project_*` block's true
    # classic target directly from its own YAML merge alias or first `stage_textures`
    # entry (zero hand-coded offset tables), and mirror that map into companion
    # sections (`custom_build_icons`, `custom_buy_build_icons`, `layer_adjustment`,
    # `popup_offset_correction`).
    def _infer_r1_classic_stage(base: str, blk_lines: list[str]) -> str | None:
        blk_txt = "".join(blk_lines)
        am = re.search(r"<<:\s*\*([A-Za-z0-9_]+)", blk_txt)
        if am:
            anc = am.group(1)
            if "_project_" in anc:
                return None
            m_st = re.search(r"_(buildsite|place|stage\d+)(?:_complex)?$", anc)
            if m_st:
                return f"{base}_{m_st.group(1)}"
        in_st = False
        first_tex: str | None = None
        for bl in blk_lines:
            s = bl.strip()
            if s.startswith("stage_textures:"):
                in_st = True
                continue
            if in_st and re.match(r"^(animations|object_places|sound):", s):
                break
            if in_st:
                tm = re.match(r'^-\s+"([^"]+)"', s)
                if tm:
                    first_tex = tm.group(1)
                    break
        if not first_tex:
            return None
        m_st = re.search(r"_(place|buildsite|stage\d+)(?:_|$)", first_tex)
        if m_st:
            return f"{base}_{m_st.group(1)}"
        return base

    r1_base_set: set[str] = {
        nm[:-5] for nm in active_r1_auto_build_places if nm.endswith("_back")
    }
    r1_base_set.update(
        nm[:-6] for nm in r1_zone_unlock_places if nm.endswith("_place")
    )
    if r1_scan is not None:
        r1_base_set.update(
            nm[:-6] for nm in r1_scan["r1_places"] if nm.endswith("_place")
        )
    r1_classic_bases = sorted(r1_base_set)
    r1_inferred_dst_to_src: dict[str, str] = {}
    for base in r1_classic_bases:
        proj_keys = [
            f"{base}_project_{s}"
            for s in ("buildsite", "stage1", "stage2", "stage3")
            if f"{base}_project_{s}" in r1_project_complex_blocks
        ]
        base_dst_to_src: dict[str, str] = {}
        if proj_keys:
            proj_to_inferred: dict[str, str | None] = {}
            for pk in proj_keys:
                inferred = _infer_r1_classic_stage(base, r1_project_complex_blocks[pk])
                proj_to_inferred[pk] = inferred
                if inferred and inferred not in base_dst_to_src:
                    base_dst_to_src[inferred] = pk
            # Handle collapsed multi-stage art where later `_project_stageN` blocks
            # reuse an earlier stage texture (e.g., `diamond_mining_equipment` reuses
            # `_stage1_1_v1` for stages 2..3; `mining_quarry` squashed stages into
            # `stage6_new2_v1`). Do NOT cross-fill lower stages from buildsite blocks
            # (e.g. `coal_mining_equipment_stage1` has its own native `stage1_v1` flat
            # sprite while `coal_mining_equipment_project_stage1..3` alias `buildsite`).
            for pk in proj_keys:
                inferred = proj_to_inferred[pk]
                psuf = pk[len(base) + len("_project_") :]
                if inferred is not None and base_dst_to_src.get(inferred) != pk:
                    if inferred == f"{base}_buildsite" and psuf.startswith("stage"):
                        if f"{base}_{psuf}" in existing_complex_keys or (
                            r1_scan is not None
                            and r1_scan["objs"].get(f"{base}_{psuf}", {}).get("image") == f"{base}_{psuf}"
                        ):
                            continue
                    fallback_dst = f"{base}_{psuf}"
                    if (
                        fallback_dst not in existing_complex_keys
                        and fallback_dst not in base_dst_to_src
                        and not any(
                            v == base for v in proj_to_inferred.values()
                        )
                    ):
                        base_dst_to_src[fallback_dst] = pk
            # `mining_quarry` classic chain spans `buildsite` + `stage2..stage7`, while
            # rev-83782 squashed all 4 `_project_*` blocks onto `mining_quarry_stage6_new2_v1`.
            if base == "mining_quarry":
                p_bs = f"{base}_project_buildsite"
                p_s3 = f"{base}_project_stage3"
                if p_bs in r1_project_complex_blocks:
                    base_dst_to_src[f"{base}_buildsite"] = p_bs
                if p_s3 in r1_project_complex_blocks:
                    for qn in (2, 3, 4, 5, 6, 7):
                        base_dst_to_src[f"{base}_stage{qn}"] = p_s3

        for dst_k, src_k in base_dst_to_src.items():
            r1_inferred_dst_to_src[dst_k] = src_k
            if dst_k not in existing_complex_keys:
                complex_objects_clones.setdefault(dst_k, src_k)

        if r1_scan is not None:
            bs_k = f"{base}_buildsite"
            bs_real_k = f"{base}_buildsite_real"
            if (
                bs_real_k in r1_scan["objs"]
                and bs_real_k not in existing_complex_keys
                and bs_real_k not in complex_objects_clones
            ):
                if bs_k in base_dst_to_src:
                    complex_objects_clones[bs_real_k] = base_dst_to_src[bs_k]
                elif bs_k in existing_complex_keys:
                    complex_objects_clones[bs_real_k] = bs_k

    r1_abp_drop = {"free_pipe152"}
    if r1_scan is not None:
        for place_nm, p_meta in sorted(r1_scan["r1_places"].items()):
            if p_meta["superclass"] != "building_place" or not place_nm.endswith("_place"):
                continue
            base = place_nm[:-6]
            back_nm = r1_scan["r1_backs"].get(place_nm)
            if back_nm:
                r1_abp_drop.add(back_nm)
            if place_nm not in existing_complex_keys and place_nm not in complex_objects_clones:
                if (
                    place_nm == "mining_oil_station2_place"
                    and "mining_oil_station1_back" in existing_complex_keys
                ):
                    complex_objects_clones[place_nm] = "mining_oil_station1_back"
                elif (
                    back_nm
                    and back_nm in r1_back_complex_blocks
                    and f"{base}_place" in "".join(r1_back_complex_blocks[back_nm])
                ):
                    complex_objects_clones[place_nm] = back_nm

    clones_by_src: dict[str, list[str]] = {}
    for dst_k, src_k in complex_objects_clones.items():
        if dst_k not in existing_complex_keys:
            clones_by_src.setdefault(src_k, []).append(dst_k)

    # Apply the explicit road link clones and mirror the inferred Room-1 stage map
    # into its companion drawing sections. Preserve any existing destination key.
    custom_build_icons_explicit_after: dict[str, list[tuple[str, str]]] = {
        "mining_quarry_stage4": [
            ("mining_quarry_stage5", ' "mining_quarry_stage5_icon"'),
            ("mining_quarry_stage6", ' "mining_quarry_stage6_icon"'),
            ("mining_quarry_stage7", ' "mining_quarry_stage7_icon"'),
        ],
    }
    custom_build_icons_explicit_keys = {
        dst_k
        for pairs in custom_build_icons_explicit_after.values()
        for dst_k, _val in pairs
    }
    companion_clones_by_src: dict[str, dict[str, list[str]]] = {
        sec: {} for sec in (*companion_single_secs, *companion_block_secs)
    }
    for sec in (*companion_single_secs, *companion_block_secs):
        ex_sec = existing_companion_keys[sec]
        last_sec = companion_last_src_line[sec]
        if sec == "custom_build_icons" and r1_scan is not None:
            for name, obj in r1_scan["objs"].items():
                if obj["superclass"] == "unlocked_spacecraft_prototype_place":
                    original = obj["image"].removesuffix("_buildsite") + "_place"
                    if original in last_sec and name not in ex_sec:
                        companion_clones_by_src[sec].setdefault(original, []).append(name)
        if sec == "road_links":
            for dst_k, src_k in road_links_clones.items():
                if dst_k not in ex_sec and src_k in last_sec:
                    companion_clones_by_src[sec].setdefault(src_k, []).append(dst_k)
            continue
        for dst_k, src_k in r1_inferred_dst_to_src.items():
            if dst_k in ex_sec:
                continue
            if sec == "custom_build_icons" and dst_k in custom_build_icons_explicit_keys:
                continue
            if src_k in last_sec:
                companion_clones_by_src[sec].setdefault(src_k, []).append(dst_k)
        # Handle any extra `<base>_project_stage4` keys present in companion sections
        # (e.g., `mining_train_works_project_stage4: -1` in `layer_adjustment`).
        for src_k in list(last_sec):
            for base in r1_classic_bases:
                if src_k.startswith(f"{base}_project_"):
                    suf = src_k[len(base) + len("_project_") :]
                    if suf == "stage4":
                        dst4 = f"{base}_stage4"
                        if dst4 not in ex_sec and dst4 not in r1_inferred_dst_to_src:
                            companion_clones_by_src[sec].setdefault(src_k, []).append(dst4)
        # In `custom_build_icons`, bridges/tunnels sometimes omit `_project_stage1` while
        # storing `"<base>_buildsite_icon"` directly on `<base>_project_buildsite`.
        if sec == "custom_build_icons":
            vals = companion_single_vals[sec]
            for base in r1_classic_bases:
                bs_dst = f"{base}_buildsite"
                if bs_dst in ex_sec:
                    continue
                if any(bs_dst in ds for ds in companion_clones_by_src[sec].values()):
                    continue
                pb_k = f"{base}_project_buildsite"
                if pb_k in vals and "_buildsite" in vals[pb_k]:
                    companion_clones_by_src[sec].setdefault(pb_k, []).append(bs_dst)

    r1_abp_uncomment = {
        "industrial_complex_port_dock1",
        "industrial_complex_port_dock2",
        "industrial_complex_port_dock3",
    }
    required_r1_auto_build_places: list[str] = []
    if r1_scan is not None:
        r1_objs = r1_scan["objs"]
        effective_complex_keys = existing_complex_keys | set(complex_objects_clones)
        for zu_cls in r1_zone_unlock_places:
            if "_project_" in zu_cls or zu_cls not in r1_scan["r1_places"]:
                raise ValueError(
                    f"Insufficient Room-1 source evidence for zone unlock build_place_class '{zu_cls}'"
                )
        for place_nm, p_meta in sorted(r1_scan["r1_places"].items()):
            back_nm = r1_scan["r1_backs"].get(place_nm)
            is_clickable_bp = p_meta["superclass"] == "building_place"
            if back_nm and not is_clickable_bp and back_nm not in required_r1_auto_build_places:
                required_r1_auto_build_places.append(back_nm)
            if place_nm not in required_r1_auto_build_places:
                required_r1_auto_build_places.append(place_nm)
            p_targets = p_meta["targets"]
            if not p_targets:
                raise ValueError(
                    f"Insufficient Room-1 source evidence: landmark '{place_nm}' has no target buildsite"
                )
            if is_clickable_bp:
                if place_nm not in effective_complex_keys and not p_meta["image"]:
                    raise ValueError(
                        f"Insufficient Room-1 source evidence: clickable building_place '{place_nm}' has no drawing binding"
                    )
            elif back_nm is not None:
                b_meta = r1_objs[back_nm]
                if back_nm not in effective_complex_keys and not b_meta["image"]:
                    raise ValueError(
                        f"Insufficient Room-1 source evidence: background '{back_nm}' has no drawing binding"
                    )
            elif place_nm not in effective_complex_keys and not p_meta["image"]:
                raise ValueError(
                    f"Insufficient Room-1 source evidence: landmark '{place_nm}' has neither back decor nor drawing binding"
                )
            visited_stages: set[str] = set()
            stage_queue = list(p_targets)
            while stage_queue:
                st_nm = stage_queue.pop(0)
                if st_nm in visited_stages:
                    continue
                visited_stages.add(st_nm)
                st_meta = r1_objs.get(st_nm)
                if (
                    st_meta is None
                    or st_meta["level"] >= DISABLED_PLACE_LEVEL
                    or DISABLED_PLACE_ROOM_ID in st_meta["rooms"]
                ):
                    raise ValueError(
                        f"Insufficient Room-1 source evidence: target/stage '{st_nm}' for '{place_nm}' is missing or disabled"
                    )
                if st_nm not in effective_complex_keys and not st_meta["image"]:
                    raise ValueError(
                        f"Insufficient Room-1 source evidence: stage '{st_nm}' for '{place_nm}' has no drawing binding"
                    )
                if back_nm is not None and st_nm == p_targets[0] and st_nm not in effective_complex_keys:
                    raise ValueError(
                        f"Insufficient Room-1 source evidence: classic Room-1 buildsite '{st_nm}' for '{place_nm}' lacks complex_objects binding"
                    )
                nxt = st_meta["produce"]
                if nxt:
                    stage_queue.append(nxt)
    missing_r1_auto_build_places = [
        nm
        for nm in required_r1_auto_build_places
        if nm not in active_r1_auto_build_places and nm not in r1_abp_uncomment
    ]
    r0_abp_drop = CLASSIC_407_RING_ROAD_BACK_DECORS
    r0_abp_fixed = 0
    seen_emitted_r0_abp: set[str] = set()
    r1_abp_fixed = 0
    seen_emitted_r1_abp: set[str] = set()

    # Sync animation metadata with `CLASSIC_407_3RD_GEN_ART_OVERRIDES` and static
    # Room-1 sprites lacking `.sqf` / animation plists (`platinum_excavator` only
    # ships static `platinum_excavator_v1.png` plus a `13x13` `_no_ff` stub):
    art_3rd_drop_has_animation = frozenset({"log_hut", "burger_joint", "platinum_excavator"})
    art_3rd_drop_no_first_frame = frozenset({
        "machine_shop",
        "blamco_inc",
        "solar_power",
        "solar_power_real",
        "thermal_power",
        "thermal_power_real",
        "platinum_excavator",
    })
    art_3rd_drop_sqf_texture = frozenset({"platinum_excavator"})
    art_3rd_custom_anim_drop = frozenset({"burger_joint"})
    art_3rd_custom_anim_stages: dict[str, tuple[int, ...]] = {
        "machine_shop_new": (2, 3),
        "blamco_inc_new": (2, 3),
    }
    art_3rd_anim_synced = 0

    auto_build_places_added = 0
    complex_objects_cloned = 0
    companion_entries_cloned = 0
    in_drawing_sec = False
    cur_drawing_subsec = ""
    cur_complex_blk_key = ""
    in_rb_passive_comment_block = False
    draw_rebuilt: list[str] = []
    idx = 0
    n_lines = len(draw_lines)
    while idx < n_lines:
        ln = draw_lines[idx]
        if ln.startswith("drawing:"):
            in_drawing_sec = True
            cur_drawing_subsec = ""
            cur_complex_blk_key = ""
            draw_rebuilt.append(ln)
            if missing_r1_auto_build_places and not has_r1_abp_subsec:
                eol = "\r\n" if ln.endswith("\r\n") else "\n"
                draw_rebuilt.append(f"  auto_build_place_room_1:{eol}")
                for abp_nm in missing_r1_auto_build_places:
                    draw_rebuilt.append(f'    - "{abp_nm}"{eol}')
                    active_r1_auto_build_places.add(abp_nm)
                    seen_emitted_r1_abp.add(abp_nm)
                    r1_abp_fixed += 1
                missing_r1_auto_build_places = []
            idx += 1
            continue
        if in_drawing_sec and ln and not ln[0].isspace() and not ln.startswith("#") and ":" in ln:
            in_drawing_sec = False
            cur_drawing_subsec = ""
            cur_complex_blk_key = ""
        if (
            in_drawing_sec
            and ln.startswith("  ")
            and not ln.startswith("    ")
            and ":" in ln
            and not ln.lstrip().startswith("#")
            and not ln.lstrip().startswith("-")
        ):
            cur_drawing_subsec = ln.split("#", 1)[0].strip().rstrip(":")
            cur_complex_blk_key = ""
            draw_rebuilt.append(ln)
            if cur_drawing_subsec == "auto_build_place" and missing_auto_build_places:
                eol = "\r\n" if ln.endswith("\r\n") else "\n"
                for abp_nm in missing_auto_build_places:
                    draw_rebuilt.append(f'    - "{abp_nm}"{eol}')
                    seen_emitted_r0_abp.add(abp_nm)
                    auto_build_places_added += 1
                missing_auto_build_places = []
            elif cur_drawing_subsec == "auto_build_place_room_1" and missing_r1_auto_build_places:
                eol = "\r\n" if ln.endswith("\r\n") else "\n"
                for abp_nm in missing_r1_auto_build_places:
                    draw_rebuilt.append(f'    - "{abp_nm}"{eol}')
                    active_r1_auto_build_places.add(abp_nm)
                    seen_emitted_r1_abp.add(abp_nm)
                    r1_abp_fixed += 1
                missing_r1_auto_build_places = []
            elif cur_drawing_subsec == "passive" and missing_passive_decors:
                eol = "\r\n" if ln.endswith("\r\n") else "\n"
                for pd_nm in missing_passive_decors:
                    draw_rebuilt.append(f'    - "{pd_nm}"{eol}')
                    passive_decors_added += 1
                missing_passive_decors = []
            idx += 1
            continue
        if in_drawing_sec and cur_drawing_subsec == "auto_build_place":
            s_r0 = ln.strip()
            if s_r0.startswith("- "):
                nm_r0 = s_r0[2:].split("#", 1)[0].strip().strip('"').strip("'").split(":", 1)[0].strip()
                if nm_r0 in r0_abp_drop or nm_r0 in seen_emitted_r0_abp:
                    r0_abp_fixed += 1
                    idx += 1
                    continue
                if nm_r0:
                    seen_emitted_r0_abp.add(nm_r0)
        if in_drawing_sec and cur_drawing_subsec == "auto_build_place_room_1":
            s_r1 = ln.strip()
            if s_r1.startswith("- "):
                nm_r1 = s_r1[2:].split("#", 1)[0].strip().strip('"').strip("'").split(":", 1)[0]
                if nm_r1 in r1_abp_drop or nm_r1 in seen_emitted_r1_abp:
                    r1_abp_fixed += 1
                    idx += 1
                    continue
                if nm_r1:
                    seen_emitted_r1_abp.add(nm_r1)
            elif s_r1.startswith("# - "):
                nm_r1 = s_r1[4:].split("#", 1)[0].strip().strip('"').strip("'").split(":", 1)[0]
                if (
                    nm_r1 in r1_abp_uncomment
                    and nm_r1 not in active_r1_auto_build_places
                    and nm_r1 not in seen_emitted_r1_abp
                ):
                    eol = "\r\n" if ln.endswith("\r\n") else "\n"
                    draw_rebuilt.append(f'    - "{nm_r1}"{eol}')
                    active_r1_auto_build_places.add(nm_r1)
                    seen_emitted_r1_abp.add(nm_r1)
                    r1_abp_fixed += 1
                    idx += 1
                    continue
        if in_drawing_sec and cur_drawing_subsec == "sqf_texture" and ln.lstrip().startswith("- "):
            sqf_name = ln.lstrip()[2:].split("#", 1)[0].strip().strip('"').strip("'").split(":", 1)[0].strip()
            if sqf_name in art_3rd_drop_sqf_texture:
                art_3rd_anim_synced += 1
                idx += 1
                continue
        if in_drawing_sec and cur_drawing_subsec == "has_animation" and ln.lstrip().startswith("- "):
            ha_name = ln.lstrip()[2:].split("#", 1)[0].strip().strip('"').strip("'").split(":", 1)[0].strip()
            if ha_name in art_3rd_drop_has_animation:
                art_3rd_anim_synced += 1
                idx += 1
                continue
        if in_drawing_sec and cur_drawing_subsec == "has_no_first_frame" and ln.lstrip().startswith("- "):
            nff_name = ln.lstrip()[2:].split("#", 1)[0].strip().strip('"').strip("'").split(":", 1)[0].strip()
            if nff_name in art_3rd_drop_no_first_frame:
                art_3rd_anim_synced += 1
                idx += 1
                continue
        if (
            in_drawing_sec
            and cur_drawing_subsec == "custom_animated_stages"
            and ln.startswith("    ")
            and not ln.startswith("      ")
            and ln.rstrip().endswith(":")
            and not ln.lstrip().startswith("#")
        ):
            cas_key = ln.strip()[:-1]
            if cas_key in art_3rd_custom_anim_drop:
                end_i = idx + 1
                while end_i < n_lines and draw_lines[end_i].startswith("      "):
                    end_i += 1
                art_3rd_anim_synced += 1
                idx = end_i
                continue
            if cas_key in art_3rd_custom_anim_stages:
                eol = "\r\n" if ln.endswith("\r\n") else "\n"
                end_i = idx + 1
                while end_i < n_lines and draw_lines[end_i].startswith("      "):
                    end_i += 1
                existing_blk = "".join(draw_lines[idx:end_i])
                desired_blk = f"    {cas_key}:{eol}" + "".join(
                    f"      - {st}{eol}" for st in art_3rd_custom_anim_stages[cas_key]
                )
                if existing_blk != desired_blk:
                    draw_rebuilt.append(desired_blk)
                    art_3rd_anim_synced += 1
                else:
                    draw_rebuilt.append(existing_blk)
                idx = end_i
                continue
        if in_drawing_sec and cur_drawing_subsec in ("layer_adjustment", "passive", "gui_features_groups"):
            stripped_ln = ln.strip()
            if stripped_ln in classic_uncomment_lines:
                eol = "\r\n" if ln.endswith("\r\n") else "\n"
                draw_rebuilt.append(classic_uncomment_lines[stripped_ln] + eol)
                drawing_blocks_restored += 1
                idx += 1
                continue
        if in_drawing_sec and cur_drawing_subsec == "passive":
            stripped_p = ln.strip()
            if stripped_p.startswith("# - ") and "#research_base start" in stripped_p:
                in_rb_passive_comment_block = True
            if in_rb_passive_comment_block and stripped_p.startswith("# - "):
                indent = ln[: len(ln) - len(ln.lstrip())]
                eol = "\r\n" if ln.endswith("\r\n") else ("\n" if ln.endswith("\n") else "")
                body_p = stripped_p[2:]
                draw_rebuilt.append(f"{indent}{body_p}{eol}")
                drawing_blocks_restored += 1
                if "#research_base end" in stripped_p:
                    in_rb_passive_comment_block = False
                idx += 1
                continue
            if ln.lstrip().startswith("- "):
                p_name = ln.lstrip()[2:].split("#", 1)[0].strip().strip('"').strip("'").split(":", 1)[0].strip()
                if p_name in classic_unpassive_set:
                    unpassived_places += 1
                    idx += 1
                    continue
        if (
            in_drawing_sec
            and cur_drawing_subsec == "road_links"
            and ln.startswith("    ")
            and not ln.startswith("      ")
            and ln.rstrip().endswith(":")
        ):
            rl_key = ln.strip()[:-1]
            if rl_key in road_links_overrides:
                eol = "\r\n" if ln.endswith("\r\n") else "\n"
                end_i = idx + 1
                while end_i < n_lines and (draw_lines[end_i].startswith("      ") or draw_lines[end_i].strip() == ""):
                    end_i += 1
                existing_blk = "".join(draw_lines[idx:end_i])
                desired_blk = road_links_overrides[rl_key].replace("\n", eol)
                if existing_blk.rstrip("\r\n") != desired_blk.rstrip("\r\n"):
                    draw_rebuilt.append(desired_blk)
                    drawing_blocks_restored += 1
                else:
                    draw_rebuilt.append(existing_blk)
                idx = end_i
                continue
        if (
            in_drawing_sec
            and cur_drawing_subsec == "complex_objects"
            and ln.startswith("    ")
            and not ln.startswith("      ")
            and ":" in ln
            and not ln.lstrip().startswith("#")
        ):
            blk_key = ln.strip().split(":", 1)[0].strip()
            cur_complex_blk_key = blk_key
            if blk_key in inject_by_before:
                eol = "\r\n" if ln.endswith("\r\n") else "\n"
                for item in inject_by_before.pop(blk_key):
                    if item["key"] not in existing_complex_keys:
                        draw_rebuilt.append(item["block"].replace("\n", eol))
                        existing_complex_keys.add(item["key"])
                        drawing_blocks_restored += 1
            if ln.rstrip().endswith(":") and blk_key in complex_objects_overrides:
                eol = "\r\n" if ln.endswith("\r\n") else "\n"
                end_i = idx + 1
                while end_i < n_lines and (draw_lines[end_i].startswith("      ") or draw_lines[end_i].strip() == ""):
                    end_i += 1
                existing_blk = "".join(draw_lines[idx:end_i])
                desired_blk = complex_objects_overrides[blk_key].replace("\n", eol)
                if existing_blk.rstrip("\r\n") != desired_blk.rstrip("\r\n"):
                    draw_rebuilt.append(desired_blk)
                    drawing_blocks_restored += 1
                else:
                    draw_rebuilt.append(existing_blk)
                idx = end_i
                continue
            # Universal `skins: default: subitems:` unwrapper for 4.07 compatibility
            # (`postal_center`, `distribution_postal_point`, `city_market`, etc.).
            if (
                ln.rstrip().endswith(":")
                and idx + 1 < n_lines
                and draw_lines[idx + 1].rstrip("\r\n") == "      skins:"
            ):
                end_i = idx + 1
                while end_i < n_lines and (draw_lines[end_i].startswith("      ") or draw_lines[end_i].strip() == ""):
                    end_i += 1
                blk_slice = draw_lines[idx:end_i]
                unwrapped_sub: list[str] = []
                in_default_skin = False
                for bl in blk_slice[2:]:
                    if bl.startswith("        ") and not bl.startswith("          ") and bl.rstrip().endswith(":"):
                        skin_name = bl.strip()[:-1]
                        in_default_skin = skin_name == "default"
                        continue
                    if in_default_skin:
                        if bl.strip() == "":
                            unwrapped_sub.append(bl)
                        elif bl.startswith("          "):
                            dedented = bl[4:]
                            for old_tex, new_tex in skins_classic_textures.items():
                                if f'"{old_tex}"' in dedented:
                                    dedented = dedented.replace(f'"{old_tex}"', f'"{new_tex}"')
                            unwrapped_sub.append(dedented)
                if unwrapped_sub:
                    draw_rebuilt.append(ln)
                    draw_rebuilt.extend(unwrapped_sub)
                    skins_blocks_unwrapped += 1
                    idx = end_i
                    continue
            if blk_key in clones_by_src:
                eol = "\r\n" if ln.endswith("\r\n") else "\n"
                end_i = idx + 1
                while end_i < n_lines and (draw_lines[end_i].startswith("      ") or draw_lines[end_i].strip() == ""):
                    end_i += 1
                body_lines = draw_lines[idx + 1 : end_i]
                draw_rebuilt.extend(draw_lines[idx:end_i])
                for dst_k in clones_by_src.pop(blk_key):
                    if dst_k not in existing_complex_keys:
                        draw_rebuilt.append(f"    {dst_k}:{eol}")
                        draw_rebuilt.extend(body_lines)
                        existing_complex_keys.add(dst_k)
                        complex_objects_cloned += 1
                idx = end_i
                continue
        if (
            in_drawing_sec
            and cur_drawing_subsec in companion_single_secs
            and ln.startswith("    ")
            and not ln.startswith("      ")
            and ":" in ln
            and not ln.lstrip().startswith("#")
        ):
            ck_single, val_single = ln.strip().split(":", 1)
            ck_single = ck_single.strip()
            sec_map = companion_clones_by_src[cur_drawing_subsec]
            has_sec_clone = (
                ck_single in sec_map
                and companion_last_src_line[cur_drawing_subsec].get(ck_single) == idx
            )
            has_explicit_cbi = (
                cur_drawing_subsec == "custom_build_icons"
                and ck_single in custom_build_icons_explicit_after
                and companion_last_src_line[cur_drawing_subsec].get(ck_single) == idx
            )
            if has_sec_clone or has_explicit_cbi:
                eol = "\r\n" if ln.endswith("\r\n") else "\n"
                draw_rebuilt.append(ln)
                ex_sec = existing_companion_keys[cur_drawing_subsec]
                if has_sec_clone:
                    for dst_k in sec_map.pop(ck_single):
                        if dst_k not in ex_sec:
                            draw_rebuilt.append(f"    {dst_k}:{val_single}{eol}")
                            ex_sec.add(dst_k)
                            companion_entries_cloned += 1
                if has_explicit_cbi:
                    for dst_k, dst_val in custom_build_icons_explicit_after.pop(ck_single):
                        if dst_k not in ex_sec:
                            draw_rebuilt.append(f"    {dst_k}:{dst_val}{eol}")
                            ex_sec.add(dst_k)
                            companion_entries_cloned += 1
                idx += 1
                continue
        if (
            in_drawing_sec
            and cur_drawing_subsec in companion_block_secs
            and ln.startswith("    ")
            and not ln.startswith("      ")
            and ":" in ln
            and not ln.lstrip().startswith("#")
        ):
            ck_blk = ln.strip().split(":", 1)[0].strip()
            sec_map = companion_clones_by_src[cur_drawing_subsec]
            if (
                ck_blk in sec_map
                and companion_last_src_line[cur_drawing_subsec].get(ck_blk) == idx
            ):
                eol = "\r\n" if ln.endswith("\r\n") else "\n"
                end_i = idx + 1
                while end_i < n_lines and (draw_lines[end_i].startswith("      ") or draw_lines[end_i].strip() == ""):
                    end_i += 1
                body_lines = draw_lines[idx + 1 : end_i]
                draw_rebuilt.extend(draw_lines[idx:end_i])
                ex_sec = existing_companion_keys[cur_drawing_subsec]
                for dst_k in sec_map.pop(ck_blk):
                    if dst_k not in ex_sec:
                        draw_rebuilt.append(f"    {dst_k}:{eol}")
                        draw_rebuilt.extend(body_lines)
                        ex_sec.add(dst_k)
                        companion_entries_cloned += 1
                idx = end_i
                continue
        if in_drawing_sec and cur_drawing_subsec == "complex_objects" and cur_complex_blk_key in complex_objects_texture_swaps:
            swaps = complex_objects_texture_swaps[cur_complex_blk_key]
            for old_tex, new_tex in swaps.items():
                if f'"{old_tex}"' in ln:
                    ln = ln.replace(f'"{old_tex}"', f'"{new_tex}"')
                    drawing_blocks_restored += 1
        draw_rebuilt.append(ln)
        idx += 1
    if unpassived_places or passive_decors_added or drawing_blocks_restored or skins_blocks_unwrapped or auto_build_places_added or complex_objects_cloned or companion_entries_cloned or r0_abp_fixed or r1_abp_fixed or art_3rd_anim_synced:
        merged = "".join(draw_rebuilt)

    # Ensure every A1 contract-assistance companion restored into a host
    # building's `key 117` (`sub_shop_department`) / `key 10050` ("建筑物") menu
    # also has a `related_names:` entry in `city_hierarchy_407.yml`.
    # 4.07 `sqc_city_shop::vfunc[27]` (`0x013a8ef0` -> `0x013f8ca0` -> `0x00c1c518`)
    # resolves each `key 10052` name through `related_names` (`framework + 1568`);
    # omitting it drops the card with "object info for type ... not found".
    contract_companion_related_names_added = 0
    a1_companion_names = tuple(
        sorted(
            nm
            for nm, (_dept, subcat) in CONTRACT_ASSIST_COMPANION_SHOP_RESTORE.items()
            if subcat is None
        )
    )
    if a1_companion_names:
        rn_lines = merged.splitlines(keepends=True)
        rn_start: int | None = None
        rn_end: int = len(rn_lines)
        for i, ln in enumerate(rn_lines):
            if rn_start is None:
                if ln.startswith("related_names:"):
                    rn_start = i
            elif ln and not ln[0].isspace() and not ln.startswith("#") and ":" in ln:
                rn_end = i
                break
        if rn_start is not None:
            existing_rn_keys: set[str] = set()
            existing_rn_members: set[str] = set()
            for ln in rn_lines[rn_start + 1 : rn_end]:
                m_k = re.match(r"^  ([^:\s#]+):\s*$", ln)
                if m_k:
                    existing_rn_keys.add(m_k.group(1))
                elif ln.startswith("    - "):
                    existing_rn_members.add(ln.strip()[2:].strip('"').strip("'"))
            missing_rn = [
                nm
                for nm in a1_companion_names
                if nm not in existing_rn_keys and nm not in existing_rn_members
            ]
            if missing_rn:
                eol = "\r\n" if rn_lines[rn_start].endswith("\r\n") else "\n"
                insert_at = rn_end
                while insert_at > rn_start + 1 and rn_lines[insert_at - 1].strip() == "":
                    insert_at -= 1
                injected_rn: list[str] = []
                for nm in missing_rn:
                    injected_rn.append(f"  {nm}:{eol}")
                    injected_rn.append(f'    - "{nm}"{eol}')
                    contract_companion_related_names_added += 1
                rn_lines[insert_at:insert_at] = injected_rn
                merged = "".join(rn_lines)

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
        "regional_train_gate_removed": bool(regional_train_gate_removed),
        "compat_aliases_injected": compat_aliases_injected,
        "unsurrogated_objects": unsurrogated_objects,
        "zone_unlocks_rewired": zone_unlocks_rewired,
        "room2_offline_adapted": room2_adapted,
        "unpassived_places": unpassived_places,
        "passive_decors_added": passive_decors_added,
        "drawing_blocks_restored": drawing_blocks_restored,
        "skins_blocks_unwrapped": skins_blocks_unwrapped,
        "complex_objects_cloned": complex_objects_cloned,
        "companion_entries_cloned": companion_entries_cloned,
        "auto_build_places_added": auto_build_places_added,
        "room0_abp_fixed": r0_abp_fixed,
        "room1_abp_fixed": r1_abp_fixed,
        "art_3rd_anim_synced": art_3rd_anim_synced,
        "hierarchy_blocks_uncommented": uncommented_h_lines,
        "contract_companion_related_names_added": contract_companion_related_names_added,
        "size": len(encoded),
    }


def _adapt_room0_prebuilt_beltway_roads(text: str) -> tuple[str, dict[str, int]]:
    """Convert Room-0 Ring Road ground & underwater-tunnel segments (`railroad -> "0" -> map`)
    to pre-built `type: "fake"` finished tiles matching Room-0 passenger railways and
    Room-1 pre-built tracks, while preserving all 38 `type: "building"` Ring Road hubs,
    bridges, and tunnel portals as well as `map.train` (`undersea_tunnel_quest`, pipelines).

    Idempotent on Pass 2: returns zero-change stats and byte-identical YAML.
    """
    lines = text.splitlines(keepends=True)
    default_eol = "\r\n" if lines and lines[0].endswith("\r\n") else "\n"
    stats = {
        "room0_prebuilt_beltway_templates": 0,
        "room0_prebuilt_beltway_tiles": 0,
    }

    tpl_anchor_re = re.compile(r"^\s*-\s*&([A-Za-z0-9_]+)\b")
    bw_tpl_name_re = re.compile(
        r"^(?:beltway_road_template(?:1[23]|8[4-9]|9[0-9]|10[0-6])"
        r"|beltway_(?:uw|vert|hor)_tunnel\d+_template"
        r"|template_vert_tunnel4_autobuild)$"
    )
    bw_tpl_ref_re = re.compile(
        r"<<:\s*\*(?:beltway_road_template(?:1[23]|8[4-9]|9[0-9]|10[0-6])"
        r"|beltway_(?:uw|vert|hor)_tunnel\d+_template"
        r"|template_vert_tunnel4_autobuild)\b"
    )
    bw_cls_match_re = re.compile(
        r'class:\s*["\']?beltway_(?:road|uw_tunnel|vert_tunnel|hor_tunnel|crossing)'
    )
    bw_road_bs_re = re.compile(
        r'(class:\s*["\']?)beltway_road_buildsite(1[23]|8[4-9]|9[0-9]|10[0134])(["\']?)'
    )
    bw_road_free_re = re.compile(
        r'(class:\s*["\']?)beltway_road(84|85|86|94)_free(["\']?)'
    )
    bw_vert_tunnel89_re = re.compile(
        r'(class:\s*["\']?)beltway_vert_tunnel([89])(?:_buildsite)?(["\']?)'
    )
    bw_tunnel_re = re.compile(
        r'(class:\s*["\']?)(beltway_(?:uw|vert|hor)_tunnel\d+)(?:_buildsite|_autobuild|_fake)(["\']?)'
    )
    type_line_re = re.compile(r'^(\s*(?:-\s+)?)type:\s*(["\']?)([A-Za-z0-9_]+)\2(\s*(?:#.*)?)$')
    pos_re = re.compile(r"(?<![a-z_])pos:\s*\[\s*(-?\d+)\s*,\s*(-?\d+)\s*\]")
    req_line_re = re.compile(r"^(\s*)require:\s*(.*)$")

    def _split_eol(s: str) -> tuple[str, str]:
        if s.endswith("\r\n"):
            return s[:-2], "\r\n"
        if s.endswith("\n"):
            return s[:-1], "\n"
        return s, ""

    def _rewrite_bw_class(body: str) -> str:
        body = bw_road_bs_re.sub(r"\1beltway_road\2\3", body)
        body = bw_road_free_re.sub(r"\1beltway_road\2\3", body)
        # `beltway_vert_tunnel8/9_buildsite` complete into `beltway_vert_tunnel4/5` (key 69);
        # `beltway_vert_tunnel8`/`9` finished classes do not exist in city_items_2_407.bin.
        body = bw_vert_tunnel89_re.sub(
            lambda m: f"{m.group(1)}beltway_vert_tunnel{'4' if m.group(2) == '8' else '5'}{m.group(3)}",
            body,
        )
        body = bw_tunnel_re.sub(r"\1\2\3", body)
        return body

    def _normalize_r0_bw_block(orig_block: list[str]) -> list[str]:
        new_block: list[str] = []
        has_fake_type = False
        skip_req_indent: int | None = None

        for raw_ln in orig_block:
            body, eol = _split_eol(raw_ln)
            eol = eol or default_eol
            stripped = body.lstrip()

            if stripped.startswith("#"):
                new_block.append(raw_ln)
                continue

            indent = len(body) - len(stripped)
            if skip_req_indent is not None:
                if stripped and indent > skip_req_indent:
                    continue
                skip_req_indent = None

            m_req = req_line_re.match(body)
            if m_req:
                rest = m_req.group(2).split("#", 1)[0].strip()
                if not rest:
                    skip_req_indent = len(m_req.group(1))
                continue

            body = _rewrite_bw_class(body)

            mt = type_line_re.match(body)
            if mt:
                if has_fake_type:
                    continue
                if mt.group(3) != "fake":
                    body = f'{mt.group(1)}type: "fake"{mt.group(4)}'
                has_fake_type = True

            new_block.append(body + eol)

        if not has_fake_type:
            insert_at = 1
            for k, ln in enumerate(new_block):
                if pos_re.search(ln):
                    insert_at = k + 1
                    break
            new_block.insert(insert_at, f'        type: "fake"{default_eol}')

        if new_block != orig_block:
            stats["room0_prebuilt_beltway_tiles"] += 1
        return new_block

    out_lines: list[str] = []
    in_templates = False
    cur_tpl_anchor: str | None = None
    cur_tpl_buf: list[str] = []

    def _flush_tpl() -> None:
        nonlocal cur_tpl_anchor, cur_tpl_buf
        if not cur_tpl_buf:
            return
        if cur_tpl_anchor and bw_tpl_name_re.match(cur_tpl_anchor):
            rebuilt_tpl: list[str] = []
            has_fake_type = False
            for ln in cur_tpl_buf:
                body, eol = _split_eol(ln)
                eol = eol or default_eol
                if body.lstrip().startswith("#"):
                    rebuilt_tpl.append(ln)
                    continue
                body = _rewrite_bw_class(body)
                mt = type_line_re.match(body)
                if mt:
                    if has_fake_type:
                        continue
                    if mt.group(3) != "fake":
                        body = f'{mt.group(1)}type: "fake"{mt.group(4)}'
                    has_fake_type = True
                rebuilt_tpl.append(body + eol)
            if not has_fake_type:
                insert_at = 1
                for k, ln in enumerate(rebuilt_tpl):
                    if not _split_eol(ln)[0].lstrip().startswith("#") and re.match(r"^\s*class:\s*", ln):
                        insert_at = k + 1
                        break
                rebuilt_tpl.insert(insert_at, f'    type: "fake"{default_eol}')
            if rebuilt_tpl != cur_tpl_buf:
                stats["room0_prebuilt_beltway_templates"] += 1
            out_lines.extend(rebuilt_tpl)
        else:
            out_lines.extend(cur_tpl_buf)
        cur_tpl_anchor = None
        cur_tpl_buf = []

    i = 0
    n = len(lines)
    in_railroad_sec = False
    in_railroad_room0 = False

    while i < n:
        ln = lines[i]
        body, _ = _split_eol(ln)

        if ln.startswith("railroad_templates:"):
            in_templates = True
            out_lines.append(ln)
            i += 1
            continue

        if in_templates:
            if ln and not ln[0].isspace() and not ln.startswith("#") and ":" in ln:
                _flush_tpl()
                in_templates = False
            else:
                ma = tpl_anchor_re.match(body)
                if ma:
                    _flush_tpl()
                    cur_tpl_anchor = ma.group(1)
                    cur_tpl_buf = [ln]
                elif cur_tpl_anchor is not None:
                    cur_tpl_buf.append(ln)
                else:
                    out_lines.append(ln)
                i += 1
                continue

        if ln.startswith("railroad:"):
            in_railroad_sec = True
            in_railroad_room0 = False
            out_lines.append(ln)
            i += 1
            continue
        if in_railroad_sec and ln and not ln[0].isspace() and not ln.startswith("#") and ":" in ln:
            in_railroad_sec = False
            in_railroad_room0 = False
            out_lines.append(ln)
            i += 1
            continue
        if in_railroad_sec and ln.startswith("  ") and not ln.startswith("    ") and ":" in ln and not ln.lstrip().startswith("#"):
            room_key = ln.strip().split(":", 1)[0].strip().strip('"').strip("'")
            in_railroad_room0 = room_key == "0"
            out_lines.append(ln)
            i += 1
            continue

        if in_railroad_room0 and re.match(r"^    map:\s*(?:#.*)?$", body):
            out_lines.append(ln)
            i += 1
            while i < n:
                ml = lines[i]
                mb, _ = _split_eol(ml)
                if mb.strip() and not mb.lstrip().startswith("#") and (len(mb) - len(mb.lstrip())) <= 4:
                    break

                if re.match(r"^      -\s+", mb):
                    blk = [ml]
                    j = i + 1
                    while j < n:
                        nl = lines[j]
                        nb, _ = _split_eol(nl)
                        if not nb.strip():
                            break
                        if re.match(r"^      -\s+", nb):
                            break
                        if nb.lstrip().startswith("#"):
                            if "---" in nb or re.match(r"^\s*#\s*-\s+(?:<<:|class:|type:)", nb):
                                break
                            blk.append(nl)
                            j += 1
                            continue
                        if (len(nb) - len(nb.lstrip())) <= 6:
                            break
                        blk.append(nl)
                        j += 1

                    is_building_item = any(
                        not _split_eol(x)[0].lstrip().startswith("#")
                        and re.match(r'^\s*(?:-\s+)?type:\s*["\']?building["\']?', _split_eol(x)[0])
                        for x in blk
                    )
                    is_bw_road_tile = not is_building_item and any(
                        not _split_eol(x)[0].lstrip().startswith("#")
                        and (bw_tpl_ref_re.search(_split_eol(x)[0]) or bw_cls_match_re.search(_split_eol(x)[0]))
                        for x in blk
                    )
                    if is_bw_road_tile:
                        out_lines.extend(_normalize_r0_bw_block(blk))
                    else:
                        out_lines.extend(blk)
                    i = j
                    continue

                out_lines.append(ml)
                i += 1
            continue

        out_lines.append(ln)
        i += 1

    _flush_tpl()
    return "".join(out_lines), stats


def _restore_beltway_route_links(text: str) -> str:
    """Restore all 20 classic 2018 Ring Road ground & underwater-tunnel sections
    (`beltway_road1..14` + `beltway_tunnel1..6`) that rev-83782 commented out when
    replacing them with post-2020 multi-stage projects, plus Hoover Bridge's route node
    and the shared Inlet underwater tunnel tags."""
    # All 20 replaced sections verified 0px against `beltway_road1..14_project_stage*`
    # and `beltway_tunnel1..6_project_stage*` (pre-2020 `#      -` overlaps stay commented).
    restored_positions: set[tuple[int, int]] = set()
    # road1..3, road7..8 (original 5 sections)
    restored_positions.update((-105, y) for y in (*range(18, 26), *range(55, 60)))
    restored_positions.update({(-87, 2), (-86, 1), *((x, 2) for x in range(-69, -64))})
    restored_positions.update((x, 176) for x in range(39, 44))
    restored_positions.update((x, 215) for x in range(16, 24))
    # road4 (Ying-Yang -> Guron/Novum)
    restored_positions.update({
        (-74, 119), (-73, 120), (-72, 120), (-72, 121), (-71, 122), (-70, 122), (-70, 123),
    })
    # road6 (Ring -> Hoover Bridge), Hoover Bridge building node, road5 (Hoover -> Novum)
    restored_positions.update((x, 177) for x in (*range(2, 9), 10))
    restored_positions.update({
        (-22, 169), (-23, 168), (-23, 167), (-24, 167), (-25, 166), (-25, 165), (-26, 165),
    })
    # road9..11 (Stone Tunnel Entry -> Rinofis -> Boomslang -> Suspension Bridge Exit -> Smart)
    restored_positions.update({(134, 116), (135, 115), (136, 114), (137, 113), (138, 112)})
    restored_positions.update((x, 90) for x in range(160, 168))
    restored_positions.update({(210, 68), (210, 67), (210, 66)})
    # road12..13 (Smart -> Greip Bridge -> Tunnel Exit 4)
    restored_positions.update((210, y) for y in range(31, 39))
    restored_positions.update({
        (206, 2), (205, 2), (204, 1), (204, 0), (203, 0), (202, -1), (202, -2),
    })
    # road14 (Poloz/Solar -> Tunnel Exit 1)
    restored_positions.update((-55, y) for y in range(-34, -26))
    # tunnel1..3 (Tunnel Exit 4 -> Coral Island -> Aquapolis -> Tunnel Exit 5)
    restored_positions.update((188 - k, -17 - k) for k in range(9))
    restored_positions.update({(148, -44), (146, -44), (145, -44), (144, -44)})
    restored_positions.update({(110, -44), (108, -44), (107, -44), (106, -44)})
    # tunnel4 (map.train shared Business Island / Aquamarine -> Arena Inlet tunnel)
    restored_positions.update({(83, -71), (83, -72), (83, -74), (83, -75), (83, -76)})
    # tunnel5..6 (Tunnel Exit 1 -> Entry/Exit Harbor -> Arena vertical underwater tunnels)
    restored_positions.update({
        (-10, -105), (-8, -107), (-7, -108), (-6, -109), (-4, -111), (-3, -112),
    })
    restored_positions.update({
        (-41, -74), (-40, -75), (-38, -77), (-37, -78), (-36, -79), (-34, -81),
    })

    commented_node = re.compile(
        r"(?m)^      # - [^\n]+\n(?:^      #   [^\n]*\n)*"
        r"|^#       - [^\n]+\n(?:^# (?:        |#        )[^\n]*\n)*"
    )
    coord = re.compile(r"(?m)^        pos: \[(-?\d+), (-?\d+)\]")
    has_synthesized_hoover_west = bool(re.search(r"(?m)^        pos: \[-27, 164\]", text))

    route_requires = {
        "beltway_ring_gelicon": "beltway_ring_stage1",
        "beltway_ring_geo_quantum": "bridge_leviathan_stage1",
        "beltway_costalis_ying_yang": "beltway_ying_yang_stage1",
        "beltway_ying_yang_novum": "beltway_guron_stage1",
        "beltway_novum_ring": "beltway_hoover_bridge_stage1",
        "beltway_gelicon_smart": "beltway_stone_tunnel_entry_stage1",
        "beltway_smart_aquamarine": "beltway_smart_stage3",
        "beltway_arena_solar": "beltway_poloz_stage1",
        "beltway_aquamarine_arena": "tunnel_inlet_out",
    }

    def restore_node(match: re.Match[str]) -> str:
        block = re.sub(r"(?m)^      # ", "      ", match[0])
        block = re.sub(r"(?m)^# ", "", block)
        pos = coord.search(block)
        if pos is None:
            return match[0]
        xy = (int(pos[1]), int(pos[2]))
        if xy not in restored_positions:
            return match[0]
        if xy == (-22, 169) and 'type: "building"' in block:
            return block
        if xy in {(83, -71), (83, -72), (83, -74), (83, -75), (83, -76)} and "undersea_tunnel_quest" in block:
            if "require:" not in block:
                block = block.replace(
                    "        tags: [undersea_tunnel_quest, beltway_aquamarine_arena]\n",
                    '        require: "tunnel_inlet_out"\n'
                    "        tags: [undersea_tunnel_quest, beltway_aquamarine_arena]\n",
                    1,
                )
            return block
        if "beltway_solar_costalis" in block:
            req = "beltway_cobra_stage1" if -69 <= xy[0] <= -65 else "beltway_costalis_stage3"
        else:
            route = next((key for key in route_requires if key in block), None)
            if route is None:
                return match[0]
            req = route_requires[route]
        # Restore doubly-commented `prev_pos:` links inside tunnel1/2/3 blocks.
        block = re.sub(r"(?m)^#        prev_pos:", "        prev_pos:", block)
        # Shore-end tile `(106, -44)` of tunnel3 matches `(144, -44)` (`uw_tunnel3`, 2-tile span)
        # and `beltway_tunnel3_project_stage4` to 0px, closing the 1-tile open-water gap.
        if xy == (106, -44):
            block = block.replace("*beltway_uw_tunnel1_template", "*beltway_uw_tunnel3_template", 1)
            block = block.replace('class: "beltway_uw_tunnel1_fake"', 'class: "beltway_uw_tunnel3"', 1)
        # Normalize flipped prev/next orientation on road12 `(210, 33..31)` for a monotonic chain.
        if xy == (210, 33):
            block = block.replace("next_pos: [210, 34]\n        prev_pos: [210, 32]", "next_pos: [210, 32]\n        prev_pos: [210, 34]", 1)
        elif xy == (210, 32):
            block = block.replace("next_pos: [210, 33]\n        prev_pos: [210, 31]", "next_pos: [210, 31]\n        prev_pos: [210, 33]", 1)
        elif xy == (210, 31):
            block = block.replace("next_pos: [210, 32]\n        prev_pos: [210, 30]", "next_pos: [210, 30]\n        prev_pos: [210, 32]", 1)
        if block.startswith("      - <<:") and "require:" not in block:
            block += f'        require: "{req}"\n'
        # Rev-83782 deleted tile `(-27, 164)` (the 7th tile of road5 between `(-26, 165)` and `(-27, 163)`).
        if xy == (-26, 165) and not has_synthesized_hoover_west:
            block += (
                "\n      - <<: *beltway_road_template84\n"
                "        pos: [-27, 164]\n"
                "        prev_pos: [-26, 165]\n"
                "        next_pos: [-27, 163]\n"
                '        tags: ["railroad_novum_ring","beltway_novum_ring","beltway_road"]\n'
            )
        return block

    text = commented_node.sub(restore_node, text)
    node = re.compile(r'(?ms)^      - [^\n]+\n.*?(?=^      - |^ {0,4}[\w\x22\x27]|\Z)')
    # Match each entry with its route tag as coordinates are also used by railways.
    edits: dict[tuple[int, int], tuple[str, list[tuple[str, str]]]] = {
        (-114, 35): ("beltway_costalis", [("[-114, 64]", "[-105, 55]")]),
        (-114, 64): ("beltway_ying_yang", [("prev_pos: [-114, 35]", "prev_pos: [-105, 59]")]),
        (-105, 17): ("beltway_solar_costalis", [("# next_pos: [-105, 18]", "next_pos: [-105, 18]")]),
        (-88, 2): ("beltway_solar_costalis", [("\n#        prev_pos: [-86, 1]", "\n        prev_pos: [-87, 2]")]),
        (-86, 1): ("beltway_solar_costalis", [("prev_pos: [-88, 2]", "prev_pos: [-87, 2]")]),
        (-64, 2): ("beltway_solar_costalis", [("# prev_pos: [-65, 2]", "prev_pos: [-65, 2]")]),
        (-74, 118): ("beltway_ying_yang_novum", [("next_pos: [-60, 130]", "next_pos: [-74, 119]")]),
        (-60, 130): ("beltway_ying_yang_novum", [("prev_pos: [-74, 118]", "prev_pos: [-70, 123]")]),
        (-27, 163): ("beltway_novum_ring", [("prev_pos: [2, 177]", "prev_pos: [-27, 164]")]),
        (18, 172): (
            "beltway_ring_gelicon",
            [
                ("\n        next_pos: [44, 176]", "\n        next_pos: [39, 176]"),
                ("\n        prev_pos: [2, 177]", "\n        prev_pos: [10, 177]"),
            ],
        ),
        (44, 176): ("beltway_ring_gelicon", [("prev_pos: [18, 172]", "prev_pos: [43, 176]")]),
        (25, 216): ("beltway_ring_geo_quantum", [("next_pos: [15, 215]", "next_pos: [23, 215]")]),
        (15, 215): ("beltway_ring_geo_quantum", [("prev_pos: [25, 216]", "prev_pos: [16, 215]")]),
        (127, 121): ("beltway_gelicon_smart", [("next_pos: [139, 111]", "next_pos: [134, 116]")]),
        (139, 111): ("beltway_gelicon_smart", [("prev_pos: [127, 121]", "prev_pos: [138, 112]")]),
        (151, 98): ("beltway_gelicon_smart", [("next_pos: [168, 90]", "next_pos: [160, 90]")]),
        (168, 90): ("beltway_gelicon_smart", [("prev_pos: [151, 98]", "prev_pos: [167, 90]")]),
        (209, 73): ("beltway_gelicon_smart", [("next_pos: [206, 47]", "next_pos: [210, 68]")]),
        (206, 47): (
            "beltway_smart",
            [
                ("- [209, 73]", "- [210, 66]"),
                ("- [210, 30]", "- [210, 38]"),
            ],
        ),
        (210, 30): ("beltway_smart_aquamarine", [("# prev_pos: [210, 31]", "prev_pos: [210, 31]")]),
        (206, 3): ("beltway_smart_aquamarine", [("next_pos: [201, -2]", "next_pos: [206, 2]")]),
        (201, -2): ("beltway_smart_aquamarine", [("prev_pos: [206, 3]", "prev_pos: [202, -2]")]),
        (192, -13): ("beltway_smart_aquamarine", [("next_pos: [172, -31]", "next_pos: [188, -17]")]),
        (172, -31): ("beltway_smart_aquamarine", [("prev_pos: [192, -13]", "prev_pos: [180, -25]")]),
        (149, -44): ("beltway_smart_aquamarine", [("next_pos: [135, -47]", "next_pos: [148, -44]")]),
        (135, -47): ("beltway_smart_aquamarine", [("prev_pos: [149, -44]", "prev_pos: [144, -44]")]),
        (113, -44): ("beltway_smart_aquamarine", [("\n#        prev_pos: [116, -47]", "\n        prev_pos: [116, -47]")]),
        (111, -44): ("beltway_smart_aquamarine", [("next_pos: [96, -47]", "next_pos: [110, -44]")]),
        (96, -47): ("beltway_smart_aquamarine", [("prev_pos: [111, -44]", "prev_pos: [106, -44]")]),
        (-57, -18): ("beltway_arena_solar", [("next_pos: [-55, -35]", "next_pos: [-55, -27]")]),
        (-55, -35): ("beltway_arena_solar", [("# prev_pos: [-55, -34]", "prev_pos: [-55, -34]")]),
        (-47, -71): ("beltway_arena_solar", [("next_pos: [-33, -82]", "next_pos: [-41, -74]")]),
        (-33, -82): ("beltway_arena_solar", [("next_pos: [-47, -71]", "next_pos: [-34, -81]")]),
        (-30, -88): ("beltway_arena_solar", [("\n#        next_pos: [-33, -82]", "\n        next_pos: [-33, -82]")]),
        (-15, -100): ("beltway_arena_solar", [("next_pos: [-2, -113]", "next_pos: [-10, -105]")]),
        (-2, -113): ("beltway_arena_solar", [("prev_pos: [-15, -100]", "prev_pos: [-3, -112]")]),
    }

    def restore_links(match: re.Match[str]) -> str:
        block = match[0]
        pos = coord.search(block)
        if pos is None:
            return block
        xy = tuple(map(int, pos.groups()))
        # Rev-83782 overwrote `(9, 177)` in-place with a shortcut `[2, 177]` node linking
        # `[18, 172]` straight to `[-27, 163]`. Restore that slot to `(9, 177)` now that
        # the real `(2, 177)` -> Hoover Bridge `(-22, 169)` chain is uncommented.
        if (
            xy == (2, 177)
            and "beltway_novum_ring" in block
            and "next_pos: [-27, 163]" in block
            and "prev_pos: [18, 172]" in block
        ):
            block = block.replace("pos: [2, 177]", "pos: [9, 177]", 1)
            block = block.replace("next_pos: [-27, 163]", "next_pos: [8, 177]", 1)
            block = block.replace("prev_pos: [18, 172]", "prev_pos: [10, 177]", 1)
            return block
        edit = edits.get(xy)
        if edit and edit[0] in block:
            for old, new in edit[1]:
                block = block.replace(old, new, 1)
            if xy == (-114, 35) and "          - [-105, 25]\n" not in block:
                block = block.replace("          - [-105, 55]\n", "          - [-105, 55]\n          - [-105, 25]\n", 1)
        if xy == (116, -47) and "beltway_smart_aquamarine" in block and "next_pos:" not in block:
            block = block.replace("        pos: [116, -47]\n", "        pos: [116, -47]\n        next_pos: [113, -44]\n", 1)
        if xy == (83, -78) and "undersea_tunnel_quest" in block and "prev_pos:" not in block:
            block = block.replace("        next_pos: [83, -79]\n", "        next_pos: [83, -79]\n        prev_pos: [83, -76]\n", 1)
        if xy in {(83, -95), (83, -96), (83, -98)} and "tunnel_inlet_out" in block and "beltway_aquamarine_arena" not in block:
            block = block.replace("        tags: [undersea_tunnel_quest]\n", "")
            block = block.replace('        require: "tunnel_inlet_out"\n', '        require: "tunnel_inlet_out"\n        tags: [undersea_tunnel_quest, beltway_aquamarine_arena]\n', 1)
        return block

    return node.sub(restore_links, text)


# Disabled post-2020 `mining_road1..25` shells that replaced 2018 Room-1 rail tiles
# with `type: "building"` placeholders in `city_options.yml -> railroad -> "1" -> map`.
# Mapping each shell coordinate to its original straight pre-built track template
# (`free_railroad_template16` = horizontal, `free_railroad_template19` = vertical)
# removes the 22 dead blockers while keeping all real stations/bridges/tunnels intact.
ROOM1_DISABLED_MINING_ROAD_RAIL_TILES: dict[tuple[int, int], str] = {
    # Horizontal segments (`free_railroad59` / `railroad7_v1`)
    (78, -3): "free_railroad_template16",    # mining_road9
    (17, -3): "free_railroad_template16",    # mining_road13
    (8, 41): "free_railroad_template16",     # mining_road11
    (98, 41): "free_railroad_template16",    # mining_road7
    (122, 41): "free_railroad_template16",   # mining_road6
    (8, 125): "free_railroad_template16",    # mining_road22
    (38, 125): "free_railroad_template16",   # mining_road21
    (95, 140): "free_railroad_template16",   # mining_road16
    (9, 81): "free_railroad_template16",     # mining_road24
    (33, 81): "free_railroad_template16",    # mining_road25
    (118, 140): "free_railroad_template16",  # mining_road20
    (118, 96): "free_railroad_template16",   # mining_road18
    (135, 96): "free_railroad_template16",   # mining_road19
    # Vertical segments (`free_railroad56` / `railroad10_v1`)
    (-4, 9): "free_railroad_template19",     # mining_road12
    (-4, 102): "free_railroad_template19",   # mining_road23
    (40, 1): "free_railroad_template19",     # mining_road10
    (80, 16): "free_railroad_template19",    # mining_road8
    (70, 138): "free_railroad_template19",   # mining_road17
    (114, 89): "free_railroad_template19",   # mining_road15
    (124, 1): "free_railroad_template19",    # mining_road2
    (124, 29): "free_railroad_template19",   # mining_road3
    (124, 53): "free_railroad_template19",   # mining_road14
}

# Commented-out Room-1 rail positions that must NOT be uncommented because they sit
# inside a real factory's own built-in-track footprint (`pulp_paper_mill` 4x10 at
# (118,41), `high_tech_plant` 3x10 at (32,125)) or duplicate an active tile `(123,140)`.
ROOM1_COMMENTED_RAIL_SKIP_POSITIONS: frozenset[tuple[int, int]] = frozenset({
    (118, 41), (119, 41), (120, 41), (121, 41),
    (32, 125), (33, 125), (34, 125),
    (123, 140),
})

ROOM1_PREBUILT_RAIL_TEMPLATE_ANCHORS: frozenset[str] = frozenset({
    "free_railroad_template16", "free_railroad_template17", "free_railroad_template18",
    "free_railroad_template19", "free_railroad_template20", "free_railroad_template21",
    "free_railroad19", "free_railroad20", "free_railroad21",
    "free_railroad22", "free_railroad23", "free_railroad24",
})


def _adapt_room1_prebuilt_railroads(text: str) -> tuple[str, dict[str, int]]:
    """Convert Room-1 (`railroad -> "1" -> map`) to pre-built `type: "fake"` tracks
    matching Room 0's passenger railway (`*railroad_template_7/8/9`), restore the 22
    disabled `mining_road` placeholders and non-overlapping commented-out 2018 rail
    segments/junctions, and normalize template features (`train_transport`).

    Idempotent on Pass 2: returns zero-change stats and byte-identical YAML.
    """
    lines = text.splitlines(keepends=True)
    default_eol = "\r\n" if lines and lines[0].endswith("\r\n") else "\n"
    stats = {
        "room1_prebuilt_rail_tiles": 0,
        "room1_mining_road_shells_restored": 0,
        "room1_commented_rail_tiles_restored": 0,
        "room1_rail_features_restored": 0,
    }

    pos_re = re.compile(r"(?<![a-z_])pos:\s*\[\s*(-?\d+)\s*,\s*(-?\d+)\s*\]")
    feat_re = re.compile(r'^(\s*-\s*)(["\']?)mining_transport(\2)(.*)$')
    tpl_anchor_re = re.compile(r"^\s*-\s*&([A-Za-z0-9_]+)\b")
    type_line_re = re.compile(r'^(\s*(?:-\s+)?)type:\s*(["\']?)([A-Za-z0-9_]+)\2(\s*(?:#.*)?)$')
    req_line_re = re.compile(r"^\s*require:\s*")
    mining_tpl_re = re.compile(r"(<<:\s*\*?)mining_railroad_template(1[6-9]|2[0-1])\b")
    legacy_22_23_tpl_re = re.compile(r"(<<:\s*\*?)(?:free|mining)_railroad_template(2[23])\b")
    crossing_bs_re = re.compile(r'(class:\s*["\']?)mining_crossing_buildsite(2?)(["\']?)')

    def _split_eol(s: str) -> tuple[str, str]:
        if s.endswith("\r\n"):
            return s[:-2], "\r\n"
        if s.endswith("\n"):
            return s[:-1], "\n"
        return s, ""

    def _extract_pos(block: list[str]) -> tuple[int, int] | None:
        for ln in block:
            body, _ = _split_eol(ln)
            if body.lstrip().startswith("#"):
                continue
            m = pos_re.search(body)
            if m:
                return int(m.group(1)), int(m.group(2))
        return None

    def _normalize_r1_rail_block(
        orig_block: list[str],
        *,
        is_disabled_shell: bool = False,
        shell_tpl: str | None = None,
        was_commented: bool = False,
    ) -> list[str]:
        pos = _extract_pos(orig_block)
        new_block: list[str] = []
        has_fake_type = False
        has_third_pos = any(
            not _split_eol(ln)[0].lstrip().startswith("#") and "third_pos:" in ln
            for ln in orig_block
        )

        for idx, raw_ln in enumerate(orig_block):
            body, eol = _split_eol(raw_ln)
            eol = eol or default_eol
            stripped = body.lstrip()

            # Preserve inline/trailing comment lines untouched inside active blocks.
            if stripped.startswith("#"):
                new_block.append(raw_ln)
                continue

            # Replace `- type: "building"` on disabled `mining_road` shells.
            if is_disabled_shell and idx == 0 and re.match(r'^      -\s+type:\s*["\']?building["\']?', body):
                comment_sfx = ""
                if "#" in body:
                    comment_sfx = " " + body[body.index("#"):].strip()
                new_block.append(f"      - <<: *{shell_tpl}{comment_sfx}{eol}")
                new_block.append(f'        type: "fake"{eol}')
                has_fake_type = True
                continue

            # Strip `require:` on pre-built non-building tiles (e.g., broken *_stage1 gates).
            if req_line_re.match(body):
                continue

            # Rewrite templates & crossing buildsites to pre-built finished equivalents.
            body = mining_tpl_re.sub(r"\1free_railroad_template\2", body)
            body = legacy_22_23_tpl_re.sub(r"\1free_railroad_template17", body)
            body = crossing_bs_re.sub(r"\1mining_crossing\2\3", body)

            # Rewrite feature `mining_transport` -> `train_transport`.
            if "mining_transport" in body:
                mf = feat_re.match(body)
                if mf:
                    body = f"{mf.group(1)}{mf.group(2)}train_transport{mf.group(3)}{mf.group(4)}"
                    stats["room1_rail_features_restored"] += 1

            # Exact link repairs for restored corridors (zero dangling links).
            if pos == (122, -3) and "prev_pos: [114, -10]" in body:
                body = body.replace("prev_pos: [114, -10]", "prev_pos: [121, -3]")
            elif pos == (124, 1) and "next_pos: [124, 5]" in body:
                body = body.replace("next_pos: [124, 5]", "next_pos: [124, 2]")
            elif pos == (124, 3) and "next_pos: [127, -11]" in body:
                body = body.replace("next_pos: [127, -11]", "next_pos: [124, 4]")
            elif pos == (124, 4) and "prev_pos: [127, -11]" in body:
                body = body.replace("prev_pos: [127, -11]", "prev_pos: [124, 3]")
            elif pos == (124, 26) and "next_pos: [124, 30]" in body:
                body = body.replace("next_pos: [124, 30]", "next_pos: [124, 29]")
            elif pos == (124, 30) and "prev_pos: [124, 26]" in body:
                body = body.replace("prev_pos: [124, 26]", "prev_pos: [124, 29]")
            elif pos == (122, 41) and "prev_pos: [121, 41]" in body:
                body = body.replace("prev_pos: [121, 41]", "prev_pos: [117, 41]")
            elif pos == (118, 140) and "prev_pos: [123, 140]" in body:
                body = body.replace("prev_pos: [123, 140]", "prev_pos: [115, 140]")

            # Normalize `type:` lines -> single `type: "fake"`.
            mt = type_line_re.match(body)
            if mt:
                if has_fake_type:
                    # Drop duplicate `type:` line (e.g., `(122, -3)` had both fake & start_point).
                    continue
                if mt.group(3) != "fake":
                    body = f'{mt.group(1)}type: "fake"{mt.group(4)}'
                has_fake_type = True

            new_block.append(body + eol)
            if pos == (124, 30) and not has_third_pos and "next_pos:" in body:
                new_block.append(f"        third_pos: [128, 31]{eol}")
                has_third_pos = True

        if not has_fake_type:
            # Insert `type: "fake"` right after `pos:` (or after the first item line).
            insert_at = 1
            for k, ln in enumerate(new_block):
                if pos_re.search(ln):
                    insert_at = k + 1
                    break
            new_block.insert(insert_at, f'        type: "fake"{default_eol}')

        if not is_disabled_shell and not was_commented and new_block != orig_block:
            stats["room1_prebuilt_rail_tiles"] += 1
        return new_block

    def _try_uncomment_r1_block(cmt_lines: list[str]) -> list[str] | None:
        # Uncomment a `# - <<: *free_railroad_template...` or `# - class: "free_railroad_turn1"` block.
        uncommented: list[str] = []
        for idx, raw_ln in enumerate(cmt_lines):
            body, eol = _split_eol(raw_ln)
            eol = eol or default_eol
            if not body.strip():
                continue
            # Strip ONE leading `#` marker (`#      - ...` or `      # - ...`).
            m_hash = re.match(r"^\s*#(.*)$", body)
            if not m_hash:
                return None
            inner = m_hash.group(1)
            # Keep double-commented notes (e.g. `#        tags: [...]`) as comments.
            if inner.lstrip().startswith("#"):
                uncommented.append(f"#{inner.lstrip()[1:]}{eol}")
                continue
            inner_s = inner.lstrip()
            if idx == 0:
                if not re.match(r'^-\s+(?:<<:\s*\*free_railroad_template|class:\s*["\']?free_railroad_turn1["\']?)', inner_s):
                    return None
                uncommented.append(f"      {inner_s}{eol}")
            else:
                uncommented.append(f"        {inner_s}{eol}")
        pos = _extract_pos(uncommented)
        if pos is None or pos in ROOM1_COMMENTED_RAIL_SKIP_POSITIONS:
            return None
        return uncommented

    # Pass A: Normalize Room-1 templates inside `railroad_templates:` (`L1..railroad:`)
    out_lines: list[str] = []
    in_templates = False
    cur_tpl_anchor: str | None = None
    cur_tpl_buf: list[str] = []

    def _flush_tpl() -> None:
        nonlocal cur_tpl_anchor, cur_tpl_buf
        if not cur_tpl_buf:
            return
        if cur_tpl_anchor in ROOM1_PREBUILT_RAIL_TEMPLATE_ANCHORS:
            has_type = any(
                not _split_eol(ln)[0].lstrip().startswith("#") and re.match(r"^\s*type:\s*", ln)
                for ln in cur_tpl_buf
            )
            rebuilt_tpl: list[str] = []
            inserted_type = False
            for ln in cur_tpl_buf:
                body, eol = _split_eol(ln)
                if not body.lstrip().startswith("#") and "mining_transport" in body:
                    mf = feat_re.match(body)
                    if mf:
                        ln = f"{mf.group(1)}{mf.group(2)}train_transport{mf.group(3)}{mf.group(4)}{eol}"
                        stats["room1_rail_features_restored"] += 1
                rebuilt_tpl.append(ln)
                if not has_type and not inserted_type and re.match(r"^\s*class:\s*", body):
                    rebuilt_tpl.append(f'    type: "fake"{eol or default_eol}')
                    inserted_type = True
            out_lines.extend(rebuilt_tpl)
        else:
            out_lines.extend(cur_tpl_buf)
        cur_tpl_anchor = None
        cur_tpl_buf = []

    i = 0
    n = len(lines)
    in_railroad_sec = False
    in_railroad_room1 = False

    while i < n:
        ln = lines[i]
        body, eol = _split_eol(ln)

        if ln.startswith("railroad_templates:"):
            in_templates = True
            out_lines.append(ln)
            i += 1
            continue

        if in_templates:
            if ln and not ln[0].isspace() and not ln.startswith("#") and ":" in ln:
                _flush_tpl()
                in_templates = False
            else:
                ma = tpl_anchor_re.match(body)
                if ma:
                    _flush_tpl()
                    cur_tpl_anchor = ma.group(1)
                    cur_tpl_buf = [ln]
                elif cur_tpl_anchor is not None:
                    cur_tpl_buf.append(ln)
                else:
                    out_lines.append(ln)
                i += 1
                continue

        if ln.startswith("railroad:"):
            in_railroad_sec = True
            in_railroad_room1 = False
            out_lines.append(ln)
            i += 1
            continue
        if in_railroad_sec and ln and not ln[0].isspace() and not ln.startswith("#") and ":" in ln:
            in_railroad_sec = False
            in_railroad_room1 = False
            out_lines.append(ln)
            i += 1
            continue
        if in_railroad_sec and ln.startswith("  ") and not ln.startswith("    ") and ":" in ln and not ln.lstrip().startswith("#"):
            room_key = ln.strip().split(":", 1)[0].strip().strip('"').strip("'")
            in_railroad_room1 = room_key == "1"
            out_lines.append(ln)
            i += 1
            continue

        if in_railroad_room1 and re.match(r"^    map:\s*(?:#.*)?$", body):
            out_lines.append(ln)
            i += 1
            # Process all entries inside `railroad -> "1" -> map:`
            while i < n:
                ml = lines[i]
                mb, _ = _split_eol(ml)
                # End of `map:` block when indentation drops to <= 4 on non-comment content
                if mb.strip() and not mb.lstrip().startswith("#") and (len(mb) - len(mb.lstrip())) <= 4:
                    break

                # Case 1: Active item (`      - ...`)
                if re.match(r"^      -\s+", mb):
                    blk = [ml]
                    j = i + 1
                    while j < n:
                        nl = lines[j]
                        nb, _ = _split_eol(nl)
                        if not nb.strip():
                            break
                        if re.match(r"^      -\s+", nb):
                            break
                        if nb.lstrip().startswith("#"):
                            if "---" in nb or re.match(r"^\s*#\s*-\s+(?:<<:|class:|type:)", nb):
                                break
                            # Inline comment belonging to this item
                            blk.append(nl)
                            j += 1
                            continue
                        if (len(nb) - len(nb.lstrip())) <= 6:
                            break
                        blk.append(nl)
                        j += 1

                    # Determine whether this item is a real building, disabled mining_road shell, or rail tile
                    first_b = _split_eol(blk[0])[0]
                    is_building_item = any(
                        not _split_eol(x)[0].lstrip().startswith("#")
                        and re.match(r'^\s*(?:-\s+)?type:\s*["\']?building["\']?', _split_eol(x)[0])
                        for x in blk
                    )
                    pos = _extract_pos(blk)
                    if is_building_item and pos in ROOM1_DISABLED_MINING_ROAD_RAIL_TILES:
                        out_lines.extend(
                            _normalize_r1_rail_block(
                                blk,
                                is_disabled_shell=True,
                                shell_tpl=ROOM1_DISABLED_MINING_ROAD_RAIL_TILES[pos],
                            )
                        )
                        stats["room1_mining_road_shells_restored"] += 1
                    elif is_building_item:
                        # Real building (station, bridge, tunnel, factory): keep intact, only normalize feature.
                        for bl in blk:
                            b_body, b_eol = _split_eol(bl)
                            if not b_body.lstrip().startswith("#") and "mining_transport" in b_body:
                                mf = feat_re.match(b_body)
                                if mf:
                                    bl = f"{mf.group(1)}{mf.group(2)}train_transport{mf.group(3)}{mf.group(4)}{b_eol}"
                                    stats["room1_rail_features_restored"] += 1
                            out_lines.append(bl)
                    else:
                        out_lines.extend(_normalize_r1_rail_block(blk))
                    i = j
                    continue

                # Case 2: Commented-out 2018 rail/junction block (`# - <<: *free_railroad_template...` / `# - class: "free_railroad_turn1"`)
                if re.match(r'^\s*#\s*-\s+(?:<<:\s*\*free_railroad_template|class:\s*["\']?free_railroad_turn1["\']?)', mb):
                    cblk = [ml]
                    j = i + 1
                    while j < n:
                        nl = lines[j]
                        nb, _ = _split_eol(nl)
                        if not nb.strip() or not nb.lstrip().startswith("#"):
                            break
                        if "---" in nb or re.match(r"^\s*#\s*-\s+(?:<<:|class:|type:)", nb):
                            break
                        # Stop if a pure `#` separator line precedes another commented item
                        if nb.strip() == "#":
                            break
                        cblk.append(nl)
                        j += 1
                    uncommented = _try_uncomment_r1_block(cblk)
                    if uncommented is not None:
                        out_lines.extend(_normalize_r1_rail_block(uncommented, was_commented=True))
                        stats["room1_commented_rail_tiles_restored"] += 1
                    else:
                        out_lines.extend(cblk)
                    i = j
                    continue

                out_lines.append(ml)
                i += 1
            continue

        out_lines.append(ln)
        i += 1

    _flush_tpl()
    return "".join(out_lines), stats


def _restore_cargo_rocket_rail_gates(text: str) -> str:
    """The three cargo lines share an assembly plant, including its construction stages."""
    template = re.compile(
        r'^  - &spaceport_cargo[123]_railroad_template\d+[ \t]*\n'
        r'(?:(?:    |#    )[^\n]*\n)*?    require:[ \t]*\n'
        r'(?:      - [^\n]+\n)+', re.M,
    )
    return template.sub(
        lambda m: m[0].replace("cargo_rocket_assembly_factor2_", "cargo_rocket_assembly_factory_"),
        text,
    )


def adapt_city_options_for_407(
    src_path: str | Path,
    dst_path: str | Path,
) -> dict[str, Any]:
    """Adapt rev-83782 `city_options.yml` for Megapolis 4.07.

    1. Restores `quest_goals_hints_templates:` (`options_loader::load_quest_hints_templates`,
       `0x01487c8c`) so every quest goal gets a working jump-to-building / shop / barn button.
    2. Rewires active Ring Road & Room-1 Mining Valley `require:` lines referencing
       post-2020 `*_project_*` stages back to the upstream classic 2018 hub stages,
       including the two Room 0 overpasses whose road lists match exact object classes.
    3. Converts Room-1 (`railroad -> "1" -> map`) tracks, junctions, and crossings to
       pre-built `type: "fake"` (`free_railroad56..67`, `mining_crossing`, `railroad_turn*`,
       `free_railroad_turn1`, `railway_crossing1/5`) matching Room 0's passenger railway,
       replaces the 22 disabled post-2020 `mining_road` placeholders, and restores the
       non-overlapping commented-out 2018 connecting segments and junctions.
    4. Adds the static connecting tile for Room 0's logistics territory access road.
    5. Restores the Gelicon fake road corner in the axis-aligned format that 4.07 reads.
    """
    src = Path(src_path)
    dst = Path(dst_path)
    text = src.read_text(encoding="utf-8")

    req_re = re.compile(r'^(\s*require:\s*)(["\']?)([A-Za-z0-9_]+)(\2)(.*)$')
    req_item_re = re.compile(r'^(\s*-\s+)(["\']?)([A-Za-z0-9_]+)(\2)(\s*(?:#.*)?)$')
    zro_obj_id_re = re.compile(r'^(\s*)-\s*(\d+)\b')
    road_from_re = re.compile(r'^( +)- +from:\s*(\[\s*(-?\d+)\s*,\s*(-?\d+)\s*\])\s*(?:#.*)?$')
    road_to_re = re.compile(r'^( +)to:\s*\[\s*(-?\d+)\s*,\s*(-?\d+)\s*\]\s*(?:#.*)?$')
    beltway_requires_rewired = 0
    zone_road_objects_restored = 0
    road_segments_repaired = 0
    in_roads_sec = False
    cur_roads_room: str | None = None
    cur_roads_section = ""
    segment_start: tuple[int, re.Match[str]] | None = None
    segment_require_indent: int | None = None
    in_zro_sec = False
    cur_zro_zone: str | None = None
    in_zro_objects = False
    zro_objects_indent = ""
    zro_seen_ids: set[int] = set()
    rebuilt_lines: list[str] = []
    # The static frontage keeps its curb when its only neighbor is a saved road.
    # This tile opens the curb where the saved (16, 98)–(16, 99) road begins.
    logistics_connector = (
        '      - from: [16, 97]\n'
        '        to: [16, 97]\n'
        '        feature:\n'
        '          - "city_fb_release_2014_01_10"\n'
        '        require:\n'
        '          - "logistics_center_stage2"\n\n'
    )

    def _flush_zro_extras(default_eol: str = "\n") -> None:
        nonlocal in_zro_objects, zro_objects_indent, zro_seen_ids, zone_road_objects_restored
        if not in_zro_objects:
            return
        extras = CLASSIC_407_ZONE_ROAD_OBJECT_EXTRAS.get((cur_roads_room or "", cur_zro_zone or ""), ())
        indent = zro_objects_indent or "          "
        for tid, label in extras:
            if tid not in zro_seen_ids:
                rebuilt_lines.append(f"{indent}- {tid} # {label} (classic 4.07){default_eol}")
                zro_seen_ids.add(tid)
                zone_road_objects_restored += 1
        in_zro_objects = False
        zro_objects_indent = ""
        zro_seen_ids = set()

    for line_number, line in enumerate(text.splitlines(keepends=True), 1):
        eol = "\r\n" if line.endswith("\r\n") else ("\n" if line.endswith("\n") else "")
        body = line[: len(line) - len(eol)] if eol else line
        stripped = body.lstrip()
        indent_len = len(body) - len(stripped)

        # Track `roads: -> "<room>": -> zone_road_objects: -> "<zone>": -> objects:`
        if in_zro_objects:
            if stripped and not stripped.startswith("#"):
                m_oid = zro_obj_id_re.match(body)
                if m_oid and indent_len >= 8:
                    zro_objects_indent = m_oid.group(1)
                    zro_seen_ids.add(int(m_oid.group(2)))
                else:
                    _flush_zro_extras(eol or "\n")

        if line.startswith("roads:"):
            in_roads_sec = True
            cur_roads_room = None
            cur_roads_section = ""
            in_zro_sec = False
            cur_zro_zone = None
        elif in_roads_sec and line and not line[0].isspace() and not line.startswith("#") and ":" in line:
            _flush_zro_extras(eol or "\n")
            in_roads_sec = False
            cur_roads_room = None
            cur_roads_section = ""
            in_zro_sec = False
            cur_zro_zone = None
        elif in_roads_sec and stripped and not stripped.startswith("#"):
            if indent_len == 2 and ":" in stripped:
                _flush_zro_extras(eol or "\n")
                cur_roads_room = stripped.split(":", 1)[0].strip().strip('"').strip("'")
                cur_roads_section = ""
                in_zro_sec = False
                cur_zro_zone = None
            elif indent_len == 4 and ":" in stripped:
                _flush_zro_extras(eol or "\n")
                cur_roads_section = stripped.split(":", 1)[0].strip()
                in_zro_sec = cur_roads_section == "zone_road_objects"
                cur_zro_zone = None
            elif in_zro_sec and indent_len == 6 and ":" in stripped:
                _flush_zro_extras(eol or "\n")
                cur_zro_zone = stripped.split(":", 1)[0].strip().strip('"').strip("'")
            elif in_zro_sec and cur_zro_zone is not None and indent_len == 8 and stripped.startswith("objects:"):
                _flush_zro_extras(eol or "\n")
                in_zro_objects = True
                zro_objects_indent = ""
                zro_seen_ids = set()

        in_road_segments = in_roads_sec and cur_roads_section in {"segments", "fake_segments"}
        if not in_road_segments or (
            segment_start is not None and stripped and not stripped.startswith("#")
            and indent_len <= len(segment_start[1][1])
        ):
            segment_start = None
        if in_road_segments and (endpoint := road_from_re.match(body)):
            segment_start = len(rebuilt_lines), endpoint
        elif in_road_segments and segment_start is not None and (endpoint := road_to_re.match(body)):
            index, start = segment_start
            from_xy = int(start[3]), int(start[4])
            to_xy = int(endpoint[2]), int(endpoint[3])
            if from_xy[0] != to_xy[0] and from_xy[1] != to_xy[1]:
                if (cur_roads_room, cur_roads_section, from_xy, to_xy) != (
                    "0", "fake_segments", (72, 149), (73, 148),
                ):
                    raise ValueError(
                        f"{src}:{line_number}: roads room {cur_roads_room} {cur_roads_section}: "
                        f"4.07 cannot expand {from_xy} -> {to_xy}"
                    )
                # The adjacent Gelicon horizontal segment already covers (72,149)-(73,149).
                original = rebuilt_lines[index]
                rebuilt_lines[index] = original[:start.start(2)] + "[73, 149]" + original[start.end(2):]
                road_segments_repaired += 1
            segment_start = None

        if not stripped.startswith("#"):
            if not (
                in_road_segments and cur_roads_room == "0"
            ):
                segment_require_indent = None
            elif stripped:
                if segment_require_indent is not None and indent_len <= segment_require_indent:
                    segment_require_indent = None
                if stripped.split("#", 1)[0].rstrip() == "require:":
                    segment_require_indent = indent_len

            if "require:" in stripped:
                m = req_re.match(body)
                if m:
                    repl = CLASSIC_407_OPTIONS_REQUIRE_REWIRE.get(m.group(3))
                    if repl is not None:
                        line = f"{m.group(1)}{m.group(2)}{repl}{m.group(4)}{m.group(5)}{eol}"
                        beltway_requires_rewired += 1
            elif segment_require_indent is not None and (m := req_item_re.match(body)):
                repl = CLASSIC_407_ROAD_SEGMENT_REQUIRE_REWIRE.get(m.group(3))
                if repl is not None:
                    line = f"{m.group(1)}{m.group(2)}{repl}{m.group(4)}{m.group(5)}{eol}"
                    beltway_requires_rewired += 1
        if (
            in_roads_sec and cur_roads_room == "0" and cur_roads_section == "fake_segments"
            and body == "      - from: [-18, 96]" and logistics_connector not in text
        ):
            rebuilt_lines.append(logistics_connector)
        rebuilt_lines.append(line)
    _flush_zro_extras("\n")
    out = _restore_beltway_route_links("".join(rebuilt_lines))
    out = _restore_cargo_rocket_rail_gates(out)
    out, r0_bw_stats = _adapt_room0_prebuilt_beltway_roads(out)
    out, r1_rail_stats = _adapt_room1_prebuilt_railroads(out)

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
        "room0_prebuilt_beltway_templates": r0_bw_stats["room0_prebuilt_beltway_templates"],
        "room0_prebuilt_beltway_tiles": r0_bw_stats["room0_prebuilt_beltway_tiles"],
        "room1_prebuilt_rail_tiles": r1_rail_stats["room1_prebuilt_rail_tiles"],
        "room1_mining_road_shells_restored": r1_rail_stats["room1_mining_road_shells_restored"],
        "room1_commented_rail_tiles_restored": r1_rail_stats["room1_commented_rail_tiles_restored"],
        "room1_rail_features_restored": r1_rail_stats["room1_rail_features_restored"],
        "zone_road_objects_restored": zone_road_objects_restored,
        "road_segments_repaired": road_segments_repaired,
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
        3: "automate_count",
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
        11028: "station_max_accumulation",
        11017: "railway_coins_capacity",
        11018: "railway_passenger_capacity",
        11189: "coins_limit",
        11208: "military_capacity",
        11215: "queue_length",
        11276 if adapted_407 else 11266: "certificate_limit",
        11388 if adapted_407 else 11367: "coins_limit",
        11401 if adapted_407 else 11380: "population_to_coins_ratio",
        11403 if adapted_407 else 11382: "gsm_resource_count",
        11404: "picker_coins_limit",
        11405: "picker_ratio",
    }
    wanted_str_keys = {
        40: "expand_zone",
        58: "type_name",
        59: "superclass",
        69: "produce",
        k_shop_dept: "shop_department",
        10101: "transport_type",
        10104: "transport_scope",
        k_produce_barn: "produce_barn_item",
        11022: "vehicle_mode",
        11019: "railway_station_tag",
        11083 if adapted_407 else 11081: "default_vehicle",
        11190: "hub_tag",
        11207: "military_branch",
        11209: "enginery_branch",
        11248: "produce_model",
        11280 if adapted_407 else 11270: "pump_resource",
        11281 if adapted_407 else 11271: "throughput",
        11285 if adapted_407 else 11275: "drill_resource",
        11402 if adapted_407 else 11381: "gsm_resource",
        11415: "produce_item",
        11416: "production_slot",
        11472: "launch_rocket",
        11779: "conveyor_branch",
        11823: "collection_name",
        11824: "collection_resource",
    }
    wanted_bool_keys = {
        k_shop_avail: "shop_available",
        11029: "needs_repair",
        11374 if adapted_407 else 11354: "is_replaceable_by_buildmaterials_certificate",
    }
    railway_rate_keys = {
        11015: "railway_coins_rate_limit",
        11016: "railway_passenger_rate_limit",
        11020: "railway_coins_rate",
        11021: "railway_passenger_rate",
    }
    railway_bonus_root = 11658 if adapted_407 else 11640

    def fields(start: int) -> Iterator[tuple[int, int]]:
        tag = buf[start]
        if tag & 0x3F == 0 and tag & 0xC0:
            count, start = _read_count(buf, start + 1, tag & 0xC0)
            for _ in range(count):
                key = struct.unpack_from("<H", buf, start)[0]
                value = start + 2
                yield key, value
                start = _skip_abba2_value(buf, value)

    def text_at(start: int) -> str:
        return get_str(struct.unpack_from("<I", buf, start + 1)[0]) if buf[start] == 0x08 else ""

    def resource_limits(start: int) -> dict[str, dict[str, float]]:
        limits = {}
        for _, item in fields(start):
            props = {}
            for _, prop in fields(item):
                pair = [text_at(value) for _, value in fields(prop)]
                if len(pair) == 2:
                    props[pair[0]] = pair[1]
            if props.get("type"):
                spec = {}
                for key in ("limit", "productivity_limit"):
                    try:
                        amount = float(props.get(key, ""))
                    except ValueError:
                        continue
                    if 0 < amount < float("inf"):
                        spec[key] = amount
                limits[props["type"]] = spec
        return limits

    def mining_rates(start: int) -> dict[str, float]:
        rates = {}
        for _, item in fields(start):
            values = list(fields(item))
            if len(values) != 2:
                continue
            name = text_at(values[0][1])
            value = values[1][1]
            tag = buf[value]
            if tag == 0x05:
                rates[name] = struct.unpack_from("<f", buf, value + 1)[0]
            elif tag & 0x3F == 9 and tag & 0xC0:
                count, offset = _read_count(buf, value + 1, tag & 0xC0)
                if count == 4:
                    rates[name] = struct.unpack_from("<f", buf, offset)[0]
        return rates

    def decode_railway_bonuses(pos: int) -> dict[str, dict[str, float]]:
        def children(start: int) -> Iterator[tuple[int, int]]:
            tag = buf[start]
            if (tag & 0x3F) == 0 and (tag & 0xC0) != 0:
                count, start = _read_count(buf, start + 1, tag & 0xC0)
                for _ in range(count):
                    key = struct.unpack_from("<H", buf, start)[0] - railway_bonus_root
                    value = start + 2
                    yield key, value
                    start = _skip_abba2_value(buf, value)

        def string_at(start: int) -> str:
            if buf[start] == 0x08:
                return get_str(struct.unpack_from("<I", buf, start + 1)[0])
            return ""

        bonuses: dict[str, dict[str, float]] = {}
        for key, resource_pos in children(pos):
            if key != 1:  # Resource entry
                continue
            resource_fields = dict(children(resource_pos))
            if not {2, 3}.issubset(resource_fields):
                continue
            resource = string_at(resource_fields[2])
            if resource not in {"coins", "passenger"}:
                continue
            for key, modifier_pos in children(resource_fields[3]):
                if key != 4:  # Modifier entry
                    continue
                modifier = dict(children(modifier_pos))
                if not {5, 6}.issubset(modifier):
                    continue
                kind = string_at(modifier[5])
                if kind not in {"productivity", "productivity_limit"}:
                    continue
                try:
                    amount = float(string_at(modifier[6]))
                except ValueError:
                    continue
                if 0 < amount < float("inf"):
                    bonuses.setdefault(f"railway_{kind}", {})[resource] = amount
        return bonuses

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
            "pick_and_sell",
            "pick_passengers",
            "cancel",
            "force",
            "complete_collection",
            "create_bus",
            "send_bus",
            "sell_bus",
            "create_train",
            "send_train",
            "create_gambling_train",
            "send_gambling_train",
            "create_mining_trains",
            "send_mining_trains",
            "on_replace",
            "spin",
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
                                roll_val = 0
                                group_req_unlocker = ""
                                group_deltas: list[dict[str, Any]] = []
                                for _ in range(rcnt):
                                    rk = struct.unpack_from("<H", buf, pos)[0]
                                    pos += 2
                                    rtag = buf[pos]
                                    if rk == 607 and rtag == 0x04:
                                        roll_val = struct.unpack_from("<i", buf, pos + 1)[0]
                                        pos += 5
                                    elif rk == 683 and rtag == 0x08:
                                        group_req_unlocker = get_str(struct.unpack_from("<I", buf, pos + 1)[0])
                                        pos += 5
                                    elif rk == 610 and (rtag & 0x3F) == 0x00 and (rtag & 0xC0) != 0:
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
                                            min_val = ""
                                            max_val = ""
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
                                                        elif p_key == "min_value":
                                                            min_val = p_val
                                                        elif p_key == "max_value":
                                                            max_val = p_val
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
                                                if min_val:
                                                    try:
                                                        item_rec["min_value"] = int(min_val)
                                                    except ValueError:
                                                        pass
                                                if max_val:
                                                    try:
                                                        item_rec["max_value"] = int(max_val)
                                                    except ValueError:
                                                        pass
                                                group_deltas.append(item_rec)
                                    else:
                                        pos = _skip_abba2_value(buf, pos)
                                for item_rec in group_deltas:
                                    if roll_val > 0:
                                        item_rec["roll"] = roll_val
                                    if group_req_unlocker:
                                        item_rec["req_unlocker"] = group_req_unlocker
                                    deltas.append(item_rec)
                        else:
                            pos = _skip_abba2_value(buf, pos)
                    if aname in _KEEP_ACTION_NAMES and deltas:
                        tier_actions[aname] = deltas
            if tier_actions:
                tiers.append(tier_actions)
        return tiers, pos

    def decode_shared_drop_actions_table(pos: int) -> tuple[list[list[dict[str, list[dict[str, Any]]]]], int]:
        """Decode root key 620 (`{621: [(620, {620: <action_rules>}), ...]}`) indexed 1-based by item key 621."""
        tag = buf[pos]
        if (tag & 0x3F) != 0x00 or (tag & 0xC0) == 0:
            return [], _skip_abba2_value(buf, pos)
        pos += 1
        cnt, pos = _read_count(buf, pos, tag & 0xC0)
        table: list[list[dict[str, list[dict[str, Any]]]]] = []
        for _ in range(cnt):
            k = struct.unpack_from("<H", buf, pos)[0]
            pos += 2
            vtag = buf[pos]
            if k != 621 or (vtag & 0x3F) != 0x00 or (vtag & 0xC0) == 0:
                pos = _skip_abba2_value(buf, pos)
                continue
            pos += 1
            ecnt, pos = _read_count(buf, pos, vtag & 0xC0)
            for _ in range(ecnt):
                ek = struct.unpack_from("<H", buf, pos)[0]
                pos += 2
                etag = buf[pos]
                if ek != 620 or (etag & 0x3F) != 0x00 or (etag & 0xC0) == 0:
                    pos = _skip_abba2_value(buf, pos)
                    table.append([])
                    continue
                pos += 1
                sub_cnt, pos = _read_count(buf, pos, etag & 0xC0)
                parsed_rules: list[dict[str, list[dict[str, Any]]]] = []
                for _ in range(sub_cnt):
                    sk = struct.unpack_from("<H", buf, pos)[0]
                    pos += 2
                    if sk == 620:
                        parsed_rules, pos = decode_action_rules_container(pos)
                    else:
                        pos = _skip_abba2_value(buf, pos)
                table.append(parsed_rules)
        return table, pos

    def decode_string_list_container(pos: int, item_key: int) -> tuple[list[str], int]:
        """Decode container of `[(item_key, str), ...]` (e.g. key 11413->11414 consume_items)."""
        tag = buf[pos]
        if (tag & 0x3F) != 0x00 or (tag & 0xC0) == 0:
            return [], _skip_abba2_value(buf, pos)
        pos += 1
        cnt, pos = _read_count(buf, pos, tag & 0xC0)
        vals: list[str] = []
        for _ in range(cnt):
            ck = struct.unpack_from("<H", buf, pos)[0]
            pos += 2
            vtag = buf[pos]
            if ck == item_key and vtag == 0x08:
                name = get_str(struct.unpack_from("<I", buf, pos + 1)[0])
                if name:
                    vals.append(name)
                pos += 5
            else:
                pos = _skip_abba2_value(buf, pos)
        return vals, pos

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
    shared_drop_actions: list[list[dict[str, list[dict[str, Any]]]]] = []

    def _should_keep_action_rules(entry: dict[str, Any], type_name: str) -> bool:
        sc = str(entry.get("superclass") or "")
        return (
            sc == "city_set_base"
            or "transport" in sc
            or "contract" in sc
            or "research" in sc
            or "spaceport" in sc
            or sc == "launching_pad_base"
            or "military" in sc
            or "collection" in sc
            or bool(entry.get("transport_type"))
            or sc == "petroleum_storage_base"
            or type_name == "additional_petroleum_storage"
            or type_name in ROOM1_WAREHOUSE_TYPES
            or bool(entry.get("produce_barn_item"))
            or bool(entry.get("produce_item"))
            or bool(entry.get("produce_model"))
            or bool(entry.get("launch_rocket"))
        )

    for _ in range(root_cnt):
        root_key = struct.unpack_from("<H", buf, pos)[0]
        pos += 2
        if root_key in (500, 630, 10200, 10356, 41900):
            pos = _skip_abba2_value(buf, pos)
            continue
        if root_key == 620:
            shared_drop_actions, pos = decode_shared_drop_actions_table(pos)
            continue
        obj_tag = buf[pos]
        pos += 1
        if (obj_tag & 0x3F) != 0x00 or (obj_tag & 0xC0) == 0:
            pos = _skip_abba2_value(buf, pos - 1)
            continue
        obj_cnt, pos = _read_count(buf, pos, obj_tag & 0xC0)
        entry: dict[str, Any] = {}
        mining_fields: dict[int, int] = {}
        bonus_fields: list[int] = []
        airport_transport_fields: dict[int, int] = {}
        for _ in range(obj_cnt):
            k = struct.unpack_from("<H", buf, pos)[0]
            pos += 2
            vtag = buf[pos]
            if k in MINING_RESOURCE_FIELD_KEYS or k in {
                72, 11118, 11124, 11128, 11134, 11144, 11152, 11154, 11160, 11170,
            }:
                mining_fields[k] = pos
                if k in {11160, 11170}:
                    bonus_fields.append(pos)
            if k in AIRPORT_TRANSPORT_CONTRACT_FIELD_KEYS:
                airport_transport_fields[k] = pos
            if k in wanted_int_keys and vtag == 0x04:
                val_int = struct.unpack_from("<i", buf, pos + 1)[0]
                # Omit zero values on sparse expand/endgame-only fields to keep catalog compact.
                if val_int != 0 or k not in (22, 49, 621, 10095, 11028, 11208, 11215, 11380, 11382, 11401, 11403, 11404, 11405):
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
            elif k == INDUSTRIAL_SHIP_DIRTY_LENGTH_KEY_407 and vtag == 0x49 and buf[pos + 1] == 8:
                entry["dirty_length"] = struct.unpack_from("<q", buf, pos + 2)[0]
                pos += 10
            elif k in railway_rate_keys and vtag in (0x05, 0x42, 0x49):
                start = pos + 1
                if vtag != 0x05:
                    count, start = _read_count(buf, start, vtag & 0xC0)
                else:
                    count = 4
                if count == 4:
                    entry[railway_rate_keys[k]] = struct.unpack_from("<f", buf, start)[0]
                pos = start + count
            elif k == railway_bonus_root:
                entry.update(decode_railway_bonuses(pos))
                pos = _skip_abba2_value(buf, pos)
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
            elif k == 11413:
                consume_items, pos = decode_string_list_container(pos, 11414)
                if consume_items:
                    entry["consume_items"] = consume_items
            else:
                pos = _skip_abba2_value(buf, pos)
        type_name = entry.get("type_name", "")
        superclass = entry.get("superclass", "")
        if entry.get("transport_type") == "mining_trains":
            if superclass == "train_station_x_buildsite_base":
                limit_pos = mining_fields.get(11134, mining_fields.get(11124))
                resource_pos = mining_fields.get(11128, mining_fields.get(11118))
                if limit_pos is not None and resource_pos is not None and (limits := resource_limits(limit_pos)):
                    entry["mining_limits"] = limits
                    entry["mining_resource"] = text_at(resource_pos)
                bonuses = {}
                for field in bonus_fields:
                    props = list(fields(field))
                    if len(props) == 2:
                        bonuses[text_at(props[0][1])] = [
                            text_at(child) for _, child in fields(props[1][1])
                        ]
                if bonuses:
                    entry["mining_bonus_tags"] = bonuses
            elif superclass == "train_transport_base":
                rate_pos = mining_fields.get(11154, mining_fields.get(11144))
                if rate_pos is not None:
                    entry["mining_rates"] = mining_rates(rate_pos)
            elif superclass in {"train_station_terrain_base", "train_station_with_parts"}:
                cargo_pos = mining_fields.get(11152)
                if cargo_pos is not None:
                    entry["mining_cargo_resources"], _ = decode_string_list_container(cargo_pos, 11152)
        elif superclass == "productivity_station_base" and (
            limit_pos := mining_fields.get(11134, mining_fields.get(11124))
        ) is not None:
            entry["mining_limits"] = resource_limits(limit_pos)
            if (tag_pos := mining_fields.get(72)) is not None:
                entry["mining_tags"] = [
                    text_at(value) for _, value in fields(tag_pos) if buf[value] == 0x08
                ]
        if (qtag_pos := mining_fields.get(72)) is not None:
            quest_tags = [
                tag_s
                for _, value in fields(qtag_pos)
                if buf[value] == 0x08 and (tag_s := text_at(value)).endswith("_quest")
            ]
            if quest_tags:
                entry["quest_tags"] = quest_tags
        if type_name.endswith("_res") and superclass == "city_object_base":
            for key, name in (
                (11129, "mining_send_cost"),
                (11130, "mining_sell_value"),
                (11131, "mining_storage"),
                (11132, "mining_destination"),
                (11322, "cost_buy_real_num"),
                (11323, "cost_buy_real_den"),
            ):
                value = mining_fields.get(MINING_RESOURCE_FIELDS_407[key], mining_fields.get(key))
                if value is not None and buf[value] == 0x04:
                    entry[name] = struct.unpack_from("<i", buf, value + 1)[0]
                elif value is not None and (string := text_at(value)):
                    entry[name] = string
        if superclass == "transportation_contract_base":
            # 11207 is shared with `military_branch` on military objects; keep it scoped here.
            entry.pop("military_branch", None)
            mode_pos = airport_transport_fields.get(11201, airport_transport_fields.get(11191))
            if mode_pos is not None and (mode_str := text_at(mode_pos)):
                entry["transport_contract_type"] = mode_str
            stops_pos = airport_transport_fields.get(11202, airport_transport_fields.get(11192))
            if stops_pos is not None and buf[stops_pos] == 0x04:
                max_stops_val = struct.unpack_from("<i", buf, stops_pos + 1)[0]
                if max_stops_val > 0:
                    entry["max_stops"] = max_stops_val
            cap_pos = airport_transport_fields.get(11203, airport_transport_fields.get(11193))
            if cap_pos is not None and buf[cap_pos] == 0x04:
                cap_val = struct.unpack_from("<i", buf, cap_pos + 1)[0]
                if cap_val > 0:
                    entry["resource_capacity"] = cap_val
            res_sub_key = 11205 if 11204 in airport_transport_fields else 11195
            res_pos = airport_transport_fields.get(11204, airport_transport_fields.get(11194))
            if res_pos is not None:
                tr_resources, _ = decode_string_list_container(res_pos, res_sub_key)
                if tr_resources:
                    entry["transport_resources"] = tr_resources
            tr_pos = airport_transport_fields.get(11207, airport_transport_fields.get(11197))
            if tr_pos is not None and (tr_str := text_at(tr_pos)):
                entry["contract_transport_type"] = tr_str
        if entry.get("transport_type") not in {"train", "mining_trains"} or (
            entry.get("transport_type") == "train" and superclass not in RAIL_ROUTE_FIELDS_407
        ):
            for key in (
                "railway_station_tag", "railway_coins_capacity", "railway_passenger_capacity",
                *railway_rate_keys.values(),
            ):
                entry.pop(key, None)
        if entry.get("superclass") != "railway_up_base":
            entry.pop("railway_productivity", None)
            entry.pop("railway_productivity_limit", None)
        if "action_rules" in entry and not _should_keep_action_rules(entry, type_name):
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

    # Resolve 1-based `expand_acts_group` (`key 621`) references against root[620]
    # shared drop_actions table for contract/spaceport/research/military/transport items.
    if shared_drop_actions:
        table_len = len(shared_drop_actions)
        for type_name, entry in objects.items():
            if "action_rules" in entry or not _should_keep_action_rules(entry, type_name):
                continue
            group_idx = entry.get("expand_acts_group")
            if isinstance(group_idx, int) and 1 <= group_idx <= table_len:
                resolved = shared_drop_actions[group_idx - 1]
                if resolved:
                    entry["action_rules"] = resolved
    return objects


def extract_global_configs_from_abba2(
    city_items_path: str | Path, *, adapted_407: bool = True
) -> dict[str, Any]:
    """Extract global operational configs from ABBA v2 root[10200] (`prod`).

    Exports:
      - `spaceport_config` (`11421`) & `research_base_config` (`11671`): mission/rocket tables
      - `room_resources`: default counts & storage limit resources
      - `action_costs` (`10400`): range pricing tables (e.g. `contract_force`, `force_build`)
      - `military_orders_config` (`11262`): Pentagon orders board parameters
    """
    _ = adapted_407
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

    def read_generic(pos: int) -> tuple[Any, int]:
        tag = buf[pos]
        sb = tag & 0xC0
        bt = tag & 0x3F
        if sb == 0:
            if bt == 0x01:
                return bool(buf[pos + 1]), pos + 2
            if bt == 0x04:
                return struct.unpack_from("<i", buf, pos + 1)[0], pos + 5
            if bt == 0x05:
                return struct.unpack_from("<f", buf, pos + 1)[0], pos + 5
            if bt == 0x06:
                return struct.unpack_from("<q", buf, pos + 1)[0], pos + 9
            if bt == 0x07:
                return struct.unpack_from("<d", buf, pos + 1)[0], pos + 9
            if bt == 0x08:
                return get_str(struct.unpack_from("<I", buf, pos + 1)[0]), pos + 5
            if bt == 0x11:
                return struct.unpack_from("<f", buf, pos + 1)[0], pos + 5
            return None, _skip_abba2_value(buf, pos)
        if bt == 0x00:
            pos += 1
            cnt, pos = _read_count(buf, pos, sb)
            items: list[tuple[int, Any]] = []
            for _ in range(cnt):
                k = struct.unpack_from("<H", buf, pos)[0]
                pos += 2
                v, pos = read_generic(pos)
                items.append((k, v))
            return items, pos
        if bt == 0x09:
            pos += 1
            cnt, pos = _read_count(buf, pos, sb)
            return bytes(buf[pos : pos + cnt]), pos + cnt
        return None, _skip_abba2_value(buf, pos)

    def parse_spaceport_like(raw_list: Any) -> dict[str, Any]:
        if not isinstance(raw_list, list):
            return {"missions": {}, "rockets": {}}
        d = {k: v for k, v in raw_list}
        missions: dict[str, Any] = {}
        for mk, mv in d.get(11425) or []:
            if mk != 11426 or not isinstance(mv, list):
                continue
            md = {k: v for k, v in mv}
            mname = str(md.get(11427) or "")
            if not mname:
                continue
            buildings = [str(v) for k, v in (md.get(11428) or []) if k == 11429 and v]
            prototypes = [str(v) for k, v in (md.get(11430) or []) if k == 11431 and v]
            rewards: dict[str, int] = {}
            for rk, rv in md.get(11432) or []:
                if rk == 11433 and isinstance(rv, list):
                    rd = {k: v for k, v in rv}
                    rname = str(rd.get(11434) or "")
                    rqty = int(rd.get(11435) or 0)
                    if rname and rqty:
                        rewards[rname] = rewards.get(rname, 0) + rqty
            missions[mname] = {
                "percent": int(md.get(11463) or 0),
                "buildings": buildings,
                "prototypes": prototypes,
                "rewards": rewards,
            }
        rockets: dict[str, Any] = {}
        for rk, rv in d.get(11440) or []:
            if rk != 11441 or not isinstance(rv, list):
                continue
            rd = {k: v for k, v in rv}
            rname = str(rd.get(11442) or "")
            if not rname:
                continue
            rockets[rname] = {
                "assembly_contract": str(rd.get(11443) or ""),
                "launch_contract": str(rd.get(11444) or ""),
                "prototype": str(rd.get(12149) or ""),
                "missions": [str(v) for k, v in (rd.get(11445) or []) if k == 11446 and v],
                "part_prototypes": [str(v) for k, v in (rd.get(11447) or []) if k == 11448 and v],
            }
        return {"missions": missions, "rockets": rockets}

    pos = 8
    root_tag = buf[pos]
    pos += 1
    root_cnt, pos = _read_count(buf, pos, root_tag & 0xC0)
    prod_cfg: dict[int, Any] | None = None
    for _ in range(root_cnt):
        root_key = struct.unpack_from("<H", buf, pos)[0]
        pos += 2
        if root_key != 10200:
            pos = _skip_abba2_value(buf, pos)
            continue
        raw_10200, pos = read_generic(pos)
        if isinstance(raw_10200, list):
            for _k1, v1 in raw_10200:
                if not isinstance(v1, list):
                    continue
                for k2, v2 in v1:
                    if k2 == 10203 and isinstance(v2, list):
                        cand = {k: v for k, v in v2}
                        if cand.get(10204) == "prod":
                            prod_cfg = cand
                            break
                if prod_cfg is not None:
                    break
        break

    if prod_cfg is None:
        return {}

    room_resources: dict[str, dict[str, Any]] = {}
    resource_key = (
        ROOM_RESOURCES_ROOT_KEY_407 if ROOM_RESOURCES_ROOT_KEY_407 in prod_cfg
        else ROOM_RESOURCES_ROOT_KEY_REV83782
    )
    for _k1, v1 in prod_cfg.get(resource_key) or []:
        if not isinstance(v1, list):
            continue
        for _k2, v2 in v1:
            if not isinstance(v2, list):
                continue
            kv: dict[str, str] = {}
            for _k3, v3 in v2:
                if isinstance(v3, list):
                    d3 = {k: v for k, v in v3}
                    if d3.get(resource_key + 4):
                        kv[str(d3[resource_key + 4])] = str(d3.get(resource_key + 5) or "")
            rtype = kv.get("type", "")
            if rtype:
                room_resources[rtype] = {
                    "default_count": int(kv.get("default_count") or 0),
                    "max_count_default": int(kv.get("max_count_default") or 0),
                    "checking_resource": kv.get("checking_resource", ""),
                }

    action_costs: dict[str, str] = {}
    for _ak, av in prod_cfg.get(10400) or []:
        if isinstance(av, list):
            ad = {k: v for k, v in av}
            aname = str(ad.get(10402) or "")
            arange = str(ad.get(10404) or "")
            if aname and arange:
                action_costs[aname] = arange

    mil_raw = prod_cfg.get(MILITARY_ORDERS_CONFIG_KEY)
    mil_cfg: dict[str, int] = {}
    if isinstance(mil_raw, list):
        md = {k: v for k, v in mil_raw}
        cd_val = md.get(MILITARY_ORDERS_COOLDOWN_TIME_KEY)
        if isinstance(cd_val, (bytes, bytearray)) and len(cd_val) == 8:
            mil_cfg["cooldown_time"] = int(struct.unpack("<q", cd_val)[0])
        elif isinstance(cd_val, int):
            mil_cfg["cooldown_time"] = int(cd_val)
        if isinstance(md.get(MILITARY_ORDERS_SKIP_COOLDOWN_PRICE_KEY), int):
            mil_cfg["skip_cooldown_price"] = int(md[MILITARY_ORDERS_SKIP_COOLDOWN_PRICE_KEY])

    # Extract authoritative `rooms_coordinates` (key 10582 in 4.07 / 10564 in rev-83782)
    # so server-side territory expansion uses the exact `(x0, y0, fx, fy)` formula as
    # `sqc_city_info::increase_field_rect` (`0x01530330`).
    rooms_coordinates: dict[str, dict[str, dict[str, Any]]] = {}
    rc_raw = prod_cfg.get(ROOMS_COORDINATES_ROOT_KEY_407)
    rc_shift = 18
    def_shift = 10
    if rc_raw is None:
        rc_raw = prod_cfg.get(ROOMS_COORDINATES_ROOT_KEY_REV83782)
        rc_shift = 0
        def_shift = 0
    if isinstance(rc_raw, list):
        k_room_entry = 10565 + rc_shift
        k_room_id = 10566 + rc_shift
        k_zone_entry = 10567 + rc_shift
        k_zone_id = 10568 + rc_shift
        k_x0 = 10569 + rc_shift
        k_y0 = 10570 + rc_shift
        k_fx = 10571 + rc_shift
        k_fy = 10572 + rc_shift
        k_def_y = 11115 + def_shift
        k_def_x = 11116 + def_shift

        def _decode_f32(val: Any) -> float:
            if isinstance(val, (bytes, bytearray)) and len(val) == 4:
                return round(float(struct.unpack("<f", val)[0]), 4)
            if isinstance(val, (int, float)):
                return round(float(val), 4)
            return 0.0

        for rk_e, rval in rc_raw:
            if rk_e != k_room_entry or not isinstance(rval, list):
                continue
            rd = {k: v for k, v in rval}
            if k_room_id not in rd:
                continue
            rid = int(rd[k_room_id])
            zones_out: dict[str, dict[str, Any]] = {}
            for zk_e, zval in rval:
                if zk_e != k_zone_entry or not isinstance(zval, list):
                    continue
                zd = {k: v for k, v in zval}
                if k_zone_id not in zd:
                    continue
                zid = int(zd[k_zone_id])
                zkey = "size_x" if zid == 1 else f"size_x_{zid}"
                zones_out[zkey] = {
                    "zone_id": zid,
                    "x0": int(zd.get(k_x0) or 0),
                    "y0": int(zd.get(k_y0) or 0),
                    "fx": _decode_f32(zd.get(k_fx)),
                    "fy": _decode_f32(zd.get(k_fy)),
                    "max_x": int(zd.get(11013) or 41),
                    "max_y": int(zd.get(11014) or 41),
                    "default_x": int(zd.get(k_def_x) or 9),
                    "default_y": int(zd.get(k_def_y) or 9),
                }
            if zones_out:
                rooms_coordinates[str(rid)] = zones_out

    city_hall_config: dict[str, Any] = {}
    ch_raw = prod_cfg.get(CITY_HALL_CONFIG_ROOT_KEY_407)
    ch_type_key = 10493
    if ch_raw is None:
        ch_raw = prod_cfg.get(CITY_HALL_CONFIG_ROOT_KEY_REV83782)
        ch_type_key = 10475
    if isinstance(ch_raw, list):
        ch_type = dict(ch_raw).get(ch_type_key)
        if isinstance(ch_type, str) and ch_type:
            city_hall_config["city_hall_type"] = ch_type
    tc_raw = prod_cfg.get(TAX_COLLECTOR_CONFIG_ROOT_KEY_407)
    tc_type_key = 10495
    if tc_raw is None:
        tc_raw = prod_cfg.get(TAX_COLLECTOR_CONFIG_ROOT_KEY_REV83782)
        tc_type_key = 10477
    if isinstance(tc_raw, list):
        tc_type = dict(tc_raw).get(tc_type_key)
        if isinstance(tc_type, str) and tc_type:
            city_hall_config["tax_collector_type"] = tc_type
    auto_present = prod_cfg.get(CITY_HALL_AUTO_PRESENT_KEY_407)
    if auto_present is None:
        auto_present = prod_cfg.get(CITY_HALL_AUTO_PRESENT_KEY_REV83782)
    if isinstance(auto_present, int):
        city_hall_config["city_hall_auto_present"] = int(auto_present)

    return {
        "spaceport_config": parse_spaceport_like(prod_cfg.get(11421)),
        "research_base_config": parse_spaceport_like(prod_cfg.get(11671)),
        "room_resources": room_resources,
        "action_costs": action_costs,
        "military_orders_config": mil_cfg,
        "rooms_coordinates": rooms_coordinates,
        "city_hall_config": city_hall_config,
    }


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
_REGIONAL_ROUTE_SOUNDS_EXPORTS = (
    "-- APK 4.07 station scripts call these globals after require.\n"
    "play_loop_impl = regional_route.play_loop_impl\n"
    "stop_loop_impl = regional_route.stop_loop_impl\n"
)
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


_POST_407_SLATE_BLUE_RGB = (68, 121, 163)
_DEFAULT_407_SHADOW_COLOR = [0, 0, 0, 100]
_DEFAULT_407_SHADOW_SIZE = [-1, 1]
_JSON_THEME_KEYS = ("color", "text_shadow", "shadow_color", "shadow_size")

_YAML_THEME_LINE_RE = re.compile(
    r"^(?:"
    r"#.*"
    r"|color:\s*(?:&color_blue|\*\w+)?"
    r"|<<:\s*\*(?:color_white|color_blue|shadow_\w+|label_black_\w+|caption_shadow_\w+)"
    r"|[rgba]:\s*\"?[0-9.]+\"?"
    r"|shadow_layout:"
    r"|point:"
    r"|[xy]:\s*-?[0-9.]+"
    r")$"
)

_YAML_SLATE_TRIPLE_RE = re.compile(
    r"(?P<ir>[ \t]*)r:[ \t]*(?P<qr>\"?)0\.267(?P=qr)(?P<tr_r>[ \t]*\r?\n)"
    r"(?P<ig>[ \t]*)g:[ \t]*(?P<qg>\"?)0\.475(?P=qg)(?P<tr_g>[ \t]*\r?\n)"
    r"(?P<ib>[ \t]*)b:[ \t]*(?P<qb>\"?)0\.639(?P=qb)(?P<tr_b>[ \t]*\r?\n)"
)


def _rgba_luminance(rgba: Any) -> float | None:
    if (
        isinstance(rgba, list)
        and len(rgba) >= 3
        and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in rgba[:3])
    ):
        return 0.299 * float(rgba[0]) + 0.587 * float(rgba[1]) + 0.114 * float(rgba[2])
    return None


def _is_slate_blue_rgba(rgba: Any) -> bool:
    return (
        isinstance(rgba, list)
        and len(rgba) >= 3
        and tuple(rgba[:3]) == _POST_407_SLATE_BLUE_RGB
    )


def _index_json_ui_widgets(root_node: Any) -> dict[tuple[tuple[Any, Any, int], ...], dict[str, Any]]:
    indexed: dict[tuple[tuple[Any, Any, int], ...], dict[str, Any]] = {}
    if not isinstance(root_node, dict):
        return indexed

    def _walk(node: dict[str, Any], path: tuple[tuple[Any, Any, int], ...]) -> None:
        children = node.get("children")
        if not isinstance(children, list):
            return
        seen: dict[tuple[Any, Any], int] = {}
        for child in children:
            if not isinstance(child, dict):
                continue
            sig = (child.get("type"), child.get("tag"))
            occ = seen.get(sig, 0)
            seen[sig] = occ + 1
            child_path = path + ((sig[0], sig[1], occ),)
            indexed[child_path] = child
            _walk(child, child_path)

    root_key = ((root_node.get("type"), root_node.get("tag"), 0),)
    indexed[root_key] = root_node
    _walk(root_node, root_key)
    return indexed


def _restore_407_json_theme(raw: bytes, baseline_raw: bytes | None) -> tuple[bytes, int]:
    """Restore classic 4.07 blue-dialog text colors/shadows inside a JSON UI layout.

    Rev-83782's `client_images_update` recolored 78 JSON layouts (177 widgets) from
    white/light-blue + drop shadow to slate blue `[68, 121, 163, 255]` without shadow
    (plus 4 layouts to dark gray/black) for a post-4.07 light-background UI theme,
    making them illegible on 4.07's classic blue dialog background.
    """
    try:
        z_doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return raw, 0
    if not isinstance(z_doc, dict):
        return raw, 0

    a_map: dict[tuple[tuple[Any, Any, int], ...], dict[str, Any]] | None = None
    if baseline_raw is not None:
        try:
            a_doc = json.loads(baseline_raw.decode("utf-8"))
            if isinstance(a_doc, dict):
                a_map = _index_json_ui_widgets(a_doc)
        except (UnicodeDecodeError, json.JSONDecodeError):
            a_map = None

    z_map = _index_json_ui_widgets(z_doc)
    restored = 0
    for key, zn in z_map.items():
        zc = zn.get("color")
        if a_map is not None and key in a_map:
            an = a_map[key]
            ac = an.get("color")
            ac_luma = _rgba_luminance(ac)
            zc_luma = _rgba_luminance(zc)
            apk_is_light = (ac is None) or (ac_luma is not None and ac_luma >= 140.0)
            needs_restore = _is_slate_blue_rgba(zc) or (
                zc != ac and apk_is_light and zc_luma is not None and zc_luma < 115.0
            )
            if needs_restore:
                for prop in _JSON_THEME_KEYS:
                    if prop in an:
                        zn[prop] = an[prop]
                    else:
                        zn.pop(prop, None)
                restored += 1
        elif _is_slate_blue_rgba(zc):
            zn.pop("color", None)
            zn["text_shadow"] = True
            if "shadow_color" not in zn:
                zn["shadow_color"] = list(_DEFAULT_407_SHADOW_COLOR)
            if "shadow_size" not in zn:
                zn["shadow_size"] = list(_DEFAULT_407_SHADOW_SIZE)
            restored += 1

    if restored == 0:
        return raw, 0
    out = (json.dumps(z_doc, indent=4, ensure_ascii=False) + "\n").encode("utf-8")
    if len(out) % 8192 == 0:
        out += b"\n"
    return out, restored


def _is_theme_yaml_hunk(a_slice: list[str], z_slice: list[str]) -> bool:
    lines = [line.strip() for line in (a_slice + z_slice) if line.strip()]
    if not lines:
        return False
    has_theme_anchor = any(
        line.startswith(
            (
                "color:",
                "shadow_layout:",
                "<<: *color_",
                "<<: *shadow_",
                "<<: *label_black_",
                "<<: *caption_shadow_",
                "r:",
                "g:",
                "b:",
            )
        )
        for line in lines
    )
    if not has_theme_anchor:
        return False
    return all(_YAML_THEME_LINE_RE.match(line) is not None for line in lines)


def _restore_407_yaml_theme(raw: bytes, baseline_raw: bytes | None) -> tuple[bytes, int]:
    """Restore 4.07 white text colors & shadow_layout blocks in rev-83782 YAML layouts.

    Reverts only color/shadow theme hunks (`&color_blue` / `0.267, 0.475, 0.639` and
    deleted `shadow_layout` blocks) while preserving non-theme functional fixes such as
    Latin `*CityBuses*` resource IDs and `buff_info_btn`.
    """
    z_text = raw.decode("utf-8", "replace")
    if "0.267" not in z_text and "&color_blue" not in z_text and "*color_blue" not in z_text:
        return raw, 0

    reverted = 0
    if baseline_raw is not None:
        a_lines = baseline_raw.decode("utf-8", "replace").splitlines(keepends=True)
        z_lines = z_text.splitlines(keepends=True)
        out_lines: list[str] = []
        matcher = difflib.SequenceMatcher(None, a_lines, z_lines)
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == "equal":
                out_lines.extend(z_lines[j1:j2])
            elif _is_theme_yaml_hunk(a_lines[i1:i2], z_lines[j1:j2]):
                out_lines.extend(a_lines[i1:i2])
                reverted += 1
            else:
                out_lines.extend(z_lines[j1:j2])
        z_text = "".join(out_lines)

    # Fallback (e.g. without baseline APK or zip-only YAML): rewrite inline slate triple to white.
    def _replace_triple(m: re.Match[str]) -> str:
        return (
            f"{m.group('ir')}r: {m.group('qr')}1{m.group('qr')}{m.group('tr_r')}"
            f"{m.group('ig')}g: {m.group('qg')}1{m.group('qg')}{m.group('tr_g')}"
            f"{m.group('ib')}b: {m.group('qb')}1{m.group('qb')}{m.group('tr_b')}"
        )

    z_text, inline_count = _YAML_SLATE_TRIPLE_RE.subn(_replace_triple, z_text)
    reverted += inline_count
    if reverted == 0:
        return raw, 0

    out = z_text.encode("utf-8")
    if len(out) % 8192 == 0:
        out += b"\n"
    return out, reverted


_PROCESSING_PLANT_HIDDEN_WIDGETS = frozenset({
    "material_button",
    "material_button_label",
    "material2_button",
    "material2_button_label",
    "label_description",
})
_PROCESSING_PLANT_OFFSCREEN_ANCHORS = frozenset({
    "material_button",
    "material_button_label",
    "material2_button",
    "material2_button_label",
})
_YAML_NAME_LINE_RE = re.compile(r'^(?P<indent>[ \t]*)name:\s*"(?P<name>[^"]+)"[^\r\n]*(?P<eol>\r?\n?)$')
_YAML_MERGE_ANCHOR_RE = re.compile(r'^(?P<indent>[ \t]*)<<:\s*\*(?P<anchor>[A-Za-z0-9_]+)[^\r\n]*$')
_YAML_RECT_KEY_RE = re.compile(r'^(?P<indent>[ \t]*)(?P<key>x|y|cx|cy):\s*(?P<val>-?\d+)[^\r\n]*(?P<eol>\r?\n?)$')


def _hide_legacy_mining_chain_in_processing_plant_yaml(raw: bytes) -> tuple[bytes, int]:
    """Hide pre-Nov-2018 Mining Valley metallurgy/ferroconcrete banner & buttons in 4.07.

    `sqc_processing_plant_page` (0x0107740c) auto-creates `label_description`
    (`*MningMaterialsProductionTextInfo`) and dynamically instantiates `material_button` /
    `material2_button` via `create_button_from_layout` (0x00df27e8), which ignores
    `visible: "no"` on `create: "no"` templates and throws if the named layout is absent.
    Setting `visible: "no"` hides `label_description`, while zeroing and moving the
    `material*_button*` `layout_rect` off-screen (`x: -2000, y: -2000, cx: 0, cy: 0`) on
    both phone and tablet forms hides and disables the obsolete buttons cleanly without
    affecting the working `资源加工` (`i`) popup or contract spinboard.
    """
    lines = raw.decode("utf-8", "replace").splitlines(keepends=True)
    out_lines: list[str] = []
    changes = 0
    total = len(lines)
    idx = 0
    while idx < total:
        line = lines[idx]
        m_name = _YAML_NAME_LINE_RE.match(line)
        if m_name is not None and m_name.group("name") in _PROCESSING_PLANT_HIDDEN_WIDGETS:
            out_lines.append(line)
            indent = m_name.group("indent")
            indent_len = len(indent)
            has_visible = False
            for j in range(idx + 1, total):
                nxt = lines[j]
                stripped = nxt.lstrip(" \t")
                if not stripped or stripped.startswith("#"):
                    continue
                nxt_indent = len(nxt) - len(stripped)
                if nxt_indent < indent_len or (nxt_indent == indent_len and stripped.startswith("- ")):
                    break
                if nxt_indent == indent_len and stripped.startswith("visible:"):
                    has_visible = True
                    break
            if not has_visible:
                eol = m_name.group("eol") or "\n"
                out_lines.append(f'{indent}visible: "no"{eol}')
                changes += 1
            idx += 1
            continue

        m_merge = _YAML_MERGE_ANCHOR_RE.match(line)
        if m_merge is not None and m_merge.group("anchor") in _PROCESSING_PLANT_OFFSCREEN_ANCHORS:
            out_lines.append(line)
            block_indent = len(m_merge.group("indent"))
            idx += 1
            in_rect = False
            rect_indent = -1
            target_vals = {"x": "-2000", "y": "-2000", "cx": "0", "cy": "0"}
            while idx < total:
                sub = lines[idx]
                stripped = sub.lstrip(" \t")
                if not stripped or stripped.startswith("#"):
                    out_lines.append(sub)
                    idx += 1
                    continue
                sub_indent = len(sub) - len(stripped)
                if sub_indent < block_indent or (sub_indent == block_indent and stripped.startswith("- ")):
                    break
                if sub_indent == block_indent and stripped.startswith("layout_rect:"):
                    in_rect = True
                    rect_indent = sub_indent
                    out_lines.append(sub)
                    idx += 1
                    continue
                if in_rect:
                    if sub_indent <= rect_indent:
                        in_rect = False
                    else:
                        m_rk = _YAML_RECT_KEY_RE.match(sub)
                        if m_rk is not None:
                            k = m_rk.group("key")
                            want = target_vals[k]
                            if m_rk.group("val") != want:
                                eol = m_rk.group("eol") or "\n"
                                out_lines.append(f"{m_rk.group('indent')}{k}: {want}{eol}")
                                changes += 1
                            else:
                                out_lines.append(sub)
                            idx += 1
                            continue
                out_lines.append(sub)
                idx += 1
            continue

        out_lines.append(line)
        idx += 1
    if changes == 0:
        return raw, 0
    out = "".join(out_lines).encode("utf-8")
    if len(out) % 8192 == 0:
        out += b"\n"
    return out, changes


_MILK_DIALOG_THEME_ARG_RE = re.compile(rb",\s*milk\.milk_dialog_theme_type\.[A-Za-z0-9_]+\s*(?=\))")


def adapt_object_images_zip_for_407(
    src_zip: str | Path,
    dst_zip: str | Path | None = None,
    *,
    baseline_apk: str | Path | None = None,
) -> dict[str, Any]:
    """Patch post-4.07 Lua scripts and light-theme UI colors inside UI update zips for 4.07.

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
    5. `regional_route_sounds_impl.lua`: exports the two globals expected by the
       bundled 4.07 station sound scripts while retaining the module return.
    6. `beltway_map_dlg.lua`: lets the APK supply its original dialog when the
       update requires collection fields absent from 4.07's `beltway_params`.
    7. `city_transit_dlg.lua`: guards the scheduled-action query, removes post-4.07
       airport collection buff hooks (`buff_section_name`,
       `increase_airport_contract_productivity`, `show_airport_contract_buff_info_dlg`),
       and restores 4.07 `show_show_not_enough_bucks_dialog(2)` / 3-arg `show_msgbox_ex_dlg`
       signatures; drops post-4.07 `city_airport_transport_upgrade.lua` so the 4.07 APK
       supplies its native version.
    8. UI theme color restoration (`.json` & `.yaml`, esp. `client_images_update.*.zip`):
       reverts post-4.07 light-theme slate-blue (`[68, 121, 163, 255]` / YAML
       `0.267, 0.475, 0.639`) and dark overrides back to classic 4.07 blue-dialog
       white/light text with drop shadows, using `baseline_apk` when supplied to
       preserve functional updates (`*CityBuses*` resource IDs, `buff_info_btn`, etc.).
    9. `city_processing_plant_page.yaml`: hides the obsolete pre-Nov-2018 Mining Valley
       `label_description` banner and `material_button` / `material2_button` (`[ 冶金 ]` /
       `[ 钢筋混凝土 ]`) buttons whose hardcoded C++ material scheme was removed in rev-83782.
    """
    src = Path(src_zip)
    dst = Path(dst_zip) if dst_zip is not None else src
    patched_members: list[str] = []
    already_patched_members: list[str] = []
    theme_json_files_patched = 0
    theme_json_widgets_restored = 0
    theme_yaml_files_patched = 0
    theme_yaml_hunks_reverted = 0

    baseline_assets: dict[str, bytes] = {}
    if baseline_apk is not None:
        with zipfile.ZipFile(Path(baseline_apk), "r") as zapk:
            for member in zapk.namelist():
                if member.startswith("assets/") and (member.endswith(".json") or member.endswith(".yaml")):
                    baseline_assets[member[len("assets/") :]] = zapk.read(member)

    tmp_dst = dst.with_suffix(dst.suffix + ".tmp")
    entries_out: list[tuple[zipfile.ZipInfo, bytes]] = []
    with zipfile.ZipFile(src, "r") as zin:
        src_comment = zin.comment
        for info in zin.infolist():
            raw = zin.read(info.filename)
            # The update aborts before on_init_page on 4.07. The bundled
            # assembly page uses the same widgets and no booster manager.
            if info.filename == "spaceport_rocket_assembly_page.lua" and b"boosters_utils" in raw:
                patched_members.append(info.filename)
                continue
            if info.filename == "space_mission_complete_dlg.lua" and b"and framework:networks():is_available_share_requests()" in raw:
                raw = raw.replace(
                    b"and framework:networks():is_available_share_requests()",
                    b"and framework:networks().is_available_share_requests "
                    b"and (framework:networks():is_available_share_requests())",
                )
                patched_members.append(info.filename)
            if info.filename == "beltway_map_dlg.lua" and b"beltway_params.collection_profit_percent" in raw:
                patched_members.append(info.filename)
                continue
            if info.filename == "petroleum_pumping_station_page.lua" and b"milk.milk_dialog_theme_type" in raw:
                patched_members.append(info.filename)
                continue
            if (
                info.filename == "petroleum_pumping_station_bubble.lua"
                and b"show_show_not_enough_bucks_dialog( force_cost, 3 )" in raw
            ):
                patched_members.append(info.filename)
                continue
            if (
                info.filename == "city_airport_transport_upgrade.lua"
                and (
                    b"buff_section_name" in raw
                    or b"increase_airport_contract_productivity" in raw
                )
            ):
                patched_members.append(info.filename)
                continue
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
            elif info.filename == "city_transit_dlg.lua":
                changed = False
                stripped, n_theme = _MILK_DIALOG_THEME_ARG_RE.subn(b"", raw)
                if n_theme:
                    raw = stripped
                    changed = True
                text = raw.decode("utf-8")
                old_sched = "if framework:scene_view():get_tool_context():is_action_scheduled("
                new_sched = (
                    "local tool_context = framework:scene_view():get_tool_context()\n\t"
                    "if tool_context.is_action_scheduled and tool_context:is_action_scheduled("
                )
                if old_sched in text:
                    text = text.replace(old_sched, new_sched, 1)
                    changed = True
                # 4.07 lacks `show_airport_contract_buff_info_dlg`, `contract_info.buff_section_name`,
                # and `increase_airport_contract_productivity`; disable the buff button & buff hooks.
                new_text, n_sub = re.subn(
                    r'[ \t]*collection_info\s*=\s*framework:object_factory\(\):get_unique_collections_config\(\):get_unique_collection_info\("airport_collection"\)\r?\n'
                    r'[ \t]*if\s+collection_info\s+then\r?\n'
                    r'[ \t]*need_show_buff_info\s*=\s*true\r?\n'
                    r'[ \t]*end\r?\n?',
                    "\t\tneed_show_buff_info = false\n",
                    text,
                )
                if n_sub:
                    text = new_text
                    changed = True
                old_buff_call = "framework:dialogs():show_airport_contract_buff_info_dlg(contract_info.type_name)"
                new_buff_call = (
                    "if framework:dialogs().show_airport_contract_buff_info_dlg then "
                    "framework:dialogs():show_airport_contract_buff_info_dlg(contract_info.type_name) end"
                )
                if old_buff_call in text and "framework:dialogs().show_airport_contract_buff_info_dlg" not in text:
                    text = text.replace(old_buff_call, new_buff_call)
                    changed = True
                new_text, n_buff = re.subn(
                    r'[ \t]*local\s+contract_info\s*=\s*framework:object_factory\(\):get_object_info_by_type_id\(vehicle\.contract_id\)\r?\n'
                    r'[ \t]*if\s+contract_info\s+and\s+contract_info\.buff_section_name\s+then\r?\n'
                    r'[ \t]*local\s+unique_buildings_controller\s*=\s*framework:game\(\):get_unique_building_controller\(\)\r?\n'
                    r'[ \t]*if\s+unique_buildings_controller\s+then\r?\n'
                    r'[ \t]*total_profit\s*=\s*unique_buildings_controller:increase_airport_contract_productivity\(total_profit,\s*contract_info\.buff_section_name\)\r?\n'
                    r'[ \t]*end\r?\n'
                    r'[ \t]*end\r?\n?',
                    "",
                    text,
                )
                if n_buff:
                    text = new_text
                    changed = True
                old_bucks = "show_show_not_enough_bucks_dialog( send_cost_mining_resources, 2 )"
                if old_bucks in text:
                    text = text.replace(old_bucks, "show_show_not_enough_bucks_dialog(2)")
                    changed = True
                new_text, n_msg = re.subn(
                    r'show_msgbox_ex_dlg\(([^,\r\n]+),\s*([^,\r\n]+),\s*"",\s*nil,\s*"\*CityOk"\)',
                    r'show_msgbox_ex_dlg(\1, \2, "")',
                    text,
                )
                if n_msg:
                    text = new_text
                    changed = True
                raw_out = text.encode("utf-8")
                if changed:
                    if len(raw_out) % 8192 == 0:
                        raw_out += b"\n"
                    raw = raw_out
                    patched_members.append(info.filename)
                elif (
                    "tool_context.is_action_scheduled" in text
                    and "buff_section_name" not in text
                    and old_bucks not in text
                    and 'nil, "*CityOk"' not in text
                ):
                    already_patched_members.append(info.filename)
            elif info.filename == "regional_route_sounds_impl.lua":
                text = raw.decode("utf-8")
                if _REGIONAL_ROUTE_SOUNDS_EXPORTS in text:
                    already_patched_members.append(info.filename)
                elif text.rstrip().endswith("\nreturn regional_route"):
                    body, ending, tail = text.rpartition("\nreturn regional_route")
                    raw = (body + "\n" + _REGIONAL_ROUTE_SOUNDS_EXPORTS + ending.lstrip() + tail).encode("utf-8")
                    patched_members.append(info.filename)
            elif info.filename == "industrial_ship_activate_cmd.lua":
                text = raw.decode("utf-8")
                if "order_activated_time" in text:
                    lines = [ln for ln in text.splitlines(keepends=True) if "order_activated_time" not in ln]
                    raw = "".join(lines).encode("utf-8")
                    patched_members.append(info.filename)
                else:
                    already_patched_members.append(info.filename)
            elif info.filename == "city_industrial_ship_dlg.lua":
                text = raw.decode("utf-8")
                changed = False
                if "is_activated = false" not in text and "old_object_state = 0" in text:
                    text = text.replace(
                        "old_object_state = 0",
                        "old_object_state = 0\n\nis_activated = false",
                        1,
                    )
                    changed = True
                old_init = "elseif object.object_state == sqc.sqc_object_state.object_state_standby and object.order_activated_time == 0 then\n        activate_ship(object)"
                new_init = "elseif object.object_state == sqc.sqc_object_state.object_state_standby then\n        activate_ship(object)\n        is_activated = true"
                if old_init in text:
                    text = text.replace(old_init, new_init, 1)
                    changed = True
                old_notify = "if object.object_state == sqc.sqc_object_state.object_state_standby and object.has_order and object.order_activated_time == 0 then\n            activate_ship(object)"
                new_notify = "if object.object_state == sqc.sqc_object_state.object_state_standby and object.has_order and not is_activated then\n            activate_ship(object)\n            is_activated = true"
                if old_notify in text:
                    text = text.replace(old_notify, new_notify, 1)
                    changed = True
                old_info_btn = "dialog:find_child('info_button_small', true, false)"
                new_info_btn = "dialog:find_child('info_button', true, false)"
                if old_info_btn in text:
                    text = text.replace(old_info_btn, new_info_btn, 1)
                    changed = True
                if changed:
                    raw = text.encode("utf-8")
                    patched_members.append(info.filename)
                elif "is_activated = false" in text and "order_activated_time" not in text:
                    already_patched_members.append(info.filename)
            elif info.filename == "ship_waiting_bubble.lua":
                text = raw.decode("utf-8")
                old_bucks = "show_show_not_enough_bucks_dialog( force_cost, 3 )"
                new_bucks = "show_show_not_enough_bucks_dialog(3)"
                if old_bucks in text:
                    raw = text.replace(old_bucks, new_bucks).encode("utf-8")
                    patched_members.append(info.filename)
                elif new_bucks in text:
                    already_patched_members.append(info.filename)
            elif info.filename == "industrial_buy_resource_dlg.lua":
                text = raw.decode("utf-8")
                old_bucks = "show_show_not_enough_bucks_dialog( price, 3 )"
                new_bucks = "show_show_not_enough_bucks_dialog(3)"
                if old_bucks in text:
                    raw = text.replace(old_bucks, new_bucks).encode("utf-8")
                    patched_members.append(info.filename)
                elif new_bucks in text:
                    already_patched_members.append(info.filename)
            elif info.filename.endswith(".lua") and b"milk.milk_dialog_theme_type" in raw:
                stripped, n_theme = _MILK_DIALOG_THEME_ARG_RE.subn(b"", raw)
                if n_theme:
                    raw = stripped
                    patched_members.append(info.filename)
            elif info.filename.endswith(".json"):
                base_raw = baseline_assets.get(Path(info.filename).name)
                new_raw, restored = _restore_407_json_theme(raw, base_raw)
                if restored > 0:
                    raw = new_raw
                    theme_json_files_patched += 1
                    theme_json_widgets_restored += restored
                    patched_members.append(info.filename)
            elif info.filename.endswith(".yaml"):
                base_raw = baseline_assets.get(Path(info.filename).name)
                yaml_changed = False
                new_raw, reverted = _restore_407_yaml_theme(raw, base_raw)
                if reverted > 0:
                    raw = new_raw
                    theme_yaml_files_patched += 1
                    theme_yaml_hunks_reverted += reverted
                    yaml_changed = True
                if Path(info.filename).name == "city_processing_plant_page.yaml":
                    new_raw, hidden = _hide_legacy_mining_chain_in_processing_plant_yaml(raw)
                    if hidden > 0:
                        raw = new_raw
                        yaml_changed = True
                    elif not yaml_changed:
                        already_patched_members.append(info.filename)
                if yaml_changed:
                    patched_members.append(info.filename)
            entries_out.append((info, raw))

    def _write_archive(comment: bytes) -> int:
        with zipfile.ZipFile(tmp_dst, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            if comment:
                zout.comment = comment
            for info, payload in entries_out:
                zout.writestr(info, payload)
        return tmp_dst.stat().st_size

    out_size = _write_archive(src_comment)
    if out_size % 8192 == 0:
        out_size = _write_archive(src_comment + b" 407-pad" if src_comment else b"407-pad")
    tmp_dst.replace(dst)
    return {
        "src": str(src),
        "dst": str(dst),
        "patched": bool(patched_members),
        "already_patched": bool(already_patched_members) and not patched_members,
        "patched_members": patched_members,
        "already_patched_members": already_patched_members,
        "theme_json_files_patched": theme_json_files_patched,
        "theme_json_widgets_restored": theme_json_widgets_restored,
        "theme_yaml_files_patched": theme_yaml_files_patched,
        "theme_yaml_hunks_reverted": theme_yaml_hunks_reverted,
        "size": out_size,
    }


# Rev-83782 `city_earth.dat` Room 3 (`winter`) references `forest_tree_01` (4
# pine forest fills) which does not exist in `textures.plist` / `textures_2.plist`
# or CDN (the real texture is `forest_tree_1.png`, matching `forest_tree_1..9`).
CLASSIC_407_FLORA_TEXTURE_ALIASES: dict[str, str] = {
    "forest_tree_01": "forest_tree_1",
}

# Rev-83782 Room 0 `overlays.airport` (`prefix="a"`, `rect=[102, 92, 26, 14]`,
# `source_img="Earth/overlay/flying_field.png"`) is offset by `(-46, -54)` `@2x` px
# relative to 4.07's native `sqc_city_earth` + building projection (`O_407 = (15653, 11439)`
# from `anchorPoint=[44,44]`, `offsetMap=[20053,15057]`, `sizeInPix=[39936,26496]`).
# Rebaking the extracted foreground by `(+46, +54)` onto unshifted `earth_0` coastal
# tiles under unused single-char prefix `"z"` (`rect=[102, 92, 26, 14]`) aligns all
# runway fences/windsocks, taxiway centerlines, bus stalls, jet bridges, and beaches
# simultaneously to 0 px while cache-busting old `earth_0_a_0_*` tiles automatically.
AIRPORT_OVERLAY_REBAKE_PREFIX = "z"
AIRPORT_OVERLAY_REBAKE_SHIFT_X = 46
AIRPORT_OVERLAY_REBAKE_SHIFT_Y = 54


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def _read_png_rgb(path: Path) -> tuple[int, int, bytes]:
    """Decode an 8-bit PNG (RGB, RGBA, or indexed palette) into raw RGB bytes."""
    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"Not a valid PNG file: {path}")
    pos = 8
    width = height = bit_depth = color_type = 0
    palette: bytes = b""
    idat_parts: list[bytes] = []
    while pos < len(data):
        chunk_len, chunk_type = struct.unpack(">I4s", data[pos : pos + 8])
        chunk_data = data[pos + 8 : pos + 8 + chunk_len]
        pos += 12 + chunk_len
        if chunk_type == b"IHDR":
            width, height, bit_depth, color_type, comp, filt, interlace = struct.unpack(">IIBBBBB", chunk_data)
            if bit_depth != 8 or comp != 0 or filt != 0 or interlace != 0:
                raise ValueError(
                    f"Unsupported PNG format in {path}: bit_depth={bit_depth}, interlace={interlace}"
                )
        elif chunk_type == b"PLTE":
            palette = chunk_data
        elif chunk_type == b"IDAT":
            idat_parts.append(chunk_data)
        elif chunk_type == b"IEND":
            break
    bpp_map = {2: 3, 3: 1, 6: 4}
    if color_type not in bpp_map:
        raise ValueError(f"Unsupported PNG color_type {color_type} in {path}")
    bpp = bpp_map[color_type]
    stride = width * bpp
    raw = zlib.decompress(b"".join(idat_parts))
    recon = bytearray(height * stride)
    src_off = 0
    for y in range(height):
        ftype = raw[src_off]
        src_off += 1
        row_start = y * stride
        prev_start = row_start - stride
        if ftype == 0:
            recon[row_start : row_start + stride] = raw[src_off : src_off + stride]
        elif ftype == 1:
            for i in range(stride):
                left = recon[row_start + i - bpp] if i >= bpp else 0
                recon[row_start + i] = (raw[src_off + i] + left) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                up = recon[prev_start + i] if y > 0 else 0
                recon[row_start + i] = (raw[src_off + i] + up) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                left = recon[row_start + i - bpp] if i >= bpp else 0
                up = recon[prev_start + i] if y > 0 else 0
                recon[row_start + i] = (raw[src_off + i] + ((left + up) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                a = recon[row_start + i - bpp] if i >= bpp else 0
                b = recon[prev_start + i] if y > 0 else 0
                c = recon[prev_start + i - bpp] if (y > 0 and i >= bpp) else 0
                p = a + b - c
                pa = abs(p - a)
                pb = abs(p - b)
                pc = abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                recon[row_start + i] = (raw[src_off + i] + pr) & 0xFF
        else:
            raise ValueError(f"Unsupported PNG filter {ftype} in {path}")
        src_off += stride
    if color_type == 2:
        return width, height, bytes(recon)
    if color_type == 6:
        rgb = bytearray(width * height * 3)
        rgb[0::3] = recon[0::4]
        rgb[1::3] = recon[1::4]
        rgb[2::3] = recon[2::4]
        return width, height, bytes(rgb)
    # color_type == 3 (indexed RGB palette)
    rgb = bytearray(width * height * 3)
    for i, pal_idx in enumerate(recon):
        p3 = pal_idx * 3
        d3 = i * 3
        rgb[d3 : d3 + 3] = palette[p3 : p3 + 3]
    return width, height, bytes(rgb)


def _write_png(path: Path, width: int, height: int, pixels: bytes, *, color_type: int) -> None:
    """Write a deterministic 8-bit PNG (color_type=2 RGB or color_type=6 RGBA)."""
    bpp = 3 if color_type == 2 else 4
    stride = width * bpp
    if len(pixels) != height * stride:
        raise ValueError(f"Pixel buffer length {len(pixels)} != {height * stride}")
    raw = bytearray(height * (stride + 1))
    for y in range(height):
        dst_off = y * (stride + 1)
        raw[dst_off] = 0
        raw[dst_off + 1 : dst_off + 1 + stride] = pixels[y * stride : (y + 1) * stride]
    ihdr = struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)
    idat = zlib.compress(bytes(raw), level=6)
    payload = b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b"")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(payload)
    tmp.replace(path)


def _is_coastal_water_or_sand(r: int, g: int, b: int) -> bool:
    """Distinguish Room 0 coastal water/foam or yellow/tan sand from green grass."""
    return (b > g - 20) or (r > 168 and (g - r) < 38)


def _rebake_room0_airport_overlay(
    room0: dict[str, Any],
    airport: dict[str, Any],
    cache_icity: Path,
    out_icity: Path,
    *,
    shift_x: int = AIRPORT_OVERLAY_REBAKE_SHIFT_X,
    shift_y: int = AIRPORT_OVERLAY_REBAKE_SHIFT_Y,
    dst_prefix: str = AIRPORT_OVERLAY_REBAKE_PREFIX,
) -> dict[str, Any]:
    """Rebake Room 0 `overlays.airport` shifted by `(shift_x, shift_y)` onto unshifted `earth_0` tiles."""
    common = room0.get("common") or {}
    earth_prefix = str(common.get("prefix") or "earth_0")
    tile = int(common.get("tile") or 128)
    mip_size = int(common.get("mipSize") or 8)
    bmap = room0.get("map")
    rect = airport.get("rect")
    src_prefix = str(airport.get("prefix") or "")
    variants = airport.get("variants") or {}
    amap = variants.get("data")
    if not (isinstance(bmap, list) and isinstance(rect, list) and len(rect) == 4 and isinstance(amap, list)):
        raise ValueError("Invalid Room 0 airport overlay schema for rebaking")

    rx, ry, rw, rh = (int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3]))
    max_extra_cols = (shift_x + tile - 1) // tile if shift_x > 0 else 0
    max_extra_rows = (shift_y + tile - 1) // tile if shift_y > 0 else 0
    if ry + rh > len(bmap) or (bmap and rx + rw > len(bmap[0])):
        raise ValueError(f"Source airport rect [{rx}, {ry}, {rw}, {rh}] exceeds base earth map bounds")

    # 1. Load source airport tiles (amap == '1' only; ignores unused snow-background leftovers)
    src_tiles: dict[tuple[int, int], bytes] = {}
    grass_candidates: dict[str, list[bytes]] = {}
    first_grass_candidate: bytes | None = None
    for r in range(rh):
        row_str = str(amap[r])
        for c in range(rw):
            if c >= len(row_str) or row_str[c] != "1":
                continue
            tile_path = cache_icity / f"{earth_prefix}_{src_prefix}_0_{r}_{c}.png"
            tw, th, trgb = _read_png_rgb(tile_path)
            if tw != tile or th != tile:
                raise ValueError(f"Unexpected tile size {tw}x{th} in {tile_path}")
            src_tiles[(r, c)] = trgb
            if bmap[ry + r][rx + c] == "0":
                if first_grass_candidate is None:
                    first_grass_candidate = trgb
                digest = hashlib.md5(trgb).hexdigest()
                grass_candidates.setdefault(digest, []).append(trgb)

    if first_grass_candidate is None:
        raise ValueError("No pure-grass reference tile found inside Room 0 airport overlay")
    grass_rgb = max(grass_candidates.values(), key=len)[0]

    # 2. Load unshifted base earth tiles across potential destination span (+1 lookahead for (+1,+1) bg match)
    base_rgb: dict[tuple[int, int], bytes] = {}
    max_r = min(rh + max_extra_rows + 1, len(bmap) - ry)
    max_c = min(rw + max_extra_cols + 1, len(bmap[0]) - rx)
    for r in range(max_r):
        brow = bmap[ry + r]
        for c in range(max_c):
            if brow[rx + c] == "1":
                bpath = cache_icity / f"{earth_prefix}_{ry + r}_{rx + c}.png"
                bw, bh, brgb = _read_png_rgb(bpath)
                if bw != tile or bh != tile:
                    raise ValueError(f"Unexpected base tile size {bw}x{bh} in {bpath}")
                base_rgb[(r, c)] = brgb

    # 3. Auto-detect coastal background phase: rev-83782 `earth_0_a_0(gx, gy)` matches `earth_0(gx+1, gy+1)`
    #    bit-for-bit on coastal tiles, whereas synthetic fixtures may be baked at (0, 0) or (+1, +1).
    row_bytes = tile * 3
    eq_00 = 0
    eq_11 = 0
    for (r, c), at in src_tiles.items():
        bt = base_rgb.get((r, c))
        if bt is None:
            continue
        for y in range(0, tile - 1, 4):
            a_off = y * row_bytes
            b0_off = y * row_bytes
            b1_off = (y + 1) * row_bytes + 3
            for x in range(0, tile - 1, 4):
                k = x * 3
                p = at[a_off + k : a_off + k + 3]
                if p == bt[b0_off + k : b0_off + k + 3]:
                    eq_00 += 1
                if p == bt[b1_off + k : b1_off + k + 3]:
                    eq_11 += 1
    coastal_bg_shift = 1 if eq_11 > eq_00 else 0

    # 4. Extract bit-exact foreground mask + source background canvas
    width_px = rw * tile
    height_px = rh * tile
    orig_rgb = bytearray(width_px * height_px * 3)
    src_bg_rgb = bytearray(width_px * height_px * 3)
    mask = bytearray(width_px * height_px)
    unknown_seam: list[tuple[int, int]] = []

    for (r, c), at in src_tiles.items():
        in_base = (r, c) in base_rgb
        if not in_base and at == grass_rgb:
            continue
        for y in range(tile):
            gy = r * tile + y
            row_off = (gy * width_px + c * tile) * 3
            at_row = at[y * row_bytes : (y + 1) * row_bytes]
            orig_rgb[row_off : row_off + row_bytes] = at_row
            m_base = gy * width_px + c * tile
            if not in_base:
                g_row = grass_rgb[y * row_bytes : (y + 1) * row_bytes]
                src_bg_rgb[row_off : row_off + row_bytes] = g_row
                if at_row != g_row:
                    for x in range(tile):
                        k = x * 3
                        if at_row[k] != g_row[k] or at_row[k + 1] != g_row[k + 1] or at_row[k + 2] != g_row[k + 2]:
                            mask[m_base + x] = 1
            elif coastal_bg_shift == 0:
                b_row = base_rgb[(r, c)][y * row_bytes : (y + 1) * row_bytes]
                src_bg_rgb[row_off : row_off + row_bytes] = b_row
                if at_row != b_row:
                    for x in range(tile):
                        k = x * 3
                        if at_row[k] != b_row[k] or at_row[k + 1] != b_row[k + 1] or at_row[k + 2] != b_row[k + 2]:
                            mask[m_base + x] = 1
            else:
                r2, y2 = divmod(gy + 1, tile)
                bt_same = base_rgb.get((r2, c))
                bt_next = base_rgb.get((r2, c + 1))
                inner_bytes = (tile - 1) * 3
                if bt_same is not None:
                    b_slice = bt_same[y2 * row_bytes + 3 : (y2 + 1) * row_bytes]
                    src_bg_rgb[row_off : row_off + inner_bytes] = b_slice
                    if at_row[:inner_bytes] != b_slice:
                        for x in range(tile - 1):
                            k = x * 3
                            if at_row[k] != b_slice[k] or at_row[k + 1] != b_slice[k + 1] or at_row[k + 2] != b_slice[k + 2]:
                                mask[m_base + x] = 1
                else:
                    for x in range(tile - 1):
                        unknown_seam.append((c * tile + x, gy))
                if bt_next is not None:
                    k2 = y2 * row_bytes
                    br, bg_, bb = bt_next[k2], bt_next[k2 + 1], bt_next[k2 + 2]
                    src_bg_rgb[row_off + inner_bytes : row_off + row_bytes] = bytes((br, bg_, bb))
                    if at_row[inner_bytes] != br or at_row[inner_bytes + 1] != bg_ or at_row[inner_bytes + 2] != bb:
                        mask[m_base + tile - 1] = 1
                else:
                    unknown_seam.append((c * tile + tile - 1, gy))

    for gx, gy in unknown_seam:
        if (
            (gx > 0 and mask[gy * width_px + gx - 1])
            or (gx + 1 < width_px and mask[gy * width_px + gx + 1])
            or (gy > 0 and mask[(gy - 1) * width_px + gx])
            or (gy + 1 < height_px and mask[(gy + 1) * width_px + gx])
        ):
            mask[gy * width_px + gx] = 1

    # 5. Decontaminate left-bay water/sand overlap on real Room 0 airport (`rect=[102,92,26,14]`, `tile=128`),
    #    where SQ's unshifted leftmost fence stub & Pole 0 overlapped the bay water/sand in tiles (7,0)-(7,1).
    clean_rgb = bytearray(orig_rgb)
    decontaminated_px = 0
    if rx == 102 and ry == 92 and rw == 26 and rh == 14 and tile == 128:
        for gy in range(900, 990):
            for gx in range(105, 178):
                idx = gy * width_px + gx
                if not mask[idx]:
                    continue
                near_ws = False
                for dy in range(-3, 4):
                    for dx in range(-3, 4):
                        n3 = ((gy + dy) * width_px + (gx + dx)) * 3
                        if _is_coastal_water_or_sand(src_bg_rgb[n3], src_bg_rgb[n3 + 1], src_bg_rgb[n3 + 2]):
                            near_ws = True
                            break
                    if near_ws:
                        break
                if near_ws:
                    if 141 <= gx <= 157 and 900 <= gy <= 966:
                        sx, sy = gx + 54, gy - 27
                    else:
                        sx, sy = gx + 50, gy - 25
                        s3_chk = (sy * width_px + sx) * 3
                        if _is_coastal_water_or_sand(
                            src_bg_rgb[s3_chk], src_bg_rgb[s3_chk + 1], src_bg_rgb[s3_chk + 2]
                        ) or (195 <= sx <= 211 and 875 <= sy <= 940):
                            sx, sy = gx + 100, gy - 50
                    s3 = (sy * width_px + sx) * 3
                    o3 = idx * 3
                    clean_rgb[o3 : o3 + 3] = orig_rgb[s3 : s3 + 3]
                    decontaminated_px += 1

    # 6. Size destination grid to exact shifted foreground span (at least rw x rh) and build unshifted base canvas
    max_dx = -1
    max_dy = -1
    for gy in range(height_px):
        dy = gy + shift_y
        if dy < 0:
            continue
        m_row = gy * width_px
        for gx in range(width_px):
            if mask[m_row + gx]:
                dx = gx + shift_x
                if dx >= 0:
                    if dx > max_dx:
                        max_dx = dx
                    if dy > max_dy:
                        max_dy = dy
    rw_new = max(rw, (max_dx // tile) + 1) if max_dx >= 0 else rw
    rh_new = max(rh, (max_dy // tile) + 1) if max_dy >= 0 else rh
    if ry + rh_new > len(bmap) or (bmap and rx + rw_new > len(bmap[0])):
        raise ValueError(f"Rebaked airport rect [{rx}, {ry}, {rw_new}, {rh_new}] exceeds base earth map bounds")

    width_new_px = rw_new * tile
    height_new_px = rh_new * tile
    dst_rgb = bytearray(width_new_px * height_new_px * 3)
    dst_base_rgb = bytearray(width_new_px * height_new_px * 3)
    for r in range(rh_new):
        for c in range(rw_new):
            bt = base_rgb.get((r, c), grass_rgb)
            for y in range(tile):
                di = ((r * tile + y) * width_new_px + c * tile) * 3
                row_slice = bt[y * row_bytes : (y + 1) * row_bytes]
                dst_rgb[di : di + row_bytes] = row_slice
                dst_base_rgb[di : di + row_bytes] = row_slice

    # 7. Composite shifted foreground onto destination canvas, unmixing grass-backed
    #    chain-link fence wires & shadows cleanly wherever they kiss the south sandy beach.
    new_tile_mask = [[0] * rw_new for _ in range(rh_new)]
    unmixed_beach_px = 0
    for gy in range(height_px):
        dy = gy + shift_y
        if dy < 0 or dy >= height_new_px:
            continue
        r_dst = dy // tile
        m_row = gy * width_px
        for gx in range(width_px):
            if not mask[m_row + gx]:
                continue
            dx = gx + shift_x
            if not (0 <= dx < width_new_px):
                continue
            c_dst = dx // tile
            s3 = (m_row + gx) * 3
            d3 = (dy * width_new_px + dx) * 3
            fr, fg_, fb = clean_rgb[s3], clean_rgb[s3 + 1], clean_rgb[s3 + 2]
            if (r_dst, c_dst) in base_rgb:
                dr, dg, db = dst_base_rgb[d3], dst_base_rgb[d3 + 1], dst_base_rgb[d3 + 2]
                if _is_coastal_water_or_sand(dr, dg, db):
                    br, bg_, bb = src_bg_rgb[s3], src_bg_rgb[s3 + 1], src_bg_rgb[s3 + 2]
                    if not _is_coastal_water_or_sand(br, bg_, bb):
                        if fr <= br + 10 and fg_ <= bg_ + 10 and fb <= bb + 10:
                            ratio = min(1.0, max(0.35, (fr + fg_ + fb) / max(1.0, br + bg_ + bb)))
                            if ratio < 0.96:
                                dst_rgb[d3] = int(dr * ratio)
                                dst_rgb[d3 + 1] = int(dg * ratio)
                                dst_rgb[d3 + 2] = int(db * ratio)
                                new_tile_mask[r_dst][c_dst] = 1
                                unmixed_beach_px += 1
                            continue
                        if fg_ > fr + 4 and fg_ > fb + 8 and (fg_ - fr) < 60 and (fg_ - fb) < 85:
                            a_r = max(0.0, min(1.0, (fr - br) / max(1.0, 238.0 - br)))
                            a_b = max(0.0, min(1.0, (fb - bb) / max(1.0, 240.0 - bb)))
                            alpha = max(a_r, a_b)
                            if alpha > 0.05:
                                dst_rgb[d3] = min(255, int(alpha * 238 + (1.0 - alpha) * dr))
                                dst_rgb[d3 + 1] = min(255, int(alpha * 242 + (1.0 - alpha) * dg))
                                dst_rgb[d3 + 2] = min(255, int(alpha * 240 + (1.0 - alpha) * db))
                                new_tile_mask[r_dst][c_dst] = 1
                                unmixed_beach_px += 1
                            continue
                        if (fg_ - fr) >= 45 and (fg_ - fb) >= 75:
                            continue
            dst_rgb[d3] = fr
            dst_rgb[d3 + 1] = fg_
            dst_rgb[d3 + 2] = fb
            new_tile_mask[r_dst][c_dst] = 1

    # 8. Write clean 128x128 RGB tiles (only active cells) and RGBA mipmap (alpha 255 on '1', 0 on '0')
    out_icity.mkdir(parents=True, exist_ok=True)
    tile_glob = f"{earth_prefix}_{dst_prefix}_0_*.png"
    for stale in out_icity.glob(tile_glob):
        stale.unlink()

    tiles_written = 0
    tile_buf = bytearray(tile * row_bytes)
    for r in range(rh_new):
        for c in range(rw_new):
            if not new_tile_mask[r][c]:
                continue
            for y in range(tile):
                src_off = ((r * tile + y) * width_new_px + c * tile) * 3
                tile_buf[y * row_bytes : (y + 1) * row_bytes] = dst_rgb[src_off : src_off + row_bytes]
            out_tile = out_icity / f"{earth_prefix}_{dst_prefix}_0_{r}_{c}.png"
            _write_png(out_tile, tile, tile, bytes(tile_buf), color_type=2)
            tiles_written += 1

    mip_w = rw_new * mip_size
    mip_h = rh_new * mip_size
    step = tile // mip_size
    block_area = step * step
    mip_rgba = bytearray(mip_w * mip_h * 4)
    for r in range(rh_new):
        for c in range(rw_new):
            if not new_tile_mask[r][c]:
                continue
            for my in range(mip_size):
                y0_ = r * tile + my * step
                for mx in range(mip_size):
                    x0_ = c * tile + mx * step
                    sr = sg = sb = 0
                    for dy in range(step):
                        r3 = ((y0_ + dy) * width_new_px + x0_) * 3
                        for dx in range(step):
                            k = r3 + dx * 3
                            sr += dst_rgb[k]
                            sg += dst_rgb[k + 1]
                            sb += dst_rgb[k + 2]
                    di = ((r * mip_size + my) * mip_w + (c * mip_size + mx)) * 4
                    mip_rgba[di] = sr // block_area
                    mip_rgba[di + 1] = sg // block_area
                    mip_rgba[di + 2] = sb // block_area
                    mip_rgba[di + 3] = 255
    _write_png(out_icity / f"{earth_prefix}_{dst_prefix}_0_mip.png", mip_w, mip_h, bytes(mip_rgba), color_type=6)

    # 9. Update descriptor in-place
    airport["prefix"] = dst_prefix
    airport["rect"] = [rx, ry, rw_new, rh_new]
    variants["data"] = ["".join("1" if v else "0" for v in row) for row in new_tile_mask]
    return {
        "rebaked": True,
        "prefix": dst_prefix,
        "rect": [rx, ry, rw_new, rh_new],
        "tiles_written": tiles_written,
        "mip_size": [mip_w, mip_h],
        "coastal_bg_shift": coastal_bg_shift,
        "decontaminated_px": decontaminated_px,
        "unmixed_beach_px": unmixed_beach_px,
    }


def adapt_city_earth_for_407(
    src_dat: str | Path,
    dst_dat: str | Path,
    *,
    earth_asset_cache_dir: str | Path | None = None,
    out_icity_dir: str | Path | None = None,
    airport_shift_x: int = AIRPORT_OVERLAY_REBAKE_SHIFT_X,
    airport_shift_y: int = AIRPORT_OVERLAY_REBAKE_SHIFT_Y,
) -> dict[str, Any]:
    """Adapt rev-83782 city_earth.dat overlays and flora for Megapolis 4.07.

    1. 4.07's `earth_descriptor_room` JSON loader (libaCity.so `0xd277c0..0xd27814`)
       expects each `overlays.<name>.variants.<variant>` value to be a JSON array of
       row strings directly. Rev-83782 wrapped each variant into an object
       `{"map": [...], "source_img": "...", "source_img_offset": [...]}` across all
       rooms, causing 4.07 to index index [1] (`"source_img"`) as row 1 and skip all
       other rows (breaking the international airport concrete flying field and all
       other earth overlays).
    2. Normalizes typoed flora texture names (`forest_tree_01` -> `forest_tree_1`)
       so 4.07 `sqc_flora_provider` (`0x00d2b38c`) loads every flora cluster cleanly.
    3. When `earth_asset_cache_dir` is provided, rebakes Room 0 `overlays.airport`
       (`flying_field.png`) by `(+46, +54)` `@2x` px onto unshifted `earth_0` tiles
       under prefix `"z"` (`rect=[102, 92, 26, 14]`) into `out_icity_dir` (defaulting
       to `<dst_dat_dir>/iCity`), aligning the airport apron, chain-link fences,
       taxiways, bus stalls, and jet bridges to 0 px with 4.07's native building layer.
    """
    src = Path(src_dat)
    dst = Path(dst_dat)
    doc = json.loads(src.read_text(encoding="utf-8"))
    rooms = doc.get("descriptor", {}).get("rooms", [])
    overlays_scanned = 0
    variants_unwrapped = 0
    flora_textures_fixed = 0
    for room in rooms:
        flora = room.get("flora")
        if isinstance(flora, list):
            for fentry in flora:
                if isinstance(fentry, dict):
                    ftex = fentry.get("texture")
                    if isinstance(ftex, str) and ftex in CLASSIC_407_FLORA_TEXTURE_ALIASES:
                        fentry["texture"] = CLASSIC_407_FLORA_TEXTURE_ALIASES[ftex]
                        flora_textures_fixed += 1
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

    airport_rebake: dict[str, Any] = {
        "rebaked": False,
        "prefix": None,
        "rect": None,
        "tiles_written": 0,
        "decontaminated_px": 0,
        "unmixed_beach_px": 0,
    }
    if earth_asset_cache_dir is not None and rooms:
        room0 = rooms[0]
        if isinstance(room0, dict):
            airport = (room0.get("overlays") or {}).get("airport")
            if isinstance(airport, dict):
                cur_prefix = airport.get("prefix")
                if cur_prefix == "a":
                    target_icity = Path(out_icity_dir) if out_icity_dir is not None else dst.parent / "iCity"
                    airport_rebake = _rebake_room0_airport_overlay(
                        room0,
                        airport,
                        Path(earth_asset_cache_dir),
                        target_icity,
                        shift_x=airport_shift_x,
                        shift_y=airport_shift_y,
                        dst_prefix=AIRPORT_OVERLAY_REBAKE_PREFIX,
                    )
                else:
                    airport_rebake["prefix"] = cur_prefix
                    airport_rebake["rect"] = airport.get("rect")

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
        "flora_textures_fixed": flora_textures_fixed,
        "airport_overlay_rebaked": airport_rebake["rebaked"],
        "airport_overlay_prefix": airport_rebake["prefix"],
        "airport_overlay_rect": airport_rebake["rect"],
        "airport_overlay_tiles_written": airport_rebake["tiles_written"],
        "airport_overlay_decontaminated_px": airport_rebake["decontaminated_px"],
        "airport_overlay_unmixed_beach_px": airport_rebake["unmixed_beach_px"],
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


def _parse_complete_items_map(block_text: str, section: str) -> dict[str, int]:
    """Parse `{item_name: qty}` from `  <section>: -> complete: -> items:` in a quest block."""
    sec_re = re.compile(rf"^  {re.escape(section)}:\s*\r?\n((?:    .*(?:\r?\n|$))*)", re.MULTILINE)
    m_sec = sec_re.search(block_text)
    if not m_sec:
        return {}
    out: dict[str, int] = {}
    in_complete = False
    in_items = False
    item_dict_re = re.compile(r"-\s*([A-Za-z0-9_]+):\s*\{([^}]*)\}")
    item_num_re = re.compile(r"-\s*([A-Za-z0-9_]+):\s*(-?\d+)")
    qty_re = re.compile(r"(?:min_quantity|quantity|count)\s*:\s*(-?\d+)")
    for line in m_sec.group(1).splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        s = line.strip()
        if indent == 4 and s.endswith(":") and not s.startswith("-"):
            in_complete = s == "complete:"
            in_items = False
            continue
        if not in_complete:
            continue
        if s == "items:":
            in_items = True
            continue
        if s.startswith("- roll:"):
            in_items = False
            continue
        if in_items and s.startswith("- "):
            md = item_dict_re.match(s)
            if md:
                mq = qty_re.search(md.group(2))
                if mq:
                    out[md.group(1)] = out.get(md.group(1), 0) + int(mq.group(1))
                continue
            mn = item_num_re.match(s)
            if mn:
                out[mn.group(1)] = out.get(mn.group(1), 0) + int(mn.group(2))
        elif in_items:
            in_items = False
    return out


def _inject_reward_complete_items(
    block_lines: list[str], additions: dict[str, int]
) -> tuple[list[str], bool]:
    """Append `{item: qty}` entries into `  reward: -> complete: -> items:` of a quest block."""
    if not additions:
        return block_lines, False
    in_reward = False
    in_complete = False
    items_idx: int | None = None
    insert_idx: int | None = None
    item_indent = "      "
    for idx, line in enumerate(block_lines):
        if re.match(r"^  reward:\s*$", line):
            in_reward = True
            in_complete = False
            continue
        if in_reward and re.match(r"^  [a-zA-Z0-9_]+:", line):
            break
        if not in_reward:
            continue
        if re.match(r"^    complete:\s*$", line):
            in_complete = True
            continue
        if in_complete and re.match(r"^    [a-zA-Z0-9_]+:", line):
            break
        if not in_complete:
            continue
        stripped = line.strip()
        if stripped in {"items:", "items: []"}:
            items_idx = idx
            insert_idx = idx + 1
            if stripped == "items:":
                item_indent = line[: len(line) - len(line.lstrip(" "))]
            continue
        if items_idx is not None:
            if stripped.startswith("- "):
                item_indent = line[: len(line) - len(line.lstrip(" "))]
                insert_idx = idx + 1
            elif stripped and not stripped.startswith("#"):
                break
    if items_idx is None or insert_idx is None:
        return block_lines, False
    new_lines = list(block_lines)
    if new_lines[items_idx].strip() == "items: []":
        prefix = new_lines[items_idx][: len(new_lines[items_idx]) - len(new_lines[items_idx].lstrip(" "))]
        new_lines[items_idx] = f"{prefix}items:"
        item_indent = prefix
    inject_rows = [
        f"{item_indent}- {iname}: {{min_quantity: {int(qty)}}}"
        for iname, qty in additions.items()
        if iname and int(qty) > 0
    ]
    if not inject_rows:
        return block_lines, False
    return new_lines[:insert_idx] + inject_rows + new_lines[insert_idx:], True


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
                if klass in POST_407_UNSUPPORTED_SHOP_ITEMS or (
                    entry and str(entry.get("superclass") or "") in POST_407_UNSUPPORTED_SHOP_SUPERCLASSES
                ):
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
    revived_room1_events = 0
    rewired_room1_badges = 0
    promoted_show_rewards = 0
    airport_anchor_adapted = False

    # Intact Room-1 `*_unlock` event quest chains whose 12 child quests, contracts,
    # thumbnails, and zh/en/ru strings all exist in 4.07, blocked by expired fixed
    # calendar windows on their `city_event_base` wrappers (`libaCity.so` neither
    # supports `involved_in_restarting_events` nor auto-starts `city_event_base` on
    # already-Lv.30+ saves). Adapt them with the same `airport_quest` pattern:
    # gate the wrapper, convert child steps from `*quest_event` to visible `*quest`,
    # move the wrapper's Lv.30 requirement onto step 1, and promote the wrapper's
    # `*_unlock` completion reward onto step 12.
    _room1_unlock_chain_wrappers = {
        "quest10082280": (30, "processor_quantum_line_unlock"),
        "quest10085020": (30, "diamond_electric_generator_unlock"),
    }
    _room1_unlock_chain_step1 = {
        "quest10082281": (10082280, 30),
        "quest10085021": (10085020, 30),
    }
    _room1_unlock_chain_children = frozenset(
        [f"quest{qid}" for qid in range(10082281, 10082293)]
        + [f"quest{qid}" for qid in range(10085021, 10085033)]
    )
    _room1_unlock_chain_finals = {
        "quest10082292": {"processor_quantum_line_unlock": 1},
        "quest10085032": {"diamond_electric_generator_unlock": 1},
    }

    # Pre-scan disabled/flash-only `city_event_base` wrapper quests (e.g.
    # `quest10076550` -> `quest10076562` granting `menara_tower`) so any revived
    # child quest whose `show_reward.complete` promises the wrapper's building
    # receives that building directly inside its own `reward.complete.items`.
    _curr_keys = {"coins", "gold", "exp", "respect", "population", "level"}
    _goal_qid_re = re.compile(r"type:\s*quest[^}\n]*\bcount:\s*(\d+)")
    disabled_wrapper_rewards: dict[int, dict[str, int]] = {}
    for _key, start, end in spans:
        blk_text = "\n".join(lines[start:end])
        if "city_event_base" not in blk_text:
            continue
        is_disabled = (
            "count: 999999" in blk_text
            or "count: 99999" in blk_text
            or "client: flash" in blk_text
        )
        if not is_disabled:
            continue
        wrap_rew = _parse_complete_items_map(blk_text, "reward")
        non_curr = {k: v for k, v in wrap_rew.items() if k not in _curr_keys and v > 0}
        if not non_curr:
            continue
        for target_qid_str in _goal_qid_re.findall(blk_text):
            target_qid = int(target_qid_str)
            bucket = disabled_wrapper_rewards.setdefault(target_qid, {})
            for k, v in non_curr.items():
                bucket[k] = max(bucket.get(k, 0), v)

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
            new_text = "\n".join(new_blk)
            qid_m = _QUEST_ID_RE.search(new_text)
            qid = int(qid_m.group(1)) if qid_m else -1
            if qid > 0:
                rc = _parse_complete_items_map(new_text, "reward")
                sc = _parse_complete_items_map(new_text, "show_reward")
                wrap_items = disabled_wrapper_rewards.get(qid, {})
                missing: dict[str, int] = {}
                for iname, qty in sc.items():
                    if (
                        iname in _curr_keys
                        or qty <= 0
                        or iname in rc
                        or f"{iname}_unlock" in rc
                        or f"unlock_{iname}" in rc
                    ):
                        continue
                    if not wrap_items or iname in wrap_items:
                        missing[iname] = qty
                if missing:
                    new_blk, injected = _inject_reward_complete_items(new_blk, missing)
                    if injected:
                        promoted_show_rewards += 1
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
            if '"industrial_complex_up"' in blk_text and "_project_stage3" in blk_text:
                rewired_blk: list[str] = []
                did_rewire_badge = False
                for line in blk:
                    m_bproj = re.search(r"\bklass:\s*([a-z0-9_]+)_project_stage3\b", line)
                    if m_bproj:
                        classic_st1 = f"{m_bproj.group(1)}_stage1"
                        if catalog is None or classic_st1 in catalog:
                            line = line.replace(f"{m_bproj.group(1)}_project_stage3", classic_st1)
                            did_rewire_badge = True
                    rewired_blk.append(line)
                if did_rewire_badge:
                    rewired_room1_badges += 1
                out_lines.extend(rewired_blk)
            else:
                out_lines.extend(blk)
            continue

        if key in _room1_unlock_chain_wrappers:
            gated_wrap, wrap_changed = _gate_quest_block(blk)
            if wrap_changed:
                revived_room1_events += 1
            out_lines.extend(gated_wrap)
            continue

        if key in _room1_unlock_chain_children:
            ch_blk: list[str] = []
            for line in blk:
                s_ln = line.strip()
                if s_ln == "<<: *quest_event":
                    ch_blk.append("  <<: *quest")
                elif re.match(r'^  event:\s*["\']?(?:robotization_industry|power_crystal)["\']?\s*$', line):
                    continue
                elif key in _room1_unlock_chain_step1 and re.search(
                    rf"type:\s*quest,\s*action:\s*[\"']?running[\"']?.*count:\s*{_room1_unlock_chain_step1[key][0]}\b",
                    line,
                ):
                    req_lvl = _room1_unlock_chain_step1[key][1]
                    ch_blk.append(f"  - {{type: user, klass: level, count: {req_lvl}}}")
                else:
                    ch_blk.append(line)
            if key in _room1_unlock_chain_finals:
                rc = _parse_complete_items_map("\n".join(ch_blk), "reward")
                missing_unlock = {
                    utok: uqty
                    for utok, uqty in _room1_unlock_chain_finals[key].items()
                    if utok not in rc
                }
                if missing_unlock:
                    ch_blk, injected = _inject_reward_complete_items(ch_blk, missing_unlock)
                    if injected:
                        promoted_show_rewards += 1
            out_lines.extend(ch_blk)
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
            # Also promote building rewards for any other active quest whose
            # `city_event_base` wrapper was disabled/flash-only.
            if qid in disabled_wrapper_rewards and "count: 99999" not in blk_text and "client: flash" not in blk_text:
                rc = _parse_complete_items_map(blk_text, "reward")
                sc = _parse_complete_items_map(blk_text, "show_reward")
                missing = {
                    iname: qty
                    for iname, qty in disabled_wrapper_rewards[qid].items()
                    if iname not in _curr_keys
                    and qty > 0
                    and iname not in rc
                    and f"{iname}_unlock" not in rc
                    and f"unlock_{iname}" not in rc
                    and (not sc or iname in sc)
                }
                if missing:
                    blk, injected = _inject_reward_complete_items(blk, missing)
                    if injected:
                        promoted_show_rewards += 1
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
        "revived_room1_events": revived_room1_events,
        "rewired_room1_badges": rewired_room1_badges,
        "promoted_show_rewards": promoted_show_rewards,
        "airport_anchor_adapted": airport_anchor_adapted,
        "size": dst.stat().st_size,
    }


# Anchor corrections applied in-place to `iCity/textures_2_png.plist` (`abba\x03`,
# key 19 = 8-byte `<ii` anchor). Preserves exact record lengths and file size.
CLASSIC_407_TEXTURES_PLIST_ANCHOR_PATCHES: dict[str, tuple[int, int]] = {
    # The cosmo overlay already contains the two approaches. At 2x its
    # rail ends are (+34,+30) from the assembly background. Keep all the
    # plant layers together and superimpose the fake tiles on the baked rails.
    "spaceport_railroad1_v1": (59, 103),
    "spaceport_railroad2_v1": (61, 103),
    "cargo_rocket_assembly_factory_place_v1": (43, 330),
    "cargo_rocket_assembly_factory_place_bg": (-27, 156),
    "cargo_rocket_assembly_factory_buildsite_v1": (-97, 237),
    "cargo_rocket_assembly_factory_buildsite_bg": (-27, 238),
    "cargo_rocket_assembly_factory_buildsite_1_d_animation": (-158, -28),
    "cargo_rocket_assembly_factory_buildsite_2_d_animation": (-34, -30),
    "cargo_rocket_assembly_factory_buildsite_3_d_animation": (-34, -30),
    "cargo_rocket_assembly_factory_buildsite_4_d_animation": (-34, -30),
    "cargo_rocket_assembly_factory_buildsite_5_d_animation": (-541, -180),
    "cargo_rocket_assembly_factory_stage1_v1": (-27, 215),
    "cargo_rocket_assembly_factory_stage1_bg": (-27, 215),
    "cargo_rocket_assembly_factory_stage1_top": (-273, 143),
    "cargo_rocket_assembly_factory_stage1_d_animation": (-224, -204),
    "cargo_rocket_assembly_factory_stage2_v1": (-27, 314),
    "cargo_rocket_assembly_factory_stage2_bg": (-25, 315),
    "cargo_rocket_assembly_factory_stage2_top": (-217, 138),
    "cargo_rocket_assembly_factory_stage3_v1": (8, 315),
    "cargo_rocket_assembly_factory_stage3_bg": (9, 315),
    "cargo_rocket_assembly_factory_stage3_top": (-225, 182),
    # The pad background covers the first two tiles. Move the run two
    # pitches toward the plant and align it to the short baked exit stub.
    # cargo3 uses custom_images for 1/2 and ABBA key 44 for 3.
    "spaceport_cargo3_railroad1_v1": (-141, 35),
    "spaceport_cargo3_railroad2_v1": (-38, 86),
    "spaceport_railroad3_v1": (-141, 35),
    "cargo_rocket_launching_pad_place_v1": (285, 400),
    "cargo_rocket_launching_pad_place_bg": (115, 251),
    "cargo_rocket_launching_pad_buildsite_v1": (133, 303),
    "cargo_rocket_launching_pad_buildsite_bg": (176, 303),
    "cargo_rocket_launching_pad_buildsite_1_d_animation": (0, -9),
    "cargo_rocket_launching_pad_buildsite_2_d_animation": (0, -9),
    "cargo_rocket_launching_pad_buildsite_3_d_animation": (-130, -85),
    "cargo_rocket_launching_pad_stage1": (-234, 232),
    "cargo_rocket_launching_pad_stage1_bg": (153, 340),
    "cargo_rocket_launching_pad_stage1_v1": (151, 340),
    "cargo_rocket_launching_pad_stage1_v1_no_ff": (151, 340),
    "cargo_rocket_launching_pad_stage1_d_animation": (-428, 154),
    "cargo1_v1": (-264, 251),
    "cargo2_v1": (-250, 269),
    "cargo3_v1": (-236, 343),
    "smoke_up_cargo_d_animation": (0, -9),
    "smoke_down_cargo": (-199, 97),
    "stapeli_cargo_rocket_sqf": (-234, 232),
    # Restore all 6 classic 2018 Water Supply System `(36, 47)` static sprite
    # anchors overwritten when rev-83782 shifted `water_sys_*` to `(34, 48)`.
    # Verified to 0px against untouched 2018 `water_system_stage2/3_new_v1_no_ff`,
    # `water_system_stage2_new_0_2_animation (-145, 184)`,
    # `water_system_buildsite` welder animation `(-104, 61)`, river bank intake,
    # and `road_links (1, 4) -> (37, 51)` flush with city highway `(38, 51)`.
    # Also explicitly restores `water_system_place_v1` to its native `(-89, 181)`.
    "water_system_place_v1": (-89, 181),
    "water_system_buildsite_v1": (19, 87),
    "water_system_stage1_new_v1": (18, 87),
    "water_system_stage2_new_v1": (18, 146),
    "water_system_stage3_new_v1": (25, 241),
    "water_system_stage4_new_v1": (24, 241),
    # Re-center the 2 legacy WWTP `has_animation` rotating pool bridges that
    # rev-83782 left at pre-shift anchors when moving `wwtp_place_v1` &
    # `wwtp_stage3_v1` to `(30, 50)` (`(-50, -27)` matches `wwtp_stage4_1_d_animation`).
    "wwtp_place_0_2_animation": (-149, -14),
    "wwtp_stage3_0_2_animation": (-160, 75),
    # Restore all 15 classic 2018 Water Station additional module static anchors
    # shifted to `water_stat @ (88, 24)` during rev-83782 `#ПП Энергия города`
    # (`module3_0_v1` was left untouched at `(11, 52)`). Verified to 0px against
    # `city_earth_407.dat`, main water station pipe joints, and untouched 2018
    # `additional_water_station_module{1..4}_{1,3}_0_2_animation` anchors.
    "additional_water_station_module1_0_v1": (-29, 67),
    "additional_water_station_module1_1_v1": (-25, 111),
    "additional_water_station_module1_2_v1": (-6, 103),
    "additional_water_station_module1_3_v1": (6, 112),
    "additional_water_station_module2_0_v1": (-56, 65),
    "additional_water_station_module2_1_v1": (-43, 64),
    "additional_water_station_module2_2_v1": (-28, 78),
    "additional_water_station_module2_3_v1": (-5, 68),
    "additional_water_station_module3_1_v1": (-26, 87),
    "additional_water_station_module3_2_v1": (3, 69),
    "additional_water_station_module3_3_v1": (2, 101),
    "additional_water_station_module4_0_v1": (-13, 43),
    "additional_water_station_module4_1_v1": (19, 84),
    "additional_water_station_module4_2_v1": (1, 79),
    "additional_water_station_module4_3_v1": (4, 77),
    # Restore all 16 classic 2018 Solar Farm additional module static anchors
    # shifted to `solar_farm_new @ (90, 32)` during rev-83782 `#ПП Энергия города`.
    # Verified to 0px against `city_earth_407.dat` footprints & underground cables.
    "additional_solar_farm_module1_null_v1": (-59, 35),
    "additional_solar_farm_module1_0_v1": (-33, 95),
    "additional_solar_farm_module1_1_v1": (-68, 89),
    "additional_solar_farm_module1_2_v1": (-33, 125),
    "additional_solar_farm_module2_null_v1": (-44, 55),
    "additional_solar_farm_module2_0_v1": (-40, 150),
    "additional_solar_farm_module2_1_v1": (-59, 134),
    "additional_solar_farm_module2_2_v1": (-27, 174),
    "additional_solar_farm_module3_null_v1": (-19, 60),
    "additional_solar_farm_module3_0_v1": (-44, 116),
    "additional_solar_farm_module3_1_v1": (51, 118),
    "additional_solar_farm_module3_2_v1": (51, 141),
    "additional_solar_farm_module4_null_v1": (-23, 27),
    "additional_solar_farm_module4_0_v1": (-2, 51),
    "additional_solar_farm_module4_1_v1": (126, 50),
    "additional_solar_farm_module4_2_v1": (127, 43),
    # Restore 2 Transport Overpass crossing decors shifted to
    # `transport_overpass_project_stage4 @ (25, 72)` back to `(21, 96)` / `(22, 96)`.
    "overpass_crossing3_place_v1": (-21, 40),
    "railway_crossing_place2_v1": (22, 34),
    # Restore 9 Military Base rework sprites/animations absorbed into
    # `satellite_factory @ (286, -46)`, `deep_sea_vehicle_factory_project @ (-49, -207)`,
    # and `coastal_ship_factory @ (149, -98)` back to their classic 2018 factory coords.
    "military_and_space_factory_buildsite_v1": (-113, 57),
    "military_and_space_factory_buildsite_bg": (50, 86),
    "military_and_space_factory_buildsite_0_2": (-57, 170),
    "submarines_factory_stage3_1": (347, 494),
    "submarines_factory_stage3_2": (-661, 498),
    "military_navy_factory_stage4_anim_sqf": (359, 470),
    "military_navy_factory_stage4_anim1_d_animation": (-898, 836),
    "military_navy_factory_stage4_anim2_d_animation": (-350, 562),
    "military_navy_factory_stage4_anim3_d_animation": (95, 68),
    # Restore 11 Room-1 `*_back` distant-view PNG anchors omitted (`key 19` missing)
    # when rev-83782 re-exported `14: 101` PNG records. Each texture is 100% MD5-
    # and pixel-identical (`key 37`) to its anchored `*_place`/`*_buildsite`/`*_stage1`
    # counterpart at `(x + 1, y)`, giving exact 0px world registration `(ax - 50, ay - 25)`.
    "ore_mining_equipment_back": (-95, 51),
    "diamond_mining_equipment_back1": (-193, 643),
    "diamond_mining_equipment_back2": (-50, 55),
    "coal_mining_equipment_back": (-296, -11),
    "mining_logistics_center_back1": (284, 507),
    "mining_logistics_center_back2": (-580, 175),
    "oil_platform1_back": (76, 221),
    "oil_platform2_back1": (76, 221),
    "oil_platform2_back2": (-307, -57),
    "water_well1_back": (50, 90),
    "water_well2_back": (50, 90),
}


def _build_abba3_earth_texture_record(
    name: str,
    md5_hex: str,
    width: int,
    height: int,
    *,
    rev: int = 168,
    tile_size: int | None = None,
) -> bytes:
    """Build an `abba\\x03` textures_2.plist record for an `earth_0_*` PNG tile or mipmap."""
    name_b = name.encode("utf-8")
    fmt_b = b"png8888\x00"
    md5_b = (md5_hex + "\x00").encode("ascii")
    fields = [
        struct.pack("<HBB", 12, 0x47, len(name_b)) + name_b,
        struct.pack("<HBB", 17, 0x47, len(fmt_b)) + fmt_b,
        struct.pack("<HBB", 37, 0x47, len(md5_b)) + md5_b,
        struct.pack("<HBI", 14, 0x04, int(rev)),
        struct.pack("<HBBii", 20, 0x49, 8, int(width), int(height)),
    ]
    if tile_size is not None:
        ts_b = f"{{{int(tile_size)}, {int(tile_size)}}}\x00".encode("ascii")
        fields.append(struct.pack("<HBB", 21, 0x47, len(ts_b)) + ts_b)
    return bytes([0x40, len(fields)]) + b"".join(fields)


def _collect_rebaked_earth_plist_records(
    earth_tiles_dir: Path,
    *,
    prefix: str = AIRPORT_OVERLAY_REBAKE_PREFIX,
) -> dict[str, bytes]:
    """Scan `earth_tiles_dir` for `earth_0_<prefix>_0_*.png` and build exact `abba\\x03` records."""
    records: dict[str, bytes] = {}
    if not earth_tiles_dir.is_dir():
        return records
    pattern = f"earth_0_{prefix}_0_*.png"
    tile_dim = 128
    png_paths = sorted(earth_tiles_dir.glob(pattern), key=lambda p: p.stem)
    for p in png_paths:
        if not p.name.endswith("_mip.png"):
            hdr = p.read_bytes()
            if hdr[:8] == b"\x89PNG\r\n\x1a\n" and len(hdr) >= 24:
                tile_dim = struct.unpack(">I", hdr[16:20])[0]
                break
    for p in png_paths:
        raw = p.read_bytes()
        if raw[:8] != b"\x89PNG\r\n\x1a\n" or len(raw) < 26:
            raise ValueError(f"Invalid PNG in earth_tiles_dir: {p}")
        w, h = struct.unpack(">II", raw[16:24])
        md5_hex = hashlib.md5(raw).hexdigest()
        is_mip = p.name.endswith("_mip.png")
        records[p.stem] = _build_abba3_earth_texture_record(
            p.stem,
            md5_hex,
            w,
            h,
            rev=1088 if is_mip else 168,
            tile_size=tile_dim if is_mip else None,
        )
    return records


def patch_textures_plist_anchors(
    plist_path: str | Path,
    anchor_overrides: dict[str, tuple[int, int]] | None = None,
    *,
    earth_tiles_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Idempotently patch `key 19` anchors and register rebaked `earth_0_z_0_*` PNGs in `abba\\x03` plist."""
    overrides = CLASSIC_407_TEXTURES_PLIST_ANCHOR_PATCHES if anchor_overrides is None else anchor_overrides
    path = Path(plist_path)
    raw = bytearray(path.read_bytes())
    if raw[:8] != b"abba\x03\x00\x00\x00":
        raise ValueError(f"Expected abba\\x03 header in {path}")

    earth_prefix_tag = f"earth_0_{AIRPORT_OVERLAY_REBAKE_PREFIX}_0_"
    scan_dir = Path(earth_tiles_dir) if earth_tiles_dir is not None else path.parent
    desired_earth: dict[str, bytes] = {}
    if earth_tiles_dir is not None or any(scan_dir.glob(f"{earth_prefix_tag}*.png")):
        desired_earth = _collect_rebaked_earth_plist_records(scan_dir)
    manage_earth = bool(desired_earth) or (earth_tiles_dir is not None)
    pending_earth_names = sorted(desired_earth.keys())
    pending_idx = 0

    out = bytearray(b"abba\x03\x00\x00\x00")
    pos = 8
    n = len(raw)
    patched = 0
    matched = 0
    earth_added = 0
    earth_updated = 0
    earth_removed = 0
    seen_earth: set[str] = set()

    def _emit_pending_before(limit_name: str | None) -> None:
        nonlocal pending_idx, patched, earth_added
        while pending_idx < len(pending_earth_names):
            ename = pending_earth_names[pending_idx]
            if limit_name is not None and ename >= limit_name:
                break
            pending_idx += 1
            if ename in seen_earth:
                continue
            erec = desired_earth[ename]
            out.extend(struct.pack("<H", len(erec)))
            out.extend(erec)
            seen_earth.add(ename)
            earth_added += 1
            patched += 1

    while pos + 2 <= n:
        rlen = struct.unpack_from("<H", raw, pos)[0]
        rec_start = pos + 2
        rec_end = rec_start + rlen
        if rec_end > n:
            if manage_earth:
                _emit_pending_before(None)
            out.extend(raw[pos:])
            pos = n
            break
        rec_bytes = bytearray(raw[rec_start:rec_end])
        p = 0
        tag = rec_bytes[0] if rec_bytes else 0
        name_str = ""
        anc_val_off: int | None = None
        cnt = 0
        hdr_len = 0
        if tag in (0x40, 0x80):
            p += 1
            if tag == 0x40:
                cnt = rec_bytes[p]
                p += 1
                hdr_len = 2
            else:
                cnt = struct.unpack_from("<H", rec_bytes, p)[0]
                p += 2
                hdr_len = 3
            # Animated sheets can omit their zero anchor. Walk past the
            # embedded key 22 dictionary before deciding to append key 19.
            remaining = [cnt]
            while remaining:
                if not remaining[-1]:
                    remaining.pop()
                    continue
                remaining[-1] -= 1
                if p + 3 > len(rec_bytes):
                    break
                k = struct.unpack_from("<H", rec_bytes, p)[0] if len(remaining) == 1 else None
                ft = rec_bytes[p + 2]
                p += 3
                if ft in (0x40, 0x80):
                    child_count, p = _read_count(rec_bytes, p, ft)
                    remaining.append(child_count)
                elif ft == 0x47:
                    ln = rec_bytes[p]
                    p += 1
                    if k == 12:
                        name_str = rec_bytes[p : p + ln].rstrip(b"\x00").decode("utf-8", "replace")
                    p += ln
                elif ft == 0x87:
                    ln = struct.unpack_from("<H", rec_bytes, p)[0]
                    p += 2
                    if k == 12:
                        name_str = rec_bytes[p : p + ln].rstrip(b"\x00").decode("utf-8", "replace")
                    p += ln
                elif ft == 0x49:
                    ln = rec_bytes[p]
                    p += 1
                    if k == 19 and ln == 8:
                        anc_val_off = p
                    p += ln
                elif ft == 0x89:
                    ln = struct.unpack_from("<H", rec_bytes, p)[0]
                    p += 2
                    if k == 19 and ln == 8:
                        anc_val_off = p
                    p += ln
                elif ft in (0x04, 0x05):
                    p += 4
                elif ft == 0x02:
                    p += 2
                elif ft in (0x01, 0x03):
                    p += 1
                elif ft == 0x00:
                    pass
                else:
                    break
            if manage_earth and name_str:
                _emit_pending_before(name_str)
            if manage_earth and name_str.startswith(earth_prefix_tag):
                if name_str in desired_earth:
                    want_rec = desired_earth[name_str]
                    if bytes(rec_bytes) != want_rec:
                        rec_bytes = bytearray(want_rec)
                        earth_updated += 1
                        patched += 1
                    seen_earth.add(name_str)
                else:
                    earth_removed += 1
                    patched += 1
                    pos = rec_end
                    continue
            if name_str in overrides:
                matched += 1
                desired = overrides[name_str]
                if anc_val_off is not None:
                    cur = struct.unpack_from("<ii", rec_bytes, anc_val_off)
                    if cur != desired:
                        struct.pack_into("<ii", rec_bytes, anc_val_off, int(desired[0]), int(desired[1]))
                        patched += 1
                elif not remaining and p == len(rec_bytes):
                    new_cnt = cnt + 1
                    new_hdr = bytes([0x40, new_cnt]) if new_cnt < 256 else (bytes([0x80]) + struct.pack("<H", new_cnt))
                    rec_bytes = bytearray(
                        new_hdr
                        + bytes(rec_bytes[hdr_len:])
                        + struct.pack("<HBBii", 19, 0x49, 8, int(desired[0]), int(desired[1]))
                    )
                    patched += 1
        out.extend(struct.pack("<H", len(rec_bytes)))
        out.extend(rec_bytes)
        pos = rec_end
    else:
        if manage_earth:
            _emit_pending_before(None)
        if pos < n and not (n - pos == 1 and raw[pos] == 0):
            out.extend(raw[pos:])
    if patched:
        if len(out) % 8192 == 0:
            out.append(0)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(bytes(out))
        tmp.replace(path)
    return {
        "path": str(path),
        "matched": matched,
        "patched": patched,
        "earth_records_added": earth_added,
        "earth_records_updated": earth_updated,
        "earth_records_removed": earth_removed,
        "earth_records_total": len(desired_earth),
        "size": len(out) if patched else len(raw),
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
        action="append",
        type=Path,
        default=[],
        help="Optional (repeatable): patch Lua scripts and 4.07 UI theme colors in-place inside a UI zip (object_images or client_images_update)",
    )
    parser.add_argument(
        "--baseline-apk",
        type=Path,
        default=None,
        help="Optional: read-only Megapolis 4.07 APK used as the color/shadow baseline when patching UI zips",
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
        "--earth-asset-cache-dir",
        type=Path,
        default=None,
        help="Optional: read-only iCity/ asset cache directory used by --adapt-city-earth to rebake Room 0 airport overlay tiles",
    )
    parser.add_argument(
        "--earth-out-icity-dir",
        type=Path,
        default=None,
        help="Optional: output iCity/ directory for rebaked earth overlay tiles (defaults to <DST_DAT_DIR>/iCity when --earth-asset-cache-dir is set)",
    )
    parser.add_argument(
        "--adapt-city-quests",
        nargs=2,
        metavar=("SRC_QUESTS_YML", "DST_QUESTS_YML"),
        type=Path,
        default=None,
        help="Optional: adapt rev-83782 city_quests.yml for 4.07 era purity (block 2024 redesign/goal_rewards, revive 2016-2018 classic quests)",
    )
    parser.add_argument(
        "--patch-textures-plist",
        action="append",
        type=Path,
        default=[],
        help="Optional (repeatable): patch key 19 texture anchors in-place inside an abba\\x03 textures plist",
    )
    parser.add_argument(
        "--industrial-capacity-scale",
        type=int,
        default=INDUSTRIAL_CAPACITY_SCALE,
        help=f"Multiplier for Room 1 mineral station limits, mining_warehouse, and central_warehouse capacities (default: {INDUSTRIAL_CAPACITY_SCALE}; pass 1 for strict 2018 baseline)",
    )
    parser.add_argument(
        "--railway-capacity-scale",
        type=int,
        default=RAILWAY_CAPACITY_SCALE,
        help=f"Multiplier for Room 0 passenger railway station passenger/coin limits and international terminal passenger capacity (default: {RAILWAY_CAPACITY_SCALE}; pass 1 for strict 2018 baseline)",
    )
    parser.add_argument(
        "--beltway-coins-limit-scale",
        type=int,
        default=BELTWAY_COINS_LIMIT_SCALE,
        help=f"Multiplier for Ring Road hub coins_limit values on beltway_transportation_base objects (default: {BELTWAY_COINS_LIMIT_SCALE}; pass 1 for strict 2018 baseline)",
    )
    parser.add_argument(
        "--signal-tower-coins-limit-scale",
        type=int,
        default=SIGNAL_TOWER_COINS_LIMIT_SCALE,
        help=f"Multiplier for GSM Signal Tower base coins_limit values on population_picker_base objects (default: {SIGNAL_TOWER_COINS_LIMIT_SCALE}; pass 1 for strict 2018 baseline)",
    )
    args = parser.parse_args()
    report = adapt_city_items_for_407(
        args.src,
        args.dst,
        industrial_capacity_scale=args.industrial_capacity_scale,
        railway_capacity_scale=args.railway_capacity_scale,
        beltway_coins_limit_scale=args.beltway_coins_limit_scale,
        signal_tower_coins_limit_scale=args.signal_tower_coins_limit_scale,
    )
    print(json.dumps(report, indent=2))
    extracted_catalog: dict[str, dict[str, Any]] | None = None
    if args.export_catalog or args.adapt_city_quests:
        extracted_catalog = extract_catalog_from_abba2(args.dst, adapted_407=True)
    if args.export_catalog and extracted_catalog is not None:
        global_configs = extract_global_configs_from_abba2(args.dst, adapted_407=True)
        args.export_catalog.parent.mkdir(parents=True, exist_ok=True)
        args.export_catalog.write_text(
            json.dumps(
                {
                    "version": "abba2-407-adapted",
                    "objects": extracted_catalog,
                    "configs": global_configs,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        print(f"Exported {len(extracted_catalog)} objects to {args.export_catalog}")
    if args.merge_hierarchy:
        h_report = adapt_city_hierarchy_for_407(
            *args.merge_hierarchy,
            quests_updates_path=args.quests_updates,
            city_items_bin_path=args.dst,
        )
        print(json.dumps(h_report, indent=2))
    if args.adapt_city_options:
        o_report = adapt_city_options_for_407(*args.adapt_city_options)
        print(json.dumps(o_report, indent=2))
    for ui_zip_path in args.patch_object_images_zip:
        z_report = adapt_object_images_zip_for_407(ui_zip_path, baseline_apk=args.baseline_apk)
        print(json.dumps(z_report, indent=2))
    if args.adapt_city_earth:
        e_report = adapt_city_earth_for_407(
            *args.adapt_city_earth,
            earth_asset_cache_dir=args.earth_asset_cache_dir,
            out_icity_dir=args.earth_out_icity_dir,
        )
        print(json.dumps(e_report, indent=2))
    if args.adapt_city_quests:
        q_report = adapt_city_quests_for_407(
            *args.adapt_city_quests,
            catalog=extracted_catalog,
        )
        print(json.dumps(q_report, indent=2))
    for plist_path in args.patch_textures_plist:
        earth_dir = args.earth_out_icity_dir
        if earth_dir is None and args.adapt_city_earth and args.earth_asset_cache_dir is not None:
            earth_dir = args.adapt_city_earth[1].parent / "iCity"
        p_report = patch_textures_plist_anchors(plist_path, earth_tiles_dir=earth_dir)
        print(json.dumps(p_report, indent=2))
    hierarchy_path = args.merge_hierarchy[2] if args.merge_hierarchy else args.dst.with_name("city_hierarchy_407.yml")
    requests_path = args.dst.with_name("city_requests.yml")
    if not args.merge_hierarchy and not hierarchy_path.is_file():
        hierarchy_path = args.src.with_name(hierarchy_path.name)
    if not requests_path.is_file():
        requests_path = args.src.with_name(requests_path.name)
    if hierarchy_path.is_file() and requests_path.is_file():
        from .contract_assistance import compile_contract_assistance

        count = compile_contract_assistance(args.dst, hierarchy_path, requests_path, args.export_catalog)
        print(f"Configured contract assistance for {count} contracts")
    else:
        missing = ", ".join(str(path) for path in (hierarchy_path, requests_path) if not path.is_file())
        print(f"Warning: skipped contract assistance; missing {missing}", file=sys.stderr)


if __name__ == "__main__":
    main()
