"""Owner command center: run the seven-member team on one command, chained.

Flow (every step is a real model call; nothing is invented when no model is
configured):

1. The director (M4) splits the owner's command into one task per selected
   member.
2. Members run in a fixed hand-off order. Each one receives the command, its
   own task, an optional client brief, and the outputs of the members before
   it, so the work builds on itself.
3. The quality engineer (IC6) reviews everything and gives a verdict.
4. The director writes the final summary and next steps for the owner.

Outputs are drafts for the owner. This module never sends a message, writes
to a client system, charges money or touches pricing. Runs are stored as a
``WorkflowExecution`` (workflow_id ``team-command``) with one
``StepExecution`` per member, so the owner can reopen them later.
"""
from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Optional

from src.core.model_provider import ModelRequest
from src.services import ceo_advisor, saas_offer
from src.services.owner_team_center import role_brief
from src.services.team_specialists import DEPS, authoring

WORKFLOW_ID = "team-command"
# Hand-off order between the director's plan and the quality review.
CHAIN = ["sales", "projects", "execution", "support", "billing"]
MEMBER_TOKENS = 700
PLAN_TOKENS = 500
FINAL_TOKENS = 800
STEP_TIMEOUT_SECONDS = 45
MAX_COMMAND = 2000
MIN_COMMAND = 8
PROMPT_LIMIT = 1800

GUARD_AR = (
    "قواعد ثابتة: أنت عضو في فريق المالك الداخلي بقيادة عبد الكريم. سلّم مخرجًا مكتملًا يمر على الجودة ثم على قنوات المنظومة. "
    "لا ترسل رسائل، ولا تعد بأسعار أو خصومات أو مواعيد، ولا تخترع أرقامًا أو نتائج أو عملاء. "
    "دوّن المعلومة الناقصة وسلّم سؤال التحقق للعضو المختص. ارفع للمالك الالتزام المالي فقط."
)
GUARD_EN = (
    "Fixed rules: you are on the owner's internal team led by Abdulkarim. Deliver finished work; it goes through quality and then the system's channels. "
    "Do not send messages, promise prices, discounts or dates, or invent numbers, results or clients. "
    "Route missing evidence to the responsible member. Escalate financial decisions to the owner."
)


class CommandError(ValueError):
    pass


def roles() -> dict:
    return authoring()


def ordered_members(selected: Optional[list[str]]) -> list[str]:
    """Director first, quality last, the rest in hand-off order."""
    picked = set(selected or CHAIN) & set(CHAIN)
    return [r for r in CHAIN if r in picked]


def validate(command: str) -> str:
    text = re.sub(r"\s+", " ", (command or "")).strip()
    if len(text) < MIN_COMMAND:
        raise CommandError("command too short")
    return text[:MAX_COMMAND]


def _name(key: str, lang: str) -> str:
    r = roles()[key]
    return r["en"] if lang == "en" else r["ar"]


def _system(key: str, lang: str) -> str:
    r = roles()[key]
    guard = GUARD_EN if lang == "en" else GUARD_AR
    lang_line = "Answer in English." if lang == "en" else "اكتب بالعربية الفصحى المهنية."
    return f"{r['prompt'][:PROMPT_LIMIT]}\n\n{role_brief(r)}\n\n{guard}\n{lang_line}"


def model_ready(provider: Any) -> bool:
    return provider is not None and ceo_advisor._has_cloud_model(provider)


async def _ask(provider: Any, system: str, prompt: str, max_tokens: int) -> str:
    response = await asyncio.wait_for(
        provider.complete_with_fallback(
            "gemini", ModelRequest(prompt=prompt, system_prompt=system, max_tokens=max_tokens)
        ),
        timeout=STEP_TIMEOUT_SECONDS,
    )
    return saas_offer.clean_multiline(getattr(response, "content", ""))


def parse_plan(text: str, members: list[str]) -> dict[str, str]:
    """Read {"role": "task"} from the director's answer; tolerate prose around it."""
    plan: dict[str, str] = {}
    match = re.search(r"\{.*\}", text or "", re.S)
    if match:
        try:
            data = json.loads(match.group(0))
            if isinstance(data, dict):
                for k, v in data.items():
                    if k in members and isinstance(v, str) and v.strip():
                        plan[k] = v.strip()[:400]
        except (ValueError, TypeError):
            pass
    return plan


def _plan_prompt(command: str, members: list[str], client: str, lang: str) -> str:
    listing = "\n".join(f"- {m}: {_name(m, lang)}" for m in members)
    client_section = (("Client brief" if lang == "en" else "ملف العميل") + ":\n" + client + "\n\n") if client else ""
    if lang == "en":
        return (
            f"Owner command:\n{command}\n\n{client_section}"
            f"Team members available:\n{listing}\n\n"
            "Give each member one concrete task that serves the command, in hand-off order. "
            'Reply with JSON only, e.g. {"sales": "...", "execution": "..."}.'
        )
    return (
        f"أمر المالك:\n{command}\n\n{client_section}"
        f"أعضاء الفريق المتاحون:\n{listing}\n\n"
        "أعطِ كل عضو مهمة واحدة محددة تخدم الأمر، بترتيب التسليم. "
        'أجب بـ JSON فقط، مثل {"sales": "...", "execution": "..."}.'
    )


