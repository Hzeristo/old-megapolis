from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Callable
from xml.etree.ElementTree import Element, SubElement, fromstring, tostring

from .classic_407 import HIDDEN_407_OBJECTS
from .models import (
    COMMON_SOLO_GIFT_MATERIALS,
    CURRENCY_BARN_KEYS,
    DEFAULT_PLAYER_BUS_REGION,
    DEFAULT_SHED_CAPACITY,
    FRIEND_STATION_FLAGS,
    ROOM_DEFAULTS,
    WAREHOUSE_TYPE_NAMES,
    parse_complex_fill,
)


def _format_shed_attr(
    shed: dict[str, int] | None,
    type_id_resolver: Callable[[str], int | None] | None = None,
) -> str:
    """Serialize building storehouse (`shed`) items into 4.07 `/country/@shed` wire format.

    Verified from `libaCity.so` (`0x01480220..0x01480302`): 4.07 splits `/country/@shed`
    by `,`, then each token by `:`, calling `atoi(left)` -> `type_id` and `atoi(right)` -> `count`.
    """
    if not isinstance(shed, dict) or not shed:
        return ""
    parts: list[str] = []
    for raw_key, raw_qty in sorted(shed.items()):
        qty = int(raw_qty or 0)
        if qty <= 0:
            continue
        key = str(raw_key or "").strip()
        if not key or key in HIDDEN_407_OBJECTS:
            continue
        if key.isdigit():
            wire_id = key
        elif type_id_resolver is not None:
            resolved = type_id_resolver(key)
            if resolved is None:
                continue
            wire_id = str(resolved)
        else:
            continue
        parts.append(f"{wire_id}:{qty}")
    return ",".join(parts)


def _populate_barn_items(
    barn: Element,
    city: dict[str, Any],
    type_id_resolver: Callable[[str], int | None] | None = None,
) -> None:
    """Populate `<barn>` using exact 4.07 XML format (`libaCity.so` 0x1a25488).

    Verified from `libaCity.so` (`0x01a25488..0x01a25560` & `0x014a8d1c` ->
    `0x01a25a82`): 4.07 reads each child element tag as `type_name`, stores
    attribute `id` into `[barn_item + 8]` (`m_type_id`), and `local_proc_move_from_barn`
    matches `[barn_item + 8]` against the item's numeric `type_id`. Passing
    a synthetic `90000xx` ID causes "not enough items in barn" when placing
    buildings from Warehouse. Always resolve `type_id` when available!
    """
    for child in list(barn):
        barn.remove(child)
    barn_items = city.get("barn")
    if isinstance(barn_items, list):
        for idx, item in enumerate(barn_items, start=9000001):
            type_name = str(item.get("type_name") or "").strip()
            qty = int(item.get("quantity") or 0)
            if not type_name or type_name in CURRENCY_BARN_KEYS or type_name in HIDDEN_407_OBJECTS or qty <= 0:
                continue
            resolved_tid = type_id_resolver(type_name) if type_id_resolver is not None else None
            attrs = {
                "id": str(resolved_tid) if resolved_tid is not None else str(item.get("id") or idx),
                "quantity": str(qty),
            }
            updated_at = int(item.get("updated_at") or 0)
            if updated_at > 0:
                attrs["updated_at"] = str(updated_at)
            SubElement(barn, type_name, attrs)
        return
    for idx, (item_type, quantity) in enumerate((city.get("inventory") or {}).items(), start=9000001):
        qty = int(quantity or 0)
        if item_type in HIDDEN_407_OBJECTS:
            continue
        if item_type and str(item_type) not in CURRENCY_BARN_KEYS and qty > 0:
            resolved_tid = type_id_resolver(str(item_type)) if type_id_resolver is not None else None
            SubElement(
                barn,
                str(item_type),
                {"id": str(resolved_tid) if resolved_tid is not None else str(idx), "quantity": str(qty)},
            )


