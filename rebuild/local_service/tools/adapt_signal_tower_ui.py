"""Adapt the 4.07 signal-tower bubble and its Simplified Chinese bonus label."""

from __future__ import annotations

import argparse
import json
import tempfile
import zipfile
from pathlib import Path


BONUS_KEY = '"*CityUberTelecomTootltipCoinsFromBonus"'
OLD_BONUS = f'{BONUS_KEY} = "从他们shen s身上得到的奖励";'.encode("utf-8")
NEW_BONUS = f'{BONUS_KEY} = "设施加成";'.encode("utf-8")
LABEL_TAGS = {"coins_for_resident", "coins_from_bonus", "coins_to_colect"}
LAYOUTS = {"city_uber_telecom_bubble_phone.json": 13, "city_uber_telecom_bubble_tablet.json": 16}


def widgets(layout: dict):
    yield layout
    for child in layout.get("children", []):
        yield from widgets(child)


def adapt_layout(raw: bytes, font_size: int) -> bytes:
    layout = json.loads(raw)
    for label in widgets(layout):
        if label.get("tag") in LABEL_TAGS:
            label["font"] = {"face": "Arial-BoldMT.otf", "size": font_size}
            label["color"] = [255, 255, 255, 255]
            label["text_shadow"] = True
            label["shadow_color"] = [0, 0, 0, 180]
            label["shadow_size"] = [-1, 1]
            label["rect"][3] = max(label["rect"][3], font_size + 2)
    return (json.dumps(layout, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def adapt_strings(raw: bytes) -> bytes:
    if raw.count(BONUS_KEY.encode("utf-8")) != 1 or (OLD_BONUS not in raw and NEW_BONUS not in raw):
        raise ValueError("Unexpected signal-tower bonus label")
    updated = raw.replace(OLD_BONUS, NEW_BONUS)
    return updated if len(updated) % 8192 else updated + b"\n"


def replace_zip_members(archive: Path, originals: dict[str, bytes], updated: dict[str, bytes]) -> None:
    with tempfile.TemporaryDirectory(dir=archive.parent) as temp:
        staged_zip = Path(temp) / archive.name
        with zipfile.ZipFile(archive) as existing:
            present = {name: existing.read(name) for name in updated if name in existing.namelist()}
            if any(raw not in (originals[name], updated[name]) for name, raw in present.items()):
                raise ValueError(f"Unexpected asset in {archive}")
            if present == updated:
                return
            with zipfile.ZipFile(staged_zip, "w", compression=zipfile.ZIP_DEFLATED) as output:
                output.comment = existing.comment
                for entry in existing.infolist():
                    payload = updated[entry.filename] if entry.filename in updated else existing.read(entry)
                    output.writestr(entry, payload)
                for name in updated:
                    if name not in present:
                        output.writestr(name, updated[name])
        staged_zip.replace(archive)


def adapt(static_root: Path, apk: Path) -> None:
    localization = static_root / "iCity/localization/code.zh.strings"
    font_archive = static_root / "iCity/ui/font_zh.zip"
    object_archive = static_root / "iCity/ui/object_images.city@2x.zip"
    original_strings = localization.read_bytes()
    updated_strings = adapt_strings(original_strings)
    # 4.07 reads its code strings from the font bundle on the device.
    with zipfile.ZipFile(font_archive) as font_bundle:
        code_strings = font_bundle.read("Code.strings.zh")
    updated_code_strings = adapt_strings(code_strings)

    with zipfile.ZipFile(apk) as source:
        originals = {name: source.read(f"assets/{name}") for name in LAYOUTS}
    layouts = {name: adapt_layout(raw, LAYOUTS[name]) for name, raw in originals.items()}
    replace_zip_members(object_archive, originals, layouts)
    replace_zip_members(font_archive, {"Code.strings.zh": code_strings}, {"Code.strings.zh": updated_code_strings})

    if updated_strings != original_strings:
        with tempfile.TemporaryDirectory(dir=localization.parent) as temp:
            staged_strings = Path(temp) / localization.name
            staged_strings.write_bytes(updated_strings)
            staged_strings.replace(localization)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("static_root", type=Path, help="Writable 4.07-adapted static root")
    parser.add_argument("apk", type=Path, help="Read-only Megapolis 4.07.22480 APK")
    args = parser.parse_args()
    adapt(args.static_root, args.apk)
