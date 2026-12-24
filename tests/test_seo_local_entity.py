"""Contract tests for the local-business entity added to the landing page.

These exist because structured data fails silently: a typo in a JSON-LD block
renders a perfectly good-looking page that search engines ignore entirely, and no
existing test would notice.
"""

from __future__ import annotations

import json
import re

import pytest
from fastapi.testclient import TestClient

from src.main import app
from src.services import catalog

REPO = __import__("pathlib").Path(__file__).resolve().parents[1]
LANDING = REPO / "src" / "web" / "templates" / "landing.html"


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def json_ld_blocks(html: str) -> list[dict]:
    """Parse every JSON-LD block, stripping the Jinja the template still needs."""
    blocks = []
    for raw in re.findall(
        r'<script type="application/ld\+json">(.*?)</script>', html, re.S
    ):
        # strip jinja comments and any unrendered expression so the rest parses
        cleaned = re.sub(r"\{#.*?#\}", "", raw, flags=re.S)
        cleaned = re.sub(r"\{\{.*?\}\}", '"x"', cleaned, flags=re.S)
        cleaned = re.sub(r"\{%.*?%\}", "", cleaned, flags=re.S)
        cleaned = re.sub(r",(\s*[}\]])", r"\1", cleaned)
        try:
            blocks.append(json.loads(cleaned))
        except json.JSONDecodeError:
            continue
    return blocks


def test_every_json_ld_block_on_the_rendered_page_parses(client: TestClient) -> None:
    r = client.get("/home")
    assert r.status_code == 200
    blocks = json_ld_blocks(r.text)
    assert sorted(b.get("@type") for b in blocks) == [
        "FAQPage", "Organization", "ProfessionalService", "SoftwareApplication", "WebSite",
    ]
    for block in blocks:
        assert "@context" in block, block
        assert "@type" in block, block


def test_a_local_business_entity_is_published(client: TestClient) -> None:
    """The gap this closes: Organization alone does not enter the local pack."""
    types = {b.get("@type") for b in json_ld_blocks(client.get("/home").text)}
    assert "ProfessionalService" in types, f"no local entity; saw {types}"
    assert "Organization" in types, "the organization node was replaced, not added to"


def test_the_local_entity_carries_the_fields_google_actually_uses(
    client: TestClient,
) -> None:
    entity = next(
        b for b in json_ld_blocks(client.get("/home").text)
        if b.get("@type") == "ProfessionalService"
    )
    for field in ("geo", "areaServed", "address"):
        assert field in entity, f"missing {field}"
    assert entity["@id"] == "https://alnarjisai.com/#business"
    assert "openingHoursSpecification" not in entity


def test_the_two_addresses_on_the_page_agree(client: TestClient) -> None:
    """NAP consistency.

    The real risk is two entities on the same page quoting different addresses:
    search engines read that as two businesses. The policy page is less precise
    (district only) but must name the same locality and district.
    """
    blocks = json_ld_blocks(client.get("/home").text)
    addresses = [
        b["address"]
        for b in blocks
        if isinstance(b.get("address"), dict)
    ]
    assert len(addresses) >= 2, "expected the address on both entities"
    first = addresses[0]
    for other in addresses[1:]:
        for field in ("addressLocality", "addressCountry"):
            assert other.get(field) == first.get(field), (
                f"{field} differs between two entities on one page: "
                f"{other.get(field)!r} vs {first.get(field)!r}"
            )

    privacy = (REPO / "src" / "web" / "templates" / "privacy.html").read_text(
        encoding="utf-8"
    )
    assert "Riyadh" in privacy and "الرياض" in privacy
    # Owner decision (Oct 2026): no street address / district / postal code on public pages.
    for t in (privacy, (REPO / "src" / "web" / "templates" / "landing.html").read_text(encoding="utf-8"),
              (REPO / "src" / "web" / "templates" / "about.html").read_text(encoding="utf-8")):
        for s in ("2371", "13263", "Rimal", "الرمال", "streetAddress", "postalCode"):
            assert s not in t, s


def test_the_offer_catalog_lists_the_six_services_without_invented_prices(
    client: TestClient,
) -> None:
    entity = next(
        b for b in json_ld_blocks(client.get("/home").text)
        if b.get("@type") == "ProfessionalService"
    )
    offers = entity["hasOfferCatalog"]["itemListElement"]
    assert len(offers) == 6
    names = {o["itemOffered"]["name"] for o in offers}
    assert "أتمتة الأعمال" in names
    for offer in offers:
        assert "price" not in offer
        assert "price" not in offer["itemOffered"]
        assert offer["itemOffered"]["url"].startswith("https://alnarjisai.com/ar/services/")


def test_no_rating_is_invented(client: TestClient) -> None:
    """There is no review data, so the site must not claim one."""
    entity = next(
        b for b in json_ld_blocks(client.get("/home").text)
        if b.get("@type") == "ProfessionalService"
    )
    assert "aggregateRating" not in entity
    assert "review" not in json.dumps(entity).lower()


def test_organization_and_local_entity_publish_the_official_phone(
    client: TestClient,
) -> None:
    """NAP: the public WhatsApp number belongs on the business entities."""
    html = client.get("/ar/home").text
    blocks = {b.get("@type"): b for b in json_ld_blocks(html)}
    for kind in ("Organization", "ProfessionalService"):
        assert blocks[kind].get("telephone") == "+966540799266", kind
        assert "sameAs" not in blocks[kind]
        assert "aggregateRating" not in blocks[kind]
    assert "0552978753" not in html
    assert "0540799266" not in html


def test_homepage_keeps_decorative_images_silent_and_labels_content_images(
    client: TestClient,
) -> None:
    html = client.get("/ar/home").text
    imgs = re.findall(r"<img\b[^>]*>", html, flags=re.I)
    assert imgs, "homepage rendered no images"
    decorative = 0
    labelled = 0
    for tag in imgs:
        alt_match = re.search(r'\balt="([^"]*)"', tag)
        alt = alt_match.group(1) if alt_match else None
        hidden = 'aria-hidden="true"' in tag
        if hidden:
            assert alt == "", tag
            decorative += 1
            continue
        assert alt, f"meaningful image missing Arabic alt: {tag}"
        labelled += 1
    assert decorative >= 1
    assert labelled >= 1
    assert "شعار النرجس للذكاء الاصطناعي" in html


@pytest.mark.parametrize("lang", ["ar", "en"])
def test_structured_data_does_not_publish_a_founder_or_unsupported_credentials(client, lang):
    blocks = json_ld_blocks(client.get(f"/{lang}/home").text)
    assert not any(block.get("@type") == "Person" for block in blocks)
    blob = json.dumps(blocks, ensure_ascii=False)
    for field in ('"founder"', '#founder', '"alumniOf"', '"hasCredential"'):
        assert field not in blob
    assert "FL-272182297" not in blob




def test_the_faq_answer_matches_the_live_roster(client: TestClient) -> None:
    """The FAQ says a number of agents; it must not contradict the catalogue."""
    html = client.get("/home").text
    faq = next(b for b in json_ld_blocks(html) if b.get("@type") == "FAQPage")
    for question in faq["mainEntity"]:
        answer = question["acceptedAnswer"]["text"]
        if re.search(r"\b\d+\s+(?:specialized )?AI agents", answer):
            number = int(re.search(r"\b(\d+)\s+(?:specialized )?AI agents", answer).group(1))
            assert number == catalog.AGENT_COUNT, (
                f"the FAQ claims {number} agents, the catalogue has {catalog.AGENT_COUNT}"
            )

