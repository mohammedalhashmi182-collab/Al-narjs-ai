"""Final Arabic proofreading pass for text Al Narjis shows or sends.

Why (30 Dec 2026): the owner kept seeing spelling and grammar mistakes in Arabic
output. Free models were compared on 10 real Al Narjis texts (see
docs/arabic-models-eval.md). Groq openai/gpt-oss-120b fixed the most errors
without rewriting, so it is the proofreader. The generator stays unchanged.

Two layers, both free:

1. rule_fix - deterministic fixes of unambiguous mistakes (split "bel lail",
   "tabdaa", "mata" written with alef maqsura mistakes, Persian letters...).
2. proofread - one call to the proofreader model (Groq gpt-oss-120b, then
   Gemini flash-lite on the same free keys the app already uses). The model's
   version is accepted only when it is safe: same numbers, links, emails,
   hashtags and emoji, similar length, similar wording, no new Latin words, and
   no Saudi dialect word swapped for formal Arabic.

If every model is down, slow or returns something unsafe, the text still gets
the rule fixes and is returned. The function never raises.
"""
from __future__ import annotations

import asyncio
import difflib
import logging
import os
import re
import time
from typing import Any, Optional

log = logging.getLogger(__name__)

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
DEFAULT_PROOF_MODEL = "openai/gpt-oss-120b"
DEFAULT_GEMINI_PROOF_MODEL = "gemini-3.5-flash-lite"
TIMEOUT_SECONDS = 12.0
MAX_CHARS = 6000
_COOLDOWN_SECONDS = 90.0
_cooldown_until: dict[str, float] = {}

SYSTEM = (
    "أنت مدقق لغوي عربي محترف تعمل لدى شركة سعودية. صحّح في النص الأخطاء الإملائية والنحوية وعلامات الترقيم فقط. "
    "حافظ على أسلوب النص كما هو: إذا كان النص باللهجة السعودية العامية (مثل: وش، مو، لين، الحين، تبي، عشان، كذا) "
    "فأبقه باللهجة السعودية ولا تحوّله إلى الفصحى. "
    "لا تغيّر المعنى، ولا تضف أي كلمة أو معلومة أو رقم أو رابط، ولا تحذف أي جملة، ولا تغيّر الأرقام أو الرموز التعبيرية أو الهاشتاقات. "
    "لا تضف شرحاً ولا مقدمة ولا علامات تنصيص. أعد النص المصحح فقط كما هو، محافظاً على الأسطر والفقرات."
)

_W = r"(?<![\wء-ي])"
_E = r"(?![\wء-ي])"


def _rx(word: str) -> "re.Pattern[str]":
    return re.compile(_W + word + _E)


# Unambiguous mistakes only. Accepted dialect spellings are left alone.
_RULES: list[tuple["re.Pattern[str]", str]] = [
    (re.compile(r"بل\s+ليل"), "بالليل"),
    (_rx("بلوقت"), "بالوقت"),
    (_rx("بلليل"), "بالليل"),
    (_rx("باليل"), "بالليل"),
    (_rx("تبداء"), "تبدأ"),
    (_rx("بداء"), "بدأ"),
    (_rx("نبداء"), "نبدأ"),
    (_rx("يبداء"), "يبدأ"),
    (_rx("متي"), "متى"),
    (_rx("حتي"), "حتى"),
    (_rx("الذى"), "الذي"),
    (_rx("التى"), "التي"),
    (_rx("فى"), "في"),
    (_rx("علي"), "على"),
    (_rx("الي"), "إلى"),
    (_rx("إلي"), "إلى"),
    (_rx("اذا"), "إذا"),
    (_rx("لان"), "لأن"),
    (_rx("ايضا"), "أيضاً"),
    (_rx("يسئل"), "يسأل"),
    (_rx("تسئل"), "تسأل"),
    (_rx("مسئول"), "مسؤول"),
    (_rx("مسئولية"), "مسؤولية"),
    (_rx("هاذا"), "هذا"),
    (_rx("هاذه"), "هذه"),
    (_rx("لاكن"), "لكن"),
    (_rx("ذالك"), "ذلك"),
    (_rx("اللذي"), "الذي"),
    (_rx("اللتي"), "التي"),
    (_rx(r"انشاء\s+الله"), "إن شاء الله"),
    (_rx(r"إنشاء\s+الله"), "إن شاء الله"),
    (_rx("إستقبال"), "استقبال"),
    (_rx("الإستقبال"), "الاستقبال"),
    (_rx("إستخدام"), "استخدام"),
    (_rx("الإستخدام"), "الاستخدام"),
    (_rx("إستخدم"), "استخدم"),
    (_rx("إستمتع"), "استمتع"),
    (_rx("إستخلاص"), "استخلاص"),
    (_rx("إستفسار"), "استفسار"),
    (_rx("إستفسارات"), "استفسارات"),
    (_rx("إكتساب"), "اكتساب"),
    (_rx("حاله وحده"), "حالة وحدة"),
    (_rx("حالة وحده"), "حالة وحدة"),
    (_rx("باسلوب"), "بأسلوب"),
    (_rx("وانت"), "وأنت"),
    (_rx("وارد عليك"), "وأرد عليك"),
    (_rx("احد"), "أحد"),
    (re.compile(r"الطبّي"), "الطبي"),
]

