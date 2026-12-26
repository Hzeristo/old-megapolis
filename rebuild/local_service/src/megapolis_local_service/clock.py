from __future__ import annotations

import json
import sqlite3
import time
from typing import Any, Callable

from .catalog import CatalogRegistry
from . import mining_railway
from .models import (
    CONVEYOR_STATE_NEW,
    CONVEYOR_STATE_READY,
    CONVEYOR_STATE_WORK,
    TRANSPORT_STATE_READY,
    TRANSPORT_STATE_REPAIRING,
    TRANSPORT_STATE_WAIT,
    TRANSPORT_STATE_WORK,
    format_conveyor_queue,
    parse_conveyor_queue,
    safe_int,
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
        self.refresh_passive_buildings(profile_id, effective)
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
            self.settle_object(profile_id, row, now_ms=now_ms)
        return len(rows)

    def settle_if_due(self, profile_id: str, row: sqlite3.Row, now_ms: int) -> sqlite3.Row:
        process_end_ms = int(row["process_end_ms"] or 0)
        if 0 < process_end_ms <= now_ms:
            self.settle_object(profile_id, row, now_ms=now_ms)
            refreshed = self.repo.get_object(profile_id, row["object_id"])
            if refreshed is not None:
                return refreshed
        return row

    def settle_object(
        self, profile_id: str, row: sqlite3.Row, *, now_ms: int | None = None
    ) -> list[dict[str, Any]] | None:
        type_name = str(row["type_name"])
        info = self.catalog.get_item(type_name)
        state = str(row["object_state"])
        object_id = str(row["object_id"])
        eff_now_ms = int(now_ms if now_ms is not None else self.now_seconds() * 1000)

        if state == "1":
            if int(row["room_id"]) == 1 and (info.get("mining_resource") or info.get("mining_tags")):
                finished_sec = min(eff_now_ms, int(row["process_end_ms"]) or eff_now_ms) // 1000
                if info.get("mining_tags"):
                    self.bank_mining_station_stock(profile_id, finished_sec)
                if info.get("mining_resource"):
                    extra = json.loads(row["extra_attrs_json"] or "{}")
                    extra.pop("mining_fraction", None)
                    extra.update(
                        last_pick_time=str(finished_sec),
                        coins_left=str(safe_int(extra.get("coins_left"), 0)),
                        resource_left=str(safe_int(extra.get("resource_left"), 0)),
                    )
                    self.repo.update_object(profile_id, object_id, extra_attrs_json=json.dumps(extra))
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
                if self.catalog.is_city_hall(type_name):
                    bonus = self.catalog.city_hall_auto_present()
                    if bonus > 0:
                        self.repo.grant_initial_city_hall_auto(profile_id, bonus)
            from .handlers.expand_room_ops import unlock_zones_for_object

            obj_room = int(row["room_id"] if "room_id" in row.keys() and row["room_id"] is not None else 0)
            if obj_room == 0 and self.repo.is_new_airport_plane_unlock_trigger(type_name):
                self.repo.ensure_room0_new_airport_planes_maxed(profile_id)
            return unlock_zones_for_object(self.repo, self.catalog, profile_id, obj_room, type_name)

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

        # Military production conveyor (`factory_with_queue_base`):
        # Advance completed WORK(2) slot to READY(3) and cascade offline elapsed
        # time through queued NEW(1) slots in serial order.
        if self.catalog.is_conveyor_factory(type_name):
            extra = json.loads(row["extra_attrs_json"] or "{}")
            queue = parse_conveyor_queue(extra.get("queue"))
            if queue:
                cursor_ms = int(row["process_end_ms"] or eff_now_ms)
                updated: list[tuple[int, int]] = []
                new_end_ms = 0
                working_active = False
                for tid, qst in queue:
                    if qst == CONVEYOR_STATE_WORK:
                        updated.append((tid, CONVEYOR_STATE_READY))
                    elif qst == CONVEYOR_STATE_NEW and not working_active:
                        cname = self.catalog.resolve_type_name(tid)
                        dur_ms = max(1000, int(self.catalog.contract_spec(cname)["duration_ms"]))
                        finish_ms = cursor_ms + dur_ms
                        if finish_ms <= eff_now_ms:
                            updated.append((tid, CONVEYOR_STATE_READY))
                            cursor_ms = finish_ms
                        else:
                            updated.append((tid, CONVEYOR_STATE_WORK))
                            new_end_ms = finish_ms
                            working_active = True
                    else:
                        updated.append((tid, qst))
                extra["queue"] = format_conveyor_queue(updated)
                if working_active:
                    new_state = "3"
                elif any(st == CONVEYOR_STATE_READY for _, st in updated):
                    new_state = "4"
                else:
                    new_state = "2"
                self.repo.update_object(
                    profile_id,
                    object_id,
                    object_state=new_state,
                    process_end_ms=new_end_ms,
                    extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
                )
                return

        # Petroleum pumping station (`pumping_station_object_base`):
        # Credit pumped oil into destination room resource (`petroleum_res`), clamped to `petroleum_capacity`.
        if self.catalog.is_pumping_station(type_name) and state == "3":
            extra = json.loads(row["extra_attrs_json"] or "{}")
            oil_count = max(0, safe_int(extra.get("oil_count"), 0))
            if oil_count > 0:
                pump_res = self.catalog.pumping_spec(type_name)["pump_resource"]
                pet_cap = mining_railway.storage_capacity(
                    self.repo, self.catalog, profile_id, mining_railway.PETROLEUM_STORAGE
                )
                cur_pet = self.repo.get_resource(profile_id, pump_res)
                gain = min(oil_count, max(0, pet_cap - cur_pet)) if pet_cap > 0 else 0
                if gain > 0:
                    self.repo.add_resource(profile_id, pump_res, gain)
            extra.pop("oil_count", None)
            extra.pop("throughput", None)
            self.repo.update_object(
                profile_id,
                object_id,
                object_state="2",
                process_end_ms=0,
                extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
            )
            return

        # Petroleum drilling station (`drilling_station_base`):
        # Matches 4.07 `sqc_city_drilling_station::local_proc_tick` (0x01599220):
        # adds +1 `drill_oil_res` per cycle while below `drill_oil_capacity`, then resets `state="3"`.
        if self.catalog.is_drilling_station(type_name) and state == "3":
            spec = self.catalog.drilling_spec(type_name)
            stage_ms = spec["stage_length_sec"] * 1000
            end_ms = int(row["process_end_ms"] or 0)
            cycles = 1 + max(0, eff_now_ms - end_ms) // stage_ms if end_ms > 0 else 1
            drill_cap = mining_railway.storage_capacity(
                self.repo, self.catalog, profile_id, mining_railway.DRILL_OIL_STORAGE
            )
            cur_drill = self.repo.get_resource(profile_id, spec["drill_resource"])
            if drill_cap > 0 and cur_drill < drill_cap:
                gain = min(cycles * spec["yield_per_cycle"], drill_cap - cur_drill)
                if gain > 0:
                    self.repo.add_resource(profile_id, spec["drill_resource"], gain)
            next_end_ms = (end_ms + cycles * stage_ms) if end_ms > 0 else (eff_now_ms + stage_ms)
            extra = json.loads(row["extra_attrs_json"] or "{}")
            extra["last_accrual_time"] = str((next_end_ms - stage_ms) // 1000)
            self.repo.update_object(
                profile_id,
                object_id,
                object_state="3",
                process_end_ms=next_end_ms,
                extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
            )
            return

        # Room-1 Trade Port bulk carrier ships (`industrial_complex_port_ship1..3`):
        if self.catalog.is_industrial_ship(type_name) and state in {"3", "4", "5"}:
            from .handlers.industrial_port_ops import settle_industrial_ship_expiry

            settle_industrial_ship_expiry(self.repo, self.catalog, profile_id, row, eff_now_ms)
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

    def railway_station_rates(
        self, profile_id: str, rows: list[sqlite3.Row] | None = None,
    ) -> dict[str, tuple[float, float]]:
        if rows is None:
            rows = self.repo.list_objects_newest_first(profile_id, room_id=0)
        upgrades = [
            self.catalog.get_item(str(row["type_name"]))
            for row in rows
            if row["object_state"] == "2" and self.catalog.superclass(str(row["type_name"])) == "railway_up_base"
        ]

        def bonus(kind: str, resource: str) -> float:
            return sum(info.get(kind, {}).get(resource, 0.0) for info in upgrades)

        # The collection adds productivity to each train and raises each station's rate limit.
        train_coins = bonus("railway_productivity", "coins")
        train_passengers = bonus("railway_productivity", "passenger")
        limit_coins = bonus("railway_productivity_limit", "coins")
        limit_passengers = bonus("railway_productivity_limit", "passenger")

        route_rates: dict[str, tuple[float, float]] = {}
        for vehicle in self.repo.list_regional_trains_with_routes(profile_id):
            info = self.catalog.get_item(str(vehicle["type_name"]))
            if info.get("vehicle_mode") != "regional":
                continue
            stops = {stop for stop in json.loads(vehicle["route_json"]) if isinstance(stop, str)}
            if len(stops) < 2:
                continue
            for stop in stops:
                coins, passengers = route_rates.get(stop, (0.0, 0.0))
                route_rates[stop] = (
                    coins + info.get("railway_coins_rate", 0) + train_coins,
                    passengers + info.get("railway_passenger_rate", 0) + train_passengers,
                )

        rates: dict[str, tuple[float, float]] = {}
        for row in rows:
            type_name = str(row["type_name"])
            if row["object_state"] != "2" or not self.catalog.is_railway_route_station(type_name):
                continue
            info = self.catalog.get_item(type_name)
            coins, passengers = route_rates.get(info["railway_station_tag"], (0.0, 0.0))
            rates[str(row["object_id"])] = (
                min(coins, info["railway_coins_rate_limit"] + limit_coins),
                min(passengers, info["railway_passenger_rate_limit"] + limit_passengers),
            )
        return rates

    def railway_station_stock(
        self, row: sqlite3.Row, extra: dict[str, Any], rates: tuple[float, float], now_sec: int,
    ) -> tuple[int, int]:
        info = self.catalog.get_item(str(row["type_name"]))
        elapsed = max(0, now_sec - safe_int(extra.get("last_pick_time"), now_sec))
        coins_rate, passenger_rate = rates
        coins = min(
            info["railway_coins_capacity"],
            safe_int(extra.get("coins_left"), 0) + int(elapsed * coins_rate + 0.5),
        )
        passengers = min(
            info["railway_passenger_capacity"],
            safe_int(extra.get("passenger_left"), 0) + int(elapsed * passenger_rate + 0.5),
        )
        return coins, passengers

    def bank_railway_station_stock(self, profile_id: str, stops: set[str] | None, now_sec: int) -> None:
        if stops is not None and not stops:
            return
        rows = self.repo.list_objects_newest_first(profile_id, room_id=0)
        rates = self.railway_station_rates(profile_id, rows)
        for row in rows:
            object_id = str(row["object_id"])
            if object_id not in rates:
                continue
            tag = self.catalog.get_item(str(row["type_name"]))["railway_station_tag"]
            if stops is not None and tag not in stops:
                continue
            extra = json.loads(row["extra_attrs_json"] or "{}")
            coins, passengers = self.railway_station_stock(row, extra, rates[object_id], now_sec)
            extra.update(last_pick_time=str(now_sec), coins_left=str(coins), passenger_left=str(passengers))
            self.repo.update_object(profile_id, object_id, extra_attrs_json=json.dumps(extra))

    def refresh_passive_buildings(self, profile_id: str, now_sec: int) -> int:
        """Repair ready buildings from older saves and accrue passive endgame resources."""
        rows = self.repo.list_all_objects(profile_id)
        updated = 0
        for row in rows:
            type_name = str(row["type_name"])
            info = self.catalog.get_item(type_name)
            if info.get("mining_resource") and int(row["room_id"]) == 1:
                if row["object_state"] == "2":
                    extra = json.loads(row["extra_attrs_json"] or "{}")
                    if "resource_left" not in extra:
                        mining_railway.save_station_stock(self.repo, profile_id, row, now_sec, 0, 0)
                        updated += 1
                continue
            if self.catalog.transport_type_for(type_name) == mining_railway.MINING_FLEET:
                if self.catalog.is_regional_station(type_name):
                    extra = json.loads(row["extra_attrs_json"] or "{}")
                    old_keys = {"coins_left", "passenger_left", "last_pick_time", "last_accrual_time"}
                    if old_keys & extra.keys():
                        extra = {key: value for key, value in extra.items() if key not in old_keys}
                        self.repo.update_object(profile_id, str(row["object_id"]), extra_attrs_json=json.dumps(extra))
                        updated += 1
                continue
            if (
                str(row["object_state"]) == "2"
                and not row["process_end_ms"]
                and not row["contract_id"]
            ):
                if self.catalog.is_leisure(type_name):
                    # Older gateways finished these as generic buildings and
                    # already credited their population capacity.
                    info = self.catalog.get_item(type_name)
                    self.repo.update_object(
                        profile_id,
                        str(row["object_id"]),
                        object_state="5",
                        output_fill=int(row["output_fill"] or info.get("max_population_increase") or 250),
                    )
                    updated += 1
                    continue
                if row["output_fill"] is None and self.catalog.is_house(type_name):
                    info = self.catalog.get_item(type_name)
                    self.repo.update_object(
                        profile_id,
                        str(row["object_id"]),
                        output_fill=max(1, int(info.get("population_increase") or 10)),
                    )
                    updated += 1
                    continue

            beltway = self.catalog.beltway_spec(type_name) if self.catalog.is_beltway(type_name) else None
            if beltway is not None and beltway["coins_limit"] == 0:
                # Old catalogs omitted the zero cap and the fallback accrued coins on foundations.
                extra = json.loads(row["extra_attrs_json"] or "{}")
                revenue_attrs = {"coins_left", "last_pick_time", "last_accrual_time"}
                if revenue_attrs.intersection(extra):
                    for key in revenue_attrs:
                        extra.pop(key, None)
                    self.repo.update_object(
                        profile_id,
                        str(row["object_id"]),
                        extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
                    )
                    updated += 1
                continue

            if str(row["object_state"]) != "2":
                continue
            if int(row["room_id"]) == 0 and self.catalog.is_railway_route_station(type_name):
                # The native client adds current-route production to this timestamp
                # and stock. Only advance the baseline at a rate change or pickup.
                extra = json.loads(row["extra_attrs_json"] or "{}")
                if safe_int(extra.get("last_pick_time"), 0) <= 0:
                    extra["last_pick_time"] = str(now_sec)
                    self.repo.update_object(
                        profile_id, str(row["object_id"]), extra_attrs_json=json.dumps(extra)
                    )
                    updated += 1
                continue
            is_tel = self.catalog.is_uber_telecom(type_name)
            is_reg = self.catalog.is_regional_station(type_name)
            is_drill = self.catalog.is_drilling_station(type_name)
            if is_drill:
                # Migrate legacy `state="2"` drilling stations to native 4.07 ticking `state="3"`
                # so the reserve terminal countdown bubble and `tick`/`mass_tick` stay in sync.
                spec = self.catalog.drilling_spec(type_name)
                stage_sec = spec["stage_length_sec"]
                extra = json.loads(row["extra_attrs_json"] or "{}")
                last_ts = safe_int(extra.get("last_accrual_time"), 0) or safe_int(extra.get("last_pick_time"), 0)
                if last_ts > 0 and now_sec - last_ts >= stage_sec:
                    cycles = (now_sec - last_ts) // stage_sec
                    drill_cap = mining_railway.storage_capacity(
                        self.repo, self.catalog, profile_id, mining_railway.DRILL_OIL_STORAGE
                    )
                    cur_drill = self.repo.get_resource(profile_id, spec["drill_resource"])
                    if drill_cap > 0 and cur_drill < drill_cap:
                        gain = min(cycles * spec["yield_per_cycle"], drill_cap - cur_drill)
                        if gain > 0:
                            self.repo.add_resource(profile_id, spec["drill_resource"], gain)
                    cycle_start = last_ts + cycles * stage_sec
                elif last_ts > 0 and last_ts + stage_sec > now_sec:
                    cycle_start = last_ts
                else:
                    cycle_start = now_sec
                extra["last_accrual_time"] = str(cycle_start)
                self.repo.update_object(
                    profile_id,
                    str(row["object_id"]),
                    object_state="3",
                    process_end_ms=(cycle_start + stage_sec) * 1000,
                    extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
                )
                updated += 1
                continue
            if not (beltway is not None or is_tel or is_reg):
                continue

            extra = json.loads(row["extra_attrs_json"] or "{}")
            last_ts = safe_int(extra.get("last_accrual_time"), 0)
            if last_ts <= 0:
                last_ts = safe_int(extra.get("last_pick_time"), 0)
            if last_ts <= 0:
                extra["last_pick_time"] = str(now_sec)
                extra["last_accrual_time"] = str(now_sec)
                self.repo.update_object(
                    profile_id,
                    str(row["object_id"]),
                    extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
                )
                continue

            elapsed = now_sec - last_ts
            if elapsed <= 0:
                continue

            changed = False
            if beltway is not None:
                cur = max(0, safe_int(extra.get("coins_left"), 0))
                gain = int(elapsed * beltway["rate_per_sec"])
                if gain > 0:
                    new_val = min(beltway["coins_limit"], cur + gain)
                    if new_val != cur:
                        extra["coins_left"] = str(new_val)
                        changed = True
                    extra["last_accrual_time"] = str(now_sec)
            elif is_tel:
                spec = self.catalog.telecom_spec(type_name)
                cur_coins = max(0, safe_int(extra.get("coins_left"), 0))
                cur_pop = max(0, safe_int(extra.get("population_left"), 0))
                gain_coins = int(elapsed * spec["rate_per_sec"])
                if gain_coins > 0:
                    new_coins = min(spec["coins_limit"], cur_coins + gain_coins)
                    new_pop = min(spec["coins_limit"], cur_pop + max(1, gain_coins // spec["ratio"]))
                    if new_coins != cur_coins or new_pop != cur_pop:
                        extra["coins_left"] = str(new_coins)
                        extra["population_left"] = str(new_pop)
                        changed = True
                    extra["last_accrual_time"] = str(now_sec)
            elif is_reg:
                spec = self.catalog.regional_station_spec(type_name)
                cur_pax = max(0, safe_int(extra.get("passenger_left"), 0))
                cur_coins = max(0, safe_int(extra.get("coins_left"), 0))
                gain_pax = int(elapsed * spec["rate_per_sec"])
                if gain_pax > 0:
                    new_pax = min(spec["max_accumulation"], cur_pax + gain_pax)
                    new_coins = min(spec["coins_limit"], cur_coins + gain_pax * 10)
                    if new_pax != cur_pax or new_coins != cur_coins:
                        extra["passenger_left"] = str(new_pax)
                        extra["coins_left"] = str(new_coins)
                        changed = True
                    extra["last_accrual_time"] = str(now_sec)

            if changed:
                self.repo.update_object(
                    profile_id,
                    str(row["object_id"]),
                    extra_attrs_json=json.dumps(extra, ensure_ascii=False, sort_keys=True),
                )
                updated += 1
        from .handlers.industrial_port_ops import ensure_industrial_port_ships

        spawned_ships = ensure_industrial_port_ships(self.repo, self.catalog, profile_id)
        updated += len(spawned_ships)
        return updated

    def mining_station_stock(self, profile_id: str, now_sec: int) -> dict[str, tuple[int, int]]:
        rows = self.repo.list_objects_newest_first(profile_id, room_id=1)
        return mining_railway.station_stock(self.repo, self.catalog, profile_id, rows, now_sec)

    def bank_mining_station_stock(
        self, profile_id: str, now_sec: int, tags: set[str] | None = None
    ) -> None:
        if tags is not None and not tags:
            return
        rows = self.repo.list_objects_newest_first(profile_id, room_id=1)
        stock = mining_railway.station_stock(self.repo, self.catalog, profile_id, rows, now_sec)
        for row in rows:
            object_id = str(row["object_id"])
            if object_id not in stock:
                continue
            if tags is not None:
                tag = self.catalog.get_item(str(row["type_name"])).get("railway_station_tag")
                if tag not in tags:
                    continue
            mining_railway.save_station_stock(self.repo, profile_id, row, now_sec, *stock[object_id])
