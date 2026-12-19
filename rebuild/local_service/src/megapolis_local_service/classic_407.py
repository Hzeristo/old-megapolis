"""Exact exclusions shared by the static adapter and the 4.07 wire protocol."""

# These 2023–24 buildings reuse buildsite_terrain_base. The client can render
# them but fails their infrastructure check after starting construction locally.
# Keep the paired Mail Distribution Office out even when sent as an auto-create.
# Do not match by substring: leeds_city_market and mining_quarry are unrelated.
POST_407_UNSUPPORTED_SHOP_ITEMS = frozenset({
    "booster_lab",
    "city_market",
    "postal_center",
    "distribution_postal_point",
    "industry_academy",
    "quarry",
})

# Fixed places from unsupported buildings and later coast events.
POST_407_FIXED_PLACES = frozenset({
    "city_market_place",
    "postal_center_place",
    "distribution_postal_point_place",
    "quarry_place",
    "lost_world_yacht_open_place",
    "new_year2023_quay_day",
})

HIDDEN_407_OBJECTS = POST_407_UNSUPPORTED_SHOP_ITEMS | POST_407_FIXED_PLACES

SHIP_RESCUE_DEPARTED = "ship_event_departed"
SHIP_RESCUE_LIGHTHOUSE = "mayak"
# The fixed Room 0 anchor in the original ABBA2 record (keys 42, 65 and 66).
SHIP_RESCUE_LIGHTHOUSE_TILE = (68, 17)

# Reconstruct the pre-2020 plot east of Road Junction. The driveway preserves
# the station-relative offset and meets the highway beside the old airport.
BUS_STATION_RELOCATIONS = (
    (
        (
            "bus_station_place",
            "bus_station_buildsite",
            "bus_station_buildsite_real",
            "bus_station_new_buildsite",
            "bus_station_new_buildsite_real",
            "bus_station_stage1",
            "bus_station_stage2",
            "bus_station_stage3",
            "bus_station_new_stage1",
            "bus_station_new_stage2",
            "bus_station_new_stage3",
        ),
        (-28, 73),
        (30, 73),
    ),
    (("bus_station_road",), (-26, 70), (32, 70)),
)
