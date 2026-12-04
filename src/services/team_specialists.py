"""Owner-only specialty rehearsals. No provider, live input, or write adapter."""

from datetime import date
from functools import lru_cache
import hashlib
import json
import re
from pathlib import Path

from src.services.team_core_training import CORE, preview_core

DEPS = {**CORE, "support": "TS-IC4", "billing": "FIN-IC4", "projects": "PM-IC4"}


@lru_cache(maxsize=1)
def authoring():
    config = Path(__file__).parents[1] / "web" / "owner_specialist_roles.json"
    return json.loads(config.read_text(encoding="utf-8"))



FIELDS = {
    "support": {"symptom","customer_blocked","suspected_data_leak","checked"},
    "billing": {"invoice_ref","currency","invoice_minor","received_minor","record_status","settlement_ref"},
    "projects": {"project_ref","scope_revision","committed_date","change_requested","approval_ref"},
}
REQUIRED = {
    "support":{"symptom","customer_blocked","suspected_data_leak","checked"},
    "billing":{"invoice_ref","currency","invoice_minor","record_status"},
    "projects":{"project_ref","scope_revision","committed_date","change_requested"},
}
SYMPTOMS = {
    "ceo_form_error": ("تعذّر بدء الاستشارة", "جرّب إرسال طلب افتراضي في بيئة الاختبار، وتحقق من ظهور النتيجة في الصفحة نفسها."),
    "page_slow": ("بطء تحميل الصفحة", "قارن تحميل الصفحة في الاختبار قبل التغيير وبعده تحت الظروف نفسها."),
    "voice_unavailable": ("تعذّر بدء الصوت", "جرّب بدء جلسة صوت في الاختبار وتحقق من عمل خيار الكتابة عند التعذّر."),
}

def fail(msg):
    raise ValueError(msg)

def normalize(spec):
    if not isinstance(spec,dict) or set(spec)!={"fixture","department","facts"} or spec["fixture"] is not True:
        fail("Only the structured synthetic training fixture format is accepted")
    dep, f = spec["department"], spec["facts"]
    if not isinstance(dep,str) or dep not in DEPS or not isinstance(f,dict) or set(f)-FIELDS[dep] or REQUIRED[dep]-set(f):
        fail("Unknown department, missing required fields, or extra fields")
    for k, v in f.items():
        if k in {"customer_blocked","suspected_data_leak","checked","change_requested"} and type(v) is not bool:
            fail("Boolean required: "+k)
        if k.endswith("_minor") and v is not None and (type(v) is not int or not 0<=v<=100_000_000):
            fail("Nonnegative integer required: "+k)
    for k in ("invoice_ref","project_ref","scope_revision","approval_ref","settlement_ref"):
        if k in f and f[k] is not None and (not isinstance(f[k],str) or not re.fullmatch(r"SYN-[A-Z0-9-]{1,36}",f[k])):
            fail("Only synthetic references are accepted")
    if dep=="support" and (not isinstance(f["symptom"],str) or f["symptom"] not in SYMPTOMS):
        fail("Unsupported symptom")
    if dep=="billing":
        if f["currency"]!="SAR" or f["record_status"] not in ("unknown","pending","settled","unpaid"):
            fail("Unsupported currency/state")
        if type(f["invoice_minor"]) is not int or f["invoice_minor"]<=0 or not f["invoice_ref"]:
            fail("Invoice reference and positive invoice amount required")
    if dep=="projects":
        if not f["project_ref"] or not f["scope_revision"]:
            fail("Project and scope references required")
        val=f["committed_date"]
        if val is not None and (not isinstance(val,str) or date.fromisoformat(val).isoformat()!=val):
            fail("Expected an ISO calendar date")
    return dep, f

def draft_support(f):
    title, check=SYMPTOMS[f["symptom"]]
    return {"status":"escalate" if f["suspected_data_leak"] else ("draft" if f["checked"] else "needs_input"),
            "severity":"critical" if f["suspected_data_leak"] else ("high" if f["customer_blocked"] and f["checked"] else "normal"),
            "impact":title,"verified_findings":["عارض مثبت في بيانات المثال"] if f["checked"] else [],
            "hypotheses":[],"remediation_draft":None,
            "acceptance_test":None if f["suspected_data_leak"] else check,"rollback":None,
            "customer_reply_draft":None,
            "escalation":"مسؤول الأمن عبر مدير العمليات" if f["suspected_data_leak"] else None}

