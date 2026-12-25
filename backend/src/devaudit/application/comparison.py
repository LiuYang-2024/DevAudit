"""Compare immutable publication evidence in a single read transaction."""

import re
from collections import defaultdict

from devaudit.domain.safety import conflict, digest, require

from .base import pick

KINDS = (
    "new_issue",
    "fixed_verified",
    "regressed",
    "evidence_upgraded",
    "untested_in_target",
)


def entries(tx, b, findings, cases, records, latest):
    bid = b["id"]
    approvals = {
        x["id"]: x
        for x in tx.rows("approval_records", batch_id=bid, action="run_dynamic")
        if x["plan_digest"] == b["plan_digest"]
        and x["plan_revision"] == b["plan_revision"]
    }
    payloads = {
        x["id"]: x["evidence_payload_json"] for x in tx.rows("findings", batch_id=bid)
    }
    result = []
    for f in findings:
        cp = f["checkpoint_id"]
        raw = payloads[f["finding_id"]]
        relevant = [
            x
            for x in cases
            if x["source_ref"] == cp
            and (not raw.get("test_case_id") or raw["test_case_id"] == x["id"])
        ]
        attempts = []
        semantics = []
        complete = bool(relevant and b["execution_scope"] == "dynamic")
        for x in relevant:
            rows = [
                a
                for a in records
                if a["test_case_id"] == x["id"]
                and a["runner"] == raw.get("runner", "httpx")
                and not a["exec_status"].startswith("SKIPPED")
            ]
            base = dict(
                role=x["role"],
                method=x["method"],
                path=re.sub(r"\{[^}]+\}", "{}", x["path"]),
                params=[
                    x["path_params_json"].get(name)
                    for name in re.findall(r"{([^}:]+)(?::[^}]+)?}", x["path"])
                ],
                original=x["original_expected_json"],
            )
            semantics.append(digest(base))
            complete &= bool(rows)
            for a in rows:
                checks = a["assertion_details_json"] or {}
                approval = approvals.get(a["approval_id"], {})
                if a["runner"] == "schemathesis":
                    semantics.append(
                        digest(pick(checks.get("sample", {}), "page expected"))
                    )
                proof = bool(
                    x["id"] in approval.get("approved_case_ids_json", [])
                    and approval["environment"]
                    == b["input_snapshot_json"]["environment"]
                    and approval["target_base_url"]
                    == b["input_snapshot_json"]["target_base_url"]
                    and (not x["is_mutating"] or approval["confirm_mutating"])
                    and a["role"] == x["role"]
                    and a["dispatched_at"]
                    and a["finished_at"]
                    and a["actual_status"]
                    and a["sanitized_response_json"]
                    and a["sanitized_request_json"]
                    and a["actual_status"]
                    in (checks.get("original_expected") or {}).get(
                        "expected_statuses", []
                    )
                    and checks.get("original_passed") is True
                    and a["exec_status"] == "PASSED"
                    and not x["custom_expected_json"]
                    and (
                        checks.get("original_expected") == x["original_expected_json"]
                        or a["runner"] == "schemathesis"
                    )
                )
                complete &= proof
                attempts.append(a["id"])
        review = latest.get(f["finding_id"], {}).get("decision")
        verified = (
            f["evidence_verified"]
            and f["evidence_source"] not in ("llm_proposal", "code_rag", "graph_rag")
            and review not in ("approve_exception", "mark_false_positive")
        )
        result.append(
            dict(
                **pick(f, "finding_id checkpoint_id req_id verdict"),
                key=digest([normalized(cp), f["req_id"]]),
                scope=digest(sorted(semantics)),
                dynamic=f["evidence_source"] == "dynamic_httpx",
                attempt_ids=attempts,
                verified=bool(verified),
                passed=bool(verified and complete and f["verdict"] == "pass"),
            )
        )
    return result


def normalized(cp):
    return re.sub(r"\{[^}]+\}", "{}", cp)


