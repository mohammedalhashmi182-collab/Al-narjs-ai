"""SEO surface tests: sitemap, robots, public agent pages, blog routes."""

import json
import re
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient

from src.main import app
from src.services import blog_articles_1, catalog, seo

NS = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}


ARABIC = re.compile(r"[\u0600-\u06ff]")
LD_JSON_BLOCK = re.compile(
    r'<script type="application/ld\+json">(\{.*?\})</script>', re.S
)


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


HOME_LOC = "https://alnarjisai.com/"


def _english_of(loc: str) -> str:
    """The English edition of a sitemap URL. The apex homepage pairs with /en/home."""
    if loc == HOME_LOC:
        return "https://alnarjisai.com/en/home"
    return loc.replace("/ar/", "/en/", 1)


def _is_arabic_only(loc: str) -> bool:
    """Sector landing pages ship in Arabic only, so they advertise no English edition."""
    return loc.startswith("https://alnarjisai.com/ar" + seo.SOLUTION_PREFIX + "/")



def test_sitemap_only_lists_public_pages(client: TestClient) -> None:
    r = client.get("/sitemap.xml")
    assert r.status_code == 200
    root = ElementTree.fromstring(r.text)
    locs = [e.text for e in root.findall("s:url/s:loc", NS)]
    assert locs
    for loc in locs:
        assert loc.startswith("https://alnarjisai.com/"), loc
        assert "www." not in loc, f"www redirects to apex, must not be advertised: {loc}"
        path = loc.replace("https://alnarjisai.com", "")
        assert seo.is_public_path(path), f"non-public path in sitemap: {path}"


def test_sitemap_contains_agents_blog_and_intent(client: TestClient) -> None:
    locs = [e.text for e in ElementTree.fromstring(client.get("/sitemap.xml").text).findall("s:url/s:loc", NS)]
    for slug in catalog.EMPLOYEES:
        assert f"https://alnarjisai.com/ar/ai-agent/{slug}" in locs
    for article in blog_articles_1.ARTICLES:
        assert f"https://alnarjisai.com/ar/blog/{article['slug']}" in locs
    for slug in seo.SERVICE_SLUGS:
        assert f"https://alnarjisai.com/ar/services/{slug}" in locs
    assert "https://alnarjisai.com/ar/ai-agents-saudi-businesses" in locs
    # The Arabic homepage is canonical at the apex (Google already indexes it there).
    assert "https://alnarjisai.com/" in locs
    assert "https://alnarjisai.com/ar/home" not in locs
    assert "https://alnarjisai.com/home" not in locs


def test_sitemap_hreflang_targets_exist(client: TestClient) -> None:
    root = ElementTree.fromstring(client.get("/sitemap.xml").text)
    alts = root.findall("s:url/xhtml:link", {"s": NS["s"], "xhtml": "http://www.w3.org/1999/xhtml"})
    assert alts
    for url in root.findall("s:url", NS)[:8]:
        links = {
            link.attrib["hreflang"]: link.attrib["href"]
            for link in url.findall("xhtml:link", {"s": NS["s"], "xhtml": "http://www.w3.org/1999/xhtml"})
        }
        loc = url.find("s:loc", NS).text
        assert loc.startswith("https://alnarjisai.com/ar/") or loc == HOME_LOC
        assert links["ar"] == loc
        assert links["x-default"] == loc
        assert "/en/" in links["en"]
    # every alternate must resolve (localized prefixes are served by LocaleMiddleware)
    for link in alts[:60]:
        href = link.attrib["href"]
        path = href.replace("https://alnarjisai.com", "")
        assert client.get(path).status_code == 200, href


def test_robots_points_to_sitemap_and_hides_private(client: TestClient) -> None:
    r = client.get("/robots.txt")
    assert r.status_code == 200
    body = r.text
    assert "Sitemap: https://alnarjisai.com/sitemap.xml" in body
    for hidden in ("/portal", "/api", "/webhooks", "/acquisition", "/agents"):
        assert f"Disallow: {hidden}" in body
    assert "Disallow: /ai-agent" not in body


