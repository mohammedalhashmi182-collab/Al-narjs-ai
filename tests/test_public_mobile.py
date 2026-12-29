"""Browser acceptance for #43. Run with RUN_BROWSER_TESTS=1 python -m pytest.

CI installs Chromium. Normal backend-only runs do not require a browser.
All first-party requests are served by TestClient; no production writes occur.
"""
import os
from http import HTTPStatus
from urllib.parse import parse_qs, urlsplit

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get('RUN_BROWSER_TESTS') != '1', reason='set RUN_BROWSER_TESTS=1 for Chromium checks'
)


@pytest.fixture(scope='module')
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get('BROWSER_EXECUTABLE_PATH'))
        yield browser
        browser.close()


@pytest.fixture
def context(browser):
    from fastapi.testclient import TestClient
    from src.main import app
    from src.utils.rate_limit import beacon_limiter

    # The in-process client shares a single address across all simulated
    # visitors. Keep the real beacon limit within each independent session.
    beacon_limiter.reset()
    with TestClient(app) as client:
        context = browser.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True,
                                      reduced_motion='reduce')
        def serve(route):
            url = urlsplit(route.request.url)
            target = url.path + ('?' + url.query if url.query else '')
            req = route.request
            # forward the real method and body so POST endpoints (the CEO consult) work
            headers = {'content-type': req.headers.get('content-type', 'application/json')}
            cookie = req.header_value('cookie')
            if cookie:
                headers['cookie'] = cookie
            # Follow redirects here and keep the owner cookie on every hop.
            # TestClient drops a forwarded Cookie header when it follows /owner/os → /owner.
            response = client.request(
                req.method, target, content=req.post_data_buffer, headers=headers, follow_redirects=False
            )
            hops = 0
            while response.is_redirect and hops < 5:
                location = response.headers.get('location') or '/'
                redirected = urlsplit(location)
                target = (redirected.path or '/') + (('?' + redirected.query) if redirected.query else '')
                response = client.request('GET', target, headers=headers, follow_redirects=False)
                hops += 1
            route.fulfill(status=response.status_code, body=response.content,
                          headers={'content-type': response.headers.get('content-type', 'text/plain')})
        # Keep browser checks offline too (pytest-socket only covers Python).
        context.route('**/*', lambda route: route.abort())
        context.route('http://testserver/**', serve)
        try:
            yield context
        finally:
            context.close()
            beacon_limiter.reset()


@pytest.mark.parametrize('path', ['/owner/os', '/en/owner/command'])
def test_owner_mobile_visit_refresh(context, path):
    from playwright.sync_api import expect
    from src.core.owner_auth import make_session_token

    context.add_cookies([{'name': 'narjis_owner', 'value': make_session_token(), 'url': 'http://testserver'}])
    page = context.new_page()
    page.goto('http://testserver' + path)
    panel = page.locator('#ownerVisits')
    amount = panel.locator('[data-value=paid_sar]')
    expect(amount).not_to_have_text('—')
    with page.expect_response('**/api/owner/visits?period=7d') as result:
        panel.locator('select').select_option('7d')
    assert result.value.status == 200
    # A closed sidebar must not intercept taps in either text direction.
    page.route('**/api/owner/visits?*', lambda route: route.fulfill(status=503, body='unavailable'))
    panel.locator('button').click(timeout=5000)
    expect(panel.locator('[role=status]')).to_contain_text('unavailable' if path.startswith('/en') else 'تعذّر')
    expect(amount).to_have_text('—')


