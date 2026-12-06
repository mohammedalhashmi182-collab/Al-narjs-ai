"""Outreach quality gate: cut names, invented history, duplicated names, mixed English, spelling."""

from __future__ import annotations

import asyncio

import pytest

from src.services import lead_outreach, outreach_quality as oq

CUT_NAMES = {
    "مؤسسة رواد الدقة للمقاولا": "مؤسسة رواد الدقة",
    "مصنع شركة دار المعدن للص": "مصنع دار المعدن",
    "شركة ديوان المجد لتقديم ا": "شركة ديوان المجد",
    "شركة القهوة المختصة الميت": "شركة القهوة المختصة",
}

BROKEN = (
    "السلام عليكم مؤسسة رواد الدقة للمقاولا، معك فريق النرجس للذكاء الاصطناعي.\n"
    "لاحظنا أن مؤسسة رواد الدقة للمقاولا طلبت عرض سعر سابقاً معنا، وتعمل في مجال إنتاج المحتوى مستمر.\n"
    "جهزنا فريق وكلاء AI (نمو الأعمال) يتولى خطط النمو والتحليلات ومتابعة المشاريع بدل التوظيف.\n"
    "نقدر نرسل لكم Demo قصير ومخصص لشركتكم — يناسبكم؟\n— فريق النرجس"
)


@pytest.mark.parametrize("raw,expected", CUT_NAMES.items())
def test_cut_names_are_trimmed_to_whole_words(raw, expected):
    out = oq.clean_company_name(raw)
    assert out["name"] == expected and out["usable"] and out["truncated"]


def test_untrustworthy_name_is_left_out():
    assert not oq.clean_company_name("مؤسسة ا")["usable"]
    assert oq.clean_company_name("مطعم الأصالة")["name"] == "مطعم الأصالة"


@pytest.mark.parametrize("variant", [lead_outreach.VARIANT_QUOTE, lead_outreach.VARIANT_CUSTOMER, lead_outreach.VARIANT_COLD])
@pytest.mark.parametrize("raw", list(CUT_NAMES))
def test_generated_messages_are_clean_for_every_variant(raw, variant):
    lead = {"company_name": raw, "phone": "+966553078789", "segment": "unknown",
            "quotation_without_purchase": True, "historical_customer": True, "suggested_package": "growth"}
    msg = lead_outreach.generate_message(lead, variant=variant)["message"]
    shown = oq.clean_company_name(raw)["name"]
    assert oq.rule_issues(msg, raw_name=raw, display_name=shown) == []
    assert msg.count(shown) == 1
    assert raw not in msg
    for banned in ("عرض سعر", "سابقاً", "AI", "Demo", "لاحظنا"):
        assert banned not in msg


def test_rules_catch_the_broken_draft_from_the_panel():
    issues = oq.rule_issues(BROKEN, raw_name="مؤسسة رواد الدقة للمقاولا", display_name="مؤسسة رواد الدقة")
    for code in ("false_history_claim", "mixed_english", "duplicated_name", "truncated_name", "broken_text"):
        assert code in issues


def test_rules_catch_cut_word_spelling_and_repeats():
    assert "truncated_word" in oq.rule_issues("السلام عليكم شركة ديوان المجد لتقديم ا، معكم فريق النرجس. تحبون عرضاً؟")
    assert "spelling" in oq.rule_issues("السلام عليكم، هاذا عرض مناسب لنشاطكم الكريم ونتشرف بخدمتكم؟")
    assert "broken_text" in oq.rule_issues("السلام عليكم، نقدم لكم عرض عرض مناسب لنشاطكم الكريم ونتشرف بخدمتكم؟")


def test_gate_rejects_broken_text_and_accepts_clean_text():
    good = lead_outreach.generate_message({"company_name": "مطعم الأصالة", "segment": "restaurant_food"})["message"]
    assert asyncio.run(oq.gate(good, raw_name="مطعم الأصالة", display_name="مطعم الأصالة")).ok
    assert not asyncio.run(oq.gate(BROKEN, raw_name="مؤسسة رواد الدقة للمقاولا")).ok


def test_llm_proofread_can_reject_but_not_add_content(monkeypatch):
    from src.services.narjis_os import llm

    good = lead_outreach.generate_message({"company_name": "مطعم الأصالة", "segment": "restaurant_food"})["message"]
    monkeypatch.setattr(llm, "ready", lambda p: True)

    async def reject(*a, **k):
        return '{"ok": false, "issues": ["خطأ إملائي"], "fixed": ""}', {}

    monkeypatch.setattr(llm, "ask", reject)
    res = asyncio.run(oq.gate(good, provider=object()))
    assert not res.ok and res.proofread == "rejected"

    async def adds_number(*a, **k):
        import json
        return json.dumps({"ok": False, "issues": ["x"], "fixed": good + " خصم 50%"}), {}

    monkeypatch.setattr(llm, "ask", adds_number)
    assert not asyncio.run(oq.gate(good, provider=object())).ok


def test_cold_leads_get_email_never_whatsapp():
    assert oq.pick_channel({"lead_status": "NEW", "email": "a@store.example"}) == "email"
    assert oq.pick_channel({"lead_status": "NEW", "email": None}) is None
    assert oq.pick_channel({"lead_status": "REPLIED", "email": None}) == "whatsapp"