def _encode_wire_input_fill(
    raw_input_fill: str,
    type_id_resolver: Callable[[str], int | None] | None,
) -> str:
    """Encode canonical `input_fill` into 4.07 `<field>` wire format (`type_id:count,...`).

    Verified via `libaCity.so` disassembly (`0x148dbd6..0x148dc28`,
    `0x14b9c9e..0x14b9cf6`, `0x157bb02..0x157bb10`): 4.07 parses `input_fill`
    with `parse_complex_fill` (`0x19d23c0`, splitting on `,` then `:`), then
    calls `atoi(key)` -> `get_info_by_type_id(type_id)`. Passing a string
    `type_name` yields `atoi(...) == 0` and is silently discarded on reload.
    """
    parsed = parse_complex_fill(raw_input_fill)
    if not parsed:
        return raw_input_fill
    parts: list[str] = []
    for key, qty in sorted(parsed.items()):
        if qty <= 0:
            continue
        wire_key = key
        if not key.isdigit() and type_id_resolver is not None:
            resolved_id = type_id_resolver(key)
            if resolved_id is not None:
                wire_key = str(resolved_id)
        parts.append(f"{wire_key}:{qty}")
    return ",".join(parts)


def _populate_field_objects(
    field: Element,
    objects: list[dict[str, Any]],
    type_id_resolver: Callable[[str], int | None] | None = None,
    fill_contract_checker: Callable[[str], bool] | None = None,
    shed_capacity: int = DEFAULT_SHED_CAPACITY,
) -> None:
    for child in list(field):
        field.remove(child)
    for idx, obj in enumerate(objects, start=8645139):
        type_name = str(obj["type_name"])
        # Older saves may contain the auto-created distribution office or phantom
        # `city_automate*` salary packs. Never emit them on `<field>`.
        if type_name in HIDDEN_407_OBJECTS or type_name.startswith("city_automate"):
            continue
        raw_id = str(obj["object_id"])
        numeric_id = raw_id if raw_id.isdigit() else str(idx)
        raw_state = str(obj["state"])
        numeric_state = raw_state if raw_state.isdigit() else "2"
        uses_fill_contract = bool(fill_contract_checker and fill_contract_checker(type_name))
        attrs: dict[str, str] = {
            "id": numeric_id,
            "x": str(obj["x"]),
            "y": str(obj["y"]),
            "state": numeric_state,
        }
        level = obj.get("level")
        if level is not None and int(level) > 1:
            attrs["level"] = str(level)
        if obj.get("rotation"):
            attrs["rotation"] = "true"
        if type_name in WAREHOUSE_TYPE_NAMES:
            raw_wh_cap = obj.get("output_fill")
            wh_cap = max(int(raw_wh_cap or 0), int(shed_capacity or DEFAULT_SHED_CAPACITY))
            attrs["output_fill"] = str(wh_cap)
        elif obj.get("output_fill") is not None:
            raw_out = str(obj["output_fill"])
            if not (uses_fill_contract and not obj.get("contract_id") and raw_out in {"", "0"}):
                attrs["output_fill"] = raw_out
        input_fill = obj.get("input_fill")
        if input_fill is not None and str(input_fill) != "":
            attrs["input_fill"] = _encode_wire_input_fill(str(input_fill), type_id_resolver)
        remaining_ms = int(obj.get("remaining_ms") or 0)
        if remaining_ms > 0:
            attrs["process_end"] = str(remaining_ms)
        if obj.get("contract_id"):
            raw_cid = str(obj["contract_id"]).strip()
            wire_cid = raw_cid
            if raw_cid and not raw_cid.isdigit() and type_id_resolver is not None:
                resolved_cid = type_id_resolver(raw_cid)
                if resolved_cid is not None:
                    wire_cid = str(resolved_cid)
            if numeric_state in {"4", "5"}:
                attrs["contract_output"] = wire_cid
                if uses_fill_contract:
                    attrs["output_fill"] = wire_cid
                    attrs.pop("input_fill", None)
            else:
                attrs["contract_input"] = wire_cid
                if uses_fill_contract:
                    attrs["input_fill"] = wire_cid
                    attrs.pop("output_fill", None)
            attrs["contract_id"] = wire_cid
        for k, v in (obj.get("extra_attrs") or {}).items():
            if (
                k not in attrs
                and k not in {
                    "route_stops",
                    "contract_tier",
                    "last_accrual_time",
                    "contract_visitors",
                    "mining_fraction",
                    "shipping_order",
                    "shipping_order_seq",
                }
                and v is not None
                and str(v) != ""
            ):
                if k == "resources":
                    encoded = _encode_wire_input_fill(str(v), type_id_resolver)
                    if encoded:
                        attrs["resources"] = encoded
                else:
                    attrs[str(k)] = str(v)
        SubElement(field, type_name, attrs)


