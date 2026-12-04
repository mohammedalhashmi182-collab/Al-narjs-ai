"""Palette guard: no orange/amber/yellow and no black or near-black fills.

Owner rule (5 Dec 2026): the site uses the homepage palette only. The homepage
tokens are white, paper #f2f3f5, soft #f0eee8, ink #111 for TEXT, the grey
border #e5e5e5, Tailwind blue-600 (#155dfc) as the action colour and
green-500/green-700 for "online" dots.

This test fails when any file under SCAN_DIRS (the /demos/* prototypes and their
samples thumbnails; NOT the main site) brings back
  * an orange / amber / gold / yellow colour (hex, rgb(), hsl(), named, or a
    Tailwind orange-/amber-/yellow- class), or
  * a black or near-black FILL: background, background-color, fill,
    stop-color, border and outline colours with an opaque near-black value,
    or the Tailwind bg-black / bg-[#111] / bg-neutral-900 style classes.

Plain dark TEXT colour is fine, and translucent black (shadows, scrims, the
bg-black/10 greys the homepage uses) is fine: only opaque fills are checked.
Only the files in ALLOWED_FILES are skipped; keep that list short.
"""
from __future__ import annotations

import colorsys
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Scope (owner, 5 Dec 2026): the MAIN alnarjisai.com site is the fixed reference and is never
# restyled. This guard covers the /demos/* prototypes and their samples thumbnails, plus any
# new work that is added to SCAN_DIRS later.
SCAN_DIRS = ("src/web/static/demos", "src/web/static/img/samples")
SCAN_EXT = {".css", ".html", ".js", ".py", ".svg", ".xml", ".json", ".txt"}

# Third-party libraries and the voice-orb files that ship in a separate change.
ALLOWED_FILES = {
    "src/web/static/voice-live.html",
    "src/web/static/voice-demo.html",
    "src/web/static/js/voice-orb.js",
    "src/web/static/css/voice-aurora.css",
    "src/web/static/css/voice-narjis-wave.css",
}
ALLOWED_PREFIXES = ("src/web/static/vendor/", "src/web/static/voice-demo/")

COLOR_RE = re.compile(
    r"#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})\b"
    r"|rgba?\(\s*[\d.]+\s*[, ]\s*[\d.]+\s*[, ]\s*[\d.]+\s*(?:[,/]\s*[0-9.]+%?)?\s*\)"
    r"|hsla?\(\s*-?[\d.]+(?:deg)?\s*[, ]\s*[\d.]+%\s*[, ]\s*[\d.]+%\s*(?:[,/]\s*[0-9.]+%?)?\s*\)",
    re.I,
)
RGB_RE = re.compile(r"rgba?\(\s*([\d.]+)\s*[, ]\s*([\d.]+)\s*[, ]\s*([\d.]+)\s*(?:[,/]\s*([0-9.]+%?))?\s*\)", re.I)
HSL_RE = re.compile(r"hsla?\(\s*(-?[\d.]+)(?:deg)?\s*[, ]\s*([\d.]+)%\s*[, ]\s*([\d.]+)%\s*(?:[,/]\s*([0-9.]+%?))?\s*\)", re.I)
DECL_RE = re.compile(r"(?<![\w-])(--[\w-]+|[a-zA-Z-]+)\s*:\s*([^;{}\"'`]{1,700})")
NAMED_ORANGE = re.compile(r"(?<![\w-])(?:darkorange|orangered|orange|amber|tomato|coral|gold)(?![\w-])", re.I)
TW_ORANGE = re.compile(r"(?<![\w])(?:[a-z-]+:)*[a-z-]+-(?:orange|amber|yellow)-\d{2,3}\b")
TW_BLACK = re.compile(
    r"(?<![\w/\[-])(?:[a-z-]+:)*(?:bg|from|via|to|border|ring|fill|stroke|divide|outline)-"
    r"(?:black(?![/\\\w-])|(?:neutral|zinc|stone|gray|slate)-(?:900|950)\b(?![/\\])"
    r"|\[#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})\](?!/))"
)


# SVG/HTML attributes and JS assignments that paint a fill.
ATTR_FILL_RE = re.compile(
    r"(?<![\w-])(fill|stop-color|bgcolor|fillStyle|backgroundColor|background)\s*[=:]\s*[\"']([^\"']{1,200})[\"']",
    re.I,
)
BLACK_WORD = re.compile(r"(?<![\w#-])black(?![\w-])", re.I)


def _rgba(tok: str):
    if tok[0] == "#":
        h = tok[1:]
        if len(h) in (3, 4):
            h = "".join(c * 2 for c in h)
        r, g, b = (int(h[i : i + 2], 16) for i in (0, 2, 4))
        a = int(h[6:8], 16) / 255 if len(h) == 8 else 1.0
        return r, g, b, a
    if tok.lower().startswith("rgb"):
        m = RGB_RE.match(tok)
        r, g, b = (float(x) for x in m.groups()[:3])
        a = m.group(4)
        a = 1.0 if a is None else (float(a[:-1]) / 100 if a.endswith("%") else float(a))
        return r, g, b, a
    m = HSL_RE.match(tok)
    h, s, l = float(m.group(1)), float(m.group(2)) / 100, float(m.group(3)) / 100
    a = m.group(4)
    a = 1.0 if a is None else (float(a[:-1]) / 100 if a.endswith("%") else float(a))
    r, g, b = colorsys.hls_to_rgb((h % 360) / 360, l, s)
    return r * 255, g * 255, b * 255, a


