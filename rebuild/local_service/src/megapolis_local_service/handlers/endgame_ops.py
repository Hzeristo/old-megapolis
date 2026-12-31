from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Callable

from .. import mining_railway
from ..catalog import CatalogRegistry
from ..clock import ClockAndTimerEngine
from ..models import (
    CONVEYOR_STATE_NEW,
    CONVEYOR_STATE_READY,
    CONVEYOR_STATE_WORK,
    CURRENCY_BARN_KEYS,
    CommandContext,
    MILITARY_ORDER_COOLDOWN_SEC,
    MILITARY_ORDER_SLOTS,
    format_conveyor_queue,
    parse_conveyor_queue,
    safe_int,
    sqc_roll_in_range,
)
from ..repository import CityRepository


# ----------------------------------------------------------------------
# 1. Military Production Conveyors (`factory_with_queue_base`)
# ----------------------------------------------------------------------


def _conveyor_state_from_queue(queue: list[tuple[int, int]]) -> str:
    if any(st == CONVEYOR_STATE_WORK for _, st in queue):
        return "3"
    if any(st == CONVEYOR_STATE_READY for _, st in queue):
        return "4"
    return "2"


def handle_conveyor_put(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    row: Any,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """Queue a contract onto a `factory_with_queue_base` military conveyor."""
    item_id = str(row["object_id"])
    type_name = str(row["type_name"])
    contract_id = catalog.resolve_type_name(
        cmd.get("klass") or cmd.get("contract_id") or cmd.get("type")
    )
    if not contract_id:
        return {"status": "ignored_no_contract", "item_id": item_id}
    contract_tid = catalog.type_id_for(contract_id)
    if not contract_tid:
        return {"status": "unknown_contract", "item_id": item_id, "contract_id": contract_id}

    conv_spec = catalog.conveyor_spec(type_name)
    extra = json.loads(row["extra_attrs_json"] or "{}")
    queue = parse_conveyor_queue(extra.get("queue"))
    if len(queue) >= conv_spec["queue_length"]:
        return {
            "status": "rejected_queue_full",
            "item_id": item_id,
            "queue_length": conv_spec["queue_length"],
            "needs_resync": True,
        }

    spec = catalog.contract_spec(contract_id)
    if spec["cost_coins"] or spec["cost_gold"]:
        repo.deduct_currency(
            ctx.profile_id,
            coins=spec["cost_coins"],
            gold=spec["cost_gold"],
            clamp=True,
        )

    has_working = any(st == CONVEYOR_STATE_WORK for _, st in queue)
    duration_ms = max(1000, int(spec["duration_ms"]))
    if has_working:
        queue.append((contract_tid, CONVEYOR_STATE_NEW))
        new_end_ms = int(row["process_end_ms"] or 0)
    else:
        queue.append((contract_tid, CONVEYOR_STATE_WORK))
        new_end_ms = ctx.cmd_now_ms + duration_ms

    extra["queue"] = format_conveyor_queue(queue)
    repo.update_object(
        ctx.profile_id,
        item_id,
        object_state=_conveyor_state_from_queue(queue),
        process_end_ms=new_end_ms,
        extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
    )
    return {
        "status": "conveyor_queued",
        "item_id": item_id,
        "contract_id": contract_id,
        "queue_size": len(queue),
        "duration_ms": duration_ms,
    }


def _resolve_conveyor_index(
    queue: list[tuple[int, int]], raw_index: Any, *, require_state: int | None = None
) -> int:
    if raw_index is not None and str(raw_index).strip() != "":
        idx = safe_int(raw_index, -1)
        if 0 <= idx < len(queue):
            if require_state is None or queue[idx][1] == require_state:
                return idx
            return -1
        return -1
    for i, (_tid, st) in enumerate(queue):
        if require_state is None or st == require_state:
            return i
    return -1


def handle_conveyor_pick(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    row: Any,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """Collect a finished (`READY=3`) military contract from a conveyor queue into `<barn>`."""
    item_id = str(row["object_id"])
    extra = json.loads(row["extra_attrs_json"] or "{}")
    queue = parse_conveyor_queue(extra.get("queue"))
    idx = _resolve_conveyor_index(queue, cmd.get("index"), require_state=CONVEYOR_STATE_READY)
    if idx < 0:
        return {
            "status": "rejected_not_ready",
            "item_id": item_id,
            "needs_resync": True,
        }

    tid, _st = queue.pop(idx)
    cname = catalog.resolve_type_name(tid)
    spec = catalog.contract_spec(cname)

    produced_barn: dict[str, int] = {}
    for b_item, b_qty in (spec.get("produce_barn_items") or {}).items():
        if b_item and int(b_qty) > 0:
            repo.add_barn_item(ctx.profile_id, str(b_item), int(b_qty), now_sec=ctx.now_sec)
            produced_barn[str(b_item)] = int(b_qty)
    produced_res: dict[str, int] = {}
    for r_name, r_qty in (spec.get("produce_resources") or {}).items():
        if r_name and int(r_qty) > 0:
            repo.add_resource(ctx.profile_id, str(r_name), int(r_qty))
            produced_res[str(r_name)] = int(r_qty)

    coins_gain = int(spec.get("reward_coins") or 0)
    exp_gain = int(spec.get("reward_exp") or 0)
    if coins_gain or exp_gain:
        repo.add_profile_rewards(ctx.profile_id, coins_delta=coins_gain, exp_delta=exp_gain)

    if queue:
        extra["queue"] = format_conveyor_queue(queue)
    else:
        extra.pop("queue", None)
    new_state = _conveyor_state_from_queue(queue)
    new_end_ms = int(row["process_end_ms"] or 0) if new_state == "3" else 0
    repo.update_object(
        ctx.profile_id,
        item_id,
        object_state=new_state,
        process_end_ms=new_end_ms,
        extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
    )
    return {
        "status": "conveyor_picked",
        "item_id": item_id,
        "contract_id": cname,
        "produced_barn_items": produced_barn,
        "produced_resources": produced_res,
        "coins_gain": coins_gain,
        "exp_gain": exp_gain,
        "barn_sync_required": bool(produced_barn),
    }


def handle_pick_and_sell(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`pick_and_sell` (`military_pick_and_sell_cmd.lua`) — collect and sell a ready conveyor slot."""
    item_id = str(cmd.get("item_id") or "").strip()
    if not item_id:
        return {"status": "ignored_no_item_id"}
    row = repo.get_object(ctx.profile_id, item_id)
    if row is None:
        return {"status": "object_not_found", "item_id": item_id}
    row = clock.settle_if_due(ctx.profile_id, row, ctx.cmd_now_ms)

    extra = json.loads(row["extra_attrs_json"] or "{}")
    queue = parse_conveyor_queue(extra.get("queue"))
    idx = _resolve_conveyor_index(queue, cmd.get("index"), require_state=CONVEYOR_STATE_READY)
    if idx < 0:
        return {"status": "rejected_not_ready", "item_id": item_id, "needs_resync": True}

    tid, _st = queue.pop(idx)
    cname = catalog.resolve_type_name(tid)
    spec = catalog.contract_spec(cname)
    sell_coins = int(spec.get("pick_and_sell_coins") or spec.get("reward_coins") or spec.get("cost_coins") or 0)
    if sell_coins > 0:
        repo.add_profile_rewards(ctx.profile_id, coins_delta=sell_coins)

    if queue:
        extra["queue"] = format_conveyor_queue(queue)
    else:
        extra.pop("queue", None)
    new_state = _conveyor_state_from_queue(queue)
    new_end_ms = int(row["process_end_ms"] or 0) if new_state == "3" else 0
    repo.update_object(
        ctx.profile_id,
        item_id,
        object_state=new_state,
        process_end_ms=new_end_ms,
        extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
    )
    return {
        "status": "conveyor_picked_and_sold",
        "item_id": item_id,
        "contract_id": cname,
        "coins_gain": sell_coins,
    }


def handle_conveyor_cancel(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
    *,
    row: Any | None = None,
) -> dict[str, Any]:
    """`cancel` (`sqc_cancel_command`) — cancel a queued (`NEW=1`) conveyor contract for 50% refund."""
    item_id = str(cmd.get("item_id") or "").strip()
    if not item_id:
        return {"status": "ignored_no_item_id"}
    if row is None:
        row = repo.get_object(ctx.profile_id, item_id)
        if row is None:
            return {"status": "object_not_found", "item_id": item_id}
        row = clock.settle_if_due(ctx.profile_id, row, ctx.cmd_now_ms)

    extra = json.loads(row["extra_attrs_json"] or "{}")
    queue = parse_conveyor_queue(extra.get("queue"))
    if not queue:
        return {"status": "rejected_empty_queue", "item_id": item_id, "needs_resync": True}

    raw_index = cmd.get("index")
    if raw_index is not None and str(raw_index).strip() != "":
        idx = safe_int(raw_index, -1)
        if not (0 <= idx < len(queue)):
            return {"status": "rejected_bad_index", "item_id": item_id, "needs_resync": True}
        if queue[idx][1] != CONVEYOR_STATE_NEW:
            return {"status": "rejected_not_queued", "item_id": item_id, "needs_resync": True}
    else:
        idx = _resolve_conveyor_index(queue, None, require_state=CONVEYOR_STATE_NEW)
        if idx < 0:
            return {"status": "rejected_not_queued", "item_id": item_id, "needs_resync": True}

    tid, _removed_state = queue.pop(idx)
    cname = catalog.resolve_type_name(tid)
    spec = catalog.contract_spec(cname)
    cancel_coins = max(0, int(spec.get("cancel_coins") or 0))
    refund_coins = cancel_coins if cancel_coins > 0 else max(0, int(spec.get("cost_coins") or 0)) // 2
    if refund_coins > 0:
        repo.add_profile_rewards(ctx.profile_id, coins_delta=refund_coins)

    if queue:
        extra["queue"] = format_conveyor_queue(queue)
    else:
        extra.pop("queue", None)
    new_state = _conveyor_state_from_queue(queue)
    new_end_ms = int(row["process_end_ms"] or 0) if new_state == "3" else 0
    repo.update_object(
        ctx.profile_id,
        item_id,
        object_state=new_state,
        process_end_ms=new_end_ms,
        extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
    )
    return {
        "status": "conveyor_canceled",
        "item_id": item_id,
        "contract_id": cname,
        "refund_coins": refund_coins,
    }


def handle_conveyor_force(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    row: Any,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """Speed up the currently running (`WORK=2`) slot on a conveyor queue for gold."""
    item_id = str(row["object_id"])
    extra = json.loads(row["extra_attrs_json"] or "{}")
    queue = parse_conveyor_queue(extra.get("queue"))
    work_idx = _resolve_conveyor_index(queue, None, require_state=CONVEYOR_STATE_WORK)
    if work_idx < 0:
        return {"status": "rejected_not_working", "item_id": item_id, "needs_resync": True}

    rem_ms = max(0, int(row["process_end_ms"] or 0) - ctx.cmd_now_ms)
    default_gold = catalog.force_gold_cost(rem_ms, "contract_force") if rem_ms > 0 else 1
    gold_cost = max(0, safe_int(cmd.get("gold"), default_gold))
    if gold_cost > 0:
        repo.deduct_currency(ctx.profile_id, gold=gold_cost, clamp=True)

    tid, _ = queue[work_idx]
    queue[work_idx] = (tid, CONVEYOR_STATE_READY)

    new_end_ms = 0
    for i, (qtid, qst) in enumerate(queue):
        if qst == CONVEYOR_STATE_NEW:
            next_name = catalog.resolve_type_name(qtid)
            next_dur = max(1000, int(catalog.contract_spec(next_name)["duration_ms"]))
            queue[i] = (qtid, CONVEYOR_STATE_WORK)
            new_end_ms = ctx.cmd_now_ms + next_dur
            break

    extra["queue"] = format_conveyor_queue(queue)
    repo.update_object(
        ctx.profile_id,
        item_id,
        object_state=_conveyor_state_from_queue(queue),
        process_end_ms=new_end_ms,
        extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
    )
    return {
        "status": "conveyor_forced",
        "item_id": item_id,
        "contract_id": catalog.resolve_type_name(tid),
        "spent_gold": gold_cost,
    }


# ----------------------------------------------------------------------
# 2. Pentagon Military Operations (`city_military_board`)
# ----------------------------------------------------------------------


def _generate_order_spec(
    catalog: CatalogRegistry,
    profile_id: str,
    player_level: int,
    slot_index: int,
    salt: int,
) -> dict[str, Any]:
    pool = catalog.military_enginery_pool()
    eligible = [m for m in pool if m["level"] <= max(27, player_level + 5)] or pool
    if not eligible:
        eligible = [{"type_id": 1059428, "type_name": "air_defense_missile1", "cost_buy_real": 3, "level": 27}]

    digest = hashlib.sha256(f"{profile_id}:{slot_index}:{salt}".encode("utf-8")).digest()
    model_count = 1 + (digest[0] % min(3, len(eligible)))
    chosen: list[dict[str, int]] = []
    used_ids: set[int] = set()
    for i in range(model_count):
        pick_idx = (digest[1 + i] + slot_index * 3 + i * 7) % len(eligible)
        cand = eligible[pick_idx]
        if cand["type_id"] in used_ids:
            continue
        used_ids.add(cand["type_id"])
        qty = 1 + (digest[5 + i] % 3)
        chosen.append({"item_id": int(cand["type_id"]), "quantity": int(qty)})
    if not chosen:
        chosen = [{"item_id": int(eligible[0]["type_id"]), "quantity": 1}]

    total_units = sum(m["quantity"] for m in chosen)
    mark = 1 if (slot_index % 4 == 3) else 0
    bonus_mult = 2 if mark else 1
    return {
        "exp": total_units * 250 * bonus_mult,
        "military_points": total_units * 60 * bonus_mult,
        "mark": mark,
        "name_index": int(digest[10]) % 12,
        "models": chosen,
    }


def _ensure_military_orders(
    repo: CityRepository,
    catalog: CatalogRegistry,
    profile_id: str,
    now_sec: int,
) -> list[dict[str, Any]]:
    profile = repo.require_profile(profile_id)
    player_level = int(profile["level"] or 1)
    state_ver = int(profile["state_version"] or 0)
    existing = {int(r["slot_index"]): r for r in repo.list_military_orders(profile_id)}
    for slot in range(MILITARY_ORDER_SLOTS):
        row = existing.get(slot)
        if row is None:
            spec = _generate_order_spec(catalog, profile_id, player_level, slot, now_sec + slot)
            repo.upsert_military_order(
                profile_id,
                slot,
                exp=spec["exp"],
                military_points=spec["military_points"],
                mark=spec["mark"],
                cooldown_until=0,
                name_index=spec["name_index"],
                models=spec["models"],
                tutorial=0,
            )
            continue
        cd = int(row["cooldown_until"] or 0)
        models = json.loads(row["models_json"] or "[]")
        if cd > 0 and cd <= now_sec:
            if models:
                repo.upsert_military_order(
                    profile_id,
                    slot,
                    exp=int(row["exp"] or 0),
                    military_points=int(row["military_points"] or 0),
                    mark=int(row["mark"] or 0),
                    cooldown_until=0,
                    name_index=int(row["name_index"] or 0),
                    models=models,
                    tutorial=int(row["tutorial"] or 0),
                )
            else:
                spec = _generate_order_spec(catalog, profile_id, player_level, slot, now_sec + state_ver + slot)
                repo.upsert_military_order(
                    profile_id,
                    slot,
                    exp=spec["exp"],
                    military_points=spec["military_points"],
                    mark=spec["mark"],
                    cooldown_until=0,
                    name_index=spec["name_index"],
                    models=spec["models"],
                    tutorial=0,
                )
        elif not models:
            # 4.07 `military_skip_cooldown_cmd.lua` asserts `not order.is_empty and order.slots_count > 0`
            # even while a slot is on cooldown; always keep a pre-generated next order populated.
            spec = _generate_order_spec(catalog, profile_id, player_level, slot, now_sec + state_ver + slot + 7)
            repo.upsert_military_order(
                profile_id,
                slot,
                exp=spec["exp"],
                military_points=spec["military_points"],
                mark=spec["mark"],
                cooldown_until=cd if cd > now_sec else 0,
                name_index=spec["name_index"],
                models=spec["models"],
                tutorial=0,
            )
    return repo.build_military_orders_payload(profile_id, now_sec)


def handle_military_get_orders(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    _cmd: dict[str, Any],
) -> dict[str, Any]:
    """`military_get_orders` — ensure 9 Pentagon orders exist and return `<military_orders>`."""
    orders = _ensure_military_orders(repo, catalog, ctx.profile_id, ctx.now_sec)
    return {
        "status": "military_orders_loaded",
        "orders_count": len(orders),
        "military_orders_sync_required": True,
    }


def handle_military_complete_order(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`military_complete_order` — fulfill a Pentagon order from `<barn>` (+ optional gold shortfall)."""
    _ensure_military_orders(repo, catalog, ctx.profile_id, ctx.now_sec)
    slot_index = safe_int(cmd.get("order_index"), -1)
    row = repo.get_military_order(ctx.profile_id, slot_index) if slot_index >= 0 else None
    if row is None:
        return {
            "status": "order_not_found",
            "order_index": slot_index,
            "military_orders_sync_required": True,
        }
    cd = int(row["cooldown_until"] or 0)
    if cd > ctx.now_sec:
        return {
            "status": "rejected_cooldown",
            "order_index": slot_index,
            "remaining_sec": cd - ctx.now_sec,
            "needs_resync": True,
            "military_orders_sync_required": True,
        }

    models = json.loads(row["models_json"] or "[]")
    if not models:
        return {
            "status": "rejected_empty_order",
            "order_index": slot_index,
            "military_orders_sync_required": True,
        }

    consumed_barn: dict[str, int] = {}
    gold_needed = 0
    for m in models:
        tid = int(m.get("item_id") or 0)
        qty = max(1, int(m.get("quantity") or 1))
        m_name = catalog.resolve_type_name(tid)
        barn_row = repo.get_barn_item(ctx.profile_id, m_name) if m_name else None
        have = int(barn_row["quantity"]) if barn_row is not None else 0
        use_from_barn = min(have, qty)
        if use_from_barn > 0:
            repo.consume_barn_item(ctx.profile_id, m_name, use_from_barn, now_sec=ctx.now_sec)
            consumed_barn[m_name] = consumed_barn.get(m_name, 0) + use_from_barn
        missing = qty - use_from_barn
        if missing > 0:
            _, unit_gold = catalog.material_cost(m_name)
            gold_needed += missing * max(1, unit_gold)

    spent_gold = 0
    if gold_needed > 0:
        _, spent_gold = repo.deduct_currency(ctx.profile_id, gold=gold_needed, clamp=True)

    exp_gain = int(row["exp"] or 0)
    mp_gain = int(row["military_points"] or 0)
    if exp_gain > 0:
        repo.add_profile_rewards(ctx.profile_id, exp_delta=exp_gain)
    new_mp = repo.add_resource(ctx.profile_id, "military_points", mp_gain)

    profile = repo.require_profile(ctx.profile_id)
    next_spec = _generate_order_spec(
        catalog,
        ctx.profile_id,
        int(profile["level"] or 1),
        slot_index,
        ctx.now_sec + int(profile["state_version"] or 0) + 11,
    )
    repo.upsert_military_order(
        ctx.profile_id,
        slot_index,
        exp=next_spec["exp"],
        military_points=next_spec["military_points"],
        mark=next_spec["mark"],
        cooldown_until=ctx.now_sec + MILITARY_ORDER_COOLDOWN_SEC,
        name_index=next_spec["name_index"],
        models=next_spec["models"],
        tutorial=0,
    )
    return {
        "status": "military_order_completed",
        "order_index": slot_index,
        "consumed_barn": consumed_barn,
        "spent_gold": spent_gold,
        "exp_gain": exp_gain,
        "military_points_gain": mp_gain,
        "military_points_total": new_mp,
        "barn_sync_required": True,
        "military_orders_sync_required": True,
    }


def handle_military_cancel_order(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`military_cancel_order` — place an order slot into cooldown with a pre-generated next order."""
    _ensure_military_orders(repo, catalog, ctx.profile_id, ctx.now_sec)
    slot_index = safe_int(cmd.get("order_index"), -1)
    row = repo.get_military_order(ctx.profile_id, slot_index) if slot_index >= 0 else None
    if row is None:
        return {
            "status": "order_not_found",
            "order_index": slot_index,
            "military_orders_sync_required": True,
        }
    profile = repo.require_profile(ctx.profile_id)
    next_spec = _generate_order_spec(
        catalog,
        ctx.profile_id,
        int(profile["level"] or 1),
        slot_index,
        ctx.now_sec + int(profile["state_version"] or 0) + 23,
    )
    repo.upsert_military_order(
        ctx.profile_id,
        slot_index,
        exp=next_spec["exp"],
        military_points=next_spec["military_points"],
        mark=next_spec["mark"],
        cooldown_until=ctx.now_sec + MILITARY_ORDER_COOLDOWN_SEC,
        name_index=next_spec["name_index"],
        models=next_spec["models"],
        tutorial=0,
    )
    return {
        "status": "military_order_canceled",
        "order_index": slot_index,
        "cooldown_sec": MILITARY_ORDER_COOLDOWN_SEC,
        "military_orders_sync_required": True,
    }


def handle_military_skip_cooldown(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`military_skip_cooldown` — pay gold to immediately activate a cooling order slot."""
    _ensure_military_orders(repo, catalog, ctx.profile_id, ctx.now_sec)
    slot_index = safe_int(cmd.get("order_index"), -1)
    if not (0 <= slot_index < MILITARY_ORDER_SLOTS):
        return {
            "status": "order_not_found",
            "order_index": slot_index,
            "military_orders_sync_required": True,
        }
    price = catalog.military_skip_cooldown_price()
    _, spent_gold = repo.deduct_currency(ctx.profile_id, gold=price, clamp=True)
    row = repo.get_military_order(ctx.profile_id, slot_index)
    models = json.loads(row["models_json"] or "[]") if row is not None else []
    if row is not None and models:
        repo.upsert_military_order(
            ctx.profile_id,
            slot_index,
            exp=int(row["exp"] or 0),
            military_points=int(row["military_points"] or 0),
            mark=int(row["mark"] or 0),
            cooldown_until=0,
            name_index=int(row["name_index"] or 0),
            models=models,
            tutorial=int(row["tutorial"] or 0),
        )
    else:
        profile = repo.require_profile(ctx.profile_id)
        spec = _generate_order_spec(
            catalog,
            ctx.profile_id,
            int(profile["level"] or 1),
            slot_index,
            ctx.now_sec + int(profile["state_version"] or 0) + 17,
        )
        repo.upsert_military_order(
            ctx.profile_id,
            slot_index,
            exp=spec["exp"],
            military_points=spec["military_points"],
            mark=spec["mark"],
            cooldown_until=0,
            name_index=spec["name_index"],
            models=spec["models"],
            tutorial=0,
        )
    return {
        "status": "military_cooldown_skipped",
        "order_index": slot_index,
        "spent_gold": spent_gold,
        "military_orders_sync_required": True,
    }


# ----------------------------------------------------------------------
# 3. Spaceport & Research Base Rocket Launch (`launching_pad`)
# ----------------------------------------------------------------------


def handle_spaceport_launch_put(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    row: Any,
    contract_id: str,
    spec: dict[str, Any],
) -> dict[str, Any]:
    """Launch an assembled rocket/vessel from a Spaceport or Research Base pad."""
    item_id = str(row["object_id"])
    rocket_name = str(spec.get("launch_rocket") or "").strip()
    if rocket_name:
        if not repo.consume_barn_item(ctx.profile_id, rocket_name, 1, now_sec=ctx.now_sec):
            return {
                "status": "rejected_missing_barn_item",
                "item_id": item_id,
                "contract_id": contract_id,
                "missing_item": rocket_name,
                "needs_resync": True,
            }

        for slot, count in catalog.production_slot_grants(contract_id, "put").items():
            repo.add_barn_item(ctx.profile_id, slot, count, now_sec=ctx.now_sec)

    launch_coins = int(spec.get("launch_coins") or spec.get("reward_coins") or 0)
    launch_exp = int(spec.get("reward_exp") or 1)
    mission_coins = 0
    mission_gold = 0
    mission_exp = 0
    mission_barn: dict[str, int] = {}
    unlocked_now: list[str] = []
    completed_mission = ""

    rocket_cfg = catalog.spaceport_rocket_for_launch_contract(contract_id)
    if rocket_cfg:
        unlocked_set = set(repo.list_unlocked_items(ctx.profile_id))
        pending_missions = [
            m for m in (rocket_cfg.get("missions") or []) if m and m not in unlocked_set
        ]
        if pending_missions:
            target_mission = pending_missions[0]
            mspec = catalog.spaceport_mission_spec(target_mission) or {}
            chance = max(1, min(100, int(mspec.get("percent") or 100)))
            profile = repo.require_profile(ctx.profile_id)
            h = hashlib.sha256(
                f"{ctx.profile_id}:{contract_id}:{target_mission}:{profile['state_version']}:{ctx.now_sec}".encode("utf-8")
            ).digest()
            roll_pct = (int.from_bytes(h[:2], "little") % 100) + 1
            if roll_pct <= chance:
                completed_mission = target_mission
                repo.add_unlocked_item(ctx.profile_id, target_mission)
                unlocked_now.append(target_mission)
                for proto in mspec.get("prototypes") or []:
                    if proto:
                        repo.add_unlocked_item(ctx.profile_id, str(proto))
                        unlocked_now.append(str(proto))
                for bld in mspec.get("buildings") or []:
                    if bld:
                        repo.add_unlocked_item(ctx.profile_id, str(bld))
                        unlocked_now.append(str(bld))
                for r_name, r_qty in (mspec.get("rewards") or {}).items():
                    qty = int(r_qty or 0)
                    if qty <= 0:
                        continue
                    if r_name == "coins":
                        mission_coins += qty
                    elif r_name == "gold":
                        mission_gold += qty
                    elif r_name == "exp":
                        mission_exp += qty
                    elif catalog.is_room_resource(r_name):
                        repo.add_resource(ctx.profile_id, str(r_name), qty)
                    else:
                        repo.add_barn_item(ctx.profile_id, str(r_name), qty, now_sec=ctx.now_sec)
                        mission_barn[str(r_name)] = mission_barn.get(str(r_name), 0) + qty

    repo.add_profile_rewards(
        ctx.profile_id,
        coins_delta=launch_coins + mission_coins,
        gold_delta=mission_gold,
        exp_delta=launch_exp + mission_exp,
    )

    extra = json.loads(row["extra_attrs_json"] or "{}")
    if rocket_name:
        extra["rocket"] = rocket_name
    repo.update_object(
        ctx.profile_id,
        item_id,
        object_state="2",
        process_end_ms=0,
        contract_id=None,
        extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
    )
    return {
        "status": "rocket_launched",
        "item_id": item_id,
        "contract_id": contract_id,
        "rocket": rocket_name,
        "launch_coins": launch_coins,
        "mission_completed": completed_mission or None,
        "mission_coins": mission_coins,
        "mission_barn_items": mission_barn,
        "unlocked_items": unlocked_now,
        "barn_sync_required": True,
    }


# ----------------------------------------------------------------------
# 4. Passive Revenue Hubs (Beltway, Uber Telecom, Regional Train Station)
# ----------------------------------------------------------------------


def handle_pick_beltway(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    row: Any,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`pick` on a `beltway_transportation_base` Ring Road hub."""
    item_id = str(row["object_id"])
    spec = catalog.beltway_spec(str(row["type_name"]))
    if spec["coins_limit"] == 0:
        return {
            "status": "beltway_no_income",
            "item_id": item_id,
            "coins_gain": 0,
            "needs_resync": True,
        }
    extra = json.loads(row["extra_attrs_json"] or "{}")
    stored = max(0, safe_int(extra.get("coins_left"), 0))
    claimed = max(0, min(spec["coins_limit"], safe_int(cmd.get("coins"), 0)))
    coins_gain = min(spec["coins_limit"], max(stored, claimed))
    if coins_gain > 0:
        repo.add_profile_rewards(ctx.profile_id, coins_delta=coins_gain, exp_delta=1)
    extra["coins_left"] = "0"
    extra["last_pick_time"] = str(ctx.now_sec)
    extra["last_accrual_time"] = str(ctx.now_sec)
    repo.update_object(
        ctx.profile_id,
        item_id,
        extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
    )
    return {
        "status": "beltway_picked",
        "item_id": item_id,
        "coins_gain": coins_gain,
    }


def _signal_tower_bonuses(
    repo: CityRepository,
    catalog: CatalogRegistry,
    profile_id: str,
    room_id: int,
    cmd: dict[str, Any],
) -> tuple[int, int]:
    """Sum `population_picker_up_base` limit & ratio bonuses from `picker_up_ids` or room objects."""
    raw_up = str(cmd.get("picker_up_ids") or "").strip()
    seen: set[str] = set()
    rows: list[Any] = []
    if raw_up:
        for tok in raw_up.replace(";", ",").split(","):
            oid = tok.strip()
            if not oid or oid in seen:
                continue
            seen.add(oid)
            up_row = repo.get_object(profile_id, oid)
            if up_row is not None and int(up_row["room_id"]) == room_id:
                rows.append(up_row)
    else:
        rows = repo.list_objects_newest_first(profile_id, room_id=room_id)
    bonus_limit = 0
    bonus_ratio = 0
    for up_row in rows:
        up_type = str(up_row["type_name"])
        if not catalog.is_signal_tower_up(up_type):
            continue
        up_spec = catalog.signal_tower_up_spec(up_type)
        bonus_limit += up_spec["increase_limit"]
        bonus_ratio += up_spec["increase_ratio"]
    return bonus_limit, bonus_ratio


def accrue_signal_tower_from_house_pick(
    repo: CityRepository,
    catalog: CatalogRegistry,
    profile_id: str,
    room_id: int,
    picked_population: int,
    cmd: dict[str, Any],
) -> dict[str, Any] | None:
    """Credit a `population_picker_base` signal tower when picking a house (`0x014b18d8`)."""
    owner_picker_id = str(cmd.get("owner_picker_id") or "").strip()
    if not owner_picker_id or picked_population <= 0:
        return None
    tower_row = repo.get_object(profile_id, owner_picker_id)
    if tower_row is None or int(tower_row["room_id"]) != room_id:
        return None
    tower_type = str(tower_row["type_name"])
    if not catalog.is_signal_tower(tower_type):
        return None
    spec = catalog.signal_tower_spec(tower_type)
    if spec["coins_limit"] <= 0:
        return None
    bonus_limit, bonus_ratio = _signal_tower_bonuses(repo, catalog, profile_id, room_id, cmd)
    effective_limit = spec["coins_limit"] + bonus_limit
    effective_ratio = spec["ratio"] + bonus_ratio
    extra = json.loads(tower_row["extra_attrs_json"] or "{}")
    cur_coins = max(0, safe_int(extra.get("coins_left"), 0))
    cur_pop = max(0, safe_int(extra.get("population_left"), 0))
    if cur_coins >= effective_limit:
        return None
    delta_coins = int(picked_population * effective_ratio)
    new_coins = min(effective_limit, cur_coins + max(0, delta_coins))
    new_pop = cur_pop + picked_population
    extra["coins_left"] = str(new_coins)
    extra["population_left"] = str(new_pop)
    repo.update_object(
        profile_id,
        owner_picker_id,
        extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
    )
    return {
        "owner_picker_id": owner_picker_id,
        "coins_added": new_coins - cur_coins,
        "coins_left": new_coins,
        "population_left": new_pop,
    }


def handle_pick_signal_tower(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    row: Any,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`pick` on a GSM Signal Tower (`population_picker_base`, `0x015925e8`)."""
    item_id = str(row["object_id"])
    spec = catalog.signal_tower_spec(str(row["type_name"]))
    if spec["coins_limit"] <= 0:
        return {
            "status": "signal_tower_no_income",
            "item_id": item_id,
            "coins_gain": 0,
            "needs_resync": True,
        }
    bonus_limit, _bonus_ratio = _signal_tower_bonuses(
        repo, catalog, ctx.profile_id, int(row["room_id"]), cmd
    )
    effective_limit = spec["coins_limit"] + bonus_limit
    extra = json.loads(row["extra_attrs_json"] or "{}")
    stored_coins = max(0, safe_int(extra.get("coins_left"), 0))
    claimed_coins = max(
        0,
        min(
            effective_limit,
            safe_int(cmd.get("coins") or cmd.get("coins_to_pick"), 0),
        ),
    )
    coins_gain = min(effective_limit, max(stored_coins, claimed_coins))
    pop_left = max(0, safe_int(extra.get("population_left"), 0))
    if coins_gain > 0:
        repo.add_profile_rewards(ctx.profile_id, coins_delta=coins_gain)
    gsm_res = spec["gsm_resource"]
    gsm_res_delta = pop_left * spec["gsm_resource_count"] if gsm_res and pop_left > 0 else 0
    if gsm_res and gsm_res_delta > 0:
        repo.add_resource(ctx.profile_id, gsm_res, gsm_res_delta)
    extra["coins_left"] = "0"
    extra["population_left"] = "0"
    repo.update_object(
        ctx.profile_id,
        item_id,
        extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
    )
    out: dict[str, Any] = {
        "status": "signal_tower_picked",
        "item_id": item_id,
        "coins_gain": coins_gain,
    }
    if gsm_res and gsm_res_delta > 0:
        out["gsm_resource"] = gsm_res
        out["gsm_resource_gain"] = gsm_res_delta
    return out


def handle_pick_uber_telecom(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    row: Any,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`pick` on a GSM / Uber Telecom (`population_picker_up_base` / `uber_telecom_base`) building."""
    item_id = str(row["object_id"])
    spec = catalog.telecom_spec(str(row["type_name"]))
    extra = json.loads(row["extra_attrs_json"] or "{}")
    stored_coins = max(0, safe_int(extra.get("coins_left"), 0))
    claimed_coins = max(
        0,
        min(
            spec["coins_limit"],
            safe_int(cmd.get("coins") or cmd.get("coins_to_pick"), 0),
        ),
    )
    coins_gain = min(spec["coins_limit"], max(stored_coins, claimed_coins))
    pop_left = max(0, safe_int(extra.get("population_left"), 0))

    profile = repo.require_profile(ctx.profile_id)
    cur_pop = int(profile["population"])
    max_pop = int(profile["max_population"])
    new_pop = min(max_pop, cur_pop + pop_left) if pop_left > 0 else cur_pop
    if coins_gain > 0 or new_pop != cur_pop:
        repo.add_profile_rewards(
            ctx.profile_id,
            coins_delta=coins_gain,
            exp_delta=1 if coins_gain > 0 else 0,
            population_value=new_pop if pop_left > 0 else None,
        )
    extra["coins_left"] = "0"
    extra["population_left"] = "0"
    extra["last_pick_time"] = str(ctx.now_sec)
    extra["last_accrual_time"] = str(ctx.now_sec)
    repo.update_object(
        ctx.profile_id,
        item_id,
        extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
    )
    return {
        "status": "uber_telecom_picked",
        "item_id": item_id,
        "coins_gain": coins_gain,
        "population_gain": max(0, new_pop - cur_pop),
    }


def handle_pick_regional_station(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    row: Any,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`pick` on a Regional/International Train Station — collects coins & `trains_passengers`."""
    item_id = str(row["object_id"])
    spec = catalog.regional_station_spec(str(row["type_name"]))
    extra = json.loads(row["extra_attrs_json"] or "{}")
    stored_coins = max(0, safe_int(extra.get("coins_left"), 0))
    claimed_coins = max(0, min(spec["coins_limit"], safe_int(cmd.get("coins"), 0)))
    coins_gain = min(spec["coins_limit"], max(stored_coins, claimed_coins))
    pax_gain = max(0, safe_int(extra.get("passenger_left"), 0))
    if coins_gain > 0:
        repo.add_profile_rewards(ctx.profile_id, coins_delta=coins_gain, exp_delta=1)
    pax_total = 0
    if pax_gain > 0:
        pax_total = repo.add_resource(ctx.profile_id, spec["passenger_resource"], pax_gain)
    extra["coins_left"] = "0"
    extra["passenger_left"] = "0"
    extra["last_pick_time"] = str(ctx.now_sec)
    extra["last_accrual_time"] = str(ctx.now_sec)
    repo.update_object(
        ctx.profile_id,
        item_id,
        extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
    )
    return {
        "status": "regional_station_picked",
        "item_id": item_id,
        "coins_gain": coins_gain,
        "passengers_gain": pax_gain,
        "passenger_resource": spec["passenger_resource"],
        "passenger_total": pax_total,
    }


def handle_pick_railway_route_station(
    repo: CityRepository,
    _catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    row: Any,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    item_id = str(row["object_id"])
    resource = "trains_passengers"
    current = repo.get_resource(ctx.profile_id, resource)
    capacity = repo.railway_terminal_capacity(ctx.profile_id)
    available_space = max(0, capacity - current)
    if row["object_state"] != "2" or not available_space:
        return {"status": "rejected_station_pick", "item_id": item_id, "needs_resync": True}

    extra = json.loads(row["extra_attrs_json"] or "{}")
    rates = clock.railway_station_rates(ctx.profile_id).get(item_id, (0.0, 0.0))
    coins, passengers = clock.railway_station_stock(row, extra, rates, ctx.now_sec)
    # The 4.07 client sends the amounts shown at tap time, including a
    # proportional coin reduction when the international terminal is near full.
    coin_room = coins * min(passengers, available_space) // passengers if passengers else coins
    pax_gain = max(0, min(passengers, available_space, safe_int(cmd.get("passengers"), passengers)))
    coins_gain = max(0, min(coin_room, safe_int(cmd.get("coins"), coin_room)))
    if not (pax_gain or coins_gain):
        return {"status": "rejected_empty_station", "item_id": item_id, "needs_resync": True}

    if coins_gain:
        repo.add_profile_rewards(ctx.profile_id, coins_delta=coins_gain)
    if pax_gain:
        repo.add_resource(ctx.profile_id, resource, pax_gain)
    extra.update(
        last_pick_time=str(ctx.now_sec),
        coins_left=str(coins - coins_gain),
        passenger_left=str(passengers - pax_gain),
    )
    repo.update_object(ctx.profile_id, item_id, extra_attrs_json=json.dumps(extra))
    return {
        "status": "regional_station_picked",
        "item_id": item_id,
        "coins_gain": coins_gain,
        "passengers_gain": pax_gain,
        "passenger_resource": resource,
        "passenger_total": current + pax_gain,
    }


# ----------------------------------------------------------------------
# 5. Petroleum Pumping Stations (`pumping_station_object_base`)
# ----------------------------------------------------------------------

_PUMP_CLOCK_SKEW_GRACE_MS = 5000


def compute_pumped_oil(oil_count: int, throughput: float, remaining_ms: int) -> int:
    """Compute streamed oil already pumped (`sqc_city_pumping_station::get_pumped_oil`, 0x01597a20)."""
    if oil_count < 1 or remaining_ms < 1 or throughput <= 0:
        return 0
    total_ms = int(math.floor(float(oil_count) / float(throughput))) * 1000
    elapsed_ms = total_ms - remaining_ms
    if elapsed_ms <= 0:
        return 0
    pumped = int(math.floor(float(throughput) * float(elapsed_ms) / 1000.0))
    return max(0, min(oil_count, pumped))


def _resolve_pumping_station(
    repo: CityRepository,
    catalog: CatalogRegistry,
    profile_id: str,
    room_id: int,
    pump_id: str,
    needed_resources: set[str],
) -> Any | None:
    if pump_id:
        row = repo.get_object(profile_id, pump_id)
        if row is not None and catalog.is_pumping_station(str(row["type_name"])):
            return row
        return None
    for row in repo.list_objects_newest_first(profile_id, room_id=room_id):
        tname = str(row["type_name"])
        if not catalog.is_pumping_station(tname):
            continue
        if catalog.pumping_spec(tname)["pump_resource"] in needed_resources:
            return row
    return None


def flush_pumped_oil_for_contract(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    obj_type: str,
    cmd: dict[str, Any],
    consume_resources: dict[str, int],
) -> dict[str, Any] | None:
    """Flush streamed `pumped_oil` into `petroleum_res` when a downstream factory needs it.

    Matches 4.07 native `sqc_city_petroleum_factory::vfunc[120]` (`0x01596674`) +
    `flush_pumped_oil` (`0x01596e94`) + `city_petroleum_put_command` (`0x00ce1e9c`, `pump_id`):
    - Only flushes when stored resource `< required` (skips when stored balance already covers cost).
    - Credits `pumped_oil` (clamped to `petroleum_capacity`) and decrements `oil_count` in place
      without modifying `process_end_ms` or `object_state` (except clamping `process_end_ms` if the
      small clock-skew grace window is used so `get_pumped_oil()` never goes negative on reload).
    - Leaves pump and resource balances untouched if even with pumped oil the contract cannot start.
    """
    deficits = {
        r_name: int(r_qty)
        for r_name, r_qty in consume_resources.items()
        if int(r_qty) > 0 and repo.get_resource(ctx.profile_id, r_name) < int(r_qty)
    }
    if not deficits:
        return None
    raw_pump_id = str(cmd.get("pump_id") or "").strip()
    if not raw_pump_id and not catalog.is_petroleum_factory(obj_type):
        return None
    pump_row = _resolve_pumping_station(
        repo, catalog, ctx.profile_id, ctx.room_id, raw_pump_id, set(deficits)
    )
    if pump_row is None:
        return None

    pump_row = clock.settle_if_due(ctx.profile_id, pump_row, ctx.cmd_now_ms)
    deficits = {
        r_name: r_qty
        for r_name, r_qty in deficits.items()
        if repo.get_resource(ctx.profile_id, r_name) < r_qty
    }
    if not deficits or str(pump_row["object_state"]) != "3":
        return None

    pump_type = str(pump_row["type_name"])
    pump_spec = catalog.pumping_spec(pump_type)
    pump_res = pump_spec["pump_resource"]
    if pump_res not in deficits or any(r_name != pump_res for r_name in deficits):
        return None

    extra = json.loads(pump_row["extra_attrs_json"] or "{}")
    oil_count = max(0, safe_int(extra.get("oil_count"), 0))
    try:
        tp = float(extra.get("throughput") or pump_spec["throughput"])
    except (TypeError, ValueError):
        tp = pump_spec["throughput"]
    if tp <= 0:
        tp = pump_spec["throughput"]
    process_end_ms = int(pump_row["process_end_ms"] or 0)
    remaining_ms = max(0, process_end_ms - ctx.cmd_now_ms)
    if oil_count < 1 or remaining_ms < 1:
        return None

    pet_cap = mining_railway.storage_capacity(
        repo, catalog, ctx.profile_id, mining_railway.PETROLEUM_STORAGE
    )
    cur_pet = repo.get_resource(ctx.profile_id, pump_res)
    room_left = max(0, pet_cap - cur_pet) if pet_cap > 0 else 0
    req_qty = deficits[pump_res]

    pumped = compute_pumped_oil(oil_count, tp, remaining_ms)
    flush_qty = min(pumped, room_left)
    new_process_end_ms = process_end_ms

    if cur_pet + flush_qty < req_qty:
        if remaining_ms <= _PUMP_CLOCK_SKEW_GRACE_MS:
            pumped_grace = oil_count
        else:
            pumped_grace = compute_pumped_oil(
                oil_count, tp, remaining_ms - _PUMP_CLOCK_SKEW_GRACE_MS
            )
        grace_flush = min(pumped_grace, room_left)
        if cur_pet + grace_flush >= req_qty:
            flush_qty = grace_flush
            rem_oil = max(0, oil_count - flush_qty)
            if rem_oil > 0:
                max_rem_ms = int(math.floor(float(rem_oil) / float(tp))) * 1000
                new_process_end_ms = min(process_end_ms, ctx.cmd_now_ms + max_rem_ms)

    if flush_qty <= 0 or cur_pet + flush_qty < req_qty:
        return None

    repo.add_resource(ctx.profile_id, pump_res, flush_qty)
    new_oil_count = max(0, oil_count - flush_qty)
    extra["oil_count"] = str(new_oil_count)
    pump_object_id = str(pump_row["object_id"])
    repo.update_object(
        ctx.profile_id,
        pump_object_id,
        process_end_ms=new_process_end_ms,
        extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
    )
    return {
        "pump_id": pump_object_id,
        "resource": pump_res,
        "flushed": flush_qty,
        "remaining_oil_count": new_oil_count,
    }


def _parse_pump_data(raw: Any) -> dict[str, int]:
    out: dict[str, int] = {}
    text = str(raw or "").strip()
    if not text:
        return out
    sep = ";" if ";" in text and "," not in text else ","
    for token in text.split(sep):
        part = token.strip()
        if ":" not in part:
            continue
        rname, _, rqty = part.partition(":")
        key = rname.strip()
        qty = safe_int(rqty, 0)
        if key and qty > 0:
            out[key] = out.get(key, 0) + qty
    return out


def handle_petroleum_start_pump(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    row: Any,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`put` with `pump_data` & `throughput` (`petroleum_start_pump_cmd.lua`)."""
    item_id = str(row["object_id"])
    if str(row["object_state"]) == "3" and int(row["process_end_ms"] or 0) > ctx.cmd_now_ms:
        return {
            "status": "rejected_busy",
            "item_id": item_id,
            "remaining_ms": int(row["process_end_ms"]) - ctx.cmd_now_ms,
            "needs_resync": True,
        }

    sources = _parse_pump_data(cmd.get("pump_data"))
    if not sources:
        return {"status": "rejected_empty_pump_data", "item_id": item_id, "needs_resync": True}

    for src_res, qty in sources.items():
        if repo.get_resource(ctx.profile_id, src_res) < qty:
            return {
                "status": "rejected_not_enough_resource",
                "item_id": item_id,
                "resource": src_res,
                "required": qty,
                "needs_resync": True,
            }
    total_oil = sum(sources.values())
    spec = catalog.pumping_spec(str(row["type_name"]))
    pump_res = spec["pump_resource"]
    pet_cap = mining_railway.storage_capacity(
        repo, catalog, ctx.profile_id, mining_railway.PETROLEUM_STORAGE
    )
    cur_pet = repo.get_resource(ctx.profile_id, pump_res)
    if cur_pet + total_oil > pet_cap:
        return {
            "status": "rejected_not_enough_capacity",
            "item_id": item_id,
            "resource": pump_res,
            "capacity": pet_cap,
            "required": cur_pet + total_oil,
            "needs_resync": True,
        }
    for src_res, qty in sources.items():
        repo.consume_resource(ctx.profile_id, src_res, qty)

    try:
        tp = float(cmd.get("throughput") or spec["throughput"])
    except (TypeError, ValueError):
        tp = spec["throughput"]
    if tp <= 0:
        tp = spec["throughput"]

    duration_sec = max(1, int(total_oil / tp))
    extra = json.loads(row["extra_attrs_json"] or "{}")
    extra["oil_count"] = str(total_oil)
    extra["throughput"] = str(tp)
    repo.update_object(
        ctx.profile_id,
        item_id,
        object_state="3",
        process_end_ms=ctx.cmd_now_ms + duration_sec * 1000,
        extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
    )
    return {
        "status": "pump_started",
        "item_id": item_id,
        "oil_count": total_oil,
        "duration_sec": duration_sec,
        "sources": sources,
    }


def handle_petroleum_force_pump(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`force_pump` (`petroleum_force_pump_cmd.lua`) — finish active pumping immediately for gold."""
    item_id = str(cmd.get("item_id") or "").strip()
    if not item_id:
        return {"status": "ignored_no_item_id"}
    row = repo.get_object(ctx.profile_id, item_id)
    if row is None:
        return {"status": "object_not_found", "item_id": item_id}
    row = clock.settle_if_due(ctx.profile_id, row, ctx.cmd_now_ms)
    if str(row["object_state"]) != "3":
        return {"status": "rejected_not_pumping", "item_id": item_id, "needs_resync": True}

    rem_ms = max(0, int(row["process_end_ms"] or 0) - ctx.cmd_now_ms)
    default_gold = catalog.force_gold_cost(rem_ms, "contract_force") if rem_ms > 0 else 1
    gold_cost = max(0, safe_int(cmd.get("gold"), default_gold))
    if gold_cost > 0:
        repo.deduct_currency(ctx.profile_id, gold=gold_cost, clamp=True)

    extra = json.loads(row["extra_attrs_json"] or "{}")
    oil_count = max(0, safe_int(extra.get("oil_count"), 0))
    pump_res = catalog.pumping_spec(str(row["type_name"]))["pump_resource"]
    pet_cap = mining_railway.storage_capacity(
        repo, catalog, ctx.profile_id, mining_railway.PETROLEUM_STORAGE
    )
    cur_pet = repo.get_resource(ctx.profile_id, pump_res)
    gain = min(oil_count, max(0, pet_cap - cur_pet)) if pet_cap > 0 else 0
    new_total = repo.add_resource(ctx.profile_id, pump_res, gain) if gain > 0 else cur_pet
    extra.pop("oil_count", None)
    extra.pop("throughput", None)
    repo.update_object(
        ctx.profile_id,
        item_id,
        object_state="2",
        process_end_ms=0,
        extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
    )
    return {
        "status": "pump_forced",
        "item_id": item_id,
        "oil_count": oil_count,
        "pump_resource": pump_res,
        "resource_total": new_total,
        "spent_gold": gold_cost,
    }


# ----------------------------------------------------------------------
# 6. City Tax, Multi-Pick, Collections, Shed/Capacity, Port Resource Locks
# ----------------------------------------------------------------------


def handle_change_tax(
    repo: CityRepository,
    _catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`change_tax` (`sqc_change_tax_command`: `new_tax` / `item_id`)."""
    raw_tax = cmd.get("new_tax")
    if raw_tax is None:
        raw_tax = cmd.get("tax")
    if raw_tax is None:
        raw_tax = cmd.get("value")
    if raw_tax is None:
        return {"status": "ignored_no_tax"}
    tax_val = repo.set_tax(ctx.profile_id, safe_int(raw_tax, 0))
    return {"status": "tax_changed", "tax": tax_val}


def make_multi_pick_handler(
    pick_dispatcher: Callable[
        [CityRepository, CatalogRegistry, ClockAndTimerEngine, CommandContext, dict[str, Any]],
        dict[str, Any],
    ],
) -> Callable[
    [CityRepository, CatalogRegistry, ClockAndTimerEngine, CommandContext, dict[str, Any]],
    dict[str, Any],
]:
    def handle_multi_pick_object(
        repo: CityRepository,
        catalog: CatalogRegistry,
        clock: ClockAndTimerEngine,
        ctx: CommandContext,
        cmd: dict[str, Any],
    ) -> dict[str, Any]:
        """`multi_pick_object` (`owner_picker_id`, `picker_up_ids`) — batch-collect multiple buildings."""
        raw_ids = str(cmd.get("picker_up_ids") or cmd.get("item_ids") or "").strip()
        ids = [tok.strip() for tok in raw_ids.replace(";", ",").split(",") if tok.strip()]
        owner_id = str(cmd.get("owner_picker_id") or "").strip()
        if owner_id and owner_id not in ids and not ids:
            ids.append(owner_id)
        results: list[dict[str, Any]] = []
        total_coins = 0
        total_pop = 0
        for oid in ids:
            sub = pick_dispatcher(repo, catalog, clock, ctx, {"command": "pick", "item_id": oid})
            results.append(sub)
            total_coins += int(sub.get("coins_gain") or 0)
            total_pop += int(sub.get("population_gain") or 0)
        outcome = {
            "status": "multi_picked",
            "owner_picker_id": owner_id or None,
            "picked_count": len(results),
            "coins_gain": total_coins,
            "population_gain": total_pop,
        }
        if any(result.get("needs_resync") for result in results):
            outcome["needs_resync"] = True
        return outcome

    return handle_multi_pick_object


def handle_complete_collection(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`complete_collection` (`sqc_complete_collection_command`: `klass`, `quantity`)."""
    klass = catalog.resolve_type_name(cmd.get("klass") or cmd.get("collection"))
    qty = max(1, safe_int(cmd.get("quantity"), 1))
    if not klass:
        return {"status": "ignored_no_klass"}

    info = catalog.get_item(klass)
    raw_rules = info.get("action_rules")
    coins_gain = 0
    exp_gain = 0
    unlocked: list[str] = []
    barn_gains: dict[str, int] = {}
    if isinstance(raw_rules, list) and raw_rules and isinstance(raw_rules[0], dict):
        entries = raw_rules[0].get("complete_collection") or raw_rules[0].get("pick") or []
        for e in entries:
            if not isinstance(e, dict) or not isinstance(e.get("qty"), int):
                continue
            iname = str(e.get("item") or "")
            delta = e["qty"] * qty
            if delta < 0:
                if iname not in {"coins", "gold"}:
                    repo.consume_barn_item(ctx.profile_id, iname, -delta, now_sec=ctx.now_sec)
            elif delta > 0:
                if iname == "coins":
                    coins_gain += delta
                elif iname == "exp":
                    exp_gain += delta
                elif "_unlock" in iname or catalog.superclass(iname) == "city_unlocker_object_base":
                    repo.add_unlocked_item(ctx.profile_id, iname)
                    unlocked.append(iname)
                elif catalog.is_room_resource(iname):
                    repo.add_resource(ctx.profile_id, iname, delta)
                else:
                    repo.add_barn_item(ctx.profile_id, iname, delta, now_sec=ctx.now_sec)
                    barn_gains[iname] = barn_gains.get(iname, 0) + delta

    if not coins_gain and not exp_gain:
        exp_gain = 50 * qty
    repo.add_profile_rewards(ctx.profile_id, coins_delta=coins_gain, exp_delta=exp_gain)
    repo.add_unlocked_item(ctx.profile_id, f"{klass}_completed")
    return {
        "status": "collection_completed",
        "klass": klass,
        "quantity": qty,
        "coins_gain": coins_gain,
        "exp_gain": exp_gain,
        "barn_gains": barn_gains,
        "unlocked_items": unlocked,
        "barn_sync_required": True,
    }


def handle_upgrade_shed(
    repo: CityRepository,
    _catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`upgrade_shed` (`sqc_upgrade_shed_command`: `capacity`)."""
    cap = safe_int(cmd.get("capacity"), 0)
    if cap <= 0:
        return {"status": "ignored_no_capacity"}
    gold_cost = max(0, safe_int(cmd.get("gold"), 0))
    if gold_cost > 0:
        repo.deduct_currency(ctx.profile_id, gold=gold_cost, clamp=True)
    new_cap = repo.upgrade_shed_capacity(ctx.profile_id, cap)
    return {
        "status": "shed_upgraded",
        "capacity": new_cap,
        "spent_gold": gold_cost,
    }


def handle_upgrade_capacity(
    repo: CityRepository,
    _catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`upgrade_capacity` (`sqc_upgrade_capacity_command`: `item_id`)."""
    item_id = str(cmd.get("item_id") or "").strip()
    if not item_id:
        return {"status": "ignored_no_item_id"}
    row = repo.get_object(ctx.profile_id, item_id)
    if row is None:
        return {"status": "object_not_found", "item_id": item_id}
    gold_cost = max(0, safe_int(cmd.get("gold"), 0))
    if gold_cost > 0:
        repo.deduct_currency(ctx.profile_id, gold=gold_cost, clamp=True)
    extra = json.loads(row["extra_attrs_json"] or "{}")
    new_cap = safe_int(extra.get("capacity"), int(row["level"] or 1)) + 1
    extra["capacity"] = str(new_cap)
    repo.update_object(
        ctx.profile_id,
        item_id,
        level=int(row["level"] or 1) + 1,
        extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
    )
    return {
        "status": "capacity_upgraded",
        "item_id": item_id,
        "capacity": new_cap,
        "spent_gold": gold_cost,
    }


def handle_lock_resource(
    repo: CityRepository,
    _catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`lock_resource` — lock a resource slot on a port warehouse."""
    item_id = str(cmd.get("item_id") or "").strip()
    resource = str(cmd.get("resource") or cmd.get("klass") or "").strip()
    if not item_id:
        return {"status": "ignored_no_item_id"}
    row = repo.get_object(ctx.profile_id, item_id)
    if row is None:
        return {"status": "object_not_found", "item_id": item_id}
    extra = json.loads(row["extra_attrs_json"] or "{}")
    if resource:
        extra["resources"] = resource
    repo.update_object(
        ctx.profile_id,
        item_id,
        object_state="3",
        process_end_ms=ctx.cmd_now_ms + 3_600_000,
        extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
    )
    return {"status": "resource_locked", "item_id": item_id, "resource": resource}


def handle_unlock_resource(
    repo: CityRepository,
    _catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`unlock_resource` — release a locked resource slot on a port warehouse."""
    item_id = str(cmd.get("item_id") or "").strip()
    if not item_id:
        return {"status": "ignored_no_item_id"}
    row = repo.get_object(ctx.profile_id, item_id)
    if row is None:
        return {"status": "object_not_found", "item_id": item_id}
    extra = json.loads(row["extra_attrs_json"] or "{}")
    extra.pop("resources", None)
    repo.update_object(
        ctx.profile_id,
        item_id,
        object_state="2",
        process_end_ms=0,
        extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
    )
    return {"status": "resource_unlocked", "item_id": item_id}


def handle_force_resource_tick(
    repo: CityRepository,
    _catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`force_resource_tick` — finish a port warehouse resource tick immediately for gold."""
    item_id = str(cmd.get("item_id") or "").strip()
    if not item_id:
        return {"status": "ignored_no_item_id"}
    row = repo.get_object(ctx.profile_id, item_id)
    if row is None:
        return {"status": "object_not_found", "item_id": item_id}
    gold_cost = max(0, safe_int(cmd.get("gold"), 1))
    if gold_cost > 0:
        repo.deduct_currency(ctx.profile_id, gold=gold_cost, clamp=True)
    extra = json.loads(row["extra_attrs_json"] or "{}")
    res_name = str(extra.get("resources") or cmd.get("resource") or "").strip()
    if res_name:
        repo.add_resource(ctx.profile_id, res_name, 1)
    repo.update_object(
        ctx.profile_id,
        item_id,
        object_state="2",
        process_end_ms=0,
    )
    return {
        "status": "resource_tick_forced",
        "item_id": item_id,
        "resource": res_name or None,
        "spent_gold": gold_cost,
    }


def handle_spin(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`spin` — Fortune Set building lottery wheel (`sqc_spin_command`, `0x00d114c4`).

    Uses the exact deterministic PRNG (`sqc_roll_in_range`, `libaCity.so`
    `0x0198a8e0` + `0x0198ab80`) keyed by `(profile_id, roll_counter)` so the
    server persists the identical winning building + `*_pseudo` collection token
    that the client's wheel animation lands on, increments `roll_counter`, and
    syncs `<barn>` + updated `gold` / `roll_counter` back on the command ack.
    """
    raw_item = cmd.get("item_id") or cmd.get("type") or cmd.get("set")
    spec = catalog.spin_spec(raw_item or "")
    if spec is None:
        return {"status": "unknown_spin_set", "item_id": raw_item}

    cost_gold = max(0, int(spec.get("cost_gold") or 0))
    cost_coins = max(0, int(spec.get("cost_coins") or 0))
    if cost_gold or cost_coins:
        repo.deduct_currency(ctx.profile_id, coins=cost_coins, gold=cost_gold, clamp=True)

    profile = repo.require_profile(ctx.profile_id)
    cur_roll_counter = max(0, int(profile["roll_counter"] or 0))
    raw_client_rc = str(cmd.get("roll_counter") or "").strip()
    if raw_client_rc.isdigit():
        client_rc = int(raw_client_rc)
        if client_rc > cur_roll_counter:
            cur_roll_counter = client_rc
    roll_max = int(spec.get("roll_max") or 0)
    roll_val = 0
    new_roll_counter = cur_roll_counter
    awarded: dict[str, int] = {}

    if roll_max > 0:
        roll_val = sqc_roll_in_range(1, roll_max, cur_roll_counter, ctx.profile_id)
        new_roll_counter = repo.set_roll_counter(ctx.profile_id, cur_roll_counter + 1)
        coins_gain = 0
        gold_gain = 0
        exp_gain = 0
        for entry in spec.get("entries") or []:
            lo = int(entry.get("min_value") or 1)
            hi = int(entry.get("max_value") or roll_max)
            if not (lo <= roll_val <= hi):
                continue
            iname = str(entry.get("item") or "").strip()
            qty = int(entry.get("qty") or 1)
            if not iname or qty <= 0:
                continue
            if iname == "coins":
                coins_gain += qty
            elif iname == "gold":
                gold_gain += qty
            elif iname == "exp":
                exp_gain += qty
            elif iname in CURRENCY_BARN_KEYS:
                continue
            elif (
                iname.startswith("unlock_")
                or "_unlock" in iname
                or catalog.superclass(iname) == "city_unlocker_object_base"
            ):
                repo.add_unlocked_item(ctx.profile_id, iname)
            else:
                repo.add_barn_item(ctx.profile_id, iname, qty, now_sec=ctx.now_sec)
            awarded[iname] = awarded.get(iname, 0) + qty
        if coins_gain or gold_gain or exp_gain:
            repo.add_profile_rewards(
                ctx.profile_id,
                coins_delta=coins_gain,
                gold_delta=gold_gain,
                exp_delta=exp_gain,
            )

    return {
        "status": "spun",
        "set_type": spec["type_name"],
        "roll": roll_val,
        "roll_counter": new_roll_counter,
        "spent_gold": cost_gold,
        "spent_coins": cost_coins,
        "rewards": awarded,
        "barn_sync_required": True,
    }


def register_endgame_ops(
    registry: dict[str, Any],
    pick_dispatcher: Callable[
        [CityRepository, CatalogRegistry, ClockAndTimerEngine, CommandContext, dict[str, Any]],
        dict[str, Any],
    ],
) -> None:
    registry.update(
        {
            "pick_and_sell": handle_pick_and_sell,
            "military_get_orders": handle_military_get_orders,
            "military_complete_order": handle_military_complete_order,
            "military_cancel_order": handle_military_cancel_order,
            "military_skip_cooldown": handle_military_skip_cooldown,
            "force_pump": handle_petroleum_force_pump,
            "change_tax": handle_change_tax,
            "multi_pick_object": make_multi_pick_handler(pick_dispatcher),
            "complete_collection": handle_complete_collection,
            "upgrade_shed": handle_upgrade_shed,
            "upgrade_capacity": handle_upgrade_capacity,
            "lock_resource": handle_lock_resource,
            "unlock_resource": handle_unlock_resource,
            "force_resource_tick": handle_force_resource_tick,
            "spin": handle_spin,
        }
    )
