"""/demo/bot/<slug> shows Al-Qareen's checked demo when the registration carries a showcase."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool
from src.db.session import Base
from src.models import ClientProject
from src.services.narjis_os import demo_showcase

SECRET = "s3cret-for-tests"
ROOT = Path(__file__).resolve().parents[1]
PAGE = (
    "Nukhba Dental Clinics in Riyadh offer teeth whitening, orthodontics and implants. "
    "Book a visit with our team from Saturday to Thursday."
)
SHOWCASE = {
    "lang": "en",
    "headline": "A WhatsApp assistant that answers patients instantly and books visits for the team",
    "sector": "Dental clinics · Riyadh",
    "problem_title": "Where patient messages get stuck",
    "problems": [
        "Patients asking after hours wait until the next working day",
        "The front desk repeats the same answers all day",
        "Booking requests get lost between calls and chats",
    ],
    "solutions": [
        {"title": "Instant replies", "text": "Answers common questions about services in seconds, day and night."},
        {"title": "Clean hand-offs", "text": "Prices and bookings reach the team with the patient's question."},
        {"title": "One inbox", "text": "Every request the team must handle is listed and summarised."},
    ],
    "faq": [
        {"q": "Do you offer teeth whitening?", "a": "Yes, teeth whitening is one of our services.",
         "topic": "Whitening", "handoff": False},
        {"q": "How much is a whitening session?", "a": "Prices depend on the case, so I've passed this to the team.",
         "topic": "Prices", "handoff": True},
        {"q": "Do you treat children?", "a": "Yes, our clinics welcome patients of all ages, children included.",
         "topic": "Children", "handoff": False},
        {"q": "Can I book tomorrow evening?", "a": "I've asked the team to check tomorrow evening for you.",
         "topic": "Booking", "handoff": True},
    ],
    "services": ["Teeth whitening", "Orthodontics"],
    "brand": {"name": "Nukhba Dental Clinics", "colour": "#0F766E", "ink": "#FFFFFF",
              "logo_url": "https://nukhba.example.sa/logo.png", "image_url": "https://nukhba.example.sa/share.jpg"},
}


@pytest.fixture
async def maker():
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
def app(maker, monkeypatch):
    from src.main import app as fastapi_app

    monkeypatch.setenv("CRON_SECRET", SECRET)
    had = hasattr(fastapi_app.state, "session_factory")
    previous = getattr(fastapi_app.state, "session_factory", None)
    fastapi_app.state.session_factory = maker
    yield fastapi_app
    if had:
        fastapi_app.state.session_factory = previous
    else:
        del fastapi_app.state.session_factory


@pytest.fixture(autouse=True)
def _reset_demo_limits():
    from src.services.narjis_os import demo_register

    demo_register.reset_limits()
    yield
    demo_register.reset_limits()


def _body(showcase=None, **overrides):
    data = {"company_name": "Nukhba Dental Clinics", "source_url": "https://nukhba.example.sa/",
            "page_text": PAGE, "language": "en"}
    if showcase is not None:
        data["showcase"] = showcase
    data.update(overrides)
    return data


async def _call(app, method: str, path: str, payload=None):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        if method == "POST":
            return await client.post(path, json=payload, headers={"x-cron-secret": SECRET})
        return await client.get(path)


async def _count(maker) -> int:
    async with maker() as session:
        return (await session.execute(select(func.count()).select_from(ClientProject))).scalar() or 0


async def test_registration_with_a_showcase_serves_the_approved_demo(app, maker):
    created = await _call(app, "POST", "/api/demo/bot", _body(SHOWCASE))
    assert created.status_code == 200
    slug = created.json()["slug"]
    page = await _call(app, "GET", f"/demo/bot/{slug}")
    assert page.status_code == 200
    assert "noindex" in page.headers["x-robots-tag"]
    html = page.text
    assert '<html lang="en" dir="ltr">' in html and "Nukhba Dental Clinics" in html
    assert SHOWCASE["headline"] in html and 'id="nd-data"' in html
    assert "/static/js/narjis-showcase.js" in html and "/static/demos/demo.css" in html
    assert all(f'data-tab="{key}"' in html for key in ("live", "logs", "how"))
    assert 'class="dm-logo" src="https://nukhba.example.sa/logo.png"' in html
    assert 'class="dm-photo" src="https://nukhba.example.sa/share.jpg"' in html
    assert "--brand:#0F766E" in html
    # Prices come from the catalog, the contact is the voice agent and the company email.
    assert "399 SAR" in html and "790 SAR" in html and "1,490 SAR" in html
    assert 'href="/en/voice"' in html and "mailto:AlNarjisai@gmail.com" in html
    assert "https://wa.me/966540799266" in html and "tel:" not in html
    data = json.loads(html.split('id="nd-data">', 1)[1].split("</script>", 1)[0])
    assert data["live"] == f"/api/demo-bot/{slug}/chat" and len(data["faq"]) == 4


async def test_registering_again_adds_the_showcase_to_the_same_link(app, maker):
    first = (await _call(app, "POST", "/api/demo/bot", _body())).json()
    plain = await _call(app, "GET", f"/demo/bot/{first['slug']}")
    assert 'id="nbd"' in plain.text and "nd-data" not in plain.text  # the bot page until a showcase arrives
    again = await _call(app, "POST", "/api/demo/bot", _body(SHOWCASE))
    assert again.json() == first and await _count(maker) == 1
    page = await _call(app, "GET", f"/demo/bot/{first['slug']}")
    assert 'id="nd-data"' in page.text


@pytest.mark.parametrize("change", [
    lambda s: s.update(headline="<script>alert(1)</script> instant replies for you"),
    lambda s: s["faq"][0].update(a="Yes, see https://evil.example for teeth whitening prices"),
    lambda s: [item.update(handoff=True) for item in s["faq"]],
    lambda s: s.update(problems=s["problems"][:2]),
    lambda s: s["brand"].update(colour="red"),
    lambda s: s.update(lang="fr"),
])
async def test_a_showcase_that_fails_the_checks_is_refused(app, maker, change):
    showcase = copy.deepcopy(SHOWCASE)
    change(showcase)
    response = await _call(app, "POST", "/api/demo/bot", _body(showcase))
    assert response.status_code == 422 and response.json()["detail"] == "bad_showcase"
    assert await _count(maker) == 0


def test_doubtful_pictures_are_dropped_and_text_stays_text():
    showcase = copy.deepcopy(SHOWCASE)
    showcase["brand"].update(logo_url="http://nukhba.example.sa/logo.png", image_url="https://x.sa/a.svg")
    showcase["faq"][0]["a"] = "Yes, R&D and teeth whitening are among our services."
    checked = demo_showcase.parse(showcase)
    assert checked["brand"]["logo_url"] is None and checked["brand"]["image_url"] is None
    context = demo_showcase.context(checked, "nukhba-1234")
    assert context["data"]["faq"][0]["a"].startswith("Yes, R&D")
    assert [plan["featured"] for plan in context["plans"]] == [False, True, False]


async def test_arabic_showcase_reads_right_to_left_with_catalog_prices(app, maker):
    showcase = copy.deepcopy(SHOWCASE)
    showcase.update(lang="ar", headline="مساعد واتساب يرد على المرضى فورًا ويحجز للفريق", sector="عيادات أسنان · الرياض")
    showcase["brand"]["name"] = "عيادات النخبة"
    created = await _call(app, "POST", "/api/demo/bot", _body(showcase, language="ar"))
    html = (await _call(app, "GET", f"/demo/bot/{created.json()['slug']}")).text
    assert '<html lang="ar" dir="rtl">' in html and "عيادات النخبة" in html
    assert "790 ر.س" in html and 'href="/ar/voice"' in html


async def test_a_stored_showcase_that_no_longer_validates_falls_back_to_the_bot_page(app, maker):
    created = (await _call(app, "POST", "/api/demo/bot", _body(SHOWCASE))).json()
    async with maker() as session:
        project = (await session.execute(select(ClientProject))).scalar_one()
        meta = json.loads(project.subscription_note)
        meta["showcase"]["headline"] = "<b>tampered</b> headline text here"
        project.subscription_note = json.dumps(meta)
        await session.commit()
    page = await _call(app, "GET", f"/demo/bot/{created['slug']}")
    assert page.status_code == 200 and 'id="nbd"' in page.text and "tampered" not in page.text


def test_the_engine_writes_text_only():
    engine = (ROOT / "src/web/static/js/narjis-showcase.js").read_text(encoding="utf-8")
    assert "textContent" in engine and "innerHTML" not in engine and "eval(" not in engine
    assert (ROOT / "src/web/static/css/narjis-showcase.css").is_file()


@pytest.mark.real_demo
async def test_lead_site_brand_survives_build_and_render(app, maker, monkeypatch):
    from types import SimpleNamespace

    from src.services import client_brand, lead_demo
    from src.services.narjis_os.crawler import Page

    async def fetch(site):
        return {"name": "عيادات النخبة", "logo_url": site + "/logo.png", "color": "#197a79"}

    async def crawl(site, **kwargs):
        return [Page(url=site, title="عيادات النخبة", text=PAGE)]

    monkeypatch.setattr(client_brand, "fetch_brand", fetch)
    lead = SimpleNamespace(company_name="النخبة", segment="unknown", raw_data={"website": "clinic.example.sa"})
    async with maker() as session:
        url = await lead_demo.ensure_demo(session, lead, crawl=crawl)
        await session.commit()
    page = await _call(app, "GET", url.removeprefix(lead_demo.SITE))
    assert page.status_code == 200
    for item in ("عيادات النخبة", "--accent:#197A79", "clinic.example.sa/logo.png", "المواعيد",
                 "التحدي والحل", "الوكلاء المرشحون لنشاطك", "التجربة التفاعلية",
                 'id="nbdForm"', "https://wa.me/966540799266", "0540799266"):
        assert item in page.text
