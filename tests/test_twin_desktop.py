"""Desktop «القرين الرقمي» moved into the cloud owner panel."""
import os

os.environ.setdefault("SECRET_KEY", "test")
os.environ.setdefault("OWNER_PASSWORD", "test")

import pytest

from src.services import twin_desktop as t


def _lead(i, status="analyzed", email="info@example-clinic.sa", site=None, **kw):
    d = {"id": i, "business_name": f"شركة {i}", "website_url": site or f"https://clinic{i}.sa/", "niche": "عيادات أسنان",
         "city": "الرياض", "email": email, "status": status, "summary": "", "draft_message": ""}
    d.update(kw)
    return d


def test_classify_excludes_contacted_skipped_personal_and_duplicates():
    rows = [
        _lead(1, "sent", "info@sent.sa", "https://sent.sa/"),
        _lead(2, "handed_off", "info@hand.sa"),
        _lead(3, "skipped", "info@skip.sa"),
        _lead(4, "analyzed", "someone@gmail.com"),
        _lead(5, "analyzed", "info@sent.sa", "https://other.sa/"),
        _lead(6, "pending_approval", "info@ok.sa", "https://ok.sa/"),
        _lead(7, "new", "sales@ok.sa", "https://ok.sa/about"),
        _lead(8, "new", "info@dir.sa", "https://saudigates.net/x"),
        _lead(9, "new", "info@gov.sa", "https://mofa.gov.sa/"),
        _lead(10, "new", "info@inr.sa", "https://inr.sa/", summary="budget 500 INR"),
        _lead(11, "outcome_unknown", "info@unk.sa"),
    ]
    eligible, reasons = t.classify_leads(rows)
    assert [r["id"] for r in eligible] == [6]
    assert reasons["already_sent"] == 1 and reasons["handed_off"] == 1 and reasons["skipped"] == 1
    assert reasons["personal_or_invalid_email"] == 1 and reasons["already_contacted_same_company"] == 1
    assert reasons["duplicate_in_desktop"] == 1 and reasons["directory_or_platform"] == 1
    assert reasons["government"] == 1 and reasons["inr"] == 1 and reasons["outcome_unknown"] == 1


def test_seed_loads_desktop_snapshot():
    snap = t.load_seed()
    assert snap and len(snap["tables"]["leads"]) == 1383
    assert "persona.md" in snap["docs"]


@pytest.mark.asyncio
async def test_import_promote_and_commands(tmp_path, monkeypatch):
    from src.db.session import async_session_factory, init_db

    await init_db()
    res = await t.ensure_seeded(async_session_factory)
    assert res["status"] in ("imported", "already")
    async with async_session_factory() as s:
        counts = await t.lead_counts(s)
        assert counts["total"] == 1383
        promo = await t.promotion_result(s)
        assert promo and promo["excluded"]["already_sent"] == 20 and promo["excluded"]["handed_off"] == 8
        again = await t.ensure_seeded(async_session_factory)
        assert again["status"] == "already" and "promotion" not in again
        status = await t.answer(s, "/status")
        assert "1383" in status
        leads = await t.list_leads(s, status="sent")
        assert leads["total"] == 20
        docs = await t.docs(s)
        assert any(d["name"] == "user_profile.md" and d["content"] for d in docs)


def test_owner_chat_only(monkeypatch):
    from src.config.settings import settings

    monkeypatch.setattr(settings, "telegram_owner_chat_id", "555")
    assert t.is_owner_chat(555, "private")
    assert not t.is_owner_chat(556, "private")
    assert not t.is_owner_chat(555, "group")


def test_panel_has_desktop_section():
    from pathlib import Path

    html = Path("src/web/templates/partials/_owner_twin.html").read_text(encoding="utf-8")
    assert 'id="twinDesktop"' in html and 'id="twinAssistant"' in html
