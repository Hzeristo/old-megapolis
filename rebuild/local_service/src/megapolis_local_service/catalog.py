from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

from .models import (
    BANK_SKU_REWARDS,
    BELTWAY_BASE_FILL_SECONDS,
    BELTWAY_COINS_LIMIT_SCALE,
    BELTWAY_PASSIVE_RATE_SCALE,
    COMMON_SOLO_GIFT_MATERIALS,
    CURRENCY_BARN_KEYS,
    DEFAULT_BUS_CREW_SLOTS,
    GOLD_TO_COINS_TABLE,
    MILITARY_ORDER_SKIP_GOLD,
    ROOM_ZONE_COORDINATES,
    ROOM_ZONE_UNLOCK_RULES,
    SIGNAL_TOWER_COINS_LIMIT_SCALE,
    TRANSPORT_XML_NODES,
    compute_zone_rect,
)


_LEGACY_CLIENT_BUILD = 22480
_HIERARCHY_CLASS_RE = re.compile(r"^  ([\w.-]+):")
_HIERARCHY_ENTRY_RE = re.compile(
    r"""^[ \t]+-[ \t]+(?P<quote>["']?)(?P<name>[\w.-]+)[ \t]*"""
    r"(?::[ \t]*(?P<build>\d+)[ \t]*)?(?P=quote)[ \t]*(?:#.*)?$"
)


