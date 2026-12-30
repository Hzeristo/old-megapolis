from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any


PROFILE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")

# Legacy 3-NPC tuple kept for v1 JSON API & unit test backward compatibility.
NPC_IDS = ("npc_01", "npc_02", "npc_03")

NPC_ROSTER_PATH = Path(__file__).resolve().parents[2] / "content" / "npc_roster.json"

_FALLBACK_SOLO_NPC_ROSTER: tuple[dict[str, Any], ...] = (
    {"npc_id": "npc_01", "user_id": "900001", "name": "sleepy_crane92", "city_name": "Harbor 92", "level": 12, "exp": 4200},
    {"npc_id": "npc_02", "user_id": "900002", "name": "miso_ramen_x", "city_name": "Kuro Bay", "level": 15, "exp": 6500},
    {"npc_id": "npc_03", "user_id": "900003", "name": "brick_goblin", "city_name": "Rustbelt", "level": 18, "exp": 9400},
)


def load_solo_npc_roster(path: Path = NPC_ROSTER_PATH) -> tuple[dict[str, Any], ...]:
    """Load editable single-player NPC handles from `content/npc_roster.json`."""
    if path.is_file():
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, list) and raw:
            return tuple(dict(entry) for entry in raw if isinstance(entry, dict) and entry.get("user_id"))
    return _FALLBACK_SOLO_NPC_ROSTER


# 100 single-player NPC mayors served to Megapolis 4.07 profiles (`apk_*`).
# Numeric `user_id` values (`900001..900100`) guarantee compatibility with both
# numeric and string friend-ID checks in `libaCity.so`.
SOLO_NPC_ROSTER: tuple[dict[str, Any], ...] = load_solo_npc_roster()
SOLO_NPC_BY_ID: dict[str, dict[str, Any]] = {entry["npc_id"]: entry for entry in SOLO_NPC_ROSTER}
SOLO_NPC_BY_USER_ID: dict[str, dict[str, Any]] = {entry["user_id"]: entry for entry in SOLO_NPC_ROSTER}
CONTRACT_VISITORS_ATTR = "contract_visitors"

# Permanent Megapolis 4.07 rooms (verified from city_earth_407.dat, city_options.yml,
# and city_hierarchy_407.yml `room_zone_unlocks`).
ROOM_DEFAULTS: dict[int, dict[str, Any]] = {
    0: {
        "name": "Megapolis",
        "lock_item": "",
        "unlock_level": 1,
        "unlocked_default": True,
        "zero_x": 45,
        "zero_y": 45,
        "size_x": 54,
        "size_y": 54,
        "grow_type": "center",
        "bounds": {"size_x": {"x": 45, "y": 45, "width": 9, "height": 9}},
    },
    1: {
        "name": "Mining Industry",
        "lock_item": "mining_unlock",
        "unlock_level": 28,
        "unlocked_default": False,
        "zero_x": 115,
        "zero_y": 0,
        "size_x": 124,
        "size_y": 9,
        "grow_type": "low_corner",
        "bounds": {"size_x": {"x": 115, "y": 0, "width": 9, "height": 9}},
    },
    2: {
        "name": "Tourist Island",
        "lock_item": "tourist_island_unlock",
        "unlock_level": 33,
        "unlocked_default": False,
        "zero_x": 41,
        "zero_y": 41,
        "size_x": 50,
        "size_y": 50,
        "grow_type": "right_corner",
        "bounds": {"size_x": {"x": 41, "y": 41, "width": 9, "height": 9}},
    },
    4: {
        "name": "Las Megas",
        "lock_item": "gambling_zone_unlock",
        "unlock_level": 38,
        "unlocked_default": False,
        "zero_x": 41,
        "zero_y": 0,
        "size_x": 50,
        "size_y": 9,
        "grow_type": "low_corner",
        "bounds": {"size_x": {"x": 41, "y": 0, "width": 9, "height": 9}},
    },
    5: {
        "name": "Rocky Mountains",
        "lock_item": "mountains_unlock",
        "unlock_level": 25,
        "unlocked_default": False,
        "zero_x": 50,
        "zero_y": 41,
        "size_x": 59,
        "size_y": 50,
        "grow_type": "top_corner",
        "bounds": {"size_x": {"x": 50, "y": 41, "width": 9, "height": 9}},
    },
}

