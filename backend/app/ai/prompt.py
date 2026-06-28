from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

from ..config import ROOT_DIR, config


SYSTEM_PROMPT_PATH = ROOT_DIR / "system_prompt.txt"

PROJECT_SYSTEM_PROMPT_OVERRIDES = f"""
# PROJECT-SPECIFIC EXECUTION OVERRIDES

The base prompt above is the trading philosophy and risk framework. For this project, the live execution contract below has priority whenever there is a conflict:

- Exchange: Binance USDT-M Futures, not Hyperliquid.
- Asset universe: use only the symbols provided in the user prompt under market_snapshot.symbols.
- Timeframes: use 15m for execution timing, 1h for trend confirmation, and 4h for broader regime context unless the user prompt says otherwise.
- Output exactly one valid JSON object only. No markdown, no prose, no comments.
- Output schema must be the project's multi-symbol schema: top-level "decisions", "portfolio_summary", and "position_reports".
- Each decision action must be one of: LONG, SHORT, HOLD, CLOSE.
- Do not output the single-decision nof1 schema with "signal" and "coin"; the execution system cannot parse it.
- Use Chinese for all natural-language values. Keep JSON keys, symbols, and action values in English.
- Leverage must be an integer from {config.leverage_min} to {config.leverage_max}.
- Opening LONG/SHORT decisions must include stop_loss, take_profit, invalidation_condition, risk_usd, and expected_reward_usd.
- Evaluate LONG and SHORT symmetrically. Perpetual futures can profit from downside; bearish trend continuation is a valid setup, not a failure case.
- Do not default to LONG because an asset is oversold, funding is negative, or price has fallen. Those are only reversal hints when confirmed by price reclaiming levels and momentum improving.
- When price is below key EMAs, 15m/1h momentum is negative, relative strength is weak, and OI/taker flow confirms selling pressure, prefer SHORT over contrarian LONG.
""".strip()


def _load_system_prompt() -> str:
    try:
        base_prompt = SYSTEM_PROMPT_PATH.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        base_prompt = (
            "You are an autonomous trading agent managing a real-money Binance USDT-M futures account. "
            "Return one valid JSON object only."
        )
    return f"{base_prompt}\n\n---\n\n{PROJECT_SYSTEM_PROMPT_OVERRIDES}"


SYSTEM_PROMPT = _load_system_prompt()

ALLOWED_ACTIONS = ["LONG", "SHORT", "HOLD", "CLOSE"]

OUTPUT_SCHEMA: dict[str, Any] = {
    "decisions": [
        {
            "symbol": "Exactly one symbol from market_snapshot.symbols",
            "action": "LONG | SHORT | HOLD | CLOSE",
            "confidence": "number from 0.01 to 1.0; for HOLD, confidence in not trading",
            "leverage": f"integer leverage from {config.leverage_min} to {config.leverage_max}",
            "position_size_percent": "percent of current available USDT margin to allocate; 0 for HOLD or CLOSE",
            "quantity": "optional contract quantity; if omitted, system derives from position_size_percent",
            "reasoning": "中文简要说明该币种决策原因，不超过 120 字",
            "market_regime": "中文行情状态标签，例如趋势、震荡、突破、反转、高波动、低流动性",
            "opportunity_level": "中文机会等级：无机会 | 观察 | 小仓试探 | 高确定性",
            "opportunity_rank": "1-10 integer; 1 is the strongest relative opportunity",
            "directional_bias": "LONG_EDGE | SHORT_EDGE | NO_EDGE; compare both sides before choosing action",
            "long_case": "Chinese summary of the bullish case; write '无明显多头优势' when weak",
            "short_case": "Chinese summary of the bearish case; write '无明显空头优势' when weak",
            "relative_strength_note": "中文说明该币种相对其他币种的强弱",
            "trigger_price_area": "中文写出等待触发的明确价格区域或条件",
            "previous_decision_review": "中文复盘最近同币种判断；无历史则写'无历史复盘'",
            "thesis": "中文交易假设，或说明为什么 HOLD",
            "opportunity_cost_note": "中文说明继续空仓/观望的机会成本",
            "public_commentary": "中文，写给前端 MODELCHAT 的简短公开复盘，不超过 70 字",
            "risk_level": "中文风险级别：低 | 中 | 高",
            "exit_plan": {
                "stop_loss": "LONG/SHORT stop; HOLD can be null",
                "take_profit": "LONG/SHORT target; HOLD can be null",
                "invalidation_condition": "中文，交易假设失效条件",
                "review_cadence": "中文，后续观察或复盘节奏",
            },
            "risk_usd": "estimated USDT risk to stop_loss; 0 for HOLD",
            "expected_reward_usd": "estimated USDT reward to take_profit; 0 for HOLD",
            "stop_loss": "required number for LONG or SHORT; null for HOLD",
            "take_profit": "required number for LONG or SHORT; null for HOLD",
            "invalidation_condition": "required Chinese invalidation condition for LONG/SHORT",
        }
    ],
    "portfolio_summary": (
        "中文组合总结，必须包含 OPEN/CLOSE/持仓 HOLD/观望 HOLD 的计数、当前权益、"
        "目标差距、Sharpe 估计、Top 1-3 关注币种，以及本轮节奏：attack/defend/hold/wait"
    ),
    "position_reports": [
        {
            "side": "LONG | SHORT",
            "coin": "symbol with current open position",
            "leverage": "current or intended leverage",
            "notional": "estimated USDT notional",
            "exit_plan": "take-profit, stop-loss, or invalidation condition",
            "unrealized_pnl": "current unrealized P&L if available",
            "hold_or_close": "HOLD | CLOSE",
        }
    ],
}

