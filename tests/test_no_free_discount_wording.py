"""Public pages must not advertise free offers or discounts."""


import httpx
import pytest
from src.main import app

FORBIDDEN = (
    "التشخيص مجاني",
    "The diagnosis is free",
    "شهران مجاناً",
    "شهرين مجاناً",
    "2 months free",
    "ادفع 10 أشهر واحصل على 12",
    "تدفع 10 أشهر وتحصل على 12",
    "تدفع ١٠ أشهر وتحصل على ١٢",
    "pay for 10 months, get 12",
    "Pay for 10 months, get 12",
    "توفّر 1,580",
    "save SAR 1,580",
    "save SAR",
    "دليل مجاني",
    "Free Guide",
    "Download the guide for free",
    "حمّل الدليل مجاناً",
    "12 شهراً بسعر 10",
    "12 months for the price of 10",
    "12 months for 10",
    "تجربة أولية مجانية",
    "Free initial diagnosis",
)

PUBLIC_PATHS = (
    "/ar/home",
    "/en/home",
    "/ar/pricing",
    "/en/pricing",
    "/ar/packages/bidaya",
    "/en/packages/bidaya",
    "/ar/packages/numuw",
    "/en/packages/numuw",
    "/ar/packages/sharikat",
    "/en/packages/sharikat",
    "/ar/terms",
    "/en/terms",
    "/ar/privacy",
    "/en/privacy",
    "/ar/guide",
    "/en/guide",
    "/ar/consult",
    "/en/consult",
    "/ar/voice",
    "/en/voice",
    "/llms.txt",
)


async def _get(path: str) -> httpx.Response:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test", follow_redirects=True
    ) as client:
        return await client.get(path)


@pytest.mark.parametrize("path", PUBLIC_PATHS)
async def test_public_pages_have_no_free_or_discount_offers(path: str) -> None:
    response = await _get(path)
    assert response.status_code == 200, path
    html = response.text
    for phrase in FORBIDDEN:
        assert phrase not in html, f"{path} still contains {phrase!r}"


@pytest.mark.parametrize("path", PUBLIC_PATHS + ("/",))
async def test_public_pages_have_no_free_demo_or_trial_calls_to_action(path: str) -> None:
    import re
    from urllib.parse import unquote

    response = await _get(path)
    assert response.status_code == 200, path
    text = unquote(response.text)
    # Internal anchors and element identifiers preserve existing links.
    text = re.sub(r"free[-_]demo|freeDemo\w*", "", text, flags=re.I)
    text = re.sub(r"[\u064B-\u0652]", "", text)
    pattern = re.compile(
        r"مجان|\bfree\s+(?:demo|trial|consultation|audit|diagnosis|guide)\b"
        r"|\bfree\s+initial\b|\bstart\s+(?:for\s+)?free\b|\bfor\s+free\b"
        r"|\bis\s+free\b|\bcomplimentary\b",
        re.I,
    )
    assert not pattern.findall(text), f"{path}: {pattern.findall(text)}"


@pytest.mark.parametrize("lang", ["ar", "en"])
async def test_pricing_and_home_keep_neutral_quote_links(lang: str) -> None:
    cta = "اطلب عرض سعر" if lang == "ar" else "Request a quote"
    pricing = await _get(f"/{lang}/pricing")
    home = await _get(f"/{lang}/home")
    assert f'href="/{lang}/home#free-demo"' in pricing.text
    assert (cta if lang == "ar" else "request a quote") in pricing.text
    assert 'href="#free-demo"' in home.text
    assert cta in home.text


def test_assistant_prompts_have_no_discount_framing() -> None:
    from src.services import smart_reply, social_agent

    text = smart_reply.plan_lines("numuw") + social_agent.compose_post("plan_spotlight", "numuw")
    for phrase in FORBIDDEN:
        assert phrase not in text, f"assistant copy still contains {phrase!r}"


def test_invoice_and_moyasar_descriptions_are_neutral() -> None:
    from src.models import Payment
    from src.services import payments, zatca

    extra = ("خصم الإطلاق", "بسعر 10", "شهرين مجاناً", "12 شهراً بسعر 10")
    for period, label in (("monthly", "اشتراك شهري"), ("annual", "اشتراك سنوي")):
        text = payments.order_description("numuw", period, 0, discount_pct=20, founding=False)
        assert label in text
        for phrase in (*FORBIDDEN, *extra, "خصم"):
            assert phrase not in text, f"{period} descriptor still contains {phrase!r}: {text}"

    founding = payments.order_description("bidaya", "monthly", 0, discount_pct=20, founding=True)
    assert "سعر العملاء المؤسسين" in founding
    assert "خصم" not in founding

    annual = Payment(
        amount=0, currency="SAR", package="numuw", billing_period="annual",
        addon_agents=0, status="pending",
    )
    names = [line["name"] for line in zatca.build_lines(annual)]
    assert any("اشتراك سنوي" in name for name in names)
    for name in names:
        for phrase in (*FORBIDDEN, *extra, "خصم"):
            assert phrase not in name, name


def test_knowledge_base_has_no_discount_framing() -> None:
    from pathlib import Path

    text = (Path(__file__).resolve().parents[1] / "data/kb/narjs_services.md").read_text(encoding="utf-8")
    for phrase in FORBIDDEN:
        assert phrase not in text, f"kb still contains {phrase!r}"
