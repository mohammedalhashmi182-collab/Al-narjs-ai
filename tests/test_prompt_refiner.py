"""Request converter: colloquial wording -> hidden professional brief."""

from __future__ import annotations

import json

import httpx
import pytest

from src.services import prompt_refiner as pr


class _Resp:
    def __init__(self, content):
        self.content = content


class _Provider:
    def __init__(self, content, fail=False):
        self.content, self.fail, self.calls = content, fail, []

    async def complete_with_fallback(self, name, request):
        self.calls.append(request)
        if self.fail:
            raise RuntimeError("down")
        return _Resp(self.content)


@pytest.fixture(autouse=True)
def cloud(monkeypatch):
    pr._cache.clear()
    monkeypatch.setattr(pr, "model_ready", lambda p: p is not None)


BRIEF = "الهدف: تجهيز عرض لمتجر عطور\nالمطلوب: عرض باقة النمو مع رابط الاشتراك\nشكل المخرج: رسالة واتساب قصيرة"


async def test_refine_builds_brief_keeps_original_and_caches():
    p = _Provider(json.dumps({"brief": BRIEF, "questions": ["على أي نظام يبيع المتجر؟"]}, ensure_ascii=False))
    out = await pr.refine("ابي عرض سريع لمتجر العطور", provider=p)
    assert out["refined"] and out["brief"] == BRIEF
    assert out["prompt"].startswith("ابي عرض سريع لمتجر العطور")
    assert out["questions"] == ["على أي نظام يبيع المتجر؟"]
    again = await pr.refine("ابي عرض سريع لمتجر العطور", provider=p)
    assert again == out and len(p.calls) == 1


async def test_no_questions_when_not_allowed_and_cap_at_three():
    p = _Provider(json.dumps({"brief": BRIEF, "questions": ["a?", "b?", "c?", "d?"]}))
    out = await pr.refine("اكتب لي ردود للعملاء", provider=p, allow_questions=False)
    assert out["questions"] == []
    pr._cache.clear()
    out = await pr.refine("اكتب لي ردود للعملاء", provider=p)
    assert len(out["questions"]) == 3


@pytest.mark.parametrize("content,fail", [("not json", False), ('{"brief": "short"}', False), ("", True)])
async def test_falls_back_to_the_words_as_typed(content, fail):
    out = await pr.refine("ابي خطة للحملة بكرة", provider=_Provider(content, fail))
    assert out == {"prompt": "ابي خطة للحملة بكرة", "brief": "", "questions": [], "refined": False}


async def test_no_model_means_no_call(monkeypatch):
    monkeypatch.setattr(pr, "model_ready", lambda p: False)
    p = _Provider(json.dumps({"brief": BRIEF}))
    out = await pr.refine("ابي خطة للحملة بكرة", provider=p)
    assert not out["refined"] and p.calls == []


async def test_system_prompt_forbids_inventing_facts():
    assert "Never add facts" in pr.SYSTEM and "at most 3" in pr.SYSTEM


async def test_command_center_asks_then_runs_with_answers(monkeypatch):
    """The owner command endpoint streams a clarify event, then runs once answered."""
    from src.core.owner_auth import make_session_token
    from src.main import app
    from src.services import team_command

    asked = {"n": 0}

    async def fake_refine(text, **kw):
        asked["n"] += 1
        if kw.get("allow_questions"):
            return {"prompt": text, "brief": BRIEF, "questions": ["مين العميل؟"], "refined": True}
        return {"prompt": text, "brief": BRIEF, "questions": [], "refined": True}

    seen = {}

    async def fake_run(command, **kw):
        seen.update(kw, command=command)
        yield {"type": "final", "text": "تم"}

    async def no_record(*a, **k):
        raise RuntimeError("no db")

    monkeypatch.setattr(pr, "refine", fake_refine)
    monkeypatch.setattr(team_command, "run", fake_run)
    monkeypatch.setattr(team_command, "start_record", no_record)
    cookies = {"narjis_owner": make_session_token()}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", cookies=cookies) as c:
        r = await c.post("/api/owner/team/command", json={"command": "جهزوا عرض لمتجر العطور"})
        assert '"clarify"' in r.text and "مين العميل؟" in r.text and "final" not in r.text
        r = await c.post("/api/owner/team/command", json={"command": "جهزوا عرض لمتجر العطور", "answers": "متجر الورد"})
        assert '"final"' in r.text
    assert seen["brief"] == BRIEF and seen["command"] == "جهزوا عرض لمتجر العطور"
