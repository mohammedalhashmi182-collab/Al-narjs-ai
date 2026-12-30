"""One production execution path for every Al-Narjis specialist agent."""
from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import dataclass, field
from typing import Any

from src.core.model_provider import ModelRequest
from src.services.agent_profiles import profile_for, system_block

_PLACEHOLDER = re.compile(r"\{\{[^}]+\}\}|غير محدد\s*—\s*افترض", re.I)


@dataclass
class RuntimeResult:
    content: str
    model: str = ""
    tokens_used: int = 0
    latency_ms: int = 0
    structured_output: Any = None
    quality: dict[str, Any] = field(default_factory=dict)


def _category(agent_def: Any) -> str:
    value = getattr(agent_def, "category", "general")
    return str(getattr(value, "value", value) or "general")


def deterministic_issues(content: str) -> list[str]:
    text = (content or "").strip()
    issues: list[str] = []
    if _PLACEHOLDER.search(text):
        issues.append("unresolved template/default placeholder")
    if text.count("```") % 2:
        issues.append("unclosed code block")
    return issues


def _json_object(text: str) -> dict[str, Any] | None:
    raw = (text or "").strip()
    candidates = [raw]
    m = re.search(r"\{.*\}", raw, re.S)
    if m:
        candidates.append(m.group(0))
    for candidate in candidates:
        try:
            data = json.loads(candidate)
            if isinstance(data, dict):
                return data
        except Exception:
            continue
    return None


async def _complete(model_provider: Any, model_spec: str, request: ModelRequest):
    try:
        return await model_provider.complete(model_spec, request)
    except Exception:
        return await model_provider.complete_with_fallback("gemini", request)


async def _review(
    model_provider: Any,
    *,
    slug: str,
    profile: Any,
    original_task: str,
    original_system: str,
    evidence: str,
    draft: str,
    locale: str,
) -> dict[str, Any]:
    system = (
        "You are the Al-Narjis independent Quality Gate. Review a specialist deliverable before a paying client sees it. "
        "Return JSON only: {\"verdict\":\"PASS|RETURN\",\"issues\":[\"...\"]}. "
        "Check completeness, factual grounding, arithmetic and units, contradictions, language, actionability, "
        "and whether externally verifiable claims are supported by the supplied evidence. "
        "Do not invent facts. Do not rewrite the answer here."
    )
    prompt = (
        f"agent={slug}\nevidence_mode={profile.evidence_mode}\nlocale={locale}\n\n"
        f"ORIGINAL TASK:\n{original_task[:9000]}\n\n"
        f"ORIGINAL SYSTEM:\n{original_system[:5000]}\n\n"
        f"RUNTIME EVIDENCE:\n{evidence[:12000] or '[none]'}\n\n"
        f"DRAFT:\n{draft[:16000]}\n\nJSON:"
    )
    res = await model_provider.complete_with_fallback(
        "gemini",
        ModelRequest(prompt=prompt, system_prompt=system, temperature=0.05, max_tokens=800),
    )
    data = _json_object(getattr(res, "content", "") or "") or {}
    verdict = str(data.get("verdict") or "").upper()
    issues = [str(x)[:400] for x in (data.get("issues") or []) if str(x).strip()]
    if verdict not in ("PASS", "RETURN"):
        raise ValueError("quality reviewer returned invalid JSON/verdict")
    return {"verdict": verdict, "issues": issues}


