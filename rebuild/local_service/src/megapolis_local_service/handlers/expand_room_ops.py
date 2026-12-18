from __future__ import annotations

from typing import Any

from ..catalog import CatalogRegistry
from ..clock import ClockAndTimerEngine
from ..models import CommandContext, ROOM_DEFAULTS, safe_int
from ..repository import CityRepository


def ensure_room_seeded(
    repo: CityRepository,
    catalog: CatalogRegistry,
    profile_id: str,
    room_id: int,
) -> int:
    """Idempotently seed starter buildings & roads when entering Room 1/2/4/5 for the first time."""
    rid = int(room_id)
    if rid == 0:
        return 0
    state = repo.get_room_state(profile_id, rid)
    if state["seeded"]:
        return 0
    seed_items = catalog.room_seed_objects(rid)
    created = 0
    for item in seed_items:
        tname = str(item.get("type_name") or "").strip()
        if not tname:
            continue
        x = int(item.get("x") or 0)
        y = int(item.get("y") or 0)
        if repo.find_object_at(profile_id, x, y, type_name=tname, room_id=rid) is not None:
            continue
        obj_id = repo.allocate_object_id(profile_id)
        info = catalog.get_item(tname)
        out_fill = None
        if catalog.is_house(tname):
            out_fill = max(1, int(info.get("population_increase") or 10))
        elif catalog.is_leisure(tname):
            out_fill = max(1, int(info.get("max_population_increase") or 250))
        repo.upsert_object(
            profile_id,
            obj_id,
            room_id=rid,
            type_name=tname,
            x=x,
            y=y,
            level=1,
            object_state=str(item.get("state") or "2"),
            rotation=int(item.get("rotation") or 0),
            output_fill=out_fill,
        )
        created += 1
    repo.mark_room_seeded(profile_id, rid)
    return created