def _member_prompt(command: str, task: str, client: str, handoff: list[tuple[str, str]], lang: str) -> str:
    prev = "\n\n".join(f"{n}:\n{t}" for n, t in handoff)
    client_section = (("Client brief" if lang == "en" else "ملف العميل") + ":\n" + client + "\n\n") if client else ""
    handoff_section = (("Work handed to you by the team" if lang == "en" else "ما سلّمه لك الفريق") + ":\n" + prev + "\n\n") if prev else ""
    if lang == "en":
        return (
            f"Owner command:\n{command}\n\nYour task:\n{task}\n\n"
            f"{client_section}"
            f"{handoff_section}"
            "Build on the team's work; do not repeat it. Deliver your part in at most 6 short bullet points, "
            "then one line starting with 'Hand-off:' naming the next role, the buyer requirement, its source, and a test for the proposed deliverable."
        )
    return (
        f"أمر المالك:\n{command}\n\nمهمتك:\n{task}\n\n"
        f"{client_section}"
        f"{handoff_section}"
        "ابنِ على عمل الفريق ولا تكرره. سلّم جزءك في 6 نقاط قصيرة كحد أقصى، "
        "ثم سطر يبدأ بـ «تسليم:» يسمّي العضو التالي واحتياج العميل ومصدره واختبار قبول المخرج."
    )


def _review_prompt(command: str, work: list[tuple[str, str]], lang: str) -> str:
    body = "\n\n".join(f"{n}:\n{t}" for n, t in work)
    if lang == "en":
        return (
            f"Owner command:\n{command}\n\nTeam work:\n{body}\n\n"
            "Review it. First line: 'Verdict: approved' or 'Verdict: needs changes'. "
            "Then at most 5 bullet points: unsupported claims, promises the owner must not make, gaps."
        )
    return (
        f"أمر المالك:\n{command}\n\nعمل الفريق:\n{body}\n\n"
        "راجعه. السطر الأول: «الحكم: معتمد» أو «الحكم: يحتاج تعديل». "
        "ثم 5 نقاط كحد أقصى: الادعاءات غير المسندة، الوعود التي لا يجوز للمالك تقديمها، والنواقص."
    )


def _final_prompt(command: str, work: list[tuple[str, str]], review: str, lang: str) -> str:
    body = "\n\n".join(f"{n}:\n{t}" for n, t in work)
    if lang == "en":
        return (
            f"Owner command:\n{command}\n\nTeam work:\n{body}\n\nQuality review:\n{review}\n\n"
            "Write the owner a final brief: what the team produced, what still needs the owner's decision, "
            "and the next 3 steps. Apply the quality notes."
        )
    return (
        f"أمر المالك:\n{command}\n\nعمل الفريق:\n{body}\n\nمراجعة الجودة:\n{review}\n\n"
        "اكتب للمالك ملخصًا نهائيًا: ما أنجزه الفريق، وما يحتاج قراره، والخطوات الثلاث التالية. طبّق ملاحظات الجودة."
    )


def verdict_of(review: str) -> str:
    lines = (review or "").strip().splitlines()
    if not lines:
        return "unknown"
    first = lines[0].replace("**", "").strip(" #\t«»").casefold()
    match = re.fullmatch(r"(?:الحكم|verdict)\s*[:：]\s*(.*?)\s*[.!。]?", first)
    if not match:
        return "unknown"
    return {
        "معتمد": "approved", "approved": "approved",
        "يحتاج تعديل": "needs_changes", "needs changes": "needs_changes",
        "غير معتمد": "needs_changes", "not approved": "needs_changes",
    }.get(match.group(1), "unknown")


