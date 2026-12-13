from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


PROFILE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
NPC_IDS = ("npc_01", "npc_02", "npc_03")

DEFAULT_COINS = 41300
DEFAULT_GOLD = 3
DEFAULT_LEVEL = 1
DEFAULT_EXP = 6
DEFAULT_NEXT_LEVEL_EXP = 50
DEFAULT_POPULATION = 1115
DEFAULT_MAX_POPULATION = 2125
DEFAULT_NEXT_OBJECT_ID = 8645200
DEFAULT_NEXT_BARN_ID = 9000001


class ServiceError(Exception):
    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


@dataclass(frozen=True)
class CommandContext:
    """Authoritative time & profile context for a single 4.07 legacy command."""

    profile_id: str
    now_sec: int
    cmd_now_ms: int


def safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def parse_bool_flag(value: Any) -> int:
    if isinstance(value, bool):
        return 1 if value else 0
    s = str(value or "").strip().lower()
    return 1 if s in {"1", "true", "yes"} else 0


def parse_complex_fill(raw: Any) -> dict[str, int]:
    """Parse 4.07 `input_fill` complex_fill (`material:count,material:count`).

    Verified from `libaCity.so` (`0x19d23fc..0x19d24a0` and `0x19d28fc..0x19d29a4`):
    buildsite attached materials are serialized as comma-separated `key:count`
    pairs where `key` is the material `type_name` and `count` is a positive int.
    """
    if raw is None:
        return {}
    text = str(raw).strip()
    if not text or ":" not in text:
        return {}
    result: dict[str, int] = {}
    for entry in text.split(","):
        part = entry.strip()
        if ":" not in part:
            continue
        name, _, raw_count = part.partition(":")
        key = name.strip()
        count = safe_int(raw_count, 0)
        if key and count > 0:
            result[key] = result.get(key, 0) + count
    return result


def format_complex_fill(materials: dict[str, int]) -> str | None:
    """Format attached materials back into 4.07 `input_fill` (`key:count,...`)."""
    pairs = [f"{name}:{int(cnt)}" for name, cnt in sorted(materials.items()) if name and int(cnt) > 0]
    return ",".join(pairs) if pairs else None
