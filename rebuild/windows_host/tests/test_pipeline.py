from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import host
from pipeline_metrics import PipelineMetrics
from profile_run import Functions, hotspots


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

    def test_missing_time_or_silent_zero_coverage_fails(self):
        m = PipelineMetrics()
        m.observe("profile exits=2 timed=2 rate=1 period=0 hits=0")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            header = "calls,samples,jit_ns,shim_ns,role,ticks,group\n"
            row = "2,2,500,23,main,150,quad\n"
            for name in ("costs.csv", "svc.csv"):
                (root / name).write_text(header + row, encoding="ascii")
            for name in ("jit.csv", "worker.csv"):
                (root / name).write_text("frame,worker\n", encoding="ascii")
            opts = dict(full_timing=True, jit_period=0)
            m.check_cpu(root, opts, {})
            (root / "svc.csv").write_text(header + row.replace("23,", "22,"), encoding="ascii")
            with self.assertRaisesRegex(ValueError, "totals"):
                m.check_cpu(root, opts, {})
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
