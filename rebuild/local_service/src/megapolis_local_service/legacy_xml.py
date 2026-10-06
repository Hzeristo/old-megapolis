from __future__ import annotations

from datetime import datetime, timezone
from html import escape
from typing import Any
from xml.etree.ElementTree import Element, SubElement, tostring


def _attr(value: Any) -> str:
    return escape(str(value), quote=True)


def city_to_xml(city: dict[str, Any]) -> str:
    profile = city["profile"]
    country = Element(
        "country",
        {
            "owner_id": _attr(profile["profile_id"]),
            "user_id": _attr(profile["profile_id"]),
            "level": "1",
            "exp": "0",
            "current_level_exp": "0",
            "next_level_exp": "50",
            "gold": _attr(profile["gold"]),
            "coins": _attr(profile["coins"]),
            "population": "1115",
            "max_population": "2125",
            "server_time": _attr(profile["logical_time"]),
        },
    )
    field = SubElement(country, "field")
    for obj in city["objects"]:
        SubElement(
            field,
            obj["type_name"],
            {
                "id": _attr(obj["object_id"]),
                "x": _attr(obj["x"]),
                "y": _attr(obj["y"]),
                "state": _attr(obj["state"]),
                "level": _attr(obj["level"]),
            },
        )
    barn = SubElement(country, "barn")
    for item_type, quantity in city["inventory"].items():
        SubElement(barn, "item", {"type": _attr(item_type), "count": _attr(quantity)})
    SubElement(country, "quests")
    SubElement(country, "gifts")
    SubElement(country, "friends")
    neighbors = SubElement(country, "neighbors")
    SubElement(neighbors, "new_neighbors")
    SubElement(country, "messages")
    return "<?xml version='1.0' encoding='UTF-8'?>" + tostring(country, encoding="unicode")


def login_to_xml(profile_id: str, server_time: int) -> str:
    """Serialize the union of the old login and guest-field responses."""
    user_id = str(profile_id)
    response = Element(
        "response",
        {"status": "ok", "found_unlinked": "false", "user_id": user_id, "auth_key": "local", "key": "local"},
    )
    SubElement(response, "status").text = "ok"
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
