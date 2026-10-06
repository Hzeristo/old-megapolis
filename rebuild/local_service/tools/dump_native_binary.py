from __future__ import annotations

"""Create a small, reproducible ELF/JNI dump for the extracted game library.

This is deliberately an analysis artifact generator.  It does not patch the
library and it does not attempt to recover C++ source.  The report records the
file hash, ELF sections, exported JNI entry points, relevant string offsets,
and a bounded Thumb disassembly of the Java/native boundary.
"""

import argparse
import hashlib
import json
import re
from pathlib import Path

import lief
from capstone import CS_ARCH_ARM, CS_MODE_THUMB, Cs


KEYWORDS = (
    "revision",
    "static_object",
    "objects_downloader",
    "read_binary_information",
    "named_storage",
    "framework_base",
    "city_framework",
    "server_config",
    "city_items",
    "load_statics",
    "download_static",
)

JNI_NAMES = (
    "JNI_OnLoad",
    "Java_com_socialquantum_acountry_GameMain_nativeInit",
    "Java_com_socialquantum_acountry_GameMain_nativeSetPaths",
    "Java_com_socialquantum_acountry_NetDownloader_onHttpRequestExecute",
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def section_for_file_offset(binary: lief.ELF.Binary, offset: int):
    for section in binary.sections:
        if section.offset <= offset < section.offset + section.size:
            return section
    return None


def relevant_strings(data: bytes) -> list[dict[str, object]]:
    records: list[dict[str, object]] = []
    for match in re.finditer(rb"[\x20-\x7e]{6,}", data):
        value = match.group().decode("ascii", errors="replace")
        lowered = value.lower()
        if not any(keyword in lowered for keyword in KEYWORDS):
            continue
        records.append({"file_offset": match.start(), "value": value})
    return records


def disassemble_jni(binary: lief.ELF.Binary, data: bytes) -> dict[str, list[str]]:
    text = next(section for section in binary.sections if section.name == ".text")
    text_bytes = bytes(text.content)
    disassembler = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    result: dict[str, list[str]] = {}
    symbols = {symbol.name: symbol for symbol in binary.dynamic_symbols}
    for name in JNI_NAMES:
        symbol = symbols.get(name)
        if symbol is None or symbol.size == 0:
            result[name] = ["(symbol not available or has no size)"]
            continue
        address = symbol.value & ~1
        start = address - text.virtual_address
        code = text_bytes[start : start + symbol.size]
        lines = []
        for instruction in disassembler.disasm(code, address):
            op_text = re.sub(r"\s+", " ", instruction.op_str).strip()
            operand = f" {op_text}" if op_text else ""
            lines.append(f"0x{instruction.address:08x}: {instruction.mnemonic}{operand}")
        result[name] = lines
    return result


def build_report(input_path: Path) -> tuple[dict[str, object], str]:
    data = input_path.read_bytes()
    binary = lief.parse(str(input_path))
    if not isinstance(binary, lief.ELF.Binary):
        raise ValueError(f"not an ELF binary: {input_path}")

    exports = []
    for symbol in binary.dynamic_symbols:
        if symbol.name.startswith("Java_") or symbol.name == "JNI_OnLoad":
            exports.append({
                "name": symbol.name,
                "value": symbol.value,
                "size": symbol.size,
                "type": str(symbol.type),
            })
    exports.sort(key=lambda item: str(item["name"]))

    strings = relevant_strings(data)
    for record in strings:
        offset = int(record["file_offset"])
        section = section_for_file_offset(binary, offset)
        record["section"] = section.name if section else None
        record["virtual_address"] = (
            section.virtual_address + (offset - section.offset) if section else None
        )

    metadata = {
        "input": str(input_path),
        "sha256": sha256(input_path),
        "size": len(data),
        "elf": {
            "class": str(binary.header.identity_class),
            "data": str(binary.header.identity_data),
            "file_type": str(binary.header.file_type),
            "machine": str(binary.header.machine_type),
            "entrypoint": binary.entrypoint,
        },
        "sections": [
            {
                "name": section.name,
                "offset": section.offset,
                "virtual_address": section.virtual_address,
                "size": section.size,
                "type": str(section.type),
            }
            for section in binary.sections
            if section.name in {".text", ".rodata", ".data", ".bss", ".dynsym", ".dynstr"}
        ],
        "jni_exports": exports,
        "relevant_strings": strings,
    }
    disassembly = disassemble_jni(binary, data)
    lines = [
        "# Native binary dump: `libaCity.so`",
        "",
        "This report is generated from the extracted APK library. It is an analysis artifact; no bytes were patched.",
        "",
        f"- Input: `{input_path}`",
        f"- SHA-256: `{metadata['sha256']}`",
        f"- Size: `{metadata['size']}` bytes",
        f"- ELF: `{metadata['elf']['class']}`, `{metadata['elf']['data']}`, `{metadata['elf']['machine']}`",
        "",
        "## Scope",
        "",
        "The dump records section layout, exported JNI entry points, offsets of strings associated with revision/static-object loading, and a bounded Thumb disassembly of the Java/native boundary. It does not claim that stripped C++ implementation names are recoverable.",
        "",
        "## JNI boundary",
        "",
    ]
    for export in exports:
        lines.append(f"- `{export['name']}` at `0x{int(export['value']):x}`, size `{export['size']}`")
    lines.extend(["", "## Relevant string offsets", ""])
    for record in strings:
        value = str(record["value"]).replace("`", "\\`")
        lines.append(
            f"- `0x{int(record['file_offset']):x}` / VA `0x{int(record['virtual_address']):x}` "
            f"({record['section']}): `{value}`"
        )
    lines.extend(["", "## JNI Thumb disassembly", ""])
    for name, instructions in disassembly.items():
        lines.extend([f"### `{name}`", "", "```text", *instructions, "```", ""])
    return metadata, "\n".join(lines).rstrip() + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Dump ELF/JNI evidence from libaCity.so")
    parser.add_argument("input", type=Path)
    parser.add_argument("output_dir", type=Path)
    args = parser.parse_args()
    metadata, report = build_report(args.input)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "native-binary-dump.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (args.output_dir / "NATIVE-BINARY-DUMP.md").write_text(report, encoding="utf-8")
    print(f"wrote: {args.output_dir / 'native-binary-dump.json'}")
    print(f"wrote: {args.output_dir / 'NATIVE-BINARY-DUMP.md'}")


if __name__ == "__main__":
    main()
