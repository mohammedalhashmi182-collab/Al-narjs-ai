"""Guards for the cinematic homepage layer: assets, fallback, and claims."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LANDING = ROOT / "src/web/templates/landing.html"
CSS = ROOT / "src/web/static/css/narjis-cinematic.css"
JS = ROOT / "src/web/static/js/narjis-cinematic.js"








def test_homepage_has_no_appointment_or_booking_wording():
    html = LANDING.read_text(encoding="utf-8")
    lowered = html.lower()
    for banned in (
        "تنظيم المواعيد",
        "الحجوزات",
        "احجز",
        "appointment",
        "booking",
        "book a diagnosis",
    ):
        assert banned.lower() not in lowered, banned
