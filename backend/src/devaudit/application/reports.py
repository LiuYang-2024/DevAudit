from collections import Counter, defaultdict

from devaudit.domain.evidence import primary_attempt, runtime_fields, blackbox, BOUNDARY
from devaudit.domain.graph_rules import empty_stats
from devaudit.domain.safety import conflict, require
from devaudit.domain.verdict import MATCH, VERDICTS, delivery

from . import comparison, memory
from devaudit.domain.memory import DECISIONS
from .base import now, pick, uid
from .projects import DEFAULT_RETRIEVAL, Projects
from .purge import trim_report


def summary(row):
    return dict(
        attempt_id=row["id"],
        case_id=row["test_case_id"],
        **pick(
            row,
            "runner attempt_no role is_mutating exec_status actual_status duration_ms error_code",
        ),
    )


def counts(tx, bid):
    values = Counter(x["verdict"] for x in tx.rows("findings", batch_id=bid))
    return {v: values[v] for v in VERDICTS}


def finding_view(f):
    return dict(
        finding_id=f["id"],
        **pick(
            f,
            "memory_rule_id applied_memory_decision checkpoint_id req_id title category severity is_blocking verdict evidence_source evidence_scope location_ref path_valid symbol_aligned evidence_support evidence_verified next_action",
        ),
    )


def reviews(tx, fid):
    return [
        pick(
            x,
            "finding_id attempt_id report_revision decision reason reviewer created_at promote_to_memory",
        )
        for x in tx.rows("human_reviews", finding_id=fid)
    ]


def event(tx, b, kind, message):
    payload = {
        "batch_id": b["id"],
        "status": b["status"],
        "version": b["version"],
        "message": message,
    }
    tx.insert(
        "batch_events",
        batch_id=b["id"],
        event_type=kind,
        payload_json=payload,
        created_at=now(),
    )


def advance(tx, b, status, **fields):
    changes = dict(status=status, version=b["version"] + 1, **fields)
    tx.update("audit_batches", pick(b, "id status version cancel_requested"), **changes)
    b.update(changes)
    kind = "terminal" if status in ("REPORT_READY", "FAILED", "CANCELLED") else "stage"
    event(
        tx,
        b,
        kind,
        "已请求取消" if b["cancel_requested"] and status != "CANCELLED" else status,
    )


def attempts(tx, bid):
    return sorted(
        tx.rows("execution_attempts", batch_id=bid),
        key=lambda a: (a["test_case_id"], a["attempt_no"]),
    )


class EvidenceLinks:
    def __init__(self, cases, records):
        checkpoints = {c["id"]: c["source_ref"] for c in cases}
        self.by_checkpoint = defaultdict(list)
        self.by_case = defaultdict(list)
        for a in records:
            self.by_checkpoint[checkpoints.get(a["test_case_id"])].append(a)
            self.by_case[a["test_case_id"]].append(a)

    def linked(self, entry, payload):
        pool = self.by_checkpoint[entry["checkpoint_id"]]
        if not pool and payload.get("test_case_id"):
            pool = self.by_case[payload["test_case_id"]]
        return [
            a
            for a in pool
            if a["runner"] == payload.get("runner", "httpx")
            and (not payload.get("attempt_id") or a["id"] == payload["attempt_id"])
            and (
                not payload.get("test_case_id")
                or a["test_case_id"] == payload["test_case_id"]
            )
            and (
                not payload.get("param")
                or ((a["assertion_details_json"] or {}).get("sample") or {}).get(
                    "param"
                )
                == payload["param"]
            )
        ]

    def project(self, entry, build, payload):
        if entry["evidence_source"] != "dynamic_httpx" or build == MATCH:
            return entry
        primary = primary_attempt(self.linked(entry, payload), payload)
        role = primary["role"] if primary else payload.get("role")
        operation = payload.get("operation") or entry["checkpoint_id"].split(":", 2)[-1]
        fields = runtime_fields(build, entry["evidence_scope"], operation, role)
        if "code_location" in entry:
            fields["code_location"] = None
        return entry | fields


