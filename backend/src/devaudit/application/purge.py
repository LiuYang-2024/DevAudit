"""Terminal batches only. Never remove the audit trail or exported files."""

from datetime import UTC, datetime, timedelta

from devaudit.domain.safety import conflict, require

from .base import pick

REPORT = (
    "batch_id report_revision delivery_recommendation delivery_reasons "
    "build_consistency contract_consistency execution_scope strict_offline "
    "requirements checkpoints findings cases counts by_status untested"
)
ENTRY = (
    "finding_id checkpoint_id req_id title category severity is_blocking verdict "
    "evidence_source evidence_scope location_ref path_valid symbol_aligned "
    "evidence_support evidence_verified next_action"
)
ATTEMPT = (
    "attempt_id case_id attempt_no role is_mutating exec_status actual_status "
    "duration_ms error_code"
)
REVIEW = "finding_id attempt_id report_revision decision reason reviewer created_at"
PURGED = "详细证据已清理，仅保留摘要"


def trim_report(report):
    # Project each historical revision independently, never join against newer reviews.
    summary = pick(report, REPORT)
    for key, fields in (
        ("entries", ENTRY),
        ("case_attempts_summary", ATTEMPT),
        ("reviews", REVIEW),
        ("exceptions", REVIEW),
    ):
        summary[key] = [pick(row, fields) for row in report.get(key, [])]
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
