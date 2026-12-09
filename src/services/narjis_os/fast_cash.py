"""24-hour 'fast cash' focus for the owner-panel team (owner order, 9 Dec 2026).

Written once into the shared team memory, which /owner/os shows and the writers read before working.
It only sets priorities. It never loosens the rules: no discounts, no invented numbers or testimonials,
only alnarjisai.com, and only free legal channels.
"""
from __future__ import annotations

from sqlalchemy import select

KIND = "priority"

PRIORITIES = (
    "أولوية ٢٤ ساعة (كاش سريع) ١: Freelancer: قدّم أولاً على الأعمال الصغيرة العاجلة بسعر ثابت في خدماتنا "
    "(متاجر Shopify/سلة/زد، كتابة وترجمة عربية، إعلانات فيديو بصوت سعودي، شات بوت أو وكيل صوتي) المنشورة خلال آخر ساعات، "
    "بعرض مخصص وعالي الجودة.",
    "أولوية ٢٤ ساعة (كاش سريع) ٢: ابحث في المنشورات العامة على Reddit (قراءة فقط) عن أشخاص يطلبون هذه الخدمات الآن. "
    "لا ردود ولا رسائل خاصة آلية على Reddit أو X.",
    "أولوية ٢٤ ساعة (كاش سريع) ٣: راسل فقط الأعمال اللي يُرجّح إغلاقها بسرعة. لا خصومات، لا أرقام ولا شهادات مختلقة، "
    "والرابط الوحيد alnarjisai.com.",
)


async def ensure_priorities(session) -> int:
    """Add the priorities once (checked by kind). Returns how many were added."""
    from src.models import Decision
    from src.services.narjis_os import memory

    have = (await session.execute(select(Decision.id).where(
        Decision.actor == memory.ACTOR, Decision.decision == f"memory:{KIND}").limit(1))).first()
    if have:
        return 0
    for text in PRIORITIES:
        await memory.remember(session, text, kind=KIND, role="ceo")
    return len(PRIORITIES)
