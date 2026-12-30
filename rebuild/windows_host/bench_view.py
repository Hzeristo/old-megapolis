"""Measure view changes in an isolated 2560x1440 Windows run, or analyze its captures."""

import argparse
import json
from time import sleep, time

from camera import tool
from elf407 import DATA, check, load_json
from emu_ui import load_rgba

WORK = DATA / "scratch-winhost"
ROUTE = (("east", 52, 47), ("airport", 162, 58), ("north", 10, 208), ("river", 9, 62), ("return", 52, 47))
OFFSETS = (0, 2, 6, 11)


def capture(folder):
    # Do not drive a live player session or accidentally reuse another run.
    (ready,) = folder.glob("private-*/ready.json")
    check(load_json(ready).get("mode") == "preview", "benchmarks require a preview DB")
    check(not (folder / "report.json").exists(), "session already ended")
    cam = load_json(folder / "camera.json")["goto"]
    check(cam["tile"] == [9, 62] and abs(cam["zoom"] - 0.2375) < 0.0001, "start from the default river view")
    check(tool(folder.name, "ping")["message"]["screen_size"] == [2560, 1440], "expected default framebuffer")
    path = folder / "route.json"
    check(not path.exists() and not any(folder.glob("route-*.png")), "existing measurements")
    track = []
    for name, x, y in ROUTE:
        begin = time()
        data = tool(folder.name, "goto", str(x), str(y), "--no-diff", "--wait", "0")
        end = time()
        rec = dict(
            name=name,
            tile=[x, y],
            begin=begin,
            end=end,
            screen=data["logical_screen"],
            pos=data["scroll_pos"],
            shots=[],
        )
        track.append(rec)
        for target in OFFSETS:
            sleep(max(0, end + target - time()))
            png = folder / f"route-{name}-{target}.png"
            before = time()
            tool(folder.name, "shot", str(png))
            rec["shots"].append([png.name, before, time()])
            path.write_text(json.dumps(track, indent=2), encoding="utf8")
        sleep(max(0, end + 12 - time()))


def sample(path):
    w, h, raw = load_rgba(path)
    check((w, h) == (2560, 1440) and len(raw) == 4 * w * h, "capture dimensions")
    # Sample every third pixel within the central 80% of each dimension.
    return [
        b"".join(
            raw[y * w * 4 + (w // 10) * 4 + i : y * w * 4 + (9 * w // 10) * 4 : 12]
            for y in range(h // 10, 9 * h // 10, 3)
        )
        for i in range(3)
    ]


def difference(frame, reference):
    check(
        len(frame) == len(reference) == 3 and len({len(c) for c in (*frame, *reference)}) == 1, "sample shape"
    )
    changed = sum(
        abs(r - x) > 24 or abs(g - y) > 24 or abs(b - z) > 24 for r, g, b, x, y, z in zip(*frame, *reference)
    )
    return round(100 * changed / len(reference[0]), 2)


def analyze(folder, stem="route"):
    results = []
    rows = load_json(folder / f"{stem}.json")
    check(len(rows) == len(ROUTE), "incomplete measurement")
    for record, (name, x, y) in zip(rows, ROUTE):
        check(record["tile"] == [x, y] and record["name"] == name, "different route")
        shots = record["shots"]
        check(len(shots) == len(OFFSETS), "missing samples")
        for (file, b, e), offset in zip(shots, OFFSETS):
            check(
                file == f"{stem}-{name}-{offset}.png" and e >= b >= record["end"] + offset - 0.01,
                "sample ordering",
            )
        reference = sample(folder / shots[-1][0])
        data = []
        for f, b, e in shots[:-1]:
            data.append(
                dict(
                    start_s=round(b - record["end"], 3),
                    end_s=round(e - record["end"], 3),
                    changed_percent=difference(sample(folder / f), reference),
                )
            )
        results.append(dict(view=name, measurements=data))
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    parser.add_argument("--capture", action="store_true", help="collect a fresh route through tools ui")
    parser.add_argument("--stem", choices=("route", "warm"), default="route")
    args = parser.parse_args()
    folder = (WORK / args.name).resolve()
    check(folder.parent == WORK.resolve(), "invalid directory")
    if args.capture:
        check(args.stem == "route", "capture writes route.json")
        capture(folder)
    print(json.dumps(analyze(folder, args.stem)))