# Authoritative 4.07 territory zone anchor & growth formulas extracted from
# `city_items_2.bin` (`rk=10200 -> 10582`, parsed by `sqc_base_rooms_coordinates_serializer`
# `0x01a4a908` and evaluated by `sqc_city_info::increase_field_rect` `0x01530330`):
#   x = x0 + int(fx * size),  y = y0 + int(fy * size)  (C truncation toward zero).
ROOM_ZONE_COORDINATES: dict[int, dict[str, dict[str, Any]]] = {
    0: {
        "size_x": {"zone_id": 1, "x0": 49, "y0": 49, "fx": -0.5, "fy": -0.5, "max_x": 41, "max_y": 41, "default_x": 9, "default_y": 9},
        "size_x_2": {"zone_id": 2, "x0": 24, "y0": 49, "fx": -1.0, "fy": -0.5, "max_x": 41, "max_y": 41, "default_x": 9, "default_y": 9},
        "size_x_3": {"zone_id": 3, "x0": 24, "y0": 24, "fx": -1.0, "fy": -1.0, "max_x": 41, "max_y": 41, "default_x": 9, "default_y": 9},
        "size_x_4": {"zone_id": 4, "x0": 52, "y0": 7, "fx": 0.0, "fy": -1.0, "max_x": 41, "max_y": 41, "default_x": 9, "default_y": 9},
        "size_x_5": {"zone_id": 5, "x0": 31, "y0": 97, "fx": 0.0, "fy": 0.0, "max_x": 41, "max_y": 41, "default_x": 9, "default_y": 9},
        "size_x_6": {"zone_id": 6, "x0": 118, "y0": 30, "fx": 0.0, "fy": 0.0, "max_x": 41, "max_y": 41, "default_x": 9, "default_y": 9},
        "size_x_7": {"zone_id": 7, "x0": 22, "y0": 97, "fx": -1.0, "fy": 0.0, "max_x": 39, "max_y": 39, "default_x": 9, "default_y": 9},
        "size_x_8": {"zone_id": 8, "x0": -33, "y0": 50, "fx": -1.0, "fy": -1.0, "max_x": 41, "max_y": 41, "default_x": 9, "default_y": 9},
        "size_x_9": {"zone_id": 9, "x0": 83, "y0": -129, "fx": -1.0, "fy": -1.0, "max_x": 41, "max_y": 41, "default_x": 9, "default_y": 9},
        "size_x_10": {"zone_id": 10, "x0": 43, "y0": 220, "fx": -1.0, "fy": 0.0, "max_x": 41, "max_y": 41, "default_x": 9, "default_y": 9},
        "size_x_11": {"zone_id": 11, "x0": 146, "y0": -296, "fx": -1.0, "fy": -1.0, "max_x": 41, "max_y": 41, "default_x": 9, "default_y": 9},
        "size_x_12": {"zone_id": 12, "x0": 182, "y0": -260, "fx": 0.0, "fy": 0.0, "max_x": 41, "max_y": 41, "default_x": 9, "default_y": 9},
    },
    1: {
        "size_x": {"zone_id": 1, "x0": 124, "y0": 0, "fx": -1.0, "fy": 0.0, "max_x": 41, "max_y": 41, "default_x": 9, "default_y": 9},
        "size_x_2": {"zone_id": 2, "x0": 40, "y0": 0, "fx": -1.0, "fy": 0.0, "max_x": 41, "max_y": 41, "default_x": 9, "default_y": 9},
        "size_x_3": {"zone_id": 3, "x0": 40, "y0": 84, "fx": -1.0, "fy": 0.0, "max_x": 41, "max_y": 41, "default_x": 9, "default_y": 9},
        "size_x_4": {"zone_id": 4, "x0": 114, "y0": 99, "fx": -1.0, "fy": 0.0, "max_x": 41, "max_y": 41, "default_x": 9, "default_y": 9},
    },
    2: {
        "size_x": {"zone_id": 1, "x0": 50, "y0": 50, "fx": -1.0, "fy": -1.0, "max_x": 41, "max_y": 41, "default_x": 9, "default_y": 9},
        "size_x_2": {"zone_id": 2, "x0": 105, "y0": 204, "fx": -1.0, "fy": 0.0, "max_x": 41, "max_y": 41, "default_x": 9, "default_y": 9},
        "size_x_3": {"zone_id": 3, "x0": 246, "y0": 74, "fx": -1.0, "fy": 0.0, "max_x": 41, "max_y": 41, "default_x": 9, "default_y": 9},
    },
    4: {
        "size_x": {"zone_id": 1, "x0": 50, "y0": 0, "fx": -1.0, "fy": 0.0, "max_x": 41, "max_y": 41, "default_x": 9, "default_y": 9},
        "size_x_2": {"zone_id": 2, "x0": 71, "y0": -44, "fx": 0.0, "fy": 0.0, "max_x": 11, "max_y": 11, "default_x": 11, "default_y": 11},
        "size_x_3": {"zone_id": 3, "x0": 76, "y0": -75, "fx": 0.0, "fy": 0.0, "max_x": 15, "max_y": 15, "default_x": 15, "default_y": 15},
        "size_x_4": {"zone_id": 4, "x0": 109, "y0": -86, "fx": 0.0, "fy": 0.0, "max_x": 17, "max_y": 17, "default_x": 17, "default_y": 17},
        "size_x_5": {"zone_id": 5, "x0": 96, "y0": -52, "fx": 0.0, "fy": 0.0, "max_x": 19, "max_y": 19, "default_x": 19, "default_y": 19},
        "size_x_6": {"zone_id": 6, "x0": 132, "y0": -56, "fx": 0.0, "fy": 0.0, "max_x": 25, "max_y": 25, "default_x": 25, "default_y": 25},
        "size_x_7": {"zone_id": 7, "x0": 96, "y0": -120, "fx": 0.0, "fy": 0.0, "max_x": 17, "max_y": 17, "default_x": 17, "default_y": 17},
        "size_x_8": {"zone_id": 8, "x0": 94, "y0": 29, "fx": 0.0, "fy": 0.0, "max_x": 41, "max_y": 41, "default_x": 9, "default_y": 9},
    },
    5: {
        "size_x": {"zone_id": 1, "x0": 50, "y0": 50, "fx": 0.0, "fy": -1.0, "max_x": 41, "max_y": 41, "default_x": 9, "default_y": 9},
        "size_x_2": {"zone_id": 2, "x0": 0, "y0": -39, "fx": -1.0, "fy": 0.0, "max_x": 41, "max_y": 41, "default_x": 9, "default_y": 9},
        "size_x_3": {"zone_id": 3, "x0": 151, "y0": -148, "fx": -1.0, "fy": -1.0, "max_x": 41, "max_y": 41, "default_x": 9, "default_y": 9},
    },
}

