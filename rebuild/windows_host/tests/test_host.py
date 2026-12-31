"""Run from rebuild/windows_host with python -B -m unittest discover -s tests -v."""

import json
import os
from contextlib import redirect_stderr
from io import StringIO
from argparse import Namespace
from pathlib import Path
import re
import sqlite3
from struct import pack, unpack_from
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import dex_contract
import check_run
import elf407
import host
import snapshot
from emu_ui import encode_rgba_png


class DisplayOptions(TestCase):
    def test_prerequisite_mode_separate_from_experimental_arm_core(self):
        for mode in ("guest", "serial", "native", "compare"):
            with patch.object(sys, "argv", ["host", "--prerequisites", mode]):
                options = host.parse()
            self.assertEqual(options.prerequisites, mode)
            self.assertFalse(options.parallel)
            self.assertEqual(options.quest_counts, "guest")

    def test_refresh_parts_are_independent_and_observable(self):
        with patch.object(sys, "argv", ["host", "--city-totals", "native"]):
            flags = host.parse()
        self.assertEqual((flags.city_totals, flags.quest_counts), ("native", "guest"))
        row = dict(
            pending=0,
            passes=2,
            fallback=0,
            compared=2,
            applied=0,
            seeded=0,
            objects=7,
            side=1,
            changes=2,
            checked=234,
        )
        check_run.check_refresh({"quest_counts": "compare"}, {"quests": row})
        for change in (
            dict(checked=233),
            dict(pending=1),
            dict(side=7),
            dict(passes=3),
            dict(passes=3, fallback=1),
        ):
            with self.assertRaises(ValueError):
                check_run.check_refresh({"quest_counts": "compare"}, {"quests": {**row, **change}})
        with self.assertRaises(ValueError):
            check_run.check_refresh({"city_totals": "native"}, {"city": {**row, "compared": 0, "seeded": 2}})

    def test_quad_dispatch_needs_a_verified_batch_layout(self):
        with patch.object(sys, "argv", ["host", "--upstream"]), redirect_stderr(StringIO()):
            self.assertRaises(SystemExit, host.parse)
        with patch.object(sys, "argv", ["host", "--sprites", "compare", "--upstream"]):
            self.assertTrue(host.parse().upstream)

    def test_secondary_cpu_requires_shared_direct_atomics(self):
        for flags in ([], ["--fast-memory"]):
            with patch.object(sys, "argv", ["host", "--parallel", *flags]), redirect_stderr(StringIO()):
                self.assertRaises(SystemExit, host.parse)
        opts = ["host", "--parallel", "--fast-memory", "--inline-atomics", "--window", "--snapshot", "auto"]
        with patch.object(sys, "argv", opts):
            parsed = host.parse()
            self.assertTrue(parsed.parallel)
            self.assertFalse(parsed.play)

    def test_default_explicit_and_unlimited_rates(self):
        for args, expected in (
            ([], 60),
            (["--fps", "auto"], "auto"),
            (["--fps", "0"], 0),
            (["--fps", "240"], 240),
        ):
            with self.subTest(args=args), patch.object(sys, "argv", ["host", "--window", *args]):
                self.assertEqual(host.parse().fps, expected)
        for bad in ("-1", "241"):
            with patch.object(sys, "argv", ["host", "--fps", bad]), redirect_stderr(StringIO()):
                self.assertRaises(SystemExit, host.parse)


