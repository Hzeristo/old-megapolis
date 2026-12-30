from __future__ import annotations

import random
from datetime import datetime, timezone
from typing import Any

from ..catalog import CatalogRegistry
from ..clock import ClockAndTimerEngine
from ..models import (
    ASK_FRIENDS_REPLY_COUNT,
    DAILY_NPC_GIFT_COUNT,
    SOLO_NPC_BY_ID,
    SOLO_NPC_BY_USER_ID,
    SOLO_NPC_ROSTER,
    CommandContext,
    parse_complex_fill,
    safe_int,
)
from ..repository import CityRepository
from .buildsite_ops import (
    _attach_and_maybe_upgrade,
    _resolve_target_buildsite,
    apply_buildmaterials_certificate,
)


MAX_UNCLAIMED_GIFTS = 500


def _day_key(now_sec: int) -> str:
    return datetime.fromtimestamp(max(0, int(now_sec)), tz=timezone.utc).strftime("%Y-%m-%d")


def _resolve_npc_id(raw_id: str) -> str | None:
    token = str(raw_id or "").strip()
    if not token:
        return None
    if token in SOLO_NPC_BY_ID:
        return token
    if token in SOLO_NPC_BY_USER_ID:
        return str(SOLO_NPC_BY_USER_ID[token]["npc_id"])
    return None


def _active_buildsite_deficit_materials(
    repo: CityRepository, catalog: CatalogRegistry, profile_id: str
) -> list[str]:
    """Scan all rooms' unfinished buildsites and collect currently needed materials."""
    needed: list[str] = []
    seen: set[str] = set()
    for row in repo.list_all_objects(profile_id):
        tname = str(row["type_name"])
        req = catalog.required_materials(tname)
        if not req:
            continue
        attached = parse_complex_fill(row["input_fill"])
        for mat, count in req.items():
            if attached.get(mat, 0) < count and mat not in seen:
                seen.add(mat)
                needed.append(mat)
    return needed


def ensure_daily_npc_gifts(
    repo: CityRepository,
    catalog: CatalogRegistry,
    profile_id: str,
    now_sec: int,
    *,
    force: bool = False,
) -> int:
    """Generate once-per-day random material & deed gifts from the 30 solo NPCs.

    Weighted 3-tier draw:
      - 40% from player's `wish_list` (when non-empty)
      - 35% from active unfinished buildsite deficits across all rooms (when non-empty)
      - 25% from curated common construction materials & expansion deeds (`act_of_expanding`)
    Empty tiers redistribute weight cleanly to the remaining non-empty tiers.
    """
    profile = repo.require_profile(profile_id)
    if not force and not profile_id.startswith("apk_"):
        return 0

    today = _day_key(now_sec)
    if not force and str(profile["last_daily_gift_day"] or "") == today:
        return 0

    repo.ensure_solo_npcs(profile_id)
    existing_gifts = repo.list_gifts(profile_id)
    room_left = max(0, MAX_UNCLAIMED_GIFTS - len(existing_gifts))
    if room_left <= 0:
        repo.set_last_daily_gift_day(profile_id, today)
        return 0

    wish_pool = [m for m in repo.get_wish_list(profile_id) if catalog.get_item(m)]
    deficit_pool = _active_buildsite_deficit_materials(repo, catalog, profile_id)
    common_pool = catalog.common_gift_materials()

    tiers: list[tuple[float, list[str]]] = []
    if wish_pool:
        tiers.append((0.40, wish_pool))
    if deficit_pool:
        tiers.append((0.35, deficit_pool))
    if common_pool:
        tiers.append((0.25, common_pool))
    if not tiers:
        return 0

    total_weight = sum(w for w, _ in tiers)
    rng = random.Random(f"megapolis-solo-gifts:{profile_id}:{today}")

    npc_candidates = list(SOLO_NPC_ROSTER)
    rng.shuffle(npc_candidates)
    deliver_count = min(DAILY_NPC_GIFT_COUNT, len(npc_candidates), room_left)

    created = 0
    for npc in npc_candidates[:deliver_count]:
        pick_r = rng.random() * total_weight
        acc = 0.0
        chosen_pool = tiers[-1][1]
        for weight, pool in tiers:
            acc += weight
            if pick_r <= acc:
                chosen_pool = pool
                break
        item_type = rng.choice(chosen_pool)
        repo.add_gift(
            profile_id,
            npc["user_id"],
            item_type,
            quantity=1,
            is_new=True,
            created_at=now_sec,
        )
        created += 1

    repo.set_last_daily_gift_day(profile_id, today)
    return created


