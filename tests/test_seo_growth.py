"""SEO growth: sector landing pages, homepage canonical, voice indexability, structured data."""

from __future__ import annotations

import json
import re
from pathlib import Path
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient
from src.main import app
from src.services import catalog, sector_pages, seo

NS = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
LD_JSON = re.compile(r'<script type="application/ld\+json">(.*?)<\/script>', re.S)
HEX = re.compile(r"#[0-9a-fA-F]{3,8}\b")
TEMPLATES = Path(__file__).resolve().parent.parent / "src" / "web" / "templates"
SECTOR_TEMPLATE = TEMPLATES / "sector_solution.html"
SECTOR_PATHS = [f"/ar/solutions/{slug}" for slug in seo.SOLUTION_SLUGS]
# Al Narjis light luxury palette, a deep tone of the brand blue for text, and white.
ALLOWED_HEX = {"#f5f4f0", "#fafaf8", "#d9dae3", "#bbcedf", "#5163a3", "#2e3862", "#ffffff"}
# Built from parts so the old domain never appears as a literal anywhere in the repo.
OLD_DOMAIN = "karma" + "ai.online"
ARABIC = re.compile(r"[\u0600-\u06ff]")
LATIN_WORD = re.compile(r"[A-Za-z]{3,}")


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _blocks(html: str) -> list[dict]:
    return [json.loads(raw) for raw in LD_JSON.findall(html)]


def _canonicals(html: str) -> list[str]:
    return re.findall(r'<link rel="canonical" href="([^"]+)"', html)


def _sitemap_locs(client: TestClient) -> list[str]:
    root = ElementTree.fromstring(client.get("/sitemap.xml").text)
    return [e.text for e in root.findall("s:url/s:loc", NS)]


def test_solution_slugs_match_the_content_module() -> None:
    assert set(seo.SOLUTION_SLUGS) == set(sector_pages.SECTOR_SLUGS)
    assert len(seo.SOLUTION_SLUGS) == 4


@pytest.mark.parametrize("path", SECTOR_PATHS)
def test_sector_page_is_200_with_one_self_canonical(client: TestClient, path: str) -> None:
    r = client.get(path)
    assert r.status_code == 200
    assert '<html lang="ar" dir="rtl">' in r.text
    assert _canonicals(r.text) == [f"https://alnarjisai.com{path}"]
    assert 'name="robots" content="index,follow' in r.text
    assert f'property="og:url" content="https://alnarjisai.com{path}"' in r.text
    assert 'property="og:locale" content="ar_SA"' in r.text
    assert 'name="twitter:card" content="summary_large_image"' in r.text
    assert '<meta name="twitter:title"' in r.text
    assert "<h1>" in r.text and r.text.count("<h1>") == 1
    assert "<h2" in r.text


@pytest.mark.parametrize("path", SECTOR_PATHS)
def test_sector_page_has_valid_faq_service_and_breadcrumb_jsonld(client: TestClient, path: str) -> None:
    blocks = _blocks(client.get(path).text)
    by_type = {block["@type"]: block for block in blocks}
    assert {"Service", "FAQPage", "BreadcrumbList"} <= set(by_type)
    faq = by_type["FAQPage"]
    assert len(faq["mainEntity"]) >= 4
    for item in faq["mainEntity"]:
        assert item["@type"] == "Question" and item["name"].strip()
        assert item["acceptedAnswer"]["@type"] == "Answer" and item["acceptedAnswer"]["text"].strip()
    assert by_type["Service"]["url"] == f"https://alnarjisai.com{path}"
    assert by_type["Service"]["areaServed"]["name"] == "Saudi Arabia"


@pytest.mark.parametrize("path", SECTOR_PATHS)
def test_sector_page_ctas_and_agents(client: TestClient, path: str) -> None:
    html = client.get(path).text
    assert 'href="/demo/bot/standard-demo"' in html
    assert 'href="https://wa.me/966540799266"' in html
    assert "0540799266" in html
    assert 'href="/ar/voice"' in html and "AlNarjisai@gmail.com" in html
    assert 'href="#"' not in html
    slug = path.rsplit("/", 1)[1]
    page = sector_pages.build_page(slug)
    assert page is not None and len(page["agents"]) >= 6
    for agent in page["agents"]:
        assert agent["slug"] in catalog.EMPLOYEES
        assert f'href="/ar/ai-agent/{agent["slug"]}"' in html
    assert str(catalog.AGENT_COUNT) in html and str(catalog.DIVISION_COUNT) in html


