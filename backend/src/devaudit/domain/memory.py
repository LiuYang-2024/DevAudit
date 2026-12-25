"""Exact, versioned identity. Never include sample values or transient IDs."""

from collections import Counter

from .evidence import operation_ref
from .safety import digest

DECISIONS = {"approve_exception", "mark_false_positive"}
FIELDS = "checkpoint_id category req_id evidence_source evidence_scope severity is_blocking verdict"


def signature(config, finding, attempts, cases):
    payload = finding["evidence_payload_json"]
    source = finding["evidence_source"]
    if (
        finding["verdict"] == "pass"
        or payload.get("purged")
        or payload.get("attempt_id")
        or not finding["path_valid"]
        or not config.get("mode")
        or not config.get("environment")
    ):
        return None
    role = None
    operation = operation_ref(payload.get("operation") or "", None)
    rule = payload.get("check") or finding["checkpoint_id"]
    if source == "dynamic_httpx":
        attempt = attempts.get(payload.get("primary_attempt_id"))
        if (
            not attempt
            or attempt["actual_status"] is None
            or attempt["exec_status"] == "UNKNOWN_OUTCOME"
        ):
            return None
        case = cases.get(attempt["test_case_id"])
        role = payload.get("role")
        if (
            not case
            or not role
            or role != case["role"]
            or role != attempt["role"]
            or not operation
        ):
            return None
        if operation != case["method"].upper() + " " + case["path"]:
            return None
        assertion = (attempt["assertion_details_json"] or {}).get("original_expected")
        if not assertion:
            return None
        discriminator = dict(
            rule=rule,
            runner=attempt["runner"],
            assertion=digest(assertion),
            status=attempt["actual_status"],
            param=payload.get("param"),
        )
    elif source.startswith("deterministic_"):
        anchor = finding["location_ref"]
        if not anchor or anchor == "***" or finding["symbol_aligned"] is False:
            return None
        discriminator = dict(rule=rule, anchor=anchor, audience=payload.get("audience"))
    else:
        return None
    return dict(
        v=1,
        mode=config["mode"],
        environment=config["environment"],
        role=role,
        operation=operation,
        discriminator=discriminator,
        **{k: finding[k] for k in FIELDS.split()},
    )


def unique_signatures(batch, findings, attempts, cases):
    if (batch.get("runtime_json") or {}).get("purge_state") or batch[
        "input_snapshot_json"
    ].get("evaluation"):
        return {}
    records = {a["id"]: a for a in attempts}
    plans = {c["id"]: c for c in cases}
    candidates = {}
    for f in findings:
        value = signature(batch["input_snapshot_json"], f, records, plans)
        if (
            value
            and f["evidence_source"] == "dynamic_httpx"
            and value["operation"]
            not in (batch.get("scan_index_json") or {}).get("operations", [])
        ):
            continue
        if value:
            candidates[f["id"]] = (digest(value), value)
    counts = Counter(fp for fp, _ in candidates.values())
    return {fid: pair for fid, pair in candidates.items() if counts[pair[0]] == 1}
