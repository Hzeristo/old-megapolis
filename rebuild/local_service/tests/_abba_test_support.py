from __future__ import annotations

from dataclasses import dataclass
import importlib.util
from pathlib import Path
import re
import struct
import zlib
from collections import Counter
from typing import Any

from megapolis_local_service.abba_adapter import (
    DISABLED_PLACE_LEVEL,
    DISABLED_PLACE_ROOM_ID,
    ROOM1_CLASSIC_OPEN_LEVEL,
    _encode_abba2_dict,
    _encode_array_header,
    _locate_string_table,
    _read_count,
    _skip_abba2_value,
)


@dataclass(frozen=True)
class Repeat:
    items: list[Any]


@dataclass(frozen=True)
class F32:
    value: float


class Abba2Builder:
    """Declarative auto-interning ABBA v2 binary builder for compact synthetic fixtures."""

    def __init__(self) -> None:
        self._strings: list[str] = [""]
        self._str_index: dict[str, int] = {"": 0}
        self._roots: list[tuple[int, Any]] = []

    def intern(self, s: str) -> int:
        idx = self._str_index.get(s)
        if idx is None:
            idx = len(self._strings)
            self._strings.append(s)
            self._str_index[s] = idx
        return idx

    def enc_val(self, val: Any) -> bytes:
        if isinstance(val, bytes):
            return val
        if isinstance(val, bool):
            return struct.pack("<BB", 0x01, 1 if val else 0)
        if isinstance(val, int):
            return struct.pack("<Bi", 0x04, val)
        if isinstance(val, F32):
            return struct.pack("<Bf", 0x05, val.value)
        if isinstance(val, float):
            return struct.pack("<Bd", 0x06, val)
        if isinstance(val, str):
            return struct.pack("<BI", 0x08, self.intern(val))
        if isinstance(val, dict):
            pairs: list[tuple[int, bytes]] = []
            for k, v in val.items():
                if isinstance(v, Repeat):
                    for item in v.items:
                        pairs.append((int(k), self.enc_val(item)))
                else:
                    pairs.append((int(k), self.enc_val(v)))
            return _encode_abba2_dict(pairs)
        if isinstance(val, list):
            return _encode_abba2_dict([(int(k), self.enc_val(v)) for k, v in val])
        raise TypeError(f"Unsupported ABBA2 value: {val!r}")

    def add_root(self, key: int, val: Any) -> None:
        self._roots.append((key, val))

    def add_object(self, name: str, superclass: str, props: dict[int, Any] | list[tuple[int, Any]] | None = None) -> None:
        entries: list[tuple[int, Any]] = [(58, name), (59, superclass)]
        if isinstance(props, dict):
            for k, v in props.items():
                if isinstance(v, Repeat):
                    for item in v.items:
                        entries.append((int(k), item))
                else:
                    entries.append((int(k), v))
        elif isinstance(props, list):
            entries.extend(props)
        self._roots.append((60, entries))

    @staticmethod
    def rooms(*room_ids: int) -> dict[int, Any]:
        return {10071: Repeat(list(room_ids))}

    @staticmethod
    def targets(*names: str) -> dict[int, Any]:
        return {8: Repeat(list(names))}

    @staticmethod
    def qtags_raw(*tags: str) -> dict[int, Any]:
        return {74: Repeat(list(tags))}

    @staticmethod
    def hide_if_raw(*targets: str) -> dict[int, Any]:
        return {754: {755: Repeat(list(targets))}}

    @staticmethod
    def materials_raw(pairs: list[tuple[str, int]]) -> list[tuple[int, Any]]:
        return [(11, {12: Repeat([m for m, _ in pairs])}), (53, {52: Repeat([{50: m, 51: q} for m, q in pairs])})]

    def to_bytes(self) -> bytes:
        encoded_roots = [(rk, self.enc_val(rv)) for rk, rv in self._roots]
        pool = bytearray()
        offs: list[int] = []
        for s in self._strings:
            offs.append(len(pool))
            pool += s.encode("utf-8") + b"\x00"
        rk500 = _encode_abba2_dict([
            (1, _encode_array_header(0x02, len(pool)) + bytes(pool)),
            (2, _encode_array_header(0x04, len(offs)) + struct.pack(f"<{len(offs)}I", *offs)),
        ])
        out = b"abba" + struct.pack("<I", 2) + _encode_abba2_dict([(500, rk500), *encoded_roots])
        return out + (b"\x00" if len(out) % 8192 == 0 else b"")


DEFAULT_AUDIT_OBJ_KEYS = frozenset({
    6, 7, 11, 16, 17, 20, 31, 42, 43, 44, 46, 53, 58, 59, 65, 66, 69, 72, 73, 74, 75, 76,
    81, 82, 83, 86, 87, 89, 90, 94, 95, 96, 97, 110, 111, 113, 114, 119, 120, 121, 122,
    680, 10551, 11416, 11426, 11457,
    131, 134, 616, 621, 626, 638, 753, 10069, 10070, 10101, 10104, 10405, 10436, 10523, 10556,
    10576, 10594, 11017, 11018, 11019, 11112, 11120, 11122, 11124, 11129, 11130, 11131, 11132,
    11133, 11134, 11139, 11140, 11141, 11142, 11143, 11149, 11151, 11152,
    11159, 11161, 11179, 11180, 11189, 11190, 11191, 11192, 11193, 11194, 11197, 11199, 11201, 11202, 11203, 11204, 11207,
    11266, 11270, 11271, 11272, 11273, 11275, 11276, 11278, 11280, 11281,
    11282, 11283, 11285, 11286, 11288, 11290, 11292, 11300, 11318, 11322, 11323,
    11336, 11337, 11338, 11342, 11343, 11354, 11367, 11374, 11380, 11381, 11382, 11383, 11384,
    11388, 11401, 11402, 11403, 11404, 11405, 11541, 11542, 11559, 11560, 10507, 10525,
})


def parse_abba2(
    source: Path | bytes,
    *,
    want_obj_keys: set[int] | frozenset[int] | None = DEFAULT_AUDIT_OBJ_KEYS,
    decode_extra_roots: set[int] | frozenset[int] = frozenset({620}),
) -> tuple[dict[str, dict[int, list[Any]]], dict[int, list[Any]]]:
    if isinstance(source, Path):
        if not source.is_file():
            raise ValueError(f"Missing ABBA2 file: {source}")
        buf = source.read_bytes()
    else:
        buf = source
    if len(buf) < 12 or buf[:4] != b"abba":
        raise ValueError("Invalid ABBA2 header")
    ps, offs = _locate_string_table(buf)

    def gs(idx: int) -> str:
        st = ps + offs[idx]
        en = buf.find(b"\x00", st)
        return buf[st:en].decode("utf-8", "replace") if en != -1 else ""

    def dec(p0: int) -> tuple[Any, int]:
        tg = buf[p0]
        if tg == 0x08:
            return gs(struct.unpack_from("<I", buf, p0 + 1)[0]), p0 + 5
        if tg == 0x04:
            return struct.unpack_from("<i", buf, p0 + 1)[0], p0 + 5
        if tg == 0x05:
            return struct.unpack_from("<f", buf, p0 + 1)[0], p0 + 5
        if tg == 0x06:
            return struct.unpack_from("<d", buf, p0 + 1)[0], p0 + 9
        if tg == 0x01:
            return bool(buf[p0 + 1]), p0 + 2
        if (tg & 0x3F) == 0 and (tg & 0xC0) != 0:
            c0, pp = _read_count(buf, p0 + 1, tg & 0xC0)
            d: dict[int, list[Any]] = {}
            for _ in range(c0):
                kk = struct.unpack_from("<H", buf, pp)[0]
                pp += 2
                vv, pp = dec(pp)
                d.setdefault(kk, []).append(vv)
            return d, pp
        return None, _skip_abba2_value(buf, p0)

    pos = 12 if buf[8:12] == b"\x00\x00\x00\x00" else 8
    rc, pos = _read_count(buf, pos + 1, buf[pos] & 0xC0)
    objs: dict[str, dict[int, list[Any]]] = {}
    roots: dict[int, list[Any]] = {}
    for _ in range(rc):
        rk = struct.unpack_from("<H", buf, pos)[0]
        pos += 2
        if rk == 60:
            tg = buf[pos]
            c0, pp = _read_count(buf, pos + 1, tg & 0xC0)
            dd: dict[int, list[Any]] = {}
            for _ in range(c0):
                kk = struct.unpack_from("<H", buf, pp)[0]
                pp += 2
                if want_obj_keys is None or kk in want_obj_keys:
                    vv, pp = dec(pp)
                    dd.setdefault(kk, []).append(vv)
                else:
                    pp = _skip_abba2_value(buf, pp)
            pos = pp
            if 58 in dd:
                objs[dd[58][0]] = dd
        elif rk in decode_extra_roots:
            vv, pos = dec(pos)
            roots.setdefault(rk, []).append(vv)
        else:
            pos = _skip_abba2_value(buf, pos)
    if not objs and 60 not in decode_extra_roots:
        # Allow pure global-config synthetic payloads when want_obj_keys is None and decode_extra_roots is non-default
        if decode_extra_roots == frozenset({620}):
            raise ValueError("Empty object table in ABBA2 payload")
    return objs, roots


