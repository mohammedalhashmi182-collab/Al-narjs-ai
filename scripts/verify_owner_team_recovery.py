"""Exercise the real owner UI and team worker against a disposable SQLite database.

Run using the project's Python with Playwright and Chromium installed:
    python verify_owner_team.py /path/to/Al-narjs-ai /path/to/new-results
No service outside loopback is needed. No credentials from the host are used.
"""
from __future__ import annotations

import asyncio
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve()
API = "/api/owner/team-workspace"
TITLE = "عينة اختبار داخلية · طلب أسطول"
BRIEF = "جهّز ديمو لأسطول من 6 مركبات في جدة، يجمع موقع الخدمة والموعد المطلوب ليراجعه فريق التشغيل."


def serve(repo: Path, work: Path, port: int, interrupt: bool) -> None:
    import uvicorn
    sys.path.insert(0, str(repo))
    os.chdir(repo)
    from src.main import app
    from src.services import my_team_runner as runner
    from src.services.opportunity_pipeline import open_opportunity, transition

    if interrupt:
        original = runner.process

        async def pause_before_evidence_commit(session, task):
            outcome = await original(session, task)
            if task["role"] == "DEPLOY-IC4":
                (work / "building").touch()
                await asyncio.Event().wait()
            return outcome
        runner.process = pause_before_evidence_commit

    @asynccontextmanager
    async def team_lifespan(application):
        async with owner_application_lifespan(application) as state:
            assert not application.state.scheduler._running
            assert not application.state.queue_worker._running
            if interrupt:
                async with application.state.session_factory.begin() as session:
                    opp = await open_opportunity(session, dedupe_key="acceptance:fleets", source="fixture", title=TITLE)
                    await transition(session, opp, "qualified")
            yield state

    owner_application_lifespan = app.router.lifespan_context
    app.router.lifespan_context = team_lifespan
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)


def wait_until(fn, label, timeout=25):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if fn():
            return
        time.sleep(.15)
    raise AssertionError("Timed out waiting for " + label)


