from __future__ import annotations

import asyncio
import json
import logging
import math
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any

from .indicators import compute_indicators
from ..config import config


logger = logging.getLogger(__name__)
LIVE_PUBLIC_BASE = "https://fapi.binance.com"
LIVE_FAPI = f"{LIVE_PUBLIC_BASE}/fapi/v1"
PUBLIC_BASE = LIVE_PUBLIC_BASE
FAPI = LIVE_FAPI
FUTURES_DATA = f"{LIVE_PUBLIC_BASE}/futures/data"
MARKET_SNAPSHOT_ATTEMPTS = 3
MARKET_SNAPSHOT_RETRY_DELAY_SECONDS = 1.0
_exchange: Any | None = None
_position_side_dual: bool | None = None


def _fetch_json_sync(url: str) -> Any:
    request = urllib.request.Request(url, headers={"User-Agent": "ai-trading-fastapi/0.1"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


async def fetch_json(url: str) -> Any:
    return await asyncio.to_thread(_fetch_json_sync, url)


def _iso_from_ms(value: int | float) -> str:
    return datetime.fromtimestamp(value / 1000, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def _round(value: float, digits: int) -> float:
    return round(value, digits)


def _safe_float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:
        return None
    return number


def _round_optional(value: Any, digits: int) -> float | None:
    number = _safe_float(value)
    return round(number, digits) if number is not None else None


def _as_rows(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, list):
        return []
    return [row for row in payload if isinstance(row, dict)]


def _last_row(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return rows[-1] if rows else {}


def _mean(values: list[float]) -> float | None:
    values = [value for value in values if value == value]
    return sum(values) / len(values) if values else None


def _pct_change(current: Any, prior: Any) -> float | None:
    current_number = _safe_float(current)
    prior_number = _safe_float(prior)
    if current_number is None or prior_number in (None, 0):
        return None
    return ((current_number - prior_number) / prior_number) * 100


def _row_pct_change(rows: list[dict[str, Any]], key: str, lookback: int) -> float | None:
    if len(rows) <= lookback:
        return None
    return _pct_change(rows[-1].get(key), rows[-1 - lookback].get(key))


def _percentile_rank(values: list[float], latest: float | None) -> float | None:
    if latest is None or not values:
        return None
    return (sum(1 for value in values if value <= latest) / len(values)) * 100


def _zscore(values: list[float], latest: float | None) -> float | None:
    if latest is None or len(values) < 2:
        return None
    avg = sum(values) / len(values)
    variance = sum((value - avg) ** 2 for value in values) / len(values)
    std = math.sqrt(variance)
    if std == 0:
        return None
    return (latest - avg) / std


async def fetch_optional_json(url: str, symbol: str, label: str) -> Any:
    try:
        return await fetch_json(url)
    except Exception as exc:  # noqa: BLE001
        logger.info("optional market data unavailable: symbol=%s label=%s error=%s", symbol, label, exc)
        return None


async def fetch_klines(symbol: str, interval: str, limit: int = 100) -> list[dict[str, Any]]:
    query = urllib.parse.urlencode({"symbol": symbol, "interval": interval, "limit": limit})
    raw = await fetch_json(f"{FAPI}/klines?{query}")
    return [
        {
            "time": _iso_from_ms(float(row[0])),
            "open": float(row[1]),
            "high": float(row[2]),
            "low": float(row[3]),
            "close": float(row[4]),
            "volume": float(row[5]),
        }
        for row in raw
    ]


async def fetch_order_book_snapshot(symbol: str) -> dict[str, Any]:
    query = urllib.parse.urlencode({"symbol": symbol, "limit": 10})
    order_book = await fetch_json(f"{FAPI}/depth?{query}")
    bids = [(float(price), float(qty)) for price, qty in order_book.get("bids", [])]
    asks = [(float(price), float(qty)) for price, qty in order_book.get("asks", [])]
    best_bid = bids[0][0] if bids else 0
    best_ask = asks[0][0] if asks else 0
    bid_depth = sum(qty for _, qty in bids)
    ask_depth = sum(qty for _, qty in asks)
    total_depth = bid_depth + ask_depth
    return {
        "best_bid": best_bid,
        "best_ask": best_ask,
        "spread_percent": _round(((best_ask - best_bid) / best_bid) * 100, 6) if best_bid and best_ask else 0,
        "bid_depth_top10": _round(bid_depth, 4),
        "ask_depth_top10": _round(ask_depth, 4),
        "depth_imbalance_top10": _round((bid_depth - ask_depth) / total_depth, 6) if total_depth else 0,
    }


def _ratio_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    latest = _last_row(rows)
    ratios = [_safe_float(row.get("longShortRatio")) for row in rows[-4:]]
    return {
        "long_short_ratio": _round_optional(latest.get("longShortRatio"), 4),
        "long_account_percent": _round_optional((_safe_float(latest.get("longAccount")) or 0) * 100, 2)
        if latest.get("longAccount") is not None
        else None,
        "short_account_percent": _round_optional((_safe_float(latest.get("shortAccount")) or 0) * 100, 2)
        if latest.get("shortAccount") is not None
        else None,
        "long_short_ratio_1h_avg": _round_optional(_mean([value for value in ratios if value is not None]), 4),
        "timestamp": _iso_from_ms(float(latest["timestamp"])) if latest.get("timestamp") else None,
    }


async def fetch_derivatives_context(symbol: str) -> dict[str, Any]:
    period = "15m"
    common = {"symbol": symbol, "period": period}
    oi_query = urllib.parse.urlencode({**common, "limit": 16})
    taker_query = urllib.parse.urlencode({**common, "limit": 8})
    ratio_query = urllib.parse.urlencode({**common, "limit": 8})
    funding_query = urllib.parse.urlencode({"symbol": symbol, "limit": 24})

    oi_hist, taker_flow, global_ratio, top_account_ratio, top_position_ratio, funding_hist = await asyncio.gather(
        fetch_optional_json(f"{FUTURES_DATA}/openInterestHist?{oi_query}", symbol, "open_interest_history"),
        fetch_optional_json(f"{FUTURES_DATA}/takerlongshortRatio?{taker_query}", symbol, "taker_buy_sell_volume"),
        fetch_optional_json(f"{FUTURES_DATA}/globalLongShortAccountRatio?{ratio_query}", symbol, "global_long_short_ratio"),
        fetch_optional_json(f"{FUTURES_DATA}/topLongShortAccountRatio?{ratio_query}", symbol, "top_account_ratio"),
        fetch_optional_json(f"{FUTURES_DATA}/topLongShortPositionRatio?{ratio_query}", symbol, "top_position_ratio"),
        fetch_optional_json(f"{LIVE_FAPI}/fundingRate?{funding_query}", symbol, "funding_rate_history"),
    )

    oi_rows = _as_rows(oi_hist)
    taker_rows = _as_rows(taker_flow)
    funding_rows = _as_rows(funding_hist)
    latest_oi = _last_row(oi_rows)
    latest_taker = _last_row(taker_rows)
    latest_funding = _last_row(funding_rows)
    funding_values = [
        value
        for value in (_safe_float(row.get("fundingRate")) for row in funding_rows)
        if value is not None
    ]
    latest_funding_rate = _safe_float(latest_funding.get("fundingRate"))
    buy_volume = _safe_float(latest_taker.get("buyVol"))
    sell_volume = _safe_float(latest_taker.get("sellVol"))
    taker_total = (buy_volume or 0) + (sell_volume or 0)
    recent_taker_ratios = [
        value
        for value in (_safe_float(row.get("buySellRatio")) for row in taker_rows[-4:])
        if value is not None
    ]

    return {
        "source": "binance_live_public_futures_data",
        "period": period,
        "open_interest": {
            "latest": _round_optional(latest_oi.get("sumOpenInterest"), 4),
            "latest_value_usd": _round_optional(latest_oi.get("sumOpenInterestValue"), 2),
            "change_15m_pct": _round_optional(_row_pct_change(oi_rows, "sumOpenInterest", 1), 4),
            "change_1h_pct": _round_optional(_row_pct_change(oi_rows, "sumOpenInterest", 4), 4),
            "value_change_1h_pct": _round_optional(_row_pct_change(oi_rows, "sumOpenInterestValue", 4), 4),
            "timestamp": _iso_from_ms(float(latest_oi["timestamp"])) if latest_oi.get("timestamp") else None,
        },
        "funding_history": {
            "latest_rate": _round_optional(latest_funding_rate, 8),
            "avg_rate_24_samples": _round_optional(_mean(funding_values), 8),
            "percentile_24_samples": _round_optional(_percentile_rank(funding_values, latest_funding_rate), 2),
            "zscore_24_samples": _round_optional(_zscore(funding_values, latest_funding_rate), 4),
            "min_rate_24_samples": _round_optional(min(funding_values), 8) if funding_values else None,
            "max_rate_24_samples": _round_optional(max(funding_values), 8) if funding_values else None,
            "timestamp": _iso_from_ms(float(latest_funding["fundingTime"])) if latest_funding.get("fundingTime") else None,
        },
        "taker_flow": {
            "buy_sell_ratio": _round_optional(latest_taker.get("buySellRatio"), 4),
            "buy_volume": _round_optional(buy_volume, 4),
            "sell_volume": _round_optional(sell_volume, 4),
            "buy_volume_share": _round_optional((buy_volume / taker_total) if buy_volume is not None and taker_total else None, 4),
            "buy_sell_ratio_1h_avg": _round_optional(_mean(recent_taker_ratios), 4),
            "timestamp": _iso_from_ms(float(latest_taker["timestamp"])) if latest_taker.get("timestamp") else None,
        },
        "long_short_ratios": {
            "global_accounts": _ratio_summary(_as_rows(global_ratio)),
            "top_trader_accounts": _ratio_summary(_as_rows(top_account_ratio)),
            "top_trader_positions": _ratio_summary(_as_rows(top_position_ratio)),
        },
    }


def _kline_return_pct(klines: list[dict[str, Any]], lookback: int) -> float | None:
    if len(klines) <= lookback:
        return None
    return _pct_change(klines[-1].get("close"), klines[-1 - lookback].get("close"))


def _symbol_returns(snapshot: dict[str, Any]) -> dict[str, float | None]:
    k15 = snapshot.get("klines_15m") or []
    k1h = snapshot.get("klines_1h") or []
    k4h = snapshot.get("klines_4h") or []
    return {
        "15m": _round_optional(_kline_return_pct(k15, 1), 4),
        "1h": _round_optional(_kline_return_pct(k15, 4), 4),
        "4h": _round_optional(_kline_return_pct(k1h, 4), 4),
        "24h": _round_optional(_kline_return_pct(k4h, 6), 4),
    }


def _apply_relative_strength(markets: dict[str, dict[str, Any]]) -> None:
    btc_returns = _symbol_returns(markets["BTCUSDT"]) if "BTCUSDT" in markets else {}
    sortable: list[tuple[str, float]] = []
    for symbol, snapshot in markets.items():
        returns = _symbol_returns(snapshot)
        vs_btc = {
            period: _round_optional(
                (value - btc_returns.get(period)) if value is not None and btc_returns.get(period) is not None else None,
                4,
            )
            for period, value in returns.items()
        }
        rank_value = vs_btc.get("1h") if "BTCUSDT" in markets else returns.get("1h")
        if rank_value is not None:
            sortable.append((symbol, rank_value))
        snapshot["relative_strength"] = {
            "returns_pct": returns,
            "vs_btc_pct": vs_btc,
            "rank_1h": None,
            "rank_basis": "1h_vs_btc_pct" if "BTCUSDT" in markets else "1h_return_pct",
        }
    for rank, (symbol, _) in enumerate(sorted(sortable, key=lambda item: item[1], reverse=True), start=1):
        markets[symbol]["relative_strength"]["rank_1h"] = rank


async def build_symbol_snapshot(symbol: str) -> dict[str, Any]:
    ticker_task = fetch_json(f"{FAPI}/ticker/24hr?{urllib.parse.urlencode({'symbol': symbol})}")
    premium_task = fetch_json(f"{FAPI}/premiumIndex?{urllib.parse.urlencode({'symbol': symbol})}")
    oi_task = fetch_json(f"{FAPI}/openInterest?{urllib.parse.urlencode({'symbol': symbol})}")
    k15, k1h, k4h, ticker, premium, oi, order_book, derivatives_context = await asyncio.gather(
        fetch_klines(symbol, "15m", 100),
        fetch_klines(symbol, "1h", 100),
        fetch_klines(symbol, "4h", 100),
        ticker_task,
        premium_task,
        oi_task,
        fetch_order_book_snapshot(symbol),
        fetch_derivatives_context(symbol),
        return_exceptions=True,
    )
    for result in [k15, k1h, k4h, ticker, premium, order_book]:
        if isinstance(result, Exception):
            raise result
    if isinstance(oi, Exception):
        oi = None
    if isinstance(derivatives_context, Exception):
        derivatives_context = {}

    funding_rate = float(premium["lastFundingRate"])
    open_interest = float(oi["openInterest"]) if oi else None
    next_funding = _iso_from_ms(float(premium["nextFundingTime"]))
    trim = lambda rows: rows[-20:]

    return {
        "price": float(ticker["lastPrice"]),
        "price_change_24h_percent": float(ticker["priceChangePercent"]),
        "volume_24h": float(ticker["volume"]),
        "quote_volume_24h": float(ticker["quoteVolume"]),
        "funding_rate": funding_rate,
        "funding_rate_interval_hours": 8,
        "next_funding_time": next_funding,
        "mark_price": float(premium["markPrice"]),
        "open_interest": open_interest,
        "derivatives": {
            "open_interest_size": open_interest,
            "funding_rate": funding_rate,
            "funding_rate_interval_hours": 8,
            "next_funding_time": next_funding,
            "source": "binance_public_market",
        },
        "derivatives_context": derivatives_context,
        "order_book": order_book,
        "klines_order": "oldest_to_newest",
        "data_order_warning": "All kline arrays are oldest_to_newest. The last row is the newest candle.",
        "klines_15m": trim(k15),
        "klines_1h": trim(k1h),
        "klines_4h": trim(k4h),
        "technical_indicators": {
            "15m": compute_indicators(k15),
            "1h": compute_indicators(k1h),
            "4h": compute_indicators(k4h),
        },
    }


async def build_symbol_snapshot_with_retries(symbol: str) -> dict[str, Any]:
    last_error: Exception | None = None
    for attempt in range(1, MARKET_SNAPSHOT_ATTEMPTS + 1):
        try:
            if attempt > 1:
                logger.info("retry build_symbol_snapshot for %s: attempt=%s/%s", symbol, attempt, MARKET_SNAPSHOT_ATTEMPTS)
            return await build_symbol_snapshot(symbol)
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            logger.warning(
                "build_symbol_snapshot failed for %s: attempt=%s/%s error=%s",
                symbol,
                attempt,
                MARKET_SNAPSHOT_ATTEMPTS,
                exc,
            )
            if attempt < MARKET_SNAPSHOT_ATTEMPTS:
                await asyncio.sleep(MARKET_SNAPSHOT_RETRY_DELAY_SECONDS * attempt)
    assert last_error is not None
    raise last_error


async def build_macro_context() -> dict[str, Any]:
    fear_greed, global_market = await asyncio.gather(
        fetch_json("https://api.alternative.me/fng/?limit=1"),
        fetch_json("https://api.coingecko.com/api/v3/global"),
        return_exceptions=True,
    )
    fg_payload = None
    if not isinstance(fear_greed, Exception):
        item = (fear_greed.get("data") or [{}])[0]
        fg_payload = {
            "value": int(item.get("value", 0)),
            "classification": item.get("value_classification"),
            "timestamp": item.get("timestamp"),
        }
    gm_payload = None
    if not isinstance(global_market, Exception):
        data = global_market.get("data") or {}
        gm_payload = {
            "btc_dominance_percent": (data.get("market_cap_percentage") or {}).get("btc"),
            "eth_dominance_percent": (data.get("market_cap_percentage") or {}).get("eth"),
            "total_market_cap_usd": (data.get("total_market_cap") or {}).get("usd"),
            "total_volume_usd": (data.get("total_volume") or {}).get("usd"),
        }
    return {"fear_greed_index": fg_payload, "global_market": gm_payload}


async def build_market_snapshot(symbols: list[str] | tuple[str, ...]) -> dict[str, Any]:
    markets: dict[str, Any] = {}
    failed_symbols: list[dict[str, str]] = []
    concurrency = 3
    for index in range(0, len(symbols), concurrency):
        batch = list(symbols[index : index + concurrency])
        results = await asyncio.gather(
            *(build_symbol_snapshot_with_retries(symbol) for symbol in batch),
            return_exceptions=True,
        )
        for symbol, result in zip(batch, results):
            if isinstance(result, Exception):
                logger.error(
                    "build_symbol_snapshot exhausted retries for %s after %s attempts: %s",
                    symbol,
                    MARKET_SNAPSHOT_ATTEMPTS,
                    result,
                )
                failed_symbols.append({"symbol": symbol, "error": str(result)})
                continue
            markets[symbol] = result
    if failed_symbols:
        logger.warning(
            "market snapshot partial: fetched=%s failed=%s failed_symbols=%s",
            len(markets),
            len(failed_symbols),
            ",".join(row["symbol"] for row in failed_symbols),
        )
    _apply_relative_strength(markets)
    return {
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "symbols": list(markets.keys()),
        "markets": markets,
        "failed_symbols": failed_symbols,
        "requested_symbols": list(symbols),
        "fetch_attempts": MARKET_SNAPSHOT_ATTEMPTS,
        "macro_context": await build_macro_context(),
    }


def _to_unified(symbol: str) -> str:
    if symbol.endswith("USDT"):
        return f"{symbol[:-4]}/USDT:USDT"
    return symbol


def _get_exchange() -> Any:
    global _exchange
    if _exchange is not None:
        return _exchange
    try:
        import ccxt  # type: ignore
    except ImportError as exc:
        raise RuntimeError("Python package 'ccxt' is required for private Binance account and order APIs.") from exc
    exchange = ccxt.binanceusdm(
        {
            "apiKey": config.binance.api_key,
            "secret": config.binance.api_secret,
            "enableRateLimit": True,
            "timeout": 60_000,
            "options": {
                "defaultType": "future",
                "adjustForTimeDifference": True,
                "disableFuturesSandboxWarning": True,
                "fetchCurrencies": False,
            },
        }
    )
    exchange.session.trust_env = True
    if config.binance.testnet:
        exchange.set_sandbox_mode(True)
    _exchange = exchange
    return exchange


def _uses_hedge_mode() -> bool:
    global _position_side_dual
    if _position_side_dual is not None:
        return _position_side_dual
    exchange = _get_exchange()
    try:
        exchange.load_time_difference()
        payload = exchange.fapiPrivateGetPositionSideDual()
        value = payload.get("dualSidePosition")
        _position_side_dual = value is True or str(value).lower() == "true"
    except Exception:  # noqa: BLE001 - order placement should still surface the original exchange error
        logger.exception("failed to detect Binance position mode; assuming one-way mode")
        _position_side_dual = False
    return _position_side_dual


async def fetch_account_snapshot() -> dict[str, Any]:
    def _fetch() -> dict[str, Any]:
        exchange = _get_exchange()
        balance = exchange.fetch_balance({"type": "future"})
        usdt = float((balance.get("total") or {}).get("USDT") or (balance.get("USDT") or {}).get("total") or 0)
        free = float((balance.get("free") or {}).get("USDT") or (balance.get("USDT") or {}).get("free") or 0)
        positions_raw = exchange.fetch_positions()
        positions = []
        for position in positions_raw:
            contracts = float(position.get("contracts") or (position.get("info") or {}).get("positionAmt") or 0)
            if abs(contracts) <= 0:
                continue
            side = "LONG" if contracts >= 0 else "SHORT"
            info = position.get("info") or {}
            symbol = str(position.get("symbol", "")).replace("/", "").replace(":USDT", "")
            positions.append(
                {
                    "symbol": symbol,
                    "position_amt": contracts,
                    "side": side,
                    "hold_side": "long" if side == "LONG" else "short",
                    "quantity": abs(contracts),
                    "available_quantity": abs(contracts),
                    "entry_price": float(position.get("entryPrice") or info.get("entryPrice") or 0),
                    "mark_price": float(position.get("markPrice") or info.get("markPrice") or 0),
                    "leverage": float(position.get("leverage") or info.get("leverage") or 1),
                    "unrealized_profit": float(position.get("unrealizedPnl") or info.get("unRealizedProfit") or 0),
                    "margin_mode": position.get("marginMode") or info.get("marginType") or "cross",
                }
            )
        return {
            "balance": {"USDT": _round(usdt, 6), "availableBalance": _round(free, 6)},
            "positions": positions,
            "open_positions_count": len(positions),
        }

    return await asyncio.to_thread(_fetch)


async def set_leverage(symbol: str, leverage: int) -> Any:
    return await asyncio.to_thread(lambda: _get_exchange().set_leverage(leverage, _to_unified(symbol)))


async def place_market_order(
    symbol: str,
    side: str,
    quantity: float,
    reduce_only: bool = False,
    position_side: str | None = None,
) -> Any:
    def _place() -> Any:
        hedge_mode = _uses_hedge_mode()
        params = {}
        if reduce_only and not hedge_mode:
            params["reduceOnly"] = True
        if position_side and hedge_mode:
            params["positionSide"] = position_side
        return _get_exchange().create_order(_to_unified(symbol), "market", side, quantity, None, params)

    return await asyncio.to_thread(_place)


async def place_stop_order(
    symbol: str,
    side: str,
    quantity: float,
    stop_price: float,
    order_type: str,
    position_side: str | None = None,
    reduce_only: bool = True,
) -> Any:
    def _place() -> Any:
        hedge_mode = _uses_hedge_mode()
        params = {"stopPrice": stop_price, "workingType": "MARK_PRICE"}
        if reduce_only and not hedge_mode:
            params["reduceOnly"] = True
        if position_side and hedge_mode:
            params["positionSide"] = position_side
        return _get_exchange().create_order(_to_unified(symbol), order_type, side, quantity, None, params)

    return await asyncio.to_thread(_place)
