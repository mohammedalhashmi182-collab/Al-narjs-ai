"""Per-agent quality evaluation for all 39 Al-Narjis client agents (agents/base/*.yaml).

Each agent is evaluated individually on: required fields, prompt completeness, the shared
Al-Narjis standard, Saudi Arabic dialect support, English support, brand alignment
(alnarjisai.com, no legacy domain), no prohibited claims (discounts, free offers, invented
proof), clear scope/deliverables, template rendering and routing readiness."""
from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from src.core.prompt_engine import PromptEngine
from src.services import agent_brief
from src.services.catalog import EMPLOYEES

BASE = Path(__file__).resolve().parent.parent / "agents" / "base"
AGENTS = sorted(BASE.glob("*.yaml"))
IDS = [p.stem for p in AGENTS]
STANDARD = "AL-NARJIS AGENT STANDARD"
BANNED = [
    re.compile(r"karma" + r"[\s_-]*ai", re.I),
    re.compile(r"ابدأ\s*مجانا"),
    re.compile(r"\bfree\s+trial\b", re.I),
    re.compile(r"x_tasami"),
]
DISCOUNT_PROMISE = re.compile(r"(نقدم|نقدّم|نمنحك|احصل على)\s+(خصم|تخفيض)|\bget\s+\d+%\s+off\b", re.I)


def _load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def evaluate(path: Path) -> dict:
    """Return {check: bool} for one agent."""
    data = _load(path)
    slug = path.stem
    prompts = data.get("prompts") or {}
    default = prompts.get("default") or ""
    whole = path.read_text(encoding="utf-8").replace("Never mention " + "karma" + "ai.online", "").replace("«ابدأ مجاناً»", "")
    engine = PromptEngine()
    emp = EMPLOYEES.get(slug) or {}
    answers = {q["key"]: f"جواب-{q['key']}" for q in emp.get("questions", [])}
    variables = agent_brief.build_variables(default, answers, "مقهى الياسمين")
    rendered = engine.render(default, variables)
    full = (rendered.system_prompt + "\n" + rendered.user_prompt).strip()
    return {
        "required_fields": all(data.get(k) for k in ("name", "description", "category", "model"))
        and isinstance(data.get("parameters"), dict),
        "in_catalog": slug in EMPLOYEES,
        "prompt_complete": len(default) >= 900 and STANDARD in default,
        "saudi_dialect": "اللهجة السعودية" in default and "Saudi" in default,
        "english_support": "business English" in default and "match the client's language" in default,
        "brand_alignment": "alnarjisai.com" in default and "النرجس" in default,
        "no_banned": not any(p.search(whole) for p in BANNED) and not DISCOUNT_PROMISE.search(whole),
        "no_prohibited_offers": "Never offer or promise discounts" in default,
        "scope_deliverables": all(w in default for w in ("Deliverables", "scope", "next step")),
        "platforms_available": "available today" in default and "from scratch" in default,
        "renders": bool(full) and "{{#" not in full and not re.search(r"\{\{\s*\w+\s*\}\}", full),
        "routing_ready": bool(emp) and bool(emp.get("no")),
    }


def test_there_are_39_agents():
    assert len(AGENTS) == 39
    assert set(IDS) == set(EMPLOYEES)


@pytest.mark.parametrize("path", AGENTS, ids=IDS)
def test_agent_passes_quality_evaluation(path: Path):
    checks = evaluate(path)
    failed = [k for k, ok in checks.items() if not ok]
    assert not failed, f"{path.stem}: failed {failed}"


def test_evaluation_summary_is_100_percent():
    results = {p.stem: evaluate(p) for p in AGENTS}
    passed = [s for s, c in results.items() if all(c.values())]
    assert len(passed) == 39, {s: [k for k, ok in c.items() if not ok] for s, c in results.items() if not all(c.values())}