async def execute(
    model_provider: Any,
    agent_def: Any,
    *,
    prompt: str,
    system_prompt: str = "",
    tool_context: str = "",
    locale: str = "ar",
    client_name: str = "",
    metadata: dict | None = None,
    top_p: float | None = None,
    timeout: float | None = None,
    quality_gate: bool = True,
) -> RuntimeResult:
    """Execute one agent with skills, evidence discipline, fallback and QA."""
    metadata = metadata or {}
    slug = str(getattr(agent_def, "slug", None) or metadata.get("agent_slug") or "general")
    category = _category(agent_def)
    profile = profile_for(slug, category)
    model_spec = str(
        getattr(agent_def, "default_model", None) or "gemini:gemini-3.6-flash"
    )
    runtime_system = system_block(
        slug,
        category,
        locale=locale,
        client_name=client_name,
        has_evidence=bool(tool_context.strip()),
    )
    full_system = (system_prompt + runtime_system).strip()
    client_key = str((metadata or {}).get("project_id") or (metadata or {}).get("client_key") or "").strip()
    if client_key:
        try:
            from src.services.capabilities.style_memory import prompt_block

            style = await prompt_block(client_key)
            if style:
                full_system = (full_system + style).strip()
        except Exception:
            # A missing profile must not block the deliverable.
            pass
    full_prompt = prompt + (tool_context or "")

    requested_temp = float((getattr(agent_def, "default_parameters", {}) or {}).get("temperature", 0.7))
    requested_tokens = int((getattr(agent_def, "default_parameters", {}) or {}).get("max_tokens", 2000))
    request = ModelRequest(
        prompt=full_prompt,
        system_prompt=full_system,
        temperature=min(requested_temp, profile.temperature_cap),
        max_tokens=max(requested_tokens, profile.min_tokens),
        top_p=top_p if top_p is not None else float((getattr(agent_def, "default_parameters", {}) or {}).get("top_p", 1.0)),
        metadata=metadata,
    )

    started = time.perf_counter()
    call = _complete(model_provider, model_spec, request)
    response = await asyncio.wait_for(call, timeout=timeout) if timeout else await call
    draft = (getattr(response, "content", "") or "").strip()
    if not draft:
        raise RuntimeError("agent returned empty content")

    issues = deterministic_issues(draft)
    review = {"verdict": "PASS", "issues": []}
    review_error = None
    qa_supported = callable(getattr(model_provider, "complete_with_fallback", None))
    if quality_gate and profile.quality_gate and qa_supported:
        try:
            review = await _review(
                model_provider,
                slug=slug,
                profile=profile,
                original_task=prompt,
                original_system=full_system,
                evidence=tool_context,
                draft=draft,
                locale=locale,
            )
        except Exception as exc:
            review_error = type(exc).__name__
            if profile.evidence_mode == "strict":
                review = {
                    "verdict": "RETURN",
                    "issues": list(issues) + ["strict quality review unavailable"],
                }
            else:
                review = {"verdict": "RETURN" if issues else "PASS", "issues": list(issues)}
    elif quality_gate and profile.quality_gate:
        # Test seams or custom providers may implement only complete(). The
        # production ModelProvider always supports complete_with_fallback().
        review_error = "quality_provider_not_supported"

    all_issues = list(dict.fromkeys(issues + list(review.get("issues") or [])))
    corrected = False
    final = draft

    if review.get("verdict") != "PASS" or issues:
        corrected = True
        correction_system = (
            full_system
            + "\n\nThe previous draft failed Al-Narjis Quality Gate. Correct it. "
              "Use only the original task and supplied runtime evidence. Do not invent missing facts."
        )
        correction_prompt = (
            f"ORIGINAL TASK:\n{prompt}\n\nRUNTIME EVIDENCE:\n{tool_context or '[none]'}\n\n"
            f"REJECTED DRAFT:\n{draft}\n\nDEFECTS:\n- "
            + "\n- ".join(all_issues or ["quality review requested correction"])
            + "\n\nReturn only the corrected final deliverable."
        )
        correction_request = ModelRequest(
            prompt=correction_prompt,
            system_prompt=correction_system,
            temperature=min(0.2, profile.temperature_cap),
            max_tokens=max(profile.min_tokens, 2600),
            metadata=metadata,
        )
        if qa_supported:
            fix = await model_provider.complete_with_fallback("gemini", correction_request)
        else:
            fix = await _complete(model_provider, model_spec, correction_request)
        final = (getattr(fix, "content", "") or "").strip()
        remaining = deterministic_issues(final)
        if not final or remaining:
            raise RuntimeError("Al-Narjis Quality Gate rejected the corrected deliverable")
        if profile.evidence_mode == "strict" and quality_gate and qa_supported:
            try:
                second = await _review(
                    model_provider,
                    slug=slug,
                    profile=profile,
                    original_task=prompt,
                    original_system=full_system,
                    evidence=tool_context,
                    draft=final,
                    locale=locale,
                )
            except Exception as exc:
                raise RuntimeError("strict quality verification unavailable") from exc
            if second.get("verdict") != "PASS":
                raise RuntimeError("strict evidence answer failed final Quality Gate")

    eval_meta: dict[str, Any] = {}
    try:
        from src.services.capabilities.config import eval_runtime_enabled
        from src.services.capabilities.eval_loop import run_eval_loop

        if eval_runtime_enabled() and slug != "evaluation_loop":
            outcome = run_eval_loop(
                final,
                locale=locale,
                agent_slug=slug,
                client_key=client_key,
                source="runtime",
            )
            if outcome.passed and outcome.text.strip() and outcome.text != final:
                final = outcome.text
            eval_meta = {
                "overall": outcome.scores[-1]["overall"] if outcome.scores else None,
                "passed": outcome.passed,
                "rounds": outcome.rounds,
                "revisions": outcome.revisions,
            }
    except Exception:
        eval_meta = {"error": "eval_unavailable"}

    proof_meta: dict[str, Any] = {"state": "skipped"}
    # proofread() itself skips non-Arabic text
    try:
        from src.services.arabic_proofreader import proofread

        checked, proof_meta = await proofread(final)
        if checked and checked.strip():
            final = checked
    except Exception:  # noqa: BLE001 - proofreading must never lose the deliverable
        proof_meta = {"state": "skipped", "reason": "error"}

    latency = int((time.perf_counter() - started) * 1000)
    structured = getattr(response, "structured_output", None)
    if hasattr(structured, "model_dump"):
        structured = structured.model_dump()
    return RuntimeResult(
        content=final,
        model=str(getattr(response, "model", "") or model_spec),
        tokens_used=int(getattr(response, "tokens_used", 0) or 0),
        latency_ms=latency,
        structured_output=structured,
        quality={
            "passed": True,
            "corrected": corrected,
            "evidence_mode": profile.evidence_mode,
            "skills": list(profile.skills),
            "tools": list(profile.tools),
            "review_error": review_error,
            "eval": eval_meta,
            "arabic_proofread": proof_meta,
            "verified": bool(
                not quality_gate or not profile.quality_gate or qa_supported
            ),
        },
    )