def index(report):
    groups = defaultdict(list)
    for row in report.get("compare_entries", report["entries"]):
        groups[
            row.get("key") or digest([normalized(row["checkpoint_id"]), row["req_id"]])
        ].append(row)
    return groups


def classify(base, target):
    a, b = base[0] if base else {}, target[0] if target else {}
    failure = b.get("verdict") == "fail_confirmed" and b.get("verified")
    if not a:
        if len(target) == 1 and failure:
            return "new_issue", "目标新增独立确认缺陷"
        return
    if len(base) != 1 or len(target) != 1 or not a.get("scope") or not b.get("scope"):
        return "untested_in_target", "证据缺失或无法唯一匹配"
    if (
        a["dynamic"]
        and not b["dynamic"]
        or a["scope"] != b["scope"]
        and (a["dynamic"] or a["verdict"] == "pass")
    ):
        return "untested_in_target", "范围、角色或原断言不等价"
    if (
        a["verdict"] == b["verdict"]
        and a["verified"] == b["verified"]
        and (not a["dynamic"] or failure or b["passed"])
    ):
        return
    if not b["verified"] or b["dynamic"] and not (failure or b["passed"]):
        return "untested_in_target", "目标没有等价原预期实跑证据"
    if a["verdict"] == "fail_confirmed":
        if a["verified"] and b["passed"] and a["scope"] == b["scope"]:
            return "fixed_verified", "同范围已批准实跑，原断言全部通过"
        if not failure:
            return "untested_in_target", "未取得原断言完整通过证据"
    elif a["verdict"] == "pass" and a["verified"] and failure:
        return "regressed", "基线通过，目标确认失败"
    elif a["verdict"] in ("insufficient_evidence", "needs_human_review") and (
        failure or b["verdict"] == "pass"
    ):
        return "evidence_upgraded", "目标补充核实事实"


def side(b):
    return dict(
        batch_id=b["id"],
        **pick(
            b, "version_ref report_revision execution_scope delivery_recommendation"
        ),
        **pick(b["build_manifest_json"], "build_consistency contract_consistency"),
    )


def history(tx, pid, query):
    rows = tx.rows("audit_batches", project_id=pid, status="REPORT_READY")
    return query.slice(
        [
            side(b)
            for b in sorted(
                rows, key=lambda r: (r["started_at"], r["id"]), reverse=True
            )
        ]
    )


def compare(tx, pid, q):
    require(
        q.base_batch_id != q.target_batch_id
        and bool(q.base_revision) == bool(q.target_revision)
        and (q.page == 1 or q.base_revision)
    )
    sides = []
    groups = []
    for bid, revision in [
        (q.base_batch_id, q.base_revision),
        (q.target_batch_id, q.target_revision),
    ]:
        b = tx.get("audit_batches", id=bid, project_id=pid)
        conflict(b["status"] == "REPORT_READY")
        require(
            not revision or revision == b["report_revision"],
            "BATCH_VERSION_CONFLICT",
            409,
        )
        sides.append(side(b))
        groups.append(
            index(
                tx.get(
                    "report_snapshots",
                    batch_id=bid,
                    report_revision=b["report_revision"],
                )["report_json"]
            )
        )
    counts = dict.fromkeys(KINDS, 0)
    changes = []
    for key in sorted(groups[0].keys() | groups[1].keys()):
        a, b = [g[key] for g in groups]
        outcome = classify(a, b)
        if not outcome:
            continue
        kind, reason = outcome
        counts[kind] += 1
        if q.kind and q.kind != kind:
            continue
        changes.append(
            dict(
                kind=kind,
                reason=reason,
                checkpoint_id=(a or b)[0]["checkpoint_id"],
                base_finding_id=a[0]["finding_id"] if len(a) == 1 else None,
                target_finding_id=b[0]["finding_id"] if len(b) == 1 else None,
                attempt_ids=b[0].get("attempt_ids", []) if len(b) == 1 else [],
            )
        )
    changes.sort(key=lambda x: (x["kind"], x["checkpoint_id"]))
    return dict(base=sides[0], target=sides[1], counts=counts, changes=q.slice(changes))
