from __future__ import annotations

import argparse
import concurrent.futures
import gzip
import http.client
import json
import os
import re
import ssl
import struct
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

# Allow running directly as `python tools/precache_assets.py` without PYTHONPATH.
_SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from megapolis_local_service import abba_adapter as aa
from megapolis_local_service.gateway import sqa1_to_zip

DEFAULT_CDN = "https://cdn-city-int-2.socialquantum.com"

CORE_INFRA_KEYWORDS = (
    "bridge",
    "airport",
    "airplane",
    "plane",
    "jet",
    "heli",
    "bus_",
    "monorail",
    "subway",
    "metro",
    "quarry",
    "hydro",
    "railway",
    "train",
    "seaport",
    "port",
    "tunnel",
    "cargo_terminal",
    "runway",
    "hangar",
    "water_tower",
    "power",
    "dam",
)


def strip_yaml_comment(line: str) -> str:
    in_q = False
    out: list[str] = []
    for ch in line:
        if ch == '"':
            in_q = not in_q
        if ch == "#" and not in_q:
            break
        out.append(ch)
    return "".join(out).rstrip()


def index_textures_plist(plist_path: Path) -> dict[str, tuple[str, bool, bool]]:
    """Index textures.plist into {key: (format, has_anim_params, has_md5_etc)}."""
    tex_index: dict[str, tuple[str, bool, bool]] = {}
    cur_key: str | None = None
    cur_fmt = ""
    cur_anim = False
    cur_etc = False
    depth = 0
    expect_fmt = False
    with plist_path.open("r", encoding="utf-8", errors="replace") as f:
        for line in f:
            s = line.strip()
            if s == "<dict>":
                depth += 1
                expect_fmt = False
            elif s == "</dict>":
                if depth == 2 and cur_key is not None:
                    tex_index[cur_key] = (cur_fmt, cur_anim, cur_etc)
                    cur_key = None
                    cur_fmt = ""
                    cur_anim = False
                    cur_etc = False
                depth -= 1
                expect_fmt = False
            elif depth == 1 and s.startswith("<key>") and s.endswith("</key>"):
                cur_key = s[5:-6]
                cur_fmt = ""
                cur_anim = False
                cur_etc = False
                expect_fmt = False
            elif depth == 2 and cur_key is not None:
                if s == "<key>format</key>":
                    expect_fmt = True
                elif expect_fmt and s.startswith("<string>") and s.endswith("</string>"):
                    cur_fmt = s[8:-9]
                    expect_fmt = False
                else:
                    expect_fmt = False
                    if s == "<key>animation_params</key>":
                        cur_anim = True
                    elif s == "<key>md5_etc</key>":
                        cur_etc = True
    return tex_index


def scan_city_items(city_items_path: Path) -> dict[str, dict[str, Any]]:
    raw = city_items_path.read_bytes()
    pool_start, offsets = aa._locate_string_table(raw)

    def get_str(idx: int) -> str:
        if idx < 0 or idx >= len(offsets):
            return ""
        s = pool_start + offsets[idx]
        e = raw.find(b"\x00", s)
        if e == -1:
            return ""
        return raw[s:e].decode("utf-8", "replace")

    items: dict[str, dict[str, Any]] = {}
    pos = 8
    rtag = raw[pos]
    pos += 1
    rcnt, pos = aa._read_count(raw, pos, rtag & 0xC0)
    for _ in range(rcnt):
        rk = struct.unpack_from("<H", raw, pos)[0]
        pos += 2
        if rk == 500:
            pos = aa._skip_abba2_value(raw, pos)
            continue
        otag = raw[pos]
        pos += 1
        if (otag & 0x3F) != 0x00 or (otag & 0xC0) == 0:
            pos = aa._skip_abba2_value(raw, pos - 1)
            continue
        ocnt, pos = aa._read_count(raw, pos, otag & 0xC0)
        info: dict[str, Any] = {
            "buildsites": [],
            "produce": "",
            "image": "",
            "anim": "",
            "icon": "",
            "superclass": "",
            "shop_department": "",
        }
        tname = ""
        for _ in range(ocnt):
            k = struct.unpack_from("<H", raw, pos)[0]
            pos += 2
            vt = raw[pos]
            if k == 58 and vt == 0x08:
                tname = get_str(struct.unpack_from("<I", raw, pos + 1)[0])
                pos += 5
            elif k == 59 and vt == 0x08:
                info["superclass"] = get_str(struct.unpack_from("<I", raw, pos + 1)[0])
                pos += 5
            elif k == 44 and vt == 0x08:
                info["image"] = get_str(struct.unpack_from("<I", raw, pos + 1)[0])
                pos += 5
            elif k == 69 and vt == 0x08:
                info["produce"] = get_str(struct.unpack_from("<I", raw, pos + 1)[0])
                pos += 5
            elif k == 81 and vt == 0x08:
                info["shop_department"] = get_str(struct.unpack_from("<I", raw, pos + 1)[0])
                pos += 5
            elif k == 114 and vt == 0x08:
                info["anim"] = get_str(struct.unpack_from("<I", raw, pos + 1)[0])
                pos += 5
            elif k == 131 and vt == 0x08:
                info["icon"] = get_str(struct.unpack_from("<I", raw, pos + 1)[0])
                pos += 5
            elif k == 6 and (vt & 0x3F) == 0x00 and (vt & 0xC0) != 0:
                pos += 1
                sc, pos = aa._read_count(raw, pos, vt & 0xC0)
                for _ in range(sc):
                    sk = struct.unpack_from("<H", raw, pos)[0]
                    pos += 2
                    svt = raw[pos]
                    if sk == 8 and svt == 0x08:
                        bs = get_str(struct.unpack_from("<I", raw, pos + 1)[0])
                        if bs:
                            info["buildsites"].append(bs)
                        pos += 5
                    else:
                        pos = aa._skip_abba2_value(raw, pos)
            else:
                pos = aa._skip_abba2_value(raw, pos)
        if tname:
            items[tname] = info
    return items


