from __future__ import annotations

import json
from typing import Any

from ..catalog import CatalogRegistry
from ..classic_407 import HIDDEN_407_OBJECTS, SHIP_RESCUE_DEPARTED, SHIP_RESCUE_LIGHTHOUSE
from ..clock import ClockAndTimerEngine
from ..models import CONTRACT_VISITORS_ATTR, WAREHOUSE_TYPE_NAMES, CommandContext, parse_bool_flag, safe_int
from ..repository import CityRepository
from .endgame_ops import accrue_signal_tower_from_house_pick
from .expand_room_ops import apply_expand, apply_room_unlocker, unlock_zones_for_object


def reject_hidden_object(type_name: str) -> dict[str, Any] | None:
    """Reject stale 4.07 placements before spending currency or inventory."""
    if type_name in HIDDEN_407_OBJECTS:
        return {"status": "unsupported_object", "type_name": type_name, "needs_resync": True}
    return None


def insert_legacy_object(
    repo: CityRepository,
    catalog: CatalogRegistry,
    ctx: CommandContext,
    type_name: str,
    x: int,
    y: int,
    rotation: int,
    *,
    requested_id: str | None = None,
    charge_cost: bool = True,
    from_shed: bool = False,
) -> str:
    info = catalog.get_item(type_name)
    # Negative client handles must never become SQLite / XML object IDs.
    obj_id = repo.allocate_object_id(
        ctx.profile_id, None if requested_id and requested_id.startswith("-") else requested_id
    )

    if charge_cost and not from_shed and type_name != "free_road":
        cost_coins = max(0, int(info.get("cost_buy_game") or 0))
        cost_gold = max(0, int(info.get("cost_buy_real") or 0))
        if cost_coins or cost_gold:
            repo.deduct_currency(ctx.profile_id, coins=cost_coins, gold=cost_gold, clamp=True)

    superclass = catalog.superclass(type_name)
    build_ms = 0 if from_shed else max(0, int(info.get("time_build_length") or 0))
    max_pop_inc = max(0, int(info.get("max_population_increase") or 0))
    pop_inc = max(0, int(info.get("population_increase") or 0))
    build_exp = 0 if (from_shed or type_name == "free_road") else max(0, int(info.get("build_exp") or 0))

    max_pop_immediate = 0
    if build_ms > 0 and superclass not in {"road_object_base", "terrain_base"}:
        state = "1"
        process_end_ms = ctx.cmd_now_ms + build_ms
        output_fill = None
    elif type_name in WAREHOUSE_TYPE_NAMES:
        state = "2"
        process_end_ms = 0
        output_fill = repo.effective_shed_capacity(ctx.profile_id)
        max_pop_immediate = max_pop_inc
    elif catalog.is_leisure(type_name):
        state = "5"
        process_end_ms = 0
        output_fill = max_pop_inc or 250
        max_pop_immediate = max_pop_inc
    elif catalog.is_house(type_name):
        state = "2"
        process_end_ms = 0
        output_fill = pop_inc or 10
    elif catalog.is_drilling_station(type_name):
        state = "3"
        process_end_ms = ctx.cmd_now_ms + catalog.drilling_spec(type_name)["stage_length_sec"] * 1000
        output_fill = None
        max_pop_immediate = max_pop_inc
    else:
        state = "2"
        process_end_ms = 0
        output_fill = max_pop_inc if max_pop_inc > 0 else None
        max_pop_immediate = max_pop_inc

    if build_exp > 0 or max_pop_immediate > 0:
        repo.add_profile_rewards(
            ctx.profile_id,
            exp_delta=build_exp,
            max_population_delta=max_pop_immediate,
        )

    repo.upsert_object(
        ctx.profile_id,
        obj_id,
        room_id=ctx.room_id,
        type_name=type_name,
        x=x,
        y=y,
        level=1,
        object_state=state,
        rotation=rotation,
        output_fill=output_fill,
        input_fill=None,
        process_end_ms=process_end_ms,
    )
    if state == "2" and not from_shed and catalog.is_city_hall(type_name):
        bonus = catalog.city_hall_auto_present()
        if bonus > 0:
            repo.grant_initial_city_hall_auto(ctx.profile_id, bonus)
    return obj_id


