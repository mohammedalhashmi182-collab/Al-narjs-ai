"""Portfolio page: demo design samples, honest labelling, no passwords."""

from fastapi.testclient import TestClient

from src.main import app
from src.services import portfolio

client = TestClient(app)

_PASSWORDS = ("awheba", "siadem", "biadri", "eashal", "deivew")


def test_portfolio_page_lists_five_demo_stores_and_labels_them() -> None:
    page = client.get("/ar/portfolio")
    assert page.status_code == 200
    html = page.text
    assert "نماذج من شغلنا" in html
    assert "نماذج تصميم تجريبية" in html
    assert "وليست نتائج عملاء حقيقيين" in html
    assert "المتاجر محمية بكلمة سر، تواصل معنا ونعطيك رابط الدخول" in html
    assert html.count("شوف المتجر") >= 5
    for store in portfolio.demo_stores():
        assert store["url"] in html
        assert store["image"] in html
        assert store["name_ar"] in html


def test_portfolio_page_never_publishes_passwords_or_fake_proof() -> None:
    for path in ("/ar/portfolio", "/en/portfolio", "/ar/home"):
        html = client.get(path).text.lower()
        for secret in _PASSWORDS:
            assert secret not in html
    assert "testimonial" not in client.get("/en/portfolio").text.lower()


def test_portfolio_has_english_and_is_in_sitemap() -> None:
    english = client.get("/en/portfolio")
    assert english.status_code == 200
    assert "Demo design samples" in english.text
    sitemap = client.get("/sitemap.xml").text
    assert "https://alnarjisai.com/ar/portfolio" in sitemap


def test_homepage_links_to_portfolio() -> None:
    html = client.get("/ar/home").text
    assert 'href="/ar/portfolio"' in html
    assert client.get("/en/home").text.count('href="/en/portfolio"') >= 1


def test_portfolio_images_exist() -> None:
    for store in portfolio.demo_stores():
        assert client.get(store["image"]).status_code == 200
