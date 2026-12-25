"""Pure standard-library deterministic aggregation for multi-agent cross-verification."""

from .verdict import cap_verdict


def _norm_op(op: str | None) -> str:
    if not op:
        return ""
    method, _, path = op.strip().partition(" ")
    return f"{method.upper()} {path.strip()}" if path else op.strip()


def _match_finding(findings: list[dict], item: dict) -> dict | None:
    target_cp = item.get("target_checkpoint") or ""
    target_op = _norm_op(item.get("target_operation"))
    req_id = item.get("req_id")

    if target_cp:
        for f in findings:
            if f.get("checkpoint_id") == target_cp:
                return f
    if req_id and target_op:
        for f in findings:
            payload = f.get("evidence_payload_json") or {}
            if f.get("req_id") == req_id and _norm_op(payload.get("operation")) == target_op:
                return f
    if target_op:
        for f in findings:
            payload = f.get("evidence_payload_json") or {}
            if _norm_op(payload.get("operation")) == target_op:
                return f
    if req_id:
        for f in findings:
            if f.get("req_id") == req_id:
                return f
    return None


def aggregate_cross_verify(
    existing_findings: list[dict],
    cv_entries: list[tuple[dict, dict]],
    *,
    model_name: str | None = None,
) -> dict:
    """Deterministically merge cross_verify opinions without ever upgrading verdicts.

    cv_entries: list of (item_dict, checked_dict).
    """
    by_finding: dict[str, list[dict]] = {}
    finding_map = {f["id"]: f for f in existing_findings if f.get("id")}
    supplements: list[dict] = []
    rejected: list[dict] = []
    verified_count = 0

    for item, checked in cv_entries:
        ok = bool(checked.get("evidence_verified"))
        opinion = {
            "node_type": "cross_verify",
            "model": model_name,
            "stance": item["stance"],
            "category": item["category"],
            "severity": item["severity"],
            "evidence_verified": ok,
            "rationale": item["rationale"],
            "citations": item["citations"],
        }
        if not ok:
            rejected.append({"item": item, "checked": checked, "opinion": opinion})
            continue
        verified_count += 1

        if item["stance"] == "supplement":
            cit = item["citations"][0]
            supplements.append(
                {
                    "item": item,
                    "checked": checked,
                    "verdict": cap_verdict("needs_human_review", "cross_verify"),
                    "is_blocking": False,
                    "evidence_source": "cross_verify",
                    "location_ref": cit.get("operation")
                    or (
                        f"{cit['file']}:{cit['line']}-{cit['line']}"
                        if cit.get("file") and cit.get("line")
                        else cit.get("file")
                    )
                    or item.get("target_operation")
                    or item.get("req_id"),
                    "cross_verify": {
                        "status": "supplemented",
                        "conflict_detected": False,
                        "opinions": [opinion],
                    },
                }
            )
            continue

        matched = _match_finding(existing_findings, item)
        if matched and matched.get("id"):
            by_finding.setdefault(matched["id"], []).append(opinion)
        else:
            cit = item["citations"][0]
            conflict_flag = item["stance"] == "challenge"
            supplements.append(
                {
                    "item": item,
                    "checked": checked,
                    "verdict": cap_verdict("needs_human_review", "cross_verify"),
                    "is_blocking": False,
                    "evidence_source": "cross_verify",
                    "location_ref": cit.get("operation")
                    or (
                        f"{cit['file']}:{cit['line']}-{cit['line']}"
                        if cit.get("file") and cit.get("line")
                        else cit.get("file")
                    )
                    or item.get("target_operation")
                    or item.get("req_id"),
                    "cross_verify": {
                        "status": "conflict" if conflict_flag else "supplemented",
                        "conflict_detected": conflict_flag,
                        "opinions": [opinion],
                    },
                }
            )

    updates: dict[str, dict] = {}
    conflict_count = 0
    for fid, opinions in by_finding.items():
        target = finding_map[fid]
        target_cat = target.get("category")
        has_challenge = any(op["stance"] == "challenge" for op in opinions)
        has_cat_conflict = any(
            op["category"] != target_cat and target_cat != "unverified"
            for op in opinions
        )
        conflict_detected = has_challenge or has_cat_conflict
        if conflict_detected:
            status = "conflict"
            conflict_count += 1
        else:
            status = "consensus"
        updates[fid] = {
            "status": status,
            "conflict_detected": conflict_detected,
            "opinions": opinions,
        }

    for sup in supplements:
        if sup["cross_verify"]["conflict_detected"]:
            conflict_count += 1

    return {
        "updates": updates,
        "supplements": supplements,
        "rejected": rejected,
        "verified_count": verified_count,
        "rejected_count": len(rejected),
        "conflict_count": conflict_count,
    }
