from __future__ import annotations

import json
from typing import Any

from .. import mining_railway
from ..catalog import CatalogRegistry
from ..clock import ClockAndTimerEngine
from ..models import (
    CommandContext,
    TRANSPORT_STATE_NEEDS_REPAIR,
    TRANSPORT_STATE_READY,
    TRANSPORT_STATE_REPAIRING,
    TRANSPORT_STATE_WAIT,
    TRANSPORT_STATE_WORK,
    safe_int,
)
from ..repository import CityRepository
from .buildsite_ops import handle_apply_item, handle_buy_all_materials
from .contract_flight_ops import handle_put_object


def _parse_route_tokens(raw_route: str | None) -> list[str]:
    if not raw_route:
        return []
    text = str(raw_route).strip()
    if not text:
        return []
    sep = ";" if ";" in text and "," not in text else ","
    return [tok.strip() for tok in text.split(sep) if tok.strip()]


def _regional_stops(row: Any, xml_node: str) -> set[str]:
    if row["xml_node"] != xml_node:
        return set()
    stops = {stop for stop in json.loads(row["route_json"]) if isinstance(stop, str)}
    return stops if len(stops) >= 2 else set()


def _railway_stops(row: Any) -> set[str]:
    return _regional_stops(row, "train")


def handle_pick_mining_station(
    repo: CityRepository, catalog: CatalogRegistry, clock: ClockAndTimerEngine,
    ctx: CommandContext, row: Any, cmd: dict[str, Any],
) -> dict[str, Any]:
    item_id = str(row["object_id"])
    stock = clock.mining_station_stock(ctx.profile_id, ctx.now_sec).get(item_id)
    if stock is None:
        return {"status": "rejected_station_pick", "item_id": item_id, "needs_resync": True}
    coins, resources = stock
    resource = catalog.get_item(row["type_name"])["mining_resource"]
    storage = mining_railway.MINING_STORAGE
    capacity = mining_railway.storage_capacity(repo, catalog, ctx.profile_id, storage)
    used = mining_railway.storage_used(catalog, repo.list_resources(ctx.profile_id), storage)
    free_space = max(0, capacity - used)
    has_client_amounts = resource in cmd or "coins" in cmd
    req_res = max(0, safe_int(cmd.get(resource), resources))
    req_coins = max(0, safe_int(cmd.get("coins"), coins))

    if resources <= free_space:
        # Normal full pick: award authoritative stock and clear station to (0, 0).
        # Avoid leaving phantom stock behind on small client/server rounding or clock
        # boundary differences, and return a head-only ACK (matching Room 0) so sibling
        # stations are not reloaded into 4.07's 60s `last_pick_time` cooldown.
        gain = resources
        coins_gain = coins
        rem_coins, rem_res = 0, 0
        needs_field_sync = not has_client_amounts
    else:
        if free_space <= 0:
            return {"status": "rejected_empty_station", "item_id": item_id, "needs_resync": True}
        gain = min(free_space, req_res) if has_client_amounts else free_space
        max_coins = coins * gain // resources if resources else coins
        coins_gain = min(max_coins, req_coins) if has_client_amounts else max_coins
        rem_coins = coins - coins_gain
        rem_res = resources - gain
        needs_field_sync = (not has_client_amounts) or gain != req_res or coins_gain != req_coins

    if not (gain or coins_gain):
        return {"status": "rejected_empty_station", "item_id": item_id, "needs_resync": True}
    if gain:
        repo.add_resource(ctx.profile_id, resource, gain)
    if coins_gain:
        repo.add_profile_rewards(ctx.profile_id, coins_delta=coins_gain)
    mining_railway.save_station_stock(repo, ctx.profile_id, row, ctx.now_sec, rem_coins, rem_res)
    outcome: dict[str, Any] = {
        "status": "mining_station_picked",
        "item_id": item_id,
        "coins_gain": coins_gain,
        "resource_gains": {resource: gain},
    }
    if needs_field_sync:
        outcome["field_sync_required"] = True
    return outcome


