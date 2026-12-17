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

# The lab and academy are freely placed. Only these four have fixed origins.
POST_407_FIXED_PLACES = frozenset({
    "city_market_place",
    "postal_center_place",
    "distribution_postal_point_place",
    "quarry_place",
})

HIDDEN_407_OBJECTS = POST_407_UNSUPPORTED_SHOP_ITEMS | POST_407_FIXED_PLACES