def _format_room_information(city: dict[str, Any]) -> str:
    """Serialize 4.07 `<country room_information='...'>` JSON.

    Exact native schema verified from `libaCity.so`:
    - `0x01a1f01c` / `0x01a27b28`: parses `{"rooms": {"room_<id>": {...}}}` into `country+892`,
      storing `"available"` (bool), `"size_x"` / `"size_y"` (ints), and extra `"size_x_<N>"` /
      `"size_y_<N>"` ints into the per-room int map (`node+56`).
    - `0x011dc154` / `0x011cdac4` / `0x01556ab8`: consult `country+892` for both same-room and
      cross-room zone navigation and room unlock status.
    - `0x019c8618` (`sqc_city_info::increase_field_rect`): updates `rooms["room_<id>"]` in-place.
    Paired with native patch `0011` (`0x0175820a`), which skips `sqc_field_bounds::load_from_country_info`'s
    room_information override so `<field bounds=...>` remains authoritative for Shop -> Expand.
    """
    room_states = city.get("room_states") or {}
    profile = city.get("profile") or {}
    unlocked_items = {str(u).strip() for u in (profile.get("unlocked_items") or ()) if str(u).strip()}
    rooms_map: dict[str, dict[str, Any]] = {}

    ordered_rids: list[int] = list(ROOM_DEFAULTS.keys())
    for raw_k in room_states:
        try:
            rid_int = int(raw_k)
        except (TypeError, ValueError):
            continue
        if rid_int not in ordered_rids:
            ordered_rids.append(rid_int)
    cur_state = city.get("room_state")
    if isinstance(cur_state, dict) and cur_state.get("room_id") is not None:
        try:
            cur_rid = int(cur_state["room_id"])
            if cur_rid not in ordered_rids:
                ordered_rids.append(cur_rid)
        except (TypeError, ValueError):
            pass

    for rid in ordered_rids:
        spec = ROOM_DEFAULTS.get(rid) or {}
        st = room_states.get(rid) or room_states.get(str(rid))
        if st is None and isinstance(cur_state, dict) and cur_state.get("room_id") == rid:
            st = cur_state
        lock_item = str(spec.get("lock_item") or "")
        if isinstance(st, dict):
            available = True if rid == 0 else bool(
                st.get("unlocked") or (lock_item and lock_item in unlocked_items)
            )
            bounds = st.get("bounds") or {}
            sz = bounds.get("size_x") if isinstance(bounds, dict) else None
            w = int(sz["width"]) if isinstance(sz, dict) and "width" in sz else max(9, int(st["size_x"]) - int(st["zero_x"]))
            h = int(sz["height"]) if isinstance(sz, dict) and "height" in sz else max(9, int(st["size_y"]) - int(st["zero_y"]))
            entry: dict[str, Any] = {"available": available, "size_x": w, "size_y": h}
            if isinstance(bounds, dict):
                for zkey, zrect in bounds.items():
                    if zkey != "size_x" and isinstance(zrect, dict) and "width" in zrect:
                        zw = int(zrect["width"])
                        zh = int(zrect.get("height", zw))
                        if zw > 0 and zh > 0:
                            entry[zkey] = zw
                            ykey = zkey.replace("size_x_", "size_y_", 1)
                            entry[ykey] = zh
            rooms_map[f"room_{rid}"] = entry
        else:
            available = True if rid == 0 else bool(
                spec.get("unlocked_default") or (lock_item and lock_item in unlocked_items)
            )
            rooms_map[f"room_{rid}"] = {"available": available, "size_x": 9, "size_y": 9}
    return json.dumps({"rooms": rooms_map}, ensure_ascii=False, separators=(",", ":"))


def _apply_field_bounds(field: Element, city: dict[str, Any]) -> None:
    room_state = city.get("room_state")
    if isinstance(room_state, dict):
        field.set("zero_x", str(int(room_state.get("zero_x", 45))))
        field.set("zero_y", str(int(room_state.get("zero_y", 45))))
        field.set("size_x", str(int(room_state.get("size_x", 54))))
        field.set("size_y", str(int(room_state.get("size_y", 54))))
        bounds = room_state.get("bounds") or {"size_x": {"x": 45, "y": 45, "width": 9, "height": 9}}
        field.set("bounds", json.dumps(bounds, ensure_ascii=False, separators=(",", ":")))


