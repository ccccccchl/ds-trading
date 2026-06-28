from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import DATA_DIR


FILES = {
    "decisions": DATA_DIR / "decisions.jsonl",
    "rounds": DATA_DIR / "rounds.jsonl",
    "equity": DATA_DIR / "equity.jsonl",
    "state": DATA_DIR / "state.json",
}


@dataclass
class RuntimeState:
    started_at: str
    initial_capital: float
    peak_equity: float
    consecutive_equity_drop_rounds: int
    loss_cooldown_until: str | None


def iso_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _append_line(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n")


def _read_lines(path: Path, limit: int | None = None) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    lines = [line for line in path.read_text(encoding="utf-8", errors="ignore").splitlines() if line.strip()]
    if limit:
        lines = lines[-limit:]
    rows: list[dict[str, Any]] = []
    for line in lines:
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def load_or_init_state(initial_capital: float) -> RuntimeState:
    path = FILES["state"]
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return RuntimeState(**data)
        except (json.JSONDecodeError, TypeError):
            pass
    state = RuntimeState(
        started_at=iso_now(),
        initial_capital=initial_capital,
        peak_equity=initial_capital,
        consecutive_equity_drop_rounds=0,
        loss_cooldown_until=None,
    )
    save_state(state)
    return state


def save_state(state: RuntimeState) -> None:
    FILES["state"].write_text(json.dumps(asdict(state), ensure_ascii=False, indent=2), encoding="utf-8")


def append_round(round_row: dict[str, Any]) -> None:
    _append_line(FILES["rounds"], round_row)
    ai_response = round_row.get("ai_response") or {}
    execution = round_row.get("execution") or []
    for decision in ai_response.get("decisions") or []:
        status = next(
            (row.get("status") for row in execution if row.get("symbol") == decision.get("symbol")),
            "unknown",
        )
        _append_line(
            FILES["decisions"],
            {
                "run_id": round_row.get("run_id"),
                "timestamp": round_row.get("timestamp"),
                **decision,
                "execution_status": status,
            },
        )


def append_equity(point: dict[str, Any]) -> None:
    _append_line(FILES["equity"], point)


def read_recent_rounds(limit: int = 20) -> list[dict[str, Any]]:
    return _read_lines(FILES["rounds"], limit)


def read_recent_decisions(limit: int = 50) -> list[dict[str, Any]]:
    return _read_lines(FILES["decisions"], limit)


def read_equity(limit: int = 1000) -> list[dict[str, Any]]:
    return _read_lines(FILES["equity"], limit)