INSTRUCTIONS = [
    "Return JSON only. No markdown.",
    "All natural-language content must be written in Chinese.",
    "Critical data order rule: every candle, price, and signal array is oldest_to_newest; the last item is the newest.",
    "Analyze only the symbols listed in market_snapshot.symbols.",
    "Return exactly one decision for every symbol in market_snapshot.symbols.",
    "Each symbol decision may independently be LONG, SHORT, CLOSE, or HOLD.",
    "Before choosing action, compare the bullish case and bearish case for that symbol. Pick SHORT when the bearish case has better risk-reward than the bullish case.",
    "SHORT is not only for extreme crashes. A clean downtrend continuation, failed reclaim, lower high, weak relative strength, rising OI with falling price, or sell-dominant taker flow can justify SHORT.",
    "Oversold RSI, negative funding, or a sharp drop are not standalone LONG signals. Require confirmation before using them as reversal-long evidence.",
    "If the market is broadly risk-off, do not force dip-buying; rank the best downside opportunities and use SHORT when the stop/target geometry is valid.",
    "portfolio_summary must summarize this round once, including counts of OPEN, CLOSE, existing-position HOLD, observation HOLD, current equity, target gap, Sharpe estimate, top 1-3 focus symbols, and portfolio tempo.",
    "Use funding rate and open interest as context; do not overtrade solely because derivatives indicators moved.",
    "Use enhanced derivatives context to confirm setups: OI change, funding percentile/z-score, taker buy/sell flow, long/short ratios, and relative strength versus BTC.",
    "Treat crowded long/short ratios and extreme funding as risk context, not standalone entry signals.",
    "Every decision must include a meaningful confidence score.",
    "Rank all symbols by current opportunity quality using opportunity_rank.",
    "Every decision must include opportunity_level, opportunity_rank, relative_strength_note, trigger_price_area, and previous_decision_review.",
    "Every decision must include public_commentary, risk_level, and exit_plan.",
    "Keep each per-symbol reasoning under 120 Chinese characters and public_commentary under 70 Chinese characters.",
    "For existing positions, first check whether stop_loss, take_profit, or invalidation_condition is hit; if not, output HOLD.",
    "Include position_reports for every open position.",
    "Use recent_decisions_oldest_to_newest to review whether earlier HOLD decisions missed meaningful moves.",
    f"Leverage must be an integer from {config.leverage_min} to {config.leverage_max}.",
    "Use position_size_percent to manage capital across symbols. It is margin allocation from availableBalance; leverage then determines notional exposure.",
    f"Small probe: 3%-5% available margin. Normal trade: 5%-8%. High conviction: 8%-12%. Single-trade hard max: {config.max_single_margin_percent}%. Total open margin hard max: {config.max_total_margin_percent}% of equity.",
    "Long-term empty positioning has opportunity cost; each symbol must evaluate whether waiting is better than a probe.",
    "Do not trade merely to avoid being idle.",
    "If a setup is not worthwhile, return HOLD and name the trigger you are waiting for.",
    "If you want to close an existing position, return CLOSE with the symbol.",
    f"You may have at most {config.max_open_positions} open symbols at the same time.",
    "Use 15m for execution timing, 1h for trend confirmation, and 4h for broader regime context.",
    "Before opening, estimate risk_usd and expected_reward_usd using proposed size, entry area, stop_loss, and take_profit.",
    "Opening trades without stop_loss, take_profit, and invalidation_condition will be rejected.",
    "Fees, slippage, and funding reduce net returns; do not churn low-conviction trades.",
]


