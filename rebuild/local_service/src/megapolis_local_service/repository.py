from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator
from xml.etree import ElementTree as ET

from .models import (
    DEFAULT_COINS,
    DEFAULT_EXP,
    DEFAULT_GOLD,
    DEFAULT_LEVEL,
    DEFAULT_MAX_POPULATION,
    DEFAULT_NEXT_BARN_ID,
    DEFAULT_NEXT_OBJECT_ID,
    DEFAULT_NEXT_LEVEL_EXP,
    DEFAULT_POPULATION,
    NPC_IDS,
    PROFILE_ID_RE,
    ServiceError,
    parse_bool_flag,
    safe_int,
)


class CityRepository:
    """Single owner of SQLite persistence, schema migrations, and transactions.

    Provides a re-entrant `transaction()` context manager backed by an RLock:
    top-level entries issue `BEGIN`/`COMMIT`/`ROLLBACK`; nested entries use
    named `SAVEPOINT`s so composed operations never fail with nested-BEGIN errors.
    """

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._tx_depth = 0
        self._closed = False
        self._conn = sqlite3.connect(
            self.db_path,
            check_same_thread=False,
            isolation_level=None,  # Explicit transaction control via transaction()
        )
        try:
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA foreign_keys = ON")
            self._conn.execute("PRAGMA journal_mode = WAL")
            self._init_db()
        except Exception:
            self._conn.close()
            self._closed = True
            raise

    def close(self) -> None:
        with self._lock:
            if not self._closed:
                self._conn.close()
                self._closed = True

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            if self._closed:
                raise ServiceError("repository_closed", "database connection is closed")
            depth = self._tx_depth
            sp_name = f"sp_{depth}"
            if depth == 0:
                self._conn.execute("BEGIN")
            else:
                self._conn.execute(f"SAVEPOINT {sp_name}")
            self._tx_depth += 1
            try:
                yield self._conn
                self._tx_depth -= 1
                if depth == 0:
                    self._conn.execute("COMMIT")
                else:
                    self._conn.execute(f"RELEASE SAVEPOINT {sp_name}")
            except Exception:
                self._tx_depth -= 1
                if depth == 0:
                    if self._conn.in_transaction:
                        self._conn.execute("ROLLBACK")
                else:
                    self._conn.execute(f"ROLLBACK TO SAVEPOINT {sp_name}")
                    self._conn.execute(f"RELEASE SAVEPOINT {sp_name}")
                raise

    def _init_db(self) -> None:
        # `executescript()` implicitly commits any open transaction in sqlite3,
        # so run DDL creation first and run schema migrations inside a clean
        # transaction block immediately afterwards.
        with self._lock:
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
                    next_barn_id INTEGER NOT NULL DEFAULT 9000001,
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
                    input_fill TEXT,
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
                    barn_id INTEGER,
                    updated_at INTEGER NOT NULL DEFAULT 0,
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

    def _migrate_schema(self) -> None:
        with self.transaction():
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
                ("next_barn_id", f"INTEGER NOT NULL DEFAULT {DEFAULT_NEXT_BARN_ID}"),
                ("last_cmd_id", "INTEGER NOT NULL DEFAULT 0"),
                ("session_epoch", "INTEGER NOT NULL DEFAULT 1"),
            ]
            for col, spec in profile_additions:
                if col not in profile_cols:
                    self._conn.execute(f"ALTER TABLE profiles ADD COLUMN {col} {spec}")

            object_cols = {
                row["name"] for row in self._conn.execute("PRAGMA table_info(objects)").fetchall()
            }
            object_additions = [
                ("rotation", "INTEGER NOT NULL DEFAULT 0"),
                ("output_fill", "INTEGER"),
                ("input_fill", "TEXT"),
                ("process_end_ms", "INTEGER NOT NULL DEFAULT 0"),
                ("contract_id", "TEXT"),
                ("extra_attrs_json", "TEXT NOT NULL DEFAULT '{}'"),
            ]
            for col, spec in object_additions:
                if col not in object_cols:
                    self._conn.execute(f"ALTER TABLE objects ADD COLUMN {col} {spec}")

            inv_cols = {
                row["name"] for row in self._conn.execute("PRAGMA table_info(inventory)").fetchall()
            }
            inv_additions = [
                ("barn_id", "INTEGER"),
                ("updated_at", "INTEGER NOT NULL DEFAULT 0"),
            ]
            for col, spec in inv_additions:
                if col not in inv_cols:
                    self._conn.execute(f"ALTER TABLE inventory ADD COLUMN {col} {spec}")

        legacy_cmd_cols = {
            row["name"] for row in self._conn.execute("PRAGMA table_info(legacy_cmd_log)").fetchall()
        }
        if legacy_cmd_cols and "session_epoch" not in legacy_cmd_cols:
            with self.transaction():
                self._conn.execute("ALTER TABLE legacy_cmd_log RENAME TO legacy_cmd_log_v1")
                self._conn.execute(
                    """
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
                    )
                    """
                )
                self._conn.execute(
                    "INSERT INTO legacy_cmd_log(profile_id, session_epoch, cmd_id, command, uxtime, applied_at, result_json) "
                    "SELECT profile_id, 1, cmd_id, command, uxtime, applied_at, result_json FROM legacy_cmd_log_v1"
                )
                self._conn.execute("DROP TABLE legacy_cmd_log_v1")

    # ------------------------------------------------------------------
    # Profiles
    # ------------------------------------------------------------------

    @staticmethod
    def require_profile_id(profile_id: str) -> None:
        if not isinstance(profile_id, str) or not PROFILE_ID_RE.fullmatch(profile_id):
            raise ServiceError("invalid_profile_id", "profile_id is invalid")

    def list_profiles(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT profile_id, display_name, created_at, logical_time, state_version "
                "FROM profiles ORDER BY created_at, profile_id"
            ).fetchall()
            return [dict(row) for row in rows]

    def get_profile(self, profile_id: str) -> sqlite3.Row | None:
        self.require_profile_id(profile_id)
        return self._conn.execute(
            "SELECT * FROM profiles WHERE profile_id = ?", (profile_id,)
        ).fetchone()

    def require_profile(self, profile_id: str) -> sqlite3.Row:
        row = self.get_profile(profile_id)
        if row is None:
            raise ServiceError("profile_not_found", "profile does not exist")
        return row

    def create_profile(self, profile_id: str, display_name: str, now_sec: int) -> None:
        self._conn.execute(
            "INSERT INTO profiles(profile_id, display_name, created_at, logical_time, "
            "state_version, coins, gold, level, exp, current_level_exp, next_level_exp, "
            "population, max_population, next_object_id, next_barn_id) "
            "VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?)",
            (
                profile_id,
                display_name,
                now_sec,
                now_sec,
                DEFAULT_COINS,
                DEFAULT_GOLD,
                DEFAULT_LEVEL,
                DEFAULT_EXP,
                DEFAULT_NEXT_LEVEL_EXP,
                DEFAULT_POPULATION,
                DEFAULT_MAX_POPULATION,
                DEFAULT_NEXT_OBJECT_ID,
                DEFAULT_NEXT_BARN_ID,
            ),
        )

    def update_display_name(self, profile_id: str, display_name: str) -> None:
        self._conn.execute(
            "UPDATE profiles SET display_name = ? WHERE profile_id = ?",
            (display_name, profile_id),
        )

    def set_logical_time(self, profile_id: str, logical_time: int) -> None:
        self._conn.execute(
            "UPDATE profiles SET logical_time = ? WHERE profile_id = ?",
            (logical_time, profile_id),
        )

    def bump_version(self, profile_id: str) -> None:
        self._conn.execute(
            "UPDATE profiles SET state_version = state_version + 1 WHERE profile_id = ?",
            (profile_id,),
        )

    def advance_session_epoch(self, profile_id: str) -> int:
        profile = self.require_profile(profile_id)
        new_epoch = int(profile["session_epoch"]) + 1
        self._conn.execute(
            "UPDATE profiles SET session_epoch = ? WHERE profile_id = ?",
            (new_epoch, profile_id),
        )
        return new_epoch

    def update_last_cmd_id_and_bump(self, profile_id: str, max_cmd_id: int) -> None:
        self._conn.execute(
            "UPDATE profiles SET last_cmd_id = ?, state_version = state_version + 1 "
            "WHERE profile_id = ?",
            (max_cmd_id, profile_id),
        )

    def allocate_object_id(self, profile_id: str, requested_id: str | None = None) -> str:
        profile = self.require_profile(profile_id)
        if requested_id:
            obj_id = str(requested_id).strip()
            if obj_id.isdigit():
                num_id = int(obj_id)
                if num_id >= int(profile["next_object_id"]):
                    self._conn.execute(
                        "UPDATE profiles SET next_object_id = ? WHERE profile_id = ?",
                        (num_id + 1, profile_id),
                    )
            return obj_id
        next_id = int(profile["next_object_id"])
        self._conn.execute(
            "UPDATE profiles SET next_object_id = ? WHERE profile_id = ?",
            (next_id + 1, profile_id),
        )
        return str(next_id)

    def allocate_barn_id(self, profile_id: str) -> int:
        profile = self.require_profile(profile_id)
        next_id = int(profile["next_barn_id"] or DEFAULT_NEXT_BARN_ID)
        self._conn.execute(
            "UPDATE profiles SET next_barn_id = ? WHERE profile_id = ?",
            (next_id + 1, profile_id),
        )
        return next_id

    def deduct_currency(
        self, profile_id: str, *, coins: int = 0, gold: int = 0, clamp: bool = True
    ) -> tuple[int, int]:
        profile = self.require_profile(profile_id)
        req_coins = max(0, int(coins))
        req_gold = max(0, int(gold))
        if clamp:
            spent_coins = min(int(profile["coins"]), req_coins)
            spent_gold = min(int(profile["gold"]), req_gold)
        else:
            if int(profile["coins"]) < req_coins:
                raise ServiceError("not_enough_coins", "not enough coins", {"required": req_coins})
            if int(profile["gold"]) < req_gold:
                raise ServiceError("not_enough_gold", "not enough gold", {"required": req_gold})
            spent_coins, spent_gold = req_coins, req_gold
        if spent_coins or spent_gold:
            self._conn.execute(
                "UPDATE profiles SET coins = coins - ?, gold = gold - ? WHERE profile_id = ?",
                (spent_coins, spent_gold, profile_id),
            )
        return spent_coins, spent_gold

    def add_profile_rewards(
        self,
        profile_id: str,
        *,
        coins_delta: int = 0,
        gold_delta: int = 0,
        exp_delta: int = 0,
        population_value: int | None = None,
        max_population_delta: int = 0,
    ) -> None:
        profile = self.require_profile(profile_id)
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
        max_pop = max(0, int(profile["max_population"]) + max_population_delta)
        self._conn.execute(
            "UPDATE profiles SET coins = ?, gold = ?, exp = ?, level = ?, "
            "current_level_exp = ?, next_level_exp = ?, population = ?, max_population = ? "
            "WHERE profile_id = ?",
            (coins, gold, exp, level, cur_lvl_exp, next_lvl_exp, pop, max_pop, profile_id),
        )

    def update_settings(self, profile_id: str, incoming: dict[str, Any]) -> None:
        profile = self.require_profile(profile_id)
        current = json.loads(profile["settings_json"] or "{}")
        if isinstance(current, dict):
            current.update(incoming)
            self._conn.execute(
                "UPDATE profiles SET settings_json = ? WHERE profile_id = ?",
                (json.dumps(current, ensure_ascii=False, sort_keys=True), profile_id),
            )

    # ------------------------------------------------------------------
    # Objects
    # ------------------------------------------------------------------

    def get_object(self, profile_id: str, object_id: str) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT * FROM objects WHERE profile_id = ? AND object_id = ?",
            (profile_id, object_id),
        ).fetchone()

    def require_object(self, profile_id: str, object_id: str) -> sqlite3.Row:
        row = self.get_object(profile_id, object_id)
        if row is None:
            raise ServiceError("object_not_found", "object does not exist")
        return row

    def find_object_at(
        self, profile_id: str, x: int, y: int, *, type_name: str | None = None
    ) -> sqlite3.Row | None:
        if type_name is None:
            return self._conn.execute(
                "SELECT * FROM objects WHERE profile_id = ? AND x = ? AND y = ?",
                (profile_id, x, y),
            ).fetchone()
        return self._conn.execute(
            "SELECT * FROM objects WHERE profile_id = ? AND type_name = ? AND x = ? AND y = ?",
            (profile_id, type_name, x, y),
        ).fetchone()

    def list_due_objects(self, profile_id: str, now_ms: int) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM objects WHERE profile_id = ? AND process_end_ms > 0 AND process_end_ms <= ?",
            (profile_id, now_ms),
        ).fetchall()

    def list_objects_newest_first(self, profile_id: str) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM objects WHERE profile_id = ? ORDER BY CAST(object_id AS INTEGER) DESC",
            (profile_id,),
        ).fetchall()

    def upsert_object(
        self,
        profile_id: str,
        object_id: str,
        *,
        type_name: str,
        x: int,
        y: int,
        level: int = 1,
        object_state: str = "2",
        rotation: int = 0,
        output_fill: int | None = None,
        input_fill: str | int | None = None,
        process_end_ms: int = 0,
        contract_id: str | None = None,
        extra_attrs: dict[str, Any] | None = None,
    ) -> None:
        extra_json = json.dumps(extra_attrs or {}, ensure_ascii=False, sort_keys=True)
        in_val = None if input_fill is None else str(input_fill)
        self._conn.execute(
            "INSERT OR REPLACE INTO objects("
            "profile_id, object_id, type_name, x, y, level, object_state, "
            "rotation, output_fill, input_fill, process_end_ms, contract_id, extra_attrs_json"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                profile_id,
                object_id,
                type_name,
                x,
                y,
                level,
                object_state,
                rotation,
                output_fill,
                in_val,
                process_end_ms,
                contract_id,
                extra_json,
            ),
        )

    def update_object(self, profile_id: str, object_id: str, **fields: Any) -> None:
        if not fields:
            return
        allowed = {
            "type_name",
            "x",
            "y",
            "level",
            "object_state",
            "rotation",
            "output_fill",
            "input_fill",
            "process_end_ms",
            "contract_id",
            "extra_attrs_json",
            "process_started_at",
            "process_duration",
            "process_item",
            "process_amount",
        }
        cols = []
        vals: list[Any] = []
        for k, v in fields.items():
            if k not in allowed:
                raise ValueError(f"Unsupported object column: {k}")
            cols.append(f"{k} = ?")
            vals.append(v)
        vals.extend([profile_id, object_id])
        self._conn.execute(
            f"UPDATE objects SET {', '.join(cols)} WHERE profile_id = ? AND object_id = ?",
            vals,
        )

    def delete_object(self, profile_id: str, object_id: str) -> None:
        self._conn.execute(
            "DELETE FROM objects WHERE profile_id = ? AND object_id = ?",
            (profile_id, object_id),
        )

    # ------------------------------------------------------------------
    # Barn / Inventory
    # ------------------------------------------------------------------

    def get_barn_item(self, profile_id: str, item_type: str) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT item_type, quantity, barn_id, updated_at FROM inventory "
            "WHERE profile_id = ? AND item_type = ?",
            (profile_id, item_type),
        ).fetchone()

    def get_barn_item_by_id(self, profile_id: str, barn_id: int) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT item_type, quantity, barn_id, updated_at FROM inventory "
            "WHERE profile_id = ? AND barn_id = ?",
            (profile_id, barn_id),
        ).fetchone()

    def add_barn_item(
        self, profile_id: str, item_type: str, delta: int, *, now_sec: int = 0
    ) -> int:
        if delta <= 0:
            row = self.get_barn_item(profile_id, item_type)
            return int(row["quantity"]) if row else 0
        existing = self.get_barn_item(profile_id, item_type)
        if existing is None:
            barn_id = self.allocate_barn_id(profile_id)
            self._conn.execute(
                "INSERT INTO inventory(profile_id, item_type, quantity, barn_id, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (profile_id, item_type, delta, barn_id, now_sec),
            )
            return delta
        new_qty = int(existing["quantity"]) + delta
        barn_id = existing["barn_id"] or self.allocate_barn_id(profile_id)
        self._conn.execute(
            "UPDATE inventory SET quantity = ?, barn_id = ?, updated_at = ? "
            "WHERE profile_id = ? AND item_type = ?",
            (new_qty, barn_id, now_sec or int(existing["updated_at"] or 0), profile_id, item_type),
        )
        return new_qty

    def consume_barn_item(
        self, profile_id: str, item_type: str, quantity: int, *, now_sec: int = 0
    ) -> bool:
        if quantity <= 0:
            return True
        existing = self.get_barn_item(profile_id, item_type)
        if existing is None or int(existing["quantity"]) < quantity:
            return False
        remaining = int(existing["quantity"]) - quantity
        if remaining <= 0:
            self._conn.execute(
                "DELETE FROM inventory WHERE profile_id = ? AND item_type = ?",
                (profile_id, item_type),
            )
        else:
            self._conn.execute(
                "UPDATE inventory SET quantity = ?, updated_at = ? "
                "WHERE profile_id = ? AND item_type = ?",
                (remaining, now_sec or int(existing["updated_at"] or 0), profile_id, item_type),
            )
        return True

    def list_barn_items(self, profile_id: str) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT item_type, quantity, barn_id, updated_at FROM inventory "
            "WHERE profile_id = ? AND quantity > 0 ORDER BY item_type",
            (profile_id,),
        ).fetchall()
        out: list[dict[str, Any]] = []
        for idx, row in enumerate(rows, start=DEFAULT_NEXT_BARN_ID):
            out.append(
                {
                    "type_name": row["item_type"],
                    "quantity": int(row["quantity"]),
                    "id": int(row["barn_id"] or idx),
                    "updated_at": int(row["updated_at"] or 0),
                }
            )
        return out

    # ------------------------------------------------------------------
    # Quests, NPCs & Command Logs
    # ------------------------------------------------------------------

    def accept_quest(self, profile_id: str, quest_id: str, now_sec: int) -> None:
        self._conn.execute(
            "INSERT INTO quests(profile_id, quest_id, status, counters_json, updated_at) "
            "VALUES (?, ?, 'active', '{}', ?) "
            "ON CONFLICT(profile_id, quest_id) DO NOTHING",
            (profile_id, quest_id, now_sec),
        )

    def increment_quest_counter(
        self, profile_id: str, quest_id: str, counter: str, delta: int, now_sec: int
    ) -> int:
        row = self._conn.execute(
            "SELECT counters_json FROM quests WHERE profile_id = ? AND quest_id = ?",
            (profile_id, quest_id),
        ).fetchone()
        counters = json.loads(row["counters_json"]) if row else {}
        counters[counter] = safe_int(counters.get(counter), 0) + delta
        self._conn.execute(
            "INSERT INTO quests(profile_id, quest_id, status, counters_json, updated_at) "
            "VALUES (?, ?, 'active', ?, ?) "
            "ON CONFLICT(profile_id, quest_id) DO UPDATE SET counters_json = excluded.counters_json, "
            "updated_at = excluded.updated_at",
            (profile_id, quest_id, json.dumps(counters, sort_keys=True), now_sec),
        )
        return counters[counter]

    def complete_quest(self, profile_id: str, quest_id: str, now_sec: int) -> None:
        self._conn.execute(
            "INSERT INTO quests(profile_id, quest_id, status, counters_json, updated_at) "
            "VALUES (?, ?, 'completed', '{}', ?) "
            "ON CONFLICT(profile_id, quest_id) DO UPDATE SET status = 'completed', updated_at = excluded.updated_at",
            (profile_id, quest_id, now_sec),
        )

    def has_legacy_cmd(self, profile_id: str, session_epoch: int, cmd_id: int) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM legacy_cmd_log WHERE profile_id = ? AND session_epoch = ? AND cmd_id = ?",
            (profile_id, session_epoch, cmd_id),
        ).fetchone()
        return row is not None

    def record_legacy_cmd(
        self,
        profile_id: str,
        session_epoch: int,
        cmd_id: int,
        command: str,
        uxtime: int,
        applied_at: int,
        outcome: dict[str, Any],
    ) -> None:
        self._conn.execute(
            "INSERT OR IGNORE INTO legacy_cmd_log"
            "(profile_id, session_epoch, cmd_id, command, uxtime, applied_at, result_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                profile_id,
                session_epoch,
                cmd_id,
                command,
                uxtime,
                applied_at,
                json.dumps(outcome, ensure_ascii=False, sort_keys=True),
            ),
        )

    def get_v1_cmd_response(self, profile_id: str, command_id: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT response_json FROM command_log WHERE profile_id = ? AND command_id = ?",
            (profile_id, command_id),
        ).fetchone()
        return json.loads(row["response_json"]) if row else None

    def record_v1_cmd_response(
        self, profile_id: str, command_id: str, response: dict[str, Any]
    ) -> None:
        if self.get_profile(profile_id) is None:
            return
        self._conn.execute(
            "INSERT INTO command_log(profile_id, command_id, response_json) VALUES (?, ?, ?)",
            (profile_id, command_id, json.dumps(response, ensure_ascii=False, sort_keys=True)),
        )

    def record_npc_visit(self, profile_id: str, npc_id: str, now_sec: int) -> dict[str, Any]:
        self._conn.execute(
            "UPDATE npc_relations SET visits = visits + 1, last_interaction_at = ? "
            "WHERE profile_id = ? AND npc_id = ?",
            (now_sec, profile_id, npc_id),
        )
        row = self._conn.execute(
            "SELECT npc_id, visits, gifts_sent, last_interaction_at FROM npc_relations "
            "WHERE profile_id = ? AND npc_id = ?",
            (profile_id, npc_id),
        ).fetchone()
        return dict(row)

    def record_npc_gift(self, profile_id: str, npc_id: str, quantity: int, now_sec: int) -> None:
        self._conn.execute(
            "UPDATE npc_relations SET gifts_sent = gifts_sent + ?, last_interaction_at = ? "
            "WHERE profile_id = ? AND npc_id = ?",
            (quantity, now_sec, profile_id, npc_id),
        )

    # ------------------------------------------------------------------
    # Seeding & Payload Projection
    # ------------------------------------------------------------------

    def seed_profile(
        self,
        profile_id: str,
        *,
        default_city_template: bytes | None = None,
        force_template: bool = False,
    ) -> None:
        if default_city_template and (force_template or profile_id.startswith("apk_")):
            self._seed_profile_from_template(profile_id, default_city_template)
        else:
            for object_id, type_name, x, y in (
                ("seed-log-hut", "log_hut", 46, 50),
                ("seed-bungalow", "bungalow_new", 47, 50),
            ):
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
        profile = self.require_profile(profile_id)
        now_ms = int(profile["logical_time"]) * 1000
        self._conn.execute(
            "UPDATE profiles SET level = ?, exp = ?, current_level_exp = ?, next_level_exp = ?, "
            "gold = ?, coins = ?, population = ?, max_population = ?, tax = ?, "
            "respect = ?, respect_level = ? WHERE profile_id = ?",
            (
                safe_int(root.attrib.get("level"), DEFAULT_LEVEL),
                safe_int(root.attrib.get("exp"), DEFAULT_EXP),
                safe_int(root.attrib.get("current_level_exp"), 0),
                safe_int(root.attrib.get("next_level_exp"), DEFAULT_NEXT_LEVEL_EXP),
                safe_int(root.attrib.get("gold"), DEFAULT_GOLD),
                safe_int(root.attrib.get("coins"), DEFAULT_COINS),
                safe_int(root.attrib.get("population"), DEFAULT_POPULATION),
                safe_int(root.attrib.get("max_population"), DEFAULT_MAX_POPULATION),
                safe_int(root.attrib.get("tax"), 0),
                safe_int(root.attrib.get("respect"), 0),
                safe_int(root.attrib.get("respect_level"), 1),
                profile_id,
            ),
        )
        field = root.find("field")
        max_id = DEFAULT_NEXT_OBJECT_ID - 1
        known_attrs = {
            "id",
            "x",
            "y",
            "state",
            "level",
            "rotation",
            "output_fill",
            "input_fill",
            "process_end",
            "contract_id",
        }
        if field is not None:
            for idx, elem in enumerate(field, start=8645139):
                obj_id = str(elem.attrib.get("id") or idx)
                if obj_id.isdigit():
                    max_id = max(max_id, int(obj_id))
                rem_ms = safe_int(elem.attrib.get("process_end"), 0)
                extra = {k: v for k, v in elem.attrib.items() if k not in known_attrs}
                self.upsert_object(
                    profile_id,
                    obj_id,
                    type_name=elem.tag,
                    x=safe_int(elem.attrib.get("x"), 0),
                    y=safe_int(elem.attrib.get("y"), 0),
                    level=safe_int(elem.attrib.get("level"), 1),
                    object_state=str(elem.attrib.get("state") or "2"),
                    rotation=parse_bool_flag(elem.attrib.get("rotation")),
                    output_fill=safe_int(elem.attrib["output_fill"]) if "output_fill" in elem.attrib else None,
                    input_fill=elem.attrib.get("input_fill"),
                    process_end_ms=(now_ms + rem_ms) if rem_ms > 0 else 0,
                    contract_id=elem.attrib.get("contract_id"),
                    extra_attrs=extra,
                )
        self._conn.execute(
            "UPDATE profiles SET next_object_id = ? WHERE profile_id = ?",
            (max_id + 1, profile_id),
        )

    def build_city_payload(self, profile_id: str) -> dict[str, Any]:
        profile = self.require_profile(profile_id)
        now_ms = int(profile["logical_time"]) * 1000
        objects = [
            self.object_to_dict(row, now_ms=now_ms)
            for row in self._conn.execute(
                "SELECT * FROM objects WHERE profile_id = ? ORDER BY object_id", (profile_id,)
            ).fetchall()
        ]
        barn_items = self.list_barn_items(profile_id)
        inventory = {item["type_name"]: item["quantity"] for item in barn_items}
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
            "barn": barn_items,
            "npc_relations": relations,
            "quests": quests,
        }

    def object_payload(self, profile_id: str, object_id: str) -> dict[str, Any]:
        profile = self.require_profile(profile_id)
        row = self.require_object(profile_id, object_id)
        return self.object_to_dict(row, now_ms=int(profile["logical_time"]) * 1000)

    @staticmethod
    def object_to_dict(row: sqlite3.Row, now_ms: int = 0) -> dict[str, Any]:
        process_end_ms = int(row["process_end_ms"] or 0)
        remaining_ms = max(0, process_end_ms - now_ms) if process_end_ms > 0 else 0
        raw_input_fill = row["input_fill"]
        if isinstance(raw_input_fill, str) and raw_input_fill.isdigit():
            parsed_input_fill: str | int | None = int(raw_input_fill)
        else:
            parsed_input_fill = raw_input_fill
        return {
            "object_id": row["object_id"],
            "type_name": row["type_name"],
            "x": row["x"],
            "y": row["y"],
            "level": row["level"],
            "state": row["object_state"],
            "rotation": bool(row["rotation"]),
            "output_fill": row["output_fill"],
            "input_fill": parsed_input_fill,
            "process_end_ms": process_end_ms,
            "remaining_ms": remaining_ms,
            "contract_id": row["contract_id"],
            "extra_attrs": json.loads(row["extra_attrs_json"] or "{}"),
            "process_started_at": row["process_started_at"],
            "process_duration": row["process_duration"],
            "process_item": row["process_item"],
            "process_amount": row["process_amount"],
        }
