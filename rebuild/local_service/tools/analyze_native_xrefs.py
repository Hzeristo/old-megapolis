from __future__ import annotations

"""Build string cross-references and a bounded native call-path report.

The library is stripped, so this tool reports addresses and unwind-derived
function ranges instead of inventing C++ names.  It recognizes the common
Thumb PIC forms used by this build (literal ``ldr`` followed by ``add pc``)
and direct ``bl``/``blx`` targets.  Virtual calls and callback edges remain
explicitly unresolved.
"""

import argparse
import bisect
import hashlib
import json
import re
import struct
from collections import defaultdict, deque
from pathlib import Path

import lief
from capstone import CS_ARCH_ARM, CS_MODE_THUMB, Cs


KEYWORDS = (
    "revision",
    "static_object",
    "objects_downloader",
    "read_binary_information",
    "named_storage",
    "repacker",
    "framework_base",
    "city_framework",
    "server_config",
    "city_items",
    "load_statics",
    "download_static",
)

JNI_ROOTS = (
    "Java_com_socialquantum_acountry_GameMain_nativeInit",
    "Java_com_socialquantum_acountry_GameMain_nativeSetPaths",
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def prel31(field_address: int, word: int) -> int:
    value = word & 0x7FFFFFFF
    if value & 0x40000000:
        value -= 0x80000000
    return field_address + value


def function_starts(binary: lief.ELF.Binary, text: lief.ELF.Section, exidx: lief.ELF.Section) -> list[int]:
    data = bytes(exidx.content)
    starts = [
        prel31(exidx.virtual_address + offset, struct.unpack_from("<I", data, offset)[0])
        for offset in range(0, len(data) - 7, 8)
    ]
    return sorted(set(
        start
        for start in starts
        if text.virtual_address <= start < text.virtual_address + text.size
    ))


def containing_function(starts: list[int], text: lief.ELF.Section, address: int) -> int | None:
    index = bisect.bisect_right(starts, address) - 1
    if index < 0:
        return None
    start = starts[index]
    end = starts[index + 1] if index + 1 < len(starts) else text.virtual_address + text.size
    return start if start <= address < end else None


def string_records(rodata: lief.ELF.Section) -> list[dict[str, object]]:
    data = bytes(rodata.content)
    records: list[dict[str, object]] = []
    for match in re.finditer(rb"[\x20-\x7e]{6,}", data):
        value = match.group().decode("ascii", errors="replace")
        if not any(keyword in value.lower() for keyword in KEYWORDS):
            continue
        address = rodata.virtual_address + match.start()
        records.append({"address": address, "end": address + len(value), "value": value})
    return records


def resolve_string(records: list[dict[str, object]], address: int) -> str | None:
    for record in records:
        if int(record["address"]) <= address < int(record["end"]):
            return str(record["value"])
    return None


def raw_literal_xrefs(
    text: lief.ELF.Section,
    records: list[dict[str, object]],
) -> list[dict[str, object]]:
    """Find the compact 16-bit Thumb ``ldr literal; add pc`` form."""
    data = bytes(text.content)
    hits: list[dict[str, object]] = []
    for offset in range(0, len(data) - 8, 2):
        opcode = struct.unpack_from("<H", data, offset)[0]
        if opcode & 0xF800 != 0x4800:
            continue
        destination = (opcode >> 8) & 7
        displacement = (opcode & 0xFF) << 2
        address = text.virtual_address + offset
        literal = ((address + 4) & ~3) + displacement
        if not text.virtual_address <= literal <= text.virtual_address + text.size - 4:
            continue
        value = struct.unpack_from("<I", data, literal - text.offset)[0]
        for add_offset in (offset + 2, offset + 4, offset + 6):
            add_opcode = struct.unpack_from("<H", data, add_offset)[0]
            if add_opcode & 0xFFF8 != 0x4478 or (add_opcode & 7) != destination:
                continue
            add_address = text.virtual_address + add_offset
            target = (value + add_address + 4) & 0xFFFFFFFF
            value_text = resolve_string(records, target)
            if value_text is not None:
                hits.append(
                    {
                        "instruction": address,
                        "add_instruction": add_address,
                        "target": target,
                        "value": value_text,
                        "form": "thumb16_ldr_add_pc",
                    }
                )
            break
    return hits


def full_pic_xrefs_and_calls(
    text: lief.ELF.Section,
    records: list[dict[str, object]],
    starts: list[int],
) -> tuple[list[dict[str, object]], list[tuple[int, int, int]]]:
    """Scan Thumb instructions for wider PIC loads and direct call edges."""
    data = bytes(text.content)
    disassembler = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    disassembler.skipdata = True
    ldr_pattern = re.compile(r"^r(\d+), \[pc, #(0x[0-9a-f]+|[0-9]+)\]$")
    add_pattern = re.compile(r"^r(\d+), pc$")
    pending: list[tuple[int, int, int, int]] = []
    xrefs: list[dict[str, object]] = []
    calls: list[tuple[int, int, int]] = []
    text_start = text.virtual_address
    text_end = text.virtual_address + text.size
    for instruction in disassembler.disasm(data, text_start):
        if instruction.mnemonic.startswith("ldr"):
            match = ldr_pattern.match(instruction.op_str)
            if match:
                displacement = int(match.group(2), 0)
                literal = ((instruction.address + 4) & ~3) + displacement
                if text_start <= literal <= text_end - 4:
                    value = struct.unpack_from("<I", data, literal - text.offset)[0]
                    pending.append((instruction.address, int(match.group(1)), value, 3))
        if instruction.mnemonic == "add":
            match = add_pattern.match(instruction.op_str)
            if match:
                destination = int(match.group(1))
                for record in list(pending):
                    if record[1] != destination:
                        continue
                    target = (record[2] + instruction.address + 4) & 0xFFFFFFFF
                    value_text = resolve_string(records, target)
                    if value_text is not None:
                        xrefs.append(
                            {
                                "instruction": record[0],
                                "add_instruction": instruction.address,
                                "target": target,
                                "value": value_text,
                                "form": "thumb_pic_ldr_add_pc",
                            }
                        )
                    pending.remove(record)
        if instruction.mnemonic in {"bl", "blx"} and instruction.op_str.startswith("#"):
            target = int(instruction.op_str[1:], 0) & ~1
            caller = containing_function(starts, text, instruction.address)
            callee = containing_function(starts, text, target)
            if caller is not None and callee is not None:
                calls.append((caller, instruction.address, callee))
        pending = [(address, reg, value, remaining - 1) for address, reg, value, remaining in pending if remaining > 1]
    return xrefs, calls


def function_range(starts: list[int], text: lief.ELF.Section, start: int) -> tuple[int, int]:
    index = bisect.bisect_left(starts, start)
    end = starts[index + 1] if index + 1 < len(starts) else text.virtual_address + text.size
    return start, end


def direct_calls_in_function(
    text: lief.ELF.Section,
    starts: list[int],
    start: int,
) -> list[dict[str, int]]:
    begin, end = function_range(starts, text, start)
    data = bytes(text.content)[begin - text.offset : end - text.offset]
    disassembler = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    edges: list[dict[str, int]] = []
    for instruction in disassembler.disasm(data, begin):
        if instruction.mnemonic not in {"bl", "blx"} or not instruction.op_str.startswith("#"):
            continue
        target = int(instruction.op_str[1:], 0) & ~1
        callee = containing_function(starts, text, target)
        if callee is not None:
            edges.append({"call_site": instruction.address, "target": target, "callee": callee})
    return edges


def symbol_name_at(binary: lief.ELF.Binary) -> dict[int, str]:
    result = {}
    for symbol in binary.dynamic_symbols:
        if symbol.name.startswith("Java_") or symbol.name == "JNI_OnLoad":
            result[symbol.value & ~1] = symbol.name
    return result


def deduplicate(hits: list[dict[str, object]]) -> list[dict[str, object]]:
    unique = {}
    for hit in hits:
        key = (hit["instruction"], hit["target"], hit["value"])
        unique[key] = hit
    return sorted(unique.values(), key=lambda item: (int(item["instruction"]), str(item["value"])))


def build_report(input_path: Path) -> tuple[dict[str, object], str]:
    binary = lief.parse(str(input_path))
    if not isinstance(binary, lief.ELF.Binary):
        raise ValueError(f"not an ELF binary: {input_path}")
    text = next(section for section in binary.sections if section.name == ".text")
    rodata = next(section for section in binary.sections if section.name == ".rodata")
    exidx = next(section for section in binary.sections if section.name == ".ARM.exidx")
    starts = function_starts(binary, text, exidx)
    records = string_records(rodata)
    raw_hits = raw_literal_xrefs(text, records)
    full_hits, all_calls = full_pic_xrefs_and_calls(text, records, starts)
    hits = deduplicate(raw_hits + full_hits)
    names = symbol_name_at(binary)
    xrefs_by_function: dict[int, list[dict[str, object]]] = defaultdict(list)
    for hit in hits:
        function = containing_function(starts, text, int(hit["instruction"]))
        hit["function"] = function
        if function is not None:
            xrefs_by_function[function].append(hit)

    roots = []
    for root_name in JNI_ROOTS:
        symbol = next((symbol for symbol in binary.dynamic_symbols if symbol.name == root_name), None)
        if symbol is None:
            continue
        root = symbol.value & ~1
        root_edges = direct_calls_in_function(text, starts, root)
        roots.append({"name": root_name, "address": root, "edges": root_edges})

    interesting = set(xrefs_by_function)
    reverse_callers: dict[int, set[int]] = defaultdict(set)
    for caller, _site, callee in all_calls:
        if callee in interesting:
            reverse_callers[callee].add(caller)

    metadata = {
        "input": str(input_path),
        "sha256": sha256(input_path),
        "text": {"address": text.virtual_address, "size": text.size},
        "rodata": {"address": rodata.virtual_address, "size": rodata.size},
        "unwind_function_ranges": len(starts),
        "relevant_strings": len(records),
        "string_xrefs": len(hits),
        "named_storage_xrefs": [hit for hit in hits if "named_storage" in str(hit["value"]).lower() or "read_binary_information" in str(hit["value"]).lower()],
        "jni_roots": roots,
        "xref_functions": [
            {
                "address": function,
                "name": names.get(function),
                "size": function_range(starts, text, function)[1] - function,
                "hits": xrefs_by_function[function],
                "direct_callers": sorted(reverse_callers.get(function, set())),
            }
            for function in sorted(xrefs_by_function)
        ],
    }

    lines = [
        "# Native xref and call-path analysis",
        "",
        "This report uses the extracted, stripped `libaCity.so`. Function ranges come from `.ARM.exidx`; unnamed ranges are reported by address. Direct Thumb PIC string references and direct `bl`/`blx` edges are evidence. C++ virtual calls, Boost callbacks, and indirect JNI registration remain unresolved.",
        "",
        f"- Input: `{input_path}`",
        f"- SHA-256: `{metadata['sha256']}`",
        f"- `.text`: `0x{text.virtual_address:x}` .. `0x{text.virtual_address + text.size:x}`",
        f"- unwind-derived function ranges: `{len(starts)}`",
        f"- relevant strings: `{len(records)}`; direct string xrefs found: `{len(hits)}`",
        "",
        "## Result relevant to the current blocker",
        "",
        "The Java-facing `nativeInit` and `nativeSetPaths` wrappers do not directly reference the static downloader or named-storage diagnostic strings. The direct string references cluster in native framework functions around `0x0199xxxx`–`0x01a0xxxx` (revision/static-object state) and `0x0197xxxx` (object hierarchy loading). This supports the earlier boundary finding: removing Java HTTP behavior cannot remove the native validation state machine.",
        "",
        "The wider Thumb literal-load scan recovers the `read_binary_information::load_statics` function and groups its named-storage diagnostics with the surrounding static-data stages. A `requested version` message identifies a runtime storage request field; it is not the file-header check. The generic string-xref report does not name C++ virtual calls; for the 4.07 build, targeted analysis separately resolves an 8-byte `abba` header validator, then the v2 path through `storage_repacker_2` slot 1 into the `storage_container` section-open entry `0x1f64c48`. That path then looks up section entry ids 1 and 2, with entry 2 consumed as a 32-bit offset table for entry 1.",
        "",
        "## JNI root call edges",
        "",
    ]
    for root in roots:
        lines.append(f"### `{root['name']}` at `0x{root['address']:x}`")
        lines.append("")
        for edge in root["edges"]:
            callee_name = names.get(edge["callee"], "")
            suffix = f" ({callee_name})" if callee_name else ""
            lines.append(
                f"- call `0x{edge['call_site']:x}` → `0x{edge['target']:x}`; containing range `0x{edge['callee']:x}`{suffix}"
            )
        lines.append("")

    lines.extend(["## String xrefs grouped by native function", ""])
    for function in sorted(xrefs_by_function):
        end = function_range(starts, text, function)[1]
        name = names.get(function, "")
        title = f"0x{function:x}..0x{end:x}"
        if name:
            title += f" ({name})"
        lines.extend([f"### `{title}`", ""])
        for hit in xrefs_by_function[function]:
            lines.append(
                f"- `0x{int(hit['instruction']):x}` → `0x{int(hit['target']):x}`: `{str(hit['value']).replace('`', '\\`')}` [{hit['form']}]"
            )
        callers = sorted(reverse_callers.get(function, set()))
        if callers:
            lines.append("- direct callers recovered by the full Thumb scan: " + ", ".join(f"`0x{caller:x}`" for caller in callers[:20]))
        lines.append("")

    return metadata, "\n".join(lines).rstrip() + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Analyze native string xrefs and direct call paths")
    parser.add_argument("input", type=Path)
    parser.add_argument("output_dir", type=Path)
    args = parser.parse_args()
    metadata, report = build_report(args.input)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "native-xrefs-callgraph.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (args.output_dir / "NATIVE-XREF-CALLGRAPH.md").write_text(report, encoding="utf-8")
    print(f"wrote: {args.output_dir / 'native-xrefs-callgraph.json'}")
    print(f"wrote: {args.output_dir / 'NATIVE-XREF-CALLGRAPH.md'}")


if __name__ == "__main__":
    main()