def finding_views(tx, b, cases, records):
    links = EvidenceLinks(cases, records)
    build = b["build_manifest_json"]["build_consistency"]
    entries = [
        links.project(finding_view(f), build, f["evidence_payload_json"])
        for f in tx.rows("findings", batch_id=b["id"])
    ]

    eligible = (
        memory.candidates(tx, b)
        if b["status"] in ("REPORT_READY", "REPORT_GENERATING")
        else {}
    )
    for entry in entries:
        entry["memory_eligible"] = entry["finding_id"] in eligible
    return (
        list(map(blackbox, entries))
        if b["input_snapshot_json"].get("mode") == "blackbox"
        else entries
    )


def report_view(tx, report):
    """Repair legacy attribution at read time, retaining this revision's facts."""
    config = tx.get("audit_batches", id=report["batch_id"])["input_snapshot_json"]
    report = dict(
        report, mode=config.get("mode"), memory_hits=report.get("memory_hits", [])
    )
    if config.get("mode") == "blackbox":
        return dict(
            report,
            mode="blackbox",
            observation_boundary=BOUNDARY,
            entries=list(map(blackbox, report["entries"])),
        )
    build = report["build_consistency"]
    if build == MATCH:
        return report
    legacy = set()
    for entry in report["entries"]:
        if entry["evidence_source"] != "dynamic_httpx":
            continue
        # Already scoped snapshots are self-contained, even after a purge.
        location = entry.get("location_ref") or ""
        role = location.partition(" [role=")[2].removesuffix("]")
        operation = entry["checkpoint_id"].split(":", 2)[-1]
        fields = runtime_fields(build, entry["evidence_scope"], operation, role)
        if entry.get("code_location") or entry | fields != entry:
            legacy.add(entry["finding_id"])
    if not legacy:
        return report
    bid = report["batch_id"]
    ids = {a["attempt_id"] for a in report["case_attempts_summary"]}
    links = EvidenceLinks(
        tx.rows("test_cases", batch_id=bid),
        [a for a in attempts(tx, bid) if a["id"] in ids],
    )
    payloads = {
        f["id"]: f["evidence_payload_json"] for f in tx.rows("findings", batch_id=bid)
    }
    return report | {
        "entries": [
            links.project(entry, build, payloads.get(entry["finding_id"], {}))
            if entry["finding_id"] in legacy
            else entry
            for entry in report["entries"]
        ]
    }


