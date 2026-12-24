"""«تسعير الطلبات الخارجية» — approved minimum prices for external client requests.

Owner approval, 23 Dec 2026. Mohammed Alhashmi's preferred name for this table is
«تسعير الطلبات الخارجية». Every discovered request is tested service by service
against this table, so automation decides "apply" or "skip" from an explicit rule
instead of guessing. A request is skipped only when its posted budget is provably
below the minimum of the service it asks for. A request with no posted budget is
not judged on price.

These are hunting floors for external requests. They are NOT the official package
prices of alnarjisai.com (البداية 399، النمو 790، الشركات 1,490 ريال شهرياً),
which stay in ``src/services/catalog.py`` and are never changed or discounted here.
Indian Rupee (INR) leads and Hsoub platforms (خمسات / مستقل) stay rejected before
any price test.
"""
from __future__ import annotations

import math
import re
from typing import Any, Optional

SAR_PER_USD = 3.75  # the riyal's official peg
TABLE_TITLE_AR = "تسعير الطلبات الخارجية"

# Units of the currency per 1 USD. Used only when a request carries no live exchange rate
# (Freelancer sends its own rate, which is preferred). Gulf currencies are officially pegged.
PER_USD: dict[str, float] = {
    "USD": 1.0, "SAR": 3.75, "AED": 3.6725, "QAR": 3.64, "BHD": 0.376, "OMR": 0.3845, "JOD": 0.709,
    "EUR": 0.92, "GBP": 0.79, "CAD": 1.38, "AUD": 1.52, "CHF": 0.88, "KWD": 0.307, "EGP": 49.0,
    "SGD": 1.34, "NZD": 1.68, "SEK": 10.5, "NOK": 10.8, "DKK": 6.9, "ZAR": 18.0, "TRY": 35.0,
    "MYR": 4.5, "PKR": 278.0, "BDT": 120.0, "PHP": 58.0, "IDR": 16000.0, "MAD": 10.0, "JPY": 150.0,
}

MINIMUMS: dict[str, dict[str, Any]] = {
    "chatbot": {"key": "agents", "sar": 399, "unit": "project",
                "name_ar": "وكلاء الذكاء الاصطناعي والأتمتة / البوتات", "name_en": "AI agents / automation / bots"},
    "store": {"key": "store", "sar": 1490, "unit": "project",
              "name_ar": "بناء المتاجر (سلة / زد / شوبيفاي)", "name_en": "Store build (Salla / Zid / Shopify)"},
    "web_design": {"key": "web_design", "sar": 1490, "unit": "project",
                   "name_ar": "تصميم موقع خدمات (صفحة هبوط أو موقع تعريفي حتى 5 صفحات)",
                   "name_en": "Service website design (landing page or corporate site up to 5 pages)"},
    "ads": {"key": "ads", "sar": 790, "unit": "project",
            "name_ar": "التسويق والإعلانات (بدون فيديو)", "name_en": "Marketing & ads (non-video)"},
    "content": {"key": "content", "sar": 350, "unit": "project",
                "name_ar": "كتابة المحتوى العربي والترجمة (باقة أسبوعية)",
                "name_en": "Arabic content writing & translation (weekly package)"},
    "copy": {"key": "copy", "sar": 350, "unit": "project",
             "name_ar": "تحرير المحتوى الإنجليزي", "name_en": "English content editing"},
    "document": {"key": "document", "sar": 299, "unit": "project",
                 "name_ar": "تنسيق المستندات والعروض (حتى 15 شريحة)",
                 "name_en": "Document & presentation formatting (deck up to 15 slides)"},
    "hourly": {"key": "hourly", "sar": 75, "unit": "hour",
               "name_ar": "الأعمال بالساعة", "name_en": "Hourly work"},
}
ORDER = ("chatbot", "store", "web_design", "ads", "content", "copy", "document", "hourly")

_MARKETING = re.compile(
    r"\b(?:marketing|social\s+media\s+(?:management|marketing)|ad\s+campaign|ads\s+campaign|"
    r"(?:facebook|instagram|google|meta|tiktok|snapchat)\s+ads|media\s+buying|seo)\b|تسويق|حملة\s+إعلانية|إعلانات",
    re.I)
