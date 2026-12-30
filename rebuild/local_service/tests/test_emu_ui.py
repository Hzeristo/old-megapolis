from __future__ import annotations

import base64
import importlib.util
import io
import json
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

_EMU_UI_PATH = Path(__file__).resolve().parents[1] / "tools" / "emu_ui.py"
_SPEC = importlib.util.spec_from_file_location("emu_ui", _EMU_UI_PATH)
assert _SPEC and _SPEC.loader
emu_ui = importlib.util.module_from_spec(_SPEC)
sys.modules["emu_ui"] = emu_ui
_SPEC.loader.exec_module(emu_ui)


class _MockTaServer:
    """In-process HTTP server mimicking Megapolis 4.07 `sqc_mt_agent`."""

    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.zoom = 0.1
        self.scroll_pos = [0.0, 0.0]
        self.fail_next_action: str | None = None
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args) -> None:  # noqa: A002
                return

            def do_GET(self) -> None:
                if self.path == "/dumptree":
                    body = 'onJsonp({"result":"OK","message":{"className":"root","children":[]}})'.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_response(404)
                self.end_headers()

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length).decode("utf-8")
                req = json.loads(raw)
                decoded_args = [
                    base64.b64decode(a.encode("ascii")).decode("utf-8")
                    for a in req.get("args", [])
                ]
                parent.requests.append({
                    "mtcommand": req.get("mtcommand"),
                    "componentType": req.get("componentType"),
                    "action": req.get("action"),
                    "raw_args": req.get("args", []),
                    "args": decoded_args,
                })
                resp = parent._dispatch(req, decoded_args)
                body = json.dumps(resp).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self._httpd = HTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    def _dispatch(self, req: dict, args: list[str]) -> dict:
        cmd = req.get("mtcommand")
        if cmd == "PING":
            return {
                "result": "OK",
                "message": {"game_ready": True, "screen_size": [1920, 1080], "gameErrors": []},
                "fps": "59.00",
            }
        action = req.get("action")
        if parent_fail := self.fail_next_action:
            if action == parent_fail:
                self.fail_next_action = None
                return {"result": "ERROR", "message": "Object not found"}
        if action == "setZoom":
            self.zoom = float(args[0])
            return {"result": "OK", "message": "set zoom"}
        if action == "getScreenOptions":
            return {"result": "OK", "message": {"type": "2d", "zoom": [f"{self.zoom:g}", "0.1", "0.9"]}}
        if action == "ScrollToFieldPos":
            self.scroll_pos = [float(args[0]) * 10.0, -float(args[1])]
            return {"result": "OK", "message": ""}
        if action == "GetScrollPos":
            return {"result": "OK", "message": list(self.scroll_pos)}
        if action == "GetFieldToScreen":
            return {"result": "OK", "message": [340.0, 191.0]}
        if action == "ScrollToObjectById":
            return {"result": "OK", "message": f"Field focused on {args[0]}"}
        if action == "tap_by_id":
            return {"result": "OK", "message": "tap processed"}
        if action == "getGameObjByPos":
            return {
                "result": "OK",
                "message": [{"name": "airport_terminal_stage1", "id": 8645305, "field_coords": [int(args[0]), int(args[1]), 3, 3]}],
            }
        if action == "getGameObjById":
            return {
                "result": "OK",
                "message": {"name": "airport_terminal_stage1", "id": int(args[0]), "field_coords": [41, 74, 3, 3]},
            }
        if action == "get_object_point_by_id":
            return {"result": "OK", "message": [393.0, 131.0]}
        return {"result": "ERROR", "message": f"Unknown command {action}"}

    def __enter__(self) -> "_MockTaServer":
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()


