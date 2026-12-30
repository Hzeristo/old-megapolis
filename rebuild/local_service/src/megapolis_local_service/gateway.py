from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import mimetypes
import os
import re
import struct
import threading
import urllib.error
import urllib.request
import zipfile
import zlib
from collections.abc import Callable
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

from static_config import load_static_config

from .domain import LocalAuthority, ServiceError
from .legacy_xml import (
    city_to_xml,
    command_ack_to_xml,
    empty_social_xml,
    error_to_xml,
    login_to_xml,
    social_friends_xml,
    utc_timestamp,
)
from .models import SOLO_NPC_BY_USER_ID


_CACHED_CMD_RE = re.compile(r"^cached\[(\d+)\]\[([^\]]+)\]$")
_RAIL_BUILD_SITE_RE = re.compile(r"(?:railroad_buildsite[0-9]+|pipe(?:_turn)?[0-9]*_buildsite)")
_ADAPTED_CITY_HIERARCHY = "city_hierarchy_407.yml"


def decode_request_path(raw: str) -> str:
    """Decode both raw UTF-8 paths (misdecoded as latin-1 by http.server) and percent-encoded UTF-8."""
    try:
        raw = raw.encode("latin-1").decode("utf-8")
    except UnicodeError:
        pass
    return unquote(raw)


def parse_cached_commands(params: dict[str, str]) -> list[dict[str, str]]:
    """Parse 4.07 `POST /check_and_perform` `cached[i][field]` form fields."""
    grouped: dict[int, dict[str, str]] = {}
    for key, value in params.items():
        match = _CACHED_CMD_RE.match(key)
        if not match:
            continue
        idx = int(match.group(1))
        field = match.group(2)
        grouped.setdefault(idx, {})[field] = value
    return [grouped[idx] for idx in sorted(grouped)]


def _rail_build_site_for_ack(result: dict) -> dict | None:
    """Confirm one new rail site through the 4.07 partial field merge."""
    if result["needs_resync"] or result["skipped"] or not result["field_sync_required"]:
        return None

    creation = None
    for outcome in result["applied"]:
        command = outcome["command"]
        if command == "create":
            if (
                creation is not None
                or outcome["status"] != "created"
                or not _RAIL_BUILD_SITE_RE.fullmatch(outcome["type_name"])
                or outcome.get("temporary_id")
                or outcome.get("unlocked_zones")
            ):
                return None
            creation = outcome
        elif outcome.get("field_sync_required"):
            return None
        elif command in {"apply_item_from_barn", "apply_item", "apply", "buy_all_materials"}:
            if outcome["status"] not in {"material_applied", "upgraded"}:
                return None
        elif command not in {"save_settings", "update_in_friends_top"}:
            return None

    city = result["city"]
    if creation is None or creation["room_id"] != city["room_id"]:
        return None
    if not creation["object_id"].isdigit():
        return None
    for obj in city["objects"]:
        if obj["object_id"] == creation["object_id"]:
            if (
                obj["type_name"] == creation["type_name"]
                and obj["x"] == creation["x"]
                and obj["y"] == creation["y"]
            ):
                return obj
            break
    return None


_CONFIG_SERVER_VALUE = re.compile(
    r'"(?:[^"\r\n]*(?:socialquantum\.com/city_server_|(?:mb\.)?static\.socialquantum\.ru/mobile_assets)[^"\r\n]*)"'
)


def static_fixture(relative: str) -> tuple[bytes, str] | None:
    """Return a parseable placeholder for the first static object batch.

    The archived APK carries Lua and UI resources in its base APK, while the
    production server normally supplies this small mutable object set.  These
    fixtures let the client finish the transport handshake; individual files
    can later be replaced with recovered 4.07 payloads without changing the
    gateway routing.
    """
    name = relative.replace("\\", "/").lower()
    if name.endswith(".zip"):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("main.lua", "-- local static fixture\n")
        return stream.getvalue(), "application/zip"
    if name.endswith(".plist"):
        return (
            b'<?xml version="1.0" encoding="UTF-8"?><plist version="1.0"><dict/></plist>',
            "application/xml; charset=utf-8",
        )
    if name.endswith(".strings"):
        return b"/* local static fixture */\n", "text/plain; charset=utf-8"
    if name.endswith((".yml", ".yaml")):
        return b"{}\n", "text/yaml; charset=utf-8"
    if name.endswith((".dat", ".bin")):
        return b"\0", "application/octet-stream"
    return None


