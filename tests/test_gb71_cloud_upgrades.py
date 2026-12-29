"""Regression tests for GB-71 cloud audit fixes:
- client_fit false-positive healthcare fix + nonprofit/maintenance sectors
- hunter usable-contact gate & aggregator-site guard
- WPS Office Templates demo/proposal palette compliance
- 3D holographic voice avatar stage + xAI/Groq fallback chain
"""
from pathlib import Path

from src.core.model_provider import ModelProviderType
from src.services import client_fit
from src.services.narjis_os import hunter, palette


def test_client_fit_does_not_misclassify_nonprofit_or_sahih_as_clinic():
    assert client_fit.sector(None, "جمعية كفاءة للتشغيل والصيانة") in ("nonprofit", "maintenance")
    assert client_fit.sector(None, "شركة الحلول الصحيحة للأعمال") != "healthcare"
    assert client_fit.sector(None, "عيادة النخبة للأسنان") == "healthcare"


def test_hunter_usable_contact_and_aggregator_guard():
    assert hunter.is_aggregator_site("https://weworkremotely.com/remote-jobs/123")
    assert not hunter.is_aggregator_site("https://kafaa.org.sa")

    no_contact = hunter.Finding(source="hn", ext_id="1", title="Need chatbot", text="hi", url="https://news.ycombinator.com/item?ext_id=1")
    assert not hunter.has_usable_contact(no_contact)

    agg_only = hunter.Finding(source="wwr", ext_id="2", title="Need bot", text="hi", url="https://weworkremotely.com/1", site="https://weworkremotely.com")
    assert not hunter.has_usable_contact(agg_only)

    with_email = hunter.Finding(source="hn", ext_id="3", title="Need bot", text="hi", url="https://news.ycombinator.com/item?ext_id=3", contact="ceo@acme.sa")
    assert hunter.has_usable_contact(with_email)

    bid = hunter.Finding(source="freelancer", ext_id="4", title="Need bot", text="hi", url="https://www.freelancer.com/projects/123")
    assert hunter.has_usable_contact(bid)


def test_upgraded_wps_and_voice_assets_have_zero_palette_violations():
    for rel in (
        "src/web/templates/bot_demo.html",
        "src/web/static/css/narjis-os.css",
        "src/web/templates/narjis_proposal.html",
        "src/web/static/css/voice-stage.css",
    ):
        assert palette.violations(rel, Path(rel).read_text(encoding="utf-8")) == []


def test_xai_provider_registered_in_enum():
    assert ModelProviderType.XAI.value == "xai"
