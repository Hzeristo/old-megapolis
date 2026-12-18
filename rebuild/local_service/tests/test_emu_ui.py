from __future__ import annotations

import importlib.util
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

_EMU_UI_PATH = Path(__file__).resolve().parents[1] / "tools" / "emu_ui.py"
_SPEC = importlib.util.spec_from_file_location("emu_ui", _EMU_UI_PATH)
assert _SPEC and _SPEC.loader
emu_ui = importlib.util.module_from_spec(_SPEC)
sys.modules["emu_ui"] = emu_ui
_SPEC.loader.exec_module(emu_ui)


class TestEmuUI(unittest.TestCase):
    def test_pan_cli_accepts_signed_axes(self) -> None:
        for axis, compass in (("+x", "se"), ("-x", "nw"), ("+y", "ne"), ("-y", "sw")):
            with self.subTest(axis=axis), patch.object(emu_ui.subprocess, "check_output") as adb:
                with redirect_stdout(io.StringIO()):
                    rc = emu_ui.main([
                        "--adb", "mock-adb", "-s", "emulator-5554", "pan", axis,
                        "--duration", "350", "--no-diff", "--wait", "0",
                    ])
                self.assertEqual(rc, 0)
                coords = emu_ui.compute_pan_swipe(compass)
                adb.assert_called_once_with([
                    "mock-adb", "-s", "emulator-5554", "shell", "input", "swipe",
                    *map(str, coords), "350",
                ])

    def test_safe_drag_zone_boundaries(self) -> None:
        # HUD margins that historically swallowed swipes -> MUST be rejected
        self.assertFalse(emu_ui.is_in_safe_drag_zone(1450, 140))  # top HUD
        self.assertFalse(emu_ui.is_in_safe_drag_zone(200, 500))   # left sidebar
        self.assertFalse(emu_ui.is_in_safe_drag_zone(1800, 400))  # right icons
        self.assertFalse(emu_ui.is_in_safe_drag_zone(960, 960))   # bottom dock
        # Central map viewport -> MUST be accepted
        self.assertTrue(emu_ui.is_in_safe_drag_zone(960, 540))
        self.assertTrue(emu_ui.is_in_safe_drag_zone(350, 240))
        self.assertTrue(emu_ui.is_in_safe_drag_zone(1550, 820))

    def test_pan_vectors_stay_in_safe_rect_and_invert_finger_direction(self) -> None:
        for direction in emu_ui.PAN_CAMERA_VECTORS:
            x1, y1, x2, y2 = emu_ui.compute_pan_swipe(direction, distance=900)
            self.assertTrue(
                emu_ui.is_in_safe_drag_zone(x1, y1),
                f"{direction} start {(x1, y1)} escaped SAFE_DRAG_RECT",
            )
            self.assertTrue(
                emu_ui.is_in_safe_drag_zone(x2, y2),
                f"{direction} end {(x2, y2)} escaped SAFE_DRAG_RECT",
            )

        # +x (SE): camera moves down-right -> finger must drag up-left
        x1, y1, x2, y2 = emu_ui.compute_pan_swipe("+x", distance=700)
        self.assertLess(x2, x1)
        self.assertLess(y2, y1)

        # +y (NE): camera moves up-right -> finger must drag down-left
        x1, y1, x2, y2 = emu_ui.compute_pan_swipe("+y", distance=700)
        self.assertLess(x2, x1)
        self.assertGreater(y2, y1)

        # -x (NW): camera moves up-left -> finger must drag down-right
        x1, y1, x2, y2 = emu_ui.compute_pan_swipe("-x", distance=700)
        self.assertGreater(x2, x1)
        self.assertGreater(y2, y1)

        # -y (SW): camera moves down-left -> finger must drag up-right
        x1, y1, x2, y2 = emu_ui.compute_pan_swipe("-y", distance=700)
        self.assertGreater(x2, x1)
        self.assertLess(y2, y1)

    def test_resolve_point_presets_and_coords(self) -> None:
        self.assertEqual(emu_ui.resolve_point("world_map", None), (1863, 388, "world_map"))
        self.assertEqual(emu_ui.resolve_point("dialog_close", None), (1566, 163, "dialog_close"))
        self.assertEqual(emu_ui.resolve_point("545", "875"), (545, 875, "xy"))
        self.assertEqual(emu_ui.resolve_point("545,875", None), (545, 875, "xy"))
        with self.assertRaises(ValueError):
            emu_ui.resolve_point("world_map", "100")

    def test_png_roundtrip_and_diff_classification(self) -> None:
        w, h = 640, 360
        base = bytearray([40, 120, 60, 255] * (w * h))
        png_bytes = emu_ui.encode_rgba_png(w, h, base)
        dw, dh, decoded = emu_ui.decode_png_pure_python(png_bytes)
        self.assertEqual((dw, dh), (w, h))
        self.assertEqual(decoded, base)

        # Identical -> NO-OP
        d0 = emu_ui.compare_rgba(w, h, base, w, h, base, safe_rect=(100, 80, 540, 280), step=4)
        self.assertTrue(d0.is_noop)
        self.assertEqual(d0.full_diff_pct, 0.0)
        self.assertIsNone(d0.changed_bbox)

        # Small bubble patch (~1% of frame) -> minor_ui with exact bbox
        bubble = bytearray(base)
        for y in range(120, 160):
            for x in range(200, 260):
                off = (y * w + x) * 4
                bubble[off : off + 4] = b"\xff\xff\xff\xff"
        d1 = emu_ui.compare_rgba(w, h, base, w, h, bubble, safe_rect=(100, 80, 540, 280), step=4)
        self.assertEqual(d1.status, "minor_ui")
        self.assertFalse(d1.is_noop)
        assert d1.changed_bbox is not None
        self.assertGreaterEqual(d1.changed_bbox[0], 200)
        self.assertLessEqual(d1.changed_bbox[2], 260)

        # Large dialog change -> major_change
        dlg = bytearray(base)
        for y in range(60, 300):
            for x in range(120, 520):
                off = (y * w + x) * 4
                dlg[off : off + 4] = b"\x20\x60\xd0\xff"
        d2 = emu_ui.compare_rgba(w, h, base, w, h, dlg, safe_rect=(100, 80, 540, 280), step=4)
        self.assertEqual(d2.status, "major_change")
        self.assertGreater(d2.viewport_diff_pct, 50.0)

    def test_grid_overlay_and_cli_unsafe_swipe_guardrail(self) -> None:
        w, h = 640, 360
        base = bytearray([30, 80, 40, 255] * (w * h))
        gridded = emu_ui.render_grid_overlay(
            w, h, base, minor_step=100, major_step=200, safe_rect=(100, 80, 540, 280), marks=[(320, 180, "TARGET")]
        )
        self.assertEqual(len(gridded), len(base))
        self.assertNotEqual(gridded, base)

        with tempfile.TemporaryDirectory() as tmp:
            p_in = Path(tmp) / "in.png"
            p_out = Path(tmp) / "out_grid.png"
            emu_ui.save_rgba_png(p_in, w, h, base)
            out_buf = io.StringIO()
            with redirect_stdout(out_buf):
                rc = emu_ui.main(["grid", str(p_in), str(p_out), "--mark", "320,180:OK"])
            self.assertEqual(rc, 0)
            self.assertTrue(p_out.exists())
            parsed = json.loads(out_buf.getvalue())
            self.assertEqual(parsed["size"], [w, h])
            self.assertEqual(parsed["marks"], 1)

        # Unsafe swipe starting on top HUD must fail with exit code 3 before touching ADB
        err_buf = io.StringIO()
        with redirect_stderr(err_buf):
            rc = emu_ui.main(["--adb", "nonexistent_adb", "swipe", "1450", "140", "450", "820"])
        self.assertEqual(rc, 3)
        self.assertIn("unsafe_drag_start", err_buf.getvalue())


if __name__ == "__main__":
    unittest.main()
