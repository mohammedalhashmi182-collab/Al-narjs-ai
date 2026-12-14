"""Pre-ad audit fixes (2026-12-13): trial/opt-out branch, calculator totals.

The 6-agent total pins the NEW ladder (399 + 1 add-on agent at 149 = 548),
so it passes once PR #247 (399/790/1,490, no setup fees) is merged.
"""
from __future__ import annotations

from types import SimpleNamespace

from src.services import catalog, ceo_advisor, trial_offer
from src.services.funnel_replies import classify_reply
from src.services.intent_classify import classify_intent, is_opt_out, is_trial_request


def test_opt_out_checked_first_and_shared():
    for text in ("إيقاف", "لو سمحت إيقاف", "STOP", "لا تراسلني", "إلغاء الاشتراك"):
        assert is_opt_out(text)
        assert classify_intent(text)[0] == "OPT_OUT"
        assert classify_reply(text) == "opt_out"
        assert not is_trial_request(text + " تجربة")
    assert not is_opt_out("إلغاء الطلب من فضلك")
    assert not is_opt_out("موقف السيارات وين؟")


def test_trial_request_detection():
    for text in ("تجربة", "أبغى تجربة", "بدي جرب", "free trial", "trial"):
        assert is_trial_request(text), text
    assert not is_trial_request("كم سعر الباقة؟")


def _lead(**kw):
    base = dict(contact_name=None, phone=None, raw_data=None, lead_status="NEW",
                intent=None, buying_signal=False, last_reply_at=None,
                opt_out=False)
    base.update(kw)
    return SimpleNamespace(**base)


def test_trial_code_tracked_reused_and_branded():
    lead = _lead()
    rec = trial_offer.issue_trial_code(lead, channel="whatsapp", contact="966500000000",
                                       phone="966500000000")
    assert rec["code"].startswith("NRJ-")
    assert lead.raw_data["trial_offer"]["code"] == rec["code"]
    assert lead.lead_status == "DEMO" and lead.phone == "966500000000"
    again = trial_offer.issue_trial_code(lead, channel="whatsapp", contact="966500000000")
    assert again["code"] == rec["code"]  # one tracked code per contact
    reply = trial_offer.trial_reply(rec, ask_name=True)
    assert "النرجس للذكاء الاصطناعي" in reply and "النرجس AI" not in reply
    assert rec["code"] in reply and rec["expires_at"][:10] in reply


def test_opt_out_marks_do_not_contact():
    lead = _lead()
    trial_offer.mark_opt_out(lead)
    assert lead.opt_out and lead.lead_status == "DO_NOT_CONTACT"
    assert "النرجس للذكاء الاصطناعي" in trial_offer.opt_out_reply()


def test_extract_phone():
    assert trial_offer.extract_phone("رقمي 0555000001") == "966555000001"
    assert trial_offer.extract_phone("لا يوجد رقم") is None


def test_calculator_six_agents_total_not_double_counted():
    bidaya_team = [s for s in catalog.PACKAGE_TEAMS["bidaya"] if s != catalog.CEO_SLUG]
    extra = next(s for s in catalog.PACKAGE_TEAMS["numuw"]
                 if s != catalog.CEO_SLUG and s not in bidaya_team)
    agents = bidaya_team + [extra]
    assert len(agents) == 6
    result = ceo_advisor.build_result(ceo_advisor.Diagnosis(agents=agents))
    plan = result["plan"]
    # Total is plan_amount exactly once: tier + add-ons, never re-added.
    assert plan["monthly_halalas"] == catalog.plan_amount(plan["key"], "monthly", plan["addons"])
    assert int(plan["monthly_total_sar"]) * 100 == plan["monthly_halalas"]
    assert int(plan["tier_price_sar"]) + int(plan["addons_total_sar"]) == int(plan["monthly_total_sar"])
    # New ladder (PR #247): البداية 399 + 1 وكيل إضافي 149 = 548 ر.س.
    assert plan["key"] == "bidaya" and plan["addons"] == 1
    assert plan["monthly_total_sar"] == "548"


def test_proposal_public_view_strips_internal():
    from src.services.narjis_os.proposal import public_view

    view = public_view({"headline": "x", "summary_source": "model",
                        "quality": {"score": 1}, "meta": {"a": 1},
                        "roi": {"label": "y", "inputs": {"z": 1}}})
    assert view == {"headline": "x", "roi": {"label": "y"}}


def test_proposal_public_roi_keeps_only_numeric_formula_inputs():
    from src.services.narjis_os import proposal

    original = proposal.sample()
    inputs = original["roi"]["inputs"]
    inputs["internal_note"] = "private"
    view = proposal.public_view(original)
    assert view["roi"]["inputs"] == {
        "monthly_inquiries": 600, "minutes_per_inquiry": 4,
        "automatable_percent": 60, "hourly_cost": 40,
    }
    assert inputs["internal_note"] == "private"
    assert 'id="roiT"' in proposal.render_html(original)
    inputs.update(hourly_cost={"note": "private"}, automatable_percent=True, minutes_per_inquiry=float("nan"))
    assert proposal.public_view(original)["roi"]["inputs"] == {"monthly_inquiries": 600}
    assert 'id="roiT"' not in proposal.render_html(original)


def test_critic_approved_trial_wording():
    from src.services.narjis_os import critic

    text = "كود تجربة مجانية لمدة 3 أيام خاص بك من النرجس للذكاء الاصطناعي"
    assert "discount_or_free_offer" in critic.review("proposal", text)
    assert "discount_or_free_offer" not in critic.review("proposal", text, approved_offer=True)
    assert "internal_marker" in critic.review("proposal", "summary_source: model")
