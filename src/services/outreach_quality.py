"""Quality gate for outreach messages: nothing broken reaches the owner's approval queue.

Why this exists (6 Dec 2026): drafts reached the panel with company names cut in the middle of a
word ("مؤسسة رواد الدقة للمقاولا"), the invented claim "طلبت عرض سعر سابقاً معنا", the name repeated
twice, English words mixed into Arabic text and a broken sentence, and still scored 100/100.

Three layers, all free:

1. ``clean_company_name`` - the imported customer sheet cuts names at about 25 characters, so a
   name that is near the cut is trimmed back to whole, natural words (never cut inside a word).
2. ``rule_issues`` - deterministic checks: cut names, duplicated names or phrases, any claim of
   history we cannot prove, mixed English, placeholders, broken punctuation and common spelling
   mistakes. Any issue blocks the draft.
3. ``proofread`` - one pass through the free models already configured (``narjis_os.llm``). It may
   only fix spelling and grammar; its fix is accepted only if the rules still pass and it added no
   number, link or new claim. With no model configured the rules alone decide.

``gate`` combines them. ``repair_pending`` re-checks and regenerates the drafts already waiting
in the panel, and moves cold leads off WhatsApp (WhatsApp only for leads who asked or are on
the owner-approved introduced list, owner override 2026-12-12). Nothing is ever deleted: a draft that cannot be fixed is rejected with a
reason, and the lead stays.
"""
from __future__ import annotations

import logging
import re
from datetime import UTC, datetime
from dataclasses import dataclass, field
from typing import Any, Optional

log = logging.getLogger(__name__)

# The imported customer sheet cuts names at 25 characters; anything this long may be cut.
SUSPECT_LENGTH = 24
MIN_WORDS_KEPT = 2
GATE_VERSION = 2
CRM_SOURCE = "owner_studio"  # drafts made from the imported customer sheet (lead_outreach)

LEGAL_WORDS = {"شركة", "شركه", "مؤسسة", "مؤسسه", "موسسة", "موسسه", "مصنع", "مكتب", "مجموعة", "مجموعه", "مصانع",
               "مؤسسات", "شركات"}
# A trailing word like these means the name was cut right after a connector.
_CONNECTORS = {"في", "من", "على", "الى", "إلى", "عن", "مع", "و", "ل", "ب", "ك", "ال", "لل", "بال", "وال"}
_LATIN = re.compile(r"[A-Za-z]")


@dataclass
class GateResult:
    ok: bool
    text: str
    issues: list[str] = field(default_factory=list)
    proofread: str = "skipped"  # skipped | passed | fixed | rejected


# --------------------------------------------------------------------------- names

def _words(text: str) -> list[str]:
    return [w for w in re.split(r"\s+", (text or "").strip()) if w]


def _is_weak_tail(word: str) -> bool:
    """A last word that is a connector, a lone letter, or a «ل» stub like ``لتقديم`` (cut mid-phrase)."""
    w = word.strip("،,.-")
    if len(w) <= 2 or w in _CONNECTORS:
        return True
    return w.startswith("ل") and not w.startswith("ال") and len(w) <= 7


def clean_company_name(raw: Any) -> dict:
    """``{"name", "truncated", "usable", "raw"}``: the display name as whole, natural words.

    The sheet cuts names at about 25 characters, so a name at that length drops its last (possibly
    cut) word, then any dangling connector. Fewer than two words left means the name is not usable
    and the message greets the team without a name instead of guessing.
    """
    raw = re.sub(r"\s+", " ", str(raw or "")).strip(" \t\r\n\u200f\u200e-–—|,،.")
    out = {"raw": raw, "name": "", "truncated": False, "usable": False}
    if not raw:
        return out
    words = _words(raw)
    # "مصنع شركة X": two legal words in a row, keep the first.
    cleaned: list[str] = []
    for w in words:
        if cleaned and w in LEGAL_WORDS and cleaned[-1] in LEGAL_WORDS:
            continue
        cleaned.append(w)
    words = cleaned
    suspect = len(raw) >= SUSPECT_LENGTH or (len(words) > 1 and len(words[-1].strip("،,.")) == 1)
    if suspect and len(words) > MIN_WORDS_KEPT:
        out["truncated"] = True
        words = words[:-1]
        while len(words) > MIN_WORDS_KEPT and _is_weak_tail(words[-1]):
            words = words[:-1]
    elif suspect:
        out["truncated"] = True
        words = []
    name = " ".join(words).strip()
    informative = [w for w in words if w not in LEGAL_WORDS]
    out["name"] = name
    out["usable"] = bool(name) and len(informative) >= 1 and (not out["truncated"] or len(words) >= MIN_WORDS_KEPT)
    if not out["usable"]:
        out["name"] = ""
    return out