def tex_key_to_files(tk: str, entry: tuple[str, bool, bool]) -> list[str]:
    """Map a textures.plist key and (format, has_anim, has_etc) entry to exact /iCity/ relative paths."""
    clean_tk = tk.lstrip("/")
    if not clean_tk:
        return []
    fmt, has_anim, has_etc = entry
    if fmt == "nqm":
        return [f"etc/{clean_tk}.nqm" if has_etc else f"{clean_tk}.nqm"]
    if fmt == "sqf":
        return [f"{clean_tk}.sqf"]
    if fmt == "mp3":
        return [f"{clean_tk}.mp3"]
    if fmt == "png4444":
        files = [f"{clean_tk}.png4"]
    elif fmt in ("png8888", "png565", "png5551", "png"):
        files = [f"{clean_tk}.png"]
    else:
        return []
    if has_anim or clean_tk.endswith("_animation"):
        files.append(f"{clean_tk}.plist")
    return files


def scan_existing_cache(cache_icity: Path) -> set[str]:
    """Build a POSIX relative-path set of all existing cached files via fast os.walk."""
    existing: set[str] = set()
    if not cache_icity.is_dir():
        return existing
    root_str = str(cache_icity)
    prefix_len = len(root_str) + 1
    for dirpath, _dirnames, filenames in os.walk(root_str):
        rel_dir = dirpath[prefix_len:].replace("\\", "/") if len(dirpath) > prefix_len else ""
        if rel_dir:
            for fn in filenames:
                if not fn.endswith(".tmp"):
                    existing.add(f"{rel_dir}/{fn}")
        else:
            for fn in filenames:
                if not fn.endswith(".tmp"):
                    existing.add(fn)
    return existing