def localize_server_config(data: bytes, endpoint: str) -> bytes:
    """Rewrite a bundled YAML config for the local compatibility gateway."""
    text = data.decode("utf-8")
    text = _CONFIG_SERVER_VALUE.sub(f'"{endpoint}"', text)
    marker = re.compile(r'^(city\.common\.prod:(?:[ \t]+&[^\r\n]+)?[ \t]*)$', re.MULTILINE)
    if marker.search(text):
        text = marker.sub(
            lambda match: (
                f'{match.group(1)}\n'
                '  social: "SQS.Prod"\n'
                '  servers:\n'
                f'   - "{endpoint}"'
            ),
            text,
            count=1,
        )
    return text.encode("utf-8")


def sqa1_to_zip(data: bytes) -> bytes:
    """Convert a Social Quantum `SQA\\x01` archive into a standard PKZIP for 4.07."""
    if len(data) < 16 or data[:4] != b"SQA\x01":
        return data
    _magic, _payload_end, toc_size, _unk0 = struct.unpack_from("<4sIII", data, 0)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        pos = 16
        toc_end = min(len(data), 16 + toc_size)
        while pos + 16 <= toc_end:
            rec_sz, flags, off, csz, _osz = struct.unpack_from("<HHIII", data, pos)
            if rec_sz < 16 or pos + rec_sz > toc_end:
                break
            name = data[pos + 16 : pos + rec_sz].split(b"\x00", 1)[0].decode("utf-8", "replace")
            raw = data[off : off + csz]
            if flags == 1:
                raw = zlib.decompress(raw)
            zf.writestr(name, raw)
            pos += rec_sz
    return out.getvalue()


class GatewayHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 30.0
    authority: LocalAuthority
    bound_profile: str | None = None
    request_log_path: Path
    static_root: Path | None
    revision_payload: bytes
    server_config_payload: bytes | None
    default_city_template: bytes | None = None
    cdn_upstream: str | None = None
    cdn_cache_dir: Path | None = None
    cdn_negative_cache: set[str] = set()
    cdn_lock = threading.Lock()
    static_audit_path: Path | None = None
    static_dump_dir: Path | None = None
    log_lock = threading.Lock()
    gzip_cache: dict[str, bytes] = {}
    gzip_lock = threading.Lock()

    def log_message(self, _format: str, *_args: object) -> None:
        return

    def do_GET(self) -> None:
        self._handle_request("GET")

    def do_POST(self) -> None:
        self._handle_request("POST")

    def _handle_request(self, method: str) -> None:
        parsed = urlparse(self.path)
        raw_path = decode_request_path(parsed.path)
        path = raw_path
        for prefix in ("/city_server_local", "/mobile_assets"):
            if path == prefix:
                path = "/"
            elif path.startswith(prefix + "/"):
                path = path[len(prefix) :]
        query = {key: values[-1] for key, values in parse_qs(parsed.query, keep_blank_values=True).items()}
        body = self._read_body() if method == "POST" else ""
        if body and not body.lstrip().startswith("{"):
            for key, values in parse_qs(body, keep_blank_values=True).items():
                if values and key not in query:
                    query[key] = values[-1]
        self._write_request_log(method, raw_path, query, body)
        try:
            if path == "/health":
                self._write_json(200, {"ok": True, "service": "megapolis-apk-gateway"})
                return
            if path == "/v1/command":
                if self.bound_profile is not None:
                    self._write_json(403, {"ok": False, "error": {"code": "legacy_client_only"}})
                    return
                self._handle_json_command(body)
                return
            if self._serve_static(path):
                return
            if path in {"/authorize_login", "/find_user_id", "/get_user_id", "/get_user_id_by_device_uid"}:
                profile_id = self._resolve_profile_id(query)
                city = self.authority.ensure_profile(profile_id)
                self._write_xml(200, login_to_xml(profile_id, city["profile"]["logical_time"]))
                return
            if path in {"/country", "/get_user_stat", "/get_info"}:
                # 4.07 sends `room_id=<current>&change_room=1&view_room_id=<target>`
                # on room switches (`change_room=1` is a boolean flag, NOT the target room ID),
                # and `room_id=0` (without `view_room_id`) on cold boot.
                raw_room = ""
                for room_key in ("view_room_id", "room_id"):
                    candidate = str(
                        query.get(room_key) if query.get(room_key) is not None else ""
                    ).strip()
                    if candidate and candidate.lstrip("-").isdigit():
                        raw_room = candidate
                        break
                req_room_id = int(raw_room) if raw_room else None
                raw_target_uid = str(query.get("user_id") or query.get("friend_id") or "").strip()
                if raw_target_uid in SOLO_NPC_BY_USER_ID:
                    npc_city = self.authority.get_npc_visit_city(
                        raw_target_uid, room_id=req_room_id or 0
                    )
                    if npc_city is not None:
                        self._write_xml(
                            200,
                            city_to_xml(
                                npc_city,
                                self.default_city_template,
                                type_id_resolver=self.authority.type_id_for,
                                fill_contract_checker=self.authority.uses_fill_contract_attrs,
                            ),
                        )
                        return
                profile_id = self._resolve_profile_id(query)
                if path == "/get_user_stat":
                    city = self.authority.open_legacy_session(profile_id, room_id=req_room_id)
                else:
                    city = self.authority.ensure_profile(profile_id, room_id=req_room_id)
                self._write_xml(
                    200,
                    city_to_xml(
                        city,
                        self.default_city_template,
                        type_id_resolver=self.authority.type_id_for,
                        fill_contract_checker=self.authority.uses_fill_contract_attrs,
                    ),
                )
                return
            if path in {"/sync_friends", "/friends", "/get_friends"}:
                profile_id = self._resolve_profile_id(query)
                city = self.authority.ensure_profile(profile_id)
                self._write_xml(
                    200,
                    social_friends_xml(
                        profile_id, city["profile"]["logical_time"], city.get("friends") or []
                    ),
                )
                return
            if path in {"/check_and_perform", "/verify_purchase", "/mobile_payments", "/process"}:
                profile_id = self._resolve_profile_id(query)
                raw_room = str(query.get("room_id") or "").strip()
                req_room_id = int(raw_room) if raw_room.lstrip("-").isdigit() else None
                commands = parse_cached_commands(query)
                if path == "/process" and str(query.get("command") or "").strip():
                    commands.append({k: v for k, v in query.items() if not k.startswith("cached[")})
                if not commands and path in {"/verify_purchase", "/mobile_payments"}:
                    commands = [{"command": "verify_purchase", **query}]
                if not commands and path == "/process":
                    city = self.authority.ensure_profile(profile_id)
                    self._write_xml(
                        200,
                        city_to_xml(
                            city,
                            self.default_city_template,
                            type_id_resolver=self.authority.type_id_for,
                            fill_contract_checker=self.authority.uses_fill_contract_attrs,
                        ),
                    )
                    return
                result = self.authority.apply_gateway_legacy_batch(
                    profile_id, commands, room_id=req_room_id
                )
                rail_build_site = _rail_build_site_for_ack(result) if path == "/check_and_perform" else None
                self._write_xml(
                    200,
                    command_ack_to_xml(
                        profile_id,
                        result["server_time"],
                        city=result["city"],
                        template_xml=self.default_city_template,
                        include_field=bool(result["needs_resync"] or result.get("field_sync_required")),
                        partial_field_object=rail_build_site,
                        include_barn=bool(result.get("barn_sync_required")),
                        include_gifts=bool(result.get("gifts_sync_required")),
                        include_military_orders=bool(result.get("military_orders_sync_required")),
                        include_shipping_resources=bool(result.get("shipping_resources_sync_required")),
                        type_id_resolver=self.authority.type_id_for,
                        fill_contract_checker=self.authority.uses_fill_contract_attrs,
                        payments=result.get("payments") or None,
                    ),
                )
                return
            if path == "/set_android_push_token":
                self._write_xml(200, "<?xml version='1.0' encoding='UTF-8'?><response/>")
                return
            self._write_xml(404, error_to_xml("unknown_endpoint", "endpoint is not implemented", raw_path))
        except ServiceError as exc:
            self._write_xml(400, error_to_xml(exc.code, exc.message, raw_path))
        except Exception as exc:
            self._write_xml(500, error_to_xml("gateway_error", str(exc), raw_path))

    def _serve_static(self, path: str) -> bool:
        """Serve the revision/config handshake and bundled assets.

        The original client selects a static server before it contacts the XML
        game endpoint.  Keeping this path in the gateway makes every request
        observable while allowing the APK to use files that are already in its
        extracted 4.07 asset tree.  Unknown static objects deliberately fall
        through to the structured XML error below.
        """
        normalized = path or "/"
        lowered = normalized.lower()
        if lowered in {"/revision.txt", "/revision.xml", "/revisions.xml", "/revisions2.xml"}:
            self._write_bytes(200, self.revision_payload, "application/xml; charset=utf-8")
            return True
        if lowered in {"/apps_ios.yml", "/def_apps_ios.yml", "/config/apps_ios.yml"}:
            if self.server_config_payload is None:
                return False
            self._write_bytes(200, self.server_config_payload, "text/yaml; charset=utf-8")
            return True
        if self.static_root is None:
            return False
        relative = normalized.lstrip("/")
        # Static URLs sometimes include the mobile_assets directory twice.
        if relative.lower().startswith("mobile_assets/"):
            relative = relative[len("mobile_assets/") :]
        if relative.lower().startswith("assets/"):
            relative = relative[len("assets/") :]
        # Prefer 4.07-adapted static assets when generated alongside raw rev-83782 files.
        adapted_override: str | None = None
        if relative.lower() == "city_items_2.bin":
            adapted_override = "city_items_2_407.bin"
        elif relative.lower() == "city_hierarchy.yml":
            adapted_override = _ADAPTED_CITY_HIERARCHY
        elif relative.lower() == "city_options.yml":
            adapted_override = "city_options_407.yml"
        elif relative.lower() == "city_quests.yml":
            adapted_override = "city_quests_407.yml"
        elif relative.lower() == "city_earth.dat":
            adapted_override = "city_earth_407.dat"
        elif relative.lower() in {"icity/textures_2.plist", "textures_2.plist"}:
            adapted_override = "iCity/textures_2_png.plist"
        source_tag = "static_root"
        if adapted_override is not None and (self.static_root / adapted_override).is_file():
            candidate = (self.static_root / adapted_override).resolve()
            source_tag = "static_root_407_adapted"
        else:
            candidate = (self.static_root / relative).resolve()
        root = self.static_root.resolve()
        try:
            candidate.relative_to(root)
        except ValueError:
            return False
        if not candidate.is_file():
            cached_payload = self._serve_cdn_cached(relative)
            if cached_payload is not None:
                payload, content_type, source = cached_payload
                self._record_static_payload(relative, payload, source)
                self._write_bytes(200, payload, content_type)
                return True
            if relative.lower().startswith("icity/"):
                return False
            fixture = static_fixture(relative)
            if fixture is None:
                return False
            self._record_static_payload(relative, fixture[0], "generated_fixture")
            self._write_bytes(200, fixture[0], fixture[1])
            return True
        content_type = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
        payload = candidate.read_bytes()
        self._record_static_payload(relative, payload, source_tag)
        self._write_bytes(200, payload, content_type)
        return True

    def _serve_cdn_cached(self, relative: str) -> tuple[bytes, str, str] | None:
        rel_posix = relative.replace("\\", "/").lstrip("/")
        if not rel_posix.lower().startswith("icity/"):
            return None
        content_type = mimetypes.guess_type(rel_posix)[0] or "application/octet-stream"
        if self.cdn_cache_dir is not None:
            cache_root = self.cdn_cache_dir.resolve()
            cache_file = (cache_root / rel_posix).resolve()
            try:
                cache_file.relative_to(cache_root)
            except ValueError:
                return None
            if cache_file.is_file():
                return cache_file.read_bytes(), content_type, "cdn_disk_cache"
        else:
            cache_file = None
        if not self.cdn_upstream:
            return None
        with self.cdn_lock:
            if rel_posix in self.cdn_negative_cache:
                return None
        url = self.cdn_upstream.rstrip("/") + "/" + quote(rel_posix, safe="/@")
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "Mozilla/5.0", "Accept-Encoding": "gzip"},
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw = resp.read()
                if (resp.headers.get("Content-Encoding") or "").lower() == "gzip" or raw[:2] == b"\x1f\x8b":
                    raw = gzip.decompress(raw)
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError):
            with self.cdn_lock:
                self.cdn_negative_cache.add(rel_posix)
            return None
        # 4.07 UI bundles (*.zip) are opened via sqc_zip_bundle (PKZIP only), whereas
        # 3D models (*.nqm) upload GPU textures via sqc_archive which ONLY accepts native SQA\x01,
        # and *.sqf animations use raw sqf::decoder payloads.
        if raw[:4] == b"SQA\x01" and rel_posix.lower().endswith(".zip"):
            raw = sqa1_to_zip(raw)
        if cache_file is not None:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            tmp_file = cache_file.with_suffix(cache_file.suffix + f".{threading.get_ident()}.tmp")
            tmp_file.write_bytes(raw)
            tmp_file.replace(cache_file)
        return raw, content_type, "cdn_upstream_cached"

    def _record_static_payload(self, relative: str, payload: bytes, source: str) -> None:
        """Record the exact bytes sent for a static object when auditing is enabled.

        The old client reports parser failures without exposing the input bytes.
        This optional audit keeps the transport evidence separate from the APK
        and makes it possible to prove whether a run used a real payload or a
        generated placeholder.
        """
        audit_path = self.static_audit_path
        dump_dir = self.static_dump_dir
        if audit_path is None and dump_dir is None:
            return

        digest = hashlib.sha256(payload).hexdigest()
        record = {
            "timestamp": utc_timestamp(),
            "path": relative.replace("\\", "/"),
            "source": source,
            "size": len(payload),
            "sha256": digest,
            "prefix_hex": payload[:64].hex(" "),
        }
        if audit_path is not None:
            audit_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_lock:
                with audit_path.open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps(record, ensure_ascii=False) + "\n")
        if dump_dir is not None:
            dump_dir.mkdir(parents=True, exist_ok=True)
            safe_name = relative.replace("\\", "/").replace("/", "__")
            dump_path = dump_dir / f"{safe_name}.{digest[:16]}.bin"
            if not dump_path.exists():
                dump_path.write_bytes(payload)

    def _handle_json_command(self, body: str) -> None:
        try:
            payload = json.loads(body or "{}")
        except json.JSONDecodeError:
            self._write_json(400, {"ok": False, "error": {"code": "invalid_json"}})
            return
        response = self.authority.handle_command(payload)
        self._write_json(200 if response.get("ok") else 400, response)

    def _resolve_profile_id(self, query: dict[str, str]) -> str:
        raw_id = (
            query.get("profile_id")
            or query.get("user_id")
            or query.get("sqs_user_id")
            or query.get("uid")
            or query.get("device_id")
            or query.get("social_id[UD]")
            or query.get("social_id[GS]")
            or "guest"
        )
        profile_id = raw_id if raw_id.startswith("apk_") else f"apk_{raw_id}"
        normalized = "".join(ch if ch.isalnum() or ch in "_-" else "_" for ch in profile_id)[:64]
        if self.bound_profile is not None and profile_id != self.bound_profile:
            raise ServiceError("wrong_profile", "This session is bound to another city")
        return normalized

    def _ensure_profile(self, query: dict[str, str]) -> str:
        profile_id = self._resolve_profile_id(query)
        self.authority.ensure_profile(profile_id)
        return profile_id

    def _read_body(self) -> str:
        length = int(self.headers.get("Content-Length", "0"))
        return self.rfile.read(length).decode("utf-8", errors="replace") if length else ""

    def _write_request_log(self, method: str, path: str, query: dict[str, str], body: str) -> None:
        record = {
            "timestamp": utc_timestamp(),
            "method": method,
            "path": path,
            "query": query,
            "body": body,
            "user_agent": self.headers.get("User-Agent", ""),
            "range": self.headers.get("Range", ""),
            "accept_encoding": self.headers.get("Accept-Encoding", ""),
        }
        self.request_log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_lock:
            with self.request_log_path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(record, ensure_ascii=False) + "\n")

    def _write_json(self, status: int, payload: dict) -> None:
        encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._write_bytes(status, encoded, "application/json; charset=utf-8")

    def _write_xml(self, status: int, payload: str) -> None:
        self._write_bytes(status, payload.encode("utf-8"), "application/xml; charset=utf-8")

    def _write_bytes(self, status: int, encoded: bytes, content_type: str) -> None:
        total = len(encoded)
        range_header = self.headers.get("Range") if status == 200 else None
        accept_encoding = (self.headers.get("Accept-Encoding") or "").lower()
        body = encoded
        content_encoding: str | None = None
        extra_headers: list[tuple[str, str]] = [("Accept-Ranges", "bytes")]

        if range_header and range_header.startswith("bytes="):
            spec = range_header[6:].split(",", 1)[0].strip()
            start_str, _, end_str = spec.partition("-")
            try:
                if start_str == "":
                    suffix = int(end_str)
                    start = max(0, total - suffix)
                    end = total - 1
                else:
                    start = int(start_str)
                    end = int(end_str) if end_str else total - 1
            except ValueError:
                start, end = total, total
            if start < 0 or start >= total or end < start:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{total}")
                self.send_header("Content-Length", "0")
                self.send_header("Connection", "close")
                self.end_headers()
                return
            end = min(end, total - 1)
            body = encoded[start : end + 1]
            status = 206
            extra_headers.append(("Content-Range", f"bytes {start}-{end}/{total}"))
        elif (
            status == 200
            and "gzip" in accept_encoding
            and total >= 1024
            and not any(tok in content_type for tok in ("zip", "png", "jpeg", "jpg", "mpeg", "mp3", "ogg"))
        ):
            key = hashlib.sha256(encoded).hexdigest()
            with self.gzip_lock:
                cached = self.gzip_cache.get(key)
            if cached is None:
                cached = gzip.compress(encoded, compresslevel=4)
                with self.gzip_lock:
                    if len(self.gzip_cache) >= 64:
                        self.gzip_cache.pop(next(iter(self.gzip_cache)))
                    self.gzip_cache[key] = cached
            body = cached
            content_encoding = "gzip"

        self.send_response(status)
        self.send_header("Content-Type", content_type)
        if content_encoding:
            self.send_header("Content-Encoding", content_encoding)
        for name, value in extra_headers:
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        # HTTP/1.1 Keep-Alive avoids host-side FIN/close racing ahead of
        # in-flight bytes across Windows `adb reverse` (which lacks TCP
        # half-close and otherwise triggers curl error 18 on multi-MB assets).
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        chunk_size = 65536
        view = memoryview(body)
        sent = 0
        try:
            for offset in range(0, len(view), chunk_size):
                chunk = view[offset : offset + chunk_size]
                self.wfile.write(chunk)
                sent += len(chunk)
            self.wfile.flush()
        except OSError as exc:
            print(f"[gateway] write error on {self.path} status={status} sent={sent}/{len(body)}: {exc}", flush=True)
            return
        if len(body) >= 262144:
            print(f"[gateway] sent {self.path} status={status} ce={content_encoding} bytes={sent}/{len(body)} range={range_header!r}", flush=True)