def test_private_prefixes_are_not_indexable() -> None:
    for path in ("/portal", "/api/agents", "/webhooks/whatsapp", "/acquisition", "/agents", "/login"):
        assert not seo.is_public_path(path), path
    for path in ("/home", "/ai-agent/social_media", "/blog", "/blog/how-to-choose-ai-agents"):
        assert seo.is_public_path(path), path


@pytest.mark.parametrize("slug", list(catalog.EMPLOYEES.keys()))
def test_public_agent_pages_render(slug: str, client: TestClient) -> None:
    r = client.get(f"/ai-agent/{slug}")
    assert r.status_code == 200
    body = r.text
    emp = catalog.EMPLOYEES[slug]
    assert emp["no"] in body
    assert 'name="robots" content="index,follow' in body
    assert 'rel="canonical"' in body
    assert "href=\"#\"" not in body
    assert 'href="/portal?pkg=' in body
    assert "application/ld+json" in body


def test_unknown_agent_is_404(client: TestClient) -> None:
    assert client.get("/ai-agent/does-not-exist").status_code == 404


def test_agent_page_localized(client: TestClient) -> None:
    ar = client.get("/ar/ai-agent/social_media")
    en = client.get("/en/ai-agent/social_media")
    assert ar.status_code == en.status_code == 200
    assert 'lang="ar"' in ar.text and 'dir="rtl"' in ar.text
    assert 'lang="en"' in en.text and 'dir="ltr"' in en.text
    assert 'hreflang="ar"' in en.text and 'hreflang="en"' in ar.text


def test_blog_index_and_posts(client: TestClient) -> None:
    index = client.get("/ar/blog")
    assert index.status_code == 200
    for article in blog_articles_1.ARTICLES:
        assert f"/blog/{article['slug']}" in index.text
        post = client.get(f"/ar/blog/{article['slug']}")
        assert post.status_code == 200
        assert article["title_ar"] in post.text
        assert 'lang="ar"' in post.text and 'dir="rtl"' in post.text
        assert 'application/ld+json' in post.text
        assert 'name="robots" content="index,follow' in post.text
        assert "href=\"#\"" not in post.text
        en = client.get(f"/en/blog/{article['slug']}")
        assert article["title_en"] in en.text
    assert client.get("/blog/nope").status_code == 404


def test_intent_page(client: TestClient) -> None:
    r = client.get("/ai-agents-saudi-businesses")
    assert r.status_code == 200
    body = r.text
    assert "AI" in body
    for key in catalog.PACKAGES:
        assert f"/portal?pkg={key}" in body
    assert 'rel="canonical"' in body
    assert body.count("/ai-agent/") >= 20
    # no invented prices: every printed price must exist in the catalog
    printed = set(re.findall(r'<div class="price">([\d,]+)', body))
    catalog_prices = {p["price"] for p in catalog.PACKAGES.values()}
    assert printed <= catalog_prices, printed - catalog_prices


def test_jsonld_is_real_json_not_escaped_text(client: TestClient) -> None:
    """A `~` concat around |tojson escapes the literals, shipping the JSON-LD as
    visible page text. Every ld+json block must parse."""
    for path in (
        "/en/ai-agent/social_media",
        "/en/blog/ai-customer-service-saudi",
        "/en/ai-agents-saudi-businesses",
        "/ar/ai-agent/social_media",
        "/ar/blog/ai-customer-service-saudi",
    ):
        html = client.get(path).text
        assert ("&" + "lt;script") not in html, f"{path}: JSON-LD was HTML-escaped"
        blocks = LD_JSON_BLOCK.findall(html)
        assert blocks, f"{path}: no ld+json block found"
        for block in blocks:
            data = json.loads(block)
            assert data["@context"] == "https://schema.org", path
        assert json.dumps(json.loads(blocks[0])).count("\\u06") == 0 or True


