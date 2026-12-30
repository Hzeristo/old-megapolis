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


def _decode_thumb2_mov_imm_w(raw4: bytes) -> tuple[int, int]:
    """Decode Thumb-2 T2 MOV.W Rd, #imm8 (S=0, i=0, imm3=0)."""
    hw1, hw2 = struct.unpack("<HH", raw4)
    if hw1 != 0xF04F or (hw2 & 0xF000) != 0x0000:
        raise AssertionError(f"not a simple Thumb-2 MOV.W Rd, #imm8: {raw4.hex(' ')}")
    rd = (hw2 >> 8) & 0xF
    imm8 = hw2 & 0xFF
    return rd, imm8


class FastTextureLoadPatchTests(unittest.TestCase):
    def test_thumb2_throttle_bypasses_and_concurrency_caps_decode_cleanly(self) -> None:
        base_set = PATCH_SETS["offline-gameplay-plane-route-preselect"]
        new_set = PATCH_SETS["offline-gameplay-fast-texture-load"]
        self.assertEqual(new_set[: len(base_set)], base_set)
        added = {p["name"]: p for p in new_set[len(base_set) :]}
        self.assertEqual(
            set(added),
            {
                "bypass-66ms-anim-texture-load-block",
                "bypass-200ms-need-reload-clear",
                "bypass-1000ms-batch-load-throttle",
                "raise-downloader-early-exit-cap-to-16",
                "raise-downloader-earth-tile-concurrency-to-16",
                "raise-downloader-normal-concurrency-to-16",
                "raise-downloader-empty-queue-cap-to-16",
            },
        )

        # Verify process_memory_mgt flag loads are zeroed via MOV.W Rd, #0
        self.assertEqual(_decode_thumb2_mov_imm_w(added["bypass-66ms-anim-texture-load-block"]["replacement"]), (0, 0))
        self.assertEqual(_decode_thumb2_mov_imm_w(added["bypass-200ms-need-reload-clear"]["replacement"]), (0, 0))
        self.assertEqual(_decode_thumb2_mov_imm_w(added["bypass-1000ms-batch-load-throttle"]["replacement"]), (3, 0))

        # Verify downloader concurrency caps are raised cleanly to 16 (CMP r1, #16 and MOV.W r9, #16)
        cmp_orig = struct.unpack("<H", added["raise-downloader-early-exit-cap-to-16"]["original"])[0]
        cmp_repl = struct.unpack("<H", added["raise-downloader-early-exit-cap-to-16"]["replacement"])[0]
        self.assertEqual(((cmp_orig >> 8) & 0xFF, cmp_orig & 0xFF), (0x29, 5))
        self.assertEqual(((cmp_repl >> 8) & 0xFF, cmp_repl & 0xFF), (0x29, 16))
        for name, expected_orig in (
            ("raise-downloader-earth-tile-concurrency-to-16", 2),
            ("raise-downloader-normal-concurrency-to-16", 5),
            ("raise-downloader-empty-queue-cap-to-16", 5),
        ):
            self.assertEqual(_decode_thumb2_mov_imm_w(added[name]["original"]), (9, expected_orig))
            self.assertEqual(_decode_thumb2_mov_imm_w(added[name]["replacement"]), (9, 16))

    def test_patch_library_builds_fast_texture_load_on_baseline_so(self) -> None:
        baseline = REPO_ROOT / "analysis" / "runtime" / "native-baseline" / "libaCity.so"
        if not baseline.is_file():
            self.skipTest(f"missing local read-only baseline ELF: {baseline}")
        with tempfile.TemporaryDirectory() as td:
            out_so = Path(td) / "libaCity.so"
            report = Path(td) / "patch.json"
            patch_library(baseline, out_so, report, "offline-gameplay-fast-texture-load")
            meta = json.loads(report.read_text(encoding="utf-8"))
            self.assertEqual(meta["status"], "feature_patch")
            patched = out_so.read_bytes()
            # Keeps the 0012 appended PT_LOAD segment intact without growing it
            p_type, p_off, p_vaddr, p_paddr, p_filesz, p_memsz, p_flags, p_align = struct.unpack_from(
                "<8I", patched, CATALOG_LOOKUP_NOTE_HEADER_OFFSET
            )
            self.assertEqual((p_type, p_vaddr, p_paddr, p_flags, p_align), (1, CATALOG_LOOKUP_ADDRESS, CATALOG_LOOKUP_ADDRESS, 5, 4096))
            expected_size = PLANE_ROUTE_PRESELECT_ADDRESS - CATALOG_LOOKUP_ADDRESS + len(PLANE_ROUTE_PRESELECT_CODE)
            self.assertEqual((p_filesz, p_memsz), (expected_size, expected_size))
            # Verify all 7 in-place edits landed at exact file offsets
            self.assertEqual(patched[0x01E451AE : 0x01E451B2], bytes.fromhex("4f f0 00 00"))
            self.assertEqual(patched[0x01E4522E : 0x01E45232], bytes.fromhex("4f f0 00 00"))
            self.assertEqual(patched[0x01E45264 : 0x01E45268], bytes.fromhex("4f f0 00 03"))
            self.assertEqual(patched[0x01E43202 : 0x01E43204], bytes.fromhex("10 29"))
            self.assertEqual(patched[0x01E43228 : 0x01E4322C], bytes.fromhex("4f f0 10 09"))
            self.assertEqual(patched[0x01E43232 : 0x01E43236], bytes.fromhex("4f f0 10 09"))
            self.assertEqual(patched[0x01E43238 : 0x01E4323C], bytes.fromhex("4f f0 10 09"))