def _format_quest_counters(counters: Any) -> str:
    """Serialize quest goal counters into 4.07 comma-separated integer list (`0x019c95ec`)."""
    if not isinstance(counters, dict) or not counters:
        return ""
    indexed: dict[int, int] = {}
    for raw_k, raw_v in counters.items():
        k_str = str(raw_k).strip()
        if not k_str.isdigit():
            continue
        try:
            indexed[int(k_str)] = int(raw_v)
        except (TypeError, ValueError):
            continue
    if not indexed:
        return ""
    max_idx = max(indexed)
    return ",".join(str(indexed.get(i, 0)) for i in range(max_idx + 1))


def _populate_quests(country: Element, city: dict[str, Any]) -> None:
    """Populate `<quests><quest .../></quests>` using exact 4.07 XML schema.

    Verified from `libaCity.so` (`0x019ca0f8`, `0x019d3ab8..0x019d4194`,
    `0x01b3d644..0x01b3dc88`, `0x019c95ec`):
    - Container: `/country/quests` with `<quest .../>` child nodes.
    - Attributes: `id`, `started_at`, `completed="1"` (omitted while active),
      `completed_at` (when completed), `counters="c0,c1,..."`, and `order`.
    """
    quests_elem = country.find("quests")
    if quests_elem is None:
        quests_elem = SubElement(country, "quests")
    for child in list(quests_elem):
        quests_elem.remove(child)
    for q in city.get("quests") or []:
        qid = str(q.get("quest_id") or "").strip()
        if not qid:
            continue
        attrs: dict[str, str] = {"id": qid}
        started_at = int(q.get("started_at") or q.get("updated_at") or 0)
        if started_at > 0:
            attrs["started_at"] = str(started_at)
        if str(q.get("status") or "") == "completed":
            attrs["completed"] = "1"
            completed_at = int(q.get("completed_at") or q.get("updated_at") or 0)
            if completed_at > 0:
                attrs["completed_at"] = str(completed_at)
        counters_str = _format_quest_counters(q.get("counters"))
        if counters_str:
            attrs["counters"] = counters_str
        raw_order = q.get("order")
        if raw_order is not None:
            try:
                order_val = int(raw_order)
            except (TypeError, ValueError):
                order_val = -1
            if order_val >= 0:
                attrs["order"] = str(order_val)
        SubElement(quests_elem, "quest", attrs)


def _populate_gifts(country: Element, city: dict[str, Any]) -> None:
    gifts_elem = country.find("gifts")
    if gifts_elem is None:
        gifts_elem = SubElement(country, "gifts")
    received = gifts_elem.find("received")
    if received is None:
        received = SubElement(gifts_elem, "received")
    for child in list(received):
        received.remove(child)
    for g in city.get("gifts") or []:
        item_type = str(g.get("item_type") or "").strip()
        qty = int(g.get("quantity") or 0)
        if not item_type or qty <= 0:
            continue
        attrs = {
            "id": str(g.get("gift_id") or ""),
            "from_user_id": str(g.get("from_user_id") or "900001"),
            "quantity": str(qty),
            "new": "true" if g.get("is_new") else "false",
        }
        SubElement(received, item_type, attrs)

    available = gifts_elem.find("available")
    if available is None:
        available = SubElement(gifts_elem, "available")
    for child in list(available):
        available.remove(child)
    if city.get("friends"):
        for idx, mat in enumerate(COMMON_SOLO_GIFT_MATERIALS[:12], start=1):
            SubElement(available, mat, {"id": str(idx), "quantity": "1", "new": "false"})


_SOLO_FRIEND_SOCIAL_PARAMS = json.dumps(
    {
        "have_bus_station": 1,
        "have_train_station": 1,
        "have_international_port": 1,
        "have_big_airport": 1,
    },
    separators=(",", ":"),
)


