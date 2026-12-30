"""The owner-approved sales offer of 6 Dec 2026: annual plans for large companies.

Owner decision (6 Dec 2026, Riyadh):

* Plans are the catalogue's own packages (Starter, Growth, Business); the sale price shown is
  the REAL catalogue price, never a made-up one. Prices are read from ``catalog``, not copied.
* «عرض الجمعة البيضاء الممدد»: the "before" price shown is double the real price and the offer
  is 50% off, so the sale price equals the real catalogue price. Nothing below the real price.
* A 24-hour free trial: a demo agent built from the company's public site, tried for 24 hours.
* No other discount, ever. The existing one-off marketplace floors (store 1,500, content 350,
  ads 600 SAR) are untouched and live in ``marketplace_services``.

The critic blocks every discount or free offer except the exact approved wording below
(``strip_approved``); anything else (for example another percentage) still stops the message.
"""
from __future__ import annotations

import re

from src.services import catalog, payments

OFFER_KEY = "blackfriday-extended-2026"
OFFER_NAME_AR = "عرض الجمعة البيضاء الممدد"
OFFER_NAME_EN = "Extended Black Friday offer"
OFF_PERCENT = 50
TRIAL_HOURS = 24
BILLING = "annual"

# (owner's English name, catalogue key, Arabic name used in messages)
PLAN_MAP = (("Starter", "bidaya", "البداية"), ("Growth", "numuw", "النمو"), ("Business", "sharikat", "الشركات"))


def plans() -> list[dict]:
    """The package table as configured, all numbers computed from the catalogue (SAR, before VAT)."""
    out = []
    for en, key, ar in PLAN_MAP:
        pkg = catalog.PACKAGES[key]
        sale = int(pkg["amount"]) // 100
        out.append({
            "key": key, "name_en": en, "name_ar": ar,
            "before_monthly_sar": sale * 2,          # shown "before" price: double the real price
            "sale_monthly_sar": sale,                # equals the real catalogue price
            "off_percent": OFF_PERCENT,
            "setup_fee_sar": int(pkg.get("setup_fee") or 0) // 100,
            "annual_total_sar": catalog.plan_amount(key, BILLING) // 100,   # what annual checkout actually bills
            "conversations": int(pkg["limits"]["conversations"]),
        })
    return out


def plan(key: str) -> dict:
    return next(p for p in plans() if p["key"] == key or p["name_en"].lower() == str(key).lower())


def reference_amounts() -> set[int]:
    """Riyal amounts the offer may quote (used by the draft checker so the 'before' price is not 'invented')."""
    nums: set[int] = set()
    for p in plans():
        nums.update({p["before_monthly_sar"], p["sale_monthly_sar"], p["setup_fee_sar"], p["annual_total_sar"]})
        nums.add(payments.total_with_vat(p["sale_monthly_sar"] * 100) // 100)
    nums.discard(0)
    return nums


# The only discount / free wording the critic lets through, because the owner approved it.
_APPROVED = re.compile(
    r"خصم\s*(?:50|٥٠)\s*(?:%|٪)|تجربة\s+مجانية\s+(?:لمدة\s+)?(?:24|٢٤)\s+ساعة|(?:24|٢٤)\s+ساعة\s+مجاناً"
    r"|(?:50|٥٠)\s*%\s*off|(?:24|٢٤)[\s-]*hours?\s+free\s+trial|free\s+(?:24|٢٤)[\s-]*hours?\s+trial",
    re.I)


def strip_approved(text: str) -> str:
    """Remove the approved offer wording so the discount rules only see anything beyond it."""
    return _APPROVED.sub(" ", text or "")


def price_line(lang: str, key: str) -> str:
    p = plan(key)
    if lang == "ar":
        setup = "بدون رسوم إعداد" if not p["setup_fee_sar"] else f"رسوم إعداد {p['setup_fee_sar']:,} ر.س مرة واحدة"
        return (f"باقة {p['name_ar']}: بدل {p['before_monthly_sar']:,} ر.س شهرياً صار {p['sale_monthly_sar']:,} ر.س شهرياً "
                f"(خصم 50%)، بفوترة سنوية ({p['annual_total_sar']:,} ر.س للسنة)، و{setup}.")
    setup = "no setup fee" if not p["setup_fee_sar"] else f"one-time setup fee {p['setup_fee_sar']:,} SAR"
    return (f"{p['name_en']} plan: was {p['before_monthly_sar']:,} SAR a month, now {p['sale_monthly_sar']:,} SAR a month "
            f"(50% off), billed annually ({p['annual_total_sar']:,} SAR a year), {setup}.")


def offer_block(lang: str) -> list[str]:
    """The lines every sequence email carries when it mentions the offer (all three plans, then the trial)."""
    if lang == "ar":
        lines = [f"{OFFER_NAME_AR}:"] + ["• " + price_line("ar", k) for _, k, _ in PLAN_MAP]
        lines += ["• تجربة مجانية لمدة 24 ساعة: نبني لكم وكيلاً من محتوى موقعكم وتجربونه بدون أي التزام.",
                  "الأسعار قبل ضريبة القيمة المضافة. التفاصيل الكاملة: https://alnarjisai.com/ar/pricing"]
    else:
        lines = [f"{OFFER_NAME_EN}:"] + ["• " + price_line("en", k) for _, k, _ in PLAN_MAP]
        lines += ["• 24-hour free trial: we build an agent from your own website content and you try it with no commitment.",
                  "Prices exclude VAT. Full details: https://alnarjisai.com/en/pricing"]
    return lines


def table() -> dict:
    """Owner panel view (30 Dec 2026): official package prices only, no discount or old sale."""
    rows = []
    for en, key, ar in PLAN_MAP:
        pkg = catalog.PACKAGES[key]
        price = int(pkg["amount"]) // 100
        rows.append({"key": key, "name_en": en, "name_ar": ar, "before_monthly_sar": price,
                     "sale_monthly_sar": price, "off_percent": 0,
                     "setup_fee_sar": int(pkg.get("setup_fee") or 0) // 100,
                     "annual_total_sar": catalog.plan_amount(key, BILLING) // 100,
                     "conversations": int(pkg["limits"]["conversations"])})
    return {"offer": "official-packages", "name_ar": "الباقات الرسمية", "name_en": "Official packages",
            "off_percent": 0, "trial_hours": 0, "billing": "monthly", "plans": rows,
            "marketplace_floors_sar": {"store": 1500, "content": 350, "ads": 600},
            "note_ar": "الأسعار الرسمية: البداية 399، النمو 790، الشركات 1,490 ر.س شهرياً. لا خصومات."}
