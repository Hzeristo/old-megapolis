"""Use only fresh SQLite files for the player launch contract."""

from contextlib import closing
from contextlib import redirect_stderr
from io import StringIO
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "local_service/src"))
import host
import play
import snapshot
from megapolis_local_service.domain import LocalAuthority, ServiceError
from megapolis_local_service.gateway import gateway_lease, GatewayHandler
from megapolis_local_service.repository import CityRepository


class ExistingSave(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data = Path(temp.name).resolve()
        self.live = self.data / "fixture.db"
        self.work = self.data / "scratch-winhost"
        self.game = self.work / "game"
        self.game.mkdir(parents=True)
        p = patch.multiple(play, DATA=self.data, WORK=self.work, LIVE=self.live)
        p.start()
        self.addCleanup(p.stop)
        probe = patch.object(play.socket, "socket")
        self.probe = probe.start().return_value.__enter__.return_value
        self.probe.connect_ex.return_value = 10061
        self.addCleanup(probe.stop)
        with closing(CityRepository(self.live)) as repo, repo.transaction():
            for key in ("apk_small", "apk_big"):
                repo.create_profile(key, key, 1000)
                repo.upsert_object(key, "13", type_name="log_hut", x=2, y=3)
            repo.upsert_object("apk_big", "14", type_name="log_hut", x=3, y=4)
        self.history = self.data / "gateway-requests.jsonl"
        self.history.write_text(
            json.dumps({"path": "/city_server_local/get_user_stat", "query": {"user_id": "apk_small"}})
            + "\n",
            encoding="utf8",
        )

    def test_original_account_not_largest_and_backup_precedes_first_transaction(self):
        before = snapshot.generation(self.live)
        with gateway_lease(self.live):
            player = play.prepare(self.game, "play", self.live)
            self.assertEqual(player, "apk_small")
            self.assertEqual(before, snapshot.generation(self.live))
            with (
                patch.object(CityRepository, "_init_db", side_effect=AssertionError("automatic DDL")),
                patch.object(
                    CityRepository,
                    "migrate_legacy_unsupported_objects",
                    side_effect=AssertionError("migration"),
                ),
                LocalAuthority(self.live, existing_profile=player, clock_source=lambda: 1001) as auth,
            ):
                with self.assertRaises(ServiceError):
                    auth.ensure_profile("apk_big")
                with self.assertRaises(ServiceError):
                    auth.ensure_profile("apk_unknown")
                auth.open_legacy_session(player, room_id=0)
                with auth.repo.transaction():
                    auth.repo.update_object(player, "13", x=9)
                with self.assertRaisesRegex(RuntimeError, "interrupted"):
                    with auth.repo.transaction():
                        auth.repo.update_object(player, "13", x=11)
                        raise RuntimeError("interrupted")
        backup = json.loads((self.game / "backup.json").read_text(encoding="utf8"))
        copy = Path(backup["path"])
        with closing(sqlite3.connect(copy.as_uri() + "?mode=ro&immutable=1", uri=True)) as conn:
            self.assertEqual(
                conn.execute(
                    "select x from objects where object_id='13' and profile_id='apk_small'"
                ).fetchone(),
                (2,),
            )
        with closing(CityRepository(self.live, existing_only=True)) as repo:
            self.assertEqual(repo.require_object(player, "13")["x"], 9)
            self.assertEqual(repo.require_object("apk_big", "13")["x"], 2)
            self.assertIsNone(repo.get_profile("apk_unknown"))
        self.history.write_text(self.history.read_text().replace("apk_small", "apk_big"))
        with self.assertRaisesRegex(ValueError, "Cannot identify"):
            play.prepare(self.game, "play", self.live)

    def test_fail_closed_on_ambiguous_identity_or_busy_gateway(self):
        self.history.unlink()
        before = snapshot.generation(self.live)
        with self.assertRaisesRegex(ValueError, "Cannot identify"):
            play.prepare(self.game, "play", self.live)
        self.probe.connect_ex.return_value = 0
        with self.assertRaisesRegex(ValueError, "gateway is running"):
            play.prepare(self.game, "play", self.live)
        self.assertEqual(before, snapshot.generation(self.live))

    def test_old_schema_is_rejected_without_modifying_save(self):
        with closing(sqlite3.connect(self.live)) as conn:
            conn.execute("DROP TABLE legacy_cmd_log")
            conn.commit()
        before = snapshot.generation(self.live)
        with self.assertRaisesRegex(ValueError, "No automatic migration"):
            play.prepare(self.game, "play", self.live)
        self.assertEqual(before, snapshot.generation(self.live))

    def test_missing_database_and_rehearsal_alias_rejected(self):
        absent = self.data / "missing.db"
        with self.assertRaises(sqlite3.OperationalError):
            CityRepository(absent, existing_only=True)
        self.assertFalse(absent.exists())
        self.assertRaises(ValueError, play.rehearsal_root, "../outside")
        folder = play.rehearsal_root("sample")
        folder.mkdir(parents=True)
        alias = folder / "session.db"
        os.link(self.live, alias)
        with self.assertRaisesRegex(ValueError, "unsafe save path"):
            play.prepare(self.game, "trial-sample", alias)

    def test_lease_excludes_same_db_but_not_another_database(self):
        if os.name != "nt":
            self.skipTest("Windows gateway mutex requires Windows")
        with gateway_lease(self.live), gateway_lease(self.data / "other.db"):
            with self.assertRaisesRegex(RuntimeError, "already open"):
                with gateway_lease(self.live):
                    self.fail("accepted concurrent owner")
        with gateway_lease(self.live):
            self.assertEqual(play.target(self.game, "play"), self.live)

    def test_profile_resolution_is_pinned(self):
        handler = object.__new__(GatewayHandler)
        handler.bound_profile = "apk_small"
        self.assertEqual(handler._resolve_profile_id({"social_id[UD]": "small"}), "apk_small")
        for fields in (
            {"user_id": "apk_big"},
            {"user_id": "small!"},
            {},
            {"profile_id": "wrong", "user_id": "apk_small"},
        ):
            self.assertRaises(ServiceError, handler._resolve_profile_id, fields)

    def test_player_cli_rejects_unattended_or_mixed_input(self):
        for extra in (
            ["--hidden-window"],
            ["--window", "--frames", "2"],
            ["--window", "--original"],
            ["--window", "--quests", "compare"],
            ["--window", "--city-totals", "compare"],
            ["--window", "--quest-counts", "compare"],
            ["--window", "--prerequisites", "compare"],
            ["--window", "--spatial-index", "compare"],
            ["--window", "--city-scans", "compare"],
            ["--window", "--strings", "compare"],
            ["--window", "--sprites", "compare"],
            ["--window", "--png", "compare"],
            ["--window", "--deflate", "compare"],
            ["--window", "--inline-atomics"],
            ["--window", "--fast-memory", "--inline-atomics", "--parallel"],
            ["--window", "--snapshot", "auto"],
            ["--window", "--rehearsal", "sample"],
        ):
            with (
                self.subTest(extra=extra),
                patch.object(sys, "argv", ["host", "--play", "--view", "river", *extra]),
                redirect_stderr(StringIO()),
            ):
                self.assertRaises(SystemExit, host.parse)
