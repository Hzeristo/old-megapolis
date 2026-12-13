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
    cost_gold = int(spec["cost_gold"] or 0)
    cost_coins = int(spec["cost_coins"] or 0)

    profile = repo.require_profile(ctx.profile_id)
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

    room_state = repo.get_room_state(ctx.profile_id, room_id)
    bounds: dict[str, dict[str, int]] = dict(room_state["bounds"] or {})
    room_default = ROOM_DEFAULTS.get(room_id) or ROOM_DEFAULTS[0]
    grow_type = str(room_default.get("grow_type") or "center") if zone == "size_x" else "low_corner"

    if target_size <= 0:
        cur = bounds.get(zone) or {"x": room_state["zero_x"], "y": room_state["zero_y"], "width": 9, "height": 9}
        target_size = int(cur.get("width", 9)) + 2

    if zone in bounds:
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
