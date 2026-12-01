import json
from types import SimpleNamespace

import pytest

from src.services import ceo_advisor


@pytest.mark.parametrize(("brief", "days", "stage", "staff"), [
    ("عرض السعر بعد إرسال العرض تضيع المتابعة بعد يومين. عندنا 4 موظفين و40 عرضاً في الأسبوع.", 2, "sent", 4),
    ("متابعة عروض الأسعار قبل إرسالها بعد ٣ أيام", 3, "intake", 3),
    ("Quote follow-up before sending after 5 days with 2 reps", 5, "intake", 2),
    ("Quote follow-up after sending in 2 days. Change it to 4 days.", 4, "sent", 3),
])
async def test_quote_preview_uses_business_answers(brief, days, stage, staff):
    result = await ceo_advisor.diagnose(brief)
    assert result["preview"] == {"kind": "quotes", "days": days, "stage": stage, "staff": staff, "lang": "ar"}
    assert {"customer_manager", "sales_closer"} <= {a["slug"] for a in result["agents"]}
    assert "finance_pricing" not in result["cta"]["subscribe"]


async def test_actual_sample_and_quote_use_only_the_visible_team():
    class Provider:
        _clients = {"gemini": object()}

        async def complete_with_fallback(self, *_):
            payload = {"agents": ["ad_writer", "finance_pricing"], "diagnosis_ar": "حملة محلية",
                       "diagnosis_en": "Local campaign", "sample": {"title": "افتتاح الفرع", "draft": "زوروا فرعنا الجديد."}}
            return SimpleNamespace(content=json.dumps(payload))

    result = await ceo_advisor.diagnose("نحتاج إعلان افتتاح الفرع", provider=Provider())
    assert result["preview"]["text"] == "زوروا فرعنا الجديد."
    assert result["preview"]["source"] == "consult"
    assert [a["slug"] for a in result["agents"]] == ["ad_writer"]
    assert result["plan"]["addons"] == ceo_advisor.recommend_offer(1, agents=["ad_writer"])[1]
    assert "finance_pricing" not in result["cta"]["subscribe"]


async def test_model_unavailable_uses_labelled_example_and_no_offer_has_no_preview():
    result = await ceo_advisor.diagnose("Create a content plan for a bakery", locale="en")
    assert result["preview"]["source"] == "catalog" and result["preview"]["text"]
    refused = await ceo_advisor.diagnose("I want a full refund")
    assert not refused["offer"] and "preview" not in refused
