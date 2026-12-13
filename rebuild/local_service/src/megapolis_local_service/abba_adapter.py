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
    # Verified transport vehicle & transport/research contract key shifts
    # (`sqc_city_bus_info_base::read_from` 0x0154cd4c &
    #  `sqc_city_transport_contract_info_base::read_from` 0x0154de7c):
    #   - 10509..10511 -> 10527..10529 (+18: transport contract metadata)
    #   - 10512 -> 10530 (+18: bus_transport/train_transport passenger/capacity stat)
    #   - 10538 -> 10556 (+18: produce_barn_item e.g. 'bus_transport1'; without this,
    #     city_transport_buy_bus_controller::fill_buses gets "" and leaves the Buy Bus dialog empty)
    #   - 10539..10542 -> 10557..10560 (+18: research/contract tier durations)
    #   - 10543..10546 -> 10561..10564 (+18: research/contract tier quantities)
    #   - 10550 -> 10568 (+18: research contract flag)
    #   - 11072 -> 11074 (+2: bus/train vehicle barn/global flag)
    #   - 11076..11079 -> 11078..11081 (+2: transport contract tier map)
    10509: 10527,
    10510: 10528,
    10511: 10529,
    10512: 10530,
    10538: 10556,
    10539: 10557,
    10543: 10561,
    10550: 10568,
    11072: 11074,
    11076: 11078,
}

# Verified nested sub-key remappings keyed by original rev-83782 top-level key.
# Each entry maps old_child_key -> (new_child_key, optional_grandchild_map).
REV83782_TO_407_NESTED_KEY_SPEC: dict[int, dict[int, tuple[int, dict[int, int] | None]]] = {
    73: {74: (73, None)},
    76: {77: (76, None)},
    94: {93: (92, {91: 90, 92: 91})},
    111: {112: (111, None)},
    146: {147: (146, None)},
    10539: {10540: (10558, {10541: 10559, 10542: 10560})},
    10543: {10544: (10562, {10545: 10563, 10546: 10564})},
    11076: {11077: (11079, {11078: 11080, 11079: 11081})},
}

# Verified key-ID shift inside global config (`root_key == 10200`) transport
# section (`10505` -> `10523`) between rev-83782 and Megapolis 4.07 (`libaCity.so`):
#   - `city_transport_config::read_from` (0x015c3fa8): 10505..10508 -> 10523..10526 (+18)
#   - `city_transport_config::read_regions_map` (0x015c2470): 10276..10279 -> 10266..10269 (-10)
#   - `sqc_city_bus_config::read_from` (0x015c3810) & helpers (0x015c2554..0x015c363c):
#     - 10264..10275 -> 10254..10265 (-10: default_region, distance_matrix, tier_multipliers)
#     - 10295 -> 10285 (-10: friend_expire_interval / repair_timeout)
#     - 10311 -> 10301 (-10: design_department)
#     - 11023..11026, 11034..11041: unchanged (+0)
#     - 11082 -> 11084 (+2: 8-byte transport flag array)
#     - 11106..11111 -> 11116..11121 (+10), 11148 -> 11158 (+10),
#       11152..11155 -> 11162..11165 (+10), 11286..11289 -> 11296..11299 (+10)
#     - 11346..11353 -> 11366..11373 (+20)
# Without remapping `10505 -> 10523`, 4.07 leaves its transport config map empty
# (`can't get transport config for transport type: 'bus'`), causing
# `city_transport_station_route_dlg::create_route_select_cell` (0x0113d590) to
# abort before creating the green `选择` route button on unselected friends.
GLOBAL_CONFIG_ROOT_KEY = 10200
TRANSPORT_CONFIG_ROOT_KEY_REV83782 = 10505

