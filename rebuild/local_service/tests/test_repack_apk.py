from __future__ import annotations

import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]
TOOLS_DIR = Path(__file__).resolve().parents[1] / "tools"
NATIVE_TOOLS_DIR = REPO_ROOT / "rebuild" / "native_layer" / "tools"
for _d in (TOOLS_DIR, NATIVE_TOOLS_DIR):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

from patch_libaCity import (
    CATALOG_LOOKUP_ADDRESS,
    CATALOG_LOOKUP_NOTE_HEADER_OFFSET,
    PATCH_SETS,
    PLANE_ROUTE_PRESELECT_ADDRESS,
    PLANE_ROUTE_PRESELECT_CODE,
    patch_library,
)
from repack_apk import patch_manifest_keyboard_config_changes


def _build_synthetic_axml(activities: list[tuple[str, int]]) -> bytes:
    """Build a minimal valid Android binary AXML document containing <activity> elements."""
    strings = [
        "http://schemas.android.com/apk/res/android",
        "activity",
        "name",
        "configChanges",
    ]
    for act_name, _ in activities:
        if act_name not in strings:
            strings.append(act_name)

    str_index = {s: idx for idx, s in enumerate(strings)}

    # UTF-16LE string pool entries
    pool_blob = bytearray()
    offsets: list[int] = []
    for s in strings:
        offsets.append(len(pool_blob))
        encoded = s.encode("utf-16le")
        pool_blob += struct.pack("<H", len(s)) + encoded + b"\x00\x00"
    while len(pool_blob) % 4:
        pool_blob.append(0)

    sp_hdr_sz = 28
    str_start = sp_hdr_sz + 4 * len(strings)
    sp_sz = str_start + len(pool_blob)
    sp_chunk = (
        struct.pack("<HHIIIIII", 0x0001, sp_hdr_sz, sp_sz, len(strings), 0, 0, str_start, 0)
        + struct.pack(f"<{len(strings)}I", *offsets)
        + bytes(pool_blob)
    )

    elem_chunks = bytearray()
    for act_name, cfg_val in activities:
        attrs = (
            struct.pack("<IIIHBBI", str_index[strings[0]], str_index["name"], 0xFFFFFFFF, 8, 0, 0x03, str_index[act_name])
            + struct.pack("<IIIHBBI", str_index[strings[0]], str_index["configChanges"], 0xFFFFFFFF, 8, 0, 0x11, cfg_val)
        )
        # 16-byte ResXMLTree_node header + 20-byte ResXMLTree_attrExt + attrs
        chunk_sz = 16 + 20 + len(attrs)
        elem_chunks += struct.pack(
            "<HHIIIIIHHHHHH",
            0x0102,  # RES_XML_START_ELEMENT_TYPE
            16,
            chunk_sz,
            1,  # lineNumber
            0xFFFFFFFF,  # comment
            0xFFFFFFFF,  # ns
            str_index["activity"],
            20,  # attributeStart (relative to attrExt at offset 16)
            20,  # attributeSize
            2,  # attributeCount
            0,  # idIndex
            0,  # classIndex
            0,  # styleIndex
        )
        elem_chunks += attrs

    total_sz = 8 + len(sp_chunk) + len(elem_chunks)
    return struct.pack("<HHI", 0x0003, 8, total_sz) + sp_chunk + bytes(elem_chunks)


class RepackApkManifestPatchTests(unittest.TestCase):
    def test_adds_keyboard_bit_only_to_acity_and_is_idempotent(self) -> None:
        raw = _build_synthetic_axml(
            [
                ("com.socialquantum.acity.ACity", 0x04A0),
                ("com.socialquantum.acountry.OtherActivity", 0x0480),
            ]
        )

        patched, changed = patch_manifest_keyboard_config_changes(raw)
        self.assertTrue(changed)
        self.assertEqual(len(patched), len(raw))
        self.assertIn(struct.pack("<I", 0x04B0), patched)
        self.assertNotIn(struct.pack("<I", 0x04A0), patched)
        # OtherActivity configChanges (0x0480) stays untouched
        self.assertIn(struct.pack("<I", 0x0480), patched)

        patched_again, changed_again = patch_manifest_keyboard_config_changes(patched)
        self.assertFalse(changed_again)
        self.assertEqual(patched_again, patched)

    def test_non_axml_bytes_noop(self) -> None:
        raw = b"not a binary android manifest"
        patched, changed = patch_manifest_keyboard_config_changes(raw)
        self.assertFalse(changed)
        self.assertEqual(patched, raw)


