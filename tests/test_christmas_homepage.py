"""Seasonal Christmas layer on the public homepage.

The overlay is gated by html[data-season="christmas"]. Removing that attribute
must leave prices, analytics, and the rest of the landing page intact.
"""

from pathlib import Path

from fastapi.testclient import TestClient

from src.main import app

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src" / "web" / "static"
LANDING = ROOT / "src" / "web" / "templates" / "landing.html"


def test_christmas_assets_are_in_static() -> None:
    assert (STATIC / "css" / "christmas-theme.css").is_file()
    assert (STATIC / "js" / "christmas-theme.js").is_file()
    assert (STATIC / "season" / "alnarjis-avatar-christmas.png").is_file()
    assert (STATIC / "season" / "alnarjis-santa-nai-web.mp4").is_file()
    assert (STATIC / "season" / "santa-nai-poster.jpg").is_file()
    assert not (STATIC / "season" / "alnarjis-santa-nai-final.mp4").exists()


def test_homepage_enables_christmas_theme_and_santa_video() -> None:
    html = LANDING.read_text(encoding="utf-8")
    assert 'data-season="christmas"' in html
    assert "/static/css/christmas-theme.css" in html
    assert "/static/js/christmas-theme.js" in html
    assert 'src="/static/season/alnarjis-santa-nai-web.mp4' in html
    assert "santa-nai-poster.jpg" in html
    assert "autoplay loop muted playsinline preload=\"metadata\"" in html
    css = (STATIC / "css" / "christmas-theme.css").read_text(encoding="utf-8")
    assert 'html[data-season="christmas"]' in css
    assert "prefers-reduced-motion: reduce" in css
    assert "pointer-events: none" in css
    js = (STATIC / "js" / "christmas-theme.js").read_text(encoding="utf-8")
    assert "NarjisSeason" in js
    assert "disable" in js


def test_rendered_homepage_keeps_analytics_prices_and_serves_season_media() -> None:
    with TestClient(app) as client:
        home = client.get("/ar/home")
        assert home.status_code == 200
        text = home.text
        assert 'data-season="christmas"' in text
        assert "G-2GDNF3WEP5" in text
        assert "399" in text and "790" in text
        assert "1,490" in text or "1490" in text
        video = client.get("/static/season/alnarjis-santa-nai-web.mp4")
        poster = client.get("/static/season/santa-nai-poster.jpg")
        avatar = client.get("/static/season/alnarjis-avatar-christmas.png")
        css = client.get("/static/css/christmas-theme.css")
        js = client.get("/static/js/christmas-theme.js")
        assert video.status_code == 200
        assert poster.status_code == 200
        assert avatar.status_code == 200
        assert css.status_code == 200
        assert js.status_code == 200
        assert "NarjisSeason" in js.text