# --------------------------------------------------------------------------- rules

_FALSE_HISTORY = [
    r"طلب(?:ت|تم|وا)?\s+(?:منا\s+|منّا\s+)?عرض(?:\s*سعر|اً\s*سعر)?",
    r"عرض\s*سعر\s*سابق",
    r"سابق(?:اً|ا)\s+معنا",
    r"معنا\s+سابق(?:اً|ا)",
    r"علاقتنا\s+السابقة",
    r"تعاملنا\s+(?:معكم\s+)?(?:سابق|من\s+قبل)",
    r"عميل(?:نا)?\s+سابق",
    r"سبق\s+(?:و)?(?:أن|ان|لنا|وتعاملنا)",
    r"كما\s+(?:اتفقنا|تواصلنا|ذكرنا)",
    r"(?:بناء(?:ً|\s)?\s*على|حسب)\s+طلبكم",
    r"لاحظنا\s+(?:أن|ان)",
    r"requested\s+a\s+quot", r"as\s+requested", r"previously", r"earlier\s+with\s+us",
]
_FALSE_HISTORY_RE = [re.compile(p, re.I) for p in _FALSE_HISTORY]

# Spelling mistakes that are only ever wrong: fixed mechanically, and reported if one survives.
_BROKEN_WORDS = [
    (re.compile(r"(?<![\w])(?:اللذي)(?![\w])"), "الذي"),
    (re.compile(r"(?<![\w])(?:اللتي)(?![\w])"), "التي"),
    (re.compile(r"(?<![\w])(?:هاذا)(?![\w])"), "هذا"),
    (re.compile(r"(?<![\w])(?:هاذي)(?![\w])"), "هذه"),
    (re.compile(r"(?<![\w])(?:لاكن)(?![\w])"), "لكن"),
    (re.compile(r"(?<![\w])(?:ذالك)(?![\w])"), "ذلك"),
    (re.compile(r"(?<![\w])(?:إنشاء|انشاء)\s*(?:ا?لله)(?![\w])"), "إن شاء الله"),
    (re.compile(r"(?<![\w])(?:شكرا)(?![\w])"), "شكراً"),
    (re.compile(r"(?<![\w])(?:اهلا|أهلا)(?![\w])"), "أهلاً"),
    (re.compile(r"(?<![\w])(?:للاسف)(?![\w])"), "للأسف"),
]
_BAD_PHRASES = [
    r"إنتاج\s+المحتوى\s+(?:و\S+\s+)*مستمر\b(?!\s*(?:ة|اً))",   # «إنتاج المحتوى مستمر» (missing «بشكل»)
    r"في\s+مجال\s+[^.\n،]{0,50}\s+مستمر\s*[.\n،]",
    r"(?<!بشكل\s)(?<!بصورة\s)\bمستمر\s*\.\s*$",
    r"\b(\S+)\s+\1\b",                                      # a word typed twice
    r"[،,]\s*[،,]", r"\s[،.؟]", r"\.\.(?!\.)", r"\?\?|؟؟",
    r"\{[^}]*\}", r"\bNone\b|\bnull\b|\bundefined\b|\bnan\b",
    r"فريق وكلاء\s+AI",
]
_BAD_PHRASES_RE = [re.compile(p, re.I) for p in _BAD_PHRASES]
_URL_EMAIL = re.compile(r"https?://\S+|\b[\w.+-]+@[\w-]+\.[\w.-]+\b|\b(?:www\.)?alnarjisai\.com\S*", re.I)
_SIGNATURE_HINT = re.compile(r"^[—\-–]\s")
_END_OK = tuple("؟?.!؛،:)”\"»…")


