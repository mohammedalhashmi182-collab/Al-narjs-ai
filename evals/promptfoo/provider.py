"""promptfoo provider: builds the team's real texts (no LLM, no network) so they can be checked offline / in CI."""
import json
import os
import sys

os.environ.setdefault("SECRET_KEY", "offline-eval-placeholder-not-a-real-key-0123456789")
os.environ.setdefault("OWNER_PASSWORD", "offline-eval-placeholder")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from src.services.narjis_os import freelancer_bid, outreach  # noqa: E402


def _project(lang: str, title: str, description: str) -> dict:
    return {"title": title, "description": description, "language": lang, "type": "fixed", "status": "active",
            "frontend_project_status": "open", "budget": {"minimum": 100, "maximum": 400},
            "currency": {"code": "USD", "exchange_rate": 1.0}, "upgrades": {}, "bid_stats": {"bid_count": 10}}


def call_api(prompt, options, context):
    v = (context or {}).get("vars", {})
    kind = v.get("kind")
    if kind == "bid":
        project = _project(v["lang"], v["title"], v["description"])
        text = freelancer_bid.compose(project, freelancer_bid.assess(project))["body"]
    else:
        text = outreach.compose(lang=v["lang"], post_url="https://news.ycombinator.com/item?id=1", reasons=v.get("reasons", []))["body"]
    return {"output": text}


if __name__ == "__main__":
    print(json.dumps(call_api("", {}, {"vars": {"kind": "bid", "lang": "ar", "title": "بوت واتساب", "description": "بوت ردود"}}), ensure_ascii=False))
