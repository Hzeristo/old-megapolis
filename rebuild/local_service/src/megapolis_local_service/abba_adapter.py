from __future__ import annotations

import argparse
import json
import struct
from pathlib import Path
from typing import Any

# Verified key-ID shift between 2018 4.07.22480 (`libaCity.so`) and 2026
# live-rev83782-sidechannel `city_items_2.bin` (`abba\x02`).
#
# Between 2018 and 2026, Social Quantum inserted an enum key between IDs 70 and
# 78, shifting top-level object property IDs in 72..136 by +1 while leaving
# IDs 1..70 and 600..755 unchanged.
#
# Key gameplay impacts fixed by remapping back to 4.07 IDs:
#   - 87 -> 86: `stage_length` (ms) on `house_base` (log_hut=300000, bungalow_new=900000).
#     Without this remap, 4.07 reads rev-83782 id=86 (=1 / =3) as 1ms/3ms cooldown!
#   - 86 -> 85: `extra_exp` / build metadata integer
#   - 82 -> 81: `shop_department` ('houses', 'leisures', ...)
#   - 90 -> 89: `type_id` (fixes `ERROR read data with id'89'!!!` spam)
#   - 95 -> 94: `water_consume`
#   - 96 -> 95: `water_produce` (fixes starter Water HUD showing `0 / lim: 9` -> `9 / lim: 20`)
#   - 97 -> 96: `width`
REV83782_TO_407_TOP_KEY_MAP: dict[int, int] = {
    72: 71,
    78: 77,
    80: 79,
    81: 80,
    82: 81,
    83: 82,
    84: 83,
    85: 84,
    86: 85,
    87: 86,
    88: 87,
    89: 88,
    90: 89,
    94: 93,
    95: 94,
    96: 95,
    97: 96,
    105: 104,
    106: 105,
    107: 106,
    108: 107,
    109: 108,
    110: 109,
    113: 112,
    118: 117,
    119: 118,
    120: 119,
    121: 120,
    122: 121,
    127: 126,
    133: 132,
    134: 131,  # icon_name str (avoids collision with 135 -> 134 i32)
    135: 134,
    136: 135,
}

_SCALAR_SIZES: dict[int, int] = {
    0x01: 1,  # bool
    0x02: 1,  # u8
    0x04: 4,  # i32
    0x05: 4,  # f32
    0x06: 8,  # i64
    0x08: 4,  # string index (u32)
    0x09: 1,  # byte
    0x10: 8,  # f64
}


def _read_count(buf: memoryview | bytes | bytearray, pos: int, size_bits: int) -> tuple[int, int]:
    if size_bits == 0x40:
        return buf[pos], pos + 1
    if size_bits == 0x80:
        return struct.unpack_from("<H", buf, pos)[0], pos + 2
    return struct.unpack_from("<I", buf, pos)[0], pos + 4


def _skip_abba2_value(buf: memoryview | bytes | bytearray, pos: int) -> int:
    tag = buf[pos]
    pos += 1
    size_bits = tag & 0xC0
    base_type = tag & 0x3F
    if size_bits == 0:
        size = _SCALAR_SIZES.get(base_type)
        if size is None:
            raise ValueError(f"Unknown abba v2 scalar tag 0x{tag:02x} at offset {pos - 1}")
        return pos + size
    cnt, pos = _read_count(buf, pos, size_bits)
    if base_type == 0x00:
        for _ in range(cnt):
            pos += 2  # u16 key
            pos = _skip_abba2_value(buf, pos)
        return pos
    elem_size = _SCALAR_SIZES.get(base_type)
    if elem_size is None:
        raise ValueError(f"Unknown abba v2 array tag 0x{tag:02x} at offset {pos - 1}")
    return pos + cnt * elem_size


