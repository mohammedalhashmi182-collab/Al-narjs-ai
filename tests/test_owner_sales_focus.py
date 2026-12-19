"""Layout guard for the two authenticated owner pages. No external services."""
from pathlib import Path
import re


WEB = Path(__file__).resolve().parents[1] / 'src' / 'web'


def test_replies_and_pipeline_precede_orders():
    page = (WEB / 'templates/owner_command.html').read_text(encoding='utf-8')
    assert page.index('id="review"') < page.index('id="leads"') < page.index('id="tOrders"')
    assert 'href="/owner/os#readyT"' in page and 'href="/owner/os#salesT"' in page
    assert 'id="ccRenewals"' in page and 'id="ccRefresh"' in page
    assert page.count('include "partials/_owner_visits.html"') == 1


def test_approvals_and_drafts_before_accounts():
    page = (WEB / 'templates/owner_os.html').read_text(encoding='utf-8')
    assert page.index('id="apprT"') < page.index('id="readyT"') < page.index('id="linksT"')
    ids = re.findall(r'\bid="([^"]+)"', page)
    assert len(ids) == len(set(ids))
    assert set(re.findall(r'href="#([^"]+)"', page)) <= set(ids)
    for field in ('nosLinkedTotal', 'nosDraftSearch', 'nosDraftFilter', 'nosDraftResult', 'nosDemoShortcut'):
        assert field in ids


def test_focus_uses_aggregate_data_and_only_linked_demos():
    js = (WEB / 'static/js/narjis-os.js').read_text(encoding='utf-8')
    focus = js[js.index('function renderFocus'):js.index('function appendLeadReview')]
    assert 'sales.replies == null' in focus and 'Array.isArray(drafts)' in focus
    assert 'followups_waiting_reply_check' in focus
    assert 'demoLink(r.demo_path)' in focus and 'r.url' not in focus
    assert 'var directDemo = link(r.demo_path' in js
    assert 'renderFocus(d);' in js and 'filterDrafts();' in js
