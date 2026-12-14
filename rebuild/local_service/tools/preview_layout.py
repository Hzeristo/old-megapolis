"""Offline isometric layout compositor & anchor verifier for Megapolis 4.07.

Uses pure Python stdlib (`struct`, `zlib`) to:
  1. Parse `textures_2.plist` (`abba\\x03`) with 100% exact anchor (key 19) & size (key 20).
  2. Decode cached PNG sprites from `data/cdn_rev83782_asset_cache/iCity/`.
  3. Composite arbitrary Room-0 objects at `(x, y)` using Megapolis's verified
     `@2x` isometric projection (`+x = (+50, +25)`, `+y = (+50, -25)`,
     `draw_left = ox - anchor_x`, `draw_top = oy - anchor_y`).
  4. Optionally draw tile grid diamonds / road markers for 0-pixel alignment proofs.
"""

from __future__ import annotations

import os
import struct
import zlib
from pathlib import Path
from typing import Any

TILE_DX = 50
TILE_DY = 25


def _decode_v3(raw: bytes, p: int, tag: int) -> tuple[Any, int]:
    if tag == 0x40:
        cnt = raw[p]
        p += 1
        d: dict[int, Any] = {}
        for _ in range(cnt):
            k = struct.unpack_from("<H", raw, p)[0]
            p += 2
            ft = raw[p]
            p += 1
            v, p = _decode_v3(raw, p, ft)
            d[k] = v
        return d, p
    if tag == 0x80:
        cnt = struct.unpack_from("<H", raw, p)[0]
        p += 2
        d = {}
        for _ in range(cnt):
            k = struct.unpack_from("<H", raw, p)[0]
            p += 2
            ft = raw[p]
            p += 1
            v, p = _decode_v3(raw, p, ft)
            d[k] = v
        return d, p
    if tag == 0x47:
        l = raw[p]
        p += 1
        return raw[p : p + l].rstrip(b"\x00").decode("utf-8", "replace"), p + l
    if tag == 0x87:
        l = struct.unpack_from("<H", raw, p)[0]
        p += 2
        return raw[p : p + l].rstrip(b"\x00").decode("utf-8", "replace"), p + l
    if tag == 0x49:
        l = raw[p]
        p += 1
        b = raw[p : p + l]
        return (struct.unpack("<ii", b) if l == 8 else b), p + l
    if tag == 0x89:
        l = struct.unpack_from("<H", raw, p)[0]
        p += 2
        b = raw[p : p + l]
        return (struct.unpack("<ii", b) if l == 8 else b), p + l
    if tag == 0x41:
        cnt = raw[p]
        p += 1
        arr = []
        for _ in range(cnt):
            ft = raw[p]
            p += 1
            v, p = _decode_v3(raw, p, ft)
            arr.append(v)
        return arr, p
    if tag == 0x04:
        return struct.unpack_from("<i", raw, p)[0], p + 4
    if tag == 0x05:
        return struct.unpack_from("<f", raw, p)[0], p + 4
    if tag == 0x02:
        return struct.unpack_from("<H", raw, p)[0], p + 2
    if tag == 0x01:
        return raw[p], p + 1
    if tag == 0x00:
        return None, p
    if tag == 0x03:
        return raw[p] != 0, p + 1
    raise ValueError(f"Unknown abba v3 tag {tag:#x} at offset {p}")


def load_textures_plist(path: str | Path) -> dict[str, tuple[tuple[int, int], tuple[int, int]]]:
    raw = Path(path).read_bytes()
    if raw[:8] != b"abba\x03\x00\x00\x00":
        raise ValueError(f"Not an abba v3 textures plist: {path}")
    pos = 8
    n = len(raw)
    out: dict[str, tuple[tuple[int, int], tuple[int, int]]] = {}
    while pos + 2 <= n:
        rlen = struct.unpack_from("<H", raw, pos)[0]
        rec, _ = _decode_v3(raw, pos + 3, raw[pos + 2])
        name = rec.get(12, "")
        if name:
            out[name] = (rec.get(19, (0, 0)), rec.get(20, (0, 0)))
        pos += 2 + rlen
    return out


