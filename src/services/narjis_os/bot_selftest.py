"""20-question self-test for a demo bot before any client sees it.

Questions come from the client's own pages (titles and headings) plus standard
customer questions. Each is answered from the knowledge base with retrieval and
the extractive path only (no model calls, so it costs nothing). A demo passes
when at least ``PASS_AT`` questions get an answer grounded in a page.
"""
from __future__ import annotations

import re

QUESTIONS = 20
PASS_AT = 6
STANDARD = {
    "ar": ["وش خدماتكم؟", "كم الأسعار؟", "وش أوقات العمل؟", "وين موقعكم؟", "كيف أتواصل معكم؟", "كيف أحجز أو أطلب؟"],
    "en": ["What services do you offer?", "What are your prices?", "What are your opening hours?",
           "Where are you located?", "How can I contact you?", "How do I book or order?"],
}


def questions(pages, lang: str = "ar") -> list[str]:
    std = STANDARD["en" if lang == "en" else "ar"]
    seen: set[str] = set()
    out: list[str] = []
    for p in pages or []:
        for h in [getattr(p, "title", "") or "", *(getattr(p, "headings", None) or [])]:
            h = re.sub(r"\s+", " ", h).strip(" -|:")
            key = h.lower()
            if 3 <= len(h) <= 80 and key not in seen:
                seen.add(key)
                out.append(h if h.endswith("?") or h.endswith("؟") else (f"{h}؟" if lang != "en" else f"Tell me about {h}"))
            if len(out) >= QUESTIONS - len(std):
                break
        if len(out) >= QUESTIONS - len(std):
            break
    out += std
    return out[:QUESTIONS]


async def run(session, project_id, pages, lang: str = "ar") -> dict:
    from src.services.narjis_os import bot_factory
    from src.services.rag import store

    qs = questions(pages, lang)
    answered = 0
    misses: list[str] = []
    for q in qs:
        try:
            hits = await store.retrieve(session, q, project_id=project_id, k=4)
        except Exception:  # noqa: BLE001
            hits = []
        reply = bot_factory.focused_extract(q, hits) if hits else None
        if reply:
            answered += 1
        else:
            misses.append(q)
    return {"asked": len(qs), "answered": answered, "passed": answered >= PASS_AT, "pass_at": PASS_AT,
            "misses": misses[:6]}
