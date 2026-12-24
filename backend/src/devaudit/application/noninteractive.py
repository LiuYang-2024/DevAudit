"""Drive the synchronous CLI scheduler through the same batch gates as HTTP."""

from .base import pick, uid
from .schema import Consent, Preview, Resume

EXIT = {"READY_TO_SHIP": 0, "CONDITIONAL": 0, "BLOCKED": 1, "UNDETERMINED": 2}


def scan(service, pid, on_gate):
    bid = service.start(pid, uid())["batch_id"]
    state = service.read(18, bid, None)
    decisions = []
    if on_gate == "static-only" and state["status"] == "WAITING_PRIVACY":
        preview = service.read(16, bid, Preview())
        request = Consent(
            expected_version=state["version"],
            payload_digest=preview["payload_digest"],
            decision="fallback_deterministic",
        )
        service.gate(bid, uid(), 17, request)
        decisions.append(request.decision)
        state = service.read(18, bid, None)
    if on_gate == "static-only" and state["status"] == "WAITING_HUMAN":
        request = Resume(expected_version=state["version"], action="static_only_report")
        service.gate(bid, uid(), 26, request)
        decisions.append(request.action)
        state = service.read(18, bid, None)
    result = pick(state, "project_id batch_id status version error_code")
    result["decisions"] = decisions
    if state["status"] in {"WAITING_PRIVACY", "WAITING_HUMAN"}:
        return result, 2
    if state["status"] != "REPORT_READY":
        return result, 3
    report = service.read(28, bid, None)
    result.update(
        pick(
            report,
            "delivery_recommendation report_revision execution_scope "
            "build_consistency contract_consistency requirements checkpoints findings cases",
        )
    )
    if result["delivery_recommendation"] not in EXIT:
        result["delivery_recommendation"] = "UNDETERMINED"
    return result, EXIT[result["delivery_recommendation"]]