def read_png_rgba(path: str | Path) -> tuple[int, int, bytearray]:
    data = Path(path).read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"Not a PNG file: {path}")
    pos = 8
    idat = bytearray()
    plte = None
    trns = None
    w = h = bd = ct = 0
    while pos < len(data):
        ln = struct.unpack_from(">I", data, pos)[0]
        ctype = data[pos + 4 : pos + 8]
        chunk = data[pos + 8 : pos + 8 + ln]
        pos += 12 + ln
        if ctype == b"IHDR":
            w, h, bd, ct = struct.unpack(">IIBB", chunk[:10])
        elif ctype == b"PLTE":
            plte = chunk
        elif ctype == b"tRNS":
            trns = chunk
        elif ctype == b"IDAT":
            idat.extend(chunk)
        elif ctype == b"IEND":
            break
    if bd != 8:
        raise ValueError(f"Unsupported PNG bit depth {bd} in {path}")
    bpp = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ct]
    raw = zlib.decompress(bytes(idat))
    stride = w * bpp
    recon = bytearray(h * stride)
    in_pos = 0
    for y in range(h):
        ftype = raw[in_pos]
        in_pos += 1
        row_start = y * stride
        prev_start = (y - 1) * stride
        if ftype == 0:
            recon[row_start : row_start + stride] = raw[in_pos : in_pos + stride]
        elif ftype == 1:
            for x in range(stride):
                a = recon[row_start + x - bpp] if x >= bpp else 0
                recon[row_start + x] = (raw[in_pos + x] + a) & 0xFF
        elif ftype == 2:
            for x in range(stride):
                b = recon[prev_start + x] if y > 0 else 0
                recon[row_start + x] = (raw[in_pos + x] + b) & 0xFF
        elif ftype == 3:
            for x in range(stride):
                a = recon[row_start + x - bpp] if x >= bpp else 0
                b = recon[prev_start + x] if y > 0 else 0
                recon[row_start + x] = (raw[in_pos + x] + ((a + b) >> 1)) & 0xFF
        elif ftype == 4:
            for x in range(stride):
                a = recon[row_start + x - bpp] if x >= bpp else 0
                b = recon[prev_start + x] if y > 0 else 0
                c = recon[prev_start + x - bpp] if (y > 0 and x >= bpp) else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                recon[row_start + x] = (raw[in_pos + x] + pr) & 0xFF
        else:
            raise ValueError(f"Unknown PNG filter {ftype} in {path}")
        in_pos += stride
    if ct == 6:
        return w, h, recon
    rgba = bytearray(w * h * 4)
    if ct == 2:
        for i in range(w * h):
            rgba[i * 4 : i * 4 + 3] = recon[i * 3 : i * 3 + 3]
            rgba[i * 4 + 3] = 255
    elif ct == 3:
        assert plte is not None
        for i in range(w * h):
            idx = recon[i]
            rgba[i * 4 : i * 4 + 3] = plte[idx * 3 : idx * 3 + 3]
            rgba[i * 4 + 3] = trns[idx] if (trns and idx < len(trns)) else 255
    elif ct == 4:
        for i in range(w * h):
            v = recon[i * 2]
            a = recon[i * 2 + 1]
            rgba[i * 4 : i * 4 + 4] = bytes((v, v, v, a))
    elif ct == 0:
        for i in range(w * h):
            v = recon[i]
            rgba[i * 4 : i * 4 + 4] = bytes((v, v, v, 255))
    return w, h, rgba


def write_png_rgba(path: str | Path, w: int, h: int, rgba: bytearray | bytes) -> None:
    raw = bytearray()
    stride = w * 4
    for y in range(h):
        raw.append(0)
        raw.extend(rgba[y * stride : (y + 1) * stride])

    def _chunk(ctype: bytes, body: bytes) -> bytes:
        c = ctype + body
        return struct.pack(">I", len(body)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw), 6)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(
        b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")
    )


def tile_to_px(x: float, y: float) -> tuple[int, int]:
    """Convert Megapolis tile `(x, y)` to `@2x` world pixels.

    Verified from `1x1..5x5_foundation_*` and live screenshots:
      +x -> (+50, +25) (down-right)
      +y -> (+50, -25) (up-right)
    """
    return int(round((x + y) * TILE_DX)), int(round((x - y) * TILE_DY))


