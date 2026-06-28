from __future__ import annotations

import asyncio
import argparse
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import ROOT_DIR, config
from .loop import run_once
from .market.binance import fetch_account_snapshot
from .storage import append_equity, iso_now, read_equity, read_recent_decisions, read_recent_rounds


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)

ACCOUNT_SAMPLE_SECONDS = 300


loop_status: dict[str, Any] = {
    "enabled": False,
    "running": False,
    "intervalSeconds": config.loop_interval_seconds,
    "lastStartedAt": None,
    "lastFinishedAt": None,
    "nextRunAt": None,
    "lastError": None,
}
scheduler_task: asyncio.Task[None] | None = None
account_cache: dict[str, Any] = {
    "snapshot": None,
    "fetched_at": None,
}


def _iso_after_seconds(seconds: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")


def _iso_from_datetime(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def _account_equity(account: dict[str, Any]) -> float:
    balance = float((account.get("balance") or {}).get("USDT") or 0)
    unrealized = sum(float(position.get("unrealized_profit") or 0) for position in account.get("positions", []))
    return balance + unrealized


def _account_available(account: dict[str, Any]) -> float:
    return float((account.get("balance") or {}).get("availableBalance") or 0)


def _empty_account() -> dict[str, Any]:
    return {"balance": {"USDT": 0, "availableBalance": 0}, "positions": [], "open_positions_count": 0}


async def get_dashboard_account_snapshot() -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    fetched_at = account_cache.get("fetched_at")
    cached = account_cache.get("snapshot")
    if isinstance(fetched_at, datetime) and cached and now - fetched_at < timedelta(seconds=ACCOUNT_SAMPLE_SECONDS):
        return cached

    sampled_at = _iso_from_datetime(now)
    if config.binance.api_key:
        try:
            account = await fetch_account_snapshot()
        except Exception as exc:  # noqa: BLE001
            account = {"error": str(exc), "balance": {"USDT": 0, "availableBalance": 0}, "positions": []}
    else:
        account = _empty_account()

    account = {
        **account,
        "sampledAt": sampled_at,
        "sampleIntervalSeconds": ACCOUNT_SAMPLE_SECONDS,
        "nextSampleAt": _iso_from_datetime(now + timedelta(seconds=ACCOUNT_SAMPLE_SECONDS)),
    }
    account_cache["snapshot"] = account
    account_cache["fetched_at"] = now

    if loop_status["enabled"] and config.binance.api_key and not account.get("error"):
        append_equity(
            {
                "timestamp": sampled_at,
                "equity": _account_equity(account),
                "available": _account_available(account),
                "positions": len(account.get("positions", [])),
                "source": "account_sample_5m",
            }
        )

    return account


async def scheduled_decision_loop() -> None:
    await asyncio.sleep(0.1)
    while loop_status["enabled"]:
        loop_status["nextRunAt"] = iso_now()
        await run_scheduled_decision("interval")
        if not loop_status["enabled"]:
            loop_status["nextRunAt"] = None
            break
        loop_status["nextRunAt"] = _iso_after_seconds(config.loop_interval_seconds)
        await asyncio.sleep(config.loop_interval_seconds)


async def run_scheduled_decision(reason: str) -> None:
    if loop_status["running"]:
        logger.warning("AI decision loop already running; skip tick: %s", reason)
        return
    loop_status["running"] = True
    loop_status["lastStartedAt"] = iso_now()
    loop_status["nextRunAt"] = None
    loop_status["lastError"] = None
    try:
        record_equity = bool(loop_status["enabled"])
        await run_once(record_equity=record_equity)
    except Exception as exc:  # noqa: BLE001
        logger.exception("scheduled AI decision loop failed")
        loop_status["lastError"] = str(exc)
    finally:
        loop_status["running"] = False
        loop_status["lastFinishedAt"] = iso_now()


def start_scheduler() -> dict[str, Any]:
    global scheduler_task
    if scheduler_task and not scheduler_task.done():
        loop_status["enabled"] = True
        return {"accepted": False, "message": "decision loop is already enabled", "loop": loop_status}
    loop_status["enabled"] = True
    loop_status["nextRunAt"] = iso_now()
    scheduler_task = asyncio.create_task(scheduled_decision_loop())
    return {"accepted": True, "message": "decision loop enabled", "loop": loop_status}


async def stop_scheduler() -> dict[str, Any]:
    global scheduler_task
    if not loop_status["enabled"] and not (scheduler_task and not scheduler_task.done()):
        loop_status["nextRunAt"] = None
        return {"accepted": False, "message": "decision loop is already disabled", "loop": loop_status}
    loop_status["enabled"] = False
    loop_status["nextRunAt"] = None
    if scheduler_task and not scheduler_task.done() and not loop_status["running"]:
        scheduler_task.cancel()
        try:
            await scheduler_task
        except asyncio.CancelledError:
            pass
    return {"accepted": True, "message": "decision loop disabled", "loop": loop_status}


@asynccontextmanager
async def lifespan(app: FastAPI):
    global scheduler_task
    if loop_status["enabled"]:
        scheduler_task = asyncio.create_task(scheduled_decision_loop())
    try:
        yield
    finally:
        loop_status["enabled"] = False
        if scheduler_task:
            scheduler_task.cancel()
            try:
                await scheduler_task
            except asyncio.CancelledError:
                pass
            scheduler_task = None


app = FastAPI(title="AI Trading Console", version="0.2.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

frontend_dist = ROOT_DIR / "frontend" / "dist"
if frontend_dist.exists():
    app.mount("/assets", StaticFiles(directory=frontend_dist / "assets"), name="assets")


@app.get("/api/state")
async def api_state() -> dict[str, Any]:
    account = await get_dashboard_account_snapshot()
    rounds = read_recent_rounds(50)
    equity = read_equity(500)
    decisions = read_recent_decisions(100)
    return {
        "rounds": rounds,
        "equity": equity,
        "decisions": decisions,
        "account": account,
        "loop": loop_status,
        "config": {
            "dryRun": config.dry_run,
            "testnet": config.binance.testnet,
            "symbols": list(config.symbols),
            "loopIntervalSeconds": config.loop_interval_seconds,
            "autoStartLoop": loop_status["enabled"],
        },
    }


@app.get("/api/health")
async def api_health() -> dict[str, Any]:
    rounds = read_recent_rounds(5)
    decisions = read_recent_decisions(50)
    latest_round = rounds[-1] if rounds else {}
    return {
        "ok": True,
        "loop": loop_status,
        "config": {
            "dryRun": config.dry_run,
            "testnet": config.binance.testnet,
            "symbols": list(config.symbols),
            "loopIntervalSeconds": config.loop_interval_seconds,
            "autoStartLoop": loop_status["enabled"],
        },
        "rounds": rounds,
        "decisions": decisions,
        "latest_execution": latest_round.get("execution", []),
    }


@app.post("/api/run-once")
async def api_run_once() -> dict[str, Any]:
    if loop_status["running"]:
        return {"accepted": False, "message": "decision loop is already running", "loop": loop_status}
    asyncio.create_task(run_scheduled_decision("manual"))
    return {"accepted": True, "message": "manual decision round started", "loop": loop_status}


@app.post("/api/loop/start")
async def api_loop_start() -> dict[str, Any]:
    return start_scheduler()


@app.post("/api/loop/stop")
async def api_loop_stop() -> dict[str, Any]:
    return await stop_scheduler()


@app.get("/{path:path}", response_model=None)
async def spa(path: str):
    index_path = frontend_dist / "index.html"
    if index_path.exists() and (not path.startswith("api/")):
        return FileResponse(index_path)
    return {"message": "Frontend is not built yet. Run npm --prefix frontend run build."}


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser(description="Run the AI Trading FastAPI console.")
    parser.add_argument("--host", default="0.0.0.0", help="Bind host.")
    parser.add_argument("--port", type=int, default=config.web_port, help="Bind port.")
    parser.add_argument(
        "--auto-start-loop",
        action="store_true",
        help="Start the scheduled AI decision loop when the API starts.",
    )
    args = parser.parse_args()

    loop_status["enabled"] = args.auto_start_loop
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
