from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


BASELINE_SHA256 = "6513f1dd70fddf8614b0d484425a78c5b63170fbb27c1b14d0626732fa469310"

# Thumb-16 at VA/file offset 0x1a3387e:
#   37 d1  -> bne 0x1a338f0
#   37 e0  -> b   0x1a338f0
# This is a diagnostic bypass of the version-2 repacker branch only.
PATCHES = (
    {
        "name": "skip-version2-repacker-branch",
        "virtual_address": 0x1A3387E,
        "file_offset": 0x1A3387E,
        "original": bytes.fromhex("37 d1"),
        "replacement": bytes.fromhex("37 e0"),
        "reason": "diagnostic: skip the version-2-specific repacker path while preserving all other read_binary_information stages",
    },
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def patch_library(input_path: Path, output_path: Path, report_path: Path) -> None:
    input_hash = sha256(input_path)
    if input_hash != BASELINE_SHA256:
        raise ValueError(f"unexpected input SHA-256: {input_hash}; expected baseline {BASELINE_SHA256}")

    data = bytearray(input_path.read_bytes())
    applied = []
    for patch in PATCHES:
        offset = patch["file_offset"]
        original = patch["original"]
        replacement = patch["replacement"]
        actual = bytes(data[offset : offset + len(original)])
        if actual != original:
            raise ValueError(
                f"patch precondition failed at 0x{offset:x}: got {actual.hex(' ')}, expected {original.hex(' ')}"
            )
        data[offset : offset + len(replacement)] = replacement
        applied.append(
            {
                "name": patch["name"],
                "virtual_address": patch["virtual_address"],
                "file_offset": offset,
                "original_bytes": original.hex(" "),
                "replacement_bytes": replacement.hex(" "),
                "reason": patch["reason"],
            }
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(data)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(
            {
                "input": str(input_path),
                "output": str(output_path),
                "input_sha256": input_hash,
                "output_sha256": sha256(output_path),
                "output_size": len(data),
                "patches": applied,
                "status": "diagnostic_candidate",
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Apply a guarded diagnostic patch to libaCity.so")
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    patch_library(args.input, args.output, args.report)
    print(f"patched: {args.output}")
    print(f"report: {args.report}")


if __name__ == "__main__":
    main()

