from __future__ import annotations

import asyncio

from backend.app.ai.prompt import SYSTEM_PROMPT, build_user_prompt
from backend.app.config import DATA_DIR, config
from backend.app.loop import empty_account
from backend.app.market.binance import build_market_snapshot
from backend.app.storage import load_or_init_state, read_recent_decisions


async def main() -> None:
    account = empty_account()
    market = await build_market_snapshot(config.symbols)
    state = load_or_init_state(1500)
    prompt = build_user_prompt(
        {
            "account": account,
            "market": market,
            "recent_decisions": read_recent_decisions(20),
            "started_at": state.started_at,
            "initial_capital": state.initial_capital,
            "peak_equity": state.peak_equity,
            "today_pnl_usdt": 0,
            "total_pnl_usdt": 0,
            "consecutive_equity_drop_rounds": state.consecutive_equity_drop_rounds,
            "loss_cooldown_active": bool(state.loss_cooldown_until),
            "loss_cooldown_until": state.loss_cooldown_until,
        }
    )
    (DATA_DIR / "preview-system.txt").write_text(SYSTEM_PROMPT, encoding="utf-8")
    (DATA_DIR / "preview-user.md").write_text(prompt, encoding="utf-8")
    print(f"wrote {DATA_DIR / 'preview-system.txt'}")
    print(f"wrote {DATA_DIR / 'preview-user.md'}")


if __name__ == "__main__":
    asyncio.run(main())