def autofix(text: str) -> str:
    """Safe mechanical fixes only: spaces, stray punctuation and sure spelling mistakes."""
    t = (text or "").replace("\r\n", "\n").replace("\u00a0", " ")
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r" *\n *", "\n", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    t = re.sub(r"\s+([،.؟!؛:])", r"\1", t)
    t = re.sub(r"([،؛])\1+", r"\1", t)
    for pat, fix in _BROKEN_WORDS:
        t = pat.sub(fix, t)
    return t.strip()


def _count(haystack: str, needle: str) -> int:
    return haystack.count(needle) if needle else 0


def is_arabic(text: str) -> bool:
    return len(re.findall(r"[\u0600-\u06FF]", text or "")) >= 12


def rule_issues(text: str, *, raw_name: str = "", display_name: str = "", lang: str = "auto",
                min_len: int = 40, profile: str = "outreach") -> list[str]:
    """Issue codes; an empty list means the rules pass. Any code blocks the draft.

    ``lang`` is ``auto`` (by the text itself), ``ar`` or ``en``: the English-mixing and
    sentence-ending checks only apply to Arabic text.
    ``profile="bid"`` is for marketplace proposals: they legitimately carry the client's project
    title, platform names (Shopify, Salla) and bullet lists, so the English-mixing and
    sentence-ending checks are skipped and the length limit is wider; spelling, broken words and
    false-history checks still apply.
    """
    body = (text or "").strip()
    if lang == "auto":
        lang = "ar" if is_arabic(body) else "en"
    issues: list[str] = []
    if len(body) < min_len:
        issues.append("too_short")
    if len(body) > (2500 if profile == "bid" else 900):
        issues.append("too_long")
    for rx in _FALSE_HISTORY_RE:
        if rx.search(body):
            issues.append("false_history_claim")
            break
    scrub = _URL_EMAIL.sub(" ", body)
    for nm in (raw_name, display_name):
        if nm:
            scrub = scrub.replace(nm, " ")
    if lang == "ar" and profile != "bid" and _LATIN.search(scrub):
        issues.append("mixed_english")
    # the same business name twice (or its raw, cut form anywhere when the form is a cut one)
    for nm in {n for n in (display_name, raw_name) if n and len(n) > 5}:
        if _count(body, nm) >= 2:
            issues.append("duplicated_name")
            break
    if raw_name:
        cut = clean_company_name(raw_name)
        if cut["truncated"] and cut["raw"] and cut["raw"] in body and cut["raw"] != cut["name"]:
            issues.append("truncated_name")
    # a lone letter or a hanging connector before punctuation = a word cut in the middle
    if re.search(r"(?:^|\s)[\u0621-\u064A](?=\s*[،,.؟!\n]|\s*$)", body, re.M):
        issues.append("truncated_word")
    if re.search(r"(?:^|\s)(?:ل|لل|في|من|على|و)\s*[،.؟!]", body):
        issues.append("truncated_word")
    for rx in _BAD_PHRASES_RE:
        if rx.search(body):
            issues.append("broken_text")
            break
    if re.search(r"(?<![\u0600-\u06FF])([\u0621-\u064A]{3,})\s+\1(?![\u0621-\u064A])", body):
        issues.append("repeated_word")
    lines = [ln.strip() for ln in body.split("\n") if ln.strip()]
    content = [ln for ln in lines if not _SIGNATURE_HINT.match(ln)]
    if content and not content[-1].endswith(_END_OK) and lang == "ar" and profile != "bid":
        issues.append("unfinished_sentence")
    for pat, _fix in _BROKEN_WORDS:
        if pat.search(body):
            issues.append("spelling")
            break
    seen: list[str] = []
    for i in issues:
        if i not in seen:
            seen.append(i)
    return seen


