from __future__ import annotations

"""Build the smallest statically justified named-storage v2 probe.

This is a diagnostic artifact generator.  It encodes only facts recovered from
the 4.07 reader/writer path: the ``abba`` header, storage kind 1, recursive
section records, and raw entry tag 9 for entry ids 1 and 2.  It is not a claim
that the payload is a complete production ``bin.108`` file.
"""

import argparse
import json
import struct
from pathlib import Path


def compact(tag: int, value: int) -> bytes:
    if not 0 <= tag <= 0x3F:
        raise ValueError(f"tag out of range: {tag}")
    if value < 0:
        raise ValueError("compact values must be non-negative")
    if value <= 0xFF:
        return bytes((0x40 | tag, value))
    if value <= 0xFFFF:
        return bytes((0x80 | tag,)) + struct.pack("<H", value)
    if value <= 0xFFFFFFFF:
        return bytes((0xC0 | tag,)) + struct.pack("<I", value)
    raise ValueError("compact value exceeds uint32")


def raw_entry(entry_id: int, payload: bytes) -> bytes:
    return struct.pack("<H", entry_id) + compact(9, len(payload)) + payload


def section(records: list[bytes]) -> bytes:
    return compact(0, len(records)) + b"".join(records)


def build(strings: bytes) -> tuple[bytes, dict[str, object]]:
    if not strings.endswith(b"\0"):
        raise ValueError("strings blob must end in NUL")
    # The reader treats offsets as starts and uses the data blob length as the
    # implicit end for the final slice.  No sentinel offset is emitted.
    offsets = bytearray()
    start = 0
    for end in range(len(strings)):
        if strings[end] != 0:
            continue
        offsets += struct.pack("<I", start)
        start = end + 1

    section_500 = section([
        raw_entry(1, strings),
        raw_entry(2, bytes(offsets)),
    ])
    root = section([struct.pack("<H", 500) + section_500])
    payload = b"abba" + bytes((1, 0, 0, 0)) + root
    manifest = {
        "header": {
            "magic": "abba",
            "storage_kind": 1,
            "reserved": "00 00 00",
            "payload_offset": 8,
        },
        "root": {
            "record_count": 1,
            "section_id": 500,
            "entry_ids": [1, 2],
            "entry_tag": 9,
        },
        "strings_size": len(strings),
        "offsets_size": len(offsets),
        "payload_size": len(payload),
        "assumptions": [
            "entry 1 is the NUL-terminated strings blob",
            "entry 2 is a little-endian uint32 offset table",
            "the final offset uses the strings blob length as its implicit end",
            "no checksum or compression layer is emitted",
        ],
    }
    return payload, manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--text", default="A", help="NUL-terminated probe strings to encode")
    args = parser.parse_args()
    payload, manifest = build(args.text.encode("utf-8") + b"\0")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(payload)
    args.output.with_suffix(args.output.suffix + ".json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"wrote: {args.output}")
    print(f"wrote: {args.output.with_suffix(args.output.suffix + '.json')}")


if __name__ == "__main__":
    main()
