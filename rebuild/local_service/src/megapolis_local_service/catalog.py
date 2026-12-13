from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .models import BANK_SKU_REWARDS, COMMON_SOLO_GIFT_MATERIALS, GOLD_TO_COINS_TABLE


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
        "factory_with_queue_base",
    }
)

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


class CatalogRegistry:
    """Read-only lookup over both v1 JSON catalog and 4.07 abba2 static catalog."""

    def __init__(
        self,
        v1_catalog_path: str | Path | None = None,
        legacy_catalog_path: str | Path | None = None,
        city_options_path: str | Path | None = None,
    ):
        self.v1_catalog: dict[str, Any] = self._load_v1_catalog(v1_catalog_path)
        self.legacy_objects: dict[str, dict[str, Any]] = self._load_legacy_catalog(legacy_catalog_path)
        self._by_type_id: dict[int, str] = {}
        for type_name, entry in self.legacy_objects.items():
            tid = entry.get("type_id")
            if isinstance(tid, int) and tid > 0:
                self._by_type_id.setdefault(tid, type_name)
        self._room_seeds: dict[int, list[dict[str, Any]]] = self._load_room_seeds(city_options_path)

    @staticmethod
    def _load_v1_catalog(catalog_path: str | Path | None) -> dict[str, Any]:
        if catalog_path is None:
            catalog_path = Path(__file__).resolve().parents[2] / "content" / "catalog.json"
        path = Path(catalog_path)
        if not path.exists():
            return {"objects": {}}
        return json.loads(path.read_text(encoding="utf-8"))

    @staticmethod
    def _load_legacy_catalog(legacy_catalog_path: str | Path | None) -> dict[str, dict[str, Any]]:
        merged = {k: dict(v) for k, v in BUILTIN_LEGACY_CATALOG.items()}
        if legacy_catalog_path is not None:
            path = Path(legacy_catalog_path)
            if path.is_file():
                data = json.loads(path.read_text(encoding="utf-8"))
                objs = data.get("objects", data) if isinstance(data, dict) else {}
                if isinstance(objs, dict):
                    merged.update(objs)
        return merged

    def get_item(self, type_name: str) -> dict[str, Any]:
        return self.legacy_objects.get(type_name) or {}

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

    def is_house(self, type_name: str) -> bool:
        return self.superclass(type_name) == "house_base" or type_name in {"log_hut", "bungalow_new"}

    def is_leisure(self, type_name: str) -> bool:
        return self.superclass(type_name) == "leisure_base"

    def is_contract_factory(self, type_name: str) -> bool:
        sc = self.superclass(type_name)
        if sc in CONTRACT_FACTORY_SUPERCLASSES:
            return True
        return bool(self.available_contracts(type_name))

    def is_plane(self, type_name: str) -> bool:
        return self.superclass(type_name) in PLANE_SUPERCLASSES

    def required_materials(self, type_name: str) -> dict[str, int]:
        raw = self.get_item(type_name).get("materials")
        if not isinstance(raw, dict):
            return {}
        return {str(k): int(v) for k, v in raw.items() if str(k) and int(v) > 0}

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

    def contract_spec(self, contract_name: str) -> dict[str, int]:
        """Return authoritative contract/flight cost, duration, and payout.

        Verified from `city_items_2_407.bin` (`fresh_vegetables`, `air_walk1`,
        `airport_charter`, `monorail_maintenance`):
        - key 17 (`cost_buy_game`) = contract start cost in coins
        - key 86 (`stage_length`)  = duration in ms
        - key 24 (`cost_sell_game`) = payout in coins on pick
        - key 31 (`build_exp`)      = payout in exp on pick
        """
        info = self.get_item(contract_name)
        cost_coins = max(0, int(info.get("cost_buy_game") or 0))
        cost_gold = max(0, int(info.get("cost_buy_real") or 0))
        duration_ms = max(1000, int(info.get("stage_length") or info.get("time_build_length") or 300000))
        reward_coins = max(0, int(info.get("cost_sell_game") or info.get("extra_coins") or 0))
        reward_exp = max(0, int(info.get("build_exp") or info.get("exp") or 1))
        return {
            "cost_coins": cost_coins,
            "cost_gold": cost_gold,
            "duration_ms": duration_ms,
            "reward_coins": reward_coins,
            "reward_exp": reward_exp,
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
        return dept in {"materials", "act_of_expanding", "buildmaterials_certificate"}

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