# Authoritative 4.07 territory sub-zone unlock rules matching
# `city_options_407.yml -> roads -> "<room>" -> zone_road_objects` and
# `city_hierarchy_407.yml -> room_zone_unlocks`.
ROOM_ZONE_UNLOCK_RULES: dict[tuple[int, str], dict[str, Any]] = {
    # Room 0 (Megapolis)
    (0, "size_x_2"): {
        "expand_class": "city2_expand9_real",
        "initial_size": 9,
        "unlock_types": ("road_junction", "road_junction_project_stage3"),
        "extra_objects": (),
        # In-zone portion of the Room 0 road segment (20, 53)–(20, 58).
        "access_road_tiles": ((20, 53),),
        # The approach is also missing in saves that completed the junction before rev 112.
        "access_road_backfill_tiles": tuple((20, y) for y in range(54, 59)),
    },
    (0, "size_x_3"): {
        "expand_class": "city3_expand9_real",
        "initial_size": 9,
        "unlock_types": ("marine_station",),
        "extra_objects": (),
    },
    (0, "size_x_4"): {
        "expand_class": "city4_expand13_real",
        "initial_size": 13,
        "unlock_types": ("underwater_tunnel_step5_stage2",),
        "extra_objects": (
            {"type_name": "business_sculpture", "x": 57, "y": 1, "rotation": 0},
            {"type_name": "business_coast_park", "x": 57, "y": 4, "rotation": 0},
        ),
    },
    (0, "size_x_5"): {
        "expand_class": "city5_expand9_real",
        "initial_size": 9,
        "unlock_types": ("transport_overpass", "transport_overpass_project_stage4"),
        "extra_objects": (),
        # In-zone portion of the Room 0 road segment (31, 97)–(71, 97).
        "access_road_tiles": tuple((x, 97) for x in range(31, 40)),
    },
    (0, "size_x_6"): {
        "expand_class": "city6_expand9_real",
        "initial_size": 9,
        "unlock_types": ("heliport_stage2", "heliport_stage3", "heliport_stage4"),
        "extra_objects": (),
    },
    (0, "size_x_7"): {
        "expand_class": "city7_expand9_real",
        "initial_size": 9,
        "unlock_types": ("logistics_center_stage2",),
        "extra_objects": (),
        # Continue the static junction tile at (16, 97) into the logistics territory.
        "access_road_tiles": ((16, 98), (16, 99)),
    },
    (0, "size_x_8"): {
        "expand_class": "city8_expand9_real",
        "initial_size": 9,
        "unlock_types": (
            "beyond_river_station_final",
            "beyond_river_station_stage1",
            "beyond_river_station_stage2",
        ),
        "extra_objects": (),
    },
    (0, "size_x_9"): {
        "expand_class": "city9_expand9_real",
        "initial_size": 9,
        "unlock_types": ("tunnel_inlet_out", "tunnel_inlet_out_project_stage4"),
        "extra_objects": (),
    },
    (0, "size_x_10"): {
        "expand_class": "city10_expand9_real",
        "initial_size": 9,
        "unlock_types": ("bridge_leviathan_stage1", "bridge_leviathan_project_stage4"),
        "extra_objects": (),
    },
    (0, "size_x_11"): {
        "expand_class": "city11_expand9_real",
        "initial_size": 9,
        "unlock_types": ("factory_eco_plast_stage3",),
        "extra_objects": (),
    },
    (0, "size_x_12"): {
        "expand_class": "city12_expand9_real",
        "initial_size": 9,
        "unlock_types": ("factory_eco_plast_stage3",),
        "extra_objects": (),
    },
    # Room 1 (Mining Industry)
    (1, "size_x_2"): {
        "expand_class": "city2_room1_expand9_real",
        "initial_size": 9,
        "unlock_types": (
            "bridge_kutang",
            "bridge_everest",
            "bridge_mont_blanc",
            "bridge_kutang_project_stage3",
            "bridge_everest_project_stage3",
            "bridge_mont_blanc_project_stage3",
        ),
        "extra_objects": (),
    },
    (1, "size_x_3"): {
        "expand_class": "city3_room1_expand9_real",
        "initial_size": 9,
        "unlock_types": (
            "bridge_everest",
            "bridge_diamir",
            "bridge_everest_project_stage3",
            "bridge_diamir_project_stage3",
        ),
        "extra_objects": (),
    },
    (1, "size_x_4"): {
        "expand_class": "city4_room1_expand9_real",
        "initial_size": 9,
        "unlock_types": (
            "mining_tunnel2",
            "mining_tunnel1",
            "bridge_diamir",
            "mining_tunnel2_project_stage3",
            "bridge_diamir_project_stage3",
        ),
        "extra_objects": (),
    },
    # Room 2 (Tourist Island)
    (2, "size_x_2"): {
        "expand_class": "city2_room2_expand9_real",
        "initial_size": 9,
        "unlock_types": ("floating_ferry_terminal_stage2",),
        "extra_objects": (),
    },
    (2, "size_x_3"): {
        "expand_class": "city3_room2_expand9_real",
        "initial_size": 9,
        "unlock_types": ("water_aerodrome_amphibian_stage2",),
        "extra_objects": (),
    },
    # Room 4 (Las Megas)
    (4, "size_x_2"): {
        "expand_class": "city2_room4_expand11_real",
        "initial_size": 11,
        "unlock_types": ("bridge_constellation",),
        "extra_objects": (),
    },
    (4, "size_x_3"): {
        "expand_class": "city3_room4_expand15_real",
        "initial_size": 15,
        "unlock_types": ("vega_bridge",),
        "extra_objects": (),
    },
    (4, "size_x_4"): {
        "expand_class": "city4_room4_expand17_real",
        "initial_size": 17,
        "unlock_types": ("genesis_bridge",),
        "extra_objects": (),
    },
    (4, "size_x_5"): {
        "expand_class": "city5_room4_expand19_real",
        "initial_size": 19,
        "unlock_types": ("salamander_bridge",),
        "extra_objects": (),
    },
    (4, "size_x_6"): {
        "expand_class": "city6_room4_expand25_real",
        "initial_size": 25,
        "unlock_types": ("bridge_zephyr",),
        "extra_objects": (),
    },
    (4, "size_x_7"): {
        "expand_class": "city7_room4_expand17_real",
        "initial_size": 17,
        "unlock_types": ("bridge_zaragoza_stage1",),
        "extra_objects": (),
    },
    (4, "size_x_8"): {
        "expand_class": "city8_room4_expand9_real",
        "initial_size": 9,
        "unlock_types": (
            "gambling_game_center_drive_stage1",
            "gambling_game_center_drive_stage2",
            "gambling_game_center_drive_stage3",
            "gambling_game_center_drive_stage4",
        ),
        "extra_objects": (),
    },
    # Room 5 (Rocky Mountains)
    (5, "size_x_2"): {
        "expand_class": "city2_room5_expand9_real",
        "initial_size": 9,
        "unlock_types": ("left_bridge_span_alman_stage1",),
        "extra_objects": (),
    },
    (5, "size_x_3"): {
        "expand_class": "city3_room5_expand9_real",
        "initial_size": 9,
        "unlock_types": ("innovative_thermal_accumulator_stage3",),
        "extra_objects": (),
    },
}


