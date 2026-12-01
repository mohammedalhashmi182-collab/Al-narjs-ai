"""A data-only, anonymous rehearsal for the team selected in a consultation."""
from __future__ import annotations

import re

from src.services import agent_pages


def _sample_text(value, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip()[:limit]


def _followup_days(problem: str) -> int:
    # Take the last stated interval so corrections override earlier answers.
    matches = re.findall(
        r"(\d{1,3})\s*(?:أيام|ايام|يوم|days?\b)|"
        r"(يومين|يومان|يومَيْن|two days|ثلاثة أيام|ثلاث أيام|three days|بعد أسبوع|منذ أسبوع|one week)",
        problem.casefold(),
    )
    if not matches:
        return 2
    digits, words = matches[-1]
    if digits:
        return max(1, min(int(digits), 365))
    if "أسبوع" in words or words == "one week":
        return 7
    return 3 if words.startswith(("ثلاث", "three")) else 2


def make_preview(problem: str, result: dict, sample, locale: str) -> dict:
    lang = "en" if str(locale).startswith("en") else "ar"
    if any(need["key"] == "quote_followup" for need in result["needs"]):
        stage_words = re.findall(
            r"(قبل|بعد)\s+(?:ما\s+)?(?:إرسال|ارسال|نرسل|يرسل)|"
            r"\b(before|after)\s+(?:we |the quote (?:was |is )?)?(?:send|sent|sending)",
            problem.casefold(),
        )
        intake = bool(stage_words and any(x in ("قبل", "before") for x in stage_words[-1]))
        counts = re.findall(r"(\d{1,2})\s*(?:موظف|مندوب|reps?\b|staff\b|employees?\b)", problem.casefold())
        return {"kind": "quotes", "days": _followup_days(problem), "stage": "intake" if intake else "sent",
                "staff": max(1, min(int(counts[-1]), 10)) if counts else 3, "lang": lang}

    if isinstance(sample, dict):
        title = _sample_text(sample.get("title"), 90)
        draft = _sample_text(sample.get("draft"), 1200)
        if title and draft:
            return {"kind": "draft", "title": title, "text": draft, "source": "consult", "lang": lang}

    # Published, role-specific example if no model is configured or its sample is incomplete.
    agent = result["agents"][0]
    page = agent_pages.page_for(agent["slug"])
    return {"kind": "draft", "title": agent[f"title_{lang}"],
            "text": page[f"example_{lang}"], "source": "catalog", "lang": lang}