# Built-in 4.07 starter catalog fallback (used when no extracted 49k-item JSON
# catalog is supplied, e.g. in fast unit tests).
BUILTIN_LEGACY_CATALOG: dict[str, dict[str, Any]] = {
    "log_hut": {
        "superclass": "house_base",
        "type_id": 10101,
        "level": 1,
        "cost_buy_game": 2000,
        "cost_sell_game": 400,
        "time_build_length": 60000,
        "exp": 1,
        "stage_length": 300000,
        "population_increase": 10,
        "build_exp": 8,
        "water_consume": 1,
        "power_consume": 3,
    },
    "bungalow_new": {
        "superclass": "house_base",
        "type_id": 10150,
        "level": 3,
        "cost_buy_game": 3000,
        "cost_sell_game": 600,
        "time_build_length": 180000,
        "exp": 2,
        "stage_length": 900000,
        "population_increase": 5,
        "build_exp": 12,
        "water_consume": 1,
        "power_consume": 3,
    },
    "burger_joint": {
        "superclass": "leisure_base",
        "type_id": 10303,
        "level": 2,
        "cost_buy_game": 4000,
        "cost_sell_game": 800,
        "time_build_length": 60000,
        "exp": 1,
        "extra_coins": 5,
        "abandoned_length": 300000,
        "max_population_increase": 250,
        "build_exp": 16,
        "water_consume": 2,
        "power_consume": 7,
    },
    "water_tower_was": {
        "superclass": "water_system_base",
        "type_id": 11001,
        "level": 1,
        "cost_buy_game": 10000,
        "cost_sell_game": 2000,
        "time_build_length": 600000,
        "water_produce": 20,
        "max_population_increase": 550,
        "build_exp": 40,
    },
    "wind_power": {
        "superclass": "power_base",
        "type_id": 10701,
        "level": 1,
        "cost_buy_game": 10000,
        "cost_sell_game": 2000,
        "time_build_length": 600000,
        "power_produce": 30,
        "build_exp": 40,
    },
    "road": {
        "superclass": "road_object_base",
        "type_id": 10001,
        "level": 1,
    },
    "free_road": {
        "superclass": "road_object_base",
    },
    "tree_oak": {
        "superclass": "terrain_base",
        "cost_buy_game": 1200,
        "cost_sell_game": 240,
        "max_population_increase": 125,
        "build_exp": 4,
    },
    "tree_poplar": {
        "superclass": "terrain_base",
        "cost_buy_game": 1000,
        "cost_sell_game": 200,
        "max_population_increase": 100,
        "build_exp": 4,
    },
    "machine_shop_new": {
        "superclass": "city_factory_base",
        "type_id": 15236,
        "level": 1,
        "cost_buy_game": 10000,
        "cost_sell_game": 2000,
        "time_build_length": 600000,
        "exp": 2,
        "extra_coins": -20,
        "build_exp": 40,
        "contracts": ["fresh_vegetables"],
    },
    "blamco_inc_new": {
        "superclass": "city_factory_base",
        "type_id": 15239,
        "level": 2,
        "cost_buy_game": 15000,
        "cost_sell_game": 3000,
        "time_build_length": 600000,
        "exp": 2,
        "extra_coins": -20,
        "build_exp": 45,
    },
    "fresh_vegetables": {
        "superclass": "contract_base",
        "type_id": 10501,
        "level": 1,
        "cost_buy_game": 1200,
        "cost_sell_game": 2200,
        "stage_length": 180000,
        "build_exp": 4,
    },
    "brick": {
        "superclass": "city_object_base",
        "type_id": 10901,
        "cost_buy_real": 1,
        "cost_sell_game": 100,
        "shop_department": "materials",
    },
    "rope": {
        "superclass": "city_object_base",
        "type_id": 10902,
        "cost_buy_real": 1,
        "cost_sell_game": 100,
        "shop_department": "materials",
    },
    "steel_girder": {
        "superclass": "city_object_base",
        "type_id": 10903,
        "cost_buy_real": 1,
        "cost_sell_game": 100,
        "shop_department": "materials",
    },
    "bridge_buildsite": {
        "superclass": "buildsite_terrain_base",
        "type_id": 10223,
        "level": 5,
        "cost_buy_game": 5000,
        "shop_department": "buildsite",
        "power_consume": 10,
        "produce": "bridge",
        "materials": {"brick": 4, "rope": 6, "steel_girder": 2},
    },
    "bridge": {
        "superclass": "terrain_base",
        "type_id": 10224,
        "level": 1,
        "build_exp": 26,
        "max_population_increase": 8500,
    },
    "passenger_airplane1_buildsite": {
        "superclass": "airport_transport_factory_base",
        "type_id": 10071143,
        "level": 37,
        "cost_buy_game": 100000,
        "cost_sell_game": 20000,
        "shop_department": "buildsite",
        "produce": "passenger_airplane1_stage1",
        "contracts": ["air_walk1"],
        "materials": {
            "aviation_aluminum": 2,
            "drawing_mining_simple": 1,
            "fixing_belts": 1,
            "fuselage_panel": 2,
        },
    },
    "passenger_airplane1_stage1": {
        "superclass": "airport_transport_factory_base",
        "type_id": 10071145,
        "level": 37,
        "cost_buy_game": 100000,
        "cost_sell_game": 20000,
        "shop_department": "buildsite",
        "produce": "passenger_airplane1_stage2",
        "contracts": ["air_walk2", "low_cost_flight1"],
        "materials": {"paint": 3, "wired_glass": 4},
    },
    "passenger_airplane1_stage2": {
        "superclass": "airport_transport_factory_base",
        "type_id": 10071146,
        "level": 37,
        "cost_buy_game": 100000,
        "cost_sell_game": 20000,
        "shop_department": "buildsite",
    },
    "air_walk1": {
        "superclass": "contract_base",
        "type_id": 10015679,
        "level": 37,
        "cost_buy_game": 3000,
        "cost_sell_game": 13500,
        "stage_length": 10800000,
        "build_exp": 100,
    },
    "act_of_expanding": {
        "superclass": "city_object_base",
        "type_id": 24533,
        "level": 1,
        "cost_buy_real": 1,
        "cost_sell_game": 500,
        "shop_department": "act_of_expanding",
    },
    "city_expand11_acts": {
        "superclass": "expand_base",
        "type_id": 43001,
        "level": 1,
        "expand_zone": "size_x",
        "expand_size": 11,
        "expand_acts": 2,
        "room_ids": [0],
        "shop_department": "expand",
        "shop_available": True,
    },
    "city_expand11_real": {
        "superclass": "expand_base",
        "type_id": 43002,
        "level": 1,
        "cost_buy_real": 3,
        "expand_zone": "size_x",
        "expand_size": 11,
        "room_ids": [0],
        "shop_department": "expand",
        "shop_available": True,
    },
    "city_expand13_acts": {
        "superclass": "expand_base",
        "type_id": 43003,
        "level": 1,
        "expand_zone": "size_x",
        "expand_size": 13,
        "expand_acts": 5,
        "room_ids": [0],
        "shop_department": "expand",
        "shop_available": True,
    },
    "city_expand13_real": {
        "superclass": "expand_base",
        "type_id": 43004,
        "level": 1,
        "cost_buy_real": 3,
        "expand_zone": "size_x",
        "expand_size": 13,
        "room_ids": [0],
        "shop_department": "expand",
        "shop_available": True,
    },
    "city_room1_expand11_real": {
        "superclass": "expand_base",
        "type_id": 43101,
        "level": 1,
        "cost_buy_real": 3,
        "expand_zone": "size_x",
        "expand_size": 11,
        "room_ids": [1],
        "shop_department": "expand",
        "shop_available": True,
    },
    "city_expand17_level": {
        "superclass": "expand_base",
        "type_id": 11601,
        "level": 10,
        "cost_buy_real": 7,
        "expand_zone": "size_x",
        "expand_size": 17,
        "room_ids": [0],
        "shop_department": "expand",
    },
    "city2_expand9_real": {
        "superclass": "expand_base",
        "type_id": 10627,
        "level": 1,
        "expand_zone": "size_x_2",
        "expand_size": 9,
        "room_ids": [0],
        "shop_department": "expand",
        "shop_available": True,
    },
    "city2_expand11_acts": {
        "superclass": "expand_base",
        "type_id": 40223,
        "level": 1,
        "expand_zone": "size_x_2",
        "expand_size": 11,
        "expand_acts": 2,
        "room_ids": [0],
        "shop_department": "expand",
        "shop_available": True,
    },
    "city2_expand11_real": {
        "superclass": "expand_base",
        "type_id": 10628,
        "level": 1,
        "cost_buy_real": 3,
        "expand_zone": "size_x_2",
        "expand_size": 11,
        "room_ids": [0],
        "shop_department": "expand",
        "shop_available": True,
    },
    "city3_expand9_real": {
        "superclass": "expand_base",
        "type_id": 10644,
        "level": 1,
        "expand_zone": "size_x_3",
        "expand_size": 9,
        "room_ids": [0],
        "shop_department": "expand",
        "shop_available": True,
    },
    "city3_expand11_real": {
        "superclass": "expand_base",
        "type_id": 10645,
        "level": 1,
        "cost_buy_real": 3,
        "expand_zone": "size_x_3",
        "expand_size": 11,
        "room_ids": [0],
        "shop_department": "expand",
        "shop_available": True,
    },
    "city4_expand13_real": {
        "superclass": "expand_base",
        "type_id": 10661,
        "level": 1,
        "expand_zone": "size_x_4",
        "expand_size": 13,
        "room_ids": [0],
        "shop_department": "expand",
        "shop_available": True,
    },
    "city4_expand15_real": {
        "superclass": "expand_base",
        "type_id": 10662,
        "level": 1,
        "cost_buy_real": 3,
        "expand_zone": "size_x_4",
        "expand_size": 15,
        "room_ids": [0],
        "shop_department": "expand",
        "shop_available": True,
    },
    "city7_expand9_real": {
        "superclass": "expand_base",
        "type_id": 40727,
        "level": 1,
        "expand_zone": "size_x_7",
        "expand_size": 9,
        "room_ids": [0],
        "shop_department": "expand",
        "shop_available": True,
    },
    "city7_expand11_acts": {
        "superclass": "expand_base",
        "type_id": 40744,
        "level": 1,
        "expand_zone": "size_x_7",
        "expand_size": 11,
        "expand_acts": 2,
        "room_ids": [0],
        "shop_department": "expand",
        "shop_available": True,
    },
    "city2_room1_expand9_real": {
        "superclass": "expand_base",
        "type_id": 11756,
        "level": 1,
        "expand_zone": "size_x_2",
        "expand_size": 9,
        "room_ids": [1],
        "shop_department": "expand",
        "shop_available": True,
    },
    "city2_room1_expand11_real": {
        "superclass": "expand_base",
        "type_id": 11757,
        "level": 1,
        "cost_buy_real": 3,
        "expand_zone": "size_x_2",
        "expand_size": 11,
        "room_ids": [1],
        "shop_department": "expand",
        "shop_available": True,
    },
    "road_junction_buildsite": {
        "superclass": "road_junction_buildsite_terrain_base",
        "type_id": 11510,
        "level": 1,
        "produce": "road_junction",
        "materials": {"asphalt": 1},
    },
    "road_junction": {
        "superclass": "terrain_base",
        "type_id": 11515,
        "level": 1,
        "build_exp": 149,
        "max_population_increase": 52900,
    },
    "logistics_center_buildsite": {
        "superclass": "logistics_center_factory_base",
        "type_id": 18374,
        "level": 1,
        "produce": "logistics_center_stage2",
        "materials": {"brick": 1},
    },
    "logistics_center_stage2": {
        "superclass": "logistics_center_factory_base",
        "type_id": 18378,
        "level": 1,
        "build_exp": 285,
        "max_population_increase": 150000,
    },
    "underwater_tunnel_buildsite": {
        "superclass": "underwater_tunnel_base",
        "type_id": 13639,
        "level": 1,
        "produce": "underwater_tunnel_step5_stage2",
        "materials": {"project": 1},
    },
    "underwater_tunnel_step5_stage2": {
        "superclass": "underwater_tunnel_base",
        "type_id": 13650,
        "level": 1,
        "build_exp": 200,
    },
    "business_sculpture": {
        "superclass": "terrain_base",
        "type_id": 13660,
        "level": 1,
    },
    "business_coast_park": {
        "superclass": "terrain_base",
        "type_id": 13661,
        "level": 1,
    },
    "bridge_kutang_buildsite": {
        "superclass": "railroad_bridge_object_base",
        "type_id": 23202,
        "level": 1,
        "produce": "bridge_kutang",
        "materials": {"steel_girder": 1},
    },
    "bridge_kutang": {
        "superclass": "railroad_bridge_object_base",
        "type_id": 23204,
        "level": 1,
        "build_exp": 150,
    },
    "tourist_island_ulock_game": {
        "superclass": "city_unlocker_object_base",
        "type_id": 31001,
        "level": 20,
        "cost_buy_game": 200000,
    },
    "tourist_island_ulock_real": {
        "superclass": "city_unlocker_object_base",
        "type_id": 31002,
        "level": 20,
        "cost_buy_real": 5,
    },
    # Phase C transport fixtures (Bus Station, Monorail, Subway) for fast unit tests.
    "bus_station_stage3": {
        "superclass": "bus_station_terrain_base",
        "type_id": 26217,
        "level": 32,
        "cost_buy_game": 86900,
        "shop_department": "bus_station",
        "max_population_increase": 15500,
        "build_exp": 2250,
        "transport_type": "bus",
        "station_capacity": 10,
    },
    "motor_works_stage2": {
        "superclass": "motor_works_city_factory_base",
        "type_id": 26210,
        "level": 29,
        "cost_sell_game": 20000,
        "shop_department": "bus_station_transport",
        "transport_type": "bus",
        "contracts": ["bus_transport1_contract", "bus_transport3_contract"],
    },
    "bus_design_department_stage2": {
        "superclass": "bus_design_department_city_factory_base",
        "type_id": 26205,
        "level": 29,
        "cost_buy_game": 140000,
        "cost_sell_game": 28000,
        "shop_department": "bus_station_transport",
        "transport_type": "bus",
        "contracts": ["car_mover"],
    },
    "bus_transport1": {
        "superclass": "bus_transport_base",
        "type_id": 26301,
        "level": 1,
        "cost_sell_game": 10000,
        "shop_department": "bus_transport",
        "stage_length": 7200000,
        "build_exp": 100,
        "transport_type": "bus",
        "max_route_points": 2,
        "max_races": 7,
        "repair_length_ms": 7200000,
        "crew_slots": 1,
        "bus_passengers": 40,
        "vehicle_mode": "global",
        "needs_repair": True,
        "action_rules": [
            {
                "create_bus": [{"item": "bus_transport1", "qty": -1}],
                "force": [{"item": "gold", "qty": -1}],
                "pick": [{"item": "coins", "qty": 1000}, {"item": "population", "qty": 7}],
                "sell_bus": [{"item": "sell_bus_transport1_unlock", "qty": 1}],
                "send_bus": [{"item": "coins", "qty": -560}],
            }
        ],
    },
    "bus_transport2": {
        "superclass": "bus_transport_base",
        "type_id": 26302,
        "level": 1,
        "cost_sell_game": 10000,
        "shop_department": "bus_transport",
        "stage_length": 10800000,
        "build_exp": 200,
        "transport_type": "bus",
        "max_route_points": 4,
        "max_races": 20,
        "repair_length_ms": 7200000,
        "crew_slots": 1,
        "bus_passengers": 60,
        "vehicle_mode": "global",
        "needs_repair": True,
        "action_rules": [
            {
                "create_bus": [{"item": "bus_transport2", "qty": -1}],
                "force": [{"item": "gold", "qty": -1}],
                "pick": [{"item": "coins", "qty": 6500}, {"item": "population", "qty": 20}],
                "send_bus": [{"item": "coins", "qty": -1600}],
            }
        ],
    },
    "bus_transport2_contract": {
        "superclass": "contract_base",
        "type_id": 26402,
        "level": 1,
        "shop_department": "contracts",
        "build_exp": 30,
        "produce_barn_item": "bus_transport2",
        "research_tier_ms": [0],
        "action_rules": [
            {
                "create": [
                    {"item": "gold", "qty": -15},
                    {"item": "bus_transport2", "qty": 1},
                    {"item": "exp", "qty": 30},
                ],
                "force": [{"item": "gold", "qty": -1}],
                "pick": [{"item": "bus_transport2", "qty": 1}, {"item": "exp", "qty": 30}],
                "put": [{"item": "gold", "qty": -15}],
            }
        ],
    },
    "bus_transport1_contract": {
        "superclass": "contract_base",
        "type_id": 26401,
        "level": 1,
        "shop_department": "contracts",
        "build_exp": 10,
        "produce_barn_item": "bus_transport1",
        "research_tier_ms": [0],
        "action_rules": [
            {
                "create": [
                    {"item": "coins", "qty": -50000},
                    {"item": "bus_transport1", "qty": 1},
                    {"item": "exp", "qty": 10},
                ],
                "force": [{"item": "gold", "qty": -1}],
                "pick": [{"item": "bus_transport1", "qty": 1}, {"item": "exp", "qty": 10}],
                "put": [{"item": "coins", "qty": -50000}],
            }
        ],
    },
    "bus_transport3_contract": {
        "superclass": "contract_base",
        "type_id": 26403,
        "level": 1,
        "shop_department": "contracts",
        "stage_length": 63000,
        "build_exp": 2,
        "produce_barn_item": "bus_transport3",
        "action_rules": [
            {
                "force": [{"item": "gold", "qty": -1}],
                "pick": [{"item": "bus_transport3", "qty": 1}, {"item": "exp", "qty": 2}],
                "put": [{"item": "coins", "qty": -25000}],
            }
        ],
    },
    "car_mover": {
        "superclass": "research_contract_base",
        "type_id": 26322,
        "level": 1,
        "shop_department": "contracts",
        "research_tier_ms": [60000, 7200000],
        "action_rules": [
            {
                "force": [{"item": "gold", "qty": -1}],
                "pick": [{"item": "exp", "qty": 1}, {"item": "car_mover_unlock1", "qty": 1}],
                "put": [{"item": "coins", "qty": -15000}],
            },
            {
                "force": [{"item": "gold", "qty": -1}],
                "pick": [{"item": "exp", "qty": 60}, {"item": "car_mover_unlock2", "qty": 1}],
                "put": [
                    {"item": "level", "qty": -999999, "unlocker": "car_mover_unlock1"},
                    {"item": "coins", "qty": -20000},
                ],
            },
        ],
    },
    "driver": {
        "superclass": "city_object_base",
        "type_id": 12098,
        "level": 1,
        "cost_buy_real": 1,
    },
    "co_driver": {
        "superclass": "city_object_base",
        "type_id": 12099,
        "level": 1,
        "cost_buy_real": 1,
    },
    "guide": {
        "superclass": "city_object_base",
        "type_id": 19700,
        "level": 1,
        "cost_buy_real": 1,
    },
    "north_station_final": {
        "superclass": "north_station_factory_base",
        "type_id": 18699,
        "level": 33,
        "cost_sell_game": 14000,
        "max_population_increase": 13000,
        "build_exp": 350,
        "contracts": ["monorail_maintenance"],
        "materials": {"concrete_ring": 10, "gypsum_fiber": 5, "steel_reinforcing": 10, "tickets": 10},
        "produce": "north_station_up1",
    },
    "monorail_maintenance": {
        "superclass": "contract_base",
        "type_id": 15774,
        "level": 1,
        "cost_buy_game": 18300,
        "cost_sell_game": 79400,
        "stage_length": 21600000,
        "build_exp": 240,
    },
    "subway_train_a_stage1": {
        "superclass": "subway_train_city_factory_base",
        "type_id": 18086,
        "level": 34,
        "cost_buy_game": 190000,
        "cost_sell_game": 38000,
        "contracts": ["subway_weekend2"],
        "materials": {"pads": 10, "skin_car": 5},
        "produce": "subway_train_a_stage2",
    },
    "subway_train_a_stage2": {
        "superclass": "subway_train_city_factory_base",
        "type_id": 18087,
        "level": 34,
        "cost_buy_game": 190000,
        "cost_sell_game": 38000,
        "contracts": ["subway_weekend2"],
    },
    "subway_weekend2": {
        "superclass": "extended_contract_base",
        "type_id": 15977,
        "level": 1,
        "stage_length": 32400000,
        "cost_buy_game": 1850,
        "cost_sell_game": 4750,
        "build_exp": 14,
        "extended_variants": [
            {
                "station": "subway_underground_station_stage1",
                "cost_buy_game": 1850,
                "cost_sell_game": 4750,
                "build_exp": 14,
            }
        ],
    },
    # Room 0 mid/late-game operational fixtures for fast unit tests (Trains,
    # Beltway, Uber Telecom, Spaceport, Research Base, Military Conveyor, Petroleum).
    "train_station_stage1": {
        "superclass": "train_station_terrain_base",
        "type_id": 71103,
        "level": 24,
        "cost_buy_game": 20000,
        "transport_type": "train",
        "transport_scope": "regional",
        "station_capacity": 4,
        "station_max_accumulation": 400,
        "default_vehicle": "train_transport0",
    },
    "train_transport0": {
        "superclass": "train_transport_base",
        "type_id": 710010,
        "level": 1,
        "cost_sell_game": 6000,
        "stage_length": 180000,
        "build_exp": 100,
        "transport_type": "train",
        "transport_scope": "regional",
        "vehicle_mode": "regional",
        "max_route_points": 2,
        "crew_slots": 1,
        "action_rules": [
            {
                "create_train": [{"item": "coins", "qty": -30000}, {"item": "exp", "qty": 100}],
                "force": [{"item": "gold", "qty": -1}],
                "pick": [{"item": "coins", "qty": 2400}, {"item": "trains_passengers", "qty": 15}],
                "send_train": [{"item": "coins", "qty": -400}],
            }
        ],
    },
    "train_transport10": {
        "superclass": "train_transport_base",
        "type_id": 71050,
        "level": 1,
        "cost_sell_game": 15000,
        "stage_length": 21600000,
        "build_exp": 400,
        "transport_type": "train",
        "transport_scope": "global",
        "vehicle_mode": "global",
        "max_route_points": 4,
        "crew_slots": 2,
        "action_rules": [
            {
                "force": [{"item": "gold", "qty": -1}],
                "pick": [{"item": "coins", "qty": 25000}, {"item": "exp", "qty": 80}],
                "send_train": [{"item": "trains_passengers", "qty": -50}],
            }
        ],
    },
    "beltway_ring_stage1": {
        "superclass": "beltway_transportation_base",
        "type_id": 2001038,
        "level": 31,
        "cost_buy_game": 100000,
        "coins_limit": 150000 * BELTWAY_COINS_LIMIT_SCALE,
        "hub_tag": "beltway_ring",
        "transport_type": "beltway",
    },
    "population_picker1_stage1": {
        "superclass": "population_picker_base",
        "type_id": 1906100103,
        "level": 39,
        "cost_buy_game": 5000,
        "coins_limit": 35000 * SIGNAL_TOWER_COINS_LIMIT_SCALE,
        "population_to_coins_ratio": 8,
        "gsm_resource": "gsm_resource1",
        "gsm_resource_count": 1,
        "quest_tags": ["population_picker1_stage1_quest"],
    },
    "population_picker1_stage4": {
        "superclass": "population_picker_base",
        "type_id": 1906100106,
        "level": 39,
        "cost_buy_game": 5000,
        "coins_limit": 150000 * SIGNAL_TOWER_COINS_LIMIT_SCALE,
        "population_to_coins_ratio": 11,
        "gsm_resource": "gsm_resource1",
        "gsm_resource_count": 1,
        "quest_tags": ["population_picker1_stage4_quest"],
    },
    "switching_center_stage1": {
        "superclass": "population_picker_up_base",
        "type_id": 1906100202,
        "level": 39,
        "cost_buy_game": 50000,
        "picker_coins_limit": 4500,
        "picker_ratio": 1,
    },
    "cargo_rocket_airframe_factory_stage1": {
        "superclass": "spaceport_factory_base",
        "type_id": 1916100110,
        "level": 27,
        "contracts": ["rocket_body_item1_contract"],
    },
    "cargo_rocket_assembly_factory_stage1": {
        "superclass": "spaceport_assembly_factory_base",
        "type_id": 1916100120,
        "level": 27,
        "contracts": ["cargo_rocket_item1_contract"],
    },
    "spaceport_launching_pad_stage1": {
        "superclass": "spaceport_launching_pad_base",
        "type_id": 1916100130,
        "level": 27,
        "contracts": ["launch_cargo_rocket1_contract"],
    },
    "rocket_body_item1_contract": {
        "superclass": "contract_base",
        "type_id": 1916100171,
        "level": 27,
        "cost_buy_game": 5000,
        "stage_length": 600000,
        "build_exp": 10,
        "produce_item": "rocket_body1",
    },
    "rocket_body1": {
        "superclass": "city_object_base",
        "type_id": 1916100161,
        "level": 27,
    },
    "rocket_engine1": {
        "superclass": "city_object_base",
        "type_id": 1916100162,
        "level": 27,
    },
    "cargo_rocket1": {
        "superclass": "city_object_base",
        "type_id": 1916100165,
        "level": 27,
    },
    "cargo_rocket_item1_contract": {
        "superclass": "contract_base",
        "type_id": 1916100178,
        "level": 27,
        "cost_buy_game": 13000,
        "stage_length": 1800000,
        "build_exp": 20,
        "produce_item": "cargo_rocket1",
        "consume_items": ["rocket_body1", "rocket_engine1"],
    },
    "launch_cargo_rocket1_contract": {
        "superclass": "contract_base",
        "type_id": 1916100200,
        "level": 27,
        "build_exp": 1,
        "launch_rocket": "cargo_rocket1",
        "action_rules": [
            {
                "put": [
                    {"item": "cargo_rocket1", "qty": -1},
                    {"item": "coins", "qty": 32000},
                    {"item": "space_mission0_unlock", "qty": 1, "roll": 1000, "min_value": 1, "max_value": 1000, "unlocker": "space_mission0_unlock"},
                ],
                "force": [{"item": "gold", "qty": -1}],
            }
        ],
    },
    "conveyor_air_defense_missiles": {
        "superclass": "factory_with_queue_base",
        "type_id": 1020772,
        "level": 10,
        "queue_length": 3,
        "conveyor_branch": "missiles",
        "contracts": ["production_air_defense_missile1"],
    },
    "production_air_defense_missile1": {
        "superclass": "military_contract_base",
        "type_id": 1060416,
        "level": 27,
        "cost_buy_game": 39000,
        "stage_length": 5400000,
        "build_exp": 3100,
        "produce_model": "air_defense_missile1",
        "action_rules": [
            {
                "force": [{"item": "gold", "qty": -1}],
                "pick": [{"item": "air_defense_missile1", "qty": 1}],
                "pick_and_sell": [{"item": "coins", "qty": 45000}],
            }
        ],
    },
    "air_defense_missile1": {
        "superclass": "military_enginery_base",
        "type_id": 1059428,
        "level": 27,
        "cost_buy_real": 3,
        "enginery_branch": "missiles",
    },
    "pumping_station_stage1": {
        "superclass": "pumping_station_object_base",
        "type_id": 10080005,
        "level": 47,
        "pump_resource": "petroleum_res",
        "throughput": "0.0033416748046875",
    },
    "drilling_station_stage1": {
        "superclass": "drilling_station_base",
        "type_id": 10080017,
        "level": 47,
        "stage_length": 1200000,
        "drill_resource": "drill_oil_res",
    },
    "petroleum_storage_stage1": {
        "superclass": "petroleum_storage_base",
        "type_id": 10080027,
        "level": 47,
        "produce": "petroleum_storage_stage2",
        "materials": {"bracket": 5, "cement": 5, "welding_machine": 5},
        "action_rules": [
            {
                "create": [{"item": "petroleum_capacity", "qty": 25}],
                "on_destroy": [{"item": "petroleum_capacity", "qty": -25}],
            }
        ],
    },
    "petroleum_storage_stage2": {
        "superclass": "petroleum_storage_base",
        "type_id": 10080028,
        "level": 47,
        "produce": "petroleum_storage_stage3",
        "action_rules": [
            {
                "on_replace": [{"item": "petroleum_capacity", "qty": 95}],
                "on_destroy": [{"item": "petroleum_capacity", "qty": -95}],
            }
        ],
    },
    "reserve_terminal_stage1": {
        "superclass": "petroleum_storage_base",
        "type_id": 10080022,
        "level": 47,
        "produce": "reserve_terminal_stage2",
        "action_rules": [
            {
                "create": [{"item": "drill_oil_capacity", "qty": 25}],
                "on_destroy": [{"item": "drill_oil_capacity", "qty": -25}],
            }
        ],
    },
    "reserve_terminal_stage2": {
        "superclass": "petroleum_storage_base",
        "type_id": 10080023,
        "level": 47,
        "produce": "reserve_terminal_stage3",
        "action_rules": [
            {
                "on_replace": [{"item": "drill_oil_capacity", "qty": 35}],
                "on_destroy": [{"item": "drill_oil_capacity", "qty": -35}],
            }
        ],
    },
    "pipe_buildsite": {
        "superclass": "pipe_buildsite_base",
        "type_id": 10080000,
        "level": 30,
        "produce": "pipe_stage1",
        "materials": {"pipe_support": 1},
    },
    "pipe_stage1": {
        "superclass": "pipe_buildsite_base",
        "type_id": 10080001,
        "level": 47,
        "produce": "pipe_stage2",
        "materials": {"butterfly_valve": 2, "pipe_support": 1},
        "throughput": "0.0033416748046875",
    },
    "pipe_stage2": {
        "superclass": "pipe_buildsite_base",
        "type_id": 10080002,
        "level": 47,
        "produce": "pipe_stage3",
        "materials": {"butterfly_valve": 3, "pipe_support": 3},
        "throughput": "0.0061187744140625",
    },
    "pipe_stage3": {
        "superclass": "pipe_buildsite_base",
        "type_id": 10080110,
        "level": 47,
        "throughput": "0.010009765625",
    },
    "abandoned_castles_set": {
        "superclass": "city_set_base",
        "type_id": 10012626,
        "level": 10,
        "shop_available": True,
        "shop_department": "sets",
        "action_rules": [
            {
                "spin": [
                    {"item": "gold", "qty": -1},
                    {"item": "don_mariano_house", "qty": 1, "max_value": 166, "roll": 1000},
                    {"item": "don_mariano_house_pseudo", "qty": 1, "max_value": 166, "roll": 1000},
                    {"item": "stamerienas_palace", "qty": 1, "min_value": 167, "max_value": 332, "roll": 1000},
                    {"item": "stamerienas_palace_pseudo", "qty": 1, "min_value": 167, "max_value": 332, "roll": 1000},
                    {"item": "prince_halim_palace", "qty": 1, "min_value": 333, "max_value": 498, "roll": 1000},
                    {"item": "prince_halim_palace_pseudo", "qty": 1, "min_value": 333, "max_value": 498, "roll": 1000},
                    {"item": "preil_palace", "qty": 1, "min_value": 499, "max_value": 664, "roll": 1000},
                    {"item": "preil_palace_pseudo", "qty": 1, "min_value": 499, "max_value": 664, "roll": 1000},
                    {"item": "podgoretskiy_palace", "qty": 1, "min_value": 665, "max_value": 830, "roll": 1000},
                    {"item": "podgoretskiy_palace_pseudo", "qty": 1, "min_value": 665, "max_value": 830, "roll": 1000},
                    {"item": "lord_manor", "qty": 1, "min_value": 831, "max_value": 1000, "roll": 1000},
                    {"item": "lord_manor_pseudo", "qty": 1, "min_value": 831, "max_value": 1000, "roll": 1000},
                ]
            }
        ],
    },
    "don_mariano_house": {
        "superclass": "leisure_set_item_base",
        "type_id": 10012627,
        "level": 10,
        "cost_sell_game": 100,
        "shop_department": "leisures",
        "width": 2,
        "height": 1,
        "extra_coins": 100,
        "abandoned_length": 10800000,
    },
    "menara_tower": {
        "superclass": "leisure_base",
        "type_id": 100111625,
        "level": 1,
        "cost_sell_game": 326000,
        "shop_department": "leisures",
        "width": 3,
        "height": 2,
        "max_population_increase": 21400,
        "build_exp": 2000,
        "extra_coins": 2700,
        "abandoned_length": 54000000,
    },
    # Native 4.07 Building Storehouse (`warehouse_new` / `/country/@shed`) chain.
    "warehouse_buildsite_new": {
        "superclass": "warehouse_buildsite_terrain_base",
        "type_id": 40094,
        "level": 10,
        "cost_buy_game": 30000,
        "cost_sell_game": 6000,
        "shop_available": True,
        "shop_department": "leisures",
        "width": 2,
        "height": 2,
        "water_consume": 5,
        "power_consume": 5,
        "build_exp": 35,
        "room_ids": [0, 1, 2, 3, 5],
        "materials": {"brick": 5, "cement": 10, "glass": 5},
        "produce": "warehouse_staff_buildsite_new",
    },
    "warehouse_staff_buildsite_new": {
        "superclass": "city_staff_buildsite_base",
        "type_id": 40096,
        "level": 10,
        "cost_sell_game": 6000,
        "shop_department": "leisures",
        "width": 2,
        "height": 2,
        "water_consume": 5,
        "power_consume": 5,
        "build_exp": 350,
        "room_ids": [0, 1, 2, 3, 5],
        "materials": {"security": 1, "storekeeper": 1},
        "produce": "warehouse_new",
    },
    "warehouse_new": {
        "superclass": "warehouse_terrain_base",
        "type_id": 40097,
        "level": 10,
        "cost_sell_game": 6000,
        "shop_department": "leisures",
        "width": 2,
        "height": 2,
        "water_consume": 5,
        "power_consume": 5,
        "room_ids": [0, 1, 2, 3, 5],
    },
    "security": {
        "superclass": "city_object_base",
        "type_id": 12002,
        "level": 1,
        "cost_buy_real": 1,
        "shop_department": "houses",
        "width": 1,
        "height": 1,
        "build_exp": 1,
    },
    "storekeeper": {
        "superclass": "city_object_base",
        "type_id": 12001,
        "level": 1,
        "cost_buy_real": 1,
        "shop_department": "houses",
        "width": 1,
        "height": 1,
        "build_exp": 1,
    },
}

