from __future__ import annotations

import json
import random
from typing import Any

from ..catalog import CatalogRegistry
from ..clock import ClockAndTimerEngine
from ..models import CommandContext, safe_int
from ..repository import CityRepository

INDUSTRIAL_PORT_ROOM_ID = 1
INDUSTRIAL_SHIP_CATEGORY = "industrial"
INDUSTRIAL_SHIP_ORDER_TIME_SEC = 43_200
INDUSTRIAL_SHIP_ORDER_ATTR = "shipping_order"
INDUSTRIAL_SHIP_SEQ_ATTR = "shipping_order_seq"
INDUSTRIAL_LICENSE_ITEM = "industrial_complex_license"

# Verified ABBA2 fixed coordinates (`city_items_2_407.bin` keys 65/66) for
# Room-1 bulk carriers unlocked at `industrial_complex_port_stage1..3`.
INDUSTRIAL_PORT_SHIPS: tuple[tuple[str, int, int], ...] = (
    ("industrial_complex_port_ship1", -29, 40),
    ("industrial_complex_port_ship2", -29, 46),
    ("industrial_complex_port_ship3", -29, 51),
)

# All 10 Room-1 shippable processed goods (excluding High-Tech Plant end goods
# `microchips_res` / `nuclear_fuel_res`, which consume licenses and have 0/0
# buy_real ratios). Format:
#   (resource_type_name, factory_stem, ((s1_min, s1_max), (s2_min, s2_max), (s3_min, s3_max)), tier_weight, fallback_type_id)
SHIPPABLE_INDUSTRIAL_RESOURCES: tuple[
    tuple[str, str, tuple[tuple[int, int], tuple[int, int], tuple[int, int]], int, int],
    ...,
] = (
    ("paper_res", "pulp_paper_mill", ((5, 10), (15, 35), (35, 80)), 1, 10010016),
    ("graphite_res", "graphite_plant", ((5, 10), (15, 30), (35, 75)), 1, 10010017),
    ("timber_res", "woodworking_plant", ((4, 9), (15, 30), (35, 75)), 1, 10010018),
    ("steel_res", "steel_plant", ((6, 12), (20, 45), (45, 105)), 2, 10010019),
    ("liquefied_gas_res", "lng_plant", ((8, 16), (20, 40), (45, 100)), 2, 10010020),
    ("catalysts_res", "catalysts_plant", ((6, 12), (18, 35), (40, 85)), 3, 10010021),
    ("optical_fiber_res", "fiber_plant", ((6, 12), (18, 35), (40, 85)), 3, 10010022),
    ("chips_res", "microfabrication_plant", ((5, 10), (15, 30), (35, 75)), 3, 10010023),
    ("fuel_pellets_res", "uranium_enrichment_plant", ((10, 20), (25, 50), (50, 100)), 4, 10010024),
    ("jewelry_res", "jewelry_factory", ((10, 20), (25, 55), (50, 100)), 4, 10010025),
)

_STARTER_RESOURCES: tuple[str, ...] = ("paper_res", "graphite_res", "timber_res")
_RESOURCE_SPEC_BY_NAME = {row[0]: row for row in SHIPPABLE_INDUSTRIAL_RESOURCES}


def _round_order_qty(raw_qty: int) -> int:
    if raw_qty >= 40:
        return max(5, int(round(raw_qty / 5.0)) * 5)
    if raw_qty >= 20:
        return max(2, int(round(raw_qty / 2.0)) * 2)
    return max(1, int(raw_qty))


def _built_room1_factory_stages(repo: CityRepository, profile_id: str) -> dict[str, int]:
    """Return `{factory_stem: built_stage (1..3)}` for built Room-1 processing factories."""
    stages: dict[str, int] = {}
    for row in repo.list_all_objects(profile_id):
        if int(row["room_id"]) != INDUSTRIAL_PORT_ROOM_ID:
            continue
        tname = str(row["type_name"])
        for suffix, stage in (("_stage3", 3), ("_stage2", 2), ("_stage1", 1)):
            if tname.endswith(suffix):
                stem = tname[: -len(suffix)]
                if stage > stages.get(stem, 0):
                    stages[stem] = stage
                break
    return stages


