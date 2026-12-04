"""Interactive demo prototypes: served, labelled, offline, and free of old-domain or fake proof."""

import re

import pytest
from fastapi.testclient import TestClient

from src.main import app
from src.services import sample_demos

client = TestClient(app)
SLUGS = [d["slug"] for d in sample_demos.DEMOS]
_OLD = "karma" + "ai"  # the retired domain must never appear in these files
_ALLOWED_HOSTS = {"fonts.googleapis.com", "fonts.gstatic.com", "alnarjisai.com", "www.w3.org"}
_IMG_DIR = sample_demos.PAGES_DIR.parent.parent / "img" / "samples"


def test_eight_demos_registered() -> None:
    assert len(SLUGS) == 8
    for slug in SLUGS:
        assert (sample_demos.PAGES_DIR / f"{slug}.html").is_file()


@pytest.mark.parametrize("slug", SLUGS)
def test_demo_page_is_labelled_noindex_and_self_contained(slug: str) -> None:
    res = client.get(f"/demos/{slug}")
    assert res.status_code == 200
    assert "noindex" in res.headers["x-robots-tag"]
    html = res.text
    assert "Demo prototype" in html or "نموذج تجريبي" in html or "Prototipe demo" in html
    assert _OLD not in html.lower()
    for host in re.findall(r"https?://([^/\"'\s)]+)", html):
        assert host in _ALLOWED_HOSTS, host
    for banned in ("fetch(", "XMLHttpRequest", "WebSocket(", "sendBeacon", "apiKey", "api_key"):
        assert banned not in html
    assert "testimonial" not in html.lower()


def test_unknown_demo_is_404_and_index_redirects() -> None:
    assert client.get("/demos/not-a-demo").status_code == 404
    res = client.get("/demos", follow_redirects=False)
    assert res.status_code == 302 and res.headers["location"] == "/ar/samples"


def test_samples_page_lists_every_demo_in_arabic_and_english() -> None:
    ar = client.get("/ar/samples")
    assert ar.status_code == 200
    assert "نماذج أعمالنا" in ar.text and "نموذج تجريبي من النرجس" in ar.text
    en = client.get("/en/samples")
    assert en.status_code == 200 and "Demo prototype by Al Narjis" in en.text
    for slug in SLUGS:
        assert f"/demos/{slug}" in ar.text
        assert f"/demos/{slug}" in en.text
        assert (_IMG_DIR / f"{slug}.svg").is_file()


def test_samples_page_has_no_old_domain_or_fake_proof_and_is_in_sitemap() -> None:
    for path in ("/ar/samples", "/en/samples"):
        low = client.get(path).text.lower()
        assert _OLD not in low
        assert "testimonial" not in low
    assert client.get("/samples", follow_redirects=False).status_code == 301
    assert "/samples" in client.get("/sitemap.xml").text


def test_sample_source_files_do_not_mention_old_domain() -> None:
    files = list(sample_demos.PAGES_DIR.parent.rglob("*")) + list(_IMG_DIR.glob("*.svg"))
    for f in files:
        if f.is_file():
            assert _OLD not in f.read_text(errors="ignore").lower(), f
