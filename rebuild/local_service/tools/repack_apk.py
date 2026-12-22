from __future__ import annotations

import argparse
import io
import json
import re
import shutil
import struct
import subprocess
import tempfile
import zipfile
from pathlib import Path


SERVER_LIST_ITEM = re.compile(r'^(?P<indent>\s*)-\s*"(?P<value>[^"]+)"\s*$')
NATIVE_STATIC_HOSTS = (
    b"bs-city-mobile-ru.socialquantum.com/mobile_assets",
    b"bs-city-mobile-int.socialquantum.com/mobile_assets_city_int",
)

STATIC_OBJECT_PATHS = (
    "city_hierarchy.yml",
    "city_quests.yml",
    "city_requests.yml",
    "city_earth.dat",
    "iCity/textures_2.plist",
    "iCity/localization/items.city.ru.strings",
    "iCity/localization/quests.city.ru.strings",
    "iCity/localization/client_text.city.ru.strings",
    "iCity/localization/client_text.common.ru.strings",
    "city_items_2.bin",
    "city_tutorial.yml",
    "iCity/localization/tutorial.city.ru.strings",
    "city_options.yml",
    "iCity/ui/object_images.city@2x.zip",
    "city_stat.yml",
    "city_allow_building_map.yml",
    "iCity/ui/update_city/client_images_update/client_images_update.city32@2x.zip",
)


def rewrite_server_config(data: bytes, endpoint: str) -> tuple[bytes, list[str]]:
    text = data.decode("utf-8")
    changed: list[str] = []
    lines = []
    common_prod_seen = False
    common_prod_servers_added = False
    for line in text.splitlines(keepends=True):
        if line.startswith("city.common.prod:"):
            common_prod_seen = True
        match = SERVER_LIST_ITEM.match(line.rstrip("\r\n"))
        value = match.group("value") if match else ""
        is_server = "socialquantum.com/city_server_" in value
        is_static = "static.socialquantum.ru/mobile_assets" in value
        if match and (is_server or is_static):
            ending = line[len(line.rstrip("\r\n")) :]
            line = f'{match.group("indent")}- "{endpoint}"{ending}'
            changed.append(value)
        if common_prod_seen and not common_prod_servers_added and line.startswith("  kontagen_app_id:"):
            lines.append(f'  social: "SQS.Prod"\n')
            lines.append(f'  servers:\n   - "{endpoint}"\n')
            changed.append("<injected city.common.prod social=SQS.Prod>")
            changed.append("<injected city.common.prod servers>")
            common_prod_servers_added = True
        lines.append(line)
    return "".join(lines).encode("utf-8"), changed


def disable_external_bundle(data: bytes) -> tuple[bytes, bool]:
    text = data.decode("utf-8")
    pattern = re.compile(
        r"function client_images_bundle_task\.available\(\).*?\nend",
        flags=re.DOTALL,
    )
    replacement = "function client_images_bundle_task.available()\n    return false\nend"
    patched, count = pattern.subn(replacement, text, count=1)
    return patched.encode("utf-8"), count == 1


def patch_init_lua_zoom(
    data: bytes,
    min_zoom: float,
    min_zoom_ratio: float = 0.85,
) -> tuple[bytes, bool]:
    """Add a device-agnostic minimum zoom override to assets/init.lua :: get_zoom_data().

    Megapolis 4.07 (`sqc_framework::create_game` 0x01cf21c6 -> `0x01cf2968`)
    reads `{minimum, minimum_ratio, maximum, maximum_ratio, default}` from
    `get_zoom_data(config)` in `assets/init.lua` and forwards it to
    `milk_scroll_zoom_area::set_zoom_data` (`0x01ed10dc`), allowing a wider
    desktop zoom-out range with zero `libaCity.so` changes.
    """
    if min_zoom <= 0.0:
        return data, False
    text = data.decode("utf-8")
    marker = "-- megapolis_407_desktop_zoom_override"
    if marker in text:
        return data, False
    entry = (
        f"\t\t{{\n"
        f"\t\t\t{marker}\n"
        f"\t\t\tmodel = '.*',\n"
        f"\t\t\tminimum = {min_zoom:.4f},\n"
        f"\t\t\tminimum_ratio = {min_zoom_ratio:.4f}\n"
        f"\t\t}},\n"
    )
    pattern = re.compile(
        r"(function\s+get_zoom_data\s*\(\s*config\s*\).*?local\s+zooms\s*=\s*\{.*?)(\n\t\})",
        flags=re.DOTALL,
    )
    patched, count = pattern.subn(rf"\1\n{entry}\2", text, count=1)
    return patched.encode("utf-8"), count == 1