_SKU_MEGA_RE = re.compile(r"(?:^|\.)(\d+)mega(?:\.|$)", re.IGNORECASE)
_SKU_COINS_RE = re.compile(r"(?:^|\.)(\d+)coins(?:\.|$)", re.IGNORECASE)

_UNLOCKER_TO_ROOM: dict[str, tuple[int, str]] = {
    "mining_unlock": (1, "mining_unlock"),
    "tourist_island_unlock": (2, "tourist_island_unlock"),
    "tourist_island_ulock_game": (2, "tourist_island_unlock"),
    "tourist_island_ulock_real": (2, "tourist_island_unlock"),
    "gambling_zone_unlock": (4, "gambling_zone_unlock"),
    "mountains_unlock": (5, "mountains_unlock"),
}

# Built-in fallback room starter seeds (used when city_options.yml is absent).
_BUILTIN_ROOM_SEEDS: dict[int, list[dict[str, Any]]] = {
    1: [
        {"type_name": "advanced_water_tower1_was_new", "x": 121, "y": 4, "rotation": 0, "state": "2"},
        {"type_name": "advanced_water_tower1_was_new", "x": 122, "y": 4, "rotation": 0, "state": "2"},
        {"type_name": "thermal_power_new", "x": 120, "y": 4, "rotation": 1, "state": "2"},
        {"type_name": "thermal_power_new", "x": 121, "y": 5, "rotation": 0, "state": "2"},
        {"type_name": "luxury_apartment_building2", "x": 117, "y": 1, "rotation": 0, "state": "2"},
        {"type_name": "bungalow_paphos_new", "x": 121, "y": 1, "rotation": 0, "state": "2"},
        {"type_name": "garden_lawn", "x": 119, "y": 1, "rotation": 0, "state": "2"},
        {"type_name": "road", "x": 117, "y": 0, "rotation": 0, "state": "2"},
        {"type_name": "road", "x": 118, "y": 0, "rotation": 0, "state": "2"},
        {"type_name": "road", "x": 119, "y": 0, "rotation": 0, "state": "2"},
        {"type_name": "road", "x": 120, "y": 0, "rotation": 0, "state": "2"},
        {"type_name": "road", "x": 121, "y": 0, "rotation": 0, "state": "2"},
        {"type_name": "road", "x": 122, "y": 0, "rotation": 0, "state": "2"},
        {"type_name": "road", "x": 123, "y": 0, "rotation": 0, "state": "2"},
    ],
    2: [
        {"type_name": "improved_water_tower_was_new", "x": 41, "y": 49, "rotation": 0, "state": "2"},
        {"type_name": "improved_water_tower_was_new", "x": 42, "y": 49, "rotation": 0, "state": "2"},
        {"type_name": "improved_water_tower_was_new", "x": 43, "y": 49, "rotation": 0, "state": "2"},
        {"type_name": "thermal_power_new", "x": 41, "y": 46, "rotation": 0, "state": "2"},
        {"type_name": "solar_power_new", "x": 44, "y": 46, "rotation": 0, "state": "2"},
        {"type_name": "bungalow_new_art", "x": 47, "y": 49, "rotation": 0, "state": "2"},
        {"type_name": "bungalow_new_art", "x": 47, "y": 48, "rotation": 0, "state": "2"},
        {"type_name": "bungalow_new_art", "x": 47, "y": 47, "rotation": 0, "state": "2"},
        {"type_name": "road", "x": 41, "y": 47, "rotation": 0, "state": "2"},
        {"type_name": "road", "x": 42, "y": 47, "rotation": 0, "state": "2"},
        {"type_name": "road", "x": 43, "y": 47, "rotation": 0, "state": "2"},
        {"type_name": "road", "x": 44, "y": 47, "rotation": 0, "state": "2"},
        {"type_name": "road", "x": 45, "y": 47, "rotation": 0, "state": "2"},
        {"type_name": "road", "x": 46, "y": 47, "rotation": 0, "state": "2"},
    ],
    4: [
        {"type_name": "thermal_power_gambling", "x": 44, "y": 1, "rotation": 1, "state": "2"},
        {"type_name": "advanced_water_tower1_was_gambling", "x": 42, "y": 1, "rotation": 0, "state": "2"},
        {"type_name": "law_office_gambling", "x": 45, "y": 4, "rotation": 0, "state": "4"},
        {"type_name": "house_bigley_gambling", "x": 43, "y": 4, "rotation": 0, "state": "2"},
        {"type_name": "palm1_gambling", "x": 42, "y": 2, "rotation": 0, "state": "2"},
        {"type_name": "palm1_gambling", "x": 42, "y": 4, "rotation": 0, "state": "2"},
        {"type_name": "road_gambling", "x": 43, "y": 0, "rotation": 0, "state": "2"},
        {"type_name": "road_gambling", "x": 43, "y": 1, "rotation": 0, "state": "2"},
        {"type_name": "road_gambling", "x": 43, "y": 2, "rotation": 0, "state": "2"},
        {"type_name": "road_gambling", "x": 43, "y": 3, "rotation": 0, "state": "2"},
        {"type_name": "road_gambling", "x": 44, "y": 3, "rotation": 0, "state": "2"},
        {"type_name": "road_gambling", "x": 45, "y": 3, "rotation": 0, "state": "2"},
    ],
    5: [
        {"type_name": "wind_power", "x": 52, "y": 44, "rotation": 0, "state": "2"},
        {"type_name": "water_tower_was", "x": 54, "y": 44, "rotation": 0, "state": "2"},
        {"type_name": "log_hut", "x": 53, "y": 42, "rotation": 0, "state": "2"},
        {"type_name": "road", "x": 52, "y": 43, "rotation": 0, "state": "2"},
        {"type_name": "road", "x": 53, "y": 43, "rotation": 0, "state": "2"},
        {"type_name": "road", "x": 54, "y": 43, "rotation": 0, "state": "2"},
    ],
}

CONTRACT_FACTORY_SUPERCLASSES = frozenset(
    {
        "city_factory_base",
        "airport_transport_factory_base",
        "airport_plane_city_factory_base",
        "airport_gamble_plane_city_factory_base",
        "rotor_gamble_plane_city_factory_base",
        "island_airport_city_factory_base",
        "additional_island_airport_factory",
        "bus_design_department_city_factory_base",
        "motor_works_city_factory_base",
        "north_station_factory_base",
        "subway_train_city_factory_base",
        "astro_train_center_factory_base",
        "factory_with_queue_base",
        "spaceport_factory_base",
        "spaceport_assembly_factory_base",
        "research_base_factory_base",
        "research_base_assembly_factory_base",
    }
)

