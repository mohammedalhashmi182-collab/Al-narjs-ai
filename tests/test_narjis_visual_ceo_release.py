"""NARJIS premium release: browser-entry and zero-cost visual preview guards.

Focused tests intentionally do not call Gemini or paid API providers.
"""
from __future__ import annotations

from pathlib import Path
import shutil
import subprocess

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "web"






def test_owner_console_retains_real_metrics_and_links():
    owner = (WEB / "templates" / "company.html").read_text(encoding="utf-8")
    assert 'class="ng-owner-hero"' in owner
    assert 'id="kpi-revenue"' in owner
    assert 'id="kpi-leads"' in owner
    assert 'id="rev-verified"' in owner
    assert 'href="/acquisition"' in owner
    assert 'href="/executions"' in owner
    assert "narjis-owner-next" in owner


def test_new_client_script_parses_in_node():
    if not shutil.which("node"):
        pytest.skip("Node.js is not installed")
    script = WEB / "static" / "js" / "narjis-client-workspace.js"
    check = subprocess.run(
        ["node", "--check", str(script)],
        capture_output=True,
        text=True,
        timeout=12,
        check=False,
    )
    assert check.returncode == 0, check.stderr


@pytest.mark.skipif(
    __import__("os").environ.get("RUN_BROWSER_TESTS") != "1",
    reason="requires Chromium in GitHub Actions",
)
@pytest.mark.parametrize(
    "lang,width,problem",
    [
        ("ar", 390, "عندي عيادة وأحتاج تنظيم مواعيد المرضى واستفساراتهم اليومية"),
        ("en", 1280, "I run an online store and want to follow up customer carts and orders"),
    ],
)
def test_ceo_visual_blueprint_in_real_browser(lang, width, problem):
    """End-to-end diagnosis display with deterministic, no-cost mock CEO response."""
    import json
    import os
    from urllib.parse import urlsplit

    from fastapi.testclient import TestClient
    from playwright.sync_api import sync_playwright

    from src.main import app

    response = {
        "diagnosis_ar": "نحتاج ترتيب الاستفسارات والمتابعة وتوزيع مهام الفريق.",
        "diagnosis_en": "The business needs enquiry triage and reliable follow-up.",
        "agent_count": 1,
        "agents": [{
            "no": "02", "slug": "sales", "title_ar": "وكيل المبيعات",
            "title_en": "Sales agent", "why_ar": "تأهيل الاستفسارات",
            "why_en": "Qualify enquiries",
        }],
        "plan": {
            "key": "bidaya", "name": "البداية", "name_en": "Starter",
            "monthly_price": 790, "price": 790,
            "total_halalas": 79000, "addons": 0,
        },
        "cta": {"subscribe": "/portal"},
        "offer": True,
    }
    with TestClient(app) as client, sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("BROWSER_EXECUTABLE_PATH"))
        ctx = browser.new_context(
            viewport={"width": width, "height": 844},
            reduced_motion="reduce",
            accept_downloads=True,
        )

        def serve(route):
            parsed = urlsplit(route.request.url)
            if parsed.path == "/api/ceo/consult":
                route.fulfill(status=200, content_type="application/json", body=json.dumps(response))
                return
            r = client.request(
                route.request.method,
                parsed.path + ("?" + parsed.query if parsed.query else ""),
                content=route.request.post_data_buffer,
            )
            route.fulfill(status=r.status_code, body=r.content,
                          headers={"content-type": r.headers.get("content-type", "text/plain")})

        ctx.route("**/*", lambda route: route.abort())
        ctx.route("http://testserver/**", serve)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.goto(f"http://testserver/{lang}/home")
        assert page.locator("#ngHeroForm").is_visible()
        assert page.locator("#ceoWorkspace").count() == 0
        page.locator("#ngHeroProblem").fill(problem)
        page.locator("#ngHeroForm button[type=submit]").click()
        offer = page.locator("#ngcThread .ngc-offer")
        offer.wait_for(timeout=12000)
        text = offer.inner_text()
        assert "790" in text
        if lang == "ar":
            assert "وكيل المبيعات" in text
            assert "ترتيب الاستفسارات" in text
        else:
            assert "Sales agent" in text
            assert "enquiry triage" in text
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
        assert not errors, errors
        ctx.close()
        browser.close()


@pytest.mark.skipif(
    __import__("os").environ.get("RUN_BROWSER_TESTS") != "1",
    reason="requires Chromium in GitHub Actions",
)
@pytest.mark.parametrize("lang,width,reduce", [
    ("ar", 390, "no-preference"),
    ("en", 1280, "no-preference"),
    ("ar", 390, "reduce"),
])
def test_crystal_motion_scroll_and_keyboard_pause(lang, width, reduce):
    import os
    from urllib.parse import urlsplit

    from playwright.sync_api import sync_playwright

    from src.main import app

    with TestClient(app) as client, sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("BROWSER_EXECUTABLE_PATH"))
        ctx = browser.new_context(viewport={"width": width, "height": 844}, reduced_motion=reduce)

        def serve(route):
            parsed = urlsplit(route.request.url)
            if parsed.netloc != "testserver" or route.request.method != "GET":
                return route.abort()
            resp = client.get(parsed.path + ("?" + parsed.query if parsed.query else ""))
            route.fulfill(status=resp.status_code, body=resp.content,
                          content_type=resp.headers.get("content-type", "text/plain"))

        ctx.route("**/*", serve)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        assert page.goto(f"http://testserver/{lang}/home").status == 200
        paths = page.locator("main > section[id]").evaluate_all("(els) => els.slice(0,6).map(e => e.id)")
        assert paths == ["start-ceo", "platform", "agents", "workflow", "integrations", "security"]
        assert page.locator("#agGlassMotion").count() == 0
        assert page.locator("#how").count() == 0
        assert page.locator("#ceoWorkspace").count() == 0
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
        assert page.evaluate("location.pathname") == f"/{lang}/home"
        assert not errors, errors
        browser.close()