def patch_manifest_keyboard_config_changes(data: bytes) -> tuple[bytes, bool]:
    """Add android:configChanges `keyboard` (0x0010) to ACity in binary AndroidManifest.xml.

    Stock 4.07 declares `android:configChanges="0x4a0"` (screenSize|orientation|keyboardHidden)
    on `com.socialquantum.acity.ACity`, omitting `keyboard` (0x0010). Attaching or detaching a
    physical/UHID keyboard (such as `scrcpy --keyboard=uhid`) therefore triggers a full Activity
    restart and reloads the game. Setting the `keyboard` bit (0x4a0 -> 0x4b0) prevents restarts
    while preserving binary AXML structure and exact file length.
    """
    if len(data) < 40 or struct.unpack_from("<H", data, 0)[0] != 0x0003:
        return data, False
    sp_type, sp_hdr_sz, _sp_sz, str_cnt, _style_cnt, flags, str_start, _style_start = struct.unpack_from(
        "<HHIIIIII", data, 8
    )
    if sp_type != 0x0001 or str_cnt == 0:
        return data, False
    is_utf8 = bool(flags & 0x100)
    offsets = struct.unpack_from(f"<{str_cnt}I", data, 8 + sp_hdr_sz)

    def read_str(idx: int) -> str:
        if idx >= str_cnt:
            return ""
        p = 8 + str_start + offsets[idx]
        if is_utf8:
            n1 = data[p]
            p += 1
            if n1 & 0x80:
                p += 1
            n2 = data[p]
            p += 1
            if n2 & 0x80:
                n2 = ((n2 & 0x7F) << 8) | data[p]
                p += 1
            return data[p : p + n2].decode("utf-8", errors="replace")
        n = struct.unpack_from("<H", data, p)[0]
        p += 2
        if n & 0x8000:
            n = ((n & 0x7FFF) << 16) | struct.unpack_from("<H", data, p)[0]
            p += 2
        return data[p : p + n * 2].decode("utf-16le", errors="replace")

    pos = 8
    buf = bytearray(data)
    patched = False
    while pos + 8 <= len(data):
        chunk_type, hdr_sz, chunk_sz = struct.unpack_from("<HHI", data, pos)
        if chunk_sz < 8 or pos + chunk_sz > len(data):
            break
        if chunk_type == 0x0102:  # RES_XML_START_ELEMENT_TYPE
            elem_name = read_str(struct.unpack_from("<I", data, pos + 20)[0])
            attr_start, attr_size, attr_count = struct.unpack_from("<HHH", data, pos + 24)
            if elem_name == "activity" and attr_size == 20:
                # ResXMLTree_attrExt starts after the 16-byte ResXMLTree_node header.
                attrs_base = pos + 16 + attr_start
                act_name = ""
                cfg_data_off = None
                cfg_val = 0
                for idx in range(attr_count):
                    a_off = attrs_base + idx * attr_size
                    if a_off + 20 > pos + chunk_sz:
                        break
                    a_ns, a_name, _a_raw, _a_sz, _a_r0, a_dt, a_val = struct.unpack_from("<IIIHBBI", data, a_off)
                    if read_str(a_ns) != "http://schemas.android.com/apk/res/android":
                        continue
                    key = read_str(a_name)
                    if key == "name" and a_dt == 0x03:
                        act_name = read_str(a_val)
                    elif key == "configChanges" and a_dt in (0x10, 0x11):
                        cfg_data_off = a_off + 16
                        cfg_val = a_val
                if act_name == "com.socialquantum.acity.ACity" and cfg_data_off is not None:
                    new_val = cfg_val | 0x0010  # CONFIG_KEYBOARD
                    if new_val != cfg_val:
                        struct.pack_into("<I", buf, cfg_data_off, new_val)
                        patched = True
                        break
        pos += chunk_sz
    return bytes(buf), patched