def _locate_string_table(buf: bytes | bytearray) -> tuple[int, list[int]]:
    """Locate the abba v2 string pool and offset array inside root key 500."""
    if len(buf) < 12 or buf[:4] != b"abba" or struct.unpack_from("<I", buf, 4)[0] != 2:
        raise ValueError("Input is not an abba v2 binary")
    pos = 8
    tag = buf[pos]
    pos += 1
    if (tag & 0x3F) != 0x00 or (tag & 0xC0) == 0:
        raise ValueError("Root node of abba v2 is not a dictionary")
    cnt, pos = _read_count(buf, pos, tag & 0xC0)
    pool_start: int | None = None
    offsets: list[int] | None = None
    for _ in range(cnt):
        key = struct.unpack_from("<H", buf, pos)[0]
        pos += 2
        if key == 500:
            sub_tag = buf[pos]
            pos += 1
            sub_cnt, pos = _read_count(buf, pos, sub_tag & 0xC0)
            for _ in range(sub_cnt):
                sk = struct.unpack_from("<H", buf, pos)[0]
                pos += 2
                vtag = buf[pos]
                pos += 1
                vcnt, pos = _read_count(buf, pos, vtag & 0xC0)
                if sk == 1:
                    pool_start = pos
                    pos += vcnt
                elif sk == 2:
                    elem_sz = _SCALAR_SIZES[vtag & 0x3F]
                    total_bytes = vcnt * elem_sz
                    offsets = list(struct.unpack_from(f"<{total_bytes // 4}I", buf, pos))
                    pos += total_bytes
                else:
                    pos = _skip_abba2_value(buf, pos - 1)
            break
        pos = _skip_abba2_value(buf, pos)
    if pool_start is None or offsets is None:
        raise ValueError("Could not locate string pool (key 500) in abba v2 binary")
    return pool_start, offsets


