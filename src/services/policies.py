"""Al-Narjis customer policies, decided by the owner (Mohammed) on 2026-10-13.

Single source of truth for every prompt, the owner FAQ seed, the checkout consent
and the terms/privacy wording. Change policy here, not in copies.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

POLICY_VERSION = "2026-10-24"

# Exact text the buyer must tick before any payment is created.
REFUND_CONSENT_AR = "لا نعد هنا بنتيجة استرداد. أسئلة الاسترداد تُراجع عبر البريد AlNarjisai@gmail.com."
REFUND_CONSENT_EN = "We do not promise a refund outcome here. Refund questions are reviewed by email at AlNarjisai@gmail.com."

PLATFORM_FACTS_EN = (
    "Salla (سلة) and Zid (زد) are AVAILABLE today: Al-Narjis serves Salla and Zid merchants. Never tell a client that either one is coming soon, in development, or unavailable."
    " Al-Narjis also builds a complete store, website, or project for a client from scratch (نبني للعميل من الصفر بالكامل), not only a connection to an existing store: when a client needs something built, offer the build. Scope and price are agreed with the client; never invent a price."
)

POLICY_PROMPT = (
    "Al-Narjis policies (owner-approved, never contradict them):\n"
    f"- Refunds: do not promise a refund outcome. Before paying, the customer explicitly agrees to: «{REFUND_CONSENT_AR}». "
    "Cancellation stops the next renewal and the service runs until the end of the paid period. "
    "Refund questions are reviewed by email at AlNarjisai@gmail.com.\n"
    "- Support: by email at AlNarjisai@gmail.com. The Enterprise plan gets a reply within one business day. "
    "There is no phone support and no round-the-clock assistant.\n"
    "- Meta WhatsApp fees: currently included in the subscription (Al-Narjis absorbs them). Say 'currently included'; "
    "never promise they will stay included permanently.\n"
    "- Data (Saudi PDPL): we collect the minimum; data is processed by AI providers outside Saudi Arabia; after "
    "cancellation conversations and files are kept 30 days, then deleted; invoices and payment records are retained "
    "as ZATCA requires; we delete on customer request except invoices; no selling and no marketing use without consent.\n"
    "- Web search, CSV/Excel uploads and the knowledge base are available; they are switched on for an account "
    "during setup, on request.\n- " + PLATFORM_FACTS_EN
)

OWNER_FAQ_TITLE = "سياسات النرجس الرسمية"

OWNER_FAQ_AR = f"""سياسة الاسترداد: {REFUND_CONSENT_AR}

الإلغاء: تقدر تلغي في أي وقت، والإلغاء يوقف التجديد القادم، وتبقى الخدمة شغالة حتى نهاية الفترة المدفوعة، ويُغلق الفريق عندها.

أوقات الدعم: الدعم عبر البريد AlNarjisai@gmail.com. باقة الشركات يصلها الرد خلال يوم عمل. لا يوجد دعم هاتفي ولا مساعد على مدار الساعة.

رسوم واتساب من Meta: رسوم رسائل واتساب الرسمية مشمولة حالياً في الاشتراك ونتحملها نحن، وأي تغيير نبلغك فيه مسبقاً قبل التجديد.

البيانات والخصوصية: نجمع أقل قدر لازم من البيانات، وتُعالج عبر مزودي ذكاء اصطناعي خارج المملكة. ما نبيع البيانات ولا نستخدمها للتسويق بدون موافقتك.

الاحتفاظ بالبيانات بعد الإلغاء: نحتفظ بالمحادثات والملفات 30 يوماً بعد الإلغاء ثم نحذفها. الفواتير وسجلات الدفع نحتفظ فيها حسب متطلبات هيئة الزكاة والضريبة والجمارك. وتقدر تطلب حذف بياناتك في أي وقت ما عدا الفواتير.

الأدوات: البحث في الويب، رفع ملفات CSV وExcel، وقاعدة المعرفة متاحة وتتفعّل لحسابك بالإعداد عند الطلب. سلة وزد متاحان حالياً. ونبني للعميل متجراً أو موقعاً أو مشروعاً كاملاً من الصفر، ولا نكتفي بربط متجر موجود."""


async def seed_owner_faq(session: AsyncSession) -> bool:
    """Create or refresh the owner policy FAQ doc. Returns True when it changed."""
    from src.models.agent_tools import KnowledgeDoc

    row = (await session.execute(
        select(KnowledgeDoc).where(KnowledgeDoc.project_id.is_(None), KnowledgeDoc.title == OWNER_FAQ_TITLE)
    )).scalars().first()
    if row is not None and row.content == OWNER_FAQ_AR:
        return False
    if row is None:
        session.add(KnowledgeDoc(project_id=None, title=OWNER_FAQ_TITLE, content=OWNER_FAQ_AR, source="policy"))
    else:
        row.content = OWNER_FAQ_AR
    await session.commit()
    return True
