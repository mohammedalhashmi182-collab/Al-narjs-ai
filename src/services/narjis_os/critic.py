"""One critic for every outward artifact: outreach, proposals, demos, social posts.

Rules come from the owner (5 Dec 2026) on top of ``draft_qa`` (invented prices,
unbuilt features, guarantees). Returns issue codes; any issue blocks sending or
publishing. Reflection pattern (Andrew Ng): the writer gets the issues back and
rewrites, at most a few rounds, then the item is held.
"""
from __future__ import annotations

import re

from src.services.narjis_os import palette

_LEGACY = re.compile(r"karma[\s_.-]*ai", re.I)
_DISCOUNT = re.compile(
    r"\bdiscount\b|\b\d{1,2}\s?%\s?off\b|\bfree\s+trial\b|\bfor free\b|\bcoupon\b|\bpromo code\b"
    r"|خصم|تخفيض|تجربة\s+مجانية|مجاناً|مجانا|كود\s*خصم|كوبون", re.I)
_TESTIMONIAL = re.compile(
    r"\b(?:our|happy|satisfied)\s+(?:clients|customers)\s+(?:say|love)\b|\btrusted by\s+\d|\b\d[\d,]*\+?\s+(?:clients|customers|businesses)\b"
    r"|عملاؤنا يقولون|يثق بنا\s*\d|أكثر من\s*\d[\d,]*\s*(?:عميل|شركة)", re.I)
_WHATSAPP_PUSH = re.compile(r"(?:we will|we'll|سنرسل|راح نرسل).{0,30}(?:whatsapp|واتساب)", re.I)
_OTHER_DOMAIN_LINK = re.compile(r"https?://(?!(?:www\.)?alnarjisai\.com)[\w.-]+", re.I)


def review(kind: str, text: str, *, html: str = "", allow_links: tuple[str, ...] = (),
           approved_offer: bool = False) -> list[str]:
    """Issue codes for one artifact. ``kind`` is outreach | proposal | post | demo.

    ``approved_offer``: the owner approved one sale on 6 Dec 2026 (``offers``): only its exact wording
    (the half-price sale, the 24-hour trial, and the approved per-contact
    3-day trial code) is let through; any other discount or free offer is still blocked.
    """
    body = text or ""
    discount_view = body
    if approved_offer:
        from src.services.narjis_os import offers

        discount_view = offers.strip_approved(body)
        # Owner-approved 2026-12-13: the per-contact 3-day trial code offer.
        discount_view = re.sub(
            r"تجربة\s+مجانية\s+لمدة\s+3\s+أيام|3-day free trial|three-day free trial",
            "", discount_view, flags=re.I)
    issues: list[str] = []
    if _LEGACY.search(body) or _LEGACY.search(html):
        issues.append("legacy_domain")
    if re.search(r"summary_source|\bmeta\s*[:=]|\bqa\s*[:=]|internal[_ ]only|DO_NOT_CONTACT", body):
        issues.append("internal_marker")
    if _DISCOUNT.search(discount_view):
        issues.append("discount_or_free_offer")
    if _TESTIMONIAL.search(body):
        issues.append("invented_testimonial_or_count")
    if _WHATSAPP_PUSH.search(body):
        issues.append("unsolicited_whatsapp")
    if kind in ("post",):
        foreign = [u for u in _OTHER_DOMAIN_LINK.findall(body) if not any(u.startswith(a) for a in allow_links)]
        if foreign:
            issues.append("non_alnarjis_link")
    if html and not palette.clean(html):
        issues.append("off_palette")
    return issues
