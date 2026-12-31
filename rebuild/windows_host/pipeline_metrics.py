"""Verify CPU, batching and decode evidence without reading the player's DB."""

from collections import Counter, defaultdict
from dataclasses import dataclass, field

from elf407 import check
from profile_run import records

JNI_ENTRIES = ("native", "PlatformUI.native", "InAppPurchase.native")
JNI_RETURNS = tuple("leave " + prefix for prefix in JNI_ENTRIES)


@dataclass
class PipelineMetrics:
    markers: dict = field(default_factory=dict)
    entry_calls: Counter = field(default_factory=Counter)

    def observe(self, line):
        if line.startswith(("init_array completed=", "result version=")) and " runs=" in line:
            entry = "constructors" if line.startswith("init_array") else "JNI_OnLoad"
            self.entry_calls[entry] += int(line.split(" runs=", 1)[1].split()[0])
            return
        if line.startswith(JNI_RETURNS) and not line.startswith("leave nativeGLRender "):
            _, entry, runs, *_ = line.split()
            self.entry_calls[entry] += int(runs.removeprefix("runs="))
            return
        for tag in (
            "registers",
            "dispatches",
            "profile",
            "sprite buffers",
            "sprite runs",
            "sprite rejects",
            "decode pool",
            "prefetch sqf",
            "prefetch sqi",
        ):
            if line.startswith(tag + " "):
                check(tag not in self.markers, f"duplicate {tag} record")
                values = dict(token.split("=", 1) for token in line[len(tag) :].split())
                self.markers[tag] = {k: v if k == "mode" else int(v) for k, v in values.items()}
                return

    def required(self, tag):
        row = self.markers.get(tag)
        check(row and all(v >= 0 for k, v in row.items() if k != "mode"), f"invalid or missing {tag} record")
        return row

    def check_phases(self, folder, windows, returns, frames, drained, interrupted):
        expected = self.entry_calls.copy()
        expected.update(self.required("dispatches"))
        actual = Counter()
        render_end = 0
        for (stage, start, end), values in windows.items():
            check(0 <= start <= end <= frames + 1, f"invalid {stage} frame range")
            check(
                stage in expected or (interrupted and stage.startswith(JNI_ENTRIES)),
                f"unknown phase {stage}",
            )
            actual[stage] += values["calls"]
            if stage in ("constructors", "JNI_OnLoad"):
                check(end == 0, f"late {stage}")
            elif stage == "render":
                check(
                    start == render_end
                    and start < end <= min(start + 120, frames + interrupted)
                    and (end % 120 == 0 or end >= frames),
                    "invalid render window",
                )
                render_end = end
            elif stage == "idle":
                check(start < end <= frames, "invalid idle window")
            elif stage.startswith("drain_") or stage in (
                "pause_idle",
                "nativeOnPause",
                "nativeOnStop",
                "nativeDestroy",
            ):
                check(start == end == frames, f"misplaced {stage}")

        # Closing in stop() can leave a single unfinished call without a leave record.
        check(
            not (expected - actual) and len(actual - expected) <= interrupted,
            f"dispatch phase mismatch: missing {expected - actual}, excess {actual - expected}",
        )
        check(render_end >= frames, "missing render tail")
        steps = sum(float(row["requested"]) > 0 for row in records(folder / "wheel.csv"))
        # Early phases=2 captures made three separate calls per wheel step.
        entries = self.markers.get("profile", {}).get("camera_entries", 3)
        check(entries in (1, 3), "invalid camera entry count")
        # pthread_once may introduce additional return traps inside a call.
        for stage, minimum in (
            ("render", frames),
            ("drain_render", drained),
            ("cityCamera", entries * steps),
        ):
            check(returns[stage] >= minimum, f"missing {stage} returns")

    def check_cpu(self, folder, options, parallel, frames=0, drained=0):
        summary = self.required("profile")
        interval = 1 if options.get("full_timing") else 251
        check(summary["rate"] == interval and summary["period"] == options["jit_period"], "wrong sampler")
        if "runs32" in summary:
            check(
                summary["interrupted"] <= 1
                and (summary["exits"] + summary["interrupted"]) % 2**32 == summary["runs32"],
                "missing dispatcher exits",
            )
        version = summary.get("phases", 1)
        check(version in (1, 2) and (version == 2) == ("dispatches" in self.markers), "invalid phase format")
        totals, by_phase = [], []
        returns = Counter()
        for name in ("costs.csv", "svc.csv"):
            counts = Counter()
            windows = defaultdict(Counter)
            for row in records(folder / name):
                values = {k: int(row[k]) for k in ("calls", "samples", "jit_ns", "shim_ns")}
                check(
                    0 <= values["samples"] <= values["calls"] and min(values.values()) >= 0,
                    "invalid sample counts",
                )
                check(values["samples"] or not (values["jit_ns"] or values["shim_ns"]), "unmeasured time")
                if version == 2:
                    stage = row["stage"]
                    key = stage, int(row["start_frame"]), int(row["end_frame"])
                    windows[key].update(values)
                    if name == "svc.csv" and row["role"] == "main":
                        check(stage not in ("idle", "drain_idle", "pause_idle"), "foreground exit in idle")
                        if int(row["svc"]) == 3:
                            returns[stage] += values["calls"]
                if name == "svc.csv":
                    check(
                        row["role"] in {"main", "guest", "handoff"}
                        and int(row["ticks"]) >= 0
                        and row["group"] not in {"", "other"},
                        "unknown service",
                    )
                counts.update(values)
            totals.append(counts)
            by_phase.append(windows)
        a, b = totals
        check(
            a == b
            and a["calls"] == summary["exits"] > 0
            and a["samples"] == summary["timed"] == (a["calls"] + interval - 1) // interval,
            "SVC and import totals differ",
        )
        if version == 2:
            check(by_phase[0] == by_phase[1], "SVC and import phase totals differ")
            self.check_phases(folder, by_phase[1], returns, frames, drained, summary["interrupted"])
        hits = Counter()
        for row in records(folder / "jit.csv"):
            hits[row["core"]] += 1
            check(
                row["core"] in {"owner", "secondary"}
                and row["source"] in {"pc", "caller", "external"}
                and (int(row["pc_rva"]) == 0) == (row["source"] == "external"),
                "invalid JIT sample",
            )
        check(
            hits["owner"] == summary["hits"]
            and bool(hits["owner"]) == bool(summary["period"])
            and (not hits["secondary"] or parallel),
            "missing or unexpected JIT hits",
        )
        workers = Counter()
        for row in records(folder / "worker.csv"):
            workers["jobs"] += 1
            workers["svc"] += int(row["svc"]) != 0
            workers["ticks"] += int(row["ticks"])
        check(
            all(workers[k] == parallel.get(k, 0) for k in ("jobs", "ticks", "svc")),
            "secondary CPU jobs not accounted for",
        )

    def check_sprites(self, options, batch):
        buffers = self.required("sprite buffers")
        mode = options["sprite_buffers"]
        check(
            buffers["stream"] == (mode in {"stream", "packed"})
            and 0 < buffers["allocations"] <= buffers["writes"] <= batch["submitted"]
            and buffers["regular"] + buffers["irregular"] == buffers["writes"]
            and buffers["vertex_bytes"],
            "inconsistent sprite storage",
        )
        if mode != "direct":
            check(buffers["patterns"] and buffers["regular"], "no verified quad indices used")
        if buffers["stream"]:
            check(buffers["allocations"] < buffers["writes"], "VBO did not persist")
        if mode in {"shared", "packed"}:
            check(buffers["writes"] < batch["submitted"], "no shared sprite upload")
        if options.get("sprite_runs"):
            runs = self.required("sprite runs")
            rejected = self.required("sprite rejects")
            check(
                runs["visits"] == runs["batches"] + runs["checked"] + runs["misses"]
                and runs["misses"] == sum(rejected.values()),
                "unaccounted sprite visits",
            )
            if "roads" in runs:
                check(
                    runs["roads"] <= runs["objects"]
                    and runs["road_checks"] <= runs["checked"]
                    and runs["road_batches"] <= runs["batches"]
                    and runs["road_batches"] <= runs["roads"],
                    "invalid road accounting",
                )
            if options["sprites"] == "compare":
                check(runs["checked"] and not runs["objects"] and not runs["batches"], "no sprite run checks")
            else:
                check(
                    0 < runs["batches"] < runs["objects"]
                    and 1 < runs["longest"] <= runs["objects"]
                    and not runs["checked"],
                    "no multi-object sprite run",
                )

    def check_pool(self, options):
        pool = self.required("decode pool")
        check(
            pool["threads"] == options["decode_threads"]
            and 0 < pool["peak"] <= pool["threads"]
            and pool["png"] == pool["published"] + pool["fallback"]
            and pool["bytes"] <= 64 << 20,
            "invalid resource pool",
        )
        predicted = [self.markers.get(key, {}) for key in ("prefetch sqf", "prefetch sqi")]
        if "decode_prefetch" in options and options["decode_prefetch"] != "off":
            for tag in ("prefetch sqf", "prefetch sqi"):
                self.required(tag)
        check(
            pool["jobs"] == pool["png"] + sum(s.get("issued", 0) for s in predicted)
            and (pool["published"] or any(s.get("hits") for s in predicted)),
            "no useful decode jobs",
        )

    def validate(self, folder, options, batch, parallel, frames, drained):
        # Old archives predate these flags and have no service table.
        if "registers" in options:
            r = self.required("registers")
            mode = options["registers"]
            check(
                r == dict(mode=mode, precise=int(mode == "guarded"), elimination=int(mode == "eliminate"))
                and (
                    mode == "guarded"
                    or (options.get("snapshot") and not options.get("play") and not options.get("rehearsal"))
                ),
                "wrong register policy",
            )
            if options.get("metrics"):
                self.check_cpu(folder, options, parallel, frames, drained)
        if options.get("sprites", "off") != "off" and "sprite_runs" in options:
            self.check_sprites(options, batch)
        if options.get("decode_threads"):
            self.check_pool(options)
        return self.markers
