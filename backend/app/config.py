from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT_DIR / "data"


def _load_dotenv() -> None:
    env_path = ROOT_DIR / ".env"
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


_load_dotenv()


def env_str(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def env_num(name: str, default: float) -> float:
    value = os.environ.get(name)
    if value in (None, ""):
        return default
    try:
        return float(value)
    except ValueError as exc:
        raise ValueError(f"env {name} is not a number: {value}") from exc


def env_bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value in (None, ""):
        return default
    return value.lower() in {"1", "true", "yes", "y", "on"}


def env_symbols() -> list[str]:
    raw = env_str(
        "SYMBOLS",
        "BTCUSDT,ETHUSDT,SOLUSDT,BNBUSDT,XRPUSDT,DOGEUSDT,AVAXUSDT,LINKUSDT,ARBUSDT,SUIUSDT",
    )
    return [symbol.strip().upper() for symbol in raw.split(",") if symbol.strip()]


@dataclass(frozen=True)
class DeepSeekConfig:
    api_key: str = env_str("DEEPSEEK_API_KEY")
    base_url: str = env_str("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    model: str = env_str("DEEPSEEK_MODEL", "deepseek-chat")


@dataclass(frozen=True)
class BinanceConfig:
    api_key: str = env_str("BINANCE_API_KEY")
    api_secret: str = env_str("BINANCE_API_SECRET")
    testnet: bool = env_bool("BINANCE_TESTNET", True)


@dataclass(frozen=True)
class AppConfig:
    deepseek: DeepSeekConfig = DeepSeekConfig()
    binance: BinanceConfig = BinanceConfig()
    loop_interval_seconds: int = int(env_num("LOOP_INTERVAL_SECONDS", 600))
    dry_run: bool = env_bool("DRY_RUN", True)
    max_open_positions: int = int(env_num("MAX_OPEN_POSITIONS", 10))
    max_single_margin_percent: float = env_num("MAX_SINGLE_MARGIN_PERCENT", 12)
    max_total_margin_percent: float = env_num("MAX_TOTAL_MARGIN_PERCENT", 45)
    leverage_min: int = int(env_num("LEVERAGE_MIN", 5))
    leverage_max: int = int(env_num("LEVERAGE_MAX", 20))
    target_equity_usdt: float = env_num("TARGET_EQUITY_USDT", 10_000)
    symbols: tuple[str, ...] = tuple(env_symbols())
    web_port: int = int(env_num("WEB_PORT", 8787))


config = AppConfig()
DATA_DIR.mkdir(parents=True, exist_ok=True)
