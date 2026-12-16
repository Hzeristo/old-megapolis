from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .catalog import CatalogRegistry
from .clock import ClockAndTimerEngine
from .models import NPC_IDS, PROFILE_ID_RE, ServiceError
from .repository import CityRepository


class V1ApiController:
    """Isolated JSON v1 management/frontend command controller.

    Kept separate from the 4.07 XML legacy command pipeline so prototype JSON
    endpoints and authentic 4.07 APK gameplay never tangle their schemas or
    state machines.
    """

    def __init__(
        self,
        repo: CityRepository,
        catalog: CatalogRegistry,
        clock: ClockAndTimerEngine,
        profiles_root: Path,
        default_city_template: bytes | None = None,
    ):
        self.repo = repo
        self.catalog = catalog
        self.clock = clock
        self.profiles_root = profiles_root
        self.default_city_template = default_city_template
        self._handlers = {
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

        with self.repo._lock:
            existing = self.repo.get_v1_cmd_response(profile_id, command_id)
            if existing is not None:
                return existing

            try:
                with self.repo.transaction():
                    self.clock.sync_profile_clock(profile_id)
                    handler = self._handlers.get(command)
                    if handler is None:
                        raise ServiceError("unsupported_command", f"unsupported command: {command}")
                    result = handler(profile_id, params, command_id)
                    profile = self.repo.require_profile(profile_id)
                    response = {
                        "command_id": command_id,
                        "ok": True,
                        "server_time": profile["logical_time"],
                        "state_version": profile["state_version"],
                        **result,
                    }
                    self.repo.record_v1_cmd_response(profile_id, command_id, response)
                    return response
            except ServiceError as exc:
                response = self._error_response(profile_id, command_id, exc)
                with self.repo.transaction():
                    self.repo.record_v1_cmd_response(profile_id, command_id, response)
                return response
            except Exception:
                exc = ServiceError("internal_error", "internal service error")
                response = self._error_response(profile_id, command_id, exc)
                with self.repo.transaction():
                    self.repo.record_v1_cmd_response(profile_id, command_id, response)
                return response

    def _profile_load(
        self, profile_id: str, params: dict[str, Any], _command_id: str
    ) -> dict[str, Any]:
        row = self.repo.get_profile(profile_id)
        if row is None:
            display_name = str(params.get("display_name") or profile_id)
            self.repo.create_profile(profile_id, display_name, self.clock.now_seconds())
            self.repo.seed_profile(
                profile_id,
                default_city_template=self.default_city_template,
                force_template=bool(params.get("seed_from_template")),
            )
        elif params.get("display_name"):
            self.repo.update_display_name(profile_id, str(params["display_name"]))
        return {"city": self.repo.build_city_payload(profile_id)}

    def _city_load(
        self, profile_id: str, _params: dict[str, Any], _command_id: str
    ) -> dict[str, Any]:
        return {"city": self.repo.build_city_payload(profile_id)}

    def _building_place(
        self, profile_id: str, params: dict[str, Any], command_id: str
    ) -> dict[str, Any]:
        type_name = params.get("type_name")
        v1_objects = self.catalog.v1_catalog.get("objects", {})
        if not isinstance(type_name, str) or type_name not in v1_objects:
            raise ServiceError("unknown_object_type", "object type is not in local catalog")
        try:
            x = int(params["x"])
            y = int(params["y"])
        except (KeyError, TypeError, ValueError):
            raise ServiceError("invalid_position", "x and y are required integers")
        if self.repo.find_object_at(profile_id, x, y) is not None:
            raise ServiceError("position_occupied", "position is already occupied")
        definition = v1_objects[type_name]
        cost = definition.get("cost", {})
        coins = int(cost.get("coins", 0))
        gold = int(cost.get("gold", 0))
        self.repo.deduct_currency(profile_id, coins=coins, gold=gold, clamp=False)
        object_id = str(params.get("object_id") or f"obj-{command_id}")
        if self.repo.get_object(profile_id, object_id) is not None:
            raise ServiceError("object_id_exists", "object_id already exists")
        self.repo.upsert_object(
            profile_id,
            object_id,
            type_name=type_name,
            x=x,
            y=y,
            level=1,
            object_state="placed",
        )
        self.repo.bump_version(profile_id)
        return {
            "object": self.repo.object_payload(profile_id, object_id),
            "cost": {"coins": coins, "gold": gold},
        }

    def _building_upgrade(
        self, profile_id: str, params: dict[str, Any], _command_id: str
    ) -> dict[str, Any]:
        object_id = str(params.get("object_id") or "")
        row = self.repo.require_object(profile_id, object_id)
        definition = self.catalog.v1_catalog.get("objects", {}).get(row["type_name"], {})
        cost = definition.get("upgrade_cost", {"coins": 100})
        coins = int(cost.get("coins", 0))
        self.repo.deduct_currency(profile_id, coins=coins, clamp=False)
        self.repo.update_object(profile_id, object_id, level=int(row["level"]) + 1)
        self.repo.bump_version(profile_id)
        return {"object": self.repo.object_payload(profile_id, object_id), "cost": {"coins": coins}}

    def _production_start(
        self, profile_id: str, params: dict[str, Any], _command_id: str
    ) -> dict[str, Any]:
        object_id = str(params.get("object_id") or "")
        row = self.repo.require_object(profile_id, object_id)
        if row["process_started_at"] is not None:
            raise ServiceError("production_active", "production is already active")
        definition = self.catalog.v1_catalog.get("objects", {}).get(row["type_name"], {})
        production = definition.get("production")
        if not production:
            raise ServiceError("not_producer", "object has no production definition")
        profile = self.repo.require_profile(profile_id)
        self.repo.update_object(
            profile_id,
            object_id,
            process_started_at=int(profile["logical_time"]),
            process_duration=int(production["duration_seconds"]),
            process_item=str(production["item"]),
            process_amount=int(production["amount"]),
            object_state="processing",
        )
        self.repo.bump_version(profile_id)
        return {"object": self.repo.object_payload(profile_id, object_id)}

    def _production_collect(
        self, profile_id: str, params: dict[str, Any], _command_id: str
    ) -> dict[str, Any]:
        object_id = str(params.get("object_id") or "")
        row = self.repo.require_object(profile_id, object_id)
        started = row["process_started_at"]
        if started is None:
            raise ServiceError("production_idle", "production is not active")
        profile = self.repo.require_profile(profile_id)
        ready_at = int(started) + int(row["process_duration"] or 0)
        if int(profile["logical_time"]) < ready_at:
            raise ServiceError("production_not_ready", "production is not ready", {"ready_at": ready_at})
        item = str(row["process_item"])
        amount = int(row["process_amount"] or 0)
        self.repo.add_barn_item(profile_id, item, amount, now_sec=int(profile["logical_time"]))
        self.repo.update_object(
            profile_id,
            object_id,
            process_started_at=None,
            process_duration=None,
            process_item=None,
            process_amount=None,
            object_state="placed",
        )
        self.repo.bump_version(profile_id)
        return {
            "object": self.repo.object_payload(profile_id, object_id),
            "reward": {"item": item, "amount": amount},
        }

    def _clock_advance(
        self, profile_id: str, params: dict[str, Any], _command_id: str
    ) -> dict[str, Any]:
        try:
            seconds = int(params["seconds"])
        except (KeyError, TypeError, ValueError):
            raise ServiceError("invalid_seconds", "seconds is required")
        if seconds < 0 or seconds > 7 * 24 * 60 * 60:
            raise ServiceError("invalid_seconds", "seconds must be between 0 and seven days")
        profile = self.repo.require_profile(profile_id)
        new_time = int(profile["logical_time"]) + seconds
        self.repo.set_logical_time(profile_id, new_time)
        self.clock.settle_due_objects(profile_id, new_time * 1000)
        self.repo.bump_version(profile_id)
        return {"advanced_seconds": seconds}

    def _npc_visit(
        self, profile_id: str, params: dict[str, Any], _command_id: str
    ) -> dict[str, Any]:
        npc_id = str(params.get("npc_id") or "")
        if npc_id not in NPC_IDS:
            raise ServiceError("unknown_npc", "npc is not in local catalog")
        profile = self.repo.require_profile(profile_id)
        relation = self.repo.record_npc_visit(profile_id, npc_id, int(profile["logical_time"]))
        self.repo.bump_version(profile_id)
        return {"npc": relation}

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
        profile = self.repo.require_profile(profile_id)
        if not self.repo.consume_barn_item(profile_id, item_type, quantity, now_sec=int(profile["logical_time"])):
            raise ServiceError("not_enough_items", "not enough items")
        self.repo.record_npc_gift(profile_id, npc_id, quantity, int(profile["logical_time"]))
        self.repo.bump_version(profile_id)
        return {"npc_id": npc_id, "item_type": item_type, "quantity": quantity}

    def _save_snapshot(
        self, profile_id: str, _params: dict[str, Any], _command_id: str
    ) -> dict[str, Any]:
        profile = self.repo.require_profile(profile_id)
        payload = self.repo.build_city_payload(profile_id)
        path = self.profiles_root / profile_id / "saves" / (
            f"snapshot-v{profile['state_version']}-t{profile['logical_time']}.json"
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return {"snapshot_path": str(path), "city": payload}

    def _error_response(self, profile_id: str, command_id: str, exc: ServiceError) -> dict[str, Any]:
        row = self.repo.get_profile(profile_id)
        return {
            "command_id": command_id,
            "ok": False,
            "server_time": int(row["logical_time"]) if row else self.clock.now_seconds(),
            "state_version": int(row["state_version"]) if row else 0,
            "error": {"code": exc.code, "message": exc.message, "details": exc.details},
        }

    def _bare_error(self, code: str, message: str) -> dict[str, Any]:
        return {
            "ok": False,
            "server_time": self.clock.now_seconds(),
            "error": {"code": code, "message": message, "details": {}},
        }
