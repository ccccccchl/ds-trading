from __future__ import annotations

import logging
import random
import time
from datetime import datetime, timezone
from typing import Any

from .ai.deepseek import call_deepseek
from .ai.prompt import build_user_prompt
from .config import config
from .exec.executor import execute_decisions
from .market.binance import build_market_snapshot, fetch_account_snapshot
from .risk.guard import apply_risk_guard
from .storage import append_equity, append_round, iso_now, load_or_init_state, read_recent_decisions, save_state


logger = logging.getLogger(__name__)


def empty_account() -> dict[str, Any]:
    return {"balance": {"USDT": 0, "availableBalance": 0}, "positions": [], "open_positions_count": 0}


async def run_once(record_equity: bool = True) -> dict[str, Any] | None:
    started = time.perf_counter()
    run_id = f"arena_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}_{random.randrange(0x100000, 0xFFFFFF):x}"
    logger.info("loop run start: %s dry_run=%s testnet=%s", run_id, config.dry_run, config.binance.testnet)

    if config.binance.api_key:
        try:
            account = await fetch_account_snapshot()
        except Exception as exc:  # noqa: BLE001
            logger.exception("fetch_account_snapshot failed; using empty account")
            account = {**empty_account(), "error": str(exc)}
    else:
        account = empty_account()

    market = await build_market_snapshot(config.symbols)
    if not market.get("symbols"):
        logger.error("market snapshot has no symbols; skip this round")
        return None
    failed_symbols = market.get("failed_symbols") or []
    if failed_symbols:
        logger.warning(
            "market snapshot incomplete; continue with remaining symbols: run_id=%s requested=%s fetched=%s failed=%s",
            run_id,
            len(market.get("requested_symbols") or config.symbols),
            len(market["symbols"]),
            ",".join(str(row.get("symbol")) for row in failed_symbols),
        )

    initial_capital = max(float((account.get("balance") or {}).get("USDT") or 0), 100) if (account.get("balance") or {}).get("USDT") else 1500
    state = load_or_init_state(initial_capital)
    equity = float((account.get("balance") or {}).get("USDT") or 0) + sum(
        float(position.get("unrealized_profit") or 0) for position in account.get("positions", [])
    )
    state.peak_equity = max(state.peak_equity, equity)

    recent = [
        {
            "timestamp": row.get("timestamp"),
            "symbol": row.get("symbol"),
            "action": row.get("action"),
            "confidence": row.get("confidence"),
            "leverage": row.get("leverage"),
            "position_size_percent": row.get("position_size_percent"),
            "reasoning": row.get("reasoning"),
            "execution_status": row.get("execution_status"),
        }
        for row in read_recent_decisions(20)
    ]

    user_prompt = build_user_prompt(
        {
            "account": account,
            "market": market,
            "recent_decisions": recent,
            "started_at": state.started_at,
            "initial_capital": state.initial_capital,
            "peak_equity": state.peak_equity,
            "today_pnl_usdt": 0,
            "total_pnl_usdt": equity - state.initial_capital,
            "consecutive_equity_drop_rounds": state.consecutive_equity_drop_rounds,
            "loss_cooldown_active": bool(state.loss_cooldown_until),
            "loss_cooldown_until": state.loss_cooldown_until,
        }
    )
    logger.info("prompt built: run_id=%s chars=%s symbols=%s", run_id, len(user_prompt), len(market["symbols"]))

    ai = await call_deepseek(user_prompt)
    prices = {symbol: market["markets"][symbol]["price"] for symbol in market["symbols"]}
    validated = apply_risk_guard(ai.get("decisions", []), {"account": account, "prices": prices})
    execution = await execute_decisions(validated)

    timestamp = iso_now()
    round_row = {
        "run_id": run_id,
        "timestamp": timestamp,
        "ai_response": ai,
        "ai_usage": (ai.get("_api") or {}).get("usage"),
        "ai_cost_cny": (ai.get("_api") or {}).get("cost_cny"),
        "ai_elapsed_ms": (ai.get("_api") or {}).get("elapsed_ms"),
        "execution": execution,
        "account_before": account,
        "prompt_chars": len(user_prompt),
        "market_symbols": market["symbols"],
        "market_failed_symbols": failed_symbols,
    }
    append_round(round_row)
    if record_equity:
        append_equity(
            {
                "timestamp": timestamp,
                "equity": equity,
                "available": (account.get("balance") or {}).get("availableBalance", 0),
                "positions": len(account.get("positions", [])),
                "source": "decision_loop",
            }
        )
    save_state(state)
    logger.info(
        "loop run done: run_id=%s elapsed_ms=%.0f",
        run_id,
        (time.perf_counter() - started) * 1000,
    )
    return round_row