def parse_drawings_yml(drawings_path: Path) -> dict[str, Any]:
    lines = drawings_path.read_text(encoding="utf-8", errors="replace").splitlines()
    room0_places: set[str] = set()
    all_room_places: set[str] = set()
    custom_images: dict[str, str] = {}
    custom_icons: dict[str, str] = {}
    stage_anims: dict[str, set[str]] = {}
    complex_refs: dict[str, set[str]] = {}
    anchors: dict[str, set[str]] = {}

    section = ""
    cur_co_obj: str | None = None
    cur_co_anchor: str | None = None
    cur_sub_field = ""
    cur_sa_obj: str | None = None

    for raw_line in lines:
        clean = strip_yaml_comment(raw_line)
        stripped = clean.strip()
        if not stripped:
            continue
        indent = len(clean) - len(clean.lstrip())
        if indent == 2 and stripped.endswith(":"):
            section = stripped[:-1]
            cur_co_obj = None
            cur_co_anchor = None
            cur_sa_obj = None
            continue
        if section == "auto_build_place" and indent == 4:
            m = re.match(r'^-\s*"?([^"\s]+)"?', stripped)
            if m:
                obj_name = m.group(1).split(":", 1)[0]
                room0_places.add(obj_name)
                all_room_places.add(obj_name)
        elif section in (
            "auto_build_place_room_1",
            "auto_build_place_room_2",
            "auto_build_place_room_4",
            "auto_build_place_room_5",
        ) and indent == 4:
            m = re.match(r'^-\s*"?([^"\s]+)"?', stripped)
            if m:
                all_room_places.add(m.group(1).split(":", 1)[0])
        elif section == "custom_images" and indent == 4:
            m = re.match(r'^([^:\s]+)(?::\d+)?:\s*"?([^"\s]+)"?', stripped)
            if m:
                custom_images[m.group(1)] = m.group(2)
        elif section in ("custom_buy_build_icons", "custom_build_icons") and indent == 4:
            m = re.match(r'^([^:\s]+)(?::\d+)?:\s*"?([^"\s]+)"?', stripped)
            if m:
                custom_icons[m.group(1)] = m.group(2)
        elif section == "stage_animations":
            if indent == 4 and stripped.endswith(":"):
                cur_sa_obj = stripped[:-1].split(":", 1)[0]
                stage_anims.setdefault(cur_sa_obj, set())
            elif cur_sa_obj and indent >= 6:
                for tok in re.findall(r'"([^"]+)"', stripped):
                    if tok and tok != "no_img":
                        stage_anims[cur_sa_obj].add(tok)
        elif section == "complex_objects":
            if indent == 4:
                m = re.match(r'^([a-zA-Z0-9_]+)(?::\d+)?:\s*(?:&([a-zA-Z0-9_]+))?', stripped)
                if m:
                    cur_co_obj = m.group(1)
                    cur_co_anchor = m.group(2)
                    complex_refs.setdefault(cur_co_obj, set())
                    if cur_co_anchor:
                        anchors.setdefault(cur_co_anchor, set())
                    cur_sub_field = ""
            elif cur_co_obj is not None:
                m_merge = re.match(r'^<<:\s*\*([a-zA-Z0-9_]+)', stripped)
                if m_merge:
                    aname = m_merge.group(1)
                    if aname in anchors:
                        complex_refs[cur_co_obj].update(anchors[aname])
                        if cur_co_anchor:
                            anchors[cur_co_anchor].update(anchors[aname])
                    continue
                m_3d = re.match(r'^3d_model:\s*"?([^"#\s]+)', stripped)
                if m_3d:
                    ref = "3d:" + m_3d.group(1)
                    complex_refs[cur_co_obj].add(ref)
                    if cur_co_anchor:
                        anchors[cur_co_anchor].add(ref)
                    continue
                if stripped.startswith("stage_textures:"):
                    cur_sub_field = "stage_textures"
                    continue
                if stripped.startswith("use_custom_animation:"):
                    cur_sub_field = "anim"
                    continue
                if re.match(r'^(?:-\s+)?[a-zA-Z0-9_]+:', stripped):
                    cur_sub_field = ""
                    continue
                if stripped.startswith("- ") and cur_sub_field in ("stage_textures", "anim"):
                    m_val = re.match(r'^-\s*"?([^"\s]+)"?', stripped)
                    if m_val:
                        v = m_val.group(1)
                        if v and v != "no_img":
                            tag = ("anim:" if cur_sub_field == "anim" else "tex:") + v
                            complex_refs[cur_co_obj].add(tag)
                            if cur_co_anchor:
                                anchors[cur_co_anchor].add(tag)

    return {
        "room0_places": room0_places,
        "all_room_places": all_room_places,
        "custom_images": custom_images,
        "custom_icons": custom_icons,
        "stage_anims": stage_anims,
        "complex_refs": complex_refs,
    }


