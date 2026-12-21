"""The approved client demo layout for ``/demo/bot/<slug>``.

Al-Qareen builds one demo per prospect, its quality checker passes it, then it registers the demo
with ``POST /api/demo/bot`` and sends the checked copy as ``showcase``. This module re-validates
that copy as plain text (it is shown with autoescaping and only ever written with textContent),
keeps it in the demo's meta, and gives ``bot_showcase.html`` everything it renders.

Prices and plan names come from ``catalog.PACKAGES``, never from the caller. Questions outside the
suggested ones are answered by the existing demo bot from the client's public pages.
"""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from src.services.catalog import PACKAGES

_HEX = re.compile(r"#[0-9A-Fa-f]{6}")
_URL = re.compile(r"https://[A-Za-z0-9.-]+(?:/[A-Za-z0-9._~%/+=&?,:;@!$-]*)?")
_MARKUP = re.compile(r"[<>{}\\`]")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f؜‎‏‪-‮⁦-⁩]")
_LINKISH = re.compile(r"https?://|www\.|@", re.IGNORECASE)
PLAN_ORDER = ("bidaya", "numuw", "sharikat")
FEATURED_PLAN = "numuw"


def _plain(value: str) -> str:
    text = " ".join(_CONTROL.sub("", value).split())
    if _MARKUP.search(text) or _LINKISH.search(text):
        raise ValueError("plain text only")
    return text


