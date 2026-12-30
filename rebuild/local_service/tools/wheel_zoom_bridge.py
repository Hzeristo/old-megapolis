from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import socket
import sys
import threading
import time


DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 16885

WH_MOUSE_LL = 14
WM_MOUSEWHEEL = 0x020A
WM_TIMER = 0x0113
WM_QUIT = 0x0012
WHEEL_DELTA = 120.0
SYNCHRONIZE = 0x00100000
WAIT_TIMEOUT = 0x00000102
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = ctypes.c_void_p(-4)


def normalize_cursor_in_rect(x: int, y: int, rect: tuple[int, int, int, int]) -> tuple[float, float] | None:
    """Return normalized (nx, ny) in [0, 1] if (x, y) lies inside (left, top, right, bottom)."""
    left, top, right, bottom = rect
    width = right - left
    height = bottom - top
    if width <= 0 or height <= 0:
        return None
    if x < left or x > right or y < top or y > bottom:
        return None
    nx = max(0.0, min(1.0, (x - left) / width))
    ny = max(0.0, min(1.0, (y - top) / height))
    return nx, ny


def format_wheel_command(nx: float, ny: float, vscroll: float) -> bytes:
    """Format a normalized cursor-centered wheel tick for ACountryView's loopback bridge."""
    nx_c = max(0.0, min(1.0, float(nx)))
    ny_c = max(0.0, min(1.0, float(ny)))
    vs_c = max(-3.0, min(3.0, float(vscroll)))
    return f"{nx_c:.4f} {ny_c:.4f} {vs_c:.3f}\n".encode("ascii")


