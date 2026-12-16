#!/usr/bin/env python3
"""Reusable offline reverse-engineering index & query CLI for Megapolis 4.07 `libaCity.so`.

Builds a local SQLite index (`analysis/runtime/libaCity_407_index.db`, gitignored)
from the stripped ARMv7/Thumb-2 ELF binary using pure Python stdlib + NDK LLVM tools,
and pairs it with the git-tracked verified symbol map (`native_symbols_407.json`).

Commands:
  build                 Build or rebuild the SQLite index from libaCity.so
  stats                 Show index & verified symbol counts
  str <query>           Search .rodata strings and list code xrefs + enclosing functions
  class <query>         Search C++ RTTI classes, inheritance, vtables, and ctor/dtor xrefs
  sym <query>           Search verified symbols + ELF dynamic symbols
  xref <addr>           Find code/vtable references to an address (string, vtable, or func)
  func <addr>           Inspect enclosing function: bounds, vtable owners, strings & vtables used
  disasm <addr|name>    Thumb-2 disassembly annotated with resolved strings, vtables & calls
  annotate <addr> <nm>  Persistently record a verified function/note into native_symbols_407.json
"""
from __future__ import annotations

import argparse
import bisect
import json
import re
import sqlite3
import struct
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_SO = REPO_ROOT / "analysis" / "runtime" / "native-baseline" / "libaCity.so"
DEFAULT_INDEX_DB = REPO_ROOT / "analysis" / "runtime" / "libaCity_407_index.db"
DEFAULT_SYMBOLS_JSON = Path(__file__).resolve().with_name("native_symbols_407.json")
NDK_LLVM_BIN = Path(r"D:\Android\Sdk\ndk\21.4.7075529\toolchains\llvm\prebuilt\windows-x86_64\bin")

INDEX_SCHEMA_VERSION = 1
R_ARM_ABS32 = 2
R_ARM_RELATIVE = 23

# C-speed regex matching 16-bit Thumb `add rD, pc`:
#   low regs r0..r7: 0x4478..0x447f  -> bytes \x78..\x7f \x44
#   hi regs  r8..r14: 0x44f8..0x44fe -> bytes \xf8..\xfe \x44
_ADD_PC_RE = re.compile(rb"[\x78-\x7f\xf8-\xfe]\x44")
_RODATA_STR_RE = re.compile(rb"[\x20-\x7e]{2,}\x00")
_OBJDUMP_LINE_RE = re.compile(r"^\s*([0-9a-fA-F]+):\s+([0-9a-fA-F ]+?)\s*\t+([a-zA-Z0-9_.]+)(?:\s+(.*))?$")
_BRANCH_OFFSET_RE = re.compile(r"#(-?\d+)")


@dataclass(frozen=True)
class ElfSection:
    name: str
    sh_type: int
    flags: int
    vaddr: int
    offset: int
    size: int
    link: int
    entsize: int


def parse_hex_addr(raw: str) -> int:
    text = raw.strip()
    if text.lower().startswith("0x"):
        return int(text, 16)
    return int(text, 16)


def parse_elf32_sections(blob: bytes) -> dict[str, ElfSection]:
    if blob[:4] != b"\x7fELF" or blob[4] != 1 or blob[5] != 1:
        raise ValueError("Expected 32-bit little-endian ELF binary")
    shoff = struct.unpack_from("<I", blob, 32)[0]
    shentsize, shnum, shstrndx = struct.unpack_from("<HHH", blob, 46)
    shstr_off = struct.unpack_from("<I", blob, shoff + shstrndx * shentsize + 16)[0]
    sections: dict[str, ElfSection] = {}
    for idx in range(shnum):
        sh_name, sh_type, sh_flags, sh_addr, sh_offset, sh_size, sh_link, _info, _align, sh_entsize = (
            struct.unpack_from("<10I", blob, shoff + idx * shentsize)
        )
        end = blob.find(b"\x00", shstr_off + sh_name)
        name = blob[shstr_off + sh_name : end].decode("ascii", "replace")
        if name:
            sections[name] = ElfSection(
                name=name,
                sh_type=sh_type,
                flags=sh_flags,
                vaddr=sh_addr,
                offset=sh_offset,
                size=sh_size,
                link=sh_link,
                entsize=sh_entsize,
            )
    return sections


def prel31(field_vaddr: int, word: int) -> int:
    val = word & 0x7FFFFFFF
    if val & 0x40000000:
        val -= 0x80000000
    return (field_vaddr + val) & 0xFFFFFFFF


def batch_demangle(names: list[str]) -> dict[str, str]:
    """Batch-demangle C++ Itanium symbols via NDK c++filt (falls back to raw names)."""
    if not names:
        return {}
    unique = list(dict.fromkeys(names))
    cxxfilt = None
    for candidate in ("arm-linux-androideabi-c++filt.exe", "llvm-cxxfilt.exe"):
        path = NDK_LLVM_BIN / candidate
        if path.is_file():
            cxxfilt = path
            break
    if cxxfilt is None:
        return {n: n for n in unique}
    result: dict[str, str] = {}
    chunk_size = 4000
    for i in range(0, len(unique), chunk_size):
        chunk = unique[i : i + chunk_size]
        payload = ("\n".join(chunk) + "\n").encode("utf-8", "replace")
        proc = subprocess.run(
            [str(cxxfilt), "-n"],
            input=payload,
            capture_output=True,
            check=False,
        )
        if proc.returncode != 0:
            for n in chunk:
                result[n] = n
            continue
        lines = proc.stdout.decode("utf-8", "replace").splitlines()
        if len(lines) != len(chunk):
            for n in chunk:
                result[n] = n
            continue
        for src, dem in zip(chunk, lines):
            result[src] = dem.strip() or src
    return result


def read_cstr(blob: bytes, offset: int, max_len: int = 512) -> str:
    if offset < 0 or offset >= len(blob):
        return ""
    end = blob.find(b"\x00", offset, min(len(blob), offset + max_len))
    if end == -1:
        end = min(len(blob), offset + max_len)
    return blob[offset:end].decode("utf-8", "replace")