def rewrite_native_static_hosts(data: bytes, endpoint: str) -> tuple[bytes, list[str]]:
    """Redirect the native fallback static host used before YAML is downloaded.

    4.07 contains a production static URL in libaCity.so.  It is only a
    fallback, but it is reached when the initial server config cannot be
    fetched.  Replace it in-place and preserve the original string slot size
    so ELF offsets and the native library layout remain unchanged.
    """
    host = endpoint.split("/", 1)[0]
    replacement = f"{host}/mobile_assets".encode("ascii")
    changed: list[str] = []
    for old in NATIVE_STATIC_HOSTS:
        if old not in data:
            continue
        if len(replacement) > len(old):
            raise ValueError(f"local static endpoint is longer than native slot: {replacement!r}")
        padded = replacement + b"\0" * (len(old) - len(replacement))
        data = data.replace(old, padded)
        changed.append(old.decode("ascii"))
    return data, changed


def _offline_static_payload(path: str, source_assets: dict[str, bytes]) -> bytes:
    """Build a local static object placeholder with the APK's path layout."""
    source_name = f"assets/{Path(path).name}"
    if source_name in source_assets:
        return source_assets[source_name]
    if path.endswith(".zip"):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("main.lua", "-- local offline static bundle\n")
        return stream.getvalue()
    if path.endswith(".bin") or path.endswith(".dat"):
        # The binary object format is still a separate recovery target.  A
        # one-byte file makes bundle presence observable without pretending it
        # is a valid named-storage document.
        return b"\0"
    if path.endswith(".plist"):
        return b'<?xml version="1.0" encoding="UTF-8"?><plist version="1.0"><dict/></plist>'
    if path.endswith(".strings"):
        return b"/* local offline static bundle */\n"
    return b"{}\n"


def copy_zip_info(source: zipfile.ZipInfo) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(source.filename, source.date_time)
    info.compress_type = source.compress_type
    info.comment = source.comment
    info.extra = source.extra
    info.internal_attr = source.internal_attr
    info.external_attr = source.external_attr
    info.create_system = source.create_system
    info.create_version = source.create_version
    info.extract_version = source.extract_version
    info.flag_bits = source.flag_bits & ~0x08
    return info


