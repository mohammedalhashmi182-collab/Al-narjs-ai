"""Offline checks for the studio's draft handoffs. No provider is contacted."""

import os
import shutil
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import pytest
from playwright.sync_api import expect, sync_playwright
from src.main import _owner_studio
from starlette.requests import Request

STUDIO = Path(__file__).resolve().parents[1] / "src/web/static/js/narjis-owner-studio.js"


@pytest.fixture(scope="module")
def browser():
    binary = os.getenv("BROWSER_EXECUTABLE_PATH") or shutil.which("chromium")
    if not binary and os.getenv("RUN_BROWSER_TESTS") != "1":
        pytest.skip("Chromium is required")
    with sync_playwright() as p:
        chrome = p.chromium.launch(executable_path=binary)
        yield chrome
        chrome.close()


@pytest.fixture
def desk(browser):
    page = browser.new_page()
    page.set_default_timeout(4000)
    page.route("**/*", lambda route: route.abort())

    def open_desk(channel, connected, result, lang="en", *, opted_out=False, whatsapp_allowed=True, email_allowed=True):
        request = Request(
            {
                "type": "http",
                "method": "GET",
                "path": "/",
                "query_string": b"",
                "headers": [(b"cookie", f"narjis_lang={lang}".encode())],
            }
        )
        page.set_content(_owner_studio(request).body.decode())
        # The single owner panel opens on Home and hides every other tab with
        # `#akPanel[data-open="home"] [data-tab]:not([data-tab="home"])`. Contact
        # tools live on the Clients tab, so the desk has to open that tab first.
        page.evaluate("""() => {
            const panel = document.getElementById('akPanel');
            if (panel) panel.setAttribute('data-open', 'clients');
        }""")
        page.evaluate(
            """([channel, connected, result, lang, optedOut, whatsappAllowed, emailAllowed]) => {
            window.posts = [];
            const lead = {id:'shop', company_name:'Example', lead_status:'REPLIED', email:'store+sales@example.test',
                          opt_out: optedOut, whatsapp_allowed: whatsappAllowed, email_allowed: emailAllowed};
            const draft = {id:'1', lead_id:lead.id, channel, draft_text:'Follow up', recipient:'966500000000'};
            const responses = {
                '/api/owner/outbox/channels': {channels:[{channel, connected}]},
                '/api/owner/automation/drafts': {drafts:[draft]},
                '/api/owner/automation/drafts/1/approve': result,
                '/api/acquisition/leads': {leads:[lead]},
                '/api/acquisition/leads/shop': {lead, draft:{lang, lead_mobile:draft.recipient, message:'Test'}}
            };
            window.fetch = async (url, opts={}) => {
                if (opts.method === 'POST') posts.push([url, JSON.parse(opts.body)]);
                return Response.json(responses[url.split('?')[0]] || {});
            };
            document.addEventListener('click', e => {
                if (e.target.closest('a')) e.preventDefault();
            });
        }""",
            [channel, connected, result, lang, opted_out, whatsapp_allowed, email_allowed],
        )
        page.add_script_tag(path=str(STUDIO))
        return page

    yield open_desk
    page.close()


@pytest.mark.parametrize("opted_out", [True, False])
def test_manual_actions_respect_existing_contact_permissions(desk, opted_out):
    page = desk("whatsapp", True, {}, opted_out=opted_out, whatsapp_allowed=False)
    page.locator("#clientList button").first.click()
    expect(page.locator("#sendWa")).to_have_attribute("href", "#send")
    expect(page.locator("#queueWa")).to_be_disabled()
    expect(page.locator("#sendGmail")).to_have_attribute("aria-disabled", str(opted_out).lower())
    if opted_out:
        expect(page.locator("#queueMail")).to_be_disabled()
        expect(page.locator("#markSent")).to_be_disabled()
    assert page.evaluate("posts") == []


@pytest.mark.parametrize("channel", ["whatsapp", "email"])
def test_disconnected_provider_never_queues_a_retry(desk, channel):
    page = desk(channel, False, {})
    page.locator("#qList button").first.click()
    expect(page.locator("#qList [role=status]")).to_contain_text("still pending")
    assert page.evaluate("posts") == []


