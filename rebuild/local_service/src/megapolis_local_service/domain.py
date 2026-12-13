from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from .catalog import BUILTIN_LEGACY_CATALOG, CatalogRegistry
from .clock import ClockAndTimerEngine
from .handlers import LegacyCommandRouter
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
    ):
        self.db_path = Path(db_path)
        self.profiles_root = Path(profiles_root or self.db_path.parent / "profiles")
        self.profiles_root.mkdir(parents=True, exist_ok=True)
        self.default_city_template = default_city_template

        self.repo = CityRepository(self.db_path)
        self.catalog_registry = CatalogRegistry(catalog_path, legacy_catalog_path)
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

    def ensure_profile(self, profile_id: str, *, display_name: str | None = None) -> dict[str, Any]:
        """Idempotently create or load a profile in a single atomic transaction."""
        with self.repo.transaction():
            self.repo.require_profile_id(profile_id)
            row = self.repo.get_profile(profile_id)
            if row is None:
                self.repo.create_profile(
                    profile_id, display_name or profile_id, self.clock.now_seconds()
                )
                self.repo.seed_profile(
                    profile_id, default_city_template=self.default_city_template
                )
            elif display_name:
                self.repo.update_display_name(profile_id, display_name)
            self.clock.sync_profile_clock(profile_id)
            return self.repo.build_city_payload(profile_id)

    def get_city(self, profile_id: str) -> dict[str, Any]:
        with self.repo.transaction():
            self.repo.require_profile_id(profile_id)
            self.clock.sync_profile_clock(profile_id)
            return self.repo.build_city_payload(profile_id)

    def handle_command(self, envelope: dict[str, Any]) -> dict[str, Any]:
        return self.v1_api.handle_command(envelope)

    def begin_legacy_session(self, profile_id: str) -> int:
        """Advance per-launch session epoch when 4.07 reloads via /get_user_stat."""
        with self.repo.transaction():
            self.repo.require_profile_id(profile_id)
            self.clock.sync_profile_clock(profile_id)
            return self.repo.advance_session_epoch(profile_id)

    def open_legacy_session(self, profile_id: str) -> dict[str, Any]:
        """Atomically ensure profile, advance session epoch, settle timers, and return city."""
        with self.repo.transaction():
            self.ensure_profile(profile_id)
            self.repo.advance_session_epoch(profile_id)
            return self.repo.build_city_payload(profile_id)

    def apply_legacy_batch(
        self, profile_id: str, commands: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Atomically execute a Megapolis 4.07 `POST /check_and_perform` batch."""
        return self.legacy_router.apply_batch(profile_id, commands)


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
