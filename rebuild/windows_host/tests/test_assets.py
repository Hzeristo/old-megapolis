"""Offline cache and command-queue regressions. No workspace assets or player state."""

from contextlib import closing
from hashlib import sha256
from http.client import HTTPConnection
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from xml.etree import ElementTree as ET

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import asset_cache
import bench_view
import ui_device
import host
from private_gateway import endpoint
from static_config import load_static_config


class AssetStorageTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.info = {"apk_sha256": "apk1", "static_sha256": {"textures_2.plist.108": "terrain"}}

    def run_folder(self, name):
        d = self.base / name
        d.mkdir()
        return d

    def test_clean_exit_cannot_mask_texture_failures(self):
        self.assertTrue(host.resource_failure({"requested normal image, but loaded downsampled": 1}))
        self.assertTrue(host.resource_failure({"HALT marked": 1}))
        self.assertTrue(host.resource_failure({"local_transfer_failed": 1}))
        self.assertFalse(host.resource_failure({"HALT marked": 0, "failed opening file null": 10}))

    def test_pack_recovers_only_matching_inputs_and_failed_run_does_not_replace_it(self):
        # Exercise publication here. The VM checks the asset paths and file format separately.
        one = self.run_folder("one")
        with asset_cache.mounted(one, self.info, True, revision=7):
            self.assertFalse((one / "textures.in").exists())
            (one / "textures.out").write_bytes(b"complete")
        two = self.run_folder("two")
        with self.assertRaisesRegex(RuntimeError, "aborted"):
            with asset_cache.mounted(two, self.info, True, revision=7):
                self.assertEqual((two / "textures.in").read_bytes(), b"complete")
                (two / "textures.out").write_bytes(b"abandoned")
                raise RuntimeError("aborted")
        self.assertFalse((two / "textures.in").exists())
        three = self.run_folder("three")
        with asset_cache.mounted(three, self.info, True, revision=7):
            self.assertEqual((three / "textures.in").read_bytes(), b"complete")
        other = self.run_folder("other")
        for change in ({"apk_sha256": "apk2"}, {"static_sha256": {"textures_2.plist.108": "new"}}):
            with asset_cache.mounted(other, {**self.info, **change}, True, revision=7):
                self.assertFalse((other / "textures.in").exists())
        with asset_cache.mounted(other, self.info, True, revision=8):
            self.assertFalse((other / "textures.in").exists())
        with asset_cache.mounted(other, self.info, False, revision=7):
            self.assertFalse((other / "textures.in").exists())

    def test_private_gateway_uses_release_selected_before_spawn(self):
        version = self.base / "content/static_revision.txt"
        version.parent.mkdir()
        version.write_text("503", encoding="ascii")
        config = load_static_config(self.base)
        config.root.mkdir(parents=True)
        (config.root / "city_items_2_407.bin").write_bytes(b"fixture")
        (config.root / "default_city.xml").write_bytes(b"<country/>")
        config.catalog.write_text("{}", encoding="utf8")
        version.write_text("504", encoding="ascii")

        host.WORK.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=host.WORK) as tmp, endpoint(Path(tmp), config=config) as gw:
            with closing(HTTPConnection(gw["host"], gw["port"], timeout=5)) as client:
                client.request("GET", "/revision.xml")
                revision = ET.fromstring(client.getresponse().read())
                self.assertEqual(revision.findtext("revision"), "503")
                client.request("GET", "/city_items_2.bin")
                self.assertEqual(client.getresponse().read(), b"fixture")

    def test_corrupt_pack_is_not_attached(self):
        orig = self.run_folder("origin")
        with asset_cache.mounted(orig, self.info, True, revision=7):
            (orig / "textures.out").write_bytes(b"complete")
        (pack,) = self.base.glob("texture-store/*/cache.pack")
        self.assertEqual(pack.with_name("sha256").read_text("ascii"), sha256(b"complete").hexdigest())
        pack.write_bytes(b"corrupt")
        other = self.run_folder("next")
        with asset_cache.mounted(other, self.info, True, revision=7):
            self.assertFalse((other / "textures.in").exists())
            self.assertTrue(self.info["texture_cache"]["invalidated"])

    def test_temporary_ack_sharing_violation_retries_without_repeating_input(self):
        session = object.__new__(ui_device.DesktopDevice)
        session.folder = self.base
        session.version = 2
        session.key = 73
        ack = self.base / "ack-42"
        ack.write_text("73 42 tap", encoding="ascii")
        read_text = Path.read_text
        attempts = []

        def read(path, *args, **kwargs):
            if path == ack:
                attempts.append(read_text(self.base / "request", encoding="ascii"))
                if len(attempts) == 1:
                    raise PermissionError("rename still open")
            return read_text(path, *args, **kwargs)

        with (
            patch.object(ui_device.secrets, "randbits", return_value=41) as nonce,
            patch.object(Path, "read_text", read),
        ):
            session._send("tap", 8, 15)
        nonce.assert_called_once()
        self.assertEqual(attempts, ["73 42 tap 8 15\n"] * 2)
        self.assertFalse(ack.exists())

    def test_visual_metric_counts_changed_pixels_once_and_ignores_small_variations(self):
        a = [bytes([24, 25, 0, 9]), bytes([0, 30, 0, 0]), bytes([0, 0, 80, 0])]
        b = [bytes(4)] * 3
        self.assertEqual(bench_view.difference(a, b), 50)
        self.assertRaises(ValueError, bench_view.difference, a, b[:2])

    def test_empty_and_unfinished_command_queues_are_distinct(self):
        queue = self.base / "client-queue.xml"
        self.assertEqual(host.command_queue(self.base), "absent")
        for xml, expected in [
            ("<requests inprogress='0' server_timestamp_delta='1'/>", "empty"),
            ("<requests inprogress='1'/>", "pending"),
            ("<requests inprogress='0'><clean item_id='7'/></requests>", "pending"),
            ("<requests inprogress='0'>", "unreadable"),
            ("<stats/>", "pending"),
        ]:
            with self.subTest(xml=xml):
                queue.write_text(xml, encoding="ascii")
                self.assertEqual(host.command_queue(self.base), expected)