def make_tiny_png(w: int = 32, h: int = 32) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    rows = b"".join(b"\x00" + (b"\x80\x80\x80\xff" * w) for _ in range(h))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def build_abba3_plist(entries: dict[str, tuple[tuple[int, int], tuple[int, int]]]) -> bytes:
    out = bytearray(b"abba\x03\x00\x00\x00")
    for name, (anc, sz) in entries.items():
        nb = name.encode("utf-8") + b"\x00"
        rec = bytearray([0x40, 3])
        rec += struct.pack("<HB", 12, 0x47) + bytes([len(nb)]) + nb
        rec += struct.pack("<HBBii", 19, 0x49, 8, anc[0], anc[1])
        rec += struct.pack("<HBBii", 20, 0x49, 8, sz[0], sz[1])
        out += struct.pack("<H", len(rec)) + rec
    if len(out) % 8192 == 0:
        out += b"\x00"
    return bytes(out)


def load_textures_plist_with_anchor_presence(plist_path: Path) -> tuple[dict[str, Any], set[str]]:
    tool_path = Path(__file__).resolve().parents[1] / "tools" / "preview_layout.py"
    spec = importlib.util.spec_from_file_location("_preview_layout_test_helper", tool_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    raw = Path(plist_path).read_bytes()
    if raw[:8] != b"abba\x03\x00\x00\x00":
        raise ValueError(f"Not an abba v3 textures plist: {plist_path}")
    pos, n = 8, len(raw)
    out: dict[str, Any] = {}
    has_k19: set[str] = set()
    while pos + 2 <= n:
        rlen = struct.unpack_from("<H", raw, pos)[0]
        rec, _ = mod._decode_v3(raw, pos + 3, raw[pos + 2])
        name = rec.get(12, "")
        if name:
            out[name] = (rec.get(19, (0, 0)), rec.get(20, (0, 0)))
            if 19 in rec:
                has_k19.add(name)
        pos += 2 + rlen
    return out, has_k19


def load_textures_plist(plist_path: Path) -> dict[str, Any]:
    return load_textures_plist_with_anchor_presence(plist_path)[0]


def mutate_single_abba2_object(bin_path: Path, target_name: str, field_mutator: Any) -> None:
    buf = bin_path.read_bytes()
    pool_start, offsets = _locate_string_table(buf)
    str_to_idx: dict[str, int] = {}
    for idx, off in enumerate(offsets):
        end = buf.find(0, pool_start + off)
        str_to_idx[buf[pool_start + off : end].decode("utf-8")] = idx

    def str_val(s: str) -> bytes:
        return struct.pack("<BI", 8, str_to_idx[s])

    hdr_end = 12 if buf[8:12] == b"\x00\x00\x00\x00" else 8
    rc, pos = _read_count(buf, hdr_end + 1, buf[hdr_end] & 0xC0)
    new_roots: list[tuple[int, bytes]] = []
    hits = 0
    for _ in range(rc):
        rk = struct.unpack_from("<H", buf, pos)[0]
        pos += 2
        val_end = _skip_abba2_value(buf, pos)
        if rk != 60:
            new_roots.append((rk, buf[pos:val_end]))
        else:
            c0, pp = _read_count(buf, pos + 1, buf[pos] & 0xC0)
            fields: list[tuple[int, bytes]] = []
            nm: str | None = None
            for _ in range(c0):
                fk = struct.unpack_from("<H", buf, pp)[0]
                pp += 2
                fe = _skip_abba2_value(buf, pp)
                if fk == 58 and buf[pp] == 8:
                    sidx = struct.unpack_from("<I", buf, pp + 1)[0]
                    so = pool_start + offsets[sidx]
                    nm = buf[so : buf.find(0, so)].decode("utf-8")
                fields.append((fk, buf[pp:fe]))
                pp = fe
            if nm == target_name:
                hits += 1
                new_roots.append((rk, _encode_abba2_dict(field_mutator(fields, str_val))))
            else:
                new_roots.append((rk, buf[pos:val_end]))
        pos = val_end
    if hits != 1:
        raise AssertionError(f"Expected 1 hit for {target_name!r}, got {hits}")
    out = bytearray(buf[:hdr_end] + _encode_abba2_dict(new_roots))
    if len(out) % 8192 == 0:
        out += b"\x00"
    bin_path.write_bytes(bytes(out))


def parse_overlays_lua(ov_lua: str) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    in_fn: str | None = None
    staged: dict[str, list[str]] = {}
    static: dict[str, list[str]] = {}
    for line in ov_lua.splitlines():
        if "function get_overlays()" in line:
            in_fn = "staged"
        elif "function get_static_overlays()" in line:
            in_fn = "static"
        elif line.strip() == "end":
            in_fn = None
        elif in_fn:
            m = re.match(r"^\s*([a-zA-Z0-9_]+)\s*=\s*\{([^}]+)\}", line)
            if m:
                (staged if in_fn == "staged" else static)[m.group(1)] = re.findall(r"'([^']+)'", m.group(2))
    return staged, static


def rooms_of(dd: dict[int, list[Any]]) -> list[int]:
    return [v for sub in dd.get(10070, ()) if isinstance(sub, dict) for v in sub.get(10071, ()) if isinstance(v, int)]


def targets_of(dd: dict[int, list[Any]]) -> list[str]:
    return [s for sub in dd.get(6, ()) if isinstance(sub, dict) for s in sub.get(8, ()) if isinstance(s, str)]


def hides_of(dd: dict[int, list[Any]]) -> list[str]:
    return [
        s for sub in dd.get(753, ()) if isinstance(sub, dict)
        for c754 in sub.get(754, ()) if isinstance(c754, dict)
        for s in c754.get(755, ()) if isinstance(s, str)
    ]


def qtags_of(dd: dict[int, list[Any]]) -> set[str]:
    return {s for sub in dd.get(72, ()) if isinstance(sub, dict) for s in sub.get(73, ()) if isinstance(s, str)}


def cnf_clauses_of(dd: dict[int, list[Any]]) -> list[list[str]]:
    clauses = [
        [s for s in c627.get(629, ()) if isinstance(s, str)]
        for sub in dd.get(626, ()) if isinstance(sub, dict)
        for c627 in sub.get(627, ()) if isinstance(c627, dict)
    ]
    clauses = [c for c in clauses if c]
    if clauses:
        return clauses
    r75 = [s for sub in dd.get(75, ()) if isinstance(sub, dict) for s in sub.get(76, ()) if isinstance(s, str)]
    return [[o] for o in r75] if r75 else []


def mats_of(dd: dict[int, list[Any]]) -> list[str]:
    out = [s for sub in dd.get(11, ()) if isinstance(sub, dict) for s in sub.get(12, ()) if isinstance(s, str)]
    for sub in dd.get(53, ()):
        if isinstance(sub, dict):
            for c52 in sub.get(52, ()):
                if isinstance(c52, dict):
                    out.extend(s for s in c52.get(50, ()) if isinstance(s, str))
    return out


def is_banned_post2018_mat(m: str, objs: dict[str, dict[int, list[Any]]] | None = None) -> bool:
    if m in {"blueprint", "rebar", "concrete_truck"} or m.startswith(("token_", "craft_", "trade_center_", "neighborhood_material")) or m.endswith("_craft"):
        return True
    if objs and m in objs and (objs[m].get(59) or [""])[0] in {"craft_line_material_base", "pseudo_object_base", "project_token"}:
        return True
    return False


def build_independent_room1_expectations(raw_items_path: Path, raw_hierarchy_path: Path, raw_drawings_path: Path) -> dict[str, Any]:
    raw_objs, _ = parse_abba2(raw_items_path)
    if not raw_hierarchy_path.is_file() or not raw_drawings_path.is_file():
        raise ValueError("Missing raw hierarchy or drawings YAML")
    h_txt = raw_hierarchy_path.read_text(encoding="utf-8", errors="replace")
    d_txt = raw_drawings_path.read_text(encoding="utf-8", errors="replace")
    if "drawing:" not in d_txt:
        raise ValueError("raw drawings YAML missing 'drawing:' section")

    src_bin_places = {
        nm for nm, dd in raw_objs.items()
        if ((1 in rooms_of(dd) and 0 not in rooms_of(dd)) or any(1 in rooms_of(raw_objs.get(t, {})) and 0 not in rooms_of(raw_objs.get(t, {})) for t in targets_of(dd)))
        and ((dd.get(59) or [""])[0] in {"auto_creatable_building_place", "building_place", "restart_event_building_place"} or targets_of(dd))
    }

    src_abp_active, src_abp_commented = set(), set()
    in_d, sub = False, ""
    for ln in d_txt.splitlines():
        if ln.startswith("drawing:"):
            in_d, sub = True, ""
        elif in_d and ln and not ln[0].isspace() and not ln.startswith("#") and ":" in ln:
            break
        elif in_d:
            if ln.startswith("  ") and not ln.startswith("    ") and ":" in ln and not ln.lstrip().startswith("#"):
                sub = ln.split("#", 1)[0].strip().rstrip(":")
            elif sub == "auto_build_place_room_1":
                s = ln.strip()
                if s.startswith("- "):
                    v = s[2:].split("#", 1)[0].strip().strip('"').strip("'").split(":", 1)[0].strip()
                    if v:
                        src_abp_active.add(v)
                elif re.match(r"^#\s*-\s*", s):
                    v = re.sub(r"^#\s*-\s*", "", s).split("#", 1)[0].strip().strip('"').strip("'").split(":", 1)[0].strip()
                    if v:
                        src_abp_commented.add(v)

    src_zone_unlocks: set[str] = set()
    in_zu, in_r1 = False, False
    for ln in h_txt.splitlines():
        if ln and not ln[0].isspace() and not ln.startswith("#") and ":" in ln:
            in_zu, in_r1 = ln.split(":", 1)[0].strip() == "room_zone_unlocks", False
        elif in_zu:
            if ln.startswith("  ") and not ln.startswith("    ") and ":" in ln and not ln.lstrip().startswith("#"):
                in_r1 = ln.strip().split(":", 1)[0].strip() == "room_1"
            elif in_r1 and "build_place_class:" in ln and not ln.lstrip().startswith("#"):
                v = ln.split("build_place_class:", 1)[1].split("#", 1)[0].strip().strip('"').strip("'")
                if v:
                    src_zone_unlocks.add(v)

    union_raw = sorted(src_bin_places | src_abp_active | src_abp_commented | src_zone_unlocks)
    expected: dict[str, dict[str, Any]] = {}
    excluded: dict[str, dict[str, Any]] = {}
    unresolved: dict[str, dict[str, Any]] = {}
    canonical_from_alias: set[str] = set()

    for item in union_raw:
        if item.endswith("_project_place") and item not in raw_objs:
            cand = item[: -len("_project_place")] + "_place"
            excluded[item] = {"category": "zone_unlock_project_alias", "maps_to": cand}
            if cand in raw_objs:
                canonical_from_alias.add(cand)
            else:
                unresolved[item] = {"reason": "zone_unlock_alias_target_missing_in_raw_bin", "maps_to": cand}

    for item in sorted((set(union_raw) - set(excluded)) | canonical_from_alias):
        if item.endswith("_back") and (item[:-5] + "_place") in raw_objs:
            excluded[item] = {"category": "companion_back_decor", "landmark": item[:-5] + "_place"}
            continue
        dd = raw_objs.get(item)
        if dd is None:
            if item in src_abp_active:
                excluded[item] = {"category": "single_sided_missing_in_raw_bin_must_drop"}
            else:
                unresolved[item] = {"reason": "commented_only_missing_in_raw_bin"}
            continue
        sc = (dd.get(59) or [""])[0]
        if sc == "moutain_decor_base":
            excluded[item] = {"category": "passive_ambient_decor"}
            continue
        raw_tgts = targets_of(dd)
        base = item[:-6] if item.endswith("_place") else item
        if item.startswith("mining_road") and raw_tgts and raw_tgts[0].endswith("_project_buildsite") and f"{base}_buildsite" not in raw_objs:
            excluded[item] = {"category": "post_2020_road_shell_disabled", "raw_target": raw_tgts[0]}
            continue

        is_classic = (
            sc == "auto_creatable_building_place"
            and bool(raw_tgts)
            and raw_tgts[0].endswith("_project_buildsite")
            and any(is_banned_post2018_mat(m) for m in mats_of(raw_objs.get(raw_tgts[0], {})))
            and f"{base}_buildsite" in raw_objs
        )
        exp_targets = [f"{base}_buildsite"] if is_classic else list(raw_tgts)
        exp_stages: list[str] = []
        seen_s: set[str] = set()
        q = list(exp_targets)
        while q:
            cur = q.pop(0)
            if cur in seen_s or cur not in raw_objs:
                continue
            seen_s.add(cur)
            exp_stages.append(cur)
            nxt = (raw_objs[cur].get(69) or [""])[0]
            if nxt and nxt in raw_objs and "_project_" not in nxt:
                q.append(nxt)
        if is_classic:
            for suf in ("stage1", "stage2", "stage3", "stage4", "stage5", "stage6", "stage7", "buildsite_real"):
                sn = f"{base}_{suf}"
                if sn in raw_objs and sn not in seen_s:
                    seen_s.add(sn)
                    exp_stages.append(sn)
            if base in raw_objs and base not in seen_s:
                seen_s.add(base)
                exp_stages.append(base)

        back_cand = f"{base}_back" if f"{base}_back" in raw_objs else None
        prefixes = {base}
        for onm in ([back_cand] if back_cand else []) + [item] + list(exp_stages):
            rf = (raw_objs.get(onm, {}).get(44) or [""])[0]
            if rf:
                stem = re.sub(
                    r"_(?:project_)?(?:back\d*|place|buildsite|stage\d+|real|new\d*|v\d+|left|right|top|bg|icon|art|0_\d+|1_v1).*$",
                    "",
                    rf,
                )
                if stem:
                    prefixes.add(stem)
        raw_reqs = [s for sub in dd.get(76, ()) if isinstance(sub, dict) for s in sub.get(77, ()) if isinstance(s, str)] + [
            s for sub in dd.get(626, ()) if isinstance(sub, dict) for c627 in sub.get(627, ()) if isinstance(c627, dict) for s in c627.get(629, ()) if isinstance(s, str)
        ]

        expected[item] = {
            "place": item,
            "base": base,
            "raw_superclass": sc,
            "is_classic_rewired": is_classic,
            "expected_targets": exp_targets,
            "expected_stages": exp_stages,
            "expected_back": back_cand,
            "has_raw_buildsite_real": f"{base}_buildsite_real" in raw_objs,
            "raw_reqs": raw_reqs,
            "allowed_tex_prefixes": sorted(prefixes),
        }

    by_base = {e["base"]: e for e in expected.values()}

    # Independently derive Room-1 resource producers & processing factory recipe
    # dependencies directly from read-only `raw_objs` (`key 11120`, `contract_base`
    # `key 11278` / `key 11318` / `key 626`).
    raw_res_producers: dict[str, set[str]] = {}
    for base, e in by_base.items():
        st1_dd = raw_objs.get(f"{base}_stage1", {})
        mres = (st1_dd.get(11120) or [""])[0]
        if isinstance(mres, str) and mres:
            raw_res_producers.setdefault(mres, set()).add(base)
    raw_factory_inputs: dict[str, set[str]] = {}
    for c_nm, c_dd in raw_objs.items():
        if (c_dd.get(59) or [""])[0] != "contract_base" or not c_nm.endswith("_level1"):
            continue
        outs = [
            s for sub in c_dd.get(11318, ()) if isinstance(sub, dict)
            for c11319 in sub.get(11319, ()) if isinstance(c11319, dict)
            for s in c11319.get(11320, ()) if isinstance(s, str) and s
        ]
        ins = [
            s for sub in c_dd.get(11278, ()) if isinstance(sub, dict)
            for c11279 in sub.get(11279, ()) if isinstance(c11279, dict)
            for s in c11279.get(11280, ()) if isinstance(s, str) and s
        ]
        if not outs and not ins:
            continue
        fac_clauses = cnf_clauses_of(c_dd)
        fac_base = re.sub(r"_stage\d+$", "", fac_clauses[0][0]) if fac_clauses and fac_clauses[0] else ""
        if fac_base not in by_base:
            continue
        for out_r in outs:
            raw_res_producers.setdefault(out_r, set()).add(fac_base)
        if ins:
            raw_factory_inputs.setdefault(fac_base, set()).update(ins)

    for base, e in by_base.items():
        ups = sorted(
            {
                p
                for in_r in raw_factory_inputs.get(base, ())
                for p in raw_res_producers.get(in_r, ())
                if p != base
            }
        )
        e["raw_recipe_upstreams"] = ups

    def raw_obj_reqs(odd: dict[int, list[Any]]) -> list[str]:
        return [s for sub in odd.get(76, ()) if isinstance(sub, dict) for s in sub.get(77, ()) if isinstance(s, str)] + [
            s for sub in odd.get(626, ()) if isinstance(sub, dict) for c627 in sub.get(627, ()) if isinstance(c627, dict) for s in c627.get(629, ()) if isinstance(s, str)
        ]

    for e in expected.values():
        q_reqs = list(e["raw_reqs"])
        seen_r: set[str] = set()
        prereq_stages: list[str] = []
        while q_reqs:
            tok = q_reqs.pop(0)
            if tok in seen_r:
                continue
            seen_r.add(tok)
            m_rd = re.match(r"^(mining_road\d+)_", tok)
            if m_rd and f"{m_rd.group(1)}_place" in excluded:
                q_reqs.extend(raw_obj_reqs(raw_objs.get(f"{m_rd.group(1)}_place", {})))
                continue
            up_stem = re.sub(r"_(?:project_)?(?:place|buildsite|stage\d+|real)$", "", tok)
            up_exp = by_base.get(up_stem)
            if up_exp is not None:
                nr = [s for s in up_exp["expected_stages"] if not s.endswith("_real")]
                req_st = nr[1] if len(nr) >= 2 else (nr[0] if nr else tok)
                if req_st not in prereq_stages:
                    prereq_stages.append(req_st)
        if e["base"] == "mining_quarry" and "mining_train_works" in by_base:
            prereq_stages = ["mining_train_works_stage1"]
        e["expected_prereq_stages"] = prereq_stages

    if not expected:
        raise ValueError("Expected Room-1 landmark set is empty")
    return {"expected": expected, "excluded": excluded, "unresolved": unresolved, "zone_unlock_raw": sorted(src_zone_unlocks)}


def audit_room1_outputs_independently(
    expectations: dict[str, Any],
    adapted_items_path: Path,
    adapted_hierarchy_path: Path,
    textures_plist_path: Path,
    asset_dir: Path,
    *,
    allowed_cpp_classes: set[str] | None = None,
    room1_earth_overlays: dict[str, dict[str, set[str]]] | None = None,
) -> dict[str, Any]:
    if not expectations or not expectations.get("expected"):
        raise ValueError("Expectations cannot be empty")
    objs, roots = parse_abba2(adapted_items_path)
    shared = (roots.get(620) or [None])[0]
    if not adapted_hierarchy_path.is_file():
        raise ValueError(f"Missing adapted hierarchy: {adapted_hierarchy_path}")
    plist, plist_has_k19 = load_textures_plist_with_anchor_presence(textures_plist_path)
    if not plist:
        raise ValueError(f"Empty textures plist: {textures_plist_path}")

    h_txt = adapted_hierarchy_path.read_text(encoding="utf-8", errors="replace")
    if "drawing:" not in h_txt or "hierarchy:" not in h_txt:
        raise ValueError("Adapted hierarchy missing 'hierarchy:' or 'drawing:' section")
    lines = h_txt.splitlines()

    abp_r1_list: list[str] = []
    passive_set, has_no_ff, has_anim, sqf_tex, surrogates = set(), set(), set(), set(), set()
    co_blocks: dict[str, list[str]] = {}
    co_key_counts: Counter[str] = Counter()
    co_anchors: dict[str, tuple[str, int, list[str]]] = {}
    custom_build_icons: dict[str, str] = {}
    zone_unlocks_r1: list[str] = []
    best_parent: dict[str, tuple[int, int, str]] = {}
    h_order = 0
    h_cls_re = re.compile(r"^  ([\w.-]+):")
    h_ent_re = re.compile(r"""^[ \t]+-[ \t]+(?P<q>["']?)(?P<n>[\w.-]+)[ \t]*(?::[ \t]*(?P<b>\d+)[ \t]*)?(?P=q)[ \t]*(?:#.*)?$""")

    sec, sub, in_r1_zu, i, n = "", "", False, 0, len(lines)
    while i < n:
        ln = lines[i]
        if ln and not ln[0].isspace() and not ln.startswith("#") and ":" in ln:
            sec, sub, in_r1_zu = ln.split(":", 1)[0].strip(), "", False
            i += 1
            continue
        if sec == "room_zone_unlocks":
            if ln.startswith("  ") and not ln.startswith("    ") and ":" in ln and not ln.lstrip().startswith("#"):
                in_r1_zu = ln.strip().split(":", 1)[0].strip() == "room_1"
            elif in_r1_zu and "build_place_class:" in ln and not ln.lstrip().startswith("#"):
                zone_unlocks_r1.append(ln.split("build_place_class:", 1)[1].split("#", 1)[0].strip().strip('"').strip("'"))
        elif sec == "hierarchy":
            mc = h_cls_re.match(ln)
            if mc:
                sub = mc.group(1)
            elif sub:
                me = h_ent_re.match(ln)
                if me:
                    nm, b_num = me.group("n"), int(me.group("b")) if me.group("b") else 0
                    if b_num <= 22480:
                        if sub == "surrogate":
                            surrogates.add(nm)
                        else:
                            h_order += 1
                            prev = best_parent.get(nm)
                            if prev is None or (b_num, h_order) >= (prev[0], prev[1]):
                                best_parent[nm] = (b_num, h_order, sub)
        elif sec == "drawing":
            if ln.startswith("  ") and not ln.startswith("    ") and ":" in ln and not ln.lstrip().startswith(("#", "-")):
                sub = ln.split("#", 1)[0].strip().rstrip(":")
            elif sub == "auto_build_place_room_1" and ln.lstrip().startswith("- "):
                v = ln.lstrip()[2:].split("#", 1)[0].strip().strip('"').strip("'").split(":", 1)[0].strip()
                if v:
                    abp_r1_list.append(v)
            elif sub in {"passive", "has_no_first_frame", "has_animation", "sqf_texture"} and ln.lstrip().startswith("- "):
                v = ln.lstrip()[2:].split("#", 1)[0].strip().strip('"').strip("'").split(":", 1)[0].strip()
                if v:
                    {"passive": passive_set, "has_no_first_frame": has_no_ff, "has_animation": has_anim, "sqf_texture": sqf_tex}[sub].add(v)
            elif sub == "custom_build_icons" and ln.startswith("    ") and not ln.startswith("      ") and ":" in ln and not ln.lstrip().startswith("#"):
                ck, cv = ln.strip().split(":", 1)
                custom_build_icons[ck.strip()] = cv.split("#", 1)[0].strip().strip('"').strip("'")
            elif sub == "complex_objects" and ln.startswith("    ") and not ln.startswith("      ") and ":" in ln and not ln.lstrip().startswith("#"):
                ck = ln.strip().split(":", 1)[0].strip()
                co_key_counts[ck] += 1
                end_i = i + 1
                while end_i < n and not (lines[end_i] and not lines[end_i].lstrip().startswith("#") and not lines[end_i].startswith("      ")):
                    end_i += 1
                blk = lines[i:end_i]
                co_blocks[ck] = blk
                for bi, bl in enumerate(blk):
                    if not bl.lstrip().startswith("#"):
                        ma = re.search(r"(?:^|\s)&([A-Za-z0-9_]+)(?:\s|$)", bl.split("#", 1)[0])
                        if ma:
                            anc_ind = len(bl) - len(bl.lstrip())
                            se = bi + 1
                            while se < len(blk) and not (blk[se].strip() and not blk[se].lstrip().startswith("#") and (len(blk[se]) - len(blk[se].lstrip())) <= anc_ind):
                                se += 1
                            co_anchors[ma.group(1)] = (ck, anc_ind, blk[bi:se])
                i = end_i
                continue
        i += 1

    abp_r1_counts = Counter(abp_r1_list)
    abp_r1_set = set(abp_r1_list)
    eff_parent = {k: v[2] for k, v in best_parent.items()}

    def has_factory(obj_nm: str, sc: str) -> bool:
        if allowed_cpp_classes is None:
            return True
        if obj_nm in eff_parent:
            return eff_parent[obj_nm] in allowed_cpp_classes
        if obj_nm in allowed_cpp_classes or sc in allowed_cpp_classes:
            return True
        return eff_parent.get(sc) in allowed_cpp_classes if sc in eff_parent else False

    def resolve_co(blk_lines: list[str], seen_anc: set[str] | None = None) -> dict[str, Any]:
        seen_anc = seen_anc or set()
        texs, anims, unres = [], [], []
        selectable, mode, mode_ind, cur_not_sel, cur_tex = False, "", 0, False, []
        for bl in blk_lines:
            rs = bl.split("#", 1)[0]
            if not rs.strip():
                continue
            ind, s = len(rs) - len(rs.lstrip()), rs.strip()
            mal = re.match(r"<<:\s*\*([A-Za-z0-9_]+)", s)
            if mal:
                anc = mal.group(1)
                if anc not in co_anchors:
                    unres.append(anc)
                elif anc not in seen_anc:
                    sub_r = resolve_co(co_anchors[anc][2][1:], seen_anc | {anc})
                    texs.extend(sub_r["textures"])
                    anims.extend(sub_r["anims"])
                    unres.extend(sub_r["unresolved_aliases"])
                    selectable = selectable or sub_r["selectable"]
                continue
            if ind == 8 and s.startswith("- ") and s.endswith(":"):
                if cur_tex and not cur_not_sel and any(t != "no_img" for t in cur_tex):
                    selectable = True
                cur_not_sel, cur_tex, mode = False, [], ""
                continue
            if "not_selectable" in s and "true" in s.lower():
                cur_not_sel = True
            if mode and ind <= mode_ind:
                mode = ""
            if s.startswith("stage_textures:"):
                mode, mode_ind = "st", ind
            elif s.startswith("use_custom_animation:"):
                mode, mode_ind = "an", ind
            elif mode and s.startswith("- "):
                v = s[2:].strip().strip('"').strip("'")
                if v:
                    (texs if mode == "st" else anims).append(v)
                    if mode == "st":
                        cur_tex.append(v)
        if cur_tex and not cur_not_sel and any(t != "no_img" for t in cur_tex):
            selectable = True
        return {"textures": texs, "anims": anims, "unresolved_aliases": unres, "selectable": selectable}

    def sprite_exists(tex: str, *, is_flat: bool) -> bool:
        if tex == "no_img":
            return True
        cands = [f"{tex}_v1", tex, f"{tex}_1_v1", f"{tex}_0_1"] if is_flat else [tex, f"{tex}_v1"]
        for c in cands:
            if c in plist and any((asset_dir / f"{c}{ext}").is_file() for ext in ("@2x.png", ".png", "@2x.jpg", ".jpg", ".sqf", "@2x.sqf", ".plist", ".png4")):
                return True
        return any((asset_dir / f"{tex}{ext}").is_file() for ext in (".sqf", "@2x.sqf", "_d_animation.plist", "_0_1_animation.plist"))

    def anim_exists(an: str) -> bool:
        return any(k in plist for k in (f"{an}_d_animation", f"/{an}_d_animation", an)) and any(
            (asset_dir / f"{an}{ext}").is_file() for ext in ("_d_animation.plist", "_d_animation.png4", "_0_1_animation.plist", "_animation.plist", ".plist", ".sqf")
        )

    rules_list = shared[621][0][620] if (shared and 621 in shared) else []

    def create_rule_level(dd: dict[int, list[Any]]) -> int | None:
        containers = []
        g = (dd.get(621) or [0])[0]
        if g and 1 <= g <= len(rules_list):
            for r620 in rules_list[g - 1].get(620, ()):
                for r621 in r620.get(621, ()):
                    containers.extend(r621.get(616, ()))
        containers.extend(dd.get(616, ()))
        for c616 in containers:
            if isinstance(c616, dict):
                for act in c616.get(617, ()):
                    if isinstance(act, dict) and act.get(618) == ["create"]:
                        for c619 in act.get(619, ()):
                            for d606 in c619.get(606, ()):
                                for d610 in d606.get(610, ()):
                                    for it in d610.get(611, ()):
                                        if it.get(609) == ["level"]:
                                            for d612 in it.get(612, ()):
                                                for d613 in d612.get(613, ()):
                                                    v = (d613.get(615) or [None])[0]
                                                    if v is not None:
                                                        return -int(v)
        return None

    failures: list[dict[str, str]] = []
    pending_unlocks: list[dict[str, Any]] = []

    def fail(obj: str, stage: str, reason: str, detail: str = "") -> None:
        failures.append({"object": obj, "stage": stage, "reason": reason, "detail": detail})

    for zu in zone_unlocks_r1:
        if "_project_" in zu:
            fail(zu, "entrypoint", "zone_unlock_retains_project_alias", zu)
    for nm, cnt in sorted(abp_r1_counts.items()):
        if cnt > 1:
            fail(nm, "entrypoint", "duplicate_auto_build_place_entry", f"count={cnt}")
    for nm, cnt in sorted(co_key_counts.items()):
        if cnt > 1 and any(nm.startswith(exp["base"]) for exp in expectations["expected"].values()):
            fail(nm, "drawing", "duplicate_complex_object_key", f"count={cnt}")
    for nm in sorted(abp_r1_set):
        if nm not in objs:
            fail(nm, "entrypoint", "dangling_auto_build_place_missing_in_bin", nm)

    def qtags_of(odd: dict[int, list[Any]]) -> set[str]:
        return {s for sub in odd.get(72, ()) if isinstance(sub, dict) for s in sub.get(73, ()) if isinstance(s, str)}

    for place_nm, exp in sorted(expectations["expected"].items()):
        back_nm = exp["expected_back"]
        p_dd = objs.get(place_nm)
        if p_dd is None:
            fail(place_nm, "entrypoint", "missing_object_in_bin")
            continue
        p_sc, p_lv, p_rooms = (p_dd.get(59) or [""])[0], int((p_dd.get(46) or [1])[0]), rooms_of(p_dd)
        is_promoted_bp = p_sc == "building_place" and exp["raw_superclass"] != "building_place"
        if place_nm not in abp_r1_set:
            fail(place_nm, "entrypoint", "missing_from_auto_build_place_room_1")
        if p_sc == "building_place":
            if back_nm and back_nm in abp_r1_set:
                fail(back_nm, "entrypoint", "clickable_place_back_conflict", f"place={place_nm}")
        elif back_nm and back_nm not in abp_r1_set:
            fail(back_nm, "entrypoint", "missing_back_from_auto_build_place_room_1")

        if p_lv >= DISABLED_PLACE_LEVEL or DISABLED_PLACE_ROOM_ID in p_rooms:
            fail(place_nm, "entrypoint", "expected_landmark_disabled", f"lv={p_lv},rooms={p_rooms}")
            continue
        if place_nm in surrogates or p_sc in surrogates:
            fail(place_nm, "interactivity", "trapped_in_surrogate")
        if p_sc in {"building_place", "restart_event_building_place"} and place_nm in passive_set:
            fail(place_nm, "interactivity", "clickable_place_in_passive")
        if not has_factory(place_nm, p_sc):
            fail(place_nm, "creation", "unresolved_407_cpp_factory", p_sc)

        actual_tgts = targets_of(p_dd)
        if p_sc == "auto_creatable_building_place":
            if len(actual_tgts) != 1:
                fail(place_nm, "creation", "invalid_auto_place_target_count", str(actual_tgts))
            if (p_dd.get(10436) or [0])[0] != 1:
                fail(place_nm, "creation", "missing_and_require_mode_10436")
            if actual_tgts != exp["expected_targets"]:
                fail(place_nm, "creation", "target_mismatch", f"got={actual_tgts},expected={exp['expected_targets']}")
        elif p_sc == "building_place":
            want_bp_tgts = (
                [f"{exp['base']}_buildsite", f"{exp['base']}_buildsite_real"]
                if (exp["is_classic_rewired"] and exp.get("has_raw_buildsite_real"))
                else exp["expected_targets"]
            )
            if actual_tgts != want_bp_tgts:
                fail(place_nm, "creation", "target_mismatch", f"got={actual_tgts},expected={want_bp_tgts}")
            if is_promoted_bp:
                if p_lv != 1 or cnf_clauses_of(p_dd):
                    fail(place_nm, "interactivity", "clickable_place_must_be_open", f"lv={p_lv},cnf={cnf_clauses_of(p_dd)}")
                leaked_qt = sorted(qtags_of(p_dd) - {place_nm, "building_place"})
                if leaked_qt:
                    fail(place_nm, "interactivity", "clickable_place_leaks_completed_qtag", str(leaked_qt))
                if len(actual_tgts) >= 2 and actual_tgts[0] in objs and actual_tgts[1] in objs:
                    t0_dd, t1_dd = objs[actual_tgts[0]], objs[actual_tgts[1]]
                    if cnf_clauses_of(t0_dd) != cnf_clauses_of(t1_dd):
                        fail(actual_tgts[1], "dependency", "real_target_cnf_mismatch", f"t0={cnf_clauses_of(t0_dd)},t1={cnf_clauses_of(t1_dd)}")
                    if int((t1_dd.get(46) or [1])[0]) > ROOM1_CLASSIC_OPEN_LEVEL:
                        fail(actual_tgts[1], "creation", "real_target_level_exceeds_open", str(t1_dd.get(46)))
                    if not (t0_dd.get(17) or [0])[0] or not (t1_dd.get(20) or [0])[0]:
                        fail(place_nm, "interactivity", "missing_dual_target_price", f"coins={t0_dd.get(17)},real={t1_dd.get(20)}")
            # Independently verify contract-derived factory prerequisites and level alignment
            recipe_ups = exp.get("raw_recipe_upstreams") or ()
            if recipe_ups and actual_tgts and actual_tgts[0] in objs:
                t0_dd = objs[actual_tgts[0]]
                t0_clauses = cnf_clauses_of(t0_dd)
                t0_lv = int((t0_dd.get(46) or [1])[0])
                up_levels: list[int] = []
                for up_base in recipe_ups:
                    up_bs = objs.get(f"{up_base}_buildsite")
                    if up_bs is not None:
                        up_levels.append(int((up_bs.get(46) or [1])[0]))
                    if not any(any(tok.startswith(f"{up_base}_stage") for tok in cl) for cl in t0_clauses):
                        fail(actual_tgts[0], "dependency", "missing_recipe_upstream_prereq", f"upstream={up_base},clauses={t0_clauses}")
                if up_levels and t0_lv != max(up_levels):
                    fail(actual_tgts[0], "creation", "factory_level_mismatch_upstreams", f"got={t0_lv},expected={max(up_levels)}")
        else:
            if actual_tgts != exp["expected_targets"]:
                fail(place_nm, "creation", "target_mismatch", f"got={actual_tgts},expected={exp['expected_targets']}")

        if exp["is_classic_rewired"] and p_lv > ROOM1_CLASSIC_OPEN_LEVEL:
            fail(place_nm, "creation", "level_exceeds_room1_open_level", str(p_lv))

        p_reqs = [s for sub in p_dd.get(75, ()) if isinstance(sub, dict) for s in sub.get(76, ()) if isinstance(s, str)] + [
            s for sub in p_dd.get(626, ()) if isinstance(sub, dict) for c627 in sub.get(627, ()) if isinstance(c627, dict) for s in c627.get(629, ()) if isinstance(s, str)
        ]
        if any("_project_" in r for r in p_reqs):
            fail(place_nm, "creation", "place_requires_project_stage", str(p_reqs))
        elif p_reqs and all(r.endswith("_unlock") and r != "mining_unlock" for r in p_reqs):
            pending_unlocks.append({"place": place_nm, "unlock_tokens": sorted(set(p_reqs))})

        allowed_prefixes = tuple(exp.get("allowed_tex_prefixes") or (exp["base"],))
        non_real_stages = [s for s in exp["expected_stages"] if not s.endswith("_real")]

        def tex_matches_owner(tex: str) -> bool:
            for pf in allowed_prefixes:
                if tex == pf or tex.startswith(pf + "_") or (pf == exp["base"] and re.match(rf"^{re.escape(pf)}\d+(_|$)", tex)):
                    return True
            return False

        def check_tex_owner_and_anchor(onm: str, tex_list: list[str], *, is_flat: bool, is_back: bool) -> None:
            for t in tex_list:
                if t == "no_img":
                    continue
                if not tex_matches_owner(t):
                    fail(
                        onm,
                        "drawing_owner",
                        "wrong_back_texture_owner" if is_back else "wrong_landmark_texture_owner",
                        f"tex={t},allowed={list(allowed_prefixes)}",
                    )
                cands = [f"{t}_v1", t, f"{t}_1_v1", f"{t}_0_1"] if is_flat else [t, f"{t}_v1"]
                rk = next((c for c in cands if c in plist), None)
                if rk and rk not in plist_has_k19 and any((asset_dir / f"{rk}{ext}").is_file() for ext in ("@2x.png", ".png", "@2x.jpg", ".jpg")):
                    fail(onm, "drawing_anchor", "missing_plist_anchor_key19", rk)

        def check_obj_drawing(onm: str, odd: dict[int, list[Any]], *, need_selectable: bool, is_back: bool = False) -> bool:
            if onm in co_blocks:
                co = resolve_co(co_blocks[onm][1:])
                if co["unresolved_aliases"]:
                    fail(onm, "drawing", "unresolved_yaml_alias", str(co["unresolved_aliases"]))
                    return False
                real_t = [t for t in co["textures"] if t != "no_img"]
                if not real_t:
                    fail(onm, "drawing", "empty_complex_stage_textures")
                    return False
                bad_t = [t for t in real_t if not sprite_exists(t, is_flat=False)]
                if bad_t:
                    fail(onm, "drawing", "unresolved_stage_texture", str(bad_t))
                    return False
                bad_a = [a for a in co["anims"] if not anim_exists(a)]
                if bad_a:
                    fail(onm, "drawing", "unresolved_custom_animation", str(bad_a))
                    return False
                if need_selectable and not co["selectable"]:
                    fail(onm, "interactivity", "no_selectable_subitem_hitbox")
                    return False
                check_tex_owner_and_anchor(onm, real_t, is_flat=False, is_back=is_back)
                return True
            flat_img = (odd.get(44) or [""])[0]
            if not flat_img or not sprite_exists(flat_img, is_flat=True):
                return False
            if (onm in has_no_ff or onm in sqf_tex or onm in has_anim) and not any(
                (asset_dir / f"{flat_img}{ext}").is_file() for ext in (".sqf", "@2x.sqf", "_0_1_animation.plist", "_0_2_animation.plist", "_d_animation.plist")
            ):
                fail(onm, "drawing", "no_first_frame_missing_animation", flat_img)
                return False
            check_tex_owner_and_anchor(onm, [flat_img], is_flat=True, is_back=is_back)
            return True

        p_has_draw = check_obj_drawing(place_nm, p_dd, need_selectable=(p_sc in {"building_place", "restart_event_building_place"}))
        if p_has_draw and len(non_real_stages) > 1:
            p_first_t = (
                next((t for t in resolve_co(co_blocks[place_nm][1:])["textures"] if t != "no_img"), "")
                if place_nm in co_blocks
                else str((p_dd.get(44) or [""])[0])
            )
            m_pgot = re.search(r"_(place|buildsite|stage\d+)(?:_|$)", p_first_t)
            if m_pgot and m_pgot.group(1) != "place":
                fail(place_nm, "stage_binding", "stage_texture_mismatch", f"want=place,got_tex={p_first_t}")

        b_has_draw = False
        if back_nm and back_nm in objs and p_sc != "building_place":
            b_dd = objs[back_nm]
            if back_nm in surrogates:
                fail(back_nm, "interactivity", "trapped_in_surrogate")
            b_has_draw = (back_nm in abp_r1_set) and check_obj_drawing(back_nm, b_dd, need_selectable=False, is_back=True)
            hides = [s for sub in b_dd.get(753, ()) if isinstance(sub, dict) for c754 in sub.get(754, ()) if isinstance(c754, dict) for s in c754.get(755, ()) if isinstance(s, str)]
            missing_h = [st for st in exp["expected_stages"] if not st.endswith("_real") and st not in hides]
            if not hides or any("_project_" in h for h in hides) or missing_h:
                fail(back_nm, "decor_hide", "incomplete_back_hide_if", f"missing={missing_h},hides={hides}")

        if not p_has_draw:
            if p_sc in {"building_place", "restart_event_building_place"}:
                fail(place_nm, "drawing", "missing_clickable_place_drawing")
            elif not b_has_draw:
                fail(place_nm, "drawing", "missing_pre_spawn_place_and_back_drawing")

        if p_sc in {"building_place", "restart_event_building_place"} and not [
            t for t in actual_tgts if t in objs and (objs[t].get(82) or [False])[0] and (objs[t].get(10069) or [False])[0]
        ]:
            fail(place_nm, "interactivity", "clickable_target_not_buyable", str(actual_tgts))

        active_landmark_overlays = []
        if room1_earth_overlays:
            probe_objs = [objs[n] for n in ([back_nm] if back_nm else []) + list(exp["expected_stages"]) if n in objs]
            union_qtags = set().union(*(qtags_of(od) for od in probe_objs)) if probe_objs else set()
            for ov_name, ov_spec in sorted(room1_earth_overlays.items()):
                ov_qtags = set(ov_spec.get("qtags") or ())
                if ov_qtags and (union_qtags & ov_qtags):
                    active_landmark_overlays.append((ov_name, ov_qtags, set(ov_spec.get("variants") or ())))

        expected_next_by_stage = {a: b for a, b in zip(non_real_stages, non_real_stages[1:])}
        if non_real_stages:
            expected_next_by_stage[non_real_stages[-1]] = ""

        prev_non_real_sig: tuple[str, tuple[str, ...], tuple[str, ...], str] | None = None
        for st_nm in exp["expected_stages"]:
            s_dd = objs.get(st_nm)
            if s_dd is None:
                fail(st_nm, "creation", "missing_stage_in_bin")
                continue
            s_sc, s_lv = (s_dd.get(59) or [""])[0], int((s_dd.get(46) or [1])[0])
            if st_nm in surrogates or s_sc in surrogates:
                fail(st_nm, "interactivity", "trapped_in_surrogate")
            if not has_factory(st_nm, s_sc):
                fail(st_nm, "creation", "unresolved_407_cpp_factory", s_sc)
            max_allowed_lv = (
                40
                if (p_sc == "building_place" and st_nm == f"{exp['base']}_buildsite")
                else ROOM1_CLASSIC_OPEN_LEVEL
            )
            if exp["is_classic_rewired"] and s_lv > max_allowed_lv:
                fail(st_nm, "creation", "level_exceeds_room1_open_level", f"lv={s_lv},max={max_allowed_lv}")
            cr_lv = create_rule_level(s_dd)
            if cr_lv is not None and cr_lv > s_lv:
                fail(st_nm, "creation", "create_action_level_conflict", f"obj_lv={s_lv},rule_lv={cr_lv}")
            qlock = (s_dd.get(121) or [0])[0]
            if isinstance(qlock, int) and qlock != 0:
                fail(st_nm, "interactivity", "locked_by_quest_key_121", str(qlock))
            if st_nm in expected_next_by_stage:
                got_nxt = str((s_dd.get(69) or [""])[0])
                want_nxt = expected_next_by_stage[st_nm]
                if got_nxt != want_nxt:
                    fail(st_nm, "upgrade_chain", "broken_stage_upgrade_target", f"got={got_nxt!r},expected={want_nxt!r}")
            for ov_name, ov_qtags, ov_variants in active_landmark_overlays:
                if not (qtags_of(s_dd) & ov_qtags):
                    fail(st_nm, "earth_overlay", "missing_overlay_qtag", f"overlay={ov_name}")
                st_prog = str((s_dd.get(113) or [""])[0])
                if ov_variants and st_prog not in ov_variants:
                    fail(st_nm, "earth_overlay", "invalid_overlay_progress", f"overlay={ov_name},progress={st_prog}")

            if not check_obj_drawing(st_nm, s_dd, need_selectable=True):
                if st_nm not in co_blocks:
                    fail(st_nm, "drawing", "missing_stage_drawing", f"icon_only={custom_build_icons.get(st_nm)}")
            else:
                if st_nm in co_blocks:
                    co = resolve_co(co_blocks[st_nm][1:])
                    real_t = [t for t in co["textures"] if t != "no_img"]
                    anims_t = tuple(co["anims"])
                else:
                    real_t = [str((s_dd.get(44) or [""])[0])]
                    anims_t = ()
                first_t = real_t[0] if real_t else ""
                m_want = re.search(r"_(buildsite|stage\d+)(?:_real)?$", st_nm)
                want_tok = m_want.group(1) if m_want else "completed"
                m_got = re.search(r"_(place|buildsite|stage\d+)(?:_|$)", first_t)
                got_tok = m_got.group(1) if m_got else "completed"
                stage_mismatch = (want_tok == "buildsite" and got_tok in {"place", "completed"}) or (
                    (want_tok == "completed" or want_tok.startswith("stage")) and got_tok in {"place", "buildsite"}
                )
                if stage_mismatch:
                    fail(st_nm, "stage_binding", "stage_texture_mismatch", f"want={want_tok},got_tex={first_t}")
                if not st_nm.endswith("_real"):
                    cur_prog = str((s_dd.get(113) or [""])[0])
                    if (
                        not stage_mismatch
                        and prev_non_real_sig is not None
                        and not active_landmark_overlays
                        and tuple(real_t) == prev_non_real_sig[1]
                        and anims_t == prev_non_real_sig[2]
                    ):
                        fail(st_nm, "stage_binding", "unchanged_stage_drawing", f"same_as={prev_non_real_sig[0]}")
                    elif (
                        prev_non_real_sig is not None
                        and active_landmark_overlays
                        and not prev_non_real_sig[0].endswith("_buildsite")
                        and tuple(real_t) == prev_non_real_sig[1]
                        and anims_t == prev_non_real_sig[2]
                        and cur_prog == prev_non_real_sig[3]
                    ):
                        fail(st_nm, "earth_overlay", "unchanged_overlay_stage_progress", f"same_as={prev_non_real_sig[0]},progress={cur_prog}")
                    prev_non_real_sig = (st_nm, tuple(real_t), anims_t, cur_prog)

    # Step-by-step executable creation and key-69 upgrade progression audit
    pending_unlock_places = {item["place"] for item in pending_unlocks}
    active_tags: set[str] = {"mining_unlock"}
    spawned_places: set[str] = set()
    field_objs: set[str] = set()
    upgraded_from: set[str] = set()
    premature_reported: set[str] = set()

    def effective_spawn_clauses(p_dd: dict[int, list[Any]]) -> list[list[str]]:
        clauses = list(cnf_clauses_of(p_dd))
        tgts = targets_of(p_dd)
        if tgts and tgts[0] in objs:
            clauses.extend(cnf_clauses_of(objs[tgts[0]]))
        return clauses

    def check_premature_opens() -> None:
        for cand_nm, cand_exp in sorted(expectations["expected"].items()):
            if cand_nm in spawned_places or cand_nm in premature_reported or cand_nm in pending_unlock_places:
                continue
            cand_dd = objs.get(cand_nm)
            if cand_dd is None:
                continue
            cand_sc = (cand_dd.get(59) or [""])[0]
            if cand_sc == "building_place":
                req_stages = [f"{up}_stage1" for up in (cand_exp.get("raw_recipe_upstreams") or ())]
            else:
                req_stages = list(cand_exp.get("expected_prereq_stages") or ())
            if not req_stages or all(rs in field_objs for rs in req_stages):
                continue
            clauses = effective_spawn_clauses(cand_dd)
            if all(any(tok in active_tags for tok in cl) for cl in clauses):
                premature_reported.add(cand_nm)
                unmet_exp = [rs for rs in req_stages if rs not in field_objs]
                fail(cand_nm, "dependency", "premature_open_before_prerequisite_completed", f"missing_completed={unmet_exp},clauses={clauses}")

    check_premature_opens()
    progressed = True
    while progressed:
        progressed = False
        for place_nm, exp in sorted(expectations["expected"].items()):
            if place_nm in spawned_places:
                continue
            p_dd = objs.get(place_nm)
            if p_dd is None:
                continue
            p_lv, p_rooms = int((p_dd.get(46) or [1])[0]), rooms_of(p_dd)
            if p_lv >= DISABLED_PLACE_LEVEL or DISABLED_PLACE_ROOM_ID in p_rooms:
                continue
            clauses = effective_spawn_clauses(p_dd)
            if all(any(tok in active_tags for tok in cl) for cl in clauses):
                spawned_places.add(place_nm)
                progressed = True
                for t in targets_of(p_dd):
                    if t in objs and not t.endswith("_real"):
                        field_objs.add(t)
                        active_tags.add(t)
                        active_tags.update(qtags_of(objs[t]))
        check_premature_opens()
        for cur in sorted(list(field_objs)):
            if cur in upgraded_from:
                continue
            c_dd = objs.get(cur, {})
            nxt = str((c_dd.get(69) or [""])[0])
            if not nxt or nxt == cur or nxt not in objs:
                continue
            if any(is_banned_post2018_mat(m, objs) for m in mats_of(c_dd)):
                continue
            upgraded_from.add(cur)
            field_objs.add(nxt)
            active_tags.add(nxt)
            active_tags.update(qtags_of(objs[nxt]))
            progressed = True
            check_premature_opens()

    first_breakpoint: dict[str, Any] | None = None
    for place_nm, exp in sorted(expectations["expected"].items()):
        if place_nm in spawned_places or place_nm in pending_unlock_places:
            continue
        p_dd = objs.get(place_nm)
        if p_dd is None:
            continue
        p_lv, p_rooms = int((p_dd.get(46) or [1])[0]), rooms_of(p_dd)
        if p_lv >= DISABLED_PLACE_LEVEL or DISABLED_PLACE_ROOM_ID in p_rooms:
            continue
        clauses = effective_spawn_clauses(p_dd)
        unmet = [cl for cl in clauses if not any(tok in active_tags for tok in cl)]
        bp = {"place": place_nm, "unmet_clauses": unmet}
        if first_breakpoint is None:
            first_breakpoint = bp
        fail(place_nm, "dependency", "unreachable_landmark_blocked", f"unmet={unmet}")

    return {
        "expected_count": len(expectations["expected"]),
        "failures": failures,
        "pending_unlocks": pending_unlocks,
        "spawned_places": sorted(spawned_places),
        "reached_field_objects": sorted(field_objs),
        "first_breakpoint": first_breakpoint,
        "objs": objs,
        "shared": shared,
        "co_blocks": co_blocks,
        "custom_build_icons": custom_build_icons,
        "has_no_ff": has_no_ff,
        "has_anim": has_anim,
        "sqf_tex": sqf_tex,
    }


def build_minimal_room1_synthetic_fixture(base_dir: Path) -> dict[str, Path]:
    raw_dir = base_dir / "raw_inputs"
    asset_dir = base_dir / "assets_iCity"
    raw_dir.mkdir(parents=True, exist_ok=True)
    asset_dir.mkdir(parents=True, exist_ok=True)

    b = Abba2Builder()
    b.add_root(620, {
        621: {620: {620: {621: {616: {617: [
            (618, "create"),
            (619, {606: {610: {611: Repeat([
                {609: "level", 612: {613: {614: "min_quantity", 615: "-45"}}},
                {609: "coins", 612: {613: {614: "min_quantity", 615: "-110000"}}},
            ])}}}),
        ]}}}}},
    })
    b.add_object("steel_girder", "materials", {82: "materials"})
    b.add_object("bridge_kutang_place", "auto_creatable_building_place", {
        44: "bridge_kutang_place", 46: 28, 65: 50, 66: -3,
        6: b.targets("bridge_kutang_project_buildsite"),
        76: {77: "water_well2_project_buildsite"},
        10070: b.rooms(1),
    })
    b.add_object("bridge_kutang_back", "moutain_decor_base", {
        44: "bridge_kutang_back", 46: 1, 65: 50, 66: -3,
        753: b.hide_if_raw("bridge_kutang_project_buildsite"), 10070: b.rooms(1),
    })
    b.add_object("bridge_kutang_project_buildsite", "buildsite_terrain_base", [
        (46, 28), (69, "bridge_kutang_project_stage1"), *b.materials_raw([("token_industrial1", 10)]), (10070, b.rooms(1)),
    ])
    b.add_object("bridge_kutang_project_stage1", "buildsite_terrain_base", {46: 28, 10070: b.rooms(1)})
    b.add_object("bridge_kutang_buildsite", "railroad_bridge_object_base", [
        (7, True), (42, True), (44, "bridge_kutang_buildsite"), (46, 45), (65, 50), (66, -3),
        (69, "bridge_kutang"), (73, b.qtags_raw("bridge_kutang_buildsite")), *b.materials_raw([("steel_girder", 8)]),
        (621, 1), (10070, b.rooms(1)),
    ])
    b.add_object("bridge_kutang", "railroad_bridge_object_base", {
        42: True, 44: "bridge_kutang", 46: 45, 65: 50, 66: -3, 73: b.qtags_raw("bridge_kutang"), 10070: b.rooms(1),
    })
    b.add_object("water_well2_place", "auto_creatable_building_place", {
        44: "water_well2_place", 46: 28, 65: 87, 66: -9, 6: b.targets("water_well2_project_buildsite"), 10070: b.rooms(1),
    })
    b.add_object("water_well2_back", "moutain_decor_base", {
        44: "water_well2_back", 46: 1, 65: 87, 66: -9, 753: b.hide_if_raw("water_well2_project_buildsite"), 10070: b.rooms(1),
    })
    b.add_object("water_well2_project_buildsite", "buildsite_terrain_base", [
        (46, 28), *b.materials_raw([("token_industrial1", 5)]), (10070, b.rooms(1)),
    ])
    b.add_object("water_well2_buildsite", "productivity_station_base", [
        (7, True), (42, True), (44, "water_well1_buildsite"), (46, 28), (65, 87), (66, -9),
        (69, "water_well2_stage1"), (73, b.qtags_raw("water_well2_buildsite")), *b.materials_raw([("steel_girder", 4)]),
        (10070, b.rooms(1)),
    ])
    b.add_object("water_well2_stage1", "productivity_station_base", {
        42: True, 44: "water_well1_stage1", 46: 28, 65: 87, 66: -9, 73: b.qtags_raw("water_well2_stage1"), 10070: b.rooms(1),
    })
    b.add_object("solar_panel_demo_place", "building_place", {
        44: "solar_panel_demo_place", 46: 1, 65: 19, 66: 162, 6: b.targets("solar_panel_demo_buildsite"), 10070: b.rooms(1),
    })
    b.add_object("solar_panel_demo_buildsite", "buildsite_terrain_base", [
        (7, True), (42, True), (44, "solar_panel_demo_buildsite"), (46, 45), (65, 19), (66, 162),
        (69, "solar_panel_demo_stage1"), (82, "buildsite"), (83, True), (10069, True),
        *b.materials_raw([("steel_girder", 5)]), (10070, b.rooms(1)),
    ])
    b.add_object("solar_panel_demo_stage1", "power_base", {
        42: True, 44: "solar_panel_demo_stage1", 46: 45, 65: 19, 66: 162, 10070: b.rooms(1),
    })

    raw_items_path = raw_dir / "city_items_2.bin"
    raw_items_path.write_bytes(b.to_bytes())
    raw_hier_path = raw_dir / "hierarchy.yml"
    raw_hier_path.write_text(
        "room_zone_unlocks:\n  room_1:\n    zone_1:\n      unlock:\n        build_place_class: bridge_kutang_project_place\n  room_2: {}\n"
        'hierarchy:\n  surrogate:\n    - "dummy_surrogate_obj"\n  city_buildsite_base:\n    - "railroad_bridge_object_base"\n    - "productivity_station_base"\n    - "buildsite_terrain_base"\n',
        encoding="utf-8",
    )
    raw_draw_path = raw_dir / "drawings.yml"
    raw_draw_path.write_text(
        'drawing:\n  auto_build_place_room_1:\n    - "bridge_kutang_back"\n    - "bridge_kutang_place"\n    - "water_well2_back"\n    - "water_well2_place"\n    - "solar_panel_demo_place"\n'
        '  passive:\n    - "bridge_kutang_back"\n    - "water_well2_back"\n  has_no_first_frame:\n    - "dummy_no_ff"\n'
        '  custom_build_icons:\n    bridge_kutang_project_buildsite: "bridge_kutang_buildsite_icon"\n'
        '  complex_objects:\n'
        '    bridge_kutang_back:\n      subitems:\n        - main:\n            stage_textures:\n              - "bridge_kutang_back1"\n'
        '    bridge_kutang_project_buildsite:\n      subitems:\n        - main:\n            stage_textures:\n              - "bridge_kutang_place_left_v1"\n'
        '    bridge_kutang_project_stage1: &bridge_kutang_buildsite_complex\n      subitems:\n        - main:\n            stage_textures:\n              - "bridge_kutang_buildsite_left_v1"\n'
        '    bridge_kutang_project_stage3:\n      subitems:\n        - main:\n            stage_textures:\n              - "bridge_kutang_left_v1"\n'
        '    water_well1_buildsite: &water_well1_buildsite_complex\n      subitems:\n        - main:\n            stage_textures:\n              - "water_well1_buildsite_v1"\n'
        '    water_well1_stage1: &water_well1_stage1_complex\n      subitems:\n        - main:\n            stage_textures:\n              - "water_well1_stage1_v1"\n'
        '    water_well2_back:\n      subitems:\n        - main:\n            stage_textures:\n              - "water_well2_back"\n'
        '    water_well2_buildsite:\n      <<: *water_well1_buildsite_complex\n'
        '    water_well2_stage1:\n      <<: *water_well1_stage1_complex\n',
        encoding="utf-8",
    )

    allowed_textures = {
        "bridge_kutang_back1": ((-100, 50), (200, 120)),
        "bridge_kutang_place_left_v1": ((-100, 50), (200, 120)),
        "bridge_kutang_buildsite_left_v1": ((-100, 50), (200, 120)),
        "bridge_kutang_left_v1": ((-100, 50), (200, 120)),
        "water_well2_back": ((-80, 40), (160, 100)),
        "water_well1_buildsite_v1": ((-80, 40), (160, 100)),
        "water_well1_stage1_v1": ((-80, 40), (160, 100)),
        "solar_panel_demo_place_v1": ((-60, 30), (120, 80)),
        "solar_panel_demo_buildsite_v1": ((-60, 30), (120, 80)),
        "solar_panel_demo_stage1_v1": ((-60, 30), (120, 80)),
    }
    plist_path = asset_dir / "textures_2_png.plist"
    plist_path.write_bytes(build_abba3_plist(allowed_textures))
    png_bytes = make_tiny_png()
    for tex_nm in allowed_textures:
        (asset_dir / f"{tex_nm}.png").write_bytes(png_bytes)

    return {"raw_items": raw_items_path, "raw_hier": raw_hier_path, "raw_draw": raw_draw_path, "plist": plist_path, "asset_dir": asset_dir}