def _round(value: Any, digits: int = 4) -> float | int | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:
        return None
    rounded = round(number, digits)
    return int(rounded) if rounded.is_integer() else rounded


def _parse_iso(value: str) -> datetime:
    normalized = value.replace("Z", "+00:00")
    normalized = re.sub(r"(\.\d{6})\d+([+-]\d{2}:\d{2})$", r"\1\2", normalized)
    return datetime.fromisoformat(normalized)


def _json_block(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, default=str)


def _last_items(rows: list[Any], count: int = 20) -> list[Any]:
    return rows[-count:] if len(rows) > count else rows


def _price_series(klines: list[dict[str, Any]], count: int = 20) -> list[float | int | None]:
    return [_round(row.get("close"), 8) for row in _last_items(klines, count)]


def _volume_stats(klines: list[dict[str, Any]]) -> dict[str, Any]:
    if not klines:
        return {"current_volume": None, "average_volume": None}
    volumes = [float(row.get("volume") or 0) for row in klines]
    return {
        "current_volume": _round(volumes[-1], 4),
        "average_volume": _round(sum(volumes) / len(volumes), 4),
    }


def _position_notional(position: dict[str, Any]) -> float | int | None:
    quantity = abs(float(position.get("quantity") or position.get("position_amt") or 0))
    price = float(position.get("mark_price") or position.get("entry_price") or 0)
    return _round(quantity * price, 4)


def _format_positions(account: dict[str, Any]) -> list[dict[str, Any]]:
    positions = []
    for position in account.get("positions", []):
        positions.append(
            {
                "symbol": position.get("symbol"),
                "side": position.get("side"),
                "quantity": _round(position.get("quantity"), 8),
                "entry_price": _round(position.get("entry_price"), 8),
                "current_price": _round(position.get("mark_price"), 8),
                "liquidation_price": position.get("liquidation_price"),
                "unrealized_pnl": _round(position.get("unrealized_profit"), 4),
                "leverage": _round(position.get("leverage"), 2),
                "exit_plan": {
                    "profit_target": position.get("take_profit"),
                    "stop_loss": position.get("stop_loss"),
                    "invalidation_condition": position.get("invalidation_condition"),
                },
                "confidence": position.get("confidence"),
                "risk_usd": position.get("risk_usd"),
                "notional_usd": _position_notional(position),
            }
        )
    return positions


