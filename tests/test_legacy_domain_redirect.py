"""Leftover hosts (karmaai.online and *.onrender.com) 301 to https://alnarjisai.com."""
from fastapi.testclient import TestClient

from src.config.settings import settings
from src.main import app
from src.services.public_status import status_host_home


def test_old_domain_redirects_with_path_and_query(monkeypatch):
    monkeypatch.setattr(settings, "domain", "alnarjisai.com")
    with TestClient(app, follow_redirects=False) as client:
        for host in ("karmaai.online", "www.karmaai.online", "n9.karmaai.online", "KarmaAI.online:443"):
            r = client.get("/ar/pricing?plan=team&src=ad", headers={"Host": host})
            assert r.status_code == 301, host
            assert r.headers["location"] == "https://alnarjisai.com/ar/pricing?plan=team&src=ad"

        head = client.head("/", headers={"Host": "karmaai.online"})
        assert head.status_code == 301
        assert head.headers["location"] == "https://alnarjisai.com/"

        encoded = client.get("/ar/%D9%85%D8%AF", headers={"Host": "www.karmaai.online"})
        assert encoded.headers["location"] == "https://alnarjisai.com/ar/%D9%85%D8%AF"

        # Plain http on the old host goes straight to the new https origin.
        hop = client.get("/ar/home", headers={"Host": "karmaai.online", "X-Forwarded-Proto": "http"})
        assert hop.headers["location"] == "https://alnarjisai.com/ar/home"


def test_old_domain_keeps_health_webhooks_and_posts(monkeypatch):
    monkeypatch.setattr(settings, "domain", "alnarjisai.com")
    with TestClient(app, follow_redirects=False) as client:
        assert client.get("/health", headers={"Host": "karmaai.online"}).status_code == 200
        hook = client.get("/webhooks/stores/salla/callback", headers={"Host": "karmaai.online"})
        assert hook.status_code != 301
        post = client.post("/api/consult", json={}, headers={"Host": "karmaai.online"})
        assert post.status_code != 301




def test_render_fallback_host_redirects_with_path_and_query(monkeypatch):
    monkeypatch.setattr(settings, "domain", "alnarjisai.com")
    with TestClient(app, follow_redirects=False) as client:
        for host in (
            "al-narjs-ai-1.onrender.com",
            "al-narjs-ai-1-pr-12.onrender.com",
            "al-narjs-ai-1.onrender.com:443",
        ):
            r = client.get("/ar/pricing?plan=team&src=ad", headers={"Host": host})
            assert r.status_code == 301, host
            assert r.headers["location"] == "https://alnarjisai.com/ar/pricing?plan=team&src=ad"

        head = client.head("/", headers={"Host": "al-narjs-ai-1.onrender.com"})
        assert head.status_code == 301
        assert head.headers["location"] == "https://alnarjisai.com/"

        encoded = client.get("/ar/%D9%85%D8%AF", headers={"Host": "al-narjs-ai-1.onrender.com"})
        assert encoded.headers["location"] == "https://alnarjisai.com/ar/%D9%85%D8%AF"

        hop = client.get(
            "/ar/home",
            headers={"Host": "al-narjs-ai-1.onrender.com", "X-Forwarded-Proto": "http"},
        )
        assert hop.headers["location"] == "https://alnarjisai.com/ar/home"


def test_render_fallback_host_keeps_health_webhooks_and_posts(monkeypatch):
    monkeypatch.setattr(settings, "domain", "alnarjisai.com")
    with TestClient(app, follow_redirects=False) as client:
        host = {"Host": "al-narjs-ai-1.onrender.com"}
        assert client.get("/health", headers=host).status_code == 200
        hook = client.get("/webhooks/stores/salla/callback", headers=host)
        assert hook.status_code != 301
        telegram = client.post("/webhooks/telegram", json={}, headers=host)
        assert telegram.status_code != 301
        moyasar = client.post("/webhooks/moyasar", json={}, headers=host)
        assert moyasar.status_code != 301
        post = client.post("/api/consult", json={}, headers=host)
        assert post.status_code != 301


def test_new_domain_and_other_hosts_are_not_redirected(monkeypatch):
    monkeypatch.setattr(settings, "domain", "alnarjisai.com")
    with TestClient(app, follow_redirects=False) as client:
        for host in ("alnarjisai.com", "notkarmaai.online", "karmaai.online.evil.example", "al-narjs-ai-1.onrender.com.evil.example", "notonrender.com"):
            r = client.get("/ar/home", headers={"Host": host})
            assert r.status_code == 200, host