def ensure_industrial_port_ships(
    repo: CityRepository,
    catalog: CatalogRegistry,
    profile_id: str,
) -> list[dict[str, Any]]:
    """Ensure Room-1 bulk carrier ships (`ship1..N`) exist for the built Trade Port stage."""
    rows = [
        row
        for row in repo.list_all_objects(profile_id)
        if int(row["room_id"]) == INDUSTRIAL_PORT_ROOM_ID
    ]
    ship_limit = 0
    existing_types: set[str] = set()
    for row in rows:
        tname = str(row["type_name"])
        existing_types.add(tname)
        if catalog.is_industrial_port(tname):
            ship_limit = max(ship_limit, catalog.industrial_port_ship_limit(tname))
    if ship_limit <= 0:
        return []

    created: list[dict[str, Any]] = []
    for ship_type, sx, sy in INDUSTRIAL_PORT_SHIPS[:ship_limit]:
        if ship_type in existing_types:
            continue
        oid = repo.allocate_object_id(profile_id)
        repo.upsert_object(
            profile_id,
            oid,
            type_name=ship_type,
            x=sx,
            y=sy,
            room_id=INDUSTRIAL_PORT_ROOM_ID,
            level=1,
            object_state="2",
            process_end_ms=0,
            extra_attrs={},
        )
        created.append({"object_id": oid, "type_name": ship_type, "x": sx, "y": sy})
    return created


