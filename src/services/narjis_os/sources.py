"""Source registry and gate for the lead hunter.

Every source declares how it may be used. The gate only lets a source run when
it is free, needs no login, asks for no selfie or ID verification, and its terms
allow public reading. Blocked platforms can never run, even if an env var lists
them. Reddit is read-only public data (owner approved 5 Dec 2026): never an
automated reply or DM there.
"""
from __future__ import annotations

from dataclasses import dataclass

BLOCKED = ("mostaql", "khamsat", "upwork", "fiverr")  # owner: no Hsoub (مستقل/خمسات), no selfie/ID platforms


@dataclass(frozen=True)
class Source:
    key: str
    kind: str              # marketplace | forum | social | jobs | rss
    free: bool = True
    needs_login: bool = False
    id_verification: bool = False
    terms_ok: bool = True
    reply_allowed: bool = False   # may the team answer on the platform itself? (never automated)
    buyer_by_nature: bool = False  # every item is a request to hire/build
    note: str = ""


REGISTRY: dict[str, Source] = {s.key: s for s in (
    Source("freelancer", "marketplace", buyer_by_nature=True, note="official public projects API; bids stay on the platform"),
    Source("peopleperhour", "marketplace", buyer_by_nature=True,
           note="public freelance-jobs listings; 15 free proposals/month is platform metadata only; no login, no auto-bid"),
    Source("hn_freelance", "forum", note="monthly Seeking freelancer thread"),
    Source("hn", "forum", note="Algolia public search"),
    Source("reddit", "forum", note="off unless NARJIS_REDDIT=1; public JSON read only, no replies or DMs"),
    Source("remoteok", "jobs", buyer_by_nature=True, note="public API, attribution by link"),
    Source("remotive", "jobs", buyer_by_nature=True, note="public API"),
    Source("jobicy", "jobs", buyer_by_nature=True, note="public API"),
    Source("wwr", "jobs", buyer_by_nature=True, note="We Work Remotely public RSS"),
    Source("himalayas", "jobs", buyer_by_nature=True, note="Himalayas free public jobs API"),
    Source("workingnomads", "jobs", buyer_by_nature=True, note="Working Nomads free public jobs API"),
    Source("mastodon", "social", note="public hashtag timelines"),
    Source("rss", "rss", note="NARJIS_RSS_FEEDS, or built-in Google News RSS when that var is empty"),
    Source("x", "social", note="ingest only (assistant-side search); no replies on X"),
    Source("linkedin", "social", note="ingest only: public posts found by web search; no login, no scraping, no replies"),
)}


def allowed(key: str) -> bool:
    k = (key or "").strip().lower()
    if not k or any(b in k for b in BLOCKED):
        return False
    s = REGISTRY.get(k)
    return bool(s and s.free and not s.needs_login and not s.id_verification and s.terms_ok)


def gate(keys) -> list[str]:
    return [k for k in keys if allowed(k)]


def info(key: str) -> dict:
    s = REGISTRY.get(key)
    return {} if s is None else {"kind": s.kind, "note": s.note, "reply_allowed": s.reply_allowed}