def _populate_friends(country: Element, friends: list[dict[str, Any]]) -> None:
    friends_elem = country.find("friends")
    if friends_elem is None:
        friends_elem = SubElement(country, "friends")
    for child in list(friends_elem):
        friends_elem.remove(child)
    for f in friends:
        uid = str(f.get("user_id") or f.get("npc_id") or "")
        if not uid:
            continue
        display_name = str(f.get("name") or uid)
        city_name = str(f.get("city_name") or "Megapolis")
        country_name = str(f.get("country_name") or "United States")
        attrs = {
            "id": uid,
            "user_id": uid,
            "name": display_name,
            "first_name": display_name,
            "last_name": "",
            "full_name": display_name,
            "alias": display_name,
            "city_name": city_name,
            "country_name": country_name,
            "level": str(int(f.get("level") or 10)),
            "exp": str(int(f.get("exp") or 1000)),
            "population": str(int(f.get("population") or 25000)),
            "max_population": str(int(f.get("max_population") or 50000)),
            "respect_level": "1",
            "active": "true",
            "is_neighbor": "true",
            "have_gift": "true" if f.get("have_gift") else "false",
            "next_gift_time": "0",
            "help_points": "5",
            "bus_region": str(f.get("bus_region") or DEFAULT_PLAYER_BUS_REGION),
            "social_params": _SOLO_FRIEND_SOCIAL_PARAMS,
        }
        # `sqc_city_game::fill_station_info` (libaCity.so 0x00c74de8) reads each
        # `station_flag_name` as a direct boolean XML attribute on `<friend>`.
        for flag_name in FRIEND_STATION_FLAGS:
            attrs[flag_name] = "true"
        SubElement(friends_elem, "friend", attrs)


def _populate_payments(country: Element, payments: list[dict[str, str]] | None) -> None:
    if not payments:
        return
    pay_elem = country.find("payments")
    if pay_elem is None:
        pay_elem = SubElement(country, "payments")
    for child in list(pay_elem):
        pay_elem.remove(child)
    for p in payments:
        tx_id = str(p.get("transaction_id") or "").strip()
        status = str(p.get("status") or "ok").strip()
        if tx_id:
            SubElement(pay_elem, "payment", {"transaction_id": tx_id, "status": status})


def _populate_military_orders(
    country: Element,
    city: dict[str, Any] | None,
    *,
    force: bool = False,
) -> None:
    """Serialize `<military_orders>[...]</military_orders>` on `<country>`.

    Verified from `libaCity.so` (`city_military_board::parse @ 0x01333e30 -> 0x01333690`):
    the client reads `country.child("military_orders").text()` as a JSON array of order
    objects (`exp`, `military_points`, `mark`, `t`, `tutorial`, `name`, `models`).
    """
    orders = (city or {}).get("military_orders")
    if not orders and not force:
        return
    elem = country.find("military_orders")
    if elem is None:
        elem = SubElement(country, "military_orders")
    elem.text = json.dumps(orders or [], ensure_ascii=False, separators=(",", ":"))


def _populate_shipping_resources(
    country: Element,
    city: dict[str, Any] | None,
    *,
    force: bool = False,
) -> None:
    """Serialize `<shipping_resources>{...}</shipping_resources>` on `<country>`.

    Verified from `libaCity.so` (`0x015a2d30..0x015a3198`): the client reads
    `country.find_child("shipping_resources").text()` as a JSON object keyed by
    ship `type_name` (`industrial_complex_port_ship1..3`).
    """
    orders = (city or {}).get("shipping_resources")
    if not orders and not force:
        return
    elem = country.find("shipping_resources")
    if elem is None:
        elem = SubElement(country, "shipping_resources")
    elem.text = json.dumps(orders or {}, ensure_ascii=False, separators=(",", ":"))


_RESERVED_COUNTRY_ATTRS: frozenset[str] = frozenset(
    {
        "shipping_resources",
        "owner_id",
        "user_id",
        "level",
        "exp",
        "current_level_exp",
        "next_level_exp",
        "gold",
        "coins",
        "population",
        "max_population",
        "tax",
        "auto",
        "respect",
        "respect_level",
        "server_time",
        "time",
        "room_id",
        "visitors",
        "wish_list",
        "unlocked_items",
        "bus_region",
        "settings",
        "roll_counter",
        "shed",
        "shed_capacity",
        "support_shed_functionality",
        "support_shed_at_shop",
        "is_response_to_command",
    }
)


