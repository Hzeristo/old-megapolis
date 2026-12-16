from __future__ import annotations

import json
from typing import Any

from ..catalog import CatalogRegistry
from ..clock import ClockAndTimerEngine
from ..models import CommandContext, ServiceError, safe_int
from ..repository import CityRepository


def _extract_transaction_id(cmd: dict[str, Any], ctx: CommandContext) -> str:
    for key in ("transaction_id", "order_id", "orderId"):
        val = str(cmd.get(key) or "").strip()
        if val:
            return val
    raw_tx = str(cmd.get("transaction") or "").strip()
    if raw_tx:
        try:
            outer = json.loads(raw_tx)
            if isinstance(outer, dict):
                oid = str(outer.get("orderId") or outer.get("transaction_id") or "").strip()
                if oid:
                    return oid
                signed_raw = outer.get("signedData")
                if isinstance(signed_raw, str) and signed_raw.strip().startswith("{"):
                    inner = json.loads(signed_raw)
                    if isinstance(inner, dict):
                        oid = str(inner.get("orderId") or inner.get("purchaseToken") or "").strip()
                        if oid:
                            return oid
        except json.JSONDecodeError:
            # Non-JSON transaction token (e.g. direct ID string).
            return raw_tx[:96]
    return f"local_tx_{ctx.now_sec}_{cmd.get('cmd_id', 0)}"


def handle_verify_purchase(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """Authoritatively settle a single-player Bank IAP purchase (`verify_purchase`).

    4.07 (`libaCity.so` 0x19d542c..0x19d5738, 0x1a7c91c..0x1a7cd88) expects the
    response `<country>` to contain `<payments><payment transaction_id="..." status="ok"/></payments>`
    along with updated `coins` / `gold` attributes.
    """
    product_id = str(cmd.get("product_id") or cmd.get("sku") or "").strip()
    tx_id = _extract_transaction_id(cmd, ctx)

    if repo.has_payment_tx(ctx.profile_id, tx_id):
        return {
            "status": "duplicate_payment",
            "product_id": product_id,
            "transaction_id": tx_id,
            "payment_result": {"transaction_id": tx_id, "status": "duplicate"},
        }

    coins_delta, gold_delta = catalog.resolve_bank_sku(product_id)
    if coins_delta <= 0 and gold_delta <= 0:
        return {
            "status": "unknown_product_id",
            "product_id": product_id,
            "transaction_id": tx_id,
            "payment_result": {"transaction_id": tx_id, "status": "failed"},
        }

    repo.add_profile_rewards(ctx.profile_id, coins_delta=coins_delta, gold_delta=gold_delta)
    repo.record_payment_tx(
        ctx.profile_id,
        tx_id,
        product_id,
        coins_delta,
        gold_delta,
        ctx.now_sec,
    )
    return {
        "status": "payment_verified",
        "product_id": product_id,
        "transaction_id": tx_id,
        "coins_delta": coins_delta,
        "gold_delta": gold_delta,
        "payment_result": {"transaction_id": tx_id, "status": "ok"},
    }


def handle_buy_coins(
    repo: CityRepository,
    catalog: CatalogRegistry,
    _clock: ClockAndTimerEngine,
    ctx: CommandContext,
    cmd: dict[str, Any],
) -> dict[str, Any]:
    """Handle 4.07 `buy_coins` / `gold_to_coins` megabucks-to-coins exchange."""
    gold_cost = max(0, safe_int(cmd.get("gold") or cmd.get("price") or cmd.get("count"), 0))
    if gold_cost <= 0:
        return {"status": "ignored_invalid_gold"}
    explicit_coins = max(0, safe_int(cmd.get("coins"), 0))
    coins_gain = explicit_coins if explicit_coins > 0 else catalog.coins_for_gold(gold_cost)
    if coins_gain <= 0:
        return {"status": "ignored_invalid_coins"}
    try:
        repo.deduct_currency(ctx.profile_id, gold=gold_cost, clamp=False)
    except ServiceError:
        return {
            "status": "rejected_not_enough_gold",
            "required_gold": gold_cost,
            "needs_resync": True,
        }
    repo.add_profile_rewards(ctx.profile_id, coins_delta=coins_gain)
    return {
        "status": "bought_coins",
        "gold_spent": gold_cost,
        "coins_gained": coins_gain,
    }


def register_payment_ops(registry: dict[str, Any]) -> None:
    registry.update(
        {
            "verify_purchase": handle_verify_purchase,
            "check_android_balance": handle_verify_purchase,
            "buy_coins": handle_buy_coins,
            "gold_to_coins": handle_buy_coins,
        }
    )
