import pytest

from src.services import catalog, client_brand, client_fit, lead_outreach


@pytest.mark.parametrize("activity,key", [
    ("متجر إلكتروني", "ecommerce"), ("عيادة", "healthcare"), ("وساطة عقارية", "real_estate"),
    ("هيئة حكومية", "government"), ("برامج تدريبية", "training"), ("شركة خدمات", "services"),
    ("تسويق رقمي", "marketing"), ("أتمتة العمليات", "automation"),
])
def test_activity_drives_subject_team_and_theme(activity, key):
    lead = {"company_name": "شركة الندى", "segment": "unknown", "raw_data": {"activity": activity}}
    draft = lead_outreach.generate_message(lead)
    fit = client_fit.FITS[key]
    assert fit.topic in draft["subject"]
    assert len(fit.roles) >= 2
    for slug, role in fit.roles.items():
        assert catalog.EMPLOYEES[slug]["title_ar"] in draft["message"] and role in draft["message"]
    assert client_brand.brand_view({}, "", key)["color"] == fit.colour
    assert not any(word in draft["message"] for word in ("مجاناً", "تجربة مجانية", "خصم"))


def test_untrusted_brand_and_subject():
    view = client_brand.brand_view({"brand": {"color": "red;}", "logo_url": "javascript:alert(1)"}}, "", "training")
    assert view["color"] == client_fit.FITS["training"].colour and not view["logo_url"]
    assert "\n" not in client_fit.FITS["unknown"].subject("شركة\r\nاسم")


def test_every_catalog_agent_has_an_activity():
    eligible = {slug for fit in client_fit.FITS.values() for slug in fit.roles}
    assert eligible == set(catalog.EMPLOYEES)


def test_all_arabic_drafts_pass_the_outreach_gate():
    from src.services.outreach_quality import rule_issues

    for key in client_fit.FITS:
        draft = lead_outreach.generate_message({"company_name": "شركة الندى", "segment": key})
        assert not rule_issues(draft["message"]), key


async def test_failed_brand_fetch_does_not_break_sector_fallback(monkeypatch):
    async def unavailable(site):
        raise client_brand.BrandFetchError("not_html")

    monkeypatch.setattr(client_brand, "fetch_brand", unavailable)
    brand = await client_brand.discover("https://example.org")
    presentation = client_brand.demo_presentation(brand, "شركة الندى", "training")
    assert presentation["brand"] == {"color": client_fit.FITS["training"].colour, "logo_url": None}
