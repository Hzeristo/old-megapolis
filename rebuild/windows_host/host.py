"""Launcher for the single-client Win64 compatibility experiment."""

import argparse
from collections import Counter, deque
import json
import os
from pathlib import Path
import re
from secrets import token_hex
from struct import pack
import subprocess
import sys
from tempfile import mkdtemp
from time import monotonic, time
from xml.etree import ElementTree as ET

from asset_cache import mounted
from camera import InitialView, VIEWS
from dex_contract import contract
from elf407 import DATA, SERVICE, check, text, sha, image, relocate
from private_gateway import endpoint
from re_query import NDK_LLVM_BIN

sys.path.insert(0, str(SERVICE / "src"))
from static_config import StaticConfig, load_static_config

WORK = DATA / "scratch-winhost"
BIN = WORK / "out"
APK = "/data/app/com.socialquantum.acity/base.apk"
DOC = "/sdcard/Android/data/com.socialquantum.acity"
STAGES = ["create", "paths", "device", "init", "resume", "surface", "frame"]
RESOURCE_FAILURES = (
    "SOCKET_LIMIT",
    "TA_ACK_ERROR",
    "GL_ERROR",
    "HALT marked",
    "requested normal image, but loaded downsampled",
    "Downloading error:",
    "local_transfer_failed",
)


def resource_failure(counts):
    return any(counts.get(key) for key in RESOURCE_FAILURES)


def ndk_bin():
    sdk = BIN / "sdk.txt"
    return (
        Path(sdk.read_text(encoding="utf8")) / "ndk/21.4.7075529/toolchains/llvm/prebuilt/windows-x86_64/bin"
        if sdk.is_file()
        else NDK_LLVM_BIN
    )


def jni_names():
    tools = ndk_bin()
    result = subprocess.run(
        [
            tools / "clang.exe",
            "--target=armv7a-linux-androideabi28",
            "-x",
            "c",
            "-",
            "-fsyntax-only",
            "-Xclang",
            "-fdump-record-layouts",
        ],
        input=b"#include <jni.h>\nint n[sizeof(struct JNINativeInterface)];",
        capture_output=True,
        check=True,
    )
    records = result.stdout.decode().split("| struct JNINativeInterface\n")[1]
    slots = [(int(off), name) for off, name in re.findall(r"^\s*(\d+) \|   .+ (\w+)$", records, re.M)]
    check([off for off, _ in slots] == list(range(0, 932, 4)), "JNI layout mismatch")
    return [name for off, name in slots]


