from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


BASELINE_SHA256 = "6513f1dd70fddf8614b0d484425a78c5b63170fbb27c1b14d0626732fa469310"

PATCH_SETS = {
    "fixed-lighthouse-barn-placement": (
        {
            "name": "finish-lighthouse-barn-tool-on-apply",
            "virtual_address": 0x1AA12EE,
            "file_offset": 0x1AA12EE,
            "original": bytes.fromhex("01 20 0a e0"),
            "replacement": bytes.fromhex("a5 f7 55 bd"),
            "reason": "After buy-tool setup, immediately confirm only the mayak barn tool.",
        },
        {
            "name": "use-the-lighthouse-site-in-the-native-command",
            "virtual_address": 0x1AB8F5C,
            "file_offset": 0x1AB8F5C,
            "original": bytes.fromhex("f6 f7 e6 ff"),
            "replacement": bytes.fromhex("63 f3 ae f1"),
            "reason": "Use the original mayak anchor for the barn command instead of validating its movable preview.",
        },
        {
            "name": "identify-the-mayak-barn-tool",
            "virtual_address": 0x16522A8,
            "file_offset": 0x16522A8,
            "original": bytes(40),
            # Test vfunc[13] against city_move_from_barn_tool and compare the
            # tool's type string with "mayak\0". Return the result in EQ.
            "replacement": bytes.fromhex(
                "20 68 40 6b 06 a1 06 4a 11 44 88 42 06 d1 61 68 08 68 04 4a "
                "90 42 01 d1 88 88 6b 28 70 47 00 bf cd 23 01 00 6d 61 79 61"
            ),
            "reason": "Scope automatic confirmation to mayak in the ordinary warehouse.",
        },
        {
            "name": "confirm-or-cancel-the-fixed-barn-tool",
            "virtual_address": 0x1A46D9C,
            "file_offset": 0x1A46D9C,
            "original": bytes(38),
            # Dispatch the built-in confirm action (0), or cancel (4) when
            # it cannot queue a command. Other items return from setup as usual.
            "replacement": bytes.fromhex(
                "0b f4 84 fa 0c d1 20 46 00 21 52 46 43 46 1d f4 73 fc 28 b9 "
                "20 46 04 21 52 46 43 46 1d f4 6c fc 01 20 5a f0 a3 ba"
            ),
            "reason": "Reuse the native barn command and tool teardown without a second click.",
        },
        {
            "name": "set-the-fixed-barn-coordinates",
            "virtual_address": 0x221C2BC,
            "file_offset": 0x221C2BC,
            "original": bytes(28),
            # r10 is the inventory type ID. The picked object's position is
            # read from offsets 24 and 28 when building the barn command.
            "replacement": bytes.fromhex(
                "43 f2 c9 0c e2 45 07 d1 d1 f8 00 c0 44 20 11 22 cc e9 06 02 "
                "01 20 70 47 93 f4 2a b6"
            ),
            "reason": "Fix item 12489 at (68,17); tail-call the usual placement validator for every other item.",
        },
    ),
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

PATCH_SETS["offline-gameplay"] = PATCH_SETS["fixed-lighthouse-barn-placement"] + (
    {
        "name": "combine-slot-bonuses-with-a-maximum",
        "virtual_address": 0x147AD7C,
        "file_offset": 0x147AD7C,
        "original": bytes.fromhex("41 69 0d 44"),
        "replacement": bytes.fromhex("d7 f1 a8 fa"),
        "reason": "Call the per-seat reward reducer while preserving the native group iteration and seat count.",
    },
    {
        "name": "take-the-largest-active-per-seat-bonus",
        "virtual_address": 0x16522D0,
        "file_offset": 0x16522D0,
        "original": bytes(10),
        # ldr r1,[r0,#20]; cmp r5,r1; it lt; movlt r5,r1; bx lr
        "replacement": bytes.fromhex("41 69 8d 42 b8 bf 0d 46 70 47"),
        "reason": "Multiple simultaneously active building groups supply one rate per visitor.",
    },
)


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
        if len(original) != len(replacement):
            raise ValueError(f"patch at 0x{offset:x} changes the file layout")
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
                "status": "feature_patch" if patch_set in {"fixed-lighthouse-barn-placement", "offline-gameplay"} else "diagnostic_candidate",
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Apply a guarded patch to libaCity.so")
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

