from __future__ import annotations

import argparse
import json
import struct
import zipfile
from pathlib import Path
from typing import Any

# Verified key-ID shift between 2018 4.07.22480 (`libaCity.so`) and 2026
# live-rev83782-sidechannel `city_items_2.bin` (`abba\x02`).
#
# Between 2018 and 2026, Social Quantum inserted an enum key between IDs 70 and
# 72, shifting the entire contiguous object property enum range 72..148 (both
# top-level fields and their nested container sub-keys) by +1 while leaving
# IDs 1..70 and 600..15000 unchanged.
#
# Key gameplay impacts fixed by remapping back to 4.07 IDs:
#   - 73->{74} -> 72->{73}: `sqc_city_object_info` kindred/replace type list
#   - 75 -> 74: `arr_09` on all 49,059 objects. Without remapping 75->74 and
#     76->{77} -> 75->{76}, `sqc_city_buildingplace_info::read_from` (0x13bdf9a)
#     attempts to read key 75 (`arr_09`) as a dict, throws 281+ C++ exceptions
#     (`[storage_read_stl_t::read_from] cannot read value`), and aborts BEFORE
#     reading x/y/id (keys 65/66/61) — making ALL map infrastructure disappear!
#   - 82 -> 81: `shop_department` ('houses', 'leisures', ...)
#   - 86 -> 85: `extra_exp` / build metadata integer
#   - 87 -> 86: `stage_length` (ms) on `house_base` (log_hut=300000, bungalow_new=900000)
#   - 90 -> 89: `type_id` (fixes `ERROR read data with id'89'!!!` spam)
#   - 94->{93:{91,92}} -> 93->{92:{90,91}}: `expand_base` territory bounds
#   - 95 -> 94: `water_consume`, 96 -> 95: `water_produce`, 97 -> 96: `width`
#   - 111->{112} -> 110->{111}: `features` list (43,144 items)
#   - 114..116 -> 113..115, 124 -> 123, 137..148 -> 136..147 (incl. 146->{147} -> 145->{146})
#   - 10436 = 1 (i32) injected on `auto_creatable_building_place` and
#     require-gated `building_place` objects: in 4.07 `sqc_city_buildingplace_info`
#     (`0x13be056` / `0x175cbe2`), `[this+1096]` defaults to 0 (`OR` mode:
#     `level <= player_level || requires_ok`). Rev-83782 removed key 10436,
#     causing 296 locked/event/endgame `auto_creatable_building_place` objects
#     with `level=1` (e.g. `ancient_tower_chimes`, `ges_cliona`, `biomass_plant`)
#     to ignore their `key 75`/`626` unlock requirements and auto-create at Level 1,
#     boosting new cities straight to Level 22! Setting `10436 = 1` restores `AND`
#     mode (`level <= player_level && requires_ok`).
BUILDING_PLACE_REQUIRE_MODE_KEY = 10436
BUILDING_PLACE_REQUIRE_MODE_AND = 1

REV83782_TO_407_TOP_KEY_MAP: dict[int, int] = {
    72: 71,
    73: 72,
    75: 74,
    76: 75,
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
    111: 110,
    113: 112,
    114: 113,
    115: 114,
    116: 115,
    118: 117,
    119: 118,
    120: 119,
    121: 120,
    122: 121,
    124: 123,
    127: 126,
    133: 132,
    134: 131,  # icon_name str (avoids collision with 135 -> 134 i32)
    135: 134,
    136: 135,
    137: 136,
    138: 137,
    139: 138,
    140: 139,
    141: 140,
    143: 142,
    145: 144,
    146: 145,
    148: 147,
}

