from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Callable
from xml.etree import ElementTree as ET


PROFILE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
NPC_IDS = ("npc_01", "npc_02", "npc_03")
DEFAULT_COINS = 41300
DEFAULT_GOLD = 3
DEFAULT_LEVEL = 1
DEFAULT_EXP = 6
DEFAULT_NEXT_LEVEL_EXP = 50
DEFAULT_POPULATION = 1115
DEFAULT_MAX_POPULATION = 2125
DEFAULT_NEXT_OBJECT_ID = 8645200

# Built-in 4.07 starter catalog fallback (used when no extracted 49k-item JSON
# catalog is supplied, e.g. in fast unit tests).
BUILTIN_LEGACY_CATALOG: dict[str, dict[str, Any]] = {
    "log_hut": {
        "superclass": "house_base",
        "type_id": 10101,
        "level": 1,
        "cost_buy_game": 2000,
        "cost_sell_game": 400,
        "time_build_length": 60000,
        "exp": 1,
        "stage_length": 300000,
        "population_increase": 10,
        "build_exp": 8,
        "water_consume": 1,
        "power_consume": 3,
    },
    "bungalow_new": {
        "superclass": "house_base",
        "type_id": 10150,
        "level": 3,
        "cost_buy_game": 3000,
        "cost_sell_game": 600,
        "time_build_length": 180000,
        "exp": 2,
        "stage_length": 900000,
        "population_increase": 5,
        "build_exp": 12,
        "water_consume": 1,
        "power_consume": 3,
    },
    "burger_joint": {
        "superclass": "leisure_base",
        "type_id": 10303,
        "level": 2,
        "cost_buy_game": 4000,
        "cost_sell_game": 800,
        "time_build_length": 60000,
        "exp": 1,
        "extra_coins": 5,
        "abandoned_length": 300000,
        "max_population_increase": 250,
        "build_exp": 16,
        "water_consume": 2,
        "power_consume": 7,
    },
    "water_tower_was": {
        "superclass": "water_system_base",
        "type_id": 11001,
        "level": 1,
        "cost_buy_game": 10000,
        "cost_sell_game": 2000,
        "time_build_length": 600000,
        "water_produce": 20,
        "max_population_increase": 550,
        "build_exp": 40,
    },
    "wind_power": {
        "superclass": "power_base",
        "type_id": 10701,
        "level": 1,
        "cost_buy_game": 10000,
        "cost_sell_game": 2000,
        "time_build_length": 600000,
        "power_produce": 30,
        "build_exp": 40,
    },
    "road": {
        "superclass": "road_object_base",
        "type_id": 10001,
        "level": 1,
    },
    "free_road": {
        "superclass": "road_object_base",
    },
    "tree_oak": {
        "superclass": "terrain_base",
        "cost_buy_game": 1200,
        "cost_sell_game": 240,
        "max_population_increase": 125,
        "build_exp": 4,
    },
    "tree_poplar": {
        "superclass": "terrain_base",
        "cost_buy_game": 1000,
        "cost_sell_game": 200,
        "max_population_increase": 100,
        "build_exp": 4,
    },
    "machine_shop_new": {
        "superclass": "city_factory_base",
        "type_id": 15236,
        "level": 1,
        "cost_buy_game": 10000,
        "cost_sell_game": 2000,
        "time_build_length": 600000,
        "exp": 2,
        "extra_coins": -20,
        "build_exp": 40,
    },
    "blamco_inc_new": {
        "superclass": "city_factory_base",
        "type_id": 15239,
        "level": 2,
        "cost_buy_game": 15000,
        "cost_sell_game": 3000,
        "time_build_length": 600000,
        "exp": 2,
        "extra_coins": -20,
        "build_exp": 45,
    },
}


class ServiceError(Exception):
    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _parse_bool_flag(value: Any) -> int:
    if isinstance(value, bool):
        return 1 if value else 0
    s = str(value or "").strip().lower()
    return 1 if s in {"1", "true", "yes"} else 0


