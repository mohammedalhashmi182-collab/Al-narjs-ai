"""The CEO's hourly loop. No owner click needed; only money waits for the owner.

Every cycle (cron ``17 * * * *`` Asia/Riyadh, inside the existing web service,
no new service and nothing paid):

1. hunter   - free public sources, politely paced, deduplicated.
2. ceo      - for each new qualified lead (at most ``MAX_PER_CYCLE``): run the full
              pipeline (analyse the lead's own site, build the demo bot, write the
              proposal, critic loop). A lead with no site gets the generic reply.
3. outreach - one quality-checked email per lead who published a contact email,
              at most ``DAILY_CAP`` a day, only through the existing email
              sender; otherwise the message waits as «جاهز للإرسال» on /owner/os.

The owner kill switch (``automation_switch``) pauses this job like every other.
"""
from __future__ import annotations

import asyncio
import re
import sys
from datetime import UTC, datetime, timedelta
from typing import Any, Optional
from uuid import UUID, uuid4

from sqlalchemy import select

from src.services.narjis_os import audit, contacts, freelancer_bid, hunter, leads, orchestrator, outreach
from src.utils.logger import get_logger

logger = get_logger(__name__)

SCHEDULE_NAME = "narjis-os-autopilot"
SCHEDULE_CRON = "7,27,47 * * * *"  # every 20 minutes, Asia/Riyadh (owner: hunt and send around the clock)
MAX_PER_CYCLE = 5  # override with NARJIS_MAX_PER_CYCLE (bounded by free model quotas)


_SAFE_NAME = re.compile(r"[a-z0-9_]{1,32}")
_SAFE_REASON = re.compile(r"[a-z0-9_:-]{1,40}")
_SAFE_CLASS = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,40}")
_SAFE_STATUS = re.compile(r"[a-z_]{2,16}")
_SAFE_BID_ERROR = re.compile(r"[a-z0-9_]{1,24}")
_CRM_HOLDS = ("autosend_off", "email_unconfigured", "email_not_auto", "provider_rate_limited", "cap")


def _crm_summary(report: dict) -> dict:
    """Keep a bounded, recipient-free summary even when the cycle has over 20 fields."""
    reason = report.get("crm_hold_reason")
    if report.get("crm_error") or "crm_ready" not in report:
        reason = "unavailable"
    elif reason not in _CRM_HOLDS:
        reason = ""
    return {"checked": _n(report.get("enrich_checked")), "found": _n(report.get("enrich_email")),
            "ready": _n(report.get("crm_ready")), "sent": _n(report.get("crm_sent")),
            "failed": _n(report.get("crm_failed")), "hold": reason}


def _n(value: Any) -> int:
    try:
        n = int(value or 0)
    except (TypeError, ValueError):
        return 0
    return n if n >= 0 else 0


def cycle_summary(report: dict) -> str:
    """One stdout line: counts and reason codes only. Extra report fields are ignored."""
    report = report if isinstance(report, dict) else {}
    parts: list[str] = []
    sources = report.get("sources") if isinstance(report.get("sources"), dict) else {}
    for name, stats in sources.items():
        if not isinstance(stats, dict) or not _SAFE_NAME.fullmatch(str(name)):
            continue
        found, qual = _n(stats.get("found")), _n(stats.get("qualified"))
        if stats.get("ok") is False:
            err = str(stats.get("error") or "error")
            err = err if _SAFE_CLASS.fullmatch(err) else "error"
            parts.append(f"{name}:{found}/{qual}:{err}")
        else:
            parts.append(f"{name}:{found}/{qual}")
    reasons = report.get("bid_reasons") if isinstance(report.get("bid_reasons"), dict) else {}
    reason_bits = []
    for key in sorted(reasons):
        if not _SAFE_REASON.fullmatch(str(key)):
            continue
        n = _n(reasons[key])
        if n:
            reason_bits.append(f"{key}:{n}")
    codes = report.get("crm_issue_codes") if isinstance(report.get("crm_issue_codes"), dict) else {}
    crm_bits = [f"{k}:{_n(v)}" for k, v in sorted(codes.items()) if _SAFE_REASON.fullmatch(str(k)) and _n(v)]
    def _reasons(name: str) -> str:
        data = report.get(name) if isinstance(report.get(name), dict) else {}
        bits = [f"{k}:{_n(v)}" for k, v in sorted(data.items()) if _SAFE_REASON.fullmatch(str(k)) and _n(v)]
        return ",".join(bits) if bits else "-"

    status = str(report.get("status") or "")
    bid_error = str(report.get("bid_error") or "")
    fields = [
        "narjis-cycle",
        f"status={status if _SAFE_STATUS.fullmatch(status) else 'unknown'}",
        f"hunt_skipped={'true' if report.get('hunt_skipped') else 'false'}",
        f"sources={','.join(parts) if parts else '-'}",
        f"hunted={_n(report.get('hunted'))}",
        f"new={_n(report.get('new'))}",
        f"qualified={_n(report.get('qualified'))}",
        f"bids_placed={_n(report.get('bids'))}",
        f"bids_queued={_n(report.get('bids_queued'))}",
        f"bids_skipped={_n(report.get('bids_skipped'))}",
        f"bids_need_token={'true' if report.get('bids_need_token') else 'false'}",
        f"bid_reasons={','.join(reason_bits) if reason_bits else '-'}",
        f"bid_error={bid_error if _SAFE_BID_ERROR.fullmatch(bid_error) else '-'}",
        f"outreach_sent={_n(report.get('sent'))}",
        f"outreach_held={_n(report.get('held'))}",
        f"outreach_skipped={_n(report.get('skipped'))}",
        f"outreach_skip_reasons={_reasons('skip_reasons')}",
        f"outreach_hold_reasons={_reasons('hold_reasons')}",
        f"errors={_n(report.get('errors'))}",
        f"crm_enriched={_n(report.get('enrich_checked'))}",
        f"crm_emails_found={_n(report.get('enrich_email'))}",
        f"crm_forms_found={_n(report.get('enrich_form'))}",
        f"crm_sent={_n(report.get('crm_sent'))}",
        f"crm_held={_n(report.get('crm_held'))}",
        f"crm_ready={_n(report.get('crm_ready'))}",
        f"crm_hold={_crm_summary(report)['hold'] or '-'}",
        f"crm_failed={_n(report.get('crm_failed'))}",
        f"crm_issues={','.join(crm_bits) if crm_bits else '-'}",
    ]
    return " ".join(fields)


