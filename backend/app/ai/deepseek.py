from __future__ import annotations

import json
import logging
import time
from typing import Any

from .prompt import SYSTEM_PROMPT
from ..config import config


logger = logging.getLogger(__name__)
PRICING_CNY_PER_MILLION = {
    "deepseek-v4-flash": {"input_cache_hit": 0.02, "input_cache_miss": 1.0, "output": 2.0},
    "deepseek-chat": {"input_cache_hit": 0.02, "input_cache_miss": 1.0, "output": 2.0},
    "deepseek-reasoner": {"input_cache_hit": 0.02, "input_cache_miss": 1.0, "output": 2.0},
    "deepseek-v4-pro": {"input_cache_hit": 0.025, "input_cache_miss": 3.0, "output": 6.0},
}
PRICING_MODEL_ALIASES = {
    "deepseek-chat": "deepseek-v4-flash",
    "deepseek-reasoner": "deepseek-v4-flash",
}


def parse_ai_response(raw: str) -> dict[str, Any]:
    text = raw.strip()
    if text.startswith("```"):
        text = text.removeprefix("```json").removeprefix("```").strip()
        if text.endswith("```"):
            text = text[:-3].strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        logger.error("AI returned non-JSON content: %s", text[:500])
        raise ValueError("AI returned non-JSON content") from exc
    if not isinstance(parsed.get("decisions"), list):
        raise ValueError("AI response is missing a decisions array")
    return parsed


def _usage_to_dict(usage: Any) -> dict[str, Any]:
    if usage is None:
        return {}
    if hasattr(usage, "model_dump"):
        return usage.model_dump(mode="json")
    if isinstance(usage, dict):
        return usage
    return {
        "prompt_tokens": getattr(usage, "prompt_tokens", None),
        "completion_tokens": getattr(usage, "completion_tokens", None),
        "total_tokens": getattr(usage, "total_tokens", None),
        "prompt_cache_hit_tokens": getattr(usage, "prompt_cache_hit_tokens", None),
        "prompt_cache_miss_tokens": getattr(usage, "prompt_cache_miss_tokens", None),
    }


def estimate_deepseek_cost_cny(model: str, usage: dict[str, Any]) -> dict[str, Any]:
    pricing = PRICING_CNY_PER_MILLION.get(model, PRICING_CNY_PER_MILLION["deepseek-v4-flash"])
    prompt_tokens = int(usage.get("prompt_tokens") or 0)
    completion_tokens = int(usage.get("completion_tokens") or 0)
    prompt_details = usage.get("prompt_tokens_details") or {}
    cache_hit_tokens = int(
        usage.get("prompt_cache_hit_tokens")
        or prompt_details.get("cached_tokens")
        or 0
    )
    cache_miss_tokens = int(usage.get("prompt_cache_miss_tokens") or max(prompt_tokens - cache_hit_tokens, 0))
    input_cost = (
        cache_hit_tokens * pricing["input_cache_hit"]
        + cache_miss_tokens * pricing["input_cache_miss"]
    ) / 1_000_000
    output_cost = completion_tokens * pricing["output"] / 1_000_000
    return {
        "model": model,
        "pricing_model": PRICING_MODEL_ALIASES.get(model, model),
        "currency": "CNY",
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": int(usage.get("total_tokens") or prompt_tokens + completion_tokens),
        "prompt_cache_hit_tokens": cache_hit_tokens,
        "prompt_cache_miss_tokens": cache_miss_tokens,
        "input_cny": round(input_cost, 8),
        "output_cny": round(output_cost, 8),
        "estimated_cny": round(input_cost + output_cost, 8),
        "unit_prices_per_million_tokens": pricing,
    }


async def call_deepseek(user_prompt: str) -> dict[str, Any]:
    if not config.deepseek.api_key:
        raise RuntimeError("DEEPSEEK_API_KEY is not configured")
    try:
        from openai import AsyncOpenAI
    except ImportError as exc:
        raise RuntimeError("Python package 'openai' is required to call DeepSeek.") from exc

    client = AsyncOpenAI(api_key=config.deepseek.api_key, base_url=config.deepseek.base_url)
    started = time.perf_counter()
    response = await client.chat.completions.create(
        model=config.deepseek.model,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        response_format={"type": "json_object"},
        temperature=0.3,
        max_tokens=8000,
    )
    elapsed_ms = (time.perf_counter() - started) * 1000
    usage = _usage_to_dict(response.usage)
    cost = estimate_deepseek_cost_cny(config.deepseek.model, usage)
    logger.info(
        "DeepSeek response received in %.0fms, finish_reason=%s tokens=%s cost_cny=%.6f",
        elapsed_ms,
        response.choices[0].finish_reason if response.choices else None,
        cost["total_tokens"],
        cost["estimated_cny"],
    )
    parsed = parse_ai_response(response.choices[0].message.content or "")
    parsed["_api"] = {
        "usage": usage,
        "cost_cny": cost,
        "elapsed_ms": round(elapsed_ms),
    }
    return parsed