# Verified nested sub-key remappings keyed by original rev-83782 top-level key.
# Each entry maps old_child_key -> (new_child_key, optional_grandchild_map).
REV83782_TO_407_NESTED_KEY_SPEC: dict[int, dict[int, tuple[int, dict[int, int] | None]]] = {
    73: {74: (73, None)},
    76: {77: (76, None)},
    94: {93: (92, {91: 90, 92: 91})},
    111: {112: (111, None)},
    146: {147: (146, None)},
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


def _remap_nested_dict_keys(
    raw: bytearray,
    pos: int,
    spec: dict[int, tuple[int, dict[int, int] | None]],
    remapped_nested: dict[str, int],
) -> tuple[int, int]:
    """Remap known shifted sub-keys inside a dict value in-place, returning (new_pos, count)."""
    tag = raw[pos]
    size_bits = tag & 0xC0
    base_type = tag & 0x3F
    if base_type != 0x00 or size_bits == 0:
        return _skip_abba2_value(raw, pos), 0
    pos += 1
    cnt, pos = _read_count(raw, pos, size_bits)
    remapped = 0
    for _ in range(cnt):
        ck_off = pos
        ck = struct.unpack_from("<H", raw, ck_off)[0]
        pos += 2
        rule = spec.get(ck)
        if rule is not None:
            new_ck, grand_map = rule
            struct.pack_into("<H", raw, ck_off, new_ck)
            remapped += 1
            tag_name = f"{ck}->{new_ck}"
            remapped_nested[tag_name] = remapped_nested.get(tag_name, 0) + 1
            if grand_map is not None:
                grand_spec = {gk: (gnk, None) for gk, gnk in grand_map.items()}
                pos, sub_remapped = _remap_nested_dict_keys(raw, pos, grand_spec, remapped_nested)
                remapped += sub_remapped
                continue
        pos = _skip_abba2_value(raw, pos)
    return pos, remapped


def _encode_dict_header(count: int) -> bytes:
    if count <= 0xFF:
        return struct.pack("<BB", 0x40, count)
    if count <= 0xFFFF:
        return struct.pack("<BH", 0x80, count)
    return struct.pack("<BI", 0xC0, count)


def adapt_city_items_for_407(src_path: str | Path, dst_path: str | Path) -> dict[str, Any]:
    """Rewrite shifted rev-83782 object property IDs (top-level & nested) for 4.07.

    Also injects `key 10436 = 1` (AND-mode requirement/level gate) on
    `auto_creatable_building_place` and require-gated `building_place` objects
    so locked post-2018 event/endgame landmarks do not bypass `key 75`/`626`.
    """
    raw = bytearray(Path(src_path).read_bytes())
    if len(raw) < 12 or raw[:4] != b"abba" or struct.unpack_from("<I", raw, 4)[0] != 2:
        raise ValueError(f"{src_path} is not a valid abba v2 city_items_2.bin file")

    pool_start, offsets = _locate_string_table(raw)

    def get_str(idx: int) -> str:
        if idx < 0 or idx >= len(offsets):
            return ""
        start = pool_start + offsets[idx]
        end = raw.find(b"\x00", start)
        if end == -1:
            end = start
        return raw[start:end].decode("utf-8", "replace")

    pos = 8
    root_tag = raw[pos]
    pos += 1
    root_cnt, pos = _read_count(raw, pos, root_tag & 0xC0)

    out = bytearray(raw[:pos])
    objects_scanned = 0
    keys_remapped = 0
    nested_keys_remapped = 0
    require_mode_injected = 0
    remapped_by_id: dict[int, int] = {}
    remapped_nested: dict[str, int] = {}

    injected_kv = struct.pack("<HBi", BUILDING_PLACE_REQUIRE_MODE_KEY, 0x04, BUILDING_PLACE_REQUIRE_MODE_AND)

    for _ in range(root_cnt):
        entry_start = pos
        root_key = struct.unpack_from("<H", raw, pos)[0]
        pos += 2
        if root_key == 500:
            pos = _skip_abba2_value(raw, pos)
            out += raw[entry_start:pos]
            continue
        obj_tag = raw[pos]
        pos += 1
        if (obj_tag & 0x3F) != 0x00 or (obj_tag & 0xC0) == 0:
            pos = _skip_abba2_value(raw, pos - 1)
            out += raw[entry_start:pos]
            continue
        obj_cnt, pos = _read_count(raw, pos, obj_tag & 0xC0)
        fields_start = pos
        objects_scanned += 1

        superclass = ""
        has_requires = False
        has_require_mode = False

        for _ in range(obj_cnt):
            k_off = pos
            k = struct.unpack_from("<H", raw, k_off)[0]
            pos += 2
            vtag = raw[pos]
            if k == 59 and vtag == 0x08:
                superclass = get_str(struct.unpack_from("<I", raw, pos + 1)[0])
            elif k in (76, 626) and (vtag & 0x3F) == 0x00 and (vtag & 0xC0) != 0:
                sub_cnt, _ = _read_count(raw, pos + 1, vtag & 0xC0)
                if sub_cnt > 0:
                    has_requires = True
            elif k == BUILDING_PLACE_REQUIRE_MODE_KEY:
                has_require_mode = True

            new_k = REV83782_TO_407_TOP_KEY_MAP.get(k)
            if new_k is not None:
                struct.pack_into("<H", raw, k_off, new_k)
                keys_remapped += 1
                remapped_by_id[k] = remapped_by_id.get(k, 0) + 1
            nested_spec = REV83782_TO_407_NESTED_KEY_SPEC.get(k)
            if nested_spec is not None:
                pos, n_sub = _remap_nested_dict_keys(raw, pos, nested_spec, remapped_nested)
                nested_keys_remapped += n_sub
            else:
                pos = _skip_abba2_value(raw, pos)

        should_inject = (not has_require_mode) and (
            superclass == "auto_creatable_building_place"
            or (superclass == "building_place" and has_requires)
        )
        if should_inject:
            out += struct.pack("<H", root_key)
            out += _encode_dict_header(obj_cnt + 1)
            out += raw[fields_start:pos]
            out += injected_kv
            require_mode_injected += 1
        else:
            out += raw[entry_start:pos]

    if pos != len(raw):
        raise ValueError(f"Parse ended at {pos} != file length {len(raw)}")

    dst = Path(dst_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(out)
    return {
        "src": str(src_path),
        "dst": str(dst),
        "size": len(out),
        "objects_scanned": objects_scanned,
        "keys_remapped": keys_remapped,
        "nested_keys_remapped": nested_keys_remapped,
        "require_mode_injected": require_mode_injected,
        "remapped_counts": {str(k): v for k, v in sorted(remapped_by_id.items())},
        "remapped_nested_counts": dict(sorted(remapped_nested.items())),
    }


def adapt_city_hierarchy_for_407(
    hierarchy_path: str | Path,
    drawings_path: str | Path,
    dst_path: str | Path,
) -> dict[str, Any]:
    """Merge rev-83782 `drawings.yml` (`drawing:` root) back into `city_hierarchy.yml` for 4.07.

    Megapolis 4.07 (`sqc_city_drawing_provider`) parses the `drawing:` section
    (containing `auto_build_place`, `auto_build_place_room_*`, `complex_objects`,
    `stage_animations`, `has_animation`, etc.) directly inside `city_hierarchy.yml`,
    whereas later CDN revisions split it out into a separate `drawings.yml` file.
    """
    h_src = Path(hierarchy_path)
    d_src = Path(drawings_path)
    h_txt = h_src.read_text(encoding="utf-8")
    d_txt = d_src.read_text(encoding="utf-8")

    has_drawing_in_h = any(line.startswith("drawing:") for line in h_txt.splitlines())
    has_drawing_in_d = any(line.startswith("drawing:") for line in d_txt.splitlines())
    if not has_drawing_in_d:
        raise ValueError(f"{d_src} does not contain a top-level 'drawing:' section")

    if has_drawing_in_h:
        merged = h_txt
        appended = False
    else:
        merged = h_txt.rstrip() + "\n\n" + d_txt.lstrip()
        if not merged.endswith("\n"):
            merged += "\n"
        appended = True

    # Offline single-player compatibility for Room 2 (Tourist Island):
    # Rev-83782 gated room_2 behind live event 20949 (`open_by: "event"`), which
    # never fires offline. Replace with `open_by_level: 33` (matching its
    # `need_anonse.level`) while preserving early buy unlocks from city_options.
    room2_event_block = (
        '  room_2:\n'
        '    lock: "tourist_island_unlock"\n'
        '    open_by: "event"\n'
        '    associated_event: 20949\n'
    )
    room2_offline_block = (
        '  room_2:\n'
        '    lock: "tourist_island_unlock"\n'
        '    open_by_level: 33\n'
    )
    room2_adapted = False
    if room2_event_block in merged:
        merged = merged.replace(room2_event_block, room2_offline_block, 1)
        room2_adapted = True
    elif room2_event_block.replace("\n", "\r\n") in merged:
        merged = merged.replace(
            room2_event_block.replace("\n", "\r\n"),
            room2_offline_block.replace("\n", "\r\n"),
            1,
        )
        room2_adapted = True

    dst = Path(dst_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(merged, encoding="utf-8")
    return {
        "hierarchy_src": str(h_src),
        "drawings_src": str(d_src),
        "dst": str(dst),
        "appended_drawing_section": appended,
        "room2_offline_adapted": room2_adapted,
        "size": dst.stat().st_size,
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
        k_shop_avail = 82
        k_type_id = 89
        k_water_consume = 94
        k_water_produce = 95
        k_width = 96
    else:
        k_stage_len = 87
        k_shop_dept = 82
        k_shop_avail = 83
        k_type_id = 90
        k_water_consume = 95
        k_water_produce = 96
        k_width = 97

    wanted_int_keys = {
        1: "abandoned_length",
        5: "time_build_length",
        17: "cost_buy_game",
        20: "cost_buy_real",
        22: "expand_invites",
        24: "cost_sell_game",
        31: "build_exp",
        34: "extra_coins",
        35: "exp",
        43: "height",
        46: "level",
        49: "expand_size",
        54: "max_population_increase",
        64: "population_increase",
        67: "power_consume",
        68: "power_produce",
        k_stage_len: "stage_length",
        k_type_id: "type_id",
        k_water_consume: "water_consume",
        k_water_produce: "water_produce",
        k_width: "width",
        621: "expand_acts_group",
        10095: "expand_acts",
    }
    wanted_str_keys = {
        40: "expand_zone",
        58: "type_name",
        59: "superclass",
        69: "produce",
        k_shop_dept: "shop_department",
    }
    wanted_bool_keys = {
        k_shop_avail: "shop_available",
    }

    def decode_room_ids_container(pos: int) -> tuple[list[int], int]:
        """Decode key 10070 (`{10071: room_id, ...}`)."""
        tag = buf[pos]
        if (tag & 0x3F) != 0x00 or (tag & 0xC0) == 0:
            return [], _skip_abba2_value(buf, pos)
        pos += 1
        cnt, pos = _read_count(buf, pos, tag & 0xC0)
        rooms: list[int] = []
        for _ in range(cnt):
            ck = struct.unpack_from("<H", buf, pos)[0]
            pos += 2
            vtag = buf[pos]
            if ck == 10071 and vtag == 0x04:
                rooms.append(struct.unpack_from("<i", buf, pos + 1)[0])
                pos += 5
            else:
                pos = _skip_abba2_value(buf, pos)
        return rooms, pos

    def decode_contracts_container(pos: int) -> tuple[list[str], int]:
        """Decode key 16 (`{15: contract_name | [contract_names...]}`)."""
        tag = buf[pos]
        if (tag & 0x3F) != 0x00 or (tag & 0xC0) == 0:
            return [], _skip_abba2_value(buf, pos)
        pos += 1
        cnt, pos = _read_count(buf, pos, tag & 0xC0)
        contracts: list[str] = []
        for _ in range(cnt):
            ck = struct.unpack_from("<H", buf, pos)[0]
            pos += 2
            vtag = buf[pos]
            if ck == 15 and vtag == 0x08:
                name = get_str(struct.unpack_from("<I", buf, pos + 1)[0])
                if name:
                    contracts.append(name)
                pos += 5
            else:
                pos = _skip_abba2_value(buf, pos)
        return contracts, pos

    def decode_materials_container(pos: int) -> tuple[dict[str, int], int]:
        """Decode key 53 (`{52: {50: material_name, 51: count}, ...}`)."""
        tag = buf[pos]
        if (tag & 0x3F) != 0x00 or (tag & 0xC0) == 0:
            return {}, _skip_abba2_value(buf, pos)
        pos += 1
        cnt, pos = _read_count(buf, pos, tag & 0xC0)
        materials: dict[str, int] = {}
        for _ in range(cnt):
            ck = struct.unpack_from("<H", buf, pos)[0]
            pos += 2
            vtag = buf[pos]
            if ck == 52 and (vtag & 0x3F) == 0x00 and (vtag & 0xC0) != 0:
                pos += 1
                sub_cnt, pos = _read_count(buf, pos, vtag & 0xC0)
                mat_name = ""
                mat_qty = 0
                for _ in range(sub_cnt):
                    sk = struct.unpack_from("<H", buf, pos)[0]
                    pos += 2
                    stag = buf[pos]
                    if sk == 50 and stag == 0x08:
                        mat_name = get_str(struct.unpack_from("<I", buf, pos + 1)[0])
                        pos += 5
                    elif sk == 51 and stag == 0x04:
                        mat_qty = struct.unpack_from("<i", buf, pos + 1)[0]
                        pos += 5
                    else:
                        pos = _skip_abba2_value(buf, pos)
                if mat_name and mat_qty > 0:
                    materials[mat_name] = materials.get(mat_name, 0) + mat_qty
            else:
                pos = _skip_abba2_value(buf, pos)
        return materials, pos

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
                val_int = struct.unpack_from("<i", buf, pos + 1)[0]
                # Omit zero values on sparse expand-only fields to keep catalog compact.
                if val_int != 0 or k not in (22, 49, 621, 10095):
                    entry[wanted_int_keys[k]] = val_int
                pos += 5
            elif k in wanted_bool_keys and vtag == 0x01:
                entry[wanted_bool_keys[k]] = bool(buf[pos + 1])
                pos += 2
            elif k in wanted_str_keys and vtag == 0x08:
                val_str = get_str(struct.unpack_from("<I", buf, pos + 1)[0])
                if val_str:
                    entry[wanted_str_keys[k]] = val_str
                pos += 5
            elif k == 16:
                contracts, pos = decode_contracts_container(pos)
                if contracts:
                    entry["contracts"] = contracts
            elif k == 53:
                materials, pos = decode_materials_container(pos)
                if materials:
                    entry["materials"] = materials
            elif k == 10070:
                room_ids, pos = decode_room_ids_container(pos)
                if room_ids:
                    entry["room_ids"] = room_ids
            else:
                pos = _skip_abba2_value(buf, pos)
        type_name = entry.pop("type_name", None)
        if type_name:
            objects[type_name] = entry
    return objects


_AIRPORT_LUA_SHIM_MARKER = "-- [407-compat] get_table_size shim"
_AIRPORT_LUA_SHIM = (
    f"{_AIRPORT_LUA_SHIM_MARKER}\n"
    "local get_table_size = get_table_size or function(t)\n"
    "    local n = 0\n"
    "    if type(t) == 'table' then\n"
    "        for _ in pairs(t) do n = n + 1 end\n"
    "    end\n"
    "    return n\n"
    "end\n\n"
)


_CRAFT_HELICOPTER_OLD = 'local model = get_skins_manager():get_skin_for_item("craft_helicopter")'
_CRAFT_HELICOPTER_NEW = (
    'local _sm = get_skins_manager(); '
    'local model = (_sm and _sm:get_skin_for_item("craft_helicopter")) or "craft_helicopter"'
)
_CITY_MAP_WARP_OLD = "if framework:is_enable_map_warp_tool() then"
_CITY_MAP_WARP_NEW = "if framework.is_enable_map_warp_tool and framework:is_enable_map_warp_tool() then"


def adapt_object_images_zip_for_407(
    src_zip: str | Path, dst_zip: str | Path | None = None
) -> dict[str, Any]:
    """Patch post-4.07 Lua scripts inside an object_images zip for 4.07 compatibility.

    1. `scripts2/airport_new_plane.lua`: injects local fallback for `get_table_size`
       (added after 4.07).
    2. `scripts2/craft_helicopter.lua`: guards `get_skins_manager()` nil dereference
       when 4.07 lacks `lua_mechanics_manager`.
    3. `city_map_dlg.lua`: guards 6 unguarded `framework:is_enable_map_warp_tool()`
       calls inside `build_zone()` (method added after 4.07; unguarded calls abort
       `draw_map()` mid-loop, leaving the World Map half-scaled and missing outer rooms).
    """
    src = Path(src_zip)
    dst = Path(dst_zip) if dst_zip is not None else src
    patched_members: list[str] = []
    already_patched_members: list[str] = []

    tmp_dst = dst.with_suffix(dst.suffix + ".tmp")
    with zipfile.ZipFile(src, "r") as zin, zipfile.ZipFile(tmp_dst, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            raw = zin.read(info.filename)
            if info.filename == "scripts2/airport_new_plane.lua":
                text = raw.decode("utf-8", "replace")
                if _AIRPORT_LUA_SHIM_MARKER in text:
                    already_patched_members.append(info.filename)
                else:
                    raw = (_AIRPORT_LUA_SHIM + text).encode("utf-8")
                    patched_members.append(info.filename)
            elif info.filename == "scripts2/craft_helicopter.lua":
                text = raw.decode("utf-8", "replace")
                if _CRAFT_HELICOPTER_NEW in text:
                    already_patched_members.append(info.filename)
                elif _CRAFT_HELICOPTER_OLD in text:
                    raw = text.replace(_CRAFT_HELICOPTER_OLD, _CRAFT_HELICOPTER_NEW, 1).encode("utf-8")
                    patched_members.append(info.filename)
            elif info.filename == "city_map_dlg.lua":
                text = raw.decode("utf-8", "replace")
                if _CITY_MAP_WARP_OLD in text:
                    raw = text.replace(_CITY_MAP_WARP_OLD, _CITY_MAP_WARP_NEW).encode("utf-8")
                    patched_members.append(info.filename)
                elif _CITY_MAP_WARP_NEW in text:
                    already_patched_members.append(info.filename)
            zout.writestr(info, raw)
    tmp_dst.replace(dst)
    return {
        "src": str(src),
        "dst": str(dst),
        "patched": bool(patched_members),
        "already_patched": bool(already_patched_members) and not patched_members,
        "patched_members": patched_members,
        "already_patched_members": already_patched_members,
        "size": dst.stat().st_size,
    }


def adapt_city_earth_for_407(src_dat: str | Path, dst_dat: str | Path) -> dict[str, Any]:
    """Adapt rev-83782 city_earth.dat overlays for Megapolis 4.07.

    4.07's `earth_descriptor_room` JSON loader (libaCity.so `0xd277c0..0xd27814`)
    expects each `overlays.<name>.variants.<variant>` value to be a JSON array of
    row strings directly. Rev-83782 wrapped each variant into an object
    `{"map": [...], "source_img": "...", "source_img_offset": [...]}` across all
    rooms, causing 4.07 to index index [1] (`"source_img"`) as row 1 and skip all
    other rows (breaking the international airport concrete flying field and all
    other earth overlays).
    """
    src = Path(src_dat)
    dst = Path(dst_dat)
    doc = json.loads(src.read_text(encoding="utf-8"))
    rooms = doc.get("descriptor", {}).get("rooms", [])
    overlays_scanned = 0
    variants_unwrapped = 0
    for room in rooms:
        overlays = room.get("overlays")
        if not isinstance(overlays, dict):
            continue
        for ov in overlays.values():
            if not isinstance(ov, dict):
                continue
            overlays_scanned += 1
            variants = ov.get("variants")
            if not isinstance(variants, dict):
                continue
            for vname, vval in list(variants.items()):
                if isinstance(vval, dict) and isinstance(vval.get("map"), list):
                    variants[vname] = vval["map"]
                    variants_unwrapped += 1
    dst.parent.mkdir(parents=True, exist_ok=True)
    encoded = (json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    # 4.07's read_stream_to_string() (libaCity.so 0x1f6a324) reads 8192-byte chunks and
    # returns false if read() yields 0 before eof() is flagged — i.e., any file whose
    # exact byte length is a multiple of 8192 fails to load!
    if len(encoded) % 8192 == 0:
        encoded += b"\n"
    tmp = dst.with_suffix(dst.suffix + ".tmp")
    tmp.write_bytes(encoded)
    tmp.replace(dst)
    return {
        "src": str(src),
        "dst": str(dst),
        "rooms_scanned": len(rooms),
        "overlays_scanned": overlays_scanned,
        "variants_unwrapped": variants_unwrapped,
        "size": dst.stat().st_size,
    }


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
    parser.add_argument(
        "--merge-hierarchy",
        nargs=3,
        metavar=("HIERARCHY_YML", "DRAWINGS_YML", "DST_YML"),
        type=Path,
        default=None,
        help="Optional: also merge drawings.yml into city_hierarchy.yml for 4.07",
    )
    parser.add_argument(
        "--patch-object-images-zip",
        type=Path,
        default=None,
        help="Optional: patch scripts2/airport_new_plane.lua get_table_size in-place inside an object_images zip",
    )
    parser.add_argument(
        "--adapt-city-earth",
        nargs=2,
        metavar=("SRC_DAT", "DST_DAT"),
        type=Path,
        default=None,
        help="Optional: unwrap rev-83782 city_earth.dat overlay variant objects into 4.07 row arrays",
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
    if args.merge_hierarchy:
        h_report = adapt_city_hierarchy_for_407(*args.merge_hierarchy)
        print(json.dumps(h_report, indent=2))
    if args.patch_object_images_zip:
        z_report = adapt_object_images_zip_for_407(args.patch_object_images_zip)
        print(json.dumps(z_report, indent=2))
    if args.adapt_city_earth:
        e_report = adapt_city_earth_for_407(*args.adapt_city_earth)
        print(json.dumps(e_report, indent=2))


if __name__ == "__main__":
    main()