SPACEPORT_LAUNCH_PAD_SUPERCLASSES = frozenset(
    {
        "launching_pad_base",
        "spaceport_launching_pad_base",
        "research_base_launching_pad_base",
        "research_launching_pad_with_train_base",
        "research_launching_pad_with_pre_ship_base",
    }
)

CONVEYOR_FACTORY_SUPERCLASSES = frozenset(
    {
        "factory_with_queue_base",
    }
)

BELTWAY_SUPERCLASSES = frozenset(
    {
        "beltway_transportation_base",
    }
)

SIGNAL_TOWER_SUPERCLASSES = frozenset(
    {
        "population_picker_base",
    }
)

SIGNAL_TOWER_UP_SUPERCLASSES = frozenset(
    {
        "population_picker_up_base",
    }
)

UBER_TELECOM_SUPERCLASSES = frozenset(
    {
        "population_picker_up_base",
        "uber_telecom_base",
        "city_uber_telecom_base",
    }
)

PUMPING_STATION_SUPERCLASSES = frozenset(
    {
        "pumping_station_object_base",
    }
)

PETROLEUM_FACTORY_SUPERCLASSES = frozenset(
    {
        "oil_refinery_factory_base",
    }
)

DRILLING_STATION_SUPERCLASSES = frozenset(
    {
        "drilling_station_base",
    }
)

REGIONAL_STATION_SUPERCLASSES = frozenset(
    {
        "train_station_terrain_base",
        "train_station_global_terrain_base",
        "train_station_with_parts",
        "horizontal_lift_rail_road_train_station",
    }
)

# Built-in fallback global configs (used when no extracted JSON catalog is passed).
_BUILTIN_GLOBAL_CONFIGS: dict[str, Any] = {
    "spaceport_config": {
        "missions": {
            "space_mission0_unlock": {
                "percent": 100,
                "buildings": ["cargo_rocket_assembly_factory_stage2"],
                "prototypes": ["unlocked_cargo_rocket2_prototype_place"],
                "rewards": {},
            },
            "space_mission1_unlock": {
                "percent": 60,
                "buildings": [],
                "prototypes": [],
                "rewards": {"coins": 45000},
            },
        },
        "rockets": {
            "cargo_rocket1": {
                "assembly_contract": "cargo_rocket_item1_contract",
                "launch_contract": "launch_cargo_rocket1_contract",
                "prototype": "cargo_rocket1_prototype",
                "missions": ["space_mission0_unlock", "space_mission1_unlock"],
                "part_prototypes": ["rocket_body1_prototype", "rocket_engine1_prototype"],
            }
        },
    },
    "research_base_config": {"missions": {}, "rockets": {}},
    "room_resources": {
        "trains_passengers": {"default_count": 0, "max_count_default": 0, "checking_resource": ""},
        "oil_res": {"default_count": 0, "max_count_default": 0, "checking_resource": ""},
        "drill_oil_res": {"default_count": 0, "max_count_default": 0, "checking_resource": ""},
        "petroleum_res": {"default_count": 0, "max_count_default": 0, "checking_resource": ""},
        "military_points": {"default_count": 0, "max_count_default": 0, "checking_resource": ""},
    },
    "action_costs": {
        "contract_force": "345600000:15;259200000:12;172800000:9;86400000:6;36000000:4;3600000:2;600000:1;60000:1;0:0",
    },
    "military_orders_config": {"skip_cooldown_price": MILITARY_ORDER_SKIP_GOLD},
}

TRANSPORT_VEHICLE_SUPERCLASSES = frozenset(
    {
        "bus_transport_base",
        "train_transport_base",
    }
)

TRANSPORT_STATION_SUPERCLASSES = frozenset(
    {
        "bus_station_terrain_base",
        "train_station_global_terrain_base",
        "train_station_terrain_base",
        "train_station_with_parts",
        "horizontal_lift_rail_road_train_station",
        "neighborhood_mechanics_orders_train_station_base",
        "neighborhood_secondary_train_station_base",
    }
)

_DEFAULT_CREATED_VEHICLES: dict[str, str] = {
    "train": "train_transport0",
    "gambling_train": "gambling_train_transport0",
    "mining_trains": "mining_train_transport0",
}

PLANE_SUPERCLASSES = frozenset(
    {
        "airport_transport_factory_base",
        "airport_plane_city_factory_base",
        "airport_gamble_plane_city_factory_base",
        "rotor_gamble_plane_city_factory_base",
        "island_airport_city_factory_base",
        "additional_island_airport_factory",
    }
)

# Classic non-buildsite factories whose 4.07 C++ class inherits directly from
# `sqc_factory_base` (`vfunc[226]` `use_contract_attrs() == 0`, libaCity.so
# 0x014e960e / 0x014ea4a4). Unlike buildsite/complex factories (which reserve
# `input_fill` for construction materials and read `contract_input`/`contract_output`),
# these classes parse active contract IDs from `input_fill` (state=3) and
# `output_fill` (state=4/5) via `atoi(...)` (0x0148b1e4, 0x0148b5ec, 0x01cc5b44).
FILL_CONTRACT_FACTORY_SUPERCLASSES = frozenset(
    {
        "city_factory_base",
        "factory_farm_city_factory_base",
        "factory_car_center_city_factory_base",
        "factory_research_center_city_factory_base",
        "srnu_factory_city_factory_base",
        "population_increase_factory_base",
        "slotable_population_increase_factory_base",
        "chocolate_factory_base",
        "car_center_factory",
        "fountain_of_youth_factory_base",
        "aquapark_aquanture_factory_base",
        "hotel_heavenly_abode_factory_base",
        "spa_hotel_sofitel_marrakech_factory_base",
        "rock_n_roll_association_factory_base",
        "institute_of_demography_factory_base",
        "navy_design_bureau_city_factory_base",
    }
)


# Native 4.07 C++ factory classes inheriting from `sqc_leisure_base`
# (libaCity.so RTTI / `vfunc[169]` `local_proc_clean` at 0x014c587c), plus
# compat superclasses used when no hierarchy file is supplied in unit tests.
_NATIVE_LEISURE_CLASSES = frozenset(
    {
        "leisure_base",
        "leisure_buildsite_base",
        "leisure_buildsite_base_give_profit_immediately",
        "competition_leisure",
        "global_room_object_info",
        "new_year_leisure",
        "lost_island_leisure",
        "shop_department_leisure_base",
        "leisure_set_item_base",
        "commercial_building_base",
    }
)

# Native 4.07 C++ factory classes inheriting from `sqc_house_base`, plus
# compat superclasses used when no hierarchy file is supplied in unit tests.
_NATIVE_HOUSE_CLASSES = frozenset(
    {
        "house_base",
        "house_base_give_profit_immediately",
        "bungalow",
        "house_set_item_base",
        "italian_villa_house_base",
        "residential_building_base",
    }
)


