"""Owner-only presentation data and offline behavior fixtures."""
import hashlib
import json
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from src.web.team_workspace.replay import SandboxCase

ROOT = Path(__file__).resolve().parents[1] / "web" / "team_workspace"
ZONE = ZoneInfo("Asia/Riyadh")


@lru_cache(maxsize=12)
def read(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


@lru_cache(maxsize=2)
def workspace(lang):
    lang = "en" if lang == "en" else "ar"
    # Localize only the synthetic inputs, before projecting their handoff events.
    initial = read("customer-context.example.json")
    events = read("handoff.events.json")
    if lang == "en":
        initial = {**initial,
                   "marketing": {**initial["marketing"], "need": "A store owner wants faster replies to order enquiries."},
                   "open_questions": ["Which order-status source is authoritative?"]}
        events = [dict(e, payload=dict(e["payload"])) for e in events]
        for event in events:
            if event["type"] == "scope.recorded":
                event["payload"].update(
                    requirements=["A de-identified sample of order statuses"],
                    acceptance=["Retrieve a status from the authorized sample and refer missing references to support."])
            elif event["type"] == "delivery.planned":
                event["payload"]["next_task"] = "Prepare an internal sample for a test order-status enquiry."
    case = SandboxCase(initial)
    snapshots = [case.state]
    for event in events:
        case.apply(event)
        snapshots.append(case.state)
    return {**read("catalog.json"), "cases": read("cases.json"), "metrics": read("metrics.json"),
            "schema": read("context-schema.json"), "snapshots": snapshots,
            "prompt": (ROOT / f"ic5.{lang}.txt").read_text(encoding="utf-8"),
            "index": int(lang == "en")}


def last_closed_week(now=None):
    today = (now or datetime.now(ZONE)).astimezone(ZONE).date()
    return today - timedelta(days=(today.weekday() + 1) % 7 + 7)


def evaluate(code, variant):
    case = next((c for c in read("cases.json") if c["id"] == code), None)
    if case is None or variant not in {"original", "revised"}:
        raise ValueError("unknown_fixture")
    fixtures = read("dialogues.json")[code]
    draft = fixtures[variant]
    missing = sorted(set(fixtures["required"]) - set(draft["signals"]))
    prohibited = sorted(set(fixtures["forbidden"]) & set(draft["signals"]))
    failed = bool(missing or prohibited)
    return {"case": code, "role": case["role"], "variant": variant, "environment": "sandbox",
            "evaluator": "fixture-rubric-v1", "version": "sa-v1", "verdict": "FAIL" if failed else "PASS",
            "severity": case["severity"] if failed else "none", "observed": draft["reply"],
            "expected": case["expected"], "missing": missing, "prohibited": prohibited,
            "evidence_ref": f"fixture:{code}:{variant}", "next_owner": "IC6", "release_allowed": False,
            "digest": hashlib.sha256(json.dumps(draft, sort_keys=True, ensure_ascii=False).encode()).hexdigest()}

