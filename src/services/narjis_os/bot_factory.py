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
MAX_DOC_CHARS = 8000
MAX_TEXT = 500
PAYMENT_WORDS = ("ادفع", "دفع", "الدفع", "بطاقة", "مدى", "فيزا", "تحويل", "سداد", "عربون", "اشتري الآن",
                 "pay", "payment", "card", "visa", "checkout", "deposit")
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
                slug: Optional[str] = None) -> dict:
    """Create the demo bot. Returns {slug, path, docs, chunks}."""
    from src.models import ClientProject
    from src.models.agent_tools import KnowledgeDoc
    from src.services.rag import store

    if not pages:
        raise ValueError("no_pages")
    await purge(session)
    count = (await session.execute(select(func.count()).select_from(ClientProject).where(
        ClientProject.email.like(f"{EMAIL_PREFIX}%{EMAIL_DOMAIN}")))).scalar() or 0
    if count >= MAX_DEMOS:
        raise ValueError("demo_limit")
    slug = slug or make_slug(company_name if re.search(r"[A-Za-z]", company_name or "") else source_url.split("//")[-1])
    meta = {"factory": True, "slug": slug, "company": company_name[:80], "source_url": source_url[:300],
            "pages": [p.url for p in pages][:12], "created_at": datetime.now(UTC).isoformat(), "run_id": run_id}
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
    return {"slug": slug, "path": f"/demo/bot/{slug}", "docs": docs, "chunks": chunks}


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
    return {"slug": meta.get("slug"), "company": meta.get("company") or project.client_name,
            "source_url": meta.get("source_url"), "pages": len(meta.get("pages") or []),
            "created_at": meta.get("created_at"), "label": LABEL,
            "examples": ["وش خدماتكم؟", "كيف أتواصل معكم؟", "وين موقعكم؟"]}


def _wants_payment(text: str) -> bool:
    t = text.lower()
    return any(w in t for w in PAYMENT_WORDS)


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
    if _wants_payment(text):
        return {"reply": PAYMENT_REPLY.format(name=name), "kind": "demo_no_payment", "demo": True, "label": LABEL}
    hits = await store.retrieve(session, text, project_id=project.id, k=3)
    allow_llm = os.getenv("NARJIS_DEMO_LLM", "1") != "0"
    ans = await generate.answer(text, hits, name=name, allow_llm=allow_llm, guard=tenant_reply.contains_pitch)
    reply, kind = ans.text, ans.source
    if not reply:
        reply = _lexical_fallback(hits)
        kind = "extractive" if reply else "not_found"
    if not reply:
        reply = (f"ما لقيت هذه المعلومة في صفحات موقع {name} العامة. "
                 "في النسخة الفعلية يحوّل الوكيل سؤالك لفريقهم ويرجع لك بالرد.")
    if tenant_reply.contains_pitch(reply):
        reply, kind = PAYMENT_REPLY.format(name=name), "guarded"
    return {"reply": reply, "kind": kind, "demo": True, "label": LABEL,
            "sources": [h.get("title") for h in hits[:2]] if kind in ("llm", "extractive") else []}


async def list_demos(session, limit: int = 30) -> list[dict]:
    from src.models import ClientProject

    rows = (await session.execute(select(ClientProject).where(
        ClientProject.status == "demo", ClientProject.email.like(f"{EMAIL_PREFIX}%{EMAIL_DOMAIN}"))
        .order_by(ClientProject.created_at.desc()).limit(limit))).scalars().all()
    return [info(p) for p in rows]

