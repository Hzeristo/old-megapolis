from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable
from xml.etree.ElementTree import Element, SubElement, fromstring, tostring

from .models import parse_complex_fill


def _populate_barn_items(barn: Element, city: dict[str, Any]) -> None:
    """Populate `<barn>` using exact 4.07 XML format (`libaCity.so` 0x1a25488).

    4.07 reads each child element tag as the material/building `type_name` and
    reads attributes `id`, `quantity`, and `updated_at` (`0x19d4280..0x19d4428`).
    Always clears existing children first so emptying the barn never leaves
    stale template items behind.
    """
    for child in list(barn):
        barn.remove(child)
    barn_items = city.get("barn")
    if isinstance(barn_items, list):
        for idx, item in enumerate(barn_items, start=9000001):
            type_name = str(item.get("type_name") or "").strip()
            qty = int(item.get("quantity") or 0)
            if not type_name or qty <= 0:
                continue
            attrs = {
                "id": str(item.get("id") or idx),
                "quantity": str(qty),
            }
            updated_at = int(item.get("updated_at") or 0)
            if updated_at > 0:
                attrs["updated_at"] = str(updated_at)
            SubElement(barn, type_name, attrs)
        return
    for idx, (item_type, quantity) in enumerate((city.get("inventory") or {}).items(), start=9000001):
        qty = int(quantity or 0)
        if item_type and qty > 0:
            SubElement(barn, str(item_type), {"id": str(idx), "quantity": str(qty)})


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
) -> None:
    for child in list(field):
        field.remove(child)
    for idx, obj in enumerate(objects, start=8645139):
        raw_id = str(obj["object_id"])
        numeric_id = raw_id if raw_id.isdigit() else str(idx)
        raw_state = str(obj["state"])
        numeric_state = raw_state if raw_state.isdigit() else "2"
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
        if obj.get("output_fill") is not None:
            attrs["output_fill"] = str(obj["output_fill"])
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
            # Verified via `libaCity.so` (`0x148b580` get_smart_contract_id,
            # `0x1492ddc` get_contract_output, `0x1493f50` get_contract_input):
            # 4.07 reads `contract_input` during `state='3'` (working/in-flight)
            # and `contract_output` during `state='4'/'5'` (ready/expired).
            if numeric_state in {"4", "5"}:
                attrs["contract_output"] = wire_cid
            else:
                attrs["contract_input"] = wire_cid
            attrs["contract_id"] = wire_cid
        for k, v in (obj.get("extra_attrs") or {}).items():
            if k not in attrs and k != "route_stops" and v is not None and str(v) != "":
                attrs[str(k)] = str(v)
        SubElement(field, str(obj["type_name"]), attrs)


def _apply_profile_attrs(country: Element, profile: dict[str, Any]) -> None:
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
    country.set("respect", str(profile.get("respect", 0)))
    country.set("respect_level", str(profile.get("respect_level", 1)))
    country.set("server_time", str(profile["logical_time"]))
    country.set("time", str(profile["logical_time"]))


def city_to_xml(
    city: dict[str, Any],
    template_xml: bytes | None = None,
    *,
    is_response_to_command: bool = False,
    field_all: bool = False,
    type_id_resolver: Callable[[str], int | None] | None = None,
) -> str:
    profile = city["profile"]
    if template_xml:
        country = fromstring(template_xml.decode("utf-8"))
        _apply_profile_attrs(country, profile)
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
        if field_all:
            field.set("all", "true")
        if city.get("objects"):
            _populate_field_objects(field, city["objects"], type_id_resolver=type_id_resolver)
        barn = country.find("barn")
        if barn is None:
            barn = SubElement(country, "barn")
        _populate_barn_items(barn, city)
        return "<?xml version='1.0' encoding='UTF-8'?>" + tostring(country, encoding="unicode")

    country = Element(
        "country",
        {
            "spent_coins": "",
            "auto": "",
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
    _apply_profile_attrs(country, profile)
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
    if field_all:
        field.set("all", "true")
    _populate_field_objects(field, city.get("objects", []), type_id_resolver=type_id_resolver)
    barn = SubElement(country, "barn")
    _populate_barn_items(barn, city)
    SubElement(country, "quests")
    gifts = SubElement(country, "gifts")
    SubElement(gifts, "received")
    SubElement(gifts, "available")
    SubElement(country, "friends")
    neighbors = SubElement(country, "neighbors", {"max_neighbors": "9", "last_suggest_neighbors_date": "0"})
    SubElement(neighbors, "new_neighbors")
    SubElement(country, "messages")
    return "<?xml version='1.0' encoding='UTF-8'?>" + tostring(country, encoding="unicode")


def command_ack_to_xml(
    profile_id: str,
    server_time: int,
    *,
    city: dict[str, Any] | None = None,
    template_xml: bytes | None = None,
    include_field: bool = False,
    type_id_resolver: Callable[[str], int | None] | None = None,
) -> str:
    """Serialize the HTTP 200 XML acknowledgement for `POST /check_and_perform`.

    In 4.07 (`sqc_local_proxy_base::on_http_post_command_complete`, libaCity.so
    0x1ca7fc0..0x1ca8662):
    - Root `<country>` MUST carry `@user_id` and MUST NOT carry `<error>` or
      `<errors><error>` on success.
    - When `<field>` is omitted, the client cleanly commits `commiting_requests`
      (clearing the `OFFLINE` badge) without replacing live client animations.
    - When `include_field=True` (e.g. after rejecting an invalid cooldown action),
      returning `<field all="true">` forces the client to resync to authoritative
      SQLite state.
    """
    if include_field and city is not None:
        return city_to_xml(
            city,
            template_xml,
            is_response_to_command=True,
            field_all=True,
            type_id_resolver=type_id_resolver,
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


def empty_social_xml(profile_id: str, server_time: int) -> str:
    country = Element("country", {"owner_id": str(profile_id), "server_time": str(server_time)})
    SubElement(country, "friends")
    SubElement(country, "neighbors")
    return "<?xml version='1.0' encoding='UTF-8'?>" + tostring(country, encoding="unicode")


def error_to_xml(code: str, message: str, path: str) -> str:
    root = Element("error", {"code": code, "path": path})
    root.text = message
    return "<?xml version='1.0' encoding='UTF-8'?>" + tostring(root, encoding="unicode")


def utc_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()
