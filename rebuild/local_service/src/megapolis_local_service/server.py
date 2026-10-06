from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

from .domain import LocalAuthority, ServiceError


class ApiHandler(BaseHTTPRequestHandler):
    authority: LocalAuthority

    def log_message(self, _format: str, *_args: object) -> None:
        return

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        try:
            if path == "/health":
                self._write_json(200, {"ok": True, "service": "megapolis-local-service"})
                return
            if path == "/v1/profiles":
                self._write_json(200, {"ok": True, "profiles": self.authority.list_profiles()})
                return
            prefix = "/v1/profiles/"
            if path.startswith(prefix) and path.endswith("/city"):
                profile_id = unquote(path[len(prefix) : -len("/city")])
                self._write_json(200, {"ok": True, "city": self.authority.get_city(profile_id)})
                return
            self._write_json(404, {"ok": False, "error": {"code": "not_found"}})
        except ServiceError as exc:
            self._write_json(400, {"ok": False, "error": {"code": exc.code, "message": exc.message}})

    def do_POST(self) -> None:
        path = urlparse(self.path).path.rstrip("/") or "/"
        if path != "/v1/command":
            self._write_json(404, {"ok": False, "error": {"code": "not_found"}})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length))
            response = self.authority.handle_command(body)
            self._write_json(200 if response.get("ok") else 400, response)
        except (ValueError, json.JSONDecodeError):
            self._write_json(400, {"ok": False, "error": {"code": "invalid_json"}})

    def _write_json(self, status: int, payload: dict) -> None:
        encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)


def main() -> None:
    parser = argparse.ArgumentParser(description="Megapolis local authority service")
    parser.add_argument("--db", default="data/megapolis.db")
    parser.add_argument("--profiles", default="data/profiles")
    parser.add_argument("--catalog", default="content/catalog.json")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()

    authority = LocalAuthority(
        db_path=Path(args.db), profiles_root=Path(args.profiles), catalog_path=Path(args.catalog)
    )
    handler = type("ConfiguredApiHandler", (ApiHandler,), {"authority": authority})
    server = ThreadingHTTPServer((args.host, args.port), handler)
    print(f"Megapolis local service listening on http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        authority.close()


if __name__ == "__main__":
    main()
