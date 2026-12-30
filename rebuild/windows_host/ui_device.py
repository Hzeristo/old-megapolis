"""Local screenshot and HUD adapter for the existing tools/ui TA commands."""

import ctypes
from contextlib import contextmanager, suppress
import json
from pathlib import Path
import re
import secrets
import shutil
import time


class DesktopDevice:
    def __init__(self, name: str):
        root = Path(__file__).resolve().parents[1] / "local_service/data/scratch-winhost"
        if not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", name):
            raise ValueError("Invalid local session name")
        self.folder = (root / name).resolve()
        if self.folder.parent != root.resolve():
            raise ValueError("Invalid run folder")
        if (self.folder / "report.json").exists():
            raise OSError("This Windows host session has ended")
        info = json.loads((self.folder / "control.json").read_text(encoding="utf8"))
        self.version = int(info.get("version", 1))
        self.key = int(info["id"])
        self.port = int(info["port"])
        self.width, self.height = int(info["width"]), int(info["height"])
        pid = int(info["pid"])
        if (self.key >> 32) != pid or not 1024 <= self.port < 65536 or self.port == 8765:
            raise ValueError("Invalid session descriptor")
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        handle = kernel.OpenProcess(0x1000, 0, pid)
        if not handle:
            raise OSError("Host is no longer running")
        try:
            buf = ctypes.create_unicode_buffer(32768)
            size = ctypes.c_uint32(len(buf))
            ok = kernel.QueryFullProcessImageNameW(ctypes.c_void_p(handle), 0, buf, ctypes.byref(size))
            image = Path(buf.value).resolve()
            if (
                not ok
                or image.name.lower() != "city_host.exe"
                or image.parent.parent != (root / "out/images").resolve()
            ):
                raise OSError("Unrelated PID in session descriptor")
        finally:
            kernel.CloseHandle(ctypes.c_void_p(handle))

    @contextmanager
    def _mailbox(self):
        import msvcrt

        with (self.folder / "control.lock").open("a+b") as f:
            f.seek(0)
            end = time.monotonic() + 45
            while True:
                try:
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() >= end:
                        raise TimeoutError("Windows control mailbox busy")
                    time.sleep(0.02)
            try:
                yield
            finally:
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)

    def _request(self, op, x=0, y=0, dest=None):
        with self._mailbox():
            self._send(op, x, y)
            if dest is not None:
                dest.parent.mkdir(parents=True, exist_ok=True)
                source = self.folder / "capture.png"
                if source != dest.resolve():
                    shutil.copyfile(source, dest)

    def _send(self, op, x, y):
        seq = secrets.randbits(60) + 1
        req = self.folder / "request"
        tmp = self.folder / f"{seq}.tmp"
        tmp.write_text(f"{self.key} {seq} {op} {x} {y}\n", encoding="ascii")
        deadline = time.monotonic() + 45
        while True:
            try:
                tmp.replace(req)
                break
            except PermissionError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.01)
        ack = self.folder / (f"ack-{seq}" if self.version >= 2 else "ack")
        while time.monotonic() < deadline:
            # A renamed file may be visible briefly while Windows still holds
            # the rename handle. Poll the same sequence; never reissue a tap.
            try:
                reply = ack.read_text(encoding="ascii")
            except PermissionError:
                time.sleep(0.01)
                continue
            except FileNotFoundError:
                reply = None
            if reply == f"{self.key} {seq} {op}":
                if self.version >= 2:
                    with suppress(OSError):
                        req.unlink()
                    with suppress(OSError):
                        ack.unlink()
                return
            if (self.folder / "report.json").exists() and not ack.exists():
                raise OSError(f"Windows host ended before completing {op}")
            time.sleep(0.03)
        raise TimeoutError(f"No acknowledgement for {op} from the Windows host")

    def screencap_png(self, dest):
        self._request("shot", dest=dest)

    def tap(self, x, y):
        if not (0 <= x < self.width and 0 <= y < self.height):
            raise ValueError("Tap outside guest framebuffer")
        self._request("tap", x, y)

    def close(self):
        self._request("stop")
