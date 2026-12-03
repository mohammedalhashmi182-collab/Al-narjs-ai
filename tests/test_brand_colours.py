"""Public claims and the current Al-Narjis colour restrictions."""
import colorsys
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src" / "web"
OWNER_TEMPLATES = {
    "agents.html",
    "base.html",
    "company.html",
    "dashboard.html",
    "executions.html",
    "owner_automation.html",
    "owner_command.html",
    "sales_dashboard.html",
    "sales_demo.html",
    "sales_lead.html",
    "sales_proposal.html",
    "schedules.html",
    "workflows.html",
}
OWNER_CSS = {"narjis-owner-agentic.css"}

HEX = re.compile(r"#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")
RGB = re.compile(r"rgba?\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})")
_DATA_URI = re.compile(r"data:[a-zA-Z0-9.+-]+/[a-zA-Z0-9.+-]+;base64,[A-Za-z0-9+/=]+")
# Platform names, not «غسلة» and not the abandoned-cart phrase «سلة متروكة».
_INTEGRATION = re.compile(
    r"(?i:\b(?:Salla|Zid)\b)|(?<!غ)سلة(?! متروكة)|(?<![\u0600-\u06FF])زد(?![\u0600-\u06FF])"
)


def _channels(raw: str) -> tuple[int, int, int] | None:
    if len(raw) == 3:
        raw = "".join(ch * 2 for ch in raw)
    try:
        return tuple(int(raw[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
    except ValueError:
        return None


def _public_files():
    """Public templates, hand-written public CSS, plus JS and SVG."""
    templates = ROOT / "templates"
    if templates.exists():
        for path in templates.rglob("*.html"):
            if path.name not in OWNER_TEMPLATES:
                yield path
    css = ROOT / "static" / "css"
    if css.exists():
        for path in css.glob("*.css"):
            if path.name in OWNER_CSS or path.name.endswith("-tw.css"):
                continue
            yield path
    yield ROOT / "static" / "brand" / "vnext" / "tokens.css"
    for path in ROOT.rglob("*"):
        if path.suffix.lower() in {".js", ".svg"}:
            yield path


def _claim_kinds(line: str) -> set[str]:
    found: set[str] = set()
    if "النرجس AI" in line:
        found.add("brand")
    if "قبل الضريبة" in line:
        found.add("before_tax")
    if _INTEGRATION.search(line):
        found.add("integration")
    return found


def test_public_surfaces_have_no_forbidden_claims():
    """Public templates, static text, and owner_studio carry no forbidden claim.

    That is a Salla/Zid integration mention, the brand form «النرجس AI», or
    «قبل الضريبة». Colours are not checked. Owner-console templates other
    than owner_studio stay out of this scan.
    """
    hits = []
    for path in _public_files():
        if not path.is_file():
            continue
        if path.name.startswith("owner_") and path.name != "owner_studio.html":
            continue
        text = _DATA_URI.sub("", path.read_text(encoding="utf-8", errors="replace"))
        rel = path.relative_to(ROOT).as_posix()
        for number, line in enumerate(text.splitlines(), 1):
            fresh = _claim_kinds(line)
            if fresh:
                hits.append(f"{rel}:{number} {','.join(sorted(fresh))}")
    assert not hits, hits


def _is_retired_colour(red: int, green: int, blue: int) -> bool:
    if max(red, green, blue) <= 50:
        return True
    hue, saturation, _ = colorsys.rgb_to_hsv(red / 255, green / 255, blue / 255)
    return 10 <= hue * 360 <= 49 and red > green and saturation >= 0.24


def test_narjis_visual_sources_exclude_orange_and_black():
    paths = set(_public_files())
    paths.update((ROOT / "templates").rglob("*.html"))
    paths.update((ROOT / "static" / "css").rglob("*.css"))
    paths.update((ROOT / "static" / "brand").rglob("*.css"))
    hits = []
    for path in sorted(paths):
        body = _DATA_URI.sub("", path.read_text(encoding="utf-8"))
        for number, line in enumerate(body.splitlines(), 1):
            colours = [_channels(m.group(1)) for m in HEX.finditer(line)]
            colours += [tuple(map(int, m.groups())) for m in RGB.finditer(line)]
            if any(c and max(c) <= 255 and _is_retired_colour(*c) for c in colours):
                hits.append(f"{path.name}:{number}")
    assert not hits, hits
