"""Public store CTA and offer breakdown, independent of the live advisor."""
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / 'src' / 'web'


def test_store_links_keep_language_and_leave_private_routes_alone():
    page = (WEB / 'templates/landing.html').read_text(encoding='utf-8')
    assert 'بوت واتساب للمتاجر السعودية' in page and 'WhatsApp Chatbots for Saudi Stores' in page
    assert 'href="{{ locale_path }}/samples"' in page
    assert 'href="{{ locale_path }}/services/chatbots"' in page
    assert 'id="start-ceo"' in page and 'id="ngHeroProblem"' in page
    assert 'اكتب «متجر»' in page and 'Type “store”' in page
    assert 'name="keywords"' not in page


def test_store_example_and_advisor_breakdown():
    js = (WEB / 'static/js/narjis-ceo-concierge.js').read_text(encoding='utf-8')
    example = js[js.index('if (state.step === 1) {'):js.index('function consult(')]
    assert "value === 'متجر'" in example and "=== 'store'" in example
    assert 'STEPS[1]' in example and 'fetch(' not in example
    plan = js[js.index("var plan = el("):js.index("var acts = el(")]
    assert 'Number(p.addons) > 0' in plan
    for key in ('monthly_price', 'price', 'addon_price', 'total_sar'):
        assert 'p.' + key in plan
    assert 'innerHTML' not in js