def placement_result(
    ctx: CommandContext, obj_id: str, x: int, y: int, requested_id: str | None
) -> dict[str, Any]:
    placement: dict[str, Any] = {"object_id": obj_id, "room_id": ctx.room_id, "x": x, "y": y}
    if requested_id and requested_id.startswith("-"):
        placement["temporary_id"] = requested_id
    return placement


def handle_pick_house(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    row: Any,
    cmd: dict[str, Any] | None = None,
) -> dict[str, Any]:
    item_id = str(row["object_id"])
    info = catalog.get_item(str(row["type_name"]))
    state = str(row["object_state"])
    process_end_ms = int(row["process_end_ms"] or 0)
    output_fill = int(row["output_fill"] or 0)
    if state != "2" or output_fill <= 0 or process_end_ms > ctx.cmd_now_ms:
        return {
            "status": "rejected_cooldown",
            "item_id": item_id,
            "state": state,
            "remaining_ms": max(0, process_end_ms - ctx.cmd_now_ms),
            "needs_resync": True,
        }
    stage_ms = max(1000, int(info.get("stage_length") or 300000))
    exp_gain = max(0, int(info.get("exp") or 1))
    profile = repo.require_profile(ctx.profile_id)
    cur_pop = int(profile["population"])
    max_pop = int(profile["max_population"])
    new_pop = min(max_pop, cur_pop + output_fill) if max_pop > 0 else cur_pop + output_fill
    repo.add_profile_rewards(ctx.profile_id, exp_delta=exp_gain, population_value=new_pop)
    auto_cost = max(0, safe_int((cmd or {}).get("auto"), 0))
    if auto_cost > 0:
        repo.adjust_auto_operations(ctx.profile_id, -auto_cost, mark_initialized=True)
    repo.update_object(
        ctx.profile_id,
        item_id,
        object_state="3",
        output_fill=0,
        process_end_ms=ctx.cmd_now_ms + stage_ms,
    )
    tower_credit = accrue_signal_tower_from_house_pick(
        repo,
        catalog,
        ctx.profile_id,
        int(row["room_id"]),
        output_fill,
        cmd or {},
    )
    out: dict[str, Any] = {
        "status": "picked",
        "item_id": item_id,
        "population_gain": new_pop - cur_pop,
        "exp_gain": exp_gain,
        "cooldown_ms": stage_ms,
    }
    if auto_cost > 0:
        out["auto_spent"] = auto_cost
    if tower_credit is not None:
        out["signal_tower_credit"] = tower_credit
    return out


