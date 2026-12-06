"""Installable app (PWA): one manifest, a root-scoped service worker that never
caches live data, an offline page, and the install script on shared layouts."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from src.main import app

STATIC = Path("src/web/static")
TEMPLATES = Path("src/web/templates")
PWA_TAG = '<script src="/static/js/narjis-pwa.js?v=20261206" defer></script>'


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def manifest():
    return json.loads((STATIC / "site.webmanifest").read_text(encoding="utf-8"))


def test_manifest_is_installable(client, manifest):
    assert manifest["id"] == "/"
    assert manifest["scope"] == "/"
    assert manifest["display"] == "standalone"
    assert manifest["lang"] == "ar" and manifest["dir"] == "rtl"
    sizes = {icon["sizes"] for icon in manifest["icons"] if icon["type"] == "image/png"}
    assert {"192x192", "512x512"} <= sizes
    for icon in manifest["icons"]:
        r = client.get(icon["src"])
        assert r.status_code == 200, icon["src"]
        assert r.content.startswith(b"\x89PNG"), icon["src"]


def test_manifest_start_url_and_shortcuts_resolve(client, manifest):
    for url in [manifest["start_url"]] + [s["url"] for s in manifest["shortcuts"]]:
        assert client.get(url, follow_redirects=False).status_code == 200, url


def test_manifest_is_revalidated_not_pinned(client):
    r = client.get("/static/site.webmanifest")
    assert r.status_code == 200
    assert "immutable" not in r.headers["cache-control"]
    assert "must-revalidate" in r.headers["cache-control"]


def test_one_manifest_only():
    assert not (STATIC / "brand/approved-2026-11-27/glass.webmanifest").exists()
    landing = (TEMPLATES / "landing.html").read_text(encoding="utf-8")
    assert 'rel="manifest" href="/static/site.webmanifest' in landing
    assert "glass.webmanifest" not in landing


def test_service_worker_served_from_root(client):
    r = client.get("/sw.js")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/javascript")
    assert r.headers["cache-control"] == "no-cache"
    assert "set-cookie" not in r.headers
    assert "var KILL = false;" in r.text


def test_service_worker_only_touches_page_loads():
    sw = (STATIC / "sw.js").read_text(encoding="utf-8")
    # Live data is never stored: only navigations are intercepted, and the only
    # cached response is the offline page.
    assert "request.mode !== 'navigate'" in sw
    assert "request.method !== 'GET'" in sw
    assert sw.count("cache.add(") == 1 and "cache.put(" not in sw and "addAll(" not in sw
    assert "OFFLINE_URL = '/static/offline.html'" in sw


def test_service_worker_not_in_sitemap_or_redirected(client):
    assert "sw.js" not in client.get("/sitemap.xml").text
    assert "offline.html" not in client.get("/sitemap.xml").text


def test_offline_page_has_required_contacts(client):
    r = client.get("/static/offline.html")
    assert r.status_code == 200
    html = r.text
    assert 'name="robots" content="noindex,nofollow"' in html
    assert 'href="/ar/voice"' in html
    assert "mailto:AlNarjisai@gmail.com" in html
    assert 'href="/ar/privacy"' in html and 'href="/ar/data-deletion"' in html
    assert 'href="#"' not in html
    for path in ("/ar/voice", "/ar/privacy", "/ar/data-deletion"):
        assert client.get(path, follow_redirects=False).status_code == 200, path


@pytest.mark.parametrize(
    "template",
    ["landing.html", "base.html", "partials/_simple_page.html", "partials/_seo.html"],
)
def test_install_script_on_shared_layouts(template):
    assert PWA_TAG in (TEMPLATES / template).read_text(encoding="utf-8")


def test_landing_install_button_always_visible(client):
    for path in ("/ar/home", "/en/home"):
        html = client.get(path).text
        assert PWA_TAG in html
        assert "<button type=\"button\" data-pwa-install" in html
        assert "hidden data-pwa-install" not in html
    assert "ثبّت التطبيق" in client.get("/ar/home").text
    assert "Install the app" in client.get("/en/home").text
