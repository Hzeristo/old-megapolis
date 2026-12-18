from __future__ import annotations

import json
from typing import Any

from ..catalog import CatalogRegistry
from ..clock import ClockAndTimerEngine
from ..models import CURRENCY_BARN_KEYS, CommandContext, safe_int
from ..repository import CityRepository


def ensure_railway_event(repo: CityRepository, profile_id: str, level: int, now_sec: int) -> bool:
    # city_quests_407.yml defines 73000 as a forced-start event at level 24.
    return level >= 24 and repo.accept_quest(profile_id, "73000", now_sec)


def handle_quest_list_accept(
    repo: CityRepository,
    _catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    raw_ids = cmd.get("ids") or cmd.get("quest_id") or ""
    ids = [q.strip() for q in str(raw_ids).split(",") if q.strip()]
    for qid in ids:
        repo.accept_quest(ctx.profile_id, qid, ctx.now_sec)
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
    newly_completed = repo.complete_quest(ctx.profile_id, qid, ctx.now_sec)
    if not newly_completed:
        return {"status": "quest_already_completed", "quest_id": qid}

    expired = str(cmd.get("expired") or "").strip().lower() in {"1", "true"}
    rewards, consumptions = catalog.quest_reward_spec(qid, expired=expired)
    barn_changed = False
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
            else:
                repo.add_barn_item(ctx.profile_id, iname, qty, now_sec=ctx.now_sec)
                barn_changed = True
    if consumptions:
        for iname, qty in consumptions.items():
            if iname in CURRENCY_BARN_KEYS or qty <= 0:
                continue
            if repo.consume_barn_item(ctx.profile_id, iname, qty, now_sec=ctx.now_sec):
                barn_changed = True
    result: dict[str, Any] = {"status": "quest_completed", "quest_id": qid, "rewards": rewards}
    if consumptions:
        result["consumed"] = consumptions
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