def _grow_zone_rect(
    rect: dict[str, int],
    target_size: int,
    grow_type: str,
) -> dict[str, int]:
    cur_x = int(rect.get("x", 45))
    cur_y = int(rect.get("y", 45))
    cur_w = int(rect.get("width", 9))
    cur_h = int(rect.get("height", 9))
    new_w = max(cur_w, int(target_size))
    new_h = max(cur_h, int(target_size))
    dw = new_w - cur_w
    dh = new_h - cur_h

    if grow_type == "center":
        new_x = cur_x - (dw // 2)
        new_y = cur_y - (dh // 2)
    elif grow_type == "right_corner":
        new_x = cur_x
        new_y = cur_y - dh
    elif grow_type == "left_corner":
        new_x = cur_x - dw
        new_y = cur_y
    elif grow_type == "top_corner":
        new_x = cur_x - dw
        new_y = cur_y - dh
    else:
        # "low_corner" and default: expand positively from anchor.
        new_x = cur_x
        new_y = cur_y
    return {"x": new_x, "y": new_y, "width": new_w, "height": new_h}


def _seed_zone_access_roads(
    repo: CityRepository,
    catalog: CatalogRegistry,
    profile_id: str,
    room_id: int,
    road_tiles: tuple[tuple[int, int], ...],
) -> None:
    # Saved coordinates mark the object's origin. A rotated building can also occupy an adjacent tile.
    available = set(road_tiles)
    for row in repo.list_objects_newest_first(profile_id, room_id=room_id):
        info = catalog.get_item(row["type_name"])
        width = max(1, safe_int(info.get("width"), 1))
        height = max(1, safe_int(info.get("height"), 1))
        if row["rotation"]:
            width, height = height, width
        x, y = row["x"], row["y"]
        available.difference_update(
            (tx, ty) for tx, ty in road_tiles if x <= tx < x + width and y <= ty < y + height
        )
    for x, y in sorted(available):
        repo.upsert_object(
            profile_id,
            repo.allocate_object_id(profile_id),
            type_name="free_road",
            room_id=room_id,
            x=x,
            y=y,
        )


def _apply_zone_unlock_entry(
    repo: CityRepository,
    catalog: CatalogRegistry,
    profile_id: str,
    room_id: int,
    bounds: dict[str, dict[str, int]],
    zone_key: str,
    rule: dict[str, Any],
) -> dict[str, Any] | None:
    """Apply a territory unlock, including access roads for saves that already own the zone."""
    rect = bounds.get(zone_key)
    newly_unlocked = rect is None
    if newly_unlocked:
        init_size = max(1, int(rule.get("initial_size") or 9))
        rect = catalog.zone_rect_for_size(room_id, zone_key, init_size)
        if rect is None:
            return None
        bounds[zone_key] = rect

    # Keep the repair separate so previously migrated saves get the missing approach only.
    road_tiles = ()
    for field, migration in (
        ("access_road_tiles", "zone_access_roads"),
        ("access_road_backfill_tiles", "zone_access_road_backfill"),
    ):
        tiles = rule.get(field, ())
        if tiles and repo.mark_migration_applied(profile_id, f"{migration}:{room_id}:{zone_key}"):
            road_tiles += tiles
    if road_tiles:
        _seed_zone_access_roads(repo, catalog, profile_id, room_id, road_tiles)

    if not newly_unlocked:
        return None
    spawned_extras: list[str] = []
    for ex in rule.get("extra_objects") or ():
        ex_type = str(ex.get("type_name") or "").strip()
        if not ex_type:
            continue
        ex_x = int(ex.get("x") or 0)
        ex_y = int(ex.get("y") or 0)
        if repo.find_object_at(profile_id, ex_x, ex_y, type_name=ex_type, room_id=room_id) is not None:
            continue
        obj_id = repo.allocate_object_id(profile_id)
        repo.upsert_object(
            profile_id,
            obj_id,
            room_id=room_id,
            type_name=ex_type,
            x=ex_x,
            y=ex_y,
            level=1,
            object_state="2",
            rotation=int(ex.get("rotation") or 0),
        )
        spawned_extras.append(ex_type)
    out: dict[str, Any] = {"zone": zone_key, "rect": rect}
    if spawned_extras:
        out["extra_objects"] = spawned_extras
    return out


def unlock_zones_for_object(
    repo: CityRepository,
    catalog: CatalogRegistry,
    profile_id: str,
    room_id: int,
    type_name: str,
) -> list[dict[str, Any]]:
    """Unlock any territory sub-zone(s) gated on completing `type_name` in `room_id`."""
    rid = int(room_id)
    matches = catalog.zones_unlocked_by_object(rid, type_name)
    if not matches:
        return []
    room_state = repo.get_room_state(profile_id, rid)
    bounds: dict[str, dict[str, int]] = dict(room_state["bounds"] or {})
    unlocked: list[dict[str, Any]] = []
    for zone_key, rule in matches:
        entry = _apply_zone_unlock_entry(repo, catalog, profile_id, rid, bounds, zone_key, rule)
        if entry is not None:
            unlocked.append(entry)
    if unlocked:
        repo.update_room_bounds(
            profile_id,
            rid,
            zero_x=int(room_state["zero_x"]),
            zero_y=int(room_state["zero_y"]),
            size_x=int(room_state["size_x"]),
            size_y=int(room_state["size_y"]),
            bounds=bounds,
        )
    return unlocked


def reconcile_room_zone_unlocks(
    repo: CityRepository,
    catalog: CatalogRegistry,
    profile_id: str,
    room_id: int,
) -> list[dict[str, Any]]:
    """Idempotently unlock all sub-zones whose landmark is already built in `room_id`."""
    rid = int(room_id)
    rows = repo.list_objects_newest_first(profile_id, room_id=rid)
    if not rows:
        return []
    room_state = repo.get_room_state(profile_id, rid)
    bounds: dict[str, dict[str, int]] = dict(room_state["bounds"] or {})
    unlocked: list[dict[str, Any]] = []
    for row in rows:
        if str(row["object_state"] or "") == "1":
            continue
        tname = str(row["type_name"] or "")
        for zone_key, rule in catalog.zones_unlocked_by_object(rid, tname):
            entry = _apply_zone_unlock_entry(repo, catalog, profile_id, rid, bounds, zone_key, rule)
            if entry is not None:
                unlocked.append(entry)
    if unlocked:
        repo.update_room_bounds(
            profile_id,
            rid,
            zero_x=int(room_state["zero_x"]),
            zero_y=int(room_state["zero_y"]),
            size_x=int(room_state["size_x"]),
            size_y=int(room_state["size_y"]),
            bounds=bounds,
        )
    return unlocked


def apply_expand(
    repo: CityRepository,
    catalog: CatalogRegistry,
    ctx: CommandContext,
    type_name: str,
    cmd: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute a 4.07 `expand_base` territory expansion via deeds (`*_acts`) or megabucks (`*_real`)."""
    spec = catalog.expand_spec(type_name)
    room_id = int(spec["room_id"])
    if cmd and str(cmd.get("room_id") or "").strip().lstrip("-").isdigit():
        room_id = safe_int(cmd.get("room_id"), room_id)
    zone = str(spec["zone"] or "size_x")
    target_size = int(spec["size"] or 0)
    acts_needed = int(spec["acts"] or 0)
    invites_needed = int(spec["invites"] or 0)
    cost_gold = int(spec["cost_gold"] or 0)
    cost_coins = int(spec["cost_coins"] or 0)
    level_req = max(1, int(spec.get("level") or 1))

    profile = repo.require_profile(ctx.profile_id)
    # Reconcile any newly built landmark unlocks first so a completed landmark
    # immediately satisfies zone unlock prerequisites.
    reconcile_room_zone_unlocks(repo, catalog, ctx.profile_id, room_id)

    room_state = repo.get_room_state(ctx.profile_id, room_id)
    bounds: dict[str, dict[str, int]] = dict(room_state["bounds"] or {})
    zone_rule = catalog.zone_unlock_rule(room_id, zone) if zone != "size_x" else None
    is_free_zone_unlock = (
        zone_rule is not None
        and cost_gold == 0
        and cost_coins == 0
        and acts_needed == 0
        and invites_needed == 0
        and (target_size <= 0 or target_size == int(zone_rule.get("initial_size") or 9))
    )

    # 1. Sub-zone unlock gate (matches `libaCity.so` 0x013b6a82 & 0x01498f98).
    if zone != "size_x" and zone not in bounds:
        if zone_rule is not None:
            return {
                "status": "rejected_zone_locked",
                "type_name": type_name,
                "room_id": room_id,
                "zone": zone,
                "required_objects": list(zone_rule.get("unlock_types") or ()),
                "needs_resync": True,
            }

    # 2. Idempotent accept when client's `add_upgrade_commands_by_field` emits
    # the free initial zone unlock (e.g. `city2_expand9_real`) after the server
    # already unlocked that zone on buildsite completion / session reconcile.
    if is_free_zone_unlock and zone in bounds:
        cur_w = int(bounds[zone].get("width") or 0)
        init_sz = int(zone_rule.get("initial_size") or 9) if zone_rule else target_size
        if cur_w >= init_sz:
            return {
                "status": "already_expanded",
                "type_name": type_name,
                "room_id": room_id,
                "zone": zone,
                "rect": bounds[zone],
                "deeds_spent": 0,
                "gold_spent": 0,
                "coins_spent": 0,
                "field_sync_required": True,
            }

    # 3. Level gate (e.g. `city_expand17_level` Lv.10 / `23_level` Lv.20 / `31_level` Lv.30).
    if level_req > 1 and int(profile["level"]) < level_req:
        return {
            "status": "rejected_level_too_low",
            "type_name": type_name,
            "room_id": room_id,
            "zone": zone,
            "required_level": level_req,
            "current_level": int(profile["level"]),
            "needs_resync": True,
        }

    # 4. Invites / neighbors gate (legacy `*_invites` items).
    if invites_needed > 0:
        npc_count = repo.count_npc_relations(ctx.profile_id)
        if npc_count < invites_needed:
            return {
                "status": "rejected_not_enough_friends",
                "type_name": type_name,
                "required_friends": invites_needed,
                "have_friends": npc_count,
                "needs_resync": True,
            }

    if target_size <= 0:
        cur = bounds.get(zone) or {"x": room_state["zero_x"], "y": room_state["zero_y"], "width": 9, "height": 9}
        target_size = int(cur.get("width", 9)) + 2

    # 5. Sequence & max-size gate (matches `sqc_city_expand_info::preprocess_shop_action` 0x013b6a88).
    if zone in bounds:
        cur_w = int(bounds[zone].get("width") or 0)
        if cur_w >= target_size:
            return {
                "status": "rejected_already_expanded",
                "type_name": type_name,
                "room_id": room_id,
                "zone": zone,
                "current_size": cur_w,
                "target_size": target_size,
                "needs_resync": True,
            }
        if target_size != cur_w + 2:
            return {
                "status": "rejected_expand_out_of_order",
                "type_name": type_name,
                "room_id": room_id,
                "zone": zone,
                "current_size": cur_w,
                "expected_size": cur_w + 2,
                "target_size": target_size,
                "needs_resync": True,
            }

    coord = catalog.zone_coordinate(room_id, zone)
    if coord is not None:
        max_sz = max(1, int(coord.get("max_x") or 41))
        if target_size > max_sz:
            return {
                "status": "rejected_max_expand_reached",
                "type_name": type_name,
                "room_id": room_id,
                "zone": zone,
                "max_size": max_sz,
                "target_size": target_size,
                "needs_resync": True,
            }

    # 6. Currency / expansion deeds payment (charged only after all prerequisites pass).
    deeds_spent = 0
    gold_spent = 0
    coins_spent = 0

    if acts_needed > 0:
        barn_row = repo.get_barn_item(ctx.profile_id, "act_of_expanding")
        have_deeds = int(barn_row["quantity"]) if barn_row else 0
        use_deeds = min(have_deeds, acts_needed)
        shortfall = acts_needed - use_deeds
        if shortfall > 0:
            # Allow completing partial deeds with megabucks (1 megabuck per missing deed).
            if int(profile["gold"]) < shortfall:
                return {
                    "status": "rejected_not_enough_deeds",
                    "type_name": type_name,
                    "required_acts": acts_needed,
                    "have_acts": have_deeds,
                    "needs_resync": True,
                }
            _, gold_spent = repo.deduct_currency(ctx.profile_id, gold=shortfall, clamp=False)
        if use_deeds > 0:
            repo.consume_barn_item(ctx.profile_id, "act_of_expanding", use_deeds, now_sec=ctx.now_sec)
            deeds_spent = use_deeds
    elif cost_gold > 0 or cost_coins > 0:
        if int(profile["gold"]) < cost_gold or int(profile["coins"]) < cost_coins:
            return {
                "status": "rejected_insufficient_funds",
                "type_name": type_name,
                "cost_gold": cost_gold,
                "cost_coins": cost_coins,
                "needs_resync": True,
            }
        coins_spent, gold_spent = repo.deduct_currency(
            ctx.profile_id, coins=cost_coins, gold=cost_gold, clamp=False
        )

    # 7. Authoritative rect computation (`x = x0 + int(fx * size)`, `y = y0 + int(fy * size)`).
    exact_rect = catalog.zone_rect_for_size(room_id, zone, target_size)
    if exact_rect is not None:
        new_rect = exact_rect
    elif zone in bounds:
        room_default = ROOM_DEFAULTS.get(room_id) or ROOM_DEFAULTS[0]
        grow_type = str(room_default.get("grow_type") or "center") if zone == "size_x" else "low_corner"
        new_rect = _grow_zone_rect(bounds[zone], target_size, grow_type)
    else:
        default_x = safe_int((cmd or {}).get("x"), int(room_state["zero_x"]))
        default_y = safe_int((cmd or {}).get("y"), int(room_state["zero_y"]))
        new_rect = {"x": default_x, "y": default_y, "width": target_size, "height": target_size}
    bounds[zone] = new_rect

    zero_x = int(room_state["zero_x"])
    zero_y = int(room_state["zero_y"])
    size_x = int(room_state["size_x"])
    size_y = int(room_state["size_y"])
    if zone == "size_x":
        zero_x = new_rect["x"]
        zero_y = new_rect["y"]
        size_x = new_rect["x"] + new_rect["width"]
        size_y = new_rect["y"] + new_rect["height"]

    repo.update_room_bounds(
        ctx.profile_id,
        room_id,
        zero_x=zero_x,
        zero_y=zero_y,
        size_x=size_x,
        size_y=size_y,
        bounds=bounds,
    )
    info = catalog.get_item(type_name)
    exp_gain = max(0, int(info.get("build_exp") or 1))
    if exp_gain:
        repo.add_profile_rewards(ctx.profile_id, exp_delta=exp_gain)

    return {
        "status": "expanded",
        "type_name": type_name,
        "room_id": room_id,
        "zone": zone,
        "rect": new_rect,
        "deeds_spent": deeds_spent,
        "gold_spent": gold_spent,
        "coins_spent": coins_spent,
        "field_sync_required": True,
    }


def apply_room_unlocker(
    repo: CityRepository,
    catalog: CatalogRegistry,
    ctx: CommandContext,
    type_name: str,
) -> dict[str, Any]:
    """Unlock a secondary room (e.g. Tourist Island early unlock via coins/megabucks)."""
    mapping = catalog.room_for_unlocker(type_name)
    if mapping is None:
        return {"status": "unknown_unlocker", "type_name": type_name}
    target_room, lock_item = mapping
    info = catalog.get_item(type_name)
    cost_coins = max(0, int(info.get("cost_buy_game") or 0))
    cost_gold = max(0, int(info.get("cost_buy_real") or 0))
    if cost_coins or cost_gold:
        repo.deduct_currency(ctx.profile_id, coins=cost_coins, gold=cost_gold, clamp=True)
    repo.mark_room_unlocked(ctx.profile_id, target_room)
    repo.add_unlocked_item(ctx.profile_id, lock_item)
    seeded = ensure_room_seeded(repo, catalog, ctx.profile_id, target_room)
    return {
        "status": "room_unlocked",
        "type_name": type_name,
        "room_id": target_room,
        "lock_item": lock_item,
        "seeded_objects": seeded,
    }


def handle_buy_expand(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    type_name = catalog.resolve_type_name(
        cmd.get("klass") or cmd.get("type") or cmd.get("expand_type") or cmd.get("item_id")
    )
    if not type_name:
        return {"status": "ignored_no_expand_type"}
    return apply_expand(repo, catalog, ctx, type_name, cmd)


def handle_change_room(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    raw_room = (
        cmd.get("to_room_id")
        or cmd.get("new_room_id")
        or cmd.get("room_id")
        or cmd.get("room")
        or cmd.get("id")
        or "0"
    )
    target_room = safe_int(raw_room, 0)
    profile = repo.require_profile(ctx.profile_id)
    repo.sync_level_room_unlocks(ctx.profile_id, int(profile["level"]))
    state = repo.get_room_state(ctx.profile_id, target_room)
    if not state["unlocked"]:
        # Allow entering known rooms if unlocked via level or already permitted by client.
        spec = ROOM_DEFAULTS.get(target_room)
        if spec and int(profile["level"]) >= int(spec["unlock_level"]):
            repo.mark_room_unlocked(ctx.profile_id, target_room)
        else:
            return {
                "status": "room_locked",
                "room_id": target_room,
                "required_level": int(spec["unlock_level"]) if spec else 1,
                "needs_resync": True,
            }
    seeded = ensure_room_seeded(repo, catalog, ctx.profile_id, target_room)
    reconcile_room_zone_unlocks(repo, catalog, ctx.profile_id, target_room)
    repo.set_active_room(ctx.profile_id, target_room)
    return {
        "status": "room_changed",
        "room_id": target_room,
        "seeded_objects": seeded,
        "field_sync_required": True,
    }


def handle_unlock_item(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    type_name = catalog.resolve_type_name(cmd.get("klass") or cmd.get("type") or cmd.get("item_id"))
    if not type_name:
        return {"status": "ignored_no_type"}
    if catalog.room_for_unlocker(type_name) is not None:
        return apply_room_unlocker(repo, catalog, ctx, type_name)
    repo.add_unlocked_item(ctx.profile_id, type_name)
    return {"status": "unlocked_item", "type_name": type_name}


def register_expand_room_ops(registry: dict[str, Any]) -> None:
    registry.update(
        {
            "buy_expand": handle_buy_expand,
            "expand": handle_buy_expand,
            "change_room": handle_change_room,
            "switch_room": handle_change_room,
            "unlock_item": handle_unlock_item,
        }
    )