class CatalogRegistry:
    """Read-only lookup over both v1 JSON catalog and 4.07 abba2 static catalog."""

    def __init__(
        self,
        v1_catalog_path: str | Path | None = None,
        legacy_catalog_path: str | Path | None = None,
        city_options_path: str | Path | None = None,
        city_quests_path: str | Path | None = None,
        city_hierarchy_path: str | Path | None = None,
    ):
        self.v1_catalog: dict[str, Any] = self._load_v1_catalog(v1_catalog_path)
        self.legacy_objects, self.global_configs = self._load_legacy_catalog_and_configs(
            legacy_catalog_path
        )
        self._hierarchy_classes = self._load_hierarchy_classes(city_hierarchy_path)
        self.contract_assistance = self.global_configs.get("contract_assistance", {})
        self.contract_assistance_requests = frozenset(
            spec["request"] for spec in self.contract_assistance.values()
        )
        self._by_type_id: dict[int, str] = {}
        self._military_enginery_pool: list[dict[str, Any]] = []
        for type_name, entry in self.legacy_objects.items():
            tid = entry.get("type_id")
            if isinstance(tid, int) and tid > 0:
                self._by_type_id.setdefault(tid, type_name)
                if str(entry.get("superclass") or "") == "military_enginery_base":
                    self._military_enginery_pool.append(
                        {
                            "type_name": type_name,
                            "type_id": tid,
                            "branch": str(entry.get("enginery_branch") or "ground_forces"),
                            "cost_buy_real": max(1, int(entry.get("cost_buy_real") or 2)),
                            "level": max(1, int(entry.get("level") or 27)),
                        }
                    )
        self._military_enginery_pool.sort(key=lambda item: (item["level"], item["type_id"]))
        self._launch_contract_to_rocket: dict[str, dict[str, Any]] = {}
        self._spaceport_missions: dict[str, dict[str, Any]] = {}
        # Key 11416 is also used by furniture and research contracts. Bound
        # the slot lifecycle to products in the spaceport assembly recipes.
        spaceport_products: set[str] = set()
        for cfg_key in ("spaceport_config", "research_base_config"):
            cfg = self.global_configs.get(cfg_key)
            if not isinstance(cfg, dict):
                continue
            for mname, mspec in (cfg.get("missions") or {}).items():
                if isinstance(mspec, dict):
                    self._spaceport_missions[str(mname)] = dict(mspec)
            for rname, rspec in (cfg.get("rockets") or {}).items():
                if isinstance(rspec, dict):
                    if cfg_key == "spaceport_config":
                        assembly = self.get_item(str(rspec.get("assembly_contract") or ""))
                        spaceport_products.add(rname)
                        spaceport_products.update(assembly.get("consume_items") or [])
                    lc = str(rspec.get("launch_contract") or "").strip()
                    if lc:
                        self._launch_contract_to_rocket[lc] = {"rocket_name": str(rname), **rspec}
        self._spaceport_slots = frozenset(
            entry["production_slot"] for entry in self.legacy_objects.values()
            if entry.get("production_slot") and entry.get("produce_item") in spaceport_products
        )
        self._room_resource_names: frozenset[str] = frozenset(
            str(k) for k in (self.global_configs.get("room_resources") or {}).keys()
        ) | frozenset(
            {
                "trains_passengers",
                "gambling_trains_passengers",
                "oil_res",
                "drill_oil_res",
                "petroleum_res",
                "military_points",
                "tourists",
                "vip_tourists",
                "meteorite_ore",
            }
        )
        self._room_seeds: dict[int, list[dict[str, Any]]] = self._load_room_seeds(city_options_path)
        self._rooms_coordinates: dict[int, dict[str, dict[str, Any]]] = {}
        for rid, zones in ROOM_ZONE_COORDINATES.items():
            self._rooms_coordinates[int(rid)] = {zk: dict(zv) for zk, zv in zones.items()}
        raw_rc = self.global_configs.get("rooms_coordinates")
        if isinstance(raw_rc, dict):
            for raw_rid, zones in raw_rc.items():
                if not str(raw_rid).lstrip("-").isdigit() or not isinstance(zones, dict):
                    continue
                rid_int = int(raw_rid)
                dest = self._rooms_coordinates.setdefault(rid_int, {})
                for zk, zv in zones.items():
                    if isinstance(zv, dict):
                        dest[str(zk)] = dict(zv)
        self._unlock_zones_by_object: dict[tuple[int, str], list[tuple[str, dict[str, Any]]]] = {}
        self._zone_extras: set[tuple[int, str, int, int]] = set()
        for (rid, zkey), rule in ROOM_ZONE_UNLOCK_RULES.items():
            for extra in rule.get("extra_objects", ()):
                self._zone_extras.add((rid, extra["type_name"], extra["x"], extra["y"]))
            for tname in rule.get("unlock_types") or ():
                self._unlock_zones_by_object.setdefault((int(rid), str(tname)), []).append(
                    (str(zkey), rule)
                )
        resolved_quests_path = city_quests_path
        if resolved_quests_path is None and city_options_path is not None:
            opts_dir = Path(city_options_path).parent
            for candidate in ("city_quests_407.yml", "city_quests.yml"):
                cand_path = opts_dir / candidate
                if cand_path.is_file():
                    resolved_quests_path = cand_path
                    break
        self._quest_reward_blocks, self._quest_repeatable_ids = (
            self._load_quest_metadata(resolved_quests_path)
        )
        self._quest_reward_specs: dict[str, dict[str, dict[str, int]]] = (
            self._deterministic_reward_specs(self._quest_reward_blocks)
        )
        self._quest_rewards: dict[str, dict[str, int]] = {
            qid: {k: v for k, v in sections.get("complete", {}).items() if v > 0}
            for qid, sections in self._quest_reward_specs.items()
            if any(v > 0 for v in sections.get("complete", {}).values())
        }

    @staticmethod
    def _load_v1_catalog(catalog_path: str | Path | None) -> dict[str, Any]:
        if catalog_path is None:
            catalog_path = Path(__file__).resolve().parents[2] / "content" / "catalog.json"
        path = Path(catalog_path)
        if not path.exists():
            return {"objects": {}}
        return json.loads(path.read_text(encoding="utf-8"))

    @staticmethod
    def _load_legacy_catalog_and_configs(
        legacy_catalog_path: str | Path | None,
    ) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
        merged = {k: dict(v) for k, v in BUILTIN_LEGACY_CATALOG.items()}
        configs: dict[str, Any] = {
            k: (dict(v) if isinstance(v, dict) else v) for k, v in _BUILTIN_GLOBAL_CONFIGS.items()
        }
        if legacy_catalog_path is not None:
            path = Path(legacy_catalog_path)
            if path.is_file():
                data = json.loads(path.read_text(encoding="utf-8"))
                objs = data.get("objects", data) if isinstance(data, dict) else {}
                if isinstance(objs, dict):
                    merged.update(objs)
                raw_cfgs = data.get("configs") if isinstance(data, dict) else None
                if isinstance(raw_cfgs, dict):
                    for ck, cv in raw_cfgs.items():
                        if cv:
                            configs[ck] = cv
        return merged, configs

    def get_item(self, type_name: str) -> dict[str, Any]:
        return self.legacy_objects.get(type_name) or {}

    @staticmethod
    def _load_hierarchy_classes(path: str | Path | None) -> dict[str, tuple[int, str]]:
        """Read the versioned scalar entries in the client's hierarchy section."""
        if path is None:
            return {}
        text = Path(path).read_text(encoding="utf-8-sig")
        section = re.search(
            r"^hierarchy:[ \t]*(?:#[^\n]*)?\n(.*?)(?=^[^\s#]|\Z)", text, re.M | re.S
        )
        if section is None:
            return {}
        mappings: dict[str, tuple[int, str]] = {}
        class_name = ""
        for line in section[1].splitlines():
            if header := _HIERARCHY_CLASS_RE.match(line):
                class_name = header[1]
            elif class_name and (entry := _HIERARCHY_ENTRY_RE.fullmatch(line)):
                name = entry["name"]
                build = int(entry["build"] or 0)
                if mappings.get(name, (-1, ""))[0] < build <= _LEGACY_CLIENT_BUILD:
                    mappings[name] = (build, class_name)
        return mappings

    def resolve_type_name(self, key: str | int | None) -> str:
        """Resolve either a `type_name` string or numeric `type_id` into a `type_name`."""
        if key is None:
            return ""
        text = str(key).strip()
        if not text:
            return ""
        if text in self.legacy_objects:
            return text
        if text.isdigit():
            found = self._by_type_id.get(int(text))
            if found:
                return found
        return text

    def type_id_for(self, type_name: str) -> int | None:
        """Return the 4.07 numeric `type_id` for `type_name`, if known."""
        raw = self.get_item(type_name).get("type_id")
        if raw is None:
            return None
        try:
            value = int(raw)
        except (TypeError, ValueError):
            return None
        return value if value > 0 else None

    def superclass(self, type_name: str) -> str:
        return str(self.get_item(type_name).get("superclass") or "")

    def resolve_native_class(self, type_name: str) -> str:
        """Resolve the 4.07 C++ factory class via `city_hierarchy_407.yml` precedence."""
        info = self.get_item(type_name)
        sc = str(info.get("superclass") or "")
        direct = self._hierarchy_classes.get(type_name, (-1, ""))
        parent = self._hierarchy_classes.get(sc, (-1, ""))
        # At equal build versions the native lookup (0x01977828) prefers the object name.
        _, class_name = parent if parent[0] > direct[0] else direct
        return class_name or sc

    def is_house(self, type_name: str) -> bool:
        return (
            self.resolve_native_class(type_name) in _NATIVE_HOUSE_CLASSES
            or type_name in {"log_hut", "bungalow_new"}
        )

    @staticmethod
    def _is_collectible_leisure_stage(info: dict[str, Any]) -> bool:
        return (
            int(info.get("extra_coins") or 0) > 0
            and int(info.get("abandoned_length") or 0) > 0
            and not any(info.get(key) for key in ("materials", "consumes", "contracts", "produce"))
        )

    def is_leisure(self, type_name: str) -> bool:
        """Identify collectible commercial stages matching 4.07 `sqc_leisure_base`."""
        info = self.get_item(type_name)
        return (
            self.resolve_native_class(type_name) in _NATIVE_LEISURE_CLASSES
            and self._is_collectible_leisure_stage(info)
        )

    def is_leisure_buildsite(self, type_name: str) -> bool:
        """Identify stages of the native leisure buildsite class that collect coins."""
        info = self.get_item(type_name)
        return (
            self.resolve_native_class(type_name) == "leisure_buildsite_base"
            and self._is_collectible_leisure_stage(info)
        )

    def is_contract_factory(self, type_name: str) -> bool:
        sc = self.superclass(type_name)
        if sc in CONTRACT_FACTORY_SUPERCLASSES:
            return True
        return bool(self.available_contracts(type_name))

    def is_plane(self, type_name: str) -> bool:
        return self.superclass(type_name) in PLANE_SUPERCLASSES

    def is_spaceport_launching_pad(self, type_name: str) -> bool:
        return self.superclass(type_name) in SPACEPORT_LAUNCH_PAD_SUPERCLASSES

    def spaceport_slot(self, contract_name: str) -> str | None:
        slot = self.get_item(contract_name).get("production_slot")
        return slot if slot in self._spaceport_slots else None

    def production_slot_grants(self, type_name: str, action: str) -> dict[str, int]:
        """Deterministic slot returns from an upgraded facility or a launch."""
        rules = self.get_item(type_name).get("action_rules") or []
        return {
            delta["item"]: delta["qty"]
            for delta in (rules[0].get(action, []) if rules else [])
            if delta.get("item") in self._spaceport_slots and delta.get("qty", 0) > 0
            and not delta.get("roll") and not delta.get("req_unlocker")
        }

    def is_conveyor_factory(self, type_name: str) -> bool:
        return self.superclass(type_name) in CONVEYOR_FACTORY_SUPERCLASSES

    def is_beltway(self, type_name: str) -> bool:
        return self.superclass(type_name) in BELTWAY_SUPERCLASSES

    def is_signal_tower(self, type_name: str) -> bool:
        return self.superclass(type_name) in SIGNAL_TOWER_SUPERCLASSES

    def is_signal_tower_up(self, type_name: str) -> bool:
        return self.superclass(type_name) in SIGNAL_TOWER_UP_SUPERCLASSES

    def is_uber_telecom(self, type_name: str) -> bool:
        return self.superclass(type_name) in UBER_TELECOM_SUPERCLASSES

    def is_city_hall(self, type_name: str) -> bool:
        """Identify 4.07 `sqc_city_hall` buildings (`city_hall_leisure_base`)."""
        return (
            self.superclass(type_name) == "city_hall_leisure_base"
            or self.resolve_native_class(type_name) == "city_hall_leisure_base"
        )

    def is_automate(self, type_name: str) -> bool:
        """Identify 4.07 `sqc_automate_base` salary fund packs (`city_automate*`)."""
        return (
            self.superclass(type_name) == "automate_base"
            or self.resolve_native_class(type_name) == "automate_base"
            or str(type_name or "").startswith("city_automate")
        )

    def automate_count(self, type_name: str) -> int:
        """Return salary operation points granted by a `city_automate*` pack."""
        explicit = int(self.get_item(type_name).get("automate_count") or 0)
        if explicit > 0:
            return explicit
        clean = str(type_name or "")
        if clean.startswith("city_automate"):
            digits = ""
            for ch in clean[len("city_automate") :]:
                if ch.isdigit():
                    digits += ch
                else:
                    break
            if digits:
                return int(digits)
        return 0

    def city_hall_auto_present(self) -> int:
        """Return initial free City Hall salary operations (`city_hall_auto_present`)."""
        cfg = self.global_configs.get("city_hall_config")
        if isinstance(cfg, dict) and isinstance(cfg.get("city_hall_auto_present"), int):
            return max(0, int(cfg["city_hall_auto_present"]))
        return 50

    def is_pumping_station(self, type_name: str) -> bool:
        return self.superclass(type_name) in PUMPING_STATION_SUPERCLASSES

    def is_petroleum_factory(self, type_name: str) -> bool:
        return self.superclass(type_name) in PETROLEUM_FACTORY_SUPERCLASSES

    def is_drilling_station(self, type_name: str) -> bool:
        return self.superclass(type_name) in DRILLING_STATION_SUPERCLASSES

    def is_regional_station(self, type_name: str) -> bool:
        return self.superclass(type_name) in REGIONAL_STATION_SUPERCLASSES

    def is_railway_route_station(self, type_name: str) -> bool:
        info = self.get_item(type_name)
        return (
            info.get("superclass") == "train_station_x_buildsite_base"
            and info.get("transport_type") == "train"
            and bool(info.get("railway_station_tag"))
            and int(info.get("railway_passenger_capacity", 0)) > 0
        )

    def is_room_resource(self, name: str) -> bool:
        clean = str(name or "").strip()
        if not clean:
            return False
        return (
            clean in self._room_resource_names
            or clean.endswith("_resource")
            or clean.endswith("_res")
            or clean.startswith(("gsm_resource", "train_resource_"))
        )

    def object_quest_tags(self, type_name: str) -> tuple[str, ...]:
        raw = self.get_item(type_name).get("quest_tags")
        if isinstance(raw, (list, tuple)):
            return tuple(str(t) for t in raw if str(t).strip())
        return ()

    def is_industrial_port(self, type_name: str) -> bool:
        return self.superclass(type_name) == "industrial_complex_port_base" or type_name.startswith(
            "industrial_complex_port_stage"
        )

    def is_industrial_ship(self, type_name: str) -> bool:
        return self.superclass(type_name) == "industrial_complex_port_ship_base" or type_name.startswith(
            "industrial_complex_port_ship"
        )

    def industrial_port_ship_limit(self, type_name: str) -> int:
        info = self.get_item(type_name)
        explicit = int(info.get("station_capacity") or 0)
        if explicit > 0:
            return explicit
        if type_name == "industrial_complex_port_stage1":
            return 1
        if type_name == "industrial_complex_port_stage2":
            return 2
        if type_name == "industrial_complex_port_stage3":
            return 3
        return 0

    def industrial_ship_cooldowns_ms(self, type_name: str) -> tuple[int, int]:
        info = self.get_item(type_name)
        abandoned_ms = max(60_000, int(info.get("abandoned_length") or 3_600_000))
        dirty_ms = max(60_000, int(info.get("dirty_length") or 3_600_000))
        return abandoned_ms, dirty_ms

    def cost_buy_real_ex(self, type_name: str, missing_qty: int) -> int:
        """Compute 4.07 `sqc_object_info::get_cost_buy_real_ex(count)` (`ceil(num * count / den)`)."""
        qty = max(0, int(missing_qty))
        if qty <= 0:
            return 0
        info = self.get_item(type_name)
        num = int(info.get("cost_buy_real_num") or 0)
        den = int(info.get("cost_buy_real_den") or 0)
        if num > 0 and den > 0:
            return max(1, int(math.ceil((num * qty) / den)))
        fallback = int(info.get("cost_buy_real") or 0)
        if fallback > 0:
            return fallback * qty
        return qty

    def resource_pick_cost(self, type_name: str) -> int:
        info = self.get_item(type_name)
        return max(0, int(info.get("mining_sell_value") or 0))

    def conveyor_spec(self, type_name: str) -> dict[str, Any]:
        info = self.get_item(type_name)
        return {
            "queue_length": max(1, int(info.get("queue_length") or 3)),
            "contracts": self.available_contracts(type_name),
            "conveyor_branch": str(info.get("conveyor_branch") or ""),
        }

    def beltway_spec(self, type_name: str) -> dict[str, Any]:
        info = self.get_item(type_name)
        limit = max(0, int(info.get("coins_limit") or 0))
        fill_seconds = (
            BELTWAY_BASE_FILL_SECONDS
            * BELTWAY_COINS_LIMIT_SCALE
            / BELTWAY_PASSIVE_RATE_SCALE
        )
        return {
            "coins_limit": limit,
            "hub_tag": str(info.get("hub_tag") or type_name),
            "rate_per_sec": max(1.0, limit / fill_seconds) if limit > 0 else 0.0,
        }

    def signal_tower_spec(self, type_name: str) -> dict[str, Any]:
        info = self.get_item(type_name)
        return {
            "coins_limit": max(0, int(info.get("coins_limit") or 0)),
            "ratio": max(0, int(info.get("population_to_coins_ratio") or 0)),
            "gsm_resource": str(info.get("gsm_resource") or ""),
            "gsm_resource_count": max(0, int(info.get("gsm_resource_count") or 0)),
        }

    def signal_tower_up_spec(self, type_name: str) -> dict[str, Any]:
        info = self.get_item(type_name)
        return {
            "increase_limit": max(0, int(info.get("picker_coins_limit") or 0)),
            "increase_ratio": max(0, int(info.get("picker_ratio") or 0)),
        }

    def telecom_spec(self, type_name: str) -> dict[str, Any]:
        info = self.get_item(type_name)
        limit = max(500, int(info.get("picker_coins_limit") or info.get("coins_limit") or 4500))
        ratio = max(1, int(info.get("picker_ratio") or 1))
        return {
            "coins_limit": limit,
            "ratio": ratio,
            "rate_per_sec": max(1.0, limit / 7200.0),
        }

    def regional_station_spec(self, type_name: str) -> dict[str, Any]:
        info = self.get_item(type_name)
        t_type = self.transport_type_for(type_name) or "train"
        max_acc = max(100, int(info.get("station_max_accumulation") or 400))
        default_veh = str(info.get("default_vehicle") or "").strip() or self.default_created_vehicle(t_type)
        passenger_res = (
            "gambling_trains_passengers" if t_type == "gambling_train" else "trains_passengers"
        )
        return {
            "transport_type": t_type,
            "transport_scope": str(info.get("transport_scope") or "regional"),
            "max_accumulation": max_acc,
            "default_vehicle": default_veh,
            "passenger_resource": passenger_res,
            "coins_limit": max_acc * 10,
            "rate_per_sec": max(0.25, max_acc / 3600.0),
        }

    def railway_passenger_capacity(self, type_name: str) -> int:
        if not type_name.startswith("train_station_global_"):
            return 0
        rules = self.get_item(type_name).get("action_rules")
        if not rules:
            return 0
        return next(
            (max(0, delta["qty"]) for action in ("on_replace", "create")
             for delta in rules[0].get(action, ()) if delta["item"] == "trains_passengers_capacity"),
            0,
        )

    def pumping_spec(self, type_name: str) -> dict[str, Any]:
        info = self.get_item(type_name)
        raw_tp = info.get("throughput")
        try:
            tp = float(raw_tp) if raw_tp is not None else 0.0033416748046875
        except (TypeError, ValueError):
            tp = 0.0033416748046875
        if tp <= 0:
            tp = 0.0033416748046875
        return {
            "pump_resource": str(info.get("pump_resource") or "petroleum_res"),
            "throughput": tp,
        }

    def drilling_spec(self, type_name: str) -> dict[str, Any]:
        info = self.get_item(type_name)
        stage_ms = max(60_000, int(info.get("stage_length") or 1_200_000))
        return {
            "drill_resource": str(info.get("drill_resource") or "drill_oil_res"),
            "stage_length_sec": max(60, stage_ms // 1000),
            # Verified from 4.07 `sqc_city_drilling_station::local_proc_tick` (0x01599336):
            # adds +1 per `stage_length` (stage1 1200s=3/hr, stage2 720s=5/hr, stage3 514s=7/hr).
            "yield_per_cycle": 1,
        }

    def spaceport_rocket_for_launch_contract(self, contract_name: str) -> dict[str, Any] | None:
        return self._launch_contract_to_rocket.get(str(contract_name or "").strip())

    def spaceport_mission_spec(self, mission_name: str) -> dict[str, Any] | None:
        return self._spaceport_missions.get(str(mission_name or "").strip())

    def military_skip_cooldown_price(self) -> int:
        cfg = self.global_configs.get("military_orders_config")
        if isinstance(cfg, dict) and isinstance(cfg.get("skip_cooldown_price"), int):
            return max(1, int(cfg["skip_cooldown_price"]))
        return MILITARY_ORDER_SKIP_GOLD

    def military_enginery_pool(self) -> list[dict[str, Any]]:
        return list(self._military_enginery_pool)

    def force_gold_cost(self, remaining_ms: int, action_name: str = "contract_force") -> int:
        rem = max(0, int(remaining_ms))
        if rem <= 0:
            return 0
        costs = self.global_configs.get("action_costs")
        raw_range = costs.get(action_name) if isinstance(costs, dict) else None
        if isinstance(raw_range, str) and ":" in raw_range:
            pairs: list[tuple[int, int]] = []
            for part in raw_range.split(";"):
                if ":" not in part:
                    continue
                k_s, _, v_s = part.partition(":")
                try:
                    pairs.append((int(k_s.strip()), int(v_s.strip())))
                except ValueError:
                    continue
            if pairs:
                pairs.sort(key=lambda item: item[0])
                for threshold_ms, price in pairs:
                    if rem <= threshold_ms:
                        return max(1, price) if rem > 0 else 0
                return max(1, pairs[-1][1])
        return max(1, min(15, (rem + 3_599_999) // 3_600_000))

    def uses_fill_contract_attrs(self, type_name: str) -> bool:
        """Return True if 4.07 reads contract IDs from `input_fill`/`output_fill`."""
        return self.superclass(type_name) in FILL_CONTRACT_FACTORY_SUPERCLASSES

    def required_materials(self, type_name: str) -> dict[str, int]:
        raw = self.get_item(type_name).get("materials")
        if not isinstance(raw, dict):
            return {}
        return {str(k): int(v) for k, v in raw.items() if str(k) and int(v) > 0}

    def is_buildmaterials_certificate(self, type_name: str) -> bool:
        return self.get_item(type_name).get("shop_department") == "buildmaterials_certificate"

    def next_stage(self, type_name: str) -> str | None:
        prod = self.get_item(type_name).get("produce")
        if isinstance(prod, str) and prod.strip():
            return prod.strip()
        return None

    def available_contracts(self, type_name: str) -> list[str]:
        raw = self.get_item(type_name).get("contracts")
        if isinstance(raw, list):
            return [str(x) for x in raw if str(x).strip()]
        if isinstance(raw, str) and raw.strip():
            return [raw.strip()]
        return []

    def material_cost(self, material_name: str) -> tuple[int, int]:
        """Return `(coins, gold)` price for purchasing 1 unit of a material."""
        info = self.get_item(material_name)
        coins = max(0, int(info.get("cost_buy_game") or 0))
        gold = max(0, int(info.get("cost_buy_real") or 0))
        return coins, gold

    def contract_spec(
        self,
        contract_name: str,
        *,
        unlocked_items: list[str] | set[str] | None = None,
        tier_index: int | None = None,
    ) -> dict[str, Any]:
        """Return authoritative contract/flight/research cost, duration, and payout.

        Supports all 4.07 contract encodings verified from `city_items_2_407.bin`:
        - Standard `contract_base` (`fresh_vegetables`, `air_walk1`, `monorail_maintenance`):
          key 17 (`cost_buy_game`), key 86 (`stage_length`), key 24 (`cost_sell_game`),
          key 31 (`build_exp`).
        - `extended_contract_base` (Subway `subway_rush_hour1`, `subway_weekend2`):
          costs/rewards from key 10012 (`extended_variants`).
        - Motor Works bus contracts (`bus_transport1..10_contract`):
          key 620 `action_rules` (`put` coins, `pick` barn item + exp) + key 10538
          (`produce_barn_item`); instant when `stage_length` absent and `research_tier_ms=[0]`.
        - Bus Design Department `research_contract_base` (`car_mover`, ...):
          multi-tier key 620 `action_rules` + key 10539 `research_tier_ms`, selecting the
          next uncompleted tier whose `*_unlockN` is not yet in `unlocked_items`.
        """
        info = self.get_item(contract_name)
        sc = str(info.get("superclass") or "")
        unlocked_set = {str(u) for u in (unlocked_items or ()) if str(u)}

        cost_coins = max(0, int(info.get("cost_buy_game") or 0))
        cost_gold = max(0, int(info.get("cost_buy_real") or 0))
        reward_coins = max(0, int(info.get("cost_sell_game") or info.get("extra_coins") or 0))
        reward_exp = max(0, int(info.get("build_exp") or info.get("exp") or 1))
        produce_barn_items: dict[str, int] = {}
        consume_barn_items: dict[str, int] = {}
        consume_resources: dict[str, int] = {}
        produce_resources: dict[str, int] = {}
        unlock_items: list[str] = []
        pick_and_sell_coins = 0
        pick_passengers_coins = 0
        cancel_coins = 0
        launch_rocket = str(info.get("launch_rocket") or "").strip()
        launch_coins = 0

        raw_consume = info.get("consume_items")
        if isinstance(raw_consume, list):
            for cname in raw_consume:
                cstr = str(cname or "").strip()
                if cstr:
                    consume_barn_items[cstr] = consume_barn_items.get(cstr, 0) + 1

        # Extended contract fallback from first station variant when top-level keys absent.
        ext_vars = info.get("extended_variants")
        if isinstance(ext_vars, list) and ext_vars:
            first_var = ext_vars[0]
            if not cost_coins and first_var.get("cost_buy_game"):
                cost_coins = max(0, int(first_var["cost_buy_game"]))
            if not reward_coins and first_var.get("cost_sell_game"):
                reward_coins = max(0, int(first_var["cost_sell_game"]))
            if reward_exp <= 1 and first_var.get("build_exp"):
                reward_exp = max(0, int(first_var["build_exp"]))

        raw_rules = info.get("action_rules")
        rules_list = raw_rules if isinstance(raw_rules, list) else []
        raw_tiers_ms = info.get("research_tier_ms")
        tiers_ms = raw_tiers_ms if isinstance(raw_tiers_ms, list) else []

        selected_tier = 0
        if rules_list:
            if tier_index is not None and 0 <= tier_index < len(rules_list):
                selected_tier = tier_index
            elif sc == "research_contract_base" or len(rules_list) > 1:
                selected_tier = len(rules_list) - 1
                for idx, tier in enumerate(rules_list):
                    pick_entries = tier.get("pick") or []
                    tier_unlocks = [
                        str(e.get("item") or "")
                        for e in pick_entries
                        if isinstance(e, dict)
                        and str(e.get("item") or "") not in {"coins", "gold", "exp", "population", "level"}
                        and int(e.get("qty") or 0) > 0
                    ]
                    if not tier_unlocks or any(u not in unlocked_set for u in tier_unlocks):
                        selected_tier = idx
                        break

            tier_rule = rules_list[selected_tier]
            if isinstance(tier_rule, dict):
                put_entries = tier_rule.get("put") or tier_rule.get("create") or []
                for e in put_entries:
                    if not isinstance(e, dict):
                        continue
                    iname = str(e.get("item") or "")
                    qty = int(e.get("qty") or 0) if isinstance(e.get("qty"), int) else 0
                    roll = int(e.get("roll") or 0)
                    if roll > 0:
                        continue
                    if iname == "coins" and qty < 0 and cost_coins == 0:
                        cost_coins = -qty
                    elif iname == "coins" and qty > 0:
                        launch_coins = max(launch_coins, qty)
                    elif iname == "gold" and qty < 0 and cost_gold == 0:
                        cost_gold = -qty
                    elif qty < 0 and iname not in {"coins", "gold", "exp", "population", "level"}:
                        if self.is_room_resource(iname):
                            consume_resources[iname] = consume_resources.get(iname, 0) + (-qty)
                        elif iname != launch_rocket and iname not in consume_barn_items:
                            consume_barn_items[iname] = -qty

                pick_entries = tier_rule.get("pick") or []
                for e in pick_entries:
                    if not isinstance(e, dict):
                        continue
                    iname = str(e.get("item") or "")
                    qty = int(e.get("qty") or 0) if isinstance(e.get("qty"), int) else 0
                    if qty <= 0 or not iname or int(e.get("roll") or 0) > 0:
                        continue
                    if iname == "coins":
                        if reward_coins == 0:
                            reward_coins = qty
                        continue
                    elif iname == "exp":
                        reward_exp = qty
                    elif iname in CURRENCY_BARN_KEYS:
                        continue
                    elif (
                        self.superclass(iname) == "city_unlocker_object_base"
                        or "_unlock" in iname
                    ):
                        if iname not in unlock_items:
                            unlock_items.append(iname)
                    elif self.is_room_resource(iname):
                        produce_resources[iname] = produce_resources.get(iname, 0) + qty
                    else:
                        produce_barn_items[iname] = produce_barn_items.get(iname, 0) + qty

                sell_entries = tier_rule.get("pick_and_sell") or []
                for e in sell_entries:
                    if (
                        isinstance(e, dict)
                        and e.get("item") == "coins"
                        and isinstance(e.get("qty"), int)
                        and e["qty"] > 0
                    ):
                        pick_and_sell_coins = e["qty"]

                pax_entries = tier_rule.get("pick_passengers") or []
                for e in pax_entries:
                    if (
                        isinstance(e, dict)
                        and e.get("item") == "coins"
                        and isinstance(e.get("qty"), int)
                        and e["qty"] > 0
                    ):
                        pick_passengers_coins = e["qty"]

                cancel_entries = tier_rule.get("cancel") or []
                for e in cancel_entries:
                    if (
                        isinstance(e, dict)
                        and e.get("item") == "coins"
                        and isinstance(e.get("qty"), int)
                        and e["qty"] > 0
                    ):
                        cancel_coins = e["qty"]

        for field_name in ("produce_barn_item", "produce_item", "produce_model"):
            prod_item = str(info.get(field_name) or "").strip()
            if prod_item and prod_item not in produce_barn_items:
                produce_barn_items[prod_item] = 1

        # Determine duration_ms (respecting explicit 0ms on instant bus_transport1/2/10_contract).
        raw_stage = info.get("stage_length")
        if sc == "research_contract_base" and selected_tier < len(tiers_ms):
            duration_ms = max(0, int(tiers_ms[selected_tier]))
        elif raw_stage is not None:
            duration_ms = max(0, int(raw_stage))
        elif selected_tier < len(tiers_ms):
            duration_ms = max(0, int(tiers_ms[selected_tier]))
        elif info.get("time_build_length") is not None:
            duration_ms = max(0, int(info["time_build_length"]))
        else:
            duration_ms = 300000

        return {
            "cost_coins": cost_coins,
            "cost_gold": cost_gold,
            "duration_ms": duration_ms,
            "reward_coins": reward_coins,
            "reward_exp": reward_exp,
            "produce_barn_items": produce_barn_items,
            "consume_barn_items": consume_barn_items,
            "consume_resources": consume_resources,
            "produce_resources": produce_resources,
            "unlock_items": unlock_items,
            "pick_and_sell_coins": pick_and_sell_coins,
            "pick_passengers_coins": pick_passengers_coins,
            "cancel_coins": cancel_coins,
            "transport_contract_type": str(info.get("transport_contract_type") or "").strip(),
            "max_stops": max(0, int(info.get("max_stops") or 0)),
            "resource_capacity": max(0, int(info.get("resource_capacity") or 0)),
            "transport_resources": [str(r) for r in (info.get("transport_resources") or []) if str(r)],
            "contract_transport_type": str(info.get("contract_transport_type") or "").strip(),
            "launch_rocket": launch_rocket,
            "launch_coins": launch_coins,
            "tier_index": selected_tier,
        }

    # ------------------------------------------------------------------
    # Phase C: Bus, Train, Monorail & Regional Transport Specs
    # ------------------------------------------------------------------

    def transport_type_for(self, type_name: str) -> str:
        info = self.get_item(type_name)
        t = str(info.get("transport_type") or "").strip()
        if t:
            return t
        sc = self.superclass(type_name)
        if sc in {"bus_station_terrain_base", "bus_transport_base"}:
            return "bus"
        if sc == "train_transport_base":
            if "gambling" in type_name:
                return "gambling_train"
            if "mining" in type_name:
                return "mining_trains"
            return "train"
        return ""

    def transport_xml_node_for(self, transport_type: str) -> str:
        key = str(transport_type or "").strip()
        return TRANSPORT_XML_NODES.get(key, "buses2")

    def is_transport_vehicle(self, type_name: str) -> bool:
        return self.superclass(type_name) in TRANSPORT_VEHICLE_SUPERCLASSES

    def is_transport_station(self, type_name: str) -> bool:
        return self.superclass(type_name) in TRANSPORT_STATION_SUPERCLASSES

    def is_vehicle_placement(self, vehicle_type: str, station_type: str) -> bool:
        """Distinguish put_object's vehicle slot from a linked map object."""
        return bool(vehicle_type) and (
            self.is_transport_vehicle(vehicle_type) or self.is_transport_station(station_type)
        )

    def default_created_vehicle(self, transport_type: str) -> str:
        return _DEFAULT_CREATED_VEHICLES.get(str(transport_type or "").strip(), "bus_transport1")

    def vehicle_spec(self, vehicle_type: str) -> dict[str, Any]:
        """Return authoritative vehicle timing, costs, rewards, crew & repair specs."""
        info = self.get_item(vehicle_type)
        t_type = self.transport_type_for(vehicle_type) or "bus"
        xml_node = self.transport_xml_node_for(t_type)
        mode = str(info.get("vehicle_mode") or "global").strip() or "global"
        stage_len_ms = max(1000, int(info.get("stage_length") or 7200000))
        repair_len_ms = max(0, int(info.get("repair_length_ms") or stage_len_ms))
        max_route_points = max(1, int(info.get("max_route_points") or 2))
        max_races = max(0, int(info.get("max_races") or 0))
        needs_repair = bool(info.get("needs_repair", max_races > 0))
        crew_slots = max(0, int(info.get("crew_slots") or 0))
        passengers = max(0, int(info.get("bus_passengers") or 0))
        sell_coins = max(0, int(info.get("cost_sell_game") or 0))
        repair_coins = sell_coins  # libaCity.so 0x00d0406c reads bus_info+28 (cost_sell_game)

        send_coins = 0
        send_resources: dict[str, int] = {}
        pick_coins = 0
        pick_population = 0
        pick_exp = 0
        pick_resources: dict[str, int] = {}
        force_gold = 1
        create_coins = max(0, int(info.get("cost_buy_game") or 0))
        create_exp = 0
        create_barn_consume = False
        sell_unlocks: list[str] = []

        raw_rules = info.get("action_rules")
        if isinstance(raw_rules, list) and raw_rules and isinstance(raw_rules[0], dict):
            rule = raw_rules[0]
            for action_key in ("send_bus", f"send_{t_type}"):
                for e in rule.get(action_key) or []:
                    if not isinstance(e, dict) or not isinstance(e.get("qty"), int) or e["qty"] >= 0:
                        continue
                    iname = str(e.get("item") or "")
                    if iname == "coins":
                        send_coins = -e["qty"]
                    elif self.is_room_resource(iname):
                        send_resources[iname] = send_resources.get(iname, 0) + (-e["qty"])
            for e in rule.get("pick") or []:
                if not isinstance(e, dict) or not isinstance(e.get("qty"), int) or e["qty"] <= 0:
                    continue
                iname = str(e.get("item") or "")
                if iname == "coins":
                    pick_coins = e["qty"]
                elif iname == "population":
                    pick_population = e["qty"]
                elif iname == "exp":
                    pick_exp = e["qty"]
                elif self.is_room_resource(iname):
                    pick_resources[iname] = pick_resources.get(iname, 0) + e["qty"]
            for e in rule.get("force") or []:
                if isinstance(e, dict) and e.get("item") == "gold" and isinstance(e.get("qty"), int) and e["qty"] < 0:
                    force_gold = max(1, -e["qty"])
            for action_key in ("create_bus", f"create_{t_type}"):
                for e in rule.get(action_key) or []:
                    if not isinstance(e, dict) or not isinstance(e.get("qty"), int):
                        continue
                    if e.get("item") == "coins" and e["qty"] < 0:
                        create_coins = -e["qty"]
                    elif e.get("item") == "exp" and e["qty"] > 0:
                        create_exp = e["qty"]
                    elif e.get("item") == vehicle_type and e["qty"] < 0:
                        create_barn_consume = True
            for e in rule.get("sell_bus") or []:
                if isinstance(e, dict) and e.get("item") and isinstance(e.get("qty"), int) and e["qty"] > 0:
                    sell_unlocks.append(str(e["item"]))

        required_crew: dict[str, int] = {}
        req_mats = self.required_materials(vehicle_type)
        if req_mats:
            required_crew.update(req_mats)
        else:
            for slot_name in DEFAULT_BUS_CREW_SLOTS[:crew_slots]:
                required_crew[slot_name] = 1

        return {
            "type_name": vehicle_type,
            "type_id": self.type_id_for(vehicle_type) or 0,
            "transport_type": t_type,
            "xml_node": xml_node,
            "vehicle_mode": mode,
            "stage_length_sec": max(1, stage_len_ms // 1000),
            "repair_length_sec": max(0, repair_len_ms // 1000),
            "max_route_points": max_route_points,
            "max_races": max_races,
            "needs_repair": needs_repair,
            "crew_slots": crew_slots,
            "passengers": passengers,
            "send_coins": send_coins,
            "send_resources": send_resources,
            "pick_coins": pick_coins,
            "pick_population": pick_population,
            "pick_exp": pick_exp,
            "pick_resources": pick_resources,
            "force_gold": force_gold,
            "sell_coins": sell_coins,
            "sell_unlocks": sell_unlocks,
            "repair_coins": repair_coins,
            "create_coins": create_coins,
            "create_exp": create_exp,
            "create_barn_consume": create_barn_consume,
            "required_materials": required_crew,
        }

    def instant_contract_create_spec(self, type_name: str) -> dict[str, Any] | None:
        """Return purchase spec when `create` buys an instant vehicle contract into `<barn>`.

        4.07's Buy Bus dialog sends `command=create&klass=bus_transport2_contract&x=0&y=0`
        instead of placing a map object: `action_rules[0]["create"]` specifies currency
        cost (coins/gold), exp gain, and produced barn vehicle (`produce_barn_item`).
        """
        if self.superclass(type_name) not in {"contract_base", "research_contract_base"}:
            return None
        info = self.get_item(type_name)
        produce_barn = str(info.get("produce_barn_item") or "").strip()
        raw_rules = info.get("action_rules")
        create_entries: list[dict[str, Any]] = []
        if isinstance(raw_rules, list) and raw_rules and isinstance(raw_rules[0], dict):
            entries = raw_rules[0].get("create")
            if isinstance(entries, list):
                create_entries = [e for e in entries if isinstance(e, dict)]
        if not produce_barn and not create_entries:
            return None

        coins_cost = max(0, int(info.get("cost_buy_game") or 0))
        gold_cost = max(0, int(info.get("cost_buy_real") or 0))
        exp_gain = max(0, int(info.get("build_exp") or 0))
        barn_items: dict[str, int] = {}
        unlocks: list[str] = []

        for e in create_entries:
            item = str(e.get("item") or "").strip()
            qty = e.get("qty")
            if not item or not isinstance(qty, int):
                continue
            if item == "coins" and qty < 0:
                coins_cost = -qty
            elif item == "gold" and qty < 0:
                gold_cost = -qty
            elif item == "exp" and qty > 0:
                exp_gain = qty
            elif qty > 0:
                if item.endswith("_unlock") or "_unlock" in item:
                    unlocks.append(item)
                else:
                    barn_items[item] = barn_items.get(item, 0) + qty

        if produce_barn and produce_barn not in barn_items:
            barn_items[produce_barn] = 1

        return {
            "type_name": type_name,
            "coins_cost": coins_cost,
            "gold_cost": gold_cost,
            "exp_gain": exp_gain,
            "barn_items": barn_items,
            "unlocks": unlocks,
        }

    # ------------------------------------------------------------------
    # Phase A: Expands, Room Unlocks, Bank SKUs & Gift Material Pools
    # ------------------------------------------------------------------

    def is_expand(self, type_name: str) -> bool:
        return self.superclass(type_name) == "expand_base"

    def expand_spec(self, type_name: str) -> dict[str, Any]:
        info = self.get_item(type_name)
        room_ids = info.get("room_ids")
        room_id = int(room_ids[0]) if isinstance(room_ids, list) and room_ids else 0
        zone = str(info.get("expand_zone") or "size_x").strip() or "size_x"
        size = max(0, int(info.get("expand_size") or 0))
        acts = max(0, int(info.get("expand_acts") or 0))
        invites = max(0, int(info.get("expand_invites") or 0))
        cost_gold = max(0, int(info.get("cost_buy_real") or 0))
        cost_coins = max(0, int(info.get("cost_buy_game") or 0))
        level_req = max(1, int(info.get("level") or 1))
        return {
            "type_name": type_name,
            "room_id": room_id,
            "zone": zone,
            "size": size,
            "acts": acts,
            "invites": invites,
            "cost_gold": cost_gold,
            "cost_coins": cost_coins,
            "level": level_req,
        }

    def zone_coordinate(self, room_id: int, zone: str) -> dict[str, Any] | None:
        zones = self._rooms_coordinates.get(int(room_id))
        if not zones:
            return None
        coord = zones.get(str(zone))
        return dict(coord) if coord is not None else None

    def zone_rect_for_size(self, room_id: int, zone: str, size: int) -> dict[str, int] | None:
        coord = self.zone_coordinate(room_id, zone)
        if coord is None:
            return None
        return compute_zone_rect(coord, size)

    def zone_unlock_rule(self, room_id: int, zone: str) -> dict[str, Any] | None:
        return ROOM_ZONE_UNLOCK_RULES.get((int(room_id), str(zone)))

    def is_zone_extra(self, room_id: int, type_name: str, x: int, y: int) -> bool:
        return (room_id, type_name, x, y) in self._zone_extras

    def zones_unlocked_by_object(
        self, room_id: int, type_name: str
    ) -> list[tuple[str, dict[str, Any]]]:
        return list(self._unlock_zones_by_object.get((int(room_id), str(type_name)), ()))

    def room_for_unlocker(self, type_name: str) -> tuple[int, str] | None:
        return _UNLOCKER_TO_ROOM.get(type_name)

    def resolve_bank_sku(self, product_id: str) -> tuple[int, int]:
        """Resolve a native 4.07 Bank SKU into `(coins_delta, gold_delta)`."""
        sku = str(product_id or "").strip().lower()
        if not sku:
            return 0, 0
        if sku in BANK_SKU_REWARDS:
            return BANK_SKU_REWARDS[sku]
        m_mega = _SKU_MEGA_RE.search(sku)
        if m_mega:
            return 0, max(1, int(m_mega.group(1)))
        m_coins = _SKU_COINS_RE.search(sku)
        if m_coins:
            return max(1000, int(m_coins.group(1))), 0
        return 0, 0

    def coins_for_gold(self, gold_amount: int) -> int:
        g = max(0, int(gold_amount))
        if g <= 0:
            return 0
        if g in GOLD_TO_COINS_TABLE:
            return GOLD_TO_COINS_TABLE[g]
        return g * 10_000

    def is_material(self, type_name: str) -> bool:
        info = self.get_item(type_name)
        dept = str(info.get("shop_department") or "")
        return dept in {"materials", "act_of_expanding", "buildmaterials_certificate", "craft_materials"}

    def is_building_reward(self, type_name: str) -> bool:
        """Return True when `type_name` is a placeable building reward (not currency/material/unlocker/pseudo)."""
        clean = str(type_name or "").strip()
        if not clean or clean in CURRENCY_BARN_KEYS or clean == "auto":
            return False
        if clean.startswith("unlock_") or "_unlock" in clean or clean.endswith("_pseudo"):
            return False
        info = self.get_item(clean)
        if not info:
            return False
        sc = str(info.get("superclass") or "")
        if sc in {
            "city_unlocker_object_base",
            "set_pseudo_item_base",
            "pseudo_object_base",
            "project_token",
            "craft_line_material_base",
        }:
            return False
        if self.is_material(clean) or self.is_room_resource(clean):
            return False
        dept = str(info.get("shop_department") or "")
        return dept not in {"materials", "act_of_expanding", "buildmaterials_certificate", "auto", "craft_materials"}

    def spin_spec(self, type_name_or_id: str | int) -> dict[str, Any] | None:
        """Return authoritative Fortune Set wheel spin cost and weighted roll buckets.

        Parsed from `action_rules[0]["spin"]` exported from `city_items_2_407.bin`
        for all 208 `city_set_base` objects.
        """
        resolved = self.resolve_type_name(type_name_or_id)
        if not resolved:
            return None
        info = self.get_item(resolved)
        raw_rules = info.get("action_rules")
        if not isinstance(raw_rules, list):
            return None
        spin_deltas: list[dict[str, Any]] = []
        for tier in raw_rules:
            if isinstance(tier, dict) and isinstance(tier.get("spin"), list):
                spin_deltas = tier["spin"]
                break
        if not spin_deltas:
            return None
        cost_gold = 0
        cost_coins = 0
        roll_max = 0
        entries: list[dict[str, Any]] = []
        for raw in spin_deltas:
            if not isinstance(raw, dict):
                continue
            iname = str(raw.get("item") or "").strip()
            if not iname:
                continue
            qty = int(raw.get("qty") or 1) if isinstance(raw.get("qty"), int) else 1
            roll = int(raw.get("roll") or 0)
            if roll <= 0:
                if iname == "gold" and qty < 0:
                    cost_gold += -qty
                elif iname == "coins" and qty < 0:
                    cost_coins += -qty
                continue
            roll_max = max(roll_max, roll)
            min_val = int(raw.get("min_value") or 1)
            max_val = int(raw.get("max_value") or roll)
            entries.append(
                {
                    "item": iname,
                    "qty": qty,
                    "min_value": min_val,
                    "max_value": max_val,
                    "roll": roll,
                }
            )
        return {
            "type_name": resolved,
            "type_id": self.type_id_for(resolved),
            "cost_gold": cost_gold,
            "cost_coins": cost_coins,
            "roll_max": roll_max,
            "entries": entries,
        }

    def common_gift_materials(self) -> list[str]:
        """Return valid construction materials & deeds available in the active catalog."""
        valid = [m for m in COMMON_SOLO_GIFT_MATERIALS if m in self.legacy_objects]
        return valid or ["brick", "rope", "steel_girder", "act_of_expanding"]

    def room_seed_objects(self, room_id: int) -> list[dict[str, Any]]:
        return [dict(item) for item in self._room_seeds.get(int(room_id), [])]

    @staticmethod
    def _load_room_seeds(city_options_path: str | Path | None) -> dict[int, list[dict[str, Any]]]:
        seeds: dict[int, list[dict[str, Any]]] = {
            rid: [dict(obj) for obj in items] for rid, items in _BUILTIN_ROOM_SEEDS.items()
        }
        if city_options_path is None:
            return seeds
        path = Path(city_options_path)
        if not path.is_file():
            return seeds
        parsed = CatalogRegistry._parse_city_options_room_maps(path)
        for rid, items in parsed.items():
            if items:
                seeds[rid] = items
        return seeds

    @staticmethod
    def _parse_city_options_room_maps(path: Path) -> dict[int, list[dict[str, Any]]]:
        """Lightweight stdlib parser for `room_1:`, `room_2:`, `room_4:` blocks in city_options.yml."""
        out: dict[int, list[dict[str, Any]]] = {}
        target_headers = {"room_1:": 1, "room_2:": 2, "room_4:": 4, "room_5:": 5}
        cur_room: int | None = None
        in_map = False
        cur_item: dict[str, Any] | None = None
        for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            stripped = raw_line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if not raw_line[0].isspace():
                if cur_room is not None and cur_item is not None:
                    out.setdefault(cur_room, []).append(cur_item)
                    cur_item = None
                cur_room = target_headers.get(stripped.split("#", 1)[0].strip())
                in_map = False
                continue
            if cur_room is None:
                continue
            if stripped == "map:":
                in_map = True
                continue
            if not in_map:
                continue
            if stripped.startswith("- class:"):
                if cur_item is not None:
                    out.setdefault(cur_room, []).append(cur_item)
                val = stripped.split(":", 1)[1].strip().strip('"').strip("'")
                cur_item = {"type_name": val, "x": 0, "y": 0, "rotation": 0, "state": "2"}
            elif cur_item is not None:
                if stripped.startswith("pos:"):
                    nums = re.findall(r"-?\d+", stripped)
                    if len(nums) >= 2:
                        cur_item["x"] = int(nums[0])
                        cur_item["y"] = int(nums[1])
                elif stripped.startswith("rotation:"):
                    nums = re.findall(r"\d+", stripped)
                    if nums:
                        cur_item["rotation"] = int(nums[0])
                elif stripped.startswith("state:"):
                    nums = re.findall(r"\d+", stripped)
                    if nums:
                        cur_item["state"] = nums[0]
        if cur_room is not None and cur_item is not None:
            out.setdefault(cur_room, []).append(cur_item)
        return out

    def is_repeatable_quest(self, quest_id: str | int) -> bool:
        """Return True when `quest_id` defines `restart_after_complete` or `auto_restart`."""
        return str(quest_id).strip() in self._quest_repeatable_ids

    def quest_reward_blocks(
        self, quest_id: str | int, *, expired: bool = False
    ) -> list[dict[str, Any]]:
        """Return ordered native drop/reward blocks for `quest_id`.

        Combines `complete`, `complete_with_expired` (or `complete_on_time`),
        and `complete_goal_*` in section order, preserving `roll`, `enable_by`,
        `unlocker`, `enable_by_quest_tag`, `min_value`/`max_value`, and
        `reset_quantity` metadata per 4.07 `sqc_drop_roll_info` (`0x01981a0c`,
        `0x019851f4`, `0x01985296`).
        """
        sections = self._quest_reward_blocks.get(str(quest_id).strip())
        if not sections:
            return []
        active_sections = ["complete"]
        if expired:
            active_sections.append("complete_with_expired")
        else:
            active_sections.append("complete_on_time")
        for sec_name in sections:
            if sec_name.startswith("complete_goal_"):
                active_sections.append(sec_name)
        out: list[dict[str, Any]] = []
        for sec_name in active_sections:
            for block in sections.get(sec_name) or ():
                out.append(block)
        return out

    def quest_rewards(self, quest_id: str | int) -> dict[str, int]:
        """Return `{item_name: positive_qty}` deterministic rewards for completing `quest_id`."""
        return dict(self._quest_rewards.get(str(quest_id).strip(), {}))

    def quest_reward_spec(
        self, quest_id: str | int, *, expired: bool = False
    ) -> tuple[dict[str, int], dict[str, int]]:
        """Return `(positive_rewards, barn_consumptions)` for unconditional deterministic rewards.

        Combines:
        - `reward.complete` (always)
        - `reward.complete_with_expired` (when `expired=True`) or `reward.complete_on_time` (when `expired=False`)
        - `reward.complete_goal_*` (both positive rewards and negative barn consumptions,
          e.g. Fortune Set completion badges consuming the 6 `*_pseudo` tokens).
        """
        sections = self._quest_reward_specs.get(str(quest_id).strip())
        if not sections:
            return {}, {}
        positives: dict[str, int] = {}
        consumptions: dict[str, int] = {}
        active_sections = ["complete"]
        if expired:
            active_sections.append("complete_with_expired")
        else:
            active_sections.append("complete_on_time")
        for sec_name in sections:
            if sec_name.startswith("complete_goal_"):
                active_sections.append(sec_name)
        for sec_name in active_sections:
            for iname, qty in (sections.get(sec_name) or {}).items():
                if qty > 0:
                    positives[iname] = positives.get(iname, 0) + qty
                elif qty < 0:
                    consumptions[iname] = consumptions.get(iname, 0) + (-qty)
        return positives, consumptions

    @staticmethod
    def _deterministic_reward_specs(
        reward_blocks: dict[str, dict[str, list[dict[str, Any]]]],
    ) -> dict[str, dict[str, dict[str, int]]]:
        """Project unconditional `roll == 0` blocks into flat `{section: {item: qty}}` maps."""
        specs_by_id: dict[str, dict[str, dict[str, int]]] = {}
        for qid, sections in reward_blocks.items():
            flat_sections: dict[str, dict[str, int]] = {}
            for sec_name, blocks in sections.items():
                sec_map: dict[str, int] = {}
                for block in blocks:
                    if int(block.get("roll") or 0) > 0:
                        continue
                    if block.get("enable_by") or block.get("unlocker") or block.get("enable_by_quest_tag"):
                        continue
                    for item_spec in block.get("items") or ():
                        if item_spec.get("enable_by") or item_spec.get("unlocker"):
                            continue
                        qty = int(item_spec.get("min_quantity") or 0)
                        if qty != 0:
                            iname = str(item_spec["item"])
                            sec_map[iname] = sec_map.get(iname, 0) + qty
                if sec_map:
                    flat_sections[sec_name] = sec_map
            if flat_sections:
                specs_by_id[qid] = flat_sections
        return specs_by_id

    @staticmethod
    def _parse_quest_reward_item_props(raw_props: str) -> dict[str, Any]:
        props: dict[str, Any] = {}
        for part in raw_props.split(","):
            if ":" not in part:
                continue
            raw_k, _, raw_v = part.partition(":")
            key = raw_k.strip().strip("'\"")
            val = raw_v.strip().strip("'\"")
            if not key:
                continue
            if key in {
                "min_quantity",
                "max_quantity",
                "quantity",
                "count",
                "min_value",
                "max_value",
                "min_level",
                "max_level",
                "min_respect",
                "max_respect",
            }:
                try:
                    num = int(val)
                except ValueError:
                    continue
                if key in {"quantity", "count"}:
                    props.setdefault("min_quantity", num)
                else:
                    props[key] = num
            elif key == "reset_quantity":
                props["reset_quantity"] = val.lower() in {"true", "1"}
            elif key in {"enable_by", "unlocker"} and val:
                props[key] = val
        return props

    @staticmethod
    def _load_quest_metadata(
        city_quests_path: str | Path | None,
    ) -> tuple[dict[str, dict[str, list[dict[str, Any]]]], frozenset[str]]:
        """Lightweight stdlib parser for `city_quests_407.yml` reward blocks & repeatability.

        Resolves YAML anchors/aliases (`&anchor`, `*anchor`, `<<: *anchor`) used by
        repeatable GSM / Railway / Beltway collection quests, and ignores post-4.07
        versioned reward sections (e.g. `'complete@72074'` > build `22480`).
        """
        if city_quests_path is None:
            return {}, frozenset()
        path = Path(city_quests_path)
        if not path.is_file():
            return {}, frozenset()
        text = path.read_text(encoding="utf-8", errors="replace")

        blocks_by_id: dict[str, dict[str, list[dict[str, Any]]]] = {}
        repeatable_ids: set[str] = set()
        anchor_repeatable: dict[str, bool] = {}
        anchor_rewards: dict[str, dict[str, list[dict[str, Any]]]] = {}
        item_anchors: dict[str, list[dict[str, Any]]] = {}

        header_re = re.compile(r"^([A-Za-z0-9_]+):(?:\s*&([A-Za-z0-9_]+))?")
        merge_re = re.compile(r"^  <<:\s*\*([A-Za-z0-9_]+)", re.MULTILINE)
        id_re = re.compile(r"^  id:\s*(\d+)", re.MULTILINE)
        restart_re = re.compile(r"^  (?:restart_after_complete|auto_restart):\s*(true|false)\b", re.MULTILINE)
        reward_re = re.compile(r"^  reward:\s*\r?\n((?:    .*(?:\r?\n|$))*)", re.MULTILINE)
        item_dict_re = re.compile(r"-\s*([A-Za-z0-9_]+):\s*\{([^}]*)\}")
        item_num_re = re.compile(r"-\s*([A-Za-z0-9_]+):\s*(-?\d+)")

        for block in re.split(r"\n(?=[A-Za-z0-9_]+:(?:\s*&[^\s]+)?\r?\n)", text):
            m_hdr = header_re.match(block)
            if not m_hdr:
                continue
            anchor_name = m_hdr.group(2)

            # Resolve inherited repeatability and reward templates through `<<: *parent`.
            inherited_repeatable = False
            inherited_sections: dict[str, list[dict[str, Any]]] | None = None
            for m_merge in merge_re.finditer(block):
                parent = m_merge.group(1)
                if anchor_repeatable.get(parent):
                    inherited_repeatable = True
                if parent in anchor_rewards:
                    inherited_sections = anchor_rewards[parent]

            is_repeatable = inherited_repeatable
            explicit_flags = [m.group(1).lower() == "true" for m in restart_re.finditer(block)]
            if explicit_flags:
                is_repeatable = any(explicit_flags)

            sections: dict[str, list[dict[str, Any]]] = {}
            section_builds: dict[str, int] = {}
            m_rew = reward_re.search(block)
            if m_rew:
                cur_sec: str | None = None
                cur_block: dict[str, Any] | None = None
                in_items = False
                for line in m_rew.group(1).splitlines():
                    if not line.strip() or line.lstrip().startswith("#"):
                        continue
                    indent = len(line) - len(line.lstrip(" "))
                    stripped = line.strip()
                    if indent == 4 and stripped.endswith(":") and not stripped.startswith("-"):
                        raw_sec = stripped[:-1].strip().strip("'\"")
                        base_sec = raw_sec
                        sec_build = 0
                        if "@" in raw_sec:
                            base_part, _, build_part = raw_sec.partition("@")
                            if build_part.isdigit():
                                sec_build = int(build_part)
                                base_sec = base_part
                            else:
                                cur_sec = None
                                cur_block = None
                                in_items = False
                                continue
                        if sec_build > _LEGACY_CLIENT_BUILD:
                            cur_sec = None
                            cur_block = None
                            in_items = False
                            continue
                        valid_sec = (
                            base_sec in {"complete", "complete_on_time", "complete_with_expired"}
                            or base_sec.startswith("complete_goal_")
                        )
                        if not valid_sec or section_builds.get(base_sec, -1) > sec_build:
                            cur_sec = None
                            cur_block = None
                            in_items = False
                            continue
                        section_builds[base_sec] = sec_build
                        sections[base_sec] = []
                        cur_sec = base_sec
                        cur_block = None
                        in_items = False
                        continue
                    if cur_sec is None:
                        continue
                    if stripped.startswith("- roll:"):
                        raw_roll = stripped.split(":", 1)[1].strip().split("#", 1)[0].strip()
                        try:
                            roll_val = int(raw_roll)
                        except ValueError:
                            roll_val = 0
                        cur_block = {"roll": roll_val, "items": []}
                        sections[cur_sec].append(cur_block)
                        in_items = False
                        continue
                    if stripped.startswith("enable_by_quest_tag:"):
                        if cur_block is not None:
                            val = stripped.split(":", 1)[1].strip().strip("'\"")
                            if val:
                                cur_block["enable_by_quest_tag"] = val
                        in_items = False
                        continue
                    if stripped.startswith("enable_by:"):
                        if cur_block is not None:
                            val = stripped.split(":", 1)[1].strip().strip("'\"")
                            if val:
                                cur_block["enable_by"] = val
                        in_items = False
                        continue
                    if stripped.startswith("unlocker:"):
                        if cur_block is not None:
                            val = stripped.split(":", 1)[1].strip().strip("'\"")
                            if val:
                                cur_block["unlocker"] = val
                        in_items = False
                        continue
                    if stripped.startswith("items:"):
                        if cur_block is None:
                            cur_block = {"roll": 0, "items": []}
                            sections[cur_sec].append(cur_block)
                        rhs = stripped.split(":", 1)[1].strip().split("#", 1)[0].strip()
                        if rhs == "[]":
                            cur_block["items"] = []
                            in_items = False
                        elif rhs.startswith("*"):
                            ref_name = rhs[1:].strip()
                            cur_block["items"] = [dict(it) for it in item_anchors.get(ref_name, ())]
                            in_items = False
                        elif rhs.startswith("&"):
                            anc_name = rhs[1:].strip()
                            items_list: list[dict[str, Any]] = []
                            cur_block["items"] = items_list
                            item_anchors[anc_name] = items_list
                            in_items = True
                        else:
                            cur_block["items"] = []
                            in_items = True
                        continue
                    if not in_items or cur_block is None:
                        continue
                    if not stripped.startswith("- "):
                        in_items = False
                        continue
                    m_dict = item_dict_re.match(stripped)
                    if m_dict:
                        props = CatalogRegistry._parse_quest_reward_item_props(m_dict.group(2))
                        if props:
                            cur_block["items"].append({"item": m_dict.group(1), **props})
                        continue
                    m_num = item_num_re.match(stripped)
                    if m_num:
                        qty = int(m_num.group(2))
                        if qty != 0:
                            cur_block["items"].append({"item": m_num.group(1), "min_quantity": qty})
            elif inherited_sections is not None:
                sections = inherited_sections

            if anchor_name:
                anchor_repeatable[anchor_name] = is_repeatable
                if sections:
                    anchor_rewards[anchor_name] = sections

            m_id = id_re.search(block)
            if not m_id:
                continue
            qid = m_id.group(1)
            if is_repeatable:
                repeatable_ids.add(qid)
            if sections:
                blocks_by_id[qid] = sections

        return blocks_by_id, frozenset(repeatable_ids)

    @staticmethod
    def _load_quest_reward_specs(
        city_quests_path: str | Path | None,
    ) -> dict[str, dict[str, dict[str, int]]]:
        """Parse unconditional deterministic `reward` subsections in `city_quests_407.yml`."""
        blocks_by_id, _ = CatalogRegistry._load_quest_metadata(city_quests_path)
        return CatalogRegistry._deterministic_reward_specs(blocks_by_id)

    @staticmethod
    def _load_quest_rewards(city_quests_path: str | Path | None) -> dict[str, dict[str, int]]:
        specs = CatalogRegistry._load_quest_reward_specs(city_quests_path)
        return {
            qid: {k: v for k, v in sections.get("complete", {}).items() if v > 0}
            for qid, sections in specs.items()
            if any(v > 0 for v in sections.get("complete", {}).values())
        }
