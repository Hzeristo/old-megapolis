"""Verify a finished city run from evidence and private copies. Never open the live save."""

from contextlib import ExitStack, closing
from collections import Counter
import argparse
import csv
import json
import re
import sqlite3
from pathlib import Path

from elf407 import DATA, PATCH, check, load_json, sha
from emu_ui import load_rgba
from play import target
from pipeline_metrics import PipelineMetrics
from host import command_queue

WORK = DATA / "scratch-winhost"


def check_refresh(args, results):
    for name, option, width in (("city", "city_totals", 5), ("quests", "quest_counts", 78)):
        mode = args.get(option, "guest")
        if mode == "guest":
            continue
        r = results.get(name)
        check(r and not r["pending"], f"missing or incomplete {name} refresh")
        check(
            r["passes"] == sum(r[k] for k in ("seeded", "applied", "compared", "fallback"))
            and all(r[k] >= 0 for k in ("seeded", "applied", "compared", "fallback", "checked", "changes"))
            and 0 <= r["side"] < r["objects"],
            f"inconsistent {name} refresh counts",
        )
        if mode == "compare":
            check(
                not r["applied"]
                and not r["seeded"]
                and not r["fallback"]
                and r["compared"] > 0
                and r["checked"] >= width * r["compared"]
                and r["checked"] % width == 0
                and (name != "city" or r["checked"] == width * r["objects"]),
                f"unverified {name} results",
            )
        else:
            check(
                r["applied"] > 0 and r["seeded"] > 0 and not r["compared"] and not r["checked"],
                f"incremental {name} path did not run",
            )


def check_refresh_trace(folder, results):
    """Cross-check each log row, including passes outside the measured render loop."""
    counts = {name: Counter() for name in results}
    with (folder / "refresh.csv").open(encoding="ascii", newline="") as f:
        last = 0
        reader = csv.DictReader(f)
        check("writes" in (reader.fieldnames or []), "refresh trace has no write counters")
        for row in reader:
            name, path = row["part"], row["path"]
            check(name in counts and path in {"native", "seed", "compare", "guest"}, "unknown refresh")
            frame = int(row["frame"])
            check(frame >= max(1, last) and int(row["elapsed_us"]) >= 0, "invalid refresh frame")
            last = frame
            r = counts[name]
            r[path] += 1
            writes = int(row["writes"])
            if path != "guest":
                for k in ("objects", "side", "changed"):
                    r[k] += int(row[k])
                check(0 <= int(row["side"]) <= int(row["objects"]), "invalid ARM residual count")
            if path != "native":
                check(not writes, "unexpected refresh write outside incremental path")
            elif name == "quests":
                check(writes >= 0 and (not writes or int(row["changed"])), "unchanged quest write")
                r["key_writes"] += writes
                r["no_key_writes"] += not writes
            else:
                check(writes == 5, "incomplete city totals")
    for name, stats in results.items():
        totals = counts[name]
        for path, key in (
            ("native", "applied"),
            ("seed", "seeded"),
            ("guest", "fallback"),
            ("compare", "compared"),
        ):
            check(totals[path] == stats[key], f"{name} refresh rows differ from counters")
        for k in ("objects", "side", "changed"):
            check(totals[k] == stats["changes" if k == "changed" else k], f"{name} refresh totals differ")
    return {name: dict(totals) for name, totals in counts.items()}


