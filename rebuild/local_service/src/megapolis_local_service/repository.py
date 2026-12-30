from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterable
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterator
from xml.etree import ElementTree as ET

from .classic_407 import BUS_STATION_RELOCATIONS, SHIP_RESCUE_LIGHTHOUSE, SHIP_RESCUE_LIGHTHOUSE_TILE
from . import mining_railway
from .models import (
    BUS_REGIONS,
    BUS_REGION_COUNTRIES,
    CONTRACT_VISITORS_ATTR,
    CURRENCY_BARN_KEYS,
    DEFAULT_COINS,
    DEFAULT_EXP,
    DEFAULT_GOLD,
    DEFAULT_LEVEL,
    DEFAULT_MAX_POPULATION,
    DEFAULT_NEXT_BARN_ID,
    DEFAULT_NEXT_GIFT_ID,
    DEFAULT_NEXT_OBJECT_ID,
    DEFAULT_NEXT_LEVEL_EXP,
    DEFAULT_PLAYER_BUS_REGION,
    DEFAULT_POPULATION,
    DEFAULT_SHED_CAPACITY,
    NPC_IDS,
    PROFILE_ID_RE,
    ROOM_DEFAULTS,
    SOLO_NPC_BY_ID,
    SOLO_NPC_ROSTER,
    TRANSPORT_STATE_READY,
    TRANSPORT_STATE_REPAIRING,
    TRANSPORT_STATE_WAIT,
    TRANSPORT_STATE_WORK,
    WAREHOUSE_TYPE_NAMES,
    ServiceError,
    compute_level_curve,
    level_exp_bounds,
    level_up_reward,
    parse_bool_flag,
    safe_int,
)

if TYPE_CHECKING:
    from .catalog import CatalogRegistry