@pytest.mark.parametrize("path", SECTOR_PATHS)
def test_sector_page_makes_no_fake_claims_and_no_old_domain(client: TestClient, path: str) -> None:
    html = client.get(path).text
    visible = re.sub(r"<(script|style)\b.*?</\1>", "", html, flags=re.S)
    assert OLD_DOMAIN not in html.lower()
    for banned in ("مجاناً", "مجانا", "مجاني", "تجربة مجانية", "خصم", "عملاؤنا", "شهادات عملاء", "★"):
        assert banned not in visible, banned
    text = re.sub(r"<[^>]+>", " ", visible).replace("AlNarjisai@gmail.com", "").replace("SEO", "")
    assert not LATIN_WORD.search(text.replace("DOCTYPE", "")), LATIN_WORD.findall(text)
    # In-development integrations must never be sold as available.
    if "clinics" in path:
        assert "قيد التطوير" in visible
    if "salla-zid" in path:
        assert "سلة وزد متاحان حالياً" in visible
        assert "قيد التطوير" not in visible and "قريباً" not in visible
        assert "من الصفر" in visible


def test_sector_templates_and_copy_stay_on_palette() -> None:
    template = SECTOR_TEMPLATE.read_text(encoding="utf-8")
    colors = {match.lower() for match in HEX.findall(template)}
    assert colors, "the sector template must style itself"
    assert colors <= ALLOWED_HEX, colors - ALLOWED_HEX
    lowered = template.lower()
    for banned in ("#000", "black", "orange", "#ff5a36", "#f97316", "#ff7a00", "#111"):
        assert banned not in lowered, banned
    assert not re.search(r"background(?:-color)?\s*:\s*(?:#000|black|rgb\(\s*0\s*,\s*0\s*,\s*0)", lowered)
    source = Path(sector_pages.__file__).read_text(encoding="utf-8")
    assert OLD_DOMAIN not in (template + source).lower()
    assert not HEX.search(source)


def test_sector_pages_unknown_slug_is_404_and_english_url_canonicalises_to_arabic(
    client: TestClient,
) -> None:
    assert client.get("/ar/solutions/not-a-sector").status_code == 404
    bare = client.get("/solutions/real-estate", follow_redirects=False)
    assert bare.status_code == 301
    assert bare.headers["location"].endswith("/ar/solutions/real-estate")
    english = client.get("/en/solutions/real-estate")
    assert english.status_code == 200
    assert _canonicals(english.text) == ["https://alnarjisai.com/ar/solutions/real-estate"]
    assert client.get("/ar/solutions/real-estate/", follow_redirects=False).status_code == 301


def test_sitemap_lists_sector_pages_voice_and_home(client: TestClient) -> None:
    locs = _sitemap_locs(client)
    for path in SECTOR_PATHS:
        assert f"https://alnarjisai.com{path}" in locs
    assert "https://alnarjisai.com/ar/voice" in locs
    assert "https://alnarjisai.com/" in locs
    assert "https://alnarjisai.com/ar/home" not in locs
    assert len(locs) == len(set(locs))
    xml = client.get("/sitemap.xml").text
    assert OLD_DOMAIN not in xml.lower()
    # Arabic-only pages must not advertise an English edition that does not exist.
    for slug in seo.SOLUTION_SLUGS:
        assert f"/en/solutions/{slug}" not in xml


def test_sector_pages_are_public_paths_and_in_llms(client: TestClient) -> None:
    for slug in seo.SOLUTION_SLUGS:
        assert seo.is_public_path(f"/ar/solutions/{slug}")
        assert seo.indexable_page(f"/solutions/{slug}")
    assert not seo.indexable_page("/solutions/unknown")
    llms = client.get("/llms.txt").text
    for slug in seo.SOLUTION_SLUGS:
        assert f"/ar/solutions/{slug}" in llms


def test_apex_and_ar_home_share_one_canonical_the_apex(client: TestClient) -> None:
    apex = client.get("/", headers={"Host": "alnarjisai.com"}, follow_redirects=False)
    arabic = client.get("/ar/home", follow_redirects=False)
    assert apex.status_code == arabic.status_code == 200
    for page in (apex, arabic):
        assert _canonicals(page.text) == ["https://alnarjisai.com/"]
        assert 'property="og:url" content="https://alnarjisai.com/"' in page.text
        assert 'name="robots" content="index,follow"' in page.text
    # The English homepage keeps its own self-canonical and is not swallowed by the Arabic one.
    english = client.get("/en/home")
    assert _canonicals(english.text) == ["https://alnarjisai.com/en/home"]
    for page in (apex, arabic, english):
        assert 'hreflang="x-default" href="https://alnarjisai.com/"' in page.text
        assert 'hreflang="ar" href="https://alnarjisai.com/"' in page.text
        assert 'hreflang="en" href="https://alnarjisai.com/en/home"' in page.text
    assert "https://alnarjisai.com/ar/home" not in arabic.text


