"""Regression: content must never be left invisible by decorative CSS/JS."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
REFRESH = ROOT / "src/web/static/css/narjis-refresh.css"
LANDING = ROOT / "src/web/templates/landing.html"
GLASS = ROOT / "src/web/static/css/narjis-glass-refinement.css"


def _rules(css: str):
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    css = re.sub(r"@media[^{]*\{", "", css)  # flatten one level of @media
    return re.findall(r"([^{}]+)\{([^{}]*)\}", css)


def _targets_grid(selector: str) -> bool:
    # last compound of the selector carries the .grid class: `.grid`, `main .grid`,
    # `.x > .grid`, `div.grid` all style Tailwind's .grid utility elements.
    last = re.split(r"[\s>+~]+", selector.strip())[-1]
    return re.search(r"\.grid(?![\w-])", last) is not None


@pytest.mark.parametrize("sel,hit", [
    (".grid", True), ("main .grid", True), (".x .grid", True), (".x>.grid", True),
    ("div.grid", True), (".grid-cols-2", False), (".grid .card", False), (".mesh", False),
])
def test_grid_selector_matcher(sel, hit):
    assert _targets_grid(sel) is hit


def test_refresh_css_does_not_dim_tailwind_grid_utility():
    for sel, body in _rules(REFRESH.read_text(encoding="utf-8")):
        for s in sel.split(","):
            if _targets_grid(s):
                assert not re.search(r"(^|;|\s)opacity\s*:", body), f"{s.strip()} sets opacity: {body}"


def test_glass_content_is_visible_even_when_observation_is_unavailable():
    css = GLASS.read_text(encoding="utf-8")
    selector = re.search(r"html\.js body\.nj\.ag-glass-refined \.rv\s*\{([^}]*)\}", css)
    assert selector and re.search(r"opacity:\s*1(?:[;}]|$)", selector.group(1))
    assert "transform:none" in selector.group(1)
    assert re.search(r"prefers-reduced-motion:\s*no-preference", css)


NODE_HARNESS = r"""
const listeners = {}, timers = [], observers = [], reduced = process.argv[1] === 'reduce';
const els = [0, 1, 2, 3].map(i => ({ top: i === 0 ? 100 : 5000 + i * 900, cls: new Set(['rv']),
  classList: null, getBoundingClientRect() { return { top: this.top }; } }));
els.forEach(e => e.classList = { add: c => e.cls.add(c), contains: c => e.cls.has(c) });
const mockBackdrop = { classList: { toggle() {} } };
const document = { querySelectorAll: () => els, querySelector: () => mockBackdrop,
  body: { classList: { contains: () => true } } };
const window = { innerHeight: 844, addEventListener: (n, f) => (listeners[n] = f) };
class IntersectionObserver {
  constructor(fn) { this.callback = fn; this.observed = new Set(); observers.push(this); }
  observe(el) { this.observed.add(el); }
  unobserve(el) { this.observed.delete(el); }
}
window.IntersectionObserver = IntersectionObserver;
const setTimeout = (f, ms) => timers.push([f, ms]);
const reduce = reduced;
%s
const result = { afterInit: els.filter(e => e.cls.has('in')).length, timers: timers.length,
  observed: [...observers[0].observed].length };
if (!reduce && observers[0].observed.has(els[2])) {
  observers[0].callback([{target:els[1],isIntersecting:false},{target:els[2],isIntersecting:true}]);
}
result.revealed = els.map(e => e.cls.has('in'));
console.log(JSON.stringify(result));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
@pytest.mark.parametrize("mode", ["normal", "reduce"])
def test_crystal_reveals_only_on_viewport_entry(mode):
    html = LANDING.read_text(encoding="utf-8")
    m = re.search(r"var rvs = .*?(?=    var motion = document)", html, flags=re.S)
    assert m, "reveal block not found in landing.html"
    js = NODE_HARNESS % m.group(0)
    res = json.loads(subprocess.run(["node", "-e", js, mode], capture_output=True, text=True,
                                    check=True, timeout=20).stdout)
    assert res["afterInit"] == 0
    assert res["timers"] == 0
    assert res["observed"] == (4 if mode == "normal" else 0)
    assert res["revealed"] == [False, False, mode == "normal", False]