class IsolatedBackup(TestCase):
    def test_scene_index_requires_actual_projection_and_verified_order(self):
        with patch.object(sys, "argv", ["host", "--spatial-index", "compare"]):
            opt = host.parse()
            self.assertEqual(
                (opt.spatial_index, opt.city_scans, opt.prerequisites), ("compare", "guest", "guest")
            )
        args = dict(spatial_index="compare", metrics=True)
        stats = dict(
            objects=4,
            direct=2,
            roads=1,
            hits=3,
            writes=0,
            growth=1,
            batches=2,
            boxes=7,
            checked=10,
            lists=1,
            parts=3,
            reused=2,
        )
        report = dict(stats, passes=1, bypass=0, pending=0)
        path = self.root / "spatial.csv"

        def write(**change):
            row = dict(frame=8, path="compare", cells=2, elapsed_us=15, **stats)
            row.update(change)
            path.write_text(",".join(row) + "\n" + ",".join(map(str, row.values())) + "\n")

        write()
        check_run.check_spatial(args, report, self.root)
        for change in (
            dict(boxes=6),
            dict(checked=2),
            dict(direct=0),
            dict(roads=3),
            dict(writes=1),
            dict(growth=3),
            dict(reused=6),
            dict(bypass=1),
            dict(pending=1),
            dict(hits=-1),
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                check_run.check_spatial(dict(args, metrics=False), dict(report, **change), self.root)
        for change in (
            dict(path="native"),
            dict(checked=9),
            dict(frame=0),
            dict(cells=0),
            dict(elapsed_us=-1),
        ):
            write(**change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                check_run.check_spatial(args, report, self.root)
        with self.assertRaises(ValueError):
            check_run.check_spatial(dict(spatial_index="guest"), report, self.root)

    def test_prerequisite_trace_consumes_each_ticket_only_on_the_next_frame(self):
        args = {"metrics": True, "prerequisites": "compare"}
        results = dict(
            submitted=2,
            issued=2,
            used=2,
            discarded=0,
            scans=3,
            idle=1,
            busy=0,
            late=0,
            stale=0,
            interrupted=0,
            pending=0,
            verified=3,
            evaluated=5,
            positive=1,
            skipped=0,
            rejected=0,
        )
        paths = dict(conditions=1, rooms=1, events=1)
        p = self.root / "prerequisites.csv"
        header = "phase,frame,ticket,elapsed_us,entries,targets,rebuild,shortcuts,positive,rejected,verified,dispatch_us,compute_us,lead_us\n"
        body = (
            "scan,1,0,80,0,0,0,0,0,0,0,0,0,0\n"
            "publish,1,1,24,2,1,1,0,0,0,0,0,0,0\n"
            "scan,2,1,60,2,0,0,1,1,0,1,8,14,13000\n"
            "publish,5,2,21,3,1,1,0,0,0,0,0,0,0\n"
            "scan,6,2,55,3,0,0,2,0,0,2,4,10,15000\n"
        )
        p.write_text(header + body)
        check_run.check_prerequisites(args, results, paths, self.root)
        for bad in ("scan,6,1", "scan,7,2", "scan,6,0"):
            p.write_text(header + body.replace("scan,6,2", bad))
            with self.assertRaises(ValueError):
                check_run.check_prerequisites(args, results, paths, self.root)
        p.write_text(header + body)
        for change in ({"issued": 0}, {"verified": 2}, {"interrupted": 1}, {"used": 0}):
            with self.assertRaises(ValueError):
                check_run.check_prerequisites(args, {**results, **change}, paths, self.root)

    def test_refresh_trace_rejects_unchanged_writes_and_missing_passes(self):
        trace = self.root / "refresh.csv"
        header = "frame,part,path,objects,changed,side,elapsed_us,writes,reason\n"
        seed = "1,quests,seed,2,2,0,300,0,\n"
        sample = "2,quests,native,2,0,1,100,0,\n"
        stats = dict(applied=1, seeded=1, compared=0, fallback=0, objects=4, changes=2, side=1)
        trace.write_text(header + seed + sample)
        result = check_run.check_refresh_trace(self.root, {"quests": stats})
        self.assertEqual(result["quests"]["no_key_writes"], 1)
        for invalid in (seed, sample + seed, seed + sample.replace("100,0", "100,1")):
            trace.write_text(header + invalid)
            with self.assertRaises(ValueError):
                check_run.check_refresh_trace(self.root, {"quests": stats})

    def test_frame_totals_reject_dropped_or_miscounted_draws(self):
        (self.root / "frames.csv").write_text("frame,draws,gpu_local\n1,9,128\n2,4,64\n")
        batch = self.root / "batches.csv"
        first = "frame,original,grouped,batches,submitted\n1,9,8,1,2\n"
        second = "2,4,0,0,4\n"
        batch.write_text(first + second)
        self.assertEqual(
            check_run.check_frames(self.root, 2, True),
            dict(frames=2, guest_draws=13, scene_submissions=6, peak_local_bytes=128),
        )
        self.assertEqual(check_run.check_frames(self.root, 2, False)["scene_submissions"], 13)
        for tail in ("", "2,4,2,0,2\n", "2,4,4,1,2\n", "2,3,0,0,3\n", second + second):
            batch.write_text(first + tail)
            with self.assertRaisesRegex(ValueError, "sprite"):
                check_run.check_frames(self.root, 2, True)
        title = "frame,original,grouped,batches,submitted,upstream,gles\n"
        batch.write_text(title + "1,9,8,1,2,7,2\n2,4,0,0,4,0,4\n")
        counters = check_run.check_frames(self.root, 2, True)
        self.assertEqual(
            (counters["upstream_draws"], counters["gles_draws"], counters["scene_submissions"]), (7, 6, 6)
        )
        for early, gles in ((9, 0), (5, 3), (-1, 10)):
            batch.write_text(title + f"1,9,8,1,2,{early},{gles}\n2,4,0,0,4,0,4\n")
            self.assertRaisesRegex(ValueError, "early sprite", check_run.check_frames, self.root, 2, True)

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.live = self.root / "player.db"
        self.work = self.root / "scratch-winhost"
        self.work.mkdir()
        p = patch.multiple(snapshot, LIVE=self.live, DATA=self.root, SNAPSHOTS=self.work / "snapshots")
        p.start()
        self.addCleanup(p.stop)

    def test_committed_wal_is_present_but_session_cannot_change_original(self):
        conn = sqlite3.connect(self.live)
        self.addCleanup(conn.close)
        conn.executescript(
            """
            PRAGMA journal_mode=WAL;
            PRAGMA wal_autocheckpoint=0;
            CREATE TABLE profiles(profile_id TEXT,level INTEGER,active_room_id INTEGER,state_version INTEGER);
            CREATE TABLE objects(profile_id TEXT,room_id INTEGER,object_id TEXT);
            INSERT INTO profiles VALUES('apk_a',5,1,7),('apk_b',4,0,3);
            INSERT INTO objects VALUES('apk_a',1,'1'),('apk_b',0,'1'),('apk_b',0,'2');
        """
        )
        before = snapshot.generation()
        self.assertIn("-wal", before)
        label, profiles = snapshot.create()
        self.assertEqual(profiles[0]["main"], 2)
        self.assertEqual(snapshot.latest(), label)
        session = self.work / "session"
        session.mkdir()
        self.assertEqual(snapshot.seed(session, label), "b")
        self.assertRaises(FileExistsError, snapshot.seed, session, label)
        clone = sqlite3.connect(session / "session.db")
        with clone:
            clone.execute("DELETE FROM objects")
        clone.close()
        self.assertEqual(conn.execute("SELECT count(*) FROM objects").fetchone(), (3,))
        self.assertEqual(snapshot.generation(), before)
        with conn:
            conn.execute("INSERT INTO objects VALUES('apk_a',0,'2')")
        self.assertNotEqual(snapshot.latest(), label)

    def test_out_of_tree_snapshot_is_rejected(self):
        with self.assertRaises(ValueError):
            snapshot.seed(self.root, "../isolated-test")

    def test_changed_source_does_not_publish_snapshot(self):
        self.live.write_bytes(b"old")
        with patch.object(snapshot, "generation", return_value={"": "wrong"}):
            with self.assertRaisesRegex(ValueError, "source changed"):
                snapshot.create()
        self.assertFalse(list(snapshot.SNAPSHOTS.glob("*/manifest.json")))

    def test_session_name_is_one_use_and_cannot_escape_work(self):
        args = Namespace(name="same")
        with patch.object(host, "WORK", self.work), patch.object(host, "launch", return_value=0) as launch:
            self.assertEqual(host.run(args), 0)
            old = self.work / "same" / "events.log"
            old.write_bytes(b"original evidence")
            self.assertRaises(FileExistsError, host.run, args)
            self.assertEqual(old.read_bytes(), b"original evidence")
            self.assertRaises(ValueError, host.run, Namespace(name="../outside"))
            launch.assert_called_once()

    def test_rebuild_cannot_replace_a_running_guest_image(self):
        binary = self.work / "guest.bin"
        with patch.object(host, "BIN", self.work):
            binary.write_bytes(b"a")
            first = host.runtime_copy(binary)
            binary.write_bytes(b"b")
            second = host.runtime_copy(binary)
            self.assertEqual(first.read_bytes(), b"a")
            self.assertEqual(second.read_bytes(), b"b")
            second.write_bytes(b"corrupt")
            self.assertRaisesRegex(ValueError, "runtime image", host.runtime_copy, binary)

    def test_frame_check_rejects_flat_truncated_or_wrong_size(self):
        pic = self.work / "test.png"
        varied = encode_rgba_png(2, 1, b"\x00\x11\x22\xff\xaa\xbb\xcc\xff")
        pic.write_bytes(varied)
        check_run.check_capture(pic, [2, 1])
        self.assertRaisesRegex(ValueError, "frame size", check_run.check_capture, pic, [1, 2])
        pic.write_bytes(varied[:-1])
        self.assertRaisesRegex(ValueError, "incomplete", check_run.check_capture, pic, [2, 1])
        pic.write_bytes(encode_rgba_png(2, 1, b"\x00\x01\x02\xff" * 2))
        self.assertRaisesRegex(ValueError, "uniform", check_run.check_capture, pic, [2, 1])


class LoaderInputTests(TestCase):
    def test_reject_non_dso_and_unsafe_base_before_mapping(self):
        with self.assertRaisesRegex(ValueError, "image base"):
            elf407.relocate(b"", 0x60000000)
        with self.assertRaisesRegex(ValueError, "ARM"):
            elf407.relocate(b"\x7fELF\x01\x01" + b"\0" * 68, 0x10000000)

    def test_synthetic_dex_instance_and_static_members(self):
        raw = bytearray(640)

        def put(pos, fmt, *items):
            raw[pos : pos + len(pack(fmt, *items))] = pack(fmt, *items)

        raw[:8] = b"dex\n035\0"
        names = [b"Lcom/socialquantum/Tiny;", b"I", b"V", b"counter", b"open"]
        put(56, "12I", len(names), 112, 3, 144, 1, 156, 1, 168, 1, 176, 1, 184)
        off = 320
        for i, s in enumerate(names):
            put(112 + i * 4, "I", off)
            raw[off : off + len(s) + 2] = bytes([len(s)]) + s + b"\0"
            off += len(s) + 2
        put(144, "III", 0, 1, 2)
        put(156, "III", 0, 2, 260)
        put(260, "IH", 1, 1)
        put(168, "HHI", 0, 1, 3)
        put(176, "HHI", 0, 0, 4)
        put(184, "8I", 0, 0, 0xFFFFFFFF, 0, 0, 0, 280, 0)
        raw[280:289] = bytes([0, 1, 1, 0, 0, 1, 0, 9, 0])
        self.assertEqual(
            list(dex_contract.members(bytes(raw))),
            [("com/socialquantum/Tiny", None, {"GetFieldID counterI", "GetStaticMethodID open(I)V"})],
        )


class LocalIntegration(TestCase):
    @staticmethod
    def memory_modes():
        for name, options in (
            ("pages", ()),
            ("checked", ("A32_CHECKED",)),
            ("direct", ("CITY_FAST_MEMORY",)),
            ("inline", ("CITY_FAST_MEMORY", "CITY_INLINE_ATOMICS")),
        ):
            env = dict(os.environ)
            for variable in ("A32_CHECKED", "CITY_FAST_MEMORY", "CITY_INLINE_ATOMICS"):
                env.pop(variable, None)
            for option in options:
                env[option] = "1"
            yield name, env

    def need(self, *paths):
        missing = [str(path) for path in paths if not path.is_file()]
        if missing:
            self.skipTest("missing: " + ", ".join(missing))

    def check_native(self, exe, guest, target, mode, env, payload=None, timeout=20):
        done = subprocess.run(
            [exe, guest, target], input=payload, capture_output=True, timeout=timeout, env=env
        )
        self.assertEqual(done.returncode, 0, done.stderr.decode("utf8", "replace"))
        # A fallback to slower memory or atomics must not silently pass another mode's checks.
        memory = "direct" if mode == "inline" else mode
        atomics = "inline" if mode == "inline" else "callback"
        self.assertIn(f"memory mode={memory}".encode(), done.stdout)
        self.assertIn(f"exclusive mode={atomics}".encode(), done.stdout)
        return done.stdout

    def test_no_game_required_assembly_and_host_checks(self):
        exe = host.BIN / "win64/city_host.exe"
        guest = host.BIN / "guest.bin"
        self.need(exe, guest)
        for mode, env in self.memory_modes():
            with self.subTest(mode=mode):
                output = self.check_native(exe, guest, "--test", mode, env)
                receipts = [
                    json.loads(line.removeprefix(b"test receipt "))
                    for line in output.splitlines()
                    if line.startswith(b"test receipt ")
                ]
                products = ["com.socialquantum.acity.sq.3mega", "com.socialquantum.acity.350000coins"]
                self.assertEqual(len({r["orderId"] for r in receipts}), len(products))
                for receipt, product in zip(receipts, products, strict=True):
                    data = json.loads(receipt["signedData"])
                    self.assertEqual(data["productId"], product)
                    self.assertEqual(data["orderId"], receipt["orderId"])
                    self.assertEqual(data["purchaseToken"], "local_token_" + receipt["orderId"])
                    self.assertEqual(data["purchaseState"], 0)
                    self.assertEqual(receipt["signedData_signature"], "local_offline_sig")

    def test_apk_scene_index_reorders_moves_resizes_and_grows(self):
        exe = host.BIN / "win64/city_host.exe"
        guest = host.BIN / "guest.bin"
        self.need(
            exe,
            guest,
            elf407.ROOT / "apks/Megapolis_4.07_22480.apk",
            elf407.PATCH / "0000-baseline.json",
            elf407.ROOT / "notes/assets/SHA256.json",
        )
        _, image = elf407.image(False)
        for bias, names in ((0x10000000, ("pages", "inline")), (0x50000000, ("direct", "checked"))):
            data, _ = elf407.relocate(image, bias)
            for mode, env in self.memory_modes():
                if mode not in names:
                    continue
                with self.subTest(mode=mode, bias=hex(bias)):
                    self.check_native(exe, guest, "--test-spatial", mode, env, data, timeout=45)

    def test_apk_pixel_loops_preserve_registers_and_framebuffer(self):
        exe = host.BIN / "win64/city_host.exe"
        guest = host.BIN / "guest.bin"
        self.need(
            exe,
            guest,
            elf407.ROOT / "apks/Megapolis_4.07_22480.apk",
            elf407.PATCH / "0000-baseline.json",
            elf407.ROOT / "notes/assets/SHA256.json",
        )
        _, image = elf407.image(False)
        for mode, env in self.memory_modes():
            with self.subTest(mode=mode):
                self.check_native(exe, guest, "--test-pixels", mode, env, image[0x01F6D000:0x01F6E000])

    def test_angle_texture_storage_and_rendering(self):
        exe = host.BIN / "win64/city_host.exe"
        guest = host.BIN / "guest.bin"
        sdk = host.BIN / "sdk.txt"
        self.need(exe, guest, sdk)
        angle = Path(sdk.read_text(encoding="utf8")) / "emulator/lib64/gles_angle"
        self.need(angle / "libEGL.dll", angle / "libGLESv2.dll")
        result = subprocess.run([exe, guest, "--test-graphics"], timeout=30, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf8", "replace"))

    def test_thumb_imports_point_to_linked_entry_points(self):
        nm = host.ndk_bin() / "llvm-nm.exe"
        guest = host.BIN / "guest.elf"
        self.need(nm, guest)
        records = subprocess.check_output([nm, guest], text=True)
        linked = {
            name.removeprefix("local_"): int(address, 16) | 1
            for address, kind, name in (row.split() for row in records.splitlines() if len(row.split()) == 3)
            if kind in ("t", "T") and name.startswith("local_")
        }
        self.assertTrue(linked)
        self.assertEqual(elf407.LEAVES, linked)

    def test_readonly_images_both_biases_and_abi(self):
        tool = host.ndk_bin() / "llvm-readelf.exe"
        self.need(
            elf407.ROOT / "apks/Megapolis_4.07_22480.apk",
            elf407.PATCH / "0000-baseline.json",
            elf407.PATCH / "0013-fast-texture-load.json",
            elf407.ROOT / "notes/assets/SHA256.json",
            elf407.DATA / "Megapolis_4.07_fast_texture_load_signed.apk",
            tool,
            host.ndk_bin() / "clang.exe",
        )
        slots = host.jni_names()
        self.assertEqual(slots[21], "NewGlobalRef")
        self.assertEqual(slots[169], "GetStringUTFChars")
        for release in (False, True):
            apk, blob = elf407.image(release)
            dex = dex_contract.contract(apk)
            self.assertIn(
                "GetMethodID com/socialquantum/acountry/GameMain.nativeSetPaths(Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;)V",
                dex,
            )
            self.assertIn("GetMethodID com/socialquantum/acountry/GameMain.nativeGLRender()Z", dex)
            iap = "GetMethodID com/socialquantum/acountry/iap/InAppPurchase."
            self.assertIn(iap + "queryPrices(Ljava/lang/String;)Z", dex)
            self.assertIn(iap + "purchase(Ljava/lang/String;)Z", dex)
            self.assertIn(iap + "nativeOnLoadPrices(" + "Ljava/util/HashMap;" * 3 + ")V", dex)
            self.assertIn(iap + "nativePurchaseComplete(" + "Ljava/lang/String;" * 3 + ")Z", dex)
            with TemporaryDirectory() as d:
                test = Path(d) / "image.so"
                test.write_bytes(blob)
                text = subprocess.check_output(
                    [tool, "--wide", "--program-headers", "--dyn-syms", "--dynamic-table", test], text=True
                )
            expected_loads = sum(s.lstrip().startswith("LOAD ") for s in text.splitlines())
            methods = {
                s.split()[-1]
                for s in text.splitlines()
                if re.search(r" Java_com_socialquantum_acountry_(?:GameMain|PlatformUI|iap_InAppPurchase)_", s)
            }
            va = int(re.search(r"\(INIT_ARRAY\)\s+0x([a-f\d]+)", text).group(1), 16)
            filepos = next(
                int(t[1], 16) + va - int(t[2], 16)
                for s in text.splitlines()
                if s.lstrip().startswith("LOAD ")
                and (t := s.split())
                and int(t[2], 16) <= va < int(t[2], 16) + int(t[4], 16)
            )
            (entry,) = unpack_from("<I", blob, filepos)
            for bias in (0x10000000, 0x50000000):
                wire, meta = elf407.relocate(blob, bias, leaves=release)
                self.assertEqual(meta["loads"], expected_loads)
                self.assertEqual(meta["native_methods"], len(methods))
                self.assertEqual(unpack_from("<I", wire, 4)[0], entry + bias)
                self.assertTrue(entry & 1)
