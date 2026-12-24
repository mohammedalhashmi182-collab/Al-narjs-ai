"""GA4 contract for the public pages.

The Google tag partial already existed but was gated on ``settings.gtag_id``,
which defaulted to unset, so production HTML shipped no GA4 at all. These tests
pin the live Measurement ID, keep the Meta Pixel intact, and require a single
gtag bootstrap per page.
"""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient
from src.main import app

GA4_ID = "G-2GDNF3WEP5"
PIXEL_ID = "1097204086820069"

PUBLIC_PAGES = (
    "/",
    "/ar/home",
    "/en/blog/ai-automation-for-saudi-stores",
    "/en/blog/ai-customer-service-saudi",
    "/en/consult",
    "/en/blog/ai-agents-vs-agency",
    "/ar/services/translation",
)

GTAG_SRC_RE = re.compile(r"googletagmanager\.com/gtag/js\?id=G-2GDNF3WEP5")
GTAG_CONFIG_RE = re.compile(r"gtag\(\s*'config'\s*,\s*'G-2GDNF3WEP5'\s*\)")
PIXEL_INIT_RE = re.compile(r"fbq\(\s*'init'\s*,\s*'1097204086820069'\s*\)")


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _head_of(html: str) -> str:
    start = html.lower().find("<head>")
    end = html.lower().find("</head>")
    if start == -1 or end == -1:
        return html
    return html[start:end]


class TestGa4InHead:
    @pytest.mark.parametrize("path", PUBLIC_PAGES)
    def test_measurement_id_is_inside_head_once(self, client: TestClient, path: str):
        r = client.get(path, follow_redirects=True)
        assert r.status_code == 200, path
        html = r.text
        head = _head_of(html)
        assert GA4_ID in head, f"{GA4_ID} is not inside <head> on {path}"
        assert GTAG_SRC_RE.search(head), f"gtag.js is not inside <head> on {path}"
        assert GTAG_CONFIG_RE.search(head), f"gtag config is not inside <head> on {path}"
        assert len(GTAG_SRC_RE.findall(html)) == 1, f"duplicate gtag.js bootstrap on {path}"
        assert html.count('include "partials/_analytics.html"') == 0

    @pytest.mark.parametrize("path", PUBLIC_PAGES)
    def test_meta_pixel_stays_intact(self, client: TestClient, path: str):
        html = client.get(path, follow_redirects=True).text
        assert PIXEL_INIT_RE.search(html), f"Meta Pixel init missing on {path}"
        assert len(PIXEL_INIT_RE.findall(html)) == 1, f"duplicate Meta Pixel init on {path}"
        assert PIXEL_ID in html


class TestLeadEvents:
    def test_generate_lead_fires_alongside_meta_lead(self):
        from pathlib import Path

        root = Path(__file__).resolve().parents[1] / "src" / "web" / "templates"
        landing = (root / "landing.html").read_text(encoding="utf-8")
        assert "narjsTrackLead" in landing
        assert "content_name: 'ceo_consult'" in landing
        assert "__narjsCeoLead" in landing
        for name in ("early_access.html", "guide.html", "partials/_free_demo_form.html"):
            text = (root / name).read_text(encoding="utf-8")
            assert "narjsTrackLead" in text, name
        partial = (root / "partials" / "_analytics.html").read_text(encoding="utf-8")
        assert "fbq('track', 'Lead'" in partial
        assert "generate_lead" in partial


class TestSharpenedMetadata:
    def test_zero_click_pages_render_new_titles_and_descriptions(self, client: TestClient):
        cases = {
            "/en/blog/ai-automation-for-saudi-stores": (
                "Saudi Store Automation That Can Run Now | Al Narjis AI Blog",
                "Automate Saudi store product copy, daily replies, and order follow-up.",
            ),
            "/en/blog/ai-customer-service-saudi": (
                "AI Customer Service Agent Saudi Arabia | Al Narjis AI Blog",
                "Arabic AI customer service for Saudi stores: local tone, repeat questions",
            ),
            "/en/consult": (
                "AI Consultant for Saudi Businesses | Al Narjis AI",
                "Describe your Saudi business and get a matching agent plan.",
            ),
            "/en/blog/ai-agents-vs-agency": (
                "AI Agents vs Agency for Saudi Business | Al Narjis AI Blog",
                "Compare AI-agent subscriptions with an agency for Saudi work",
            ),
            "/ar/services/translation": (
                "ترجمة عربي إنجليزي للمواقع والمستندات | النرجس",
                "ترجمة عربي إنجليزي للمواقع والمستندات والتسويق",
            ),
        }
        for path, (title, desc) in cases.items():
            html = client.get(path).text
            assert f"<title>{title}</title>" in html, path
            assert f'<meta name="description" content="{desc}' in html, path
            assert "&lt;title&gt;" not in html
            assert "<title>" in html and "</title>" in html


class TestCspAllowsGa4:
    def test_csp_allows_gtag_and_collect_hosts(self, client: TestClient):
        csp = client.get("/").headers["content-security-policy"]
        assert "https://www.googletagmanager.com" in csp
        assert "https://*.google-analytics.com" in csp
        assert "https://*.analytics.google.com" in csp
        assert "https://connect.facebook.net" in csp