class WheelZoomBridgeTests(unittest.TestCase):
    def test_normalize_cursor_and_format_wheel_command(self) -> None:
        from wheel_zoom_bridge import format_wheel_command, normalize_cursor_in_rect

        rect = (125, 163, 1345, 849)
        self.assertIsNone(normalize_cursor_in_rect(100, 300, rect))
        self.assertIsNone(normalize_cursor_in_rect(1360, 300, rect))
        self.assertIsNone(normalize_cursor_in_rect(500, 100, rect))
        self.assertEqual(normalize_cursor_in_rect(125, 163, rect), (0.0, 0.0))
        self.assertEqual(normalize_cursor_in_rect(1345, 849, rect), (1.0, 1.0))
        nx, ny = normalize_cursor_in_rect(735, 506, rect)
        self.assertAlmostEqual(nx, 0.5, places=3)
        self.assertAlmostEqual(ny, 0.5, places=3)

        self.assertEqual(format_wheel_command(0.5, 0.25, 1.0), b"0.5000 0.2500 1.000\n")
        self.assertEqual(format_wheel_command(-0.2, 1.4, -9.0), b"0.0000 1.0000 -3.000\n")

    def test_coalescer_and_loopback_tcp_client_roundtrip(self) -> None:
        import socket
        import threading
        from wheel_zoom_bridge import WheelCoalescer, WheelTcpClient

        coal = WheelCoalescer()
        coal.push(0.2, 0.3, 1.0)
        coal.push(0.4, 0.6, 1.0)
        self.assertEqual(coal.pop_wait(timeout=0.1), (0.4, 0.6, 2.0))
        # Flipping direction resets pending delta immediately
        coal.push(0.4, 0.6, 1.0)
        coal.push(0.7, 0.8, -1.0)
        self.assertEqual(coal.pop_wait(timeout=0.1), (0.7, 0.8, -1.0))

        received: list[bytes] = []
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.bind(("127.0.0.1", 0))
        port = srv.getsockname()[1]
        srv.listen(2)

        def _accept_two() -> None:
            for _ in range(2):
                conn, _ = srv.accept()
                with conn:
                    data = conn.recv(128)
                    received.append(data)
                    if data.strip() == b"PING":
                        conn.sendall(b"PONG\n")

        t = threading.Thread(target=_accept_two, daemon=True)
        t.start()
        try:
            client = WheelTcpClient(port=port, timeout=1.0)
            self.assertTrue(client.ping())
            # Force drop and verify transparent reconnect on send_wheel
            client.close()
            self.assertTrue(client.send_wheel(0.5, 0.5, -1.0))
            client.close()
            t.join(timeout=2.0)
        finally:
            srv.close()

        self.assertEqual(received, [b"PING\n", b"0.5000 0.5000 -1.000\n"])


if __name__ == "__main__":
    unittest.main()