# --------------------------------------------------------------------------- channels

def lead_requested_contact(lead: Any) -> bool:
    """True only when the lead itself reached out (replied, asked, or showed a buying signal)."""
    def v(k, d=None):
        return lead.get(k, d) if isinstance(lead, dict) else getattr(lead, k, d)

    if v("last_reply_at"):
        return True
    if (v("lead_status") or "") in ("REPLIED", "INTERESTED"):
        return True
    return bool(v("buying_signal"))


# Owner override 2026-12-12: Karim lifted his 2026-12-06 "no WhatsApp to
# anyone who did not request contact" rule for the introduced/consented list
# (his friend's company customers, whose owner agreed Alnarjis may contact
# them). A lead counts as introduced when it carries an explicit consent flag
# in raw_data, or its source is one of the introduced-list sources below.
# Opt-out / DO_NOT_CONTACT remain absolute and are checked first.
INTRODUCED_SOURCES = frozenset({"excel_import", "friend_company", "introduced", "consented_list"})
_CONSENT_KEYS = ("whatsapp_consent", "consented", "introduced", "friend_company_customer")


def lead_introduced(lead: Any) -> bool:
    """True for leads on the owner-approved introduced/consented list."""
    def v(k, d=None):
        return lead.get(k, d) if isinstance(lead, dict) else getattr(lead, k, d)

    raw = v("raw_data") or {}
    if isinstance(raw, dict) and any(raw.get(k) for k in _CONSENT_KEYS):
        return True
    return (v("source") or "") in INTRODUCED_SOURCES


def whatsapp_allowed(lead: Any) -> bool:
    """WhatsApp may be used: lead asked, or is on the introduced list.

    Opt-out / DO_NOT_CONTACT always win, whatever the source."""
    def v(k, d=None):
        return lead.get(k, d) if isinstance(lead, dict) else getattr(lead, k, d)

    if v("opt_out") or (v("lead_status") or "") == "DO_NOT_CONTACT":
        return False
    return lead_requested_contact(lead) or lead_introduced(lead)


def pick_channel(lead: Any) -> Optional[str]:
    """Allowed channel for this lead. WhatsApp if they asked or are on the
    owner-approved introduced list (2026-12-12); otherwise email only."""
    def v(k, d=None):
        return lead.get(k, d) if isinstance(lead, dict) else getattr(lead, k, d)

    from src.services.lead_normalize import is_valid_email, normalize_email

    email = normalize_email(v("email"))
    if whatsapp_allowed(lead):
        return "whatsapp"
    if email and is_valid_email(email):
        return "email"
    return None


COLD_WHATSAPP_REASON_AR = ("هذا العميل ما طلب التواصل معنا ومو من القائمة المُعرَّفة بموافقة صاحبها، "
                           "فالقناة المسموحة له البريد أو نموذج التواصل فقط.")


# --------------------------------------------------------------------------- LLM proofread

_PROOF_SYSTEM = (
    "أنت مدقق لغوي سعودي صارم لرسائل تواصل تجارية قصيرة. افحص النص: الإملاء، النحو، كلمات مقطوعة في "
    "الوسط أو آخر اسم شركة مقطوع، تكرار اسم الشركة، جمل مكسورة، وكلمات إنجليزية مخلوطة بالعربي. "
    "ممنوع منعاً باتاً أن تضيف معلومة أو رقماً أو رابطاً أو عرضاً أو ادعاء عن علاقة سابقة. "
    "أجب بـ JSON فقط بهذا الشكل: {\"ok\": true أو false, \"issues\": [\"...\"], \"fixed\": \"النص بعد التصحيح\"}. "
    "إذا كان النص سليماً اجعل ok=true واترك fixed فارغاً."
)
_NUMS = re.compile(r"\d+")


