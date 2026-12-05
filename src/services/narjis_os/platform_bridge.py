"""Bridge to an outside automation platform (n8n or any webhook tool), merged into the owner page.

One system, not two: /owner/os stays the only command box, ``command`` stays the only router,
and the team memory stays the only memory. The platform is just another agent:

* out: ``forward()`` POSTs the owner's request + the hand-off paper to ``NARJIS_PLATFORM_WEBHOOK``
  (header ``X-Narjis-Secret: NARJIS_PLATFORM_SECRET``), and its JSON answer is shown on /owner/os;
* in: the platform writes back through ``/api/owner/os/ingest`` (leads) and ``/api/owner/os/memory``
  (lessons), both with ``CRON_SECRET``, so everything lands in the same rows the team reads.

Nothing here costs money; with no webhook set it answers what is needed to switch it on.
"""
from __future__ import annotations

import os

import httpx

TIMEOUT = 25.0


def webhook() -> str:
    return os.environ.get("NARJIS_PLATFORM_WEBHOOK", "").strip()


def status() -> dict:
    return {"configured": bool(webhook()), "secret": bool(os.environ.get("NARJIS_PLATFORM_SECRET", "").strip())}


async def forward(payload: dict, client: httpx.AsyncClient | None = None) -> dict:
    url = webhook()
    if not url:
        return {"ok": False, "answer_ar": ("منصة الربط غير موصولة بعد. كل شيء شغال من هنا بدونها. لتوصيلها: "
                                           "ضع رابط الويب هوك في NARJIS_PLATFORM_WEBHOOK وكلمة سر في NARJIS_PLATFORM_SECRET على Render."),
                "items": []}
    headers = {"X-Narjis-Secret": os.environ.get("NARJIS_PLATFORM_SECRET", "")}
    own = client is None
    client = client or httpx.AsyncClient(timeout=TIMEOUT)
    try:
        r = await client.post(url, json=payload, headers=headers)
        data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {"answer": r.text[:2000]}
        if r.status_code >= 400:
            return {"ok": False, "answer_ar": f"المنصة ردّت بخطأ {r.status_code}.", "items": []}
        return {"ok": True, "answer_ar": str(data.get("answer") or data.get("answer_ar") or "تم.")[:3000],
                "items": [str(i)[:400] for i in (data.get("items") or [])][:10]}
    except (httpx.HTTPError, ValueError):
        return {"ok": False, "answer_ar": "ما قدرنا نوصل للمنصة الحين؛ الفريق كمّل الطلب من هنا.", "items": []}
    finally:
        if own:
            await client.aclose()
