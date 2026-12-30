"""Verify CPU, batching and decode evidence without reading the player's DB."""

from collections import Counter
from dataclasses import dataclass, field

from elf407 import check
from profile_run import records


@dataclass
class PipelineMetrics:
    markers: dict = field(default_factory=dict)

    def observe(self, line):
        for tag in (
            "registers",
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

    def check_cpu(self, folder, options, parallel):
        summary = self.required("profile")
        interval = 1 if options.get("full_timing") else 251
        check(summary["rate"] == interval and summary["period"] == options["jit_period"], "wrong sampler")
        if "runs32" in summary:
            check(
                summary["interrupted"] <= 1
                and (summary["exits"] + summary["interrupted"]) % 2**32 == summary["runs32"],
                "missing dispatcher exits",
            )
        totals = []
        for name in ("costs.csv", "svc.csv"):
            counts = Counter()
            for row in records(folder / name):
                values = {k: int(row[k]) for k in ("calls", "samples", "jit_ns", "shim_ns")}
                check(
                    0 <= values["samples"] <= values["calls"] and min(values.values()) >= 0,
                    "invalid sample counts",
                )
                check(values["samples"] or not (values["jit_ns"] or values["shim_ns"]), "unmeasured time")
                if name == "svc.csv":
                    check(
                        row["role"] in {"main", "guest", "handoff"}
                        and int(row["ticks"]) >= 0
                        and row["group"] not in {"", "other"},
                        "unknown service",
                    )
                counts.update(values)
            totals.append(counts)
        a, b = totals
        check(
            a == b
            and a["calls"] == summary["exits"] > 0
            and a["samples"] == summary["timed"] == (a["calls"] + interval - 1) // interval,
            "SVC and import totals differ",
        )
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

    def validate(self, folder, options, batch, parallel):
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
                self.check_cpu(folder, options, parallel)
        if options.get("sprites", "off") != "off" and "sprite_runs" in options:
            self.check_sprites(options, batch)
        if options.get("decode_threads"):
            self.check_pool(options)
        return self.markers