def _apply_profile_attrs(
    country: Element,
    profile: dict[str, Any],
    city: dict[str, Any] | None = None,
    *,
    type_id_resolver: Callable[[str], int | None] | None = None,
) -> None:
    country.set("owner_id", str(profile["profile_id"]))
    country.set("user_id", str(profile["profile_id"]))
    country.set("level", str(profile.get("level", 1)))
    country.set("exp", str(profile.get("exp", 6)))
    country.set("current_level_exp", str(profile.get("current_level_exp", 0)))
    country.set("next_level_exp", str(profile.get("next_level_exp", 50)))
    country.set("gold", str(profile["gold"]))
    country.set("coins", str(profile["coins"]))
    country.set("population", str(profile.get("population", 1115)))
    country.set("max_population", str(profile.get("max_population", 2125)))
    country.set("tax", str(profile.get("tax", 0)))
    auto_ops = max(0, int(profile.get("auto_operations") or 0))
    if auto_ops > 0:
        country.set("auto", str(auto_ops))
    else:
        country.attrib.pop("auto", None)
    country.set("respect", str(profile.get("respect", 0)))
    country.set("respect_level", str(profile.get("respect_level", 1)))
    country.set("server_time", str(profile["logical_time"]))
    country.set("time", str(profile["logical_time"]))
    room_id = int((city or {}).get("room_id", profile.get("active_room_id", 0)))
    country.set("room_id", str(room_id))
    if city is not None and "visitors" in city:
        country.set("visitors", json.dumps(city["visitors"], separators=(",", ":")))
    wishes = profile.get("wish_list")
    if isinstance(wishes, list):
        country.set("wish_list", ",".join(str(w) for w in wishes if str(w).strip()))
    unlocked = profile.get("unlocked_items")
    if isinstance(unlocked, list) and unlocked:
        country.set("unlocked_items", ",".join(str(u) for u in unlocked if str(u).strip()))
    bus_region = str(profile.get("bus_region") or "").strip()
    if bus_region:
        country.set("bus_region", bus_region)
    settings = profile.get("settings")
    if isinstance(settings, dict) and settings:
        country.set(
            "settings",
            json.dumps(settings, ensure_ascii=False, separators=(",", ":"), sort_keys=True),
        )
    transport_fleets = (city or {}).get("transport_fleets")
    if isinstance(transport_fleets, dict):
        for xml_node, fleet in transport_fleets.items():
            if not isinstance(fleet, dict):
                continue
            items = fleet.get("items")
            id_seq = int(fleet.get("id_seq") or 0)
            if (isinstance(items, dict) and items) or id_seq > 0:
                country.set(
                    str(xml_node),
                    json.dumps(fleet, ensure_ascii=False, separators=(",", ":")),
                )
    resources = (city or {}).get("resources")
    if isinstance(resources, dict):
        for res_name, amount in resources.items():
            key = str(res_name or "").strip()
            if not key or key in _RESERVED_COUNTRY_ATTRS:
                continue
            country.set(key, str(int(amount or 0)))
        if "military_points" in resources:
            mp_str = str(int(resources["military_points"] or 0))
            country.set("military_points", mp_str)
            country.set("owner_military_points", mp_str)
    shed_cap = max(int(profile.get("shed_capacity") or 0), DEFAULT_SHED_CAPACITY)
    if shed_cap > DEFAULT_SHED_CAPACITY:
        country.set("shed_capacity", str(shed_cap))
    # Native 4.07 building storehouse (`warehouse` / `warehouse_new`) switches:
    # `sqc_city_tools_toolbar::update_buttons_state` (`0x16c25ce -> 0xc67110`)
    # gates the Edit Toolbar's `warehouse_button` directly on `/country/@support_shed_functionality`,
    # and `fill_shed_content` (`0x1480220`) parses `/country/@shed` (`type_id:count,...`).
    country.set("support_shed_functionality", "true")
    country.set("support_shed_at_shop", "true")
    country.set("shed", _format_shed_attr((city or {}).get("shed"), type_id_resolver))
    country.set("roll_counter", str(max(0, int(profile.get("roll_counter") or 0))))
    # Emit full multi-room `room_information` whenever `room_states` is present so
    # native `0x01a1f01c` populates `country+892` for all rooms (same-room & cross-room
    # zone navigation at `0x011dc154`, room availability at `0x011cdac4`/`0x01556ab8`).
    # Native patch `0011` (`0x0175820a`) skips `sqc_field_bounds::load_from_country_info`'s
    # `room_information` override so `<field bounds=...>` stays authoritative for Shop -> Expand.
    if isinstance((city or {}).get("room_states"), dict) and city["room_states"]:
        country.set("room_information", _format_room_information(city))


