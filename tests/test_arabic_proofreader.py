import asyncio
import importlib

import pytest

ap = importlib.import_module("src.services.arabic_proofreader")


def test_rule_fix_corrects_common_mistakes_and_keeps_lines():
    src = "رسالة عميل توصل بل ليل\n\nالقصة تبداء، ونرجع بلوقت. دوامكم لين متي؟ علي الموعد فى الاستقبال"
    out = ap.rule_fix(src)
    assert "بالليل" in out and "تبدأ" in out and "بالوقت" in out
    assert "متى؟" in out and "على الموعد" in out and "في الاستقبال" in out
    assert out.count("\n") == src.count("\n")


def test_rule_fix_does_not_touch_correct_saudi_text():
    good = "وش يصير لو الرد كان مرتب؟ النرجس يجهز الرد، وصاحب المتجر يراجعه ويعتمده."
    assert ap.rule_fix(good) == good


def test_reject_reason_blocks_unsafe_changes():
    base = "جرّب النرجس 3 أيام على متجرك 📱 alnarjisai.com"
    assert ap.reject_reason(base, "جرّب النرجس 3 أيام على متجرك 📱 alnarjisai.com") is None
    assert ap.reject_reason(base, "جرّب النرجس 7 أيام على متجرك 📱 alnarjisai.com") == "numbers_changed"
    assert ap.reject_reason(base, "جرّب النرجس 3 أيام على متجرك 📱") in ("links_changed", "length_changed")
    assert ap.reject_reason("وش رايك نجهز لك عرض؟ حياك", "ما رأيك أن نجهز لك عرضاً؟ حياك") in ("dialect_changed", "rewritten")
    assert ap.reject_reason(base, "") == "empty"


def test_model_down_falls_back_to_rules(monkeypatch):
    monkeypatch.setenv("ARABIC_PROOFREAD", "1")
    monkeypatch.setenv("GROQ_API_KEY", "test")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    ap._cooldown_until.clear()

    async def boom(*a, **k):
        raise TimeoutError()

    monkeypatch.setattr(ap, "_call", boom)
    out, meta = asyncio.run(ap.proofread("القصة تبداء بل ليل في المتجر وصاحب المتجر مشغول"))
    assert meta["state"] == "rules_only"
    assert "تبدأ" in out and "بالليل" in out


def test_safe_model_fix_is_used_and_unsafe_one_is_dropped(monkeypatch):
    monkeypatch.setenv("ARABIC_PROOFREAD", "1")
    monkeypatch.setenv("GROQ_API_KEY", "test")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    ap._cooldown_until.clear()
    src = "موظف خدمة العملاء فى النرجس يجهز الرد علي الأسئله المتكرره في المتجر"

    async def good(*a, **k):
        return "موظف خدمة العملاء في النرجس يجهز الرد على الأسئلة المتكررة في المتجر"

    monkeypatch.setattr(ap, "_call", good)
    out, meta = asyncio.run(ap.proofread(src))
    assert meta["state"] == "fixed" and "الأسئلة المتكررة" in out

    async def adds_price(*a, **k):
        return "موظف خدمة العملاء في النرجس يجهز الرد على الأسئلة المتكررة في المتجر مقابل 399 ريال"

    monkeypatch.setattr(ap, "_call", adds_price)
    out, meta = asyncio.run(ap.proofread(src))
    assert meta["state"] == "rules_only" and "399" not in out


def test_non_arabic_text_is_untouched(monkeypatch):
    monkeypatch.setenv("ARABIC_PROOFREAD", "1")
    out, meta = asyncio.run(ap.proofread("Hello, this is an English reply."))
    assert out == "Hello, this is an English reply." and meta["state"] == "skipped"
