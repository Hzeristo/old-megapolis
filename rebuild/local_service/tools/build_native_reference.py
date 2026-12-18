#!/usr/bin/env python3
"""Materialize byte-checked disassembly ranges for a versioned ELF reference."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import struct
import subprocess
from pathlib import Path

from re_query import DEFAULT_SO, NDK_LLVM_BIN, REPO_ROOT, ElfSection, parse_elf32_sections


REFERENCE = (
    REPO_ROOT / "analysis" / "native-reference" / "Megapolis_4.07_22480"
    / "armeabi-v7a" / "libaCity.so"
)
INSTRUCTION = re.compile(r"^\s*([\da-f]+):\s+((?:[\da-f]{2} +)+)\t(.*)$")
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def hex_address(value: int) -> str:
    return f"0x{value:08x}"


def json_text(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def load_segments(blob: bytes) -> list[dict]:
    offset = struct.unpack_from("<I", blob, 28)[0]
    entry_size, count = struct.unpack_from("<HH", blob, 42)
    loads = []
    for index in range(count):
        kind, file_offset, vaddr, _paddr, file_size, mem_size, flags, alignment = (
            struct.unpack_from("<8I", blob, offset + index * entry_size)
        )
        if kind == 1:
            loads.append({
                "virtual_address": hex_address(vaddr), "file_offset": hex_address(file_offset),
                "file_size": file_size, "memory_size": mem_size,
                "permissions": "".join(c for bit, c in ((4, "r"), (2, "w"), (1, "x")) if flags & bit),
                "alignment": alignment,
            })
    return loads


def disassemble(objdump: Path, so: Path, section: ElfSection, mode: str,
                start: int, end: int, expected: bytes) -> list[str]:
    result = subprocess.run(
        [str(objdump), "-d", "--disassemble-zeroes", "-j", section.name,
         f"--triple={mode}v7-linux-androideabi", f"--start-address={hex_address(start)}",
         f"--stop-address={hex_address(end)}", str(so)],
        capture_output=True, text=True, encoding="utf-8", check=True,
    )
    lines = []
    cursor = start
    alignment = 2 if mode == "thumb" else 4
    for line in result.stdout.splitlines():
        match = INSTRUCTION.fullmatch(line)
        if not match:
            continue
        address, raw, decoded = match.groups()
        address = int(address, 16)
        if address != cursor:
            raise ValueError(f"missing or out-of-order byte at {hex_address(cursor)}")
        code = bytes.fromhex(raw)
        if address % alignment or len(code) % alignment or address + len(code) > end:
            # The linear decoder can lose instruction alignment in inline
            # data or read across its stop address to finish an instruction.
            code = code[:end-address]
            decoded = ".byte " + ", ".join(f"0x{byte:02x}" for byte in code)
        cursor += len(code)
        if code != expected[address-start:cursor-start]:
            raise ValueError(f"byte mismatch at {hex_address(address)}")
        # LLVM can print the nearest export even when a branch is in an unrelated
        # stripped function. Retain its operand and drop that inferred label.
        decoded = re.sub(r"\s+<.*>$", "", decoded).strip().replace("\t", " ")
        lines.append(f"{address:08x}: {code.hex(' '):11s}  {decoded}")
    if cursor != end:
        raise ValueError(f"decoder stopped at {hex_address(cursor)}, expected {hex_address(end)}")
    return lines


def build_files(root: Path, so: Path, objdump: Path) -> dict[Path, str]:
    manifest = json.loads((root / "ranges.json").read_text(encoding="utf-8"))
    blob = so.read_bytes()
    digest = hashlib.sha256(blob).hexdigest()
    if digest != manifest["sha256"]:
        raise ValueError(f"expected original ELF SHA-256 {manifest['sha256']}, got {digest}")
    sections = parse_elf32_sections(blob)
    files = {}
    entries = []
    previous_end = 0
    for spec in sorted(manifest["ranges"], key=lambda item: int(item["start"], 16)):
        start, end = int(spec["start"], 16), int(spec["end"], 16)
        section = sections[spec["section"]]
        module, name, mode = spec["module"], spec["name"], spec["mode"]
        if not SLUG.fullmatch(module) or not SLUG.fullmatch(name):
            raise ValueError(f"invalid file name in {spec!r}")
        if mode not in ("thumb", "arm"):
            raise ValueError(f"invalid ISA {mode!r}")
        alignment = 2 if mode == "thumb" else 4
        if (section.sh_type != 1 or not section.flags & 4
                or not section.vaddr <= start < end <= section.vaddr + section.size
                or start % alignment or end % alignment or start < previous_end):
            raise ValueError(f"overlapping, unaligned or non-executable range {spec!r}")
        previous_end = end
        offset = section.offset + start - section.vaddr
        expected = blob[offset:offset + end - start]
        path = Path("sections", section.name.removeprefix("."), module, f"{start:08x}-{name}.disasm")
        lines = disassemble(objdump, so, section, mode, start, end, expected)
        entry = {
            **spec, "path": path.as_posix(), "file_offset": hex_address(offset),
            "byte_count": len(expected), "bytes_sha256": hashlib.sha256(expected).hexdigest(),
        }
        entries.append(entry)
        files[path] = "\n".join([
            f"# {spec['label']}",
            f"# {manifest['build']} / {manifest['abi']} / libaCity.so / {section.name}",
            f"# ELF VA [{hex_address(start)}, {hex_address(end)})  "
            f"file offset {hex_address(offset)}  ISA {mode}",
            f"# Original ELF SHA-256 {digest}",
            f"# {spec['note']}",
            "# Linear disassembly can decode inline data as instructions.",
            "",
            *lines,
            "",
        ])

    section_entries = {
        section.name: {
            "virtual_address": hex_address(section.vaddr),
            "file_offset": None if section.sh_type == 8 else hex_address(section.offset),
            "size": section.size,
            "flags": section.flags,
        }
        for section in sections.values()
    }
    files[Path("index.json")] = json_text({
        "schema": 1, "build": manifest["build"], "abi": manifest["abi"],
        "library": "libaCity.so", "sha256": digest, "size": len(blob),
        "load_segments": load_segments(blob), "sections": section_entries, "ranges": entries,
    })
    return files


def locate(root: Path, address: int) -> str:
    index = json.loads((root / "index.json").read_text(encoding="utf-8"))
    for entry in index["ranges"]:
        normalized = address & ~1 if entry["mode"] == "thumb" else address
        if int(entry["start"], 16) <= normalized < int(entry["end"], 16):
            path = root / entry["path"]
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if line.startswith(f"{normalized:08x}:"):
                    return f"{path}:{number}"
            return str(path)
    raise ValueError(f"{hex_address(address)} is outside the saved ranges")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, default=REFERENCE)
    parser.add_argument("--so", type=Path, default=DEFAULT_SO)
    parser.add_argument("--objdump", type=Path, default=NDK_LLVM_BIN / "llvm-objdump.exe")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--check", action="store_true", help="verify output without writing files")
    actions.add_argument("--find", type=lambda value: int(value, 16), metavar="ELF_VA")
    args = parser.parse_args()
    try:
        if args.find is not None:
            print(locate(args.reference, args.find))
            return
        files = build_files(args.reference, args.so, args.objdump)
        unexpected = {
            path.relative_to(args.reference)
            for path in (args.reference / "sections").rglob("*.disasm")
        } - files.keys()
        if unexpected:
            raise ValueError("unindexed disassembly: " + ", ".join(map(str, sorted(unexpected))))
        for relative, data in files.items():
            path = args.reference / relative
            if args.check:
                if not path.is_file() or path.read_text(encoding="utf-8") != data:
                    raise ValueError(f"missing or stale generated file: {path}")
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(data, encoding="utf-8", newline="\n")
        print(f"{'Verified' if args.check else 'Wrote'} {len(files)-1} disassembly ranges and index")
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