_PERSIAN = str.maketrans({"ک": "ك", "ی": "ي", "ھ": "ه", "ۀ": "ة"})


def is_arabic(text: str) -> bool:
    letters = re.findall(r"[^\W\d_]", text or "")
    if not letters:
        return False
    arabic = sum(1 for ch in letters if "\u0600" <= ch <= "\u06FF")
    return arabic >= 12 and arabic / len(letters) >= 0.6


def rule_fix(text: str) -> str:
    """Deterministic, safe fixes. Keeps line breaks."""
    t = (text or "").translate(_PERSIAN).replace("\r\n", "\n").replace("\u00a0", " ")
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r" *\n *", "\n", t)
    t = re.sub(r"\s+([،.؟!؛:])", r"\1", t)
    t = re.sub(r"،(?=[\u0600-\u06FF])", "، ", t)
    for pat, fix in _RULES:
        t = pat.sub(fix, t)
    return t.strip()


_NUMS = re.compile(r"[0-9\u0660-\u0669]+")
_LINKS = re.compile(r"https?://\S+|\b[\w.+-]+@[\w-]+\.[\w.-]+\b|\b[\w-]+\.(?:com|sa|net|org)\b", re.I)
_TAGS = re.compile(r"#\w+")
_EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF]")
_LATIN = re.compile(r"[A-Za-z]+")
_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")

_DIALECT = ["وش", "مو", "لين", "الحين", "تبي", "تبغى", "تبون", "عشان", "كذا", "زين", "حيل",
            "أبشر", "ابشر", "هلا", "حياك", "وين", "ليش", "ايش", "إيش", "يبي", "نبغى", "نبي", "بس", "بعدين",
            "شوي", "واجد", "خلاص"]
_FORMAL_SWAPS = {"مو": ["ليس", "ليست"], "وش": ["ماذا"], "لين": ["حتى"], "الحين": ["الآن"],
                 "تبي": ["تريد"], "عشان": ["لكي"], "وين": ["أين"], "ليش": ["لماذا"], "بس": ["فقط"]}


def _bag(rx: "re.Pattern[str]", t: str) -> list[str]:
    return sorted(x.translate(_AR_DIGITS) for x in rx.findall(t or ""))


def _words(t: str) -> list[str]:
    return re.findall(r"[\wء-ي]+", t or "")


def reject_reason(original: str, fixed: str) -> Optional[str]:
    """None when the model's version is safe to use, otherwise why it was rejected."""
    f = (fixed or "").strip()
    if not f:
        return "empty"
    if not (0.75 <= len(f) / max(len(original.strip()), 1) <= 1.25):
        return "length_changed"
    if _bag(_NUMS, f) != _bag(_NUMS, original):
        return "numbers_changed"
    if set(_LINKS.findall(f)) != set(_LINKS.findall(original)):
        return "links_changed"
    if set(_TAGS.findall(f)) != set(_TAGS.findall(original)):
        return "hashtags_changed"
    if _bag(_EMOJI, f) != _bag(_EMOJI, original):
        return "emoji_changed"
    if set(w.lower() for w in _LATIN.findall(f)) - set(w.lower() for w in _LATIN.findall(original)):
        return "latin_added"
    n_orig = len([ln for ln in original.split("\n") if ln.strip()])
    n_fixed = len([ln for ln in f.split("\n") if ln.strip()])
    if abs(n_fixed - n_orig) > 1:
        return "lines_changed"
    if difflib.SequenceMatcher(None, _words(original), _words(f)).ratio() < 0.6:
        return "rewritten"
    ow, fw = set(_words(original)), set(_words(f))
    for d in _DIALECT:
        if d in ow and d not in fw:
            swaps = _FORMAL_SWAPS.get(d, [])
            if not swaps or any(s in fw and s not in ow for s in swaps):
                return "dialect_changed"
    if re.search(r"^(النص|التصحيح)\s*[:：]", f):
        return "preamble"
    ow_last = _words(original)[-1:] 
    fw_last = _words(f)[-1:]
    if ow_last and fw_last and fw_last[0] != ow_last[0] and ow_last[0].startswith(fw_last[0]):
        return "truncated"
    return None