def _fix_is_safe(original: str, fixed: str) -> bool:
    if not fixed or not (0.6 <= len(fixed) / max(len(original), 1) <= 1.4):
        return False
    if set(_NUMS.findall(fixed)) - set(_NUMS.findall(original)):
        return False
    if set(_URL_EMAIL.findall(fixed)) - set(_URL_EMAIL.findall(original)):
        return False
    return True


async def proofread(provider: Any, text: str, *, raw_name: str = "", display_name: str = "",
                    min_len: int = 40, profile: str = "outreach") -> tuple[str, str, list[str]]:
    """Free-model proofread. Returns (state, text, notes): passed | fixed | rejected | skipped."""
    from src.services.narjis_os import llm

    try:
        from src.services import arabic_proofreader

        # Correct first; the existing check below still decides pass or reject.
        checked, _meta = await arabic_proofreader.proofread(text)
        checked = autofix(checked)
        if checked and _fix_is_safe(text, checked) and not rule_issues(
                checked, raw_name=raw_name, display_name=display_name, min_len=min_len, profile=profile):
            text = checked
    except Exception:  # noqa: BLE001 - fall through to the existing proofread
        log.warning("arabic proofreader unavailable", exc_info=True)

    if not llm.ready(provider):
        return "skipped", text, []
    hint = f"\nاسم الشركة الكامل كما وصلنا (قد يكون مقطوعاً): {raw_name}" if raw_name else ""
    system = _PROOF_SYSTEM
    if profile == "bid":
        system += (" هذا عرض سعر على منصة عمل حر: أسماء المنصات والمنتجات الأجنبية (Shopify، سلة، زد) "
                   "وعنوان مشروع العميل كما كُتب مسموحة، والنقاط (•) وقوائم التسليم مسموحة.")
    ans, _meta = await llm.ask(provider, system, f"النص:\n{text}{hint}", max_tokens=1300 if profile == "bid" else 700)
    data = llm.parse_json(ans)
    if not data:
        return "skipped", text, []
    notes = [str(i)[:120] for i in (data.get("issues") or [])][:5] if isinstance(data.get("issues"), list) else []
    if data.get("ok") is True:
        return "passed", text, notes
    fixed = autofix(str(data.get("fixed") or ""))
    if fixed and _fix_is_safe(text, fixed) and not rule_issues(
            fixed, raw_name=raw_name, display_name=display_name, min_len=min_len, profile=profile):
        return "fixed", fixed, notes
    return "rejected", text, notes or ["llm_flagged"]


async def gate(text: str, *, raw_name: str = "", display_name: str = "", provider: Any = None,
               lang: str = "auto", min_len: int = 40, profile: str = "outreach") -> GateResult:
    """Rules first, then the free-model proofread. ``ok`` False = do not queue this text."""
    t = autofix(text)
    if lang == "auto":
        lang = "ar" if is_arabic(t) else "en"
    issues = rule_issues(t, raw_name=raw_name, display_name=display_name, lang=lang, min_len=min_len,
                         profile=profile)
    if issues:
        return GateResult(False, t, issues, "skipped")
    state, t2, notes = "skipped", t, []
    if provider is not None and lang == "ar":
        try:
            state, t2, notes = await proofread(provider, t, raw_name=raw_name, display_name=display_name,
                                               min_len=min_len, profile=profile)
        except Exception:  # noqa: BLE001 - a model outage must not stop the rules from deciding
            log.warning("proofread failed", exc_info=True)
    if state == "rejected":
        return GateResult(False, t, ["proofread:" + n for n in notes], "rejected")
    return GateResult(True, t2, [], state)


# --------------------------------------------------------------------------- repair of pending drafts

_REJECT_REASON_COLD = "no_free_channel: عميل لم يطلب التواصل ولا بريد له (لا واتساب)"