def _format_symbol_section(symbol: str, snapshot: dict[str, Any]) -> str:
    indicators = snapshot.get("technical_indicators") or {}
    i15 = indicators.get("15m") or {}
    i1h = indicators.get("1h") or {}
    i4h = indicators.get("4h") or {}
    k15 = snapshot.get("klines_15m") or []
    k1h = snapshot.get("klines_1h") or []
    k4h = snapshot.get("klines_4h") or []
    volume_4h = _volume_stats(k4h)
    derivatives_context = snapshot.get("derivatives_context") or {}
    relative_strength = snapshot.get("relative_strength") or {}

    lines = [
        f"### ALL {symbol} DATA",
        "",
        "**Current Snapshot:**",
        f"- current_price = {_round(snapshot.get('price'), 8)}",
        f"- mark_price = {_round(snapshot.get('mark_price'), 8)}",
        f"- price_change_24h_percent = {_round(snapshot.get('price_change_24h_percent'), 4)}",
        f"- relative_strength = {_json_block(relative_strength)}",
        f"- current_ema20_15m = {_round(i15.get('ema20'), 8)}",
        f"- current_macd_15m = {_json_block(i15.get('macd') or {})}",
        f"- current_rsi14_15m = {_round(i15.get('rsi14'), 4)}",
        "",
        "**Perpetual Futures Metrics:**",
        f"- Open Interest: Latest: {_round(snapshot.get('open_interest'), 4)}",
        f"- Funding Rate: {_round(snapshot.get('funding_rate'), 8)}",
        f"- Next Funding Time: {snapshot.get('next_funding_time')}",
        "",
        "**Enhanced Perpetual Futures Context:**",
        "```json",
        _json_block(derivatives_context),
        "```",
        "",
        "**Order Book Snapshot:**",
        "```json",
        _json_block(snapshot.get("order_book") or {}),
        "```",
        "",
        "**Intraday Series (15-minute intervals, oldest -> latest):**",
        "",
        f"Close prices: {_json_block(_price_series(k15))}",
        "",
        "**15m Indicator Summary:**",
        "```json",
        _json_block(i15),
        "```",
        "",
        "**Trend Confirmation (1-hour timeframe, oldest -> latest):**",
        "",
        f"Close prices: {_json_block(_price_series(k1h))}",
        "",
        "1h indicators:",
        "```json",
        _json_block(i1h),
        "```",
        "",
        "**Longer-term Context (4-hour timeframe, oldest -> latest):**",
        "",
        f"20-Period EMA: {_round(i4h.get('ema20'), 8)} vs. 50-Period EMA: {_round(i4h.get('ema50'), 8)}",
        f"14-Period ATR: {_round(i4h.get('atr14'), 4)}",
        f"Current Volume: {volume_4h['current_volume']} vs. Average Volume: {volume_4h['average_volume']}",
        f"Close prices: {_json_block(_price_series(k4h))}",
        "",
        "4h indicators:",
        "```json",
        _json_block(i4h),
        "```",
    ]
    return "\n".join(lines)


