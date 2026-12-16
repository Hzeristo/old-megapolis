#!/usr/bin/env python3
"""Megapolis 4.07 Android Emulator UI Automation & Verification Helper.

Zero-dependency (Python 3 stdlib only) ADB UI harness designed to eliminate
wasted live-verification iterations caused by:
  - Swipes starting on HUD overlay margins (swallowed by UI layer -> NO-OP)
  - Eyeballed pixel coordinates off by 40-60px (solved via --grid overlay)
  - Inverted 45-degree isometric pan directions (solved via `pan +x/-x/+y/-y`)
  - Missing post-animation wait windows or unnoticed NO-OP frames (auto diff%)
  - PowerShell 5.1 text-redirected PNG corruption (binary exec-out screencap)

Examples:
  # Capture screenshot + 100px/200px coordinate grid overlay
  python tools/emu_ui.py shot scratch/city.png --grid

  # Tap a verified 1920x1080 HUD preset (or raw x y) with auto before/after diff
  python tools/emu_ui.py tap world_map --wait 1.8 --out scratch/wmap.png --grid
  python tools/emu_ui.py tap 545 875 --wait 1.5 --out scratch/after_show.png

  # Double-tap a building ground tile (select + open dialog)
  python tools/emu_ui.py double-tap 865 535 --out scratch/dlg.png --grid

  # Pan camera in isometric tile coordinates (+x=SE, -x=NW, +y=NE, -y=SW)
  # strictly inside the HUD-free safe drag zone [350..1550] x [240..820]
  python tools/emu_ui.py pan +y --steps 2 --out scratch/ne.png --grid

  # Offline grid overlay & frame diff on existing PNGs (no emulator required)
  python tools/emu_ui.py grid scratch/city.png scratch/city_grid.png --mark 865,535:tunnel
  python tools/emu_ui.py diff scratch/before.png scratch/after.png
"""

from __future__ import annotations

import argparse
import ctypes
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable, Optional, Sequence, Tuple

# Verified Megapolis 4.07 landscape physical resolution on Megapolis_X86_API28.
# adb screencap -p and adb shell input tap/swipe are 1:1 physical pixels here.
SCREEN_W = 1920
SCREEN_H = 1080

# Verified HUD-free central drag rectangle on 1920x1080:
#   top HUD bars occupy y=0..220; left icons x=0..340; right icons x=1650..1920;
#   bottom dock occupies y=840..1080.
SAFE_DRAG_RECT: Tuple[int, int, int, int] = (350, 240, 1550, 820)

DEFAULT_ADB_CANDIDATES: Tuple[str, ...] = (
    r"D:\Android\Sdk\platform-tools\adb.exe",
    r"C:\Android\Sdk\platform-tools\adb.exe",
)

# Pixel-verified 1920x1080 fixed HUD / standard dialog button centers
# (measured directly from Megapolis 4.07 live screenshots).
HUD_PRESETS: dict[str, Tuple[int, int]] = {
    "achievements": (1863, 166),
    "top": (1863, 274),
    "world_map": (1863, 388),
    "quests": (73, 865),
    "friends": (72, 1004),
    "gifts": (211, 1004),
    "news": (347, 1018),
    "barn": (1569, 1010),
    "shop": (1709, 1004),
    "tools": (1848, 1005),
    "settings": (1843, 880),
    "dialog_close": (1566, 163),
    "buy_all_mats": (957, 953),
    "confirm_yes": (1118, 696),
}

# Camera movement unit vectors in screen space (+sx right, +sy down).
# Finger drag is the NEGATIVE of camera movement.
# Megapolis 4.07 isometric tile axes:
#   +X (tile x increases) -> screen down-right (SE)
#   -X (tile x decreases) -> screen up-left    (NW)
#   +Y (tile y increases) -> screen up-right   (NE)
#   -Y (tile y decreases) -> screen down-left  (SW)
_ISO_X = 0.89442719  # 2 / sqrt(5), ~26.565 deg 2:1 isometric projection
_ISO_Y = 0.44721360  # 1 / sqrt(5)

PAN_CAMERA_VECTORS: dict[str, Tuple[float, float]] = {
    "right": (1.0, 0.0),
    "e": (1.0, 0.0),
    "left": (-1.0, 0.0),
    "w": (-1.0, 0.0),
    "down": (0.0, 1.0),
    "s": (0.0, 1.0),
    "up": (0.0, -1.0),
    "n": (0.0, -1.0),
    "dr": (_ISO_X, _ISO_Y),
    "se": (_ISO_X, _ISO_Y),
    "+x": (_ISO_X, _ISO_Y),
    "ul": (-_ISO_X, -_ISO_Y),
    "nw": (-_ISO_X, -_ISO_Y),
    "-x": (-_ISO_X, -_ISO_Y),
    "ur": (_ISO_X, -_ISO_Y),
    "ne": (_ISO_X, -_ISO_Y),
    "+y": (_ISO_X, -_ISO_Y),
    "dl": (-_ISO_X, _ISO_Y),
    "sw": (-_ISO_X, _ISO_Y),
    "-y": (-_ISO_X, _ISO_Y),
}