def compute_zone_rect(coord: dict[str, Any], size: int) -> dict[str, int]:
    """Compute exact 4.07 territory rect (`x = x0 + int(fx * size)`, `y = y0 + int(fy * size)`)."""
    sz = max(1, int(size))
    x0 = int(coord.get("x0") or 0)
    y0 = int(coord.get("y0") or 0)
    fx = float(coord.get("fx") or 0.0)
    fy = float(coord.get("fy") or 0.0)
    return {
        "x": x0 + int(fx * sz),
        "y": y0 + int(fy * sz),
        "width": sz,
        "height": sz,
    }

# Native Megapolis 4.07 Bank SKU rewards (`libaCity.so` 0x2a79400..0x2a79ed8).
# Values are `(coins_delta, gold_delta)`.
BANK_SKU_REWARDS: dict[str, tuple[int, int]] = {
    "com.socialquantum.acity.10000coins": (10_000, 0),
    "com.socialquantum.acity.50000coins": (50_000, 0),
    "com.socialquantum.acity.150000coins": (150_000, 0),
    "com.socialquantum.acity.350000coins": (350_000, 0),
    "com.socialquantum.acity.600000coins": (600_000, 0),
    "com.socialquantum.acity.1500000coins": (1_500_000, 0),
    "com.socialquantum.acity.5000000coins": (5_000_000, 0),
    "com.socialquantum.acity.12000000coins": (12_000_000, 0),
    "com.socialquantum.acity.sq.3mega": (0, 3),
    "com.socialquantum.acity.sq.10mega": (0, 10),
    "com.socialquantum.acity.sq.30mega": (0, 30),
    "com.socialquantum.acity.sq.50mega": (0, 50),
    "com.socialquantum.acity.sq.100mega.new": (0, 100),
    "com.socialquantum.acity.sq.250mega": (0, 250),
    "com.socialquantum.acity.sq.750mega": (0, 750),
    "com.socialquantum.acity.sq.1700mega": (0, 1700),
    "com.socialquantum.acity.sq.c2c1": (50_000, 10),
    "com.socialquantum.acity.sq.c2c2": (250_000, 50),
    "com.socialquantum.acity.sq.c2c3": (1_000_000, 200),
    "com.socialquantum.acity.sq.sp1": (50_000, 15),
    "com.socialquantum.acity.sq.sp2": (150_000, 45),
    "com.socialquantum.acity.sq.sp3": (500_000, 120),
    "com.socialquantum.acity.sq.sp4": (1_500_000, 350),
}