class LocalAuthority:
    """Authoritative local game state with SQLite persistence & lazy wall-clock settlement."""

    def __init__(
        self,
        db_path: str | Path,
        profiles_root: str | Path | None = None,
        catalog_path: str | Path | None = None,
        clock_source: Callable[[], int] | None = None,
        default_city_template: bytes | None = None,
        legacy_catalog_path: str | Path | None = None,
    ):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.profiles_root = Path(profiles_root or self.db_path.parent / "profiles")
        self.profiles_root.mkdir(parents=True, exist_ok=True)
        self.catalog = self._load_catalog(catalog_path)
        self.legacy_catalog = self._load_legacy_catalog(legacy_catalog_path)
        self.default_city_template = default_city_template
        self.clock_source = clock_source or (lambda: int(time.time()))
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._init_db()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _load_catalog(self, catalog_path: str | Path | None) -> dict[str, Any]:
        if catalog_path is None:
            catalog_path = Path(__file__).resolve().parents[2] / "content" / "catalog.json"
        path = Path(catalog_path)
        if not path.exists():
            return {"objects": {}}
        return json.loads(path.read_text(encoding="utf-8"))

    def _load_legacy_catalog(self, legacy_catalog_path: str | Path | None) -> dict[str, dict[str, Any]]:
        merged = {k: dict(v) for k, v in BUILTIN_LEGACY_CATALOG.items()}
        if legacy_catalog_path is not None:
            path = Path(legacy_catalog_path)
            if path.is_file():
                data = json.loads(path.read_text(encoding="utf-8"))
                objs = data.get("objects", data) if isinstance(data, dict) else {}
                if isinstance(objs, dict):
                    merged.update(objs)
        return merged

    def _legacy_item_info(self, type_name: str) -> dict[str, Any]:
        info = self.legacy_catalog.get(type_name)
        if info is not None:
            return info
        return {}

    def _init_db(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS profiles (
                profile_id TEXT PRIMARY KEY,
                display_name TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                logical_time INTEGER NOT NULL,
                state_version INTEGER NOT NULL,
                coins INTEGER NOT NULL,
                gold INTEGER NOT NULL,
                level INTEGER NOT NULL DEFAULT 1,
                exp INTEGER NOT NULL DEFAULT 6,
                current_level_exp INTEGER NOT NULL DEFAULT 0,
                next_level_exp INTEGER NOT NULL DEFAULT 50,
                population INTEGER NOT NULL DEFAULT 1115,
                max_population INTEGER NOT NULL DEFAULT 2125,
                tax INTEGER NOT NULL DEFAULT 0,
                respect INTEGER NOT NULL DEFAULT 0,
                respect_level INTEGER NOT NULL DEFAULT 1,
                settings_json TEXT NOT NULL DEFAULT '{}',
                next_object_id INTEGER NOT NULL DEFAULT 8645200,
                last_cmd_id INTEGER NOT NULL DEFAULT 0,
                session_epoch INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS objects (
                profile_id TEXT NOT NULL,
                object_id TEXT NOT NULL,
                type_name TEXT NOT NULL,
                x INTEGER NOT NULL,
                y INTEGER NOT NULL,
                level INTEGER NOT NULL,
                object_state TEXT NOT NULL,
                process_started_at INTEGER,
                process_duration INTEGER,
                process_item TEXT,
                process_amount INTEGER,
                rotation INTEGER NOT NULL DEFAULT 0,
                output_fill INTEGER,
                input_fill INTEGER,
                process_end_ms INTEGER NOT NULL DEFAULT 0,
                contract_id TEXT,
                extra_attrs_json TEXT NOT NULL DEFAULT '{}',
                PRIMARY KEY(profile_id, object_id),
                FOREIGN KEY(profile_id) REFERENCES profiles(profile_id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS inventory (
                profile_id TEXT NOT NULL,
                item_type TEXT NOT NULL,
                quantity INTEGER NOT NULL,
                PRIMARY KEY(profile_id, item_type),
                FOREIGN KEY(profile_id) REFERENCES profiles(profile_id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS npc_relations (
                profile_id TEXT NOT NULL,
                npc_id TEXT NOT NULL,
                visits INTEGER NOT NULL,
                gifts_sent INTEGER NOT NULL,
                last_interaction_at INTEGER,
                PRIMARY KEY(profile_id, npc_id),
                FOREIGN KEY(profile_id) REFERENCES profiles(profile_id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS command_log (
                profile_id TEXT NOT NULL,
                command_id TEXT NOT NULL,
                response_json TEXT NOT NULL,
                PRIMARY KEY(profile_id, command_id),
                FOREIGN KEY(profile_id) REFERENCES profiles(profile_id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS quests (
                profile_id TEXT NOT NULL,
                quest_id TEXT NOT NULL,
                status TEXT NOT NULL,
                counters_json TEXT NOT NULL DEFAULT '{}',
                updated_at INTEGER NOT NULL,
                PRIMARY KEY(profile_id, quest_id),
                FOREIGN KEY(profile_id) REFERENCES profiles(profile_id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS legacy_cmd_log (
                profile_id TEXT NOT NULL,
                session_epoch INTEGER NOT NULL DEFAULT 1,
                cmd_id INTEGER NOT NULL,
                command TEXT NOT NULL,
                uxtime INTEGER NOT NULL,
                applied_at INTEGER NOT NULL,
                result_json TEXT NOT NULL,
                PRIMARY KEY(profile_id, session_epoch, cmd_id),
                FOREIGN KEY(profile_id) REFERENCES profiles(profile_id) ON DELETE CASCADE
            );
            """
        )
        self._migrate_schema()
        self._conn.commit()

    def _migrate_schema(self) -> None:
        profile_cols = {
            row["name"] for row in self._conn.execute("PRAGMA table_info(profiles)").fetchall()
        }
        profile_additions = [
            ("level", "INTEGER NOT NULL DEFAULT 1"),
            ("exp", "INTEGER NOT NULL DEFAULT 6"),
            ("current_level_exp", "INTEGER NOT NULL DEFAULT 0"),
            ("next_level_exp", "INTEGER NOT NULL DEFAULT 50"),
            ("population", "INTEGER NOT NULL DEFAULT 1115"),
            ("max_population", "INTEGER NOT NULL DEFAULT 2125"),
            ("tax", "INTEGER NOT NULL DEFAULT 0"),
            ("respect", "INTEGER NOT NULL DEFAULT 0"),
            ("respect_level", "INTEGER NOT NULL DEFAULT 1"),
            ("settings_json", "TEXT NOT NULL DEFAULT '{}'"),
            ("next_object_id", f"INTEGER NOT NULL DEFAULT {DEFAULT_NEXT_OBJECT_ID}"),
            ("last_cmd_id", "INTEGER NOT NULL DEFAULT 0"),
            ("session_epoch", "INTEGER NOT NULL DEFAULT 1"),
        ]
        for col, spec in profile_additions:
            if col not in profile_cols:
                self._conn.execute(f"ALTER TABLE profiles ADD COLUMN {col} {spec}")

        legacy_cmd_cols = {
            row["name"] for row in self._conn.execute("PRAGMA table_info(legacy_cmd_log)").fetchall()
        }
        if legacy_cmd_cols and "session_epoch" not in legacy_cmd_cols:
            self._conn.executescript(
                """
                ALTER TABLE legacy_cmd_log RENAME TO legacy_cmd_log_v1;
                CREATE TABLE legacy_cmd_log (
                    profile_id TEXT NOT NULL,
                    session_epoch INTEGER NOT NULL DEFAULT 1,
                    cmd_id INTEGER NOT NULL,
                    command TEXT NOT NULL,
                    uxtime INTEGER NOT NULL,
                    applied_at INTEGER NOT NULL,
                    result_json TEXT NOT NULL,
                    PRIMARY KEY(profile_id, session_epoch, cmd_id),
                    FOREIGN KEY(profile_id) REFERENCES profiles(profile_id) ON DELETE CASCADE
                );
                INSERT INTO legacy_cmd_log(profile_id, session_epoch, cmd_id, command, uxtime, applied_at, result_json)
                SELECT profile_id, 1, cmd_id, command, uxtime, applied_at, result_json FROM legacy_cmd_log_v1;
                DROP TABLE legacy_cmd_log_v1;
                """
            )

        object_cols = {
            row["name"] for row in self._conn.execute("PRAGMA table_info(objects)").fetchall()
        }
        object_additions = [
            ("rotation", "INTEGER NOT NULL DEFAULT 0"),
            ("output_fill", "INTEGER"),
            ("input_fill", "INTEGER"),
            ("process_end_ms", "INTEGER NOT NULL DEFAULT 0"),
            ("contract_id", "TEXT"),
            ("extra_attrs_json", "TEXT NOT NULL DEFAULT '{}'"),
        ]
        for col, spec in object_additions:
            if col not in object_cols:
                self._conn.execute(f"ALTER TABLE objects ADD COLUMN {col} {spec}")

    def list_profiles(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT profile_id, display_name, created_at, logical_time, state_version "
                "FROM profiles ORDER BY created_at, profile_id"
            ).fetchall()
            return [dict(row) for row in rows]

    def get_city(self, profile_id: str) -> dict[str, Any]:
        with self._lock:
            self._require_profile_id(profile_id)
            self._conn.execute("BEGIN")
            try:
                self._sync_profile_clock(profile_id)
                city = self._city_payload(profile_id)
                self._conn.commit()
                return city
            except Exception:
                self._conn.rollback()
                raise

    def handle_command(self, envelope: dict[str, Any]) -> dict[str, Any]:
        command_id = envelope.get("command_id")
        profile_id = envelope.get("profile_id")
        command = envelope.get("command")
        params = envelope.get("params") or {}
        if not isinstance(command_id, str) or not command_id:
            return self._bare_error("invalid_command_id", "command_id is required")
        if not isinstance(profile_id, str) or not PROFILE_ID_RE.fullmatch(profile_id):
            return self._bare_error("invalid_profile_id", "profile_id is invalid")
        if not isinstance(command, str) or not command:
            return self._bare_error("invalid_command", "command is required")
        if not isinstance(params, dict):
            return self._bare_error("invalid_params", "params must be an object")

        with self._lock:
            existing = self._conn.execute(
                "SELECT response_json FROM command_log WHERE profile_id = ? AND command_id = ?",
                (profile_id, command_id),
            ).fetchone()
            if existing:
                return json.loads(existing["response_json"])

            try:
                self._conn.execute("BEGIN")
                self._sync_profile_clock(profile_id)
                result = self._dispatch(profile_id, command, params, command_id)
                profile = self._require_profile(profile_id)
                response = {
                    "command_id": command_id,
                    "ok": True,
                    "server_time": profile["logical_time"],
                    "state_version": profile["state_version"],
                    **result,
                }
                self._record_command(profile_id, command_id, response)
                self._conn.commit()
                return response
            except ServiceError as exc:
                self._conn.rollback()
                response = self._error_response(profile_id, command_id, exc)
                self._conn.execute("BEGIN")
                self._record_command(profile_id, command_id, response)
                self._conn.commit()
                return response
            except Exception:
                self._conn.rollback()
                exc = ServiceError("internal_error", "internal service error")
                response = self._error_response(profile_id, command_id, exc)
                self._conn.execute("BEGIN")
                self._record_command(profile_id, command_id, response)
                self._conn.commit()
                return response

    def begin_legacy_session(self, profile_id: str) -> int:
        """Advance per-launch session epoch when 4.07 reloads via /get_user_stat.

        4.07's `sqc_local_proxy_base` resets `cmd_id` back to 1 on every cold
        launch. Scoping `legacy_cmd_log` by `(profile_id, session_epoch, cmd_id)`
        keeps intra-session HTTP retries idempotent while allowing subsequent
        cold launches to commit their fresh `cmd_id=1..N` stream cleanly.
        """
        with self._lock:
            self._require_profile_id(profile_id)
            self._conn.execute("BEGIN")
            try:
                self._sync_profile_clock(profile_id)
                profile = self._require_profile(profile_id)
                new_epoch = int(profile["session_epoch"]) + 1
                self._conn.execute(
                    "UPDATE profiles SET session_epoch = ? WHERE profile_id = ?",
                    (new_epoch, profile_id),
                )
                self._conn.commit()
                return new_epoch
            except Exception:
                self._conn.rollback()
                raise

    def apply_legacy_batch(
        self, profile_id: str, commands: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Atomically execute a Megapolis 4.07 `POST /check_and_perform` batch."""
        with self._lock:
            self._require_profile_id(profile_id)
            self._conn.execute("BEGIN")
            try:
                self._sync_profile_clock(profile_id)
                profile = self._require_profile(profile_id)
                now_sec = int(profile["logical_time"])
                now_ms = now_sec * 1000
                session_epoch = int(profile["session_epoch"])

                ordered = sorted(
                    enumerate(commands),
                    key=lambda pair: (_safe_int(pair[1].get("cmd_id"), pair[0]), pair[0]),
                )

                applied: list[dict[str, Any]] = []
                skipped: list[int] = []
                needs_resync = False
                max_cmd_id = int(profile["last_cmd_id"])

                for seq, cmd in ordered:
                    cmd_name = str(cmd.get("command") or "").strip()
                    raw_cmd_id = cmd.get("cmd_id")
                    cmd_id = _safe_int(raw_cmd_id, -1)
                    uxtime = _safe_int(cmd.get("uxtime"), now_sec)

                    if cmd_id >= 0:
                        existing = self._conn.execute(
                            "SELECT result_json FROM legacy_cmd_log "
                            "WHERE profile_id = ? AND session_epoch = ? AND cmd_id = ?",
                            (profile_id, session_epoch, cmd_id),
                        ).fetchone()
                        if existing is not None:
                            skipped.append(cmd_id)
                            continue

                    # Clamp client uxtime near authoritative wall clock so skewed or
                    # buggy client clocks cannot jump ahead to bypass cooldowns.
                    cmd_now_ms = uxtime * 1000
                    if cmd_now_ms > now_ms + 5000:
                        cmd_now_ms = now_ms
                    elif cmd_now_ms < now_ms - 60000:
                        cmd_now_ms = now_ms

                    outcome = self._apply_single_legacy_command(
                        profile_id, cmd_name, cmd, now_sec, cmd_now_ms
                    )
                    if outcome.get("needs_resync"):
                        needs_resync = True
                    applied.append({"cmd_id": cmd_id, "command": cmd_name, **outcome})

                    if cmd_id >= 0:
                        self._conn.execute(
                            "INSERT OR IGNORE INTO legacy_cmd_log"
                            "(profile_id, session_epoch, cmd_id, command, uxtime, applied_at, result_json) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?)",
                            (
                                profile_id,
                                session_epoch,
                                cmd_id,
                                cmd_name,
                                uxtime,
                                now_sec,
                                json.dumps(outcome, ensure_ascii=False, sort_keys=True),
                            ),
                        )
                        if cmd_id > max_cmd_id:
                            max_cmd_id = cmd_id

                if applied:
                    self._conn.execute(
                        "UPDATE profiles SET last_cmd_id = ?, state_version = state_version + 1 "
                        "WHERE profile_id = ?",
                        (max_cmd_id, profile_id),
                    )

                city = self._city_payload(profile_id)
                self._conn.commit()
                return {
                    "ok": True,
                    "server_time": city["profile"]["logical_time"],
                    "applied": applied,
                    "skipped": skipped,
                    "needs_resync": needs_resync,
                    "city": city,
                }
            except Exception:
                self._conn.rollback()
                raise

    def _apply_single_legacy_command(
        self,
        profile_id: str,
        cmd_name: str,
        cmd: dict[str, Any],
        now_sec: int,
        cmd_now_ms: int,
    ) -> dict[str, Any]:
        if cmd_name == "pick":
            return self._legacy_pick(profile_id, cmd, cmd_now_ms)
        if cmd_name == "clean":
            return self._legacy_clean(profile_id, cmd, cmd_now_ms)
        if cmd_name in {"tick", "mass_tick"}:
            return self._legacy_mass_tick(profile_id, cmd, cmd_now_ms)
        if cmd_name == "create":
            return self._legacy_create(profile_id, cmd, cmd_now_ms)
        if cmd_name == "mass_create":
            return self._legacy_mass_create(profile_id, cmd, cmd_now_ms)
        if cmd_name == "move":
            return self._legacy_move(profile_id, cmd)
        if cmd_name == "sell":
            return self._legacy_sell(profile_id, cmd)
        if cmd_name == "put":
            return self._legacy_put(profile_id, cmd, cmd_now_ms)
        if cmd_name == "quest_list_accept":
            return self._legacy_quest_list_accept(profile_id, cmd, now_sec)
        if cmd_name == "quest_inc_counter":
            return self._legacy_quest_inc_counter(profile_id, cmd, now_sec)
        if cmd_name == "quest_complete":
            return self._legacy_quest_complete(profile_id, cmd, now_sec)
        if cmd_name == "save_settings":
            return self._legacy_save_settings(profile_id, cmd)
        return {"status": "acked_passthrough"}

    def _legacy_pick(self, profile_id: str, cmd: dict[str, Any], cmd_now_ms: int) -> dict[str, Any]:
        item_id = str(cmd.get("item_id") or "").strip()
        if not item_id:
            return {"status": "ignored_no_item_id"}
        row = self._conn.execute(
            "SELECT * FROM objects WHERE profile_id = ? AND object_id = ?",
            (profile_id, item_id),
        ).fetchone()
        if row is None:
            return {"status": "object_not_found", "item_id": item_id}

        # Lazily settle this object if its timer genuinely expired by cmd_now_ms.
        if row["process_end_ms"] and int(row["process_end_ms"]) <= cmd_now_ms:
            self._settle_single_object(profile_id, row)
            row = self._conn.execute(
                "SELECT * FROM objects WHERE profile_id = ? AND object_id = ?",
                (profile_id, item_id),
            ).fetchone()

        info = self._legacy_item_info(row["type_name"])
        superclass = info.get("superclass", "")
        state = str(row["object_state"])
        process_end_ms = int(row["process_end_ms"] or 0)

        if superclass == "house_base" or row["type_name"] in {"log_hut", "bungalow_new"}:
            output_fill = int(row["output_fill"] or 0)
            if state != "2" or output_fill <= 0 or process_end_ms > cmd_now_ms:
                return {
                    "status": "rejected_cooldown",
                    "item_id": item_id,
                    "state": state,
                    "remaining_ms": max(0, process_end_ms - cmd_now_ms),
                    "needs_resync": True,
                }
            stage_ms = max(1000, int(info.get("stage_length") or 300000))
            exp_gain = max(0, int(info.get("exp") or 1))
            profile = self._require_profile(profile_id)
            cur_pop = int(profile["population"])
            max_pop = int(profile["max_population"])
            new_pop = min(max_pop, cur_pop + output_fill) if max_pop > 0 else cur_pop + output_fill
            self._add_profile_rewards(profile_id, exp_delta=exp_gain, population_value=new_pop)
            self._conn.execute(
                "UPDATE objects SET object_state = '3', output_fill = 0, process_end_ms = ? "
                "WHERE profile_id = ? AND object_id = ?",
                (cmd_now_ms + stage_ms, profile_id, item_id),
            )
            return {
                "status": "picked",
                "item_id": item_id,
                "population_gain": new_pop - cur_pop,
                "exp_gain": exp_gain,
                "cooldown_ms": stage_ms,
            }

        # Factory / contract / generic pick
        if process_end_ms > cmd_now_ms:
            return {
                "status": "rejected_cooldown",
                "item_id": item_id,
                "remaining_ms": process_end_ms - cmd_now_ms,
                "needs_resync": True,
            }
        contract_info = self._legacy_item_info(str(row["contract_id"] or "")) if row["contract_id"] else {}
        coins_gain = max(0, int(contract_info.get("extra_coins") or info.get("extra_coins") or 0))
        exp_gain = max(0, int(contract_info.get("exp") or info.get("exp") or 1))
        self._add_profile_rewards(profile_id, coins_delta=coins_gain, exp_delta=exp_gain)
        self._conn.execute(
            "UPDATE objects SET object_state = '2', output_fill = 0, process_end_ms = 0, contract_id = NULL "
            "WHERE profile_id = ? AND object_id = ?",
            (profile_id, item_id),
        )
        return {"status": "picked_generic", "item_id": item_id, "coins_gain": coins_gain, "exp_gain": exp_gain}

    def _legacy_clean(self, profile_id: str, cmd: dict[str, Any], cmd_now_ms: int) -> dict[str, Any]:
        item_id = str(cmd.get("item_id") or "").strip()
        if not item_id:
            return {"status": "ignored_no_item_id"}
        row = self._conn.execute(
            "SELECT * FROM objects WHERE profile_id = ? AND object_id = ?",
            (profile_id, item_id),
        ).fetchone()
        if row is None:
            return {"status": "object_not_found", "item_id": item_id}

        if row["process_end_ms"] and int(row["process_end_ms"]) <= cmd_now_ms:
            self._settle_single_object(profile_id, row)
            row = self._conn.execute(
                "SELECT * FROM objects WHERE profile_id = ? AND object_id = ?",
                (profile_id, item_id),
            ).fetchone()

        info = self._legacy_item_info(row["type_name"])
        state = str(row["object_state"])
        process_end_ms = int(row["process_end_ms"] or 0)
        if state != "5" or process_end_ms > cmd_now_ms:
            return {
                "status": "rejected_cooldown",
                "item_id": item_id,
                "state": state,
                "remaining_ms": max(0, process_end_ms - cmd_now_ms),
                "needs_resync": True,
            }
        cooldown_ms = max(1000, int(info.get("abandoned_length") or 300000))
        coins_gain = max(0, int(info.get("extra_coins") or 5))
        exp_gain = max(0, int(info.get("exp") or 1))
        self._add_profile_rewards(profile_id, coins_delta=coins_gain, exp_delta=exp_gain)
        self._conn.execute(
            "UPDATE objects SET object_state = '4', process_end_ms = ? "
            "WHERE profile_id = ? AND object_id = ?",
            (cmd_now_ms + cooldown_ms, profile_id, item_id),
        )
        return {
            "status": "cleaned",
            "item_id": item_id,
            "coins_gain": coins_gain,
            "exp_gain": exp_gain,
            "cooldown_ms": cooldown_ms,
        }

    def _legacy_mass_tick(
        self, profile_id: str, cmd: dict[str, Any], cmd_now_ms: int
    ) -> dict[str, Any]:
        raw_ids = str(cmd.get("item_ids") or cmd.get("item_id") or "").strip()
        ids = [tok.strip() for tok in raw_ids.split(",") if tok.strip()]
        settled: list[str] = []
        not_ready: list[str] = []
        for item_id in ids:
            row = self._conn.execute(
                "SELECT * FROM objects WHERE profile_id = ? AND object_id = ?",
                (profile_id, item_id),
            ).fetchone()
            if row is None:
                continue
            process_end_ms = int(row["process_end_ms"] or 0)
            if 0 < process_end_ms <= cmd_now_ms:
                self._settle_single_object(profile_id, row)
                settled.append(item_id)
            elif process_end_ms > cmd_now_ms:
                not_ready.append(item_id)
        return {"status": "ticked", "settled": settled, "not_ready": not_ready}

    def _legacy_create(self, profile_id: str, cmd: dict[str, Any], cmd_now_ms: int) -> dict[str, Any]:
        type_name = str(cmd.get("klass") or cmd.get("type") or cmd.get("obj_type") or "").strip()
        if not type_name:
            return {"status": "ignored_no_type"}
        if "coords" in cmd and "," in str(cmd["coords"]):
            xs, ys = str(cmd["coords"]).split(",", 1)
            x, y = _safe_int(xs), _safe_int(ys)
        else:
            x, y = _safe_int(cmd.get("x")), _safe_int(cmd.get("y"))
        rotation = _parse_bool_flag(cmd.get("rotation"))
        requested_id = str(cmd.get("item_id") or cmd.get("new_id") or cmd.get("id") or "").strip()
        obj_id = self._insert_legacy_object(profile_id, type_name, x, y, rotation, cmd_now_ms, requested_id or None)
        return {"status": "created", "object_id": obj_id, "type_name": type_name, "x": x, "y": y}

    def _legacy_mass_create(
        self, profile_id: str, cmd: dict[str, Any], cmd_now_ms: int
    ) -> dict[str, Any]:
        klasses = [k.strip() for k in str(cmd.get("klasses") or "").split(",") if k.strip()]
        raw_coords = [c.strip() for c in str(cmd.get("coords") or "").split(";") if c.strip()]
        rotations = [r.strip() for r in str(cmd.get("rotations") or "").split(",")] if cmd.get("rotations") else []
        raw_ids = [i.strip() for i in str(cmd.get("ids") or cmd.get("item_ids") or "").split(",") if i.strip()]
        created: list[str] = []
        for idx, (klass, coord) in enumerate(zip(klasses, raw_coords)):
            if "," not in coord:
                continue
            xs, ys = coord.split(",", 1)
            x, y = _safe_int(xs), _safe_int(ys)
            rotation = _parse_bool_flag(rotations[idx]) if idx < len(rotations) else 0
            # Avoid duplicating exact same tile when client auto-creates free_road tiles.
            existing = self._conn.execute(
                "SELECT object_id FROM objects WHERE profile_id = ? AND type_name = ? AND x = ? AND y = ?",
                (profile_id, klass, x, y),
            ).fetchone()
            if existing is not None:
                continue
            req_id = raw_ids[idx] if idx < len(raw_ids) else None
            obj_id = self._insert_legacy_object(profile_id, klass, x, y, rotation, cmd_now_ms, req_id)
            created.append(obj_id)
        return {"status": "mass_created", "count": len(created)}

    def _insert_legacy_object(
        self,
        profile_id: str,
        type_name: str,
        x: int,
        y: int,
        rotation: int,
        cmd_now_ms: int,
        requested_id: str | None = None,
    ) -> str:
        info = self._legacy_item_info(type_name)
        profile = self._require_profile(profile_id)
        if requested_id:
            obj_id = requested_id
            if obj_id.isdigit():
                num_id = int(obj_id)
                if num_id >= int(profile["next_object_id"]):
                    self._conn.execute(
                        "UPDATE profiles SET next_object_id = ? WHERE profile_id = ?",
                        (num_id + 1, profile_id),
                    )
        else:
            next_id = int(profile["next_object_id"])
            obj_id = str(next_id)
            self._conn.execute(
                "UPDATE profiles SET next_object_id = ? WHERE profile_id = ?",
                (next_id + 1, profile_id),
            )

        cost_coins = max(0, int(info.get("cost_buy_game") or 0))
        cost_gold = max(0, int(info.get("cost_buy_real") or 0))
        if type_name == "free_road":
            cost_coins = 0
            cost_gold = 0
        deduct_coins = min(int(profile["coins"]), cost_coins)
        deduct_gold = min(int(profile["gold"]), cost_gold)
        if deduct_coins or deduct_gold:
            self._conn.execute(
                "UPDATE profiles SET coins = coins - ?, gold = gold - ? WHERE profile_id = ?",
                (deduct_coins, deduct_gold, profile_id),
            )

        superclass = info.get("superclass", "")
        build_ms = int(info.get("time_build_length") or 0)
        max_pop_inc = max(0, int(info.get("max_population_increase") or 0))
        pop_inc = max(0, int(info.get("population_increase") or 0))
        build_exp = max(0, int(info.get("build_exp") or 0)) if type_name != "free_road" else 0

        if build_ms > 0 and superclass not in {"road_object_base", "terrain_base"}:
            state = "1"
            process_end_ms = cmd_now_ms + build_ms
            output_fill = None
        elif superclass == "leisure_base":
            state = "5"
            process_end_ms = 0
            output_fill = max_pop_inc or 250
            if max_pop_inc:
                self._conn.execute(
                    "UPDATE profiles SET max_population = max_population + ? WHERE profile_id = ?",
                    (max_pop_inc, profile_id),
                )
        elif superclass == "house_base":
            state = "2"
            process_end_ms = 0
            output_fill = pop_inc or 10
        else:
            state = "2"
            process_end_ms = 0
            output_fill = max_pop_inc if max_pop_inc > 0 else None
            if max_pop_inc:
                self._conn.execute(
                    "UPDATE profiles SET max_population = max_population + ? WHERE profile_id = ?",
                    (max_pop_inc, profile_id),
                )

        if build_exp > 0:
            self._add_profile_rewards(profile_id, exp_delta=build_exp)

        self._conn.execute(
            "INSERT OR REPLACE INTO objects("
            "profile_id, object_id, type_name, x, y, level, object_state, "
            "rotation, output_fill, process_end_ms"
            ") VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?, ?)",
            (profile_id, obj_id, type_name, x, y, state, rotation, output_fill, process_end_ms),
        )
        return obj_id

    def _legacy_move(self, profile_id: str, cmd: dict[str, Any]) -> dict[str, Any]:
        item_id = str(cmd.get("item_id") or "").strip()
        if not item_id:
            return {"status": "ignored_no_item_id"}
        x = _safe_int(cmd.get("x"))
        y = _safe_int(cmd.get("y"))
        rotation = _parse_bool_flag(cmd.get("rotation")) if "rotation" in cmd else None
        if rotation is None:
            self._conn.execute(
                "UPDATE objects SET x = ?, y = ? WHERE profile_id = ? AND object_id = ?",
                (x, y, profile_id, item_id),
            )
        else:
            self._conn.execute(
                "UPDATE objects SET x = ?, y = ?, rotation = ? WHERE profile_id = ? AND object_id = ?",
                (x, y, rotation, profile_id, item_id),
            )
        return {"status": "moved", "item_id": item_id, "x": x, "y": y}

    def _legacy_sell(self, profile_id: str, cmd: dict[str, Any]) -> dict[str, Any]:
        item_id = str(cmd.get("item_id") or "").strip()
        if not item_id:
            return {"status": "ignored_no_item_id"}
        row = self._conn.execute(
            "SELECT * FROM objects WHERE profile_id = ? AND object_id = ?",
            (profile_id, item_id),
        ).fetchone()
        if row is None:
            return {"status": "object_not_found", "item_id": item_id}
        info = self._legacy_item_info(row["type_name"])
        refund = max(0, int(info.get("cost_sell_game") or 0))
        if refund:
            self._add_profile_rewards(profile_id, coins_delta=refund)
        self._conn.execute(
            "DELETE FROM objects WHERE profile_id = ? AND object_id = ?",
            (profile_id, item_id),
        )
        return {"status": "sold", "item_id": item_id, "refund_coins": refund}

    def _legacy_put(self, profile_id: str, cmd: dict[str, Any], cmd_now_ms: int) -> dict[str, Any]:
        item_id = str(cmd.get("item_id") or "").strip()
        contract_id = str(cmd.get("contract_id") or cmd.get("klass") or cmd.get("type") or "").strip()
        if not item_id:
            return {"status": "ignored_no_item_id"}
        cinfo = self._legacy_item_info(contract_id) if contract_id else {}
        duration_ms = max(1000, int(cinfo.get("stage_length") or cinfo.get("time_build_length") or 300000))
        cost_coins = max(0, int(cinfo.get("cost_buy_game") or 0))
        if cost_coins:
            profile = self._require_profile(profile_id)
            deduct = min(int(profile["coins"]), cost_coins)
            self._conn.execute(
                "UPDATE profiles SET coins = coins - ? WHERE profile_id = ?",
                (deduct, profile_id),
            )
        self._conn.execute(
            "UPDATE objects SET object_state = '3', contract_id = ?, process_end_ms = ? "
            "WHERE profile_id = ? AND object_id = ?",
            (contract_id or None, cmd_now_ms + duration_ms, profile_id, item_id),
        )
        return {"status": "contract_started", "item_id": item_id, "contract_id": contract_id, "duration_ms": duration_ms}

    def _legacy_quest_list_accept(
        self, profile_id: str, cmd: dict[str, Any], now_sec: int
    ) -> dict[str, Any]:
        ids = [q.strip() for q in str(cmd.get("ids") or "").split(",") if q.strip()]
        for qid in ids:
            self._conn.execute(
                "INSERT INTO quests(profile_id, quest_id, status, counters_json, updated_at) "
                "VALUES (?, ?, 'active', '{}', ?) "
                "ON CONFLICT(profile_id, quest_id) DO NOTHING",
                (profile_id, qid, now_sec),
            )
        return {"status": "quests_accepted", "count": len(ids)}

    def _legacy_quest_inc_counter(
        self, profile_id: str, cmd: dict[str, Any], now_sec: int
    ) -> dict[str, Any]:
        qid = str(cmd.get("quest_id") or "").strip()
        counter = str(cmd.get("counter") or "0").strip()
        delta = _safe_int(cmd.get("count"), 1)
        if not qid:
            return {"status": "ignored"}
        row = self._conn.execute(
            "SELECT counters_json FROM quests WHERE profile_id = ? AND quest_id = ?",
            (profile_id, qid),
        ).fetchone()
        counters = json.loads(row["counters_json"]) if row else {}
        counters[counter] = _safe_int(counters.get(counter), 0) + delta
        self._conn.execute(
            "INSERT INTO quests(profile_id, quest_id, status, counters_json, updated_at) "
            "VALUES (?, ?, 'active', ?, ?) "
            "ON CONFLICT(profile_id, quest_id) DO UPDATE SET counters_json = excluded.counters_json, "
            "updated_at = excluded.updated_at",
            (profile_id, qid, json.dumps(counters, sort_keys=True), now_sec),
        )
        return {"status": "quest_counter_updated", "quest_id": qid, "counter": counter, "value": counters[counter]}

    def _legacy_quest_complete(
        self, profile_id: str, cmd: dict[str, Any], now_sec: int
    ) -> dict[str, Any]:
        qid = str(cmd.get("quest_id") or "").strip()
        if not qid:
            return {"status": "ignored"}
        self._conn.execute(
            "INSERT INTO quests(profile_id, quest_id, status, counters_json, updated_at) "
            "VALUES (?, ?, 'completed', '{}', ?) "
            "ON CONFLICT(profile_id, quest_id) DO UPDATE SET status = 'completed', updated_at = excluded.updated_at",
            (profile_id, qid, now_sec),
        )
        return {"status": "quest_completed", "quest_id": qid}

    def _legacy_save_settings(self, profile_id: str, cmd: dict[str, Any]) -> dict[str, Any]:
        raw = str(cmd.get("settings") or "").strip()
        if not raw:
            return {"status": "settings_empty"}
        profile = self._require_profile(profile_id)
        try:
            current = json.loads(profile["settings_json"] or "{}")
            incoming = json.loads(raw)
            if isinstance(current, dict) and isinstance(incoming, dict):
                current.update(incoming)
                self._conn.execute(
                    "UPDATE profiles SET settings_json = ? WHERE profile_id = ?",
                    (json.dumps(current, ensure_ascii=False, sort_keys=True), profile_id),
                )
        except json.JSONDecodeError:
            pass
        return {"status": "settings_saved"}

    def _add_profile_rewards(
        self,
        profile_id: str,
        *,
        coins_delta: int = 0,
        gold_delta: int = 0,
        exp_delta: int = 0,
        population_value: int | None = None,
    ) -> None:
        profile = self._require_profile(profile_id)
        coins = max(0, int(profile["coins"]) + coins_delta)
        gold = max(0, int(profile["gold"]) + gold_delta)
        exp = max(0, int(profile["exp"]) + exp_delta)
        level = int(profile["level"])
        cur_lvl_exp = int(profile["current_level_exp"])
        next_lvl_exp = int(profile["next_level_exp"])
        while next_lvl_exp > 0 and exp >= next_lvl_exp:
            level += 1
            cur_lvl_exp = next_lvl_exp
            next_lvl_exp = cur_lvl_exp + max(50, level * 50)
        pop = int(profile["population"]) if population_value is None else population_value
        self._conn.execute(
            "UPDATE profiles SET coins = ?, gold = ?, exp = ?, level = ?, "
            "current_level_exp = ?, next_level_exp = ?, population = ? WHERE profile_id = ?",
            (coins, gold, exp, level, cur_lvl_exp, next_lvl_exp, pop, profile_id),
        )

    def _settle_timers(self, profile_id: str, now_ms: int) -> int:
        rows = self._conn.execute(
            "SELECT * FROM objects WHERE profile_id = ? AND process_end_ms > 0 AND process_end_ms <= ?",
            (profile_id, now_ms),
        ).fetchall()
        for row in rows:
            self._settle_single_object(profile_id, row)
        return len(rows)

    def _settle_single_object(self, profile_id: str, row: sqlite3.Row) -> None:
        info = self._legacy_item_info(row["type_name"])
        superclass = info.get("superclass", "")
        state = str(row["object_state"])
        object_id = row["object_id"]

        if state == "1":
            # Construction completed.
            max_pop_inc = max(0, int(info.get("max_population_increase") or 0))
            if max_pop_inc:
                self._conn.execute(
                    "UPDATE profiles SET max_population = max_population + ? WHERE profile_id = ?",
                    (max_pop_inc, profile_id),
                )
            if superclass == "leisure_base":
                self._conn.execute(
                    "UPDATE objects SET object_state = '5', output_fill = ?, process_end_ms = 0 "
                    "WHERE profile_id = ? AND object_id = ?",
                    (max_pop_inc or 250, profile_id, object_id),
                )
            elif superclass == "house_base" or row["type_name"] in {"log_hut", "bungalow_new"}:
                pop_inc = max(1, int(info.get("population_increase") or 10))
                self._conn.execute(
                    "UPDATE objects SET object_state = '2', output_fill = ?, process_end_ms = 0 "
                    "WHERE profile_id = ? AND object_id = ?",
                    (pop_inc, profile_id, object_id),
                )
            else:
                self._conn.execute(
                    "UPDATE objects SET object_state = '2', process_end_ms = 0 "
                    "WHERE profile_id = ? AND object_id = ?",
                    (profile_id, object_id),
                )
            return

        if (superclass == "house_base" or row["type_name"] in {"log_hut", "bungalow_new"}) and state == "3":
            pop_inc = max(1, int(info.get("population_increase") or 10))
            self._conn.execute(
                "UPDATE objects SET object_state = '2', output_fill = ?, process_end_ms = 0 "
                "WHERE profile_id = ? AND object_id = ?",
                (pop_inc, profile_id, object_id),
            )
            return

        if superclass == "leisure_base" and state in {"3", "4"}:
            out_fill = int(row["output_fill"] or info.get("max_population_increase") or 250)
            self._conn.execute(
                "UPDATE objects SET object_state = '5', output_fill = ?, process_end_ms = 0 "
                "WHERE profile_id = ? AND object_id = ?",
                (out_fill, profile_id, object_id),
            )
            return

        if superclass == "city_factory_base" and state == "3":
            self._conn.execute(
                "UPDATE objects SET object_state = '5', process_end_ms = 0 "
                "WHERE profile_id = ? AND object_id = ?",
                (profile_id, object_id),
            )
            return

        self._conn.execute(
            "UPDATE objects SET object_state = '2', process_end_ms = 0 "
            "WHERE profile_id = ? AND object_id = ?",
            (profile_id, object_id),
        )

    def _dispatch(
        self, profile_id: str, command: str, params: dict[str, Any], command_id: str
    ) -> dict[str, Any]:
        handlers = {
            "profile_load": self._profile_load,
            "city_load": self._city_load,
            "building_place": self._building_place,
            "building_upgrade": self._building_upgrade,
            "production_start": self._production_start,
            "production_collect": self._production_collect,
            "clock_advance": self._clock_advance,
            "npc_visit": self._npc_visit,
            "npc_gift_send": self._npc_gift_send,
            "save_snapshot": self._save_snapshot,
        }
        handler = handlers.get(command)
        if handler is None:
            raise ServiceError("unsupported_command", f"unsupported command: {command}")
        return handler(profile_id, params, command_id)

    def _profile_load(
        self, profile_id: str, params: dict[str, Any], _command_id: str
    ) -> dict[str, Any]:
        self._require_profile_id(profile_id)
        row = self._conn.execute(
            "SELECT profile_id FROM profiles WHERE profile_id = ?", (profile_id,)
        ).fetchone()
        if row is None:
            display_name = str(params.get("display_name") or profile_id)
            now = int(self.clock_source())
            self._conn.execute(
                "INSERT INTO profiles(profile_id, display_name, created_at, logical_time, "
                "state_version, coins, gold, level, exp, current_level_exp, next_level_exp, "
                "population, max_population, next_object_id) "
                "VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?, 0, ?, ?, ?, ?)",
                (
                    profile_id,
                    display_name,
                    now,
                    now,
                    DEFAULT_COINS,
                    DEFAULT_GOLD,
                    DEFAULT_LEVEL,
                    DEFAULT_EXP,
                    DEFAULT_NEXT_LEVEL_EXP,
                    DEFAULT_POPULATION,
                    DEFAULT_MAX_POPULATION,
                    DEFAULT_NEXT_OBJECT_ID,
                ),
            )
            self._seed_profile(profile_id, bool(params.get("seed_from_template")))
        elif params.get("display_name"):
            self._conn.execute(
                "UPDATE profiles SET display_name = ? WHERE profile_id = ?",
                (str(params["display_name"]), profile_id),
            )
        return {"city": self._city_payload(profile_id)}

    def _city_load(
        self, profile_id: str, _params: dict[str, Any], _command_id: str
    ) -> dict[str, Any]:
        return {"city": self._city_payload(profile_id)}

    def _building_place(
        self, profile_id: str, params: dict[str, Any], command_id: str
    ) -> dict[str, Any]:
        type_name = params.get("type_name")
        if not isinstance(type_name, str) or type_name not in self.catalog.get("objects", {}):
            raise ServiceError("unknown_object_type", "object type is not in local catalog")
        try:
            x = int(params["x"])
            y = int(params["y"])
        except (KeyError, TypeError, ValueError):
            raise ServiceError("invalid_position", "x and y are required integers")
        occupied = self._conn.execute(
            "SELECT object_id FROM objects WHERE profile_id = ? AND x = ? AND y = ?",
            (profile_id, x, y),
        ).fetchone()
        if occupied:
            raise ServiceError("position_occupied", "position is already occupied")
        definition = self.catalog["objects"][type_name]
        cost = definition.get("cost", {})
        profile = self._require_profile(profile_id)
        coins = int(cost.get("coins", 0))
        gold = int(cost.get("gold", 0))
        if profile["coins"] < coins:
            raise ServiceError("not_enough_coins", "not enough coins", {"required": coins})
        if profile["gold"] < gold:
            raise ServiceError("not_enough_gold", "not enough gold", {"required": gold})
        object_id = str(params.get("object_id") or f"obj-{command_id}")
        if self._conn.execute(
            "SELECT 1 FROM objects WHERE profile_id = ? AND object_id = ?",
            (profile_id, object_id),
        ).fetchone():
            raise ServiceError("object_id_exists", "object_id already exists")
        self._conn.execute(
            "UPDATE profiles SET coins = coins - ?, gold = gold - ? WHERE profile_id = ?",
            (coins, gold, profile_id),
        )
        self._conn.execute(
            "INSERT INTO objects(profile_id, object_id, type_name, x, y, level, object_state) "
            "VALUES (?, ?, ?, ?, ?, 1, 'placed')",
            (profile_id, object_id, type_name, x, y),
        )
        self._bump_version(profile_id)
        return {"object": self._object_payload(profile_id, object_id), "cost": {"coins": coins, "gold": gold}}

    def _building_upgrade(
        self, profile_id: str, params: dict[str, Any], _command_id: str
    ) -> dict[str, Any]:
        object_id = str(params.get("object_id") or "")
        row = self._object_row(profile_id, object_id)
        definition = self.catalog["objects"].get(row["type_name"], {})
        cost = definition.get("upgrade_cost", {"coins": 100})
        profile = self._require_profile(profile_id)
        coins = int(cost.get("coins", 0))
        if profile["coins"] < coins:
            raise ServiceError("not_enough_coins", "not enough coins", {"required": coins})
        self._conn.execute(
            "UPDATE profiles SET coins = coins - ? WHERE profile_id = ?", (coins, profile_id)
        )
        self._conn.execute(
            "UPDATE objects SET level = level + 1 WHERE profile_id = ? AND object_id = ?",
            (profile_id, object_id),
        )
        self._bump_version(profile_id)
        return {"object": self._object_payload(profile_id, object_id), "cost": {"coins": coins}}

    def _production_start(
        self, profile_id: str, params: dict[str, Any], _command_id: str
    ) -> dict[str, Any]:
        object_id = str(params.get("object_id") or "")
        row = self._object_row(profile_id, object_id)
        if row["process_started_at"] is not None:
            raise ServiceError("production_active", "production is already active")
        definition = self.catalog["objects"].get(row["type_name"], {})
        production = definition.get("production")
        if not production:
            raise ServiceError("not_producer", "object has no production definition")
        profile = self._require_profile(profile_id)
        self._conn.execute(
            "UPDATE objects SET process_started_at = ?, process_duration = ?, "
            "process_item = ?, process_amount = ?, object_state = 'processing' "
            "WHERE profile_id = ? AND object_id = ?",
            (
                profile["logical_time"],
                int(production["duration_seconds"]),
                str(production["item"]),
                int(production["amount"]),
                profile_id,
                object_id,
            ),
        )
        self._bump_version(profile_id)
        return {"object": self._object_payload(profile_id, object_id)}

    def _production_collect(
        self, profile_id: str, params: dict[str, Any], _command_id: str
    ) -> dict[str, Any]:
        object_id = str(params.get("object_id") or "")
        row = self._object_row(profile_id, object_id)
        started = row["process_started_at"]
        if started is None:
            raise ServiceError("production_idle", "production is not active")
        profile = self._require_profile(profile_id)
        ready_at = int(started) + int(row["process_duration"] or 0)
        if profile["logical_time"] < ready_at:
            raise ServiceError("production_not_ready", "production is not ready", {"ready_at": ready_at})
        item = str(row["process_item"])
        amount = int(row["process_amount"] or 0)
        self._conn.execute(
            "INSERT INTO inventory(profile_id, item_type, quantity) VALUES (?, ?, ?) "
            "ON CONFLICT(profile_id, item_type) DO UPDATE SET quantity = quantity + excluded.quantity",
            (profile_id, item, amount),
        )
        self._conn.execute(
            "UPDATE objects SET process_started_at = NULL, process_duration = NULL, "
            "process_item = NULL, process_amount = NULL, object_state = 'placed' "
            "WHERE profile_id = ? AND object_id = ?",
            (profile_id, object_id),
        )
        self._bump_version(profile_id)
        return {"object": self._object_payload(profile_id, object_id), "reward": {"item": item, "amount": amount}}

    def _clock_advance(
        self, profile_id: str, params: dict[str, Any], _command_id: str
    ) -> dict[str, Any]:
        try:
            seconds = int(params["seconds"])
        except (KeyError, TypeError, ValueError):
            raise ServiceError("invalid_seconds", "seconds is required")
        if seconds < 0 or seconds > 7 * 24 * 60 * 60:
            raise ServiceError("invalid_seconds", "seconds must be between 0 and seven days")
        profile = self._require_profile(profile_id)
        new_time = int(profile["logical_time"]) + seconds
        self._conn.execute(
            "UPDATE profiles SET logical_time = ? WHERE profile_id = ?",
            (new_time, profile_id),
        )
        self._settle_timers(profile_id, new_time * 1000)
        self._bump_version(profile_id)
        return {"advanced_seconds": seconds}

    def _npc_visit(
        self, profile_id: str, params: dict[str, Any], _command_id: str
    ) -> dict[str, Any]:
        npc_id = str(params.get("npc_id") or "")
        if npc_id not in NPC_IDS:
            raise ServiceError("unknown_npc", "npc is not in local catalog")
        profile = self._require_profile(profile_id)
        self._conn.execute(
            "UPDATE npc_relations SET visits = visits + 1, last_interaction_at = ? "
            "WHERE profile_id = ? AND npc_id = ?",
            (profile["logical_time"], profile_id, npc_id),
        )
        self._bump_version(profile_id)
        relation = self._conn.execute(
            "SELECT npc_id, visits, gifts_sent, last_interaction_at FROM npc_relations "
            "WHERE profile_id = ? AND npc_id = ?",
            (profile_id, npc_id),
        ).fetchone()
        return {"npc": dict(relation)}

    def _npc_gift_send(
        self, profile_id: str, params: dict[str, Any], _command_id: str
    ) -> dict[str, Any]:
        npc_id = str(params.get("npc_id") or "")
        if npc_id not in NPC_IDS:
            raise ServiceError("unknown_npc", "npc is not in local catalog")
        item_type = str(params.get("item_type") or "")
        quantity = int(params.get("quantity", 1))
        if quantity <= 0:
            raise ServiceError("invalid_quantity", "quantity must be positive")
        inventory = self._conn.execute(
            "SELECT quantity FROM inventory WHERE profile_id = ? AND item_type = ?",
            (profile_id, item_type),
        ).fetchone()
        if inventory is None or inventory["quantity"] < quantity:
            raise ServiceError("not_enough_items", "not enough items")
        profile = self._require_profile(profile_id)
        self._conn.execute(
            "UPDATE inventory SET quantity = quantity - ? WHERE profile_id = ? AND item_type = ?",
            (quantity, profile_id, item_type),
        )
        self._conn.execute(
            "UPDATE npc_relations SET gifts_sent = gifts_sent + ?, last_interaction_at = ? "
            "WHERE profile_id = ? AND npc_id = ?",
            (quantity, profile["logical_time"], profile_id, npc_id),
        )
        self._bump_version(profile_id)
        return {"npc_id": npc_id, "item_type": item_type, "quantity": quantity}

    def _save_snapshot(
        self, profile_id: str, _params: dict[str, Any], _command_id: str
    ) -> dict[str, Any]:
        profile = self._require_profile(profile_id)
        payload = self._city_payload(profile_id)
        path = self.profiles_root / profile_id / "saves" / (
            f"snapshot-v{profile['state_version']}-t{profile['logical_time']}.json"
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return {"snapshot_path": str(path), "city": payload}

    def _seed_profile(self, profile_id: str, force_template: bool = False) -> None:
        if self.default_city_template and (force_template or profile_id.startswith("apk_")):
            self._seed_profile_from_template(profile_id, self.default_city_template)
        else:
            seed_objects = (
                ("seed-log-hut", "log_hut", 46, 50),
                ("seed-bungalow", "bungalow_new", 47, 50),
            )
            for object_id, type_name, x, y in seed_objects:
                self._conn.execute(
                    "INSERT INTO objects(profile_id, object_id, type_name, x, y, level, object_state) "
                    "VALUES (?, ?, ?, ?, ?, 1, 'placed')",
                    (profile_id, object_id, type_name, x, y),
                )
        for npc_id in NPC_IDS:
            self._conn.execute(
                "INSERT INTO npc_relations(profile_id, npc_id, visits, gifts_sent) VALUES (?, ?, 0, 0)",
                (profile_id, npc_id),
            )

    def _seed_profile_from_template(self, profile_id: str, template_xml: bytes) -> None:
        root = ET.fromstring(template_xml.decode("utf-8"))
        profile = self._require_profile(profile_id)
        now_ms = int(profile["logical_time"]) * 1000
        self._conn.execute(
            "UPDATE profiles SET level = ?, exp = ?, current_level_exp = ?, next_level_exp = ?, "
            "gold = ?, coins = ?, population = ?, max_population = ?, tax = ?, "
            "respect = ?, respect_level = ? WHERE profile_id = ?",
            (
                _safe_int(root.attrib.get("level"), DEFAULT_LEVEL),
                _safe_int(root.attrib.get("exp"), DEFAULT_EXP),
                _safe_int(root.attrib.get("current_level_exp"), 0),
                _safe_int(root.attrib.get("next_level_exp"), DEFAULT_NEXT_LEVEL_EXP),
                _safe_int(root.attrib.get("gold"), DEFAULT_GOLD),
                _safe_int(root.attrib.get("coins"), DEFAULT_COINS),
                _safe_int(root.attrib.get("population"), DEFAULT_POPULATION),
                _safe_int(root.attrib.get("max_population"), DEFAULT_MAX_POPULATION),
                _safe_int(root.attrib.get("tax"), 0),
                _safe_int(root.attrib.get("respect"), 0),
                _safe_int(root.attrib.get("respect_level"), 1),
                profile_id,
            ),
        )
        field = root.find("field")
        max_id = DEFAULT_NEXT_OBJECT_ID - 1
        known_attrs = {"id", "x", "y", "state", "level", "rotation", "output_fill", "input_fill", "process_end", "contract_id"}
        if field is not None:
            for idx, elem in enumerate(field, start=8645139):
                obj_id = str(elem.attrib.get("id") or idx)
                if obj_id.isdigit():
                    max_id = max(max_id, int(obj_id))
                x = _safe_int(elem.attrib.get("x"), 0)
                y = _safe_int(elem.attrib.get("y"), 0)
                state = str(elem.attrib.get("state") or "2")
                level = _safe_int(elem.attrib.get("level"), 1)
                rotation = _parse_bool_flag(elem.attrib.get("rotation"))
                output_fill = _safe_int(elem.attrib["output_fill"]) if "output_fill" in elem.attrib else None
                input_fill = _safe_int(elem.attrib["input_fill"]) if "input_fill" in elem.attrib else None
                rem_ms = _safe_int(elem.attrib.get("process_end"), 0)
                process_end_ms = (now_ms + rem_ms) if rem_ms > 0 else 0
                contract_id = elem.attrib.get("contract_id")
                extra = {k: v for k, v in elem.attrib.items() if k not in known_attrs}
                self._conn.execute(
                    "INSERT OR REPLACE INTO objects("
                    "profile_id, object_id, type_name, x, y, level, object_state, "
                    "rotation, output_fill, input_fill, process_end_ms, contract_id, extra_attrs_json"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        profile_id,
                        obj_id,
                        elem.tag,
                        x,
                        y,
                        level,
                        state,
                        rotation,
                        output_fill,
                        input_fill,
                        process_end_ms,
                        contract_id,
                        json.dumps(extra, ensure_ascii=False, sort_keys=True),
                    ),
                )
        self._conn.execute(
            "UPDATE profiles SET next_object_id = ? WHERE profile_id = ?",
            (max_id + 1, profile_id),
        )

    def _city_payload(self, profile_id: str) -> dict[str, Any]:
        profile = self._require_profile(profile_id)
        now_ms = int(profile["logical_time"]) * 1000
        objects = [
            self._object_dict(row, now_ms=now_ms)
            for row in self._conn.execute(
                "SELECT * FROM objects WHERE profile_id = ? ORDER BY object_id", (profile_id,)
            ).fetchall()
        ]
        inventory = {
            row["item_type"]: row["quantity"]
            for row in self._conn.execute(
                "SELECT item_type, quantity FROM inventory WHERE profile_id = ? ORDER BY item_type",
                (profile_id,),
            ).fetchall()
        }
        relations = [
            dict(row)
            for row in self._conn.execute(
                "SELECT npc_id, visits, gifts_sent, last_interaction_at FROM npc_relations "
                "WHERE profile_id = ? ORDER BY npc_id",
                (profile_id,),
            ).fetchall()
        ]
        quests = [
            {
                "quest_id": row["quest_id"],
                "status": row["status"],
                "counters": json.loads(row["counters_json"] or "{}"),
                "updated_at": row["updated_at"],
            }
            for row in self._conn.execute(
                "SELECT quest_id, status, counters_json, updated_at FROM quests "
                "WHERE profile_id = ? ORDER BY quest_id",
                (profile_id,),
            ).fetchall()
        ]
        return {
            "profile": {
                "profile_id": profile["profile_id"],
                "display_name": profile["display_name"],
                "coins": profile["coins"],
                "gold": profile["gold"],
                "level": profile["level"],
                "exp": profile["exp"],
                "current_level_exp": profile["current_level_exp"],
                "next_level_exp": profile["next_level_exp"],
                "population": profile["population"],
                "max_population": profile["max_population"],
                "tax": profile["tax"],
                "respect": profile["respect"],
                "respect_level": profile["respect_level"],
                "settings": json.loads(profile["settings_json"] or "{}"),
                "last_cmd_id": profile["last_cmd_id"],
                "logical_time": profile["logical_time"],
                "state_version": profile["state_version"],
            },
            "objects": objects,
            "inventory": inventory,
            "npc_relations": relations,
            "quests": quests,
        }

    def _object_payload(self, profile_id: str, object_id: str) -> dict[str, Any]:
        profile = self._require_profile(profile_id)
        now_ms = int(profile["logical_time"]) * 1000
        return self._object_dict(
            self._conn.execute(
                "SELECT * FROM objects WHERE profile_id = ? AND object_id = ?",
                (profile_id, object_id),
            ).fetchone(),
            now_ms=now_ms,
        )

    @staticmethod
    def _object_dict(row: sqlite3.Row, now_ms: int = 0) -> dict[str, Any]:
        process_end_ms = int(row["process_end_ms"] or 0)
        remaining_ms = max(0, process_end_ms - now_ms) if process_end_ms > 0 else 0
        return {
            "object_id": row["object_id"],
            "type_name": row["type_name"],
            "x": row["x"],
            "y": row["y"],
            "level": row["level"],
            "state": row["object_state"],
            "rotation": bool(row["rotation"]),
            "output_fill": row["output_fill"],
            "input_fill": row["input_fill"],
            "process_end_ms": process_end_ms,
            "remaining_ms": remaining_ms,
            "contract_id": row["contract_id"],
            "extra_attrs": json.loads(row["extra_attrs_json"] or "{}"),
            "process_started_at": row["process_started_at"],
            "process_duration": row["process_duration"],
            "process_item": row["process_item"],
            "process_amount": row["process_amount"],
        }

    def _object_row(self, profile_id: str, object_id: str) -> sqlite3.Row:
        row = self._conn.execute(
            "SELECT * FROM objects WHERE profile_id = ? AND object_id = ?",
            (profile_id, object_id),
        ).fetchone()
        if row is None:
            raise ServiceError("object_not_found", "object does not exist")
        return row

    def _require_profile_id(self, profile_id: str) -> None:
        if not isinstance(profile_id, str) or not PROFILE_ID_RE.fullmatch(profile_id):
            raise ServiceError("invalid_profile_id", "profile_id is invalid")

    def _require_profile(self, profile_id: str) -> sqlite3.Row:
        self._require_profile_id(profile_id)
        row = self._conn.execute(
            "SELECT * FROM profiles WHERE profile_id = ?", (profile_id,)
        ).fetchone()
        if row is None:
            raise ServiceError("profile_not_found", "profile does not exist")
        return row

    def _bump_version(self, profile_id: str) -> None:
        self._conn.execute(
            "UPDATE profiles SET state_version = state_version + 1 WHERE profile_id = ?",
            (profile_id,),
        )

    def _sync_profile_clock(self, profile_id: str) -> None:
        row = self._conn.execute(
            "SELECT logical_time FROM profiles WHERE profile_id = ?", (profile_id,)
        ).fetchone()
        if row is None:
            return
        observed = int(self.clock_source())
        effective = max(observed, int(row["logical_time"]))
        if effective > int(row["logical_time"]):
            self._conn.execute(
                "UPDATE profiles SET logical_time = ? WHERE profile_id = ?",
                (effective, profile_id),
            )
        self._settle_timers(profile_id, effective * 1000)

    def _record_command(self, profile_id: str, command_id: str, response: dict[str, Any]) -> None:
        if self._conn.execute(
            "SELECT 1 FROM profiles WHERE profile_id = ?", (profile_id,)
        ).fetchone() is None:
            return
        self._conn.execute(
            "INSERT INTO command_log(profile_id, command_id, response_json) VALUES (?, ?, ?)",
            (profile_id, command_id, json.dumps(response, ensure_ascii=False, sort_keys=True)),
        )

    def _error_response(self, profile_id: str, command_id: str, exc: ServiceError) -> dict[str, Any]:
        profile = self._conn.execute(
            "SELECT logical_time, state_version FROM profiles WHERE profile_id = ?",
            (profile_id,),
        ).fetchone()
        return {
            "command_id": command_id,
            "ok": False,
            "server_time": profile["logical_time"] if profile else 0,
            "state_version": profile["state_version"] if profile else 0,
            "error": {"code": exc.code, "message": exc.message, "details": exc.details},
        }

    @staticmethod
    def _bare_error(code: str, message: str) -> dict[str, Any]:
        return {
            "command_id": "",
            "ok": False,
            "server_time": 0,
            "state_version": 0,
            "error": {"code": code, "message": message, "details": {}},
        }
