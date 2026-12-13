from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


BASELINE_SHA256 = "6513f1dd70fddf8614b0d484425a78c5b63170fbb27c1b14d0626732fa469310"

PATCH_SETS = {
    "skip-version2-repacker-branch": (
        {
            "name": "skip-version2-repacker-branch",
            "virtual_address": 0x1A3387E,
            "file_offset": 0x1A3387E,
            "original": bytes.fromhex("37 d1"),
            "replacement": bytes.fromhex("37 e0"),
            "reason": "diagnostic: skip the requested-version conditional gate at 0x1a3387e; 4.07 repacker_2 -> storage_container/open-section is statically located, but payload format and successful reader outcome remain unverified",
        },
    ),
    "force-read-binary-success": (
        {
            "name": "force-framework-read-binary-success",
            "virtual_address": 0x19EE220,
            "file_offset": 0x19EE220,
            "original": bytes.fromhex("20 b1"),
            "replacement": bytes.fromhex("ff e7"),
            "reason": "diagnostic: bypass framework_base error branch after read_binary_information and enter its normal continuation",
        },
    ),
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def patch_library(input_path: Path, output_path: Path, report_path: Path, patch_set: str) -> None:
    input_hash = sha256(input_path)
    if input_hash != BASELINE_SHA256:
        raise ValueError(f"unexpected input SHA-256: {input_hash}; expected baseline {BASELINE_SHA256}")

    data = bytearray(input_path.read_bytes())
    applied = []
    for patch in PATCH_SETS[patch_set]:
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
                "patch_set": patch_set,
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
    parser.add_argument("--patch-set", choices=sorted(PATCH_SETS), required=True)
    args = parser.parse_args()
    patch_library(args.input, args.output, args.report, args.patch_set)
    print(f"patched: {args.output}")
    print(f"report: {args.report}")


if __name__ == "__main__":
    main()