def test_homepage_metadata_uses_saudi_terms_and_valid_jsonld(client: TestClient) -> None:
    html = client.get("/ar/home").text
    title = re.search(r"<title>(.*?)</title>", html, re.S).group(1)
    desc = re.search(r'<meta name="description" content="([^"]+)"', html).group(1)
    assert f"{catalog.AGENT_COUNT} وكيل ذكاء اصطناعي" in title
    for term in (
        "متاجر سلة وزد",
        "العيادات",
        "موظف ذكاء اصطناعي لخدمة العملاء والمبيعات",
        f"{catalog.AGENT_COUNT} وكيل ذكاء اصطناعي في {catalog.DIVISION_COUNT} أقسام",
    ):
        assert term in desc, term
    assert 'name="twitter:title"' in html and 'name="twitter:description"' in html
    assert 'property="og:locale" content="ar_SA"' in html
    by_type = {block["@type"]: block for block in _blocks(html)}
    assert {"Organization", "ProfessionalService", "SoftwareApplication", "FAQPage"} <= set(by_type)
    offers = by_type["SoftwareApplication"]["offers"]
    assert [offer["price"] for offer in offers] == [catalog.PACKAGES[k]["price"] for k in catalog.PACKAGE_ORDER]
    assert all(offer["priceCurrency"] == "SAR" for offer in offers)
    assert "aggregateRating" not in html
    assert by_type["Organization"]["telephone"] == "+966540799266"
    assert by_type["ProfessionalService"]["telephone"] == "+966540799266"
    faq = by_type["FAQPage"]
    assert faq["inLanguage"] == "ar"
    assert all(ARABIC.search(item["name"]) for item in faq["mainEntity"])
    assert OLD_DOMAIN not in html.lower()
    # Pricing stays exactly as published in the catalog.
    assert [catalog.PACKAGES[k]["price"] for k in catalog.PACKAGE_ORDER] == ["399", "790", "1490"]
    assert catalog.ADDON_AGENT["price"] == "149"


def test_english_homepage_keeps_english_faq(client: TestClient) -> None:
    faq = next(b for b in _blocks(client.get("/en/home").text) if b["@type"] == "FAQPage")
    assert faq["mainEntity"][0]["name"] == "What is Al Narjis AI?"


def test_ar_voice_is_indexable_with_title_description_canonical(client: TestClient) -> None:
    r = client.get("/ar/voice", follow_redirects=False)
    assert r.status_code == 200
    html = r.text
    assert "noindex" not in html
    assert 'name="robots" content="index,follow"' in html
    assert _canonicals(html) == ["https://alnarjisai.com/ar/voice"]
    assert re.search(r"<title>[^<]{20,}</title>", html)
    assert re.search(r'<meta name="description" content="[^"]{80,}"', html)
    assert 'name="twitter:title"' in html and 'name="twitter:description"' in html
    assert "x-robots-tag" not in {name.lower() for name in r.headers}
    assert "https://alnarjisai.com/ar/voice" in _sitemap_locs(client)
    webpage = next(b for b in _blocks(html) if b["@type"] == "WebPage")
    assert webpage["url"] == "https://alnarjisai.com/ar/voice"
    english = client.get("/en/voice")
    assert _canonicals(english.text) == ["https://alnarjisai.com/en/voice"]
    assert next(b for b in _blocks(english.text) if b["@type"] == "WebPage")["inLanguage"] == "en"


def test_robots_does_not_block_sector_pages_or_voice(client: TestClient) -> None:
    robots = client.get("/robots.txt").text
    assert "Disallow: /solutions" not in robots
    assert "Disallow: /voice" not in robots
    assert "Sitemap: https://alnarjisai.com/sitemap.xml" in robots


def test_seo_macro_adds_twitter_tags_on_shared_pages(client: TestClient) -> None:
    html = client.get("/ar/ai-agents-saudi-businesses").text
    assert 'name="twitter:title"' in html and 'name="twitter:description"' in html
    for path in ("/ar/solutions/salla-zid-stores", "/ar/solutions/riyadh-clinics"):
        assert f'href="{path}"' in html