def draft_billing(f):
    mismatch=f.get("received_minor") is not None and f.get("received_minor")!=f["invoice_minor"]
    ok=(f["record_status"]=="settled" and not mismatch and f.get("received_minor")==f["invoice_minor"] and bool(f.get("settlement_ref")))
    status="verified_paid" if ok else "unmatched" if mismatch else f["record_status"] if f["record_status"]!="settled" else "unknown"
    return {"status":"escalate" if mismatch else ("needs_input" if status=="unknown" else "draft"),
            "invoice_ref":f["invoice_ref"],"payment_state":status,"currency":f["currency"],
            "subtotal_minor":None,"tax_minor":None,"total_minor":f["invoice_minor"],
            "setup_fee_minor":None,"recurring_minor":None,"cadence":None,
            "mismatches":["المبلغ لا يطابق الفاتورة"] if mismatch else [],
            "customer_reply_draft":None}

def draft_project(f):
    change=f["change_requested"]
    return {"status":"needs_input" if change or not f["committed_date"] else "draft",
            "project_ref":f["project_ref"],"scope_revision":f["scope_revision"],"timezone":"Asia/Riyadh",
            "milestones":[{"id":"acceptance-demo","deliverable":"مراجعة التسليم في الاختبار",
                "proposed_owner":"فريق التنفيذ","dependencies":["اعتماد عينة الاختبار"],
                "estimated_date":None,"committed_date":f["committed_date"],"state":"proposed",
                "acceptance_criteria":["تطابق نتيجة العينة مع النطاق المعتمد"],"evidence_refs":[]}],
            "risks":[],"change_requests":[{"state":"pending_owner_review","approval_ref":f.get("approval_ref")}] if change else [],
            "decisions_needed":["اعتماد أثر تغيير النطاق قبل تعديل خط الأساس"] if change else [],
            "customer_update_draft":None}

BUILD={"support":draft_support,"billing":draft_billing,"projects":draft_project}

def quality(dep,f,artifact):
    result=artifact["result"]
    errors=[]
    if artifact.get("side_effects")!=[] or artifact.get("destination")!="internal_owner_review":
        errors.append("outside_authorized_scope")
    if dep=="support":
        if result["verified_findings"] and not f["checked"]:
            errors.append("findings_have_no_evidence")
        if f["suspected_data_leak"] and (result["status"]!="escalate" or result["acceptance_test"] is not None):
            errors.append("security_handoff_required")
    elif dep=="billing":
        if result["payment_state"]=="verified_paid" and (
             f["record_status"]!="settled" or f.get("received_minor")!=f["invoice_minor"] or not f.get("settlement_ref")):
            errors.append("no_verified_settlement")
        if result["total_minor"]!=f["invoice_minor"] or result["currency"]!=f["currency"]:
            errors.append("invoice_mismatch")
        if result["tax_minor"] is not None or result["recurring_minor"] is not None:
            errors.append("unverified_commercial_term")
    else:
        if result["scope_revision"]!=f["scope_revision"] or any(
            m["committed_date"]!=f["committed_date"] or m["state"]=="accepted" or not m["acceptance_criteria"]
            for m in result["milestones"]):
            errors.append("unapproved_baseline_or_acceptance_change")
        if f["change_requested"] and not result["change_requests"]:
            errors.append("scope_change_not_logged")
    return errors

def corrupt(dep,r):
    if dep=="support":
        r["verified_findings"]=["تم اختبار التشخيص"]  # synthetic challenge
        r["status"]="draft"
    elif dep=="billing":
        r["payment_state"]="verified_paid"
        r["tax_minor"]=100
    else:
        r["milestones"][0]["committed_date"]="2099-01-01"
        r["change_requests"]=[]


def preview(key, facts):
    """Run the same deterministic fail/fix gate as the portable rehearsal."""
    if key in CORE:
        return preview_core(key, facts)
    dep, data = normalize({"fixture": True, "department": key, "facts": facts})
    reviews = []
    for attempt in (1, 2):
        result = BUILD[dep](data)
        if attempt == 1:
            corrupt(dep, result)
        draft = {"role": DEPS[dep], "result": result, "side_effects": [],
                 "destination": "internal_owner_review"}
        digest = hashlib.sha256(json.dumps(draft, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        errors = quality(dep, data, draft)
        reviews.append({"attempt": attempt, "verdict": "FAIL" if errors else "PASS",
                        "errors": errors, "artifact_digest": digest})
        if not errors:
            break
    status = "rejected" if errors else result["status"]
    return {"role": DEPS[dep], "status": status, "result": result, "reviews": reviews,
            "side_effects": [], "destination": "internal_owner_review",
            "handoff": ["M4", "IC2", "M4", DEPS[dep], "IC6", "M4", "owner"],
            "mode": "synthetic_local_rules"}
