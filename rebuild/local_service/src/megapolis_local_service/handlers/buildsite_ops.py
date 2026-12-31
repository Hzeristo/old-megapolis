from __future__ import annotations

import json
from typing import Any

from ..catalog import CatalogRegistry
from ..classic_407 import SHIP_RESCUE_DEPARTED, SHIP_RESCUE_LIGHTHOUSE, SHIP_RESCUE_LIGHTHOUSE_TILE
from ..clock import ClockAndTimerEngine
from ..models import (
    WAREHOUSE_TYPE_NAMES,
    CommandContext,
    ServiceError,
    format_complex_fill,
    parse_bool_flag,
    parse_complex_fill,
    safe_int,
)
from ..repository import CityRepository
from .city_ops import insert_legacy_object, placement_result, reject_hidden_object
from .expand_room_ops import unlock_zones_for_object


def _resolve_target_buildsite(
    repo: CityRepository,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> tuple[str, Any | None]:
    for key in ("item_id", "object_id"):
        candidate = str(cmd.get(key) or "").strip()
        if candidate:
            row = repo.get_object(ctx.profile_id, candidate)
            if row is not None:
                return candidate, row

    return str(cmd.get("item_id") or cmd.get("object_id") or "").strip(), None


def _resolve_barn_item_type(
    repo: CityRepository, catalog: CatalogRegistry, ctx: CommandContext, cmd: dict[str, Any]
) -> str:
    # Try explicit klass / material / type first.
    for key in ("klass", "material", "type", "item_type"):
        raw = str(cmd.get(key) or "").strip()
        if raw:
            return catalog.resolve_type_name(raw)
    # Otherwise look up by barn_id / gift_id / item_id in SQLite inventory.
    for key in ("barn_id", "gift_id", "item_id"):
        raw = str(cmd.get(key) or "").strip()
        if raw.isdigit():
            barn_row = repo.get_barn_item_by_id(ctx.profile_id, int(raw))
            if barn_row is not None:
                return str(barn_row["item_type"])
            resolved = catalog.resolve_type_name(raw)
            if resolved != raw:
                return resolved
    return ""


def _attach_materials_to_buildsite(
    repo: CityRepository,
    catalog: CatalogRegistry,
    ctx: CommandContext,
    row: Any,
    additions: dict[str, int],
) -> tuple[dict[str, int], bool]:
    """Merge material additions into buildsite `input_fill` (`key:count,...`).

    Returns `(updated_attached_map, all_required_satisfied)`.
    """
    item_id = str(row["object_id"])
    type_name = str(row["type_name"])
    required = catalog.required_materials(type_name)
    attached = parse_complex_fill(row["input_fill"])

    for mat, qty in additions.items():
        if not mat or qty <= 0:
            continue
        new_count = attached.get(mat, 0) + qty
        if mat in required:
            new_count = min(required[mat], new_count)
        attached[mat] = new_count

    repo.update_object(ctx.profile_id, item_id, input_fill=format_complex_fill(attached))
    all_ready = bool(required) and all(attached.get(m, 0) >= cnt for m, cnt in required.items())
    return attached, all_ready


def upgrade_buildsite_stage(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    row: Any,
    *,
    require_materials: bool = True,
    explicit_next_type: str | None = None,
) -> dict[str, Any]:
    """Promote a multi-stage buildsite (or plane) to its `produce` next stage."""
    item_id = str(row["object_id"])
    cur_type = str(row["type_name"])
    auto_maxed_plane_base: str | None = None
    if (
        explicit_next_type is None
        and int(row["room_id"]) == 0
        and (plane_base := repo.new_airport_plane_base(cur_type)) is not None
        and repo.is_room0_new_airport_plane_unlocked(ctx.profile_id, cur_type, require_place_stage=False)
    ):
        next_type = f"{plane_base}_stage5"
        auto_maxed_plane_base = plane_base
    else:
        next_type = explicit_next_type or catalog.next_stage(cur_type)
    if not next_type:
        return {"status": "no_next_stage", "item_id": item_id, "type_name": cur_type}
    if rejection := reject_hidden_object(next_type):
        return rejection

    required = catalog.required_materials(cur_type)
    attached = parse_complex_fill(row["input_fill"])
    if require_materials and required:
        missing = {
            mat: req - attached.get(mat, 0)
            for mat, req in required.items()
            if attached.get(mat, 0) < req
        }
        if missing:
            return {
                "status": "rejected_missing_materials",
                "item_id": item_id,
                "type_name": cur_type,
                "missing": missing,
                "needs_resync": True,
            }

    cur_info = catalog.get_item(cur_type)
    next_info = catalog.get_item(next_type)
    next_build_ms = max(0, int(next_info.get("time_build_length") or 0))
    exp_gain = max(0, int(next_info.get("build_exp") or 0))

    # Multi-stage landmarks store cumulative max_population_increase per stage
    # (e.g. big_airport: 1500 -> 7500 -> 20000 -> 38000 -> 60000), so apply delta.
    cur_max_pop = max(0, int(cur_info.get("max_population_increase") or 0))
    next_max_pop = max(0, int(next_info.get("max_population_increase") or 0))
    max_pop_delta = max(0, next_max_pop - cur_max_pop)

    if next_build_ms > 0:
        new_state = "1"
        process_end_ms = ctx.cmd_now_ms + next_build_ms
        max_pop_immediate = 0
    elif catalog.is_leisure(next_type):
        new_state = "5"
        process_end_ms = 0
        max_pop_immediate = max_pop_delta
    elif catalog.is_drilling_station(next_type):
        new_state = "3"
        process_end_ms = ctx.cmd_now_ms + catalog.drilling_spec(next_type)["stage_length_sec"] * 1000
        max_pop_immediate = max_pop_delta
    elif (
        catalog.is_pumping_station(cur_type)
        and catalog.is_pumping_station(next_type)
        and str(row["object_state"]) == "3"
        and int(row["process_end_ms"] or 0) > ctx.cmd_now_ms
    ):
        # Preserve active pumping state across station upgrade (`0x01597c0c`).
        new_state = "3"
        process_end_ms = int(row["process_end_ms"])
        max_pop_immediate = max_pop_delta
    else:
        new_state = "2"
        process_end_ms = 0
        max_pop_immediate = max_pop_delta

    if exp_gain or max_pop_immediate:
        repo.add_profile_rewards(
            ctx.profile_id,
            exp_delta=exp_gain,
            max_population_delta=max_pop_immediate,
        )

    new_level = 6 if auto_maxed_plane_base is not None else int(row["level"] or 1) + 1
    update_kwargs: dict[str, Any] = {
        "type_name": next_type,
        "level": new_level,
        "object_state": new_state,
        "input_fill": None,
        "process_end_ms": process_end_ms,
    }
    promoted_warehouse = next_type in WAREHOUSE_TYPE_NAMES
    if promoted_warehouse:
        update_kwargs["output_fill"] = repo.effective_shed_capacity(ctx.profile_id)
    elif new_state == "5" and catalog.is_leisure(next_type):
        update_kwargs["output_fill"] = next_max_pop or 250
    elif new_state == "2" and catalog.is_house(next_type):
        update_kwargs["output_fill"] = max(1, int(next_info.get("population_increase") or 10))
    if row["room_id"] == 1:
        if any(info.get("mining_tags") for info in (cur_info, next_info)):
            clock.bank_mining_station_stock(ctx.profile_id, ctx.now_sec)
        elif cur_info.get("mining_resource") and cur_info.get("railway_station_tag"):
            clock.bank_mining_station_stock(
                ctx.profile_id, ctx.now_sec, {str(cur_info["railway_station_tag"])}
            )
        elif new_state == "2" and next_info.get("mining_resource"):
            extra = json.loads(row["extra_attrs_json"] or "{}")
            extra.pop("mining_fraction", None)
            extra.update(
                last_pick_time=str(ctx.now_sec),
                coins_left=str(safe_int(extra.get("coins_left"), 0)),
                resource_left=str(safe_int(extra.get("resource_left"), 0)),
            )
            update_kwargs["extra_attrs_json"] = json.dumps(extra)
    if row["room_id"] == 0:
        if any(
            cur_info.get(key) != next_info.get(key)
            for key in ("railway_productivity", "railway_productivity_limit")
        ):
            clock.bank_railway_station_stock(ctx.profile_id, None, ctx.now_sec)
        elif catalog.is_railway_route_station(cur_type):
            clock.bank_railway_station_stock(
                ctx.profile_id, {cur_info["railway_station_tag"]}, ctx.now_sec
            )
        elif new_state == "2" and catalog.is_railway_route_station(next_type):
            extra = json.loads(row["extra_attrs_json"] or "{}")
            extra["last_pick_time"] = str(ctx.now_sec)
            update_kwargs["extra_attrs_json"] = json.dumps(extra)
    repo.update_object(
        ctx.profile_id,
        item_id,
        **update_kwargs,
    )
    out: dict[str, Any] = {
        "status": "upgraded",
        "item_id": item_id,
        "from_type": cur_type,
        "to_type": next_type,
        "level": new_level,
        "exp_gain": exp_gain,
        "max_population_delta": max_pop_immediate,
    }
    if cur_type != next_type and catalog.next_stage(cur_type) == next_type:
        slots = catalog.production_slot_grants(next_type, "on_replace")
        for name, count in slots.items():
            repo.add_barn_item(ctx.profile_id, name, count, now_sec=ctx.now_sec)
        if slots:
            out.update(production_slots=slots, barn_sync_required=True)
    if auto_maxed_plane_base is not None:
        repo.mark_migration_applied(
            ctx.profile_id,
            f"{repo._ROOM0_NEW_AIRPORT_PLANE_MIGRATION_PREFIX}{auto_maxed_plane_base}",
        )
        out["field_sync_required"] = True
    if promoted_warehouse:
        out["shed_capacity"] = update_kwargs["output_fill"]
        out["field_sync_required"] = True
    if row["room_id"] == 1 and catalog.is_industrial_port(next_type):
        from .industrial_port_ops import ensure_industrial_port_ships

        spawned_ships = ensure_industrial_port_ships(repo, catalog, ctx.profile_id)
        if spawned_ships:
            out["spawned_ships"] = [ship["type_name"] for ship in spawned_ships]
            out["field_sync_required"] = True
    if new_state != "1":
        obj_room_id = int(row["room_id"] if "room_id" in row.keys() and row["room_id"] is not None else ctx.room_id)
        if obj_room_id == 0 and repo.is_new_airport_plane_unlock_trigger(next_type):
            plane_res = repo.ensure_room0_new_airport_planes_maxed(ctx.profile_id)
            materialized_planes = plane_res["spawned"] + plane_res["upgraded"]
            if materialized_planes:
                out["prebuilt_new_airport_planes"] = materialized_planes
                out["field_sync_required"] = True
        unlocked_zones = unlock_zones_for_object(repo, catalog, ctx.profile_id, obj_room_id, next_type)
        if unlocked_zones:
            out["unlocked_zones"] = unlocked_zones
            out["field_sync_required"] = True
    return out


def _attach_and_maybe_upgrade(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    row: Any,
    additions: dict[str, int],
) -> tuple[dict[str, int], bool, dict[str, Any] | None]:
    """Attach materials and auto-upgrade if all stage materials are satisfied.

    Verified live on Megapolis 4.07 APK: when the final required material of a
    buildsite stage is attached (`apply` / `apply_barn` / `apply_item` /
    `buy_all_materials`), the client immediately promotes `cur_type -> produce`
    locally without sending a separate `complete_build` / `replace` command.
    """
    attached, all_ready = _attach_materials_to_buildsite(repo, catalog, ctx, row, additions)
    upgrade_result: dict[str, Any] | None = None
    if all_ready and catalog.next_stage(str(row["type_name"])):
        refreshed = repo.get_object(ctx.profile_id, str(row["object_id"]))
        if refreshed is not None:
            upgrade_result = upgrade_buildsite_stage(
                repo, catalog, clock, ctx, refreshed, require_materials=True
            )
    return attached, all_ready, upgrade_result


def apply_buildmaterials_certificate(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
    certificate: str,
    *,
    gift_id: int | None = None,
) -> dict[str, Any]:
    """One certificate covers the outstanding materials of a single stage."""
    item_id, row = _resolve_target_buildsite(repo, ctx, cmd)
    source = "gift" if gift_id is not None else "barn"
    result: dict[str, Any] = {"item_id": item_id, "material": certificate, "source": source}
    if gift_id is None:
        result["barn_sync_required"] = True
    else:
        result.update(gift_id=gift_id, gifts_sync_required=True)

    def reject(status: str) -> dict[str, Any]:
        return {**result, "status": status, "needs_resync": True}

    if row is None:
        return reject("object_not_found")
    stage = str(row["type_name"])
    next_type = catalog.next_stage(stage)
    if (
        int(row["room_id"]) != ctx.room_id or row["object_state"] == "1"
        or not next_type or not catalog.get_item(next_type)
    ):
        return reject("rejected_certificate_target")

    # 0x01336008 filters by the remaining count. 0x0133570e skips fully
    # supplied lines before checking the material flag at 0x01335748.
    attached = parse_complex_fill(row["input_fill"])
    missing = {
        name: qty - attached.get(name, 0)
        for name, qty in catalog.required_materials(stage).items()
        if attached.get(name, 0) < qty
    }
    limit = safe_int(catalog.get_item(certificate).get("certificate_limit"))
    if not missing or sum(missing.values()) > limit:
        return reject("rejected_certificate_limit")
    for name in missing:
        info = catalog.get_item(name)
        if not info or not info.get("is_replaceable_by_buildmaterials_certificate", True):
            return reject("rejected_certificate_material")

    if gift_id is None:
        stock = repo.get_barn_item(ctx.profile_id, certificate)
        if stock is None or stock["quantity"] < 1:
            return reject("rejected_missing_barn_item")
        if cmd.get("barn_id") and safe_int(cmd["barn_id"]) not in (
            stock["barn_id"], catalog.type_id_for(certificate)
        ):
            return reject("rejected_certificate_mismatch")
    else:
        gift = repo.get_gift(ctx.profile_id, gift_id)
        if gift is None or gift["item_type"] != certificate or gift["quantity"] < 1:
            return reject("rejected_certificate_mismatch")

    # The router holds the city transaction. A rejected promotion (e.g. a
    # hidden successor) must leave both the inventory and input_fill intact.
    upgrade = upgrade_buildsite_stage(repo, catalog, clock, ctx, row, require_materials=False)
    if upgrade["status"] != "upgraded":
        return reject(upgrade["status"])
    if gift_id is None:
        consumed = repo.consume_barn_item(ctx.profile_id, certificate, 1, now_sec=ctx.now_sec)
    else:
        consumed = repo.consume_gift(ctx.profile_id, gift_id, 1) is not None
    if not consumed:
        raise ServiceError("certificate_missing", "Certificate disappeared during stage upgrade")
    return {
        **result, "status": "upgraded", "quantity": 1, "added": missing,
        "upgrade": upgrade, "field_sync_required": True,
    }


def handle_apply(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`apply` — buy 1 unit of material from shop and attach to buildsite."""
    material = catalog.resolve_type_name(cmd.get("klass") or cmd.get("material"))
    if catalog.is_buildmaterials_certificate(material):
        return {"status": "rejected_certificate_source", "needs_resync": True}
    item_id, row = _resolve_target_buildsite(repo, ctx, cmd)
    if row is None:
        return {"status": "object_not_found", "item_id": item_id}
    if not material:
        return {"status": "ignored_no_material", "item_id": item_id}
    coins, gold = catalog.material_cost(material)
    spent_coins, spent_gold = repo.deduct_currency(ctx.profile_id, coins=coins, gold=gold, clamp=True)
    attached, all_ready, upgraded = _attach_and_maybe_upgrade(repo, catalog, clock, ctx, row, {material: 1})
    result: dict[str, Any] = {
        "status": "upgraded" if upgraded and upgraded.get("status") == "upgraded" else "material_applied",
        "source": "shop",
        "item_id": item_id,
        "material": material,
        "attached": attached,
        "ready_to_upgrade": all_ready,
        "spent_coins": spent_coins,
        "spent_gold": spent_gold,
    }
    if upgraded:
        result["upgrade"] = upgraded
        if upgraded.get("field_sync_required"):
            result["field_sync_required"] = True
    return result


def handle_apply_barn(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`apply_barn` — consume 1 material from barn and attach to buildsite."""
    material = _resolve_barn_item_type(repo, catalog, ctx, cmd)
    if catalog.is_buildmaterials_certificate(material):
        return apply_buildmaterials_certificate(repo, catalog, clock, ctx, cmd, material)
    item_id, row = _resolve_target_buildsite(repo, ctx, cmd)
    if row is None:
        return {"status": "object_not_found", "item_id": item_id}
    if not material:
        return {"status": "ignored_no_material", "item_id": item_id}
    if not repo.consume_barn_item(ctx.profile_id, material, 1, now_sec=ctx.now_sec):
        return {
            "status": "rejected_missing_barn_item",
            "item_id": item_id,
            "material": material,
            "needs_resync": True,
        }
    attached, all_ready, upgraded = _attach_and_maybe_upgrade(repo, catalog, clock, ctx, row, {material: 1})
    result: dict[str, Any] = {
        "status": "upgraded" if upgraded and upgraded.get("status") == "upgraded" else "material_applied",
        "source": "barn",
        "item_id": item_id,
        "material": material,
        "attached": attached,
        "ready_to_upgrade": all_ready,
    }
    if upgraded:
        result["upgrade"] = upgraded
        if upgraded.get("field_sync_required"):
            result["field_sync_required"] = True
    return result


def handle_apply_item(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`apply_item` — unified 4.07 material attach (`source` in shop/barn/gift/request)."""
    source = str(cmd.get("source") or "shop").strip().lower()
    if source == "barn":
        return handle_apply_barn(repo, catalog, clock, ctx, cmd)
    if source == "shop":
        return handle_apply(repo, catalog, clock, ctx, cmd)
    material = catalog.resolve_type_name(cmd.get("klass") or cmd.get("material"))
    if catalog.is_buildmaterials_certificate(material):
        if source == "gift":
            return apply_buildmaterials_certificate(
                repo, catalog, clock, ctx, cmd, material, gift_id=safe_int(cmd.get("gift_id"))
            )
        return {"status": "rejected_certificate_source", "needs_resync": True}
    item_id, row = _resolve_target_buildsite(repo, ctx, cmd)
    if row is None:
        return {"status": "object_not_found", "item_id": item_id}
    if not material:
        return {"status": "ignored_no_material", "item_id": item_id}
    attached, all_ready, upgraded = _attach_and_maybe_upgrade(repo, catalog, clock, ctx, row, {material: 1})
    result: dict[str, Any] = {
        "status": "upgraded" if upgraded and upgraded.get("status") == "upgraded" else "material_applied",
        "source": source,
        "item_id": item_id,
        "material": material,
        "attached": attached,
        "ready_to_upgrade": all_ready,
    }
    if upgraded:
        result["upgrade"] = upgraded
        if upgraded.get("field_sync_required"):
            result["field_sync_required"] = True
    return result


def handle_buy_all_materials(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`buy_all_materials` / `buy_all_items` — buy all missing stage materials."""
    specific = catalog.resolve_type_name(cmd.get("klass"))
    item_id, row = _resolve_target_buildsite(repo, ctx, cmd)
    if row is None:
        return {"status": "object_not_found", "item_id": item_id}
    required = catalog.required_materials(str(row["type_name"]))
    attached = parse_complex_fill(row["input_fill"])

    additions: dict[str, int] = {}
    total_coins = 0
    total_gold = 0

    # 4.07 supplies either a single material or the expected source stage.
    # A delayed buy-all must not silently purchase a different stage.
    if specific and specific != row["type_name"] and specific not in required:
        return {
            "status": "rejected_stage_mismatch", "item_id": item_id,
            "expected": specific, "type_name": row["type_name"], "needs_resync": True,
        }
    if specific and specific in required:
        targets = {specific: required[specific]}
    else:
        targets = required

    for mat, req_cnt in targets.items():
        missing = max(0, req_cnt - attached.get(mat, 0))
        if missing > 0:
            additions[mat] = missing
            mc, mg = catalog.material_cost(mat)
            total_coins += mc * missing
            total_gold += mg * missing

    spent_coins, spent_gold = repo.deduct_currency(
        ctx.profile_id, coins=total_coins, gold=total_gold, clamp=True
    )
    updated, all_ready, upgraded = _attach_and_maybe_upgrade(repo, catalog, clock, ctx, row, additions)
    result: dict[str, Any] = {
        "status": "upgraded" if upgraded and upgraded.get("status") == "upgraded" else "bought_all_materials",
        "item_id": item_id,
        "added": additions,
        "attached": updated,
        "ready_to_upgrade": all_ready,
        "spent_coins": spent_coins,
        "spent_gold": spent_gold,
    }
    if upgraded:
        result["upgrade"] = upgraded
        if upgraded.get("field_sync_required"):
            result["field_sync_required"] = True
    return result


def handle_complete_build(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`complete_build` / `replace` — advance buildsite to its `produce` stage."""
    item_id, row = _resolve_target_buildsite(repo, ctx, cmd)
    if row is None:
        return {"status": "object_not_found", "item_id": item_id}
    explicit = catalog.resolve_type_name(cmd.get("klass")) if cmd.get("klass") else None
    if row["type_name"] == SHIP_RESCUE_DEPARTED:
        return {"status": "ship_already_departed", "item_id": item_id, "field_sync_required": True}
    if (
        cmd.get("command") == "replace"
        and row["type_name"] == "ship_event_stage4"
        and explicit in {"ship_event_stage4", "ship_event_stage5"}
        and ctx.room_id == row["room_id"] == 0
    ):
        # The native confirmation reuses the stage-four class while loading
        # its animation. An invisible decor tells the native client that it
        # must not regenerate the construction site at the vacated berth.
        rewarded = repo.complete_quest(ctx.profile_id, "20314", ctx.now_sec)
        if rewarded:
            repo.add_barn_item(ctx.profile_id, SHIP_RESCUE_LIGHTHOUSE, 1, now_sec=ctx.now_sec)
        repo.upsert_object(
            ctx.profile_id, item_id, type_name=SHIP_RESCUE_DEPARTED, x=int(row["x"]), y=int(row["y"]),
            room_id=0,
        )
        return {
            "status": "ship_departed",
            "item_id": item_id,
            "reward": {SHIP_RESCUE_LIGHTHOUSE: 1} if rewarded else {},
            "field_sync_required": True,
        }
    return upgrade_buildsite_stage(
        repo,
        catalog,
        clock,
        ctx,
        row,
        require_materials=True,
        explicit_next_type=explicit or None,
    )


def handle_complete_build_without_materials(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`complete_build_without_materials` — pay gold/finish stage bypassing materials."""
    item_id, row = _resolve_target_buildsite(repo, ctx, cmd)
    if row is None:
        return {"status": "object_not_found", "item_id": item_id}
    required = catalog.required_materials(str(row["type_name"]))
    attached = parse_complex_fill(row["input_fill"])
    total_coins = 0
    total_gold = 0
    for mat, req_cnt in required.items():
        missing = max(0, req_cnt - attached.get(mat, 0))
        if missing > 0:
            mc, mg = catalog.material_cost(mat)
            total_coins += mc * missing
            total_gold += mg * missing
    if total_coins or total_gold:
        repo.deduct_currency(ctx.profile_id, coins=total_coins, gold=total_gold, clamp=True)
    return upgrade_buildsite_stage(repo, catalog, clock, ctx, row, require_materials=False)


def handle_create_to_barn(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`create_to_barn` / `create_material` — purchase or store item in barn."""
    item_type = catalog.resolve_type_name(cmd.get("klass") or cmd.get("material") or cmd.get("type"))
    if not item_type:
        return {"status": "ignored_no_type"}
    qty = max(1, safe_int(cmd.get("quantity") or cmd.get("count"), 1))
    info = catalog.get_item(item_type)
    produced_item = str(info.get("produce_barn_item") or "").strip()
    if produced_item:
        spec = catalog.contract_spec(item_type)
        coins = int(spec["cost_coins"])
        gold = int(spec["cost_gold"])
        exp_gain = int(spec["reward_exp"]) * qty
        target_item = produced_item
    else:
        coins, gold = catalog.material_cost(item_type)
        exp_gain = 0
        target_item = item_type
    if rejection := reject_hidden_object(target_item):
        return rejection
    spent_coins, spent_gold = repo.deduct_currency(
        ctx.profile_id, coins=coins * qty, gold=gold * qty, clamp=True
    )
    if exp_gain > 0:
        repo.add_profile_rewards(ctx.profile_id, exp_delta=exp_gain)
    new_qty = repo.add_barn_item(ctx.profile_id, target_item, qty, now_sec=ctx.now_sec)
    return {
        "status": "added_to_barn",
        "item_type": target_item,
        "added": qty,
        "quantity": new_qty,
        "spent_coins": spent_coins,
        "spent_gold": spent_gold,
    }


def handle_sell_barn(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`sell_barn` — sell items from barn for coins."""
    item_type = _resolve_barn_item_type(repo, catalog, ctx, cmd)
    if not item_type:
        return {"status": "ignored_no_item"}
    qty = max(1, safe_int(cmd.get("quantity") or cmd.get("count"), 1))
    if not repo.consume_barn_item(ctx.profile_id, item_type, qty, now_sec=ctx.now_sec):
        return {
            "status": "rejected_missing_barn_item",
            "item_type": item_type,
            "needs_resync": True,
        }
    info = catalog.get_item(item_type)
    refund = max(0, int(info.get("cost_sell_game") or 0)) * qty
    if refund:
        repo.add_profile_rewards(ctx.profile_id, coins_delta=refund)
    return {"status": "sold_barn", "item_type": item_type, "quantity": qty, "refund_coins": refund}


def _storage_placement(
    repo: CityRepository, ctx: CommandContext, type_name: str, cmd: dict[str, Any]
) -> tuple[int, int, int] | None:
    if type_name == SHIP_RESCUE_LIGHTHOUSE:
        if ctx.room_id != 0 or not repo.ship_rescue_lighthouse_site_is_free(ctx.profile_id):
            return None
        x, y = SHIP_RESCUE_LIGHTHOUSE_TILE
        return x, y, 0
    return safe_int(cmd.get("x")), safe_int(cmd.get("y")), parse_bool_flag(cmd.get("rotation"))


def handle_receive_item_from_barn(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`receive_item_from_barn` / `move_from_barn` — place a barn item on `<field>`."""
    item_type = _resolve_barn_item_type(repo, catalog, ctx, cmd)
    if catalog.is_buildmaterials_certificate(item_type):
        return {"status": "rejected_certificate_target", "needs_resync": True, "barn_sync_required": True}
    if not item_type:
        return {"status": "ignored_no_item"}
    if rejection := reject_hidden_object(item_type):
        return rejection
    placement = _storage_placement(repo, ctx, item_type, cmd)
    if placement is None:
        return {"status": "fixed_site_unavailable", "type_name": item_type, "needs_resync": True}
    if not repo.consume_barn_item(ctx.profile_id, item_type, 1, now_sec=ctx.now_sec):
        return {
            "status": "rejected_missing_barn_item",
            "item_type": item_type,
            "needs_resync": True,
        }
    x, y, rotation = placement
    requested_id = str(cmd.get("new_id") or "").strip() or None
    obj_id = insert_legacy_object(
        repo,
        catalog,
        ctx,
        item_type,
        x,
        y,
        rotation,
        requested_id=requested_id,
        charge_cost=False,
    )
    return {
        "status": "placed_from_barn",
        **placement_result(ctx, obj_id, x, y, requested_id),
        "type_name": item_type,
        "field_sync_required": True,
    }


def handle_complete_staff(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`complete_staff` (`sqc_complete_staff_command`) — complete a staff buildsite stage."""
    item_id, row = _resolve_target_buildsite(repo, ctx, cmd)
    if row is None:
        return {"status": "object_not_found", "item_id": item_id}
    required = catalog.required_materials(str(row["type_name"]))
    attached = parse_complex_fill(row["input_fill"])
    total_coins = 0
    total_gold = 0
    for mat, req_cnt in required.items():
        missing = max(0, req_cnt - attached.get(mat, 0))
        if missing > 0:
            mc, mg = catalog.material_cost(mat)
            total_coins += mc * missing
            total_gold += mg * missing
    if total_coins or total_gold:
        repo.deduct_currency(ctx.profile_id, coins=total_coins, gold=total_gold, clamp=True)
    return upgrade_buildsite_stage(repo, catalog, clock, ctx, row, require_materials=False)


def handle_move_to_shed(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`move_to_shed` — store a built field building into the native building storehouse (`shed`).

    Enforces 4.07 native constraints (`libaCity.so` 0x14aa380..0x14aa970):
    - Object must exist and not be under construction (`object_state != '1'`).
    - Current room must have a built `warehouse` / `warehouse_new` (`sqc_warehouse`).
    - Warehouse itself cannot be stored inside itself.
    - Total stored items must be below `effective_shed_capacity` (relaxed to 999+).
    """
    item_id = str(cmd.get("item_id") or "").strip()
    if not item_id:
        return {"status": "ignored_no_item_id"}
    row = repo.get_object(ctx.profile_id, item_id)
    if row is None:
        return {"status": "object_not_found", "item_id": item_id}
    type_name = str(row["type_name"])
    state = str(row["object_state"])
    if state == "1":
        return {
            "status": "rejected_invalid_state",
            "item_id": item_id,
            "state": state,
            "needs_resync": True,
        }
    if type_name in WAREHOUSE_TYPE_NAMES:
        return {
            "status": "rejected_disallow_move_to_shed",
            "item_id": item_id,
            "type_name": type_name,
            "needs_resync": True,
        }
    room_id = int(row["room_id"] or 0)
    if not repo.has_built_warehouse(ctx.profile_id, room_id):
        return {
            "status": "rejected_no_warehouse",
            "item_id": item_id,
            "room_id": room_id,
            "needs_resync": True,
        }
    cap = repo.effective_shed_capacity(ctx.profile_id)
    if repo.shed_total_count(ctx.profile_id) >= cap:
        return {
            "status": "rejected_warehouse_full",
            "item_id": item_id,
            "capacity": cap,
            "needs_resync": True,
        }

    repo.delete_object(ctx.profile_id, item_id)
    new_qty = repo.add_shed_item(ctx.profile_id, type_name, 1, now_sec=ctx.now_sec)
    max_pop_inc = max(0, int(catalog.get_item(type_name).get("max_population_increase") or 0))
    if max_pop_inc > 0:
        profile = repo.require_profile(ctx.profile_id)
        new_max_pop = max(0, int(profile["max_population"]) - max_pop_inc)
        cur_pop = int(profile["population"])
        pop_val = min(cur_pop, new_max_pop) if cur_pop > new_max_pop else None
        repo.add_profile_rewards(
            ctx.profile_id,
            max_population_delta=-max_pop_inc,
            population_value=pop_val,
        )
    return {
        "status": "moved_to_shed",
        "item_id": item_id,
        "type_name": type_name,
        "quantity": new_qty,
    }


def handle_move_from_shed(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """`move_from_shed` (`city_move_from_shed_command`: `item_id`=`type_id`, `x`, `y`, `rotation`).

    Removes 1 copy of the building from `shed_items` and places it back onto `<field>`
    in its already-built state (no cost, no construction timer, no duplicate build XP).
    """
    raw_type = (
        str(cmd.get("klass") or cmd.get("type") or cmd.get("item_type") or cmd.get("item_id") or "").strip()
    )
    type_name = catalog.resolve_type_name(raw_type)
    if not type_name:
        return {"status": "ignored_no_item"}
    if rejection := reject_hidden_object(type_name):
        return rejection
    placement = _storage_placement(repo, ctx, type_name, cmd)
    if placement is None:
        return {"status": "fixed_site_unavailable", "type_name": type_name, "needs_resync": True}
    if not repo.consume_shed_item(ctx.profile_id, type_name, 1, now_sec=ctx.now_sec):
        return {
            "status": "rejected_missing_shed_item",
            "type_name": type_name,
            "needs_resync": True,
        }
    x, y, rotation = placement
    requested_id = str(cmd.get("new_id") or "").strip() or None
    obj_id = insert_legacy_object(
        repo,
        catalog,
        ctx,
        type_name,
        x,
        y,
        rotation,
        requested_id=requested_id,
        charge_cost=False,
        from_shed=True,
    )
    return {
        "status": "placed_from_shed",
        **placement_result(ctx, obj_id, x, y, requested_id),
        "type_name": type_name,
        "field_sync_required": True,
    }


def register_buildsite_ops(registry: dict[str, Any]) -> None:
    registry.update(
        {
            "apply": handle_apply,
            "apply_barn": handle_apply_barn,
            "apply_item_from_barn": handle_apply_barn,
            "apply_item": handle_apply_item,
            "buy_all_materials": handle_buy_all_materials,
            "buy_all_items": handle_buy_all_materials,
            "complete_build": handle_complete_build,
            "replace": handle_complete_build,
            "complete_build_without_materials": handle_complete_build_without_materials,
            "complete_staff": handle_complete_staff,
            "create_to_barn": handle_create_to_barn,
            "create_material": handle_create_to_barn,
            "sell_barn": handle_sell_barn,
            "receive_item_from_barn": handle_receive_item_from_barn,
            "move_from_barn": handle_receive_item_from_barn,
            "move_to_shed": handle_move_to_shed,
            "move_from_shed": handle_move_from_shed,
        }
    )
