from time import monotonic

from devaudit.application.base import SafeErrors
from devaudit.domain.safety import Problem, canonical, conflict, digest, require
from devaudit.domain.static import reconcile, sample_state
from devaudit.domain.verdict import manifest

from .base import now, pick, uid
from .projects import profile_view
from .reports import Reports, advance, counts, event, finding_view
from .schema import ACTIVE, FINAL, READ

EXPERIMENT = {
    "model_provider": "disabled",
    "model_name": None,
    "model_version": None,
    "prompt_version": None,
    "rule_version": "s1.1",
    "workflow_version": "v0.3-M1a-frozen",
    "dataset_version": None,
    "retrieval_config": {},
}
TIMES = {"static_ms": 0, "ai_ms": 0, "human_wait_ms": 0, "dynamic_ms": 0}


def export_state(tx, b, current):
    reason = "当前修订尚无只读批准"
    if b["cancel_requested"] or b["status"] not in {"WAITING_HUMAN", "REPORT_READY"}:
        reason = "当前阶段不允许导出"
    else:
        c = b["input_snapshot_json"]
        for approval in tx.rows(
            "approval_records",
            batch_id=b["id"],
            plan_revision=b["plan_revision"],
            plan_digest=b["plan_digest"],
        ):
            if (
                approval["action"] not in {"readonly_export", "run_dynamic"}
                or not b["plan_digest"]
            ):
                continue
            if (
                approval["environment"] != c["environment"]
                or approval["target_base_url"] != c["target_base_url"]
            ):
                continue
            reason = "没有已批准的只读用例"
            for case in tx.rows(
                "test_cases", batch_id=b["id"], selected=True, is_mutating=False
            ):
                if (
                    case["method"]
                    in set(READ)
                    & set(current["allowed_methods"])
                    & set(c["allowed_methods"])
                    and case["id"] in approval["approved_case_ids_json"]
                    and case["param_state"] != "missing"
                ):
                    return {
                        "readonly_export_eligible": True,
                        "export_ineligible_reason": None,
                    }
    return {"readonly_export_eligible": False, "export_ineligible_reason": reason}


def record_plan(tx, b, plan):
    c = b["input_snapshot_json"]
    roles = {a["role"] for a in c["auth_profiles"]}
    cases = []
    for source, op, role in plan:
        method, _, path = op.partition(" ")
        if method not in READ + [
            "DELETE",
            "PATCH",
            "POST",
            "PUT",
        ] or not path.startswith("/"):
            continue
        params, state = sample_state(path, method, c)
        mutating = method not in READ or ":write:" in source
        expectations = (
            {"anonymous": 200}
            if role == "public"
            else {role: 200, "normal_user": 403, "anonymous": 401}
        )
        for who, status in expectations.items():
            missing = who != "anonymous" and who not in roles
            skip = (
                "SKIPPED_MISSING_PARAM"
                if state == "missing"
                else "SKIPPED_MISSING_CRED"
                if missing
                else None
            )
            selected = not skip and not mutating and method in c["allowed_methods"]
            case = {
                "id": uid(),
                "batch_id": b["id"],
                "source_ref": source,
                "linked_req_version": b["version_ref"],
                "method": method,
                "path": path,
                "role": who,
                "path_params_json": params,
                "param_state": state,
                "is_mutating": mutating,
                "selected": selected,
                "request_template_json": {},
                "original_expected_json": {"expected_statuses": [status]},
                "overrides_requirement_expectation": False,
                "origin": "rule",
            }
            tx.insert("test_cases", **case, yaml_raw=canonical(case))
            cases.append(case)
            if skip:
                tx.insert(
                    "execution_attempts",
                    id=uid(),
                    batch_id=b["id"],
                    test_case_id=case["id"],
                    attempt_no=1,
                    runner="httpx",
                    role=who,
                    is_mutating=mutating,
                    exec_status=skip,
                    finished_at=now(),
                )
    return digest(
        [
            c["environment"],
            c["target_base_url"],
            c["allowed_methods"],
            sorted(cases, key=lambda x: x["id"]),
        ]
    )


def settle_attempts(tx, b):
    """No dispatcher in S1. Record the uncertainty of each interrupted attempt."""
    bid = b["id"]
    linked = {
        x["evidence_payload_json"].get("attempt_id")
        for x in tx.rows("findings", batch_id=bid)
    }
    for attempt in tx.rows("execution_attempts", batch_id=bid):
        aid = attempt["id"]
        status = attempt["exec_status"]
        if status in {"DISPATCHING", "PENDING"}:
            final = "UNKNOWN_OUTCOME" if status == "DISPATCHING" else "CANCELLED"
            tx.update(
                "execution_attempts",
                {"id": aid, "exec_status": status},
                exec_status=final,
                finished_at=now(),
            )
            status = final
        if status == "UNKNOWN_OUTCOME" and attempt["is_mutating"] and aid not in linked:
            case = tx.get("test_cases", batch_id=bid, id=attempt["test_case_id"])
            tx.insert(
                "findings",
                id=uid(),
                batch_id=bid,
                checkpoint_id=case["source_ref"],
                title="写入结果未知",
                category="unverified",
                severity="Critical",
                is_blocking=True,
                verdict="needs_human_review",
                evidence_source="dynamic_httpx",
                evidence_scope="仅确认派发记录，未确认目标结果",
                path_valid=True,
                evidence_support="unverified_semantic",
                evidence_verified=True,
                evidence_payload_json={"attempt_id": aid, "test_case_id": case["id"]},
                next_action="线下核对，禁止重发",
                created_at=now(),
            )