# Standard gold -> coins exchange rates for `buy_coins` / `gold_to_coins`.
GOLD_TO_COINS_TABLE: dict[int, int] = {
    1: 10_000,
    3: 35_000,
    5: 60_000,
    10: 150_000,
    20: 350_000,
    30: 600_000,
    50: 1_500_000,
    100: 5_000_000,
    200: 12_000_000,
}

# Curated classic 2018 core construction materials & expansion deeds for daily solo NPC gifts.
COMMON_SOLO_GIFT_MATERIALS: tuple[str, ...] = (
    "brick",
    "rope",
    "steel_girder",
    "concrete_plates",
    "concrete_solution",
    "cement",
    "glass",
    "steel",
    "steel_reinforcing",
    "paint",
    "wired_glass",
    "asphalt",
    "steel_cable",
    "tube",
    "pile",
    "sand",
    "project",
    "waterproofing",
    "aluminum_profile",
    "act_of_expanding",
)

DAILY_NPC_GIFT_COUNT = 60
ASK_FRIENDS_REPLY_COUNT = 10

# Phase C transport constants (verified from city_hierarchy.yml L26526..26638,
# city_items_2.bin rk=10200 key 10505 (`bus` distance matrix 10265 & default
# region 10264="NorthAmerica"), and libaCity.so 0x00c74de8 / 0x0111cb18 /
# 0x0113d590 / 0x015c16a4 / 0x01545ad8..0x01547b08).
BUS_REGIONS: tuple[str, ...] = (
    "WestEurope",
    "EastEurope",
    "SouthAmerica",
    "Asia",
    "Australia",
    "NearEast",
    "Africa",
    "NorthAmerica",
)
BUS_REGION_COUNTRIES: dict[str, tuple[str, ...]] = {
    "WestEurope": ("United Kingdom", "Germany", "France", "Italy", "Spain", "Netherlands", "Switzerland"),
    "EastEurope": ("Poland", "Czech Republic", "Sweden", "Norway", "Finland", "Hungary"),
    "SouthAmerica": ("Argentina", "Chile", "Colombia"),
    "Asia": ("Singapore", "Thailand", "India", "Malaysia"),
    "Australia": ("Australia", "New Zealand"),
    "NearEast": ("United Arab Emirates", "Israel"),
    "Africa": ("Morocco", "Egypt", "Tunisia"),
    "NorthAmerica": ("Canada", "Mexico"),
}
DEFAULT_PLAYER_BUS_REGION = "NorthAmerica"
FRIEND_STATION_FLAGS: tuple[str, ...] = (
    "have_bus_station",
    "have_train_station",
    "have_international_port",
    "have_big_airport",
)
TRANSPORT_XML_NODES: dict[str, str] = {
    "bus": "buses2",
    "train": "train",
    "gambling_train": "gambling_train",
    "mining_trains": "mining_trains",
}
TRANSPORT_STATE_WAIT = 0
TRANSPORT_STATE_WORK = 1
TRANSPORT_STATE_READY = 2
TRANSPORT_STATE_NEEDS_REPAIR = 3
TRANSPORT_STATE_REPAIRING = 4
TRANSPORT_STATE_EXPIRED = 5
DEFAULT_BUS_CREW_SLOTS: tuple[str, ...] = ("driver", "co_driver", "guide")