def _resolve_vehicle(
    repo: CityRepository,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> tuple[str, int, Any | None]:
    """Locate `(station_id, vehicle_id, row)` with fallback for client-local negative temp IDs."""
    station_id = str(cmd.get("item_id") or "").strip()
    raw_vid = str(cmd.get("object_id") or "").strip()
    vid = safe_int(raw_vid, 0)
    if station_id and vid > 0:
        row = repo.get_transport_vehicle(ctx.profile_id, station_id, vid)
        if row is not None:
            return station_id, vid, row
    if station_id and vid < 0:
        rows = repo.list_transport_vehicles_for_station(ctx.profile_id, station_id)
        if rows:
            last = rows[-1]
            return station_id, int(last["vehicle_id"]), last
    return station_id, vid, None


def handle_put_bus_or_object(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`put_object` — place a bus from barn into a bus station, or fall back to generic linked object."""
    station_id = str(cmd.get("item_id") or "").strip()
    raw_klass = str(cmd.get("klass") or cmd.get("type") or "").strip()
    vehicle_type = catalog.resolve_type_name(raw_klass) if raw_klass else ""

    station_row = repo.get_object(ctx.profile_id, station_id) if station_id else None
    station_type = str(station_row["type_name"]) if station_row is not None else ""
    if not catalog.is_vehicle_placement(vehicle_type, station_type):
        return handle_put_object(repo, catalog, clock, ctx, cmd)

    if station_row is None:
        return {"status": "station_not_found", "item_id": station_id}

    spec = catalog.vehicle_spec(vehicle_type)
    if spec["create_barn_consume"] or catalog.superclass(vehicle_type) == "bus_transport_base":
        if not repo.consume_barn_item(ctx.profile_id, vehicle_type, 1, now_sec=ctx.now_sec):
            return {
                "status": "rejected_missing_barn_item",
                "station_id": station_id,
                "type_name": vehicle_type,
                "needs_resync": True,
            }

    requested_vid = safe_int(cmd.get("object_id"), 0)
    vid = repo.insert_transport_vehicle(
        ctx.profile_id,
        spec["xml_node"],
        station_id,
        type_name=vehicle_type,
        item_id=spec["type_id"],
        vehicle_id=requested_vid if requested_vid > 0 else None,
        state=TRANSPORT_STATE_WAIT,
        total_time=spec["stage_length_sec"],
    )
    return {
        "status": "bus_placed",
        "station_id": station_id,
        "vehicle_id": vid,
        "type_name": vehicle_type,
        "xml_node": spec["xml_node"],
        "field_sync_required": True,
    }


def handle_create_bus(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`create_bus` — create a transport vehicle directly at a station (trains / gambling ships / buses)."""
    station_id = str(cmd.get("item_id") or "").strip()
    if not station_id:
        return {"status": "ignored_no_item_id"}
    station_row = repo.get_object(ctx.profile_id, station_id)
    if station_row is None:
        return {"status": "station_not_found", "item_id": station_id}

    raw_klass = str(
        cmd.get("bus_item_id") or cmd.get("klass") or cmd.get("type") or ""
    ).strip()
    if raw_klass:
        vehicle_type = catalog.resolve_type_name(raw_klass)
    elif catalog.is_regional_station(str(station_row["type_name"])):
        vehicle_type = catalog.regional_station_spec(str(station_row["type_name"]))["default_vehicle"]
    else:
        t_type = catalog.transport_type_for(str(station_row["type_name"])) or "train"
        vehicle_type = catalog.default_created_vehicle(t_type)

    spec = catalog.vehicle_spec(vehicle_type)
    spent_coins = 0
    if spec["create_coins"] > 0:
        if int(repo.require_profile(ctx.profile_id)["coins"]) < spec["create_coins"]:
            return {"status": "rejected_not_enough_coins", "station_id": station_id, "needs_resync": True}
        spent_coins, _ = repo.deduct_currency(
            ctx.profile_id, coins=spec["create_coins"]
        )
    elif spec["create_barn_consume"] or catalog.superclass(vehicle_type) == "bus_transport_base":
        if not repo.consume_barn_item(ctx.profile_id, vehicle_type, 1, now_sec=ctx.now_sec):
            return {
                "status": "rejected_missing_barn_item",
                "station_id": station_id,
                "type_name": vehicle_type,
                "needs_resync": True,
            }

    requested_vid = safe_int(cmd.get("object_id"), 0)
    vid = repo.insert_transport_vehicle(
        ctx.profile_id,
        spec["xml_node"],
        station_id,
        type_name=vehicle_type,
        item_id=spec["type_id"],
        vehicle_id=requested_vid if requested_vid > 0 else None,
        state=TRANSPORT_STATE_WAIT,
        total_time=spec["stage_length_sec"],
    )
    if spec["create_exp"]:
        repo.add_profile_rewards(ctx.profile_id, exp_delta=spec["create_exp"])
    return {
        "status": "bus_created",
        "station_id": station_id,
        "vehicle_id": vid,
        "type_name": vehicle_type,
        "xml_node": spec["xml_node"],
        "spent_coins": spent_coins,
        "exp_gain": spec["create_exp"],
        "field_sync_required": True,
    }


def handle_route_bus(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`bus_route` / `route_bus` / `transport_route` — assign route stops to a vehicle."""
    station_id, vid, row = _resolve_vehicle(repo, ctx, cmd)
    if row is None:
        return {
            "status": "vehicle_not_found",
            "station_id": station_id,
            "vehicle_id": vid,
            "needs_resync": True,
        }
    now_sec = ctx.cmd_now_ms // 1000
    row = clock.settle_transport_vehicle_if_due(ctx.profile_id, row, now_sec)
    state = int(row["state"])
    if state in {TRANSPORT_STATE_WORK, TRANSPORT_STATE_REPAIRING}:
        return {
            "status": "rejected_wrong_state",
            "station_id": station_id,
            "vehicle_id": vid,
            "state": state,
            "needs_resync": True,
        }

    spec = catalog.vehicle_spec(str(row["type_name"]))
    tokens = _parse_route_tokens(cmd.get("route"))
    if spec["max_route_points"] > 0 and len(tokens) > spec["max_route_points"]:
        tokens = tokens[: spec["max_route_points"]]

    cmd_name = str(cmd.get("command") or "").strip()
    is_regional = cmd_name in {"transport_route", "regional_route"} or spec["vehicle_mode"] == "regional"
    if is_regional:
        route_payload: list[Any] = tokens
        if row["xml_node"] == "train":
            previous_stops = _railway_stops(row)
            new_stops = set(tokens)
            clock.bank_railway_station_stock(
                ctx.profile_id, previous_stops ^ (new_stops if len(new_stops) >= 2 else set()), ctx.now_sec
            )
        elif row["xml_node"] == mining_railway.MINING_FLEET:
            if spec["vehicle_mode"] != "regional":
                return {"status": "rejected_wrong_vehicle_mode", "needs_resync": True}
            previous_stops = _regional_stops(row, mining_railway.MINING_FLEET)
            new_stops = set(tokens)
            clock.bank_mining_station_stock(
                ctx.profile_id,
                ctx.now_sec,
                previous_stops ^ (new_stops if len(new_stops) >= 2 else set()),
            )
    else:
        route_payload = [{"id": stop, "state": 0, "pay": False} for stop in tokens]

    repo.update_transport_vehicle(
        ctx.profile_id,
        str(row["xml_node"]),
        station_id,
        vid,
        route_json=json.dumps(route_payload, ensure_ascii=False),
    )
    return {
        "status": "route_updated",
        "station_id": station_id,
        "vehicle_id": vid,
        "stops": tokens,
        "xml_node": str(row["xml_node"]),
    }


def handle_send_bus(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`send_bus` — dispatch an idle vehicle on its configured route."""
    station_id, vid, row = _resolve_vehicle(repo, ctx, cmd)
    if row is None:
        return {
            "status": "vehicle_not_found",
            "station_id": station_id,
            "vehicle_id": vid,
            "needs_resync": True,
        }
    now_sec = ctx.cmd_now_ms // 1000
    row = clock.settle_transport_vehicle_if_due(ctx.profile_id, row, now_sec)
    state = int(row["state"])
    if state != TRANSPORT_STATE_WAIT:
        return {
            "status": "rejected_wrong_state",
            "station_id": station_id,
            "vehicle_id": vid,
            "state": state,
            "needs_resync": True,
        }

    spec = catalog.vehicle_spec(str(row["type_name"]))
    if row["xml_node"] == mining_railway.MINING_FLEET:
        return _send_mining_cargo(repo, catalog, ctx, row, spec, str(cmd.get("resources") or ""))
    route = json.loads(row["route_json"] or "[]")
    stops_count = max(1, len(route)) if isinstance(route, list) else 1

    # International trains spend the catalog passenger cost once per trip.
    # The client also uses the base duration at an international station
    # (libaCity.so 0x00cfec50..0x00cfeca6).
    trip_multiplier = stops_count
    if row["xml_node"] == "train":
        station = repo.get_object(ctx.profile_id, station_id)
        if station is not None and catalog.superclass(station["type_name"]) == "train_station_global_terrain_base":
            trip_multiplier = 1

    send_cost = spec["send_coins"] * stops_count
    send_res_reqs = {
        rname: int(rqty) * trip_multiplier
        for rname, rqty in (spec.get("send_resources") or {}).items()
        if rname and int(rqty) > 0
    }
    for rname, need in send_res_reqs.items():
        if repo.get_resource(ctx.profile_id, rname) < need:
            return {
                "status": "rejected_not_enough_resource",
                "station_id": station_id,
                "vehicle_id": vid,
                "resource": rname,
                "required": need,
                "needs_resync": True,
            }
    for rname, need in send_res_reqs.items():
        repo.consume_resource(ctx.profile_id, rname, need)

    spent_coins = 0
    if send_cost > 0:
        spent_coins, _ = repo.deduct_currency(ctx.profile_id, coins=send_cost, clamp=True)

    total_time_sec = max(1, spec["stage_length_sec"] * trip_multiplier)
    new_race = int(row["race"] or 0) + 1
    resources = str(cmd.get("resources") or "").strip()

    repo.update_transport_vehicle(
        ctx.profile_id,
        str(row["xml_node"]),
        station_id,
        vid,
        state=TRANSPORT_STATE_WORK,
        cost=send_cost,
        total_time=total_time_sec,
        process_end_at=now_sec + total_time_sec,
        race=new_race,
        resources=resources,
    )
    return {
        "status": "bus_sent",
        "station_id": station_id,
        "vehicle_id": vid,
        "xml_node": str(row["xml_node"]),
        "total_time_sec": total_time_sec,
        "stops_count": stops_count,
        "spent_coins": spent_coins,
        "race": new_race,
    }


def handle_pick_bus(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`pick_bus` — collect coins & population from a returned vehicle and check wear."""
    station_id, vid, row = _resolve_vehicle(repo, ctx, cmd)
    if row is None:
        return {
            "status": "vehicle_not_found",
            "station_id": station_id,
            "vehicle_id": vid,
            "needs_resync": True,
        }
    now_sec = ctx.cmd_now_ms // 1000
    row = clock.settle_transport_vehicle_if_due(ctx.profile_id, row, now_sec)
    state = int(row["state"])
    proc_end_at = int(row["process_end_at"] or 0)
    if state == TRANSPORT_STATE_WORK and proc_end_at > now_sec:
        return {
            "status": "rejected_cooldown",
            "station_id": station_id,
            "vehicle_id": vid,
            "remaining_sec": proc_end_at - now_sec,
            "needs_resync": True,
        }
    if state not in {TRANSPORT_STATE_READY, TRANSPORT_STATE_WORK}:
        return {
            "status": "rejected_wrong_state",
            "station_id": station_id,
            "vehicle_id": vid,
            "state": state,
            "needs_resync": True,
        }

    spec = catalog.vehicle_spec(str(row["type_name"]))
    if row["xml_node"] == mining_railway.MINING_FLEET:
        return _pick_mining_cargo(repo, catalog, ctx, row, spec)
    route = json.loads(row["route_json"] or "[]")
    stops_count = max(1, len(route)) if isinstance(route, list) else 1

    # Verified from libaCity.so 0x00d02394..0x00d023d8:
    # coins += route_size * pick_coins; pop = min(max_pop, pop + route_size * pick_pop).
    coins_gain = spec["pick_coins"] * stops_count
    pop_gain = spec["pick_population"] * stops_count
    exp_gain = int(spec.get("pick_exp") or 0) * stops_count
    profile = repo.require_profile(ctx.profile_id)
    cur_pop = int(profile["population"])
    max_pop = int(profile["max_population"])
    new_pop = min(max_pop, cur_pop + pop_gain) if pop_gain > 0 else cur_pop
    if coins_gain > 0 or exp_gain > 0 or new_pop != cur_pop:
        repo.add_profile_rewards(
            ctx.profile_id,
            coins_delta=coins_gain,
            exp_delta=exp_gain,
            population_value=new_pop if pop_gain > 0 else None,
        )
    res_gains: dict[str, int] = {}
    for rname, rqty in (spec.get("pick_resources") or {}).items():
        gain = int(rqty) * stops_count
        if rname and gain > 0:
            repo.add_resource(ctx.profile_id, rname, gain)
            res_gains[rname] = gain

    # Verified from libaCity.so 0x00d02356..0x00d02376:
    # if race >= max_races and needs_repair -> state 3 (NEEDS_REPAIR), else state 0 (WAIT).
    race = int(row["race"] or 0)
    if spec["needs_repair"] and spec["max_races"] > 0 and race >= spec["max_races"]:
        next_state = TRANSPORT_STATE_NEEDS_REPAIR
    else:
        next_state = TRANSPORT_STATE_WAIT

    repo.update_transport_vehicle(
        ctx.profile_id,
        str(row["xml_node"]),
        station_id,
        vid,
        state=next_state,
        process_end_at=0,
        resources="",
    )
    return {
        "status": "bus_picked",
        "station_id": station_id,
        "vehicle_id": vid,
        "xml_node": str(row["xml_node"]),
        "coins_gain": coins_gain,
        "exp_gain": exp_gain,
        "population_gain": max(0, new_pop - cur_pop),
        "resource_gains": res_gains,
        "next_state": next_state,
        "race": race,
    }


def _send_mining_cargo(
    repo: CityRepository, catalog: CatalogRegistry, ctx: CommandContext,
    row: Any, spec: dict[str, Any], wire: str,
) -> dict[str, Any]:
    mode = spec["vehicle_mode"]
    station_id = str(row["station_id"])
    station = repo.get_object(ctx.profile_id, station_id)
    if (
        mode not in {"transit", "global"} or station is None or station["room_id"] != 0
        or station["object_state"] != "2"
        or catalog.get_item(station["type_name"]).get("transport_scope") != mode
    ):
        return {"status": "rejected_wrong_cargo_station", "needs_resync": True}
    storage = mining_railway.MINING_STORAGE if mode == "transit" else mining_railway.CENTRAL_STORAGE
    cargo = mining_railway.cargo_manifest(catalog, wire, storage)
    if not cargo or row["resources"]:
        return {"status": "rejected_cargo_manifest", "needs_resync": True}
    allowed = catalog.get_item(station["type_name"]).get("mining_cargo_resources")
    if allowed:
        destinations = (
            {catalog.get_item(name).get("mining_destination") for name in cargo}
            if mode == "transit" else cargo.keys()
        )
        if set(destinations).difference(allowed):
            return {"status": "rejected_cargo_destination", "needs_resync": True}
    # The cargo UI displays the amount encoded by the vehicle's 10411 field.
    capacity = spec["max_races"]
    if sum(cargo.values()) > capacity:
        return {"status": "rejected_cargo_capacity", "capacity": capacity, "needs_resync": True}
    if mode == "transit" and any(not catalog.get_item(name).get("mining_destination") for name in cargo):
        return {"status": "rejected_cargo_destination", "needs_resync": True}
    if mode == "global" and any(not catalog.get_item(name).get("mining_sell_value") for name in cargo):
        return {"status": "rejected_cargo_destination", "needs_resync": True}
    for name, qty in cargo.items():
        if repo.get_resource(ctx.profile_id, name) < qty:
            return {"status": "rejected_not_enough_resource", "resource": name, "required": qty, "needs_resync": True}
    cost = spec["send_coins"] + sum(
        qty * catalog.get_item(name).get("mining_send_cost", 0) for name, qty in cargo.items()
    )
    if int(repo.require_profile(ctx.profile_id)["coins"]) < cost:
        return {"status": "rejected_not_enough_coins", "required": cost, "needs_resync": True}
    repo.deduct_currency(ctx.profile_id, coins=cost)
    for name, qty in cargo.items():
        repo.consume_resource(ctx.profile_id, name, qty)
    duration = spec["stage_length_sec"]
    race = int(row["race"]) + 1
    repo.update_transport_vehicle(
        ctx.profile_id, mining_railway.MINING_FLEET, station_id, int(row["vehicle_id"]),
        state=TRANSPORT_STATE_WORK, cost=cost, total_time=duration,
        process_end_at=ctx.cmd_now_ms // 1000 + duration, race=race, resources=wire, cargo_debited=1,
    )
    return {
        "status": "bus_sent", "station_id": station_id, "vehicle_id": int(row["vehicle_id"]),
        "xml_node": mining_railway.MINING_FLEET, "total_time_sec": duration,
        "spent_coins": cost, "race": race, "field_sync_required": True,
    }


def _pick_mining_cargo(
    repo: CityRepository, catalog: CatalogRegistry, ctx: CommandContext, row: Any, spec: dict[str, Any],
) -> dict[str, Any]:
    mode = spec["vehicle_mode"]
    storage = mining_railway.MINING_STORAGE if mode == "transit" else mining_railway.CENTRAL_STORAGE
    cargo = mining_railway.cargo_manifest(catalog, str(row["resources"]), storage)
    if mode not in {"transit", "global"} or not cargo:
        return {"status": "rejected_cargo_manifest", "needs_resync": True}
    if not row["cargo_debited"] and any(repo.get_resource(ctx.profile_id, name) < qty for name, qty in cargo.items()):
        return {"status": "rejected_unfunded_legacy_cargo", "needs_resync": True}
    destinations: dict[str, int] = {}
    coins = 0
    if mode == "transit":
        for name, qty in cargo.items():
            target = catalog.get_item(name).get("mining_destination")
            if not target or catalog.get_item(target).get("mining_storage") != mining_railway.CENTRAL_STORAGE:
                return {"status": "rejected_cargo_destination", "needs_resync": True}
            destinations[target] = destinations.get(target, 0) + qty
        capacity = mining_railway.storage_capacity(repo, catalog, ctx.profile_id, mining_railway.CENTRAL_STORAGE)
        used = mining_railway.storage_used(catalog, repo.list_resources(ctx.profile_id), mining_railway.CENTRAL_STORAGE)
        if used + sum(cargo.values()) > capacity:
            return {"status": "rejected_cargo_storage_full", "needs_resync": True}
    else:
        for name, qty in cargo.items():
            value = catalog.get_item(name).get("mining_sell_value", 0)
            if value <= 0:
                return {"status": "rejected_cargo_destination", "needs_resync": True}
            coins += qty * value
    if not row["cargo_debited"]:
        for name, qty in cargo.items():
            repo.consume_resource(ctx.profile_id, name, qty)
    for name, qty in destinations.items():
        repo.add_resource(ctx.profile_id, name, qty)
    if coins:
        repo.add_profile_rewards(ctx.profile_id, coins_delta=coins)
    worn = spec["needs_repair"] and 0 < spec["max_races"] <= int(row["race"])
    next_state = TRANSPORT_STATE_NEEDS_REPAIR if worn else TRANSPORT_STATE_WAIT
    repo.update_transport_vehicle(
        ctx.profile_id, mining_railway.MINING_FLEET, str(row["station_id"]), int(row["vehicle_id"]),
        state=next_state, process_end_at=0, resources="", cargo_debited=0,
    )
    return {
        "status": "bus_picked", "station_id": str(row["station_id"]), "vehicle_id": int(row["vehicle_id"]),
        "xml_node": mining_railway.MINING_FLEET, "coins_gain": coins, "resource_gains": destinations,
        "next_state": next_state, "field_sync_required": True,
    }


def handle_force_bus(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`force_bus` — speed up an in-route or repairing vehicle for gold."""
    station_id, vid, row = _resolve_vehicle(repo, ctx, cmd)
    if row is None:
        return {
            "status": "vehicle_not_found",
            "station_id": station_id,
            "vehicle_id": vid,
            "needs_resync": True,
        }
    state = int(row["state"])
    spec = catalog.vehicle_spec(str(row["type_name"]))
    gold_cost = max(0, safe_int(cmd.get("gold"), spec["force_gold"]))
    if row["xml_node"] == mining_railway.MINING_FLEET:
        if state not in {TRANSPORT_STATE_WORK, TRANSPORT_STATE_REPAIRING}:
            return {"status": "rejected_wrong_state", "needs_resync": True}
        end_at = row["process_end_at"] if state == TRANSPORT_STATE_WORK else row["repair_end_at"]
        gold_cost = catalog.force_gold_cost(int(end_at) * 1000 - ctx.cmd_now_ms)
        if int(repo.require_profile(ctx.profile_id)["gold"]) < gold_cost:
            return {"status": "rejected_not_enough_gold", "needs_resync": True}
    if gold_cost > 0:
        repo.deduct_currency(ctx.profile_id, gold=gold_cost, clamp=True)

    if state == TRANSPORT_STATE_WORK:
        next_state = TRANSPORT_STATE_READY
        repo.update_transport_vehicle(
            ctx.profile_id,
            str(row["xml_node"]),
            station_id,
            vid,
            state=next_state,
            process_end_at=0,
        )
    elif state == TRANSPORT_STATE_REPAIRING:
        next_state = TRANSPORT_STATE_WAIT
        repo.update_transport_vehicle(
            ctx.profile_id,
            str(row["xml_node"]),
            station_id,
            vid,
            state=next_state,
            repair_end_at=0,
            race=0,
        )
    else:
        return {
            "status": "rejected_wrong_state",
            "station_id": station_id,
            "vehicle_id": vid,
            "state": state,
            "needs_resync": True,
        }
    return {
        "status": "bus_forced",
        "station_id": station_id,
        "vehicle_id": vid,
        "xml_node": str(row["xml_node"]),
        "next_state": next_state,
        "spent_gold": gold_cost,
        **({"field_sync_required": True} if row["xml_node"] == mining_railway.MINING_FLEET else {}),
    }


def handle_repair_bus(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`repair_bus` — repair a worn vehicle (`state 3 -> 0`, `race = 0`, verified 0x00d040a2)."""
    station_id, vid, row = _resolve_vehicle(repo, ctx, cmd)
    if row is None:
        return {
            "status": "vehicle_not_found",
            "station_id": station_id,
            "vehicle_id": vid,
            "needs_resync": True,
        }
    state = int(row["state"])
    if state != TRANSPORT_STATE_NEEDS_REPAIR:
        return {
            "status": "rejected_wrong_state",
            "station_id": station_id,
            "vehicle_id": vid,
            "state": state,
            "needs_resync": True,
        }
    spec = catalog.vehicle_spec(str(row["type_name"]))
    spent_coins = 0
    if spec["repair_coins"] > 0:
        spent_coins, _ = repo.deduct_currency(
            ctx.profile_id, coins=spec["repair_coins"], clamp=True
        )
    new_repair_count = int(row["repair_count"] or 0) + 1
    repo.update_transport_vehicle(
        ctx.profile_id,
        str(row["xml_node"]),
        station_id,
        vid,
        state=TRANSPORT_STATE_WAIT,
        race=0,
        repair_count=new_repair_count,
        repair_end_at=0,
    )
    return {
        "status": "bus_repaired",
        "station_id": station_id,
        "vehicle_id": vid,
        "xml_node": str(row["xml_node"]),
        "spent_coins": spent_coins,
        "repair_count": new_repair_count,
    }


def handle_sell_bus(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`sell_bus` — sell an idle/ready/worn vehicle and record any sell unlocker."""
    station_id, vid, row = _resolve_vehicle(repo, ctx, cmd)
    if row is None:
        return {
            "status": "vehicle_not_found",
            "station_id": station_id,
            "vehicle_id": vid,
            "needs_resync": True,
        }
    state = int(row["state"])
    if row["xml_node"] == mining_railway.MINING_FLEET and row["resources"]:
        return {"status": "rejected_loaded_vehicle", "needs_resync": True}
    if state in {TRANSPORT_STATE_WORK, TRANSPORT_STATE_REPAIRING}:
        return {
            "status": "rejected_wrong_state",
            "station_id": station_id,
            "vehicle_id": vid,
            "state": state,
            "needs_resync": True,
        }
    spec = catalog.vehicle_spec(str(row["type_name"]))
    clock.bank_railway_station_stock(ctx.profile_id, _railway_stops(row), ctx.now_sec)
    if row["xml_node"] == mining_railway.MINING_FLEET:
        clock.bank_mining_station_stock(
            ctx.profile_id, ctx.now_sec, _regional_stops(row, mining_railway.MINING_FLEET)
        )
    repo.delete_transport_vehicle(ctx.profile_id, str(row["xml_node"]), station_id, vid)
    if spec["sell_coins"] > 0:
        repo.add_profile_rewards(ctx.profile_id, coins_delta=spec["sell_coins"])
    for unlocker in spec["sell_unlocks"]:
        repo.add_unlocked_item(ctx.profile_id, unlocker)
    return {
        "status": "bus_sold",
        "station_id": station_id,
        "vehicle_id": vid,
        "xml_node": str(row["xml_node"]),
        "refund_coins": spec["sell_coins"],
        "unlocked_items": spec["sell_unlocks"],
    }


def _maybe_upgrade_vehicle(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    row: Any,
    materials: dict[str, int],
) -> str | None:
    """Promote an upgradable train/ship vehicle (`produce`) when all stage materials are attached."""
    cur_type = str(row["type_name"])
    next_type = catalog.next_stage(cur_type)
    req = catalog.required_materials(cur_type)
    if not next_type or not req:
        return None
    if all(materials.get(m, 0) >= cnt for m, cnt in req.items()):
        next_spec = catalog.vehicle_spec(next_type)
        clock.bank_railway_station_stock(ctx.profile_id, _railway_stops(row), ctx.now_sec)
        if row["xml_node"] == mining_railway.MINING_FLEET:
            clock.bank_mining_station_stock(
                ctx.profile_id, ctx.now_sec, _regional_stops(row, mining_railway.MINING_FLEET)
            )
        repo.update_transport_vehicle(
            ctx.profile_id,
            str(row["xml_node"]),
            str(row["station_id"]),
            int(row["vehicle_id"]),
            type_name=next_type,
            item_id=next_spec["type_id"],
            total_time=(
                row["total_time"] if row["xml_node"] == mining_railway.MINING_FLEET and row["resources"]
                else next_spec["stage_length_sec"]
            ),
            materials_json="{}",
        )
        return next_type
    return None


def handle_apply_item_dispatch(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`apply_item` — attach crew/materials to a transport vehicle if `object_id` matches, else buildsite."""
    station_id = str(cmd.get("item_id") or "").strip()
    raw_vid = str(cmd.get("object_id") or "").strip()
    if station_id and raw_vid:
        station_id, vid, row = _resolve_vehicle(repo, ctx, cmd)
        if row is not None:
            material = catalog.resolve_type_name(cmd.get("klass") or cmd.get("material"))
            if not material:
                return {"status": "ignored_no_material", "station_id": station_id, "vehicle_id": vid}
            if catalog.is_buildmaterials_certificate(material):
                return {"status": "rejected_certificate_target", "needs_resync": True}
            source = str(cmd.get("source") or "shop").strip().lower()
            spent_coins = 0
            spent_gold = 0
            if source == "barn":
                if not repo.consume_barn_item(ctx.profile_id, material, 1, now_sec=ctx.now_sec):
                    return {
                        "status": "rejected_missing_barn_item",
                        "station_id": station_id,
                        "vehicle_id": vid,
                        "material": material,
                        "needs_resync": True,
                    }
            elif source == "shop":
                mc, mg = catalog.material_cost(material)
                spent_coins, spent_gold = repo.deduct_currency(
                    ctx.profile_id, coins=mc, gold=mg, clamp=True
                )

            spec = catalog.vehicle_spec(str(row["type_name"]))
            required = spec["required_materials"]
            materials = json.loads(row["materials_json"] or "{}")
            if not isinstance(materials, dict):
                materials = {}
            old_qty = int(materials.get(material, 0))
            new_qty = old_qty + 1
            if material in required:
                new_qty = min(required[material], new_qty)
            materials[material] = new_qty
            exp_gain = 0
            if source == "shop" and new_qty > old_qty:
                exp_gain = max(0, int(catalog.get_item(material).get("build_exp") or 0))
                if exp_gain:
                    repo.add_profile_rewards(ctx.profile_id, exp_delta=exp_gain)

            upgraded_to = _maybe_upgrade_vehicle(repo, catalog, clock, ctx, row, materials)
            if not upgraded_to:
                repo.update_transport_vehicle(
                    ctx.profile_id,
                    str(row["xml_node"]),
                    station_id,
                    vid,
                    materials_json=json.dumps(materials, ensure_ascii=False, sort_keys=True),
                )
            return {
                "status": "vehicle_upgraded" if upgraded_to else "vehicle_material_applied",
                "station_id": station_id,
                "vehicle_id": vid,
                "material": material,
                "materials": {} if upgraded_to else materials,
                "upgraded_to": upgraded_to,
                "spent_coins": spent_coins,
                "spent_gold": spent_gold,
                "exp_gain": exp_gain,
            }
    return handle_apply_item(repo, catalog, clock, ctx, cmd)


def handle_buy_all_items_dispatch(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`buy_all_items` — buy missing materials for a vehicle or a buildsite."""
    station_id = str(cmd.get("item_id") or "").strip()
    raw_vid = str(cmd.get("object_id") or "").strip()
    specific = catalog.resolve_type_name(cmd.get("klass"))
    if station_id and raw_vid:
        station_id, vid, row = _resolve_vehicle(repo, ctx, cmd)
        if row is not None:
            vehicle_type = str(row["type_name"])
            spec = catalog.vehicle_spec(vehicle_type)
            required = spec["required_materials"]
            if specific and specific != vehicle_type and specific not in required:
                return {
                    "status": "rejected_stage_mismatch",
                    "station_id": station_id,
                    "vehicle_id": vid,
                    "expected": specific,
                    "type_name": vehicle_type,
                    "needs_resync": True,
                }
            materials = json.loads(row["materials_json"] or "{}")
            if not isinstance(materials, dict):
                materials = {}
            targets = {specific: required[specific]} if specific in required else required
            total_coins = 0
            total_gold = 0
            exp_gain = 0
            for mat, req_cnt in targets.items():
                if not mat:
                    continue
                missing = max(0, int(req_cnt) - int(materials.get(mat, 0)))
                if missing > 0:
                    materials[mat] = int(materials.get(mat, 0)) + missing
                    mc, mg = catalog.material_cost(mat)
                    total_coins += mc * missing
                    total_gold += mg * missing
                    exp_gain += max(0, int(catalog.get_item(mat).get("build_exp") or 0)) * missing
            spent_coins, spent_gold = repo.deduct_currency(
                ctx.profile_id, coins=total_coins, gold=total_gold, clamp=True
            )
            if exp_gain:
                repo.add_profile_rewards(ctx.profile_id, exp_delta=exp_gain)
            upgraded_to = _maybe_upgrade_vehicle(repo, catalog, clock, ctx, row, materials)
            if not upgraded_to:
                repo.update_transport_vehicle(
                    ctx.profile_id,
                    str(row["xml_node"]),
                    station_id,
                    vid,
                    materials_json=json.dumps(materials, ensure_ascii=False, sort_keys=True),
                )
            return {
                "status": "vehicle_upgraded" if upgraded_to else "vehicle_materials_bought",
                "station_id": station_id,
                "vehicle_id": vid,
                "materials": {} if upgraded_to else materials,
                "upgraded_to": upgraded_to,
                "spent_coins": spent_coins,
                "spent_gold": spent_gold,
                "exp_gain": exp_gain,
            }
        if catalog.is_transport_vehicle(specific):
            return {
                "status": "vehicle_not_found",
                "station_id": station_id,
                "vehicle_id": vid,
                "needs_resync": True,
            }
    return handle_buy_all_materials(repo, catalog, clock, ctx, cmd)


def handle_hire_bot(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`hire_bot` (`0x1c6ef2c`, `0x150cc84`) — hire an AI crew member for a transport vehicle
    or a field staff buildsite (e.g. `warehouse_staff_buildsite_new`).
    """
    station_id, vid, row = _resolve_vehicle(repo, ctx, cmd)
    if row is None:
        item_id = str(cmd.get("item_id") or "").strip()
        field_row = repo.get_object(ctx.profile_id, item_id) if item_id else None
        if field_row is not None:
            from .buildsite_ops import _attach_and_maybe_upgrade

            req = catalog.required_materials(str(field_row["type_name"]))
            if req:
                raw_pos = str(cmd.get("position") or "").strip()
                mat = ""
                if raw_pos in req:
                    mat = raw_pos
                elif raw_pos.isdigit():
                    pidx = int(raw_pos)
                    keys = list(req.keys())
                    if 0 <= pidx < len(keys):
                        mat = keys[pidx]
                    else:
                        resolved = catalog.resolve_type_name(raw_pos)
                        if resolved in req:
                            mat = resolved
                elif raw_pos:
                    resolved = catalog.resolve_type_name(raw_pos)
                    if resolved in req:
                        mat = resolved
                if not mat:
                    mat = next(iter(req.keys()))
                mc, mg = catalog.material_cost(mat)
                gold_cost = max(0, safe_int(cmd.get("gold"), mg or 1))
                spent_coins, spent_gold = repo.deduct_currency(
                    ctx.profile_id, coins=mc, gold=gold_cost, clamp=True
                )
                attached, all_ready, upgraded = _attach_and_maybe_upgrade(
                    repo, catalog, clock, ctx, field_row, {mat: 1}
                )
                out: dict[str, Any] = {
                    "status": "upgraded"
                    if upgraded and upgraded.get("status") == "upgraded"
                    else "bot_hired",
                    "item_id": item_id,
                    "position": mat,
                    "attached": attached,
                    "ready_to_upgrade": all_ready,
                    "spent_coins": spent_coins,
                    "spent_gold": spent_gold,
                }
                if upgraded:
                    out["upgrade"] = upgraded
                    if upgraded.get("field_sync_required"):
                        out["field_sync_required"] = True
                return out
        return {
            "status": "vehicle_not_found",
            "station_id": station_id,
            "vehicle_id": vid,
            "needs_resync": True,
        }
    spec = catalog.vehicle_spec(str(row["type_name"]))
    req_slots = list(spec["required_materials"].keys())
    raw_pos = str(cmd.get("position") or "").strip()
    slot_key = raw_pos
    if raw_pos.isdigit():
        pidx = int(raw_pos)
        if 0 <= pidx < len(req_slots):
            slot_key = req_slots[pidx]
    if not slot_key:
        slot_key = req_slots[0] if req_slots else "driver"

    gold_cost = max(0, safe_int(cmd.get("gold"), 1))
    spent_gold = 0
    if gold_cost > 0:
        _, spent_gold = repo.deduct_currency(ctx.profile_id, gold=gold_cost, clamp=True)

    materials = json.loads(row["materials_json"] or "{}")
    if not isinstance(materials, dict):
        materials = {}
    materials[slot_key] = max(1, int(spec["required_materials"].get(slot_key, 1)))
    repo.update_transport_vehicle(
        ctx.profile_id,
        str(row["xml_node"]),
        station_id,
        vid,
        materials_json=json.dumps(materials, ensure_ascii=False, sort_keys=True),
    )
    return {
        "status": "bot_hired",
        "station_id": station_id,
        "vehicle_id": vid,
        "position": slot_key,
        "materials": materials,
        "spent_gold": spent_gold,
    }


def register_transport_ops(registry: dict[str, Any]) -> None:
    registry.update(
        {
            "put_object": handle_put_bus_or_object,
            "create_bus": handle_create_bus,
            "bus_route": handle_route_bus,
            "route_bus": handle_route_bus,
            "transport_route": handle_route_bus,
            "regional_route": handle_route_bus,
            "send_bus": handle_send_bus,
            "pick_bus": handle_pick_bus,
            "force_bus": handle_force_bus,
            "repair_bus": handle_repair_bus,
            "sell_bus": handle_sell_bus,
            "hire_bot": handle_hire_bot,
            "apply_item": handle_apply_item_dispatch,
            "buy_all_items": handle_buy_all_items_dispatch,
        }
    )