@contextmanager
def gateway_lease(db: Path):
    """One Windows gateway per resolved save, independent of its TCP port."""
    if os.name != "nt":
        yield
        return
    import ctypes

    identity = os.path.normcase(str(db.resolve())).encode("utf-8")
    name = "Local\\Megapolis407-" + hashlib.sha256(identity).hexdigest()
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    kernel.CreateMutexW.restype = ctypes.c_void_p
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    # The handle's lifetime is the lease. Windows also releases it if we crash.
    ctypes.set_last_error(0)
    handle = kernel.CreateMutexW(None, 0, name)
    status = ctypes.get_last_error()
    if not handle:
        raise ctypes.WinError(status)
    try:
        if status == 183:  # ERROR_ALREADY_EXISTS
            raise RuntimeError("This city is already open in another gateway. Close that game first.")
        yield
    finally:
        kernel.CloseHandle(handle)


def main(argv: list[str] | None = None, *, prepare_existing: Callable[[Path], str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Megapolis APK compatibility gateway")
    parser.add_argument("--db", default="data/megapolis.db")
    parser.add_argument("--profiles", default="data/profiles")
    parser.add_argument("--catalog", default="content/catalog.json")
    parser.add_argument(
        "--legacy-catalog",
        type=Path,
        default=None,
        help="optional extracted 4.07 city_items catalog JSON (defaults to data/city_items_407_catalog.json if present)",
    )
    parser.add_argument("--log", default="data/legacy-requests.jsonl")
    parser.add_argument(
        "--local-assets", action="store_true",
        help="use the local 4.07 static root, catalog and offline CDN cache",
    )
    parser.add_argument(
        "--static-root",
        type=Path,
        default=None,
        help="directory containing extracted APK assets; defaults to analysis/decompiled/4.07b/resources/assets",
    )
    parser.add_argument(
        "--revision",
        help="override the release revision from content/static_revision.txt for this process",
    )
    parser.add_argument(
        "--server-config",
        type=Path,
        default=None,
        help="optional YAML config response; defaults to extracted def_apps_ios.yml under --static-root",
    )
    parser.add_argument(
        "--config-endpoint",
        default="127.0.0.1:8765/city_server_local",
        help="server value used when localizing the YAML config response",
    )
    parser.add_argument(
        "--static-audit-log",
        type=Path,
        default=None,
        help="optional JSONL log of exact static payload sizes, hashes and prefixes",
    )
    parser.add_argument(
        "--static-dump-dir",
        type=Path,
        default=None,
        help="optional directory receiving one content-addressed copy of each static payload",
    )
    parser.add_argument(
        "--cdn-upstream",
        default=None,
        help="optional write-through CDN base URL for on-demand /iCity/* assets (e.g. https://cdn-city-int-2.socialquantum.com)",
    )
    parser.add_argument(
        "--cdn-cache-dir",
        type=Path,
        default=None,
        help="optional persistent local disk cache for fetched /iCity/* assets",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    try:
        config = load_static_config(revision=args.revision)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    args.revision = config.revision
    if args.local_assets:
        args.static_root = args.static_root or config.root
        args.server_config = args.server_config or args.static_root / "def_apps_ios.yml"
        args.legacy_catalog = args.legacy_catalog or config.catalog
        args.cdn_cache_dir = args.cdn_cache_dir or config.cdn_cache
        for directory in (args.static_root, args.cdn_cache_dir):
            if not directory.is_dir():
                parser.error(f"required local asset directory missing: {directory}")
        for path in (args.server_config, args.legacy_catalog):
            if not path.is_file():
                parser.error(f"required local asset file missing: {path}")
    elif args.legacy_catalog is None:
        # Standalone probes historically look for an optional catalog under cwd.
        candidate = Path("data") / config.catalog.name
        if candidate.is_file():
            args.legacy_catalog = candidate
    db = Path(args.db).resolve()
    with gateway_lease(db):
        bound_profile = prepare_existing(db) if prepare_existing is not None else None
        if prepare_existing is not None and not bound_profile:
            raise ValueError("No existing profile selected")
        _serve(args, bound_profile)


def _serve(args: argparse.Namespace, bound_profile: str | None) -> None:
    static_root = args.static_root
    if static_root is None:
        static_root = Path(__file__).resolve().parents[4] / "analysis" / "decompiled" / "4.07b" / "resources" / "assets"
    static_root = static_root.resolve() if static_root.exists() else None
    server_config_path = args.server_config
    if server_config_path is None and static_root is not None:
        server_config_path = static_root / "def_apps_ios.yml"
    server_config_payload = None
    if server_config_path and server_config_path.is_file():
        server_config_payload = localize_server_config(server_config_path.read_bytes(), args.config_endpoint)
    revision_payload = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<revision_info revision="{args.revision}">'
        '<update_info_city min_build="0" max_build="999999" update_url="">'
        '<android min_build="0" max_build="999999" update_url=""/>'
        '</update_info_city>'
        f'<revision>{args.revision}</revision><min_revision>0</min_revision>'
        '<objects/><bundles/>'
        '<localizations>'
        '<language code="zh" text="yes" art="yes"/>'
        '<language code="en" text="yes" art="yes"/>'
        '<language code="ru" text="yes" art="yes"/>'
        '<language code="de" text="yes" art="yes"/>'
        '<language code="fr" text="yes" art="yes"/>'
        '<language code="es" text="yes" art="yes"/>'
        '<language code="pt" text="yes" art="yes"/>'
        '<language code="it" text="yes" art="yes"/>'
        '<language code="jp" text="yes" art="yes"/>'
        '<language code="ko" text="yes" art="yes"/>'
        '<language code="tr" text="yes" art="yes"/>'
        '</localizations>'
        '</revision_info>'
    ).encode("utf-8")
    default_city_template = None
    if static_root is not None and (static_root / "default_city.xml").is_file():
        default_city_template = (static_root / "default_city.xml").read_bytes()
    else:
        bundled_default_city = Path(__file__).resolve().parents[4] / "analysis" / "decompiled" / "4.07b" / "resources" / "assets" / "default_city.xml"
        if bundled_default_city.is_file():
            default_city_template = bundled_default_city.read_bytes()

    city_options_path = (static_root / "city_options.yml") if static_root is not None else None
    city_quests_path = None
    city_hierarchy_path = None
    if static_root is not None:
        city_hierarchy_path = next(
            (
                static_root / name
                for name in (_ADAPTED_CITY_HIERARCHY, "city_hierarchy.yml")
                if (static_root / name).is_file()
            ),
            None,
        )
        for cand in ("city_quests_407.yml", "city_quests.yml"):
            if (static_root / cand).is_file():
                city_quests_path = static_root / cand
                break
    authority = LocalAuthority(
        args.db,
        args.profiles,
        args.catalog,
        default_city_template=default_city_template,
        legacy_catalog_path=args.legacy_catalog,
        city_options_path=city_options_path,
        city_quests_path=city_quests_path,
        city_hierarchy_path=city_hierarchy_path,
        existing_profile=bound_profile,
    )

    handler = type(
        "ConfiguredGatewayHandler",
        (GatewayHandler,),
        {
            "authority": authority,
            "bound_profile": bound_profile,
            "request_log_path": Path(args.log),
            "static_root": static_root,
            "revision_payload": revision_payload,
            "server_config_payload": server_config_payload,
            "default_city_template": default_city_template,
            "cdn_upstream": args.cdn_upstream,
            "cdn_cache_dir": args.cdn_cache_dir.resolve() if args.cdn_cache_dir else None,
            "cdn_negative_cache": set(),
            "static_audit_path": args.static_audit_log,
            "static_dump_dir": args.static_dump_dir,
        },
    )
    class GatewayHTTPServer(ThreadingHTTPServer):
        request_queue_size = 64
        # Wait for dispatched commands to finish before closing the repository.
        daemon_threads = bound_profile is None

    server = GatewayHTTPServer((args.host, args.port), handler)
    print(f"Megapolis APK gateway listening on http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        authority.close()


if __name__ == "__main__":
    main()