class Reports(memory.Management, Projects):
    def save_graph(
        self,
        tx,
        b,
        facts,
        *,
        chunks=None,
        retrieval_hits=None,
        is_dynamic=False,
    ):
        c = b["input_snapshot_json"]
        rcfg = c.get("retrieval_config") or {}
        if not rcfg.get("graph_rag_enabled") or not self.graph_engine:
            return {}
        bid = b["id"]
        if chunks is None:
            chunks = [
                dict(
                    ch,
                    tokens=ch.get("tokens_json") or [],
                    calls=ch.get("calls_json") or [],
                )
                for ch in tx.rows("code_chunks", batch_id=bid)
            ]
        if retrieval_hits is None:
            retrieval_hits = (b.get("scan_index_json") or {}).get(
                "retrieval_hits"
            ) or {}
        findings = tx.rows("findings", batch_id=bid)
        cases = tx.rows("test_cases", batch_id=bid)
        records = attempts(tx, bid)
        built = self.graph_engine.build(
            facts,
            c,
            chunks=chunks,
            retrieval_hits=retrieval_hits,
            test_cases=cases,
            attempts=records,
            findings=findings,
            is_dynamic=is_dynamic,
            cleaner=self.cleaner,
        )
        stamp = now()
        existing = tx.rows("batch_graphs", batch_id=bid)
        row_data = dict(
            graph_schema_version=rcfg.get("graph_schema_version", "graph-v1"),
            graph_json=built["graph_json"],
            broken_links_json=built["broken_links_json"],
            stats_json=built["stats_json"],
            purged=False,
            updated_at=stamp,
        )
        if existing:
            tx.update("batch_graphs", {"batch_id": bid}, **row_data)
        else:
            tx.insert("batch_graphs", batch_id=bid, **row_data)
        for f in findings:
            payload = dict(f["evidence_payload_json"] or {})
            node_id = f"fnd:{f['id']}"
            if payload.get("graph_node_id") != node_id:
                payload["graph_node_id"] = node_id
                tx.update("findings", {"id": f["id"]}, evidence_payload_json=payload)
        return built.get("auth_chains") or {}

    def graph(self, tx, bid, query):
        b = self.batch(tx, bid)
        conflict(b["status"] not in {"DRAFT", "READY"})
        c = b["input_snapshot_json"]
        rcfg = c.get("retrieval_config") or (
            DEFAULT_RETRIEVAL | {"retrieval_mode": "disabled"}
        )
        rcfg_view = {
            "code_rag_enabled": bool(rcfg.get("code_rag_enabled", False)),
            "graph_rag_enabled": bool(rcfg.get("graph_rag_enabled", False)),
            "top_k": int(rcfg.get("top_k", 5)),
            "retrieval_mode": rcfg.get("retrieval_mode", "disabled"),
        }
        rows = tx.rows("batch_graphs", batch_id=bid)
        if not rows:
            if not rcfg_view["graph_rag_enabled"]:
                reason = "本批次未启用轻量图谱"
            elif b["status"] == "STATIC_SCANNING":
                reason = "静态扫描进行中，图谱尚未就绪"
            else:
                reason = "批次在图谱生成前已终止，无可用图谱快照"
            return {
                "batch_id": bid,
                "graph_ready": False,
                "purged": False,
                "reason": reason,
                "retrieval_config": rcfg_view,
                "nodes": [],
                "edges": [],
                "broken_links": [],
                "stats": empty_stats(),
            }
        row = rows[0]
        filtered = self.graph_engine.filter_snapshot(
            row["graph_json"],
            row["broken_links_json"],
            row["stats_json"],
            kind=query.kind if query else None,
            only_broken=bool(query.only_broken) if query else False,
            req_id=query.req_id if query else None,
        )
        return {
            "batch_id": bid,
            "graph_ready": True,
            "purged": bool(row["purged"]),
            "reason": None,
            "retrieval_config": rcfg_view,
            "nodes": filtered["nodes"],
            "edges": filtered["edges"],
            "broken_links": filtered["broken_links"],
            "stats": filtered["stats"],
        }

    def detail(self, tx, fid):
        f, b = self.finding(tx, fid)
        payload = f["evidence_payload_json"]
        links = EvidenceLinks(
            tx.rows("test_cases", batch_id=b["id"]), attempts(tx, b["id"])
        )
        linked = links.linked(f, payload)
        exchange = None
        primary = primary_attempt(linked, payload)
        if primary and not payload.get("purged"):
            exchange = {
                "attempt_id": primary["id"],
                "role": primary["role"],
                "request": primary["sanitized_request_json"],
                "response": primary["sanitized_response_json"],
                "assertions": primary["assertion_details_json"],
            }
        graph_node_id = payload.get("graph_node_id")
        if graph_node_id is None and tx.rows("batch_graphs", batch_id=b["id"]):
            graph_node_id = f"fnd:{fid}"
        retrieved = payload.get("retrieved_chunks") or []
        if payload.get("purged") and retrieved:
            retrieved = [dict(ch, summary=None, purged=True) for ch in retrieved]
        e2e_evidence = payload.get("e2e_evidence")
        if isinstance(e2e_evidence, dict):
            e2e_evidence = dict(e2e_evidence)
            shots = e2e_evidence.get("screenshots") or []
            if shots:
                art_map = {
                    a["id"]: a for a in tx.rows("e2e_artifacts", batch_id=b["id"])
                }
                e2e_evidence["screenshots"] = [
                    dict(
                        s,
                        purged=bool(
                            s.get("purged")
                            or (art_map.get(s.get("artifact_id")) or {}).get("purged")
                        ),
                    )
                    for s in shots
                ]
        detail = (
            finding_view(f)
            | pick(payload, "requirement diff code_location locations")
            | {
                "exchange": exchange,
                "attempts_summary": list(map(summary, linked)),
                "reviews": reviews(tx, fid),
                "attempt_id": payload.get("attempt_id"),
                "retrieved_chunks": retrieved,
                "graph_node_id": graph_node_id,
                "linter_evidence": payload.get("linter_evidence"),
                "e2e_evidence": e2e_evidence,
                "cross_verify": payload.get("cross_verify"),
            }
        )
        detail["memory_eligible"] = b[
            "status"
        ] == "REPORT_READY" and fid in memory.candidates(tx, b)
        detail = links.project(
            detail, b["build_manifest_json"]["build_consistency"], payload
        )

        return (
            blackbox(detail)
            if b["input_snapshot_json"].get("mode") == "blackbox"
            else detail
        )

    def read_e2e_artifact(self, bid, aid):
        with self.store.transaction() as tx:
            self.batch(tx, bid)
            row = tx.get("e2e_artifacts", id=aid, batch_id=bid)
            require(
                not row["purged"]
                and row["rel_path"]
                and getattr(self, "e2e_runner", None),
                "NOT_FOUND",
                404,
                "资源不可见",
            )
            rel_path, sha = row["rel_path"], row["sha256"]
        return self.e2e_runner.read_screenshot(rel_path, sha)

    def publish(self, tx, b):
        conflict(
            not b["cancel_requested"]
            and b["status"] in ("REPORT_GENERATING", "REPORT_READY")
        )
        bid = b["id"]
        rev = b["report_revision"] + 1
        all_records = attempts(tx, bid)
        records = [a for a in all_records if a["runner"] == "httpx"]
        cases = tx.rows("test_cases", batch_id=bid)
        if (
            b["status"] == "REPORT_GENERATING"
            and rev == 1
            and b["project_id"] != self.eval_pid
        ):
            memory.freeze(tx, b, self.workspace)
        entries = finding_views(tx, b, cases, records)
        history = [
            r
            for f in entries
            for r in reviews(tx, f["finding_id"])
            if r["report_revision"] and r["report_revision"] <= rev
        ]
        latest = {
            r["finding_id"]: r
            for r in sorted(history, key=lambda x: x["report_revision"])
        }
        consistency = pick(
            b["build_manifest_json"], "build_consistency contract_consistency"
        )
        dynamic = b["execution_scope"] == "dynamic"
        last = {a["test_case_id"]: a["exec_status"] for a in records}
        untested = [] if dynamic else ["仅静态核对，未验证运行行为"]
        untested.extend(
            x["id"] + " · " + last.get(x["id"], "未勾选")
            for x in cases
            if last.get(x["id"]) not in {"PASSED", "ASSERTION_FAILED", "PASSED_CUSTOM"}
        )
        advice, reasons = delivery(
            entries,
            history,
            rev,
            *consistency.values(),
            strong=b["input_snapshot_json"]["strong_build_check"],
            dynamic=dynamic,
            untested=bool(untested),
            all_executed=bool(cases)
            and all(last.get(c["id"]) == "PASSED" for c in cases),
        )
        report = dict(
            batch_id=bid,
            mode=b["input_snapshot_json"]["mode"],
            memory_hits=[
                dict(
                    **pick(e, "finding_id memory_rule_id applied_memory_decision"),
                    effective=e["finding_id"] not in latest,
                )
                for e in entries
                if e["memory_rule_id"]
            ],
            report_revision=rev,
            delivery_recommendation=advice,
            delivery_reasons=reasons,
            **consistency,
            execution_scope=b["execution_scope"],
            strict_offline=b["strict_offline_snapshot"],
            requirements=len(
                set((b["scan_index_json"] or {}).get("requirements", []))
                | {f["req_id"] for f in entries if f["req_id"]}
            ),
            checkpoints=len({f["checkpoint_id"] for f in entries}),
            findings=len(entries),
            cases=len(cases),
            counts=counts(tx, bid),
            by_status=dict(Counter(last.values())),
            case_attempts_summary=list(map(summary, records)),
            extension_attempts=[
                summary(a)
                | {"sample": (a["assertion_details_json"] or {}).get("sample")}
                for a in all_records
                if a["runner"] == "schemathesis"
            ],
            untested=untested,
            exceptions=[
                r for r in latest.values() if r["decision"] == "approve_exception"
            ],
            compare_entries=comparison.entries(
                tx, b, entries, cases, all_records, latest
            ),
            entries=entries,
            reviews=history,
        )
        if report["mode"] == "blackbox":
            report["observation_boundary"] = BOUNDARY
        if (b["runtime_json"] or {}).get("purge_state"):
            # The deleted temporary index included requirements without findings.
            previous = tx.get(
                "report_snapshots", batch_id=bid, report_revision=rev - 1
            )["report_json"]
            report["requirements"] = previous["requirements"]
            report = trim_report(report)
        report = self.cleaner.clean(report)
        tx.insert(
            "report_snapshots",
            id=uid(),
            batch_id=bid,
            report_revision=rev,
            report_json=report,
            created_at=now(),
        )
        conflict(
            tx.get("report_snapshots", batch_id=bid, report_revision=rev)["report_json"]
            == report
        )
        advance(
            tx,
            b,
            "REPORT_READY",
            report_revision=rev,
            delivery_recommendation=advice,
            delivery_reason_json=reasons,
            finished_at=b["finished_at"] or now(),
        )
        if (
            (b["input_snapshot_json"].get("retrieval_config") or {}).get(
                "graph_rag_enabled"
            )
            and not (b["runtime_json"] or {}).get("purge_state")
            and b.get("scan_index_json")
        ):
            try:
                facts = self.input_source(b["input_snapshot_json"]).read(
                    b["input_snapshot_json"], b["input_snapshot_json"].get("probes", {})
                )
                chunks_meta = (b["scan_index_json"] or {}).get("chunks_meta")
                self.save_graph(
                    tx,
                    b,
                    facts,
                    chunks=chunks_meta,
                    is_dynamic=dynamic,
                )
            except Exception:
                pass
        return pick(report, "report_revision delivery_recommendation")

    def review(self, fid, key, request):
        body = request.model_dump()
        if not request.promote_to_memory:
            body.pop("promote_to_memory")
        with self.store.transaction(True) as tx:
            f, b = self.finding(tx, fid)
            if replay := self.replay(tx, 23, fid, key, body):
                return replay
            decision = request.decision
            resolve = decision == "resolve_unknown_outcome"
            attempt = f["evidence_payload_json"].get("attempt_id")
            ready = b["status"] == "REPORT_READY"
            require(
                request.reason.strip()
                and self.cleaner.clean(request.reason) == request.reason
            )
            if request.promote_to_memory:
                self.ordinary(b["project_id"])
                require(ready and decision in DECISIONS and not attempt)
            if ready:
                require(
                    request.expected_report_revision
                    and request.expected_version is None
                )
                require(
                    request.expected_report_revision == b["report_revision"],
                    "BATCH_VERSION_CONFLICT",
                    409,
                    "报告已有新修订",
                )
            else:
                conflict(b["status"] in {"FAILED", "CANCELLED"} and resolve)
                require(
                    request.expected_version
                    and request.expected_report_revision is None
                )
                require(
                    request.expected_version == b["version"],
                    "BATCH_VERSION_CONFLICT",
                    409,
                )
            if resolve or attempt:
                conflict(resolve and attempt == request.attempt_id)
                conflict(
                    tx.rows(
                        "execution_attempts",
                        batch_id=b["id"],
                        id=attempt,
                        is_mutating=True,
                        exec_status="UNKNOWN_OUTCOME",
                        test_case_id=f["evidence_payload_json"].get("test_case_id"),
                    )
                )
                conflict(
                    not tx.rows("human_reviews", attempt_id=attempt, decision=decision)
                )
            if decision == "approve_exception":
                prior = reviews(tx, fid)
                if prior:
                    conflict(
                        prior[-1]["decision"] in {"confirm_defect", "approve_exception"}
                    )
                else:
                    conflict(f["verdict"] == "fail_confirmed")
            review_id = uid()
            tx.insert(
                "human_reviews",
                id=review_id,
                finding_id=fid,
                attempt_id=request.attempt_id,
                decision=decision,
                reason=request.reason,
                reviewer="local_admin",
                promote_to_memory=request.promote_to_memory,
                created_at=now(),
                report_revision=b["report_revision"] + 1 if ready else None,
            )
            if request.promote_to_memory:
                mid = memory.promote(tx, b, self.workspace, fid, review_id, decision)
            result = (
                self.publish(tx, b)
                if ready
                else {
                    "report_revision": None,
                    "resolved_attempt_id": attempt,
                    "batch_status": b["status"],
                }
            )
            if request.promote_to_memory:
                result["memory_rule_id"] = mid
            return self.receipt(tx, 23, fid, key, body, result, b["id"])
