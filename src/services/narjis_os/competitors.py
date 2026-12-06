"""Competitor notes for the team's shared memory (Najed AI, Sarj AI, Nabrah).

Public-source facts only, written 6 Dec 2026 from the companies' own pages; the long version with links
lives in ``docs/competitors-2026-12-06.md``. ``ensure_memory`` writes the short lessons once so every
writer reads them; it never invents anything.
"""
from __future__ import annotations

from sqlalchemy import select

LESSONS = [
    "منافس: سرج (sarj.ai) صوت ومحادثة للمؤسسات والبنوك بنشر محلي، وأسعاره غير منشورة (عرض سعر). نتفوق بأسعار منشورة وثابتة بالريال. هم أقوى في الصوت والتكامل الثقيل.",
    "منافس: نبرة (nabrah.ai) منصة صوت سعودية بنظام رصيد، وتجربة ابتدائية بـ 7,000 رصيد بدون بطاقة وباقات من 45 ر.س. نتفوق بباقة مُدارة نجهزها على محتوى الشركة وتجربة 24 ساعة من موقعها. هم أقوى في الصوت.",
    "منافس: نجد AI (najed.ai) أداة دخول السوق السعودي للشركات الأجنبية، مو وكيل ردود. وفي نجد لحلول الأعمال «صوت نجدي» صوتي بـ 990 و2,900 و6,900 ر.س شهرياً.",
    "قاعدة الرسائل: لا نذكر منافساً بالاسم ولا نعد بصوت أو مكالمات. ننافس بسعر منشور ثابت وتجربة 24 ساعة على موقع الشركة وتكلفة المحادثة من الكتالوج.",
]


async def ensure_memory(session) -> int:
    """Write the competitor lessons once (checked by kind, not by recency). Returns how many were added."""
    from src.models import Decision
    from src.services.narjis_os import memory

    have = (await session.execute(select(Decision.id).where(
        Decision.actor == memory.ACTOR, Decision.decision == "memory:competitor").limit(1))).first()
    if have:
        return 0
    for text in LESSONS:
        await memory.remember(session, text, kind="competitor", role="competitor_analyst")
    return len(LESSONS)