@pytest.mark.parametrize('lang', ['ar', 'en'])
def test_owner_language_and_contact_panel(context, lang):
    from playwright.sync_api import expect
    from src.core.owner_auth import make_session_token

    context.add_cookies([{'name': 'narjis_owner', 'value': make_session_token(), 'url': 'http://testserver'}])
    page = context.new_page()
    page.set_default_timeout(10000)
    page.set_viewport_size({'width': 360, 'height': 810})
    errors = []
    page.on('pageerror', lambda err: errors.append(str(err)))
    page.goto('http://testserver/' + lang + '/owner/os')
    panel = page.locator('#ownerContact')
    expect(panel).to_have_attribute('dir', 'rtl' if lang == 'ar' else 'ltr')
    expect(panel.locator('h2')).to_have_text('متابعة العملاء' if lang == 'ar' else 'Customer follow-up')
    expect(panel.locator('[data-channel=gmail_holds]')).not_to_have_text('—')
    assert panel.evaluate('(el) => el.scrollWidth <= el.clientWidth + 1')
    assert panel.locator('a').evaluate_all('(links) => links.map(a => a.getAttribute("href"))') == [
        'https://mail.google.com/mail/u/?authuser=alnarjisai%40gmail.com#inbox',
        'https://web.whatsapp.com/', '/' + lang + '/#queue', '/' + lang + '/#clients',
    ]
    page.route('**/api/owner/os/contact-status', lambda route: route.fulfill(status=503, body='error'))
    panel.locator('button').click()
    expect(panel.locator('[role=status]')).to_contain_text('تعذّر' if lang == 'ar' else 'unavailable')
    expect(panel.locator('[data-channel=gmail_holds]')).to_have_text('—')
    other = 'ar' if lang == 'en' else 'en'
    page.locator('#langToggle [data-lang-btn="' + other + '"]').click()
    expect(page.locator('html')).to_have_attribute('lang', other)
    expect(page.locator('#nos')).to_have_attribute('dir', 'rtl' if other == 'ar' else 'ltr')
    panel.locator('a[href$="#clients"]').click()
    expect(page.locator('#clients')).to_be_visible()
    assert not errors


def wait_for_preloader(page, timeout=15000):
    """Wait until the landing overlay stops intercepting pointer events.

    The overlay is dismissed by JS on window load +600ms, with a 2400ms timer
    and a 4s CSS failsafe behind it. Clicking before that is a race: on a slow
    CI runner Playwright reports `preloader intercepts pointer events` even
    though the page is correct. Waiting on the computed style rather than on a
    class name keeps this honest whichever path dismissed it.
    """
    page.wait_for_function(
        """() => {
            const p = document.getElementById('preloader');
            if (!p) return true;
            const s = getComputedStyle(p);
            return s.visibility === 'hidden'
                || s.pointerEvents === 'none'
                || s.opacity === '0';
        }""",
        timeout=timeout,
    )


@pytest.mark.parametrize('width', [320, 390, 768, 1440])
@pytest.mark.parametrize('path', ['/home', '/consult', '/portal'])
def test_mobile_pages_and_language_switch(context, width, path):
    from playwright.sync_api import expect
    page = context.new_page()
    page.set_viewport_size({'width': width, 'height': 844})
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.goto('http://testserver' + path)
    wait_for_preloader(page)
    if path == '/portal':
        page.locator('.pkg').first.wait_for()
    for lang in ['ar', 'en']:
        if path in ['/consult', '/portal']:
            with page.expect_navigation(wait_until='load'):
                page.locator('[data-lang-btn="' + lang + '"]').first.click()
            expect(page).to_have_url('http://testserver/' + lang + path)
        else:
            # v2 home: the language is server-rendered at /ar/... or /en/...;
            # the switch for the current language is hidden, so navigate to it.
            page.goto('http://testserver/' + lang + path)
        wait_for_preloader(page)
        expect(page.locator('body')).to_be_visible()
        expect(page.locator('body')).to_have_attribute('data-lang', lang)
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
        assert page.locator('a[href="#"]').count() == 0
        if path == '/home' and width < 768:
            btn = page.locator('#agMenuBtn')
            menu = page.locator('#agMenu')
            btn.click()
            expect(btn).to_have_attribute('aria-expanded', 'true')
            assert 'is-open' in (menu.get_attribute('class') or '')
            menu.get_by_role('link').first.click()
            expect(btn).to_have_attribute('aria-expanded', 'false')
    if path == '/home':
        card = page.locator('[data-plan="bidaya"]')
        tag = card.locator('[data-vat]')
        tag_box = tag.bounding_box()
        card_box = card.bounding_box()
        assert tag_box['y'] >= card_box['y'] and tag_box['x'] >= card_box['x']
        assert tag_box['x'] + tag_box['width'] <= card_box['x'] + card_box['width'] + 1
        from src.services import catalog
        assert page.locator('#pricing a[href*="/portal?pkg="]').count() == len(catalog.PACKAGE_ORDER)
        for key in catalog.PACKAGE_ORDER:
            assert page.locator('#pricing a[href*="/portal?pkg=' + key + '"]').count() == 1
        # the hero CEO control stays on this page and opens the diagnosis there
        failed = []
        page.on('requestfailed', lambda req: failed.append(req.url) if 'testserver' in req.url else None)
        page.on('console', lambda msg: errors.append(msg.text) if msg.type == 'error' and 'net::ERR_FAILED' not in msg.text else None)
        page.locator('a[href="#start-ceo"]').last.click()
        expect(page.locator('#start-ceo')).to_be_visible()
        assert urlsplit(page.url).fragment == 'start-ceo'
        expect(page.locator('body')).to_be_visible()
        assert page.locator('body').get_attribute('data-lang') in ('ar', 'en')
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
        assert not failed
    if path == '/portal':
        page.locator('.pkg').first.click()
        assert page.locator('#regForm').is_visible()
    assert not errors


