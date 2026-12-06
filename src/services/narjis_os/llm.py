"""Model calls for the team: provider fallback chain + bounded retry.

``ModelProvider.complete_with_fallback("gemini", ...)`` already walks every
configured provider (Groq, Gemini, Moonshot, OpenRouter, OpenAI...). On top of
that each call is retried once after a short pause, and it never raises: the
caller gets ``None`` and uses its deterministic path, so no step of the
company stops because one model or API is down.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any, Optional

STEP_TIMEOUT_SECONDS = 40.0
RETRIES = 1
BACKOFF_SECONDS = 1.5


def ready(provider: Any) -> bool:
    try:
        from src.services import ceo_advisor

        return provider is not None and ceo_advisor._has_cloud_model(provider)
    except Exception:  # noqa: BLE001
        return False


async def ask(provider: Any, system: str, prompt: str, *, max_tokens: int = 700) -> tuple[Optional[str], dict]:
    """Return (text or None, meta). ``meta`` has attempts, model and error code."""
    meta: dict = {"attempts": 0, "model": None, "error": None, "latency_ms": 0}
    if not ready(provider):
        meta["error"] = "no_model"
        return None, meta
    from src.core.model_provider import ModelRequest

    t0 = time.perf_counter()
    for attempt in range(RETRIES + 1):
        meta["attempts"] = attempt + 1
        try:
            response = await asyncio.wait_for(
                provider.complete_with_fallback(
                    "gemini", ModelRequest(prompt=prompt, system_prompt=system, max_tokens=max_tokens)),
                timeout=STEP_TIMEOUT_SECONDS,
            )
            text = (getattr(response, "content", "") or "").strip()
            meta["model"] = str(getattr(response, "model", "") or "") or None
            meta["latency_ms"] = int((time.perf_counter() - t0) * 1000)
            if text:
                meta["error"] = None
                return text, meta
            meta["error"] = "empty"
        except asyncio.TimeoutError:
            meta["error"] = "timeout"
        except Exception as exc:  # noqa: BLE001 - never leak provider details
            meta["error"] = type(exc).__name__
        if attempt < RETRIES:
            await asyncio.sleep(BACKOFF_SECONDS)
    meta["latency_ms"] = int((time.perf_counter() - t0) * 1000)
    return None, meta


def parse_json(text: Optional[str]) -> Optional[dict]:
    if not text:
        return None
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except (ValueError, TypeError):
        return None
    return data if isinstance(data, dict) else None
