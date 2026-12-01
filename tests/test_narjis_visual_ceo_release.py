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
@pytest.mark.parametrize("lang,width", [("ar", 390), ("en", 1280)])
def test_ceo_interactive_preview_in_real_browser(lang, width, monkeypatch):
    """A real consultation and team stream; only the external model is stubbed."""
    import json
    import os
    from types import SimpleNamespace
    from urllib.parse import urlsplit

    from playwright.sync_api import expect, sync_playwright
    from src.main import app
    from src.utils.rate_limit import team_run_limiter

    class PreviewProvider:
        _clients = {"gemini": object()}

        async def complete_with_fallback(self, chain, request):
            if "Virtual CEO" in (request.system_prompt or ""):
                return SimpleNamespace(content=json.dumps({
                    "agents": ["customer_manager", "sales_closer"],
                    "diagnosis_ar": "متابعة عروض المعرض", "diagnosis_en": "Showroom follow-up",
                }))
            return SimpleNamespace(content="A sample from the assigned team.")

    is_ar = lang == "ar"
    problem = ("معرض أثاث يحتاج متابعة عروض الأسعار بعد يومين مع 3 موظفين" if is_ar
               else "Our showroom needs quote follow-up after 2 days, with 3 reps.")
    consults, teams, errors = [], [], []
    with TestClient(app) as client, sync_playwright() as pw:
        monkeypatch.setattr(app.state, "model_provider", PreviewProvider())
        team_run_limiter.reset()
        browser = pw.chromium.launch(executable_path=os.environ.get("BROWSER_EXECUTABLE_PATH"))
        context = browser.new_context(viewport={"width": width, "height": 844}, reduced_motion="reduce")

        def serve(route):
            req = route.request
            url = urlsplit(req.url)
            if url.netloc != "testserver":
                return route.abort()
            if url.path == "/api/ceo/consult":
                consults.append(req.post_data_json["problem"])
            if url.path == "/api/ceo/team-run":
                teams.append(req.post_data_json["agents"])
            response = client.request(req.method, url.path, content=req.post_data_buffer,
                                      headers={"content-type": req.headers.get("content-type", "application/json")})
            route.fulfill(status=response.status_code, body=response.content,
                          content_type=response.headers.get("content-type", "text/plain"))

        context.route("**/*", serve)
        page = context.new_page()
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.goto(f"http://testserver/{lang}/home")
        page.locator("#cookieReject").click()
        field = page.locator("#ngHeroProblem")
        field.fill(problem)
        field.press("Enter")
        preview = page.locator(".ngc-preview")
        expect(preview.locator("details textarea")).to_have_value("A sample from the assigned team.")
        assert teams == [["customer_manager", "sales_closer"]]
        visible_rows = preview.locator("li:visible")
        expect(visible_rows).to_have_count(2)
        visible_rows.first.locator("select").select_option(index=2)
        visible_rows.first.get_by_role("button").click()
        expect(visible_rows).to_have_count(1)
        preview.get_by_role("checkbox").check()
        expect(visible_rows).to_have_count(3)
        expect(visible_rows.first.locator("select")).to_have_value("موظف 3" if is_ar else "Rep 3")
        field.fill("وريني الديمو" if is_ar else "show me the demo")
        field.press("Enter")
        assert consults == [problem]
        page.reload()
        expect(preview.locator("details textarea")).to_have_value("A sample from the assigned team.")
        assert len(teams) == 1
        field.fill("خلها بعد 5 أيام" if is_ar else "Change to 5 days")
        field.press("Enter")
        expect(preview.get_by_role("spinbutton")).to_have_value("5")
        assert problem in consults[-1]
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
        assert not errors
        context.close()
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

    from playwright.sync_api import expect, sync_playwright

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
        assert paths == ["top", "services", "team", "how", "integrations", "pricing"]
        motion = page.locator("#agGlassMotion")
        glow = page.locator(".ag-glass-refraction")
        if reduce == "reduce":
            expect(motion).to_be_hidden()
            expect(glow).to_have_css("animation-name", "none")
        else:
            expect(motion).to_be_visible()
            expect(glow).to_have_css("animation-iteration-count", "infinite")
            motion.focus()
            motion.press("Enter")
            expect(motion).to_have_attribute("aria-pressed", "true")
            expect(glow).to_have_css("animation-play-state", "paused")
            motion.press("Space")
            expect(motion).to_have_attribute("aria-pressed", "false")
            expect(glow).to_have_css("animation-play-state", "running")
            page.wait_for_timeout(3150)  # past the old all-sections timer
            section = page.locator("#how .rv").first
            assert section.evaluate("(el) => !el.classList.contains('in')")
            expect(section).to_have_css("opacity", "1")
            page.evaluate("window.scrollTo({top:document.querySelector('#how').offsetTop-130,behavior:'instant'})")
            page.wait_for_function("document.querySelector('#how .rv').classList.contains('in')")
            expect(glow).to_have_css("animation-play-state", "paused")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
        assert page.evaluate("location.pathname") == f"/{lang}/home"
        assert not errors, errors
        browser.close()
