from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from .catalog import BUILTIN_LEGACY_CATALOG, CatalogRegistry
from .clock import ClockAndTimerEngine
from .handlers import LegacyCommandRouter
from .handlers.expand_room_ops import ensure_room_seeded, reconcile_room_zone_unlocks
from .handlers.meta_ops import ensure_railway_event
from .handlers.social_gift_ops import ensure_daily_npc_gifts
from .models import (
    DEFAULT_COINS,
    DEFAULT_EXP,
    DEFAULT_GOLD,
    DEFAULT_LEVEL,
    DEFAULT_MAX_POPULATION,
    DEFAULT_NEXT_LEVEL_EXP,
    DEFAULT_NEXT_OBJECT_ID,
    DEFAULT_POPULATION,
    NPC_IDS,
    PROFILE_ID_RE,
    ROOM_DEFAULTS,
    SOLO_NPC_BY_USER_ID,
    ServiceError,
)
from .repository import CityRepository
from .v1_api import V1ApiController


class LocalAuthority:
    """Thin authoritative service facade composing repository, catalog, clock, and routers.

    Lifecycle:
    - Instantiation opens SQLite (`CityRepository`), loads read-only catalogs
      (`CatalogRegistry`), and binds the `ClockAndTimerEngine`, `LegacyCommandRouter`,
      and `V1ApiController`.
    - Supports context-manager usage (`with LocalAuthority(...) as auth:`) or
      explicit `close()`.
    - All mutations execute atomically inside `CityRepository.transaction()`.
    """

    def __init__(
        self,
        db_path: str | Path,
        profiles_root: str | Path | None = None,
        catalog_path: str | Path | None = None,
        clock_source: Callable[[], int] | None = None,
        default_city_template: bytes | None = None,
        legacy_catalog_path: str | Path | None = None,
        city_options_path: str | Path | None = None,
        city_quests_path: str | Path | None = None,
        city_hierarchy_path: str | Path | None = None,
        existing_profile: str | None = None,
    ):
        self.db_path = Path(db_path)
        self.profiles_root = Path(profiles_root or self.db_path.parent / "profiles")
        self.profiles_root.mkdir(parents=True, exist_ok=True)
        self.default_city_template = default_city_template

        self.catalog_registry = CatalogRegistry(
            catalog_path,
            legacy_catalog_path,
            city_options_path=city_options_path,
            city_quests_path=city_quests_path,
            city_hierarchy_path=city_hierarchy_path,
        )
        self.existing_profile = existing_profile
        self.repo = CityRepository(
            self.db_path, catalog=self.catalog_registry, existing_only=existing_profile is not None
        )
        if existing_profile is not None:
            try:
                self.repo.require_profile_id(existing_profile)
                self.repo.require_profile(existing_profile)
            except Exception:
                self.repo.close()
                raise
        self.clock = ClockAndTimerEngine(self.repo, self.catalog_registry, clock_source=clock_source)
        self.legacy_router = LegacyCommandRouter(self.repo, self.catalog_registry, self.clock)
        self.v1_api = V1ApiController(
            self.repo,
            self.catalog_registry,
            self.clock,
            self.profiles_root,
            default_city_template=default_city_template,
        )

    def __enter__(self) -> LocalAuthority:
        return self

    def __exit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> None:
        self.close()

    def close(self) -> None:
        self.repo.close()

    def type_id_for(self, type_name: str) -> int | None:
        return self.catalog_registry.type_id_for(type_name)

    def uses_fill_contract_attrs(self, type_name: str) -> bool:
        return self.catalog_registry.uses_fill_contract_attrs(type_name)

    # Compatibility accessors for tests & callers.
    @property
    def catalog(self) -> dict[str, Any]:
        return self.catalog_registry.v1_catalog

    @property
    def legacy_catalog(self) -> dict[str, dict[str, Any]]:
        return self.catalog_registry.legacy_objects

    @property
    def clock_source(self) -> Callable[[], int]:
        return self.clock.clock_source

    @clock_source.setter
    def clock_source(self, source: Callable[[], int]) -> None:
        self.clock.clock_source = source

    # ------------------------------------------------------------------
    # Public Service API
    # ------------------------------------------------------------------

    def list_profiles(self) -> list[dict[str, Any]]:
        return self.repo.list_profiles()

    def ensure_profile(
        self,
        profile_id: str,
        *,
        display_name: str | None = None,
        room_id: int | None = None,
    ) -> dict[str, Any]:
        """Idempotently create or load a profile in a single atomic transaction."""
        with self.repo.transaction():
            self._prepare_profile(profile_id, display_name=display_name, room_id=room_id)
            return self.repo.build_city_payload(profile_id, room_id=room_id)

    def _prepare_profile(
        self,
        profile_id: str,
        *,
        display_name: str | None = None,
        room_id: int | None = None,
    ) -> None:
        """Ensure the profile and reconcile persisted state in the caller's transaction."""
        self.repo.require_profile_id(profile_id)
        if self.existing_profile is not None:
            if profile_id != self.existing_profile:
                raise ServiceError("wrong_profile", "This session is bound to another city")
            self.repo.require_profile(profile_id)
        if self.repo.get_profile(profile_id) is None:
            self.repo.create_profile(
                profile_id, display_name or profile_id, self.clock.now_seconds()
            )
            self.repo.seed_profile(profile_id, default_city_template=self.default_city_template)
        elif display_name:
            self.repo.update_display_name(profile_id, display_name)
        now_sec = self.clock.sync_profile_clock(profile_id)
        if profile_id.startswith("apk_"):
            if self.existing_profile is None:
                self.repo.migrate_legacy_unsupported_objects(profile_id, catalog=self.catalog_registry)
            self.repo.ensure_solo_npcs(profile_id)
            ensure_daily_npc_gifts(self.repo, self.catalog_registry, profile_id, now_sec)
        else:
            phantom_removed, _ = self.repo.cleanup_phantom_automate_objects(
                profile_id, catalog=self.catalog_registry
            )
            if phantom_removed:
                self.repo.bump_version(profile_id)
        profile = self.repo.require_profile(profile_id)
        self.repo.sync_level_room_unlocks(profile_id, int(profile["level"]))
        for rid in ROOM_DEFAULTS:
            st = self.repo.get_room_state(profile_id, rid)
            if st["unlocked"]:
                reconcile_room_zone_unlocks(self.repo, self.catalog_registry, profile_id, rid)
        if room_id is not None:
            rid = int(room_id)
            st = self.repo.get_room_state(profile_id, rid)
            if st["unlocked"]:
                ensure_room_seeded(self.repo, self.catalog_registry, profile_id, rid)
                reconcile_room_zone_unlocks(self.repo, self.catalog_registry, profile_id, rid)
                self.repo.set_active_room(profile_id, rid)

    def get_city(self, profile_id: str, *, room_id: int | None = None) -> dict[str, Any]:
        with self.repo.transaction():
            self.repo.require_profile_id(profile_id)
            self.clock.sync_profile_clock(profile_id)
            return self.repo.build_city_payload(profile_id, room_id=room_id)

    def handle_command(self, envelope: dict[str, Any]) -> dict[str, Any]:
        return self.v1_api.handle_command(envelope)

    def begin_legacy_session(self, profile_id: str) -> int:
        """Advance per-launch session epoch when 4.07 reloads via /get_user_stat."""
        with self.repo.transaction():
            self.repo.require_profile_id(profile_id)
            self.clock.sync_profile_clock(profile_id)
            return self.repo.advance_session_epoch(profile_id)

    def open_legacy_session(
        self, profile_id: str, *, room_id: int | None = None
    ) -> dict[str, Any]:
        """Atomically ensure profile, advance session epoch, settle timers, deliver daily gifts, and return city."""
        with self.repo.transaction():
            self._prepare_profile(profile_id, room_id=room_id)
            profile = self.repo.require_profile(profile_id)
            ensure_railway_event(self.repo, profile_id, int(profile["level"]), int(profile["logical_time"]))
            self.repo.advance_session_epoch(profile_id)
            return self.repo.build_city_payload(profile_id, room_id=room_id)

    def get_npc_visit_city(self, npc_user_id: str, *, room_id: int = 0) -> dict[str, Any] | None:
        """Build a lightweight showcase city payload when the player visits a solo NPC neighbor."""
        npc = SOLO_NPC_BY_USER_ID.get(str(npc_user_id).strip())
        if npc is None:
            return None
        now_sec = self.clock.now_seconds()
        rid = int(room_id) if int(room_id) in ROOM_DEFAULTS else 0
        spec = ROOM_DEFAULTS[rid]
        seed_objs = (
            self.catalog_registry.room_seed_objects(rid)
            if rid != 0
            else [
                {"type_name": "log_hut", "x": 46, "y": 50, "state": "2"},
                {"type_name": "bungalow_new", "x": 48, "y": 50, "state": "2"},
                {"type_name": "burger_joint", "x": 45, "y": 48, "state": "5"},
                {"type_name": "wind_power", "x": 49, "y": 52, "state": "2"},
                {"type_name": "water_tower_was", "x": 48, "y": 51, "state": "2"},
                {"type_name": "tree_oak", "x": 45, "y": 50, "state": "2"},
            ]
        )
        objects = [
            {
                "object_id": str(8900000 + idx),
                "room_id": rid,
                "type_name": obj["type_name"],
                "x": int(obj["x"]),
                "y": int(obj["y"]),
                "level": 1,
                "state": str(obj.get("state") or "2"),
                "rotation": bool(obj.get("rotation")),
                "output_fill": None,
                "input_fill": None,
                "remaining_ms": 0,
                "contract_id": None,
                "extra_attrs": {},
            }
            for idx, obj in enumerate(seed_objs, start=1)
        ]
        return {
            "profile": {
                "profile_id": npc["user_id"],
                "display_name": npc["name"],
                "coins": 500000,
                "gold": 50,
                "level": npc["level"],
                "exp": npc["exp"],
                "current_level_exp": max(0, npc["exp"] - 1000),
                "next_level_exp": npc["exp"] + 2000,
                "population": 5000,
                "max_population": 10000,
                "tax": 0,
                "respect": 100,
                "respect_level": 5,
                "logical_time": now_sec,
                "active_room_id": rid,
                "wish_list": [],
                "unlocked_items": [],
            },
            "room_id": rid,
            "room_state": {
                "room_id": rid,
                "unlocked": True,
                "zero_x": spec["zero_x"],
                "zero_y": spec["zero_y"],
                "size_x": spec["size_x"],
                "size_y": spec["size_y"],
                "bounds": spec["bounds"],
            },
            "room_states": {
                r: {
                    "room_id": r,
                    "unlocked": True,
                    "zero_x": s["zero_x"],
                    "zero_y": s["zero_y"],
                    "size_x": s["size_x"],
                    "size_y": s["size_y"],
                    "bounds": s["bounds"],
                }
                for r, s in ROOM_DEFAULTS.items()
            },
            "objects": objects,
            "barn": [],
            "inventory": {},
            "gifts": [],
            "friends": [],
        }

    def apply_legacy_batch(
        self,
        profile_id: str,
        commands: list[dict[str, Any]],
        *,
        room_id: int | None = None,
    ) -> dict[str, Any]:
        """Atomically execute a Megapolis 4.07 `POST /check_and_perform` batch."""
        return self.legacy_router.apply_batch(profile_id, commands, room_id=room_id)

    def apply_gateway_legacy_batch(
        self,
        profile_id: str,
        commands: list[dict[str, Any]],
        *,
        room_id: int | None = None,
    ) -> dict[str, Any]:
        """Prepare the profile and execute the batch for an XML acknowledgement."""
        with self.repo.transaction():
            self._prepare_profile(profile_id)
            return self.legacy_router.apply_batch(profile_id, commands, room_id=room_id, for_ack=True)


__all__ = [
    "BUILTIN_LEGACY_CATALOG",
    "DEFAULT_COINS",
    "DEFAULT_EXP",
    "DEFAULT_GOLD",
    "DEFAULT_LEVEL",
    "DEFAULT_MAX_POPULATION",
    "DEFAULT_NEXT_LEVEL_EXP",
    "DEFAULT_NEXT_OBJECT_ID",
    "DEFAULT_POPULATION",
    "LocalAuthority",
    "NPC_IDS",
    "PROFILE_ID_RE",
    "ServiceError",
]
