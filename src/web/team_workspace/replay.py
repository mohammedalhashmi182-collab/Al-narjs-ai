"""Offline projection of one synthetic case. Python 3.10+, standard library."""
import copy
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OWNERS = {"marketing": "IC2", "sales": "IC4", "delivery": "PM-IC4"}
NEXT = {"marketing": "sales", "sales": "delivery"}
KEYS = ("tenant_id", "customer_id", "case_id", "environment")


def read_json(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


class Rejected(ValueError):
    pass


def require(condition, reason):
    if not condition:
        raise Rejected(reason)


class SandboxCase:
    def __init__(self, initial):
        require(initial["environment"] == "sandbox", "sandbox_only")
        self.state = copy.deepcopy(initial)
        self.receipts = {}
        self.approved_scopes = {"fixture:owner-scope-v1": {
            "revision": "scope-v1",
            "acceptance": ["يسترجع حالة الطلب من عينة مصرح بها ويحوّل المرجع المفقود إلى الدعم."],
            "case_key": ("tenant-demo", "customer-demo", "case-demo-01", "sandbox")
        }}

    def apply(self, event):
        state = self.state
        key = tuple(event[k] for k in KEYS)
        require(key == tuple(state[k] for k in KEYS), "case_mismatch")
        eid = event["event_id"]
        fingerprint = json.dumps(event, sort_keys=True, ensure_ascii=False)
        if eid in self.receipts:
            original, revision = self.receipts[eid]
            require(original == fingerprint, "event_collision")
            return revision
        require(eid != state["last_event_id"], "reserved_event_id")
        require(event["expected_revision"] == state["revision"], "revision_conflict")
        actor, kind, data = event["actor"], event["type"], event["payload"]
        require(state["automation"] == "active", "held")
        updated = copy.deepcopy(state)
        if kind == "case.held":
            require(actor == "M4" and data.get("hold_ref"), "missing_hold_authority")
            updated.update(automation="held", hold_ref=data["hold_ref"])
        elif kind == "handoff.requested":
            target = NEXT.get(state["stage"])
            require(actor == state["owner"] and state["pending_handoff"] is None, "wrong_sender")
            require(target and (data["to_stage"], data["to_owner"]) == (target, OWNERS[target]), "invalid_route")
            require(data["evidence_refs"] and data["handoff_id"], "missing_evidence")
            if target == "sales":
                require(state["marketing"]["need"] and state["permission"]["service"]["status"] == "granted", "missing_qualification")
            else:
                scope = state["sales"]["scope"]
                require(scope["approval_ref"] and scope["acceptance"] and scope["revision"], "scope_missing")
            updated["pending_handoff"] = {**data, "from_owner": actor, "requested_at": event["occurred_at"]}
        elif kind == "handoff.accepted":
            pending = state["pending_handoff"]
            require(pending and (actor, data["handoff_id"]) == (pending["to_owner"], pending["handoff_id"]), "unmatched_handoff")
            updated.update(owner=actor, stage=pending["to_stage"], pending_handoff=None)
        elif kind == "scope.recorded":
            ref = self.approved_scopes.get(data["approval_ref"])
            require(actor == "M4" and state["stage"] == "sales" and not state["pending_handoff"], "wrong_stage_or_actor")
            require(ref and ref["case_key"] == key and data["revision"] == ref["revision"] and data["acceptance"] == ref["acceptance"], "scope_receipt_mismatch")
            updated["sales"] = {"scope": {k: data[k] for k in ("revision", "acceptance", "approval_ref")},
                                "requirements": data["requirements"], "offer_revision": data["offer_revision"],
                                "commercial_evidence_refs": data["evidence_refs"]}
        elif kind == "delivery.planned":
            require(actor == state["owner"] == "PM-IC4" and state["stage"] == "delivery", "wrong_delivery_owner")
            updated["delivery"].update(project_ref=data["project_ref"], next_task=data["next_task"])
        else:
            raise Rejected("unknown_event")
        updated.update(revision=state["revision"] + 1, last_event_id=eid, updated_at=event["occurred_at"])
        self.receipts[eid] = fingerprint, updated["revision"]
        self.state = updated
        return updated["revision"]


if __name__ == "__main__":
    case = SandboxCase(read_json("customer-context.example.json"))
    for item in read_json("handoff.events.json"):
        case.apply(item)
    print(json.dumps(case.state, indent=2, ensure_ascii=False))

