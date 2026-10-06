from __future__ import annotations

import argparse
import io
import json
import mimetypes
import re
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .domain import LocalAuthority, ServiceError
from .legacy_xml import city_to_xml, empty_social_xml, error_to_xml, login_to_xml, utc_timestamp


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


class GatewayHandler(BaseHTTPRequestHandler):
    authority: LocalAuthority
    request_log_path: Path
    static_root: Path | None
    revision_payload: bytes
    server_config_payload: bytes | None
    log_lock = threading.Lock()

    def log_message(self, _format: str, *_args: object) -> None:
        return

    def do_GET(self) -> None:
        self._handle_request("GET")

    def do_POST(self) -> None:
        self._handle_request("POST")

    def _handle_request(self, method: str) -> None:
        parsed = urlparse(self.path)
        raw_path = parsed.path
        path = raw_path
        for prefix in ("/city_server_local", "/mobile_assets"):
            if path == prefix:
                path = "/"
            elif path.startswith(prefix + "/"):
                path = path[len(prefix) :]
        query = {key: values[-1] for key, values in parse_qs(parsed.query).items()}
        body = self._read_body() if method == "POST" else ""
        if body and not body.lstrip().startswith("{"):
            for key, values in parse_qs(body).items():
                if values and key not in query:
                    query[key] = values[-1]
        self._write_request_log(method, raw_path, query, body)
        try:
            if path == "/health":
                self._write_json(200, {"ok": True, "service": "megapolis-apk-gateway"})
                return
            if path == "/v1/command":
                self._handle_json_command(body)
                return
            if self._serve_static(path):
                return
            if path in {"/authorize_login", "/find_user_id", "/get_user_id", "/get_user_id_by_device_uid"}:
                profile_id = self._ensure_profile(query)
                city = self.authority.get_city(profile_id)
                self._write_xml(200, login_to_xml(profile_id, city["profile"]["logical_time"]))
                return
            if path == "/country":
                profile_id = self._ensure_profile(query)
                self._write_xml(200, city_to_xml(self.authority.get_city(profile_id)))
                return
            if path == "/sync_friends":
                profile_id = self._ensure_profile(query)
                city = self.authority.get_city(profile_id)
                self._write_xml(200, empty_social_xml(profile_id, city["profile"]["logical_time"]))
                return
            if path == "/process":
                profile_id = self._ensure_profile(query)
                city = self.authority.get_city(profile_id)
                self._write_xml(200, city_to_xml(city))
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
        candidate = (self.static_root / relative).resolve()
        root = self.static_root.resolve()
        try:
            candidate.relative_to(root)
        except ValueError:
            return False
        if not candidate.is_file():
            fixture = static_fixture(relative)
            if fixture is None:
                return False
            self._write_bytes(200, fixture[0], fixture[1])
            return True
        content_type = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
        self._write_bytes(200, candidate.read_bytes(), content_type)
        return True

    def _handle_json_command(self, body: str) -> None:
        try:
            payload = json.loads(body or "{}")
        except json.JSONDecodeError:
            self._write_json(400, {"ok": False, "error": {"code": "invalid_json"}})
            return
        response = self.authority.handle_command(payload)
        self._write_json(200 if response.get("ok") else 400, response)

    def _ensure_profile(self, query: dict[str, str]) -> str:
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
        profile_id = "".join(ch if ch.isalnum() or ch in "_-" else "_" for ch in profile_id)[:64]
        response = self.authority.handle_command(
            {
                "command_id": f"gateway-profile-{profile_id}",
                "profile_id": profile_id,
                "command": "profile_load",
                "params": {"display_name": profile_id},
            }
        )
        if not response.get("ok"):
            error = response.get("error", {})
            raise ServiceError(error.get("code", "profile_error"), error.get("message", "profile error"))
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
        }
        self.request_log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_lock:
            with self.request_log_path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(record, ensure_ascii=False) + "\n")

    def _write_json(self, status: int, payload: dict) -> None:
        encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def _write_xml(self, status: int, payload: str) -> None:
        self._write_bytes(status, payload.encode("utf-8"), "application/xml; charset=utf-8")

    def _write_bytes(self, status: int, encoded: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(encoded)


def main() -> None:
    parser = argparse.ArgumentParser(description="Megapolis APK compatibility gateway")
    parser.add_argument("--db", default="data/megapolis.db")
    parser.add_argument("--profiles", default="data/profiles")
    parser.add_argument("--catalog", default="content/catalog.json")
    parser.add_argument("--log", default="data/legacy-requests.jsonl")
    parser.add_argument(
        "--static-root",
        type=Path,
        default=None,
        help="directory containing extracted APK assets; defaults to analysis/decompiled/4.07b/resources/assets",
    )
    parser.add_argument(
        "--revision",
        default="108",
        help="revision identifier returned by REVISION.txt/revision.xml",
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
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    authority = LocalAuthority(args.db, args.profiles, args.catalog)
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
        '</revision_info>'
    ).encode("utf-8")
    handler = type(
        "ConfiguredGatewayHandler",
        (GatewayHandler,),
        {
            "authority": authority,
            "request_log_path": Path(args.log),
            "static_root": static_root,
            "revision_payload": revision_payload,
            "server_config_payload": server_config_payload,
        },
    )
    server = ThreadingHTTPServer((args.host, args.port), handler)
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