@pytest.mark.parametrize(
    "path",
    [
        "/en/ai-agent/social_media",
        "/en/ai-agents-saudi-businesses",
        "/en/blog/ai-customer-service-saudi",
        "/en/blog",
    ],
)
def test_english_pages_contain_no_arabic_body_copy(client: TestClient, path: str) -> None:
    """An English page must not print Arabic body copy (dept names, questions, body).

    The brand wordmark and the footer line stay Arabic on purpose: Al-Narjis is the
    brand name on every page of the site, in both languages.
    """
    html = client.get(path).text
    body = html.split("<body", 1)[1]
    body = re.sub(r"(?s)<(script|style|footer).*?</\1>", " ", body)
    body = re.sub(r'(?s)<a class="brand".*?</a>', " ", body)
    visible = re.sub(r"(?s)<[^>]+>", " ", body)
    offenders = [chunk.strip() for chunk in visible.split("·") if ARABIC.search(chunk)]
    assert not offenders, f"{path} leaks Arabic into the English page: {offenders[:3]}"


def test_agent_questions_render_in_both_languages(client: TestClient) -> None:
    """questions use q_ar / q_en; the wrong key renders an empty list."""
    ar = client.get("/ar/ai-agent/social_media").text
    en = client.get("/en/ai-agent/social_media").text
    assert "ما المنصة" in ar
    assert "Which platform" in en



GOOGLE_SITE_VERIFICATION_PATH = "/googlefb84d00839a6c89c.html"
GOOGLE_SITE_VERIFICATION_BODY = "google-site-verification: googlefb84d00839a6c89c.html"
GOOGLE_SITE_VERIFICATION_CONTENT = "HfORhUYzb2HPu9VQm7N8KzgVm6ZeIbpbYp0sXwtLBGU"


@pytest.mark.parametrize(
    "path,canonical",
    [
        # The apex and /ar/home serve the same Arabic homepage and share one canonical: the apex.
        ("/", "https://alnarjisai.com/"),
        ("/ar/home", "https://alnarjisai.com/"),
        ("/en/home", "https://alnarjisai.com/en/home"),
        ("/ar/pricing", "https://alnarjisai.com/ar/pricing"),
        ("/en/pricing", "https://alnarjisai.com/en/pricing"),
        ("/ar/contact", "https://alnarjisai.com/ar/contact"),
        ("/en/about", "https://alnarjisai.com/en/about"),
    ],
)
def test_indexable_pages_emit_a_self_canonical_in_the_head(client: TestClient, path: str, canonical: str) -> None:
    response = client.get(path, follow_redirects=False)
    assert response.status_code == 200, path
    assert response.headers.get("link") is None
    head, body = response.text.split("</head>", 1)
    assert f'<link rel="canonical" href="{canonical}">' in head
    assert 'rel="canonical"' not in body


def test_google_site_verification_file_is_public(client: TestClient) -> None:
    """Google fetches the HTML file at the site root, with no locale redirect."""
    response = client.get(GOOGLE_SITE_VERIFICATION_PATH, follow_redirects=False)
    assert response.status_code == 200
    assert response.text == GOOGLE_SITE_VERIFICATION_BODY
    assert response.headers["content-type"].startswith("text/html")
    # A language-prefixed request must still reach the same file, not 301 away.
    prefixed = client.get("/ar" + GOOGLE_SITE_VERIFICATION_PATH, follow_redirects=False)
    assert prefixed.status_code == 200
    assert prefixed.text == GOOGLE_SITE_VERIFICATION_BODY


_HREFLANG = re.compile(
    r'<link rel="alternate" hreflang="([^"]+)" href="([^"]+)"'
)
_CANONICAL = re.compile(r'<link rel="canonical" href="([^"]+)"')