def generate_ship_order(
    repo: CityRepository,
    catalog: CatalogRegistry,
    profile_id: str,
    ship_type: str,
    seq: int,
) -> dict[str, Any]:
    """Generate an authentic 3-slot Room-1 Trade Port bulk carrier order."""
    built_stages = _built_room1_factory_stages(repo, profile_id)
    rng = random.Random(f"{profile_id}:{ship_type}:{seq}")

    built_candidates: list[tuple[str, int]] = []
    for res_name, stem, _ranges, _tier, _fallback_tid in SHIPPABLE_INDUSTRIAL_RESOURCES:
        st = built_stages.get(stem, 0)
        if st > 0:
            built_candidates.append((res_name, st))

    chosen: list[tuple[str, int]] = []
    if len(built_candidates) >= 3:
        chosen = rng.sample(built_candidates, 3)
    elif built_candidates:
        pool = list(built_candidates)
        rng.shuffle(pool)
        for i in range(3):
            chosen.append(pool[i % len(pool)])
    else:
        chosen = [(res_name, 1) for res_name in _STARTER_RESOURCES]

    slots: list[dict[str, int]] = []
    total_coin_value = 0
    stage_sum = 0
    tier_sum = 0
    for res_name, built_stage in chosen:
        _rname, _stem, qty_ranges, tier_weight, fallback_tid = _RESOURCE_SPEC_BY_NAME[res_name]
        stage_idx = max(0, min(2, int(built_stage) - 1))
        lo, hi = qty_ranges[stage_idx]
        qty = _round_order_qty(rng.randint(lo, hi))
        tid = catalog.type_id_for(res_name)
        item_id = int(tid) if tid is not None else fallback_tid
        slots.append({"item_id": item_id, "quantity": qty, "ok": 0})
        pick_cost = catalog.resource_pick_cost(res_name) or (200 * tier_weight)
        total_coin_value += qty * pick_cost
        stage_sum += stage_idx + 1
        tier_sum += tier_weight

    avg_stage = stage_sum / max(1, len(slots))
    avg_tier = tier_sum / max(1, len(slots))
    # Scale licenses cleanly from early-game (4..7) through stage3 endgame (14..22)
    # so Trade Port upgrades (10/20), factory upgrades, and High-Tech Plant contracts
    # (2/11/32 licenses) are sustainably fueled by normal ship gameplay.
    base_lic = 2.0 + avg_stage * 3.5 + avg_tier * 1.8
    lic_count = max(3, min(25, int(round(base_lic + rng.uniform(-1.0, 2.0)))))
    exp_raw = max(150, total_coin_value // 25)
    exp_count = max(150, int(round(exp_raw / 50.0)) * 50)

    return {
        "type": INDUSTRIAL_SHIP_CATEGORY,
        "time": INDUSTRIAL_SHIP_ORDER_TIME_SEC,
        "slots": slots,
        "rewards": {
            INDUSTRIAL_LICENSE_ITEM: lic_count,
            "exp": exp_count,
        },
    }


def _find_ship_row(
    repo: CityRepository,
    catalog: CatalogRegistry,
    profile_id: str,
    item_id: str,
    ship_name: str = "",
) -> Any:
    if item_id:
        row = repo.get_object(profile_id, item_id)
        if row is not None and catalog.is_industrial_ship(str(row["type_name"])):
            return row
    if ship_name:
        for row in repo.list_all_objects(profile_id):
            if int(row["room_id"]) == INDUSTRIAL_PORT_ROOM_ID and str(row["type_name"]) == ship_name:
                return row
    return None


def _grant_order_rewards(
    repo: CityRepository,
    profile_id: str,
    order: dict[str, Any],
    now_sec: int,
) -> tuple[int, int]:
    rewards = order.get("rewards") if isinstance(order.get("rewards"), dict) else {}
    exp_gain = max(0, safe_int(rewards.get("exp"), 0))
    lic_gain = max(0, safe_int(rewards.get(INDUSTRIAL_LICENSE_ITEM), 0))
    if exp_gain > 0:
        repo.add_profile_rewards(profile_id, exp_delta=exp_gain)
    if lic_gain > 0:
        repo.add_barn_item(profile_id, INDUSTRIAL_LICENSE_ITEM, lic_gain, now_sec=now_sec)
    return lic_gain, exp_gain


def settle_industrial_ship_expiry(
    repo: CityRepository,
    catalog: CatalogRegistry,
    profile_id: str,
    row: Any,
    eff_now_ms: int,
) -> None:
    """Mirror `sqc_city_industrial_ship::vfunc[175]` (`libaCity.so` 0x015a3f6c..0x015a4134)."""
    object_id = str(row["object_id"])
    type_name = str(row["type_name"])
    state = str(row["object_state"])
    old_end_ms = int(row["process_end_ms"] or eff_now_ms)
    extra = json.loads(row["extra_attrs_json"] or "{}")

    if state == "3":
        order = extra.get(INDUSTRIAL_SHIP_ORDER_ATTR)
        slots = order.get("slots") if isinstance(order, dict) else None
        all_loaded = (
            isinstance(slots, list)
            and len(slots) > 0
            and all(safe_int(s.get("ok"), 0) > 0 for s in slots if isinstance(s, dict))
        )
        abandoned_ms, dirty_ms = catalog.industrial_ship_cooldowns_ms(type_name)
        if all_loaded and isinstance(order, dict):
            _grant_order_rewards(repo, profile_id, order, old_end_ms // 1000)
            extra.pop(INDUSTRIAL_SHIP_ORDER_ATTR, None)
            next_end = old_end_ms + abandoned_ms
            if next_end <= eff_now_ms:
                next_state, next_end = "2", 0
            else:
                next_state = "4"
        else:
            extra.pop(INDUSTRIAL_SHIP_ORDER_ATTR, None)
            next_end = old_end_ms + dirty_ms
            if next_end <= eff_now_ms:
                next_state, next_end = "2", 0
            else:
                next_state = "5"
        repo.update_object(
            profile_id,
            object_id,
            object_state=next_state,
            process_end_ms=next_end,
            extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
        )
        return

    # Transitioning from waiting (`4`/`5`) back to standby (`2`) preserves any
    # next order pre-generated during cooldown (`libaCity.so` 0x015a4100 does not
    # reset_order on 4/5 -> 2 arrival).
    repo.update_object(
        profile_id,
        object_id,
        object_state="2",
        process_end_ms=0,
    )


def handle_shipping_resources_generate(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    item_id = str(cmd.get("item_id") or "").strip()
    ship_name = str(cmd.get("ship_name") or "").strip()
    row = _find_ship_row(repo, catalog, ctx.profile_id, item_id, ship_name)
    if row is None:
        ensure_industrial_port_ships(repo, catalog, ctx.profile_id)
        row = _find_ship_row(repo, catalog, ctx.profile_id, item_id, ship_name)
    if row is None:
        return {"status": "object_not_found", "item_id": item_id, "needs_resync": True}

    row = clock.settle_if_due(ctx.profile_id, row, ctx.cmd_now_ms)
    ship_id = str(row["object_id"])
    ship_type = str(row["type_name"])
    extra = json.loads(row["extra_attrs_json"] or "{}")
    existing_order = extra.get(INDUSTRIAL_SHIP_ORDER_ATTR)
    if str(row["object_state"]) == "3" and isinstance(existing_order, dict) and existing_order.get("slots"):
        return {
            "status": "shipping_order_existing",
            "item_id": ship_id,
            "ship_name": ship_type,
            "shipping_resources_sync_required": True,
        }

    # 4.07's `update_shipping_resources()` calls `shipping_resources_generate` for
    # every ship with `has_order == false`, including ships currently sailing out
    # (`state='4'`) or returning after skip (`state='5'`). Pre-generating the next
    # order while preserving `object_state` and `process_end_ms` prevents the client
    # from re-requesting in a loop and readies the next order upon dock arrival.
    seq = safe_int(extra.get(INDUSTRIAL_SHIP_SEQ_ATTR), 0) + 1
    order = generate_ship_order(repo, catalog, ctx.profile_id, ship_type, seq)
    extra[INDUSTRIAL_SHIP_ORDER_ATTR] = order
    extra[INDUSTRIAL_SHIP_SEQ_ATTR] = seq
    repo.update_object(
        ctx.profile_id,
        ship_id,
        extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
    )
    return {
        "status": "shipping_order_generated",
        "item_id": ship_id,
        "ship_name": ship_type,
        "slots": len(order["slots"]),
        "shipping_resources_sync_required": True,
    }


def handle_industrial_ship_activate(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    item_id = str(cmd.get("item_id") or "").strip()
    row = _find_ship_row(repo, catalog, ctx.profile_id, item_id)
    if row is None:
        return {"status": "object_not_found", "item_id": item_id, "needs_resync": True}

    row = clock.settle_if_due(ctx.profile_id, row, ctx.cmd_now_ms)
    ship_id = str(row["object_id"])
    extra = json.loads(row["extra_attrs_json"] or "{}")
    order = extra.get(INDUSTRIAL_SHIP_ORDER_ATTR)
    if str(row["object_state"]) == "3" and isinstance(order, dict) and order.get("slots"):
        return {
            "status": "industrial_ship_already_active",
            "item_id": ship_id,
            "process_end_ms": int(row["process_end_ms"] or 0),
            "shipping_resources_sync_required": True,
        }
    if (
        str(row["object_state"]) != "2"
        or not isinstance(order, dict)
        or not order.get("slots")
        or safe_int(order.get("time"), 0) <= 0
    ):
        return {
            "status": "rejected_ship_cannot_activate",
            "item_id": ship_id,
            "state": str(row["object_state"]),
            "needs_resync": True,
            "shipping_resources_sync_required": True,
        }

    order_sec = max(60, safe_int(order.get("time"), INDUSTRIAL_SHIP_ORDER_TIME_SEC))
    end_ms = ctx.cmd_now_ms + order_sec * 1000
    repo.update_object(
        ctx.profile_id,
        ship_id,
        object_state="3",
        process_end_ms=end_ms,
    )
    return {
        "status": "industrial_ship_activated",
        "item_id": ship_id,
        "process_end_ms": end_ms,
        "shipping_resources_sync_required": True,
    }


def handle_shipping_resources_load(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    ship_id_raw = str(cmd.get("ship_id") or cmd.get("item_id") or "").strip()
    slot_idx = safe_int(cmd.get("slot"), -1)
    buy_real = max(0, safe_int(cmd.get("buy_real"), 0))
    row = _find_ship_row(repo, catalog, ctx.profile_id, ship_id_raw)
    if row is None:
        return {"status": "object_not_found", "item_id": ship_id_raw, "needs_resync": True}

    row = clock.settle_if_due(ctx.profile_id, row, ctx.cmd_now_ms)
    ship_id = str(row["object_id"])
    extra = json.loads(row["extra_attrs_json"] or "{}")
    order = extra.get(INDUSTRIAL_SHIP_ORDER_ATTR)
    slots = order.get("slots") if isinstance(order, dict) else None
    if (
        str(row["object_state"]) != "3"
        or not isinstance(slots, list)
        or slot_idx < 0
        or slot_idx >= len(slots)
        or not isinstance(slots[slot_idx], dict)
    ):
        return {
            "status": "rejected_invalid_ship_slot",
            "item_id": ship_id,
            "slot": slot_idx,
            "needs_resync": True,
            "shipping_resources_sync_required": True,
        }

    slot = slots[slot_idx]
    if safe_int(slot.get("ok"), 0) > 0:
        return {
            "status": "shipping_slot_already_loaded",
            "item_id": ship_id,
            "slot": slot_idx,
            "shipping_resources_sync_required": True,
        }

    res_tid = slot.get("item_id")
    res_name = catalog.resolve_type_name(res_tid)
    if not res_name:
        return {"status": "rejected_unknown_resource", "item_id": ship_id, "needs_resync": True}

    need = max(1, safe_int(slot.get("quantity"), 1))
    have = repo.get_resource(ctx.profile_id, res_name)
    consume_qty = min(have, need)
    missing = need - consume_qty
    expected_gold = catalog.cost_buy_real_ex(res_name, missing)
    if buy_real != expected_gold:
        return {
            "status": "rejected_buy_real_mismatch",
            "item_id": ship_id,
            "slot": slot_idx,
            "expected_gold": expected_gold,
            "received_gold": buy_real,
            "needs_resync": True,
            "shipping_resources_sync_required": True,
        }
    profile = repo.require_profile(ctx.profile_id)
    if expected_gold > 0 and int(profile["gold"]) < expected_gold:
        return {
            "status": "rejected_not_enough_gold",
            "item_id": ship_id,
            "slot": slot_idx,
            "required_gold": expected_gold,
            "needs_resync": True,
            "shipping_resources_sync_required": True,
        }

    if expected_gold > 0:
        repo.deduct_currency(ctx.profile_id, gold=expected_gold, clamp=False)
    if consume_qty > 0:
        repo.consume_resource(ctx.profile_id, res_name, consume_qty)
    coins_gain = need * catalog.resource_pick_cost(res_name)
    if coins_gain > 0:
        repo.add_profile_rewards(ctx.profile_id, coins_delta=coins_gain)

    slot["ok"] = 1
    extra[INDUSTRIAL_SHIP_ORDER_ATTR] = order
    repo.update_object(
        ctx.profile_id,
        ship_id,
        extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
    )
    return {
        "status": "shipping_slot_loaded",
        "item_id": ship_id,
        "slot": slot_idx,
        "resource": res_name,
        "consumed": consume_qty,
        "gold_spent": expected_gold,
        "coins_gain": coins_gain,
        "shipping_resources_sync_required": True,
    }


def handle_industrial_ship_start(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    item_id = str(cmd.get("item_id") or "").strip()
    row = _find_ship_row(repo, catalog, ctx.profile_id, item_id)
    if row is None:
        return {"status": "object_not_found", "item_id": item_id, "needs_resync": True}

    row = clock.settle_if_due(ctx.profile_id, row, ctx.cmd_now_ms)
    ship_id = str(row["object_id"])
    ship_type = str(row["type_name"])
    extra = json.loads(row["extra_attrs_json"] or "{}")
    order = extra.get(INDUSTRIAL_SHIP_ORDER_ATTR)
    slots = order.get("slots") if isinstance(order, dict) else None
    if str(row["object_state"]) != "3" or not isinstance(order, dict) or not isinstance(slots, list) or not slots:
        return {
            "status": "rejected_ship_cannot_start",
            "item_id": ship_id,
            "state": str(row["object_state"]),
            "needs_resync": True,
            "shipping_resources_sync_required": True,
        }

    loaded = sum(1 for s in slots if isinstance(s, dict) and safe_int(s.get("ok"), 0) > 0)
    if loaded <= 0:
        return {
            "status": "rejected_ship_slots_empty",
            "item_id": ship_id,
            "needs_resync": True,
            "shipping_resources_sync_required": True,
        }

    all_loaded = loaded == len(slots)
    lic_gain, exp_gain = (0, 0)
    if all_loaded:
        lic_gain, exp_gain = _grant_order_rewards(repo, ctx.profile_id, order, ctx.now_sec)

    abandoned_ms, _ = catalog.industrial_ship_cooldowns_ms(ship_type)
    extra.pop(INDUSTRIAL_SHIP_ORDER_ATTR, None)
    repo.update_object(
        ctx.profile_id,
        ship_id,
        object_state="4",
        process_end_ms=ctx.cmd_now_ms + abandoned_ms,
        extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
    )
    return {
        "status": "industrial_ship_started",
        "item_id": ship_id,
        "order_complete": all_loaded,
        "license_gain": lic_gain,
        "exp_gain": exp_gain,
        "barn_sync_required": lic_gain > 0,
        "shipping_resources_sync_required": True,
    }


def handle_industrial_ship_skip(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    item_id = str(cmd.get("item_id") or "").strip()
    row = _find_ship_row(repo, catalog, ctx.profile_id, item_id)
    if row is None:
        return {"status": "object_not_found", "item_id": item_id, "needs_resync": True}

    row = clock.settle_if_due(ctx.profile_id, row, ctx.cmd_now_ms)
    ship_id = str(row["object_id"])
    ship_type = str(row["type_name"])
    extra = json.loads(row["extra_attrs_json"] or "{}")
    order = extra.get(INDUSTRIAL_SHIP_ORDER_ATTR)
    slots = order.get("slots") if isinstance(order, dict) else None
    if str(row["object_state"]) != "3" or not isinstance(order, dict) or not isinstance(slots, list):
        return {
            "status": "rejected_ship_cannot_skip",
            "item_id": ship_id,
            "state": str(row["object_state"]),
            "needs_resync": True,
            "shipping_resources_sync_required": True,
        }

    loaded = sum(1 for s in slots if isinstance(s, dict) and safe_int(s.get("ok"), 0) > 0)
    if loaded > 0:
        return {
            "status": "rejected_ship_slots_not_empty",
            "item_id": ship_id,
            "needs_resync": True,
            "shipping_resources_sync_required": True,
        }

    _, dirty_ms = catalog.industrial_ship_cooldowns_ms(ship_type)
    extra.pop(INDUSTRIAL_SHIP_ORDER_ATTR, None)
    repo.update_object(
        ctx.profile_id,
        ship_id,
        object_state="5",
        process_end_ms=ctx.cmd_now_ms + dirty_ms,
        extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
    )
    return {
        "status": "industrial_ship_skipped",
        "item_id": ship_id,
        "shipping_resources_sync_required": True,
    }


def handle_industrial_ship_force(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    item_id = str(cmd.get("item_id") or "").strip()
    row = _find_ship_row(repo, catalog, ctx.profile_id, item_id)
    if row is None:
        return {"status": "object_not_found", "item_id": item_id, "needs_resync": True}

    row = clock.settle_if_due(ctx.profile_id, row, ctx.cmd_now_ms)
    ship_id = str(row["object_id"])
    state = str(row["object_state"])
    if state == "2":
        return {"status": "industrial_ship_already_standby", "item_id": ship_id}
    if state not in {"4", "5"}:
        return {
            "status": "rejected_ship_not_waiting",
            "item_id": ship_id,
            "state": state,
            "needs_resync": True,
        }

    rem_ms = max(0, int(row["process_end_ms"] or 0) - ctx.cmd_now_ms)
    cost = catalog.force_gold_cost(rem_ms, "contract_force")
    profile = repo.require_profile(ctx.profile_id)
    if cost > 0 and int(profile["gold"]) < cost:
        return {
            "status": "rejected_not_enough_gold",
            "item_id": ship_id,
            "required_gold": cost,
            "needs_resync": True,
        }

    if cost > 0:
        repo.deduct_currency(ctx.profile_id, gold=cost, clamp=False)
    extra = json.loads(row["extra_attrs_json"] or "{}")
    extra.pop(INDUSTRIAL_SHIP_ORDER_ATTR, None)
    repo.update_object(
        ctx.profile_id,
        ship_id,
        object_state="2",
        process_end_ms=0,
        extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
    )
    return {
        "status": "industrial_ship_forced",
        "item_id": ship_id,
        "gold_spent": cost,
        "shipping_resources_sync_required": True,
    }


def register_industrial_port_ops(registry: dict[str, Any]) -> None:
    registry.update(
        {
            "shipping_resources_generate": handle_shipping_resources_generate,
            "industrial_ship_activate": handle_industrial_ship_activate,
            "shipping_resources_load": handle_shipping_resources_load,
            "industrial_ship_start": handle_industrial_ship_start,
            "industrial_ship_skip": handle_industrial_ship_skip,
            "industrial_ship_force": handle_industrial_ship_force,
        }
    )