class WheelCoalescer:
    """Non-blocking wheel-tick coalescer safe to call from WH_MOUSE_LL."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._event = threading.Event()
        self._closed = False
        self._nx = 0.5
        self._ny = 0.5
        self._delta = 0.0

    def push(self, nx: float, ny: float, delta: float) -> None:
        if abs(delta) <= 1e-6:
            return
        with self._lock:
            if self._delta != 0.0 and ((self._delta > 0.0) != (delta > 0.0)):
                # Direction flipped: replace pending delta immediately for snappy response.
                self._delta = delta
            else:
                self._delta = max(-3.0, min(3.0, self._delta + delta))
            self._nx = nx
            self._ny = ny
            self._event.set()

    def pop_wait(self, timeout: float = 0.5) -> tuple[float, float, float] | None:
        if not self._event.wait(timeout):
            return None
        with self._lock:
            self._event.clear()
            if self._closed or abs(self._delta) <= 1e-6:
                return None
            item = (self._nx, self._ny, self._delta)
            self._delta = 0.0
            return item

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._event.set()


class WheelTcpClient:
    """Persistent TCP_NODELAY client to 127.0.0.1:<port> with transparent reconnect."""

    def __init__(self, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT, timeout: float = 0.25) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self._sock: socket.socket | None = None

    def _connect(self) -> socket.socket | None:
        self.close()
        try:
            sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            sock.settimeout(self.timeout)
            self._sock = sock
            return sock
        except OSError:
            self._sock = None
            return None

    def send_wheel(self, nx: float, ny: float, vscroll: float) -> bool:
        payload = format_wheel_command(nx, ny, vscroll)
        for _ in range(2):
            sock = self._sock or self._connect()
            if sock is None:
                return False
            try:
                sock.sendall(payload)
                return True
            except OSError:
                self.close()
        return False

    def ping(self) -> bool:
        for _ in range(2):
            sock = self._sock or self._connect()
            if sock is None:
                return False
            try:
                sock.sendall(b"PING\n")
                resp = sock.recv(16)
                if resp.strip() == b"PONG":
                    return True
                self.close()
            except OSError:
                self.close()
        return False

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", wt.POINT),
        ("mouseData", wt.DWORD),
        ("flags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, ctypes.c_size_t, ctypes.c_ssize_t)
WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, ctypes.c_ssize_t)


def _configure_win32_apis():
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    try:
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetProcessDpiAwarenessContext.restype = wt.BOOL
        user32.SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)
    except Exception:
        pass

    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wt.HINSTANCE, wt.DWORD]
    user32.SetWindowsHookExW.restype = ctypes.c_void_p
    user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_size_t, ctypes.c_ssize_t]
    user32.CallNextHookEx.restype = ctypes.c_ssize_t
    user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
    user32.UnhookWindowsHookEx.restype = wt.BOOL
    user32.WindowFromPoint.argtypes = [wt.POINT]
    user32.WindowFromPoint.restype = wt.HWND
    user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
    user32.GetWindowThreadProcessId.restype = wt.DWORD
    user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int
    user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
    user32.GetWindowRect.restype = wt.BOOL
    user32.IsWindowVisible.argtypes = [wt.HWND]
    user32.IsWindowVisible.restype = wt.BOOL
    user32.EnumChildWindows.argtypes = [wt.HWND, WNDENUMPROC, ctypes.c_ssize_t]
    user32.EnumChildWindows.restype = wt.BOOL
    user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
    user32.GetMessageW.restype = wt.BOOL
    user32.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
    user32.TranslateMessage.restype = wt.BOOL
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
    user32.DispatchMessageW.restype = ctypes.c_ssize_t
    user32.SetTimer.argtypes = [wt.HWND, ctypes.c_size_t, wt.UINT, ctypes.c_void_p]
    user32.SetTimer.restype = ctypes.c_size_t
    user32.KillTimer.argtypes = [wt.HWND, ctypes.c_size_t]
    user32.KillTimer.restype = wt.BOOL
    user32.PostQuitMessage.argtypes = [ctypes.c_int]
    user32.PostQuitMessage.restype = None

    kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    kernel32.OpenProcess.restype = wt.HANDLE
    kernel32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
    kernel32.WaitForSingleObject.restype = wt.DWORD
    kernel32.CloseHandle.argtypes = [wt.HANDLE]
    kernel32.CloseHandle.restype = wt.BOOL

    return user32, kernel32


class WindowsMouseWheelBridge:
    """Intercepts WM_MOUSEWHEEL on the target QEMU emulator GL subWin and forwards to ACountryView."""

    def __init__(
        self,
        qemu_pid: int,
        port: int = DEFAULT_PORT,
        host: str = DEFAULT_HOST,
        verbose: bool = False,
    ) -> None:
        self.qemu_pid = qemu_pid
        self.verbose = verbose
        self.coalescer = WheelCoalescer()
        self.client = WheelTcpClient(host=host, port=port)
        self._stop_sender = threading.Event()
        self._user32, self._kernel32 = _configure_win32_apis()
        self._cls_buf = ctypes.create_unicode_buffer(128)
        self._hook_handle = None
        self._hook_cb = None

    def _find_subwin_rect(self, hwnd: int, x: int, y: int) -> tuple[int, int, int, int] | None:
        n = self._user32.GetClassNameW(hwnd, self._cls_buf, len(self._cls_buf))
        cls = self._cls_buf.value[:n] if n > 0 else ""
        if cls == "subWin":
            rc = wt.RECT()
            if self._user32.GetWindowRect(hwnd, ctypes.byref(rc)):
                return (rc.left, rc.top, rc.right, rc.bottom)
            return None

        # Fallback: if WindowFromPoint landed on the main Qt container, locate its visible subWin child.
        found: list[tuple[int, int, int, int]] = []

        def _enum_cb(ch_hwnd, _lparam):
            if not self._user32.IsWindowVisible(ch_hwnd):
                return True
            cn = self._user32.GetClassNameW(ch_hwnd, self._cls_buf, len(self._cls_buf))
            if cn > 0 and self._cls_buf.value[:cn] == "subWin":
                rc = wt.RECT()
                if self._user32.GetWindowRect(ch_hwnd, ctypes.byref(rc)):
                    if rc.left <= x <= rc.right and rc.top <= y <= rc.bottom:
                        found.append((rc.left, rc.top, rc.right, rc.bottom))
                        return False
            return True

        self._user32.EnumChildWindows(hwnd, WNDENUMPROC(_enum_cb), 0)
        return found[0] if found else None

    def _sender_loop(self) -> None:
        while not self._stop_sender.is_set():
            item = self.coalescer.pop_wait(timeout=0.25)
            if item is None:
                continue
            nx, ny, delta = item
            ok = self.client.send_wheel(nx, ny, delta)
            if self.verbose:
                print(f"[wheel-bridge] nx={nx:.3f} ny={ny:.3f} delta={delta:+.2f} sent={ok}", flush=True)

    def _mouse_proc(self, n_code: int, w_param: int, l_param: int) -> int:
        if n_code >= 0 and w_param == WM_MOUSEWHEEL and l_param:
            info = ctypes.cast(l_param, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
            hwnd = self._user32.WindowFromPoint(info.pt)
            if hwnd:
                pid = wt.DWORD()
                self._user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if pid.value == self.qemu_pid:
                    rect = self._find_subwin_rect(hwnd, info.pt.x, info.pt.y)
                    if rect is not None:
                        norm = normalize_cursor_in_rect(info.pt.x, info.pt.y, rect)
                        if norm is not None:
                            raw_delta = ctypes.c_short((info.mouseData >> 16) & 0xFFFF).value
                            if raw_delta != 0:
                                self.coalescer.push(norm[0], norm[1], raw_delta / WHEEL_DELTA)
                                # Consume WM_MOUSEWHEEL so Android Emulator Qt does not emit a fake vertical drag.
                                return 1
        return self._user32.CallNextHookEx(self._hook_handle, n_code, w_param, l_param)

    def run(self) -> int:
        proc_handle = self._kernel32.OpenProcess(SYNCHRONIZE, False, self.qemu_pid)
        if not proc_handle:
            if self.verbose:
                print(f"[wheel-bridge] target QEMU PID {self.qemu_pid} not found; exiting.", flush=True)
            return 0

        sender = threading.Thread(target=self._sender_loop, name="WheelTcpSender", daemon=True)
        sender.start()

        self._hook_cb = HOOKPROC(self._mouse_proc)
        self._hook_handle = self._user32.SetWindowsHookExW(WH_MOUSE_LL, self._hook_cb, None, 0)
        if not self._hook_handle:
            self._kernel32.CloseHandle(proc_handle)
            self._stop_sender.set()
            self.coalescer.close()
            raise OSError("SetWindowsHookExW(WH_MOUSE_LL) failed")

        timer_id = self._user32.SetTimer(None, 0, 500, None)
        if self.verbose:
            print(
                f"[wheel-bridge] active for QEMU PID={self.qemu_pid} -> {self.client.host}:{self.client.port}",
                flush=True,
            )

        msg = wt.MSG()
        try:
            while self._user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_TIMER:
                    if self._kernel32.WaitForSingleObject(proc_handle, 0) != WAIT_TIMEOUT:
                        self._user32.PostQuitMessage(0)
                        break
                self._user32.TranslateMessage(ctypes.byref(msg))
                self._user32.DispatchMessageW(ctypes.byref(msg))
        except KeyboardInterrupt:
            pass
        finally:
            if timer_id:
                self._user32.KillTimer(None, timer_id)
            if self._hook_handle:
                self._user32.UnhookWindowsHookEx(self._hook_handle)
                self._hook_handle = None
            self._stop_sender.set()
            self.coalescer.close()
            self.client.close()
            self._kernel32.CloseHandle(proc_handle)
            sender.join(timeout=1.0)
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Forward Windows mouse wheel events over the native Android Emulator GL viewport to ACountryView."
    )
    parser.add_argument("--qemu-pid", type=int, required=True, help="Process ID of the target qemu-system-*.exe")
    parser.add_argument("--host", default=DEFAULT_HOST, help="Forwarded loopback host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="Forwarded loopback TCP port (default: 16885)")
    parser.add_argument("--verbose", action="store_true", help="Log forwarded wheel events to stdout")
    args = parser.parse_args()
    return WindowsMouseWheelBridge(
        qemu_pid=args.qemu_pid,
        port=args.port,
        host=args.host,
        verbose=args.verbose,
    ).run()


if __name__ == "__main__":
    raise SystemExit(main())