def handle_clean(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    item_id = str(cmd.get("item_id") or "").strip()
    if not item_id:
        return {"status": "ignored_no_item_id"}
    row = repo.get_object(ctx.profile_id, item_id)
    if row is None:
        return {"status": "object_not_found", "item_id": item_id}
    row = clock.settle_if_due(ctx.profile_id, row, ctx.cmd_now_ms)

    type_name = str(row["type_name"])
    info = catalog.get_item(type_name)
    state = str(row["object_state"])
    process_end_ms = int(row["process_end_ms"] or 0)
    if state != "5" or process_end_ms > ctx.cmd_now_ms:
        return {
            "status": "rejected_cooldown",
            "item_id": item_id,
            "state": state,
            "remaining_ms": max(0, process_end_ms - ctx.cmd_now_ms),
            "needs_resync": True,
        }
    if row["contract_id"] or catalog.is_contract_factory(type_name):
        # Cleaning an abandoned/expired contract (`state == '5'`) resets the
        # factory/airplane directly back to standby (`state == '2'`).
        extra = json.loads(row["extra_attrs_json"] or "{}")
        extra.pop("route", None)
        extra.pop("route_stops", None)
        extra.pop("man_hour", None)
        extra.pop(CONTRACT_VISITORS_ATTR, None)
        repo.update_object(
            ctx.profile_id,
            item_id,
            object_state="2",
            output_fill=None,
            contract_id=None,
            process_end_ms=0,
            extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
        )
        out_clean: dict[str, Any] = {
            "status": "cleaned_abandoned_contract",
            "item_id": item_id,
        }
        if promoted := repo.promote_idle_room0_new_airport_plane(ctx.profile_id, item_id):
            out_clean["upgraded_to"] = promoted
            out_clean["field_sync_required"] = True
        return out_clean
    cooldown_ms = max(1000, int(info.get("abandoned_length") or 300000))
    coins_gain = max(0, int(info.get("extra_coins") or 5))
    if catalog.is_leisure(type_name):
        tax = int(repo.require_profile(ctx.profile_id)["tax"])
        coins_gain += coins_gain * tax // 100
    exp_gain = max(0, int(info.get("exp") or 1))
    repo.add_profile_rewards(ctx.profile_id, coins_delta=coins_gain, exp_delta=exp_gain)
    auto_cost = max(0, safe_int(cmd.get("auto"), 0))
    if auto_cost > 0:
        repo.adjust_auto_operations(ctx.profile_id, -auto_cost, mark_initialized=True)
    repo.update_object(
        ctx.profile_id,
        item_id,
        object_state="4",
        process_end_ms=ctx.cmd_now_ms + cooldown_ms,
    )
    out: dict[str, Any] = {
        "status": "cleaned",
        "item_id": item_id,
        "coins_gain": coins_gain,
        "exp_gain": exp_gain,
        "cooldown_ms": cooldown_ms,
    }
    if auto_cost > 0:
        out["auto_spent"] = auto_cost
    return out


def handle_mass_tick(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    raw_ids = str(cmd.get("item_ids") or cmd.get("item_id") or "").strip()
    ids = [tok.strip() for tok in raw_ids.split(",") if tok.strip()]
    settled: list[str] = []
    not_ready: list[str] = []
    unlocked_zones: list[dict[str, Any]] = []
    for item_id in ids:
        row = repo.get_object(ctx.profile_id, item_id)
        if row is None:
            continue
        process_end_ms = int(row["process_end_ms"] or 0)
        if 0 < process_end_ms <= ctx.cmd_now_ms:
            newly_unlocked = clock.settle_object(ctx.profile_id, row) or []
            settled.append(item_id)
            if newly_unlocked:
                unlocked_zones.extend(newly_unlocked)
        elif process_end_ms > ctx.cmd_now_ms:
            not_ready.append(item_id)
    out: dict[str, Any] = {"status": "ticked", "settled": settled, "not_ready": not_ready}
    if unlocked_zones:
        out["unlocked_zones"] = unlocked_zones
        out["field_sync_required"] = True
    return out


def handle_create(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    type_name = catalog.resolve_type_name(cmd.get("klass") or cmd.get("type") or cmd.get("obj_type"))
    if not type_name:
        return {"status": "ignored_no_type"}
    if rejection := reject_hidden_object(type_name):
        return rejection
    if type_name == SHIP_RESCUE_LIGHTHOUSE:
        return {"status": "requires_inventory_placement", "type_name": type_name, "needs_resync": True}
    if catalog.is_expand(type_name):
        return apply_expand(repo, catalog, ctx, type_name, cmd)
    if catalog.room_for_unlocker(type_name) is not None:
        return apply_room_unlocker(repo, catalog, ctx, type_name)
    if catalog.is_automate(type_name):
        # 4.07 `sqc_automate_base` (`0x0148d0f8`) credits `country/@auto` from
        # ABBA2 key 3 without placing any object on `<field>`.
        info = catalog.get_item(type_name)
        cost_coins = max(0, int(info.get("cost_buy_game") or 0))
        cost_gold = max(0, int(info.get("cost_buy_real") or 0))
        spent_coins, spent_gold = repo.deduct_currency(
            ctx.profile_id, coins=cost_coins, gold=cost_gold, clamp=True
        )
        exp_gain = max(0, int(info.get("build_exp") or 0))
        if exp_gain > 0:
            repo.add_profile_rewards(ctx.profile_id, exp_delta=exp_gain)
        auto_gain = catalog.automate_count(type_name)
        new_auto = repo.adjust_auto_operations(ctx.profile_id, auto_gain, mark_initialized=True)
        return {
            "status": "automate_purchased",
            "type_name": type_name,
            "spent_coins": spent_coins,
            "spent_gold": spent_gold,
            "exp_gain": exp_gain,
            "auto_gain": auto_gain,
            "auto_operations": new_auto,
        }
    instant_spec = catalog.instant_contract_create_spec(type_name)
    if instant_spec is not None:
        spent_coins, spent_gold = repo.deduct_currency(
            ctx.profile_id,
            coins=instant_spec["coins_cost"],
            gold=instant_spec["gold_cost"],
            clamp=True,
        )
        if instant_spec["exp_gain"] > 0:
            repo.add_profile_rewards(ctx.profile_id, exp_delta=instant_spec["exp_gain"])
        for item_key, qty in instant_spec["barn_items"].items():
            repo.add_barn_item(ctx.profile_id, item_key, qty, now_sec=ctx.now_sec)
        for unlock_key in instant_spec["unlocks"]:
            repo.add_unlocked_item(ctx.profile_id, unlock_key)
        return {
            "status": "contract_purchased",
            "type_name": type_name,
            "spent_coins": spent_coins,
            "spent_gold": spent_gold,
            "exp_gain": instant_spec["exp_gain"],
            "barn_items": dict(instant_spec["barn_items"]),
            "field_sync_required": True,
        }
    if "coords" in cmd and "," in str(cmd["coords"]):
        xs, ys = str(cmd["coords"]).split(",", 1)
        x, y = safe_int(xs), safe_int(ys)
    else:
        x, y = safe_int(cmd.get("x")), safe_int(cmd.get("y"))
    if type_name == SHIP_RESCUE_DEPARTED or (
        type_name == "ship_event_stage1"
        and repo.find_object_at(ctx.profile_id, x, y, type_name=SHIP_RESCUE_DEPARTED, room_id=ctx.room_id)
    ):
        return {"status": "ship_already_departed", "field_sync_required": True}
    rotation = parse_bool_flag(cmd.get("rotation"))
    requested_id = str(cmd.get("item_id") or cmd.get("new_id") or cmd.get("id") or "").strip()
    # The client also emits create for extras already spawned by a zone
    # unlock. Only deduplicate the configured room/type/position combination.
    if catalog.is_zone_extra(ctx.room_id, type_name, x, y):
        existing = repo.find_object_at(ctx.profile_id, x, y, type_name=type_name, room_id=ctx.room_id)
        if existing is not None:
            return {
                "status": "already_placed", "type_name": type_name, "field_sync_required": True,
                **placement_result(ctx, str(existing["object_id"]), x, y, requested_id),
            }
    auto_max_plane_base: str | None = None
    if (
        ctx.room_id == 0
        and (plane_base := repo.new_airport_plane_base(type_name)) is not None
        and repo.is_room0_new_airport_plane_unlocked(ctx.profile_id, type_name, require_place_stage=False)
    ):
        max_plane_type = f"{plane_base}_stage5"
        existing_plane = repo.find_object_at(
            ctx.profile_id, x, y, type_name=max_plane_type, room_id=0
        )
        if existing_plane is not None:
            return {
                "status": "already_placed",
                "type_name": max_plane_type,
                "field_sync_required": True,
                **placement_result(ctx, str(existing_plane["object_id"]), x, y, requested_id),
            }
        auto_max_plane_base = plane_base
    if ctx.room_id == 1:
        info = catalog.get_item(type_name)
        if info.get("mining_tags") or info.get("railway_station_tag") == "mining_logistics_center":
            clock.bank_mining_station_stock(ctx.profile_id, ctx.now_sec)
    obj_id = insert_legacy_object(
        repo,
        catalog,
        ctx,
        type_name,
        x,
        y,
        rotation,
        requested_id=requested_id or None,
    )
    stored_type = type_name
    if auto_max_plane_base is not None:
        stored_type = f"{auto_max_plane_base}_stage5"
        repo.update_object(
            ctx.profile_id,
            obj_id,
            type_name=stored_type,
            level=6,
            rotation=0,
            object_state="2",
            input_fill=None,
            output_fill=None,
            process_end_ms=0,
        )
        repo.mark_migration_applied(
            ctx.profile_id,
            f"{repo._ROOM0_NEW_AIRPORT_PLANE_MIGRATION_PREFIX}{auto_max_plane_base}",
        )
    created_row = repo.get_object(ctx.profile_id, obj_id)
    unlocked_zones: list[dict[str, Any]] = []
    prebuilt_planes: list[str] = []
    if created_row is not None and str(created_row["object_state"]) != "1":
        if ctx.room_id == 0 and repo.is_new_airport_plane_unlock_trigger(stored_type):
            plane_res = repo.ensure_room0_new_airport_planes_maxed(ctx.profile_id)
            prebuilt_planes = plane_res["spawned"] + plane_res["upgraded"]
        unlocked_zones = unlock_zones_for_object(repo, catalog, ctx.profile_id, ctx.room_id, stored_type)
    out: dict[str, Any] = {
        "status": "created",
        **placement_result(ctx, obj_id, x, y, requested_id),
        "type_name": stored_type,
        "field_sync_required": True,
    }
    if prebuilt_planes:
        out["prebuilt_new_airport_planes"] = prebuilt_planes
    if unlocked_zones:
        out["unlocked_zones"] = unlocked_zones
    return out


def handle_mass_create(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    klasses = [k.strip() for k in str(cmd.get("klasses") or "").split(",") if k.strip()]
    raw_coords = [c.strip() for c in str(cmd.get("coords") or "").split(";") if c.strip()]
    rotations = [r.strip() for r in str(cmd.get("rotations") or "").split(",")] if cmd.get("rotations") else []
    raw_ids = [i.strip() for i in str(cmd.get("ids") or cmd.get("item_ids") or "").split(",") if i.strip()]
    created: list[dict[str, Any]] = []
    rejected: list[str] = []
    for idx, (klass, coord) in enumerate(zip(klasses, raw_coords)):
        if "," not in coord:
            continue
        xs, ys = coord.split(",", 1)
        x, y = safe_int(xs), safe_int(ys)
        rotation = parse_bool_flag(rotations[idx]) if idx < len(rotations) else 0
        resolved = catalog.resolve_type_name(klass)
        if resolved in HIDDEN_407_OBJECTS or resolved == SHIP_RESCUE_LIGHTHOUSE:
            rejected.append(resolved)
            continue
        # Avoid duplicating exact same tile when client auto-creates free_road tiles.
        if repo.find_object_at(ctx.profile_id, x, y, type_name=resolved, room_id=ctx.room_id) is not None:
            continue
        req_id = raw_ids[idx] if idx < len(raw_ids) else None
        obj_id = insert_legacy_object(repo, catalog, ctx, resolved, x, y, rotation, requested_id=req_id)
        created.append(placement_result(ctx, obj_id, x, y, req_id))
    return {
        "status": "mass_created",
        "count": len(created),
        "room_id": ctx.room_id,
        "placements": created,
        "field_sync_required": bool(created),
        **({"rejected_types": rejected, "needs_resync": True} if rejected else {}),
    }


def handle_move(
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
        return {"status": "object_not_found", "item_id": item_id, "needs_resync": True}
    if row["type_name"] == SHIP_RESCUE_LIGHTHOUSE:
        return {"status": "fixed_position", "item_id": item_id, "needs_resync": True}
    x = safe_int(cmd.get("x"))
    y = safe_int(cmd.get("y"))
    if "rotation" in cmd:
        repo.update_object(
            ctx.profile_id, item_id, x=x, y=y, rotation=parse_bool_flag(cmd.get("rotation"))
        )
    else:
        repo.update_object(ctx.profile_id, item_id, x=x, y=y)
    return {"status": "moved", "item_id": item_id, "x": x, "y": y}


def handle_sell(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    item_id = str(cmd.get("item_id") or "").strip()
    if not item_id:
        return {"status": "ignored_no_item_id"}
    row = repo.get_object(ctx.profile_id, item_id)
    if row is None:
        return {"status": "object_not_found", "item_id": item_id}
    info = catalog.get_item(str(row["type_name"]))
    if row["room_id"] == 1 and (
        info.get("mining_tags")
        or info.get("railway_station_tag") == "mining_logistics_center"
    ):
        clock.bank_mining_station_stock(ctx.profile_id, ctx.now_sec)
    refund = max(0, int(info.get("cost_sell_game") or 0))
    if refund:
        repo.add_profile_rewards(ctx.profile_id, coins_delta=refund)
    repo.delete_object(ctx.profile_id, item_id)
    return {"status": "sold", "item_id": item_id, "refund_coins": refund}


def handle_force_build(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    item_id = str(cmd.get("item_id") or "").strip()
    if not item_id:
        return {"status": "ignored_no_item_id"}
    row = repo.get_object(ctx.profile_id, item_id)
    if row is None:
        return {"status": "object_not_found", "item_id": item_id}
    if rejection := reject_hidden_object(str(row["type_name"])):
        return rejection
    gold_cost = max(0, safe_int(cmd.get("gold"), 0))
    if gold_cost:
        repo.deduct_currency(ctx.profile_id, gold=gold_cost, clamp=True)
    if str(row["object_state"]) == "1":
        unlocked_zones = clock.settle_object(ctx.profile_id, row) or []
        out: dict[str, Any] = {"status": "force_built", "item_id": item_id}
        if unlocked_zones:
            out["unlocked_zones"] = unlocked_zones
            out["field_sync_required"] = True
        return out
    return {"status": "force_build_noop", "item_id": item_id, "state": str(row["object_state"])}


def handle_set_io(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """Persist 4.07 `set_io` City Hall official hiring (`sqc_set_io_command_handler` 0x00cefe6c).

    Verified native XML <-> offset bindings (`0x01492e48`, `0x01492e4c`):
      - `in`  -> `input_fill`  (`[obj+76]`): Fiscal / Tax Agent (`"-1"` bot, `"0"` empty, or friend ID)
      - `out` -> `output_fill` (`[obj+72]`): Municipality Officer (`"-2"` bot, `"0"` empty, or friend ID)
    """
    item_id = str(cmd.get("item_id") or "").strip()
    if not item_id:
        return {"status": "ignored_no_item_id"}
    row = repo.get_object(ctx.profile_id, item_id)
    if row is None:
        return {"status": "object_not_found", "item_id": item_id}
    type_name = str(row["type_name"])
    if not catalog.is_city_hall(type_name):
        return {"status": "rejected_not_city_hall", "item_id": item_id, "type_name": type_name}
    raw_in = str(cmd.get("in") or "").strip()
    raw_out = str(cmd.get("out") or "").strip()
    if not raw_in and not raw_out:
        return {"status": "ignored_empty_io", "item_id": item_id}
    cur_in = str(row["input_fill"]) if row["input_fill"] not in (None, "") else "0"
    cur_out = str(row["output_fill"]) if row["output_fill"] not in (None, "") else "0"
    new_in = raw_in or cur_in
    new_out = raw_out or cur_out
    if new_in == new_out and new_in != "0":
        return {
            "status": "rejected_duplicate_agent",
            "item_id": item_id,
            "in": new_in,
            "out": new_out,
            "needs_resync": True,
        }
    repo.update_object(
        ctx.profile_id,
        item_id,
        input_fill=new_in,
        output_fill=new_out,
    )
    return {
        "status": "io_updated",
        "item_id": item_id,
        "in": new_in,
        "out": new_out,
    }


def register_city_ops(registry: dict[str, Any], pick_dispatcher: Any) -> None:
    def _multi_pick(
        repo: CityRepository,
        catalog: CatalogRegistry,
        clock: ClockAndTimerEngine,
        ctx: CommandContext,
        cmd: dict[str, Any],
    ) -> dict[str, Any]:
        pick_ids = [t.strip() for t in str(cmd.get("pick_ids") or "").split(",") if t.strip()]
        clean_ids = [t.strip() for t in str(cmd.get("clean_ids") or "").split(",") if t.strip()]
        results: list[dict[str, Any]] = []
        needs_resync = False
        for pid in pick_ids:
            out = pick_dispatcher(repo, catalog, clock, ctx, {"item_id": pid})
            results.append(out)
            if out.get("needs_resync"):
                needs_resync = True
        for cid in clean_ids:
            out = handle_clean(repo, catalog, clock, ctx, {"item_id": cid})
            results.append(out)
            if out.get("needs_resync"):
                needs_resync = True
        return {"status": "multi_picked", "count": len(results), "needs_resync": needs_resync}

    registry.update(
        {
            "pick": pick_dispatcher,
            "clean": handle_clean,
            "tick": handle_mass_tick,
            "mass_tick": handle_mass_tick,
            "create": handle_create,
            "mass_create": handle_mass_create,
            "move": handle_move,
            "sell": handle_sell,
            "force_build": handle_force_build,
            "set_io": handle_set_io,
            "multi_pick_object": _multi_pick,
        }
    )
