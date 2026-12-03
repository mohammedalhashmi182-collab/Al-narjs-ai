"""Client brand capture for the personalised demo and proposal."""

from __future__ import annotations

import socket

import httpx
import pytest

from src.services import client_brand as cb

PAGE = """<!doctype html><html><head>
<title>متجر الورد الأبيض | أجمل الورود</title>
<meta property="og:site_name" content="الورد الأبيض">
<meta name="theme-color" content="#7a1f5c">
<meta property="og:image" content="/banner.jpg">
<link rel="icon" href="/favicon-32.png" sizes="32x32">
<link rel="apple-touch-icon" href="/apple.png">
<script type="application/ld+json">{"@type":"Organization","name":"White Rose","logo":"https://cdn.example.com/logo.png"}</script>
</head><body></body></html>"""


@pytest.fixture
def public(monkeypatch):
    async def ok(host):
        return None
    monkeypatch.setattr(cb, "_assert_public", ok)


def _client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=False)


async def test_fetch_brand_reads_name_logo_and_colour(public):
    def handler(req):
        if req.url.path == "/":
            return httpx.Response(200, text=PAGE, headers={"content-type": "text/html; charset=utf-8"})
        return httpx.Response(404)

    async with _client(handler) as c:
        b = await cb.fetch_brand("whiterose.example", client=c)
    assert b["name"] == "الورد الأبيض"
    assert b["logo_url"] == "https://cdn.example.com/logo.png"
    assert b["color"] == "#7A1F5C"
    assert b["image_url"] == "https://whiterose.example/banner.jpg"
    assert b["source"] == "auto"


async def test_redirects_are_followed_and_revalidated(monkeypatch):
    seen = []

    async def guard(host):
        seen.append(host)
        if host == "169.254.169.254":
            raise cb.BrandFetchError("private_address")

    monkeypatch.setattr(cb, "_assert_public", guard)

    def handler(req):
        return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data"})

    async with _client(handler) as c:
        with pytest.raises(cb.BrandFetchError):
            await cb.fetch_brand("https://shop.example", client=c)
    assert seen == ["shop.example", "169.254.169.254"]


@pytest.mark.parametrize("url", ["ftp://x.example", "https://user:pw@x.example", "https://x.example:8080", ""])
def test_bad_urls_are_refused(url):
    with pytest.raises(cb.BrandFetchError):
        cb.normalize_url(url)


async def test_private_hosts_are_refused(monkeypatch):
    """Private addresses are refused without a real DNS lookup.

    pytest-socket blocks socket.getaddrinfo. The stub returns the literal
    host so the production private-address check still runs.
    """

    def fake_getaddrinfo(host, port, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (host, 0))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    with pytest.raises(cb.BrandFetchError):
        await cb._assert_public("127.0.0.1")
    with pytest.raises(cb.BrandFetchError):
        await cb._assert_public("10.0.0.5")


def test_manual_values_and_view():
    b = cb.merge_manual({"name": "A", "source": "auto"}, color="#fc0", logo_url="https://x.example/l.png")
    assert b["color"] == "#FFCC00" and b["source"] == "auto+manual"
    v = cb.brand_view({"brand": b}, "Fallback")
    assert v["has"] and v["ink"] == "#2d4968" and v["name"] == "A"
    assert cb.brand_view({}, "شركة")["name"] == "شركة"
    with pytest.raises(cb.BrandFetchError):
        cb.merge_manual({}, color="red")
    with pytest.raises(cb.BrandFetchError):
        cb.merge_manual({}, logo_url="javascript:alert(1)")


def test_dominant_colour_ignores_white_and_grey():
    from io import BytesIO
    from PIL import Image

    img = Image.new("RGBA", (20, 20), (255, 255, 255, 255))
    for x in range(10):
        for y in range(20):
            img.putpixel((x, y), (200, 30, 60, 255))
    buf = BytesIO(); img.save(buf, "PNG")
    c = cb.dominant_colour(buf.getvalue())
    assert c and c.startswith("#") and int(c[1:3], 16) > 150 and int(c[3:5], 16) < 80