class Service(Reports):
    def projects(self, tx, query):
        result = []
        for project in sorted(
            tx.rows("projects", workspace_id=self.workspace),
            key=lambda p: (p["created_at"], p["id"]),
            reverse=True,
        ):
            if (
                query.q
                and query.q.casefold() not in project["name"].casefold()
                or query.mode
                and project["mode"] != query.mode
            ):
                continue
            pid = project["id"]
            b = max(
                tx.rows("audit_batches", project_id=pid),
                key=lambda b: (b["started_at"], b["id"]),
                default=None,
            )
            if query.status and (not b or query.status != b["status"]):
                continue
            latest = (
                None
                if not b
                else dict(
                    batch_id=b["id"],
                    **pick(
                        b,
                        "version_ref status version report_revision delivery_recommendation",
                    ),
                    counts=counts(tx, b["id"]),
                )
            )
            result.append(
                dict(
                    project_id=pid,
                    **pick(project, "name mode environment strict_offline"),
                    version_ref=self.current(tx, pid)[0]["version_ref"],
                    latest_batch=latest,
                )
            )
        return query.slice(result)

    def view_batch(self, tx, b):
        c = b["input_snapshot_json"]
        bid = b["id"]
        result = dict(
            batch_id=bid,
            **pick(
                b,
                "project_id version_ref execution_scope cancel_requested status version plan_revision plan_digest report_revision",
            ),
            **pick(c, "mode environment target_base_url"),
            **pick(b["build_manifest_json"], "build_consistency contract_consistency"),
            counts=counts(tx, bid),
            error_code=b["error_summary"],
        )
        result.update(export_state(tx, b, self.current(tx, b["project_id"])[0]))
        if b["status"] not in FINAL:
            roles = [
                a["role"]
                for a in c.get("auth_profiles", [])
                if not self.vault.owns(
                    ("target", self.workspace, b["project_id"], a["role"]),
                    a["secret_ref"],
                )
            ]
            if roles:
                result.update(missing_roles=roles, error_code="SECRET_REAUTH_REQUIRED")
        return result

    def read(self, op, resource, query):
        with self.store.transaction() as tx:
            if op == 1:
                return self.projects(tx, query)
            if op == 3:
                return self.view_project(tx, resource)
            if op == 8:
                return query.slice(
                    list(
                        map(
                            profile_view,
                            tx.rows("ai_profiles", workspace_id=self.workspace),
                        )
                    )
                )
            if op == 22:
                return self.detail(tx, resource)
            b = self.batch(tx, resource)
            if op == 18:
                return self.view_batch(tx, b)
            if op == 21:
                return query.slice(
                    [finding_view(f) for f in tx.rows("findings", batch_id=resource)]
                )
            raise ValueError

    def prepare(self, tx, pid, key):
        self.project(tx, pid)
        if replay := self.replay(tx, 15, pid, key, {}):
            return replay, None
        conflict(
            all(b["status"] in FINAL for b in tx.rows("audit_batches", project_id=pid))
        )
        c, probes = self.current(tx, pid)
        model = self.model(tx, c)
        for auth in c["auth_profiles"]:
            conflict(
                self.vault.compatible(
                    ("target", self.workspace, pid, auth["role"]), auth["secret_ref"]
                )
            )
        if model.get("secret_ref"):
            conflict(
                self.vault.compatible(
                    ("ai", self.workspace, model["id"]), model["secret_ref"]
                )
            )
        return None, (c, probes, model)

    def start(self, pid, key):
        with self.store.transaction() as tx:
            replay, inputs = self.prepare(tx, pid, key)
            if replay:
                return replay
        c, probes, model = inputs
        facts = self.inputs.read(c, probes)
        bid = uid()
        snapshot = dict(
            **c,
            target_base_url=c["base_url"],
            hashes=facts["hashes"],
            probes=probes,
            model=model,
        )
        experiment = EXPERIMENT | {
            "model_provider": c["ai_provider_mode"],
            "model_name": model.get("model_name"),
        }
        with self.store.transaction(True) as tx:
            replay, current = self.prepare(tx, pid, key)
            if replay:
                return replay
            conflict(inputs == current)
            tx.insert(
                "audit_batches",
                id=bid,
                project_id=pid,
                version_ref=c["version_ref"],
                status="STATIC_SCANNING",
                version=1,
                plan_revision=0,
                report_revision=0,
                strict_offline_snapshot=c["strict_offline"],
                input_snapshot_json=snapshot,
                build_manifest_json=manifest(facts),
                experiment_snapshot_json=experiment,
                delivery_reason_json=[],
                stage_timings_json=TIMES,
                langgraph_thread_id=bid,
                started_at=now(),
                cancel_requested=False,
            )
            b = self.batch(tx, bid)
            event(tx, b, "stage", "静态核对")
            result = self.receipt(tx, 15, pid, key, {}, self.view_batch(tx, b), bid)
        self.schedule(self.scan, bid)
        return result

    def scan(self, bid):
        try:
            with SafeErrors():
                self.scan_stages(bid)
        except Problem:
            self.finish(bid, failed=True)

    def scan_stages(self, bid):
        start = monotonic()
        with self.store.transaction() as tx:
            b = self.batch(tx, bid)
            if b["cancel_requested"] or b["status"] != "STATIC_SCANNING":
                return
            c = b["input_snapshot_json"]
        facts = self.inputs.read(c, c["probes"])
        conflict(facts["hashes"] == c["hashes"])
        findings, plan, index = reconcile(facts, c)
        conflict(self.inputs.read(c, c["probes"])["hashes"] == c["hashes"])
        timings = TIMES | {"static_ms": int((monotonic() - start) * 1000)}
        with self.store.transaction(True) as tx:
            b = self.batch(tx, bid)
            if b["cancel_requested"] or b["status"] != "STATIC_SCANNING":
                return
            for f in findings:
                tx.insert("findings", id=uid(), batch_id=bid, created_at=now(), **f)
            fields = {"scan_index_json": index, "stage_timings_json": timings}
            if (
                c["ai_provider_mode"] != "disabled"
                and not c["model"]["declared_strict_local"]
            ):
                advance(tx, b, "WAITING_PRIVACY", **fields)
                return
            if c["mode"] != "static_only":
                advance(
                    tx,
                    b,
                    "WAITING_HUMAN",
                    plan_revision=1,
                    plan_digest=record_plan(tx, b, plan),
                    **fields,
                )
                return
            advance(tx, b, "REPORT_GENERATING", execution_scope="static_only", **fields)
        self.complete(bid)

    def complete(self, bid):
        with self.store.transaction(True) as tx:
            b = self.batch(tx, bid)
            if not b["cancel_requested"] and b["status"] == "REPORT_GENERATING":
                self.publish(tx, b)

    def cancel(self, bid, key, request):
        body = request.model_dump()
        with self.store.transaction(True) as tx:
            b = self.batch(tx, bid)
            if replay := self.replay(tx, 20, bid, key, body):
                return replay
            conflict(b["status"] in ACTIVE)
            if not b["cancel_requested"]:
                require(
                    b["version"] == request.expected_version,
                    "BATCH_VERSION_CONFLICT",
                    409,
                    "刷新批次",
                )
                advance(tx, b, b["status"], cancel_requested=True)
                for a in tx.rows(
                    "execution_attempts", batch_id=bid, exec_status="PENDING"
                ):
                    tx.update(
                        "execution_attempts",
                        {"id": a["id"], "exec_status": "PENDING"},
                        exec_status="CANCELLED",
                        finished_at=now(),
                    )
            result = self.receipt(
                tx,
                20,
                bid,
                key,
                body,
                {"batch_id": bid, "cancel_requested": True, "version": b["version"]},
                bid,
            )
        self.schedule(self.finish, bid)
        return result

    def finish(self, bid, failed=False):
        with self.store.transaction(True) as tx:
            b = self.batch(tx, bid)
            if b["status"] in FINAL or not (failed or b["cancel_requested"]):
                return
            settle_attempts(tx, b)
            status = "CANCELLED" if b["cancel_requested"] else "FAILED"
            advance(
                tx,
                b,
                status,
                finished_at=now(),
                error_summary="INPUT_OR_SCAN_FAILED" if status == "FAILED" else None,
            )

    def recover(self):
        with self.store.transaction() as tx:
            batches = [
                b
                for p in tx.rows("projects", workspace_id=self.workspace)
                for b in tx.rows("audit_batches", project_id=p["id"])
                if b["status"] in ACTIVE
            ]
        for b in batches:
            if b["cancel_requested"] or b["status"] == "DYNAMIC_TESTING":
                self.finish(b["id"], failed=True)
            elif b["status"] == "STATIC_SCANNING":
                self.schedule(self.scan, b["id"])
            elif b["status"] == "REPORT_GENERATING":
                self.schedule(self.complete, b["id"])

    def events(self, bid, cursor):
        with self.store.transaction() as tx:
            b = self.batch(tx, bid)
            events = tx.rows("batch_events", batch_id=bid)
            if cursor is None or not any(e["seq_id"] == cursor for e in events):
                seq = events[-1]["seq_id"] if events else 0
                rows = [
                    (
                        seq,
                        "snapshot",
                        {
                            "batch_id": bid,
                            "version": b["version"],
                            "status": b["status"],
                            "message": "当前批次",
                        },
                    )
                ]
            else:
                rows = [
                    (
                        e["seq_id"],
                        e["event_type"],
                        pick(e["payload_json"], "batch_id version status message"),
                    )
                    for e in events
                    if e["seq_id"] > cursor
                ]
            return rows, b["status"] in FINAL
