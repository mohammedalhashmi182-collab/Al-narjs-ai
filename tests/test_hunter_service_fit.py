"""Regression coverage for service discovery and final live checks."""
from src.services.narjis_os import freelancer_bid as bids
from src.services.narjis_os import hunter


def brief(title, description=""):
    return dict(title=title, description=description, language="en", status="active",
                frontend_project_status="open", type="fixed", currency={"code": "USD", "exchange_rate": 1},
                budget={"minimum": 30, "maximum": 250})


def test_new_services_use_approved_minimums_without_env(monkeypatch):
    # Approved 23 Dec 2026: every line has a minimum, so nothing waits with needs_price.
    for title, line, env, floor in [
        ("Professional Services Website Design", "web_design", "NARJIS_PRICE_WEB_DESIGN_SAR", 1490),
        ("Retype PDF Into Editable Format", "document", "NARJIS_PRICE_DOCUMENT_SAR", 299),
        ("Creative Freelance Content Writer Wanted", "copy", "NARJIS_PRICE_CONTENT_SAR", 350),
    ]:
        monkeypatch.delenv(env, raising=False)
        f = hunter.Finding("freelancer", "1", title, "I need help", "", 100)
        assert hunter.score(f, now=101)[0] >= hunter.QUALIFY_AT
        fit = bids.assess(brief(title))
        assert not any(r.startswith("needs_price:") for r in fit["reasons"])
        assert fit["service"] == line and fit["base_sar"] == floor


def test_copy_scope_and_restrictions(monkeypatch):
    monkeypatch.setenv("NARJIS_PRICE_CONTENT_SAR", "350")
    p = brief("Write Clear, Engaging Content", "I need writing support for a content project")
    fit = bids.assess(p)
    assert fit["ok"] and fit["amount"] == 94
    body = bids.compose(p, fit)["body"]
    assert "1,500" in body and "chatbot" not in body.lower()
    for change in [
        {"status": "closed"}, {"upgrades": {"pf_only": True}},
        {"description": "I do NOT want anything to be A.I.-generated"},
        {"title": "Write Clear, Engaging Content -- 2"},
        {"description": "Full-time employee"}, {"budget": {"minimum": 100, "maximum": 500}},
        {"budget": {"minimum": 10, "maximum": 40}}, {"language": "de"},
        # Hourly copy at 10-40 USD/hour tops out under the approved 75 SAR/hour.
        {"type": "hourly", "budget": {"minimum": 10, "maximum": 18}},
    ]:
        assert not bids.assess({**p, **change})["ok"], change