# Compact 5x7 uppercase/digit bitmap font for crisp zero-dependency grid labels.
_FONT_5X7: dict[str, Tuple[str, ...]] = {
    "0": ("01110", "10001", "10011", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00010", "00100", "01000", "11111"),
    "3": ("11110", "00001", "00001", "01110", "00001", "00001", "11110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "11110", "00001", "00001", "10001", "01110"),
    "6": ("00110", "01000", "10000", "11110", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00010", "01100"),
    ",": ("00000", "00000", "00000", "00000", "00110", "00100", "01000"),
    ":": ("00000", "00100", "00100", "00000", "00100", "00100", "00000"),
    ".": ("00000", "00000", "00000", "00000", "00000", "01100", "01100"),
    "-": ("00000", "00000", "00000", "11111", "00000", "00000", "00000"),
    "+": ("00000", "00100", "00100", "11111", "00100", "00100", "00000"),
    "[": ("01110", "01000", "01000", "01000", "01000", "01000", "01110"),
    "]": ("01110", "00010", "00010", "00010", "00010", "00010", "01110"),
    " ": ("00000", "00000", "00000", "00000", "00000", "00000", "00000"),
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "B": ("11110", "10001", "10001", "11110", "10001", "10001", "11110"),
    "C": ("01110", "10001", "10000", "10000", "10000", "10001", "01110"),
    "D": ("11100", "10010", "10001", "10001", "10001", "10010", "11100"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "F": ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
    "G": ("01110", "10001", "10000", "10111", "10001", "10001", "01110"),
    "H": ("10001", "10001", "10001", "11111", "10001", "10001", "10001"),
    "I": ("01110", "00100", "00100", "00100", "00100", "00100", "01110"),
    "J": ("00111", "00010", "00010", "00010", "10010", "10010", "01100"),
    "K": ("10001", "10010", "10100", "11000", "10100", "10010", "10001"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "M": ("10001", "11011", "10101", "10101", "10001", "10001", "10001"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "Q": ("01110", "10001", "10001", "10001", "10101", "10010", "01101"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    "U": ("10001", "10001", "10001", "10001", "10001", "10001", "01110"),
    "V": ("10001", "10001", "10001", "10001", "10001", "01010", "00100"),
    "W": ("10001", "10001", "10001", "10101", "10101", "11011", "10001"),
    "X": ("10001", "10001", "01010", "00100", "01010", "10001", "10001"),
    "Y": ("10001", "10001", "01010", "00100", "00100", "00100", "00100"),
    "Z": ("11111", "00001", "00010", "00100", "01000", "10000", "11111"),
    "_": ("00000", "00000", "00000", "00000", "00000", "00000", "11111"),
}


# ---------------------------------------------------------------------------
# Fast zero-dependency PNG I/O (Windows GDI+ accelerated + pure-Python fallback)
# ---------------------------------------------------------------------------


def _load_rgba_gdiplus(path: Path) -> Tuple[int, int, bytearray]:
    from ctypes import POINTER, Structure, byref, c_int, c_size_t, c_uint32, c_void_p, wintypes

    class _GdiplusStartupInput(Structure):
        _fields_ = [
            ("GdiplusVersion", c_uint32),
            ("DebugEventCallback", c_void_p),
            ("SuppressBackgroundThread", wintypes.BOOL),
            ("SuppressExternalCodecs", wintypes.BOOL),
        ]

    class _Rect(Structure):
        _fields_ = [("X", c_int), ("Y", c_int), ("Width", c_int), ("Height", c_int)]

    class _BitmapData(Structure):
        _fields_ = [
            ("Width", c_uint32),
            ("Height", c_uint32),
            ("Stride", c_int),
            ("PixelFormat", c_int),
            ("Scan0", c_void_p),
            ("Reserved", POINTER(c_uint32)),
        ]

    gdip = ctypes.windll.gdiplus
    token = c_size_t()
    si = _GdiplusStartupInput(1, None, False, False)
    if gdip.GdiplusStartup(byref(token), byref(si), None) != 0:
        raise RuntimeError("GdiplusStartup failed")
    bmp = c_void_p()
    try:
        if gdip.GdipCreateBitmapFromFile(ctypes.c_wchar_p(str(path)), byref(bmp)) != 0:
            raise RuntimeError(f"GdipCreateBitmapFromFile failed: {path}")
        w, h = c_uint32(), c_uint32()
        gdip.GdipGetImageWidth(bmp, byref(w))
        gdip.GdipGetImageHeight(bmp, byref(h))
        rect = _Rect(0, 0, w.value, h.value)
        bdata = _BitmapData()
        pixel_format_32bpp_argb = 0x26200A
        if gdip.GdipBitmapLockBits(bmp, byref(rect), 1, pixel_format_32bpp_argb, byref(bdata)) != 0:
            raise RuntimeError("GdipBitmapLockBits failed")
        try:
            stride = bdata.Stride
            abs_stride = abs(stride)
            raw = ctypes.string_at(bdata.Scan0, abs_stride * h.value)
        finally:
            gdip.GdipBitmapUnlockBits(bmp, byref(bdata))

        row_bytes = w.value * 4
        if stride == row_bytes:
            rgba = bytearray(raw)
        elif stride > 0:
            rgba = bytearray(row_bytes * h.value)
            for y in range(h.value):
                rgba[y * row_bytes : (y + 1) * row_bytes] = raw[y * stride : y * stride + row_bytes]
        else:
            rgba = bytearray(row_bytes * h.value)
            for y in range(h.value):
                src_y = h.value - 1 - y
                rgba[y * row_bytes : (y + 1) * row_bytes] = raw[src_y * abs_stride : src_y * abs_stride + row_bytes]
        # Little-endian ARGB32 memory order is B, G, R, A -> swap B and R to RGBA.
        rgba[0::4], rgba[2::4] = rgba[2::4], rgba[0::4]
        return int(w.value), int(h.value), rgba
    finally:
        if bmp.value:
            gdip.GdipDisposeImage(bmp)
        gdip.GdiplusShutdown(token)


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def decode_png_pure_python(data: bytes) -> Tuple[int, int, bytearray]:
    """Pure-Python 8-bit RGB/RGBA non-interlaced PNG decoder (filters 0..4)."""
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Invalid PNG header")
    pos = 8
    w = h = bd = ct = im = 0
    idat = bytearray()
    while pos + 8 <= len(data):
        length, ctype = struct.unpack(">I4s", data[pos : pos + 8])
        chunk = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            w, h, bd, ct, _cm, _fm, im = struct.unpack(">IIBBBBB", chunk)
        elif ctype == b"IDAT":
            idat.extend(chunk)
        elif ctype == b"IEND":
            break
    if bd != 8 or ct not in (2, 6) or im != 0:
        raise ValueError(f"Unsupported PNG format: {w}x{h} bd={bd} ct={ct} interlace={im}")
    bpp = 4 if ct == 6 else 3
    row_len = w * bpp
    raw = zlib.decompress(bytes(idat))
    if len(raw) < h * (row_len + 1):
        raise ValueError("Truncated PNG IDAT stream")

    out = bytearray(w * h * 4)
    prev = bytes(row_len)
    stride = row_len + 1
    for y in range(h):
        off = y * stride
        ftype = raw[off]
        src = raw[off + 1 : off + stride]
        if ftype == 0:
            recon = bytearray(src)
        elif ftype == 1:
            recon = bytearray(src)
            for i in range(bpp, row_len):
                recon[i] = (recon[i] + recon[i - bpp]) & 0xFF
        elif ftype == 2:
            recon = bytearray((src[i] + prev[i]) & 0xFF for i in range(row_len))
        elif ftype == 3:
            recon = bytearray(row_len)
            for i in range(row_len):
                left = recon[i - bpp] if i >= bpp else 0
                recon[i] = (src[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:
            recon = bytearray(row_len)
            for i in range(row_len):
                a = recon[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                recon[i] = (src[i] + _paeth(a, b, c)) & 0xFF
        else:
            raise ValueError(f"Unknown PNG filter type {ftype}")
        prev = bytes(recon)
        dst_off = y * w * 4
        if bpp == 4:
            out[dst_off : dst_off + w * 4] = recon
        else:
            out[dst_off : dst_off + w * 4 : 4] = recon[0::3]
            out[dst_off + 1 : dst_off + w * 4 : 4] = recon[1::3]
            out[dst_off + 2 : dst_off + w * 4 : 4] = recon[2::3]
            out[dst_off + 3 : dst_off + w * 4 : 4] = b"\xff" * w
    return w, h, out


def load_rgba(path: Path) -> Tuple[int, int, bytearray]:
    path = Path(path)
    if sys.platform == "win32":
        try:
            return _load_rgba_gdiplus(path)
        except Exception:
            pass
    return decode_png_pure_python(path.read_bytes())


def encode_rgba_png(width: int, height: int, rgba: bytes | bytearray) -> bytes:
    """Encode RGBA bytes into a standard filter-0 PNG (fast zlib level=1)."""
    row_bytes = width * 4
    if len(rgba) != row_bytes * height:
        raise ValueError(f"RGBA length {len(rgba)} != {width}x{height}x4")
    raw = bytearray(height * (row_bytes + 1))
    mv = memoryview(rgba)
    for y in range(height):
        dst = y * (row_bytes + 1)
        raw[dst] = 0  # Filter type 0 (None)
        raw[dst + 1 : dst + 1 + row_bytes] = mv[y * row_bytes : (y + 1) * row_bytes]

    def _chunk(ctype: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(ctype)
        crc = zlib.crc32(payload, crc) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    idat = zlib.compress(raw, level=1)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def save_rgba_png(path: Path, width: int, height: int, rgba: bytes | bytearray) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(encode_rgba_png(width, height, rgba))


# ---------------------------------------------------------------------------
# Frame diff & NO-OP detection
# ---------------------------------------------------------------------------


@dataclass
class FrameDiff:
    width: int
    height: int
    full_diff_pct: float
    viewport_diff_pct: float
    changed_samples: int
    total_samples: int
    changed_bbox: Optional[Tuple[int, int, int, int]]
    status: str  # "NO-OP" | "minor_ui" | "major_change"

    @property
    def is_noop(self) -> bool:
        return self.status == "NO-OP"


def compare_rgba(
    w1: int,
    h1: int,
    rgba1: bytes | bytearray,
    w2: int,
    h2: int,
    rgba2: bytes | bytearray,
    *,
    safe_rect: Tuple[int, int, int, int] = SAFE_DRAG_RECT,
    step: int = 4,
    channel_tol: int = 12,
    noop_threshold_pct: float = 0.15,
    major_threshold_pct: float = 3.0,
) -> FrameDiff:
    if (w1, h1) != (w2, h2):
        return FrameDiff(
            width=w2,
            height=h2,
            full_diff_pct=100.0,
            viewport_diff_pct=100.0,
            changed_samples=1,
            total_samples=1,
            changed_bbox=(0, 0, w2 - 1, h2 - 1),
            status="major_change",
        )
    if rgba1 == rgba2:
        return FrameDiff(
            width=w1,
            height=h1,
            full_diff_pct=0.0,
            viewport_diff_pct=0.0,
            changed_samples=0,
            total_samples=((w1 + step - 1) // step) * ((h1 + step - 1) // step),
            changed_bbox=None,
            status="NO-OP",
        )

    sx0, sy0, sx1, sy1 = safe_rect
    total = 0
    changed = 0
    vp_total = 0
    vp_changed = 0
    min_x, min_y = w1, h1
    max_x, max_y = -1, -1

    row_stride = w1 * 4
    mv1 = memoryview(rgba1)
    mv2 = memoryview(rgba2)
    tol = channel_tol
    for y in range(0, h1, step):
        row_off = y * row_stride
        in_y = sy0 <= y <= sy1
        for x in range(0, w1, step):
            off = row_off + x * 4
            total += 1
            in_vp = in_y and (sx0 <= x <= sx1)
            if in_vp:
                vp_total += 1
            dr = mv1[off] - mv2[off]
            dg = mv1[off + 1] - mv2[off + 1]
            db = mv1[off + 2] - mv2[off + 2]
            if dr > tol or dr < -tol or dg > tol or dg < -tol or db > tol or db < -tol:
                changed += 1
                if in_vp:
                    vp_changed += 1
                if x < min_x:
                    min_x = x
                if x > max_x:
                    max_x = x
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y

    full_pct = round(100.0 * changed / max(1, total), 3)
    vp_pct = round(100.0 * vp_changed / max(1, vp_total), 3)
    bbox = (min_x, min_y, max_x, max_y) if max_x >= 0 else None
    if full_pct < noop_threshold_pct and vp_pct < noop_threshold_pct:
        status = "NO-OP"
    elif full_pct >= major_threshold_pct or vp_pct >= major_threshold_pct:
        status = "major_change"
    else:
        status = "minor_ui"

    return FrameDiff(
        width=w1,
        height=h1,
        full_diff_pct=full_pct,
        viewport_diff_pct=vp_pct,
        changed_samples=changed,
        total_samples=total,
        changed_bbox=bbox,
        status=status,
    )


def compare_png_files(before: Path, after: Path) -> FrameDiff:
    if before.read_bytes() == after.read_bytes():
        w, h, _ = load_rgba(after)
        return FrameDiff(
            width=w,
            height=h,
            full_diff_pct=0.0,
            viewport_diff_pct=0.0,
            changed_samples=0,
            total_samples=1,
            changed_bbox=None,
            status="NO-OP",
        )
    w1, h1, b1 = load_rgba(before)
    w2, h2, b2 = load_rgba(after)
    return compare_rgba(w1, h1, b1, w2, h2, b2)


# ---------------------------------------------------------------------------
# Coordinate grid overlay & safe-drag visualizer
# ---------------------------------------------------------------------------


def _blend_pixel(buf: bytearray, w: int, h: int, x: int, y: int, r: int, g: int, b: int, alpha: float) -> None:
    if not (0 <= x < w and 0 <= y < h):
        return
    off = (y * w + x) * 4
    inv = 1.0 - alpha
    buf[off] = int(buf[off] * inv + r * alpha)
    buf[off + 1] = int(buf[off + 1] * inv + g * alpha)
    buf[off + 2] = int(buf[off + 2] * inv + b * alpha)
    buf[off + 3] = 255


def _fill_rect_blend(
    buf: bytearray, w: int, h: int, x0: int, y0: int, x1: int, y1: int, r: int, g: int, b: int, alpha: float
) -> None:
    cx0, cy0 = max(0, x0), max(0, y0)
    cx1, cy1 = min(w - 1, x1), min(h - 1, y1)
    if cx0 > cx1 or cy0 > cy1:
        return
    inv = 1.0 - alpha
    ra, ga, ba = r * alpha, g * alpha, b * alpha
    for y in range(cy0, cy1 + 1):
        row = y * w * 4
        for x in range(cx0, cx1 + 1):
            off = row + x * 4
            buf[off] = int(buf[off] * inv + ra)
            buf[off + 1] = int(buf[off + 1] * inv + ga)
            buf[off + 2] = int(buf[off + 2] * inv + ba)
            buf[off + 3] = 255


def _draw_text(
    buf: bytearray,
    w: int,
    h: int,
    x: int,
    y: int,
    text: str,
    *,
    fg: Tuple[int, int, int] = (255, 255, 0),
    bg: Optional[Tuple[int, int, int]] = (10, 14, 24),
    scale: int = 2,
) -> None:
    s = text.upper()
    char_w = 6 * scale
    text_w = max(0, len(s) * char_w - scale)
    text_h = 7 * scale
    if bg is not None:
        _fill_rect_blend(buf, w, h, x - 3, y - 2, x + text_w + 3, y + text_h + 2, bg[0], bg[1], bg[2], 0.78)
    fr, fg_c, fb = fg
    for idx, ch in enumerate(s):
        glyph = _FONT_5X7.get(ch, _FONT_5X7[" "])
        gx0 = x + idx * char_w
        for gy, row_bits in enumerate(glyph):
            for gx, bit in enumerate(row_bits):
                if bit == "1":
                    for dy in range(scale):
                        py = y + gy * scale + dy
                        if not (0 <= py < h):
                            continue
                        row_off = py * w * 4
                        for dx in range(scale):
                            px = gx0 + gx * scale + dx
                            if 0 <= px < w:
                                off = row_off + px * 4
                                buf[off] = fr
                                buf[off + 1] = fg_c
                                buf[off + 2] = fb
                                buf[off + 3] = 255


def _draw_dashed_rect(
    buf: bytearray,
    w: int,
    h: int,
    rect: Tuple[int, int, int, int],
    color: Tuple[int, int, int] = (0, 255, 110),
    dash: int = 12,
    gap: int = 8,
    thickness: int = 2,
) -> None:
    x0, y0, x1, y1 = rect
    period = dash + gap
    r, g, b = color
    for x in range(x0, x1 + 1):
        if ((x - x0) % period) < dash:
            for t in range(thickness):
                _blend_pixel(buf, w, h, x, y0 + t, r, g, b, 0.9)
                _blend_pixel(buf, w, h, x, y1 - t, r, g, b, 0.9)
    for y in range(y0, y1 + 1):
        if ((y - y0) % period) < dash:
            for t in range(thickness):
                _blend_pixel(buf, w, h, x0 + t, y, r, g, b, 0.9)
                _blend_pixel(buf, w, h, x1 - t, y, r, g, b, 0.9)


def render_grid_overlay(
    width: int,
    height: int,
    rgba: bytes | bytearray,
    *,
    minor_step: int = 100,
    major_step: int = 200,
    safe_rect: Optional[Tuple[int, int, int, int]] = SAFE_DRAG_RECT,
    marks: Sequence[Tuple[int, int, str]] = (),
) -> bytearray:
    """Return a copy of rgba with 100px/200px grid, labels, safe-drag box, and optional markers."""
    out = bytearray(rgba)

    # Vertical lines
    for x in range(minor_step, width, minor_step):
        is_major = (x % major_step) == 0
        color = (255, 230, 0) if is_major else (0, 220, 255)
        alpha = 0.55 if is_major else 0.28
        for y in range(height):
            _blend_pixel(out, width, height, x, y, color[0], color[1], color[2], alpha)
            if is_major and x + 1 < width:
                _blend_pixel(out, width, height, x + 1, y, color[0], color[1], color[2], 0.35)

    # Horizontal lines
    for y in range(minor_step, height, minor_step):
        is_major = (y % major_step) == 0
        color = (255, 230, 0) if is_major else (0, 220, 255)
        alpha = 0.55 if is_major else 0.28
        for x in range(width):
            _blend_pixel(out, width, height, x, y, color[0], color[1], color[2], alpha)
            if is_major and y + 1 < height:
                _blend_pixel(out, width, height, x, y + 1, color[0], color[1], color[2], 0.35)

    # Axis labels along top/bottom & left/right
    for x in range(major_step, width, major_step):
        _draw_text(out, width, height, x + 4, 8, str(x), fg=(255, 255, 80), scale=2)
        _draw_text(out, width, height, x + 4, height - 24, str(x), fg=(255, 255, 80), scale=2)
    for y in range(major_step, height, major_step):
        _draw_text(out, width, height, 8, y + 4, str(y), fg=(255, 255, 80), scale=2)
        _draw_text(out, width, height, width - 58, y + 4, str(y), fg=(255, 255, 80), scale=2)

    # Compact interior intersection labels every 400px (avoids visual clutter)
    for y in range(major_step, height - 60, major_step * 2):
        for x in range(major_step, width - 120, major_step * 2):
            _draw_text(out, width, height, x + 4, y + 4, f"{x},{y}", fg=(220, 245, 255), scale=1)

    # Safe drag zone rectangle
    if safe_rect is not None and width >= safe_rect[2] and height >= safe_rect[3]:
        _draw_dashed_rect(out, width, height, safe_rect, color=(0, 255, 110), thickness=2)
        _draw_text(
            out,
            width,
            height,
            safe_rect[0] + 8,
            safe_rect[1] + 6,
            f"SAFE DRAG {safe_rect[0]}..{safe_rect[2]} X {safe_rect[1]}..{safe_rect[3]}",
            fg=(80, 255, 140),
            scale=1,
        )

    # Optional point markers (crosshairs)
    for mx, my, label in marks:
        for d in range(-18, 19):
            _blend_pixel(out, width, height, mx + d, my, 255, 40, 40, 0.95)
            _blend_pixel(out, width, height, mx + d, my + 1, 255, 40, 40, 0.95)
            _blend_pixel(out, width, height, mx, my + d, 255, 40, 40, 0.95)
            _blend_pixel(out, width, height, mx + 1, my + d, 255, 40, 40, 0.95)
        tag = f"{mx},{my}" + (f" {label}" if label else "")
        tag_w = len(tag) * 12 + 12
        tx = mx + 10 if (mx + 10 + tag_w) <= width - 4 else max(8, mx - tag_w - 6)
        ty = max(8, min(height - 24, my - 18))
        _draw_text(out, width, height, tx, ty, tag, fg=(255, 120, 120), scale=2)

    return out


# ---------------------------------------------------------------------------
# Safe-zone & isometric pan geometry
# ---------------------------------------------------------------------------


def is_in_safe_drag_zone(x: int, y: int, safe_rect: Tuple[int, int, int, int] = SAFE_DRAG_RECT) -> bool:
    x0, y0, x1, y1 = safe_rect
    return x0 <= x <= x1 and y0 <= y <= y1


def compute_pan_swipe(
    direction: str,
    distance: int = 700,
    safe_rect: Tuple[int, int, int, int] = SAFE_DRAG_RECT,
) -> Tuple[int, int, int, int]:
    """Compute (x1, y1, x2, y2) finger drag inside safe_rect to move camera in `direction`."""
    key = direction.strip().lower()
    if key not in PAN_CAMERA_VECTORS:
        valid = ", ".join(sorted(PAN_CAMERA_VECTORS))
        raise ValueError(f"Unknown pan direction {direction!r}; valid: {valid}")
    cam_vx, cam_vy = PAN_CAMERA_VECTORS[key]
    # Finger moves opposite to camera motion.
    fx, fy = -cam_vx, -cam_vy

    x0, y0, x1, y1 = safe_rect
    cx = (x0 + x1) / 2.0
    cy = (y0 + y1) / 2.0
    half_w = (x1 - x0) / 2.0
    half_h = (y1 - y0) / 2.0

    # Cap half-travel so both start and end stay strictly inside safe_rect.
    max_half = float(distance) / 2.0
    if abs(fx) > 1e-9:
        max_half = min(max_half, half_w / abs(fx))
    if abs(fy) > 1e-9:
        max_half = min(max_half, half_h / abs(fy))
    max_half = max(40.0, max_half)

    sx = int(round(cx - fx * max_half))
    sy = int(round(cy - fy * max_half))
    ex = int(round(cx + fx * max_half))
    ey = int(round(cy + fy * max_half))
    return sx, sy, ex, ey


def resolve_point(x_or_preset: str, y_opt: Optional[str]) -> Tuple[int, int, str]:
    key = x_or_preset.strip().lower()
    if key in HUD_PRESETS:
        if y_opt is not None:
            raise ValueError(f"Preset {key!r} does not take a second Y argument")
        px, py = HUD_PRESETS[key]
        return px, py, key
    if y_opt is None:
        if "," in x_or_preset:
            parts = x_or_preset.split(",", 1)
            return int(parts[0]), int(parts[1]), "xy"
        raise ValueError(f"Expected preset name ({', '.join(sorted(HUD_PRESETS))}) or `x y`")
    return int(x_or_preset), int(y_opt), "xy"


# ---------------------------------------------------------------------------
# ADB execution wrapper
# ---------------------------------------------------------------------------


def find_adb(explicit: Optional[str] = None) -> str:
    if explicit:
        return explicit
    env_adb = os.environ.get("ADB_PATH")
    if env_adb and Path(env_adb).exists():
        return env_adb
    for cand in DEFAULT_ADB_CANDIDATES:
        if Path(cand).exists():
            return cand
    found = shutil.which("adb")
    if found:
        return found
    raise FileNotFoundError("adb.exe not found; pass --adb or set ADB_PATH")


class AdbRunner:
    def __init__(self, adb_path: str, serial: Optional[str] = None) -> None:
        self.adb_path = adb_path
        self.serial = serial

    def _base_cmd(self) -> list[str]:
        cmd = [self.adb_path]
        if self.serial:
            cmd.extend(["-s", self.serial])
        return cmd

    def shell(self, *args: str) -> bytes:
        return subprocess.check_output(self._base_cmd() + ["shell", *args])

    def screencap_png(self, out_path: Path) -> Path:
        raw = subprocess.check_output(self._base_cmd() + ["exec-out", "screencap", "-p"])
        if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
            raise RuntimeError(f"adb exec-out screencap returned invalid PNG ({len(raw)} bytes)")
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(raw)
        return out_path

    def tap(self, x: int, y: int) -> None:
        self.shell("input", "tap", str(x), str(y))

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int) -> None:
        self.shell("input", "swipe", str(x1), str(y1), str(x2), str(y2), str(duration_ms))


def _write_grid_companion(png_path: Path, marks: Sequence[Tuple[int, int, str]] = ()) -> Path:
    w, h, rgba = load_rgba(png_path)
    grid_rgba = render_grid_overlay(w, h, rgba, marks=marks)
    grid_path = png_path.with_name(f"{png_path.stem}_grid{png_path.suffix}")
    save_rgba_png(grid_path, w, h, grid_rgba)
    return grid_path


def _parse_marks(raw_marks: Iterable[str]) -> list[Tuple[int, int, str]]:
    parsed: list[Tuple[int, int, str]] = []
    for item in raw_marks:
        if ":" in item:
            coords, label = item.split(":", 1)
        else:
            coords, label = item, ""
        xs, ys = coords.split(",", 1)
        parsed.append((int(xs), int(ys), label))
    return parsed


def _run_with_diff(
    adb: AdbRunner,
    action_fn,
    *,
    wait_s: float,
    out_path: Optional[Path],
    no_diff: bool,
    with_grid: bool,
    fail_on_noop: bool,
    marks: Sequence[Tuple[int, int, str]] = (),
    meta: dict,
) -> int:
    with tempfile.TemporaryDirectory(prefix="emu_ui_") as tmpdir:
        tmp = Path(tmpdir)
        before_png = tmp / "before.png"
        after_png = out_path if out_path is not None else (tmp / "after.png")

        if not no_diff:
            adb.screencap_png(before_png)

        action_fn()
        if wait_s > 0:
            time.sleep(wait_s)

        if out_path is not None or not no_diff:
            adb.screencap_png(after_png)

        result = dict(meta)
        if out_path is not None:
            result["out"] = str(out_path)
        if with_grid and out_path is not None:
            result["grid"] = str(_write_grid_companion(out_path, marks=marks))

        exit_code = 0
        if not no_diff:
            diff = compare_png_files(before_png, after_png)
            result["diff"] = asdict(diff)
            if diff.is_noop:
                result["warning"] = (
                    "NO-OP: screen did not change! Check HUD overlap, active selection bubble, "
                    "camera clamp, or locked buildsite prerequisite."
                )
                if fail_on_noop:
                    exit_code = 2
        print(json.dumps(result, ensure_ascii=False))
        return exit_code


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="emu_ui.py",
        description="Megapolis 4.07 ADB UI automation helper with safe-drag guardrails, auto diff%%, and grid overlay.",
    )
    p.add_argument("--adb", help="Path to adb.exe (auto-detected if omitted)")
    p.add_argument("-s", "--serial", help="ADB device serial (e.g. emulator-5554)")

    sub = p.add_subparsers(dest="cmd", required=True)

    # shot
    sp = sub.add_parser("shot", help="Capture lossless binary PNG screenshot")
    sp.add_argument("out", type=Path, help="Output PNG path")
    sp.add_argument("--grid", action="store_true", help="Also emit <stem>_grid.png coordinate overlay")

    # tap
    sp = sub.add_parser("tap", help="Tap `x y` or verified HUD preset name, with auto before/after diff")
    sp.add_argument("target", help="X coordinate or HUD preset name (see `presets`)")
    sp.add_argument("y", nargs="?", help="Y coordinate (omit when target is a preset or x,y)")
    sp.add_argument("--wait", type=float, default=1.1, help="Seconds to wait after tap before screenshot (default 1.1)")
    sp.add_argument("--out", type=Path, help="Save post-action screenshot here")
    sp.add_argument("--grid", action="store_true", help="Also emit <stem>_grid.png with tap crosshair")
    sp.add_argument("--no-diff", action="store_true", help="Skip before-screenshot diff check")
    sp.add_argument("--fail-on-noop", action="store_true", help="Exit with code 2 if screen did not change")

    # double-tap
    sp = sub.add_parser("double-tap", help="Tap twice at `x y` (select building + open dialog)")
    sp.add_argument("x", type=int)
    sp.add_argument("y", type=int)
    sp.add_argument("--interval", type=float, default=0.85, help="Seconds between tap 1 and tap 2 (default 0.85)")
    sp.add_argument("--wait", type=float, default=1.2, help="Seconds after tap 2 before screenshot (default 1.2)")
    sp.add_argument("--out", type=Path, help="Save post-action screenshot here")
    sp.add_argument("--grid", action="store_true", help="Also emit <stem>_grid.png with tap crosshair")
    sp.add_argument("--no-diff", action="store_true", help="Skip before-screenshot diff check")
    sp.add_argument("--fail-on-noop", action="store_true", help="Exit with code 2 if screen did not change")

    # swipe
    sp = sub.add_parser("swipe", help="Single-finger swipe with HUD safe-zone guardrail and auto diff")
    sp.add_argument("x1", type=int)
    sp.add_argument("y1", type=int)
    sp.add_argument("x2", type=int)
    sp.add_argument("y2", type=int)
    sp.add_argument("--duration", type=int, default=400, help="Swipe duration in ms (recommended 350-500)")
    sp.add_argument("--wait", type=float, default=1.3, help="Seconds to wait for inertia settle (default 1.3)")
    sp.add_argument("--out", type=Path, help="Save post-action screenshot here")
    sp.add_argument("--grid", action="store_true", help="Also emit <stem>_grid.png")
    sp.add_argument("--allow-unsafe", action="store_true", help="Allow starting outside HUD-free safe drag zone")
    sp.add_argument("--no-diff", action="store_true", help="Skip before-screenshot diff check")
    sp.add_argument("--fail-on-noop", action="store_true", help="Exit with code 2 if screen did not change")

    # pan
    sp = sub.add_parser("pan", help="Pan camera in screen or isometric tile direction (+x/-x/+y/-y/ne/nw/se/sw)")
    sp.add_argument("direction", help="Camera direction: up/down/left/right/ne/nw/se/sw/+x/-x/+y/-y")
    sp.add_argument("--steps", type=int, default=1, help="Number of consecutive swipes (default 1)")
    sp.add_argument("--distance", type=int, default=700, help="Pixel drag distance per step (default 700)")
    sp.add_argument("--duration", type=int, default=400, help="Swipe duration in ms per step (default 400)")
    sp.add_argument("--wait", type=float, default=1.3, help="Seconds after final step before screenshot (default 1.3)")
    sp.add_argument("--out", type=Path, help="Save post-action screenshot here")
    sp.add_argument("--grid", action="store_true", help="Also emit <stem>_grid.png")
    sp.add_argument("--no-diff", action="store_true", help="Skip before-screenshot diff check")
    sp.add_argument("--fail-on-noop", action="store_true", help="Exit with code 2 if screen did not change")

    # grid (offline)
    sp = sub.add_parser("grid", help="Render 100px/200px coordinate grid & safe-drag box onto an existing PNG")
    sp.add_argument("input", type=Path, help="Input PNG path")
    sp.add_argument("output", type=Path, nargs="?", help="Output PNG path (default <stem>_grid.png)")
    sp.add_argument("--minor", type=int, default=100)
    sp.add_argument("--major", type=int, default=200)
    sp.add_argument("--mark", action="append", default=[], help="Crosshair mark `x,y` or `x,y:label` (repeatable)")

    # diff (offline)
    sp = sub.add_parser("diff", help="Compute full & safe-viewport diff%% between two PNGs")
    sp.add_argument("before", type=Path)
    sp.add_argument("after", type=Path)

    # presets
    sub.add_parser("presets", help="Print verified 1920x1080 HUD presets, safe drag zone, and pan directions")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)

    if args.cmd == "presets":
        print(
            json.dumps(
                {
                    "screen": [SCREEN_W, SCREEN_H],
                    "safe_drag_rect": list(SAFE_DRAG_RECT),
                    "hud_presets": {k: list(v) for k, v in HUD_PRESETS.items()},
                    "pan_directions": sorted(PAN_CAMERA_VECTORS.keys()),
                },
                indent=2,
            )
        )
        return 0

    if args.cmd == "grid":
        out = args.output or args.input.with_name(f"{args.input.stem}_grid{args.input.suffix}")
        w, h, rgba = load_rgba(args.input)
        marks = _parse_marks(args.mark)
        grid_rgba = render_grid_overlay(w, h, rgba, minor_step=args.minor, major_step=args.major, marks=marks)
        save_rgba_png(out, w, h, grid_rgba)
        print(json.dumps({"input": str(args.input), "output": str(out), "size": [w, h], "marks": len(marks)}))
        return 0

    if args.cmd == "diff":
        d = compare_png_files(args.before, args.after)
        print(json.dumps(asdict(d)))
        return 2 if d.is_noop else 0

    adb = AdbRunner(find_adb(args.adb), serial=args.serial)

    if args.cmd == "shot":
        adb.screencap_png(args.out)
        w, h, _ = load_rgba(args.out)
        res = {"action": "shot", "out": str(args.out), "size": [w, h]}
        if args.grid:
            res["grid"] = str(_write_grid_companion(args.out))
        print(json.dumps(res, ensure_ascii=False))
        return 0

    if args.cmd == "tap":
        x, y, label = resolve_point(args.target, args.y)
        return _run_with_diff(
            adb,
            lambda: adb.tap(x, y),
            wait_s=args.wait,
            out_path=args.out,
            no_diff=args.no_diff,
            with_grid=args.grid,
            fail_on_noop=args.fail_on_noop,
            marks=[(x, y, label)],
            meta={"action": "tap", "x": x, "y": y, "preset": label if label != "xy" else None},
        )

    if args.cmd == "double-tap":
        def _dtap() -> None:
            adb.tap(args.x, args.y)
            time.sleep(args.interval)
            adb.tap(args.x, args.y)

        return _run_with_diff(
            adb,
            _dtap,
            wait_s=args.wait,
            out_path=args.out,
            no_diff=args.no_diff,
            with_grid=args.grid,
            fail_on_noop=args.fail_on_noop,
            marks=[(args.x, args.y, "2x")],
            meta={"action": "double-tap", "x": args.x, "y": args.y, "interval": args.interval},
        )

    if args.cmd == "swipe":
        if not args.allow_unsafe and not is_in_safe_drag_zone(args.x1, args.y1):
            print(
                json.dumps(
                    {
                        "error": "unsafe_drag_start",
                        "start": [args.x1, args.y1],
                        "safe_drag_rect": list(SAFE_DRAG_RECT),
                        "hint": "Start inside [350..1550] x [240..820], or pass --allow-unsafe for dialog scrolling.",
                    }
                ),
                file=sys.stderr,
            )
            return 3
        if args.duration < 150:
            print(
                f"WARNING: swipe duration {args.duration}ms < 150ms may be dropped or interpreted as tap.",
                file=sys.stderr,
            )
        return _run_with_diff(
            adb,
            lambda: adb.swipe(args.x1, args.y1, args.x2, args.y2, args.duration),
            wait_s=args.wait,
            out_path=args.out,
            no_diff=args.no_diff,
            with_grid=args.grid,
            fail_on_noop=args.fail_on_noop,
            marks=[(args.x1, args.y1, "START"), (args.x2, args.y2, "END")],
            meta={
                "action": "swipe",
                "from": [args.x1, args.y1],
                "to": [args.x2, args.y2],
                "duration_ms": args.duration,
            },
        )

    if args.cmd == "pan":
        x1, y1, x2, y2 = compute_pan_swipe(args.direction, distance=args.distance)

        def _do_pan() -> None:
            for i in range(max(1, args.steps)):
                adb.swipe(x1, y1, x2, y2, args.duration)
                if i + 1 < args.steps:
                    time.sleep(0.9)

        return _run_with_diff(
            adb,
            _do_pan,
            wait_s=args.wait,
            out_path=args.out,
            no_diff=args.no_diff,
            with_grid=args.grid,
            fail_on_noop=args.fail_on_noop,
            marks=[(x1, y1, "START"), (x2, y2, "END")],
            meta={
                "action": "pan",
                "direction": args.direction,
                "steps": args.steps,
                "swipe": [x1, y1, x2, y2],
                "duration_ms": args.duration,
            },
        )

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