@pytest.mark.parametrize("held", [True, False])
def test_approval_and_manual_fallback_cannot_send_or_log_twice(desk, held):
    result = {"status": "awaiting_credential"} if held else {"path": "fallback"}
    page = desk("whatsapp", True, {"status": "failed", "send_result": result})
    button = page.locator("#qList button").first
    button.evaluate("b => { b.click(); b.click(); }")
    expect(button).to_be_disabled()
    link = page.locator("#qList a")
    if held:
        expect(page.locator("#qList [role=status]")).to_contain_text("pending")
        expect(link).to_have_count(0)
    else:
        link.click()
    assert page.evaluate("posts") == [
        ["/api/owner/automation/drafts/1/approve", {"text": "Follow up"}]
    ]


@pytest.mark.parametrize("lang", ["ar", "en"])
def test_manual_links_log_only_after_owner_confirms(desk, lang):
    page = desk("email", False, {}, lang)
    page.locator("#clientList button").first.click()
    message = "متابعة & details?"
    page.locator("#msgBody").fill(message)
    gmail = page.locator("#sendGmail")
    target = urlsplit(gmail.get_attribute("href"))
    assert target.hostname == "mail.google.com"
    assert parse_qs(target.query)["to"] == ["store+sales@example.test"]
    assert parse_qs(target.query)["body"] == [message]
    inbox = page.locator("#findGmail")
    query = urlsplit(inbox.get_attribute("href"))
    assert query.hostname == "mail.google.com"
    assert unquote(query.fragment) == 'search/from:"store+sales@example.test"'
    inbox.click()
    expect(page.locator("#markSent")).to_be_disabled()
    assert page.evaluate("posts") == []
    page.locator("#sendWa").click()
    page.locator("#sendMail").click()
    gmail.click()
    assert page.evaluate("posts") == []
    page.locator("#markSent").evaluate("b => { b.click(); b.click(); }")
    expect(page.locator("#markSent")).to_be_disabled()
    assert page.evaluate("posts") == [
        [
            "/api/acquisition/leads/shop/status",
            {"status": "CONTACTED", "channel": "email", "note": None},
        ]
    ]


@pytest.mark.parametrize("allowed", [False, None])
def test_suppressed_or_unknown_email_permission_keeps_search_only(desk, allowed):
    page = desk("email", True, {}, email_allowed=allowed)
    page.locator("#clientList button").first.click()
    for selector in ("#sendGmail", "#sendMail"):
        expect(page.locator(selector)).to_have_attribute("href", "#send")
    expect(page.locator("#queueMail")).to_be_disabled()
    page.locator("#findGmail").click()
    page.locator("#sendCopy").click()
    expect(page.locator("#markSent")).to_be_disabled()
    page.locator("#sendWa").click()
    expect(page.locator("#markSent")).to_be_enabled()
    page.locator("#clientList button").first.click()
    expect(page.locator("#markSent")).to_be_disabled()
    assert page.evaluate("posts") == []


def test_stop_contact_closes_links_even_when_refresh_fails(desk):
    page = desk("email", True, {})
    page.locator("#clientList button").first.click()
    page.locator("#sendGmail").click()
    expect(page.locator("#markSent")).to_be_enabled()
    page.evaluate("""() => {
        const fetch = window.fetch;
        window.fetch = (url, opts) => url.endsWith('/shop') ?
            Promise.reject(new Error('offline')) : fetch(url, opts);
    }""")
    page.once("dialog", lambda dialog: dialog.accept())
    page.locator("#markDnc").click()
    expect(page.locator("#actionMsg")).to_contain_text("Marked do-not-contact")
    for selector in ("#sendWa", "#sendGmail", "#sendMail"):
        expect(page.locator(selector)).to_have_attribute("href", "#send")
    for selector in ("#markSent", "#queueMail", "#queueWa", "[data-followup]"):
        expect(page.locator(selector).first).to_be_disabled()
    assert page.evaluate("posts") == [["/api/acquisition/leads/shop/do-not-contact", {}]]
