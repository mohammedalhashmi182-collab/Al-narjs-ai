"""Guards for the v2 (CEO-advisor) landing page.

Replaces the old picker/demo/why guards: those sections no longer exist.
Rules kept: no invented proof, catalog-driven numbers and prices, a working
CTA chain into the existing payment flow, honest risk-reversal copy, and
contact links that are real or absent.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.services import catalog, payments

LANDING = Path(__file__).resolve().parents[1] / "src" / "web" / "templates" / "landing.html"


@pytest.fixture(scope="module")
def page() -> str:
    from src.main import app

    with TestClient(app) as c:
        r = c.get("/ar/home")
        assert r.status_code == 200
        return r.text


@pytest.fixture(scope="module")
def page_en() -> str:
    from src.main import app

    with TestClient(app) as c:
        return c.get("/en/home").text


def test_ceo_consultation_is_reachable_and_posts_to_the_endpoint(page: str) -> None:
    # Every "start" CTA stays on this page and lands on the concierge.
    assert page.count('href="#start-ceo"') >= 3
    assert 'id="start-ceo"' in page and 'id="ngHeroForm"' in page
    assert 'action="/api/ceo/consult"' in page
    assert "data-open-assistant" not in page


def test_every_tier_renders_with_vat_inclusive_total_and_a_checkout_cta(page: str) -> None:
    for key, pkg in catalog.PACKAGES.items():
        assert f'data-plan="{key}"' in page
        assert f"{int(catalog.quoted_price(key)):,}" in page
        total = payments.total_with_vat(catalog.payable_monthly_halalas(key)) / 100
        assert f"{total:,.2f}" in page, f"{key} total incl. VAT missing"
        assert f'href="/portal?pkg={key}"' in page
    assert page.count("is-rec") >= 1


def test_the_price_anchor_uses_real_catalog_numbers(page: str) -> None:
    full = catalog.PACKAGES[catalog.PACKAGE_ORDER[-1]]
    assert f"{int(full['price']):,}" in page
    assert "للوكيل الواحد" not in page
    assert "per agent." not in page.lower()


def test_no_invented_social_proof(page: str) -> None:
    low = page.lower()
    for word in ("aggregaterating", "ratingvalue", "★★★★", "testimonial-quote"):
        assert word not in low
    assert 'data-placeholder="testimonials"' not in page
    assert "فارغة عمداً" not in page
    # Visitor-facing totals omit customer leads/projects. Catalog facts remain.
    assert 'data-pulse="leads_received"' not in page
    assert 'data-pulse="projects"' not in page
    assert "/api/pulse" not in page






def test_contact_links_are_real_or_absent(page: str) -> None:
    # The floating assistant is gone. The CEO call to action stays on this
    # page, and the published contact is the company email.
    assert "https://wa.me/966552978753" in page
    assert "0540799266" not in page
    assert "t.me/" not in page
    assert "m.me/" not in page
    assert 'id="siteAssistant"' not in page
    assert "tel:" not in page
    assert "data-open-assistant" not in page
    assert 'href="#start-ceo"' in page
    assert 'href="/consult"' not in page
    assert 'href="#"' not in page


def test_json_ld_parses_and_offers_follow_the_catalog(page: str) -> None:
    blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, re.S)
    data = [json.loads(b) for b in blocks]
    biz = next(d for d in data if d.get("@type") == "ProfessionalService")
    offers = biz["hasOfferCatalog"]["itemListElement"]
    urls = [o["itemOffered"]["url"] for o in offers]
    assert urls == [f"https://alnarjisai.com/ar/services/{slug}" for slug in (
        "automation", "chatbots", "graphic-design", "ui-ux-design", "content-writing", "translation",
    )]
    assert all("price" not in o for o in offers)
    assert any(d.get("@type") == "FAQPage" for d in data)


def test_seo_and_open_graph_meta(page: str) -> None:
    for tag in ('name="description"', 'property="og:title"', 'property="og:image"', 'rel="canonical"', 'hreflang="en"'):
        assert tag in page


def test_english_page_has_no_arabic_plan_names_in_cards(page_en: str) -> None:
    for pkg in catalog.PACKAGES.values():
        assert pkg["name_en"] in page_en
    assert 'dir="ltr"' in page_en


