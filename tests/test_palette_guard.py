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
# Team output templates and owner-OS assets (phase 3): proposals, bot demos, /owner/os.
SCAN_FILES = ("src/web/templates/narjis_proposal.html", "src/web/templates/bot_demo.html",
              "src/web/templates/owner_os.html", "src/web/static/css/narjis-os.css",
              "src/web/static/js/narjis-os.js", "src/web/static/js/narjis-bot-demo.js")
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

from src.services.narjis_os.palette import (  # noqa: E402,F401  shared with the critic
    _is_nearblack, _is_orange, _lum, _rgba,
)
from src.services.narjis_os.palette import violations as _violations  # noqa: E402


def _files():
    for rel in SCAN_FILES:
        if (ROOT / rel).is_file():
            yield rel, ROOT / rel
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


def test_no_orange_or_black_fills_anywhere():
    problems: list[str] = []
    for rel, path in _files():
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        problems.extend(_violations(rel, text))
    assert not problems, "Orange/amber or black fills are banned:\n" + "\n".join(sorted(set(problems))[:80])


def test_guard_catches_black_through_a_css_variable():
    assert _violations("x.html", ":root{--btn:#111111}.b{background: var(--btn)}")
    assert not _violations("x.html", ":root{--btn:#155dfc;--txt:#111}.b{background: var(--btn);color:var(--txt)}")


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
