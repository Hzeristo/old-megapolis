from __future__ import annotations

import json
from typing import Any

from ..catalog import CatalogRegistry
from ..clock import ClockAndTimerEngine
from ..models import CommandContext, safe_int
from ..repository import CityRepository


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
    _catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    qid = str(cmd.get("quest_id") or "").strip()
    if not qid:
        return {"status": "ignored"}
    repo.complete_quest(ctx.profile_id, qid, ctx.now_sec)
    return {"status": "quest_completed", "quest_id": qid}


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
            "save_settings": handle_save_settings,
        }
    )