def city_to_xml(
    city: dict[str, Any],
    template_xml: bytes | None = None,
    *,
    is_response_to_command: bool = False,
    field_all: bool = False,
    type_id_resolver: Callable[[str], int | None] | None = None,
    fill_contract_checker: Callable[[str], bool] | None = None,
    payments: list[dict[str, str]] | None = None,
) -> str:
    profile = city["profile"]
    effective_shed_cap = max(int(profile.get("shed_capacity") or 0), DEFAULT_SHED_CAPACITY)
    if template_xml:
        country = fromstring(template_xml.decode("utf-8"))
        _apply_profile_attrs(country, profile, city, type_id_resolver=type_id_resolver)
        if is_response_to_command:
            country.set("is_response_to_command", "true")
        field = country.find("field")
        if field is None:
            field = SubElement(
                country,
                "field",
                {
                    "zero_x": "45",
                    "zero_y": "45",
                    "size_x": "54",
                    "size_y": "54",
                    "bounds": '{"size_x":{"x":45,"y":45,"width":9,"height":9}}',
                },
            )
        _apply_field_bounds(field, city)
        if field_all:
            field.set("all", "true")
        if "objects" in city:
            _populate_field_objects(
                field,
                city["objects"],
                type_id_resolver=type_id_resolver,
                fill_contract_checker=fill_contract_checker,
                shed_capacity=effective_shed_cap,
            )
        barn = country.find("barn")
        if barn is None:
            barn = SubElement(country, "barn")
        _populate_barn_items(barn, city, type_id_resolver=type_id_resolver)
        _populate_quests(country, city)
        _populate_gifts(country, city)
        _populate_friends(country, city.get("friends") or [])
        _populate_military_orders(country, city)
        _populate_shipping_resources(country, city)
        _populate_payments(country, payments)
        return "<?xml version='1.0' encoding='UTF-8'?>" + tostring(country, encoding="unicode")

    country = Element(
        "country",
        {
            "spent_coins": "",
            "quest_flag": "0",
            "version": "",
            "adv_counter": "0",
            "request_reward_count": "0",
            "next_limited_request": "0",
            "wish_list": "",
            "shed": "",
            "staff": "{}",
            "staff_all": "{}",
            "visitors": "",
            "new_visitors": "0",
            "accelerated_items": "",
            "advance_items": "{}",
            "new_bonus": "",
            "bonus": "",
        },
    )
    _apply_profile_attrs(country, profile, city, type_id_resolver=type_id_resolver)
    if is_response_to_command:
        country.set("is_response_to_command", "true")
    field = SubElement(
        country,
        "field",
        {
            "zero_x": "45",
            "zero_y": "45",
            "size_x": "54",
            "size_y": "54",
            "bounds": '{"size_x":{"x":45,"y":45,"width":9,"height":9}}',
        },
    )
    _apply_field_bounds(field, city)
    if field_all:
        field.set("all", "true")
    _populate_field_objects(
        field,
        city.get("objects", []),
        type_id_resolver=type_id_resolver,
        fill_contract_checker=fill_contract_checker,
        shed_capacity=effective_shed_cap,
    )
    barn = SubElement(country, "barn")
    _populate_barn_items(barn, city, type_id_resolver=type_id_resolver)
    _populate_quests(country, city)
    _populate_gifts(country, city)
    _populate_friends(country, city.get("friends") or [])
    _populate_military_orders(country, city)
    _populate_shipping_resources(country, city)
    neighbors = SubElement(country, "neighbors", {"max_neighbors": "30", "last_suggest_neighbors_date": "0"})
    SubElement(neighbors, "new_neighbors")
    SubElement(country, "messages")
    _populate_payments(country, payments)
    return "<?xml version='1.0' encoding='UTF-8'?>" + tostring(country, encoding="unicode")