REV83782_TO_407_TRANSPORT_CONFIG_KEY_MAP: dict[int, int] = {
    10505: 10523,
    10506: 10524,
    10507: 10525,
    10508: 10526,
    **{k: k - 10 for k in range(10264, 10280)},
    10295: 10285,
    10311: 10301,
    11082: 11084,
    **{k: k + 10 for k in range(11106, 11112)},
    11148: 11158,
    **{k: k + 10 for k in range(11152, 11156)},
    **{k: k + 10 for k in range(11286, 11290)},
    **{k: k + 20 for k in range(11346, 11354)},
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


def _remap_abba2_subtree_keys(
    raw: bytearray,
    pos: int,
    key_map: dict[int, int],
    remapped_counts: dict[str, int],
) -> tuple[int, int]:
    """Recursively remap dictionary keys inside an abba v2 value in-place."""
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
        new_ck = key_map.get(ck)
        if new_ck is not None and new_ck != ck:
            struct.pack_into("<H", raw, ck_off, new_ck)
            remapped += 1
            tag_name = f"{ck}->{new_ck}"
            remapped_counts[tag_name] = remapped_counts.get(tag_name, 0) + 1
        pos, sub_remapped = _remap_abba2_subtree_keys(raw, pos, key_map, remapped_counts)
        remapped += sub_remapped
    return pos, remapped


def _remap_global_config_transport(
    raw: bytearray,
    pos: int,
    remapped_counts: dict[str, int],
) -> tuple[int, int]:
    """Locate rev-83782 transport config blocks (`10505`) inside `rk=10200` and remap to 4.07 IDs.

    Because traversal only enters subtrees headed by rev-83782 sentinel key
    `10505` (which gets rewritten to `10523`), re-running on an already-adapted
    binary is strictly idempotent even where child key ranges overlap.
    """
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
        if ck == TRANSPORT_CONFIG_ROOT_KEY_REV83782:
            new_ck = REV83782_TO_407_TRANSPORT_CONFIG_KEY_MAP[ck]
            struct.pack_into("<H", raw, ck_off, new_ck)
            remapped += 1
            tag_name = f"{ck}->{new_ck}"
            remapped_counts[tag_name] = remapped_counts.get(tag_name, 0) + 1
            pos, sub_remapped = _remap_abba2_subtree_keys(
                raw, pos, REV83782_TO_407_TRANSPORT_CONFIG_KEY_MAP, remapped_counts
            )
            remapped += sub_remapped
        else:
            pos, sub_remapped = _remap_global_config_transport(raw, pos, remapped_counts)
            remapped += sub_remapped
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
    transport_config_keys_remapped = 0
    require_mode_injected = 0
    remapped_by_id: dict[int, int] = {}
    remapped_nested: dict[str, int] = {}
    remapped_transport: dict[str, int] = {}

    injected_kv = struct.pack("<HBi", BUILDING_PLACE_REQUIRE_MODE_KEY, 0x04, BUILDING_PLACE_REQUIRE_MODE_AND)

    for _ in range(root_cnt):
        entry_start = pos
        root_key = struct.unpack_from("<H", raw, pos)[0]
        pos += 2
        if root_key == 500:
            pos = _skip_abba2_value(raw, pos)
            out += raw[entry_start:pos]
            continue
        if root_key == GLOBAL_CONFIG_ROOT_KEY:
            pos, n_tc = _remap_global_config_transport(raw, pos, remapped_transport)
            transport_config_keys_remapped += n_tc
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
        "transport_config_keys_remapped": transport_config_keys_remapped,
        "require_mode_injected": require_mode_injected,
        "remapped_counts": {str(k): v for k, v in sorted(remapped_by_id.items())},
        "remapped_nested_counts": dict(sorted(remapped_nested.items())),
        "remapped_transport_config_counts": dict(sorted(remapped_transport.items())),
    }