def check_spatial(args, report, folder):
    mode = args.get("spatial_index", "guest")
    if mode == "guest":
        check(not report, "unexpected scene shortcuts")
        return
    check(report and not report["pending"] and min(report.values()) >= 0, "incomplete scene index")
    metrics = (
        "objects",
        "direct",
        "roads",
        "hits",
        "writes",
        "growth",
        "batches",
        "boxes",
        "checked",
        "lists",
        "parts",
        "reused",
    )

    def validate(r, path):
        check(
            0 <= r["roads"] <= r["direct"] <= r["objects"] - r["growth"]
            and 0 <= r["writes"] <= r["hits"]
            and 0 <= r["lists"] <= r["parts"] <= 15 * r["lists"]
            and r["lists"] <= r["direct"]
            and r["reused"] <= r["direct"] + r["parts"],
            "inconsistent scene counts",
        )
        if path == "compare":
            check(
                not r["writes"] and r["boxes"] >= r["objects"] + r["parts"] and r["checked"] >= r["hits"],
                "missing scene comparisons",
            )
        else:
            check(not r["boxes"] and not r["checked"], "unexpected scene comparisons")

    check(
        0 <= report["bypass"] < report["passes"]
        and report["hits"]
        and report["direct"]
        and report["batches"],
        "scene index did not run",
    )
    if mode == "compare":
        check(not report["bypass"], "scene comparison bypassed")
    validate(report, mode)
    if not args.get("metrics"):
        return
    total = Counter()
    last = 1
    with (folder / "spatial.csv").open(encoding="ascii", newline="") as stream:
        for raw in csv.DictReader(stream):
            path = raw.pop("path")
            r = {k: int(v) for k, v in raw.items()}
            check(
                path in (mode, "guest")
                and r["frame"] >= last
                and min(r.values()) >= 0
                and 0 < r["objects"]
                and r["cells"] <= 128
                and r["hits"] <= r["cells"] * (r["direct"] + r["parts"]),
                "invalid scene trace",
            )
            last = r["frame"]
            validate(r, path)
            total.update({k: r[k] for k in metrics})
            total["passes"] += 1
            total["bypass"] += int(path == "guest")
    check(all(total[k] == report[k] for k in (*metrics, "passes", "bypass")), "scene totals differ")


def check_prerequisites(args, report, paths, folder):
    mode = args.get("prerequisites", "guest")
    if mode == "guest":
        return
    check(report and paths and not report["pending"], "missing prerequisite completion")
    check(
        report["used"] > 0
        and report["submitted"] == report["used"] + report["late"] + report["stale"] + report["discarded"]
        and report["scans"] == report["used"] + report["late"] + report["idle"] + report["stale"]
        and all(x >= 0 for x in report.values())
        and report["issued"] == (0 if mode == "serial" else report["submitted"]),
        "invalid prerequisite handoff counts",
    )
    total = sum(paths[k] for k in ("conditions", "rooms", "events"))
    check(0 < paths["conditions"] <= total <= report["evaluated"], "no verified condition work")
    if mode == "compare":
        check(
            report["verified"] == total
            and not report["skipped"]
            and not report["interrupted"]
            and not report["late"]
            and not report["stale"],
            "incomplete ARM prerequisite comparison",
        )
    else:
        check(report["skipped"] == total and not report["verified"], "invalid shortcut accounting")
    if not args.get("metrics"):
        return
    tickets = {}
    counts = Counter()
    with (folder / "prerequisites.csv").open(encoding="ascii", newline="") as stream:
        for row in csv.DictReader(stream):
            phase = row.pop("phase")
            r = {k: int(v) for k, v in row.items()}
            ticket, frame = r["ticket"], r["frame"]
            check(phase in ("publish", "scan") and frame and min(r.values()) >= 0, "bad forecast trace")
            counts[phase] += 1
            if phase == "publish":
                check(ticket == counts[phase] and r["entries"] > 0, "bad forecast publication")
                tickets[ticket] = (frame, r["entries"])
                continue
            if not ticket:
                check(not r["shortcuts"] and not r["verified"], "unbound shortcut")
                continue
            prior = tickets.pop(ticket, None)
            check(
                prior and prior[0] + 1 == frame and 0 < r["entries"] <= prior[1], "stale or reused forecast"
            )
            check(r["shortcuts"] + r["positive"] <= r["entries"], "excess prediction count")
            check(
                r["verified"] == (r["shortcuts"] if mode == "compare" else 0),
                "incomplete shortcut verification",
            )
            counts["used"] += 1
            counts["evaluated"] += r["entries"]
            for k in ("shortcuts", "positive", "rejected", "verified"):
                counts[k] += r[k]
    check(
        counts["publish"] == report["submitted"]
        and counts["scan"] == report["scans"]
        and counts["shortcuts"] == total
        and all(counts[k] == report[k] for k in ("used", "evaluated", "rejected", "verified", "positive")),
        "forecast trace differs from counters",
    )


