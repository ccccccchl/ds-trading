from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


DEFAULT_PORT = int(os.environ.get("WEB_PORT", "8787") or 8787)


def _fetch_json(url: str, timeout: float) -> dict[str, Any]:
    request = Request(url, headers={"Accept": "application/json"})
    with urlopen(request, timeout=timeout) as response:  # noqa: S310 - local/admin CLI URL
        body = response.read().decode("utf-8", errors="replace")
    return json.loads(body)


def _get_path(data: dict[str, Any], path: str, default: Any = None) -> Any:
    value: Any = data
    for key in path.split("."):
        if not isinstance(value, dict) or key not in value:
            return default
        value = value[key]
    return value


def _latest(items: Any) -> dict[str, Any]:
    if isinstance(items, list) and items:
        item = items[-1]
        if isinstance(item, dict):
            return item
    return {}


def _fmt(value: Any) -> str:
    if value in (None, ""):
        return "-"
    return str(value)


def _age(value: Any) -> str:
    if not isinstance(value, str) or not value:
        return "-"
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return "-"
    seconds = int((datetime.now(timezone.utc) - parsed).total_seconds())
    if seconds < 0:
        return "in the future"
    if seconds < 60:
        return f"{seconds}s ago"
    if seconds < 3600:
        return f"{seconds // 60}m ago"
    if seconds < 86400:
        return f"{seconds // 3600}h ago"
    return f"{seconds // 86400}d ago"


def _execution_summary(rows: Any) -> str:
    if not isinstance(rows, list) or not rows:
        return "-"
    counts: dict[str, int] = {}
    for row in rows:
        if isinstance(row, dict):
            status = str(row.get("status") or "unknown")
            counts[status] = counts.get(status, 0) + 1
    return ", ".join(f"{key}={value}" for key, value in sorted(counts.items())) or "-"


def _decision_summary(rows: Any) -> str:
    if not isinstance(rows, list) or not rows:
        return "-"
    counts: dict[str, int] = {}
    for row in rows[-50:]:
        if isinstance(row, dict):
            action = str(row.get("action") or "unknown")
            counts[action] = counts.get(action, 0) + 1
    return ", ".join(f"{key}={value}" for key, value in sorted(counts.items())) or "-"


def _normalize(payload: dict[str, Any], base_url: str) -> dict[str, Any]:
    loop = payload.get("loop") or {}
    config = payload.get("config") or {}
    latest_round = _latest(payload.get("rounds"))
    latest_execution = latest_round.get("execution") or payload.get("latest_execution") or []
    latest_decisions = _latest(payload.get("decisions"))

    api_up = True
    loop_enabled = bool(loop.get("enabled"))
    loop_running = bool(loop.get("running"))
    if loop_running:
        overall = "RUNNING"
        loop_state = "running now"
    elif loop_enabled:
        overall = "RUNNING"
        loop_state = "enabled, waiting"
    else:
        overall = "API_ONLY"
        loop_state = "disabled"

    return {
        "overall": overall,
        "api": "up" if api_up else "down",
        "api_url": base_url,
        "loop_state": loop_state,
        "loop": loop,
        "config": config,
        "latest_round": latest_round,
        "latest_decision": latest_decisions,
        "latest_execution": latest_execution,
        "execution_summary": _execution_summary(latest_execution),
        "recent_decision_summary": _decision_summary(payload.get("decisions")),
    }


def _print_text(status: dict[str, Any]) -> None:
    loop = status["loop"]
    config = status["config"]
    latest_round = status["latest_round"]
    latest_decision = status["latest_decision"]

    print(f"Overall: {status['overall']}")
    print(f"API:     {status['api']} ({status['api_url']})")
    print(f"Loop:    {status['loop_state']}")
    print(f"Config:  dry_run={_fmt(config.get('dryRun'))} testnet={_fmt(config.get('testnet'))} interval={_fmt(config.get('loopIntervalSeconds'))}s")
    print()
    print(f"Last started:  {_fmt(loop.get('lastStartedAt'))} ({_age(loop.get('lastStartedAt'))})")
    print(f"Last finished: {_fmt(loop.get('lastFinishedAt'))} ({_age(loop.get('lastFinishedAt'))})")
    print(f"Next run:      {_fmt(loop.get('nextRunAt'))}")
    print(f"Last error:    {_fmt(loop.get('lastError'))}")
    print()
    print(f"Latest round:  {_fmt(latest_round.get('run_id'))}")
    print(f"Round time:    {_fmt(latest_round.get('timestamp'))} ({_age(latest_round.get('timestamp'))})")
    print(f"AI elapsed:    {_fmt(latest_round.get('ai_elapsed_ms'))} ms")
    print(f"Execution:     {status['execution_summary']}")
    print(f"Recent actions:{status['recent_decision_summary']}")
    if latest_decision:
        print(f"Latest decision: {_fmt(latest_decision.get('symbol'))} {_fmt(latest_decision.get('action'))} status={_fmt(latest_decision.get('execution_status'))}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Check whether the AI trading task is running.")
    parser.add_argument("--url", default=None, help="Base URL, for example http://127.0.0.1:8787.")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="Local API port when --url is not provided.")
    parser.add_argument("--timeout", type=float, default=3.0, help="HTTP timeout in seconds.")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    args = parser.parse_args()

    base_url = (args.url or f"http://127.0.0.1:{args.port}").rstrip("/")
    errors: list[str] = []
    payload: dict[str, Any] | None = None
    for path in ("/api/health", "/api/state"):
        try:
            payload = _fetch_json(f"{base_url}{path}", args.timeout)
            break
        except HTTPError as exc:
            errors.append(f"{path}: HTTP {exc.code}")
        except (TimeoutError, URLError, OSError, json.JSONDecodeError) as exc:
            errors.append(f"{path}: {exc}")

    if payload is None:
        down = {"overall": "DOWN", "api": "down", "api_url": base_url, "errors": errors}
        if args.json:
            print(json.dumps(down, ensure_ascii=False, indent=2))
        else:
            print(f"Overall: DOWN")
            print(f"API:     down ({base_url})")
            print("Reason:  API is not reachable")
            for error in errors:
                print(f"         {error}")
        return 2

    status = _normalize(payload, base_url)
    if args.json:
        print(json.dumps(status, ensure_ascii=False, indent=2))
    else:
        _print_text(status)
    return 0 if status["overall"] == "RUNNING" else 1


if __name__ == "__main__":
    raise SystemExit(main())