def resolve_files_for_objects(
    seeds: set[str],
    items: dict[str, dict[str, Any]],
    drawings: dict[str, Any],
    tex_index: dict[str, tuple[str, bool, bool]],
) -> tuple[set[str], set[str]]:
    """Expand seeds across buildsite (key 6) and produce (key 69) chains and resolve iCity files."""
    reachable: set[str] = set(seeds)
    queue = list(reachable)
    while queue:
        cur = queue.pop()
        it = items.get(cur)
        if not it:
            continue
        for nxt in list(it["buildsites"]) + ([it["produce"]] if it["produce"] else []):
            if nxt and nxt not in reachable:
                reachable.add(nxt)
                queue.append(nxt)

    anim_by_prefix: dict[str, list[str]] = {}
    for tk, (_fmt, has_anim, _has_etc) in tex_index.items():
        if has_anim or tk.endswith("_animation"):
            base = re.sub(r"(_\d+_\d+)?(_d)?_animation$", "", tk)
            anim_by_prefix.setdefault(base, []).append(tk)

    def resolve_tex(base_name: str, *, is_anim: bool = False, is_3d: bool = False) -> list[str]:
        files: list[str] = []
        if is_3d:
            entry = tex_index.get(base_name)
            if entry and entry[0] == "nqm":
                files.append(f"etc/{base_name}.nqm" if entry[2] else f"{base_name}.nqm")
            return files

        if is_anim:
            cands = [f"{base_name}_animation", f"{base_name}_d_animation", base_name]
            cands.extend(anim_by_prefix.get(base_name, []))
        else:
            cands = [
                base_name,
                f"{base_name}_no_ff",
                f"{base_name}_v1",
                f"{base_name}_v1_no_ff",
                f"{base_name}_left",
                f"{base_name}_right",
                f"{base_name}_v1_left",
                f"{base_name}_v1_right",
            ]
            cands.extend(anim_by_prefix.get(base_name, []))
            for ak in anim_by_prefix.get(base_name, []):
                stem = re.sub(r"(_d)?_animation$", "", ak)
                cands.append(stem)
                cands.append(f"{stem}_no_ff")

        for ck in cands:
            entry = tex_index.get(ck)
            if not entry:
                continue
            files.extend(tex_key_to_files(ck, entry))
        return files

    custom_images = drawings["custom_images"]
    custom_icons = drawings["custom_icons"]
    stage_anims = drawings["stage_anims"]
    complex_refs = drawings["complex_refs"]

    needed: set[str] = set()
    for obj in reachable:
        it = items.get(obj, {})
        for field in ("image", "icon", "anim"):
            val = it.get(field, "")
            if val and val != "no_img":
                needed.update(resolve_tex(val))
        needed.update(resolve_tex(obj))
        ci = custom_images.get(obj)
        if ci and ci != "no_img":
            needed.update(resolve_tex(ci))
        ico = custom_icons.get(obj)
        if ico and ico != "no_img":
            needed.update(resolve_tex(ico))
        for sa in stage_anims.get(obj, ()):
            needed.update(resolve_tex(sa, is_anim=True))
        for ref in complex_refs.get(obj, ()):
            if ref.startswith("3d:"):
                needed.update(resolve_tex(ref[3:], is_3d=True))
            elif ref.startswith("anim:"):
                needed.update(resolve_tex(ref[5:], is_anim=True))
            elif ref.startswith("tex:"):
                needed.update(resolve_tex(ref[4:]))
    return reachable, needed


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPSConnection connecting to a pinned IP while preserving TLS SNI & cert verification."""

    def __init__(
        self,
        host: str,
        port: int,
        *,
        connect_ip: str,
        timeout: float = 25,
        context: ssl.SSLContext | None = None,
    ) -> None:
        super().__init__(host, port, timeout=timeout, context=context)
        self._connect_ip = connect_ip

    def connect(self) -> None:
        raw_sock = self._create_connection(
            (self._connect_ip, self.port), self.timeout, self.source_address
        )
        if self._tunnel_host:
            self.sock = raw_sock
            self._tunnel()
        self.sock = self._context.wrap_socket(raw_sock, server_hostname=self.host)


def download_missing_files(
    missing: list[str],
    cache_icity: Path,
    cdn_base: str,
    workers: int = 24,
    connect_ips: list[str] | None = None,
) -> dict[str, Any]:
    parsed = urllib.parse.urlparse(cdn_base.rstrip("/"))
    use_https = parsed.scheme.lower() == "https"
    host = parsed.hostname or ""
    port = parsed.port or (443 if use_https else 80)
    base_prefix = parsed.path.rstrip("/") + "/iCity/"
    ssl_ctx = ssl.create_default_context() if use_https else None
    pinned_ips = [ip.strip() for ip in (connect_ips or []) if ip.strip()]

    ok_count = 0
    total_bytes = 0
    failed: list[tuple[str, str]] = []
    lock = threading.Lock()
    tls = threading.local()
    conn_seq = 0
    t_start = time.perf_counter()
    report_every = 1000 if len(missing) >= 5000 else 200

    def get_conn() -> http.client.HTTPConnection:
        nonlocal conn_seq
        conn = getattr(tls, "conn", None)
        if conn is None:
            if use_https and pinned_ips:
                with lock:
                    ip = pinned_ips[conn_seq % len(pinned_ips)]
                    conn_seq += 1
                conn = _PinnedHTTPSConnection(
                    host, port, connect_ip=ip, timeout=25, context=ssl_ctx
                )
            elif use_https:
                conn = http.client.HTTPSConnection(host, port, timeout=25, context=ssl_ctx)
            else:
                conn = http.client.HTTPConnection(host, port, timeout=25)
            tls.conn = conn
        return conn

    def reset_conn() -> None:
        conn = getattr(tls, "conn", None)
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
            tls.conn = None

    def fetch_one(rel: str) -> None:
        nonlocal ok_count, total_bytes
        clean_rel = rel.lstrip("/")
        req_path = base_prefix + urllib.parse.quote(clean_rel, safe="/@")
        dst = cache_icity / clean_rel
        last_err = ""
        for attempt in range(4):
            try:
                conn = get_conn()
                conn.request(
                    "GET",
                    req_path,
                    headers={
                        "User-Agent": "Mozilla/5.0",
                        "Accept-Encoding": "gzip",
                        "Connection": "keep-alive",
                    },
                )
                resp = conn.getresponse()
                raw = resp.read()
                status = resp.status
                ce = (resp.getheader("Content-Encoding") or "").lower()
                if status != 200:
                    last_err = f"HTTP {status}"
                    if status in (403, 404):
                        break
                    reset_conn()
                    time.sleep(0.25 * (attempt + 1))
                    continue
                if ce == "gzip" or raw[:2] == b"\x1f\x8b":
                    raw = gzip.decompress(raw)
                # Only UI *.zip bundles need SQA\x01 -> PKZIP conversion; *.nqm and *.sqf stay raw.
                if raw[:4] == b"SQA\x01" and clean_rel.lower().endswith(".zip"):
                    raw = sqa1_to_zip(raw)
                dst.parent.mkdir(parents=True, exist_ok=True)
                tmp = dst.with_suffix(dst.suffix + f".{threading.get_ident()}.tmp")
                tmp.write_bytes(raw)
                tmp.replace(dst)
                with lock:
                    ok_count += 1
                    total_bytes += len(raw)
                    done_total = ok_count + len(failed)
                    if done_total % report_every == 0 or done_total == len(missing):
                        elapsed = max(0.001, time.perf_counter() - t_start)
                        rate = done_total / elapsed
                        mb = total_bytes / (1024 * 1024)
                        mb_s = mb / elapsed
                        eta_s = (len(missing) - done_total) / max(0.1, rate)
                        print(
                            f"[precache] progress: {ok_count}/{len(missing)} ok ({len(failed)} fail) "
                            f"| {mb:.1f} MB ({mb_s:.2f} MB/s, {rate:.1f} f/s, ETA {eta_s/60:.1f}m)",
                            flush=True,
                        )
                return
            except Exception as exc:
                last_err = str(exc)
                reset_conn()
        with lock:
            failed.append((clean_rel, last_err))

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(fetch_one, missing))

    return {
        "requested": len(missing),
        "downloaded": ok_count,
        "bytes": total_bytes,
        "elapsed_sec": round(time.perf_counter() - t_start, 2),
        "failed_count": len(failed),
        "failed_sample": failed[:30],
        "failed_all": failed,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Pre-cache Megapolis 4.07 offline /iCity/* assets from CDN")
    parser.add_argument(
        "--static-root",
        type=Path,
        default=Path("data/rev83782-test-static-root"),
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=Path("data/cdn_rev83782_asset_cache/iCity"),
    )
    parser.add_argument("--cdn", default=DEFAULT_CDN)
    parser.add_argument(
        "--scopes",
        nargs="+",
        default=["core-infra", "all-nqm"],
        choices=[
            "core-infra",
            "all-nqm",
            "all-sqf",
            "all-mp3",
            "all-room0",
            "all-rooms-infra",
            "earth-airport",
            "earth-overlays",
            "earth-room0-full",
            "earth-outer-rooms",
            "earth-outer-rooms-full",
            "earth-all",
            "all-ui-icons",
            "all-shop-and-objects",
            "all-plist",
        ],
        help="Asset scopes to audit/download",
    )
    parser.add_argument("--workers", type=int, default=32)
    parser.add_argument(
        "--connect-ips",
        nargs="+",
        default=None,
        help="Optional direct CDN IP(s) to connect to (bypasses fake-ip DNS while keeping TLS SNI/cert verification)",
    )
    parser.add_argument("--failed-log", type=Path, default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    static_root = args.static_root
    cache_icity = args.cache_dir
    tex_index = index_textures_plist(static_root / "iCity" / "textures.plist")
    items = scan_city_items(static_root / "city_items_2_407.bin")
    drawings = parse_drawings_yml(static_root / "drawings.yml")

    needed: set[str] = set()
    scope_stats: dict[str, Any] = {}

    if "core-infra" in args.scopes:
        seeds = {
            k
            for k in drawings["room0_places"]
            if any(w in k.lower() for w in CORE_INFRA_KEYWORDS)
        }
        # Also include airplane/bus/airport transport chains directly in case any aren't in auto_build_place.
        for extra_prefix in (
            "passenger_airplane",
            "cargo_airplane",
            "business_jet",
            "heavy_cargo_airplane",
            "long_haul_airplane",
            "airport_plane",
            "bus_transport",
            "big_airport",
            "bridge",
        ):
            for k in items:
                if k.startswith(extra_prefix) and not k.endswith("_goal"):
                    seeds.add(k)
        reachable, files = resolve_files_for_objects(seeds, items, drawings, tex_index)
        needed.update(files)
        # Also include GUI badges for core infrastructure (e.g., badge_bridge_2_new1_gui.png).
        badge_files: set[str] = set()
        for tk, (fmt, _has_anim, _has_etc) in tex_index.items():
            low = tk.lower()
            if (low.startswith("badge_") and any(w in low for w in CORE_INFRA_KEYWORDS)) or low in (
                "water_tower2025_v1",
                "water_tower_base2025_v1",
                "improved_water_tower2025_v1",
                "ring_monorail_v1",
            ):
                ext = ".png4" if fmt == "png4444" else ".png"
                badge_files.add(f"{tk}{ext}")
        needed.update(badge_files)
        scope_stats["core-infra"] = {
            "seeds": len(seeds),
            "reachable": len(reachable),
            "files": len(files) + len(badge_files),
        }

    if "all-room0" in args.scopes:
        seeds = set(drawings["room0_places"])
        reachable, files = resolve_files_for_objects(seeds, items, drawings, tex_index)
        needed.update(files)
        scope_stats["all-room0"] = {"seeds": len(seeds), "reachable": len(reachable), "files": len(files)}

    if "all-rooms-infra" in args.scopes:
        seeds = set(drawings["all_room_places"])
        for kw in ("bus_", "busstation", "monorail", "metro", "subway", "railway", "train_", "airport", "airplane", "bridge"):
            for k in items:
                if kw in k.lower():
                    seeds.add(k)
        reachable, files = resolve_files_for_objects(seeds, items, drawings, tex_index)
        needed.update(files)
        scope_stats["all-rooms-infra"] = {"seeds": len(seeds), "reachable": len(reachable), "files": len(files)}

    if "all-nqm" in args.scopes:
        nqm_files: set[str] = set()
        for tk, entry in tex_index.items():
            if entry[0] == "nqm":
                nqm_files.update(tex_key_to_files(tk, entry))
        needed.update(nqm_files)
        scope_stats["all-nqm"] = {"files": len(nqm_files)}

    if "all-sqf" in args.scopes:
        sqf_files: set[str] = set()
        for tk, entry in tex_index.items():
            if entry[0] == "sqf":
                sqf_files.update(tex_key_to_files(tk, entry))
        needed.update(sqf_files)
        scope_stats["all-sqf"] = {"files": len(sqf_files)}

    if "all-mp3" in args.scopes:
        mp3_files: set[str] = set()
        for tk, entry in tex_index.items():
            if entry[0] == "mp3":
                mp3_files.update(tex_key_to_files(tk, entry))
        needed.update(mp3_files)
        scope_stats["all-mp3"] = {"files": len(mp3_files)}

    if "all-ui-icons" in args.scopes:
        ui_files: set[str] = set()
        for tk, entry in tex_index.items():
            low = tk.lstrip("/").lower()
            if (
                low.startswith(("expand_", "badge_", "icon_", "ico_"))
                or low.endswith(("_gui", "_icon", "_icon@2x", "_ico"))
                or "quest_icon" in low
                or "foundation_" in low
                or low in ("compass_expand", "dozer_expand")
            ):
                ui_files.update(tex_key_to_files(tk, entry))
        needed.update(ui_files)
        scope_stats["all-ui-icons"] = {"files": len(ui_files)}

    if "earth-airport" in args.scopes:
        # Room-0 international airport, runway, coast, and starting-bridge corridor (row 74..107, col 98..169)
        # PLUS all `earth_0_a_*` international airport concrete tarmac/flying-field overlay tiles.
        earth_files: set[str] = set()
        for row in range(74, 108):
            for col in range(98, 170):
                key = f"earth_0_{row}_{col}"
                entry = tex_index.get(key)
                if entry:
                    ext = ".png4" if entry[0] == "png4444" else ".png"
                    earth_files.add(f"{key}{ext}")
        for tk, (fmt, _has_anim, _has_etc) in tex_index.items():
            if tk.startswith("earth_0_a_"):
                ext = ".png4" if fmt == "png4444" else ".png"
                earth_files.add(f"{tk}{ext}")
        needed.update(earth_files)
        scope_stats["earth-airport"] = {"files": len(earth_files)}

    if "earth-overlays" in args.scopes:
        overlay_files: set[str] = set()
        for tk, entry in tex_index.items():
            if re.match(r"^earth_0_([a-z]_|n\d+$|mip$|[a-z]+_mip$)", tk):
                overlay_files.update(tex_key_to_files(tk, entry))
        needed.update(overlay_files)
        scope_stats["earth-overlays"] = {"files": len(overlay_files)}

    if "earth-room0-full" in args.scopes:
        r0_files: set[str] = set()
        for tk, entry in tex_index.items():
            if tk.startswith("earth_0"):
                r0_files.update(tex_key_to_files(tk, entry))
        needed.update(r0_files)
        scope_stats["earth-room0-full"] = {"files": len(r0_files)}

    if "earth-all" in args.scopes:
        ea_files: set[str] = set()
        for tk, entry in tex_index.items():
            if re.match(r"^(earth_0|mind|tourist|night|winter|neighborhood|ny2020)_", tk) or tk == "earth_0_mip":
                ea_files.update(tex_key_to_files(tk, entry))
        needed.update(ea_files)
        scope_stats["earth-all"] = {"files": len(ea_files)}

    if "all-shop-and-objects" in args.scopes:
        obj_files: set[str] = set()
        for tk, entry in tex_index.items():
            clean_tk = tk.lstrip("/")
            if not (re.match(r"^(earth_0|mind|tourist|night|winter|neighborhood|ny2020)_", clean_tk) or clean_tk == "earth_0_mip"):
                obj_files.update(tex_key_to_files(tk, entry))
        needed.update(obj_files)
        scope_stats["all-shop-and-objects"] = {"files": len(obj_files)}

    if "all-plist" in args.scopes:
        all_files: set[str] = set()
        for tk, entry in tex_index.items():
            all_files.update(tex_key_to_files(tk, entry))
        needed.update(all_files)
        scope_stats["all-plist"] = {"files": len(all_files)}

    if "earth-outer-rooms" in args.scopes or "earth-outer-rooms-full" in args.scopes:
        # Outer permanent rooms: Room 1 (mind), Room 2 (tourist), Room 4 (night), Room 5 (winter).
        # Uses `city_earth_407.dat`'s actual map rows so repeated grass/water tiles (`0`, `w`, `=`, etc.)
        # are skipped, while all mipmaps, repeated custom tiles (`*_n*`), non-repeated starter/playable
        # tiles, starter buildings, and solo gift/deed icons are cached cleanly.
        full_outer = "earth-outer-rooms-full" in args.scopes
        outer_earth: set[str] = set()
        earth_doc = json.loads((static_root / "city_earth_407.dat").read_text(encoding="utf-8"))
        # Playable core tile windows (row_min..row_max, col_min..col_max) computed from each room's
        # `offsetMap` (Y-flipped: row = sizeInTile_y - offsetMap_y/128, col = offsetMap_x/128)
        # plus starter building offset from `anchorPoint`.
        core_windows = {
            "mind": (25, 74, 40, 125),
            "tourist": (32, 82, 20, 88),
            "night": (8, 56, 54, 120),
            "winter": (16, 72, 48, 118),
        }
        outer_maps: dict[str, list[str]] = {}
        for r in earth_doc.get("descriptor", {}).get("rooms", []):
            pref = str((r.get("common") or {}).get("prefix") or "")
            if pref in core_windows:
                outer_maps[pref] = r.get("map") or []
        for tk, (fmt, _has_anim, _has_etc) in tex_index.items():
            ext = ".png4" if fmt == "png4444" else ".png"
            # Always cache mipmaps & repeated custom tiles (`mind_mip`, `mind_n10`, `tourist_n71`, ...)
            if re.match(r"^(mind|tourist|night|winter)_(mip|n\d+|[a-z]+_\d+_mip)$", tk):
                outer_earth.add(f"{tk}{ext}")
                continue
            if full_outer and (
                re.match(r"^(mind|tourist|night|winter)_\d+_\d+$", tk)
                or re.match(r"^(mind|tourist|night|winter)_[a-z]+_\d+_", tk)
            ):
                outer_earth.add(f"{tk}{ext}")
                continue
            m_rc = re.match(r"^(mind|tourist|night|winter)_(\d+)_(\d+)$", tk)
            if m_rc:
                pref, r_i, c_i = m_rc.group(1), int(m_rc.group(2)), int(m_rc.group(3))
                r0, r1, c0, c1 = core_windows[pref]
                rows = outer_maps.get(pref) or []
                if r0 <= r_i <= r1 and c0 <= c_i <= c1:
                    if r_i < len(rows) and c_i < len(rows[r_i]) and rows[r_i][c_i] in {"1", "2", "3"}:
                        outer_earth.add(f"{tk}{ext}")
        # Also include starter room buildings & roads (Room 1/2/4/5) + solo gift/deed icons.
        from megapolis_local_service.catalog import CatalogRegistry
        from megapolis_local_service.models import COMMON_SOLO_GIFT_MATERIALS
        cat = CatalogRegistry(city_options_path=static_root / "city_options.yml")
        outer_seeds: set[str] = set(COMMON_SOLO_GIFT_MATERIALS)
        for rid in (1, 2, 4, 5):
            for obj in cat.room_seed_objects(rid):
                tn = str(obj.get("type_name") or "").strip()
                if tn:
                    outer_seeds.add(tn)
        _, outer_obj_files = resolve_files_for_objects(outer_seeds, items, drawings, tex_index)
        needed.update(outer_earth)
        needed.update(outer_obj_files)
        scope_stats["earth-outer-rooms-full" if full_outer else "earth-outer-rooms"] = {
            "earth_files": len(outer_earth),
            "starter_obj_files": len(outer_obj_files),
            "rooms_in_earth_dat": len(earth_doc.get("descriptor", {}).get("rooms", [])),
        }

    existing = scan_existing_cache(cache_icity)

    def _needs_fetch(rel: str) -> bool:
        clean_rel = rel.lstrip("/")
        if clean_rel not in existing:
            return True
        # Repair previously PKZIP-converted .nqm files back to native SQA\x01.
        if clean_rel.lower().endswith(".nqm"):
            p = cache_icity / clean_rel
            with p.open("rb") as fh:
                if fh.read(4) == b"PK\x03\x04":
                    return True
        return False

    def _priority_key(rel: str) -> tuple[int, str]:
        low = rel.lower()
        if re.match(r"^earth_0_(mip|n\d+)", low) or low.startswith(("expand_", "badge_")) or "quest_icon" in low or "foundation_" in low:
            return (0, rel)
        if low.startswith("earth_0_"):
            return (1, rel)
        if re.match(r"^(mind|tourist|night|winter)_", low):
            return (2, rel)
        if low.endswith(".mp3") or low.endswith(".nqm"):
            return (3, rel)
        if low.endswith(".sqf"):
            return (6, rel)
        if low.endswith((".plist", ".png4")):
            return (5, rel)
        return (4, rel)

    missing = sorted((f.lstrip("/") for f in needed if _needs_fetch(f)), key=_priority_key)
    by_ext: dict[str, int] = {}
    for m in missing:
        ext = Path(m).suffix.lower()
        by_ext[ext] = by_ext.get(ext, 0) + 1

    report: dict[str, Any] = {
        "scopes": scope_stats,
        "total_needed": len(needed),
        "already_cached": len(needed) - len(missing),
        "missing": len(missing),
        "missing_by_ext": by_ext,
    }
    if args.dry_run or not missing:
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return

    print(f"[precache] downloading {len(missing)} missing files to {cache_icity} (workers={args.workers}) ...", flush=True)
    dl_report = download_missing_files(
        missing, cache_icity, args.cdn, workers=args.workers, connect_ips=args.connect_ips
    )
    failed_all = dl_report.pop("failed_all", [])
    if args.failed_log and failed_all:
        args.failed_log.parent.mkdir(parents=True, exist_ok=True)
        args.failed_log.write_text(json.dumps(failed_all, indent=2, ensure_ascii=False), encoding="utf-8")
    report["download"] = dl_report
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