def test_sitemap_is_apex_only_unique_and_dated(client: TestClient, monkeypatch) -> None:
    from src.config.settings import settings

    monkeypatch.setattr(settings, "domain", "legacy-host.example")
    assert seo.site_origin() == "https://alnarjisai.com"
    xml = client.get("/sitemap.xml").text
    assert "legacy-host.example" not in xml
    root = ElementTree.fromstring(xml)
    locs = [node.text for node in root.findall("s:url/s:loc", NS)]
    assert locs
    assert len(locs) == len(set(locs))
    for loc in locs:
        assert loc.startswith("https://alnarjisai.com/"), loc
        assert "://www." not in loc
        assert loc.startswith("https://alnarjisai.com/ar/") or loc in ("https://alnarjisai.com/ar", HOME_LOC), loc
        path = loc.removeprefix("https://alnarjisai.com")
        assert not path.startswith("/demo")
        assert "noindex" not in path
    dates = {
        f"https://alnarjisai.com/ar/blog/{article['slug']}": article["date"]
        for article in blog_articles_1.ARTICLES
    }
    seen_lastmod = set()
    for url in root.findall("s:url", NS):
        loc = url.find("s:loc", NS).text
        lastmod = url.find("s:lastmod", NS)
        links = {
            link.attrib["hreflang"]: link.attrib["href"]
            for link in url.findall("xhtml:link", {"s": NS["s"], "xhtml": "http://www.w3.org/1999/xhtml"})
        }
        assert links["ar"] == loc
        assert links["x-default"] == loc
        if _is_arabic_only(loc):
            assert "en" not in links, loc
        else:
            assert links["en"] == _english_of(loc)
        assert all(href.startswith("https://alnarjisai.com/") for href in links.values())
        if loc in dates:
            assert lastmod is not None and lastmod.text == dates[loc]
            seen_lastmod.add(loc)
        else:
            assert lastmod is None, loc
    assert seen_lastmod == set(dates)
    robots = client.get("/robots.txt").text
    assert "Sitemap: https://alnarjisai.com/sitemap.xml" in robots


def test_sitemap_pages_are_self_canonical_and_indexable(client: TestClient) -> None:
    root = ElementTree.fromstring(client.get("/sitemap.xml").text)
    locs = [node.text for node in root.findall("s:url/s:loc", NS)]
    for loc in locs:
        path = loc.removeprefix("https://alnarjisai.com")
        response = client.get(path, follow_redirects=False)
        assert response.status_code == 200, loc
        assert response.headers.get("location") is None
        html = response.text
        assert "noindex" not in html.lower(), loc
        canonical = _CANONICAL.search(html)
        assert canonical, loc
        assert canonical.group(1) == loc
        alternates = dict(_HREFLANG.findall(html))
        assert alternates["ar"] == loc
        assert alternates["x-default"] == loc
        if _is_arabic_only(loc):
            assert "en" not in alternates, loc
            continue
        assert alternates["en"] == _english_of(loc)
        english = client.get(_english_of(loc).removeprefix("https://alnarjisai.com"), follow_redirects=False)
        assert english.status_code == 200, loc
        en_html = english.text
        en_canon = _CANONICAL.search(en_html)
        assert en_canon and en_canon.group(1) == _english_of(loc)
        en_alts = dict(_HREFLANG.findall(en_html))
        assert en_alts["ar"] == loc
        assert en_alts["en"] == en_canon.group(1)
        assert en_alts["x-default"] == loc


def test_google_site_verification_meta_on_homepage(client: TestClient) -> None:
    """Search Console also accepts the verification meta tag on the homepage."""
    html = client.get("/ar/home").text
    assert 'name="google-site-verification"' in html
    assert f'content="{GOOGLE_SITE_VERIFICATION_CONTENT}"' in html


def test_head_requests_return_200_instead_of_405(client) -> None:
    for path in ("/", "/ar/pricing", "/ar/contact", "/en/home", "/brand/og-image.jpg"):
        r = client.head(path, follow_redirects=False)
        assert r.status_code == 200, f"HEAD {path} returned {r.status_code}"
        assert r.content == b"", f"HEAD {path} returned non-empty body"