# Room 0 mid/late-game operational constants (verified from libaCity.so):
# - `sqc::city::queue_contract_state` (`0x014c7afc..0x014c7b20`):
#   new=1, work=2, ready=3; wire attribute `queue="{type_id}:{state},..."` (`0x1484988`).
# - `city_military_board::parse` (`0x01333690..0x013339b0`): up to 9 Pentagon orders.
CONVEYOR_STATE_NEW = 1
CONVEYOR_STATE_WORK = 2
CONVEYOR_STATE_READY = 3
MILITARY_ORDER_SLOTS = 9
MILITARY_ORDER_COOLDOWN_SEC = 1800
MILITARY_ORDER_SKIP_GOLD = 2
# Relaxed single-player building storehouse (`warehouse` / `warehouse_new`)
# capacity: fits cleanly in 4.07 ` %d / %d ` UI counters while allowing full
# district redesign without hitting the original 5-10 slot micro-transaction cap.
DEFAULT_SHED_CAPACITY = 999
WAREHOUSE_TYPE_NAMES: frozenset[str] = frozenset({"warehouse", "warehouse_new"})

# Currency/stat keys that belong on `<country>` attributes and must NEVER be
# stored in SQLite `inventory` or serialized inside `<barn>`.
CURRENCY_BARN_KEYS: frozenset[str] = frozenset(
    {"coins", "gold", "exp", "respect", "population", "level"}
)

DEFAULT_COINS = 41300
DEFAULT_GOLD = 3
DEFAULT_LEVEL = 1
DEFAULT_EXP = 6
DEFAULT_NEXT_LEVEL_EXP = 50
DEFAULT_POPULATION = 1115
DEFAULT_MAX_POPULATION = 2125
DEFAULT_NEXT_OBJECT_ID = 8645200
DEFAULT_NEXT_BARN_ID = 9000001
DEFAULT_NEXT_GIFT_ID = 7000001