def blit_rgba(
    dst: bytearray,
    dw: int,
    dh: int,
    src: bytearray | bytes,
    sw: int,
    sh: int,
    dx: int,
    dy: int,
) -> None:
    x0 = max(0, dx)
    y0 = max(0, dy)
    x1 = min(dw, dx + sw)
    y1 = min(dh, dy + sh)
    if x0 >= x1 or y0 >= y1:
        return
    for y in range(y0, y1):
        sy = y - dy
        drow = (y * dw + x0) * 4
        srow = (sy * sw + (x0 - dx)) * 4
        for _ in range(x1 - x0):
            sa = src[srow + 3]
            if sa == 255:
                dst[drow : drow + 4] = src[srow : srow + 4]
            elif sa > 0:
                ia = 255 - sa
                dst[drow] = (src[srow] * sa + dst[drow] * ia) // 255
                dst[drow + 1] = (src[srow + 1] * sa + dst[drow + 1] * ia) // 255
                dst[drow + 2] = (src[srow + 2] * sa + dst[drow + 2] * ia) // 255
                dst[drow + 3] = min(255, sa + (dst[drow + 3] * ia) // 255)
            drow += 4
            srow += 4


def draw_line(
    buf: bytearray, w: int, h: int, x0: int, y0: int, x1: int, y1: int, col: tuple[int, int, int, int]
) -> None:
    dx = abs(x1 - x0)
    dy = abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx - dy
    cbytes = bytes(col)
    while True:
        if 0 <= x0 < w and 0 <= y0 < h:
            o = (y0 * w + x0) * 4
            buf[o : o + 4] = cbytes
        if x0 == x1 and y0 == y1:
            break
        e2 = 2 * err
        if e2 > -dy:
            err -= dy
            x0 += sx
        if e2 < dx:
            err += dx
            y0 += sy


def fill_diamond(
    buf: bytearray,
    w: int,
    h: int,
    cx: int,
    cy: int,
    tx: int,
    ty: int,
    tw: int,
    th: int,
    fill_col: tuple[int, int, int, int] | None = None,
    border_col: tuple[int, int, int, int] | None = None,
) -> None:
    p0 = tile_to_px(tx, ty)
    p1 = tile_to_px(tx + tw, ty)
    p2 = tile_to_px(tx + tw, ty + th)
    p3 = tile_to_px(tx, ty + th)
    pts = [(p[0] - cx, p[1] - cy) for p in (p0, p1, p2, p3)]
    if fill_col is not None:
        # Simple scanline fill for convex quad
        ys = [p[1] for p in pts]
        ymin = max(0, min(ys))
        ymax = min(h - 1, max(ys))
        edges = [(pts[i], pts[(i + 1) % 4]) for i in range(4)]
        fr, fg, fb, fa = fill_col
        ia = 255 - fa
        for y in range(ymin, ymax + 1):
            xs: list[float] = []
            for (ax, ay), (bx, by) in edges:
                if (ay <= y < by) or (by <= y < ay):
                    xs.append(ax + (y - ay) * (bx - ax) / (by - ay))
            if len(xs) >= 2:
                x0 = max(0, int(min(xs)))
                x1 = min(w - 1, int(max(xs)))
                for x in range(x0, x1 + 1):
                    o = (y * w + x) * 4
                    if fa == 255:
                        buf[o : o + 4] = bytes(fill_col)
                    else:
                        buf[o] = (fr * fa + buf[o] * ia) // 255
                        buf[o + 1] = (fg * fa + buf[o + 1] * ia) // 255
                        buf[o + 2] = (fb * fa + buf[o + 2] * ia) // 255
                        buf[o + 3] = 255
    if border_col is not None:
        for i in range(4):
            a = pts[i]
            b = pts[(i + 1) % 4]
            draw_line(buf, w, h, a[0], a[1], b[0], b[1], border_col)


def render_scene(
    plist: dict[str, tuple[tuple[int, int], tuple[int, int]]],
    cache_dir: str | Path,
    sprites: list[tuple[str, float, float]],
    out_path: str | Path,
    roads: list[tuple[int, int]] | None = None,
    footprints: list[tuple[int, int, int, int, tuple[int, int, int, int]]] | None = None,
    padding: int = 80,
    bg_color: tuple[int, int, int, int] = (118, 176, 72, 255),
) -> dict[str, Any]:
    """Render `(texture_name, tile_x, tile_y)` sprites in exact painter order."""
    cache = Path(cache_dir)
    loaded: list[tuple[str, int, int, int, int, bytearray]] = []
    min_x = 10**9
    min_y = 10**9
    max_x = -10**9
    max_y = -10**9

    for name, tx, ty in sprites:
        png_path = cache / f"{name}.png"
        if not png_path.exists():
            raise FileNotFoundError(f"Missing cached texture PNG: {png_path}")
        if name not in plist:
            raise KeyError(f"Texture {name!r} missing from textures_2.plist")
        (ax, ay), _ = plist[name]
        sw, sh, rgba = read_png_rgba(png_path)
        ox, oy = tile_to_px(tx, ty)
        dx = ox - ax
        dy = oy - ay
        loaded.append((name, dx, dy, sw, sh, rgba))
        min_x = min(min_x, dx)
        min_y = min(min_y, dy)
        max_x = max(max_x, dx + sw)
        max_y = max(max_y, dy + sh)

    if roads:
        for rx, ry in roads:
            for corner in ((rx, ry), (rx + 1, ry), (rx, ry + 1), (rx + 1, ry + 1)):
                px, py = tile_to_px(*corner)
                min_x = min(min_x, px)
                min_y = min(min_y, py)
                max_x = max(max_x, px)
                max_y = max(max_y, py)

    cx = min_x - padding
    cy = min_y - padding
    cw = max_x - min_x + 2 * padding
    ch = max_y - min_y + 2 * padding
    canvas = bytearray(bytes(bg_color) * (cw * ch))

    if roads:
        for rx, ry in roads:
            fill_diamond(
                canvas, cw, ch, cx, cy, rx, ry, 1, 1,
                fill_col=(72, 76, 82, 255),
                border_col=(220, 220, 120, 255),
            )

    for name, dx, dy, sw, sh, rgba in loaded:
        blit_rgba(canvas, cw, ch, rgba, sw, sh, dx - cx, dy - cy)

    if footprints:
        for fx, fy, fw, fh, col in footprints:
            fill_diamond(canvas, cw, ch, cx, cy, fx, fy, fw, fh, fill_col=None, border_col=col)

    write_png_rgba(out_path, cw, ch, canvas)
    return {"width": cw, "height": ch, "origin": (cx, cy), "count": len(loaded)}
