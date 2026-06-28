from __future__ import annotations

from typing import Any


def _round(value: float | None, digits: int) -> float | None:
    if value is None:
        return None
    try:
        if value != value:
            return None
        return round(value, digits)
    except TypeError:
        return None


def _ema(values: list[float], period: int) -> list[float]:
    if len(values) < period:
        return []
    multiplier = 2 / (period + 1)
    ema_values = [sum(values[:period]) / period]
    for value in values[period:]:
        ema_values.append((value - ema_values[-1]) * multiplier + ema_values[-1])
    return ema_values


def _rsi(values: list[float], period: int = 14) -> list[float]:
    if len(values) <= period:
        return []
    gains: list[float] = []
    losses: list[float] = []
    for index in range(1, period + 1):
        change = values[index] - values[index - 1]
        gains.append(max(change, 0))
        losses.append(abs(min(change, 0)))
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    out: list[float] = []
    for index in range(period + 1, len(values)):
        change = values[index] - values[index - 1]
        avg_gain = ((avg_gain * (period - 1)) + max(change, 0)) / period
        avg_loss = ((avg_loss * (period - 1)) + abs(min(change, 0))) / period
        rs = avg_gain / avg_loss if avg_loss else 100
        out.append(100 - (100 / (1 + rs)))
    return out


def _macd(values: list[float]) -> list[dict[str, float]]:
    ema12 = _ema(values, 12)
    ema26 = _ema(values, 26)
    if not ema12 or not ema26:
        return []
    offset = len(ema12) - len(ema26)
    macd_line = [fast - slow for fast, slow in zip(ema12[offset:], ema26)]
    signal = _ema(macd_line, 9)
    if not signal:
        return []
    signal_offset = len(macd_line) - len(signal)
    return [
        {"macd": macd, "signal": sig, "histogram": macd - sig}
        for macd, sig in zip(macd_line[signal_offset:], signal)
    ]


def _atr(highs: list[float], lows: list[float], closes: list[float], period: int = 14) -> list[float]:
    if len(closes) <= period:
        return []
    true_ranges = []
    for index in range(1, len(closes)):
        true_ranges.append(
            max(
                highs[index] - lows[index],
                abs(highs[index] - closes[index - 1]),
                abs(lows[index] - closes[index - 1]),
            )
        )
    if len(true_ranges) < period:
        return []
    atr_values = [sum(true_ranges[:period]) / period]
    for value in true_ranges[period:]:
        atr_values.append(((atr_values[-1] * (period - 1)) + value) / period)
    return atr_values


def compute_indicators(klines: list[dict[str, Any]]) -> dict[str, Any]:
    if len(klines) < 30:
        return {
            "ema20": None,
            "ema50": None,
            "rsi14": None,
            "macd": {"macd": None, "signal": None, "histogram": None},
            "atr14": None,
            "close_change_percent": None,
            "volume_recent_vs_prior": None,
        }

    closes = [float(k["close"]) for k in klines]
    highs = [float(k["high"]) for k in klines]
    lows = [float(k["low"]) for k in klines]
    volumes = [float(k["volume"]) for k in klines]

    macd_last = (_macd(closes) or [{}])[-1]
    close_change = ((closes[-1] - closes[-2]) / closes[-2]) * 100 if closes[-2] else None
    recent = volumes[-5:]
    prior = volumes[-20:-5]
    prior_avg = sum(prior) / max(1, len(prior))
    recent_avg = sum(recent) / max(1, len(recent))

    return {
        "ema20": _round((_ema(closes, 20) or [None])[-1], 8),
        "ema50": _round((_ema(closes, 50) or [None])[-1], 8),
        "rsi14": _round((_rsi(closes, 14) or [None])[-1], 4),
        "macd": {
            "macd": _round(macd_last.get("macd"), 6),
            "signal": _round(macd_last.get("signal"), 6),
            "histogram": _round(macd_last.get("histogram"), 6),
        },
        "atr14": _round((_atr(highs, lows, closes) or [None])[-1], 4),
        "close_change_percent": _round(close_change, 4),
        "volume_recent_vs_prior": _round(recent_avg / prior_avg if prior_avg else None, 4),
    }