# Local-play QOL scaling for Ring Road (`beltway_transportation_base`) hubs:
# 10x coin accumulation ceiling (`11189`) with 2x original passive accrual speed
# (20h = 72,000s to fill the 10x cap instead of 4h = 14,400s for the 1x baseline).
BELTWAY_COINS_LIMIT_SCALE = 10
BELTWAY_BASE_FILL_SECONDS = 14400
BELTWAY_PASSIVE_RATE_SCALE = 2

# Local-play QOL scaling for Room-0 GSM Signal Towers (`population_picker_base`):
# 100x base coin storage ceiling (`11388`, remapped from rev-83782 `11367`) on
# stage1..4 (`3.5M / 5M / 8.5M / 15M`, buildsite remains `0`); modifier buildings
# (`population_picker_up_base`, `11404`/`11405`) remain unscaled.
SIGNAL_TOWER_COINS_LIMIT_SCALE = 100

# Local-play QOL scaling for Room-0 passenger railway route stations
# (`train_station_x_buildsite_base` with `transport_type == "train"`, scaling
# both scalar `11017`/`11018` and `11134` `"limit"` strings for `coins`/`passenger`)
# and International Train Station global passenger warehouse capacity
# (`trains_passengers_capacity` in `root[620]` action rules on `train_station_global_*`):
RAILWAY_CAPACITY_SCALE = 10


class ServiceError(Exception):
    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


@dataclass(frozen=True)
class CommandContext:
    """Authoritative time, room & profile context for a single 4.07 legacy command."""

    profile_id: str
    now_sec: int
    cmd_now_ms: int
    room_id: int = 0


def safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def parse_bool_flag(value: Any) -> int:
    if isinstance(value, bool):
        return 1 if value else 0
    s = str(value or "").strip().lower()
    return 1 if s in {"1", "true", "yes"} else 0


# Native Megapolis 4.07 35-level EXP table (`libaCity.so` 0x02b45440, loaded by
# `sqc_city_level_up_info::load_default` @ 0x01542b84). Above Level 35, each
# level step increases by +1000 (`delta(L -> L+1) = (L - 17) * 1000`, matching
# the exact L26..L35 progression +9k..+17k).
NATIVE_407_LEVEL_EXP_THRESHOLDS: tuple[int, ...] = (
    0,       # Lv.1
    50,      # Lv.2
    140,     # Lv.3
    550,     # Lv.4
    930,     # Lv.5
    1370,    # Lv.6
    1940,    # Lv.7
    2510,    # Lv.8
    3360,    # Lv.9
    4350,    # Lv.10
    5490,    # Lv.11
    6770,    # Lv.12
    8220,    # Lv.13
    9820,    # Lv.14
    11600,   # Lv.15
    13500,   # Lv.16
    15600,   # Lv.17
    17900,   # Lv.18
    20300,   # Lv.19
    22900,   # Lv.20
    25800,   # Lv.21
    28800,   # Lv.22
    32000,   # Lv.23
    35530,   # Lv.24
    38900,   # Lv.25
    46000,   # Lv.26
    55000,   # Lv.27
    65000,   # Lv.28
    76000,   # Lv.29
    88000,   # Lv.30
    101000,  # Lv.31
    115000,  # Lv.32
    130000,  # Lv.33
    146000,  # Lv.34
    163000,  # Lv.35
)


def level_exp_threshold(level: int) -> int:
    """Return cumulative EXP required to reach `level` (1-based) in Megapolis 4.07."""
    lvl = max(1, int(level))
    if lvl <= len(NATIVE_407_LEVEL_EXP_THRESHOLDS):
        return NATIVE_407_LEVEL_EXP_THRESHOLDS[lvl - 1]
    exp = NATIVE_407_LEVEL_EXP_THRESHOLDS[-1]
    for cur in range(len(NATIVE_407_LEVEL_EXP_THRESHOLDS), lvl):
        exp += max(1000, (cur - 17) * 1000)
    return exp


def level_exp_bounds(level: int) -> tuple[int, int]:
    """Return `(current_level_exp, next_level_exp)` for `level` (1-based)."""
    lvl = max(1, int(level))
    return level_exp_threshold(lvl), level_exp_threshold(lvl + 1)


