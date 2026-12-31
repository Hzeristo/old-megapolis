"""ELF32 REL loader for the locally supplied, pinned 4.07 images. No .so export."""

from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
from struct import iter_unpack, pack, pack_into, unpack_from
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
SERVICE = ROOT / "rebuild/local_service"
DATA = SERVICE / "data"
PATCH = ROOT / "rebuild/native_layer/patches"
sys.path.insert(0, str(SERVICE / "tools"))
from re_query import parse_elf32_sections
from repack_apk import rewrite_native_static_hosts

GATES = 0x60000000
OBJECTS = {
    "__stack_chk_guard": 0x60400000,
    "sys_signame": 0x60410000,
    "_ctype_": 0x60420000,
    "__sF": 0x60430000,
}
JNI_CLASSES = {
    "Java_com_socialquantum_acountry_GameMain_": "",
    "Java_com_socialquantum_acountry_PlatformUI_": "PlatformUI.",
    "Java_com_socialquantum_acountry_iap_InAppPurchase_": "InAppPurchase.",
}
ABI = "lib/armeabi-v7a/libaCity.so"


def check(ok, why):
    if not ok:
        raise ValueError(why)


def text(s):
    b = s.encode("utf-8")
    return pack("<I", len(b)) + b


def sha(b):
    return hashlib.sha256(b).hexdigest()


def load_json(path):
    return json.loads(path.read_text("utf-8"))


def image(release):
    if release:
        patch = load_json(PATCH / "0013-fast-texture-load.json")
        apk = (DATA / "Megapolis_4.07_fast_texture_load_signed.apk").read_bytes()
        check(sha(apk) == patch["signed_apk_sha256"], "0013 signed APK is not the registered build")
    else:
        name = "apks/Megapolis_4.07_22480.apk"
        (entry,) = [
            e for e in load_json(ROOT / "notes/assets/SHA256.json") if e["Path"].replace("\\", "/") == name
        ]
        apk = (ROOT / name).read_bytes()
        check(sha(apk) == entry["Hash"].lower(), "original APK hash")
    with ZipFile(io.BytesIO(apk)) as f:
        so = f.read(ABI)
    if release:
        # Original location is recorded by the patch tool. Recompute the host
        # replacement when the intermediate output is available.
        before = DATA / "build-fast-texture-load/libaCity.so"
        if before.is_file() and sha(src := before.read_bytes()) == patch["combined_output_sha256"]:
            check(so == rewrite_native_static_hosts(src, "127.0.0.1:8765")[0], "unexpected repack")
    else:
        check(sha(so) == load_json(PATCH / "0000-baseline.json")["sha256"], "baseline SO hash")
    return apk, so


# Thumb entry points in src/guest.S.
LEAVES = {
    "strcmp": 0x10201,
    "strlen": 0x10241,
    "memcmp": 0x10281,
    "strcasecmp": 0x102C1,
    "div": 0x10301,
    "iswspace": 0x10341,
    "__aeabi_memclr4": 0x10381,
    "__aeabi_memcpy8": 0x103C1,
}