def log_cycle(report: dict) -> None:
    """One hourly line on stdout, where Render collects service logs. Counts only; no secrets."""
    sys.stdout.write(cycle_summary(report) + "\n")
    sys.stdout.flush()


def max_per_cycle() -> int:
    import os

    try:
        return max(1, min(12, int(os.getenv("NARJIS_MAX_PER_CYCLE", MAX_PER_CYCLE))))
    except ValueError:
        return MAX_PER_CYCLE
MIN_HUNT_GAP = timedelta(minutes=15)
CYCLE_ACTOR = "narjis-cycle"
_LOCK = asyncio.Lock()


async def ensure_schedule(scheduler) -> None:
    from src.automation.scheduler import ScheduleConfig
    from src.models import Schedule

    try:
        async with scheduler.session_factory() as session:
            exists = (await session.execute(select(Schedule).where(Schedule.name == SCHEDULE_NAME))).scalar_one_or_none()
            changed = False
            if exists is not None and exists.cron_expression != SCHEDULE_CRON:
                # Move an already-registered hourly schedule to the new cadence (replace_existing job).
                exists.cron_expression = SCHEDULE_CRON
                await session.commit()
                changed = True
            if exists is not None and changed and hasattr(scheduler, "_add_schedule_job"):
                try:
                    scheduler._add_schedule_job(exists)
                except Exception:  # noqa: BLE001
                    logger.warning("Could not reschedule the Al-Narjis OS autopilot")
        if exists is not None:
            return
        await scheduler.add_schedule(ScheduleConfig(
            name=SCHEDULE_NAME, target_type="narjis_autopilot", target_id=uuid4(), payload={},
            cron_expression=SCHEDULE_CRON, timezone="Asia/Riyadh"))
    except Exception:  # noqa: BLE001 - never crash startup
        logger.warning("Could not register the Al-Narjis OS autopilot schedule")


async def last_cycle(session) -> Optional[dict]:
    from src.models import Decision

    row = (await session.execute(select(Decision).where(Decision.actor == CYCLE_ACTOR)
                                 .order_by(Decision.created_at.desc()).limit(1))).scalar_one_or_none()
    if row is None:
        return None
    return {"at": row.created_at.isoformat() if row.created_at else None, **(row.evidence or {})}


async def _record_cycle(session, report: dict) -> None:
    from src.models import Decision

    evidence = audit.scrub(report)
    evidence["crm"] = _crm_summary(report)
    session.add(Decision(id=uuid4(), decision="cycle", evidence=evidence, actor=CYCLE_ACTOR, status="done"))
    await session.flush()


def _mission_need(opp) -> str:
    return f"{opp.title}. {opp.summary or ''}"[:600]


def _inr_lead(title: str, summary: str, opp, budget=None) -> bool:
    """Owner rule 22 Dec 2026: never contact leads priced in Indian Rupees.

    Checks the title and summary text plus the budget saved on the lead card
    (e.g. {"currency": "INR"}), which may not be repeated in the text.
    """
    try:
        if hunter.priced_in_inr(budget, title, summary):
            return True
    except Exception:  # noqa: BLE001
        return False
    return False


