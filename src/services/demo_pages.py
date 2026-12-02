"""Pre-written prospect demos. One dict entry is a new page at /demo/<slug>.

Add a prospect by inserting one ``DemoPage`` into ``DEMOS``. Required fields:

- ``slug``: the URL segment, lowercase, matching the dict key
- ``business_name`` / ``business_name_en``: the prospect's public name
- ``source_note``: where the facts came from, in Arabic
- ``services``: short Arabic lines taken from that source, with no prices
- ``scenes``: labelled example conversations, not live replies

Do not put phone numbers, client names presented as proof, testimonials,
or Salla/Zid claims in an entry. The page says the dialogue is written
in advance and is not a live bot.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DemoTurn:
    speaker: str
    text: str
    side: str  # "visitor" or "employee"


@dataclass(frozen=True)
class DemoScene:
    title: str
    turns: tuple[DemoTurn, ...]
    summary: str = ""


@dataclass(frozen=True)
class DemoPage:
    slug: str
    business_name: str
    business_name_en: str
    source_note: str
    services: tuple[str, ...]
    scenes: tuple[DemoScene, ...]


def _washout() -> DemoPage:
    visitor = "العميل"
    employee = "الموظف الذكي"
    return DemoPage(
        slug="washout",
        business_name="واش أوت",
        business_name_en="Wash Out",
        source_note=(
            "مبنية فقط على معلومات موقع washoutsa.net (غسيل سيارات متنقل في جدة). "
            "الأسعار وساعات العمل والأحياء غير منشورة في الموقع، لذلك الموظف يحوّلها للفريق."
        ),
        services=(
            "غسيل سيارات متنقل في موقع العميل داخل جدة",
            "باقة الشركات: جدولة مرنة وعقود شهرية أو سنوية",
            "باقة التوفير: تسع غسلات غسيل شامل في الموقع",
        ),
        scenes=(
            DemoScene(
                title="مثال 1 — طلب شركة",
                turns=(
                    DemoTurn(
                        visitor,
                        "السلام عليكم، عندنا 6 سيارات للشركة في حي الروضة، تقدرون تغسلونها عندنا كل أسبوع؟",
                        "visitor",
                    ),
                    DemoTurn(
                        employee,
                        "وعليكم السلام، أكيد. عندنا باقة الشركات بجدولة مرنة وعقود شهرية أو سنوية وأسعار خاصة للكميات، ومعها مدير حساب مخصص. عشان نجهز لكم عرض السعر: وش أنواع السيارات؟ وتبون الغسيل في نفس الموقع كل مرة؟ وأي يوم ووقت يناسبكم؟",
                        "employee",
                    ),
                    DemoTurn(
                        visitor,
                        "4 سيدان و2 فان، نفس الموقع، الأحد الصبح. عقد شهري كبداية، أحمد من المشتريات.",
                        "visitor",
                    ),
                    DemoTurn(
                        employee,
                        "وصل طلبكم. مدير الحساب بيتواصل معكم بعرض السعر ويأكد الجدولة.",
                        "employee",
                    ),
                ),
                summary=(
                    "شركة | 6 سيارات (4 سيدان، 2 فان) | الروضة | أسبوعي الأحد صباحاً | "
                    "عقد شهري | المسؤول: أحمد (المشتريات) | يحتاج عرض سعر."
                ),
            ),
            DemoScene(
                title="مثال 2 — سؤال عن باقة التوفير",
                turns=(
                    DemoTurn(visitor, "كم سعر باقة التسع غسلات؟", "visitor"),
                    DemoTurn(
                        employee,
                        "باقة التوفير: 9 غسلات غسيل شامل في موقعك مع خصم إضافي. السعر الحالي يأكده لك فريقنا. وش نوع سيارتك وفي أي حي في جدة؟",
                        "employee",
                    ),
                ),
                summary="فرد | يسأل عن باقة التوفير (9) | ينتظر السعر | الحي/السيارة/الموعد: تُستكمل.",
            ),
            DemoScene(
                title="مثال 3 — سؤال غير موجود في الموقع",
                turns=(
                    DemoTurn(visitor, "تحتاجون مني موية أو كهرباء؟", "visitor"),
                    DemoTurn(
                        employee,
                        "سؤال مهم، وما أبي أعطيك معلومة غير مؤكدة؛ بيرد عليك فريقنا بالتفصيل. تبي أسجل لك موعد غسلة بنفس الوقت؟",
                        "employee",
                    ),
                ),
            ),
        ),
    )


DEMOS: dict[str, DemoPage] = {page.slug: page for page in (_washout(),)}


def get_demo(slug: str) -> DemoPage | None:
    return DEMOS.get((slug or "").strip().lower())
