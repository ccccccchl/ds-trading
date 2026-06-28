from __future__ import annotations

from copy import deepcopy
from typing import Any

from ..config import config


def apply_risk_guard(decisions: list[dict[str, Any]], ctx: dict[str, Any]) -> list[dict[str, Any]]:
    account = ctx["account"]
    prices = ctx["prices"]
    out: list[dict[str, Any]] = []
    positions = account.get("positions", [])
    total_margin_used = sum(
        abs(float(position.get("position_amt") or 0))
        * float(position.get("mark_price") or position.get("entry_price") or 0)
        / max(1, float(position.get("leverage") or 1))
        for position in positions
    )
    equity = float((account.get("balance") or {}).get("USDT") or 0) + sum(
        float(position.get("unrealized_profit") or 0) for position in positions
    )
    total_margin_cap = (config.max_total_margin_percent / 100) * equity

    for decision in decisions:
        validated = deepcopy(decision)
        validated["execution"] = None
        action = decision.get("action")
        symbol = decision.get("symbol")

        if action == "HOLD":
            out.append(validated)
            continue

        if action == "CLOSE":
            position = next((row for row in positions if row.get("symbol") == symbol), None)
            if not position:
                validated["rejection_reason"] = "没有可平仓的持仓"
            else:
                side = "sell" if position.get("side") == "LONG" else "buy"
                quantity = float(position.get("quantity") or 0)
                mark_price = float(position.get("mark_price") or 0)
                validated["execution"] = {
                    "side": side,
                    "position_side": position.get("side"),
                    "quantity": quantity,
                    "notional_usdt": quantity * mark_price,
                    "margin_usdt": 0,
                    "leverage": float(position.get("leverage") or 1),
                    "stop_loss": 0,
                    "take_profit": 0,
                }
            out.append(validated)
            continue

        exit_plan = decision.get("exit_plan") or {}
        stop_loss = decision.get("stop_loss", exit_plan.get("stop_loss"))
        take_profit = decision.get("take_profit", exit_plan.get("take_profit"))
        invalidation = decision.get("invalidation_condition") or exit_plan.get("invalidation_condition")
        if stop_loss is None or take_profit is None or not invalidation:
            validated["rejection_reason"] = "开仓缺少 stop_loss/take_profit/invalidation_condition"
            out.append(validated)
            continue

        leverage = round(float(decision.get("leverage") or config.leverage_min))
        leverage = max(config.leverage_min, min(config.leverage_max, leverage))
        percent = float(decision.get("position_size_percent") or 0)
        if percent <= 0:
            validated["rejection_reason"] = "position_size_percent 必须为正"
            out.append(validated)
            continue
        percent = min(percent, config.max_single_margin_percent)

        margin = (float((account.get("balance") or {}).get("availableBalance") or 0) * percent) / 100
        if total_margin_used + margin > total_margin_cap:
            validated["rejection_reason"] = (
                f"总保证金将超过 {config.max_total_margin_percent}% 上限，"
                f"剩余额度 {(total_margin_cap - total_margin_used):.2f} USDT"
            )
            out.append(validated)
            continue

        price = float(prices.get(symbol) or 0)
        if price <= 0:
            validated["rejection_reason"] = f"缺少 {symbol} 现价"
            out.append(validated)
            continue

        existing = next((row for row in positions if row.get("symbol") == symbol), None)
        if existing:
            want_side = "LONG" if action == "LONG" else "SHORT"
            if existing.get("side") != want_side:
                validated["rejection_reason"] = f"已有 {existing.get('side')} 持仓，需先 CLOSE 才能反手"
            else:
                validated["rejection_reason"] = "已有同向持仓，禁止加仓（应输出 HOLD）"
            out.append(validated)
            continue

        stop_loss = float(stop_loss)
        take_profit = float(take_profit)
        if action == "LONG" and (stop_loss >= price or take_profit <= price):
            validated["rejection_reason"] = "LONG 需要 stop_loss < price < take_profit"
            out.append(validated)
            continue
        if action == "SHORT" and (stop_loss <= price or take_profit >= price):
            validated["rejection_reason"] = "SHORT 需要 take_profit < price < stop_loss"
            out.append(validated)
            continue

        notional = margin * leverage
        quantity = float(decision.get("quantity") or 0) or (notional / price)
        validated["execution"] = {
            "side": "buy" if action == "LONG" else "sell",
            "position_side": "LONG" if action == "LONG" else "SHORT",
            "quantity": quantity,
            "notional_usdt": notional,
            "margin_usdt": margin,
            "leverage": leverage,
            "stop_loss": stop_loss,
            "take_profit": take_profit,
        }
        total_margin_used += margin
        out.append(validated)

    return out
