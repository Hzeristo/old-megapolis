from __future__ import annotations

import json
from typing import Any

from ..catalog import CatalogRegistry
from ..clock import ClockAndTimerEngine
from ..models import CommandContext, safe_int
from ..repository import CityRepository
from .endgame_ops import (
    handle_conveyor_force,
    handle_conveyor_put,
    handle_petroleum_start_pump,
    handle_spaceport_launch_put,
)


def _parse_route_stops(raw_route: str | None) -> list[str]:
    if not raw_route:
        return []
    text = str(raw_route).strip()
    if not text:
        return []
    sep = ";" if ";" in text else ","
    return [tok.strip() for tok in text.split(sep) if tok.strip()]


def handle_put_contract_or_flight(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`put` / `put_contract` — start a factory contract or dispatch an airplane flight."""
    item_id = str(cmd.get("item_id") or "").strip()
    if not item_id:
        return {"status": "ignored_no_item_id"}
    contract_id = catalog.resolve_type_name(
        cmd.get("contract_id") or cmd.get("klass") or cmd.get("type")
    )
    row = repo.get_object(ctx.profile_id, item_id)
    if row is None and item_id.startswith("-"):
        # Defensive fallback when client queues plane/factory `create` + `put`
        # before `<field all="true">` replaces its negative temporary ID.
        rows = repo.list_objects_newest_first(ctx.profile_id)
        for cand in rows:
            if str(cand["object_state"]) == "3" and int(cand["process_end_ms"] or 0) > ctx.cmd_now_ms:
                continue
            avail = catalog.available_contracts(str(cand["type_name"]))
            if contract_id and contract_id in avail:
                row = cand
                item_id = str(cand["object_id"])
                break
    if row is None:
        return {"status": "object_not_found", "item_id": item_id}
    row = clock.settle_if_due(ctx.profile_id, row, ctx.cmd_now_ms)

    obj_type = str(row["type_name"])
    if cmd.get("pump_data") or catalog.is_pumping_station(obj_type):
        return handle_petroleum_start_pump(repo, catalog, clock, ctx, row, cmd)
    if catalog.is_conveyor_factory(obj_type):
        return handle_conveyor_put(repo, catalog, clock, ctx, row, cmd)

    state = str(row["object_state"])
    process_end_ms = int(row["process_end_ms"] or 0)
    if state == "3" and process_end_ms > ctx.cmd_now_ms:
        return {
            "status": "rejected_busy",
            "item_id": item_id,
            "contract_id": row["contract_id"],
            "remaining_ms": process_end_ms - ctx.cmd_now_ms,
            "needs_resync": True,
        }
    unlocked_items = repo.list_unlocked_items(ctx.profile_id)
    spec = (
        catalog.contract_spec(contract_id, unlocked_items=unlocked_items)
        if contract_id
        else {
            "cost_coins": 0,
            "cost_gold": 0,
            "duration_ms": 300000,
            "reward_coins": 0,
            "reward_exp": 1,
            "produce_barn_items": {},
            "consume_barn_items": {},
            "consume_resources": {},
            "produce_resources": {},
            "unlock_items": [],
            "launch_rocket": "",
            "launch_coins": 0,
            "tier_index": 0,
        }
    )
    if catalog.is_spaceport_launching_pad(obj_type) or spec.get("launch_rocket"):
        return handle_spaceport_launch_put(repo, catalog, clock, ctx, row, contract_id, spec)

    # Consume required barn parts (e.g. Spaceport / Research Base assembly factories)
    # and converter `affect_items` (comma-separated barn item names or `name:qty`).
    consume_barn: dict[str, int] = dict(spec.get("consume_barn_items") or {})
    raw_affect = str(cmd.get("affect_items") or "").strip()
    if raw_affect:
        for tok in raw_affect.replace(";", ",").split(","):
            part = tok.strip()
            if not part:
                continue
            if ":" in part:
                k_part, _, q_part = part.partition(":")
                iname = catalog.resolve_type_name(k_part.strip())
                iqty = max(1, safe_int(q_part, 1))
            else:
                iname = catalog.resolve_type_name(part)
                iqty = 1
            if iname:
                consume_barn[iname] = consume_barn.get(iname, 0) + iqty

    for b_item, b_qty in consume_barn.items():
        if b_qty <= 0:
            continue
        barn_row = repo.get_barn_item(ctx.profile_id, b_item)
        if barn_row is None or int(barn_row["quantity"]) < b_qty:
            return {
                "status": "rejected_missing_barn_item",
                "item_id": item_id,
                "contract_id": contract_id,
                "missing_item": b_item,
                "required": b_qty,
                "needs_resync": True,
            }
    for r_name, r_qty in (spec.get("consume_resources") or {}).items():
        if r_qty > 0 and repo.get_resource(ctx.profile_id, r_name) < r_qty:
            return {
                "status": "rejected_not_enough_resource",
                "item_id": item_id,
                "contract_id": contract_id,
                "resource": r_name,
                "required": r_qty,
                "needs_resync": True,
            }
    for b_item, b_qty in consume_barn.items():
        if b_qty > 0:
            repo.consume_barn_item(ctx.profile_id, b_item, b_qty, now_sec=ctx.now_sec)
    for r_name, r_qty in (spec.get("consume_resources") or {}).items():
        if r_qty > 0:
            repo.consume_resource(ctx.profile_id, r_name, r_qty)

    if spec["cost_coins"] or spec["cost_gold"]:
        repo.deduct_currency(
            ctx.profile_id,
            coins=spec["cost_coins"],
            gold=spec["cost_gold"],
            clamp=True,
        )

    extra = json.loads(row["extra_attrs_json"] or "{}")
    raw_route = str(cmd.get("route") or "").strip()
    stops = _parse_route_stops(raw_route)
    if raw_route:
        extra["route"] = raw_route
        extra["route_stops"] = str(len(stops))
    else:
        extra.pop("route", None)
        extra.pop("route_stops", None)
    if cmd.get("man_hour"):
        extra["man_hour"] = str(cmd["man_hour"]).strip()
    extra["contract_tier"] = str(int(spec.get("tier_index") or 0))

    is_plane = catalog.is_plane(str(row["type_name"]))
    duration_ms = int(spec["duration_ms"])
    if duration_ms <= 0:
        new_state = "4"
        new_process_end = 0
    else:
        new_state = "3"
        new_process_end = ctx.cmd_now_ms + duration_ms
    repo.update_object(
        ctx.profile_id,
        item_id,
        object_state=new_state,
        output_fill=None,
        contract_id=contract_id or None,
        process_end_ms=new_process_end,
        extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
    )
    out: dict[str, Any] = {
        "status": "flight_dispatched" if is_plane else "contract_started",
        "item_id": item_id,
        "contract_id": contract_id,
        "duration_ms": duration_ms,
        "route_stops": len(stops) if stops else 1,
        "tier_index": int(spec.get("tier_index") or 0),
    }
    if consume_barn:
        out["consumed_barn_items"] = consume_barn
        out["barn_sync_required"] = True
    return out


def handle_pick_contract_or_flight(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    row: Any,
) -> dict[str, Any]:
    """Collect rewards from a finished factory contract or landed airplane flight."""
    item_id = str(row["object_id"])
    type_name = str(row["type_name"])
    process_end_ms = int(row["process_end_ms"] or 0)
    if process_end_ms > ctx.cmd_now_ms:
        return {
            "status": "rejected_cooldown",
            "item_id": item_id,
            "remaining_ms": process_end_ms - ctx.cmd_now_ms,
            "needs_resync": True,
        }

    contract_id = str(row["contract_id"] or "").strip()
    extra = json.loads(row["extra_attrs_json"] or "{}")
    route_stops = max(1, safe_int(extra.get("route_stops"), 1))

    produced_barn: dict[str, int] = {}
    unlocked_now: list[str] = []
    if contract_id:
        tier_idx = safe_int(extra.get("contract_tier"), -1) if "contract_tier" in extra else None
        unlocked_items = repo.list_unlocked_items(ctx.profile_id)
        spec = catalog.contract_spec(
            contract_id,
            unlocked_items=unlocked_items,
            tier_index=tier_idx if (tier_idx is not None and tier_idx >= 0) else None,
        )
        coins_gain = spec["reward_coins"] * route_stops
        exp_gain = spec["reward_exp"] * route_stops
        for b_item, b_qty in (spec.get("produce_barn_items") or {}).items():
            if b_item and int(b_qty) > 0:
                repo.add_barn_item(ctx.profile_id, str(b_item), int(b_qty), now_sec=ctx.now_sec)
                produced_barn[str(b_item)] = int(b_qty)
        for r_name, r_qty in (spec.get("produce_resources") or {}).items():
            if r_name and int(r_qty) > 0:
                repo.add_resource(ctx.profile_id, str(r_name), int(r_qty))
        for u_item in spec.get("unlock_items") or []:
            if u_item:
                repo.add_unlocked_item(ctx.profile_id, str(u_item))
                unlocked_now.append(str(u_item))
    else:
        info = catalog.get_item(type_name)
        coins_gain = max(0, int(info.get("extra_coins") or 0))
        exp_gain = max(0, int(info.get("exp") or 1))

    repo.add_profile_rewards(ctx.profile_id, coins_delta=coins_gain, exp_delta=exp_gain)

    extra.pop("route", None)
    extra.pop("route_stops", None)
    extra.pop("man_hour", None)
    extra.pop("contract_tier", None)
    repo.update_object(
        ctx.profile_id,
        item_id,
        object_state="2",
        output_fill=None,
        process_end_ms=0,
        contract_id=None,
        extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
    )
    is_plane = catalog.is_plane(type_name)
    out: dict[str, Any] = {
        "status": "flight_picked" if is_plane else "picked_generic",
        "item_id": item_id,
        "contract_id": contract_id or None,
        "coins_gain": coins_gain,
        "exp_gain": exp_gain,
        "route_stops": route_stops,
    }
    if produced_barn:
        out["produced_barn_items"] = produced_barn
        out["barn_sync_required"] = True
    if unlocked_now:
        out["unlocked_items"] = unlocked_now
    return out


def handle_force_contract(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`force_contract` — immediately finish an active factory contract, conveyor slot, or flight."""
    item_id = str(cmd.get("item_id") or "").strip()
    if not item_id:
        return {"status": "ignored_no_item_id"}
    row = repo.get_object(ctx.profile_id, item_id)
    if row is None:
        return {"status": "object_not_found", "item_id": item_id}
    row = clock.settle_if_due(ctx.profile_id, row, ctx.cmd_now_ms)
    if catalog.is_conveyor_factory(str(row["type_name"])):
        return handle_conveyor_force(repo, catalog, clock, ctx, row, cmd)
    gold_cost = max(0, safe_int(cmd.get("gold"), 0))
    if gold_cost:
        repo.deduct_currency(ctx.profile_id, gold=gold_cost, clamp=True)
    repo.update_object(
        ctx.profile_id,
        item_id,
        object_state="4",
        process_end_ms=0,
    )
    return {"status": "contract_forced", "item_id": item_id, "contract_id": row["contract_id"]}


def handle_restore_contract(
    repo: CityRepository,
    _catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`restore_contract` — recover an expired contract/flight back to ready state."""
    item_id = str(cmd.get("item_id") or "").strip()
    if not item_id:
        return {"status": "ignored_no_item_id"}
    row = repo.get_object(ctx.profile_id, item_id)
    if row is None:
        return {"status": "object_not_found", "item_id": item_id}
    repo.update_object(
        ctx.profile_id,
        item_id,
        object_state="4",
        process_end_ms=0,
    )
    return {"status": "contract_restored", "item_id": item_id, "contract_id": row["contract_id"]}


def handle_put_object(
    repo: CityRepository,
    _catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    item_id = str(cmd.get("item_id") or "").strip()
    target_id = str(cmd.get("object_id") or "").strip()
    if not item_id:
        return {"status": "ignored_no_item_id"}
    row = repo.get_object(ctx.profile_id, item_id)
    if row is None:
        return {"status": "object_not_found", "item_id": item_id}
    extra = json.loads(row["extra_attrs_json"] or "{}")
    if target_id:
        extra["linked_object_id"] = target_id
    repo.update_object(
        ctx.profile_id,
        item_id,
        extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
    )
    return {"status": "object_put", "item_id": item_id, "object_id": target_id}


def handle_pick_object(
    repo: CityRepository,
    _catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    item_id = str(cmd.get("item_id") or "").strip()
    if not item_id:
        return {"status": "ignored_no_item_id"}
    row = repo.get_object(ctx.profile_id, item_id)
    if row is None:
        return {"status": "object_not_found", "item_id": item_id}
    extra = json.loads(row["extra_attrs_json"] or "{}")
    extra.pop("linked_object_id", None)
    repo.update_object(
        ctx.profile_id,
        item_id,
        extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
    )
    return {"status": "object_picked", "item_id": item_id}


def register_contract_flight_ops(registry: dict[str, Any]) -> None:
    registry.update(
        {
            "put": handle_put_contract_or_flight,
            "put_contract": handle_put_contract_or_flight,
            "force_contract": handle_force_contract,
            "restore_contract": handle_restore_contract,
            "put_object": handle_put_object,
            "pick_object": handle_pick_object,
        }
    )