_HOURLY_WORDS = re.compile(r"\b(?:per\s+hour|hourly|/\s*h(?:ou)?r\b|an\s+hour)|بالساعة|في الساعة", re.I)


def minimum_sar(line: str) -> int:
    return int(MINIMUMS[line]["sar"])


def table() -> list[dict[str, Any]]:
    """«تسعير الطلبات الخارجية»: the approved table for the owner panel, charter and briefs."""
    out = []
    for line in ORDER:
        m = MINIMUMS[line]
        out.append({"line": line, "key": m["key"], "name_ar": m["name_ar"], "name_en": m["name_en"],
                    "minimum_sar": m["sar"], "minimum_usd": round(m["sar"] / SAR_PER_USD),
                    "unit": m["unit"]})
    return out


def table_ar() -> list[str]:
    rows = []
    for r in table():
        unit = " للساعة" if r["unit"] == "hour" else ""
        rows.append(f"{r['name_ar']}: {r['minimum_sar']:,} ريال{unit} (حوالي {r['minimum_usd']:,} دولار)")
    return rows


def usd_per_unit(currency: str, exchange_rate: Any = None) -> Optional[float]:
    """USD for one unit of ``currency``. A live rate wins; otherwise the standard table."""
    try:
        live = float(exchange_rate) if exchange_rate not in (None, "") else None
    except (TypeError, ValueError):
        live = None
    if live and math.isfinite(live) and live > 0:
        return live
    code = (currency or "").upper()
    return (1.0 / PER_USD[code]) if code in PER_USD else None


def to_sar(amount: Any, currency: str, exchange_rate: Any = None) -> Optional[float]:
    try:
        value = float(amount)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value):
        return None
    rate = usd_per_unit(currency, exchange_rate)
    return None if rate is None else value * rate * SAR_PER_USD


def classify(text: str, *, hourly: bool = False) -> Optional[str]:
    """Which priced line a request belongs to, or None when it is not one of our priced services."""
    from src.services.narjis_os import freelancer_bid as fb
    from src.services.narjis_os import marketplace_services as ms

    if hourly:
        return "hourly"
    t = text or ""
    if fb.SCOPE_IN.search(t):
        return "chatbot"
    line = ms.detect(t)
    if line:
        return line
    if _MARKETING.search(t) and not re.search(r"\bvideo|فيديو", t, re.I):
        return "ads"
    return None


def _num(v: Any) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) and f > 0 else None


def budget_ceiling(budget: Optional[dict]) -> Optional[float]:
    """The most the client posted they will pay (maximum, else minimum). None when not posted."""
    b = budget or {}
    return _num(b.get("maximum")) or _num(b.get("minimum"))


def evaluate(*, title: str = "", text: str = "", budget: Optional[dict] = None, hourly: Optional[bool] = None,
             exchange_rate: Any = None, line: Optional[str] = None) -> dict[str, Any]:
    """Explicit price test. ``verdict``: pass | below_minimum | inr | no_budget | unpriced_service | unknown_currency."""
    from src.services.narjis_os import hunter

    budget = budget or {}
    full = f"{title}\n{text}"
    is_hourly = bool(hourly) if hourly is not None else (
        budget.get("type") == "hourly" or bool(_HOURLY_WORDS.search(full)))
    service = "hourly" if is_hourly else (line or classify(full))
    currency = str(budget.get("currency") or "").upper()
    res: dict[str, Any] = {"line": service, "hourly": is_hourly, "currency": currency or None,
                           "budget_ceiling": budget_ceiling(budget), "budget_sar": None,
                           "minimum_sar": minimum_sar(service) if service in MINIMUMS else None}
    if hunter.priced_in_inr(budget, title, text):
        return {**res, "verdict": "inr", "ok": False}
    if service not in MINIMUMS:
        return {**res, "verdict": "unpriced_service", "ok": True}
    ceiling = res["budget_ceiling"]
    if ceiling is None:
        return {**res, "verdict": "no_budget", "ok": True}
    sar = to_sar(ceiling, currency, exchange_rate)
    if sar is None:
        return {**res, "verdict": "unknown_currency", "ok": True}
    res["budget_sar"] = round(sar, 2)
    below = sar < res["minimum_sar"] - 1e-6
    return {**res, "verdict": "below_minimum" if below else "pass", "ok": not below}