def _below_minimum(title: str, summary: str, budget=None) -> bool:
    """Approved minimums (23 Dec 2026): True only when a posted budget is provably under the service minimum."""
    try:
        from src.services.narjis_os import pricing_minimums

        text = re.sub(r"^\[\d+/100\]\s*", "", summary or "")
        return pricing_minimums.evaluate(title=title or "", text=text, budget=budget)["verdict"] == "below_minimum"  # «تسعير الطلبات الخارجية»
    except Exception:  # noqa: BLE001 - a price-test error never blocks a lead silently marked below
        return False


async def _process_lead(session_factory, provider, card_id, report: dict, *, reuse: Optional[tuple] = None) -> None:
    """One lead end to end. Failures stay inside this lead."""
    from src.models import Decision, WorkflowExecution
    from src.models.orchestration import MarketOpportunity

    async with session_factory() as s:
        card = (await s.execute(select(Decision).where(Decision.id == card_id))).scalar_one()
        ev = dict(card.evidence or {})
        opp = (await s.execute(select(MarketOpportunity).where(MarketOpportunity.id == UUID(ev["opp"])))).scalar_one()
        site, email = ev.get("site") or "", ev.get("email") or ""
        leads.update(card, state="processing")
        await audit.log(s, "ceo", f"فرصة جديدة مؤهلة: {opp.title[:90]}", reason=("لها موقع" if site else "بدون موقع منشور")
                        + ("، وفيها بريد منشور" if email else ""), evidence={"opp": ev["opp"], "score": ev.get("score")})
        await s.commit()
        title, summary, reasons = opp.title, opp.summary or "", ev.get("reasons") or []
        need = _mission_need(opp)

    run_id = None
    status = "no_site"
    if reuse:
        run_id, status = reuse
    elif site and hunter.is_aggregator_site(site):
        site = ""
        status = "aggregator_site"
    elif site:
        run_id = await orchestrator.start(session_factory, provider, url=site, need=need, opportunity_id=ev["opp"],
                                          background=False, trigger="autopilot")
        report["runs"] += 1
        async with session_factory() as s:
            ex = (await s.execute(select(WorkflowExecution).where(WorkflowExecution.id == UUID(run_id)))).scalar_one()
            status = (ex.context or {}).get("status") or ex.status
    async with session_factory() as s:
        card = (await s.execute(select(Decision).where(Decision.id == card_id))).scalar_one()
        opp = (await s.execute(select(MarketOpportunity).where(MarketOpportunity.id == UUID(ev["opp"])))).scalar_one()
        lang = outreach.language_of(title, summary)
        post_url = opp.url or ""
        msg = None
        demo: dict = {}
        proposal: dict = {}
        company = ""
        if status == "ready" and run_id:
            ex = (await s.execute(select(WorkflowExecution).where(WorkflowExecution.id == UUID(run_id)))).scalar_one()
            proposal = (ex.context or {}).get("proposal") or {}
            demo = ((ex.context or {}).get("state") or {}).get("demo") or {}
            company = ((ex.context or {}).get("state") or {}).get("profile", {}).get("company_name", "")
            if demo.get("path"):
                msg = outreach.compose(
                    lang=lang, post_url=post_url, reasons=reasons, site=site, company=company, activity=need,
                    proposal_url=f"{outreach.SITE}/proposal/{proposal['token']}", demo_url=f"{outreach.SITE}{demo['path']}",
                    plan_name=(proposal.get("offer") or {}).get("plan_name", ""),
                    monthly_sar=int((proposal.get("offer") or {}).get("monthly_halalas") or 0) // 100 or None)
        if opp.source == "hunter:freelancer":
            msg = outreach.marketplace_draft(title, summary, lang)
        elif msg is None and status == "no_site":
            msg = outreach.compose(lang=lang, post_url=post_url, reasons=reasons, activity=need)
        elif msg is None and site:
            # The site run did not end "ready" (needs_review, awaiting_owner, failed...): the lead still
            # publicly asked for what we build. Use the generic first message (our own demo, published
            # prices, no personal proposal link) instead of silently dropping a reachable lead.
            msg = outreach.compose(lang=lang, post_url=post_url, reasons=reasons, site=site, activity=need)
            ev_fallback = True
        ev_changes: dict[str, Any] = {"state": "done", "result": status, "run_id": run_id, "contact_checked": True}
        if locals().get("ev_fallback"):
            ev_changes["message_kind"] = "generic_fallback"
        # Free public channels (owner rule, 5 Dec 2026): a published email, else the lead's own site.
        channel = "email" if (card.evidence or {}).get("email") else ""
        if not channel and msg is not None and msg.get("channel") != "freelancer" and site:
            try:
                found = await contacts.discover(site)
            except Exception as exc:  # noqa: BLE001 - a site that will not load is simply "no contact found"
                found = {"email": "", "form": None, "contact_url": ""}
                logger.warning("contact discovery failed: %s", type(exc).__name__)
            if found.get("contact_url"):
                ev_changes["contact_url"] = found["contact_url"]
            if found.get("email"):
                ev_changes.update(email=found["email"], contact_source="site")
                channel = "email"
            elif found.get("form"):
                ev_changes.update(form=found["form"], contact_source="site")
                channel = "form"
            else:
                ev_changes["hold"] = "no_contact_found"
        from src.services.narjis_os import skills

        if demo.get("path") and opp.source != "hunter:freelancer":
            slug = demo.get("slug") or str(demo["path"]).rsplit("/", 1)[-1]
            ev_changes["demo"] = {"slug": slug}
            token = proposal.get("token") or ""
            monthly = int((proposal.get("offer") or {}).get("monthly_halalas") or 0) // 100 or None
            followup = await skills.write_followup(
                s, lang=lang, company=company, context=need, demo_path=demo.get("path"), post_url=post_url,
                reasons=reasons, site=site,
                proposal_url=f"{outreach.SITE}/proposal/{token}" if token else "",
                plan_name=(proposal.get("offer") or {}).get("plan_name", ""), monthly_sar=monthly, run_id=run_id)
            ev_changes["followup_preview"] = {
                "held": bool(followup.get("held")), "sent": False,
                "score": (followup.get("review") or {}).get("score")}
        if msg is None and opp.source != "hunter:freelancer":
            ev_changes.setdefault("hold", "no_message")
        if msg is not None:
            verdict = await skills.critic_review(s, kind="outreach", message=msg, run_id=run_id)
            ev_changes["message_quality"] = verdict["score"]
            if verdict["passed"] and msg.get("channel") == "freelancer":
                ev_changes.update(message=msg, outreach="freelancer_bid")
            elif verdict["passed"] and channel and _inr_lead(title, summary, opp, ev.get("budget")):
                ev_changes.update(message=msg, outreach="skipped", hold="currency_inr")
            elif verdict["passed"] and channel and _below_minimum(title, summary, ev.get("budget")):
                # Owner decision 30 Dec 2026: a lead we found ourselves that posted its own budget is
                # served at that budget, even below our minimums, to win the first clients.
                ev_changes.update(message=msg, outreach="ready", channel=channel, accepted_client_budget=True)
                report["ready"] += 1
            elif verdict["passed"] and channel:
                ev_changes.update(message=msg, outreach="ready", channel=channel)
                report["ready"] += 1
            elif verdict["passed"]:
                # Quality passed but there is no free public channel: say why instead of leaving it blank.
                ev_changes["message"] = msg
                ev_changes["outreach"] = "no_channel"
                ev_changes.setdefault("hold", "no_contact_found" if site else "no_email_published")
            elif not verdict["passed"]:
                ev_changes["outreach"] = "skipped"
                ev_changes["hold"] = "message_failed_quality"
                from src.services.narjis_os import memory

                await memory.remember(s, "رسالة تواصل توقفت عند الناقد: " + "، ".join(verdict["issues"][:5]),
                                      kind="outreach", role="critic")
        leads.update(card, **ev_changes)
        final = dict(card.evidence or {})
        if final.get("outreach") in (None, "", "none", "no_channel", "skipped") and final.get("outreach") != "freelancer_bid":
            why = str(final.get("hold") or ("pipeline_" + str(status) if msg is None else "not_sendable"))
            if final.get("outreach") == "skipped":
                report["skipped"] = report.get("skipped", 0) + 1
                report.setdefault("skip_reasons", {})[why] = report.setdefault("skip_reasons", {}).get(why, 0) + 1
            else:
                report.setdefault("hold_reasons", {})[why] = report.setdefault("hold_reasons", {}).get(why, 0) + 1
            await audit.log(s, "ceo", f"لم تُرسل رسالة لهذه الفرصة: {opp.title[:80]}",
                            reason=why, evidence={"opp": ev["opp"], "result": status}, status="skipped")
        await s.commit()


async def run_cycle(session_factory, provider: Any = None, *, force_hunt: bool = False, sender=None,
                    max_leads: Optional[int] = None, bid_client=None) -> dict:
    """One full pass. Safe to call twice: a second call while one runs returns immediately."""
    if _LOCK.locked():
        log_cycle({"status": "busy"})
        return {"status": "busy"}
    # Cross-instance lock (Postgres): during a deploy two instances overlap for a minute, and both may fire the
    # schedule. The in-process lock cannot see the other instance, so hold a DB advisory lock for the whole cycle.
    lock_conn = None
    try:
        async with session_factory() as probe:
            bind = probe.bind
        if bind is not None and bind.dialect.name == "postgresql":
            from sqlalchemy import text

            lock_conn = await bind.connect()
            got = (await lock_conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": _DB_LOCK_KEY})).scalar()
            if not got:
                await lock_conn.close()
                lock_conn = None
                log_cycle({"status": "busy"})
                return {"status": "busy"}
    except Exception:  # noqa: BLE001 - if the lock cannot be taken, fall back to the in-process lock
        if lock_conn is not None:
            await lock_conn.close()
        lock_conn = None
    try:
        return await _run_cycle_locked(session_factory, provider, force_hunt=force_hunt, sender=sender,
                                       max_leads=max_leads, bid_client=bid_client)
    finally:
        if lock_conn is not None:
            try:
                from sqlalchemy import text

                await lock_conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": _DB_LOCK_KEY})
                await lock_conn.commit()
            finally:
                await lock_conn.close()


_DB_LOCK_KEY = 7_412_026_1209


async def _run_cycle_locked(session_factory, provider: Any = None, *, force_hunt: bool = False, sender=None,
                            max_leads: Optional[int] = None, bid_client=None) -> dict:
    from src.models import Decision
    from src.models.orchestration import MarketOpportunity

    async with _LOCK:
        report: dict[str, Any] = {"status": "ok", "hunted": 0, "new": 0, "qualified": 0, "runs": 0, "ready": 0,
                                  "sent": 0, "held": 0, "errors": 0, "hunt_skipped": False,
                                  "bids": 0, "bids_queued": 0, "bids_skipped": 0, "forms": 0, "backfilled": 0,
                                  "skipped": 0, "skip_reasons": {}, "hold_reasons": {}}
        now = datetime.now(UTC)
        async with session_factory() as s:
            last = await last_cycle(s)
            recent_hunt = False
            if last and last.get("at") and not force_hunt:
                try:
                    at = datetime.fromisoformat(last["at"])
                    recent_hunt = (now - (at if at.tzinfo else at.replace(tzinfo=UTC))) < MIN_HUNT_GAP
                except ValueError:
                    pass
            if recent_hunt:
                report["hunt_skipped"] = True
            else:
                try:
                    h = await hunter.hunt(s)
                    report.update(hunted=sum(v.get("found", 0) for v in h["sources"].values()),
                                  new=h["new"], qualified=len(h["qualified"]))
                    report["sources"] = h["sources"]
                except Exception as exc:  # noqa: BLE001 - a source outage must not stop the team
                    report["errors"] += 1
                    logger.warning("hunt failed: %s", type(exc).__name__)
                    try:
                        await s.rollback()  # a failed insert leaves the session unusable until rolled back
                        await audit.log(s, "hunter", "تعذّرت جولة الصيد", reason=type(exc).__name__, status="failed")
                    except Exception:  # noqa: BLE001 - the rest of the cycle must still run
                        await s.rollback()
            # Qualified opportunities that never got a card (hunted before the loop existed).
            known = {(c.evidence or {}).get("opp") for c in await leads.all_cards(s, 500)}
            for o in (await s.execute(select(MarketOpportunity).where(
                    MarketOpportunity.state == "qualified", MarketOpportunity.source.like("hunter:%"))
                    .order_by(MarketOpportunity.created_at.desc()).limit(50))).scalars().all():
                if str(o.id) not in known:
                    await leads.create(s, o.id, reasons=[], score=None)
            await s.commit()
            fresh = [c for c in reversed(await leads.all_cards(s, 300)) if (c.evidence or {}).get("state") == "new"]
            # Reachable leads first (a published email, then a site to build a demo from), then the best fit.
            fresh.sort(key=lambda c: (not (c.evidence or {}).get("email"), not (c.evidence or {}).get("site"),
                                      -int((c.evidence or {}).get("score") or 0)))
            todo = [c.id for c in fresh]
        max_leads = max_leads or max_per_cycle()
        for card_id in todo[:max_leads]:
            try:
                await _process_lead(session_factory, provider, card_id, report)
            except Exception as exc:  # noqa: BLE001
                report["errors"] += 1
                logger.warning("autopilot lead failed: %s", type(exc).__name__)
                async with session_factory() as s:
                    card = (await s.execute(select(Decision).where(Decision.id == card_id))).scalar_one_or_none()
                    if card is not None:
                        leads.update(card, state="done", result="failed")
                        await audit.log(s, "ceo", "تعذّرت معالجة فرصة", reason=type(exc).__name__, status="failed")
                        await s.commit()
        report["backlog"] = max(0, len(todo) - max_leads)
        # Leads finished before the free-channel rule (a built demo, no contact tried yet): look at their site now.
        async with session_factory() as s:
            back = [(c.id, (c.evidence or {}).get("run_id")) for c in reversed(await leads.all_cards(s, 300))
                    if (c.evidence or {}).get("state") == "done" and (c.evidence or {}).get("result") == "ready"
                    and (c.evidence or {}).get("site") and (c.evidence or {}).get("outreach") in (None, "", "none")
                    and not (c.evidence or {}).get("contact_checked") and (c.evidence or {}).get("run_id")]
        for card_id, run_id in back[:max_per_cycle()]:
            try:
                await _process_lead(session_factory, provider, card_id, report, reuse=(run_id, "ready"))
                report["backfilled"] += 1
            except Exception as exc:  # noqa: BLE001
                report["errors"] += 1
                logger.warning("autopilot backfill failed: %s", type(exc).__name__)
        # Outreach: oldest ready first, until the daily cap.
        async with session_factory() as s:
            cycle_sent = 0
            for card in reversed(await leads.all_cards(s, 5000)):
                ev = card.evidence or {}
                if ev.get("outreach") != "ready":
                    continue
                opp = (await s.execute(select(MarketOpportunity).where(MarketOpportunity.id == UUID(ev["opp"])))).scalar_one_or_none()
                if opp is None:
                    continue
                if cycle_sent >= outreach.per_cycle_cap():
                    break  # paced: the next cycle continues
                try:
                    res = await outreach.attempt(s, card, opp, sender=sender)
                except Exception as exc:  # noqa: BLE001
                    report["errors"] += 1
                    logger.warning("outreach failed: %s", type(exc).__name__)
                    continue
                why = str((card.evidence or {}).get("hold") or "")
                if res == "sent":
                    report["sent"] += 1
                    cycle_sent += 1
                    if (card.evidence or {}).get("outreach") == "form_sent":
                        report["forms"] += 1
                elif res == "ready":
                    report["held"] += 1
                    why = why or "held"
                    report["hold_reasons"][why] = report["hold_reasons"].get(why, 0) + 1
                elif res == "skipped":
                    report["skipped"] += 1
                    why = why or "skipped"
                    report["skip_reasons"][why] = report["skip_reasons"].get(why, 0) + 1
            await s.commit()
            # CRM leads: find a public email or contact form for those without one, then send the first email
            # (quality gate, shared daily cap). Never raises.
            try:
                from src.services import crm_autopilot

                crm = await crm_autopilot.run(session_factory, provider, now=now)
                report.update({k: v for k, v in crm.items() if k.startswith(("enrich_", "crm_"))})
                report["sent"] += _n(crm.get("crm_sent"))
            except Exception as exc:  # noqa: BLE001 - the CRM step must not stop the cycle
                report["errors"] += 1
                logger.warning("crm autopilot failed: %s", type(exc).__name__)
            # Published-contact discovery for stored leads without a contact (29 Dec 2026), then the CRM
            # sender again so a newly found email goes out in the same cycle (one message per lead, cap).
            try:
                from src.services.narjis_os import contact_finder

                found = await contact_finder.run_batch(session_factory)
                report.update({k: v for k, v in found.items() if k.startswith("finder_")})
                if found.get("finder_email"):
                    from src.services import crm_autopilot

                    again = await crm_autopilot.send_ready(session_factory, provider, now=now)
                    report["sent"] += _n(again.get("crm_sent"))
            except Exception as exc:  # noqa: BLE001 - discovery must not stop the cycle
                report["errors"] += 1
                logger.warning("contact finder failed: %s", type(exc).__name__)
            # «عبد الكريم» offer outreach: client-specific interactive offer + short email linking it.
            try:
                from src.services import owner_offer

                report["offer_outreach"] = await owner_offer.run(session_factory, sender=sender)
                report["sent"] += int(report["offer_outreach"].get("sent") or 0)
                # The offer pass writes cards in its own sessions; drop this session's stale copies
                # so the commit below does not overwrite them.
                s.expire_all()
            except Exception as exc:  # noqa: BLE001
                report["errors"] += 1
                logger.warning("owner offer outreach failed: %s", type(exc).__name__)
            # Freelancer: live re-check, then the best fits are bid on through the official API.
            # process_queue only looks up the opportunities of queued lead cards, so load just those
            # (same source filter) instead of every Freelancer row ever hunted.
            queued_ids = []
            for c in await leads.all_cards(s, 300):
                ev = c.evidence or {}
                if ev.get("outreach") in freelancer_bid.QUEUE_STATES and ev.get("opp"):
                    try:
                        queued_ids.append(UUID(str(ev["opp"])))
                    except ValueError:
                        continue
            opps = {}
            if queued_ids:
                opps = {str(o.id): o for o in (await s.execute(select(MarketOpportunity).where(
                    MarketOpportunity.source == "hunter:freelancer",
                    MarketOpportunity.id.in_(queued_ids)))).scalars().all()}
            try:
                b = await freelancer_bid.process_queue(s, opps, client=bid_client, provider=provider)
                report.update(bids=b["placed"], bids_queued=b["queued"], bids_skipped=b["skipped"],
                              bid_error=b["error"], bids_need_token=b["waiting_for_token"],
                              bid_reasons=b.get("reasons") or {})
            except Exception as exc:  # noqa: BLE001 - a Freelancer outage must not stop the cycle
                report["errors"] += 1
                logger.warning("freelancer bidding failed: %s", type(exc).__name__)
            await s.commit()
            try:
                from src.services import social_agent

                posted = await social_agent.cross_post(s)
                report["social"] = len(posted["posted"])
                if posted.get("errors"):
                    report["errors"] += 1
            except Exception as exc:  # noqa: BLE001 - a social outage must not stop the cycle
                report["errors"] += 1
                logger.warning("social cross-post failed: %s", type(exc).__name__)
            await s.commit()
            try:  # B2B sequence (owner approved 6 Dec 2026): due follow-ups; stops on reply/unsubscribe
                from src.services.narjis_os import funnel

                from src.services.narjis_os import competitors
                from src.services.narjis_os import fast_cash

                async with session_factory() as ms:
                    await competitors.ensure_memory(ms)
                    await fast_cash.ensure_priorities(ms)
                    await ms.commit()
                await funnel.import_batches(session_factory)
                fu = await funnel.run_followups(session_factory, sender=sender)
                report["followups"] = fu.get("sent", 0)
            except Exception as exc:  # noqa: BLE001 - the follow-up step must never stop the cycle
                report["errors"] += 1
                logger.warning("b2b follow-ups failed: %s", type(exc).__name__)
            try:  # Offer follow-up lines (owner, 30 Dec 2026): enroll every offer recipient, read replies, send due follow-ups
                from src.services import offer_followup

                report["offer_followups"] = await offer_followup.run(session_factory, sender=sender)
            except Exception as exc:  # noqa: BLE001 - follow-ups must never stop the cycle
                report["errors"] += 1
                logger.warning("offer follow-ups failed: %s", type(exc).__name__)
            report["sent_today"] = await leads.sent_today(s)
            from src.services.narjis_os import skills

            report["skills"] = await skills.on_cycle(s)
            await audit.log(s, "ceo", f"دورة الفريق: {report['new']} فرصة جديدة، {report['runs']} مهمة، {report['sent']} رسالة أُرسلت، {report['bids']} عرض Freelancer",
                            reason=(f"{report['held']} جاهزة تنتظر الإرسال" if report["held"] else "لا شي معلّق"),
                            evidence={k: report[k] for k in ("hunted", "new", "qualified", "runs", "ready", "sent", "held", "errors", "bids", "forms")})
            await _record_cycle(s, report)
            await s.commit()
        log_cycle(report)
        return report


def next_run(now: Optional[datetime] = None) -> str:
    """Next :07 / :27 / :47 slot in Asia/Riyadh (ISO, with offset)."""
    now = (now or datetime.now(UTC)).astimezone(leads.RIYADH)
    base = now.replace(second=0, microsecond=0)
    for add in range(0, 61):
        cand = base + timedelta(minutes=add)
        if cand > now and cand.minute in (7, 27, 47):
            return cand.isoformat()
    return base.isoformat()


def _mask(email: str) -> str:
    local, _, domain = (email or "").partition("@")
    return (local[:2] + "***@" + domain) if domain else ""


async def today(session, now: Optional[datetime] = None) -> dict:
    """What the team did on its own today (Riyadh day). Numbers come only from stored rows."""
    from src.models import Decision
    from src.models.orchestration import MarketOpportunity
    from src.services import crm_autopilot
    from src.services.narjis_os import bot_factory
    from src.services.revenue_radar import revenue_progress

    start = leads.riyadh_day_start(now)
    cards = await leads.all_cards(session, 500)
    opp_ids = [UUID(c.evidence["opp"]) for c in cards if (c.evidence or {}).get("opp")]
    opps = {}
    if opp_ids:
        opps = {o.id: o for o in (await session.execute(
            select(MarketOpportunity).where(MarketOpportunity.id.in_(opp_ids)))).scalars().all()}

    def item(c) -> dict:
        ev = c.evidence or {}
        o = opps.get(UUID(ev["opp"])) if ev.get("opp") else None
        saved_demo = ev.get("demo")
        slug = saved_demo.get("slug") if isinstance(saved_demo, dict) else None
        demo_path = f"/demo/bot/{slug}" if isinstance(slug, str) and bot_factory.valid_slug(slug) else None
        return {"demo_path": demo_path, "opp": ev.get("opp"), "title": (o.title if o else "—"), "url": (o.url if o else None),
                "score": ev.get("score"), "budget": ev.get("budget"), "has_site": bool(ev.get("site")), "has_email": bool(ev.get("email")),
                "state": ev.get("state"), "result": ev.get("result"), "outreach": ev.get("outreach"),
                "hold": ev.get("hold"), "run_id": ev.get("run_id")}

    def created_today(c) -> bool:
        return leads.is_today(c.created_at, now)

    new_leads = [item(c) for c in cards if created_today(c)]
    ready = []
    queue = []
    for c in cards:
        ev = c.evidence or {}
        msg = ev.get("message") or {}
        if ev.get("outreach") == "ready":
            ready.append({**item(c), "email": ev.get("email"), "subject": msg.get("subject"), "body": msg.get("body"),
                          "quality": ev.get("message_quality"), "channel": ev.get("channel") or "email",
                          "contact_source": ev.get("contact_source"), "contact_url": ev.get("contact_url")})
        elif ev.get("outreach") in freelancer_bid.QUEUE_STATES:
            queue.append({**item(c), "subject": msg.get("subject"), "body": msg.get("body"), "quality": ev.get("message_quality"),
                          "bid": ev.get("bid"), "bid_error": ev.get("bid_error")})

    def _to(ev: dict) -> str:
        if ev.get("outreach") == "form_sent":
            return "نموذج التواصل: " + leads._host_of((ev.get("form") or {}).get("action") or ev.get("site") or "")
        return _mask(ev.get("email", ""))

    sent = [{**item(c), "to": _to(c.evidence or {}), "sent_at": (c.evidence or {}).get("sent_at")}
            for c in cards if (c.evidence or {}).get("outreach") in ("sent", "form_sent", "sent_manual")
            and leads.is_today((c.evidence or {}).get("sent_at"), now)]
    bids = [{**item(c), "bid": (c.evidence or {}).get("bid"), "sent_at": (c.evidence or {}).get("sent_at"),
             "body": ((c.evidence or {}).get("message") or {}).get("body")}
            for c in cards if (c.evidence or {}).get("outreach") == "bid_placed"]
    bids.sort(key=lambda b: b.get("sent_at") or "", reverse=True)
    bid_skipped = [{**item(c), "reason": (c.evidence or {}).get("hold")} for c in cards
                   if (c.evidence or {}).get("outreach") == "skipped" and str((c.evidence or {}).get("hold") or "").startswith("bid_fit")][:12]
    runs = [r for r in await orchestrator.runs(session, limit=60) if leads.is_today(r.get("created_at"), now)]
    demos = [d for d in await bot_factory.list_demos(session, limit=60) if leads.is_today(d.get("created_at"), now)]
    # Three scheduled cycles per hour, plus manual runs. Count the whole Riyadh day.
    cycles = (await session.execute(select(Decision).where(
        Decision.actor == CYCLE_ACTOR, Decision.created_at >= start,
        Decision.created_at <= (now or datetime.now(UTC))
    ).order_by(Decision.created_at.desc()))).scalars().all()
    last = await last_cycle(session)
    hunt_today = _hunt_today(cycles)
    from src.services.narjis_os import command, marketplace_services

    await marketplace_services.close_answered_price_asks(session)
    revenue = await revenue_progress(session, now or datetime.now(UTC))
    return {
        "revenue": revenue, "target_plan": command.target_plan(revenue),
        "cycles_today": len(cycles), "last_cycle": last, "next_run": next_run(now),
        "schedule": {"cron": SCHEDULE_CRON, "timezone": "Asia/Riyadh", "every": "كل 20 دقيقة"},
        "leads": new_leads, "demos": demos,
        "proposals": [r for r in runs if r.get("proposal_path")],
        "sent": sent, "ready_to_send": ready,
        "freelancer": {"placed": bids[:20], "queue": queue, "skipped": bid_skipped,
                       "lines": marketplace_services.status(),
                       "token": bool(freelancer_bid.token()), "max_per_day": freelancer_bid.max_per_day(),
                       "placed_today": len([b for b in bids if leads.is_today(b.get("sent_at"), now)])},
        "counts": {"leads": len(new_leads), "demos": len(demos), "proposals": len([r for r in runs if r.get("proposal_path")]),
                   "sent": len(sent), "crm_sent": await crm_autopilot.sent_today(session, now),
                   "ready_to_send": len(ready), "daily_cap": outreach.daily_cap(),
                   "bids_placed": len([b for b in bids if leads.is_today(b.get("sent_at"), now)]),
                   "bids_waiting": len(queue), "sent_total": await leads.sent_today(session, now)},
        "hunt_today": hunt_today,
        "outreach": {**outreach.status(), **{"sending": await outreach.sending_state(session)}},
    }


def _hunt_today(cycles) -> dict:
    """Today's per-source counts and the bid line, taken from stored cycle reports."""
    latest = (cycles[0].evidence or {}) if cycles else {}
    sources: dict[str, dict] = {}
    placed = 0
    for row in cycles:
        ev = row.evidence or {}
        placed += _n(ev.get("bids"))
        srcs = ev.get("sources") if isinstance(ev.get("sources"), dict) else {}
        for name, stats in srcs.items():
            if not isinstance(stats, dict) or not _SAFE_NAME.fullmatch(str(name)):
                continue
            bucket = sources.setdefault(str(name), {"found": 0, "qualified": 0, "last_found": 0, "last_qualified": 0, "reason": ""})
            bucket["found"] += _n(stats.get("found"))
            bucket["qualified"] += _n(stats.get("qualified"))
    latest_sources = latest.get("sources") if isinstance(latest.get("sources"), dict) else {}
    for name, stats in latest_sources.items():
        if name not in sources or not isinstance(stats, dict):
            continue
        sources[name]["last_found"] = _n(stats.get("found"))
        sources[name]["last_qualified"] = _n(stats.get("qualified"))
        if stats.get("ok") is False:
            err = str(stats.get("error") or "")
            sources[name]["reason"] = err if _SAFE_CLASS.fullmatch(err) else ""
    return {"sources": sources, "bids": {
        "placed": placed,
        "queued": _n(latest.get("bids_queued")),
        "skipped": sum(_n(row.evidence.get("bids_skipped")) for row in cycles if row.evidence),
    }}
