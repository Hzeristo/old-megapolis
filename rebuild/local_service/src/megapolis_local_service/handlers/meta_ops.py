from __future__ import annotations

import json
from typing import Any

from ..catalog import CatalogRegistry
from ..clock import ClockAndTimerEngine
from ..models import CURRENCY_BARN_KEYS, CommandContext, safe_int, sqc_roll_in_range
from ..repository import CityRepository


def ensure_railway_event(repo: CityRepository, profile_id: str, level: int, now_sec: int) -> bool:
    # city_quests_407.yml defines 73000 as a forced-start event at level 24.
    return level >= 24 and repo.accept_quest(profile_id, "73000", now_sec)


def handle_quest_list_accept(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    raw_ids = cmd.get("ids") or cmd.get("quest_id") or ""
    ids = [q.strip() for q in str(raw_ids).split(",") if q.strip()]
    for qid in ids:
        repo.accept_quest(
            ctx.profile_id,
            qid,
            ctx.now_sec,
            allow_restart=catalog.is_repeatable_quest(qid),
        )
    return {"status": "quests_accepted", "count": len(ids)}


def handle_quest_inc_counter(
    repo: CityRepository,
    _catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    qid = str(cmd.get("quest_id") or "").strip()
    counter = str(cmd.get("counter") or "0").strip()
    delta = safe_int(cmd.get("count"), 1)
    if not qid:
        return {"status": "ignored"}
    val = repo.increment_quest_counter(ctx.profile_id, qid, counter, delta, ctx.now_sec)
    return {"status": "quest_counter_updated", "quest_id": qid, "counter": counter, "value": val}


def _evaluate_quest_reward_blocks(
    repo: CityRepository,
    catalog: CatalogRegistry,
    profile_id: str,
    blocks: list[dict[str, Any]],
    cmd: dict[str, Any],
) -> tuple[dict[str, int], dict[str, int], list[str], int, bool]:
    """Evaluate 4.07 quest reward blocks faithfully (`0x01981a0c`, `0x019851f4`, `0x01985296`).

    Returns `(rewards, consumptions, reset_items, new_roll_counter, roll_counter_changed)`.
    """
    rewards: dict[str, int] = {}
    consumptions: dict[str, int] = {}
    reset_items: list[str] = []
    if not blocks:
        return rewards, consumptions, reset_items, 0, False

    profile = repo.require_profile(profile_id)
    level = max(1, int(profile["level"] or 1))
    respect = max(0, int(profile["respect"] or 0))
    unlocked_items = set(json.loads(profile["unlocked_items_json"] or "[]"))

    orig_rc = max(0, int(profile["roll_counter"] or 0))
    cur_rc = orig_rc
    raw_client_rc = str(cmd.get("roll_counter") or "").strip()
    if raw_client_rc.isdigit():
        client_rc = int(raw_client_rc)
        if client_rc > cur_rc:
            cur_rc = client_rc

    active_quest_tags: set[str] | None = None
    if any(b.get("enable_by_quest_tag") for b in blocks):
        active_quest_tags = set()
        for row in repo.list_all_objects(profile_id):
            tname = str(row["type_name"] or "").strip()
            if not tname:
                continue
            active_quest_tags.add(tname)
            for tag in catalog.object_quest_tags(tname):
                active_quest_tags.add(tag)

    for block in blocks:
        req_enable_by = str(block.get("enable_by") or "").strip()
        if req_enable_by and req_enable_by not in unlocked_items:
            continue
        req_unlocker = str(block.get("unlocker") or "").strip()
        if req_unlocker and req_unlocker in unlocked_items:
            continue
        req_qtag = str(block.get("enable_by_quest_tag") or "").strip()
        if req_qtag and (active_quest_tags is None or req_qtag not in active_quest_tags):
            continue

        roll_max = int(block.get("roll") or 0)
        if roll_max > 0:
            roll_val = sqc_roll_in_range(1, roll_max, cur_rc, profile_id)
            cur_rc += 1
        else:
            roll_val = 0

        for item_spec in block.get("items") or ():
            iname = str(item_spec.get("item") or "").strip()
            if not iname:
                continue
            if roll_max > 0:
                min_v = int(item_spec.get("min_value") or 0)
                max_v = int(item_spec.get("max_value") or 0)
                if (min_v > 0 or max_v > 0) and not (min_v <= roll_val <= max_v):
                    continue
            item_enable = str(item_spec.get("enable_by") or "").strip()
            if item_enable and item_enable not in unlocked_items:
                continue
            item_unlocker = str(item_spec.get("unlocker") or "").strip()
            if item_unlocker and item_unlocker in unlocked_items:
                continue
            min_lvl = item_spec.get("min_level")
            if min_lvl is not None and level < int(min_lvl):
                continue
            max_lvl = item_spec.get("max_level")
            if max_lvl is not None and level > int(max_lvl):
                continue
            min_resp = item_spec.get("min_respect")
            if min_resp is not None and respect < int(min_resp):
                continue
            max_resp = item_spec.get("max_respect")
            if max_resp is not None and respect > int(max_resp):
                continue

            min_q = int(item_spec.get("min_quantity") or 0)
            max_q = (
                int(item_spec["max_quantity"])
                if item_spec.get("max_quantity") is not None
                else min_q
            )
            if max_q > min_q:
                qty = sqc_roll_in_range(min_q, max_q, cur_rc, profile_id)
                cur_rc += 1
            else:
                qty = min_q

            if item_spec.get("reset_quantity") and qty <= 0:
                if iname not in reset_items:
                    reset_items.append(iname)
            elif qty > 0:
                rewards[iname] = rewards.get(iname, 0) + qty
            elif qty < 0:
                consumptions[iname] = consumptions.get(iname, 0) + (-qty)

    return rewards, consumptions, reset_items, cur_rc, (cur_rc != orig_rc)


def handle_quest_complete(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    qid = str(cmd.get("quest_id") or "").strip()
    if not qid:
        return {"status": "ignored"}
    repeatable = catalog.is_repeatable_quest(qid)
    newly_completed = repo.complete_quest(ctx.profile_id, qid, ctx.now_sec, repeatable=repeatable)
    if not newly_completed:
        return {"status": "quest_already_completed", "quest_id": qid}

    expired = str(cmd.get("expired") or "").strip().lower() in {"1", "true"}
    blocks = catalog.quest_reward_blocks(qid, expired=expired)
    rewards, consumptions, reset_items, new_rc, rc_changed = _evaluate_quest_reward_blocks(
        repo, catalog, ctx.profile_id, blocks, cmd
    )

    barn_changed = False
    reset_resources: dict[str, int] = {}
    if rewards:
        coins_delta = int(rewards.get("coins") or 0)
        gold_delta = int(rewards.get("gold") or 0)
        exp_delta = int(rewards.get("exp") or 0)
        respect_delta = int(rewards.get("respect") or 0)
        pop_delta = int(rewards.get("population") or 0)
        pop_val: int | None = None
        if pop_delta > 0:
            profile = repo.require_profile(ctx.profile_id)
            cur_pop = int(profile["population"] or 0)
            max_pop = int(profile["max_population"] or 0)
            pop_val = max(cur_pop, min(max_pop, cur_pop + pop_delta)) if max_pop > 0 else (cur_pop + pop_delta)
        if coins_delta or gold_delta or exp_delta or respect_delta or pop_val is not None:
            repo.add_profile_rewards(
                ctx.profile_id,
                coins_delta=coins_delta,
                gold_delta=gold_delta,
                exp_delta=exp_delta,
                respect_delta=respect_delta,
                population_value=pop_val,
            )
        for iname, qty in rewards.items():
            if iname in CURRENCY_BARN_KEYS or qty <= 0:
                continue
            if (
                iname.startswith("unlock_")
                or "_unlock" in iname
                or catalog.superclass(iname) == "city_unlocker_object_base"
            ):
                repo.add_unlocked_item(ctx.profile_id, iname)
            elif catalog.is_room_resource(iname):
                repo.add_resource(ctx.profile_id, iname, qty)
            else:
                repo.add_barn_item(ctx.profile_id, iname, qty, now_sec=ctx.now_sec)
                barn_changed = True
    if reset_items:
        for iname in reset_items:
            if iname in CURRENCY_BARN_KEYS:
                continue
            cur_res = repo.get_resource(ctx.profile_id, iname)
            if catalog.is_room_resource(iname) or cur_res > 0:
                repo.set_resource(ctx.profile_id, iname, 0)
                reset_resources[iname] = cur_res
            else:
                existing_barn = repo.get_barn_item(ctx.profile_id, iname)
                cur_barn = int(existing_barn["quantity"]) if existing_barn is not None else 0
                if cur_barn > 0 and repo.consume_barn_item(
                    ctx.profile_id, iname, cur_barn, now_sec=ctx.now_sec
                ):
                    barn_changed = True
    if consumptions:
        for iname, qty in consumptions.items():
            if iname in CURRENCY_BARN_KEYS or qty <= 0:
                continue
            if catalog.is_room_resource(iname):
                cur_res = repo.get_resource(ctx.profile_id, iname)
                repo.set_resource(ctx.profile_id, iname, max(0, cur_res - qty))
            elif repo.consume_barn_item(ctx.profile_id, iname, qty, now_sec=ctx.now_sec):
                barn_changed = True
    if rc_changed:
        repo.set_roll_counter(ctx.profile_id, new_rc)

    result: dict[str, Any] = {"status": "quest_completed", "quest_id": qid, "rewards": rewards}
    if consumptions:
        result["consumed"] = consumptions
    if reset_resources:
        result["reset_resources"] = reset_resources
    if rc_changed:
        result["roll_counter"] = new_rc
    if barn_changed:
        result["barn_sync_required"] = True
    return result


def handle_quest_reject(
    repo: CityRepository,
    _catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    qid = str(cmd.get("quest_id") or "").strip()
    if not qid:
        return {"status": "ignored"}
    removed = repo.reject_quest(ctx.profile_id, qid)
    return {"status": "quest_rejected" if removed else "quest_not_removed", "quest_id": qid}


def handle_set_quest_order(
    repo: CityRepository,
    _catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    raw_order = str(cmd.get("order") or "").strip()
    if not raw_order:
        return {"status": "quest_order_empty"}
    orders: dict[str, int] = {}
    for entry in raw_order.split(","):
        if ":" not in entry:
            continue
        qid, _, raw_idx = entry.partition(":")
        qid_clean = qid.strip()
        if not qid_clean:
            continue
        idx = safe_int(raw_idx, -1)
        if idx >= 0:
            orders[qid_clean] = idx
    count = repo.set_quest_orders(ctx.profile_id, orders, ctx.now_sec) if orders else 0
    return {"status": "quest_order_saved", "count": count}


def handle_level_up(
    repo: CityRepository,
    _catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    _cmd: dict[str, Any],
) -> dict[str, Any]:
    result = repo.apply_level_up(ctx.profile_id)
    if ensure_railway_event(repo, ctx.profile_id, result["level"], ctx.now_sec):
        result["field_sync_required"] = True
    return {"status": "level_up", **result}


def handle_save_settings(
    repo: CityRepository,
    _catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    raw = str(cmd.get("settings") or "").strip()
    if not raw:
        return {"status": "settings_empty"}
    try:
        incoming = json.loads(raw)
        if isinstance(incoming, dict):
            repo.update_settings(ctx.profile_id, incoming)
    except json.JSONDecodeError:
        pass
    return {"status": "settings_saved"}


def register_meta_ops(registry: dict[str, Any]) -> None:
    registry.update(
        {
            "quest_list_accept": handle_quest_list_accept,
            "quest_accept": handle_quest_list_accept,
            "quest_inc_counter": handle_quest_inc_counter,
            "quest_complete": handle_quest_complete,
            "quest_reject": handle_quest_reject,
            "set_quest_order": handle_set_quest_order,
            "level_up": handle_level_up,
            "save_settings": handle_save_settings,
        }
    )