def relocate(b, bias, leaves=False):
    check(bias in (0x10000000, 0x50000000), "unsupported image base")
    check(b[:6] == b"\x7fELF\x01\x01" and unpack_from("<HH", b, 16) == (3, 40), "ELF32 ARM ET_DYN required")
    sh = parse_elf32_sections(b)
    (phoff,) = unpack_from("<I", b, 28)
    entsize, num = unpack_from("<HH", b, 42)
    ph = [unpack_from("<8I", b, phoff + i * entsize) for i in range(num)]
    loads = [p for p in ph if p[0] == 1]
    top = max(p[2] + p[5] for p in loads)
    check(top <= 0x04000000 and len(loads) in (2, 3), "unexpected PT_LOADs")
    mem = bytearray(top)
    maps = ["00010000-00011000 r-xp 00000000 00:00 0 [bridge]"]
    prev = 0
    for _, f, v, _, size, m, fl, align in loads:
        check(
            f + size <= len(b) and size <= m and prev <= v and fl in (5, 6) and (bias + v - f) % align == 0,
            "load range",
        )
        mem[v : v + size] = b[f : f + size]
        prev = v + m
        start = (v + bias) & ~4095
        end = (v + bias + size + 4095) & ~4095
        bss = (v + bias + m + 4095) & ~4095
        flags = "r-xp" if fl == 5 else "rw-p"
        maps.append(
            f"{start:08x}-{end:08x} {flags} {f&~4095:08x} 00:01 1 /data/app/com.socialquantum.acity/lib/arm/libaCity.so"
        )
        if bss > end:
            maps.append(f"{end:08x}-{bss:08x} {flags} 00000000 00:00 0 [anon:.bss]")
    (dynamic,) = [h for h in ph if h[0] == 2]
    tags = dict(iter_unpack("<II", b[dynamic[1] : dynamic[1] + dynamic[4]]))
    check(
        (tags[11], tags[19], tags[20]) == (16, 8, 17) and not tags.get(7) and not tags.get(12),
        "unsupported dynamic table",
    )
    init, slots = tags[25], tags[27] // 4
    check(init == sh[".init_array"].vaddr and slots * 4 == sh[".init_array"].size, "init table mismatch")
    exports, methods, imports, symbols = {}, {}, [], []
    (n,) = unpack_from("<I", mem, tags[4] + 4)
    for i in range(n):
        st, val, _, info, _, section = unpack_from("<IIIBBH", mem, tags[6] + i * 16)
        start = tags[5] + st
        name = mem[start : mem.index(0, start, tags[5] + tags[10])].decode()
        if section:
            val += 0 if section == 0xFFF1 else bias
            if name in ("JNI_OnLoad", "_ZSt15set_new_handlerPFvvE"):
                exports[name] = val
            elif name.startswith("Java_"):
                for prefix, owner in JNI_CLASSES.items():
                    if name.startswith(prefix):
                        methods[owner + name[len(prefix) :]] = val
                        break
        elif i and info & 15 == 2:
            val = GATES + 4 * len(imports) + 1
            if leaves:
                val = LEAVES.get(name, val)
            imports.append(name)
        elif name in OBJECTS:
            val = OBJECTS[name]
        else:
            check(i == 0 or info >> 4 == 2, f"unhandled symbol {name}")
            val = 0
        symbols.append(val)
    writes = 0
    (rw,) = [(v, v + m) for _, _, v, _, _, m, fl, _ in loads if fl == 6]
    for off, size in ((tags[17], tags[18]), (tags[23], tags[2])):
        for ptr, info in iter_unpack("<II", mem[off : off + size]):
            index, kind = info >> 8, info & 255
            check(rw[0] <= ptr <= rw[1] - 4 and kind in (2, 21, 22, 23), "invalid relocation")
            if kind == 23:
                check(not index, "symbolic R_ARM_RELATIVE")
                value = bias
            else:
                value = symbols[index]
            if kind in (23, 2):
                value += unpack_from("<I", mem, ptr)[0]
            pack_into("<I", mem, ptr, value & 0xFFFFFFFF)
            writes += 1
    head = unpack_from("<I", mem, init)[0]
    parts = [pack("<IIII", 0x41333201, head, len(loads), len(imports))]
    for _, _, v, _, _, m, fl, _ in loads:
        parts.extend([pack("<III", bias + v, fl, m), memoryview(mem)[v : v + m]])
    parts.extend(text(name) for name in imports)
    parts.extend(
        [
            os.urandom(4),
            pack("<5I", bias + init, slots, exports["JNI_OnLoad"], 0, exports["_ZSt15set_new_handlerPFvvE"]),
            text("\n".join(maps) + "\n"),
        ]
    )
    parts.append(pack("<I", len(methods)))
    for k, v in methods.items():
        parts.extend([text(k), pack("<I", v)])
    return b"".join(parts), dict(
        base=hex(bias),
        so_sha256=sha(b),
        slots=slots,
        relocations=writes,
        loads=len(loads),
        imports=len(imports),
        native_methods=len(methods),
    )