def handle_apply_gift(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """Claim a gift into `<barn>` OR attach it directly to a target buildsite (`来自礼物`).

    Megapolis 4.07 sends two shapes for `apply_gift`:
    - Gift inbox claim: `gift_id=<id>` (no buildsite `item_id`) -> move to `<barn>`.
    - Buildsite `来自礼物` button: `gift_id=<id>&item_id=<buildsite_obj_id>&klass=<mat>`
      -> consume gift and attach material directly to the buildsite, auto-upgrading
      when all required materials for the stage are satisfied.
    """
    explicit_gid = str(cmd.get("gift_id") or "").strip()
    raw_gid = explicit_gid or str(cmd.get("item_id") or cmd.get("id") or "").strip()
    if not raw_gid.isdigit():
        return {"status": "ignored_no_gift_id"}
    target_candidate = str(cmd.get("item_id") or cmd.get("object_id") or "").strip()
    direct = explicit_gid and target_candidate and target_candidate != explicit_gid
    if direct:
        gift = repo.get_gift(ctx.profile_id, int(raw_gid))
        if gift is None:
            return {"status": "gift_not_found", "gift_id": raw_gid, "needs_resync": True}
        material = catalog.resolve_type_name(cmd.get("klass") or gift["item_type"])
        if catalog.is_buildmaterials_certificate(gift["item_type"]) and material != gift["item_type"]:
            return {"status": "rejected_certificate_mismatch", "needs_resync": True, "gifts_sync_required": True}
        if catalog.is_buildmaterials_certificate(material):
            return apply_buildmaterials_certificate(
                repo, catalog, clock, ctx, cmd, material, gift_id=int(raw_gid)
            )
    qty = max(1, safe_int(cmd.get("quantity") or cmd.get("count"), 1))
    row = repo.consume_gift(ctx.profile_id, int(raw_gid), qty)
    if row is None:
        return {"status": "gift_not_found", "gift_id": raw_gid, "needs_resync": True}
    actual_qty = min(qty, int(row["quantity"]))
    item_type = str(row["item_type"])
    material = catalog.resolve_type_name(cmd.get("klass") or item_type)

    # If both `gift_id` and a distinct buildsite `item_id`/`object_id` are supplied,
    # attach the consumed gift directly to the target buildsite instead of `<barn>`.
    if direct:
        target_id, target_row = _resolve_target_buildsite(repo, ctx, cmd)
        if target_row is not None:
            attached, all_ready, upgraded = _attach_and_maybe_upgrade(
                repo, catalog, clock, ctx, target_row, {material: actual_qty}
            )
            result: dict[str, Any] = {
                "status": "upgraded"
                if upgraded and upgraded.get("status") == "upgraded"
                else "material_applied",
                "source": "gift",
                "gift_id": int(raw_gid),
                "item_id": target_id,
                "material": material,
                "quantity": actual_qty,
                "attached": attached,
                "ready_to_upgrade": all_ready,
            }
            if upgraded:
                result["upgrade"] = upgraded
            return result

    new_barn_qty = repo.add_barn_item(ctx.profile_id, item_type, actual_qty, now_sec=ctx.now_sec)
    return {
        "status": "gift_applied",
        "gift_id": int(raw_gid),
        "item_type": item_type,
        "quantity": actual_qty,
        "barn_quantity": new_barn_qty,
    }


def handle_barn_gift(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """Unconditionally move a single received gift into `<barn>`.

    Verified from `libaCity.so` (`sqc::processor::sqc_barn_gift_command`,
    `vfunc[7]` @ 0x01c6aa84 -> `"barn_gift"`, `vfunc[9]` @ 0x01c6aac4 ->
    `item_id=<gift_id>&sender_user_id=<uid>&klass=<item_type>`).
    """
    raw_gid = str(cmd.get("gift_id") or cmd.get("item_id") or cmd.get("id") or "").strip()
    if not raw_gid.isdigit():
        return {"status": "ignored_no_gift_id"}
    qty = max(1, safe_int(cmd.get("quantity") or cmd.get("count"), 1))
    row = repo.consume_gift(ctx.profile_id, int(raw_gid), qty)
    if row is None:
        return {"status": "gift_not_found", "gift_id": raw_gid, "needs_resync": True}
    actual_qty = min(qty, int(row["quantity"]))
    item_type = str(row["item_type"] or "").strip() or catalog.resolve_type_name(cmd.get("klass"))
    if not item_type:
        return {"status": "ignored_no_item_type", "gift_id": int(raw_gid)}
    new_barn_qty = repo.add_barn_item(ctx.profile_id, item_type, actual_qty, now_sec=ctx.now_sec)
    return {
        "status": "gift_moved_to_barn",
        "gift_id": int(raw_gid),
        "item_type": item_type,
        "quantity": actual_qty,
        "barn_quantity": new_barn_qty,
    }


def handle_all_gifts_to_barn(
    repo: CityRepository,
    _catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """Claim all (or filtered by `gift_name`) gifts from inbox into `<barn>`."""
    filter_name = str(cmd.get("gift_name") or "").strip()
    gifts = repo.list_gifts(ctx.profile_id)
    if not gifts:
        return {"status": "no_gifts"}
    claimed_count = 0
    claimed_items = 0
    for g in gifts:
        if filter_name and g["item_type"] != filter_name:
            continue
        row = repo.consume_gift(ctx.profile_id, g["gift_id"], g["quantity"])
        if row is not None:
            repo.add_barn_item(ctx.profile_id, g["item_type"], g["quantity"], now_sec=ctx.now_sec)
            claimed_count += 1
            claimed_items += g["quantity"]
    return {
        "status": "all_gifts_claimed",
        "gifts_claimed": claimed_count,
        "items_added": claimed_items,
    }


def handle_sell_gift(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    raw_gid = str(cmd.get("gift_id") or cmd.get("item_id") or cmd.get("id") or "").strip()
    if not raw_gid.isdigit():
        return {"status": "ignored_no_gift_id"}
    qty = max(1, safe_int(cmd.get("quantity") or cmd.get("count"), 1))
    row = repo.consume_gift(ctx.profile_id, int(raw_gid), qty)
    if row is None:
        return {"status": "gift_not_found", "gift_id": raw_gid}
    actual_qty = min(qty, int(row["quantity"]))
    info = catalog.get_item(str(row["item_type"]))
    unit_sell = max(50, int(info.get("cost_sell_game") or 100))
    refund = unit_sell * actual_qty
    repo.add_profile_rewards(ctx.profile_id, coins_delta=refund)
    return {
        "status": "gift_sold",
        "gift_id": int(raw_gid),
        "item_type": str(row["item_type"]),
        "refund_coins": refund,
    }


def handle_add_to_wishes(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    raw = cmd.get("klass") or cmd.get("type") or cmd.get("material") or cmd.get("type_id") or cmd.get("item_id")
    type_name = catalog.resolve_type_name(raw)
    if not type_name:
        return {"status": "ignored_no_wish_item"}
    wishes = repo.get_wish_list(ctx.profile_id)
    if type_name not in wishes:
        wishes.append(type_name)
        wishes = repo.set_wish_list(ctx.profile_id, wishes)
    return {"status": "wish_added", "type_name": type_name, "wish_list": wishes}


def handle_remove_from_wishes(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    raw = cmd.get("klass") or cmd.get("type") or cmd.get("material") or cmd.get("type_id") or cmd.get("item_id")
    type_name = catalog.resolve_type_name(raw)
    wishes = [w for w in repo.get_wish_list(ctx.profile_id) if w != type_name]
    wishes = repo.set_wish_list(ctx.profile_id, wishes)
    return {"status": "wish_removed", "type_name": type_name, "wish_list": wishes}


def handle_ask_material_gift(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """Respond to `ask_friends` / `ask_material_gift` (1 reply per NPC per day).

    Verified live from 4.07 (`sqc_ask_material_gift_command`, libaCity.so 0x1c6b848):
    clicking the orange "Request" button on a buildsite material sends
    `command=ask_friends&item_id=<material_type_id>` with no explicit friend list.
    Deliver up to `ASK_FRIENDS_REPLY_COUNT` replies from un-asked NPCs today and
    sync `<gifts>` back in the ACK XML so received gifts appear immediately.
    """
    raw_mat = (
        cmd.get("klass")
        or cmd.get("material")
        or cmd.get("type")
        or cmd.get("type_id")
        or cmd.get("item_id")
    )
    mat_name = catalog.resolve_type_name(raw_mat)
    if not mat_name:
        return {"status": "ignored_no_material"}

    repo.ensure_solo_npcs(ctx.profile_id)
    today = _day_key(ctx.now_sec)
    room_left = max(0, MAX_UNCLAIMED_GIFTS - len(repo.list_gifts(ctx.profile_id)))
    if room_left <= 0:
        return {
            "status": "ask_material_inbox_full",
            "material": mat_name,
            "delivered": 0,
        }

    raw_friends = str(cmd.get("ask_friends") or cmd.get("friends") or cmd.get("user_id") or "").strip()
    explicit_targets: list[str] = []
    for tok in raw_friends.split(","):
        nid = _resolve_npc_id(tok)
        if nid and nid not in explicit_targets:
            explicit_targets.append(nid)

    candidate_pool = explicit_targets if explicit_targets else [npc["npc_id"] for npc in SOLO_NPC_ROSTER]
    max_deliver = min(ASK_FRIENDS_REPLY_COUNT, room_left)

    delivered = 0
    for nid in candidate_pool:
        if delivered >= max_deliver:
            break
        if repo.record_npc_ask(ctx.profile_id, nid, today, ctx.now_sec):
            npc = SOLO_NPC_BY_ID[nid]
            repo.add_gift(
                ctx.profile_id,
                npc["user_id"],
                mat_name,
                quantity=1,
                is_new=True,
                created_at=ctx.now_sec,
            )
            delivered += 1
    out: dict[str, Any] = {
        "status": "ask_material_fulfilled" if delivered else "ask_material_cooldown",
        "material": mat_name,
        "delivered": delivered,
    }
    if delivered > 0:
        out["gifts_sync_required"] = True
        out["field_sync_required"] = True
    return out


def handle_send_gift_to_npc(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    cmd_name = str(cmd.get("command") or "")
    target_raw = str(cmd.get("second_user_id") or cmd.get("friend_id") or cmd.get("user_id") or "").strip()
    npc_id = _resolve_npc_id(target_raw) or "npc_01"
    if cmd_name == "gift_from_barn":
        mat = catalog.resolve_type_name(cmd.get("klass") or cmd.get("type") or cmd.get("material"))
        if mat:
            repo.consume_barn_item(ctx.profile_id, mat, 1, now_sec=ctx.now_sec)
    repo.record_npc_gift(ctx.profile_id, npc_id, 1, ctx.now_sec)
    return {"status": "gift_sent_to_npc", "npc_id": npc_id}


def handle_friend_interaction(
    repo: CityRepository,
    _catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    target_raw = str(cmd.get("view_friend_id") or cmd.get("second_user_id") or cmd.get("user_id") or "").strip()
    npc_id = _resolve_npc_id(target_raw)
    if npc_id:
        repo.ensure_solo_npcs(ctx.profile_id)
        repo.record_npc_visit(ctx.profile_id, npc_id, ctx.now_sec)
    return {"status": "friend_interaction_acked", "npc_id": npc_id}


def register_social_gift_ops(registry: dict[str, Any]) -> None:
    registry.update(
        {
            "apply_gift": handle_apply_gift,
            "barn_gift": handle_barn_gift,
            "move_gift_to_barn": handle_barn_gift,
            "all_gifts_to_barn": handle_all_gifts_to_barn,
            "sell_gift": handle_sell_gift,
            "add_to_wishes": handle_add_to_wishes,
            "add_to_wish_list": handle_add_to_wishes,
            "remove_from_wishes": handle_remove_from_wishes,
            "remove_from_wish_list": handle_remove_from_wishes,
            "ask_friends": handle_ask_material_gift,
            "ask_material_gift": handle_ask_material_gift,
            "send_shop_gift": handle_send_gift_to_npc,
            "gift_from_barn": handle_send_gift_to_npc,
            "apply_friend": handle_friend_interaction,
            "view_friend_field": handle_friend_interaction,
            "view_own_field": handle_friend_interaction,
        }
    )