def build_offline_iap_classes2(
    input_apk: Path,
    out_dex: Path,
    *,
    android_jar: Path,
    d8_bat: Path,
    jadx_jar: Path,
) -> dict[str, str]:
    """Compile offline Java bridges (PaymentSystemGP_R3 + ACountryView + EditTextBackEvent) into APK's classes2.dex."""
    iap_dir = Path(__file__).resolve().parent / "offline_iap"
    src_dir = iap_dir / "src"
    src_files = sorted(str(p) for p in src_dir.rglob("*.java"))
    stubs_dir = iap_dir / "stubs"
    replacer_java = iap_dir / "DexClassReplacer.java"
    for req in (replacer_java, android_jar, d8_bat, jadx_jar):
        if not req.is_file():
            raise FileNotFoundError(f"Required offline-IAP build input missing: {req}")
    if not src_files:
        raise FileNotFoundError(f"No Java sources found under {src_dir}")

    with tempfile.TemporaryDirectory(prefix="megapolis_iap_") as tmp:
        tmp_path = Path(tmp)
        stub_classes = tmp_path / "stub_classes"
        patch_classes = tmp_path / "patch_classes"
        patch_dex_dir = tmp_path / "patch_dex"
        replacer_classes = tmp_path / "replacer_classes"
        for d in (stub_classes, patch_classes, patch_dex_dir, replacer_classes):
            d.mkdir(parents=True, exist_ok=True)

        # 1. Compile stubs (compile-time only, never dexed)
        stub_files = [str(p) for p in stubs_dir.rglob("*.java")]
        subprocess.run(
            [
                "javac",
                "-source",
                "8",
                "-target",
                "8",
                "-cp",
                str(android_jar),
                "-sourcepath",
                str(src_dir),
                "-d",
                str(stub_classes),
                *stub_files,
            ],
            check=True,
        )

        # 2. Compile PaymentSystemGP_R3 + ACountryView against android.jar + stubs
        cp = f"{android_jar};{stub_classes}"
        subprocess.run(
            ["javac", "-source", "8", "-target", "8", "-cp", cp, "-d", str(patch_classes), *src_files],
            check=True,
        )

        # 3. Convert patched classes into patch classes.dex using d8
        compiled_classes = sorted(str(p) for p in patch_classes.rglob("*.class"))
        if not compiled_classes:
            raise RuntimeError("javac produced no patch class files")
        subprocess.run(
            [str(d8_bat), "--min-api", "16", "--lib", str(android_jar), "--output", str(patch_dex_dir), *compiled_classes],
            check=True,
        )
        patch_dex = patch_dex_dir / "classes.dex"

        # 4. Compile & run DexClassReplacer against jadx's dexlib2
        subprocess.run(
            ["javac", "-source", "8", "-target", "8", "-cp", str(jadx_jar), "-d", str(replacer_classes), str(replacer_java)],
            check=True,
        )
        base_classes2 = tmp_path / "base_classes2.dex"
        with zipfile.ZipFile(input_apk, "r") as zin:
            base_classes2.write_bytes(zin.read("classes2.dex"))

        out_dex.parent.mkdir(parents=True, exist_ok=True)
        res = subprocess.run(
            [
                "java",
                "-cp",
                f"{replacer_classes};{jadx_jar}",
                "DexClassReplacer",
                str(base_classes2),
                str(patch_dex),
                str(out_dex),
                "Lcom/socialquantum/acountry/iap/PaymentSystemGP_R3",
                "Lcom/socialquantum/acountry/ACountryView",
                "Lcom/socialquantum/acountry/EditTextBackEvent",
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        return {"status": "ok", "summary": res.stdout.strip(), "classes": str(len(compiled_classes))}


def repack(
    input_apk: Path,
    output_apk: Path,
    endpoint: str,
    report_path: Path,
    offline_static: bool = False,
    native_library: Path | None = None,
    classes2_dex: Path | None = None,
    min_zoom: float | None = None,
    min_zoom_ratio: float = 0.85,
) -> None:
    changed: list[str] = []
    output_apk.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(input_apk, "r") as source, zipfile.ZipFile(output_apk, "w") as target:
        source_assets = {entry.filename: source.read(entry) for entry in source.infolist() if entry.filename.startswith("assets/")}
        for entry in source.infolist():
            name = entry.filename
            if name.startswith("META-INF/") and name.upper().endswith((".RSA", ".SF", ".MF")):
                continue
            data = source.read(entry)
            if name == "assets/def_apps_ios.yml":
                data, replaced = rewrite_server_config(data, endpoint)
                changed.extend(replaced)
            if name == "assets/city_external_bundle_downloader.lua":
                data, did_patch = disable_external_bundle(data)
                if did_patch:
                    changed.append("<disabled client_images external bundle>")
            if name == "assets/init.lua" and min_zoom is not None and min_zoom > 0.0:
                data, did_zoom = patch_init_lua_zoom(data, min_zoom, min_zoom_ratio)
                if did_zoom:
                    changed.append(f"<patched init.lua get_zoom_data min_zoom={min_zoom:.4f} ratio={min_zoom_ratio:.4f}>")
            if name == "classes2.dex" and classes2_dex is not None:
                data = classes2_dex.read_bytes()
                changed.append(f"<replaced classes2.dex with offline IAP bridge: {classes2_dex.name}>")
            if name == "AndroidManifest.xml" and classes2_dex is not None:
                data, did_manifest = patch_manifest_keyboard_config_changes(data)
                if did_manifest:
                    changed.append("<patched AndroidManifest.xml ACity configChanges |= keyboard (0x0010)>")
            if name.endswith("/libaCity.so"):
                if native_library is not None:
                    data = native_library.read_bytes()
                data, replaced_native = rewrite_native_static_hosts(data, endpoint)
                changed.extend(f"<native static host: {value}>" for value in replaced_native)
                if native_library is not None:
                    changed.append(f"<replaced native library: {native_library}>")
            target.writestr(copy_zip_info(entry), data)
        if offline_static:
            for path in STATIC_OBJECT_PATHS:
                name = f"assets/{path}"
                if name in source_assets:
                    # Already bundled by the original APK (for example
                    # city_earth.dat); do not create duplicate ZIP entries.
                    continue
                payload = _offline_static_payload(path, source_assets)
                info = zipfile.ZipInfo(name)
                info.compress_type = zipfile.ZIP_DEFLATED
                target.writestr(info, payload)
                changed.append(f"<bundled offline static: {path}>")
    report_path.write_text(
        json.dumps(
            {
                "input": str(input_apk),
                "output": str(output_apk),
                "endpoint": endpoint,
                "offline_static": offline_static,
                "native_library": str(native_library) if native_library is not None else None,
                "replaced_server_values": changed,
                "signature_entries_removed": True,
                "next_step": "sign with Android SDK apksigner before installation",
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Patch Megapolis server config for a local APK gateway")
    parser.add_argument("input_apk", type=Path)
    parser.add_argument("output_apk", type=Path)
    parser.add_argument("--endpoint", default="10.0.2.2:8765")
    parser.add_argument("--report", type=Path)
    parser.add_argument(
        "--offline-static",
        action="store_true",
        help="embed the first static-object batch under assets/ so the APK can use bundle presence checks",
    )
    parser.add_argument(
        "--native-library",
        type=Path,
        help="replace the APK's libaCity.so with a guarded patched candidate",
    )
    parser.add_argument(
        "--offline-iap",
        action="store_true",
        help="replace PaymentSystemGP_R3 in classes2.dex with local offline single-player IAP bridge (zero libaCity.so changes)",
    )
    parser.add_argument(
        "--min-zoom",
        type=float,
        default=None,
        help="override minimum zoom scale in assets/init.lua get_zoom_data (defaults to 0.14 when --offline-iap is enabled; 0 disables)",
    )
    parser.add_argument(
        "--min-zoom-ratio",
        type=float,
        default=0.85,
        help="rubberband ratio multiplier for --min-zoom (default: 0.85)",
    )
    parser.add_argument(
        "--android-jar",
        type=Path,
        default=Path(r"D:\Android\Sdk\platforms\android-28\android.jar"),
    )
    parser.add_argument(
        "--d8",
        type=Path,
        default=Path(r"D:\Android\Sdk\build-tools\36.0.0\d8.bat"),
    )
    parser.add_argument(
        "--jadx-jar",
        type=Path,
        default=Path(__file__).resolve().parents[3] / "analysis" / "jadx" / "lib" / "jadx-1.5.6-all.jar",
    )
    args = parser.parse_args()
    report = args.report or args.output_apk.with_suffix(".repack.json")
    if args.native_library is not None and not args.native_library.is_file():
        parser.error(f"native library does not exist: {args.native_library}")
    patched_classes2: Path | None = None
    tmp_dex_dir: Path | None = None
    try:
        if args.offline_iap:
            tmp_dex_dir = Path(tempfile.mkdtemp(prefix="megapolis_repack_dex_"))
            patched_classes2 = tmp_dex_dir / "classes2_offline_iap.dex"
            iap_info = build_offline_iap_classes2(
                args.input_apk,
                patched_classes2,
                android_jar=args.android_jar,
                d8_bat=args.d8,
                jadx_jar=args.jadx_jar,
            )
            print(f"offline_iap: {iap_info['summary']}")
        effective_min_zoom = args.min_zoom
        if effective_min_zoom is None and args.offline_iap:
            effective_min_zoom = 0.14
        repack(
            args.input_apk,
            args.output_apk,
            args.endpoint,
            report,
            offline_static=args.offline_static,
            native_library=args.native_library,
            classes2_dex=patched_classes2,
            min_zoom=effective_min_zoom,
            min_zoom_ratio=args.min_zoom_ratio,
        )
    finally:
        if tmp_dex_dir is not None and tmp_dex_dir.exists():
            shutil.rmtree(tmp_dex_dir, ignore_errors=True)
    print(f"repacked: {args.output_apk}")
    print(f"report: {report}")


if __name__ == "__main__":
    main()