def level_up_reward(new_level: int) -> tuple[int, int]:
    """Return `(coins_reward, gold_reward)` for reaching `new_level`.

    Verified from `libaCity.so` `sqc_city_level_up_info`:
    - `vfunc[7]` (0x01542624): `new_level * level_up_game_balance` (`1000`)
    - `vfunc[8]` (0x01542634): `level_up_real_balance` (`1`)
    """
    lvl = max(1, int(new_level))
    return lvl * 1000, 1


def compute_level_curve(exp: int) -> tuple[int, int, int]:
    """Compute authoritative `(level, current_level_exp, next_level_exp)` from total `exp`."""
    total = max(0, int(exp))
    level = 1
    while level < 500 and total >= level_exp_threshold(level + 1):
        level += 1
    return level, level_exp_threshold(level), level_exp_threshold(level + 1)


def parse_complex_fill(raw: Any) -> dict[str, int]:
    """Parse 4.07 `input_fill` complex_fill (`material:count,material:count`).

    Verified from `libaCity.so` (`0x19d23fc..0x19d24a0` and `0x19d28fc..0x19d29a4`):
    buildsite attached materials are serialized as comma-separated `key:count`
    pairs where `key` is the material `type_name` and `count` is a positive int.
    """
    if raw is None:
        return {}
    text = str(raw).strip()
    if not text or ":" not in text:
        return {}
    result: dict[str, int] = {}
    for entry in text.split(","):
        part = entry.strip()
        if ":" not in part:
            continue
        name, _, raw_count = part.partition(":")
        key = name.strip()
        count = safe_int(raw_count, 0)
        if key and count > 0:
            result[key] = result.get(key, 0) + count
    return result


def format_complex_fill(materials: dict[str, int]) -> str | None:
    """Format attached materials back into 4.07 `input_fill` (`key:count,...`)."""
    pairs = [f"{name}:{int(cnt)}" for name, cnt in sorted(materials.items()) if name and int(cnt) > 0]
    return ",".join(pairs) if pairs else None


def parse_conveyor_queue(raw: Any) -> list[tuple[int, int]]:
    """Parse 4.07 conveyor `queue` wire attribute (`type_id:state,type_id:state`).

    Verified from `libaCity.so` (`0x01484988`, separators `,` / `:`) and
    `sqc::city::queue_contract_state` (`0x014c7afc..0x014c7b20`: new=1, work=2, ready=3).
    """
    if not raw:
        return []
    out: list[tuple[int, int]] = []
    for entry in str(raw).split(","):
        part = entry.strip()
        if ":" not in part:
            continue
        raw_tid, _, raw_st = part.partition(":")
        tid = safe_int(raw_tid, 0)
        st = safe_int(raw_st, CONVEYOR_STATE_NEW)
        if tid > 0 and st in (CONVEYOR_STATE_NEW, CONVEYOR_STATE_WORK, CONVEYOR_STATE_READY):
            out.append((tid, st))
    return out


def format_conveyor_queue(queue: list[tuple[int, int]]) -> str:
    """Format conveyor queue slots into 4.07 wire string (`type_id:state,...`)."""
    return ",".join(f"{int(tid)}:{int(st)}" for tid, st in queue if int(tid) > 0)


def sqc_roll_in_range(min_val: int, max_val: int, roll_counter: int, user_id: str) -> int:
    """Bit-exact replica of 4.07 `libaCity.so` deterministic drop roll (`0x0198a8e0` + `0x0198ab80`).

    Verified from ARM32 disassembly:
    1. Build ASCII string `f"randomizer_init_v_1_0_0.{user_id}.{roll_counter}"`.
    2. Compute standard lowercase hex MD5 digest (32 chars).
    3. Parse four 8-hex-char chunks as unsigned 32-bit integers (`0x021d9f54`)
       and XOR all four together.
    4. Return `(xor_val % (max_val - min_val + 1)) + min_val` using unsigned
       32-bit remainder (`__aeabi_uidivmod` @ `0x0220ce20`).
    """
    lo = int(min_val)
    hi = int(max_val)
    if hi <= lo:
        return lo
    seed = f"randomizer_init_v_1_0_0.{user_id}.{max(0, int(roll_counter))}".encode("utf-8")
    digest_hex = hashlib.md5(seed).hexdigest()
    acc = 0
    for off in range(0, 32, 8):
        acc ^= int(digest_hex[off : off + 8], 16)
    return (acc % (hi - lo + 1)) + lo
