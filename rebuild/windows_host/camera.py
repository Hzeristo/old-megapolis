"""Startup viewpoints: always use the original TA protocol through python tools ui."""

import json
from pathlib import Path
import subprocess
import sys
from threading import Event, Thread
from time import monotonic

from elf407 import ROOT

# Coordinates have been measured on the Room 0 snapshot. Keep approximately
# the same horizontal field of view when the 4.07 presentation scale changes.
VIEWS = {
    "river": (9, 62, 0.19),
    "west": (2, 67, 0.18),
    "cbd": (32, 58, 0.163),
    "deco": (34, 34, 0.25),
    "overview": (20, 59, 0.111),
}


def tool(run_name, *args):
    p = subprocess.run(
        [sys.executable, "-B", str(ROOT / "tools"), "ui", "--winhost", run_name, *args],
        cwd=ROOT,
        capture_output=True,
        timeout=100,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if p.returncode:
        raise RuntimeError(p.stderr.decode("utf-8", "replace")[:300])
    return json.loads(p.stdout)


class InitialView:
    def __init__(self, args, folder: Path, pid: int):
        self.args = args
        self.folder = folder
        self.pid = pid
        self.end = Event()
        self.result = {}
        self.worker = Thread(target=self._worker, daemon=True)
        self.worker.start()

    def _worker(self):
        start = monotonic()
        last = "Waiting for the native TA listener"
        control = self.folder / "control.json"
        try:
            while not self.end.wait(1.5):
                if monotonic() - start > 360:
                    raise TimeoutError(last)
                if not control.exists() or json.loads(control.read_text("utf8"))["pid"] != self.pid:
                    continue
                try:
                    response = tool(self.args.name, "ping")
                except (RuntimeError, subprocess.TimeoutExpired) as exc:
                    last = str(exc)
                    continue
                if response.get("message", {}).get("game_ready") is not True:
                    last = "The game did not report game_ready"
                    continue
                self.result["ready_after"] = round(monotonic() - start, 2)
                self.result["ping"] = response
                if self.end.wait(1.5):
                    return
                self.result["goto"] = self._locate(self.args.view)
                self.result["elapsed"] = round(monotonic() - start, 2)
                self._publish()
                self._keys(json.loads(control.read_text(encoding="utf8"))["id"])
                break
        except Exception as exc:
            self.result["error"] = str(exc)
            print("Camera failed:", exc, file=sys.stderr, flush=True)
        finally:
            self.result.setdefault("elapsed", round(monotonic() - start, 2))
            self._publish()

    def _publish(self):
        (self.folder / "camera.json").write_text(json.dumps(self.result, indent=2) + "\n", encoding="utf8")

    def _locate(self, name):
        x, y, z = VIEWS[name]
        z = round(z / self.args.ui_scale, 4)
        response = tool(self.args.name, "goto", str(x), str(y), "--zoom", str(z), "--no-diff")
        print("Camera:", name, "at", x, y, "zoom", z, flush=True)
        return response

    def _keys(self, session):
        request = self.folder / "view-request"
        last = None
        while not self.end.wait(0.15):
            if not request.exists():
                continue
            try:
                token, seq, key = map(int, request.read_text(encoding="ascii").split())
                if token != session or seq == last or not 1 <= key <= len(VIEWS):
                    continue
                last = seq
                name = list(VIEWS)[key - 1]
                self.result["last_key"] = {"name": name, "goto": self._locate(name)}
                self._publish()
            except (ValueError, OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
                if not self.end.is_set():
                    print("View request failed:", exc, file=sys.stderr, flush=True)

    def close(self):
        self.end.set()
        self.worker.join(4)
        return self.result.copy()