def load_verified_symbols(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"binary": {"name": "libaCity.so"}, "symbols": []}
    return json.loads(path.read_text(encoding="utf-8"))


def save_verified_symbols(path: Path, data: dict[str, Any]) -> None:
    data["symbols"] = sorted(
        data.get("symbols", []),
        key=lambda item: parse_hex_addr(str(item["addr"])),
    )
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def verified_by_addr(path: Path) -> dict[int, dict[str, Any]]:
    data = load_verified_symbols(path)
    out: dict[int, dict[str, Any]] = {}
    for sym in data.get("symbols", []):
        out[parse_hex_addr(str(sym["addr"])) & ~1] = sym
    return out


def _init_index_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        PRAGMA journal_mode = OFF;
        PRAGMA synchronous = OFF;
        PRAGMA temp_store = MEMORY;

        DROP TABLE IF EXISTS meta;
        DROP TABLE IF EXISTS sections;
        DROP TABLE IF EXISTS functions;
        DROP TABLE IF EXISTS dynsyms;
        DROP TABLE IF EXISTS rtti_classes;
        DROP TABLE IF EXISTS vtables;
        DROP TABLE IF EXISTS vtable_slots;
        DROP TABLE IF EXISTS strings;
        DROP TABLE IF EXISTS xrefs;

        CREATE TABLE meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE sections (
            name TEXT PRIMARY KEY,
            sh_type INTEGER NOT NULL,
            vaddr INTEGER NOT NULL,
            file_offset INTEGER NOT NULL,
            size INTEGER NOT NULL
        );

        CREATE TABLE functions (
            start_addr INTEGER PRIMARY KEY,
            end_addr INTEGER NOT NULL
        );

        CREATE TABLE dynsyms (
            sym_idx INTEGER PRIMARY KEY,
            addr INTEGER NOT NULL,
            size INTEGER NOT NULL,
            name TEXT NOT NULL,
            demangled TEXT NOT NULL,
            bind_type INTEGER NOT NULL
        );
        CREATE INDEX idx_dynsyms_addr ON dynsyms(addr);
        CREATE INDEX idx_dynsyms_demangled ON dynsyms(demangled);

        CREATE TABLE rtti_classes (
            ti_addr INTEGER PRIMARY KEY,
            kind TEXT NOT NULL,
            mangled TEXT NOT NULL,
            demangled TEXT NOT NULL,
            name_addr INTEGER NOT NULL,
            bases_json TEXT NOT NULL
        );
        CREATE INDEX idx_rtti_demangled ON rtti_classes(demangled);

        CREATE TABLE vtables (
            vtable_addr INTEGER PRIMARY KEY,
            ti_addr INTEGER NOT NULL,
            offset_to_top INTEGER NOT NULL,
            slot_count INTEGER NOT NULL
        );
        CREATE INDEX idx_vtables_ti ON vtables(ti_addr);

        CREATE TABLE vtable_slots (
            vtable_addr INTEGER NOT NULL,
            slot_index INTEGER NOT NULL,
            func_addr INTEGER NOT NULL,
            is_pure INTEGER NOT NULL,
            PRIMARY KEY (vtable_addr, slot_index)
        );
        CREATE INDEX idx_vtable_slots_func ON vtable_slots(func_addr);

        CREATE TABLE strings (
            addr INTEGER PRIMARY KEY,
            end_addr INTEGER NOT NULL,
            text TEXT NOT NULL
        );

        CREATE TABLE xrefs (
            code_addr INTEGER NOT NULL,
            func_start INTEGER NOT NULL,
            target_addr INTEGER NOT NULL,
            kind TEXT NOT NULL
        );
        CREATE INDEX idx_xrefs_target ON xrefs(target_addr);
        CREATE INDEX idx_xrefs_func ON xrefs(func_start);
        CREATE INDEX idx_xrefs_code ON xrefs(code_addr);
        """
    )


def build_index(so_path: Path, db_path: Path) -> None:
    t0 = time.perf_counter()
    if not so_path.is_file():
        raise FileNotFoundError(f"libaCity.so not found: {so_path}")

    blob = so_path.read_bytes()
    sections = parse_elf32_sections(blob)
    text_sec = sections[".text"]
    rodata_sec = sections[".rodata"]
    relro_sec = sections[".data.rel.ro"]
    exidx_sec = sections[".ARM.exidx"]
    dynsym_sec = sections[".dynsym"]
    dynstr_sec = sections[".dynstr"]
    reldyn_sec = sections[".rel.dyn"]

    def vaddr_to_off(vaddr: int) -> int | None:
        for sec in sections.values():
            if sec.size and sec.vaddr <= vaddr < sec.vaddr + sec.size:
                return sec.offset + (vaddr - sec.vaddr)
        return None

    # 1. Functions from .ARM.exidx
    exidx_bytes = blob[exidx_sec.offset : exidx_sec.offset + exidx_sec.size]
    raw_starts: set[int] = set()
    text_end = text_sec.vaddr + text_sec.size
    for off in range(0, len(exidx_bytes) - 7, 8):
        word = struct.unpack_from("<I", exidx_bytes, off)[0]
        fn_addr = prel31(exidx_sec.vaddr + off, word) & ~1
        if text_sec.vaddr <= fn_addr < text_end:
            raw_starts.add(fn_addr)
    func_starts = sorted(raw_starts)
    func_rows = [
        (func_starts[i], func_starts[i + 1] if i + 1 < len(func_starts) else text_end)
        for i in range(len(func_starts))
    ]

    def find_func_start(addr: int) -> int:
        idx = bisect.bisect_right(func_starts, addr) - 1
        return func_starts[idx] if idx >= 0 else 0

    # 2. Dynamic symbols (.dynsym + .dynstr)
    sym_count = dynsym_sec.size // 16
    raw_syms: list[tuple[int, int, int, str, int]] = []
    sym_val_by_idx: dict[int, int] = {}
    sym_idx_by_name: dict[str, int] = {}
    for idx in range(sym_count):
        st_name, st_value, st_size, st_info, _other, _shndx = struct.unpack_from(
            "<IIIBBH", blob, dynsym_sec.offset + idx * 16
        )
        name = read_cstr(blob, dynstr_sec.offset + st_name, 512)
        sym_val_by_idx[idx] = st_value
        if name:
            sym_idx_by_name[name] = idx
            raw_syms.append((idx, st_value, st_size, name, st_info))

    demangled_dynsyms = batch_demangle([s[3] for s in raw_syms if s[3].startswith("_Z")])
    dynsym_rows = [
        (idx, val, sz, name, demangled_dynsyms.get(name, name), info)
        for idx, val, sz, name, info in raw_syms
    ]

    # 3. Parse .rel.dyn for R_ARM_ABS32 and R_ARM_RELATIVE
    relro_start = relro_sec.vaddr
    relro_end = relro_sec.vaddr + relro_sec.size
    rodata_start = rodata_sec.vaddr
    rodata_end = rodata_sec.vaddr + rodata_sec.size

    ti_sym_kinds = {
        sym_idx_by_name.get("_ZTVN10__cxxabiv117__class_type_infoE", -1): "class",
        sym_idx_by_name.get("_ZTVN10__cxxabiv120__si_class_type_infoE", -1): "si",
        sym_idx_by_name.get("_ZTVN10__cxxabiv121__vmi_class_type_infoE", -1): "vmi",
    }
    pure_virtual_sym_idx = sym_idx_by_name.get("__cxa_pure_virtual", -1)
    pure_virtual_addr = sym_val_by_idx.get(pure_virtual_sym_idx, 0) & ~1

    rtti_entries: list[tuple[int, str]] = []
    abs_reloc_sym: dict[int, int] = {}
    pure_virtual_locs: set[int] = set()
    rel_locs: set[int] = set()

    for off in range(reldyn_sec.offset, reldyn_sec.offset + reldyn_sec.size, 8):
        r_offset, r_info = struct.unpack_from("<II", blob, off)
        r_type = r_info & 0xFF
        r_sym = r_info >> 8
        if r_type == R_ARM_RELATIVE:
            if relro_start <= r_offset < relro_end:
                rel_locs.add(r_offset)
        elif r_type == R_ARM_ABS32:
            if relro_start <= r_offset < relro_end:
                abs_reloc_sym[r_offset] = r_sym
                kind = ti_sym_kinds.get(r_sym)
                if kind is not None:
                    rtti_entries.append((r_offset, kind))
                elif r_sym == pure_virtual_sym_idx:
                    pure_virtual_locs.add(r_offset)

    relro_delta = relro_sec.vaddr - relro_sec.offset

    def read_relro_u32(vaddr: int) -> int:
        return struct.unpack_from("<I", blob, vaddr - relro_delta)[0]

    def read_relro_i32(vaddr: int) -> int:
        return struct.unpack_from("<i", blob, vaddr - relro_delta)[0]

    # 4. Resolve all C++ RTTI classes (`_ZTI*`)
    rtti_raw: list[tuple[int, str, str, int, list[int]]] = []
    ti_addr_set: set[int] = set()
    mangled_to_demangle: list[str] = []

    for ti_addr, kind in rtti_entries:
        if ti_addr + 8 > relro_end:
            continue
        name_addr = read_relro_u32(ti_addr + 4)
        if not (rodata_start <= name_addr < rodata_end):
            continue
        name_off = name_addr - rodata_sec.vaddr + rodata_sec.offset
        zts_name = read_cstr(blob, name_off, 512)
        if not zts_name:
            continue
        bases: list[int] = []
        if kind == "si" and ti_addr + 12 <= relro_end:
            base_ptr = read_relro_u32(ti_addr + 8)
            if base_ptr:
                bases.append(base_ptr)
        elif kind == "vmi" and ti_addr + 16 <= relro_end:
            base_count = read_relro_u32(ti_addr + 12)
            if 0 < base_count <= 32 and ti_addr + 16 + base_count * 8 <= relro_end:
                for bi in range(base_count):
                    bp = read_relro_u32(ti_addr + 16 + bi * 8)
                    if bp:
                        bases.append(bp)
        ti_addr_set.add(ti_addr)
        mangled_to_demangle.append("_ZTS" + zts_name)
        rtti_raw.append((ti_addr, kind, zts_name, name_addr, bases))

    demangled_zts = batch_demangle(mangled_to_demangle)
    rtti_rows: list[tuple[int, str, str, str, int, str]] = []
    for ti_addr, kind, zts_name, name_addr, bases in rtti_raw:
        dem = demangled_zts.get("_ZTS" + zts_name, zts_name)
        if dem.startswith("typeinfo name for "):
            dem = dem[len("typeinfo name for ") :]
        rtti_rows.append((ti_addr, kind, zts_name, dem, name_addr, json.dumps(bases)))

    # 5. Scan `.data.rel.ro` for all vtables referencing a known `_ZTI*`
    vtable_rows: list[tuple[int, int, int, int]] = []
    vtable_slot_rows: list[tuple[int, int, int, int]] = []
    vtable_addr_set: set[int] = set()

    for vaddr in range(relro_start + 4, relro_end - 8, 4):
        if vaddr not in rel_locs:
            continue
        ptr = read_relro_u32(vaddr)
        if ptr not in ti_addr_set:
            continue
        # Ensure we didn't accidentally match a base_type pointer inside a `_ZTI*` struct!
        # In a vtable: [vaddr - 4] = offset_to_top (non-relocated small int <= 0),
        #              [vaddr]     = typeinfo pointer (relocated),
        #              [vaddr + 4] = first virtual method (in .text or __cxa_pure_virtual).
        off_top_addr = vaddr - 4
        if off_top_addr in rel_locs or off_top_addr in abs_reloc_sym:
            continue
        offset_to_top = read_relro_i32(off_top_addr)
        if offset_to_top > 0 or offset_to_top < -65536:
            continue

        slots: list[tuple[int, int, int]] = []
        cursor = vaddr + 4
        slot_idx = 0
        while cursor + 4 <= relro_end and slot_idx < 512:
            if cursor in pure_virtual_locs:
                slots.append((slot_idx, pure_virtual_addr, 1))
            elif cursor in rel_locs:
                raw_fn = read_relro_u32(cursor)
                fn_clean = raw_fn & ~1
                if text_sec.vaddr <= fn_clean < text_end:
                    slots.append((slot_idx, fn_clean, 0))
                else:
                    break
            elif cursor in abs_reloc_sym:
                sym_idx = abs_reloc_sym[cursor]
                sym_val = sym_val_by_idx.get(sym_idx, 0) & ~1
                if text_sec.vaddr <= sym_val < text_end:
                    slots.append((slot_idx, sym_val, 0))
                else:
                    break
            else:
                break
            cursor += 4
            slot_idx += 1

        if not slots:
            continue
        vtable_addr = vaddr - 4  # Canonical `_ZTV*` start (object vptr is vtable_addr + 8)
        vtable_addr_set.add(vtable_addr)
        vtable_rows.append((vtable_addr, ptr, offset_to_top, len(slots)))
        for s_idx, fn_addr, is_pure in slots:
            vtable_slot_rows.append((vtable_addr, s_idx, fn_addr, is_pure))

    # 6. Extract all `.rodata` printable C strings (len >= 4)
    rodata_bytes = blob[rodata_sec.offset : rodata_sec.offset + rodata_sec.size]
    string_rows: list[tuple[int, int, str]] = []
    string_starts: list[int] = []
    string_ends: list[int] = []
    for m in _RODATA_STR_RE.finditer(rodata_bytes):
        s_addr = rodata_start + m.start()
        s_end = rodata_start + m.end() - 1
        text = m.group()[:-1].decode("ascii", "replace")
        string_rows.append((s_addr, s_end, text))
        string_starts.append(s_addr)
        string_ends.append(s_end)

    def resolve_rodata_string_start(addr: int) -> int | None:
        idx = bisect.bisect_right(string_starts, addr) - 1
        if idx >= 0 and string_starts[idx] <= addr < string_ends[idx]:
            return string_starts[idx]
        return None

    # 7. Fast full-binary Thumb-2 PIC xref scan (`ldr.n` / `ldr.w` literal + `add rD, pc`)
    text_bytes = blob[text_sec.offset : text_sec.offset + text_sec.size]
    text_vaddr = text_sec.vaddr
    text_len = len(text_bytes)
    xref_rows: list[tuple[int, int, int, str]] = []

    for m in _ADD_PC_RE.finditer(text_bytes):
        add_off = m.start()
        if add_off & 1:
            continue
        b0 = text_bytes[add_off]
        reg = (b0 & 7) + (8 if b0 >= 0xF8 else 0)
        add_vaddr = text_vaddr + add_off

        # Look backwards up to 16 bytes for the matching literal load into `reg`.
        found_target: tuple[int, int] | None = None
        for back in range(2, 18, 2):
            ldr_off = add_off - back
            if ldr_off < 0:
                break
            # Check 32-bit `ldr.w rD, [pc, #±imm12]` starting at `ldr_off - 2` if back >= 4
            if ldr_off + 4 <= add_off:
                hw1, hw2 = struct.unpack_from("<HH", text_bytes, ldr_off)
                if hw1 in (0xF8DF, 0xF85F) and ((hw2 >> 12) & 0xF) == reg:
                    imm12 = hw2 & 0xFFF
                    ldr_vaddr = text_vaddr + ldr_off
                    base_pc = (ldr_vaddr + 4) & ~3
                    lit_vaddr = base_pc + imm12 if hw1 == 0xF8DF else base_pc - imm12
                    lit_off = lit_vaddr - text_vaddr
                    if 0 <= lit_off <= text_len - 4:
                        delta = struct.unpack_from("<i", text_bytes, lit_off)[0]
                        target = (add_vaddr + 4 + delta) & 0xFFFFFFFF
                        found_target = (ldr_vaddr, target)
                        break
            # Check 16-bit `ldr rD, [pc, #imm8*4]` (r0..r7 only)
            if reg < 8:
                hw = struct.unpack_from("<H", text_bytes, ldr_off)[0]
                if (hw & 0xF800) == 0x4800 and ((hw >> 8) & 7) == reg:
                    # Make sure `ldr_off` isn't the second halfword of a 32-bit instruction
                    # unless it matches cleanly; false positives are filtered by target section.
                    imm = (hw & 0xFF) << 2
                    ldr_vaddr = text_vaddr + ldr_off
                    lit_vaddr = ((ldr_vaddr + 4) & ~3) + imm
                    lit_off = lit_vaddr - text_vaddr
                    if 0 <= lit_off <= text_len - 4:
                        delta = struct.unpack_from("<i", text_bytes, lit_off)[0]
                        target = (add_vaddr + 4 + delta) & 0xFFFFFFFF
                        found_target = (ldr_vaddr, target)
                        break

        if found_target is None:
            continue
        code_vaddr, target_vaddr = found_target
        if rodata_start <= target_vaddr < rodata_end:
            s_start = resolve_rodata_string_start(target_vaddr)
            if s_start is not None:
                xref_rows.append((code_vaddr, find_func_start(code_vaddr), s_start, "str"))
        elif relro_start <= target_vaddr < relro_end:
            # Normalize object vptr (`vtable + 8`) back to canonical `vtable_addr` if matched.
            if target_vaddr in vtable_addr_set:
                xref_rows.append((code_vaddr, find_func_start(code_vaddr), target_vaddr, "vtable"))
            elif (target_vaddr - 8) in vtable_addr_set:
                xref_rows.append((code_vaddr, find_func_start(code_vaddr), target_vaddr - 8, "vtable"))
            elif target_vaddr in ti_addr_set:
                xref_rows.append((code_vaddr, find_func_start(code_vaddr), target_vaddr, "rtti"))

    # 8. Write SQLite index atomically
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_db = db_path.with_suffix(".db.tmp")
    if tmp_db.exists():
        tmp_db.unlink()
    conn = sqlite3.connect(tmp_db)
    try:
        _init_index_schema(conn)
        conn.executemany(
            "INSERT INTO meta(key, value) VALUES (?, ?)",
            [
                ("schema_version", str(INDEX_SCHEMA_VERSION)),
                ("so_path", str(so_path)),
                ("so_size", str(len(blob))),
                ("built_at", time.strftime("%Y-%m-%d %H:%M:%S")),
            ],
        )
        conn.executemany(
            "INSERT INTO sections(name, sh_type, vaddr, file_offset, size) VALUES (?, ?, ?, ?, ?)",
            [(s.name, s.sh_type, s.vaddr, s.offset, s.size) for s in sections.values()],
        )
        conn.executemany("INSERT INTO functions(start_addr, end_addr) VALUES (?, ?)", func_rows)
        conn.executemany(
            "INSERT INTO dynsyms(sym_idx, addr, size, name, demangled, bind_type) VALUES (?, ?, ?, ?, ?, ?)",
            dynsym_rows,
        )
        conn.executemany(
            "INSERT INTO rtti_classes(ti_addr, kind, mangled, demangled, name_addr, bases_json) VALUES (?, ?, ?, ?, ?, ?)",
            rtti_rows,
        )
        conn.executemany(
            "INSERT INTO vtables(vtable_addr, ti_addr, offset_to_top, slot_count) VALUES (?, ?, ?, ?)",
            vtable_rows,
        )
        conn.executemany(
            "INSERT INTO vtable_slots(vtable_addr, slot_index, func_addr, is_pure) VALUES (?, ?, ?, ?)",
            vtable_slot_rows,
        )
        conn.executemany("INSERT INTO strings(addr, end_addr, text) VALUES (?, ?, ?)", string_rows)
        conn.executemany(
            "INSERT INTO xrefs(code_addr, func_start, target_addr, kind) VALUES (?, ?, ?, ?)",
            xref_rows,
        )
        conn.commit()
    finally:
        conn.close()
    tmp_db.replace(db_path)

    elapsed = time.perf_counter() - t0
    print(
        f"Built {db_path} in {elapsed:.2f}s | "
        f"funcs={len(func_rows):,} dynsyms={len(dynsym_rows):,} "
        f"rtti={len(rtti_rows):,} vtables={len(vtable_rows):,} "
        f"vslots={len(vtable_slot_rows):,} strings={len(string_rows):,} xrefs={len(xref_rows):,}"
    )


def open_index(so_path: Path, db_path: Path) -> sqlite3.Connection:
    if not db_path.is_file():
        print(f"Index not found at {db_path}; building once...", file=sys.stderr)
        build_index(so_path, db_path)
    return sqlite3.connect(db_path)


def label_for_func(
    conn: sqlite3.Connection,
    verified: dict[int, dict[str, Any]],
    addr: int,
) -> str:
    clean = addr & ~1
    if clean in verified:
        return f"[VERIFIED] {verified[clean]['name']}"
    row = conn.execute(
        "SELECT demangled FROM dynsyms WHERE addr IN (?, ?) LIMIT 1",
        (clean, clean | 1),
    ).fetchone()
    if row:
        return row[0]
    owners = conn.execute(
        """
        SELECT DISTINCT rc.demangled, vs.slot_index
        FROM vtable_slots vs
        JOIN vtables vt ON vt.vtable_addr = vs.vtable_addr
        JOIN rtti_classes rc ON rc.ti_addr = vt.ti_addr
        WHERE vs.func_addr = ?
        LIMIT 3
        """,
        (clean,),
    ).fetchall()
    if owners:
        return " | ".join(f"{cls}::vfunc[{idx}]" for cls, idx in owners)
    return ""


def cmd_stats(conn: sqlite3.Connection, symbols_path: Path) -> None:
    meta = dict(conn.execute("SELECT key, value FROM meta").fetchall())
    print("=== libaCity.so 4.07 Offline RE Index ===")
    for k in ("so_path", "so_size", "built_at"):
        if k in meta:
            print(f"  {k}: {meta[k]}")
    for tbl in ("functions", "dynsyms", "rtti_classes", "vtables", "vtable_slots", "strings", "xrefs"):
        cnt = conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
        print(f"  {tbl:14s}: {cnt:,}")
    vdata = load_verified_symbols(symbols_path)
    print(f"  verified_syms : {len(vdata.get('symbols', [])):,} ({symbols_path.name})")


def cmd_str(conn: sqlite3.Connection, symbols_path: Path, query: str, limit: int, exact: bool) -> None:
    verified = verified_by_addr(symbols_path)
    if exact:
        rows = conn.execute(
            "SELECT addr, text FROM strings WHERE text = ? ORDER BY addr LIMIT ?",
            (query, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT addr, text FROM strings WHERE LOWER(text) LIKE ? ORDER BY LENGTH(text), addr LIMIT ?",
            (f"%{query.lower()}%", limit),
        ).fetchall()
    if not rows:
        print(f"No .rodata strings matching {query!r}.")
        return
    for addr, text in rows:
        preview = text if len(text) <= 110 else text[:107] + "..."
        xrefs = conn.execute(
            "SELECT code_addr, func_start FROM xrefs WHERE target_addr = ? AND kind = 'str' ORDER BY code_addr LIMIT 12",
            (addr,),
        ).fetchall()
        print(f"0x{addr:08x} ({len(xrefs)} xrefs)  {preview!r}")
        for code_addr, fn_start in xrefs:
            lbl = label_for_func(conn, verified, fn_start)
            suffix = f"  {lbl}" if lbl else ""
            print(f"    <- code 0x{code_addr:08x} in func 0x{fn_start:08x}{suffix}")


def cmd_class(conn: sqlite3.Connection, symbols_path: Path, query: str, limit: int, show_slots: bool) -> None:
    verified = verified_by_addr(symbols_path)
    rows = conn.execute(
        "SELECT ti_addr, kind, mangled, demangled, bases_json FROM rtti_classes WHERE LOWER(demangled) LIKE ? ORDER BY LENGTH(demangled), ti_addr LIMIT ?",
        (f"%{query.lower()}%", limit),
    ).fetchall()
    if not rows:
        print(f"No RTTI classes matching {query!r}.")
        return
    expand_slots = show_slots or len(rows) <= 3
    for ti_addr, kind, _mangled, demangled, bases_json in rows:
        bases = json.loads(bases_json)
        base_names: list[str] = []
        for b_ti in bases:
            brow = conn.execute("SELECT demangled FROM rtti_classes WHERE ti_addr = ?", (b_ti,)).fetchone()
            base_names.append(brow[0] if brow else f"0x{b_ti:08x}")
        inh = f" : {', '.join(base_names)}" if base_names else ""
        print(f"class {demangled}{inh}  [ti=0x{ti_addr:08x}, {kind}]")
        vts = conn.execute(
            "SELECT vtable_addr, offset_to_top, slot_count FROM vtables WHERE ti_addr = ? ORDER BY offset_to_top DESC, vtable_addr",
            (ti_addr,),
        ).fetchall()
        for vt_addr, off_top, slot_count in vts:
            ctor_xrefs = conn.execute(
                "SELECT code_addr, func_start FROM xrefs WHERE target_addr = ? AND kind = 'vtable' ORDER BY code_addr LIMIT 8",
                (vt_addr,),
            ).fetchall()
            print(
                f"  vtable 0x{vt_addr:08x} (vptr=0x{vt_addr + 8:08x}, offset_to_top={off_top}, slots={slot_count}, ctor/dtor_xrefs={len(ctor_xrefs)})"
            )
            for code_addr, fn_start in ctor_xrefs:
                lbl = label_for_func(conn, verified, fn_start)
                suffix = f"  {lbl}" if lbl else ""
                print(f"    ctor/ref 0x{code_addr:08x} in func 0x{fn_start:08x}{suffix}")
            if expand_slots:
                slots = conn.execute(
                    "SELECT slot_index, func_addr, is_pure FROM vtable_slots WHERE vtable_addr = ? ORDER BY slot_index",
                    (vt_addr,),
                ).fetchall()
                for s_idx, fn_addr, is_pure in slots:
                    if is_pure:
                        print(f"    [{s_idx:2d}] 0x{fn_addr:08x}  __cxa_pure_virtual")
                    else:
                        lbl = label_for_func(conn, verified, fn_addr)
                        suffix = f"  {lbl}" if lbl else ""
                        print(f"    [{s_idx:2d}] 0x{fn_addr:08x}{suffix}")


def cmd_sym(conn: sqlite3.Connection, symbols_path: Path, query: str, limit: int) -> None:
    q = query.lower()
    vdata = load_verified_symbols(symbols_path)
    vhits = [
        s
        for s in vdata.get("symbols", [])
        if q in str(s.get("name", "")).lower()
        or q in str(s.get("note", "")).lower()
        or q in str(s.get("category", "")).lower()
        or q in str(s.get("addr", "")).lower()
    ]
    if vhits:
        print(f"=== Verified Symbols ({len(vhits)}) ===")
        for s in vhits[:limit]:
            cat = f"[{s['category']}] " if s.get("category") else ""
            print(f"  {s['addr']}  {cat}{s['name']}")
            if s.get("note"):
                print(f"      {s['note']}")
    drows = conn.execute(
        "SELECT addr, size, demangled FROM dynsyms WHERE LOWER(demangled) LIKE ? OR LOWER(name) LIKE ? ORDER BY LENGTH(demangled), addr LIMIT ?",
        (f"%{q}%", f"%{q}%", limit),
    ).fetchall()
    if drows:
        print(f"=== ELF Dynamic Symbols ({len(drows)}) ===")
        for addr, sz, dem in drows:
            print(f"  0x{addr:08x} (size={sz})  {dem}")
    if not vhits and not drows:
        print(f"No verified or dynamic symbols matching {query!r}.")


def cmd_xref(conn: sqlite3.Connection, symbols_path: Path, addr: int, limit: int) -> None:
    verified = verified_by_addr(symbols_path)
    clean = addr & ~1
    srow = conn.execute("SELECT addr, text FROM strings WHERE addr <= ? AND ? < end_addr LIMIT 1", (addr, addr)).fetchone()
    if srow:
        print(f"Target string 0x{srow[0]:08x}: {srow[1]!r}")
        addr = srow[0]
    vt_row = conn.execute(
        """
        SELECT vt.vtable_addr, rc.demangled
        FROM vtables vt
        JOIN rtti_classes rc ON rc.ti_addr = vt.ti_addr
        WHERE vt.vtable_addr IN (?, ?)
        LIMIT 1
        """,
        (addr, addr - 8),
    ).fetchone()
    if vt_row:
        print(f"Target vtable 0x{vt_row[0]:08x}: {vt_row[1]}")
        addr = vt_row[0]

    xrefs = conn.execute(
        "SELECT code_addr, func_start, kind FROM xrefs WHERE target_addr = ? ORDER BY code_addr LIMIT ?",
        (addr, limit),
    ).fetchall()
    if xrefs:
        print(f"Code xrefs ({len(xrefs)}):")
        for code_addr, fn_start, kind in xrefs:
            lbl = label_for_func(conn, verified, fn_start)
            suffix = f"  {lbl}" if lbl else ""
            print(f"  [{kind}] 0x{code_addr:08x} in func 0x{fn_start:08x}{suffix}")

    vslots = conn.execute(
        """
        SELECT vt.vtable_addr, vs.slot_index, rc.demangled
        FROM vtable_slots vs
        JOIN vtables vt ON vt.vtable_addr = vs.vtable_addr
        JOIN rtti_classes rc ON rc.ti_addr = vt.ti_addr
        WHERE vs.func_addr = ?
        ORDER BY vt.vtable_addr, vs.slot_index
        LIMIT ?
        """,
        (clean, limit),
    ).fetchall()
    if vslots:
        print(f"VTable slot owners ({len(vslots)}):")
        for vt_addr, slot_idx, cls_name in vslots:
            print(f"  vtable 0x{vt_addr:08x} [{slot_idx:2d}] {cls_name}")
    if not xrefs and not vslots:
        print(f"No indexed code/vtable xrefs found for 0x{addr:08x}.")


def cmd_func(conn: sqlite3.Connection, symbols_path: Path, addr: int) -> None:
    verified = verified_by_addr(symbols_path)
    clean = addr & ~1
    frow = conn.execute(
        "SELECT start_addr, end_addr FROM functions WHERE start_addr <= ? ORDER BY start_addr DESC LIMIT 1",
        (clean,),
    ).fetchone()
    if not frow or clean >= frow[1]:
        print(f"Address 0x{clean:08x} not found in .ARM.exidx function table.")
        return
    fn_start, fn_end = frow
    print(f"Function 0x{fn_start:08x} .. 0x{fn_end:08x} ({fn_end - fn_start} bytes)")
    if fn_start in verified:
        s = verified[fn_start]
        print(f"  [VERIFIED] {s['name']}  ({s.get('category', '')})")
        if s.get("note"):
            print(f"  Note: {s['note']}")
    # Check vtable ownership
    owners = conn.execute(
        """
        SELECT vt.vtable_addr, vs.slot_index, rc.demangled
        FROM vtable_slots vs
        JOIN vtables vt ON vt.vtable_addr = vs.vtable_addr
        JOIN rtti_classes rc ON rc.ti_addr = vt.ti_addr
        WHERE vs.func_addr = ?
        ORDER BY vt.vtable_addr
        LIMIT 12
        """,
        (fn_start,),
    ).fetchall()
    if owners:
        print("  VTable slots:")
        for vt_addr, s_idx, cls_name in owners:
            print(f"    {cls_name}::vfunc[{s_idx}] (vtable 0x{vt_addr:08x})")
    # Strings & vtables referenced by this function
    refs = conn.execute(
        "SELECT code_addr, target_addr, kind FROM xrefs WHERE func_start = ? ORDER BY code_addr",
        (fn_start,),
    ).fetchall()
    if refs:
        print(f"  Outgoing PIC xrefs ({len(refs)}):")
        for code_addr, tgt, kind in refs:
            if kind == "str":
                srow = conn.execute("SELECT text FROM strings WHERE addr = ?", (tgt,)).fetchone()
                desc = repr(srow[0][:90]) if srow else f"0x{tgt:08x}"
            elif kind == "vtable":
                vrow = conn.execute(
                    "SELECT rc.demangled FROM vtables vt JOIN rtti_classes rc ON rc.ti_addr = vt.ti_addr WHERE vt.vtable_addr = ?",
                    (tgt,),
                ).fetchone()
                desc = f"vtable {vrow[0]}" if vrow else f"vtable 0x{tgt:08x}"
            else:
                desc = f"0x{tgt:08x}"
            print(f"    0x{code_addr:08x} -> [{kind}] {desc}")


def cmd_disasm(
    conn: sqlite3.Connection,
    so_path: Path,
    symbols_path: Path,
    target: str,
    length: int | None,
    end_hex: str | None,
) -> None:
    verified = verified_by_addr(symbols_path)
    # Resolve target as hex address OR verified symbol name substring
    try:
        start_addr = parse_hex_addr(target) & ~1
    except ValueError:
        q = target.lower()
        matches = [s for s in load_verified_symbols(symbols_path).get("symbols", []) if q in s["name"].lower()]
        if not matches:
            raise SystemExit(f"Could not parse address or find verified symbol matching {target!r}")
        start_addr = parse_hex_addr(matches[0]["addr"]) & ~1
        print(f"# Resolved {target!r} -> 0x{start_addr:08x} ({matches[0]['name']})")

    if end_hex:
        stop_addr = parse_hex_addr(end_hex)
    elif length is not None:
        stop_addr = start_addr + length
    else:
        frow = conn.execute(
            "SELECT start_addr, end_addr FROM functions WHERE start_addr <= ? ORDER BY start_addr DESC LIMIT 1",
            (start_addr,),
        ).fetchone()
        if frow and start_addr < frow[1]:
            stop_addr = min(frow[1], start_addr + 0x400)
        else:
            stop_addr = start_addr + 0x180

    objdump = NDK_LLVM_BIN / "llvm-objdump.exe"
    if not objdump.is_file():
        raise FileNotFoundError(f"llvm-objdump.exe not found at {objdump}")

    proc = subprocess.run(
        [
            str(objdump),
            "-d",
            "--triple=thumbv7-linux-androideabi",
            f"--start-address=0x{start_addr:x}",
            f"--stop-address=0x{stop_addr:x}",
            str(so_path),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )

    # Preload xrefs inside the disassembled range for O(1) inline annotation.
    xref_map: dict[int, tuple[int, str]] = {}
    for code_addr, tgt, kind in conn.execute(
        "SELECT code_addr, target_addr, kind FROM xrefs WHERE code_addr >= ? AND code_addr < ?",
        (start_addr, stop_addr),
    ).fetchall():
        xref_map[code_addr] = (tgt, kind)

    if start_addr in verified:
        s = verified[start_addr]
        print(f"# [VERIFIED] {s['name']}: {s.get('note', '')}")

    for line in proc.stdout.splitlines():
        m = _OBJDUMP_LINE_RE.match(line)
        if not m:
            continue
        ins_addr = int(m.group(1), 16)
        raw_bytes = m.group(2).strip()
        mnemonic = m.group(3)
        operands = (m.group(4) or "").strip()
        # Strip llvm-objdump's misleading `<nearest_dynsym+0x...>` noise
        operands_clean = re.sub(r"\s*<[^>]+>", "", operands)
        annotations: list[str] = []

        if ins_addr in xref_map:
            tgt, kind = xref_map[ins_addr]
            if kind == "str":
                srow = conn.execute("SELECT text FROM strings WHERE addr = ?", (tgt,)).fetchone()
                if srow:
                    annotations.append(f"str 0x{tgt:08x} {srow[0][:72]!r}")
            elif kind == "vtable":
                vrow = conn.execute(
                    "SELECT rc.demangled FROM vtables vt JOIN rtti_classes rc ON rc.ti_addr = vt.ti_addr WHERE vt.vtable_addr = ?",
                    (tgt,),
                ).fetchone()
                if vrow:
                    annotations.append(f"vtable {vrow[0]}")

        if mnemonic in ("bl", "blx", "b", "b.w", "beq", "bne", "beq.w", "bne.w", "blt", "bgt", "ble", "bge"):
            bm = _BRANCH_OFFSET_RE.search(operands_clean)
            if bm:
                rel = int(bm.group(1))
                base_pc = (ins_addr + 4) & ~3 if mnemonic == "blx" else (ins_addr + 4)
                dest = (base_pc + rel) & 0xFFFFFFFF
                lbl = label_for_func(conn, verified, dest)
                tag = "call" if mnemonic in ("bl", "blx") else "->"
                annotations.append(f"{tag} 0x{dest:08x}" + (f" ({lbl})" if lbl else ""))

        comment = f"  ; {' | '.join(annotations)}" if annotations else ""
        print(f" {ins_addr:08x}: {raw_bytes:14s} {mnemonic:8s} {operands_clean}{comment}")


def cmd_annotate(
    symbols_path: Path,
    addr_hex: str,
    name: str,
    note: str,
    category: str,
    end_hex: str | None,
) -> None:
    addr = parse_hex_addr(addr_hex) & ~1
    addr_str = f"0x{addr:08x}"
    data = load_verified_symbols(symbols_path)
    syms = data.setdefault("symbols", [])
    entry: dict[str, Any] = {"addr": addr_str, "name": name}
    if end_hex:
        entry["end"] = f"0x{parse_hex_addr(end_hex) & ~1:08x}"
    if category:
        entry["category"] = category
    if note:
        entry["note"] = note

    replaced = False
    for idx, existing in enumerate(syms):
        if (parse_hex_addr(str(existing["addr"])) & ~1) == addr:
            syms[idx] = entry
            replaced = True
            break
    if not replaced:
        syms.append(entry)
    save_verified_symbols(symbols_path, data)
    action = "Updated" if replaced else "Added"
    print(f"{action} {addr_str} -> {name} in {symbols_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Offline reverse-engineering index & query tool for Megapolis 4.07 libaCity.so")
    parser.add_argument("--so", type=Path, default=DEFAULT_SO, help="Path to libaCity.so")
    parser.add_argument("--db", type=Path, default=DEFAULT_INDEX_DB, help="Path to SQLite RE index")
    parser.add_argument("--symbols", type=Path, default=DEFAULT_SYMBOLS_JSON, help="Path to verified symbols JSON")

    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build", help="Build or rebuild the offline SQLite index")
    sub.add_parser("stats", help="Show index and verified symbol statistics")

    p_str = sub.add_parser("str", help="Search .rodata strings and list code xrefs")
    p_str.add_argument("query")
    p_str.add_argument("--limit", type=int, default=20)
    p_str.add_argument("--exact", action="store_true")

    p_cls = sub.add_parser("class", help="Search C++ RTTI classes, inheritance, and vtables")
    p_cls.add_argument("query")
    p_cls.add_argument("--limit", type=int, default=20)
    p_cls.add_argument("--slots", action="store_true", help="Always print vtable function slots")

    p_sym = sub.add_parser("sym", help="Search verified symbols and ELF dynamic symbols")
    p_sym.add_argument("query")
    p_sym.add_argument("--limit", type=int, default=30)

    p_xref = sub.add_parser("xref", help="Find code/vtable references to an address")
    p_xref.add_argument("addr")
    p_xref.add_argument("--limit", type=int, default=40)

    p_func = sub.add_parser("func", help="Inspect enclosing function, vtable owners, and outgoing PIC xrefs")
    p_func.add_argument("addr")

    p_dis = sub.add_parser("disasm", help="Annotated Thumb-2 disassembly via llvm-objdump")
    p_dis.add_argument("target", help="Hex address or verified symbol name substring")
    p_dis.add_argument("--len", type=lambda s: int(s, 0), default=None, help="Byte length to disassemble (dec or 0x hex)")
    p_dis.add_argument("--end", default=None, help="Explicit stop hex address")

    p_ann = sub.add_parser("annotate", help="Record or update a verified symbol in native_symbols_407.json")
    p_ann.add_argument("addr")
    p_ann.add_argument("name")
    p_ann.add_argument("--note", default="")
    p_ann.add_argument("--category", default="general")
    p_ann.add_argument("--end", default=None)

    args = parser.parse_args()
    if args.cmd == "build":
        build_index(args.so, args.db)
        return
    if args.cmd == "annotate":
        cmd_annotate(args.symbols, args.addr, args.name, args.note, args.category, args.end)
        return

    conn = open_index(args.so, args.db)
    try:
        if args.cmd == "stats":
            cmd_stats(conn, args.symbols)
        elif args.cmd == "str":
            cmd_str(conn, args.symbols, args.query, args.limit, args.exact)
        elif args.cmd == "class":
            cmd_class(conn, args.symbols, args.query, args.limit, args.slots)
        elif args.cmd == "sym":
            cmd_sym(conn, args.symbols, args.query, args.limit)
        elif args.cmd == "xref":
            cmd_xref(conn, args.symbols, parse_hex_addr(args.addr), args.limit)
        elif args.cmd == "func":
            cmd_func(conn, args.symbols, parse_hex_addr(args.addr))
        elif args.cmd == "disasm":
            cmd_disasm(conn, args.so, args.symbols, args.target, args.len, args.end)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
