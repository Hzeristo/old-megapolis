"""Resolve 4.07 field references at the legacy batch boundary."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from ..catalog import CatalogRegistry
from ..repository import CityRepository


# item_id can also be a catalog, gift or collection ID. Only the following
# commands use it as the identity of a placed object (including stations).
_FIELD_ITEMS = {
    "pick", "clean", "move", "sell", "force_build", "move_to_shed",
    "put", "put_contract", "force_contract", "restore_contract", "pick_object",
    "pick_and_sell", "cancel", "force_pump", "upgrade_capacity", "lock_resource",
    "unlock_resource", "force_resource_tick", "create_bus", "bus_route", "route_bus",
    "transport_route", "regional_route", "send_bus", "pick_bus", "force_bus", "repair_bus",
    "sell_bus", "hire_bot", "shipping_resources_generate", "industrial_ship_activate",
    "industrial_ship_start", "industrial_ship_skip", "industrial_ship_force",
}
_BUILD_TARGETS = {
    "apply", "apply_barn", "apply_item_from_barn", "apply_item", "buy_all_materials",
    "buy_all_items", "complete_build", "replace", "complete_build_without_materials",
    "complete_staff",
}


def _fields(name: str, cmd: dict[str, Any]) -> tuple[str, ...]:
    if name in {"put", "put_contract"} and cmd.get("pump_id"):
        return ("item_id", "pump_id")
    if name in _FIELD_ITEMS:
        return ("item_id",)
    if name == "put_object":
        return ("item_id", "object_id")
    if name in _BUILD_TARGETS or (name == "apply_gift" and cmd.get("gift_id")):
        # A second object_id alongside a station ID can designate a vehicle.
        return ("item_id",) if str(cmd.get("item_id") or "").strip() else ("object_id",)
    if name in {"mass_tick", "tick"}:
        return ("item_ids",) if cmd.get("item_ids") else ("item_id",)
    if name == "multi_pick_object":
        if cmd.get("picker_up_ids") or cmd.get("item_ids"):
            return ("picker_up_ids",) if cmd.get("picker_up_ids") else ("item_ids",)
        return ("owner_picker_id",)
    return ()


class FieldReferences:
    """One transaction's view of placements, never shared by sessions or requests."""

    def __init__(self, repo: CityRepository, catalog: CatalogRegistry, profile_id: str, epoch: int):
        self.repo = repo
        self.catalog = catalog
        self.profile_id = profile_id
        self.epoch = epoch
        self._loaded = False
        self._origins: dict[tuple[int, str], set[tuple[int, str]]] = defaultdict(set)

    def observe(self, cmd_id: int, result: dict[str, Any]) -> None:
        # Historical outcomes without a room cannot safely establish a binding.
        if "room_id" not in result:
            return
        if result["status"] in {"created", "placed_from_barn", "placed_from_shed", "already_placed"}:
            placements = [result]
        elif result["status"] == "mass_created":
            placements = result.get("placements", [])
        else:
            return
        for placement in placements:
            # Observed for 4.07 create(x,y) with no explicit client ID. The
            # origin follows the object through moves, never its current tile.
            alias = placement.get("temporary_id") or str(
                -(1_000_000 + 1000 * placement["x"] + 2 * placement["y"])
            )
            self._origins[result["room_id"], alias].add((cmd_id, placement["object_id"]))

    def _lookup(self, room_id: int, ref: str, cmd_id: int) -> tuple[str | None, str]:
        if not self._loaded:
            for number, result in self.repo.legacy_placement_results(self.profile_id, self.epoch):
                self.observe(number, result)
            self._loaded = True
        # Keep old placements even after sale. Delayed references must not
        # silently bind to a replacement. Multiple echoes of one ID are safe.
        matches = {
            oid for number, oid in self._origins.get((room_id, ref), ())
            if cmd_id < 0 or number < cmd_id
        }
        if len(matches) > 1:
            return None, "ambiguous_object_reference"
        if matches:
            oid = matches.pop()
            row = self.repo.get_object(self.profile_id, oid)
            if row is not None and int(row["room_id"]) == room_id:
                return oid, ""
        return None, "object_not_found"

    def resolve(
        self, name: str, cmd: dict[str, Any], room_id: int, cmd_id: int
    ) -> tuple[dict[str, Any], dict[str, Any] | None]:
        """Preflight every reference before the handler may consume anything."""
        fields = _fields(name, cmd)
        if name == "send_request" and cmd.get("name") in self.catalog.contract_assistance_requests:
            fields = ("item_id",)
        for field in fields:
            raw = str(cmd.get(field) or "")
            if "-" not in raw:
                continue
            if name == "put_object" and field == "object_id":
                station = self.repo.get_object(self.profile_id, str(cmd.get("item_id") or "").strip())
                vehicle_type = self.catalog.resolve_type_name(cmd.get("klass") or cmd.get("type"))
                if self.catalog.is_vehicle_placement(vehicle_type, station["type_name"] if station else ""):
                    continue
            ids = raw.replace(";", ",").split(",")
            for i, token in enumerate(ids):
                ref = token.strip()
                if not ref.startswith("-"):
                    continue
                oid, error = self._lookup(room_id, ref, cmd_id)
                if oid is None:
                    return cmd, {
                        "status": error,
                        "item_id": ref, "field": field, "room_id": room_id, "needs_resync": True,
                    }
                ids[i] = oid
            cmd = {**cmd, field: ",".join(ids)}
        return cmd, None
