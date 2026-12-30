"""Approved minimum prices for proactive client hunting (owner approval, 23 Dec 2026)."""
import pytest

from src.services import catalog
from src.services.narjis_os import freelancer_bid as bids
from src.services.narjis_os import opportunity_filter as of
from src.services.narjis_os import pricing_minimums as pm
from src.services.owner_team_center import charter, role_brief

TITLES = {
    "chatbot": "AI chatbot for customer support",
    "store": "Build a Shopify store for my perfume brand",
    "web_design": "Professional Services Website Design",
    "ads": "Saudi voice over for a restaurant video ad",
    "content": "Arabic content writer for Instagram posts and product descriptions",
    "copy": "Creative Freelance Content Writer Wanted",
    "document": "Retype PDF Into Editable Format",
}
FLOORS = {"chatbot": 399, "store": 1490, "web_design": 1490, "ads": 790,
          "content": 350, "copy": 350, "document": 299, "hourly": 75}


def project(title, budget, *, kind="fixed", code="USD", rate=1.0, desc="I need help with this project"):
    return {"id": 1, "title": title, "description": desc, "status": "active", "frontend_project_status": "open",
            "type": kind, "currency": {"code": code, "exchange_rate": rate},
            "budget": {"minimum": budget[0], "maximum": budget[1]}, "bid_stats": {"bid_count": 5},
            "language": "en", "upgrades": {}}


def usd(sar):
    return sar / pm.SAR_PER_USD


def test_table_matches_the_owner_approval():
    rows = {r["line"]: r for r in pm.table()}
    assert {k: v["minimum_sar"] for k, v in rows.items()} == FLOORS
    assert {k: v["minimum_usd"] for k, v in rows.items()} == {
        "chatbot": 106, "store": 397, "web_design": 397, "ads": 211,
        "content": 93, "copy": 93, "document": 80, "hourly": 20}
    assert rows["hourly"]["unit"] == "hour"


def test_each_service_line_is_detected():
    for line, title in TITLES.items():
        assert pm.classify(title) == line, title
    assert pm.classify("Social media marketing and ads campaign") == "ads"


@pytest.mark.parametrize("line", sorted(TITLES))
def test_below_minimum_budget_is_rejected_for_each_service(line):
    floor = usd(FLOORS[line])
    top = round(floor * 0.8, 2)
    fit = bids.assess(project(TITLES[line], (1, top)))
    # Owner decision 30 Dec 2026: bid at the client's own posted budget.
    assert fit["ok"] and fit["amount"] == top, fit
    verdict = pm.evaluate(title=TITLES[line], budget={"currency": "USD", "type": "fixed", "maximum": top})
    assert verdict["verdict"] == "below_minimum" and verdict["line"] == line
    assert of.reject_reason(source="freelancer", title=TITLES[line],
                            budget={"currency": "USD", "type": "fixed", "maximum": top}) is None


