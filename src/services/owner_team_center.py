"""Operator definitions for the owner studio. Activity is read from the environment ledger."""
import base64
import json
from functools import lru_cache
from pathlib import Path

from src.services.team_specialists import DEPS, authoring


@lru_cache(maxsize=1)
def preview_logo_url():
    logo = Path(__file__).resolve().parents[1] / "web" / "static" / "logo.svg"
    return "data:image/svg+xml;base64," + base64.b64encode(logo.read_bytes()).decode("ascii")


@lru_cache(maxsize=1)
def role_cards():
    directory = Path(__file__).resolve().parents[1] / "web"
    additions = json.loads((directory / "owner_team_roles.json").read_text(encoding="utf-8"))
    definitions = [{"id": DEPS[key], **record} for key, record in authoring().items()]
    return definitions + additions


@lru_cache(maxsize=1)
def charter():
    """«عبد الكريم»: mission, authority, cadence, quality gates and the escalation boundary."""
    path = Path(__file__).resolve().parents[1] / "web" / "owner_charter.json"
    return json.loads(path.read_text(encoding="utf-8"))


def role_brief(role: dict) -> str:
    """The same purpose, skills and rules the owner sees, given to the model that plays the role."""
    c = charter()
    lines = [f"غرضك: {role['purpose_ar']}", f"تخصصك: {role['specialization_ar']}",
             "مهاراتك: " + "؛ ".join(role["skills_ar"]), "سلّم: " + "؛ ".join(role["deliverables_ar"]),
             f"فحص القبول: {role['qa_ar']}", "بوابات الجودة: " + "؛ ".join(c["quality_gates"]),
             f"طريقة التنفيذ: {c['execution_mode']}"]
    pm = c.get("pricing_minimums")
    if pm:
        lines.append("تسعير الطلبات الخارجية (اختبر كل طلب على حد خدمته، ولا تخمّن، ولا تحكم بالسعر إن لم تُعلن ميزانية): " + "؛ ".join(
            f"{r['service']}: {r['minimum_sar']:,} ريال" + (" للساعة" if r["unit"] == "ساعة" else "") for r in pm["rows"]))
    return "\n".join(lines)
