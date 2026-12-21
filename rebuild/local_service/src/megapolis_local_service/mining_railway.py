from __future__ import annotations

import json
from collections import Counter
from typing import TYPE_CHECKING, Any

from .models import safe_int

if TYPE_CHECKING:
    from .catalog import CatalogRegistry
    from .repository import CityRepository


MINING_FLEET = "mining_trains"
MINING_STORAGE = "mining_resource_capacity"
CENTRAL_STORAGE = "transported_resource_capacity"
PETROLEUM_STORAGE = "petroleum_capacity"
DRILL_OIL_STORAGE = "drill_oil_capacity"
STORAGE_ROOMS = {
    MINING_STORAGE: 1,
    CENTRAL_STORAGE: 0,
    PETROLEUM_STORAGE: 0,
    DRILL_OIL_STORAGE: 0,
}


def storage_capacity(
    repo: CityRepository, catalog: CatalogRegistry, profile_id: str, storage: str,
) -> int:
    capacity = 0
    for row in repo.list_objects_newest_first(profile_id, room_id=STORAGE_ROOMS[storage]):
        if row["object_state"] != "2":
            continue
        info = catalog.get_item(row["type_name"])
        rules = info.get("action_rules") or [{}]
        capacity += next(
            (max(0, entry.get("qty", 0)) for action in ("on_replace", "create")
             for entry in rules[0].get(action, ()) if entry["item"] == storage),
            0,
        )
    return capacity


def storage_used(catalog: CatalogRegistry, balances: dict[str, int], storage: str) -> int:
    return sum(
        amount for name, amount in balances.items()
        if catalog.get_item(name).get("mining_storage") == storage
    )


def cargo_manifest(catalog: CatalogRegistry, wire: str, storage: str) -> dict[str, int]:
    cargo: Counter[str] = Counter()
    for token in wire.split(","):
        raw_id, _, qty = token.partition(":")
        name = catalog.resolve_type_name(raw_id)
        count = safe_int(qty, 0)
        if not raw_id.isascii() or not raw_id.isdecimal() or count <= 0:
            return {}
        if catalog.get_item(name).get("mining_storage") != storage:
            return {}
        cargo[name] += count
    return dict(cargo)


def station_stock(
    repo: CityRepository, catalog: CatalogRegistry, profile_id: str, rows: list[Any], now_sec: int,
) -> dict[str, tuple[int, int]]:
    finished = [row for row in rows if row["object_state"] == "2"]
    stations = [
        (info["railway_station_tag"], row, info)
        for row in finished
        if (info := catalog.get_item(row["type_name"])).get("mining_resource")
        and info.get("railway_station_tag")
    ]
    centers = {
        str(row["object_id"]) for row in finished
        if catalog.get_item(row["type_name"]).get("railway_station_tag") == "mining_logistics_center"
    }
    modifiers = [
        info for row in finished
        if (info := catalog.get_item(row["type_name"])).get("mining_tags")
    ]
    rates: dict[str, Counter[str]] = {tag: Counter() for tag, _, _ in stations}
    for vehicle in repo.list_regional_trains_with_routes(profile_id, xml_node=MINING_FLEET):
        if str(vehicle["station_id"]) not in centers:
            continue
        info = catalog.get_item(vehicle["type_name"])
        stops = set(token for token in json.loads(vehicle["route_json"]) if isinstance(token, str))
        if info.get("vehicle_mode") != "regional" or len(stops) < 2:
            continue
        for tag in stops & rates.keys():
            rates[tag].update(info.get("mining_rates", {}))

    stock: dict[str, tuple[int, int]] = {}
    for tag, row, info in stations:
        extra = json.loads(row["extra_attrs_json"] or "{}")
        elapsed = max(0, now_sec - safe_int(extra.get("last_pick_time"), now_sec))
        bonus_tags = info.get("mining_bonus_tags", {})
        values: list[int] = []
        for resource, attr in (("coins", "coins_left"), (info["mining_resource"], "resource_left")):
            limits = info["mining_limits"].get(resource, {})
            cap = int(limits.get("limit", 0))
            rate_cap = limits.get("productivity_limit", 0)
            rate_tags = set(bonus_tags.get("productivity_limit", ()))
            for bonus in modifiers:
                config = bonus["mining_limits"].get(resource, {})
                tags = set(bonus["mining_tags"])
                if tags.intersection(bonus_tags.get("limit", ())):
                    cap += int(config.get("limit", 0))
                if tags & rate_tags:
                    rate_cap += config.get("productivity_limit", 0)
            rate = rates[tag][resource]
            if rate_tags or rate_cap:
                rate = min(rate, rate_cap)
            # Match 4.07 client (`0x016119f8` / `0x01611b34`): integer `floorf(elapsed * rate)`
            # without hidden fractional carry-over that XML never conveys to the client.
            existing = max(0, safe_int(extra.get(attr), 0))
            values.append(max(existing, min(cap, existing + int(elapsed * rate))))
        stock[str(row["object_id"])] = (values[0], values[1])
    return stock


def save_station_stock(
    repo: CityRepository, profile_id: str, row: Any, now_sec: int, coins: int, resources: int,
) -> None:
    extra = json.loads(row["extra_attrs_json"] or "{}")
    extra.pop("mining_fraction", None)
    extra.update(
        last_pick_time=str(max(now_sec, safe_int(extra.get("last_pick_time"), 0))),
        coins_left=str(max(0, int(coins))),
        resource_left=str(max(0, int(resources))),
    )
    repo.update_object(profile_id, str(row["object_id"]), extra_attrs_json=json.dumps(extra))
