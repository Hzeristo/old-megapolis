from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Callable


PROFILE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
NPC_IDS = ("npc_01", "npc_02", "npc_03")
DEFAULT_COINS = 41300
DEFAULT_GOLD = 3


class ServiceError(Exception):
    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


class LocalAuthority:
    """Authoritative local game state for the first desktop vertical slice."""

    def __init__(
        self,
        db_path: str | Path,
        profiles_root: str | Path | None = None,
        catalog_path: str | Path | None = None,
        clock_source: Callable[[], int] | None = None,
    ):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.profiles_root = Path(profiles_root or self.db_path.parent / "profiles")
        self.profiles_root.mkdir(parents=True, exist_ok=True)
        self.catalog = self._load_catalog(catalog_path)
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
                gold INTEGER NOT NULL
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
            """
        )
        self._conn.commit()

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
                "state_version, coins, gold) VALUES (?, ?, ?, ?, 0, ?, ?)",
                (profile_id, display_name, now, now, DEFAULT_COINS, DEFAULT_GOLD),
            )
            self._seed_profile(profile_id)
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
        self._require_profile(profile_id)
        self._conn.execute(
            "UPDATE profiles SET logical_time = logical_time + ? WHERE profile_id = ?",
            (seconds, profile_id),
        )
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

    def _seed_profile(self, profile_id: str) -> None:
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

    def _city_payload(self, profile_id: str) -> dict[str, Any]:
        profile = self._require_profile(profile_id)
        objects = [self._object_dict(row) for row in self._conn.execute(
            "SELECT * FROM objects WHERE profile_id = ? ORDER BY object_id", (profile_id,)
        ).fetchall()]
        inventory = {
            row["item_type"]: row["quantity"]
            for row in self._conn.execute(
                "SELECT item_type, quantity FROM inventory WHERE profile_id = ? ORDER BY item_type",
                (profile_id,),
            ).fetchall()
        }
        relations = [dict(row) for row in self._conn.execute(
            "SELECT npc_id, visits, gifts_sent, last_interaction_at FROM npc_relations "
            "WHERE profile_id = ? ORDER BY npc_id", (profile_id,)
        ).fetchall()]
        return {
            "profile": {
                "profile_id": profile["profile_id"],
                "display_name": profile["display_name"],
                "coins": profile["coins"],
                "gold": profile["gold"],
                "logical_time": profile["logical_time"],
                "state_version": profile["state_version"],
            },
            "objects": objects,
            "inventory": inventory,
            "npc_relations": relations,
        }

    def _object_payload(self, profile_id: str, object_id: str) -> dict[str, Any]:
        return self._object_dict(self._conn.execute(
            "SELECT * FROM objects WHERE profile_id = ? AND object_id = ?",
            (profile_id, object_id),
        ).fetchone())

    @staticmethod
    def _object_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "object_id": row["object_id"],
            "type_name": row["type_name"],
            "x": row["x"],
            "y": row["y"],
            "level": row["level"],
            "state": row["object_state"],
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
        if observed > row["logical_time"]:
            self._conn.execute(
                "UPDATE profiles SET logical_time = ? WHERE profile_id = ?",
                (observed, profile_id),
            )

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
