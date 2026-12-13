"""The owner's command box: routing, real numbers, the critic and the shared memory."""
from __future__ import annotations

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.db.session import Base
from src.services.narjis_os import command, memory, palette, platform_bridge, team


@pytest.fixture
async def maker():
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.mark.parametrize("text,intent", [
    ("ابي ٣ منشورات للانستا", "marketing"),
    ("سوّ عرض لـ example.com", "proposal"),
    ("وش صار اليوم؟", "report"),
    ("دور لي عملاء", "hunt"),
    ("كيف نوصل للهدف ٥٠ الف", "target"),
    ("عطهم خصم ١٠٪", "money"),
    ("كم بيد قدمتوا على فريلانسر", "bids"),
    ("رد على العميل اللي سأل عن السعر", "reply"),
    ("وش رايك نتوسع للإمارات", "advice"),
])
def test_casual_saudi_requests_route_to_the_right_agents(text, intent):
    assert command.route(text)[0] == intent


def test_post_count_understands_arabic_words():
    assert command._count("ابي منشورين") == 2
    assert command._count("ابي خمس منشورات") == 5
    assert command._count("ابي ٤ بوستات") == 4
    assert command._count("ابي منشورات") == 3


def test_url_is_found_with_or_without_scheme():
    assert command.find_url("سوّ عرض لـ example.com") == "https://example.com"
    assert command.find_url("هذا الموقع https://shop.sa/ar.") == "https://shop.sa/ar"
    assert command.find_url("بدون رابط") is None


def test_target_plan_uses_catalog_prices_only():
    tp = command.target_plan({"target_halalas": 5_000_000, "net_halalas": 0, "remaining_halalas": 5_000_000})
    by = {r["plan"]: r for r in tp["per_plan"]}
    assert by["bidaya"]["first_invoice_halalas"] == 39_900 and by["bidaya"]["deals_needed"] == 126
    assert by["numuw"]["first_invoice_halalas"] == 79_000 and by["numuw"]["deals_needed"] == 64
    assert by["sharikat"]["first_invoice_halalas"] == 149_000 and by["sharikat"]["deals_needed"] == 34
    assert command.target_plan({"target_halalas": 1, "net_halalas": 1, "remaining_halalas": 0})["per_plan"][0]["deals_needed"] == 0


async def test_commands_answer_in_arabic_pass_the_critic_and_are_saved(maker):
    for text in ("ابي ٣ منشورات", "رد على عميل يسأل عن البوت", "ابي عرض مختصر", "وش رايك بالخطوة الجاية", "عطهم خصم"):
        out = await command.run(maker, None, text)
        assert out["agents"] and out["title"]
        body = out["answer"] + " ".join(out["items"])
        assert any("\u0600" <= ch <= "\u06ff" for ch in body)
        assert out["quality"]["passed"], (text, out["quality"])
        assert out["handoff"]["evidence"] and out["handoff"]["acceptance"]
    assert len(command.route("ابي ٣ منشورات")) == 2
    posts = (await command.run(maker, None, "ابي ٣ منشورات"))["items"]
    assert len(posts) == 3
    async with maker() as s:
        hist = await command.history(s)
    assert len(hist) == 6 and hist[0]["intent"] == "marketing"


async def test_model_draft_that_fails_the_critic_falls_back_to_the_safe_text(maker, monkeypatch):
    calls = []

    async def fake_ask(provider, system, prompt, max_tokens=700):
        calls.append(prompt)
        assert "لا أسعار إلا من هذه القائمة" in system
        return "عرض خاص: خصم 50% لأول شهر مجاناً", {}

    monkeypatch.setattr(command.llm, "ask", fake_ask)
    async with maker() as s:
        await memory.remember(s, "لا تذكر خصومات أبداً")
        await s.commit()
    out = await command.run(maker, object(), "رد على عميل")
    assert out["source"] == "template" and out["quality"]["passed"]
    assert "الناقد رفض المسودة" in calls[1]


async def test_platform_bridge_is_optional_and_forwards_when_set(monkeypatch):
    monkeypatch.delenv("NARJIS_PLATFORM_WEBHOOK", raising=False)
    res = await platform_bridge.forward({"text": "x"})
    assert not res["ok"] and "NARJIS_PLATFORM_WEBHOOK" in res["answer_ar"]
    monkeypatch.setenv("NARJIS_PLATFORM_WEBHOOK", "https://hook.example/n8n")
    monkeypatch.setenv("NARJIS_PLATFORM_SECRET", "s3")
    seen = {}

    def handler(req: httpx.Request):
        seen["secret"] = req.headers.get("x-narjis-secret")
        return httpx.Response(200, json={"answer": "تم التنفيذ", "items": ["خطوة"]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        res = await platform_bridge.forward({"text": "x"}, client=c)
    assert res["ok"] and res["answer_ar"] == "تم التنفيذ" and seen["secret"] == "s3"


def test_every_role_card_has_a_sourced_playbook_and_the_box_css_is_on_palette():
    from pathlib import Path

    for r in team.team():
        assert r["playbook"], r["key"]
        assert all(m["source"].startswith("https://") for m in r["playbook"])
    css = Path("src/web/static/css/narjis-os.css").read_text()
    block = css[css.index("Owner command box"):]
    assert palette.clean(block)