def _portal_contrast_issues(page, stage):
    """WCAG AA for actual text runs, compositing translucent CSS colours over their ancestors."""
    return page.evaluate("""stage => {
        const ctx = document.createElement('canvas').getContext('2d', {willReadFrequently: true});
        function paint(color) {
            ctx.fillStyle = color;
            ctx.fillRect(0, 0, 1, 1);
        }
        function luminance() {
            const [r, g, b] = Array.from(ctx.getImageData(0, 0, 1, 1).data, value => {
                const c = value / 255;
                return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
            });
            return 0.2126 * r + 0.7152 * g + 0.0722 * b;
        }
        const issues = [];
        const selectors = ['.portal-nav a', '.portal-nav [data-lang-btn]', '.portal-footer'];
        if (stage === 'checkout') {
            selectors.push('#coSummary', '#coIdentity label', '#refundConsentRow', '#coBack', '#coMethods button');
        } else {
            selectors.push('#step-register .portal-heading h1', '#step-register .portal-description',
                           '#pkg-grid .pkg h3', '#pkg-grid .pkg .price', '#pkg-grid .pkg .text-xs',
                           '#pkg-grid .plan-choice', '#pkg-grid .plan-recommended');
            if (stage === 'selected') selectors.push('#regForm label', '#pkgSummary', '#regForm button[type=submit]');
        }
        for (const selector of selectors) {
            const roots = document.querySelectorAll(selector);
            if (!roots.length) issues.push('Missing ' + selector);
            for (const root of roots) {
                if (!root.getClientRects().length || !root.innerText.trim()) issues.push('Hidden ' + selector);
                const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
                while (walker.nextNode()) {
                    const el = walker.currentNode.parentElement;
                    const text = walker.currentNode.textContent.trim();
                    if (!text || !el.getClientRects().length) continue;
                    const styles = [];
                    for (let n = el; n; n = n.parentElement) styles.push(getComputedStyle(n));
                    const style = styles[0];
                    ctx.globalAlpha = 1;
                    paint('white');
                    for (const s of styles.reverse()) {
                        ctx.globalAlpha *= Number(s.opacity);
                        paint(s.backgroundColor);
                    }
                    const bg = luminance();
                    paint(style.webkitTextFillColor || style.color);
                    const fg = luminance();
                    const ratio = (Math.max(fg, bg) + 0.05) / (Math.min(fg, bg) + 0.05);
                    const size = parseFloat(style.fontSize);
                    const minimum = size >= 24 || (size >= 18.667 && Number(style.fontWeight) >= 700) ? 3 : 4.5;
                    if (ratio < minimum) issues.push([selector, text.slice(0, 32), ratio.toFixed(2), minimum]);
                }
            }
        }
        return issues;
    }""", stage)


@pytest.mark.parametrize('lang', ['ar', 'en'])
def test_portal_plan_contrast_and_navigation(context, lang):
    from playwright.sync_api import expect

    page = context.new_page()
    page.goto(f'http://testserver/{lang}/portal')
    plans = page.locator('#pkg-grid .pkg')
    expect(plans.first).to_be_visible()
    expect(plans.locator('h3')).to_have_count(plans.count())
    for stage in ('initial', 'selected'):
        if stage == 'selected':
            choice = plans.first.locator('.plan-choice')
            choice.press('Enter')
            expect(choice).to_have_attribute('aria-pressed', 'true')
            expect(page.locator('#cname')).to_be_focused()
            expect(page.locator('.pkg.selected h3')).to_be_visible()
            expect(page.locator('#pkgSummary')).to_be_visible()
        for width in (320, 1147):
            page.set_viewport_size({'width': width, 'height': 844})
            for scheme in ('light', 'dark'):
                page.emulate_media(color_scheme=scheme)
                assert page.locator('.portal-nav a, .portal-nav [data-lang-btn]').evaluate_all(
                    '(items) => items.every(el => el.getBoundingClientRect().left >= -1 && '
                    'el.getBoundingClientRect().right <= innerWidth + 1)'
                )
                assert page.locator('body').evaluate('(el) => getComputedStyle(el).colorScheme') == scheme
                issues = _portal_contrast_issues(page, stage)
                assert not issues, (lang, width, scheme, stage, issues)
    other = 'en' if lang == 'ar' else 'ar'
    page.locator(f'#langToggle [data-lang-btn="{other}"]').click()
    expect(page.locator('html')).to_have_attribute('lang', other)
    expect(page.locator('.pkg.selected')).to_have_attribute('data-pkg', 'bidaya')


