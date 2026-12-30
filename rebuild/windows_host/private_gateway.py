"""One leased gateway and one selected database for the lifetime of a Windows guest."""

from contextlib import contextmanager
import http.client
import json
from pathlib import Path
import subprocess
import sys
from threading import Thread, Lock
from time import monotonic, sleep

from asset_cache import STATIC_REVISION
from elf407 import SERVICE, DATA, check, load_json
from play import prepare, target

STATIC = DATA / "rev83782-test-static-root"


def child(mode):
    sys.path.insert(0, str(SERVICE / "src"))
    from megapolis_local_service import gateway

    path = Path.cwd()
    db = target(path, mode)
    persistent = mode != "preview"
    check(path.is_relative_to((DATA / "scratch-winhost").resolve()), "invalid private gateway directory")

    stats = {"responses": 0, "errors": 0}
    lock = Lock()

    class BoundHandler(gateway.GatewayHandler):
        timeout = 6
        disable_nagle_algorithm = True
        wbufsize = 65536

        def _write_bytes(self, status, encoded, content_type):
            if persistent and self.path.split("?", 1)[0].endswith(
                (
                    "/check_and_perform",
                    "/get_user_stat",
                    "/process",
                    "/get_user_id",
                    "/verify_purchase",
                    "/mobile_payments",
                )
            ):
                with lock:
                    stats["responses"] += 1
                    if status != 200:
                        stats["errors"] += 1
            return super()._write_bytes(status, encoded, content_type)

    gateway.GatewayHandler = BoundHandler

    class PrivateServer(gateway.ThreadingHTTPServer):
        def server_activate(self):
            self.request_queue_size = 128
            super().server_activate()

        def _receipt(self):
            handler = self.RequestHandlerClass
            row = handler.authority.repo.require_profile(handler.bound_profile)
            return {k: row[k] for k in ("session_epoch", "state_version", "active_room_id", "level")}

        def server_close(self):
            super().server_close()
            if persistent and hasattr(self, "before"):
                result = dict(before=self.before, after=self._receipt(), **stats)
                (path / "save.json").write_text(json.dumps(result, indent=2), encoding="utf8")

        def serve_forever(self, poll_interval=0.05):
            host, port = self.server_address
            handler = self.RequestHandlerClass
            check(
                host == "127.0.0.1" and port != 8765 and not handler.cdn_upstream, "private gateway binding"
            )
            check(handler.authority.db_path.resolve() == db and not db.is_symlink(), "private DB selection")
            thread = Thread(target=super().serve_forever, args=(poll_interval,), daemon=True)
            thread.start()
            try:
                status = dict(host=host, port=port, db=str(db), upstream=None, mode=mode)
                if persistent:
                    self.before = self._receipt()
                    status["player"] = handler.bound_profile
                tmp = path / "ready.tmp"
                tmp.write_text(json.dumps(status), encoding="utf8")
                tmp.replace(path / "ready.json")
                sys.stdin.buffer.read(1)
            finally:
                self.shutdown()
                thread.join()

    # Limit the lifecycle hook to the child process. No reuse of the default port.
    gateway.ThreadingHTTPServer = PrivateServer
    sys.argv = [
        "gateway",
        "--host",
        "127.0.0.1",
        "--port",
        "0",
        "--db",
        str(db),
        "--profiles",
        str(path / "profiles"),
        "--catalog",
        str(SERVICE / "content/catalog.json"),
        "--log",
        str(path / "requests.jsonl"),
        "--static-root",
        str(STATIC),
        "--server-config",
        str(STATIC / "def_apps_ios.yml"),
        "--config-endpoint",
        "127.0.0.1:8765/city_server_local",
        "--revision",
        str(STATIC_REVISION),
        "--legacy-catalog",
        str(DATA / "city_items_407_catalog.json"),
        "--cdn-cache-dir",
        str(DATA / "cdn_rev83782_asset_cache"),
    ]
    gateway.main(prepare_existing=(lambda actual: prepare(path, mode, actual)) if persistent else None)


@contextmanager
def endpoint(path, mode="preview"):
    ready = path / "ready.json"
    check(not ready.exists(), "stale endpoint")
    log = path / "server.log"
    with log.open("wb") as out:
        p = subprocess.Popen(
            [sys.executable, "-B", "-u", str(Path(__file__).resolve()), mode],
            cwd=path,
            stdin=subprocess.PIPE,
            stdout=out,
            stderr=out,
        )
        try:
            deadline = monotonic() + 60
            while not ready.exists():
                if p.poll() is not None or monotonic() > deadline:
                    raise RuntimeError(f"private gateway failed, see {log}")
                sleep(0.05)
            data = json.loads(ready.read_text(encoding="utf8"))
            check(
                data["host"] == "127.0.0.1"
                and data["port"] != 8765
                and data["mode"] == mode
                and data["db"] == str(target(path, mode)),
                "gateway isolation failed",
            )
            c = http.client.HTTPConnection(data["host"], data["port"], timeout=5)
            try:
                c.request("GET", "/health")
                check(
                    json.loads(c.getresponse().read())["service"] == "megapolis-apk-gateway", "gateway health"
                )
            finally:
                c.close()
            yield data
            check(p.poll() is None, "gateway exited prematurely")
        finally:
            p.stdin.close()
            try:
                rc = p.wait(timeout=20 if mode == "preview" else None)
            except subprocess.TimeoutExpired:
                p.terminate()
                p.wait(timeout=5)
                raise
            if rc != 0:
                errors = log.read_text(encoding="utf8", errors="replace").splitlines()
                raise RuntimeError(f"Gateway exited with code {rc}: {errors[-1] if errors else log}")
    if mode != "preview":
        proof = load_json(path / "save.json")
        check(not proof["errors"], f"Gateway rejected a game request. See {path/'server.log'}")
        print("Gateway closed:", proof["after"], flush=True)


if __name__ == "__main__":
    child(sys.argv[1])
