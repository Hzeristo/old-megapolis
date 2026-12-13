from __future__ import annotations

import json
from pathlib import Path
from typing import Any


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
    ):
        self.v1_catalog: dict[str, Any] = self._load_v1_catalog(v1_catalog_path)
        self.legacy_objects: dict[str, dict[str, Any]] = self._load_legacy_catalog(legacy_catalog_path)
        self._by_type_id: dict[int, str] = {}
        for type_name, entry in self.legacy_objects.items():
            tid = entry.get("type_id")
            if isinstance(tid, int) and tid > 0:
                self._by_type_id.setdefault(tid, type_name)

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
