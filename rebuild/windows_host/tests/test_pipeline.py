from contextlib import redirect_stderr
import csv
from io import StringIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import host
from pipeline_metrics import PipelineMetrics
from profile_run import Functions, hotspots, services


class PipelineTests(TestCase):
    def parse(self, *args):
        with patch.object(sys, "argv", ["host", *args]), redirect_stderr(StringIO()):
            return host.parse()

    def test_register_pass_is_preview_only(self):
        self.assertEqual(self.parse().registers, "guarded")
        for flag in ("control", "eliminate"):
            for mode in ([], ["--play", "--view", "river", "--window"], ["--rehearsal", "test"]):
                with self.assertRaises(SystemExit):
                    self.parse(*mode, "--registers", flag)
            opt = self.parse("--snapshot", "isolated-local", "--registers", flag, "--full-timing")
            self.assertTrue(opt.metrics)
            self.assertEqual(opt.registers, flag)
        for args in (["--jit-period", "12"], ["--decode-threads", "5"], ["--sprite-runs"]):
            with self.assertRaises(SystemExit):
                self.parse(*args)

    def test_pc_interval_gaps_and_caller_on_function_boundary(self):
        funcs = Functions([(12, 18), (18, 30), (40, 42)], {12: "first"})
        self.assertEqual([funcs.lookup(x) for x in (8, 12, 17, 18, 33, 41, 42)], [8, 12, 12, 18, 33, 40, 42])
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "jit.csv").write_text(
                "frame,worker,core,svc,source,pc_rva,lr_rva\n"
                "0,407,owner,0,pc,20,0\n1,408,secondary,0,pc,20,0\n"
                "1,407,owner,5,caller,18,18\n1,407,owner,0,pc,14,0\n"
                "2,407,owner,0,external,0,0\n3,407,owner,0,pc,33,0\n",
                encoding="ascii",
            )
            result = hotspots(root, funcs, 1, 2, 407)
            self.assertEqual(result["samples"], 3)
            self.assertEqual(result["sources"], dict(caller=1, pc=1, external=1))
            self.assertEqual(
                [(t["name"], t["source"], t["hits"]) for t in result["top"]],
                [("first", "caller", 1), ("first", "pc", 1)],
            )

    def test_cpu_costs_reconcile_by_phase_and_against_dispatches(self):
        m = PipelineMetrics()
        m.observe(
            "profile exits=11 timed=11 rate=1 period=0 hits=0 runs32=11 interrupted=0 phases=2 camera_entries=1"
        )
        m.observe("dispatches render=2 idle=1 cityCamera=1 drain_render=1 drain_idle=0 pause_idle=1")
        m.observe("leave PlatformUI.nativeOnEditorTextChange runs=1 ticks=15")
        m.observe("leave InAppPurchase.nativePurchaseComplete runs=1 ticks=25")
        m.observe("leave nativeOnPause runs=2 ticks=40")
        m.observe("leave nativeOnStop runs=1 ticks=30")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("jit.csv", "worker.csv"):
                (root / name).write_text("frame,worker\n", encoding="ascii")
            (root / "wheel.csv").write_text("requested\n0\n0.25\n", encoding="ascii")

            # Each row describes one group of exits. The log above is the independent
            # reference even if both CSV projections are relabelled together.
            def verify(
                *, first=0, idle_role="guest", camera=3, drain="drain_render", cost_drain=None, shim=1
            ):
                exits = (
                    ("render", first, 2, "main", 3, 2),
                    ("idle", 0, 1, idle_role, 5, 1),
                    ("cityCamera", 1, 2, "main", camera, 1),
                    ("PlatformUI.nativeOnEditorTextChange", 1, 2, "main", 3, 1),
                    ("InAppPurchase.nativePurchaseComplete", 1, 2, "main", 3, 1),
                    (drain, 2, 2, "main", 3, 1),
                    ("nativeOnPause", 2, 2, "main", 3, 2),
                    ("pause_idle", 2, 2, "guest", 5, 1),
                    ("nativeOnStop", 2, 2, "main", 3, 1),
                )
                with (
                    (root / "svc.csv").open("w", newline="", encoding="ascii") as svc,
                    (root / "costs.csv").open("w", newline="", encoding="ascii") as costs,
                ):
                    by_code, by_name = csv.writer(svc), csv.writer(costs)
                    fields = ("stage", "start_frame", "end_frame", "calls", "samples", "jit_ns", "shim_ns")
                    by_code.writerow((*fields, "role", "svc", "group", "ticks"))
                    by_name.writerow((*fields, "name"))
                    for stage, start, end, role, code, n in exits:
                        totals = (start, end, n, n, n)
                        label = cost_drain if cost_drain and stage == drain else stage
                        by_code.writerow(
                            (stage, *totals, n, role, code, "return" if code == 3 else "import", n)
                        )
                        by_name.writerow((label, *totals, n * shim, "yield" if code == 3 else "malloc"))
                m.check_cpu(root, dict(full_timing=True, jit_period=0), {}, frames=2, drained=1)

            verify()
            with self.assertRaisesRegex(ValueError, "import totals"):
                verify(shim=0)
            with self.assertRaisesRegex(ValueError, "phase totals"):
                verify(cost_drain="nativeOnPause")
            with self.assertRaisesRegex(ValueError, "dispatch phase mismatch"):
                verify(drain="nativeOnPause")
            with self.assertRaisesRegex(ValueError, "render window"):
                verify(first=1)
            with self.assertRaisesRegex(ValueError, "foreground exit in idle"):
                verify(idle_role="main")
            with self.assertRaisesRegex(ValueError, "cityCamera returns"):
                verify(camera=5)

    def test_interruption_allows_only_one_partial_dispatch(self):
        m = PipelineMetrics()
        m.observe("init_array completed=2 total=3 runs=4")
        m.observe("result version=65540 runs=2")
        m.observe("dispatches render=8 idle=2 cityCamera=0 drain_render=0 drain_idle=0 pause_idle=0")
        windows = {
            ("constructors", 0, 0): dict(calls=4),
            ("JNI_OnLoad", 0, 0): dict(calls=2),
            ("render", 0, 2): dict(calls=13),
            ("idle", 0, 1): dict(calls=2),
        }
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "wheel.csv").write_text("requested\n", encoding="ascii")
            returns = dict(render=1, cityCamera=0, drain_render=0)
            m.check_phases(root, windows, returns, frames=1, drained=0, interrupted=1)
            with self.assertRaisesRegex(ValueError, "render window"):
                m.check_phases(root, windows, returns, frames=1, drained=0, interrupted=0)
            windows["idle", 0, 1]["calls"] += 1
            with self.assertRaisesRegex(ValueError, "dispatch phase mismatch"):
                m.check_phases(root, windows, returns, frames=1, drained=0, interrupted=1)

    def test_service_filter_separates_same_import_in_two_phases(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "svc.csv").write_text(
                "stage,role,svc,group,calls,ticks,samples,jit_ns,shim_ns\n"
                "render,guest,5,import,7,28,7,16,25\n"
                "idle,guest,5,import,3,12,3,8,10\n",
                encoding="ascii",
            )
            self.assertEqual([r["calls"] for r in services(root, "render")], [7])

    def test_silent_zero_coverage_fails(self):
        m = PipelineMetrics()
        m.observe(
            "sprite buffers stream=1 allocations=1 writes=4 vertex_bytes=500 regular=3 irregular=1 patterns=5"
        )
        m.observe("sprite runs visits=30 batches=0 objects=0 checked=0 longest=0 misses=30")
        m.observe("sprite rejects busy=1 context=29")
        for mode in ("native", "compare"):
            with self.assertRaisesRegex(ValueError, "sprite run"):
                m.check_sprites(
                    dict(sprite_buffers="packed", sprite_runs=True, sprites=mode), dict(submitted=7)
                )
        m.observe(
            "decode pool threads=2 jobs=0 refused=1 failed=0 peak=0 bytes=0 png=0 published=0 fallback=0"
        )
        with self.assertRaisesRegex(ValueError, "resource pool"):
            m.check_pool(dict(decode_threads=2))
