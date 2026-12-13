from __future__ import annotations

import sqlite3
import time
from typing import Callable

from .catalog import CatalogRegistry
from .models import (
    TRANSPORT_STATE_READY,
    TRANSPORT_STATE_REPAIRING,
    TRANSPORT_STATE_WAIT,
    TRANSPORT_STATE_WORK,
)
from .repository import CityRepository


class ClockAndTimerEngine:
    """Monotonic authoritative wall clock & lazy object timer settlement."""

    def __init__(
        self,
        repo: CityRepository,
        catalog: CatalogRegistry,
        clock_source: Callable[[], int] | None = None,
    ):
        self.repo = repo
        self.catalog = catalog
        self.clock_source: Callable[[], int] = clock_source or (lambda: int(time.time()))

    def now_seconds(self) -> int:
        return int(self.clock_source())

    def sync_profile_clock(self, profile_id: str) -> int:
        """Advance `logical_time` monotonically and settle all expired timers."""
        row = self.repo.get_profile(profile_id)
        if row is None:
            return self.now_seconds()
        observed = self.now_seconds()
        effective = max(observed, int(row["logical_time"]))
        if effective > int(row["logical_time"]):
            self.repo.set_logical_time(profile_id, effective)
        self.settle_due_objects(profile_id, effective * 1000)
        self.settle_due_transport_vehicles(profile_id, effective)
        return effective

    def settle_due_transport_vehicles(self, profile_id: str, now_sec: int) -> int:
        rows = self.repo.list_due_transport_vehicles(profile_id, now_sec)
        for row in rows:
            self.settle_transport_vehicle(profile_id, row)
        return len(rows)

    def settle_transport_vehicle_if_due(
        self, profile_id: str, row: sqlite3.Row, now_sec: int
    ) -> sqlite3.Row:
        state = int(row["state"])
        proc_end = int(row["process_end_at"] or 0)
        rep_end = int(row["repair_end_at"] or 0)
        due = (state == TRANSPORT_STATE_WORK and 0 < proc_end <= now_sec) or (
            state == TRANSPORT_STATE_REPAIRING and 0 < rep_end <= now_sec
        )
        if due:
            self.settle_transport_vehicle(profile_id, row)
            refreshed = self.repo.get_transport_vehicle(
                profile_id,
                str(row["station_id"]),
                int(row["vehicle_id"]),
                xml_node=str(row["xml_node"]),
            )
            if refreshed is not None:
                return refreshed
        return row

    def settle_transport_vehicle(self, profile_id: str, row: sqlite3.Row) -> None:
        state = int(row["state"])
        xml_node = str(row["xml_node"])
        station_id = str(row["station_id"])
        vehicle_id = int(row["vehicle_id"])
        if state == TRANSPORT_STATE_WORK:
            self.repo.update_transport_vehicle(
                profile_id,
                xml_node,
                station_id,
                vehicle_id,
                state=TRANSPORT_STATE_READY,
                process_end_at=0,
            )
        elif state == TRANSPORT_STATE_REPAIRING:
            self.repo.update_transport_vehicle(
                profile_id,
                xml_node,
                station_id,
                vehicle_id,
                state=TRANSPORT_STATE_WAIT,
                repair_end_at=0,
                race=0,
            )

    def settle_due_objects(self, profile_id: str, now_ms: int) -> int:
        rows = self.repo.list_due_objects(profile_id, now_ms)
        for row in rows:
            self.settle_object(profile_id, row)
        return len(rows)

    def settle_if_due(self, profile_id: str, row: sqlite3.Row, now_ms: int) -> sqlite3.Row:
        process_end_ms = int(row["process_end_ms"] or 0)
        if 0 < process_end_ms <= now_ms:
            self.settle_object(profile_id, row)
            refreshed = self.repo.get_object(profile_id, row["object_id"])
            if refreshed is not None:
                return refreshed
        return row

    def settle_object(self, profile_id: str, row: sqlite3.Row) -> None:
        type_name = str(row["type_name"])
        info = self.catalog.get_item(type_name)
        state = str(row["object_state"])
        object_id = str(row["object_id"])

        if state == "1":
            # Timed construction completed.
            max_pop_inc = max(0, int(info.get("max_population_increase") or 0))
            if max_pop_inc:
                self.repo.add_profile_rewards(profile_id, max_population_delta=max_pop_inc)
            if self.catalog.is_leisure(type_name):
                self.repo.update_object(
                    profile_id,
                    object_id,
                    object_state="5",
                    output_fill=max_pop_inc or 250,
                    process_end_ms=0,
                )
            elif self.catalog.is_house(type_name):
                pop_inc = max(1, int(info.get("population_increase") or 10))
                self.repo.update_object(
                    profile_id,
                    object_id,
                    object_state="2",
                    output_fill=pop_inc,
                    process_end_ms=0,
                )
            else:
                self.repo.update_object(
                    profile_id,
                    object_id,
                    object_state="2",
                    process_end_ms=0,
                )
            return

        if self.catalog.is_house(type_name) and state == "3":
            pop_inc = max(1, int(info.get("population_increase") or 10))
            self.repo.update_object(
                profile_id,
                object_id,
                object_state="2",
                output_fill=pop_inc,
                process_end_ms=0,
            )
            return

        if self.catalog.is_leisure(type_name) and state in {"3", "4"}:
            out_fill = int(row["output_fill"] or info.get("max_population_increase") or 250)
            self.repo.update_object(
                profile_id,
                object_id,
                object_state="5",
                output_fill=out_fill,
                process_end_ms=0,
            )
            return

        # Factory contracts & airplane flights in progress (`state == '3'`)
        # transition to ready-to-collect (`state == '4'`, verified live on 4.07
        # APK & `scripts2/megapolis_big_airport.lua`; `state == '5'` is
        # abandoned/expired on contract factories and triggers `clean`).
        if state == "3" and (row["contract_id"] or self.catalog.is_contract_factory(type_name)):
            self.repo.update_object(
                profile_id,
                object_id,
                object_state="4",
                process_end_ms=0,
            )
            return

        self.repo.update_object(
            profile_id,
            object_id,
            object_state="2",
            process_end_ms=0,
        )
