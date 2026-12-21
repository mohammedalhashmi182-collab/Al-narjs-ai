"""Bot Factory: the client's pages -> knowledge base -> grounded reply bot -> live demo link.

Storage reuses the platform's tenant model (no new tables):

* one ``ClientProject`` per demo with ``status="demo"`` (renewals, usage,
  billing and payments already ignore or refuse demo projects) and an
  ``@demo.invalid`` address that encodes the demo slug;
* one ``KnowledgeDoc`` per crawled page, indexed by the existing hybrid RAG
  (vector + lexical, Arabic normalisation) in ``src.services.rag``.

Replies come only from the client's own pages (``rag.generate.answer``: a
model reply is rejected unless grounded, otherwise the verbatim source).
Payment or booking requests get a fixed "this is a demo" answer. Demos
expire after ``NARJIS_DEMO_TTL_DAYS`` (default 30) and are capped in number.
"""
from __future__ import annotations

import json
import os
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Optional

from sqlalchemy import func, select

from src.services.narjis_os.crawler import Page

EMAIL_PREFIX = "factory-"
EMAIL_DOMAIN = "@demo.invalid"
MAX_DEMOS = 300
# Shared sector/standard demos are infrastructure, not per-lead demos: they
# neither count toward nor are blocked by the MAX_DEMOS cap.
SHARED_SLUG_PREFIXES = ("sector-", "standard-")
MAX_DOC_CHARS = 8000
MAX_TEXT = 500
PAYMENT_WORDS = ("ادفع", "دفع", "الدفع", "بطاقة", "مدى", "فيزا", "تحويل", "سداد", "عربون", "اشتري الآن",
                 "pay", "payment", "card", "visa", "checkout", "deposit")
BUILDER_VERSION = 2  # bump when crawling/chunking changes so the self-demo rebuilds
PAYMENT_REPLY = ("هذه نسخة تجريبية 🙏 لا يتم فيها أي دفع أو حجز حقيقي. "
                 "في النسخة الفعلية يحوّل الوكيل طلبك لفريق {name} لإكماله.")
LABEL = "🧪 نسخة تجريبية بناها فريق النرجس من صفحات موقعكم العامة. الإجابات من محتوى الموقع فقط."


def ttl() -> timedelta:
    try:
        return timedelta(days=max(1, int(os.getenv("NARJIS_DEMO_TTL_DAYS", "30"))))
    except ValueError:
        return timedelta(days=30)


def make_slug(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:28] or "client"
    return f"{base}-{secrets.token_hex(4)}"


def _email(slug: str) -> str:
    return f"{EMAIL_PREFIX}{slug}{EMAIL_DOMAIN}"


def valid_slug(slug: str) -> bool:
    return bool(re.fullmatch(r"[a-z0-9-]{3,48}", slug or ""))