def command_ack_to_xml(
    profile_id: str,
    server_time: int,
    *,
    city: dict[str, Any] | None = None,
    template_xml: bytes | None = None,
    include_field: bool = False,
    partial_field_object: dict[str, Any] | None = None,
    include_barn: bool = False,
    include_gifts: bool = False,
    include_military_orders: bool = False,
    include_shipping_resources: bool = False,
    type_id_resolver: Callable[[str], int | None] | None = None,
    fill_contract_checker: Callable[[str], bool] | None = None,
    payments: list[dict[str, str]] | None = None,
) -> str:
    """Serialize the HTTP 200 XML acknowledgement for `POST /check_and_perform`.

    In 4.07 (`sqc_local_proxy_base::on_http_post_command_complete`, libaCity.so
    0x1ca7fc0..0x1ca8662):
    - Root `<country>` MUST carry `@user_id` and MUST NOT carry `<error>` or
      `<errors><error>` on success.
    - When `<field>` is omitted, the client cleanly commits `commiting_requests`
      (clearing the `OFFLINE` badge) without replacing live client animations.
    - A new rail site can carry its official ID in `<field all="false">`.
      The client merges it into the existing scene.
    - Other acknowledgements with `include_field=True` use `<field all="true">`
      to resync the client to authoritative SQLite state.
    - When `payments` is non-empty (`verify_purchase`), `<payments>` is included
      along with updated `coins`/`gold` on `<country>` so the IAP manager
      completes verification cleanly.
    """
    if include_field and partial_field_object is None and city is not None:
        return city_to_xml(
            city,
            template_xml,
            is_response_to_command=True,
            field_all=True,
            type_id_resolver=type_id_resolver,
            fill_contract_checker=fill_contract_checker,
            payments=payments,
        )
    country = Element(
        "country",
        {
            "owner_id": str(profile_id),
            "user_id": str(profile_id),
            "server_time": str(server_time),
            "time": str(server_time),
            "is_response_to_command": "true",
        },
    )
    if city is not None and "profile" in city:
        _apply_profile_attrs(country, city["profile"], city, type_id_resolver=type_id_resolver)
    if include_field and partial_field_object is not None and city is not None:
        field = SubElement(country, "field", {"all": "false"})
        _apply_field_bounds(field, city)
        _populate_field_objects(
            field, [partial_field_object], type_id_resolver=type_id_resolver,
            fill_contract_checker=fill_contract_checker,
        )
    if include_barn and city is not None:
        barn = SubElement(country, "barn")
        _populate_barn_items(barn, city, type_id_resolver=type_id_resolver)
    if include_gifts and city is not None:
        _populate_gifts(country, city)
    if include_military_orders and city is not None:
        _populate_military_orders(country, city, force=True)
    if include_shipping_resources and city is not None:
        _populate_shipping_resources(country, city, force=True)
    _populate_payments(country, payments)
    return "<?xml version='1.0' encoding='UTF-8'?>" + tostring(country, encoding="unicode")


def login_to_xml(profile_id: str, server_time: int) -> str:
    """Serialize the union of the old login and guest-field responses.

    4.07's `get_user_id` XML parser (libaCity.so 0x1bb1f7c..0x1bb1f94) treats
    ANY non-empty `status` attribute on the root element as "user has no field"
    (even `status="ok"`), so `status` must be omitted on successful login.
    """
    user_id = str(profile_id)
    response = Element(
        "response",
        {"found_unlinked": "false", "user_id": user_id, "auth_key": "local", "key": "local"},
    )
    SubElement(response, "user_id").text = user_id
    user = SubElement(response, "user", {"id": user_id, "user_id": user_id, "auth_key": "local", "key": "local"})
    SubElement(user, "user_id").text = user_id
    SubElement(user, "field", {"id": user_id, "user_id": user_id, "auth_key": "local", "key": "local"})
    SubElement(response, "access_token").text = "local"
    SubElement(response, "token").text = "local"
    SubElement(response, "auth_key").text = "local"
    SubElement(response, "sq_sig").text = "local"
    SubElement(response, "server_time").text = str(server_time)
    country = SubElement(response, "country", {"owner_id": user_id, "user_id": user_id})
    SubElement(country, "user_id").text = user_id
    SubElement(country, "field", {"id": user_id, "user_id": user_id, "auth_key": "local", "key": "local"})
    SubElement(response, "field", {"id": user_id, "user_id": user_id, "auth_key": "local", "key": "local"})
    social_ids = SubElement(response, "social_ids")
    SubElement(social_ids, "social_id", {"network": "SQS", "value": user_id})
    return "<?xml version='1.0' encoding='UTF-8'?>" + tostring(response, encoding="unicode")


def social_friends_xml(
    profile_id: str, server_time: int, friends: list[dict[str, Any]] | None = None
) -> str:
    country = Element(
        "country",
        {
            "owner_id": str(profile_id),
            "user_id": str(profile_id),
            "server_time": str(server_time),
        },
    )
    _populate_friends(country, friends or [])
    SubElement(country, "neighbors", {"max_neighbors": "30", "last_suggest_neighbors_date": "0"})
    return "<?xml version='1.0' encoding='UTF-8'?>" + tostring(country, encoding="unicode")


def empty_social_xml(profile_id: str, server_time: int) -> str:
    return social_friends_xml(profile_id, server_time, [])


def error_to_xml(code: str, message: str, path: str) -> str:
    root = Element("error", {"code": code, "path": path})
    root.text = message
    return "<?xml version='1.0' encoding='UTF-8'?>" + tostring(root, encoding="unicode")


def utc_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()