def exercise(repo: Path, results: Path) -> None:
    import httpx
    from playwright.sync_api import sync_playwright

    if results.exists() and any(results.iterdir()):
        raise SystemExit("Choose an empty results directory.")
    results.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="narjis-recovery-") as directory:
        work = Path(directory)
        with socket.socket() as handle:
            handle.bind(("127.0.0.1", 0))
            port = handle.getsockname()[1]
        base = f"http://127.0.0.1:{port}"
        password = secrets.token_urlsafe()
        env = {"PATH": os.environ["PATH"], "PYTHONPATH": str(repo), "PYTHONUTF8":"1",
               "ENVIRONMENT":"test", "OWNER_TEAM_PREVIEW":"true", "SECRET_KEY":secrets.token_urlsafe(), "OWNER_PASSWORD":password,
               "DATABASE_URL":f"sqlite+aiosqlite:///{work}/acceptance.sqlite", "DISABLE_LEGACY_REDIRECT":"true"}
        def launch(mode, log):
            return subprocess.Popen([sys.executable, str(ROOT), "--serve", str(repo), directory,
                                     str(port), mode], env=env, stdout=log, stderr=log)

        with (results/"server.log").open("w") as log, httpx.Client(trust_env=False, timeout=1.5) as http:
            def ready():
                try:
                    return http.get(base + API + "/desk").status_code == 401
                except httpx.TransportError:
                    return False
            server = launch("interrupt", log)
            try:
                wait_until(ready, "first owner server")
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(executable_path=os.environ.get("OWNER_QA_CHROMIUM") or None)
                    ctx = browser.new_context(viewport={"width":1380, "height":900}, locale="ar-SA")
                    server_errors = []
                    ctx.on("response", lambda response: server_errors.append((response.status, response.url))
                           if response.url.startswith(base+"/") and response.status >= 500 else None)
                    ctx.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base+"/") else route.abort())
                    visit = ctx.new_page()
                    visit.goto(base+"/ar/login")
                    visit.locator("#password").fill(password)
                    visit.locator("#loginBtn").click()
                    visit.wait_for_selector("#my-team-desk")
                    assert visit.locator("#pipeline-day").count() == 1
                    visit.goto(base+"/ar/owner/command")
                    visit.get_by_role("link", name="تشغيل فريقي").click()
                    assert visit.locator("[data-operator]").count() == 11
                    form = visit.locator("#mtOrder")
                    form.locator("[name=output]").select_option("demo")
                    form.locator("[name=client]").fill("Wash Out")
                    form.locator("[name=brief]").fill(BRIEF)
                    visit.wait_for_function("document.querySelector('#mtOpportunity').options.length === 2")
                    form.locator("#mtOpportunity").select_option(index=1)
                    with visit.expect_response(lambda res: res.url.endswith(API+"/orders") and res.request.method=="POST") as sent:
                        form.locator("button").click()
                    assert sent.value.ok
                    submitted = sent.value.request.post_data_json
                    case_id = sent.value.json()["case_id"]
                    visit.wait_for_function("location.href.includes('team_order=')")
                    receipt_page = visit.url
                    receipt_path = base+API+"/orders/"+case_id
                    visit.close()
                    wait_until((work/"building").is_file, "handoff inside the second role")
                    before = ctx.request.get(receipt_path).json()
                    assert [(s["role"],s["status"]) for s in before["steps"]] == [("M4","completed"),("DEPLOY-IC4","queued")], before
                    server.kill()
                    server.wait(timeout=8)
                    server = launch("resume", log)
                    wait_until(ready, "restarted owner server")
                    wait_until(lambda: any(s["preview_id"] for s in ctx.request.get(receipt_path).json()["steps"]),
                               "quality-reviewed preview")
                    replay = ctx.request.post(base+API+"/orders", data=submitted)
                    assert replay.ok and replay.json()["case_id"] == case_id
                    result = ctx.request.get(receipt_path).json()
                    assert [s["role"] for s in result["steps"]] == ["M4","DEPLOY-IC4","IC6"]
                    assert all(s["status"]=="completed" and s["evidence"] for s in result["steps"])
                    desk = ctx.request.get(base+API+"/desk").json()
                    assert len(desk["recent_orders"]) == len(desk["outbox"]) == 1
                    assert result["opportunity"]["state"] == "qualified"
                    visit = ctx.new_page()
                    visit.set_viewport_size({"width":390, "height":844})
                    visit.goto(receipt_page)
                    visit.locator("#mtCaseSteps li:nth-child(3)").wait_for()
                    assert visit.locator("#mtCaseOpportunity").inner_text().startswith("الفرصة")
                    assert not visit.locator("#mtCase").evaluate("(e) => e.scrollWidth > e.clientWidth + 1")
                    with ctx.expect_page() as popup:
                        visit.locator("#mtCaseSteps a").click()
                    demo = popup.value
                    demo.wait_for_selector("#choices button")
                    for _ in range(4):
                        demo.locator("#choices button").first.click()
                    assert demo.locator("#outcome").is_visible()
                    with demo.expect_download() as download:
                        demo.locator("#download").click()
                    summary_path = results/"fleet-summary.json"
                    download.value.save_as(summary_path)
                    summary = json.loads(summary_path.read_text())
                    assert summary["sent"] is False and summary["confirmed_booking"] is False
                    output_id = result["steps"][-1]["preview_id"]
                    resp = ctx.request.get(base+API+"/offers/"+output_id+"?download=true")
                    assert resp.ok and "attachment" in resp.headers["content-disposition"]
                    (results/"Wash-Out.html").write_bytes(resp.body())
                    assert http.get(base+API+"/offers/"+output_id).status_code == 401
                    assert http.get(receipt_path).status_code == 401
                    visit.set_viewport_size({"width":1380, "height":900})
                    visit.goto(receipt_page.replace("/ar/agents", "/en/agents"))
                    visit.locator("#mtCaseSteps li:nth-child(3)").wait_for()
                    assert visit.locator("#mtCaseTitle").inner_text() == "Track an order"
                    assert not visit.locator("#mtCase").evaluate("(e) => e.scrollWidth > e.clientWidth + 1")
                    assert not server_errors, server_errors
                    browser.close()
                with sqlite3.connect(work/"acceptance.sqlite") as db:
                    assert db.execute("SELECT COUNT(*) FROM payments").fetchone() == (0,)
                    assert db.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'team_workspace.owner_sent'").fetchone() == (0,)
                proof = {"environment":"sandbox", "market_data":"synthetic", "storage":"SQLite file", "team_roles":11,
                         "before_process_stop":before["steps"], "after_restart":result, "same_case_on_replay":True,
                         "order_count":1, "reviewed_output_count":1, "anonymous_receipt_status":401,
                         "anonymous_preview_status":401, "external_send":False, "payment_created":False,
                         "viewports":["390x844 ar","1380x900 en"]}
                (results/"receipt.json").write_text(json.dumps(proof, ensure_ascii=False, indent=2))
                print("PASS: browser submitted, tab closed, server killed before second role committed, restarted, one reviewed output, replay stable, private access enforced.")
            finally:
                if server.poll() is None:
                    server.terminate()
                    try:
                        server.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        server.kill()
                        server.wait()


if __name__ == "__main__":
    if len(sys.argv) == 6 and sys.argv[1] == "--serve":
        serve(Path(sys.argv[2]), Path(sys.argv[3]), int(sys.argv[4]), sys.argv[5] == "interrupt")
    elif len(sys.argv) == 3:
        exercise(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
    else:
        raise SystemExit(__doc__)