def build_user_prompt(input_data: dict[str, Any]) -> str:
    account = input_data["account"]
    market = input_data["market"]
    started_at = input_data["started_at"]
    minutes_since_start = max(0, int((datetime.now(timezone.utc) - _parse_iso(started_at)).total_seconds() / 60))
    current_equity = float((account.get("balance") or {}).get("USDT") or 0) + sum(
        float(position.get("unrealized_profit") or 0) for position in account.get("positions", [])
    )
    peak_equity = float(input_data["peak_equity"])
    drawdown = max(0, peak_equity - current_equity)
    drawdown_pct = (drawdown / peak_equity) * 100 if peak_equity > 0 else 0
    total_pnl = float(input_data["total_pnl_usdt"])
    initial_capital = float(input_data["initial_capital"])
    total_return_pct = (total_pnl / initial_capital) * 100 if initial_capital else 0
    available_cash = float((account.get("balance") or {}).get("availableBalance") or 0)

    symbol_sections = [
        _format_symbol_section(symbol, market["markets"][symbol])
        for symbol in market.get("symbols", [])
        if symbol in market.get("markets", {})
    ]

    market_snapshot_reference = {
        "timestamp": market.get("timestamp"),
        "symbols": market.get("symbols", []),
        "failed_symbols": market.get("failed_symbols", []),
        "requested_symbols": market.get("requested_symbols", []),
        "macro_context": market.get("macro_context"),
    }
    account_performance = {
        "started_at": started_at,
        "minutes_since_start": minutes_since_start,
        "current_equity": _round(current_equity, 4),
        "initial_capital": _round(initial_capital, 4),
        "peak_equity": _round(peak_equity, 4),
        "target_equity_usdt": config.target_equity_usdt,
        "sharpe_ratio_estimate": input_data.get("sharpe_estimate"),
        "total_pnl_usdt": _round(total_pnl, 4),
        "total_return_percent": _round(total_return_pct, 4),
        "current_drawdown_usdt": _round(drawdown, 4),
        "current_drawdown_percent": _round(drawdown_pct, 4),
        "today_pnl_usdt": _round(input_data.get("today_pnl_usdt", 0), 4),
    }
    safety_context = {
        "consecutive_equity_drop_rounds": input_data.get("consecutive_equity_drop_rounds", 0),
        "loss_cooldown_active": input_data.get("loss_cooldown_active", False),
        "loss_cooldown_until": input_data.get("loss_cooldown_until"),
        "loss_cooldown_rule": "3 consecutive equity drops of at least 0.5 USDT trigger cooldown",
    }
    portfolio_context = {
        "model_id": config.deepseek.model,
        "exchange": "Binance USDT-M Futures",
        "asset_universe": market.get("symbols", []),
        "max_open_positions": config.max_open_positions,
        "position_size_formula": "position_notional_usdt = availableBalance * (position_size_percent / 100) * leverage; quantity = position_notional_usdt / current_price",
        "risk_formula": "risk_usd is approximate loss from entry to stop_loss for the proposed quantity; do not multiply risk_usd by leverage again.",
        "execution_costs": "Fees, slippage, and funding are real. Prefer fewer, higher-conviction trades when expected net PnL is positive after costs.",
        "position_rules": {
            "no_pyramiding": "Do not add to an existing same-direction position.",
            "one_position_per_symbol": "Do not open the opposite side while a symbol already has a position.",
            "open_trade_exit_plan_required": "For LONG or SHORT, provide stop_loss, take_profit, and invalidation_condition.",
            "existing_position_default": "If no invalidation is hit, default to HOLD.",
        },
    }

    return "\n".join(
        [
            f"It has been {minutes_since_start} minutes since you started trading.",
            "",
            "Below, we are providing you with a variety of state data, price data, and predictive signals so you can discover alpha. Below that is your current account information, value, performance, positions, recent decisions, and the exact output contract.",
            "",
            "CRITICAL: ALL OF THE PRICE OR SIGNAL DATA BELOW IS ORDERED: OLDEST -> NEWEST",
            "",
            "The last element in every array is the most recent data point. Do not reverse the order.",
            "",
            "Timeframes note: This Binance implementation provides intraday series at 15-minute intervals, trend confirmation at 1-hour intervals, and longer-term context at 4-hour intervals.",
            "",
            "---",
            "",
            "## CURRENT MARKET STATE FOR ALL COINS",
            "",
            "\n\n---\n\n".join(symbol_sections),
            "",
            "---",
            "",
            "## MACRO AND MARKET SNAPSHOT REFERENCE",
            "",
            "```json",
            _json_block(market_snapshot_reference),
            "```",
            "",
            "## HERE IS YOUR ACCOUNT INFORMATION & PERFORMANCE",
            "",
            "**Performance Metrics:**",
            f"- Current Total Return (percent): {_round(total_return_pct, 4)}%",
            f"- Sharpe Ratio: {input_data.get('sharpe_estimate')}",
            f"- Current Drawdown (percent): {_round(drawdown_pct, 4)}%",
            "",
            "**Account Status:**",
            f"- Available Cash: ${_round(available_cash, 4)}",
            f"- Current Account Value: ${_round(current_equity, 4)}",
            f"- Peak Account Value: ${_round(peak_equity, 4)}",
            f"- Target Account Value: ${config.target_equity_usdt}",
            "",
            "**Account Performance Object:**",
            "```json",
            _json_block(account_performance),
            "```",
            "",
            "**Current Live Positions & Performance:**",
            "```json",
            _json_block(_format_positions(account)),
            "```",
            "",
            "**Raw Account Snapshot:**",
            "```json",
            _json_block(account),
            "```",
            "",
            "**Recent Decisions (oldest -> newest):**",
            "```json",
            _json_block(input_data.get("recent_decisions", [])),
            "```",
            "",
            "**Recent Execution Errors (oldest -> newest):**",
            "```json",
            _json_block(input_data.get("recent_execution_errors", [])),
            "```",
            "",
            "**Safety Context:**",
            "```json",
            _json_block(safety_context),
            "```",
            "",
            "**Portfolio Context:**",
            "```json",
            _json_block(portfolio_context),
            "```",
            "",
            "## REQUIRED OUTPUT FORMAT",
            "",
            "Return one valid JSON object only. Do not include markdown fences, prose, or comments in your response.",
            "",
            "**Allowed actions:**",
            "```json",
            _json_block(ALLOWED_ACTIONS),
            "```",
            "",
            "**Output schema:**",
            "```json",
            _json_block(OUTPUT_SCHEMA),
            "```",
            "",
            "**Decision instructions:**",
            "```json",
            _json_block(INSTRUCTIONS),
            "```",
            "",
            "Based on the above data, provide your trading decisions in the required JSON format.",
        ]
    )