def check_capture(p, size):
    with p.open("rb") as f:
        check(f.read(8) == b"\x89PNG\r\n\x1a\n", "PNG signature")
        f.seek(-12, 2)
        check(f.read() == b"\0\0\0\0IEND\xaeB`\x82", "incomplete PNG")
    width, height, pixels = load_rgba(p)
    check([width, height] == size and len(pixels) == 4 * width * height, "frame size")
    check(pixels.count(pixels[:4]) < width * height, "uniform framebuffer")


def check_frames(folder, expected, batched):
    """Link every measured guest frame to the corresponding scene submission.

    Pause-time rendering can happen after the last measured frame. It belongs
    in the native shutdown counters, not in the interactive frame totals.
    """
    frames = original = submitted = peak = early = terrain = 0
    with ExitStack() as files:

        def table(name):
            return csv.DictReader(files.enter_context((folder / name).open(encoding="ascii", newline="")))

        batches = table("batches.csv") if batched else None
        has_early = batches is not None and "upstream" in batches.fieldnames
        for frames, row in enumerate(table("frames.csv"), 1):
            draws = int(row["draws"])
            check(int(row["frame"]) == frames and draws >= 0, "invalid frame sequence")
            peak = max(peak, int(row["gpu_local"]))
            original += draws
            if batches is None:
                submitted += draws
                continue
            item = next(batches, None)
            check(item is not None and int(item["frame"]) == frames, "missing sprite frame")
            grouped, count, actual = (int(item[k]) for k in ("grouped", "batches", "submitted"))
            if has_early:
                fast = int(item["upstream"])
                layer = int(item.get("terrain", 0))
                check(
                    0 <= fast <= grouped
                    and 0 <= layer <= draws - grouped
                    and int(item["gles"]) == draws - fast - layer,
                    "early sprite count mismatch",
                )
                early += fast
                terrain += layer
            check(
                int(item["original"]) == draws
                and 0 <= count <= grouped <= draws
                and bool(count) == bool(grouped)
                and actual == draws - grouped + count,
                "sprite submissions do not match guest draws",
            )
            submitted += actual
        check(frames == expected and frames > 0, "incomplete frame log")
        check(batches is None or next(batches, None) is None, "extra sprite frame")
    result = dict(frames=frames, guest_draws=original, scene_submissions=submitted, peak_local_bytes=peak)
    if has_early:
        result.update(upstream_draws=early, gles_draws=original - early - terrain)
        if terrain:
            result["terrain_draws"] = terrain
    return result


def profile(db_path, selected=None):
    with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        check(db.execute("pragma quick_check").fetchall() == [("ok",)], "invalid isolated database")
        pid, count, level, epoch = db.execute(
            """SELECT p.profile_id, count(*) AS n, p.level, p.session_epoch
            FROM profiles p JOIN objects o ON o.profile_id=p.profile_id
            WHERE room_id=0 AND (? IS NULL OR p.profile_id=?) GROUP BY p.profile_id ORDER BY n DESC,p.state_version DESC,p.profile_id LIMIT 1""",
            (selected, selected),
        ).fetchone()
        return pid, count, level, epoch