def _decode_thumb2_branch(pc_addr: int, raw4: bytes) -> tuple[str, int]:
    hw1, hw2 = struct.unpack("<HH", raw4)
    if (hw1 & 0xF800) != 0xF000 or (hw2 & 0x9000) != 0x9000:
        raise AssertionError(f"not a Thumb-2 B.W/BL instruction: {raw4.hex(' ')}")
    kind = "bl" if (hw2 & 0x4000) else "b.w"
    s = (hw1 >> 10) & 1
    j1 = (hw2 >> 13) & 1
    j2 = (hw2 >> 11) & 1
    i1 = ~(j1 ^ s) & 1
    i2 = ~(j2 ^ s) & 1
    imm = (s << 24) | (i1 << 23) | (i2 << 22) | ((hw1 & 0x3FF) << 12) | ((hw2 & 0x7FF) << 1)
    if s:
        imm -= 1 << 25
    return kind, (pc_addr + 4 + imm) & 0xFFFFFFFF


class PlaneRoutePreselectPatchTests(unittest.TestCase):
    def test_thumb2_hook_relay_and_pic_targets_decode_cleanly(self) -> None:
        base_set = PATCH_SETS["offline-gameplay-room-info-bounds"]
        new_set = PATCH_SETS["offline-gameplay-plane-route-preselect"]
        self.assertEqual(new_set[: len(base_set)], base_set)
        added = {p["name"]: p for p in new_set[len(base_set) :]}
        self.assertEqual(set(added), {"hook-plane-route-dialog-on-init", "plane-route-preselect-relay"})

        hook = added["hook-plane-route-dialog-on-init"]
        relay = added["plane-route-preselect-relay"]
        self.assertEqual(
            _decode_thumb2_branch(hook["virtual_address"], hook["original"]),
            ("bl", 0x011357B0),
        )
        self.assertEqual(
            _decode_thumb2_branch(hook["virtual_address"], hook["replacement"]),
            ("bl", relay["virtual_address"]),
        )
        self.assertEqual(
            _decode_thumb2_branch(relay["virtual_address"], relay["replacement"]),
            ("b.w", PLANE_ROUTE_PRESELECT_ADDRESS),
        )

        # Verify PIC offset at +0x60 resolves to city_train_transport_station_route_dlg::on_init_dialog | 1
        pic_word = struct.unpack_from("<I", PLANE_ROUTE_PRESELECT_CODE, 0x60)[0]
        self.assertEqual(((PLANE_ROUTE_PRESELECT_ADDRESS + 0x08 + 4) + pic_word) & 0xFFFFFFFF, 0x011357B1)

    def test_patch_library_builds_valid_segment_on_baseline_so(self) -> None:
        baseline = REPO_ROOT / "analysis" / "runtime" / "native-baseline" / "libaCity.so"
        if not baseline.is_file():
            self.skipTest(f"missing local read-only baseline ELF: {baseline}")
        with tempfile.TemporaryDirectory() as td:
            out_so = Path(td) / "libaCity.so"
            report = Path(td) / "patch.json"
            patch_library(baseline, out_so, report, "offline-gameplay-plane-route-preselect")
            meta = json.loads(report.read_text(encoding="utf-8"))
            self.assertEqual(meta["status"], "feature_patch")
            patched = out_so.read_bytes()
            p_type, p_off, p_vaddr, p_paddr, p_filesz, p_memsz, p_flags, p_align = struct.unpack_from(
                "<8I", patched, CATALOG_LOOKUP_NOTE_HEADER_OFFSET
            )
            self.assertEqual((p_type, p_vaddr, p_paddr, p_flags, p_align), (1, CATALOG_LOOKUP_ADDRESS, CATALOG_LOOKUP_ADDRESS, 5, 4096))
            expected_size = PLANE_ROUTE_PRESELECT_ADDRESS - CATALOG_LOOKUP_ADDRESS + len(PLANE_ROUTE_PRESELECT_CODE)
            self.assertEqual((p_filesz, p_memsz), (expected_size, expected_size))
            code_off = p_off + (PLANE_ROUTE_PRESELECT_ADDRESS - CATALOG_LOOKUP_ADDRESS)
            self.assertEqual(patched[code_off : code_off + len(PLANE_ROUTE_PRESELECT_CODE)], PLANE_ROUTE_PRESELECT_CODE)
            self.assertEqual(patched[0x01142E18 : 0x01142E1C], bytes.fromhex("0e f3 ae d0"))
            self.assertEqual(patched[0x02050F78 : 0x02050F7C], bytes.fromhex("f3 f2 42 90"))


if __name__ == "__main__":
    unittest.main()