@pytest.mark.parametrize('lang,plan,billing', [('ar', 'bidaya', 'monthly'), ('en', 'ss_starter', 'annual')])
def test_portal_checkout_summary_and_contrast(context, lang, plan, billing):
    from playwright.sync_api import expect
    from src.services.catalog import plan_amount

    page = context.new_page()
    page.route('**/api/payments/capabilities', lambda route: route.fulfill(json={'methods': {'mada': True}}))
    page.goto(f'http://testserver/{lang}/portal?pkg={plan}&checkout=1&billing={billing}')
    expect(page.locator('#coSummary')).to_be_visible()
    assert page.evaluate('window.NARJIS_CO.base') == plan_amount(plan, billing) / 100
    for scheme in ('light', 'dark'):
        page.emulate_media(color_scheme=scheme)
        issues = _portal_contrast_issues(page, 'checkout')
        assert not issues, (lang, plan, scheme, issues)
    page.locator('#coBack').click()
    expect(page.locator('.pkg.selected')).to_have_attribute('data-pkg', plan)


def test_portal_timeout_and_retry_preserve_plan(context):
    page = context.new_page()
    page.route('**/api/portal/packages', lambda route: None)
    page.clock.install()
    page.goto('http://testserver/portal?pkg=bidaya')
    assert page.locator('.package-skeleton').count() == 3
    page.clock.fast_forward(5100)
    page.locator('#retry-packages').wait_for()
    assert page.locator('#pkg-grid').get_attribute('aria-busy') == 'false'
    assert page.locator('#retry-packages').get_attribute('href') == '/portal?pkg=bidaya'
    page.unroute('**/api/portal/packages')
    page.locator('#retry-packages').click()
    page.locator('.pkg.selected').wait_for()
    assert page.locator('.pkg.selected').get_attribute('data-pkg') == 'bidaya'


@pytest.mark.parametrize('lang', ['ar', 'en'])
def test_free_demo_uses_consent_and_offers_an_optional_next_step(context, lang):
    from playwright.sync_api import expect

    requests = []

    def capture(route):
        requests.append(route.request.post_data_json)
        if len(requests) == 1:
            # Neither an HTTP failure nor an unconfirmed 200 should hide the form.
            route.fulfill(status=503 if lang == 'ar' else 200, json={'success': False})
        else:
            route.fulfill(json={'success': True, 'lead_id': 'private-lead', 'email_queued': False,
                                'deduped': False, 'hot': True})

    page = context.new_page()
    page.set_viewport_size({'width': 320, 'height': 820})
    page.route('**/api/leads', capture)
    page.goto(f'http://testserver/{lang}/home#free-demo')
    wait_for_preloader(page)
    form = page.locator('#freeDemoForm')
    actions = page.locator('#freeDemoNext')
    button = page.locator('#freeDemoSubmit')
    page.locator('#freeDemoName').fill('Private Shop')
    page.locator('#freeDemoPhone').fill('0553078711')
    page.locator('#freeDemoSector').select_option(value='عيادة')
    button.click()
    expect(actions).to_be_hidden()
    assert not requests

    page.locator('#freeDemoConsent').check()
    button.click()
    expect(page.locator('#freeDemoMsg')).to_contain_text('تعذّر' if lang == 'ar' else 'could not confirm')
    expect(form).to_be_visible()
    expect(actions).to_be_hidden()
    expect(button).to_be_enabled()
    page.evaluate("() => { window.fbq = () => { throw new Error('analytics unavailable'); }; }")
    form.evaluate('f => { f.requestSubmit(); f.requestSubmit(); }')
    expect(actions).to_be_visible()
    expect(form).to_be_hidden()
    expect(page.locator('#freeDemoMsg')).to_be_focused()
    assert requests == 2 * [{
        'name': 'Private Shop', 'phone': '0553078711', 'consent': True, 'request_type': 'free_demo',
        'message': 'طلب عرض سعر — القطاع: عيادة',
    }]
    assert actions.evaluate('(el) => el.scrollWidth <= el.clientWidth + 1')
    expect(actions.locator(f'a[href="/{lang}/samples"]')).to_be_visible()
    whatsapp = actions.locator('a[target="_blank"]')
    target = urlsplit(whatsapp.get_attribute('href'))
    assert (target.scheme, target.hostname, target.path) == ('https', 'wa.me', '/966540799266')
    query = parse_qs(target.query)
    assert set(query) == {'text'}
    message, = query['text']
    assert ('عرض سعر' if lang == 'ar' else 'quote') in message
    assert 'مجان' not in message and 'free' not in message.lower()
    assert ('الباقة' if lang == 'ar' else 'plan') in message
    assert not any(value in message for value in ('Private Shop', '0553078711', 'عيادة', 'private-lead'))
    actions.locator('a[href="#start-ceo"]').click()
    expect(page.locator('#ngHeroProblem')).to_be_focused()
    assert len(requests) == 2