def verify(folder):
    folder = folder.resolve()
    check(folder.parent == WORK.resolve(), "run path")
    report = load_json(folder / "report.json")
    args, inputs = report["options"], report["input"]
    mode = (
        "play" if args.get("play") else "trial-" + args["rehearsal"] if args.get("rehearsal") else "preview"
    )
    persistent = mode != "preview"
    check(
        report["passed"] and report["rc"] == 0 and args.get("view") and (args["snapshot"] or persistent),
        "not a successful city preview",
    )
    check(
        inputs["apk_sha256"] == load_json(PATCH / "0013-fast-texture-load.json")["signed_apk_sha256"],
        "unexpected client",
    )
    binary = WORK / "out/images" / inputs["host_hash"][:16] / "city_host.exe"
    check(sha(binary.read_bytes()) == inputs["host_hash"], "runtime image")
    if "guest_hash" in inputs:
        bridge = WORK / "out/images" / inputs["guest_hash"][:16] / "guest.bin"
        check(sha(bridge.read_bytes()) == inputs["guest_hash"], "ARM helper image")
    session = (folder / inputs["session"]).resolve()
    check(session.parent == folder, "session directory")
    ready = load_json(session / "ready.json")
    check(
        ready["host"] == "127.0.0.1"
        and ready["port"] == inputs["gateway_port"] != 8765
        and ready["upstream"] is None
        and ready.get("mode", "preview") == mode
        and Path(ready["db"]).resolve() == target(session, mode).resolve(),
        "gateway mismatch",
    )
    if persistent:
        root = DATA / "winhost-backups" if mode == "play" else target(session, mode).parent / "backups"
        meta = load_json(session / "backup.json")
        snap = Path(meta["path"]).resolve().parent
    else:
        root = WORK / "snapshots"
        snap = (root / args["snapshot"]).resolve()
    check(snap.parent == root.resolve() and snap.name.startswith("isolated-"), "snapshot directory")
    source = snap / "snapshot.db"
    check(not source.is_symlink() and source.stat().st_nlink == 1, "unexpected snapshot link")
    digest = sha(source.read_bytes())
    check(digest == load_json(snap / "manifest.json")["db_hash"], "snapshot changed")
    pid, objects, level, initial = profile(source, ready.get("player"))
    if persistent:
        check(meta["sha256"] == digest and pid == ready["player"], "backup/identity mismatch")
        # Inspect the receipt for this run. The real DB may be in use or have
        # advanced since shutdown and is deliberately not consulted.
        receipt = load_json(session / "save.json")
        check(not receipt["errors"] and receipt["responses"] > 0, "gateway reported errors")
        check(receipt["before"]["session_epoch"] == initial, "backup did not match startup")
        epoch = receipt["after"]["session_epoch"]
    else:
        wal = session / "session.db-wal"
        check(not wal.exists() or not wal.stat().st_size, "gateway still writing")
        selected, _, _, epoch = profile(session / "session.db")
        check(pid == selected, "unexpected selected profile")
    check(epoch > initial, "selected profile never opened")
    requests = Counter()
    fetched = False
    with (session / "requests.jsonl").open(encoding="utf8") as f:
        for line in f:
            r = json.loads(line)
            path = r["path"]
            requests[path] += 1
            if path.endswith("/get_user_stat") and r["query"].get("user_id") == pid:
                fetched = True
    check(fetched, "city XML not requested for selected profile")
    view = report["view"]
    ping = view["ping"]["message"]
    check(ping["game_ready"] and ping["build"] == 22480 and not ping["gameErrors"], "TA not ready")
    check(ping["screen_size"] == [args["width"], args["height"]], "wrong display")
    check(view["goto"]["action"] == "goto" and view["goto"]["logical_screen"], "no camera result")
    errors = report["log_counts"]
    check(
        not any(
            errors.get(k)
            for k in (
                "GL_ERROR",
                "HALT marked",
                "Downloading error:",
                "SOCKET_LIMIT",
                "TA_ACK_ERROR",
                "local_transfer_failed",
            )
        ),
        "renderer or download failures",
    )
    events = {
        "init_array": False,
        "loaded": False,
        "nativeCreate": False,
        "nativeInit": False,
        "render": False,
        "textured_capture": False,
    }
    counters = {}
    sockets = {}
    pixels = {}
    compression = {}
    shutdown = []
    restored = 0
    png_stats = {}
    quest_stats = {}
    refresh = {}
    spatial = {}
    prerequisites = {}
    requirement_paths = {}
    guard = {}
    residency = {}
    pipeline = PipelineMetrics()
    batch = {}
    parallel = {}
    city_scans = {}
    splines = {}
    resources = {}
    strings = {}
    quads = {}
    drain = {}
    frame_limit = None
    texture_budget = None
    memory_mode = None
    exclusive_mode = None
    samples = []
    jni = {}
    failures = Counter()
    with (folder / "events.log").open(encoding="utf8", errors="replace") as f:
        for line in f:
            pipeline.observe(line)
            for needle in (
                "GL_ERROR",
                "HALT marked",
                "Downloading error:",
                "SOCKET_LIMIT",
                "TA_ACK_ERROR",
                "local_transfer_failed",
            ):
                if needle in line:
                    failures[needle] += 1
            if "127.0.0.1:8765/" in line and "failed with code:" in line:
                failures["local_transfer_failed"] += 1
            if line.startswith("init_array completed="):
                n = int(line.split()[1].split("=")[1])
                events["init_array"] = n == inputs["slots"] - 1
            if line.startswith("result version=65540 "):
                events["loaded"] = True
            if line.startswith("leave nativeCreate "):
                events["nativeCreate"] = " jni=1 " in line and " pins=0 " in line
            if line.startswith("nativeInit return=1"):
                events["nativeInit"] = True
            if line.startswith("render 0 redraw=1 draws="):
                events["render"] = True
            if line.startswith(f"frame {args['width']}x{args['height']} "):
                fields = dict(x.split("=", 1) for x in line.split()[2:])
                if int(fields["etc"]) > 0 and int(fields["varied"]) > 0:
                    events["textured_capture"] = True
            if line.startswith(("leave nativeOnPause ", "leave nativeOnStop ", "leave nativeDestroy ")):
                shutdown.append(line.split()[1])
            if line.startswith("texture cache restored="):
                restored = int(line.split()[2].split("=")[1])
            if line.startswith("memory mode="):
                memory_mode = line.split("=", 1)[1].strip()
            if line.startswith("frame limit="):
                frame_limit = int(line.split()[1].split("=")[1])
            if line.startswith("exclusive mode="):
                exclusive_mode = line.split("=", 1)[1].strip()
            if line.startswith("texture budget ") and " -> " in line:
                texture_budget = int(line.split()[-2])
            if line.startswith(("sockets opened=", "pixels premult=", "LZ4 encode=")):
                tag, *counts = line.split()
                entry = {"sockets": sockets, "pixels": pixels, "LZ4": compression}[tag]
                entry.update({k: int(v) for k, v in (pair.split("=") for pair in counts)})
            if line.startswith("png native="):
                png_stats = {a: int(b) for a, b in (x.split("=") for x in line.split()[1:])}
            if line.startswith("quests distinct="):
                for pair in line.split()[1:]:
                    key, value = pair.split("=")
                    quest_stats[key] = list(map(int, value.split(","))) if key == "checked" else int(value)
            if line.startswith("spatial "):
                spatial = {k: int(v) for k, v in (pair.split("=") for pair in line.split()[1:])}
            if line.startswith("refresh "):
                _, name, *fields = line.split()
                refresh[name] = {key: int(value) for key, value in (item.split("=") for item in fields)}
            if line.startswith(("prerequisites ", "prerequisite_paths ", "prerequisite_guard ")):
                tag, *fields = line.split()
                dst = {
                    "prerequisites": prerequisites,
                    "prerequisite_paths": requirement_paths,
                    "prerequisite_guard": guard,
                }[tag]
                dst.update({key: int(value) for key, value in (item.split("=") for item in fields)})
            if line.startswith("residency single="):
                residency = {k: int(v) for k, v in (pair.split("=") for pair in line.split()[1:])}
            if line.startswith("draw batch grouped="):
                batch = {k: int(v) for k, v in (pair.split("=") for pair in line.split()[2:])}
            if line.startswith("parallel jobs="):
                parallel = {k: int(v) for k, v in (pair.split("=") for pair in line.split()[1:])}
            if line.startswith("drain done "):
                drain = {k: int(v) for k, v in (pair.split("=") for pair in line.split()[2:])}
            if line.startswith("splines paths="):
                splines = {k: int(v) for k, v in (pair.split("=") for pair in line.split()[1:])}
            if line.startswith("resources decoded="):
                resources = {k: int(v) for k, v in (pair.split("=") for pair in line.split()[1:])}
            if line.startswith("city accepted="):
                city_scans = {
                    k: list(map(int, v.split(","))) for k, v in (x.split("=") for x in line.split()[1:])
                }
            if line.startswith("strings hits="):
                strings = {
                    k: list(map(int, v.split(","))) for k, v in (x.split("=") for x in line.split()[1:])
                }
            if line.startswith("quads calls="):
                for pair in line.split()[1:]:
                    k, v = pair.split("=")
                    quads[k] = list(map(int, v.split(","))) if k == "rejected" else int(v)
            if line.startswith("jni "):
                _, method, count = line.split()
                jni[method] = int(count.removeprefix("count="))
            if line.startswith("perf "):
                samples.append(float(re.search(r" fps=([\d.]+)", line).group(1)))
            if line.startswith("summary "):
                counters = {s.split("=")[0]: int(s.split("=")[1]) for s in line.split()[1:]}
    check(not failures and not sockets.get("exhausted"), "renderer or download failure in raw trace")
    check_refresh(args, refresh)
    check_spatial(args, spatial, folder)
    check_prerequisites(args, prerequisites, requirement_paths, folder)
    if args.get("fps") == "auto":
        check(frame_limit and 1 <= frame_limit <= 240, "missing monitor refresh rate")
    elif frame_limit is not None:
        check(frame_limit == args["fps"], "wrong host FPS limit")
    if args.get("upstream"):
        check(
            quads and quads["eligible"] > 0 and quads["calls"] == quads["eligible"] + sum(quads["rejected"]),
            "missing or invalid quad counters",
        )
        if args["sprites"] == "compare":
            check(
                quads["checked"] == quads["eligible"]
                and not quads["early"]
                and 0 < quads["draws"] == quads["eligible"] - quads["same"],
                "unverified quad predictions",
            )
        else:
            check(
                0 < quads["early"] == quads["eligible"] - quads["same"] - quads.get("terrain", 0),
                "no early sprite draws",
            )
    if args.get("parallel"):
        check(
            parallel
            and parallel["ticks"] > 0
            and 0 < parallel["svc"] <= parallel["jobs"]
            and 0 <= parallel["png"] <= parallel["jobs"]
            and parallel["overlap"] > 0,
            "second ARM core did not complete concurrent work",
        )
    if args.get("strings", "guest") != "guest":
        check(strings and len(strings["hits"]) == 3 and all(strings["hits"]), "unused short string paths")
        if args["strings"] == "compare":
            check(strings["hits"] == strings["checked"], "unverified strings")
    if args.get("deflate", "guest") != "guest":
        check(resources and resources["decoded"] and resources["bytes"], "no raw resource blocks")
        if args["deflate"] == "compare":
            check(resources["checked"] == resources["decoded"], "missing DEFLATE comparisons")
            check(0 < resources["prefixed"] <= resources["checked"], "untested length-prefixed resources")
    if args.get("city_scans", "guest") != "guest":
        check(
            splines
            and 0 < splines["paths"] <= splines["segments"]
            and 4 * splines["segments"] <= splines["samples"] <= 64 * splines["segments"],
            "missing or invalid spline counters",
        )
        check(
            city_scans and len(city_scans["accepted"]) == 3 and all(city_scans["accepted"]),
            "missing or unused city scans",
        )
        if args["city_scans"] == "compare":
            check(splines["checked"] == splines["segments"], "unverified spline lengths")
            check(city_scans["accepted"] == city_scans["checked"], "unverified city scans")
            if "timers" in city_scans:
                check(
                    all(city_scans["timers"]) and city_scans["timers"] == city_scans["time_checks"],
                    "unverified field time scans",
                )
    if args.get("quests", "guest") != "guest":
        check(quest_stats and not quest_stats["pending"], "missing or incomplete quest diagnostics")
        if args["quests"] == "compare":
            expected = [quest_stats[key] for key in ("distinct", "counters", "regions")]
            check(sum(expected) > 0 and quest_stats["checked"] == expected, "unverified quest results")
    if args.get("single_level"):
        check(residency and residency["single"] + residency["regular"] > 0, "missing texture counters")
    if args.get("fast_memory"):
        check(memory_mode in {"direct", "pages", "checked"}, "missing memory mode")
        if args.get("inline_atomics") and memory_mode == "direct":
            check(exclusive_mode == "inline", "missing inline exclusive path")
    if args.get("sprites", "off") != "off":
        check(
            batch and 0 <= batch["submitted"] <= batch["grouped"] <= counters["draws"],
            "bad sprite accounting",
        )
        if args["sprites"] == "compare":
            check(
                batch["submitted"] < batch["grouped"] and 0 < batch["nonempty"] <= batch["verified"],
                "no populated sprite comparisons or no combined draws",
            )
    check(
        jni.get("NewGlobalRef", 0) > 0
        and jni.get("GetByteArrayElements", 0) > 0
        and jni.get("GetByteArrayElements") == jni.get("ReleaseByteArrayElements"),
        "JNI references or array lifecycle",
    )
    check(
        all(events.values()) and counters.get("draws", 0) > 0 and counters.get("jni_pins") == 0,
        f"incomplete trace: {events}",
    )
    if persistent or args.get("lifecycle"):
        check(shutdown == ["nativeOnPause", "nativeOnStop", "nativeDestroy"], "incomplete client shutdown")
        if drain.get("dispatches"):
            check(drain["queues"] == 0 and drain["quiet"] >= 3, "request queues did not settle")
        check(
            report.get("final_queue") == command_queue(folder) == "empty", "unverified client command queue"
        )
    check(
        counters["etc"] > 0 and (restored or any("/iCity/etc/" in path for path in requests)),
        "no ETC1 upload",
    )
    pngs = []
    for p in sorted(folder.glob("*.png")):
        check_capture(p, ping["screen_size"])
        pngs.append(p.name)
    check(pngs, "no capture")
    measured = check_frames(folder, counters["frames"], bool(batch)) if args.get("metrics") else None
    if measured and refresh:
        measured["refresh"] = check_refresh_trace(folder, refresh)
    if measured and args.get("upstream") and args["sprites"] == "native":
        check(0 < measured.get("upstream_draws", 0) <= quads["early"], "bad per-frame quad counts")
        check(
            0 <= measured.get("terrain_draws", 0) <= quads.get("terrain", 0), "bad per-frame terrain counts"
        )
    return dict(
        name=folder.name,
        pipeline=pipeline.validate(folder, args, batch, parallel),
        size=ping["screen_size"],
        mode=mode,
        sockets=sockets,
        pixels=pixels,
        lz4=compression,
        epoch_change=epoch - initial,
        restored=restored,
        png=png_stats,
        quests=quest_stats,
        refresh=refresh,
        spatial_index=spatial,
        prerequisites=prerequisites,
        prerequisite_paths=requirement_paths,
        prerequisite_guard=guard,
        residency=residency,
        batch=batch,
        parallel=parallel,
        city_scans=city_scans,
        splines=splines,
        resources=resources,
        strings=strings,
        quads=quads,
        drain=drain,
        frame_limit=frame_limit,
        measured=measured,
        texture_budget_mib=texture_budget,
        memory_mode=memory_mode,
        exclusive_mode=exclusive_mode,
        png_requests=sum(v for k, v in requests.items() if k.endswith((".png", ".png4"))),
        profile_level=level,
        main_objects=objects,
        ready_after=view["ready_after"],
        view=view["goto"]["tile"],
        jni_methods=len(jni),
        jni_calls=sum(jni.values()),
        bridge_hash_recorded="guest_hash" in inputs,
        requests=sum(requests.values()),
        nqm_requests=sum(v for k, v in requests.items() if k.endswith(".nqm")),
        counters=counters,
        log_counts=errors,
        images=pngs,
        last_fps_samples=samples[-5:],
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    print(json.dumps(verify(WORK / parser.parse_args().name), indent=2))