DEFAULT_QUEST_GOALS_HINTS_TEMPLATES_YAML = """
# 4.07 quest goal jump-to-building / shop / barn hint templates
# (reconstructed from libaCity.so options_loader::load_quest_hints_templates 0x01487c8c,
# sqc_quest_goal_helper 0x01cc9658..0x01cc9964, and city_quest_goal_helper 0x01376f2c..0x0137cf08)
quest_goals_hints_templates:
  field:
    - {source: field, state: building}
    - {source: field}
    - {source: barn}
    - {source: shop}
    - {source: visit_room}
  "field:create":
    - {source: barn}
    - {source: shop}
    - {source: field}
    - {source: visit_room}
  "event:put":
    - {source: field_craft, state: standby}
    - {source: field_craft}
    - {source: field}
    - {source: shop}
    - {source: visit_room}
  "event:craft_put_contract":
    - {source: field_craft, state: standby}
    - {source: field_craft}
    - {source: field}
    - {source: shop}
    - {source: visit_room}
  "event:craft_pick_contract":
    - {source: field_craft, state: working}
    - {source: field_craft}
    - {source: field}
    - {source: visit_room}
  "event:pick":
    - {source: field_craft}
    - {source: field}
    - {source: shop}
    - {source: visit_room}
  "event:pick_house":
    - {source: field, action: center}
    - {source: shop, shop_category: houses}
  "event:pick_leisure":
    - {source: field, action: center}
    - {source: shop, shop_category: business}
  "event:complete":
    - {source: field, state: building}
    - {source: field}
    - {source: shop}
    - {source: visit_room}
  "event:complete_order":
    - {source: field}
    - {source: visit_room}
  "event:board_order_complete":
    - {source: field}
    - {source: visit_room}
  "event:ship_sent":
    - {source: field}
    - {source: visit_room}
  "event:pick_bus_passangers":
    - {source: field}
    - {source: visit_room}
  "event:picked_passengers":
    - {source: field}
    - {source: visit_room}
  "event:picked_coins":
    - {source: field, action: center}
    - {source: visit_room}
  "event:change_tax":
    - {source: field, object: city_hall_new}
    - {source: field}
  "event:tourists_collect":
    - {source: field}
    - {source: visit_room}
  "event:put_tourists":
    - {source: field}
    - {source: visit_room}
  "event:send":
    - {source: field}
    - {source: visit_room}
  "event:touch":
    - {source: field}
    - {source: visit_room}
  "event:create":
    - {source: barn}
    - {source: shop}
    - {source: field}
    - {source: visit_room}
  "event:apply":
    - {source: field, state: building}
    - {source: field}
    - {source: material}
    - {source: barn}
  "event:mine_dig":
    - {source: field}
    - {source: visit_room}
  "event:mine_reward":
    - {source: field}
    - {source: visit_room}
  "event:collect_clicker":
    - {source: field, action: center}
    - {source: visit_room}
  "event:get_click_reward":
    - {source: field, action: center}
    - {source: visit_room}
  "event:open_chest":
    - {source: field}
    - {source: barn}
  "event:buy_automate":
    - {source: field}
  barn:
    - {source: barn}
    - {source: material}
    - {source: shop}
  "barn:unique":
    - {source: barn}
    - {source: field}
    - {source: shop}
  user:
    - {source: field}
    - {source: shop}
    - {source: visit_room}
  unlock:
    - {source: require}
    - {source: field}
    - {source: shop}
    - {source: visit_room}
"""


def _extract_top_level_yaml_section(text: str, key: str) -> str | None:
    """Extract a top-level YAML block starting with `<key>:` up to the next top-level key."""
    lines = text.splitlines(keepends=True)
    start_idx: int | None = None
    for idx, line in enumerate(lines):
        if line.startswith(f"{key}:"):
            start_idx = idx
            break
    if start_idx is None:
        return None
    end_idx = len(lines)
    for idx in range(start_idx + 1, len(lines)):
        line = lines[idx]
        if line and not line[0].isspace() and not line.startswith("#") and ":" in line:
            end_idx = idx
            break
    return "".join(lines[start_idx:end_idx]).rstrip() + "\n"