class Brand(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = Field(min_length=2, max_length=80)
    colour: str | None = None
    ink: str = "#FFFFFF"
    logo_url: str | None = Field(default=None, max_length=300)
    image_url: str | None = Field(default=None, max_length=300)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return _plain(value)

    @field_validator("colour", "ink")
    @classmethod
    def _colour(cls, value: str) -> str:
        if not _HEX.fullmatch(value or ""):
            raise ValueError("hex colour")
        return value.upper()

    @field_validator("logo_url", "image_url")
    @classmethod
    def _url(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        if not _URL.fullmatch(value.strip()) or value.lower().split("?")[0].endswith(".svg"):
            return None  # a doubtful picture is dropped, the page keeps the initial
        return value.strip()


class Solution(BaseModel):
    title: str = Field(min_length=2, max_length=60)
    text: str = Field(min_length=10, max_length=200)

    @field_validator("title", "text")
    @classmethod
    def _clean(cls, value: str) -> str:
        return _plain(value)


class Question(BaseModel):
    q: str = Field(min_length=3, max_length=120)
    a: str = Field(min_length=20, max_length=300)
    topic: str = Field(min_length=1, max_length=30)
    handoff: bool = False

    @field_validator("q", "a", "topic")
    @classmethod
    def _clean(cls, value: str) -> str:
        return _plain(value)


class Showcase(BaseModel):
    model_config = ConfigDict(extra="ignore")

    lang: Literal["en", "ar"] = "en"
    headline: str = Field(min_length=10, max_length=120)
    sector: str = Field(default="", max_length=60)
    problem_title: str = Field(min_length=3, max_length=100)
    problems: list[str] = Field(min_length=3, max_length=3)
    solutions: list[Solution] = Field(min_length=3, max_length=6)
    faq: list[Question] = Field(min_length=3, max_length=8)
    services: list[str] = Field(default_factory=list, max_length=6)
    brand: Brand

    @field_validator("headline", "sector", "problem_title")
    @classmethod
    def _text(cls, value: str) -> str:
        return _plain(value) if value else ""

    @field_validator("problems", "services")
    @classmethod
    def _items(cls, values: list[str]) -> list[str]:
        cleaned = [_plain(value) for value in values]
        if any(not 2 <= len(value) <= 160 for value in cleaned):
            raise ValueError("item length")
        return cleaned

    @model_validator(mode="after")
    def _both_kinds(self) -> Showcase:
        kinds = {item.handoff for item in self.faq}
        if kinds != {True, False}:
            raise ValueError("faq needs instant answers and hand-offs")
        return self


def parse(raw: object) -> dict | None:
    """The checked copy as a plain dict, or None when anything about it is off."""
    if not isinstance(raw, dict):
        return None
    try:
        from src.services.client_fit import FITS, sector

        checked = Showcase.model_validate(raw).model_dump()
        brand = checked["brand"]
        if brand["colour"] in {None, "#111111", "#000000", "#FFFFFF"}:
            brand["colour"] = FITS[sector(checked["sector"], brand["name"])].colour
        return checked
    except (ValidationError, ValueError):
        return None


# ------------------------------------------------------------------ fixed page text
TEXT = {
    "en": {
        "dir": "ltr", "locale": "en-GB",
        "title": "{name} · WhatsApp assistant demo · Al Narjis AI",
        "brand": "Al Narjis AI", "brand_small": "Demo prototype", "flag": "Demo prepared for {name}",
        "intro": "Message the assistant on the phone below as if you were a {name} customer. Routine questions "
                 "get an instant answer; anything that needs a person lands in your team's inbox, already summarised.",
        "note_lead": "Demo prototype:",
        "note": "prepared for {name} from its public website. The suggested questions show illustrative replies, "
                "and any other question is answered only from {name}'s public pages. Prices, appointments and "
                "availability are always confirmed by your team. Nothing is connected to your WhatsApp or systems.",
        "covers": "Covers", "tabs": ("Live demo", "Logs & analytics", "How it works"),
        "customer": ("1 · A customer", "messages {name} on WhatsApp"),
        "team": ("2 · Your team", "sees only what needs a person"),
        "wa_sub": "Business account · AI assistant", "today": "Today",
        "welcome": "Welcome to {name}. I'm the virtual assistant: ask me about our services and I'll help you "
                   "straight away.",
        "placeholder": "Type a message", "send": "Send",
        "inbox": "Team inbox",
        "inbox_sub": "Bookings, prices and special cases arrive here with the customer's question, ready for "
                     "your team.",
        "session": "This conversation", "mini": ("Questions", "Answered instantly", "Passed to your team"),
        "calc": "Your numbers",
        "calc_sub": "Move the sliders to match {name}'s WhatsApp. The estimate uses only your numbers.",
        "calc_daily": "Messages a day", "calc_late": "Arriving after working hours",
        "calc_out": ("Messages a month", "Would wait for the next working day"),
        "calc_note": "With the assistant, each of them gets an answer in seconds, and the ones that need your "
                     "team are waiting in the inbox in the morning.",
        "kpis": ("Questions this session", "Answered instantly", "Passed to your team",
                 "Avg. reply time in this demo (s)"),
        "log": "Conversation log", "log_cols": ("Time", "Question", "Topic", "Result"),
        "open": "Questions for your team",
        "open_sub": "Questions the assistant had no answer for. Your team replies once, and the answer can be "
                    "added to its knowledge.",
        "fix": "What it solves for {name}", "pain": "Common challenge", "with": "With the assistant",
        "real": "What the real setup looks like",
        "real_items": (
            "Your WhatsApp Business number connected to the assistant, and your website chat if you want it.",
            "Your services, common questions and policies kept in a knowledge base your team can update.",
            "Prices, appointments and availability always go to your team. The assistant never guesses.",
            "Every conversation is logged, with a clear view of what customers asked.",
            "Approve each reply before it is sent, or let the assistant answer routine questions on its own.",
        ),
        "steps": "Getting started",
        "step_items": (
            ("Agree the scope", "Which channels, and what the assistant handles versus your team."),
            ("We train it on {name}", "Your services, your tone and the questions your customers really ask."),
            ("Review and launch", "You test it and approve its replies before any customer sees them."),
        ),
        "plans": "Plans", "plan_cols": ("Plan", "Monthly", "What's included"),
        "plans_note": "Monthly prices. Setup and billing details are on the", "plans_link": "pricing page",
        "currency": "SAR",
        "cta": "Want this assistant on {name}'s WhatsApp?",
        "cta_sub": "We set it up on your real services, and you approve its replies before launch.",
        "cta_voice": "Talk to our voice advisor", "cta_plans": "See plans", "voice": "Voice advisor",
        "foot": "Demo prototype with illustrative content based on {name}'s public website. Not connected to "
                "your WhatsApp or any of your systems.",
        "email": "Email",
        "fallback": "Good question. I'd rather not guess, so I've passed it to the {name} team and they'll "
                    "reply to you here.",
        "engine": {
            "locale": "en-GB", "unknown": "New question", "resOk": "Answered", "resTeam": "Passed to team",
            "newRequest": "New request", "waiting": "Waiting for your team", "fromWa": "WhatsApp",
            "typing": "Typing", "none": "Nothing yet.", "fromSite": "From your website",
            "inboxEmpty": "Nothing yet. Ask the assistant about a price, a booking or availability.",
            "stop": ["the", "and", "you", "your", "for", "what", "how", "can", "are", "have", "has", "with",
                     "this", "that", "about", "there", "does", "any", "our", "from", "please", "hello",
                     "want", "need", "would", "like", "could", "get", "know", "much", "many", "will", "salam"],
        },
    },
    "ar": {
        "dir": "rtl", "locale": "ar-SA",
        "title": "{name} · نموذج مساعد واتساب · النرجس للذكاء الاصطناعي",
        "brand": "النرجس للذكاء الاصطناعي", "brand_small": "نموذج تجريبي", "flag": "نموذج مجهّز لـ {name}",
        "intro": "راسل المساعد في الجوال تحت كأنك عميل عند {name}. الأسئلة المعتادة تاخذ رد فوري، وأي شي يحتاج "
                 "شخص يوصل صندوق طلبات فريقكم جاهز ومختصر.",
        "note_lead": "نموذج تجريبي:",
        "note": "جهّزناه لـ {name} من موقعكم العام. الأسئلة المقترحة ردودها توضيحية، وأي سؤال ثاني يجاوبه من صفحات "
                "{name} العامة فقط. الأسعار والمواعيد والتوفر يأكّدها فريقكم دائمًا. ما فيه ربط بواتساب أو بأنظمتكم.",
        "covers": "يغطي", "tabs": ("التجربة الحية", "السجل والتحليلات", "كيف يشتغل"),
        "customer": ("١ · عميل", "يراسل {name} على واتساب"),
        "team": ("٢ · فريقكم", "يوصله بس اللي يحتاج شخص"),
        "wa_sub": "حساب أعمال · مساعد ذكي", "today": "اليوم",
        "welcome": "حياك الله في {name}. أنا المساعد الذكي، اسألني عن خدماتنا وأخدمك على طول.",
        "placeholder": "اكتب رسالة", "send": "إرسال",
        "inbox": "صندوق طلبات الفريق",
        "inbox_sub": "الحجوزات والأسعار والحالات الخاصة توصل هنا مع سؤال العميل، جاهزة لفريقكم.",
        "session": "هالمحادثة", "mini": ("أسئلة", "رد فوري", "حُوّلت لفريقكم"),
        "calc": "أرقامكم",
        "calc_sub": "حرّك المؤشرات حسب واتساب {name}. التقدير مبني على أرقامكم أنتم بس.",
        "calc_daily": "رسائل باليوم", "calc_late": "توصل بعد الدوام",
        "calc_out": ("رسائل بالشهر", "تنتظر ليوم العمل الجاي"),
        "calc_note": "مع المساعد كل وحدة منها تاخذ رد خلال ثواني، واللي تحتاج فريقكم تنتظركم في الصندوق الصبح.",
        "kpis": ("أسئلة هالجلسة", "رد فوري", "حُوّلت لفريقكم", "متوسط زمن الرد في هالتجربة (ث)"),
        "log": "سجل المحادثة", "log_cols": ("الوقت", "السؤال", "الموضوع", "النتيجة"),
        "open": "أسئلة لفريقكم",
        "open_sub": "أسئلة ما كان عند المساعد جوابها. فريقكم يرد مرة وحدة، وينضاف الجواب لمعرفته.",
        "fix": "وش يحل لـ {name}", "pain": "تحدي شائع", "with": "مع المساعد",
        "real": "كيف يكون التشغيل الفعلي",
        "real_items": (
            "رقم واتساب أعمالكم مربوط بالمساعد، ومحادثة موقعكم لو تبون.",
            "خدماتكم وأسئلتكم المتكررة وسياساتكم في قاعدة معرفة يقدر فريقكم يحدّثها.",
            "الأسعار والمواعيد والتوفر تروح لفريقكم دائمًا. المساعد ما يخمّن.",
            "كل محادثة مسجّلة، مع صورة واضحة عن وش يسأل العملاء.",
            "تعتمدون كل رد قبل إرساله، أو تخلّون المساعد يرد على المعتاد بنفسه.",
        ),
        "steps": "كيف نبدأ",
        "step_items": (
            ("نتفق على النطاق", "القنوات، ووش يتولاه المساعد ووش يبقى لفريقكم."),
            ("ندرّبه على {name}", "خدماتكم وأسلوبكم والأسئلة اللي يسألها عملاؤكم فعلًا."),
            ("تراجعون وتنطلقون", "تجربونه وتعتمدون ردوده قبل ما يشوفها أي عميل."),
        ),
        "plans": "الباقات", "plan_cols": ("الباقة", "شهريًا", "وش تشمل"),
        "plans_note": "الأسعار شهرية. تفاصيل الإعداد والفوترة في", "plans_link": "صفحة الباقات",
        "currency": "ر.س",
        "cta": "تبون هالمساعد على واتساب {name}؟",
        "cta_sub": "نجهّزه على خدماتكم الفعلية، وتعتمدون ردوده قبل الإطلاق.",
        "cta_voice": "كلّم مستشارنا الصوتي", "cta_plans": "شوف الباقات", "voice": "المستشار الصوتي",
        "foot": "نموذج تجريبي بمحتوى توضيحي مبني على موقع {name} العام. ما يتصل بواتساب أو بأي نظام عندكم.",
        "email": "البريد الإلكتروني",
        "fallback": "سؤال في محله. ما أبغى أعطيك معلومة غير دقيقة، فحوّلته لفريق {name} ويردون عليك هنا.",
        "engine": {
            "locale": "ar-SA", "unknown": "سؤال جديد", "resOk": "رد فوري", "resTeam": "حُوّل للفريق",
            "newRequest": "طلب جديد", "waiting": "بانتظار فريقكم", "fromWa": "واتساب",
            "typing": "يكتب", "none": "لا شي للحين.", "fromSite": "من موقعكم",
            "inboxEmpty": "لا شي للحين. اسأل المساعد عن سعر أو حجز أو توفر.",
            "stop": ["السلام", "عليكم", "ابغى", "ابغي", "ودي", "سمحت", "عندكم", "فيه", "ايش", "كيف", "متى",
                     "الله", "يعطيك", "العافيه", "مرحبا", "اهلا", "لكم", "عشان", "ممكن", "اللي"],
        },
    },
}


def _fill(value: object, name: str) -> object:
    if isinstance(value, str):
        return value.replace("{name}", name)
    if isinstance(value, tuple):
        return tuple(_fill(item, name) for item in value)
    return value


def _initial(name: str) -> str:
    words = [word for word in name.split() if word[:1].isalpha()]
    if re.fullmatch(r"[A-Za-z0-9 &'.,-]+", name) and len(words) >= 2:
        return (words[0][0] + words[1][0]).upper()
    return (words[0][0] if words else name[:1] or "·").upper()


def plans(lang: str) -> list[dict]:
    """The three published plans, straight from the catalog."""
    english = lang == "en"
    rows = []
    for key in PLAN_ORDER:
        plan = PACKAGES[key]
        price = f"{int(plan['price']):,}"
        rows.append({
            "name": plan["name_en" if english else "name"],
            "price": f"{price} {TEXT[lang]['currency']}",
            "includes": plan["tagline_en" if english else "tagline"],
            "featured": key == FEATURED_PLAN,
        })
    return rows


def context(showcase: dict, slug: str) -> dict:
    """Everything ``bot_showcase.html`` renders for one checked demo."""
    from src.services.client_fit import FITS, sector

    lang = showcase["lang"]
    brand = showcase["brand"]
    name = brand["name"]
    s = {key: _fill(value, name) for key, value in TEXT[lang].items() if key != "engine"}
    s["step_items"] = [(_fill(title, name), _fill(body, name)) for title, body in TEXT[lang]["step_items"]]
    faq = showcase["faq"]
    data = {
        "t": {**TEXT[lang]["engine"], "fallback": s["fallback"]},
        "faq": [{"q": item["q"], "a": item["a"], "topic": item["topic"], "handoff": item["handoff"]} for item in faq],
        "live": f"/api/demo-bot/{slug}/chat",
    }
    return {
        "lang": lang, "s": s, "slug": slug, "name": name, "initial": _initial(name), "brand": brand,
        "team": FITS[sector(showcase["sector"], name)].team(),
        "show": showcase, "chips": [item["q"] for item in faq[:4]], "shown": faq[:2],
        "fixes": list(zip(showcase["problems"], showcase["solutions"], strict=False)),
        "plans": plans(lang), "data": data,
        "kpis": list(zip(("kQ", "kA", "kU", "kT"), s["kpis"], strict=True)),
        "mini": list(zip(("mQ", "mA", "mU"), s["mini"], strict=True)),
        "calc_out": list(zip(("cMonth", "cWait"), s["calc_out"], strict=True)),
        "tabs": list(zip(("live", "logs", "how"), s["tabs"], strict=True)),
    }