def _lum(r, g, b):
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255


def _is_orange(r, g, b, a):
    if a < 0.05:
        return False
    h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
    h *= 360
    return 8 <= h <= 62 and ((s >= 0.40 and v >= 0.35) or (0.10 <= s < 0.40 and v >= 0.85))


def _is_nearblack(r, g, b, a):
    return a >= 0.85 and _lum(r, g, b) < 0.12 and (max(r, g, b) - min(r, g, b)) < 60


def _fill_prop(prop: str) -> bool:
    p = prop.lower()
    if p in {"background", "background-color", "background-image", "fill", "stop-color"}:
        return True
    if p.startswith("border") or p.startswith("outline"):
        return True
    return p.startswith("--") and bool(re.search(r"(bg|sand|canvas|surface|panel|cream|dark|night|paper|card)", p))


def _files():
    for d in SCAN_DIRS:
        for path in (ROOT / d).rglob("*"):
            if not path.is_file() or path.suffix.lower() not in SCAN_EXT:
                continue
            rel = path.relative_to(ROOT).as_posix()
            if rel in ALLOWED_FILES or rel.startswith(ALLOWED_PREFIXES) or ".min." in rel:
                continue
            if "/node_modules/" in rel or "/__pycache__/" in rel:
                continue
            yield rel, path


def _violations(rel: str, text: str) -> list[str]:
    out: list[str] = []
    for m in COLOR_RE.finditer(text):
        try:
            r, g, b, a = _rgba(m.group(0))
        except Exception:
            continue
        if _is_orange(r, g, b, a):
            out.append(f"{rel}: orange/amber colour {m.group(0)}")
    for m in DECL_RE.finditer(text):
        prop, value = m.group(1), m.group(2)
        if NAMED_ORANGE.search(value) and not prop.startswith("--font"):
            if prop.lower() in {"color", "background", "background-color", "border", "border-color", "fill", "stroke", "outline"} or prop.startswith("--"):
                out.append(f"{rel}: orange named colour in {prop}")
        if _fill_prop(prop):
            if BLACK_WORD.search(value):
                out.append(f"{rel}: black fill {prop}: black")
            for c in COLOR_RE.finditer(value):
                try:
                    r, g, b, a = _rgba(c.group(0))
                except Exception:
                    continue
                if _is_nearblack(r, g, b, a):
                    out.append(f"{rel}: black fill {prop}: {c.group(0)}")
    for m in ATTR_FILL_RE.finditer(text):
        tag_start = text.rfind("<", 0, m.start())
        if text[tag_start : tag_start + 6].lower() in ("<text ", "<tspan"):
            continue  # SVG text colour is text colour, not a fill panel
        for c in COLOR_RE.finditer(m.group(2)):
            r, g, b, a = _rgba(c.group(0))
            if _is_nearblack(r, g, b, a):
                out.append(f"{rel}: black fill {m.group(1)}={c.group(0)}")
    for m in TW_ORANGE.finditer(text):
        out.append(f"{rel}: tailwind orange/amber class {m.group(0)}")
    for m in TW_BLACK.finditer(text):
        tok = m.group(0)
        hexm = re.search(r"\[#([0-9a-fA-F]+)\]", tok)
        if hexm:
            r, g, b, a = _rgba("#" + hexm.group(1))
            if not _is_nearblack(r, g, b, a):
                continue
        out.append(f"{rel}: tailwind black fill class {tok}")
    return out


def test_no_orange_or_black_fills_anywhere():
    problems: list[str] = []
    for rel, path in _files():
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        problems.extend(_violations(rel, text))
    assert not problems, "Orange/amber or black fills are banned:\n" + "\n".join(sorted(set(problems))[:80])


def test_guard_catches_what_it_should():
    assert _violations("x.css", ".a{background:#111}")
    assert _violations("x.css", ".a{background-color: rgb(6,6,7)}")
    assert _violations("x.css", ".a{border:1px solid #000}")
    assert _violations("x.css", ".a{color:#ff5a36}")
    assert _violations("x.css", ".a{color:orange}")
    assert _violations("x.html", '<a class="bg-black px-2">')
    assert _violations("x.html", '<a class="hover:bg-[#111]">')
    assert _violations("x.html", '<a class="text-amber-700">')
    # allowed: text colour, translucent blacks, homepage tokens
    assert not _violations("x.css", ".a{color:#111;background:#155dfc;border:1px solid #e5e5e5}")
    assert not _violations("x.css", ".a{background:rgba(0,0,0,.2);box-shadow:0 1px 3px rgba(0,0,0,.5)}")
    assert not _violations("x.html", '<a class="bg-black/20 text-black/45 border-black/[0.06] bg-white">')