@pytest.mark.parametrize("line", sorted(TITLES))
@pytest.mark.parametrize("factor", [1.0, 1.5])
def test_at_or_above_minimum_budget_is_accepted_for_each_service(line, factor):
    floor = usd(FLOORS[line])
    top = -(-FLOORS[line] // 3.75) if factor == 1.0 else round(floor * factor, 2)
    top = max(top, floor)
    fit = bids.assess(project(TITLES[line], (1, top + 1)))
    assert fit["service"] == line
    assert not any(r.startswith(("below_minimum", "needs_price", "under_price")) for r in fit["reasons"]), fit
    verdict = pm.evaluate(title=TITLES[line], budget={"currency": "USD", "type": "fixed", "maximum": top + 1})
    assert verdict["verdict"] == "pass" and verdict["ok"]
    assert of.reject_reason(source="freelancer", title=TITLES[line],
                            budget={"currency": "USD", "type": "fixed", "maximum": top + 1}) is None


def test_no_line_waits_for_a_price_any_more(monkeypatch):
    from src.services.narjis_os import marketplace_services as ms

    for line in ms.LINES.values():
        monkeypatch.delenv(line["env"], raising=False)
    for line, title in TITLES.items():
        fit = bids.assess(project(title, (1, 5000)))
        assert not any(r.startswith("needs_price") for r in fit["reasons"]), (line, fit)
    assert all(s["price_set"] for s in ms.status())


def test_env_price_can_raise_but_never_lower_the_minimum(monkeypatch):
    from src.services.narjis_os import marketplace_services as ms

    monkeypatch.setenv("NARJIS_PRICE_STORE_SAR", "900")
    assert ms.price_sar("store") == 1490
    monkeypatch.setenv("NARJIS_PRICE_STORE_SAR", "1600")
    assert ms.price_sar("store") == 1600


HOURLY = "Chatbot setup help"


@pytest.mark.parametrize("rate_usd,ok", [(20, True), (25, True), (19.99, False), (10, False)])
def test_hourly_minimum_usd(rate_usd, ok):
    fit = bids.assess(project(HOURLY, (rate_usd, rate_usd), kind="hourly"))
    assert fit["ok"], fit  # 30 Dec 2026: the client's own posted rate is accepted
    import math
    assert fit["amount"] == math.ceil(rate_usd - 1e-9)


@pytest.mark.parametrize("rate_sar,ok", [(75, True), (90, True), (74, False), (50, False)])
def test_hourly_minimum_sar(rate_sar, ok):
    fit = bids.assess(project(HOURLY, (rate_sar, rate_sar), kind="hourly", code="SAR", rate=1 / 3.75))
    assert fit["ok"], fit  # 30 Dec 2026: the client's own posted rate is accepted


def test_hourly_without_posted_rate_is_not_guessed():
    fit = bids.assess(project(HOURLY, (None, None), kind="hourly"))
    assert not fit["ok"] and "hourly_no_rate" in fit["reasons"]


def test_other_currencies_use_standard_conversion():
    # 1,490 SAR = 397.33 USD. EUR at ~0.92 per USD: 300 EUR is below, 400 EUR is above.
    low = pm.evaluate(title=TITLES["store"], budget={"currency": "EUR", "maximum": 300})
    high = pm.evaluate(title=TITLES["store"], budget={"currency": "EUR", "maximum": 400})
    assert low["verdict"] == "below_minimum" and high["verdict"] == "pass"
    aed = pm.evaluate(title=TITLES["chatbot"], budget={"currency": "AED", "maximum": 300})
    assert aed["verdict"] == "below_minimum"  # 300 AED ~ 306 SAR < 399


def test_no_posted_budget_is_not_judged_on_price():
    v = pm.evaluate(title=TITLES["store"], budget=None)
    assert v["ok"] and v["verdict"] == "no_budget"
    assert of.reject_reason(source="hunter:hn_freelance", title="Looking for someone to build a Shopify store",
                            text="We are looking for a freelancer to build a Shopify store.") is None


def test_non_freelancer_requests_follow_the_same_minimums():
    title = "Seeking freelancer: build a Shopify store, budget $150"
    assert of.reject_reason(source="hunter:hn_freelance", title=title, text="Looking for help.",
                            budget={"currency": "USD", "maximum": 150}) is None
    assert of.reject_reason(source="hunter:hn_freelance", title=title, text="Looking for help.",
                            budget={"currency": "USD", "maximum": 600}) is None


def test_inr_leads_are_still_rejected():
    assert pm.evaluate(title=TITLES["chatbot"], budget={"currency": "INR", "maximum": 900000})["verdict"] == "inr"
    assert of.reject_reason(source="freelancer", title=TITLES["store"],
                            budget={"currency": "INR", "maximum": 900000}) == "inr"
    fit = bids.assess(project(TITLES["chatbot"], (50000, 900000), code="INR", rate=0.012))
    assert not fit["ok"] and "currency_inr" in fit["reasons"]
    fit = bids.assess(project(TITLES["chatbot"], (100, 900), kind="hourly", code="INR", rate=0.012))
    assert not fit["ok"] and "currency_inr" in fit["reasons"]


def test_official_catalog_package_prices_are_unchanged():
    assert int(catalog.PACKAGES["bidaya"]["amount"]) == 39900
    assert int(catalog.PACKAGES["numuw"]["amount"]) == 79000
    assert int(catalog.PACKAGES["sharikat"]["amount"]) == 149000


def test_charter_and_role_briefs_carry_the_table():
    c = charter()
    assert c["pricing_minimums"]["title"] == "تسعير الطلبات الخارجية"
    assert pm.TABLE_TITLE_AR == "تسعير الطلبات الخارجية"
    rows = {r["line"]: r["minimum_sar"] for r in c["pricing_minimums"]["rows"]}
    assert rows == {"agents": 399, "store": 1490, "web_design": 1490, "ads": 790,
                    "content": 350, "copy": 350, "document": 299, "hourly": 75}
    brief = role_brief({"purpose_ar": "", "specialization_ar": "", "skills_ar": [], "deliverables_ar": [], "qa_ar": ""})
    assert "تسعير الطلبات الخارجية" in brief
    assert "1,490" in brief and "75" in brief


def test_hsoub_platforms_are_excluded():
    assert hunter_from_hsoub("https://mostaql.com/project/1")
    assert hunter_from_hsoub("https://khamsat.com/service/1")
    assert of.reject_reason(source="hunter:rss", title="Need a chatbot",
                            url="https://mostaql.com/project/99") == "hsoub"
    assert of.reject_reason(source="khamsat", title="تصميم متجر",
                            url="https://khamsat.com/x") == "hsoub"
    # Ordinary Arabic «عمل مستقل» is freelance work, not the Hsoub platform.
    assert not hunter_from_hsoub("مطلوب مطور لعمل مستقل على بوت واتساب")


def hunter_from_hsoub(value):
    from src.services.narjis_os import hunter
    return hunter.from_hsoub(value)
