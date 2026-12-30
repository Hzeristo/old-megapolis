"""Compile the 4.07 contract invitation data and the matching ABBA payout."""

from __future__ import annotations

import argparse
import json
import re
import struct
from collections.abc import Collection, Iterator
from pathlib import Path

from .abba_adapter import _extract_top_level_yaml_section, _locate_string_table, _read_count, _skip_abba2_value

CONTRACT_ASSISTANCE_TITLE_PREFIX = "[F]/"
_DESCRIPTION_LINE_RE = re.compile(r'^"([^"]+):description"(\s*=\s*")((?:[^"\\]|\\.)*)(";\s*)(\r?\n?)$')


def prefix_contract_assistance_titles(
    localization_dir: Path,
    contract_ids: Collection[str],
    *,
    prefix: str = CONTRACT_ASSISTANCE_TITLE_PREFIX,
) -> int:
    """Prefix friend-assisted contract titles in `items.city.*.strings` idempotently."""
    targets = set(contract_ids)
    if not targets or not prefix or not localization_dir.is_dir():
        return 0
    updated_entries = 0
    for strings_path in sorted(localization_dir.glob("items.city.*.strings")):
        raw = strings_path.read_bytes()
        text = raw.decode("utf-8")
        out_lines: list[str] = []
        changed = False
        for line in text.splitlines(keepends=True):
            match = _DESCRIPTION_LINE_RE.match(line)
            if match and match.group(1) in targets:
                value = match.group(3)
                if not value.startswith(prefix):
                    line = f'"{match.group(1)}:description"{match.group(2)}{prefix}{value}{match.group(4)}{match.group(5)}'
                    changed = True
                    updated_entries += 1
            out_lines.append(line)
        if not changed:
            continue
        updated_bytes = "".join(out_lines).encode("utf-8")
        if len(updated_bytes) % 8192 == 0:
            updated_bytes += b"\n"
        tmp = strings_path.with_suffix(".strings.tmp")
        tmp.write_bytes(updated_bytes)
        tmp.replace(strings_path)
    return updated_entries


def _fields(buf: bytearray, pos: int) -> Iterator[tuple[int, int]]:
    tag = buf[pos]
    if not tag & 0xC0 or tag & 0x3F:
        return
    count, pos = _read_count(buf, pos + 1, tag & 0xC0)
    for _ in range(count):
        key = struct.unpack_from("<H", buf, pos)[0]
        pos += 2
        yield key, pos
        pos = _skip_abba2_value(buf, pos)


def compile_contract_assistance(
    items_path: Path,
    hierarchy_path: Path,
    requests_path: Path,
    catalog_path: Path | None = None,
    *,
    localization_dir: Path | None = None,
) -> int:
    """Set the native per-seat bonus to 15% and optionally export the rules."""
    hierarchy = hierarchy_path.read_text(encoding="utf-8-sig")
    mapping = _extract_top_level_yaml_section(hierarchy, "contract_request_map")
    if not mapping:
        raise ValueError("Missing contract_request_map")
    invites = dict(re.findall(r'^  (\w+):\s*[\"\']?([\w]+)', mapping, re.M))
    text = requests_path.read_text(encoding="utf-8-sig")
    request_blocks = re.split(r"^  (\w+):[^\n]*\n", text, flags=re.M)
    visits = {
        name for name, body in zip(request_blocks[1::2], request_blocks[2::2], strict=True)
        if re.search(r"^    request_type: visit\s*$", body, re.M)
        and re.search(r"^    (?:<<: \*visit|subtype: help_contract)\s*$", body, re.M)
    }

    buf = bytearray(items_path.read_bytes())
    pool, offsets = _locate_string_table(buf)

    def string(pos: int | None) -> str:
        if pos is None or buf[pos] != 8:
            return ""
        start = pool + offsets[struct.unpack_from("<I", buf, pos + 1)[0]]
        return buf[start:buf.index(0, start)].decode("utf-8", "replace")

    object_fields = {}
    for key, pos in _fields(buf, 8):
        if key not in {500, 620, 630, 10200, 10356, 41900}:
            fields = dict(_fields(buf, pos))
            name = string(fields.get(58))
            if name:
                object_fields[name] = fields

    rules = {}
    for name, fields in object_fields.items():
        if invites.get(name) not in visits or 10020 not in fields:
            continue
        if string(fields.get(59)) != "slot_contract_base" or string(fields.get(10011)) != "slots":
            continue
        if 24 not in fields or buf[fields[24]] != 4:
            continue
        reward = struct.unpack_from("<i", buf, fields[24] + 1)[0]
        variants: dict[str, list] = {}
        bonus_offsets = []
        for _, variant_pos in _fields(buf, fields[10020]):
            variant = dict(_fields(buf, variant_pos))
            building = string(variant.get(10022))
            if not building or any(k not in variant or buf[variant[k]] != 4 for k in (10023, 10024, 10025)):
                raise ValueError(f"Invalid contract assistance variant for {name}")
            slots, extra_slots = (struct.unpack_from("<i", buf, variant[k] + 1)[0] for k in (10023, 10024))
            if extra_slots:
                raise ValueError(f"Unsupported per-building slot increment for {name}")
            reference = object_fields.get(building)
            if reference:
                primary_tag = next(
                    (string(pos) for key, pos in _fields(buf, reference[72]) if key == 73), ""
                ) if 72 in reference else ""
                group = primary_tag or building
                variants[building] = [group, slots]
                bonus_offsets.append(variant[10025] + 1)
            else:
                struct.pack_into("<i", buf, variant[10025] + 1, 0)
        if not bonus_offsets or reward <= 0:
            continue
        # Each active variant supplies the same rate. The native slot reward
        # reducer takes the maximum over concurrent building groups.
        bonus = reward * 15 // 100
        for offset in bonus_offsets:
            struct.pack_into("<i", buf, offset, bonus)
        rules[name] = {
            "request": invites[name], "variants": variants, "bonus_coins": bonus,
        }

    if not rules:
        raise ValueError("No supported contract assistance rules found")
    items_tmp = items_path.with_suffix(".bin.tmp")
    if catalog_path is not None:
        catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
        catalog["configs"]["contract_assistance"] = {
            name: rule for name, rule in rules.items() if name in catalog["objects"]
        }
        catalog_tmp = catalog_path.with_suffix(".json.tmp")
        catalog_tmp.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    items_tmp.write_bytes(buf)
    items_tmp.replace(items_path)
    if catalog_path is not None:
        catalog_tmp.replace(catalog_path)
    loc_dir = localization_dir if localization_dir is not None else items_path.parent / "iCity" / "localization"
    if loc_dir.is_dir():
        prefix_contract_assistance_titles(loc_dir, rules)
    return len(rules)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("static_root", type=Path)
    parser.add_argument("catalog", nargs="?", type=Path)
    args = parser.parse_args()
    root = args.static_root
    count = compile_contract_assistance(
        root / "city_items_2_407.bin", root / "city_hierarchy_407.yml", root / "city_requests.yml", args.catalog
    )
    print(f"Configured contract assistance for {count} contracts")


if __name__ == "__main__":
    main()