def make_input(args, port, device, *, static_root: Path):
    apk, b = image(not args.original)
    payload, profile = relocate(b, args.bias, args.leaves)
    slots = jni_names()
    files = {APK: apk}
    if args.assets:
        roots = {
            "city_earth.dat.108": "city_earth_407.dat",
            "city_hierarchy.yml.108": "city_hierarchy_407.yml",
            "city_items_2.bin.108": "city_items_2_407.bin",
            "city_options.yml.108": "city_options_407.yml",
            "city_options.yml.135": "city_options_407.yml",
            "city_quests.yml.108": "city_quests_407.yml",
            "textures_2.plist.108": "iCity/textures_2_png.plist",
            "object_images.city@2x.zip.108": "iCity/ui/object_images.city@2x.zip",
            "client_images_update.city32@2x.zip.108": "iCity/ui/update_city/client_images_update/client_images_update.city32@2x.zip",
            "font_zh.zip": "iCity/ui/font_zh.zip",
        }
        for filename in [
            "city_allow_building_map.yml",
            "city_requests.yml",
            "city_stat.yml",
            "city_tutorial.yml",
            "og_actions.yml",
        ]:
            roots[filename + ".108"] = filename
        for lang in {args.lang, "ru"}:
            for prefix in [
                "client_text.city",
                "client_text.common",
                "code",
                "items.city",
                "quests.city",
                "tutorial.city",
            ]:
                path = f"iCity/localization/{prefix}.{lang}.strings"
                if (static_root / path).is_file():
                    roots[Path(path).name + ".108"] = path
        for name, src in roots.items():
            files[f"{DOC}/{name}"] = (static_root / src).read_bytes()
        profile["static_sha256"] = {k: sha(v) for k, v in files.items() if k != APK}
    locale = {"zh": 6, "en": 2, "ru": 1}[args.lang]
    prefs = {
        "language_available_text": "1 2 3 4 5 6 8 9 10 11 12 ",
        "language_available_art": "1 2 3 4 5 6 8 9 10 11 12 ",
        "language_selected_language": str(locale),
    }
    if args.assets:
        prefs.update(
            StaticObjects_PrevVersion="108", StaticObjects_UseRandom="false", StaticObjects_Version="108"
        )
    if args.defer_rating:
        prefs["app_rating_last_show_day"] = str(int(time()) // 86400)
    files[DOC + "/preferences.txt"] = "".join(f"{k}={v}\n" for k, v in sorted(prefs.items())).encode()
    if args.ta:
        from emu_ui import update_settings_ini_text

        files[DOC + "/settings.ini"] = update_settings_ini_text("", enabled=True).encode()
    options = [payload, pack("<I", len(slots))]
    options.extend(text(name) for name in slots)
    signatures = sorted(contract(apk))
    check(
        "GetMethodID com/socialquantum/acountry/GameMain.nativeInit()Z" in signatures,
        "GameMain.nativeInit declaration missing",
    )
    options.append(pack("<I", len(signatures)))
    options.extend(text(key) for key in signatures)
    modes = ("guest", "native", "compare")
    refresh = modes.index(args.city_totals) | (modes.index(args.quest_counts) << 2)
    refresh |= ("guest", "serial", "native", "compare").index(args.prerequisites) << 4
    refresh |= modes.index(args.spatial_index) << 6
    flags = (
        (3 if args.window else int(args.hidden_window))
        | (4 if args.fullscreen else 0)
        | (8 if args.ta else 0)
        | (16 if args.metrics else 0)
        | (32 if args.png == "native" else 0)
        | (64 if args.png == "compare" else 0)
        | (128 if args.gpu_cache else 0)
        | (256 if args.texture_cache else 0)
        | (512 if args.play or args.rehearsal or args.lifecycle else 0)
        | (1024 if args.play else 0)
        | (2048 if args.fast_pixels else 0)
        | (4096 if args.fast_lz4 else 0)
        | (8192 if args.quests != "guest" else 0)
        | (16384 if args.quests == "compare" else 0)
        | (32768 if args.single_level else 0)
        | (args.download_window << 16)
        | (1 << 16 if args.deflate != "guest" else 0)
        | (1 << 17 if args.deflate == "compare" else 0)
        | (1 << 18 if refresh else 0)
        | (1 << 24 if args.sprites != "off" else 0)
        | (1 << 25 if args.sprites == "compare" else 0)
        | (1 << 26 if args.parallel else 0)
        | (1 << 27 if args.city_scans != "guest" else 0)
        | (1 << 28 if args.city_scans == "compare" else 0)
        | (1 << 29 if args.strings != "guest" else 0)
        | (1 << 30 if args.strings == "compare" else 0)
        | (1 << 31 if args.upstream else 0)
    )
    options.extend(
        [
            text(args.until),
            text(args.lang),
            text(device),
            pack(
                "<10I",
                args.width,
                args.height,
                args.dpi,
                args.frames,
                int(args.trace),
                port,
                flags,
                0xFFFFFFFF if args.fps == "auto" else args.fps,
                round(args.ui_scale * 1000),
                len(files),
            ),
        ]
    )
    if refresh:
        options.append(pack("<I", refresh))
    for path, src in files.items():
        options.extend([text(path), pack("<I", len(src)), src])
    profile["apk_sha256"] = sha(apk)
    return b"".join(options), profile


def frame_rate(value):
    return value if value == "auto" else int(value)


def parse():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--until", choices=STAGES, default="device")
    p.add_argument("--original", action="store_true")
    p.add_argument("--bias", type=lambda x: int(x, 0), choices=(0x10000000, 0x50000000), default=0x10000000)
    p.add_argument("--lang", choices=["zh", "en", "ru"], default="zh")
    p.add_argument("--snapshot", help="use a named copy or auto to take a stable snapshot of the local city")
    p.add_argument(
        "--view", choices=sorted(VIEWS), help="center the camera through TA after entering the private city"
    )
    p.add_argument("--width", type=int, default=2560)
    p.add_argument("--height", type=int, default=1440)
    p.add_argument("--dpi", type=int, default=480)
    p.add_argument(
        "--ui-scale",
        type=float,
        default=1.0,
        help="multiplier for the 4.07 phone presentation scale (0.5..1.5)",
    )
    p.add_argument(
        "--defer-rating",
        action="store_true",
        help="mark rating as seen today inside the private session only",
    )
    p.add_argument("--frames", type=int)
    p.add_argument(
        "--fps",
        type=frame_rate,
        default=60,
        help="Host frame limit, auto for the window monitor, 0 for uncapped throughput",
    )
    view = p.add_mutually_exclusive_group()
    view.add_argument(
        "--window", action="store_true", help="interactive Windows surface, close the window to exit"
    )
    view.add_argument(
        "--hidden-window", action="store_true", help="test a real but invisible Win32 swap chain"
    )
    p.add_argument("--fullscreen", action="store_true")
    p.add_argument("--timeout", type=int, default=300)
    p.add_argument(
        "--leaves",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Keep small string, character, division, memory clear and copy operations inside the guest",
    )
    persist = p.add_mutually_exclusive_group()
    persist.add_argument(
        "--play", action="store_true", help="Open the actual player city with an exclusive gateway"
    )
    persist.add_argument(
        "--rehearsal", metavar="NAME", help="Use an existing isolated rehearsal DB across launches"
    )
    p.add_argument("--trace", action="store_true")
    p.add_argument(
        "--download-window",
        type=int,
        choices=(16, 32, 48, 96),
        default=16,
        help="0013 in-flight texture request limit",
    )
    p.add_argument("--fast-lz4", action="store_true", help="Use the local x64 LZ4 block codec")
    p.add_argument(
        "--deflate",
        choices=("guest", "native", "compare"),
        default="guest",
        help="Use the host for complete raw DEFLATE resource blocks or compare against ARM",
    )
    p.add_argument("--fast-pixels", action="store_true", help="Use checked x64 SQim pixel transforms")
    p.add_argument("--fast-memory", action="store_true", help="Try a sparse 4 GiB guest address space")
    p.add_argument(
        "--parallel", action="store_true", help="Run independent ARM worker slices on a second CPU"
    )
    p.add_argument(
        "--upstream", action="store_true", help="Process eligible 4.07 image quads before GLES dispatch"
    )
    p.add_argument(
        "--city-scans",
        choices=("guest", "native", "compare"),
        default="guest",
        help="Accelerate traffic scans and plain field updates, or verify against ARM",
    )
    p.add_argument(
        "--strings",
        choices=("guest", "native", "compare"),
        default="guest",
        help="Handle small GNU strings in the host or verify them against ARM",
    )
    p.add_argument(
        "--inline-atomics", action="store_true", help="Use Dynarmic inline atomics on direct pages"
    )
    p.add_argument(
        "--single-level", action="store_true", help="Use one-level storage for fixed SQ image textures"
    )
    p.add_argument(
        "--sprites",
        choices=("off", "native", "compare"),
        default="off",
        help="Group consecutive ordinary 2D sprites, or verify groups against the original shader",
    )
    p.add_argument(
        "--quests",
        choices=("guest", "native", "compare"),
        default="guest",
        help="Query building types and existing quest counter entries in ARM, x64 or both",
    )
    p.add_argument(
        "--prerequisites",
        choices=("guest", "serial", "native", "compare"),
        default="guest",
        help="Precompute quest prerequisites synchronously, on a native worker, or compare with ARM",
    )
    p.add_argument(
        "--spatial-index",
        choices=("guest", "native", "compare"),
        default="guest",
        help="Group scene objects into drawing cells on x64 or verify the ordered cell vectors against ARM",
    )
    p.add_argument(
        "--city-totals",
        choices=("guest", "native", "compare"),
        default="guest",
        help="Incrementally update city utility totals or compare them with ARM",
    )
    p.add_argument(
        "--quest-counts",
        choices=("guest", "native", "compare"),
        default="guest",
        help="Incrementally update quest category counters or compare all fields with ARM",
    )
    p.add_argument(
        "--lifecycle", action="store_true", help="exercise the Android shutdown sequence after rendering"
    )
    p.add_argument(
        "--texture-cache",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Keep SQ texture files between sessions",
    )
    p.add_argument(
        "--gpu-cache",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Adapt texture residency to the active DXGI adapter budget",
    )
    p.add_argument(
        "--png",
        choices=("guest", "native", "compare"),
        default="guest",
        help="Decode via ARM, x64 or compare both paths",
    )
    p.add_argument(
        "--decode-threads",
        type=int,
        choices=range(5),
        default=0,
        help="bounded x64 resource decode workers, independent of the optional A32 core",
    )
    p.add_argument(
        "--decode-prefetch",
        choices=("off", "frames", "textures", "all"),
        default="frames",
        help="predict SQF frames and/or SQI blocks when decode workers are enabled",
    )
    p.add_argument("--sprite-runs", action="store_true", help="consume runs of resident ordinary SQI objects")
    p.add_argument(
        "--sprite-buffers",
        choices=("direct", "indexed", "stream", "shared", "packed"),
        default="indexed",
        help="per-draw copy, verified quad indices, or stream vertices into a reusable VBO",
    )
    p.add_argument("--metrics", action="store_true", help="record frames, SVC costs and sampled guest PCs")
    p.add_argument("--full-timing", action="store_true", help="time every SVC in a diagnostic run")
    p.add_argument(
        "--jit-period",
        type=int,
        default=65536,
        help="mean guest ticks between PC samples with --metrics, 0 disables PC sampling",
    )
    p.add_argument(
        "--registers",
        choices=("guarded", "control", "eliminate"),
        default="guarded",
        help="isolated A32 register elimination experiment, with a matched unguarded control",
    )
    p.add_argument(
        "--ta", action="store_true", help="enable the guest TA endpoint for this run, loopback only"
    )
    p.add_argument(
        "--gateway", action="store_true", help="launch an isolated offline city on an ephemeral loopback port"
    )
    p.add_argument(
        "--assets", action="store_true", help="mount 4.07 static data from the same source as the AVD"
    )
    p.add_argument(
        "--name", default="probe-" + token_hex(4), help="new run directory name (default: generated)"
    )
    args = p.parse_args()
    if args.full_timing:
        args.metrics = True
    if args.jit_period != 0 and not 1024 <= args.jit_period <= 10000000:
        p.error("--jit-period must be zero or between 1024 and 10000000")
    if args.registers != "guarded" and (not args.snapshot or args.play or args.rehearsal):
        p.error("register experiments require an isolated --snapshot")
    if not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", args.name):
        p.error("invalid run name")
    if args.original and args.download_window != 16:
        p.error("The downloader window requires the 0013 build")
    if args.inline_atomics and not args.fast_memory:
        p.error("--inline-atomics requires --fast-memory")
    if args.parallel and not args.inline_atomics:
        p.error("--parallel requires --fast-memory --inline-atomics")
    if args.parallel and args.play:
        p.error("experimental --parallel requires an isolated city")
    if args.sprite_runs and not args.upstream:
        p.error("--sprite-runs requires --upstream")
    if args.upstream and args.sprites == "off":
        p.error("--upstream requires --sprites native or compare")
    if args.timeout <= 0:
        p.error("timeout must be positive")
    if not 0.5 <= args.ui_scale <= 1.5:
        p.error("invalid scale")
    if args.play or args.rehearsal is not None:
        if args.snapshot or not args.view or args.original:
            p.error(
                "A persistent session requires a view, the registered 0013 release and no preview snapshot"
            )
        if args.play and (
            not args.window
            or args.frames is not None
            or args.trace
            or args.png == "compare"
            or args.deflate == "compare"
            or args.quests == "compare"
            or args.city_totals == "compare"
            or args.quest_counts == "compare"
            or args.prerequisites == "compare"
            or args.spatial_index == "compare"
            or args.city_scans == "compare"
            or args.strings == "compare"
            or args.sprites == "compare"
        ):
            p.error("The player database can only be used in an interactive window")
        if args.rehearsal is not None:
            from play import rehearsal_root

            rehearsal_root(args.rehearsal)
        args.gateway = True
    if args.view:
        if not (args.snapshot or args.play or args.rehearsal):
            p.error("--view requires a snapshot or explicit save mode")
        args.ta = args.assets = args.defer_rating = True
        if not args.window and not args.frames:
            p.error("use --window or a finite --frames count with --view")
    if args.window or args.hidden_window or args.view:
        args.until = "frame"
    if args.fullscreen and not (args.window or args.hidden_window):
        p.error("--fullscreen requires a window")
    if args.window:
        args.gateway = args.assets = True
    if args.frames is None:
        args.frames = 0 if args.window else 1
    if (
        not (args.window and args.frames == 0 or 1 <= args.frames <= 100000)
        or (args.fps != "auto" and not 0 <= args.fps <= 240)
        or not 64 <= args.height <= args.width <= 4096
        or not 120 <= args.dpi <= 1200
    ):
        p.error("invalid display or duration")
    return args


def run(args):
    folder = WORK / args.name
    check(folder.resolve().parent == WORK.resolve(), "invalid run directory")
    # A stale control.json, capture, or report could falsely validate another run.
    # Never overwrite an older experiment, even when it has already exited.
    folder.mkdir(exist_ok=False, parents=True)
    return launch(args, folder)


def runtime_copy(source):
    # Publish only complete files. Two simultaneous launches may need the same build.
    check(source.is_file(), "build city_host first")
    code = source.read_bytes()
    digest = sha(code)
    dest = BIN / "images" / digest[:16] / source.name
    dest.parent.mkdir(exist_ok=True, parents=True)
    if not dest.exists():
        tmp = dest.with_suffix("." + token_hex(8) + ".tmp")
        with tmp.open("xb") as out:
            out.write(code)
        try:
            os.rename(tmp, dest)
        except FileExistsError:
            tmp.unlink()
    check(sha(dest.read_bytes()) == digest, "runtime image does not match build")
    return dest


def launch(args, folder):
    config = load_static_config()
    executable = runtime_copy(BIN / "win64/city_host.exe")
    bridge = runtime_copy(BIN / "guest.bin")
    if args.snapshot:
        args.gateway = True
    if args.gateway:
        session = Path(mkdtemp(dir=folder, prefix="private-")).resolve()
        print("gateway", session, flush=True)
        device = ""
        if args.snapshot:
            from snapshot import latest, seed

            if args.snapshot == "auto":
                args.snapshot = latest()
            device = seed(session, args.snapshot)
            print("Isolated city:", args.snapshot, flush=True)
        mode = "play" if args.play else "trial-" + args.rehearsal if args.rehearsal else "preview"
        with endpoint(session, mode, config=config) as gw:
            if mode != "preview":
                device = gw["player"].removeprefix("apk_")
                print(
                    "Pre-launch backup:",
                    json.loads((session / "backup.json").read_text("utf8"))["path"],
                    flush=True,
                )
            return execute(args, folder, executable, bridge, gw["port"], session.name, device, config=config)
    return execute(args, folder, executable, bridge, 0, None, config=config)


def command_queue(folder):
    path = folder / "client-queue.xml"
    if not path.is_file():
        return "absent"
    try:
        queue = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return "unreadable"
    if queue.tag != "requests" or queue.get("inprogress") != "0" or len(queue) or (queue.text or "").strip():
        return "pending"
    return "empty"


def execute(args, folder, executable, bridge, port, session, device="", *, config: StaticConfig):
    payload, info = make_input(args, port, device, static_root=config.root)
    info.update(
        gateway_port=port,
        static_revision=config.revision,
        session=session,
        host_hash=sha(executable.read_bytes()),
        guest_hash=sha(bridge.read_bytes()),
    )
    log = folder / "events.log"
    check(folder.resolve().parent == WORK.resolve(), "invalid run directory")
    start = monotonic()
    view = {}
    env = os.environ.copy()
    env.pop("CITY_FAST_MEMORY", None)
    env.pop("CITY_INLINE_ATOMICS", None)
    env.pop("CITY_SECOND_CORE", None)
    env["CITY_REGISTER_MODE"] = args.registers
    env["CITY_SPRITE_BUFFERS"] = args.sprite_buffers
    env["CITY_DECODE_THREADS"] = str(args.decode_threads)
    env["CITY_PREFETCH"] = args.decode_prefetch
    env["CITY_SPRITE_RUNS"] = str(int(args.sprite_runs))
    env["CITY_TIMING"] = ("full" if args.full_timing else "sample") if args.metrics else "off"
    env["CITY_JIT_PERIOD"] = str(args.jit_period if args.metrics else 0)
    if args.fast_memory:
        env["CITY_FAST_MEMORY"] = "1"
    if args.inline_atomics:
        env["CITY_INLINE_ATOMICS"] = "1"
    if args.parallel:
        env["CITY_SECOND_CORE"] = "1"
    with (
        mounted(folder, info, args.texture_cache, revision=config.revision),
        log.open("wb") as f,
        subprocess.Popen(
            [executable, bridge, "--run"], stdin=subprocess.PIPE, cwd=folder, stdout=f, stderr=f, env=env
        ) as proc,
    ):
        camera = InitialView(args, folder, proc.pid) if args.view else None
        try:
            proc.communicate(payload, timeout=None if not args.frames else args.timeout)
            rc = proc.returncode
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            f.write(b"FAIL timeout\n")
            rc = 124
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait()
            if camera:
                view = camera.close()
    elapsed = monotonic() - start
    tail = deque(maxlen=14)
    stages = []
    counters = Counter()
    last_sample = None
    with log.open(encoding="utf8", errors="replace") as f:
        for raw in f:
            line = raw.rstrip()
            tail.append(line)
            if line.startswith(
                (
                    "init_array ",
                    "result ",
                    "EGL ",
                    "nativeInit ",
                    "frame limit=",
                    "drain done ",
                    "PASS ",
                    "FAIL ",
                    "stop ",
                    "CLOSED ",
                    "summary ",
                )
            ):
                stages.append(line)
            elif line.startswith("leave ") and not line.startswith(
                ("leave nativeGLRender", "leave nativeMotion", "leave PlatformUI.native")
            ):
                stages.append(line)
            if line.startswith("perf "):
                last_sample = line
            if "127.0.0.1:8765/" in line and "failed with code:" in line:
                counters["local_transfer_failed"] += 1
            for needle in (
                "request drain incomplete",
                *RESOURCE_FAILURES,
                "failed opening file null",
                "ASSERTION (EXCEPTION",
                "storage_read_stl_t::read_from",
            ):
                if needle in line:
                    counters[needle] += 1
    lines = list(tail)
    ok = (
        rc == 0
        and lines
        and (
            lines[-1].startswith("PASS target=" + args.until + " ")
            or ((args.window or args.ta) and "CLOSED by user" in lines[-3:])
        )
    )
    if args.view and args.frames and "goto" not in view:
        ok = False
    if resource_failure(counters):
        print("Rendering or resource failure. See", log, flush=True)
        ok = False
    final_queue = command_queue(folder)
    if args.play or args.rehearsal or args.lifecycle:
        if (
            counters.get("request drain incomplete")
            or final_queue in {"pending", "unreadable"}
            or ("ready_after" in view and final_queue != "empty")
        ):
            print("WARNING: unsent or unverified game actions at shutdown. See", folder, flush=True)
            ok = False
    outcome = dict(
        final_queue=final_queue,
        options=vars(args),
        input=info,
        elapsed=round(elapsed, 3),
        rc=rc,
        passed=bool(ok),
        stages=stages,
        view=view,
        log_counts=dict(counters),
        last_sample=last_sample,
    )
    (folder / "report.json").write_text(json.dumps(outcome, indent=2) + "\n", encoding="utf-8")
    print(args.name, rc, round(elapsed, 3), "s", log)
    for line in lines[-14:] if not ok else outcome["stages"][-6:]:
        print(line[:250])
    return 0 if ok else 1