async def repair_pending(session_factory: Any, provider: Any = None, *, limit: int = 300) -> dict:
    """Re-check every pending outreach draft; regenerate broken ones; move cold leads off WhatsApp.

    Idempotent (a draft carries ``meta['gate']``). Never deletes anything: an unfixable draft is
    set to ``rejected`` with a reason and its lead is untouched.
    """
    from sqlalchemy import select

    from src.models import AcquisitionLead
    from src.models.automation import ReplyDraft
    from src.services import draft_qa, lead_outreach

    llm_budget = 60  # free models: at most this many proofread calls per repair run
    stats = {"checked": 0, "regenerated": 0, "to_email": 0, "rejected": 0, "ok": 0, "flagged": 0}
    async with session_factory() as s:
        rows = list((await s.execute(
            select(ReplyDraft).where(ReplyDraft.status == "pending", ReplyDraft.kind == "outreach",
                                     ReplyDraft.project_id.is_(None)).limit(limit))).scalars())
        for d in rows:
            meta = dict(d.meta or {})
            if meta.get("source") != CRM_SOURCE:
                continue  # proposals from the opportunity pipeline have their own critic
            if meta.get("gate") == GATE_VERSION and meta.get("gate_ok"):
                continue
            stats["checked"] += 1
            lead = await s.get(AcquisitionLead, d.lead_id) if d.lead_id else None
            edited = bool((d.final_text or "").strip())
            channel = d.channel
            # 1) cold lead on WhatsApp -> email if it has one, otherwise set aside (not deleted)
            if lead is not None and channel == "whatsapp" and not whatsapp_allowed(lead):
                target = pick_channel(lead)
                if target == "email":
                    from src.services.lead_normalize import normalize_email

                    d.channel, d.recipient = "email", (normalize_email(lead.email) or "")[:64]
                    channel = "email"
                    meta["moved_from"] = "whatsapp"
                    meta["subject"] = lead_outreach.generate_message(lead)["subject"]
                    stats["to_email"] += 1
                else:
                    d.status, d.decided_at = "rejected", datetime.now(UTC)
                    meta.update({"reject_reason": _REJECT_REASON_COLD, "gate": GATE_VERSION, "gate_ok": False})
                    d.meta = meta
                    stats["rejected"] += 1
                    continue
            # 2) text: regenerate generated (never owner-edited) drafts from the clean templates
            raw_name = (lead.company_name if lead is not None else "") or ""
            current = (d.final_text if edited else d.draft_text) or ""
            res = await gate(current, raw_name=raw_name, display_name=clean_company_name(raw_name)["name"],
                             provider=None)
            if not res.ok and lead is not None and not edited:
                generated = lead_outreach.generate_message(lead, variant=meta.get("variant") or None, lang="ar")
                regen = generated["message"]
                if channel == "email":
                    meta["subject"] = generated["subject"]
                use = provider if llm_budget > 0 else None
                llm_budget -= 1 if use is not None else 0
                res = await gate(regen, raw_name=raw_name, display_name=clean_company_name(raw_name)["name"],
                                 provider=use)
                if res.ok:
                    d.draft_text = res.text
                    stats["regenerated"] += 1
            elif res.ok and provider is not None and not edited and llm_budget > 0:
                llm_budget -= 1
                res = await gate(current, raw_name=raw_name, display_name=clean_company_name(raw_name)["name"],
                                 provider=provider)
                if res.ok and res.text != current:
                    d.draft_text = res.text
            if not res.ok:
                if edited:  # the owner's own text: keep it, but flag it loudly
                    meta.update({"gate": GATE_VERSION, "gate_ok": False, "gate_issues": res.issues})
                    d.meta = meta
                    await draft_qa.score_and_tag(s, d)
                    stats["flagged"] += 1
                    continue
                d.status, d.decided_at = "rejected", datetime.now(UTC)
                meta.update({"reject_reason": "quality_gate: " + ", ".join(res.issues)[:160], "gate": GATE_VERSION,
                             "gate_ok": False})
                d.meta = meta
                stats["rejected"] += 1
                continue
            meta.update({"gate": GATE_VERSION, "gate_ok": True, "proofread": res.proofread})
            d.meta = meta
            await draft_qa.score_and_tag(s, d)
            stats["ok"] += 1
        await s.commit()
    log.info("outreach repair: %s", stats)
    return stats