def test_portal_http_failure(context):
    page = context.new_page()
    page.route('**/api/portal/packages', lambda route: route.fulfill(status=503, body='unavailable'))
    page.goto('http://testserver/portal')
    page.locator('#retry-packages').wait_for()
    assert page.locator('.package-skeleton').count() == 0


def test_home_without_javascript(browser):
    from fastapi.testclient import TestClient
    from src.main import app
    with TestClient(app) as client:
        page = browser.new_page(java_script_enabled=False, viewport={'width': 390, 'height': 844})
        def serve(route):
            response = client.get(urlsplit(route.request.url).path)
            route.fulfill(status=response.status_code, body=response.content,
                          headers={'content-type': response.headers.get('content-type', 'text/plain')})
        page.route('**/*', lambda route: route.abort())
        page.route('http://testserver/**', serve)
        page.goto('http://testserver/home')
        assert page.locator('#start-ceo').is_visible()
        assert page.locator('#pricing [data-plan]').count() == 3
        assert '790' in page.locator('#pricing').inner_text()
        page.close()


@pytest.mark.parametrize('width', [390, 1440])
@pytest.mark.parametrize('lang', ['ar', 'en'])
def test_terms_final_prices_in_both_languages(context, width, lang) -> None:
    page = context.new_page()
    page.set_viewport_size({'width': width, 'height': 844})
    errors, failed_responses = [], []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.on('response', lambda response: failed_responses.append(response.url)
            if response.url.startswith('http://testserver/')
            and response.status >= HTTPStatus.BAD_REQUEST else None)
    page.on('console', lambda msg: errors.append(msg.text)
            if msg.type == 'error' and 'net::ERR_FAILED' not in msg.text else None)
    response = page.goto(f'http://testserver/{lang}/terms')
    assert response.status == HTTPStatus.OK
    assert page.locator('html').get_attribute('lang') == lang
    assert page.locator('html').get_attribute('dir') == ('rtl' if lang == 'ar' else 'ltr')
    text = page.locator('body').inner_text()
    assert '15%' not in text and '15٪' not in text and '\u0661\u0665٪' not in text
    assert ('الأسعار نهائية' if lang == 'ar' else 'Prices are final') in text
    assert ('لا نصدر فواتير ضريبية' if lang == 'ar' else 'we do not issue tax invoices') in text
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
    assert not errors
    assert not failed_responses

@pytest.mark.parametrize('width', [320, 390, 768, 1440])
@pytest.mark.parametrize('lang', ['ar', 'en'])
def test_home_whatsapp_replaces_advisor_button_and_consult_keeps_voice(context, width, lang):
    from playwright.sync_api import expect
    page = context.new_page()
    page.set_viewport_size({'width': width, 'height': 844})
    page.goto(f'http://testserver/{lang}/home')
    wait_for_preloader(page)
    visible_button = page.locator('#mbarWhatsapp' if width <= 980 else '#heroWhatsapp')
    expect(visible_button).to_be_visible()
    expect(visible_button).to_have_attribute('href', 'https://wa.me/966540799266')
    expect(page.locator('#voiceLauncher')).to_have_count(0)
    expect(page.locator('#homeWhatsapp')).to_have_count(0)
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
    page.goto(f'http://testserver/{lang}/consult')
    expect(page.locator('#voiceLauncher')).to_be_visible()
    expect(page.locator('#voiceLauncher')).to_have_attribute('href', f'/{lang}/voice')
