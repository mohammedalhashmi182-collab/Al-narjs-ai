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
OLD_PAGES = ("/owner/os", "/owner/command", "/owner/classic", "/owner/studio")


@pytest.fixture(scope="module")
def owner():
    with TestClient(app) as c:
        c.post("/login", json={"password": "test-owner-password-not-for-production"})
        yield c


def test_owner_panel_is_named_abdulkarim_and_installable(owner):
    r = owner.get("/owner")
    assert r.status_code == 200
    html = r.text
    assert re.search(r"<title>\s*عبد الكريم — النرجس للذكاء الاصطناعي\s*</title>", html)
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


def test_owner_panel_installs_as_abdulkarim_not_the_public_site_app(owner):
    """The browser uses the FIRST manifest link; it must be the «عبد الكريم» one."""
    html = owner.get("/owner").text
    links = re.findall(r'<link rel="manifest" href="([^"]+)"', html)
    assert links
    assert links[0].startswith("/static/owner.webmanifest"), links
    assert not any("site.webmanifest" in link for link in links), links


def test_public_pages_keep_the_site_manifest():
    with TestClient(app) as c:
        html = c.get("/ar/home").text
    links = re.findall(r'<link rel="manifest" href="([^"]+)"', html)
    assert links and all("site.webmanifest" in link for link in links), links


OLD_COPY = ("أنت تراجع وترسل", "اعتمد وأرسل", "يرسل بموافقتك فقط", "الفريق السبعة")


def test_old_owner_addresses_forward_to_the_one_panel(owner):
    for path in OLD_PAGES:
        for prefix in ("", "/ar", "/en"):
            r = owner.get(prefix + path, follow_redirects=False)
            assert r.status_code == 302, (prefix + path, r.status_code)
            assert r.headers["location"] == prefix + "/owner", (prefix + path, r.headers["location"])


def test_old_owner_addresses_still_require_login():
    with TestClient(app) as c:
        for path in OLD_PAGES:
            r = c.get(path, follow_redirects=False)
            assert r.status_code in (302, 303, 307) and "/login" in r.headers["location"], path


def test_panel_shows_charter_delegation_matrix_and_eleven_deep_roles(owner):
    from src.services.owner_team_center import role_cards

    html = owner.get("/owner").text
    assert "عبد الكريم" in html
    assert "ميثاق عبد الكريم التنفيذي" in html and 'id="charter-body"' in html
    assert "مصفوفة التفويض" in html and 'id="delegation"' in html
    assert len(re.findall(r'data-delegate="', html)) == 11
    roles = re.findall(r'data-internal-role="([^"]+)"', html)
    assert len(roles) == 11 and set(roles) == {c["id"] for c in role_cards()}
    for label in ("الغرض من شغله", "تخصصه الدقيق", "أقوى مهاراته"):
        assert html.count(label) == 11, label
    for card in role_cards():
        assert len(card["skills_ar"]) >= 5, card["id"]
        assert card["purpose_ar"] in html and card["specialization_ar"] in html
        for skill in card["skills_ar"]:
            assert skill in html, (card["id"], skill)
    for phrase in OLD_COPY:
        assert phrase not in html, phrase


def test_panel_is_private_and_never_lists_the_public_customer_agents(owner):
    html = owner.get("/owner").text
    assert 'id="ocProviders"' not in html and 'id="ocRows"' not in html
    assert not re.search(r'href="/(?:agents|company)(?:[/?#"]|$)', html)
    assert "data-specialist-role" not in html