class CityRepository:
    """Single owner of SQLite persistence, schema migrations, and transactions.

    Provides a re-entrant `transaction()` context manager backed by an RLock:
    top-level entries issue `BEGIN`/`COMMIT`/`ROLLBACK`; nested entries use
    named `SAVEPOINT`s so composed operations never fail with nested-BEGIN errors.
    """

    def __init__(
        self, db_path: str | Path, *, catalog: CatalogRegistry | None = None, existing_only: bool = False
    ):
        self.db_path = Path(db_path)
        self.catalog = catalog
        if not existing_only:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._tx_depth = 0
        self._closed = False
        self._conn = sqlite3.connect(
            self.db_path.resolve().as_uri() + "?mode=rw" if existing_only else self.db_path,
            uri=existing_only,
            check_same_thread=False,
            isolation_level=None,  # Explicit transaction control via transaction()
        )
        try:
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA foreign_keys = ON")
            if existing_only:
                if self._conn.execute("PRAGMA journal_mode").fetchone()[0].lower() != "wal":
                    raise ServiceError("unexpected_journal_mode", "Expected an existing WAL city database")
                self._conn.execute("PRAGMA synchronous = FULL")
            else:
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
                    next_gift_id INTEGER NOT NULL DEFAULT 7000001,
                    last_cmd_id INTEGER NOT NULL DEFAULT 0,
                    session_epoch INTEGER NOT NULL DEFAULT 1,
                    active_room_id INTEGER NOT NULL DEFAULT 0,
                    wish_list_json TEXT NOT NULL DEFAULT '[]',
                    last_daily_gift_day TEXT NOT NULL DEFAULT '',
                    unlocked_items_json TEXT NOT NULL DEFAULT '[]',
                    rewarded_level INTEGER NOT NULL DEFAULT 0,
                    shed_capacity INTEGER NOT NULL DEFAULT 999,
                    roll_counter INTEGER NOT NULL DEFAULT 0,
                    auto_operations INTEGER NOT NULL DEFAULT 0,
                    auto_initialized INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS objects (
                    profile_id TEXT NOT NULL,
                    object_id TEXT NOT NULL,
                    room_id INTEGER NOT NULL DEFAULT 0,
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
                CREATE TABLE IF NOT EXISTS room_states (
                    profile_id TEXT NOT NULL,
                    room_id INTEGER NOT NULL,
                    unlocked INTEGER NOT NULL DEFAULT 0,
                    seeded INTEGER NOT NULL DEFAULT 0,
                    zero_x INTEGER NOT NULL,
                    zero_y INTEGER NOT NULL,
                    size_x INTEGER NOT NULL,
                    size_y INTEGER NOT NULL,
                    bounds_json TEXT NOT NULL,
                    PRIMARY KEY(profile_id, room_id),
                    FOREIGN KEY(profile_id) REFERENCES profiles(profile_id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS gifts (
                    profile_id TEXT NOT NULL,
                    gift_id INTEGER NOT NULL,
                    from_user_id TEXT NOT NULL,
                    item_type TEXT NOT NULL,
                    quantity INTEGER NOT NULL DEFAULT 1,
                    is_new INTEGER NOT NULL DEFAULT 1,
                    created_at INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(profile_id, gift_id),
                    FOREIGN KEY(profile_id) REFERENCES profiles(profile_id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS payments_log (
                    profile_id TEXT NOT NULL,
                    transaction_id TEXT NOT NULL,
                    product_id TEXT NOT NULL,
                    coins_delta INTEGER NOT NULL DEFAULT 0,
                    gold_delta INTEGER NOT NULL DEFAULT 0,
                    created_at INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(profile_id, transaction_id),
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
                CREATE TABLE IF NOT EXISTS shed_items (
                    profile_id TEXT NOT NULL,
                    type_name TEXT NOT NULL,
                    quantity INTEGER NOT NULL DEFAULT 0,
                    updated_at INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(profile_id, type_name),
                    FOREIGN KEY(profile_id) REFERENCES profiles(profile_id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS npc_relations (
                    profile_id TEXT NOT NULL,
                    npc_id TEXT NOT NULL,
                    visits INTEGER NOT NULL,
                    gifts_sent INTEGER NOT NULL,
                    last_interaction_at INTEGER,
                    daily_ask_day TEXT NOT NULL DEFAULT '',
                    asked_today INTEGER NOT NULL DEFAULT 0,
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
                    started_at INTEGER NOT NULL DEFAULT 0,
                    completed_at INTEGER NOT NULL DEFAULT 0,
                    quest_order INTEGER NOT NULL DEFAULT -1,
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
                CREATE TABLE IF NOT EXISTS transport_sequences (
                    profile_id TEXT NOT NULL,
                    xml_node TEXT NOT NULL,
                    id_seq INTEGER NOT NULL DEFAULT 1,
                    PRIMARY KEY(profile_id, xml_node),
                    FOREIGN KEY(profile_id) REFERENCES profiles(profile_id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS transport_vehicles (
                    profile_id TEXT NOT NULL,
                    xml_node TEXT NOT NULL,
                    station_id TEXT NOT NULL,
                    vehicle_id INTEGER NOT NULL,
                    type_name TEXT NOT NULL,
                    item_id INTEGER NOT NULL,
                    state INTEGER NOT NULL DEFAULT 0,
                    cost INTEGER NOT NULL DEFAULT 0,
                    total_time INTEGER NOT NULL DEFAULT 0,
                    process_end_at INTEGER NOT NULL DEFAULT 0,
                    race INTEGER NOT NULL DEFAULT 0,
                    resources TEXT NOT NULL DEFAULT '',
                    cargo_debited INTEGER NOT NULL DEFAULT 0,
                    repair_count INTEGER NOT NULL DEFAULT 0,
                    repair_end_at INTEGER NOT NULL DEFAULT 0,
                    materials_json TEXT NOT NULL DEFAULT '{}',
                    route_json TEXT NOT NULL DEFAULT '[]',
                    PRIMARY KEY(profile_id, xml_node, station_id, vehicle_id),
                    FOREIGN KEY(profile_id) REFERENCES profiles(profile_id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS profile_resources (
                    profile_id TEXT NOT NULL,
                    resource_name TEXT NOT NULL,
                    amount INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(profile_id, resource_name),
                    FOREIGN KEY(profile_id) REFERENCES profiles(profile_id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS military_orders (
                    profile_id TEXT NOT NULL,
                    slot_index INTEGER NOT NULL,
                    exp INTEGER NOT NULL DEFAULT 0,
                    military_points INTEGER NOT NULL DEFAULT 0,
                    mark INTEGER NOT NULL DEFAULT 0,
                    cooldown_until INTEGER NOT NULL DEFAULT 0,
                    name_index INTEGER NOT NULL DEFAULT 0,
                    models_json TEXT NOT NULL DEFAULT '[]',
                    tutorial INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(profile_id, slot_index),
                    FOREIGN KEY(profile_id) REFERENCES profiles(profile_id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS applied_migrations (
                    profile_id TEXT NOT NULL,
                    migration_key TEXT NOT NULL,
                    applied_at INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(profile_id, migration_key),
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
                ("next_gift_id", f"INTEGER NOT NULL DEFAULT {DEFAULT_NEXT_GIFT_ID}"),
                ("last_cmd_id", "INTEGER NOT NULL DEFAULT 0"),
                ("session_epoch", "INTEGER NOT NULL DEFAULT 1"),
                ("active_room_id", "INTEGER NOT NULL DEFAULT 0"),
                ("wish_list_json", "TEXT NOT NULL DEFAULT '[]'"),
                ("last_daily_gift_day", "TEXT NOT NULL DEFAULT ''"),
                ("unlocked_items_json", "TEXT NOT NULL DEFAULT '[]'"),
                ("rewarded_level", "INTEGER NOT NULL DEFAULT 0"),
                ("shed_capacity", f"INTEGER NOT NULL DEFAULT {DEFAULT_SHED_CAPACITY}"),
                ("roll_counter", "INTEGER NOT NULL DEFAULT 0"),
                ("auto_operations", "INTEGER NOT NULL DEFAULT 0"),
                ("auto_initialized", "INTEGER NOT NULL DEFAULT 0"),
            ]
            for col, spec in profile_additions:
                if col not in profile_cols:
                    self._conn.execute(f"ALTER TABLE profiles ADD COLUMN {col} {spec}")
            self._conn.execute(
                "UPDATE profiles SET rewarded_level = level WHERE rewarded_level = 0"
            )
            self._conn.execute(
                "DELETE FROM inventory WHERE item_type IN ('coins', 'gold', 'exp', 'respect', 'population', 'level')"
            )

            object_cols = {
                row["name"] for row in self._conn.execute("PRAGMA table_info(objects)").fetchall()
            }
            object_additions = [
                ("room_id", "INTEGER NOT NULL DEFAULT 0"),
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

            transport_cols = {
                row["name"] for row in self._conn.execute("PRAGMA table_info(transport_vehicles)")
            }
            if "cargo_debited" not in transport_cols:
                self._conn.execute(
                    "ALTER TABLE transport_vehicles ADD COLUMN cargo_debited INTEGER NOT NULL DEFAULT 0"
                )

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

            npc_cols = {
                row["name"] for row in self._conn.execute("PRAGMA table_info(npc_relations)").fetchall()
            }
            npc_additions = [
                ("daily_ask_day", "TEXT NOT NULL DEFAULT ''"),
                ("asked_today", "INTEGER NOT NULL DEFAULT 0"),
            ]
            for col, spec in npc_additions:
                if col not in npc_cols:
                    self._conn.execute(f"ALTER TABLE npc_relations ADD COLUMN {col} {spec}")

            quest_cols = {
                row["name"] for row in self._conn.execute("PRAGMA table_info(quests)").fetchall()
            }
            quest_additions = [
                ("started_at", "INTEGER NOT NULL DEFAULT 0"),
                ("completed_at", "INTEGER NOT NULL DEFAULT 0"),
                ("quest_order", "INTEGER NOT NULL DEFAULT -1"),
            ]
            for col, spec in quest_additions:
                if col not in quest_cols:
                    self._conn.execute(f"ALTER TABLE quests ADD COLUMN {col} {spec}")
            self._conn.execute(
                "UPDATE quests SET started_at = updated_at WHERE started_at = 0 AND updated_at > 0"
            )
            self._conn.execute(
                "UPDATE quests SET completed_at = updated_at "
                "WHERE status = 'completed' AND completed_at = 0 AND updated_at > 0"
            )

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
            "state_version, coins, gold, level, rewarded_level, exp, current_level_exp, next_level_exp, "
            "population, max_population, next_object_id, next_barn_id) "
            "VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?)",
            (
                profile_id,
                display_name,
                now_sec,
                now_sec,
                DEFAULT_COINS,
                DEFAULT_GOLD,
                DEFAULT_LEVEL,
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
        respect_delta: int = 0,
        population_value: int | None = None,
        max_population_delta: int = 0,
    ) -> None:
        profile = self.require_profile(profile_id)
        coins = max(0, int(profile["coins"]) + coins_delta)
        gold = max(0, int(profile["gold"]) + gold_delta)
        exp = max(0, int(profile["exp"]) + exp_delta)
        respect = max(0, int(profile["respect"]) + respect_delta)
        cur_level = int(profile["level"])
        cur_lvl_exp = int(profile["current_level_exp"])
        next_lvl_exp = int(profile["next_level_exp"])
        if exp_delta != 0 or next_lvl_exp <= 0:
            calc_level, calc_floor, calc_next = compute_level_curve(exp)
            if calc_level >= cur_level:
                level, cur_lvl_exp, next_lvl_exp = calc_level, calc_floor, calc_next
            else:
                level = cur_level
                bounds_floor, bounds_next = level_exp_bounds(cur_level)
                cur_lvl_exp = min(exp, bounds_floor)
                next_lvl_exp = max(next_lvl_exp, bounds_next)
        else:
            level = cur_level
        pop = int(profile["population"]) if population_value is None else population_value
        max_pop = max(0, int(profile["max_population"]) + max_population_delta)
        self._conn.execute(
            "UPDATE profiles SET coins = ?, gold = ?, exp = ?, respect = ?, level = ?, "
            "current_level_exp = ?, next_level_exp = ?, population = ?, max_population = ? "
            "WHERE profile_id = ?",
            (coins, gold, exp, respect, level, cur_lvl_exp, next_lvl_exp, pop, max_pop, profile_id),
        )
        if level > cur_level:
            self.sync_level_room_unlocks(profile_id, level)

    def apply_level_up(self, profile_id: str) -> dict[str, Any]:
        """Process a 4.07 `level_up` command cleanly without double-leveling.

        Because `add_profile_rewards` may already have raised `profiles.level` when
        EXP crossed one or more native thresholds (leaving `rewarded_level < level`),
        each incoming `level_up` steps `rewarded_level` up by 1 and grants that
        level's native reward (`new_level * 1000` coins, `+1` gold). If the client
        levels up when `rewarded_level == level`, `level` itself also steps by +1
        so server state stays strictly aligned with the client.
        """
        profile = self.require_profile(profile_id)
        cur_level = max(1, int(profile["level"]))
        raw_rewarded = int(profile["rewarded_level"] or 0)
        rewarded_level = cur_level if raw_rewarded <= 0 else raw_rewarded
        cur_exp = max(0, int(profile["exp"]))

        if rewarded_level < cur_level:
            target_level = rewarded_level + 1
            coins_gain, gold_gain = level_up_reward(target_level)
            self._conn.execute(
                "UPDATE profiles SET rewarded_level = ?, coins = coins + ?, gold = gold + ? "
                "WHERE profile_id = ?",
                (target_level, coins_gain, gold_gain, profile_id),
            )
            return {
                "level": cur_level,
                "rewarded_level": target_level,
                "coins_gain": coins_gain,
                "gold_gain": gold_gain,
            }

        target_level = cur_level + 1
        coins_gain, gold_gain = level_up_reward(target_level)
        floor_exp, next_exp = level_exp_bounds(target_level)
        new_exp = max(cur_exp, floor_exp)
        self._conn.execute(
            "UPDATE profiles SET level = ?, rewarded_level = ?, exp = ?, "
            "current_level_exp = ?, next_level_exp = ?, coins = coins + ?, gold = gold + ? "
            "WHERE profile_id = ?",
            (target_level, target_level, new_exp, floor_exp, next_exp, coins_gain, gold_gain, profile_id),
        )
        self.sync_level_room_unlocks(profile_id, target_level)
        return {
            "level": target_level,
            "rewarded_level": target_level,
            "coins_gain": coins_gain,
            "gold_gain": gold_gain,
        }

    def update_settings(self, profile_id: str, incoming: dict[str, Any]) -> None:
        profile = self.require_profile(profile_id)
        current = json.loads(profile["settings_json"] or "{}")
        if isinstance(current, dict):
            current.update(incoming)
            self._conn.execute(
                "UPDATE profiles SET settings_json = ? WHERE profile_id = ?",
                (json.dumps(current, ensure_ascii=False, sort_keys=True), profile_id),
            )

    def set_tax(self, profile_id: str, tax: int) -> int:
        clamped = max(0, min(100, int(tax)))
        self._conn.execute(
            "UPDATE profiles SET tax = ? WHERE profile_id = ?",
            (clamped, profile_id),
        )
        return clamped

    def increment_roll_counter(self, profile_id: str, delta: int = 1) -> int:
        """Advance `<country roll_counter="..."/>` used by 4.07 deterministic drop rolls."""
        profile = self.require_profile(profile_id)
        new_val = max(0, int(profile["roll_counter"] or 0) + max(0, int(delta)))
        return self.set_roll_counter(profile_id, new_val)

    def set_roll_counter(self, profile_id: str, value: int) -> int:
        """Set `<country roll_counter="..."/>` to an authoritative non-negative value."""
        new_val = max(0, int(value))
        self._conn.execute(
            "UPDATE profiles SET roll_counter = ? WHERE profile_id = ?",
            (new_val, profile_id),
        )
        return new_val

    def adjust_auto_operations(
        self, profile_id: str, delta: int, *, mark_initialized: bool = True
    ) -> int:
        """Adjust `<country auto="..."/>` City Hall salary fund and return the new balance."""
        profile = self.require_profile(profile_id)
        cur = max(0, int(profile["auto_operations"] or 0))
        new_val = max(0, cur + int(delta))
        if mark_initialized:
            self._conn.execute(
                "UPDATE profiles SET auto_operations = ?, auto_initialized = 1 WHERE profile_id = ?",
                (new_val, profile_id),
            )
        else:
            self._conn.execute(
                "UPDATE profiles SET auto_operations = ? WHERE profile_id = ?",
                (new_val, profile_id),
            )
        return new_val

    def grant_initial_city_hall_auto(self, profile_id: str, amount: int) -> int:
        """Grant the one-time `city_hall_auto_present` salary bonus on first City Hall completion."""
        bonus = max(0, int(amount))
        if bonus <= 0:
            return 0
        profile = self.require_profile(profile_id)
        if int(profile["auto_initialized"] or 0) or int(profile["auto_operations"] or 0) > 0:
            return 0
        self._conn.execute(
            "UPDATE profiles SET auto_operations = ?, auto_initialized = 1 WHERE profile_id = ?",
            (bonus, profile_id),
        )
        return bonus

    def cleanup_phantom_automate_objects(
        self, profile_id: str, *, catalog: Any | None = None
    ) -> tuple[int, int]:
        """Delete phantom `city_automate*` field rows left by older gateways and credit their salary ops."""
        rows = self._conn.execute(
            "SELECT object_id, type_name FROM objects WHERE profile_id = ?",
            (profile_id,),
        ).fetchall()
        stale_ids: list[str] = []
        recovered_auto = 0
        for row in rows:
            tname = str(row["type_name"] or "")
            is_auto = (
                (catalog is not None and hasattr(catalog, "is_automate") and catalog.is_automate(tname))
                or tname.startswith("city_automate")
            )
            if not is_auto:
                continue
            stale_ids.append(str(row["object_id"]))
            if catalog is not None and hasattr(catalog, "automate_count"):
                recovered_auto += max(0, int(catalog.automate_count(tname)))
            elif tname.startswith("city_automate"):
                digits = ""
                for ch in tname[len("city_automate") :]:
                    if ch.isdigit():
                        digits += ch
                    else:
                        break
                if digits:
                    recovered_auto += int(digits)
        if not stale_ids:
            return 0, 0
        placeholders = ",".join("?" for _ in stale_ids)
        self._conn.execute(
            f"DELETE FROM objects WHERE profile_id = ? AND object_id IN ({placeholders})",
            (profile_id, *stale_ids),
        )
        if recovered_auto > 0:
            self.adjust_auto_operations(profile_id, recovered_auto, mark_initialized=True)
        return len(stale_ids), recovered_auto

    def effective_shed_capacity(self, profile_id: str) -> int:
        profile = self.require_profile(profile_id)
        return max(int(profile["shed_capacity"] or 0), DEFAULT_SHED_CAPACITY)

    def sync_warehouse_capacities(self, profile_id: str, capacity: int) -> None:
        cap = max(DEFAULT_SHED_CAPACITY, int(capacity))
        placeholders = ",".join("?" for _ in WAREHOUSE_TYPE_NAMES)
        self._conn.execute(
            f"UPDATE objects SET output_fill = ? "
            f"WHERE profile_id = ? AND type_name IN ({placeholders})",
            (cap, profile_id, *sorted(WAREHOUSE_TYPE_NAMES)),
        )

    def upgrade_shed_capacity(self, profile_id: str, new_capacity: int) -> int:
        current = self.effective_shed_capacity(profile_id)
        target = max(current, int(new_capacity))
        self._conn.execute(
            "UPDATE profiles SET shed_capacity = ? WHERE profile_id = ?",
            (target, profile_id),
        )
        self.sync_warehouse_capacities(profile_id, target)
        return target

    def has_built_warehouse(self, profile_id: str, room_id: int) -> bool:
        placeholders = ",".join("?" for _ in WAREHOUSE_TYPE_NAMES)
        row = self._conn.execute(
            f"SELECT 1 FROM objects "
            f"WHERE profile_id = ? AND room_id = ? AND type_name IN ({placeholders}) "
            f"AND object_state != '1' LIMIT 1",
            (profile_id, int(room_id), *sorted(WAREHOUSE_TYPE_NAMES)),
        ).fetchone()
        return row is not None

    def list_shed_items(self, profile_id: str) -> dict[str, int]:
        rows = self._conn.execute(
            "SELECT type_name, quantity FROM shed_items "
            "WHERE profile_id = ? AND quantity > 0 ORDER BY type_name",
            (profile_id,),
        ).fetchall()
        return {str(r["type_name"]): int(r["quantity"]) for r in rows if int(r["quantity"] or 0) > 0}

    def shed_total_count(self, profile_id: str) -> int:
        row = self._conn.execute(
            "SELECT COALESCE(SUM(quantity), 0) AS total FROM shed_items "
            "WHERE profile_id = ? AND quantity > 0",
            (profile_id,),
        ).fetchone()
        return int(row["total"]) if row is not None else 0

    def add_shed_item(
        self, profile_id: str, type_name: str, delta: int = 1, *, now_sec: int = 0
    ) -> int:
        clean = str(type_name or "").strip()
        if not clean or delta <= 0:
            return 0
        row = self._conn.execute(
            "SELECT quantity, updated_at FROM shed_items WHERE profile_id = ? AND type_name = ?",
            (profile_id, clean),
        ).fetchone()
        if row is None:
            self._conn.execute(
                "INSERT INTO shed_items(profile_id, type_name, quantity, updated_at) VALUES (?, ?, ?, ?)",
                (profile_id, clean, int(delta), int(now_sec)),
            )
            return int(delta)
        new_qty = int(row["quantity"]) + int(delta)
        self._conn.execute(
            "UPDATE shed_items SET quantity = ?, updated_at = ? WHERE profile_id = ? AND type_name = ?",
            (new_qty, int(now_sec or row["updated_at"] or 0), profile_id, clean),
        )
        return new_qty

    def consume_shed_item(
        self, profile_id: str, type_name: str, quantity: int = 1, *, now_sec: int = 0
    ) -> bool:
        clean = str(type_name or "").strip()
        need = int(quantity)
        if not clean or need <= 0:
            return False
        row = self._conn.execute(
            "SELECT quantity, updated_at FROM shed_items WHERE profile_id = ? AND type_name = ?",
            (profile_id, clean),
        ).fetchone()
        if row is None or int(row["quantity"]) < need:
            return False
        remaining = int(row["quantity"]) - need
        if remaining <= 0:
            self._conn.execute(
                "DELETE FROM shed_items WHERE profile_id = ? AND type_name = ?",
                (profile_id, clean),
            )
        else:
            self._conn.execute(
                "UPDATE shed_items SET quantity = ?, updated_at = ? WHERE profile_id = ? AND type_name = ?",
                (remaining, int(now_sec or row["updated_at"] or 0), profile_id, clean),
            )
        return True

    # ------------------------------------------------------------------
    # Room Resources & Pentagon Military Orders
    # ------------------------------------------------------------------

    def get_resource(self, profile_id: str, resource_name: str) -> int:
        row = self._conn.execute(
            "SELECT amount FROM profile_resources WHERE profile_id = ? AND resource_name = ?",
            (profile_id, str(resource_name)),
        ).fetchone()
        return int(row["amount"]) if row is not None else 0

    def railway_terminal_capacity(self, profile_id: str) -> int:
        if self.catalog is None:
            return 0
        types = self._conn.execute(
            "SELECT type_name FROM objects WHERE profile_id = ? AND room_id = 0 "
            "AND type_name GLOB 'train_station_global_*'",
            (profile_id,),
        )
        return sum(self.catalog.railway_passenger_capacity(row["type_name"]) for row in types)

    def set_resource(self, profile_id: str, resource_name: str, amount: int) -> int:
        val = max(0, int(amount))
        self._conn.execute(
            "INSERT INTO profile_resources(profile_id, resource_name, amount) VALUES (?, ?, ?) "
            "ON CONFLICT(profile_id, resource_name) DO UPDATE SET amount = excluded.amount",
            (profile_id, str(resource_name), val),
        )
        return val

    def add_resource(self, profile_id: str, resource_name: str, delta: int) -> int:
        cur = self.get_resource(profile_id, resource_name)
        return self.set_resource(profile_id, resource_name, max(0, cur + int(delta)))

    def consume_resource(self, profile_id: str, resource_name: str, amount: int) -> bool:
        need = max(0, int(amount))
        if need <= 0:
            return True
        cur = self.get_resource(profile_id, resource_name)
        if cur < need:
            return False
        self.set_resource(profile_id, resource_name, cur - need)
        return True

    def list_resources(self, profile_id: str) -> dict[str, int]:
        rows = self._conn.execute(
            "SELECT resource_name, amount FROM profile_resources "
            "WHERE profile_id = ? ORDER BY resource_name",
            (profile_id,),
        ).fetchall()
        return {str(r["resource_name"]): int(r["amount"]) for r in rows}

    def list_military_orders(self, profile_id: str) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM military_orders WHERE profile_id = ? ORDER BY slot_index",
            (profile_id,),
        ).fetchall()

    def get_military_order(self, profile_id: str, slot_index: int) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT * FROM military_orders WHERE profile_id = ? AND slot_index = ?",
            (profile_id, int(slot_index)),
        ).fetchone()

    def upsert_military_order(
        self,
        profile_id: str,
        slot_index: int,
        *,
        exp: int,
        military_points: int,
        mark: int,
        cooldown_until: int,
        name_index: int,
        models: list[dict[str, int]],
        tutorial: int = 0,
    ) -> None:
        self._conn.execute(
            "INSERT INTO military_orders("
            "profile_id, slot_index, exp, military_points, mark, cooldown_until, "
            "name_index, models_json, tutorial"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(profile_id, slot_index) DO UPDATE SET "
            "exp = excluded.exp, military_points = excluded.military_points, "
            "mark = excluded.mark, cooldown_until = excluded.cooldown_until, "
            "name_index = excluded.name_index, models_json = excluded.models_json, "
            "tutorial = excluded.tutorial",
            (
                profile_id,
                int(slot_index),
                max(0, int(exp)),
                max(0, int(military_points)),
                int(mark),
                max(0, int(cooldown_until)),
                int(name_index),
                json.dumps(models, ensure_ascii=False, separators=(",", ":")),
                1 if tutorial else 0,
            ),
        )

    def build_military_orders_payload(self, profile_id: str, now_sec: int) -> list[dict[str, Any]]:
        """Project Pentagon military orders into exact 4.07 `<military_orders>` JSON array.

        Verified from `libaCity.so` (`city_military_board::parse @ 0x01333690..0x013339b0`):
        each slot carries `exp`, `military_points`, `mark`, `t` (remaining cooldown sec),
        `tutorial` (bool), `name` (int index), and `models` (`[{item_id, quantity}]`).
        """
        rows = self.list_military_orders(profile_id)
        out: list[dict[str, Any]] = []
        for r in rows:
            rem_sec = max(0, int(r["cooldown_until"] or 0) - int(now_sec))
            raw_models = json.loads(r["models_json"] or "[]")
            models = [
                {"item_id": int(m["item_id"]), "quantity": int(m["quantity"])}
                for m in raw_models
                if isinstance(m, dict) and int(m.get("item_id") or 0) > 0 and int(m.get("quantity") or 0) > 0
            ]
            entry: dict[str, Any] = {
                "exp": int(r["exp"] or 0),
                "military_points": int(r["military_points"] or 0),
                "mark": int(r["mark"] or 0),
                "tutorial": bool(r["tutorial"]),
                "name": int(r["name_index"] or 0),
                "models": models,
            }
            # Verified from `libaCity.so` (`0x013338b0..0x013338e6`):
            # Active orders MUST omit `"t"` so `order.is_undef_time == true`;
            # `"t"` is emitted ONLY when the slot is on cooldown (`rem_sec > 0`).
            if rem_sec > 0:
                entry["t"] = rem_sec
            out.append(entry)
        return out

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
        self,
        profile_id: str,
        x: int,
        y: int,
        *,
        type_name: str | None = None,
        room_id: int | None = None,
    ) -> sqlite3.Row | None:
        clauses = ["profile_id = ?", "x = ?", "y = ?"]
        params: list[Any] = [profile_id, x, y]
        if type_name is not None:
            clauses.append("type_name = ?")
            params.append(type_name)
        if room_id is not None:
            clauses.append("room_id = ?")
            params.append(int(room_id))
        return self._conn.execute(
            f"SELECT * FROM objects WHERE {' AND '.join(clauses)}",
            params,
        ).fetchone()

    def list_due_objects(self, profile_id: str, now_ms: int) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM objects WHERE profile_id = ? AND process_end_ms > 0 AND process_end_ms <= ? "
            "ORDER BY process_end_ms, object_id",
            (profile_id, now_ms),
        ).fetchall()

    def list_objects_newest_first(
        self, profile_id: str, *, room_id: int | None = None
    ) -> list[sqlite3.Row]:
        if room_id is None:
            return self._conn.execute(
                "SELECT * FROM objects WHERE profile_id = ? ORDER BY CAST(object_id AS INTEGER) DESC",
                (profile_id,),
            ).fetchall()
        return self._conn.execute(
            "SELECT * FROM objects WHERE profile_id = ? AND room_id = ? "
            "ORDER BY CAST(object_id AS INTEGER) DESC",
            (profile_id, int(room_id)),
        ).fetchall()

    def list_all_objects(self, profile_id: str) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM objects WHERE profile_id = ? ORDER BY room_id, object_id",
            (profile_id,),
        ).fetchall()

    def ship_rescue_lighthouse_site_is_free(self, profile_id: str, *, moving_id: str | None = None) -> bool:
        x, y = SHIP_RESCUE_LIGHTHOUSE_TILE
        rows = self._conn.execute(
            "SELECT object_id, type_name, x, y, rotation FROM objects "
            "WHERE profile_id = ? AND room_id = 0 AND (type_name = ? OR (x < ? AND y < ?))",
            (profile_id, SHIP_RESCUE_LIGHTHOUSE, x + 2, y + 2),
        )
        for row in rows:
            if row["object_id"] == moving_id:
                continue
            if row["type_name"] == SHIP_RESCUE_LIGHTHOUSE:
                return False
            info = self.catalog.get_item(row["type_name"]) if self.catalog is not None else {}
            width, height = int(info.get("width", 1)), int(info.get("height", 1))
            if row["rotation"]:
                width, height = height, width
            if width > 0 and height > 0 and row["x"] + width > x and row["y"] + height > y:
                return False
        return True

    # Post-4.07 `project_buildsite_base` infrastructure objects that older saves
    # may have persisted on Room 0 before `city_items_2_407.bin` rewired their
    # `auto_creatable_building_place` entries to classic 4.07 counterparts.
    # Each rule: (legacy_prefixes, target_type, target_x, target_y, classic_prefixes)
    _LEGACY_CLASSIC_INFRA_MIGRATIONS: tuple[tuple[tuple[str, ...], str, int, int, tuple[str, ...]], ...] = (
        (("hpc_hydroelectric_buildsite", "hpc_hydroelectric_stage"), "hps_buildsite", 25, 48, ("hps_buildsite", "hps_hydroelectric", "hps_stage")),
        (("water_sys_buildsite", "water_sys_stage"), "water_system_buildsite", 36, 47, ("water_system_buildsite", "water_system_stage")),
        (("wwtp_new_buildsite", "wwtp_new_stage"), "wwtp_buildsite", 30, 50, ("wwtp_buildsite", "wwtp_stage")),
        (("water_stat_buildsite", "water_stat_stage"), "water_station_buildsite", 88, 24, ("water_station_buildsite", "water_station_stage")),
        (("solar_farm_new_buildsite", "solar_farm_new_stage"), "solar_farm_buildsite", 90, 32, ("solar_farm_buildsite", "solar_farm_stage")),
        (("tidal_power_stat_buildsite", "tidal_power_stat_stage"), "tidal_power_station_buildsite", 83, 12, ("tidal_power_station_buildsite", "tidal_power_station_stage")),
        (("desalination_plant_new_buildsite", "desalination_plant_new_stage"), "desalination_plant_buildsite", 78, 12, ("desalination_plant_buildsite", "desalination_plant_stage")),
        (("new_marine_fort_buildsite", "new_marine_fort_stage"), "marine_fort_buildsite", 132, -35, ("marine_fort_buildsite", "marine_fort_stage")),
        (("new_lost_cove_buildsite", "new_lost_cove_stage"), "lost_cove_buildsite", 109, -35, ("lost_cove_buildsite", "lost_cove_stage")),
    )
    _LEGACY_DEAD_OBJECT_PREFIXES: tuple[str, ...] = (
        "craft_materials_shed_stage",
        "train_platform",
        "truck_station",
        "airport_new_buildsite",
    )
    # Persisted classic Room-0 objects relocated by rev-83782 that must snap back
    # to their 0-pixel verified 4.07 coordinates (`airport_terminal_stage1` at
    # `(41, 74)` sits edge-to-edge with Concourse A/B (`y=77`, `74+3=77`), flush
    # with `airport_back (38, 72)`, `airport_road (39, 70)`, and city highway
    # `free_road (38, 70)`). Also migrates intermediate `(37, 72)` and `(41, 72)` coords.
    _LEGACY_CLASSIC_COORD_MIGRATIONS: tuple[tuple[tuple[str, ...], int, int, int, int], ...] = (
        *((types, *origin, *target) for types, origin, target in BUS_STATION_RELOCATIONS),
        (
            ("airport_terminal_stage1", "airport_terminal_buildsite", "airport_terminal_buildsite_real"),
            37,
            78,
            41,
            74,
        ),
        (
            ("airport_terminal_stage1", "airport_terminal_buildsite", "airport_terminal_buildsite_real"),
            37,
            72,
            41,
            74,
        ),
        (
            ("airport_terminal_stage1", "airport_terminal_buildsite", "airport_terminal_buildsite_real"),
            41,
            72,
            41,
            74,
        ),
        (
            (
                "wwtp_buildsite",
                "wwtp_buildsite_real",
                "wwtp_buildsite_sale",
                "wwtp_stage1",
                "wwtp_stage2",
                "wwtp_stage3",
                "wwtp_stage4",
            ),
            32,
            49,
            30,
            50,
        ),
    )

    # Room-1 per-tile railroad / turn / crossing classes superseded by pre-built
    # `type: "fake"` tracks in `city_options_407.yml -> railroad -> "1" -> map`.
    _ROOM1_PREBUILT_RAILROAD_LEGACY_TYPES: frozenset[str] = frozenset({
        *(f"mining_railroad_buildsite{i}" for i in range(16, 24)),
        *(f"mining_railroad{i}" for i in range(16, 24)),
        "mining_crossing_buildsite",
        "mining_crossing_buildsite2",
        "mining_crossing",
        "mining_crossing2",
        *(f"railroad_turn{i}" for i in range(15, 31)),
        "free_railroad_turn1",
        "railway_crossing1",
        "railway_crossing5",
        *(f"free_railroad{i}" for i in range(56, 68)),
        "dead_end_railroad",
        "dead_end_railroad2",
        "dead_end_railroad3",
    })

    # Room-0 per-tile Ring Road / underwater-tunnel road classes superseded by
    # pre-built `type: "fake"` tiles in `city_options_407.yml -> railroad -> "0" -> map`.
    # Strictly excludes all Ring Road hubs, bridges, tunnel portals, and landmarks.
    _ROOM0_PREBUILT_BELTWAY_ROAD_LEGACY_TYPES: frozenset[str] = frozenset({
        *(f"beltway_road_buildsite{n}" for n in (12, 13, *range(84, 107))),
        *(f"beltway_road{n}" for n in (12, 13, *range(84, 107))),
        *(f"beltway_road{n}_free" for n in (84, 85, 86, 94)),
        *(f"beltway_uw_tunnel{n}_buildsite" for n in range(1, 5)),
        *(f"beltway_uw_tunnel{n}" for n in range(1, 5)),
        *(f"beltway_uw_tunnel{n}_fake" for n in range(1, 5)),
        *(f"beltway_vert_tunnel{n}_buildsite" for n in range(4, 10)),
        *(f"beltway_vert_tunnel{n}" for n in range(4, 10)),
        "beltway_vert_tunnel4_autobuild",
        *(f"beltway_hor_tunnel{n}_buildsite" for n in range(1, 4)),
        *(f"beltway_hor_tunnel{n}" for n in range(1, 4)),
        *(f"beltway_hor_tunnel{n}_fake" for n in range(1, 4)),
        "beltway_crossing1_free",
        "beltway_crossing2_free",
    })

    # Canonical 81-tile Room 0 petroleum pipeline (`city_options.yml -> railroad -> "0" -> map`,
    # `tags: ["pipeline"]`) between `pipeline_junction` `(193, 183)` and `pumping_station`
    # `(220, 127)`. Materialized as real `pipe*_stage3` objects (max throughput 36/h; qtags
    # retain `pipe_stage1`/`pipe_stage2`/`pipe_stage3`) once a profile reaches the native
    # petroleum unlock level (`47`), upgrading any pre-existing buildsite/stage1/stage2 rows.
    _ROOM0_PIPELINE_UNLOCK_LEVEL: int = 47
    _ROOM0_PREBUILT_PIPELINE_STAGE3_TILES: tuple[tuple[int, int, str], ...] = (
        (193, 183, "pipe_stage3"), (193, 182, "pipe2_stage3"), (193, 181, "pipe4_stage3"),
        (193, 180, "pipe_stage3"), (193, 179, "pipe3_stage3"), (193, 178, "pipe_stage3"),
        (193, 177, "pipe5_stage3"), (193, 176, "pipe_stage3"), (193, 175, "pipe3_stage3"),
        (193, 174, "pipe_stage3"), (193, 173, "pipe2_stage3"), (193, 172, "pipe_stage3"),
        (193, 171, "pipe3_stage3"), (193, 170, "pipe_stage3"), (193, 169, "pipe2_stage3"),
        (193, 168, "pipe_stage3"), (193, 167, "pipe3_stage3"), (193, 166, "pipe_stage3"),
        (193, 165, "pipe2_stage3"), (193, 164, "pipe_stage3"), (193, 163, "pipe4_stage3"),
        (193, 162, "pipe_stage3"), (193, 161, "pipe3_stage3"), (193, 160, "pipe_stage3"),
        (193, 159, "pipe5_stage3"), (193, 158, "pipe_stage3"), (193, 157, "pipe3_stage3"),
        (193, 156, "pipe_stage3"), (193, 155, "pipe2_stage3"), (193, 154, "pipe_stage3"),
        (193, 153, "pipe3_stage3"), (193, 152, "pipe_stage3"), (193, 151, "pipe5_stage3"),
        (193, 150, "pipe_stage3"), (193, 149, "pipe4_stage3"), (193, 148, "pipe_stage3"),
        (193, 147, "pipe2_stage3"), (193, 146, "pipe_stage3"), (193, 145, "pipe3_stage3"),
        (193, 144, "pipe_stage3"), (193, 143, "pipe2_stage3"), (193, 142, "pipe_stage3"),
        (193, 141, "pipe3_stage3"), (193, 140, "pipe_stage3"), (193, 139, "pipe2_stage3"),
        (193, 138, "pipe_stage3"), (193, 137, "pipe3_stage3"), (193, 136, "pipe_stage3"),
        (193, 135, "pipe5_stage3"), (193, 134, "pipe_stage3"), (193, 133, "pipe2_stage3"),
        (193, 132, "pipe_stage3"), (193, 131, "pipe3_stage3"), (193, 130, "pipe_stage3"),
        (193, 129, "pipe4_stage3"), (195, 127, "pipe_turn_stage3"), (196, 127, "pipe6_stage3"),
        (197, 127, "pipe7_stage3"), (198, 127, "pipe6_stage3"), (199, 127, "pipe8_stage3"),
        (200, 127, "pipe6_stage3"), (201, 127, "pipe7_stage3"), (202, 127, "pipe6_stage3"),
        (203, 127, "pipe8_stage3"), (204, 127, "pipe6_stage3"), (205, 127, "pipe10_stage3"),
        (206, 127, "pipe6_stage3"), (207, 127, "pipe9_stage3"), (208, 127, "pipe6_stage3"),
        (209, 127, "pipe7_stage3"), (210, 127, "pipe6_stage3"), (211, 127, "pipe8_stage3"),
        (212, 127, "pipe6_stage3"), (213, 127, "pipe7_stage3"), (214, 127, "pipe6_stage3"),
        (215, 127, "pipe8_stage3"), (216, 127, "pipe6_stage3"), (217, 127, "pipe7_stage3"),
        (218, 127, "pipe6_stage3"), (219, 127, "pipe9_stage3"), (220, 127, "pipe6_stage3"),
    )
    _ROOM0_PIPELINE_UPGRADEABLE_TYPES: frozenset[str] = frozenset({
        *(f"pipe{sfx}_{st}" for sfx in ("", "2", "3", "4", "5", "6", "7", "8", "9", "10", "_turn")
          for st in ("buildsite", "stage1", "stage2")),
    })

    # Canonical 34 upgradeable Room 0 New Airport aircraft slots
    # (`city_items_2_407.bin`: `airport_transport_place_base` key 65/66 coords and
    # key 626 terminal stage unlock gates; every slot also requires
    # `big_airport_runway_stage1..4`). Excludes single-stage `vip_jet`.
    _ROOM0_NEW_AIRPORT_PLANE_MIGRATION_PREFIX: str = "room0_prebuilt_new_airport_plane_stage5_v1:"
    _ROOM0_NEW_AIRPORT_PLANE_SLOTS: tuple[tuple[str, int, int, str, int], ...] = (
        ("passenger_airplane1", -1, -44, "big_airport", 3),
        ("passenger_airplane2", -1, -42, "big_airport", 3),
        ("passenger_airplane3", -1, -40, "big_airport", 1),
        ("passenger_airplane4", -1, -36, "big_airport", 1),
        ("passenger_airplane5", 1, -37, "big_airport", 3),
        ("passenger_airplane6", 3, -39, "big_airport", 4),
        ("passenger_airplane7", 6, -35, "big_airport", 4),
        ("passenger_airplane8", 5, -33, "big_airport", 2),
        ("passenger_airplane9", 5, -31, "big_airport", 2),
        ("passenger_airplane10", 6, -30, "big_airport", 4),
        ("business_jet1", -1, -27, "big_airport", 2),
        ("business_jet2", -1, -24, "big_airport", 3),
        ("business_jet3", -1, -22, "big_airport", 3),
        ("business_jet4", 2, -25, "big_airport", 4),
        ("business_jet5", 5, -26, "big_airport", 4),
        ("long_haul_airplane1", 11, -47, "cargo_terminal_third", 4),
        ("long_haul_airplane2", 14, -47, "cargo_terminal_third", 1),
        ("long_haul_airplane3", 17, -47, "cargo_terminal_third", 2),
        ("long_haul_airplane4", 20, -47, "cargo_terminal_third", 3),
        ("long_haul_airplane5", 21, -42, "cargo_terminal_third", 3),
        ("long_haul_airplane6", 19, -40, "cargo_terminal_third", 2),
        ("long_haul_airplane7", 19, -37, "cargo_terminal_third", 4),
        ("cargo_airplane1", 8, -23, "cargo_terminal", 2),
        ("cargo_airplane2", 12, -25, "cargo_terminal", 2),
        ("cargo_airplane3", 12, -28, "cargo_terminal", 3),
        ("cargo_airplane4", 12, -31, "cargo_terminal", 4),
        ("cargo_airplane5", 18, -31, "cargo_terminal", 4),
        ("cargo_airplane6", 18, -28, "cargo_terminal", 3),
        ("cargo_airplane7", 19, -25, "cargo_terminal", 1),
        ("heavy_cargo_airplane1", 30, -43, "cargo_terminal_second", 4),
        ("heavy_cargo_airplane2", 28, -38, "cargo_terminal_second", 3),
        ("heavy_cargo_airplane3", 27, -33, "cargo_terminal_second", 1),
        ("heavy_cargo_airplane4", 28, -30, "cargo_terminal_second", 2),
        ("heavy_cargo_airplane5", 29, -25, "cargo_terminal_second", 4),
    )
    _ROOM0_NEW_AIRPORT_PLANE_SLOT_BY_BASE: dict[str, tuple[int, int, str, int]] = {
        base: (sx, sy, term, min_st)
        for base, sx, sy, term, min_st in _ROOM0_NEW_AIRPORT_PLANE_SLOTS
    }
    _ROOM0_NEW_AIRPORT_PLANE_UPGRADEABLE_TO_BASE: dict[str, str] = {
        f"{base}_{st}": base
        for base, *_ in _ROOM0_NEW_AIRPORT_PLANE_SLOTS
        for st in ("buildsite", "buildsite_real", "stage1", "stage2", "stage3", "stage4")
    }
    _ROOM0_NEW_AIRPORT_PLANE_ALL_TYPES_TO_BASE: dict[str, str] = {
        **_ROOM0_NEW_AIRPORT_PLANE_UPGRADEABLE_TO_BASE,
        **{f"{base}_stage5": base for base, *_ in _ROOM0_NEW_AIRPORT_PLANE_SLOTS},
    }
    _ROOM0_NEW_AIRPORT_RUNWAY_STAGE_TYPES: frozenset[str] = frozenset(
        f"big_airport_runway_stage{s}" for s in range(1, 5)
    )
    _ROOM0_NEW_AIRPORT_TERMINAL_STAGE_MAP: dict[str, tuple[str, int]] = {
        f"{term}_stage{s}": (term, s)
        for term in ("big_airport", "cargo_terminal", "cargo_terminal_second", "cargo_terminal_third")
        for s in range(1, 5)
    }
    _ROOM0_NEW_AIRPORT_UNLOCK_TRIGGER_TYPES: frozenset[str] = (
        _ROOM0_NEW_AIRPORT_RUNWAY_STAGE_TYPES | frozenset(_ROOM0_NEW_AIRPORT_TERMINAL_STAGE_MAP)
    )

    @classmethod
    def new_airport_plane_base(cls, type_name: str) -> str | None:
        """Return canonical slot base for an upgradeable Room-0 New Airport plane."""
        return cls._ROOM0_NEW_AIRPORT_PLANE_UPGRADEABLE_TO_BASE.get(type_name)

    @classmethod
    def new_airport_plane_max_type(cls, type_name: str) -> str | None:
        """Return the stage-5 type name for an upgradeable Room-0 New Airport plane."""
        base = cls._ROOM0_NEW_AIRPORT_PLANE_UPGRADEABLE_TO_BASE.get(type_name)
        return f"{base}_stage5" if base else None

    @classmethod
    def is_new_airport_plane_unlock_trigger(cls, type_name: str) -> bool:
        """Return True if completing this Room-0 object can unlock New Airport aircraft slots."""
        return type_name in cls._ROOM0_NEW_AIRPORT_UNLOCK_TRIGGER_TYPES

    def _room0_new_airport_unlock_state(
        self, profile_id: str, r0_rows: list[sqlite3.Row] | None = None
    ) -> tuple[bool, dict[str, int]]:
        """Inspect completed Room-0 runway and New Airport terminal stages (`object_state != '1'`)."""
        if r0_rows is None:
            r0_rows = self._conn.execute(
                "SELECT type_name, object_state FROM objects WHERE profile_id = ? AND room_id = 0",
                (profile_id,),
            ).fetchall()
        has_runway = False
        terminal_stages: dict[str, int] = {}
        for row in r0_rows:
            if str(row["object_state"]) == "1":
                continue
            tname = str(row["type_name"])
            if tname in self._ROOM0_NEW_AIRPORT_RUNWAY_STAGE_TYPES:
                has_runway = True
            term_info = self._ROOM0_NEW_AIRPORT_TERMINAL_STAGE_MAP.get(tname)
            if term_info is not None:
                term_prefix, stage_num = term_info
                if stage_num > terminal_stages.get(term_prefix, 0):
                    terminal_stages[term_prefix] = stage_num
        return has_runway, terminal_stages

    def is_room0_new_airport_plane_unlocked(
        self,
        profile_id: str,
        type_name: str,
        *,
        require_place_stage: bool = False,
    ) -> bool:
        """Return whether Room-0 New Airport runway + terminal unlock this aircraft slot."""
        base = self._ROOM0_NEW_AIRPORT_PLANE_ALL_TYPES_TO_BASE.get(type_name)
        if not base:
            return False
        _, _, term_prefix, min_stage = self._ROOM0_NEW_AIRPORT_PLANE_SLOT_BY_BASE[base]
        has_runway, terminal_stages = self._room0_new_airport_unlock_state(profile_id)
        min_buildsite_stage = 2 if base.startswith("business_jet") else 1
        needed = min_stage if require_place_stage else min_buildsite_stage
        return has_runway and terminal_stages.get(term_prefix, 0) >= needed

    def ensure_room0_new_airport_planes_maxed(self, profile_id: str) -> dict[str, list[str]]:
        """Idempotently pre-build unlocked New Airport aircraft slots and max idle planes to stage5.

        - Preserves all existing `*_stage5` planes untouched (including in-flight contracts).
        - Preserves any currently busy/in-flight non-maxed planes untouched until they land.
        - Upgrades idle non-maxed planes in-place to `*_stage5` (`level=6`).
        - Materializes empty slots whose runway + terminal stage prerequisite is satisfied,
          recording per-slot migration keys so deliberately sold planes do not resurrect.
        """
        r0_rows = self._conn.execute(
            "SELECT object_id, type_name, x, y, object_state, contract_id, process_end_ms "
            "FROM objects WHERE profile_id = ? AND room_id = 0",
            (profile_id,),
        ).fetchall()
        has_runway, terminal_stages = self._room0_new_airport_unlock_state(profile_id, r0_rows)
        if not has_runway:
            return {"spawned": [], "upgraded": []}

        existing_by_base: dict[str, list[sqlite3.Row]] = {}
        occupied_coords: set[tuple[int, int]] = set()
        for row in r0_rows:
            occupied_coords.add((int(row["x"]), int(row["y"])))
            base = self._ROOM0_NEW_AIRPORT_PLANE_ALL_TYPES_TO_BASE.get(str(row["type_name"]))
            if base:
                existing_by_base.setdefault(base, []).append(row)

        applied_keys = {
            str(r["migration_key"])
            for r in self._conn.execute(
                "SELECT migration_key FROM applied_migrations "
                "WHERE profile_id = ? AND migration_key LIKE ?",
                (profile_id, f"{self._ROOM0_NEW_AIRPORT_PLANE_MIGRATION_PREFIX}%"),
            ).fetchall()
        }

        spawned: list[str] = []
        upgraded: list[str] = []
        for base, sx, sy, term_prefix, min_stage in self._ROOM0_NEW_AIRPORT_PLANE_SLOTS:
            term_stage = terminal_stages.get(term_prefix, 0)
            stage5_type = f"{base}_stage5"
            mig_key = f"{self._ROOM0_NEW_AIRPORT_PLANE_MIGRATION_PREFIX}{base}"
            existing = existing_by_base.get(base, [])

            if existing:
                has_busy_upgradeable = False
                for row in existing:
                    tname = str(row["type_name"])
                    if tname == stage5_type:
                        continue
                    min_buildsite_stage = 2 if base.startswith("business_jet") else 1
                    if term_stage < min_buildsite_stage:
                        has_busy_upgradeable = True
                        continue
                    is_busy = (
                        str(row["object_state"]) != "2"
                        or bool(str(row["contract_id"] or "").strip())
                        or int(row["process_end_ms"] or 0) > 0
                    )
                    if is_busy:
                        has_busy_upgradeable = True
                        continue
                    self._conn.execute(
                        "UPDATE objects SET type_name = ?, level = 6, rotation = 0, object_state = '2', "
                        "input_fill = NULL, output_fill = NULL, contract_id = NULL, process_end_ms = 0 "
                        "WHERE profile_id = ? AND object_id = ?",
                        (stage5_type, profile_id, str(row["object_id"])),
                    )
                    upgraded.append(stage5_type)
                if not has_busy_upgradeable and mig_key not in applied_keys:
                    self.mark_migration_applied(profile_id, mig_key)
                    applied_keys.add(mig_key)
                continue

            if term_stage < min_stage or mig_key in applied_keys or (sx, sy) in occupied_coords:
                continue
            if self.mark_migration_applied(profile_id, mig_key):
                applied_keys.add(mig_key)
                new_oid = self.allocate_object_id(profile_id)
                self.upsert_object(
                    profile_id,
                    new_oid,
                    type_name=stage5_type,
                    x=sx,
                    y=sy,
                    room_id=0,
                    rotation=0,
                    level=6,
                    object_state="2",
                )
                occupied_coords.add((sx, sy))
                spawned.append(stage5_type)

        return {"spawned": spawned, "upgraded": upgraded}

    def promote_idle_room0_new_airport_plane(
        self, profile_id: str, object_id: str
    ) -> str | None:
        """Promote a newly idle Room-0 non-maxed New Airport plane to stage5 if unlocked."""
        row = self.get_object(profile_id, object_id)
        if row is None or int(row["room_id"]) != 0:
            return None
        if (
            str(row["object_state"]) != "2"
            or bool(str(row["contract_id"] or "").strip())
            or int(row["process_end_ms"] or 0) > 0
        ):
            return None
        tname = str(row["type_name"])
        base = self.new_airport_plane_base(tname)
        if not base or not self.is_room0_new_airport_plane_unlocked(
            profile_id, tname, require_place_stage=False
        ):
            return None
        stage5_type = f"{base}_stage5"
        self._conn.execute(
            "UPDATE objects SET type_name = ?, level = 6, rotation = 0, object_state = '2', "
            "input_fill = NULL, output_fill = NULL, contract_id = NULL, process_end_ms = 0 "
            "WHERE profile_id = ? AND object_id = ?",
            (stage5_type, profile_id, object_id),
        )
        self.mark_migration_applied(
            profile_id, f"{self._ROOM0_NEW_AIRPORT_PLANE_MIGRATION_PREFIX}{base}"
        )
        return stage5_type

    def migrate_legacy_unsupported_objects(
        self, profile_id: str, *, catalog: Any | None = None
    ) -> dict[str, int]:
        """Idempotently replace saved post-4.07 map stubs with classic 4.07 equivalents.

        - Migrates persisted `project_buildsite_base` infrastructure (e.g.
          `hpc_hydroelectric_buildsite` -> `hps_buildsite`) on Room 0, deleting
          duplicates if the classic landmark is already built.
        - Removes dead post-4.07 auto-spawned stubs with no 4.07 equivalent
          (`craft_materials_shed_stage*`, `train_platform`, `truck_station`).
        - Relocates shifted classic landmarks (e.g. `airport_terminal_stage1` from
          `(37, 78)` back to `(37, 72)`).
        - Preserves placed `residential_building_base` / `commercial_building_base`
          objects (e.g. `apartments_honeycomb_stage1`), priming `output_fill` on
          idle `state='2'` compat houses so their population bubble works immediately.
        """
        rows = self._conn.execute(
            "SELECT object_id, type_name, x, y, rotation, object_state, output_fill, process_end_ms "
            "FROM objects WHERE profile_id = ? AND room_id = 0",
            (profile_id,),
        ).fetchall()
        existing_types = [str(r["type_name"]) for r in rows]
        migrated = 0
        removed = 0
        for row in rows:
            oid = str(row["object_id"])
            tname = str(row["type_name"])
            if (
                tname == SHIP_RESCUE_LIGHTHOUSE
                and ((row["x"], row["y"]) != SHIP_RESCUE_LIGHTHOUSE_TILE or row["rotation"])
                and self.ship_rescue_lighthouse_site_is_free(profile_id, moving_id=oid)
            ):
                x, y = SHIP_RESCUE_LIGHTHOUSE_TILE
                self.update_object(profile_id, oid, x=x, y=y, rotation=0)
                migrated += 1
            if any(tname == p or tname.startswith(p) for p in self._LEGACY_DEAD_OBJECT_PREFIXES):
                self._conn.execute(
                    "DELETE FROM objects WHERE profile_id = ? AND object_id = ?",
                    (profile_id, oid),
                )
                removed += 1
                continue
            matched_infra = False
            for legacy_prefixes, target_type, tx, ty, classic_prefixes in self._LEGACY_CLASSIC_INFRA_MIGRATIONS:
                if any(tname == p or tname.startswith(p) for p in legacy_prefixes):
                    matched_infra = True
                    already_has_classic = any(
                        any(et == cp or et.startswith(cp) for cp in classic_prefixes)
                        for et in existing_types
                    )
                    if already_has_classic:
                        self._conn.execute(
                            "DELETE FROM objects WHERE profile_id = ? AND object_id = ?",
                            (profile_id, oid),
                        )
                        removed += 1
                    else:
                        self._conn.execute(
                            "UPDATE objects SET type_name = ?, x = ?, y = ?, object_state = '2', "
                            "input_fill = NULL, output_fill = NULL, contract_id = NULL, process_end_ms = 0 "
                            "WHERE profile_id = ? AND object_id = ?",
                            (target_type, tx, ty, profile_id, oid),
                        )
                        existing_types.append(target_type)
                        migrated += 1
                    break
            if not matched_infra:
                ox_cur = int(row["x"])
                oy_cur = int(row["y"])
                for coord_types, old_x, old_y, new_x, new_y in self._LEGACY_CLASSIC_COORD_MIGRATIONS:
                    if tname in coord_types and ox_cur == old_x and oy_cur == old_y:
                        self._conn.execute(
                            "UPDATE objects SET x = ?, y = ? WHERE profile_id = ? AND object_id = ?",
                            (new_x, new_y, profile_id, oid),
                        )
                        migrated += 1
                        break
            if (
                not matched_infra
                and catalog is not None
                and catalog.superclass(tname) == "residential_building_base"
                and str(row["object_state"]) == "2"
                and int(row["output_fill"] or 0) <= 0
                and int(row["process_end_ms"] or 0) <= 0
            ):
                pop_inc = max(1, int(catalog.get_item(tname).get("population_increase") or 150))
                self._conn.execute(
                    "UPDATE objects SET output_fill = ? WHERE profile_id = ? AND object_id = ?",
                    (pop_inc, profile_id, oid),
                )
                migrated += 1
        if catalog is not None and hasattr(catalog, "is_building_reward"):
            migrated += self._backfill_missed_quest_reward_buildings(profile_id, catalog)
        if self.mark_migration_applied(profile_id, "room1_prebuilt_railroads_v1"):
            r1_rail_rows = self._conn.execute(
                "SELECT object_id, type_name FROM objects WHERE profile_id = ? AND room_id = 1",
                (profile_id,),
            ).fetchall()
            stale_ids = [
                str(r["object_id"])
                for r in r1_rail_rows
                if str(r["type_name"]) in self._ROOM1_PREBUILT_RAILROAD_LEGACY_TYPES
            ]
            if stale_ids:
                placeholders = ",".join("?" for _ in stale_ids)
                self._conn.execute(
                    f"DELETE FROM objects WHERE profile_id = ? AND room_id = 1 AND object_id IN ({placeholders})",
                    (profile_id, *stale_ids),
                )
                removed += len(stale_ids)
        if self.mark_migration_applied(profile_id, "room0_prebuilt_beltway_roads_v1"):
            r0_bw_rows = self._conn.execute(
                "SELECT object_id, type_name FROM objects WHERE profile_id = ? AND room_id = 0",
                (profile_id,),
            ).fetchall()
            stale_bw_ids = [
                str(r["object_id"])
                for r in r0_bw_rows
                if str(r["type_name"]) in self._ROOM0_PREBUILT_BELTWAY_ROAD_LEGACY_TYPES
            ]
            if stale_bw_ids:
                placeholders = ",".join("?" for _ in stale_bw_ids)
                self._conn.execute(
                    f"DELETE FROM objects WHERE profile_id = ? AND room_id = 0 AND object_id IN ({placeholders})",
                    (profile_id, *stale_bw_ids),
                )
                removed += len(stale_bw_ids)
        profile_row = self.get_profile(profile_id)
        if (
            profile_row is not None
            and int(profile_row["level"]) >= self._ROOM0_PIPELINE_UNLOCK_LEVEL
            and self.mark_migration_applied(profile_id, "room0_prebuilt_pipeline_stage3_v1")
        ):
            r0_by_pos: dict[tuple[int, int], list[tuple[str, str]]] = {}
            for r0 in self._conn.execute(
                "SELECT object_id, type_name, x, y FROM objects WHERE profile_id = ? AND room_id = 0",
                (profile_id,),
            ).fetchall():
                r0_by_pos.setdefault((int(r0["x"]), int(r0["y"])), []).append(
                    (str(r0["object_id"]), str(r0["type_name"]))
                )
            for px, py, stage3_type in self._ROOM0_PREBUILT_PIPELINE_STAGE3_TILES:
                existing = r0_by_pos.get((px, py))
                if not existing:
                    new_oid = self.allocate_object_id(profile_id)
                    self.upsert_object(
                        profile_id,
                        new_oid,
                        type_name=stage3_type,
                        x=px,
                        y=py,
                        room_id=0,
                        rotation=0,
                        object_state="2",
                    )
                    migrated += 1
                    continue
                for oid, tname in existing:
                    if tname in self._ROOM0_PIPELINE_UPGRADEABLE_TYPES:
                        self._conn.execute(
                            "UPDATE objects SET type_name = ?, rotation = 0, object_state = '2', "
                            "input_fill = NULL, output_fill = NULL, contract_id = NULL, process_end_ms = 0 "
                            "WHERE profile_id = ? AND object_id = ?",
                            (stage3_type, profile_id, oid),
                        )
                        migrated += 1
        plane_mig = self.ensure_room0_new_airport_planes_maxed(profile_id)
        migrated += len(plane_mig["spawned"]) + len(plane_mig["upgraded"])
        phantom_removed, _ = self.cleanup_phantom_automate_objects(profile_id, catalog=catalog)
        removed += phantom_removed
        if migrated or removed:
            self.bump_version(profile_id)
        return {"migrated": migrated, "removed": removed}

    def _backfill_missed_quest_reward_buildings(self, profile_id: str, catalog: Any) -> int:
        """One-shot idempotent backfill for completed quests whose building reward was previously omitted.

        Only fires for quests that (a) have `status='completed'`, (b) were
        recorded in `legacy_cmd_log` via `quest_complete` WITHOUT the building
        reward in `result_json["rewards"]`, (c) are absent from both `inventory`
        and `objects`, and (d) have not yet been recorded in `applied_migrations`.
        """
        completed_rows = self._conn.execute(
            "SELECT quest_id FROM quests WHERE profile_id = ? AND status = 'completed'",
            (profile_id,),
        ).fetchall()
        if not completed_rows:
            return 0
        applied_keys = {
            str(r["migration_key"])
            for r in self._conn.execute(
                "SELECT migration_key FROM applied_migrations WHERE profile_id = ?",
                (profile_id,),
            ).fetchall()
        }
        logged_rewards_by_qid: dict[str, set[str]] = {}
        for lr in self._conn.execute(
            "SELECT result_json FROM legacy_cmd_log WHERE profile_id = ? AND command = 'quest_complete'",
            (profile_id,),
        ).fetchall():
            try:
                payload = json.loads(lr["result_json"] or "{}")
            except json.JSONDecodeError:
                continue
            lqid = str(payload.get("quest_id") or "").strip()
            if not lqid:
                continue
            rew_map = payload.get("rewards")
            keys = set(rew_map.keys()) if isinstance(rew_map, dict) else set()
            logged_rewards_by_qid.setdefault(lqid, set()).update(keys)
        if not logged_rewards_by_qid:
            return 0

        existing_map_types = {
            str(r["type_name"])
            for r in self._conn.execute(
                "SELECT DISTINCT type_name FROM objects WHERE profile_id = ?",
                (profile_id,),
            ).fetchall()
        }
        existing_barn_types = {
            str(r["item_type"])
            for r in self._conn.execute(
                "SELECT item_type FROM inventory WHERE profile_id = ? AND quantity > 0",
                (profile_id,),
            ).fetchall()
        }
        profile = self.require_profile(profile_id)
        now_sec = int(profile["logical_time"] or 0)
        granted = 0
        for row in completed_rows:
            qid = str(row["quest_id"] or "").strip()
            if not qid or qid not in logged_rewards_by_qid:
                continue
            logged_keys = logged_rewards_by_qid[qid]
            cur_rewards = catalog.quest_rewards(qid)
            for iname, qty in cur_rewards.items():
                if qty <= 0 or not catalog.is_building_reward(iname):
                    continue
                if iname in logged_keys:
                    continue
                mkey = f"quest_reward_backfill:{qid}:{iname}"
                if mkey in applied_keys:
                    continue
                if iname not in existing_barn_types and iname not in existing_map_types:
                    self.add_barn_item(profile_id, iname, qty, now_sec=now_sec)
                    existing_barn_types.add(iname)
                    granted += 1
                self._conn.execute(
                    "INSERT OR IGNORE INTO applied_migrations(profile_id, migration_key, applied_at) "
                    "VALUES (?, ?, ?)",
                    (profile_id, mkey, now_sec),
                )
                applied_keys.add(mkey)
        return granted

    def mark_migration_applied(self, profile_id: str, migration_key: str) -> bool:
        """Record a profile migration in the caller's transaction, returning whether it is new."""
        result = self._conn.execute(
            "INSERT OR IGNORE INTO applied_migrations(profile_id, migration_key, applied_at) "
            "SELECT profile_id, ?, logical_time FROM profiles WHERE profile_id = ?",
            (migration_key, profile_id),
        )
        return result.rowcount == 1

    def upsert_object(
        self,
        profile_id: str,
        object_id: str,
        *,
        type_name: str,
        x: int,
        y: int,
        room_id: int = 0,
        level: int = 1,
        object_state: str = "2",
        rotation: int = 0,
        output_fill: str | int | None = None,
        input_fill: str | int | None = None,
        process_end_ms: int = 0,
        contract_id: str | None = None,
        extra_attrs: dict[str, Any] | None = None,
    ) -> None:
        extra_json = json.dumps(extra_attrs or {}, ensure_ascii=False, sort_keys=True)
        in_val = None if input_fill is None else str(input_fill)
        self._conn.execute(
            "INSERT OR REPLACE INTO objects("
            "profile_id, object_id, room_id, type_name, x, y, level, object_state, "
            "rotation, output_fill, input_fill, process_end_ms, contract_id, extra_attrs_json"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                profile_id,
                object_id,
                int(room_id),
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
            "room_id",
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
        clean_type = str(item_type or "").strip()
        if not clean_type or clean_type in CURRENCY_BARN_KEYS:
            return 0
        if delta <= 0:
            row = self.get_barn_item(profile_id, clean_type)
            return int(row["quantity"]) if row else 0
        existing = self.get_barn_item(profile_id, clean_type)
        if existing is None:
            barn_id = self.allocate_barn_id(profile_id)
            self._conn.execute(
                "INSERT INTO inventory(profile_id, item_type, quantity, barn_id, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (profile_id, clean_type, delta, barn_id, now_sec),
            )
            return delta
        new_qty = int(existing["quantity"]) + delta
        barn_id = existing["barn_id"] or self.allocate_barn_id(profile_id)
        self._conn.execute(
            "UPDATE inventory SET quantity = ?, barn_id = ?, updated_at = ? "
            "WHERE profile_id = ? AND item_type = ?",
            (new_qty, barn_id, now_sec or int(existing["updated_at"] or 0), profile_id, clean_type),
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
            tname = str(row["item_type"] or "").strip()
            if not tname or tname in CURRENCY_BARN_KEYS:
                continue
            out.append(
                {
                    "type_name": tname,
                    "quantity": int(row["quantity"]),
                    "id": int(row["barn_id"] or idx),
                    "updated_at": int(row["updated_at"] or 0),
                }
            )
        return out

    # ------------------------------------------------------------------
    # Rooms, Territory Bounds & Unlocks
    # ------------------------------------------------------------------

    def ensure_room_states(self, profile_id: str) -> None:
        profile = self.require_profile(profile_id)
        player_level = int(profile["level"])
        existing = {
            int(row["room_id"])
            for row in self._conn.execute(
                "SELECT room_id FROM room_states WHERE profile_id = ?", (profile_id,)
            ).fetchall()
        }
        for rid, spec in ROOM_DEFAULTS.items():
            if rid in existing:
                continue
            unlocked = 1 if (spec["unlocked_default"] or player_level >= int(spec["unlock_level"])) else 0
            seeded = 1 if rid == 0 else 0
            self._conn.execute(
                "INSERT INTO room_states("
                "profile_id, room_id, unlocked, seeded, zero_x, zero_y, size_x, size_y, bounds_json"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    profile_id,
                    rid,
                    unlocked,
                    seeded,
                    int(spec["zero_x"]),
                    int(spec["zero_y"]),
                    int(spec["size_x"]),
                    int(spec["size_y"]),
                    json.dumps(spec["bounds"], ensure_ascii=False, separators=(",", ":")),
                ),
            )
            if unlocked and spec.get("lock_item"):
                self.add_unlocked_item(profile_id, str(spec["lock_item"]))

    def sync_level_room_unlocks(self, profile_id: str, level: int) -> list[int]:
        self.ensure_room_states(profile_id)
        newly_unlocked: list[int] = []
        for rid, spec in ROOM_DEFAULTS.items():
            if rid == 0:
                continue
            if level >= int(spec["unlock_level"]):
                row = self.get_room_state(profile_id, rid)
                if not row["unlocked"]:
                    self.mark_room_unlocked(profile_id, rid)
                    newly_unlocked.append(rid)
        return newly_unlocked

    def get_room_state(self, profile_id: str, room_id: int) -> dict[str, Any]:
        self.ensure_room_states(profile_id)
        rid = int(room_id)
        row = self._conn.execute(
            "SELECT * FROM room_states WHERE profile_id = ? AND room_id = ?",
            (profile_id, rid),
        ).fetchone()
        if row is None:
            spec = ROOM_DEFAULTS.get(rid) or ROOM_DEFAULTS[0]
            self._conn.execute(
                "INSERT OR IGNORE INTO room_states("
                "profile_id, room_id, unlocked, seeded, zero_x, zero_y, size_x, size_y, bounds_json"
                ") VALUES (?, ?, 1, 0, ?, ?, ?, ?, ?)",
                (
                    profile_id,
                    rid,
                    int(spec["zero_x"]),
                    int(spec["zero_y"]),
                    int(spec["size_x"]),
                    int(spec["size_y"]),
                    json.dumps(spec["bounds"], ensure_ascii=False, separators=(",", ":")),
                ),
            )
            row = self._conn.execute(
                "SELECT * FROM room_states WHERE profile_id = ? AND room_id = ?",
                (profile_id, rid),
            ).fetchone()
        return self._room_state_row_to_dict(row)

    def list_room_states(self, profile_id: str) -> dict[int, dict[str, Any]]:
        self.ensure_room_states(profile_id)
        rows = self._conn.execute(
            "SELECT * FROM room_states WHERE profile_id = ? ORDER BY room_id",
            (profile_id,),
        ).fetchall()
        return {int(row["room_id"]): self._room_state_row_to_dict(row) for row in rows}

    @staticmethod
    def _room_state_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "room_id": int(row["room_id"]),
            "unlocked": bool(row["unlocked"]),
            "seeded": bool(row["seeded"]),
            "zero_x": int(row["zero_x"]),
            "zero_y": int(row["zero_y"]),
            "size_x": int(row["size_x"]),
            "size_y": int(row["size_y"]),
            "bounds": json.loads(row["bounds_json"] or "{}"),
        }

    def update_room_bounds(
        self,
        profile_id: str,
        room_id: int,
        *,
        zero_x: int,
        zero_y: int,
        size_x: int,
        size_y: int,
        bounds: dict[str, dict[str, int]],
    ) -> dict[str, Any]:
        self.get_room_state(profile_id, room_id)
        self._conn.execute(
            "UPDATE room_states SET zero_x = ?, zero_y = ?, size_x = ?, size_y = ?, bounds_json = ? "
            "WHERE profile_id = ? AND room_id = ?",
            (
                int(zero_x),
                int(zero_y),
                int(size_x),
                int(size_y),
                json.dumps(bounds, ensure_ascii=False, separators=(",", ":")),
                profile_id,
                int(room_id),
            ),
        )
        return self.get_room_state(profile_id, room_id)

    def mark_room_unlocked(self, profile_id: str, room_id: int) -> None:
        self.get_room_state(profile_id, room_id)
        self._conn.execute(
            "UPDATE room_states SET unlocked = 1 WHERE profile_id = ? AND room_id = ?",
            (profile_id, int(room_id)),
        )
        spec = ROOM_DEFAULTS.get(int(room_id))
        if spec and spec.get("lock_item"):
            self.add_unlocked_item(profile_id, str(spec["lock_item"]))

    def mark_room_seeded(self, profile_id: str, room_id: int) -> None:
        self.get_room_state(profile_id, room_id)
        self._conn.execute(
            "UPDATE room_states SET seeded = 1 WHERE profile_id = ? AND room_id = ?",
            (profile_id, int(room_id)),
        )

    def set_active_room(self, profile_id: str, room_id: int) -> None:
        self._conn.execute(
            "UPDATE profiles SET active_room_id = ? WHERE profile_id = ?",
            (int(room_id), profile_id),
        )

    def list_unlocked_items(self, profile_id: str) -> list[str]:
        profile = self.require_profile(profile_id)
        raw = json.loads(profile["unlocked_items_json"] or "[]")
        return [str(x) for x in raw if str(x).strip()] if isinstance(raw, list) else []

    def add_unlocked_item(self, profile_id: str, item_name: str) -> list[str]:
        name = str(item_name or "").strip()
        items = self.list_unlocked_items(profile_id)
        if name and name not in items:
            items.append(name)
            self._conn.execute(
                "UPDATE profiles SET unlocked_items_json = ? WHERE profile_id = ?",
                (json.dumps(items, ensure_ascii=False), profile_id),
            )
        return items

    # ------------------------------------------------------------------
    # Gifts, Wish List & Solo NPCs
    # ------------------------------------------------------------------

    def allocate_gift_id(self, profile_id: str) -> int:
        profile = self.require_profile(profile_id)
        next_id = int(profile["next_gift_id"] or DEFAULT_NEXT_GIFT_ID)
        self._conn.execute(
            "UPDATE profiles SET next_gift_id = ? WHERE profile_id = ?",
            (next_id + 1, profile_id),
        )
        return next_id

    def add_gift(
        self,
        profile_id: str,
        from_user_id: str,
        item_type: str,
        quantity: int = 1,
        *,
        is_new: bool = True,
        created_at: int = 0,
    ) -> int:
        gid = self.allocate_gift_id(profile_id)
        self._conn.execute(
            "INSERT INTO gifts(profile_id, gift_id, from_user_id, item_type, quantity, is_new, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (profile_id, gid, str(from_user_id), str(item_type), max(1, int(quantity)), 1 if is_new else 0, int(created_at)),
        )
        return gid

    def get_gift(self, profile_id: str, gift_id: int) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT * FROM gifts WHERE profile_id = ? AND gift_id = ?",
            (profile_id, int(gift_id)),
        ).fetchone()

    def list_gifts(self, profile_id: str) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT gift_id, from_user_id, item_type, quantity, is_new, created_at "
            "FROM gifts WHERE profile_id = ? AND quantity > 0 ORDER BY gift_id",
            (profile_id,),
        ).fetchall()
        return [
            {
                "gift_id": int(r["gift_id"]),
                "from_user_id": str(r["from_user_id"]),
                "item_type": str(r["item_type"]),
                "quantity": int(r["quantity"]),
                "is_new": bool(r["is_new"]),
                "created_at": int(r["created_at"]),
            }
            for r in rows
        ]

    def consume_gift(self, profile_id: str, gift_id: int, quantity: int = 1) -> sqlite3.Row | None:
        row = self.get_gift(profile_id, gift_id)
        if row is None:
            return None
        rem = int(row["quantity"]) - max(1, int(quantity))
        if rem <= 0:
            self._conn.execute(
                "DELETE FROM gifts WHERE profile_id = ? AND gift_id = ?",
                (profile_id, int(gift_id)),
            )
        else:
            self._conn.execute(
                "UPDATE gifts SET quantity = ?, is_new = 0 WHERE profile_id = ? AND gift_id = ?",
                (rem, profile_id, int(gift_id)),
            )
        return row

    def clear_all_gifts(self, profile_id: str) -> list[dict[str, Any]]:
        gifts = self.list_gifts(profile_id)
        self._conn.execute("DELETE FROM gifts WHERE profile_id = ?", (profile_id,))
        return gifts

    def get_wish_list(self, profile_id: str) -> list[str]:
        profile = self.require_profile(profile_id)
        raw = json.loads(profile["wish_list_json"] or "[]")
        return [str(x) for x in raw if str(x).strip()] if isinstance(raw, list) else []

    def set_wish_list(self, profile_id: str, items: list[str]) -> list[str]:
        deduped: list[str] = []
        for item in items:
            s = str(item or "").strip()
            if s and s not in deduped:
                deduped.append(s)
        deduped = deduped[:20]
        self._conn.execute(
            "UPDATE profiles SET wish_list_json = ? WHERE profile_id = ?",
            (json.dumps(deduped, ensure_ascii=False), profile_id),
        )
        return deduped

    def set_last_daily_gift_day(self, profile_id: str, day_key: str) -> None:
        self._conn.execute(
            "UPDATE profiles SET last_daily_gift_day = ? WHERE profile_id = ?",
            (str(day_key), profile_id),
        )

    def count_npc_relations(self, profile_id: str) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) AS c FROM npc_relations WHERE profile_id = ?",
            (profile_id,),
        ).fetchone()
        return int(row["c"]) if row is not None else 0

    def ensure_solo_npcs(self, profile_id: str) -> None:
        existing = {
            row["npc_id"]
            for row in self._conn.execute(
                "SELECT npc_id FROM npc_relations WHERE profile_id = ?", (profile_id,)
            ).fetchall()
        }
        for npc in SOLO_NPC_ROSTER:
            if npc["npc_id"] not in existing:
                self._conn.execute(
                    "INSERT INTO npc_relations(profile_id, npc_id, visits, gifts_sent) VALUES (?, ?, 0, 0)",
                    (profile_id, npc["npc_id"]),
                )

    def record_npc_ask(self, profile_id: str, npc_id: str, day_key: str, now_sec: int) -> bool:
        row = self._conn.execute(
            "SELECT daily_ask_day, asked_today FROM npc_relations WHERE profile_id = ? AND npc_id = ?",
            (profile_id, npc_id),
        ).fetchone()
        if row is None:
            return False
        if str(row["daily_ask_day"] or "") == day_key and int(row["asked_today"] or 0) > 0:
            return False
        self._conn.execute(
            "UPDATE npc_relations SET daily_ask_day = ?, asked_today = 1, last_interaction_at = ? "
            "WHERE profile_id = ? AND npc_id = ?",
            (day_key, now_sec, profile_id, npc_id),
        )
        return True

    # ------------------------------------------------------------------
    # Payments Idempotency Log
    # ------------------------------------------------------------------

    def has_payment_tx(self, profile_id: str, transaction_id: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM payments_log WHERE profile_id = ? AND transaction_id = ?",
            (profile_id, str(transaction_id)),
        ).fetchone()
        return row is not None

    def record_payment_tx(
        self,
        profile_id: str,
        transaction_id: str,
        product_id: str,
        coins_delta: int,
        gold_delta: int,
        created_at: int,
    ) -> None:
        self._conn.execute(
            "INSERT OR IGNORE INTO payments_log("
            "profile_id, transaction_id, product_id, coins_delta, gold_delta, created_at"
            ") VALUES (?, ?, ?, ?, ?, ?)",
            (profile_id, str(transaction_id), str(product_id), int(coins_delta), int(gold_delta), int(created_at)),
        )

    # ------------------------------------------------------------------
    # Quests, NPCs & Command Logs
    # ------------------------------------------------------------------

    def accept_quest(
        self,
        profile_id: str,
        quest_id: str,
        now_sec: int,
        *,
        allow_restart: bool = False,
    ) -> bool:
        if allow_restart:
            row = self._conn.execute(
                "SELECT status FROM quests WHERE profile_id = ? AND quest_id = ?",
                (profile_id, quest_id),
            ).fetchone()
            if row is not None:
                if str(row["status"]) != "completed":
                    return False
                self._conn.execute(
                    "UPDATE quests SET status = 'active', counters_json = '{}', "
                    "updated_at = ?, started_at = ?, completed_at = 0 "
                    "WHERE profile_id = ? AND quest_id = ?",
                    (now_sec, now_sec, profile_id, quest_id),
                )
                return True
        result = self._conn.execute(
            "INSERT INTO quests(profile_id, quest_id, status, counters_json, updated_at, started_at, completed_at, quest_order) "
            "VALUES (?, ?, 'active', '{}', ?, ?, 0, -1) "
            "ON CONFLICT(profile_id, quest_id) DO NOTHING",
            (profile_id, quest_id, now_sec, now_sec),
        )
        return result.rowcount > 0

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
            "INSERT INTO quests(profile_id, quest_id, status, counters_json, updated_at, started_at, completed_at, quest_order) "
            "VALUES (?, ?, 'active', ?, ?, ?, 0, -1) "
            "ON CONFLICT(profile_id, quest_id) DO UPDATE SET counters_json = excluded.counters_json, "
            "updated_at = excluded.updated_at",
            (profile_id, quest_id, json.dumps(counters, sort_keys=True), now_sec, now_sec),
        )
        return counters[counter]

    def complete_quest(
        self,
        profile_id: str,
        quest_id: str,
        now_sec: int,
        *,
        repeatable: bool = False,
    ) -> bool:
        """Mark `quest_id` completed, returning `True` on first completion (or any completion when `repeatable=True`)."""
        row = self._conn.execute(
            "SELECT status, completed_at, updated_at FROM quests WHERE profile_id = ? AND quest_id = ?",
            (profile_id, quest_id),
        ).fetchone()
        if row is not None and str(row["status"]) == "completed":
            if not repeatable:
                if int(row["completed_at"] or 0) <= 0:
                    backfill_ts = int(row["updated_at"] or 0) or now_sec
                    self._conn.execute(
                        "UPDATE quests SET completed_at = ? WHERE profile_id = ? AND quest_id = ?",
                        (backfill_ts, profile_id, quest_id),
                    )
                return False
            self._conn.execute(
                "UPDATE quests SET status = 'completed', counters_json = '{}', "
                "updated_at = ?, completed_at = ? WHERE profile_id = ? AND quest_id = ?",
                (now_sec, now_sec, profile_id, quest_id),
            )
            return True
        if repeatable:
            self._conn.execute(
                "INSERT INTO quests(profile_id, quest_id, status, counters_json, updated_at, started_at, completed_at, quest_order) "
                "VALUES (?, ?, 'completed', '{}', ?, ?, ?, -1) "
                "ON CONFLICT(profile_id, quest_id) DO UPDATE SET "
                "status = 'completed', "
                "counters_json = '{}', "
                "updated_at = excluded.updated_at, "
                "started_at = CASE WHEN quests.started_at > 0 THEN quests.started_at ELSE excluded.started_at END, "
                "completed_at = excluded.completed_at",
                (profile_id, quest_id, now_sec, now_sec, now_sec),
            )
            return True
        self._conn.execute(
            "INSERT INTO quests(profile_id, quest_id, status, counters_json, updated_at, started_at, completed_at, quest_order) "
            "VALUES (?, ?, 'completed', '{}', ?, ?, ?, -1) "
            "ON CONFLICT(profile_id, quest_id) DO UPDATE SET "
            "status = 'completed', "
            "updated_at = excluded.updated_at, "
            "started_at = CASE WHEN quests.started_at > 0 THEN quests.started_at ELSE excluded.started_at END, "
            "completed_at = excluded.completed_at",
            (profile_id, quest_id, now_sec, now_sec, now_sec),
        )
        return True

    def reject_quest(self, profile_id: str, quest_id: str) -> bool:
        cur = self._conn.execute(
            "DELETE FROM quests WHERE profile_id = ? AND quest_id = ? AND status != 'completed'",
            (profile_id, quest_id),
        )
        return cur.rowcount > 0

    def set_quest_orders(self, profile_id: str, orders: dict[str, int], now_sec: int) -> int:
        updated = 0
        for qid, order_val in orders.items():
            clean_id = str(qid).strip()
            if not clean_id:
                continue
            self._conn.execute(
                "INSERT INTO quests(profile_id, quest_id, status, counters_json, updated_at, started_at, completed_at, quest_order) "
                "VALUES (?, ?, 'active', '{}', ?, ?, 0, ?) "
                "ON CONFLICT(profile_id, quest_id) DO UPDATE SET quest_order = excluded.quest_order",
                (profile_id, clean_id, now_sec, now_sec, int(order_val)),
            )
            updated += 1
        return updated

    def legacy_cmd_result(
        self, profile_id: str, session_epoch: int, cmd_id: int
    ) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT result_json FROM legacy_cmd_log WHERE profile_id = ? AND session_epoch = ? AND cmd_id = ?",
            (profile_id, session_epoch, cmd_id),
        ).fetchone()
        return json.loads(row["result_json"]) if row is not None else None

    def legacy_placement_results(
        self, profile_id: str, session_epoch: int
    ) -> Iterator[tuple[int, dict[str, Any]]]:
        rows = self._conn.execute(
            "SELECT cmd_id, result_json FROM legacy_cmd_log "
            "WHERE profile_id = ? AND session_epoch = ? "
            "AND command IN ('create', 'mass_create', 'receive_item_from_barn', "
            "'move_from_barn', 'move_from_shed')",
            (profile_id, session_epoch),
        )
        for row in rows:
            yield int(row["cmd_id"]), json.loads(row["result_json"])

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
    # Transport Vehicles (`buses2`, `train`, `gambling_train`, `mining_trains`)
    # ------------------------------------------------------------------

    def alloc_transport_vehicle_id(self, profile_id: str, xml_node: str) -> int:
        row = self._conn.execute(
            "SELECT id_seq FROM transport_sequences WHERE profile_id = ? AND xml_node = ?",
            (profile_id, xml_node),
        ).fetchone()
        if row is None:
            vid = 1
            self._conn.execute(
                "INSERT INTO transport_sequences(profile_id, xml_node, id_seq) VALUES (?, ?, ?)",
                (profile_id, xml_node, 2),
            )
            return vid
        vid = max(1, int(row["id_seq"]))
        self._conn.execute(
            "UPDATE transport_sequences SET id_seq = ? WHERE profile_id = ? AND xml_node = ?",
            (vid + 1, profile_id, xml_node),
        )
        return vid

    def insert_transport_vehicle(
        self,
        profile_id: str,
        xml_node: str,
        station_id: str,
        *,
        type_name: str,
        item_id: int,
        vehicle_id: int | None = None,
        state: int = TRANSPORT_STATE_WAIT,
        total_time: int = 0,
        materials: dict[str, int] | None = None,
        route: list[Any] | None = None,
    ) -> int:
        if vehicle_id is None or vehicle_id <= 0:
            vid = self.alloc_transport_vehicle_id(profile_id, xml_node)
        else:
            vid = int(vehicle_id)
            row = self._conn.execute(
                "SELECT id_seq FROM transport_sequences WHERE profile_id = ? AND xml_node = ?",
                (profile_id, xml_node),
            ).fetchone()
            if row is None:
                self._conn.execute(
                    "INSERT INTO transport_sequences(profile_id, xml_node, id_seq) VALUES (?, ?, ?)",
                    (profile_id, xml_node, vid + 1),
                )
            elif int(row["id_seq"]) <= vid:
                self._conn.execute(
                    "UPDATE transport_sequences SET id_seq = ? WHERE profile_id = ? AND xml_node = ?",
                    (vid + 1, profile_id, xml_node),
                )
        self._conn.execute(
            "INSERT INTO transport_vehicles("
            "profile_id, xml_node, station_id, vehicle_id, type_name, item_id, state, "
            "cost, total_time, process_end_at, race, resources, repair_count, repair_end_at, "
            "materials_json, route_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, 0, 0, '', 0, 0, ?, ?)",
            (
                profile_id,
                xml_node,
                str(station_id),
                vid,
                type_name,
                int(item_id),
                int(state),
                int(total_time),
                json.dumps(materials or {}, ensure_ascii=False, sort_keys=True),
                json.dumps(route or [], ensure_ascii=False),
            ),
        )
        return vid

    def get_transport_vehicle(
        self,
        profile_id: str,
        station_id: str,
        vehicle_id: int,
        xml_node: str | None = None,
    ) -> sqlite3.Row | None:
        if xml_node:
            return self._conn.execute(
                "SELECT * FROM transport_vehicles "
                "WHERE profile_id = ? AND xml_node = ? AND station_id = ? AND vehicle_id = ?",
                (profile_id, xml_node, str(station_id), int(vehicle_id)),
            ).fetchone()
        return self._conn.execute(
            "SELECT * FROM transport_vehicles "
            "WHERE profile_id = ? AND station_id = ? AND vehicle_id = ?",
            (profile_id, str(station_id), int(vehicle_id)),
        ).fetchone()

    def list_transport_vehicles_for_station(
        self, profile_id: str, station_id: str, xml_node: str | None = None
    ) -> list[sqlite3.Row]:
        if xml_node:
            return self._conn.execute(
                "SELECT * FROM transport_vehicles "
                "WHERE profile_id = ? AND xml_node = ? AND station_id = ? ORDER BY vehicle_id",
                (profile_id, xml_node, str(station_id)),
            ).fetchall()
        return self._conn.execute(
            "SELECT * FROM transport_vehicles "
            "WHERE profile_id = ? AND station_id = ? ORDER BY vehicle_id",
            (profile_id, str(station_id)),
        ).fetchall()

    def list_regional_trains_with_routes(
        self, profile_id: str, *, xml_node: str = "train",
    ) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM transport_vehicles WHERE profile_id = ? AND xml_node = ? "
            "AND route_json != '[]'",
            (profile_id, xml_node),
        ).fetchall()

    def update_transport_vehicle(
        self,
        profile_id: str,
        xml_node: str,
        station_id: str,
        vehicle_id: int,
        **fields: Any,
    ) -> None:
        if not fields:
            return
        allowed = {
            "type_name",
            "item_id",
            "state",
            "cost",
            "total_time",
            "process_end_at",
            "race",
            "resources",
            "cargo_debited",
            "repair_count",
            "repair_end_at",
            "materials_json",
            "route_json",
        }
        assignments = []
        values: list[Any] = []
        for col, val in fields.items():
            if col not in allowed:
                raise ValueError(f"Unsupported transport_vehicles column: {col}")
            assignments.append(f"{col} = ?")
            values.append(val)
        values.extend([profile_id, xml_node, str(station_id), int(vehicle_id)])
        self._conn.execute(
            f"UPDATE transport_vehicles SET {', '.join(assignments)} "
            "WHERE profile_id = ? AND xml_node = ? AND station_id = ? AND vehicle_id = ?",
            tuple(values),
        )

    def delete_transport_vehicle(
        self, profile_id: str, xml_node: str, station_id: str, vehicle_id: int
    ) -> None:
        self._conn.execute(
            "DELETE FROM transport_vehicles "
            "WHERE profile_id = ? AND xml_node = ? AND station_id = ? AND vehicle_id = ?",
            (profile_id, xml_node, str(station_id), int(vehicle_id)),
        )

    def list_due_transport_vehicles(self, profile_id: str, now_sec: int) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM transport_vehicles WHERE profile_id = ? AND ("
            "(state = ? AND process_end_at > 0 AND process_end_at <= ?) OR "
            "(state = ? AND repair_end_at > 0 AND repair_end_at <= ?))",
            (
                profile_id,
                TRANSPORT_STATE_WORK,
                int(now_sec),
                TRANSPORT_STATE_REPAIRING,
                int(now_sec),
            ),
        ).fetchall()

    def build_transport_fleets_payload(
        self,
        profile_id: str,
        now_sec: int,
        objects: Iterable[dict[str, Any] | sqlite3.Row] | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Project transport fleets into exact 4.07 `<country buses2='...'>` JSON format.

        Verified from `libaCity.so` (`0x00752ce0..0x00752fa0`, `0x0154787e`):
        - `total_time`, `process_end`, `time_ro_repair` (note original typo!) are
          in SECONDS (unlike `<field>` object timers which are in ms).
        - The client increments `id_seq` before allocating (`0x00cfa668`).
          SQLite stores the next available ID, so the wire uses that value minus one.
        """
        seqs = {
            str(r["xml_node"]): int(r["id_seq"])
            for r in self._conn.execute(
                "SELECT xml_node, id_seq FROM transport_sequences WHERE profile_id = ?",
                (profile_id,),
            ).fetchall()
        }
        rows = self._conn.execute(
            "SELECT * FROM transport_vehicles WHERE profile_id = ? "
            "ORDER BY xml_node, station_id, vehicle_id",
            (profile_id,),
        ).fetchall()
        fleets: dict[str, dict[str, Any]] = {}
        for xml_node, seq in seqs.items():
            fleets[xml_node] = {"id_seq": max(0, seq - 1), "items": {}, "friends": {}}
        # The local create_bus handler needs the station entry even for its first train.
        if self.catalog is not None and objects is not None:
            for obj in objects:
                type_name = obj["type_name"]
                if not self.catalog.is_regional_station(type_name):
                    continue
                xml_node = self.catalog.transport_xml_node_for(self.catalog.transport_type_for(type_name))
                if xml_node == "buses2":
                    continue
                fleet = fleets.setdefault(xml_node, {"id_seq": 0, "items": {}, "friends": {}})
                fleet["items"][str(obj["object_id"])] = {"list": {}}
        for r in rows:
            xml_node = str(r["xml_node"])
            fleet = fleets.setdefault(
                xml_node,
                {"id_seq": 0, "items": {}, "friends": {}},
            )
            st_id = str(r["station_id"])
            vehicle_id = int(r["vehicle_id"])
            fleet["id_seq"] = max(fleet["id_seq"], vehicle_id)
            vid = str(vehicle_id)
            st_entry = fleet["items"].setdefault(st_id, {"list": {}})
            state = int(r["state"])
            proc_end_at = int(r["process_end_at"] or 0)
            rep_end_at = int(r["repair_end_at"] or 0)
            rem_proc = max(0, proc_end_at - now_sec) if (state == TRANSPORT_STATE_WORK and proc_end_at > 0) else 0
            rem_rep = max(0, rep_end_at - now_sec) if (state == TRANSPORT_STATE_REPAIRING and rep_end_at > 0) else 0
            materials = json.loads(r["materials_json"] or "{}")
            route = json.loads(r["route_json"] or "[]")
            st_entry["list"][vid] = {
                "item_id": int(r["item_id"]),
                "state": state,
                "cost": int(r["cost"] or 0),
                "total_time": int(r["total_time"] or 0),
                "process_end": rem_proc,
                "race": int(r["race"] or 0),
                "resources": str(r["resources"] or ""),
                "repair_count": int(r["repair_count"] or 0),
                "time_ro_repair": rem_rep,
                "materials": materials if isinstance(materials, dict) else {},
                "route": route if isinstance(route, list) else [],
            }
        return fleets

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
        is_legacy_apk = bool(default_city_template and (force_template or profile_id.startswith("apk_")))
        if is_legacy_apk:
            self._seed_profile_from_template(profile_id, default_city_template)
        else:
            for object_id, type_name, x, y in (
                ("seed-log-hut", "log_hut", 46, 50),
                ("seed-bungalow", "bungalow_new", 47, 50),
            ):
                self._conn.execute(
                    "INSERT INTO objects(profile_id, object_id, room_id, type_name, x, y, level, object_state) "
                    "VALUES (?, ?, 0, ?, ?, ?, 1, 'placed')",
                    (profile_id, object_id, type_name, x, y),
                )
        self.ensure_room_states(profile_id)
        if profile_id.startswith("apk_") or force_template:
            self.ensure_solo_npcs(profile_id)
        else:
            for npc_id in NPC_IDS:
                self._conn.execute(
                    "INSERT INTO npc_relations(profile_id, npc_id, visits, gifts_sent) VALUES (?, ?, 0, 0)",
                    (profile_id, npc_id),
                )

    def _seed_profile_from_template(self, profile_id: str, template_xml: bytes) -> None:
        root = ET.fromstring(template_xml.decode("utf-8"))
        profile = self.require_profile(profile_id)
        now_ms = int(profile["logical_time"]) * 1000
        tpl_level = safe_int(root.attrib.get("level"), DEFAULT_LEVEL)
        tpl_auto = max(0, safe_int(root.attrib.get("auto"), 0))
        self._conn.execute(
            "UPDATE profiles SET level = ?, rewarded_level = ?, exp = ?, current_level_exp = ?, next_level_exp = ?, "
            "gold = ?, coins = ?, population = ?, max_population = ?, tax = ?, "
            "respect = ?, respect_level = ?, auto_operations = ?, auto_initialized = ? WHERE profile_id = ?",
            (
                tpl_level,
                tpl_level,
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
                tpl_auto,
                1 if tpl_auto > 0 else 0,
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
                raw_out_attr = elem.attrib.get("output_fill")
                if raw_out_attr is None:
                    parsed_out: str | int | None = None
                elif raw_out_attr.lstrip("-").isdigit():
                    parsed_out = int(raw_out_attr)
                else:
                    parsed_out = raw_out_attr
                self.upsert_object(
                    profile_id,
                    obj_id,
                    type_name=elem.tag,
                    x=safe_int(elem.attrib.get("x"), 0),
                    y=safe_int(elem.attrib.get("y"), 0),
                    level=safe_int(elem.attrib.get("level"), 1),
                    object_state=str(elem.attrib.get("state") or "2"),
                    rotation=parse_bool_flag(elem.attrib.get("rotation")),
                    output_fill=parsed_out,
                    input_fill=elem.attrib.get("input_fill"),
                    process_end_ms=(now_ms + rem_ms) if rem_ms > 0 else 0,
                    contract_id=elem.attrib.get("contract_id"),
                    extra_attrs=extra,
                )
        self._conn.execute(
            "UPDATE profiles SET next_object_id = ? WHERE profile_id = ?",
            (max_id + 1, profile_id),
        )

    def build_city_payload(
        self, profile_id: str, *, room_id: int | None = None, head_only: bool = False
    ) -> dict[str, Any]:
        profile = self.require_profile(profile_id)
        self.ensure_room_states(profile_id)
        target_room = int(profile["active_room_id"] or 0) if room_id is None else int(room_id)
        if head_only and target_room in ROOM_DEFAULTS:
            # Fleet headers still need empty station entries from the active field,
            # and `<country room_information>` needs all rooms so command ACKs never
            # overwrite `country+892` with stale defaults.
            station_candidates = self._conn.execute(
                "SELECT object_id, type_name FROM objects "
                "WHERE profile_id = ? AND room_id = ? ORDER BY object_id",
                (profile_id, target_room),
            )
            payload = self._build_city_head(profile, target_room, station_candidates)
            payload["room_states"] = self.list_room_states(profile_id)
            return payload

        now_ms = int(profile["logical_time"]) * 1000
        effective_shed_cap = max(int(profile["shed_capacity"] or 0), DEFAULT_SHED_CAPACITY)
        objects = [
            self.object_to_dict(row, now_ms=now_ms)
            for row in self._conn.execute(
                "SELECT * FROM objects WHERE profile_id = ? AND room_id = ? ORDER BY object_id",
                (profile_id, target_room),
            ).fetchall()
        ]
        for obj in objects:
            if obj["type_name"] in WAREHOUSE_TYPE_NAMES:
                obj["output_fill"] = max(int(obj.get("output_fill") or 0), effective_shed_cap)
        barn_items = self.list_barn_items(profile_id)
        inventory = {item["type_name"]: item["quantity"] for item in barn_items}
        relations = [
            dict(row)
            for row in self._conn.execute(
                "SELECT npc_id, visits, gifts_sent, last_interaction_at, daily_ask_day, asked_today "
                "FROM npc_relations WHERE profile_id = ? ORDER BY npc_id",
                (profile_id,),
            ).fetchall()
        ]
        quests = [
            {
                "quest_id": row["quest_id"],
                "status": row["status"],
                "counters": json.loads(row["counters_json"] or "{}"),
                "updated_at": row["updated_at"],
                "started_at": row["started_at"],
                "completed_at": row["completed_at"],
                "order": row["quest_order"],
            }
            for row in self._conn.execute(
                "SELECT quest_id, status, counters_json, updated_at, started_at, completed_at, quest_order "
                "FROM quests WHERE profile_id = ? ORDER BY CAST(quest_id AS INTEGER), quest_id",
                (profile_id,),
            ).fetchall()
        ]
        room_states = self.list_room_states(profile_id)
        current_room_state = room_states.get(target_room) or self.get_room_state(profile_id, target_room)
        gifts = self.list_gifts(profile_id)
        rel_by_id = {row["npc_id"]: row for row in relations}
        friends: list[dict[str, Any]] = []
        if profile_id.startswith("apk_") or len(relations) > len(NPC_IDS):
            gift_senders = {g["from_user_id"] for g in gifts if g["is_new"]}
            for idx, npc in enumerate(SOLO_NPC_ROSTER):
                rel = rel_by_id.get(npc["npc_id"], {})
                bus_region = str(npc.get("bus_region") or BUS_REGIONS[idx % len(BUS_REGIONS)])
                region_countries = BUS_REGION_COUNTRIES.get(bus_region) or ("United States",)
                country_name = str(
                    npc.get("country_name")
                    or region_countries[(idx // len(BUS_REGIONS)) % len(region_countries)]
                )
                friends.append(
                    {
                        "npc_id": npc["npc_id"],
                        "user_id": npc["user_id"],
                        "name": npc["name"],
                        "city_name": npc["city_name"],
                        "country_name": country_name,
                        "level": npc["level"],
                        "exp": npc["exp"],
                        "bus_region": bus_region,
                        "have_gift": npc["user_id"] in gift_senders,
                        "visits": int(rel.get("visits") or 0),
                        "gifts_sent": int(rel.get("gifts_sent") or 0),
                    }
                )
        return {
            **self._build_city_head(profile, target_room, objects),
            "room_state": current_room_state,
            "room_states": room_states,
            "objects": objects,
            "inventory": inventory,
            "barn": barn_items,
            "gifts": gifts,
            "friends": friends,
            "npc_relations": relations,
            "quests": quests,
            "military_orders": self.build_military_orders_payload(profile_id, int(profile["logical_time"])),
        }

    def _build_city_head(
        self,
        profile: sqlite3.Row,
        target_room: int,
        objects: Iterable[dict[str, Any] | sqlite3.Row],
    ) -> dict[str, Any]:
        profile_id = profile["profile_id"]
        transport_fleets = self.build_transport_fleets_payload(profile_id, int(profile["logical_time"]), objects)
        resources = self.list_resources(profile_id)
        if self.catalog is not None and target_room in {0, 1}:
            for storage in mining_railway.STORAGE_ROOMS:
                capacity = mining_railway.storage_capacity(self, self.catalog, profile_id, storage)
                if capacity or (target_room == 1 and storage == mining_railway.MINING_STORAGE):
                    resources[storage] = capacity
        if target_room == 0 and self.catalog is not None:
            # The client removes the old station capacity before adding the next stage's.
            capacity = self.railway_terminal_capacity(profile_id)
            if capacity:
                resources["trains_passengers_capacity"] = capacity
        visitors = {
            row["object_id"]: json.loads(row["visitors"])
            for row in self._conn.execute(
                "SELECT object_id, json_extract(extra_attrs_json, ?) AS visitors FROM objects "
                "WHERE profile_id = ? AND contract_id IS NOT NULL AND object_state IN ('3','4','5') "
                "AND json_type(extra_attrs_json, ?) = 'array'",
                (f"$.{CONTRACT_VISITORS_ATTR}", profile_id, f"$.{CONTRACT_VISITORS_ATTR}"),
            )
        }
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
                "active_room_id": target_room,
                "wish_list": self.get_wish_list(profile_id),
                "unlocked_items": self.list_unlocked_items(profile_id),
                "last_daily_gift_day": str(profile["last_daily_gift_day"] or ""),
                "bus_region": DEFAULT_PLAYER_BUS_REGION,
                "shed_capacity": max(int(profile["shed_capacity"] or 0), DEFAULT_SHED_CAPACITY),
                "roll_counter": int(profile["roll_counter"] or 0),
                "auto_operations": max(0, int(profile["auto_operations"] or 0)),
            },
            "room_id": target_room,
            "shed": self.list_shed_items(profile_id),
            "transport_fleets": transport_fleets,
            "resources": resources,
            "visitors": visitors,
            "shipping_resources": self.build_shipping_resources_payload(profile_id),
        }

    def build_shipping_resources_payload(self, profile_id: str) -> dict[str, Any]:
        """Project Room-1 bulk carrier orders into 4.07 `<shipping_resources>` JSON map."""
        rows = self._conn.execute(
            "SELECT type_name, extra_attrs_json FROM objects "
            "WHERE profile_id = ? AND room_id = 1 AND type_name LIKE 'industrial_complex_port_ship%' "
            "ORDER BY type_name",
            (profile_id,),
        ).fetchall()
        payload: dict[str, Any] = {}
        for row in rows:
            extra = json.loads(row["extra_attrs_json"] or "{}")
            order = extra.get("shipping_order")
            if isinstance(order, dict) and isinstance(order.get("slots"), list) and order["slots"]:
                payload[str(row["type_name"])] = order
        return payload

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
            "room_id": int(row["room_id"]) if "room_id" in row.keys() else 0,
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
