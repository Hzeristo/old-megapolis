from __future__ import annotations

import struct
import sys
import unittest
from pathlib import Path


TOOLS_DIR = Path(__file__).resolve().parents[1] / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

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


if __name__ == "__main__":
    unittest.main()
