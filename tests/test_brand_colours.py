"""Public-copy claims, plus the payment-page blue check.

Owner directive (2 Dec 2026): there is no fixed brand palette, so this file
does not reject green, purple, gold, or beige. Public templates and static
text are checked for new forbidden claims only. A phrase that already exists
on main is scoped for that file and that claim kind; live copy, invoices,
and the logo title are not edited to satisfy the test.

Payment templates still reject a blue failure state.
"""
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


# Owner-requested Saudi search terms (SEO growth branch). These exact phrases name the platforms as
# an audience, or state that the connection is still in development. A claim that a connection
# exists, such as «تكامل سلة» or «Salla integration», is still caught.
_SEARCH_TERMS = (
    "متاجر سلة وزد",
    "Salla and Zid stores",
    "سلة وزد متاحان حالياً",
    "ربط سلة وزد وواتساب للأعمال قيد التطوير",
    "/ar/solutions/salla-zid-stores",
)


def _claim_kinds(line: str) -> set[str]:
    for phrase in _SEARCH_TERMS:
        line = line.replace(phrase, "")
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


def _is_blue(red: int, green: int, blue: int) -> bool:
    chroma = max(red, green, blue) - min(red, green, blue)
    if chroma < 18:
        return False
    hue, _light, sat = colorsys.rgb_to_hls(red / 255, green / 255, blue / 255)
    return 185 <= hue * 360 <= 255 and sat >= 0.15


def test_payment_pages_have_no_blue():
    """Failure state is neutral grey. Blue, including #8eb4ff and #10233f, is not allowed."""
    pages = sorted((ROOT / "templates").glob("payment*.html"))
    assert pages, "payment templates disappeared"
    hits = []
    for path in pages:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            colours: list[tuple[int, int, int]] = []
            for match in HEX.finditer(line):
                channels = _channels(match.group(1))
                if channels:
                    colours.append(channels)
            for match in RGB.finditer(line):
                channels = tuple(int(part) for part in match.groups())
                if all(0 <= channel <= 255 for channel in channels):
                    colours.append(channels)  # type: ignore[arg-type]
            for red, green, blue in colours:
                if _is_blue(red, green, blue):
                    hits.append(f"{path.name}:{number} blue rgb({red},{green},{blue})")
                    break
    assert not hits, hits
