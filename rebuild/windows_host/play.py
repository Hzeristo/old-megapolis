"""Select a single existing save. Only the service may transact on that DB."""

from contextlib import closing
import argparse
import ctypes
import json
import os
from pathlib import Path
import re
import socket
import sqlite3
from tempfile import TemporaryDirectory

from elf407 import DATA, check, sha, load_json
from snapshot import LIVE, capture, generation

WORK = DATA / "scratch-winhost"


def rehearsal_root(name):
    check(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", name), "invalid rehearsal")
    folder = WORK / "rehearsals" / name
    check(folder.resolve() == WORK.resolve() / "rehearsals" / name, "redirected rehearsal folder")
    return folder


def new_rehearsal(name, snapshot):
    """Create once, never reset a previous rehearsal."""
    from snapshot import seed

    folder = rehearsal_root(name)
    folder.mkdir(parents=True, exist_ok=False)
    device = seed(folder, snapshot)
    (folder / "identity").write_text(sha(("apk_" + device).encode()), "ascii")
    return folder


def target(session, mode):
    if mode == "preview":
        return session / "session.db"
    if mode == "play":
        return LIVE
    check(mode.startswith("trial-"), "unknown save mode")
    return rehearsal_root(mode[6:]) / "session.db"


def _exclusive_probe(db):
    """Fail closed on an uncoordinated Windows SQLite user (e.g. a previous launcher)."""
    if os.name != "nt":
        return
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = ctypes.c_void_p
    kernel.CreateFileW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_ulong,
        ctypes.c_ulong,
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.c_ulong,
        ctypes.c_void_p,
    ]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel.CreateFileW(str(db), 0x80000000, 0, None, 3, 0, None)
    if handle == ctypes.c_void_p(-1).value:
        raise RuntimeError("Save in use or unavailable. Close the other game or database editor first.")
    kernel.CloseHandle(handle)


def last_player(log):
    # The emulator records the account actually used for get_user_stat. Ignore NPC
    # visits and device-install IDs that need not identify the current player.
    if log.is_file():
        with log.open("rb") as f:
            n = f.seek(0, 2)
            while n:
                start = max(n - 2 * 1024 * 1024, 0)
                f.seek(start)
                data = f.read(n - start)
                lines = data.splitlines()
                if start:
                    if len(lines) < 2:
                        break
                    n = start + len(lines[0]) + 1
                    lines = lines[1:]
                else:
                    n = 0
                for raw in reversed(lines):
                    if b"/get_user_stat" not in raw:
                        continue
                    try:
                        record = json.loads(raw)
                    except ValueError:
                        continue
                    if not record.get("path", "").endswith("/get_user_stat"):
                        continue
                    pid = record.get("query", {}).get("user_id", "")
                    if isinstance(pid, str) and re.fullmatch(r"apk_[A-Za-z0-9_-]+", pid):
                        return pid
    return None


def _validate_snapshot(copy, identity, prior):
    from megapolis_local_service.repository import CityRepository

    with closing(sqlite3.connect(copy.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        # Compare with a new throwaway schema, never run DDL on a player's city.
        with TemporaryDirectory(dir=copy.parent) as tmp:
            with closing(CityRepository(Path(tmp) / "empty.db")) as fresh:
                with fresh.transaction() as expected:
                    for (table,) in expected.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                    ):
                        cols = {r[1] for r in expected.execute(f'PRAGMA table_info("{table}")')}
                        actual = {r[1] for r in db.execute(f'PRAGMA table_info("{table}")')}
                        check(cols <= actual, f"Save schema missing {table} fields. No automatic migration.")
        candidates = [
            pid
            for pid, in db.execute(
                """SELECT p.profile_id FROM profiles p WHERE EXISTS (
            SELECT 1 FROM objects o WHERE p.profile_id=o.profile_id AND o.room_id=0)"""
            )
            if re.fullmatch(r"apk_[A-Za-z0-9_-]+", pid)
        ]
        if identity.is_file():
            bound = identity.read_text("ascii").strip()
            candidates = [pid for pid in candidates if sha(pid.encode()) == bound]
        if prior:
            candidates = [pid for pid in candidates if pid == prior]
        check(len(candidates) == 1, "Cannot identify one existing player. No account was created or changed.")
        return candidates[0]


def prepare(session, mode, db):
    """Invoked by gateway.main under its cross-process lease, before SQLite opens."""
    expected = target(session, mode)
    check(mode != "preview" and db == expected.resolve() and db.is_file(), "expected an existing save")
    check(expected.resolve() == expected.parent.resolve() / expected.name, "redirected database")
    for suffix in ("", "-wal", "-shm", "-journal"):
        f = Path(str(expected) + suffix)
        if f.exists() or f.is_symlink():
            check(f.is_file() and not f.is_symlink() and f.stat().st_nlink == 1, "unsafe save path")
    if mode == "play":
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.4)
            check(
                sock.connect_ex(("127.0.0.1", 8765)) != 0,
                "The emulator gateway is running. Close it before playing.",
            )
        archive = DATA / "winhost-backups"
        previous = last_player(DATA / "gateway-requests.jsonl")
        identity = archive / "identity"
    else:
        check(not LIVE.exists() or not db.samefile(LIVE), "rehearsal cannot use live DB")
        archive = db.parent / "backups"
        previous = None
        identity = db.parent / "identity"
    _exclusive_probe(db)
    with db.open("rb") as f:
        check(f.read(20)[18:20] == b"\x02\x02", "expected an existing WAL database")
    label, _ = capture(db, archive)
    copy = (archive / label / "snapshot.db").resolve()
    manifest = load_json(copy.parent / "manifest.json")
    check(sha(copy.read_bytes()) == manifest["db_hash"], "backup digest mismatch")
    profile = _validate_snapshot(copy, identity, previous)
    check(generation(db) == manifest["source"], "save changed during preflight")
    if not identity.exists():
        with identity.open("x", encoding="ascii") as f:
            f.write(sha(profile.encode()))
    (session / "backup.json").write_text(
        json.dumps({"path": str(copy), "sha256": manifest["db_hash"]}), encoding="utf8"
    )
    return profile


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Create a reusable test DB in scratch from a verified snapshot."
    )
    parser.add_argument("name")
    parser.add_argument("--snapshot", default="auto")
    args = parser.parse_args()
    from snapshot import latest

    print(new_rehearsal(args.name, latest() if args.snapshot == "auto" else args.snapshot))
