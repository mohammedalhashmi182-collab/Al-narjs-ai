"""The hand-off paper between roles (12-Factor Agents: structured outputs, own your context).

A receiving role refuses a paper without evidence or without an acceptance test.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Optional


def make(*, frm: str, to: str, need: str, evidence: list[str], done: list[str], missing: Optional[list[str]] = None,
         acceptance: str = "", language: str = "", budget: Optional[dict] = None) -> dict:
    return {"from": frm, "to": to, "need": (need or "")[:600], "evidence": [e for e in evidence if e][:8],
            "done": done[:8], "missing": (missing or [])[:8], "acceptance": (acceptance or "")[:300],
            "language": language, "budget": budget, "at": datetime.now(UTC).isoformat()}


def problems(paper: dict) -> list[str]:
    out = []
    if not paper.get("evidence"):
        out.append("no_evidence")
    if not (paper.get("acceptance") or "").strip():
        out.append("no_acceptance_test")
    if not (paper.get("need") or "").strip():
        out.append("no_need")
    return out


def accept(paper: dict) -> bool:
    return not problems(paper)
