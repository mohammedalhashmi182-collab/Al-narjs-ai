"""Salla/Zid are available, and Al-Narjis builds complete projects from scratch.

Owner decision, 21 Dec 2026: Salla (سلة) and Zid (زد) are available today, so no
surface or agent prompt may call them «قريباً» / coming soon / in development.
Al-Narjis also builds a complete store, website, or project for the client from
scratch (نبني للعميل من الصفر بالكامل), not only a connection to an existing store.
"""

import re
from pathlib import Path

from src.core import karma_persona
from src.services import agent_brief, catalog, draft_qa, partnerships, policies, voice_live

ROOT = Path(__file__).resolve().parents[1]

_SOON = re.compile(r"قريباً|قريبا|قيد التطوير|coming soon|in development|not available yet", re.I)
_STORE = re.compile(r"سلة|زد|Salla|Zid")


def _sources() -> dict[str, str]:
    out = {
        "POLICY_PROMPT": policies.POLICY_PROMPT,
        "OWNER_FAQ_AR": policies.OWNER_FAQ_AR,
        "karma_persona": (ROOT / "src/core/karma_persona.py").read_text(encoding="utf-8"),
        "kb": (ROOT / "data/kb/narjs_services.md").read_text(encoding="utf-8"),
        "agent_brief": agent_brief.SAUDI_CONTEXT,
        "voice_prompt": voice_live.spoken_system_prompt("ar"),
    }
    for name in ("customer_service.yaml", "sales_closer.yaml"):
        out[name] = (ROOT / "agents" / "base" / name).read_text(encoding="utf-8")
    return out


def _store_sentences(text: str):
    text = re.sub(r"\n  +(?=[a-z(])", " ", text)  # re-join wrapped prose lines
    for line in text.splitlines():
        for sent in re.split(r"(?<=[.؛;])\s+", line):
            if _STORE.search(sent):
                yield sent


def test_no_store_sentence_says_coming_soon_except_to_forbid_it():
    seen = 0
    for name, text in _sources().items():
        for sent in _store_sentences(text):
            seen += 1
            core = re.sub(
                r"never (?:tell a client|say)[^.]*?(?:coming soon|in development|unavailable)"
                r"|ولا تقل[^.]*?(?:قريباً|قيد التطوير)",
                "",
                sent,
                flags=re.I,
            )
            assert not _SOON.search(core), (name, sent[:160])
    assert seen >= 7


def test_every_agent_prompt_states_available_and_from_scratch():
    for name, text in _sources().items():
        if name in {"kb", "voice_prompt", "karma_persona", "OWNER_FAQ_AR"}:
            continue
        flat = re.sub(r"\s+", " ", text)
        assert "available" in flat.lower() or "متاح" in flat, name
        assert "from scratch" in flat or "من الصفر" in flat, name
    assert "AVAILABLE" in policies.PLATFORM_FACTS_EN and "from scratch" in policies.PLATFORM_FACTS_EN
    assert "Salla" in policies.POLICY_PROMPT and "from scratch" in policies.POLICY_PROMPT
    assert "from scratch" in Path(karma_persona.__file__).read_text(encoding="utf-8")


def test_policy_and_faq_wording():
    assert "سلة وزد متاحان حالياً" in policies.OWNER_FAQ_AR
    assert "من الصفر" in policies.OWNER_FAQ_AR
    assert "نبني للعميل" in policies.OWNER_FAQ_AR
    kb = (ROOT / "data/kb/narjs_services.md").read_text(encoding="utf-8")
    assert "سلة وزد متاحان حالياً" in kb and "من الصفر" in kb


def test_catalog_lists_it_in_scope_not_coming():
    g = catalog.PACKAGES["numuw"]
    assert "ربط سلة أو زد" in g["scope"]
    assert any("Salla" in s for s in g["scope_en"])
    assert g["coming"] == [] and g["coming_en"] == []


def test_partnerships_list_salla_and_zid_as_available():
    live = {row["name"]: row for row in partnerships.live_integrations()}
    for name in ("Salla", "Zid"):
        assert live[name]["status"] == "available"
    planned = [row["name"] for row in partnerships.planned_integrations()]
    assert "Salla" not in planned and "Zid" not in planned


def test_terms_and_refund_do_not_name_store_platforms():
    for page in ("terms.html", "refund_policy.html"):
        html = (ROOT / "src/web/templates" / page).read_text(encoding="utf-8")
        assert "سلة" not in html and "زد" not in html, page
        assert "Salla" not in html and "Zid" not in html, page
        assert "الوكيل الصوتي" in html


def test_draft_qa_does_not_flag_store_connection_claims_as_unbuilt():
    for s in ("ربط متجرك على سلة متاح الآن", "Salla integration is included in your plan"):
        codes = [i["code"] for i in draft_qa.score_draft(s)["issues"]]
        assert "unbuilt_feature" not in codes, s


def test_draft_qa_still_flags_write_or_self_serve_claims():
    for s in ("الوكيل على سلة يعدل المنتجات بنفسه", "Salla installs itself automatically"):
        assert any(i["code"] == "store_write_claim" for i in draft_qa.score_draft(s)["issues"]), s