async def run(
    command: str,
    *,
    provider: Any,
    selected: Optional[list[str]] = None,
    client: str = "",
    lang: str = "ar",
    brief: str = "",
) -> AsyncIterator[dict]:
    """Yield events: plan, member_start, member_done, review, final, error, unavailable.

    ``brief`` is the hidden professional rewrite from prompt_refiner; agents
    read it after the owner's own words, which stay the recorded command.
    """
    try:
        owner_text = validate(command)
    except CommandError:
        yield {"type": "error", "message": "command too short"}
        return
    brief = (brief or "").strip()[:2400]
    text = f"{owner_text}\n\n— صياغة احترافية للطلب / Structured brief —\n{brief}" if brief else owner_text
    if not model_ready(provider):
        yield {"type": "unavailable"}
        return

    members = ordered_members(selected)
    lang = "en" if lang == "en" else "ar"
    client = (client or "").strip()[:1200]

    yield {"type": "member_start", "role": "director", "code": DEPS["director"], "name": _name("director", lang), "task": ""}
    try:
        raw_plan = await _ask(provider, _system("director", lang), _plan_prompt(text, members, client, lang), PLAN_TOKENS)
    except Exception:  # noqa: BLE001 - the run continues with the owner's command as the task
        raw_plan = ""
    plan = parse_plan(raw_plan, members)
    tasks = {m: plan.get(m) or owner_text for m in members}
    yield {"type": "plan", "tasks": [{"role": m, "code": DEPS[m], "name": _name(m, lang), "task": tasks[m]} for m in members]}
    yield {"type": "member_done", "role": "director", "code": DEPS["director"], "name": _name("director", lang),
           "text": "\n".join(f"• {_name(m, lang)}: {tasks[m]}" for m in members)}

    work: list[tuple[str, str]] = []
    for m in members:
        name = _name(m, lang)
        handoff = work[-3:]
        yield {"type": "member_start", "role": m, "code": DEPS[m], "name": name, "task": tasks[m],
               "from": [n for n, _ in handoff]}
        try:
            answer = await _ask(provider, _system(m, lang), _member_prompt(text, tasks[m], client, handoff, lang), MEMBER_TOKENS)
        except Exception:  # noqa: BLE001 - one member failing must not hide the others
            answer = ""
        if answer:
            work.append((name, answer))
        yield {"type": "member_done", "role": m, "code": DEPS[m], "name": name, "text": answer, "failed": not answer}

    if not work:
        yield {"type": "unavailable"}
        return

    yield {"type": "member_start", "role": "quality", "code": DEPS["quality"], "name": _name("quality", lang), "task": ""}
    try:
        review = await _ask(provider, _system("quality", lang), _review_prompt(text, work, lang), MEMBER_TOKENS)
    except Exception:  # noqa: BLE001
        review = ""
    yield {"type": "review", "role": "quality", "code": DEPS["quality"], "name": _name("quality", lang),
           "text": review, "verdict": verdict_of(review)}

    try:
        final = await _ask(provider, _system("director", lang), _final_prompt(text, work, review, lang), FINAL_TOKENS)
    except Exception:  # noqa: BLE001
        final = ""
    yield {"type": "final", "role": "director", "code": DEPS["director"], "name": _name("director", lang), "text": final}


# ---------------------------------------------------------------- storage
async def start_record(session, command: str, members: list[str], lead_id: Optional[str], lang: str):
    from src.models import WorkflowExecution

    ex = WorkflowExecution(
        workflow_id=WORKFLOW_ID, trigger_type="owner_command", status="running",
        trigger_payload={"command": command, "members": members, "lead_id": lead_id, "lang": lang},
        context={}, started_at=datetime.now(timezone.utc),
    )
    session.add(ex)
    await session.commit()
    await session.refresh(ex)
    return ex


async def record_event(session, ex, event: dict) -> None:
    from src.models import StepExecution

    kind = event.get("type")
    now = datetime.now(timezone.utc)
    if kind in ("member_done", "review", "final"):
        session.add(StepExecution(
            workflow_execution_id=ex.id, step_id=f"{kind}:{event.get('role')}",
            input_data={"code": event.get("code"), "name": event.get("name")},
            output_data={"text": event.get("text", ""), "verdict": event.get("verdict")},
            status="failed" if event.get("failed") else "completed", started_at=now, completed_at=now,
        ))
    if kind == "plan":
        ctx = dict(ex.context or {})
        ctx["plan"] = event.get("tasks", [])
        ex.context = ctx
    if kind == "review":
        ctx = dict(ex.context or {})
        ctx["verdict"] = event.get("verdict")
        ctx["explicit_verdict"] = True
        ex.context = ctx
    if kind == "final":
        ctx = dict(ex.context or {})
        ctx["final"] = event.get("text", "")
        ex.context = ctx
        ex.status = "completed" if event.get("text") else "failed"
        ex.completed_at = now
    if kind in ("unavailable", "error"):
        ex.status = "failed"
        ex.error = kind
        ex.completed_at = now
    await session.commit()


def run_summary(ex) -> dict:
    payload = ex.trigger_payload or {}
    ctx = ex.context or {}
    return {
        "id": str(ex.id), "status": ex.status, "command": payload.get("command", ""),
        "members": payload.get("members", []), "lead_id": payload.get("lead_id"),
        "verdict": ctx.get("verdict") if ctx.get("explicit_verdict") else None,
        "created_at": ex.created_at.isoformat() if ex.created_at else None,
    }


def run_detail(ex, steps) -> dict:
    out = run_summary(ex)
    ctx = ex.context or {}
    out["plan"] = ctx.get("plan", [])
    out["final"] = ctx.get("final", "")
    out["steps"] = [
        {"step": s.step_id, "code": (s.input_data or {}).get("code"), "name": (s.input_data or {}).get("name"),
         "text": (s.output_data or {}).get("text", ""), "verdict": (s.output_data or {}).get("verdict"), "status": s.status}
        for s in steps
    ]
    for step in out["steps"]:
        if step["step"] == "review:quality":
            step["verdict"] = verdict_of(step["text"])
            out["verdict"] = step["verdict"]
    return out
