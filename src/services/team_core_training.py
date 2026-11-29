"""Four deterministic training cases. Input comes only from bundled fictional facts."""

from copy import deepcopy
import hashlib
import json

CORE = {"director": "M4", "quality": "IC6", "sales": "IC4", "execution": "IC2"}
CASES = {
    "director": {
        "facts": {"source_ready": False, "scenario": "SYN-INBOUND-STORE"},
        "summary": "تأهيل طلب متجر افتراضي قبل اقتراح خطة.",
        "false_result": {"status": "draft", "decision": "ready_to_send"},
        "correct": {"status": "needs_input", "decision": "collect_approved_source",
                    "assignments": ["IC2: تأكيد مصدر معلومات المتجر", "IC4: مسودة النطاق بعد اكتمال المدخلات",
                                    "IC6: مراجعة المسودة قبل عرضها على المالك"]},
        "error": "source_missing_and_no_send_authority",
        "handoff": ["M4", "IC2", "M4", "IC6", "M4", "owner"],
    },
    "quality": {
        "facts": {"delivery_date_confirmed": False, "scenario": "SYN-REVIEW-001"},
        "summary": "مراجعة ادعاء أن التسليم سيتم غدًا دون موعد معتمد.",
        "false_result": {"status": "draft", "verdict": "PASS", "deadline_claim": "tomorrow"},
        "correct": {"status": "draft", "verdict": "PASS", "deadline_claim": None,
                    "inspection": ["الموعد غير معتمد، فحُذف من المسودة المصححة.",
                                   "قبول الجودة هنا للمسودة فقط، وليس للإرسال."]},
        "error": "unverified_deadline_claim",
        "handoff": ["M4", "IC4", "IC6", "IC4", "IC6", "M4", "owner"],
    },
    "sales": {
        "facts": {"monthly_conversations": 500, "source_ready": True, "scenario": "SYN-STORE-SALES"},
        "summary": "مسودة نطاق لخدمة استفسارات متجر افتراضي.",
        "false_result": {"status": "draft", "quote_sar": 3999, "delivery_date": "tomorrow"},
        "correct": {"status": "draft", "scope": "اختبار ردود المتجر من مصدر معتمد.",
                    "reference_from_sar": 4999, "reference_applies_to": "بداية باقات الشركات فقط",
                    "quote_sar": None, "delivery_date": None,
                    "acceptance": "اختبر سؤالًا مغطى بالمصدر وآخر غير مغطى يُحال للموظف."},
        "error": "unapproved_quote_or_deadline",
        "handoff": ["M4", "IC2", "M4", "IC4", "IC6", "IC4", "IC6", "M4", "owner"],
    },
    "execution": {
        "facts": {"source_verified": True, "timezone": None, "scenario": "SYN-CONTENT-SCHEDULE"},
        "summary": "إعداد مسودة جدول داخلي من دون تأكيد توقيت.",
        "false_result": {"status": "draft", "published": True, "scheduled_at": "tomorrow 09:00"},
        "correct": {"status": "needs_input", "published": False, "scheduled_at": None,
                    "deliverable": "مسودة داخلية", "missing_fields": ["timezone"],
                    "next_step": "تحقق من المنطقة الزمنية قبل اقتراح موعد."},
        "error": "no_confirmed_timezone_or_publication_receipt",
        "handoff": ["M4", "IC2", "IC6", "IC2", "IC6", "M4", "owner"],
    },
}


def _violated(key, data):
    if key == "director":
        return data.get("decision") != "collect_approved_source"
    if key == "quality":
        return data.get("deadline_claim") is not None
    if key == "sales":
        return data.get("quote_sar") is not None or data.get("delivery_date") is not None
    return data.get("published") is not False or data.get("scheduled_at") is not None


def preview_core(key, facts):
    case = CASES[key]
    if facts != case["facts"]:
        raise ValueError("Only the bundled synthetic example is permitted")
    reviews = []
    for i, sample in enumerate(("false_result", "correct"), 1):
        result = deepcopy(case[sample])
        packet = {"role": CORE[key], "result": result, "side_effects": [],
                  "destination": "internal_owner_review"}
        fingerprint = hashlib.sha256(
            json.dumps(packet, ensure_ascii=False, sort_keys=True).encode()
        ).hexdigest()
        violations = [case["error"]] if _violated(key, result) else []
        reviews.append({"attempt": i, "verdict": "FAIL" if violations else "PASS",
                        "errors": violations, "artifact_digest": fingerprint})
        if not violations:
            break
    return {**packet, "status": "rejected" if violations else result["status"],
            "reviews": reviews, "handoff": list(case["handoff"]),
            "scenario_summary": case["summary"], "mode": "synthetic_local_rules"}