def _strip_wrapper(text: str) -> str:
    t = (text or "").strip()
    t = re.sub(r"<think>.*?</think>", "", t, flags=re.S).strip()
    fence = chr(96) * 3
    if t.startswith(fence):
        t = re.sub("^" + fence + r"[a-zA-Z]*\n?", "", t)
        t = re.sub(r"\n?" + fence + "$", "", t).strip()
    if len(t) >= 2 and t[0] in '"“«' and t[-1] in '"”»':
        t = t[1:-1].strip()
    return t


def _enabled() -> bool:
    return os.getenv("ARABIC_PROOFREAD", "1").strip() != "0"


def _chain() -> list[tuple[str, str, str]]:
    out = []
    groq = (os.getenv("GROQ_API_KEY") or "").strip()
    if groq:
        out.append(("groq", os.getenv("ARABIC_PROOFREAD_MODEL", DEFAULT_PROOF_MODEL).strip() or DEFAULT_PROOF_MODEL, groq))
    gem = (os.getenv("GEMINI_API_KEY") or "").strip()
    if gem:
        out.append(("gemini", os.getenv("ARABIC_PROOFREAD_GEMINI_MODEL", DEFAULT_GEMINI_PROOF_MODEL).strip()
                    or DEFAULT_GEMINI_PROOF_MODEL, gem))
    return out


async def _call(kind: str, model: str, key: str, text: str, timeout: float) -> Optional[str]:
    import httpx

    async with httpx.AsyncClient(timeout=timeout) as client:
        if kind == "groq":
            body: dict[str, Any] = {
                "model": model,
                "temperature": 0.1,
                "max_tokens": 1024,
                "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": text}],
            }
            if model.startswith("openai/gpt-oss"):
                body["reasoning_effort"] = "low"
            r = await client.post(GROQ_URL, headers={"Authorization": f"Bearer {key}"}, json=body)
            r.raise_for_status()
            choice = r.json()["choices"][0]
            if choice.get("finish_reason") == "length":
                return ""  # cut off: never use a truncated correction
            return (choice.get("message") or {}).get("content") or ""
        body = {
            "systemInstruction": {"parts": [{"text": SYSTEM}]},
            "contents": [{"role": "user", "parts": [{"text": text}]}],
            "generationConfig": {"temperature": 0.1, "maxOutputTokens": 4096},
        }
        r = await client.post(GEMINI_URL.format(model=model), headers={"x-goog-api-key": key}, json=body)
        r.raise_for_status()
        cand0 = r.json()["candidates"][0]
        if cand0.get("finishReason") == "MAX_TOKENS":
            return ""
        parts = cand0["content"].get("parts") or []
        return "".join(p.get("text", "") for p in parts if not p.get("thought"))


async def proofread(text: str, *, timeout: float = TIMEOUT_SECONDS, use_model: bool = True) -> tuple[str, dict]:
    """Return (text, meta). meta state: fixed | unchanged | rules_only | skipped."""
    original = text or ""
    meta: dict[str, Any] = {"state": "skipped", "model": None, "reason": None}
    if not original.strip() or not is_arabic(original):
        meta["reason"] = "not_arabic"
        return original, meta
    base = rule_fix(original)
    meta["state"] = "rules_only"
    if not use_model or not _enabled() or len(base) > MAX_CHARS or (chr(96) * 3) in base:
        if len(base) > MAX_CHARS:
            meta["reason"] = "too_long"
        return base, meta
    for kind, model, key in _chain():
        tag = f"{kind}:{model}"
        if _cooldown_until.get(tag, 0) > time.monotonic():
            continue
        try:
            raw = await asyncio.wait_for(_call(kind, model, key, base, timeout), timeout=timeout + 1)
        except Exception as exc:  # noqa: BLE001 - never block the reply
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status in (429, 500, 502, 503, 504) or isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
                _cooldown_until[tag] = time.monotonic() + _COOLDOWN_SECONDS
            log.info("arabic proofreader %s unavailable (%s)", tag, status or type(exc).__name__)
            meta["reason"] = f"{tag}:{status or type(exc).__name__}"
            continue
        cand = rule_fix(_strip_wrapper(raw or ""))
        why = reject_reason(base, cand)
        if why:
            meta["reason"] = f"{tag}:{why}"
            log.info("arabic proofreader %s output rejected (%s)", tag, why)
            continue
        meta.update({"state": "fixed" if cand != original.strip() else "unchanged", "model": tag, "reason": None})
        return cand, meta
    return base, meta


async def proofread_text(text: str, **kw: Any) -> str:
    """Proofread and return only the text; the input text on any unexpected failure."""
    try:
        out, _meta = await proofread(text, **kw)
        return out
    except Exception:  # noqa: BLE001
        log.warning("arabic proofreader failed", exc_info=True)
        return text