class TestEmuUI(unittest.TestCase):
    def test_drag_commands_removed_from_cli(self) -> None:
        for removed in ("pan", "swipe"):
            with self.subTest(cmd=removed), redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as ctx:
                    emu_ui.build_parser().parse_args([removed])
                self.assertEqual(ctx.exception.code, 2)

    def test_update_settings_ini_text_has_no_spaces_around_equals(self) -> None:
        fresh = emu_ui.update_settings_ini_text("", enabled=True, port=16863)
        self.assertEqual(fresh, "[test]\nserver_enable=1\nserver_port=16863\n")

        # Preserves unrelated sections and sibling keys in [test]
        existing = "[logs]\nlevel=6\n\n[test]\nwidget_inspector_enable=1\nserver_enable = 0\n"
        enabled = emu_ui.update_settings_ini_text(existing, enabled=True, port=16864)
        self.assertEqual(
            enabled,
            "[logs]\nlevel=6\n\n[test]\nwidget_inspector_enable=1\nserver_enable=1\nserver_port=16864\n",
        )

        # Disabling removes only TA server keys and preserves the rest
        disabled = emu_ui.update_settings_ini_text(enabled or "", enabled=False)
        self.assertEqual(disabled, "[logs]\nlevel=6\n\n[test]\nwidget_inspector_enable=1\n")

        # Disabling when only TA keys exist yields None (remove settings.ini)
        self.assertIsNone(emu_ui.update_settings_ini_text(fresh or "", enabled=False))

    def test_ta_wire_encoding_and_dumptree_parsing(self) -> None:
        payload = emu_ui.build_ta_payload("PLAY", component_type="field", action="ScrollToFieldPos", args=[41, 74])
        self.assertEqual(payload["mtcommand"], "PLAY")
        self.assertEqual(payload["componentType"], "field")
        self.assertEqual(payload["monkeyId"], "*")
        self.assertEqual(payload["args"], ["NDE=", "NzQ="])

        self.assertEqual(
            emu_ui.parse_dumptree_response('onJsonp({"result":"OK","message":{"className":"root"}})'),
            {"result": "OK", "message": {"className": "root"}},
        )
        self.assertEqual(
            emu_ui.parse_dumptree_response('onJsonp({"message":"中文);"});\r\n'),
            {"message": "中文);"},
        )
        self.assertEqual(
            emu_ui.parse_dumptree_response('{"result":"OK"}'),
            {"result": "OK"},
        )

    def test_windows_target_never_selects_adb_and_waits_for_guest(self) -> None:
        device = Mock()
        adapter = Mock()
        adapter.DesktopDevice.return_value = device
        base = ["--winhost", "my-city"]
        with (
            _MockTaServer() as srv,
            patch.dict(sys.modules, {"ui_device": adapter}),
            patch.object(emu_ui, "find_adb", side_effect=AssertionError("should not select a device")),
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ):
            device.port = srv.port
            device.width, device.height = 3840, 2160
            self.assertEqual(emu_ui.main([*base, "-s", "emulator-5554", "ping"]), 2)
            self.assertEqual(emu_ui.main([*base, "ta-enable"]), 2)
            adapter.DesktopDevice.assert_not_called()
            with patch.object(emu_ui.TaClient, "ping", return_value={"message": {"game_ready": False}}):
                self.assertEqual(emu_ui.main([*base, "dumptree"]), 4)
                self.assertEqual(emu_ui.main([*base, "tap", "123", "456"]), 4)
            device.tap.assert_not_called()
            self.assertEqual(emu_ui.main([*base, "tap", "world_map"]), 2)
            device.tap.assert_not_called()
            self.assertEqual(emu_ui.main([*base, "goto", "8", "57", "--no-diff", "--wait", "0"]), 0)
            self.assertEqual(srv.scroll_pos, [80.0, -57.0])
            self.assertEqual(emu_ui.main([*base, "ta-disable"]), 0)
            device.close.assert_called_once_with()

    def test_ta_cli_commands_against_mock_http_server(self) -> None:
        with _MockTaServer() as srv:
            base = ["--adb", "mock-adb", "-s", "emulator-5554", "--ta-port", str(srv.port)]

            # ping
            out = io.StringIO()
            with redirect_stdout(out):
                rc = emu_ui.main([*base, "ping"])
            self.assertEqual(rc, 0)
            self.assertTrue(json.loads(out.getvalue())["message"]["game_ready"])

            # goto with --zoom sets zoom before ScrollToFieldPos
            srv.requests.clear()
            out = io.StringIO()
            with redirect_stdout(out):
                rc = emu_ui.main([*base, "goto", "41", "74", "--zoom", "0.5", "--no-diff", "--wait", "0"])
            self.assertEqual(rc, 0)
            parsed = json.loads(out.getvalue())
            self.assertEqual(parsed["tile"], [41, 74])
            self.assertEqual(parsed["logical_screen"], [340.0, 191.0])
            self.assertEqual(
                [(r["action"], r["args"]) for r in srv.requests],
                [
                    ("setZoom", ["0.5"]),
                    ("getScreenOptions", []),
                    ("ScrollToFieldPos", ["41", "74"]),
                    ("GetScrollPos", []),
                    ("GetFieldToScreen", ["41", "74"]),
                ],
            )

            # focus
            srv.requests.clear()
            out = io.StringIO()
            with redirect_stdout(out):
                rc = emu_ui.main([*base, "focus", "8645305", "--no-diff", "--wait", "0"])
            self.assertEqual(rc, 0)
            parsed = json.loads(out.getvalue())
            self.assertEqual(parsed["ta_message"], "Field focused on 8645305")
            self.assertEqual(parsed["object"]["name"], "airport_terminal_stage1")

            # zoom
            out = io.StringIO()
            with redirect_stdout(out):
                rc = emu_ui.main([*base, "zoom", "0.6", "--no-diff", "--wait", "0"])
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(out.getvalue())["screen_options"]["zoom"][0], "0.6")

            # tap-id with --focus
            srv.requests.clear()
            out = io.StringIO()
            with redirect_stdout(out):
                rc = emu_ui.main([*base, "tap-id", "8645305", "--focus", "--no-diff", "--wait", "0"])
            self.assertEqual(rc, 0)
            self.assertEqual(
                [(r["action"], r["args"]) for r in srv.requests],
                [("ScrollToObjectById", ["8645305"]), ("tap_by_id", ["8645305"])],
            )

            # obj --at / --id / --tile-screen
            out = io.StringIO()
            with redirect_stdout(out):
                rc = emu_ui.main([*base, "obj", "--at", "41", "74"])
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(out.getvalue())["objects"][0]["id"], 8645305)

            out = io.StringIO()
            with redirect_stdout(out):
                rc = emu_ui.main([*base, "obj", "--id", "8645305"])
            self.assertEqual(rc, 0)
            obj_res = json.loads(out.getvalue())
            self.assertEqual(obj_res["object"]["name"], "airport_terminal_stage1")
            self.assertEqual(obj_res["logical_point"], [393.0, 131.0])

            out = io.StringIO()
            with redirect_stdout(out):
                rc = emu_ui.main([*base, "obj", "--tile-screen", "41", "74"])
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(out.getvalue())["logical_screen"], [340.0, 191.0])

            # dumptree -> file
            with tempfile.TemporaryDirectory() as tmp:
                tree_path = Path(tmp) / "tree.json"
                out = io.StringIO()
                with redirect_stdout(out):
                    rc = emu_ui.main([*base, "dumptree", "--out", str(tree_path)])
                self.assertEqual(rc, 0)
                self.assertEqual(json.loads(tree_path.read_text(encoding="utf-8"))["message"]["className"], "root")

            # TA command error returns exit code 5
            srv.fail_next_action = "getGameObjById"
            err = io.StringIO()
            with redirect_stderr(err):
                rc = emu_ui.main([*base, "obj", "--id", "999999"])
            self.assertEqual(rc, 5)
            self.assertIn("ta_command_failed", err.getvalue())

    def test_ta_enable_and_disable_adb_flow(self) -> None:
        written: list[tuple[str, str]] = []
        removed: list[str] = []
        forwarded: list[tuple[int, int]] = []
        unforwarded: list[int] = []

        with (
            patch.object(emu_ui.AdbRunner, "read_device_text", return_value=None),
            patch.object(emu_ui.AdbRunner, "write_device_text", side_effect=lambda p, c: written.append((p, c))),
            patch.object(emu_ui.AdbRunner, "forward", side_effect=lambda hp, dp: forwarded.append((hp, dp))),
            redirect_stdout(io.StringIO()),
        ):
            rc = emu_ui.main(["--adb", "mock-adb", "-s", "emulator-5554", "ta-enable"])
        self.assertEqual(rc, 0)
        self.assertEqual(written, [(emu_ui.DEVICE_SETTINGS_INI, "[test]\nserver_enable=1\nserver_port=16863\n")])
        self.assertEqual(forwarded, [(16863, 16863)])

        with (
            patch.object(
                emu_ui.AdbRunner,
                "read_device_text",
                return_value="[test]\nserver_enable=1\nserver_port=16863\n",
            ),
            patch.object(emu_ui.AdbRunner, "remove_device_file", side_effect=lambda p: removed.append(p)),
            patch.object(emu_ui.AdbRunner, "remove_forward", side_effect=lambda hp: unforwarded.append(hp)),
            redirect_stdout(io.StringIO()),
        ):
            rc = emu_ui.main(["--adb", "mock-adb", "-s", "emulator-5554", "ta-disable"])
        self.assertEqual(rc, 0)
        self.assertEqual(removed, [emu_ui.DEVICE_SETTINGS_INI])
        self.assertEqual(unforwarded, [16863])

    def test_presets_and_resolve_point(self) -> None:
        out = io.StringIO()
        with redirect_stdout(out):
            rc = emu_ui.main(["presets"])
        self.assertEqual(rc, 0)
        presets = json.loads(out.getvalue())
        self.assertEqual(presets["ta_default_port"], 16863)
        self.assertNotIn("pan_directions", presets)
        self.assertNotIn("safe_drag_rect", presets)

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

    def test_grid_overlay_cli(self) -> None:
        w, h = 640, 360
        base = bytearray([30, 80, 40, 255] * (w * h))
        gridded = emu_ui.render_grid_overlay(
            w, h, base, minor_step=100, major_step=200, marks=[(320, 180, "TARGET")]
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


if __name__ == "__main__":
    unittest.main()