def adapt_city_hierarchy_for_407(
    hierarchy_path: str | Path,
    drawings_path: str | Path,
    dst_path: str | Path,
    *,
    quests_updates_path: str | Path | None = None,
    enable_new_quest_hints: bool = True,
) -> dict[str, Any]:
    """Merge rev-83782 `drawings.yml` & quest jump metadata back into `city_hierarchy.yml` for 4.07.

    Megapolis 4.07 parses `drawing:` (`sqc_city_drawing_provider`),
    `quests_goals_updates:` (`sqc_city_framework::load_quests_goals_update`, `0x00c20f9c`),
    and `use_new_quest_hints:` (`sqc_city_quests_processor::load_quests_updates`, `0x01368468`)
    directly inside `city_hierarchy.yml`, whereas later CDN revisions split them out
    into separate `drawings.yml` and `quests_updates.yml` files.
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

    # Merge `quests_goals_updates:` from rev-83782 `quests_updates.yml` when supplied
    # (deliberately skipping `can_start_events:` / live-event `force_start` entries).
    appended_goals_updates = False
    goals_updates_entries = 0
    if quests_updates_path is not None:
        qu_src = Path(quests_updates_path)
        if qu_src.is_file():
            qu_txt = qu_src.read_text(encoding="utf-8", errors="replace")
            has_goals_updates = any(line.startswith("quests_goals_updates:") for line in merged.splitlines())
            if not has_goals_updates:
                section = _extract_top_level_yaml_section(qu_txt, "quests_goals_updates")
                if section:
                    goals_updates_entries = sum(
                        1 for line in section.splitlines() if line.startswith("    goals_updates:")
                    )
                    merged = merged.rstrip() + "\n\n" + section
                    appended_goals_updates = True

    # Enable 4.07's universal `quest_goal_helper` jump-to-building / shop system
    # (`sqc_city_quests_processor::load_quests_updates` 0x01368468 reads `use_new_quest_hints`
    # from the root of `city_hierarchy.yml`, checked by `city_quest_goals_dlg` at 0x01092a60).
    injected_new_quest_hints = False
    if enable_new_quest_hints:
        merged_lines = merged.splitlines()
        if not any(line.startswith("quests_updates:") for line in merged_lines):
            merged = merged.rstrip() + "\n\nquests_updates: {}\n"
        if not any(line.startswith("use_new_quest_hints:") for line in merged_lines):
            merged = merged.rstrip() + "\n\nuse_new_quest_hints: true\n"
            injected_new_quest_hints = True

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
        "quests_updates_src": str(quests_updates_path) if quests_updates_path is not None else None,
        "dst": str(dst),
        "appended_drawing_section": appended,
        "appended_quests_goals_updates": appended_goals_updates,
        "quests_goals_updates_entries": goals_updates_entries,
        "injected_use_new_quest_hints": injected_new_quest_hints,
        "room2_offline_adapted": room2_adapted,
        "size": dst.stat().st_size,
    }


def adapt_city_options_for_407(
    src_path: str | Path,
    dst_path: str | Path,
) -> dict[str, Any]:
    """Restore `quest_goals_hints_templates:` in rev-83782 `city_options.yml` for 4.07.

    Megapolis 4.07 (`options_loader::load_quest_hints_templates`, `0x01487c8c`,
    called during `sqc_city_framework::load_statics` at `0x00c19016`) loads
    `quest_goals_hints_templates` from `city_options.yml` into `city_quest_goal_helper`
    so every quest goal gets a working jump-to-building / open-in-shop / barn button.
    Later CDN revisions removed this node from `city_options.yml`.
    """
    src = Path(src_path)
    dst = Path(dst_path)
    text = src.read_text(encoding="utf-8")
    has_templates = any(line.startswith("quest_goals_hints_templates:") for line in text.splitlines())
    if has_templates:
        out = text
        injected = False
    else:
        out = text.rstrip() + "\n" + DEFAULT_QUEST_GOALS_HINTS_TEMPLATES_YAML.lstrip("\n")
        if not out.endswith("\n"):
            out += "\n"
        injected = True
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(out, encoding="utf-8")
    return {
        "src": str(src),
        "dst": str(dst),
        "injected_quest_goals_hints_templates": injected,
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
        k_bus_passengers = 10530
        k_produce_barn = 10556
        k_rt_root, k_rt_entry, k_rt_idx, k_rt_ms = 10557, 10558, 10559, 10560
    else:
        k_stage_len = 87
        k_shop_dept = 82
        k_shop_avail = 83
        k_type_id = 90
        k_water_consume = 95
        k_water_produce = 96
        k_width = 97
        k_bus_passengers = 10512
        k_produce_barn = 10538
        k_rt_root, k_rt_entry, k_rt_idx, k_rt_ms = 10539, 10540, 10541, 10542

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
        638: "station_capacity",
        10095: "expand_acts",
        10410: "max_route_points",
        10411: "max_races",
        10415: "crew_slots",
        k_bus_passengers: "bus_passengers",
    }
    wanted_str_keys = {
        40: "expand_zone",
        58: "type_name",
        59: "superclass",
        69: "produce",
        k_shop_dept: "shop_department",
        10101: "transport_type",
        k_produce_barn: "produce_barn_item",
        11022: "vehicle_mode",
    }
    wanted_bool_keys = {
        k_shop_avail: "shop_available",
        11029: "needs_repair",
    }

    def decode_i64_bytes(pos: int) -> tuple[int | None, int]:
        """Decode either scalar i64 (tag 0x06) or 8-byte array (tag 0x42/0x49) into ms int."""
        tag = buf[pos]
        sb = tag & 0xC0
        bt = tag & 0x3F
        if sb == 0 and bt == 0x06:
            return struct.unpack_from("<q", buf, pos + 1)[0], pos + 9
        if sb != 0 and bt in (0x01, 0x02, 0x09):
            cnt, npos = _read_count(buf, pos + 1, sb)
            raw_bytes = bytes(buf[npos : npos + cnt])
            npos += cnt
            if len(raw_bytes) == 8:
                return struct.unpack("<q", raw_bytes)[0], npos
            return None, npos
        return None, _skip_abba2_value(buf, pos)

    def decode_research_tiers_container(pos: int) -> tuple[list[int], int]:
        """Decode research tier times (`10539` raw / `10557` adapted)."""
        tag = buf[pos]
        if (tag & 0x3F) != 0x00 or (tag & 0xC0) == 0:
            return [], _skip_abba2_value(buf, pos)
        pos += 1
        cnt, pos = _read_count(buf, pos, tag & 0xC0)
        tiers: list[tuple[int, int]] = []
        for _ in range(cnt):
            ck = struct.unpack_from("<H", buf, pos)[0]
            pos += 2
            vtag = buf[pos]
            if ck == k_rt_entry and (vtag & 0x3F) == 0x00 and (vtag & 0xC0) != 0:
                pos += 1
                scnt, pos = _read_count(buf, pos, vtag & 0xC0)
                t_idx = len(tiers)
                t_ms = 0
                for _ in range(scnt):
                    sk = struct.unpack_from("<H", buf, pos)[0]
                    pos += 2
                    if sk == k_rt_idx and buf[pos] == 0x04:
                        t_idx = struct.unpack_from("<i", buf, pos + 1)[0]
                        pos += 5
                    elif sk == k_rt_ms:
                        val_ms, pos = decode_i64_bytes(pos)
                        if val_ms is not None:
                            t_ms = max(0, int(val_ms))
                    else:
                        pos = _skip_abba2_value(buf, pos)
                tiers.append((t_idx, t_ms))
            else:
                pos = _skip_abba2_value(buf, pos)
        tiers.sort(key=lambda pair: pair[0])
        return [ms for _idx, ms in tiers], pos

    def decode_extended_variants_container(pos: int) -> tuple[list[dict[str, Any]], int]:
        """Decode key 10012 (`extended_contract_base` station cost/reward variants)."""
        tag = buf[pos]
        if (tag & 0x3F) != 0x00 or (tag & 0xC0) == 0:
            return [], _skip_abba2_value(buf, pos)
        pos += 1
        cnt, pos = _read_count(buf, pos, tag & 0xC0)
        variants: list[dict[str, Any]] = []
        for _ in range(cnt):
            ck = struct.unpack_from("<H", buf, pos)[0]
            pos += 2
            vtag = buf[pos]
            if ck == 10013 and (vtag & 0x3F) == 0x00 and (vtag & 0xC0) != 0:
                pos += 1
                scnt, pos = _read_count(buf, pos, vtag & 0xC0)
                var: dict[str, Any] = {}
                for _ in range(scnt):
                    sk = struct.unpack_from("<H", buf, pos)[0]
                    pos += 2
                    stag = buf[pos]
                    if sk == 10014 and stag == 0x08:
                        var["station"] = get_str(struct.unpack_from("<I", buf, pos + 1)[0])
                        pos += 5
                    elif sk == 17 and stag == 0x04:
                        var["cost_buy_game"] = struct.unpack_from("<i", buf, pos + 1)[0]
                        pos += 5
                    elif sk == 24 and stag == 0x04:
                        var["cost_sell_game"] = struct.unpack_from("<i", buf, pos + 1)[0]
                        pos += 5
                    elif sk == 31 and stag == 0x04:
                        var["build_exp"] = struct.unpack_from("<i", buf, pos + 1)[0]
                        pos += 5
                    else:
                        pos = _skip_abba2_value(buf, pos)
                if var:
                    variants.append(var)
            else:
                pos = _skip_abba2_value(buf, pos)
        return variants, pos

    _KEEP_ACTION_NAMES = frozenset(
        {
            "create",
            "put",
            "pick",
            "force",
            "create_bus",
            "send_bus",
            "sell_bus",
            "create_train",
            "send_train",
            "create_gambling_train",
            "send_gambling_train",
            "create_mining_trains",
            "send_mining_trains",
        }
    )

    def decode_action_rules_container(pos: int) -> tuple[list[dict[str, list[dict[str, Any]]]], int]:
        """Decode key 620 (`action_rules`) into compact per-tier action item deltas."""
        tag = buf[pos]
        if (tag & 0x3F) != 0x00 or (tag & 0xC0) == 0:
            return [], _skip_abba2_value(buf, pos)
        pos += 1
        cnt, pos = _read_count(buf, pos, tag & 0xC0)
        tiers: list[dict[str, list[dict[str, Any]]]] = []
        for _ in range(cnt):
            bk = struct.unpack_from("<H", buf, pos)[0]
            pos += 2
            btag = buf[pos]
            if bk != 621 or (btag & 0x3F) != 0x00 or (btag & 0xC0) == 0:
                pos = _skip_abba2_value(buf, pos)
                continue
            pos += 1
            bcnt, pos = _read_count(buf, pos, btag & 0xC0)
            tier_actions: dict[str, list[dict[str, Any]]] = {}
            for _ in range(bcnt):
                sk = struct.unpack_from("<H", buf, pos)[0]
                pos += 2
                stag = buf[pos]
                if sk != 616 or (stag & 0x3F) != 0x00 or (stag & 0xC0) == 0:
                    pos = _skip_abba2_value(buf, pos)
                    continue
                pos += 1
                acnt, pos = _read_count(buf, pos, stag & 0xC0)
                for _ in range(acnt):
                    ak = struct.unpack_from("<H", buf, pos)[0]
                    pos += 2
                    atag = buf[pos]
                    if ak != 617 or (atag & 0x3F) != 0x00 or (atag & 0xC0) == 0:
                        pos = _skip_abba2_value(buf, pos)
                        continue
                    pos += 1
                    fcnt, pos = _read_count(buf, pos, atag & 0xC0)
                    aname = ""
                    deltas: list[dict[str, Any]] = []
                    for _ in range(fcnt):
                        fk = struct.unpack_from("<H", buf, pos)[0]
                        pos += 2
                        ftag = buf[pos]
                        if fk == 618 and ftag == 0x08:
                            aname = get_str(struct.unpack_from("<I", buf, pos + 1)[0])
                            pos += 5
                        elif fk == 619 and (ftag & 0x3F) == 0x00 and (ftag & 0xC0) != 0:
                            pos += 1
                            ccnt, pos = _read_count(buf, pos, ftag & 0xC0)
                            for _ in range(ccnt):
                                ck = struct.unpack_from("<H", buf, pos)[0]
                                pos += 2
                                ctag = buf[pos]
                                if ck != 606 or (ctag & 0x3F) != 0x00 or (ctag & 0xC0) == 0:
                                    pos = _skip_abba2_value(buf, pos)
                                    continue
                                pos += 1
                                rcnt, pos = _read_count(buf, pos, ctag & 0xC0)
                                for _ in range(rcnt):
                                    rk = struct.unpack_from("<H", buf, pos)[0]
                                    pos += 2
                                    rtag = buf[pos]
                                    if rk != 610 or (rtag & 0x3F) != 0x00 or (rtag & 0xC0) == 0:
                                        pos = _skip_abba2_value(buf, pos)
                                        continue
                                    pos += 1
                                    icnt, pos = _read_count(buf, pos, rtag & 0xC0)
                                    for _ in range(icnt):
                                        ik = struct.unpack_from("<H", buf, pos)[0]
                                        pos += 2
                                        itag = buf[pos]
                                        if ik != 611 or (itag & 0x3F) != 0x00 or (itag & 0xC0) == 0:
                                            pos = _skip_abba2_value(buf, pos)
                                            continue
                                        pos += 1
                                        pcnt, pos = _read_count(buf, pos, itag & 0xC0)
                                        iname = ""
                                        qty_str = ""
                                        unlocker = ""
                                        for _ in range(pcnt):
                                            pk = struct.unpack_from("<H", buf, pos)[0]
                                            pos += 2
                                            ptag = buf[pos]
                                            if pk == 609 and ptag == 0x08:
                                                iname = get_str(struct.unpack_from("<I", buf, pos + 1)[0])
                                                pos += 5
                                            elif pk == 612 and (ptag & 0x3F) == 0x00 and (ptag & 0xC0) != 0:
                                                pos += 1
                                                qcnt, pos = _read_count(buf, pos, ptag & 0xC0)
                                                for _ in range(qcnt):
                                                    qk = struct.unpack_from("<H", buf, pos)[0]
                                                    pos += 2
                                                    qtag = buf[pos]
                                                    if qk != 613 or (qtag & 0x3F) != 0x00 or (qtag & 0xC0) == 0:
                                                        pos = _skip_abba2_value(buf, pos)
                                                        continue
                                                    pos += 1
                                                    xcnt, pos = _read_count(buf, pos, qtag & 0xC0)
                                                    p_key = ""
                                                    p_val = ""
                                                    for _ in range(xcnt):
                                                        xk = struct.unpack_from("<H", buf, pos)[0]
                                                        pos += 2
                                                        xtag = buf[pos]
                                                        if xk == 614 and xtag == 0x08:
                                                            p_key = get_str(struct.unpack_from("<I", buf, pos + 1)[0])
                                                            pos += 5
                                                        elif xk == 615 and xtag == 0x08:
                                                            p_val = get_str(struct.unpack_from("<I", buf, pos + 1)[0])
                                                            pos += 5
                                                        else:
                                                            pos = _skip_abba2_value(buf, pos)
                                                    if p_key == "min_quantity":
                                                        qty_str = p_val
                                                    elif p_key == "unlocker":
                                                        unlocker = p_val
                                            else:
                                                pos = _skip_abba2_value(buf, pos)
                                        if iname:
                                            item_rec: dict[str, Any] = {"item": iname}
                                            if qty_str:
                                                try:
                                                    item_rec["qty"] = int(qty_str)
                                                except ValueError:
                                                    item_rec["qty"] = qty_str
                                            if unlocker:
                                                item_rec["unlocker"] = unlocker
                                            deltas.append(item_rec)
                        else:
                            pos = _skip_abba2_value(buf, pos)
                    if aname in _KEEP_ACTION_NAMES and deltas:
                        tier_actions[aname] = deltas
            if tier_actions:
                tiers.append(tier_actions)
        return tiers, pos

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
            elif k == 620:
                action_rules, pos = decode_action_rules_container(pos)
                if action_rules:
                    entry["action_rules"] = action_rules
            elif k == 10012:
                ext_vars, pos = decode_extended_variants_container(pos)
                if ext_vars:
                    entry["extended_variants"] = ext_vars
            elif k == 10070:
                room_ids, pos = decode_room_ids_container(pos)
                if room_ids:
                    entry["room_ids"] = room_ids
            elif k == 10412:
                repair_ms, pos = decode_i64_bytes(pos)
                if repair_ms is not None and repair_ms > 0:
                    entry["repair_length_ms"] = int(repair_ms)
            elif k == k_rt_root:
                tier_ms, pos = decode_research_tiers_container(pos)
                if tier_ms:
                    entry["research_tier_ms"] = tier_ms
            else:
                pos = _skip_abba2_value(buf, pos)
        # Keep `action_rules` only on transport/contract/research items to keep JSON compact.
        if "action_rules" in entry:
            sc = str(entry.get("superclass") or "")
            keep_rules = (
                "transport" in sc
                or "contract" in sc
                or "research" in sc
                or bool(entry.get("transport_type"))
                or bool(entry.get("produce_barn_item"))
            )
            if not keep_rules:
                entry.pop("action_rules", None)
        if "extended_variants" in entry:
            first_var = entry["extended_variants"][0]
            if "cost_buy_game" not in entry and "cost_buy_game" in first_var:
                entry["cost_buy_game"] = first_var["cost_buy_game"]
            if "cost_sell_game" not in entry and "cost_sell_game" in first_var:
                entry["cost_sell_game"] = first_var["cost_sell_game"]
            if "build_exp" not in entry and "build_exp" in first_var:
                entry["build_exp"] = first_var["build_exp"]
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
        help="Optional: also merge drawings.yml (and --quests-updates if supplied) into city_hierarchy.yml for 4.07",
    )
    parser.add_argument(
        "--quests-updates",
        type=Path,
        default=None,
        help="Optional: rev-83782 quests_updates.yml to merge quests_goals_updates into --merge-hierarchy",
    )
    parser.add_argument(
        "--adapt-city-options",
        nargs=2,
        metavar=("SRC_OPTIONS_YML", "DST_OPTIONS_YML"),
        type=Path,
        default=None,
        help="Optional: inject 4.07 quest_goals_hints_templates into city_options.yml",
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
        h_report = adapt_city_hierarchy_for_407(
            *args.merge_hierarchy,
            quests_updates_path=args.quests_updates,
        )
        print(json.dumps(h_report, indent=2))
    if args.adapt_city_options:
        o_report = adapt_city_options_for_407(*args.adapt_city_options)
        print(json.dumps(o_report, indent=2))
    if args.patch_object_images_zip:
        z_report = adapt_object_images_zip_for_407(args.patch_object_images_zip)
        print(json.dumps(z_report, indent=2))
    if args.adapt_city_earth:
        e_report = adapt_city_earth_for_407(*args.adapt_city_earth)
        print(json.dumps(e_report, indent=2))


if __name__ == "__main__":
    main()
