from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import zipfile
from pathlib import Path
from typing import BinaryIO


PAYLOAD_NAME = re.compile(r"^city_items(?:_2)?\.bin(?:\.\d+)?$", re.IGNORECASE)
ARCHIVE_SUFFIXES = {".apk", ".apks", ".aab", ".obb", ".zip", ".xapk"}
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", "build"}


def digest_stream(stream: BinaryIO) -> tuple[int, str, str]:
    digest = hashlib.sha256()
    size = 0
    prefix = bytearray()
    while True:
        block = stream.read(1024 * 1024)
        if not block:
            break
        size += len(block)
        digest.update(block)
        if len(prefix) < 64:
            prefix.extend(block[: 64 - len(prefix)])
    return size, digest.hexdigest(), prefix.hex(" ")


def describe_stream(source: str, stream: BinaryIO, entry: str | None = None) -> dict[str, object]:
    size, digest, prefix = digest_stream(stream)
    return {
        "source": source,
        "entry": entry,
        "size": size,
        "sha256": digest,
        "prefix_hex": prefix,
        "placeholder_one_byte_zero": size == 1 and prefix == "00",
    }


def scan_archive(path: Path) -> list[dict[str, object]]:
    records: list[dict[str, object]] = []
    try:
        with zipfile.ZipFile(path) as archive:
            for info in archive.infolist():
                name = Path(info.filename).name
                if not PAYLOAD_NAME.fullmatch(name) or info.is_dir():
                    continue
                with archive.open(info) as stream:
                    records.append(describe_stream(str(path), stream, info.filename))
    except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
        records.append({"source": str(path), "error": f"{type(exc).__name__}: {exc}"})
    return records


def iter_files(root: Path):
    if root.is_file():
        yield root
        return
    if not root.is_dir():
        return
    for current, dirnames, filenames in os.walk(root):
        dirnames[:] = [name for name in dirnames if name not in SKIP_DIRS]
        for filename in filenames:
            yield Path(current) / filename


def scan_root(root: Path) -> list[dict[str, object]]:
    records: list[dict[str, object]] = []
    for path in iter_files(root):
        if PAYLOAD_NAME.fullmatch(path.name):
            try:
                with path.open("rb") as stream:
                    records.append(describe_stream(str(path), stream))
            except OSError as exc:
                records.append({"source": str(path), "error": f"{type(exc).__name__}: {exc}"})
        elif path.suffix.lower() in ARCHIVE_SUFFIXES:
            records.extend(scan_archive(path))
    return records


def main() -> None:
    parser = argparse.ArgumentParser(description="Find and fingerprint Megapolis city_items binary payloads")
    parser.add_argument("roots", nargs="+", type=Path, help="files or directories to scan")
    parser.add_argument("--output", type=Path, help="optional JSON report path")
    args = parser.parse_args()

    records: list[dict[str, object]] = []
    for root in args.roots:
        records.extend(scan_root(root))
    payload = {"roots": [str(root) for root in args.roots], "matches": records}
    encoded = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(encoded, encoding="utf-8")
    print(encoded, end="")


if __name__ == "__main__":
    main()
