"""Terminal batches only. Never remove the audit trail or exported files."""

from datetime import UTC, datetime, timedelta

from devaudit.domain.safety import conflict, require

from .base import pick

REPORT = (
    "mode observation_boundary batch_id report_revision delivery_recommendation delivery_reasons "
    "build_consistency contract_consistency execution_scope strict_offline "
    "requirements checkpoints findings cases counts by_status untested"
)
ENTRY = (
    "memory_rule_id applied_memory_decision code_location observation_boundary finding_id checkpoint_id req_id title category severity is_blocking verdict "
    "evidence_source evidence_scope location_ref path_valid symbol_aligned "
    "evidence_support evidence_verified next_action"
)
ATTEMPT = (
    "attempt_id case_id attempt_no role is_mutating exec_status actual_status "
    "duration_ms error_code"
)
REVIEW = "finding_id attempt_id report_revision decision reason reviewer created_at promote_to_memory"
PURGED = "详细证据已清理，仅保留摘要"


def trim_report(report):
    # Project each historical revision independently, never join against newer reviews.
    summary = pick(report, REPORT)
    summary["memory_hits"] = [
        pick(h, "finding_id memory_rule_id applied_memory_decision effective")
        for h in report.get("memory_hits", [])
    ]
    for key, fields in (
        ("entries", ENTRY),
        ("case_attempts_summary", ATTEMPT),
        ("reviews", REVIEW),
        ("exceptions", REVIEW),
    ):
        summary[key] = [pick(row, fields) for row in report.get(key, [])]
    for entry in summary["entries"]:
        entry["memory_eligible"] = False
    if PURGED not in summary["delivery_reasons"]:
        summary["delivery_reasons"] = [*summary["delivery_reasons"], PURGED]
    return summary


def trim_business(tx, batch):
    bid = batch["id"]
    tx.delete("batch_events", batch_id=bid)
    tx.delete("idempotency_keys", batch_id=bid)
    tx.delete("code_chunks", batch_id=bid)
    for g in tx.rows("batch_graphs", batch_id=bid):
        graph_data = g["graph_json"]
        trimmed_nodes = [dict(n, snippet=None) for n in graph_data.get("nodes", [])]
        tx.update(
            "batch_graphs",
            {"batch_id": bid},
            graph_json=dict(graph_data, nodes=trimmed_nodes),
            purged=True,
        )
    for row in tx.rows("e2e_artifacts", batch_id=bid):
        tx.update(
            "e2e_artifacts",
            {"id": row["id"]},
            purged=True,
            rel_path=None,
            byte_size=0,
        )
    for row in tx.rows("execution_attempts", batch_id=bid):
        tx.update(
            "execution_attempts",
            {"id": row["id"]},
            sanitized_request_json=None,
            sanitized_response_json=None,
            assertion_details_json=None,
        )
    for row in tx.rows("findings", batch_id=bid):
        payload = row["evidence_payload_json"]
        links = pick(payload, "attempt_id test_case_id")
        if "primary_attempt_id" in payload:
            links["primary_attempt_id"] = payload["primary_attempt_id"]
        if payload.get("graph_node_id"):
            links["graph_node_id"] = payload["graph_node_id"]
        if payload.get("retrieved_chunks"):
            links["retrieved_chunks"] = [
                dict(ch, summary=None, purged=True)
                for ch in payload["retrieved_chunks"]
            ]
        if isinstance(payload.get("linter_evidence"), dict):
            le = payload["linter_evidence"]
            links["linter_evidence"] = pick(
                le,
                "contract_id contract_name contract_type source_module target_module file line ignored_imports_count",
            )
        if isinstance(payload.get("e2e_evidence"), dict):
            ee = payload["e2e_evidence"]
            links["e2e_evidence"] = {
                "probe_id": ee.get("probe_id"),
                "kind": ee.get("kind"),
                "route_path": ee.get("route_path"),
                "role": ee.get("role"),
                "defect_types": list(ee.get("defect_types") or []),
                "console_errors": [],
                "page_errors": [],
                "failed_requests": [],
                "blocked_requests": [],
                "screenshots": [
                    dict(s, purged=True) for s in (ee.get("screenshots") or [])
                ],
                "purged": True,
            }
        if isinstance(payload.get("cross_verify"), dict):
            cv = payload["cross_verify"]
            links["cross_verify"] = {
                "status": cv.get("status"),
                "conflict_detected": bool(cv.get("conflict_detected", False)),
                "opinions": [
                    {
                        "node_type": op.get("node_type"),
                        "model": op.get("model"),
                        "stance": op.get("stance"),
                        "category": op.get("category"),
                        "severity": op.get("severity"),
                        "evidence_verified": bool(op.get("evidence_verified", False)),
                        "rationale": None,
                        "citations": [],
                    }
                    for op in (cv.get("opinions") or [])
                ],
            }
        tx.update(
            "findings",
            {"id": row["id"]},
            evidence_payload_json=dict(**links, purged=True),
        )
    for row in tx.rows("report_snapshots", batch_id=bid):
        tx.update(
            "report_snapshots",
            {"id": row["id"]},
            report_json=trim_report(row["report_json"]),
        )
    snapshot = batch["input_snapshot_json"].copy()
    snapshot.pop("probes", None)
    tx.update(
        "audit_batches",
        {"id": bid},
        input_snapshot_json=snapshot,
        preview_json=None,
        scan_index_json=None,
    )


def purge(service, bid=None, days=None, dry_run=False, notify=None):
    require((bid is None) != (days is None))
    cutoff = None
    if days is not None:
        require(days > 0)
        cutoff = (datetime.now(UTC) - timedelta(days=days)).isoformat()
    with service.store.transaction() as tx:
        rows = tx.purge_candidates(service.workspace, bid, cutoff)
        if bid and not rows:
            service.batch(tx, bid)  # Enforce workspace ownership even on dry runs.
    if notify:
        notify(rows)
    if dry_run:
        return
    for row in rows:
        if row["reason"] != "eligible":
            continue
        current = row["id"]
        with service.store.transaction(True) as tx:
            eligible = tx.purge_candidates(service.workspace, current, None)
            conflict(eligible and eligible[0]["reason"] == "eligible")
            # Commit intent first, so even a failed business transaction is resumable.
            tx.update(
                "audit_batches",
                {"id": current},
                runtime_json={"purge_state": "pending"},
            )
        if getattr(service, "e2e_runner", None):
            service.e2e_runner.purge_batch_artifacts(service.workspace, current)
        with service.store.transaction(True) as tx:
            eligible = tx.purge_candidates(service.workspace, current, None)
            conflict(eligible and eligible[0]["reason"] == "eligible")
            batch = service.batch(tx, current)
            trim_business(tx, batch)
        service.workflow.discard(batch["langgraph_thread_id"])
        with service.store.transaction(True) as tx:
            tx.update(
                "audit_batches", {"id": current}, runtime_json={"purge_state": "done"}
            )