def test_old_domain_redirects_even_when_domain_setting_is_still_legacy(monkeypatch):
    """DOMAIN=karmaai.online used to serve the old host. That was the duplicate."""
    monkeypatch.setattr(settings, "domain", "karmaai.online")
    with TestClient(app, follow_redirects=False) as client:
        r = client.get("/ar/home?src=ad", headers={"Host": "karmaai.online"})
        assert r.status_code == 301
        assert r.headers["location"] == "https://alnarjisai.com/ar/home?src=ad"
        render = client.get("/ar/home", headers={"Host": "al-narjs-ai-1.onrender.com"})
        assert render.status_code == 301
        assert render.headers["location"] == "https://alnarjisai.com/ar/home"


def test_www_apex_redirects_with_path_and_query(monkeypatch):
    monkeypatch.setattr(settings, "domain", "alnarjisai.com")
    with TestClient(app, follow_redirects=False) as client:
        for host in ("www.alnarjisai.com", "WWW.AlNarjisAI.com:443"):
            page = client.get("/ar/pricing?plan=team", headers={"Host": host})
            assert page.status_code == 301, host
            assert page.headers["location"] == "https://alnarjisai.com/ar/pricing?plan=team"
        head = client.head("/en/home", headers={"Host": "www.alnarjisai.com"})
        assert head.status_code == 301
        assert head.headers["location"] == "https://alnarjisai.com/en/home"
        # The apex itself is not redirected.
        apex = client.get("/ar/home", headers={"Host": "alnarjisai.com"})
        assert apex.status_code == 200


def test_disable_legacy_redirect_still_sends_public_hosts_to_the_apex(monkeypatch):
    monkeypatch.setattr(settings, "domain", "alnarjisai.com")
    monkeypatch.setenv("DISABLE_LEGACY_REDIRECT", "1")
    with TestClient(app, follow_redirects=False) as client:
        old = client.get("/ar/home?x=1", headers={"Host": "www.karmaai.online"})
        assert old.status_code == 301
        assert old.headers["location"] == "https://alnarjisai.com/ar/home?x=1"
        www = client.get("/en/pricing", headers={"Host": "www.alnarjisai.com"})
        assert www.status_code == 301
        assert www.headers["location"] == "https://alnarjisai.com/en/pricing"


def test_disable_legacy_redirect_serves_the_render_preview(monkeypatch):
    monkeypatch.setattr(settings, "domain", "alnarjisai.com")
    host = {"Host": "alnarjis-preview-pr200.onrender.com"}
    for value in ("1", "true", "TRUE"):
        monkeypatch.setenv("DISABLE_LEGACY_REDIRECT", value)
        with TestClient(app, follow_redirects=False) as client:
            page = client.get("/ar/home", headers=host)
            assert page.status_code == 200, value
            assert page.headers.get("location") is None


def test_disable_legacy_redirect_ignores_other_values(monkeypatch):
    monkeypatch.setattr(settings, "domain", "alnarjisai.com")
    host = {"Host": "alnarjis-preview-pr200.onrender.com"}
    for value in ("", "0", "false", "yes"):
        monkeypatch.setenv("DISABLE_LEGACY_REDIRECT", value)
        with TestClient(app, follow_redirects=False) as client:
            page = client.get("/ar/home", headers=host)
            assert page.status_code == 301, value
            assert page.headers["location"] == "https://alnarjisai.com/ar/home"


def test_status_host_opens_the_status_page_and_old_status_host_redirects(monkeypatch):
    assert status_host_home("status.alnarjisai.com", "/") == "/ar/status"
    assert status_host_home("status.karmaai.online", "/en") is None
    monkeypatch.setattr(settings, "domain", "alnarjisai.com")
    with TestClient(app, follow_redirects=False) as client:
        r = client.get("/en", headers={"Host": "status.karmaai.online"})
        assert r.status_code == 301
        assert r.headers["location"] == "https://alnarjisai.com/en"


# The previous domain may appear ONLY in the redirect logic (src/main.py) and
# in this redirect test. Anywhere else in the repository it is a regression.
_LEGACY_NAME_ALLOWED = {"src/main.py", "tests/test_legacy_domain_redirect.py"}
_LEGACY_SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", ".pytest_cache"}


def test_previous_domain_appears_only_in_redirect_logic():
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    pattern = re.compile(r"karma[\s_-]*ai", re.I)
    hits = []
    for path in root.rglob("*"):
        if not path.is_file() or _LEGACY_SKIP_DIRS.intersection(path.relative_to(root).parts):
            continue
        rel = path.relative_to(root).as_posix()
        if rel in _LEGACY_NAME_ALLOWED:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if pattern.search(text):
            hits.append(rel)
    assert hits == []
