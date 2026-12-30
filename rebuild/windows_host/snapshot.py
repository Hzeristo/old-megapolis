"""Copy a stable DB + WAL generation to scratch; only open private copies in SQLite."""

import hashlib
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import mkdtemp

from elf407 import DATA, check

SNAPSHOTS = DATA / "scratch-winhost" / "snapshots"
LIVE = DATA / "megapolis-live-verify.db"


def generation(source=None):
    source = source or LIVE
    result = {}
    for ext in ("", "-wal"):
        p = Path(str(source) + ext)
        if p.exists():
            with p.open("rb") as f:
                result[ext] = hashlib.file_digest(f, "sha256").hexdigest()
    return result


def create():
    return capture(LIVE, SNAPSHOTS)


def capture(source, archive):
    archive.mkdir(parents=True, exist_ok=True)
    original = generation(source)
    check("" in original, "missing local save")
    folder = Path(mkdtemp(prefix="isolated-", dir=archive))
    raw = folder / "copy.db"
    for ext, expected in original.items():
        content = Path(str(source) + ext).read_bytes()
        check(hashlib.sha256(content).hexdigest() == expected, "source changed during copy")
        with Path(str(raw) + ext).open("xb") as dest:
            dest.write(content)
    check(generation(source) == original, "database generation not stable")
    # Windows may update the wal-index even on read-only SQLite opens.
    # Let SQLite rebuild that index on the disposable copy, never on the source.
    dest = folder / "snapshot.db"
    with closing(sqlite3.connect(raw)) as shadow, closing(sqlite3.connect(dest)) as db:
        check(shadow.execute("pragma quick_check").fetchall() == [("ok",)], "shadow failed quick_check")
        shadow.backup(db)
        check(db.execute("pragma integrity_check").fetchall() == [("ok",)], "snapshot integrity")
        counts = db.execute(
            """SELECT p.profile_id,p.level,p.active_room_id,count(o.object_id),
            SUM(CASE WHEN o.room_id=0 THEN 1 ELSE 0 END) AS main
            FROM profiles p LEFT JOIN objects o ON o.profile_id=p.profile_id GROUP BY p.profile_id
            ORDER BY main DESC,p.state_version DESC,p.profile_id"""
        ).fetchall()
    check(counts and counts[0][-1] > 0, "no profile with a city")
    check(generation(source) == original, "player database changed during backup")
    meta = {
        "source": original,
        "db_hash": hashlib.sha256(dest.read_bytes()).hexdigest(),
        "profiles": [dict(level=r[1], room=r[2], objects=r[3], main=r[4]) for r in counts],
    }
    (folder / "manifest.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf8")
    # Only our scratch copy was ever opened for writing by SQLite.
    raw.unlink()
    return folder.name, meta["profiles"]


def seed(session, name):
    path = (SNAPSHOTS / name).resolve()
    check(path.parent == SNAPSHOTS.resolve() and path.name.startswith("isolated-"), "snapshot selection")
    source = path / "snapshot.db"
    expected = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
    b = source.read_bytes()
    check(hashlib.sha256(b).hexdigest() == expected["db_hash"], "snapshot hash")
    check(session.resolve().is_relative_to((DATA / "scratch-winhost").resolve()), "session path")
    with (session / "session.db").open("xb") as dst:
        dst.write(b)
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        row = db.execute(
            """select p.profile_id,count(*) from profiles p join objects o
            on o.profile_id=p.profile_id where o.room_id=0
            group by p.profile_id order by count(*) desc,p.state_version desc,p.profile_id limit 1"""
        ).fetchone()
    check(
        row and row[0].startswith("apk_") and row[1] == expected["profiles"][0]["main"], "no matching profile"
    )
    return row[0][4:]


def latest():
    hashes = generation()
    check("" in hashes, "player DB unavailable for snapshot")
    for meta in sorted(SNAPSHOTS.glob("isolated-*/manifest.json"), reverse=True):
        info = json.loads(meta.read_text(encoding="utf8"))
        if info["source"] == hashes and (meta.parent / "snapshot.db").exists():
            return meta.parent.name
    return create()[0]


if __name__ == "__main__":
    label, profiles = create()
    print(label, "profiles", len(profiles), profiles[:4])
