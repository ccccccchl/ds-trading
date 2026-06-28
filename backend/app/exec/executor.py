from __future__ import annotations

import logging
from typing import Any

from ..config import config
from ..market.binance import place_market_order, place_stop_order, set_leverage


logger = logging.getLogger(__name__)


async def execute_decisions(decisions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    results = []
    for decision in decisions:
        try:
            results.append(await execute_one(decision))
        except Exception as exc:  # noqa: BLE001 - execution errors must be persisted for audit
            logger.exception("execute_one failed for %s", decision.get("symbol"))
            results.append(
                {
                    "symbol": decision.get("symbol"),
                    "action": decision.get("action"),
                    "status": "error",
                    "message": str(exc),
                }
            )
    return results


async def execute_one(decision: dict[str, Any]) -> dict[str, Any]:
    symbol = decision.get("symbol")
    action = decision.get("action")
    execution = decision.get("execution")

    if action == "HOLD":
        return {"symbol": symbol, "action": "HOLD", "status": "skipped", "message": "模型选择 HOLD，未下单"}
    if decision.get("rejection_reason"):
        return {"symbol": symbol, "action": action, "status": "rejected", "message": decision["rejection_reason"]}
    if not execution:
        return {"symbol": symbol, "action": action, "status": "rejected", "message": "风控未通过"}

    if config.dry_run:
        logger.info("[DRY_RUN] would place order: %s %s %s", action, symbol, execution)
        return {
            "symbol": symbol,
            "action": action,
            "status": "dry_run",
            "message": f"DRY_RUN: {action} {symbol} qty={float(execution['quantity']):.6f} lev={execution['leverage']}x",
            "raw": execution,
        }

    if action == "CLOSE":
        order = await place_market_order(
            symbol,
            execution["side"],
            execution["quantity"],
            reduce_only=True,
            position_side=execution.get("position_side"),
        )
        return {
            "symbol": symbol,
            "action": "CLOSE",
            "status": "executed",
            "message": f"CLOSE 成交: {symbol} qty={execution['quantity']}",
            "raw": order,
        }

    await set_leverage(symbol, int(execution["leverage"]))
    entry = await place_market_order(
        symbol,
        execution["side"],
        execution["quantity"],
        position_side=execution.get("position_side"),
    )
    opposite_side = "sell" if execution["side"] == "buy" else "buy"
    stop_loss = await _safe_stop(symbol, opposite_side, execution, "STOP_MARKET", "stop_loss")
    take_profit = await _safe_stop(symbol, opposite_side, execution, "TAKE_PROFIT_MARKET", "take_profit")
    return {
        "symbol": symbol,
        "action": action,
        "status": "executed",
        "message": f"{action} {symbol} 成交，SL={execution['stop_loss']} TP={execution['take_profit']}",
        "raw": {"entry": entry, "sl": stop_loss, "tp": take_profit},
    }


async def _safe_stop(
    symbol: str,
    side: str,
    execution: dict[str, Any],
    order_type: str,
    key: str,
) -> Any:
    try:
        return await place_stop_order(
            symbol,
            side,
            execution["quantity"],
            execution[key],
            order_type,
            position_side=execution.get("position_side"),
            reduce_only=True,
        )
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}
