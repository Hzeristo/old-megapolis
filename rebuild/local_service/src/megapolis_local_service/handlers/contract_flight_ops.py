from __future__ import annotations

import json
from typing import Any

from ..catalog import CatalogRegistry
from ..clock import ClockAndTimerEngine
from ..models import (
    CONTRACT_VISITORS_ATTR,
    SOLO_NPC_BY_USER_ID,
    SOLO_NPC_ROSTER,
    CommandContext,
    parse_complex_fill,
    safe_int,
)
from ..repository import CityRepository
from .endgame_ops import (
    flush_pumped_oil_for_contract,
    handle_conveyor_cancel,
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


def _parse_cargo_resources(
    raw_resources: str | None,
    catalog: CatalogRegistry,
) -> tuple[dict[str, int], bool]:
    """Parse 4.07 airport cargo `resources` payload (`<type_id>:<qty>,...`)."""
    text = str(raw_resources or "").strip()
    if not text:
        return {}, False
    sep = ";" if ";" in text else ","
    parsed: dict[str, int] = {}
    for tok in text.split(sep):
        part = tok.strip()
        if not part:
            continue
        if ":" not in part:
            return {}, False
        raw_key, _, raw_qty = part.partition(":")
        key_text = raw_key.strip()
        qty_text = raw_qty.strip()
        if not key_text or not qty_text:
            return {}, False
        try:
            qty = int(qty_text)
        except ValueError:
            return {}, False
        if qty <= 0:
            return {}, False
        res_name = catalog.resolve_type_name(key_text)
        if not res_name:
            return {}, False
        parsed[res_name] = parsed.get(res_name, 0) + qty
    return parsed, bool(parsed)


def _contract_assistance_capacity(
    repo: CityRepository, ctx: CommandContext, spec: dict[str, Any], *, room_id: int | None = None
) -> int:
    target_room = ctx.room_id if room_id is None else room_id
    active = {row["type_name"] for row in repo.list_objects_newest_first(ctx.profile_id, room_id=target_room)}
    by_group: dict[str, int] = {}
    for building, (group, seats) in spec["variants"].items():
        if building in active:
            by_group[group] = max(seats, by_group.get(group, 0))
    return sum(by_group.values())


def _auto_fill_contract_visitors(
    repo: CityRepository, ctx: CommandContext, spec: dict[str, Any], *, room_id: int
) -> tuple[list[str], int]:
    slots = _contract_assistance_capacity(repo, ctx, spec, room_id=room_id)
    if slots <= 0:
        return [], 0
    return [npc["user_id"] for npc in SOLO_NPC_ROSTER[:slots]], slots


def handle_contract_assistance_request(
    repo: CityRepository, catalog: CatalogRegistry, clock: ClockAndTimerEngine,
    ctx: CommandContext, cmd: dict[str, Any],
) -> dict[str, Any]:
    request = cmd.get("name")
    if request not in catalog.contract_assistance_requests:
        return {"status": "acked_passthrough"}
    item_id = str(cmd.get("item_id") or "").strip()
    row = repo.get_object(ctx.profile_id, item_id)
    if row is None or int(row["room_id"]) != ctx.room_id:
        return {"status": "object_not_found", "item_id": item_id}
    row = clock.settle_if_due(ctx.profile_id, row, ctx.cmd_now_ms)
    spec = catalog.contract_assistance.get(row["contract_id"])
    if not spec or request != spec["request"] or row["object_state"] != "3":
        return {"status": "ignored_inactive_contract_request", "item_id": item_id}

    extra = json.loads(row["extra_attrs_json"] or "{}")
    current = extra.get(CONTRACT_VISITORS_ATTR, [])
    invited = [token.strip() for token in str(cmd.get("friend_ids") or "").split(",")]
    eligible = [uid for uid in invited if uid in SOLO_NPC_BY_USER_ID]
    combined = list(dict.fromkeys([*current, *eligible]))
    slots = _contract_assistance_capacity(repo, ctx, spec)
    accepted = combined[:slots]
    if len(accepted) > len(current):
        extra[CONTRACT_VISITORS_ATTR] = accepted
        repo.update_object(ctx.profile_id, item_id, extra_attrs_json=json.dumps(extra, ensure_ascii=False))
    return {
        "status": "contract_assistance_accepted",
        "item_id": item_id,
        "accepted": accepted[len(current):],
        "slots": slots,
    }


_NON_CANCELABLE_CONTRACT_CLASSES = frozenset(
    {
        "coast_hotel",
        "coast_hotel_city_factory_base",
        "coast_hotels_base",
        "invest_fund",
    }
)


def handle_cancel_contract(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`cancel` (`sqc_cancel_command`) — cancel an active contract, flight, or conveyor slot."""
    item_id = str(cmd.get("item_id") or "").strip()
    if not item_id:
        return {"status": "ignored_no_item_id"}
    row = repo.get_object(ctx.profile_id, item_id)
    if row is None or int(row["room_id"]) != ctx.room_id:
        return {"status": "object_not_found", "item_id": item_id}
    row = clock.settle_if_due(ctx.profile_id, row, ctx.cmd_now_ms)

    obj_type = str(row["type_name"])
    if catalog.is_conveyor_factory(obj_type):
        return handle_conveyor_cancel(repo, catalog, clock, ctx, cmd, row=row)
    if (
        catalog.superclass(obj_type) in _NON_CANCELABLE_CONTRACT_CLASSES
        or catalog.resolve_native_class(obj_type) in _NON_CANCELABLE_CONTRACT_CLASSES
    ):
        return {"status": "rejected_non_cancelable", "item_id": item_id, "needs_resync": True}

    cid = str(row["contract_id"] or "").strip()
    if not cid or str(row["object_state"]) != "3":
        return {"status": "rejected_inactive_contract", "item_id": item_id, "needs_resync": True}

    extra = json.loads(row["extra_attrs_json"] or "{}")
    tier_idx = safe_int(extra.get("contract_tier"), -1) if "contract_tier" in extra else None
    spec = catalog.contract_spec(
        cid,
        unlocked_items=repo.list_unlocked_items(ctx.profile_id),
        tier_index=tier_idx if (tier_idx is not None and tier_idx >= 0) else None,
    )
    cancel_coins = max(0, int(spec.get("cancel_coins") or 0))
    refund = cancel_coins if cancel_coins > 0 else max(0, int(spec.get("cost_coins") or 0)) // 2
    if refund > 0:
        repo.add_profile_rewards(ctx.profile_id, coins_delta=refund)
    for key in (
        CONTRACT_VISITORS_ATTR,
        "contract_tier",
        "route",
        "route_stops",
        "route_length",
        "resources",
        "man_hour",
    ):
        extra.pop(key, None)
    repo.update_object(
        ctx.profile_id,
        item_id,
        object_state="2",
        output_fill=None,
        process_end_ms=0,
        contract_id=None,
        extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
    )
    out: dict[str, Any] = {
        "status": "contract_canceled",
        "item_id": item_id,
        "contract_id": cid,
        "refund_coins": refund,
    }
    if promoted := repo.promote_idle_room0_new_airport_plane(ctx.profile_id, item_id):
        out["upgraded_to"] = promoted
        out["field_sync_required"] = True
    return out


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
    if state == "4" and catalog.spaceport_slot(str(row["contract_id"] or "")):
        return {"status": "rejected_uncollected_contract", "item_id": item_id, "needs_resync": True}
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
            "pick_passengers_coins": 0,
            "cancel_coins": 0,
            "transport_contract_type": "",
            "max_stops": 0,
            "resource_capacity": 0,
            "transport_resources": [],
            "contract_transport_type": "",
            "launch_rocket": "",
            "launch_coins": 0,
            "tier_index": 0,
        }
    )
    if catalog.is_spaceport_launching_pad(obj_type) or spec.get("launch_rocket"):
        return handle_spaceport_launch_put(repo, catalog, clock, ctx, row, contract_id, spec)

    transport_mode = str(spec.get("transport_contract_type") or "")
    raw_route = str(cmd.get("route") or "").strip()
    stops = _parse_route_stops(raw_route)
    cargo_items: dict[str, int] = {}
    if transport_mode == "transportation_passengers":
        max_stops = int(spec.get("max_stops") or 0)
        if not stops or (max_stops > 0 and len(stops) > max_stops):
            return {
                "status": "rejected_invalid_route",
                "item_id": item_id,
                "contract_id": contract_id,
                "stops": len(stops),
                "max_stops": max_stops,
                "needs_resync": True,
            }
    elif transport_mode == "transportation_resources":
        cargo_items, cargo_ok = _parse_cargo_resources(cmd.get("resources"), catalog)
        cap = int(spec.get("resource_capacity") or 0)
        allowed_cargo = set(spec.get("transport_resources") or [])
        total_cargo = sum(cargo_items.values())
        if (
            not cargo_ok
            or total_cargo <= 0
            or (cap > 0 and total_cargo > cap)
            or (allowed_cargo and any(r not in allowed_cargo for r in cargo_items))
        ):
            return {
                "status": "rejected_invalid_cargo",
                "item_id": item_id,
                "contract_id": contract_id,
                "total_cargo": total_cargo,
                "resource_capacity": cap,
                "needs_resync": True,
            }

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
    total_consume_resources: dict[str, int] = dict(spec.get("consume_resources") or {})
    for r_name, r_qty in cargo_items.items():
        if r_qty > 0:
            total_consume_resources[r_name] = total_consume_resources.get(r_name, 0) + r_qty
    pump_flush = flush_pumped_oil_for_contract(
        repo, catalog, clock, ctx, obj_type, cmd, total_consume_resources
    )
    for r_name, r_qty in total_consume_resources.items():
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
    for r_name, r_qty in total_consume_resources.items():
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
    extra.pop(CONTRACT_VISITORS_ATTR, None)
    assistance_spec = catalog.contract_assistance.get(contract_id) if contract_id else None
    auto_visitors: list[str] = []
    assistance_slots = 0
    if assistance_spec is not None:
        auto_visitors, assistance_slots = _auto_fill_contract_visitors(
            repo, ctx, assistance_spec, room_id=int(row["room_id"])
        )
        if auto_visitors:
            extra[CONTRACT_VISITORS_ATTR] = auto_visitors
    if transport_mode == "transportation_passengers":
        extra["route"] = raw_route
        extra["route_stops"] = str(len(stops))
        extra["route_length"] = str(len(stops))
        extra.pop("resources", None)
    elif transport_mode == "transportation_resources":
        extra["resources"] = ",".join(f"{r}:{q}" for r, q in sorted(cargo_items.items()))
        extra.pop("route", None)
        extra.pop("route_stops", None)
        extra.pop("route_length", None)
    else:
        extra.pop("route_length", None)
        extra.pop("resources", None)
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
    if cargo_items:
        out["loaded_resources"] = cargo_items
    if pump_flush:
        out["pumped_oil_flushed"] = pump_flush["flushed"]
        out["pump_id"] = pump_flush["pump_id"]
    if consume_barn:
        out["consumed_barn_items"] = consume_barn
        out["barn_sync_required"] = True
    if auto_visitors:
        out["auto_assisted"] = auto_visitors
        out["assistance_slots"] = assistance_slots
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
    assistance = catalog.contract_assistance.get(contract_id)
    if assistance and (row["object_state"] != "4" or int(row["room_id"]) != ctx.room_id):
        return {"status": "rejected_inactive_contract", "item_id": item_id, "needs_resync": True}
    if not contract_id and row["object_state"] == "2" and any(
        name in catalog.contract_assistance for name in catalog.available_contracts(type_name)
    ):
        return {"status": "ignored_idle_contract", "item_id": item_id}

    produced_barn: dict[str, int] = {}
    unlocked_now: list[str] = []
    assistance_coins = 0
    cargo_coins = 0
    if contract_id:
        # The client checks production_slot at pickup, not at contract start.
        # Leave the finished contract intact if the destination is full.
        slot = catalog.spaceport_slot(contract_id)
        if slot and not repo.consume_barn_item(ctx.profile_id, slot, 1, now_sec=ctx.now_sec):
            return {
                "status": "rejected_missing_production_slot", "item_id": item_id,
                "missing_item": slot, "needs_resync": True, "barn_sync_required": True,
            }
        tier_idx = safe_int(extra.get("contract_tier"), -1) if "contract_tier" in extra else None
        unlocked_items = repo.list_unlocked_items(ctx.profile_id)
        spec = catalog.contract_spec(
            contract_id,
            unlocked_items=unlocked_items,
            tier_index=tier_idx if (tier_idx is not None and tier_idx >= 0) else None,
        )
        transport_mode = str(spec.get("transport_contract_type") or "")
        if transport_mode == "transportation_passengers":
            route_len = max(0, safe_int(extra.get("route_length") or extra.get("route_stops"), 0))
            route_stops = route_len
            coins_gain = spec["reward_coins"] + int(spec.get("pick_passengers_coins") or 0) * route_len
            exp_gain = spec["reward_exp"]
        elif transport_mode == "transportation_resources":
            cargo_map = parse_complex_fill(str(extra.get("resources") or ""))
            cargo_coins = sum(
                qty * catalog.resource_pick_cost(catalog.resolve_type_name(res_key))
                for res_key, qty in cargo_map.items()
                if qty > 0
            )
            coins_gain = spec["reward_coins"] + cargo_coins
            exp_gain = spec["reward_exp"]
        else:
            coins_gain = spec["reward_coins"] * route_stops
            if assistance:
                visitor_count = min(
                    len(extra.get(CONTRACT_VISITORS_ATTR, [])), _contract_assistance_capacity(repo, ctx, assistance)
                )
                assistance_coins = visitor_count * assistance["bonus_coins"]
                coins_gain += assistance_coins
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
    extra.pop("route_length", None)
    extra.pop("resources", None)
    extra.pop("man_hour", None)
    extra.pop("contract_tier", None)
    extra.pop(CONTRACT_VISITORS_ATTR, None)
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
    if cargo_coins:
        out["cargo_coins"] = cargo_coins
    if produced_barn:
        out["produced_barn_items"] = produced_barn
        out["barn_sync_required"] = True
    if unlocked_now:
        out["unlocked_items"] = unlocked_now
    if assistance:
        out["assistance_coins"] = assistance_coins
    if promoted := repo.promote_idle_room0_new_airport_plane(ctx.profile_id, item_id):
        out["upgraded_to"] = promoted
        out["field_sync_required"] = True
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
            "send_request": handle_contract_assistance_request,
            "cancel": handle_cancel_contract,
            "put_object": handle_put_object,
            "pick_object": handle_pick_object,
        }
    )