def paragraphs(text: str, size: int = 480) -> str:
    """Group short lines into paragraphs so each RAG chunk carries context."""
    out, cur = [], ""
    for line in (text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        if cur and len(cur) + len(line) > size:
            out.append(cur)
            cur = ""
        cur = f"{cur}\n{line}".strip()
    if cur:
        out.append(cur)
    return "\n\n".join(out)[:MAX_DOC_CHARS]


def meta_of(project) -> dict:
    try:
        data = json.loads(project.subscription_note or "{}")
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


async def purge(session, now: Optional[datetime] = None) -> int:
    from src.models import ClientProject

    now = now or datetime.now(UTC)
    rows = (await session.execute(select(ClientProject).where(
        ClientProject.status == "demo", ClientProject.email.like(f"{EMAIL_PREFIX}%{EMAIL_DOMAIN}")))).scalars().all()
    removed = 0
    for p in rows:
        created = meta_of(p).get("created_at")
        try:
            when = datetime.fromisoformat(created) if created else None
        except ValueError:
            when = None
        if when is not None and when.tzinfo is None:
            when = when.replace(tzinfo=UTC)
        if when is not None and now - when > ttl():
            await session.delete(p)
            removed += 1
    await session.flush()
    return removed


async def build(session, *, company_name: str, source_url: str, pages: list[Page], run_id: Optional[str] = None,
                slug: Optional[str] = None, lang: str = "ar", presentation: Optional[dict] = None) -> dict:
    """Create the demo bot. Returns {slug, path, docs, chunks}."""
    from src.models import ClientProject
    from src.models.agent_tools import KnowledgeDoc
    from src.services.rag import store

    if not pages:
        raise ValueError("no_pages")
    await purge(session)
    slug = slug or make_slug(company_name if re.search(r"[A-Za-z]", company_name or "") else source_url.split("//")[-1])
    if not slug.startswith(SHARED_SLUG_PREFIXES):
        count = (await session.execute(select(func.count()).select_from(ClientProject).where(
            ClientProject.email.like(f"{EMAIL_PREFIX}%{EMAIL_DOMAIN}"),
            ~ClientProject.email.like(f"{EMAIL_PREFIX}sector-%{EMAIL_DOMAIN}"),
            ~ClientProject.email.like(f"{EMAIL_PREFIX}standard-%{EMAIL_DOMAIN}"),
        ))).scalar() or 0
        if count >= MAX_DEMOS:
            raise ValueError("demo_limit")
    meta = {"factory": True, "lang": lang, "v": BUILDER_VERSION, "slug": slug, "company": company_name[:80], "source_url": source_url[:300],
            "pages": [p.url for p in pages][:12], "created_at": datetime.now(UTC).isoformat(), "run_id": run_id}
    if presentation:
        meta["presentation"] = presentation
    project = ClientProject(client_name=f"تجربة: {company_name}"[:255], phone="demo", email=_email(slug),
                            package="bidaya", status="demo", reply_mode="review",
                            subscription_note=json.dumps(meta, ensure_ascii=False))
    session.add(project)
    await session.flush()
    chunks = 0
    docs = 0
    for page in pages:
        content = paragraphs(page.text)
        if not content:
            continue
        doc = KnowledgeDoc(project_id=project.id, title=(page.title or page.url)[:255], source="text", content=content)
        session.add(doc)
        await session.flush()
        chunks += await store.index_doc(session, doc)
        docs += 1
    if not docs or not chunks:
        await session.delete(project)
        await session.flush()
        raise ValueError("empty_knowledge_base")
    return {"slug": slug, "path": f"/demo/bot/{slug}", "docs": docs, "chunks": chunks, "project_id": str(project.id)}


async def get_demo(session, slug: str):
    from src.models import ClientProject

    if not valid_slug(slug):
        return None
    project = (await session.execute(select(ClientProject).where(
        ClientProject.email == _email(slug), ClientProject.status == "demo"))).scalar_one_or_none()
    if project is None:
        return None
    created = meta_of(project).get("created_at")
    try:
        if created and datetime.now(UTC) - datetime.fromisoformat(created) > ttl():
            return None
    except (ValueError, TypeError):
        pass
    return project


def info(project) -> dict:
    meta = meta_of(project)
    english = meta.get("lang") == "en"
    return {"lang": "en" if english else "ar", "slug": meta.get("slug"), "company": meta.get("company") or project.client_name,
            "source_url": meta.get("source_url"), "pages": len(meta.get("pages") or []),
            "created_at": meta.get("created_at"), "label": ("Demo built from your public pages." if english else LABEL),
            "examples": ["What services do you offer?", "How can I contact you?", "Where are you located?"] if english else ["ما الخدمات التي تقدمونها؟", "كيف أتواصل معكم؟", "أين يقع مقرّكم؟"]}


def _wants_payment(text: str) -> bool:
    t = text.lower()
    return any(w in t for w in PAYMENT_WORDS)


NOT_FOUND = ("ما لقيت هذه المعلومة في صفحات موقع {name} العامة. "
             "في النسخة الفعلية يحوّل الوكيل سؤالك لفريقهم ويرجع لك بالرد.")
SELF_HOSTS = ("alnarjisai.com",)


def is_self_demo(meta: dict) -> bool:
    from urllib.parse import urlsplit

    host = (urlsplit(str(meta.get("source_url") or "")).hostname or "").lower()
    return any(host == h or host.endswith("." + h) for h in SELF_HOSTS)


_AR_NORM = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ة": "ه", "ى": "ي"})
_STOP = {"وش", "ايش", "كم", "هل", "عندكم", "لكم", "عن", "في", "من", "على", "اللي", "الي", "what", "how", "the",
         "you", "your", "do", "does", "is", "are", "and", "for", "can"}


_SYN = {"اسعار": "سعر", "باقه": "باقات", "خدمه": "خدمات", "منتج": "منتجات", "فروع": "فرع", "مواعيد": "موعد",
        "prices": "price", "pricing": "price", "plans": "plan", "services": "service"}
_PREFIXES = ("وال", "بال", "كال", "فال", "لل", "ال")


def _terms(text: str) -> set[str]:
    out = set()
    clean = re.sub(r"[\u064B-\u0652\u0640]", "", (text or "").lower().translate(_AR_NORM))
    for tok in re.findall(r"\w+", clean):
        for pre in _PREFIXES:
            if tok.startswith(pre) and len(tok) - len(pre) >= 3:
                tok = tok[len(pre):]
                break
        tok = _SYN.get(tok, tok)
        if len(tok) >= 3 and tok not in _STOP:
            out.add(tok)
    return out


_DIGIT = re.compile(r"[0-9\u0660-\u0669]")
_FIGURE_Q = re.compile(r"كم|سعر|اسعار|أسعار|تكلف|رسوم|price|cost|fee|how much", re.I)


def focused_extract(question: str, hits: list[dict], max_chars: int = 520) -> Optional[str]:
    """The few source lines that share words with the question, with a little context."""
    want = _terms(question)
    if not want:
        return None
    figures = bool(_FIGURE_Q.search(question or ""))
    best: tuple[float, int, list[str], set[int]] | None = None
    for rank, hit in enumerate(hits[:4]):
        lines = [ln.strip() for ln in str(hit.get("text") or "").splitlines() if ln.strip()]
        base = [float(sum(1 for w in want if any(w in h or h in w for h in _terms(line) if len(h) >= 3)))
                for line in lines]
        scored = []
        for i, line in enumerate(lines):
            score = base[i]
            near = score or (i > 0 and base[i - 1]) or (i + 1 < len(lines) and base[i + 1])
            if figures and near and _DIGIT.search(line):
                score += 1.5  # "how much" questions want the lines that carry the figures
            if score:
                scored.append((score, i))
        if not scored:
            continue
        scored.sort(key=lambda x: (-x[0], x[1]))
        top = scored[:3]
        total = sum(sc for sc, _ in top) - rank * 0.25
        keep: set[int] = set()
        for _, i in top:
            keep.update(j for j in (i - 1, i, i + 1, i + 2) if 0 <= j < len(lines))
        if figures and not any(_DIGIT.search(lines[j]) for j in keep):
            total -= 3  # a "how much" answer without a single figure is not an answer
        if best is None or total > best[0]:
            best = (total, rank, lines, keep)
    if best is None:
        return None
    _, _, lines, keep = best
    out, size = [], 0
    for j in sorted(keep):
        if size + len(lines[j]) > max_chars:
            break
        out.append(lines[j])
        size += len(lines[j]) + 1
    return "\n".join(out) or None


def _lexical_fallback(hits: list[dict]) -> Optional[str]:
    best = next((h for h in hits if float(h.get("coverage") or 0) >= 0.5), None)
    if best is None:
        return None
    return best["text"][:600]


async def chat(session, project, text: str) -> dict:
    from src.services import tenant_reply
    from src.services.rag import generate, store

    meta = meta_of(project)
    name = meta.get("company") or "الشركة"
    text = (text or "").strip()[:MAX_TEXT]
    if not text:
        return {"reply": "", "kind": "empty", "demo": True, "label": LABEL}
    english = bool(re.search(r"[A-Za-z]", text)) and not re.search(r"[؀-ۿ]", text)
    missing = (f"I could not find that information on {name}'s public pages. Your team can confirm it."
               if english else NOT_FOUND.format(name=name))
    if _wants_payment(text):
        return {"reply": ("This is a demo. Your team handles payments and bookings." if english else PAYMENT_REPLY.format(name=name)), "kind": "demo_no_payment", "demo": True, "label": LABEL}
    hits = await store.retrieve(session, text, project_id=project.id, k=4)
    allow_llm = os.getenv("NARJIS_DEMO_LLM", "1") != "0"
    # A client's demo must never pitch Al Narjis; our own self-demo is allowed to talk about itself.
    guard = None if is_self_demo(meta) else tenant_reply.contains_pitch
    ans = await generate.answer(text, hits, name=name, allow_llm=allow_llm, guard=guard, language="en" if english else "ar")
    reply, kind = ans.text, ans.source
    if kind == "extractive":  # the model was off or its draft was rejected: quote only the relevant lines
        reply = focused_extract(text, hits) or reply
    if not reply and ans.handoff != "no_answer":
        reply = _lexical_fallback(hits)
        kind = "extractive" if reply else "not_found"
    if not reply:
        reply = missing
    if guard is not None and guard(reply):
        reply, kind = missing, "guarded"
    return {"reply": reply, "kind": kind, "demo": True, "label": LABEL,
            "sources": [h.get("title") for h in hits[:2]] if kind in ("llm", "extractive") else []}


async def list_demos(session, limit: int = 30) -> list[dict]:
    from src.models import ClientProject

    rows = (await session.execute(select(ClientProject).where(
        ClientProject.status == "demo", ClientProject.email.like(f"{EMAIL_PREFIX}%{EMAIL_DOMAIN}"))
        .order_by(ClientProject.created_at.desc()).limit(limit))).scalars().all()
    return [info(p) for p in rows]

