"""«عبد الكريم» cloud Owner Panel: unified name, approved NAi identity, desktop/PWA install,
and the 11-role elite internal team."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.main import app

ROOT = Path(__file__).resolve().parent.parent
PAGES = ("/owner", "/owner/os", "/owner/command")


@pytest.fixture(scope="module")
def owner():
    with TestClient(app) as c:
        c.post("/login", json={"password": "test-owner-password-not-for-production"})
        yield c


@pytest.mark.parametrize("path", PAGES)
def test_owner_pages_are_named_abdulkarim_and_installable(owner, path):
    r = owner.get(path)
    assert r.status_code == 200, path
    html = r.text
    assert re.search(r"<title>\s*عبد الكريم — النرجس للذكاء الاصطناعي\s*</title>", html), path
    assert "عبد الكريم • لوحة القيادة والفريق" in html
    assert 'rel="manifest" href="/static/owner.webmanifest' in html
    assert 'name="apple-mobile-web-app-title" content="عبد الكريم"' in html
    assert "/static/brand/approved-2026-11-27/" in html
    assert 'dir="rtl"' in html
    assert "/static/css/owner-abdulkarim.css" in html


def test_owner_requires_login():
    with TestClient(app) as c:
        r = c.get("/owner", follow_redirects=False)
        assert r.status_code in (302, 303, 307)


def test_owner_manifest_is_a_standalone_desktop_app(owner):
    r = owner.get("/static/owner.webmanifest")
    assert r.status_code == 200
    m = json.loads(r.text)
    assert m["short_name"] == "عبد الكريم" and m["start_url"] == "/owner"
    assert m["display"] == "standalone" and m["dir"] == "rtl"
    sizes = {i["sizes"] for i in m["icons"]}
    assert {"192x192", "512x512"} <= sizes
    for icon in m["icons"] + [{"src": "/static/brand/approved-2026-11-27/apple-touch-icon.png"}]:
        assert owner.get(icon["src"]).status_code == 200, icon["src"]
    css = owner.get("/static/css/owner-abdulkarim.css")
    assert css.status_code == 200 and "#F7F6FD" in css.text
    assert not re.search(r"orange|#f97316|#ea580c|#ff7050|#ff5a36", css.text, re.I)


def test_eleven_internal_roles_cover_the_elite_team():
    from src.services.owner_team_center import role_cards

    cards = role_cards()
    assert len(cards) == 11
    for c in cards:
        assert c.get("elite_track_ar") and c.get("elite_track_en"), c.get("ar")
        assert len(c.get("skills_ar") or []) >= 2
        assert c.get("deliverables_ar") and c.get("quality_standards_ar")
    tracks = " ".join(c["elite_track_ar"] for c in cards)
    for needed in ("باحثو الذكاء الاصطناعي", "مطورون", "مهندسو IT", "أقوى البائعين", "صيادو الفرص", "المبتكرون"):
        assert needed in tracks, needed
    from src.services import my_team_roles

    team = my_team_roles.elite_team()
    assert len(team) == 11 and all(t["id"] for t in team)


def test_role_cards_show_elite_track(owner):
    html = owner.get("/owner").text
    assert "mt-elite" in html and "صيادو الفرص" in html


@pytest.mark.parametrize("path", PAGES)
def test_owner_pages_install_as_abdulkarim_not_the_public_site_app(owner, path):
    """The browser uses the FIRST manifest link; it must be the «عبد الكريم» one."""
    html = owner.get(path).text
    links = re.findall(r'<link rel="manifest" href="([^"]+)"', html)
    assert links, path
    assert links[0].startswith("/static/owner.webmanifest"), (path, links)
    assert not any("site.webmanifest" in link for link in links), (path, links)


def test_public_pages_keep_the_site_manifest():
    with TestClient(app) as c:
        html = c.get("/ar/home").text
    links = re.findall(r'<link rel="manifest" href="([^"]+)"', html)
    assert links and all("site.webmanifest" in link for link in links), links
