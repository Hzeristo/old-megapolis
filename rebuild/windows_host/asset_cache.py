"""Versioned, optional, per-client cache. Never contains databases or game commands."""

from contextlib import contextmanager
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import sys

STATIC_REVISION = int((Path(__file__).resolve().parents[1] / "local_service/content/static_revision.txt").read_text())


def namespace(info):
    # A changed APK, texture table, locale, earth layout or serving revision
    # needs its own cache. SQ also checks per-resource revisions in each entry.
    parts = (2, STATIC_REVISION, info["apk_sha256"], info.get("static_sha256", {}))
    return sha256(json.dumps(parts, sort_keys=True).encode("utf8")).hexdigest()


def checksum(path):
    with path.open("rb") as f:
        return file_digest(f, "sha256").hexdigest()


@contextmanager
def mounted(folder: Path, info, enabled):
    if not enabled:
        yield
        return
    store = folder.parent / "texture-store" / namespace(info)
    pack = store / "cache.pack"
    manifest = store / "sha256"
    source = folder / "textures.in"
    output = folder / "textures.out"
    status = info["texture_cache"] = {"restored": False}
    linked = False
    try:
        store.mkdir(parents=True, exist_ok=True)
        if pack.is_file() and manifest.is_file():
            # Pin a single immutable generation, even across concurrent launches.
            os.link(pack, source)
            linked = True
            if (
                source.stat().st_size < (1570 << 20)
                and checksum(source) == manifest.read_text("ascii").strip()
            ):
                status["restored"] = True
                status["bytes"] = source.stat().st_size
            else:
                source.unlink()
                linked = False
                status["invalidated"] = True
    except (OSError, UnicodeError) as e:
        if linked:
            source.unlink()
            linked = False
        print("Texture cache skipped:", e, file=sys.stderr)
    try:
        yield
    finally:
        if linked:
            source.unlink()
    if not output.is_file():
        return
    try:
        size = output.stat().st_size
        version = checksum(output)
        if not (manifest.is_file() and manifest.read_text("ascii").strip() == version and status["restored"]):
            tmp = folder / "cache.hash"
            tmp.write_text(version, "ascii")
            output.replace(pack)
            tmp.replace(manifest)
        else:
            output.unlink()
        status["bytes"] = size
    except (OSError, UnicodeError) as e:
        print("Texture cache write skipped:", e, file=sys.stderr)
