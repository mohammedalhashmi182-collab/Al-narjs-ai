"""Request converter: everyday (often colloquial) wording -> a professional brief.

People write the way they talk ("ابي الفريق يجهز عروض للمتاجر بسرعة"). One
short model call rewrites that into a structured brief (goal, context, task,
constraints, output) that the agents then work from. When something that
blocks good work is missing, it returns up to three questions, asked together.

Rules:
- Hidden: callers use the brief internally and never show it.
- Faithful: it may restructure and clarify, never add facts, prices, numbers,
  names or promises that are not in the input or the given context.
- Cheap: one call, small token budget, an in-process cache, and a plain
  pass-through when no cloud model is configured or the call fails.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from collections import OrderedDict
from typing import Any, Optional

from src.core.model_provider import ModelRequest

TIMEOUT_SECONDS = 12
MAX_TOKENS = 600
MAX_INPUT = 4000
MAX_BRIEF = 2400
MAX_QUESTIONS = 3
_CACHE_SIZE = 256
_cache: "OrderedDict[str, dict]" = OrderedDict()

AUDIENCES = {
    "owner": (
        "The owner of Al-Narjis AI is commanding his own team of AI agents.",
        "مالك النرجس يوجّه فريق وكلائه.",
    ),
    "visitor": (
        "A prospective client describes their business problem to Al-Narjis AI.",
        "عميل محتمل يصف مشكلة نشاطه التجاري للنرجس.",
    ),
    "client": (
        "A subscribed client asks one of their Al-Narjis AI agents for work.",
        "عميل مشترك يطلب عملًا من أحد وكلائه في النرجس.",
    ),
}

SYSTEM = (
    "You convert a request written in everyday language (often Gulf/Saudi colloquial Arabic) "
    "into a precise, professional brief for AI agents. "
    "Keep the meaning exactly. Never add facts, numbers, prices, names, deadlines or promises "
    "that are not in the request or the context. Keep proper nouns as written. "
    "Write the brief in the language given by LANG, as short labelled lines: "
    "Goal / Context / Task / Constraints / Output (Arabic labels: الهدف / السياق / المطلوب / القيود / شكل المخرج). "
    "Leave out a line you have nothing for. "
    "Add questions only when an answer is truly needed to do good work and cannot be assumed sensibly; "
    "at most 3, short, asked together, in the same language. "
    "Reply with JSON only: {\"brief\": \"...\", \"questions\": [\"...\"]}."
)


def _key(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()


def _cache_get(key: str) -> Optional[dict]:
    hit = _cache.get(key)
    if hit is not None:
        _cache.move_to_end(key)
    return hit


def _cache_put(key: str, value: dict) -> None:
    _cache[key] = value
    _cache.move_to_end(key)
    while len(_cache) > _CACHE_SIZE:
        _cache.popitem(last=False)


def _passthrough(text: str) -> dict:
    return {"prompt": text, "brief": "", "questions": [], "refined": False}


def model_ready(provider: Any) -> bool:
    if provider is None:
        return False
    try:
        from src.services import ceo_advisor

        return bool(ceo_advisor._has_cloud_model(provider))
    except Exception:  # noqa: BLE001
        return False


def parse(raw: str) -> tuple[str, list[str]]:
    match = re.search(r"\{.*\}", raw or "", re.S)
    if not match:
        return "", []
    try:
        data = json.loads(match.group(0))
    except (ValueError, TypeError):
        return "", []
    if not isinstance(data, dict):
        return "", []
    brief = data.get("brief")
    brief = brief.strip() if isinstance(brief, str) else ""
    qs_raw = data.get("questions") if isinstance(data.get("questions"), list) else []
    questions = [q.strip()[:200] for q in qs_raw if isinstance(q, str) and q.strip()][:MAX_QUESTIONS]
    return brief[:MAX_BRIEF], questions


def compose(original: str, brief: str) -> str:
    """The text agents receive: the person's own words stay first, the brief follows."""
    if not brief:
        return original
    return f"{original}\n\n— صياغة احترافية للطلب / Structured brief —\n{brief}"


async def refine(
    text: str,
    *,
    provider: Any,
    audience: str = "owner",
    lang: str = "ar",
    context: str = "",
    allow_questions: bool = True,
) -> dict:
    """Return {"prompt": words + brief, "brief": brief alone, "questions": [...], "refined": bool}."""
    original = (text or "").strip()[:MAX_INPUT]
    if len(original) < 4 or not model_ready(provider):
        return _passthrough(original)
    lang = "en" if lang == "en" else "ar"
    who = AUDIENCES.get(audience, AUDIENCES["owner"])[1 if lang == "ar" else 0]
    key = _key(original, audience, lang, context[:1500], "q" if allow_questions else "-")
    cached = _cache_get(key)
    if cached is not None:
        return dict(cached)
    prompt = (
        f"LANG: {lang}\nWHO: {who}\n"
        + (f"CONTEXT:\n{context[:1500]}\n" if context else "")
        + f"REQUEST:\n{original}\n"
        + ("" if allow_questions else "Do not ask questions; return an empty list.\n")
    )
    try:
        response = await asyncio.wait_for(
            provider.complete_with_fallback(
                "gemini", ModelRequest(prompt=prompt, system_prompt=SYSTEM, max_tokens=MAX_TOKENS)
            ),
            timeout=TIMEOUT_SECONDS,
        )
    except Exception:  # noqa: BLE001 - the request still runs, just unrefined
        return _passthrough(original)
    brief, questions = parse(getattr(response, "content", "") or "")
    if len(brief) < 20:
        return _passthrough(original)
    result = {
        "prompt": compose(original, brief),
        "brief": brief,
        "questions": questions if allow_questions else [],
        "refined": True,
    }
    _cache_put(key, result)
    return dict(result)
