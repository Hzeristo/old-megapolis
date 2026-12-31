from __future__ import annotations

from typing import Any, Callable

from ..catalog import CatalogRegistry
from ..clock import ClockAndTimerEngine
from .. import mining_railway
from ..models import CommandContext, safe_int
from ..repository import CityRepository
from .buildsite_ops import register_buildsite_ops
from .city_ops import handle_pick_house, register_city_ops
from .contract_flight_ops import handle_pick_contract_or_flight, register_contract_flight_ops
from .endgame_ops import (
    handle_conveyor_pick,
    handle_pick_beltway,
    handle_pick_railway_route_station,
    handle_pick_regional_station,
    handle_pick_signal_tower,
    handle_pick_uber_telecom,
    register_endgame_ops,
)
from .expand_room_ops import register_expand_room_ops
from .industrial_port_ops import register_industrial_port_ops
from .meta_ops import register_meta_ops
from .object_refs import FieldReferences
from .payment_ops import register_payment_ops
from .social_gift_ops import register_social_gift_ops
from .transport_ops import handle_pick_mining_station, register_transport_ops


LegacyHandler = Callable[
    [CityRepository, CatalogRegistry, ClockAndTimerEngine, CommandContext, dict[str, Any]],
    dict[str, Any],
]


def _dispatch_pick(
    repo: CityRepository,
    catalog: CatalogRegistry,
    clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    item_id = str(cmd.get("item_id") or "").strip()
    if not item_id:
        return {"status": "ignored_no_item_id"}
    row = repo.get_object(ctx.profile_id, item_id)
    if row is None:
        return {"status": "object_not_found", "item_id": item_id}
    row = clock.settle_if_due(ctx.profile_id, row, ctx.cmd_now_ms)
    type_name = str(row["type_name"])
    info = catalog.get_item(type_name)
    if row["room_id"] == 1 and info.get("mining_resource"):
        return handle_pick_mining_station(repo, catalog, clock, ctx, row, cmd)
    if catalog.transport_type_for(type_name) == mining_railway.MINING_FLEET and catalog.is_regional_station(type_name):
        return {"status": "rejected_empty_station", "item_id": item_id, "needs_resync": True}
    if catalog.is_conveyor_factory(type_name):
        return handle_conveyor_pick(repo, catalog, clock, ctx, row, cmd)
    if catalog.is_beltway(type_name):
        return handle_pick_beltway(repo, catalog, clock, ctx, row, cmd)
    if catalog.is_signal_tower(type_name):
        return handle_pick_signal_tower(repo, catalog, clock, ctx, row, cmd)
    if catalog.is_uber_telecom(type_name):
        return handle_pick_uber_telecom(repo, catalog, clock, ctx, row, cmd)
    if catalog.is_railway_route_station(type_name):
        return handle_pick_railway_route_station(repo, catalog, clock, ctx, row, cmd)
    if catalog.is_regional_station(type_name):
        return handle_pick_regional_station(repo, catalog, clock, ctx, row, cmd)
    if catalog.is_house(type_name):
        return handle_pick_house(repo, catalog, clock, ctx, row, cmd)
    return handle_pick_contract_or_flight(repo, catalog, clock, ctx, row)


class LegacyCommandRouter:
    """Registry-based 4.07 `/check_and_perform` batch executor."""

    def __init__(
        self,
        repo: CityRepository,
        catalog: CatalogRegistry,
        clock: ClockAndTimerEngine,
    ):
        self.repo = repo
        self.catalog = catalog
        self.clock = clock
        self._handlers: dict[str, LegacyHandler] = {}
        register_city_ops(self._handlers, _dispatch_pick)
        register_buildsite_ops(self._handlers)
        register_contract_flight_ops(self._handlers)
        register_expand_room_ops(self._handlers)
        register_payment_ops(self._handlers)
        register_social_gift_ops(self._handlers)
        register_meta_ops(self._handlers)
        register_transport_ops(self._handlers)
        register_endgame_ops(self._handlers, _dispatch_pick)
        register_industrial_port_ops(self._handlers)

    @property
    def registered_commands(self) -> tuple[str, ...]:
        return tuple(sorted(self._handlers))

    def apply_batch(
        self,
        profile_id: str,
        commands: list[dict[str, Any]],
        *,
        room_id: int | None = None,
        for_ack: bool = False,
    ) -> dict[str, Any]:
        """Atomically execute a Megapolis 4.07 `POST /check_and_perform` batch."""
        with self.repo.transaction():
            self.repo.require_profile_id(profile_id)
            self.clock.sync_profile_clock(profile_id)
            profile = self.repo.require_profile(profile_id)
            now_sec = int(profile["logical_time"])
            now_ms = now_sec * 1000
            session_epoch = int(profile["session_epoch"])
            refs = FieldReferences(self.repo, self.catalog, profile_id, session_epoch)
            default_room = int(profile["active_room_id"] or 0) if room_id is None else int(room_id)

            ordered = sorted(
                enumerate(commands),
                key=lambda pair: (safe_int(pair[1].get("cmd_id"), pair[0]), pair[0]),
            )

            applied: list[dict[str, Any]] = []
            skipped: list[int] = []
            payments: list[dict[str, str]] = []
            needs_resync = False
            field_sync_required = False
            barn_sync_required = False
            gifts_sync_required = False
            military_orders_sync_required = False
            shipping_resources_sync_required = False
            max_cmd_id = int(profile["last_cmd_id"])

            for _seq, cmd in ordered:
                cmd_name = str(cmd.get("command") or "").strip()
                cmd_id = safe_int(cmd.get("cmd_id"), -1)
                uxtime = safe_int(cmd.get("uxtime"), now_sec)

                if cmd_id >= 0:
                    previous = self.repo.legacy_cmd_result(profile_id, session_epoch, cmd_id)
                    if previous is not None:
                        # A lost creation/rejection response still needs a fresh
                        # authoritative field, without repeating the mutation.
                        skipped.append(cmd_id)
                        needs_resync |= bool(previous.get("needs_resync"))
                        field_sync_required |= bool(previous.get("field_sync_required"))
                        barn_sync_required |= bool(previous.get("barn_sync_required"))
                        gifts_sync_required |= bool(previous.get("gifts_sync_required"))
                        shipping_resources_sync_required |= bool(
                            previous.get("shipping_resources_sync_required")
                            or str(cmd.get("shipping_resources") or "").strip().lower() in {"1", "true"}
                        )
                        continue

                # Clamp client uxtime near authoritative wall clock so skewed
                # client clocks cannot jump ahead to bypass cooldowns.
                cmd_now_ms = uxtime * 1000
                if cmd_now_ms > now_ms + 5000 or cmd_now_ms < now_ms - 60000:
                    cmd_now_ms = now_ms

                cmd_room = safe_int(cmd.get("room_id"), default_room)
                ctx = CommandContext(
                    profile_id=profile_id,
                    now_sec=now_sec,
                    cmd_now_ms=cmd_now_ms,
                    room_id=cmd_room,
                )
                handler = self._handlers.get(cmd_name)
                cmd, rejection = refs.resolve(cmd_name, cmd, cmd_room, cmd_id)
                if rejection is not None:
                    outcome = rejection
                elif handler is not None:
                    outcome = handler(self.repo, self.catalog, self.clock, ctx, cmd)
                else:
                    outcome = {"status": "acked_passthrough"}
                refs.observe(cmd_id, outcome)

                # Material purchases, gifts and certificates can complete the
                # stage inline. Persist the barn flag for replayed acks too.
                if (outcome.get("upgrade") or {}).get("barn_sync_required"):
                    outcome["barn_sync_required"] = True
                if outcome.get("needs_resync"):
                    needs_resync = True
                if outcome.get("field_sync_required"):
                    field_sync_required = True
                if outcome.get("barn_sync_required") or str(cmd.get("head_with_barn") or "").strip().lower() in {"1", "true"}:
                    barn_sync_required = True
                if outcome.get("gifts_sync_required"):
                    gifts_sync_required = True
                if outcome.get("military_orders_sync_required") or str(cmd.get("military_orders") or "").strip().lower() in {"1", "true"}:
                    military_orders_sync_required = True
                if outcome.get("shipping_resources_sync_required") or str(cmd.get("shipping_resources") or "").strip().lower() in {"1", "true"}:
                    shipping_resources_sync_required = True
                if isinstance(outcome.get("payment_result"), dict):
                    payments.append(outcome["payment_result"])
                applied.append({"cmd_id": cmd_id, "command": cmd_name, **outcome})

                if cmd_id >= 0:
                    self.repo.record_legacy_cmd(
                        profile_id, session_epoch, cmd_id, cmd_name, uxtime, now_sec, outcome
                    )
                    if cmd_id > max_cmd_id:
                        max_cmd_id = cmd_id

            if applied:
                self.repo.update_last_cmd_id_and_bump(profile_id, max_cmd_id)

            refreshed_profile = self.repo.require_profile(profile_id)
            final_room = int(refreshed_profile["active_room_id"] or 0) if room_id is None else int(room_id)
            if any(a.get("command") in {"change_room", "switch_room"} and a.get("status") == "room_changed" for a in applied):
                final_room = int(refreshed_profile["active_room_id"] or 0)
            head_only = for_ack and not (
                needs_resync
                or field_sync_required
                or barn_sync_required
                or gifts_sync_required
                or military_orders_sync_required
            )
            city = self.repo.build_city_payload(profile_id, room_id=final_room, head_only=head_only)
            return {
                "ok": True,
                "server_time": city["profile"]["logical_time"],
                "applied": applied,
                "skipped": skipped,
                "payments": payments,
                "needs_resync": needs_resync,
                "field_sync_required": field_sync_required,
                "barn_sync_required": barn_sync_required,
                "gifts_sync_required": gifts_sync_required,
                "military_orders_sync_required": military_orders_sync_required,
                "shipping_resources_sync_required": shipping_resources_sync_required,
                "city": city,
            }
