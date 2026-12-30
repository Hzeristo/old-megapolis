"""Aggregate 4.07 CPU profiles. Uses only the run directory and optional local symbols."""

import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path
import sqlite3

from elf407 import DATA
from re_query import (
    DEFAULT_INDEX_DB as INDEX,
    DEFAULT_SYMBOLS_JSON as SYMBOLS,
    label_for_func,
    verified_by_addr,
)

WORK = DATA / "scratch-winhost"


def records(path):
    with path.open(encoding="utf8", newline="") as stream:
        yield from csv.DictReader(stream)


def phase_version(folder):
    """Unversioned CSVs used the name of the next flush, including at teardown."""
    log = folder / "events.log"
    if log.is_file():
        with log.open(encoding="utf8", errors="replace") as stream:
            for line in stream:
                if line.startswith("profile exits="):
                    return int(dict(pair.split("=", 1) for pair in line.split()[1:]).get("phases", 1))
    return 1


def services(folder, stage=None):
    by_code = defaultdict(Counter)
    for row in records(folder / "svc.csv"):
        if stage is not None and row["stage"] != stage:
            continue
        key = (row["role"], int(row["svc"]), row["group"])
        for column in ("calls", "ticks", "samples", "jit_ns", "shim_ns"):
            by_code[key][column] += int(row[column])
    return [
        dict(role=k[0], svc=k[1], group=k[2], **v)
        for k, v in sorted(by_code.items(), key=lambda kv: -kv[1]["calls"])
    ]


class Functions:
    """Map an interior RVA to a verified function interval; leave gaps unlabelled."""

    def __init__(self, bounds=(), symbols=None):
        self.starts, self.ends = [], []
        for start, end in bounds:
            self.starts.append(start)
            self.ends.append(end)
        self.symbols = symbols or {}

    def lookup(self, pc):
        i = bisect_right(self.starts, pc) - 1
        return self.starts[i] if i >= 0 and pc < self.ends[i] else pc

    @classmethod
    def local(cls):
        symbols = {a: s["name"] for a, s in verified_by_addr(SYMBOLS).items()}
        if not INDEX.is_file():
            return cls(symbols=symbols)
        db = sqlite3.connect(INDEX.as_uri() + "?mode=ro&immutable=1", uri=True)
        try:
            return cls(db.execute("SELECT start_addr,end_addr FROM functions ORDER BY start_addr"), symbols)
        finally:
            db.close()


def hotspots(folder, functions, begin=0, end=None, worker=None, limit=20):
    counts, details, sources = Counter(), defaultdict(Counter), Counter()
    for row in records(folder / "jit.csv"):
        frame = int(row["frame"])
        if frame < begin or end is not None and frame > end:
            continue
        if worker is not None and int(row["worker"]) != worker:
            continue
        source = row["source"]
        sources[source] += 1
        pc = int(row["pc_rva"])
        if not pc:
            continue
        # LR is a return site. Resolve the preceding halfword on a boundary.
        key = source, functions.lookup(pc - 2 if source == "caller" else pc)
        counts[key] += 1
        details[key][pc] += 1
    total = sum(sources.values())
    top = []
    for (source, addr), count in counts.most_common(limit):
        site = details[source, addr].most_common(1)[0][0]
        top.append(
            dict(
                source=source,
                rva=hex(addr),
                site=hex(site),
                name=functions.symbols.get(addr),
                hits=count,
                share=count / total,
            )
        )
    return dict(samples=total, sources=dict(sources), by_function=bool(functions.starts), top=top)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", help="completed run under scratch-winhost")
    parser.add_argument("--svc-stage", help="select one dispatch phase for SVC only, e.g. render or idle")
    parser.add_argument(
        "--first", type=int, default=0, help="first JIT frame, zero includes startup and shutdown"
    )
    parser.add_argument("--last", type=int, help="last JIT frame (inclusive)")
    parser.add_argument("--worker", type=int, help="guest thread for JIT samples, e.g. 407")
    parser.add_argument("--limit", type=int, default=15)
    parser.add_argument("--out", type=Path, help="save the selected service table and PC ranking")
    args = parser.parse_args()
    folder = (WORK / args.name).resolve()
    if (
        folder.parent != WORK.resolve()
        or not (folder / "report.json").is_file()
        or not (folder / "jit.csv").is_file()
        or not (folder / "svc.csv").is_file()
    ):
        parser.error("expected a completed --metrics run with svc.csv and jit.csv")
    if args.first < 0 or (args.last is not None and args.last < args.first) or args.limit < 1:
        parser.error("invalid frame range or row count")
    version = phase_version(folder)
    if args.svc_stage is not None and version != 2:
        parser.error("phase filtering requires a phases=2 run. Legacy CSVs mix dispatch phases")
    svc = services(folder, args.svc_stage)
    if not svc:
        parser.error("no service exits for the selected phase")
    jit = hotspots(folder, Functions.local(), args.first, args.last, args.worker, args.limit)
    if jit["by_function"]:
        db = sqlite3.connect(INDEX.as_uri() + "?mode=ro&immutable=1", uri=True)
        try:
            for row in jit["top"]:
                if not row["name"]:
                    row["name"] = label_for_func(db, {}, int(row["rva"], 0)) or None
        finally:
            db.close()
    if args.out:
        report = dict(services=svc, jit=jit, svc_stage=args.svc_stage, svc_phases=version)
        args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
    if version != 2:
        print("Legacy CSV. Phase labels mix dispatches. Session totals only.")
    print("SVC stage", args.svc_stage or "all", "(JIT filters apply only to PC samples)")
    print(
        "            role       SVC group            calls     samples   ticks    JIT ns/sample    host ns/sample"
    )
    for r in svc[: min(args.limit, 20)]:
        n = r["samples"]
        cost = f"{r['jit_ns']/n:13.0f} {r['shim_ns']/n:17.0f}" if n else "   unsampled"
        print(
            f"            {r['role']:8} {r['svc']:5} {r['group']:13} {r['calls']:10} {n:9} {r['ticks']:11} {cost}"
        )
    print(
        "JIT samples",
        jit["samples"],
        jit["sources"],
        "function ranges" if jit["by_function"] else "raw sites",
    )
    for r in jit["top"][:20]:
        print(
            f"{r['share']:7.2%} {r['source']:8} {r['rva']:12} site={r['site']:12} {(r['name'] or '')[:130]}"
        )


if __name__ == "__main__":
    main()