def adapt_city_items_for_407(src_path: str | Path, dst_path: str | Path) -> dict[str, Any]:
    """Rewrite shifted rev-83782 top-level object property IDs in-place for 4.07."""
    raw = bytearray(Path(src_path).read_bytes())
    if len(raw) < 12 or raw[:4] != b"abba" or struct.unpack_from("<I", raw, 4)[0] != 2:
        raise ValueError(f"{src_path} is not a valid abba v2 city_items_2.bin file")

    pos = 8
    root_tag = raw[pos]
    pos += 1
    root_cnt, pos = _read_count(raw, pos, root_tag & 0xC0)

    objects_scanned = 0
    keys_remapped = 0
    remapped_by_id: dict[int, int] = {}

    for _ in range(root_cnt):
        root_key = struct.unpack_from("<H", raw, pos)[0]
        pos += 2
        if root_key == 500:
            pos = _skip_abba2_value(raw, pos)
            continue
        obj_tag = raw[pos]
        pos += 1
        if (obj_tag & 0x3F) != 0x00 or (obj_tag & 0xC0) == 0:
            pos = _skip_abba2_value(raw, pos - 1)
            continue
        obj_cnt, pos = _read_count(raw, pos, obj_tag & 0xC0)
        objects_scanned += 1
        for _ in range(obj_cnt):
            k_off = pos
            k = struct.unpack_from("<H", raw, k_off)[0]
            pos += 2
            new_k = REV83782_TO_407_TOP_KEY_MAP.get(k)
            if new_k is not None:
                struct.pack_into("<H", raw, k_off, new_k)
                keys_remapped += 1
                remapped_by_id[k] = remapped_by_id.get(k, 0) + 1
            pos = _skip_abba2_value(raw, pos)

    if pos != len(raw):
        raise ValueError(f"Parse ended at {pos} != file length {len(raw)}")

    dst = Path(dst_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(raw)
    return {
        "src": str(src_path),
        "dst": str(dst),
        "size": len(raw),
        "objects_scanned": objects_scanned,
        "keys_remapped": keys_remapped,
        "remapped_counts": {str(k): v for k, v in sorted(remapped_by_id.items())},
    }


def extract_catalog_from_abba2(
    city_items_path: str | Path, *, adapted_407: bool = True
) -> dict[str, dict[str, Any]]:
    """Extract gameplay-relevant object stats from an abba v2 city_items_2.bin."""
    buf = Path(city_items_path).read_bytes()
    pool_start, offsets = _locate_string_table(buf)

    def get_str(idx: int) -> str:
        if idx < 0 or idx >= len(offsets):
            return ""
        start = pool_start + offsets[idx]
        end = buf.find(b"\x00", start)
        if end == -1:
            end = start
        return buf[start:end].decode("utf-8", "replace")

    if adapted_407:
        k_stage_len = 86
        k_shop_dept = 81
        k_type_id = 89
        k_water_consume = 94
        k_water_produce = 95
        k_width = 96
    else:
        k_stage_len = 87
        k_shop_dept = 82
        k_type_id = 90
        k_water_consume = 95
        k_water_produce = 96
        k_width = 97

    wanted_int_keys = {
        1: "abandoned_length",
        5: "time_build_length",
        17: "cost_buy_game",
        20: "cost_buy_real",
        24: "cost_sell_game",
        31: "build_exp",
        34: "extra_coins",
        35: "exp",
        43: "height",
        46: "level",
        54: "max_population_increase",
        64: "population_increase",
        67: "power_consume",
        68: "power_produce",
        k_stage_len: "stage_length",
        k_type_id: "type_id",
        k_water_consume: "water_consume",
        k_water_produce: "water_produce",
        k_width: "width",
    }
    wanted_str_keys = {
        58: "type_name",
        59: "superclass",
        k_shop_dept: "shop_department",
    }

    pos = 8
    root_tag = buf[pos]
    pos += 1
    root_cnt, pos = _read_count(buf, pos, root_tag & 0xC0)

    objects: dict[str, dict[str, Any]] = {}
    for _ in range(root_cnt):
        root_key = struct.unpack_from("<H", buf, pos)[0]
        pos += 2
        if root_key == 500:
            pos = _skip_abba2_value(buf, pos)
            continue
        obj_tag = buf[pos]
        pos += 1
        if (obj_tag & 0x3F) != 0x00 or (obj_tag & 0xC0) == 0:
            pos = _skip_abba2_value(buf, pos - 1)
            continue
        obj_cnt, pos = _read_count(buf, pos, obj_tag & 0xC0)
        entry: dict[str, Any] = {}
        for _ in range(obj_cnt):
            k = struct.unpack_from("<H", buf, pos)[0]
            pos += 2
            vtag = buf[pos]
            if k in wanted_int_keys and vtag == 0x04:
                entry[wanted_int_keys[k]] = struct.unpack_from("<i", buf, pos + 1)[0]
                pos += 5
            elif k in wanted_str_keys and vtag == 0x08:
                entry[wanted_str_keys[k]] = get_str(struct.unpack_from("<I", buf, pos + 1)[0])
                pos += 5
            else:
                pos = _skip_abba2_value(buf, pos)
        type_name = entry.pop("type_name", None)
        if type_name:
            objects[type_name] = entry
    return objects


def main() -> None:
    parser = argparse.ArgumentParser(description="Adapt rev-83782 city_items_2.bin key IDs for Megapolis 4.07")
    parser.add_argument("src", type=Path, help="Input rev-83782 city_items_2.bin")
    parser.add_argument("dst", type=Path, help="Output 4.07-adapted city_items_2.bin")
    parser.add_argument(
        "--export-catalog",
        type=Path,
        default=None,
        help="Optional path to export extracted gameplay catalog JSON",
    )
    args = parser.parse_args()
    report = adapt_city_items_for_407(args.src, args.dst)
    print(json.dumps(report, indent=2))
    if args.export_catalog:
        catalog = extract_catalog_from_abba2(args.dst, adapted_407=True)
        args.export_catalog.parent.mkdir(parents=True, exist_ok=True)
        args.export_catalog.write_text(
            json.dumps({"version": "abba2-407-adapted", "objects": catalog}, ensure_ascii=False),
            encoding="utf-8",
        )
        print(f"Exported {len(catalog)} objects to {args.export_catalog}")


if __name__ == "__main__":
    main()
