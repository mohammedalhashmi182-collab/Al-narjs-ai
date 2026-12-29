"""The downloadable guide carries official prices and official links only."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_public_guide_prices_and_links():
    from src.services import catalog

    path = ROOT / "campaigns/ai-awareness/creative-assets/guide_builder.py"
    source = path.read_text(encoding="utf-8")
    for banned in ("NARJIS50", "خصم", "كوبون", "مجاناً", "مجاني", "تجربة مجانية"):
        assert banned not in source

    prices = dict(re.findall(r'\("(البداية|النمو|الشركات)", "([\d,]+)"\)', source))
    assert prices == {"البداية": "399", "النمو": "790", "الشركات": "1,490"}
    for key, name in (("bidaya", "البداية"), ("numuw", "النمو"), ("sharikat", "الشركات")):
        assert int(catalog.PACKAGES[key]["amount"]) // 100 == int(prices[name].replace(",", ""))

    assert "https://alnarjisai.com/ar/pricing" in source
    assert "https://alnarjisai.com/ar/contact" in source
    assert "RUN python campaigns/ai-awareness/creative-assets/guide_builder.py" in (
        ROOT / "Dockerfile"
    ).read_text(encoding="utf-8")
