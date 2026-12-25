import asyncio
from collections import defaultdict
from time import monotonic

from devaudit.domain.assertions import matches
from devaudit.domain.evidence import primary_attempt, runtime_fields
from devaudit.domain.safety import conflict
from devaudit.domain.verdict import MATCH, blocking

from .base import now, uid
from .models import Models
from .plans import auth_for, check_policy, missing_roles, plan_digest, render_path
from .regression import LIMIT, proposal
from .reports import advance, event


def dynamic_evidence(b, case, attempt, scope, payload):
    build = b["build_manifest_json"]["build_consistency"]
    operation = f"{case['method']} {case['path']}"
    role = case["role"]
    payload = dict(
        payload,
        primary_attempt_id=attempt["id"] if attempt else None,
        operation=operation,
        role=role,
        build_consistency=build,
    )
    if build != MATCH:
        payload["code_location"] = None
    return dict(
        evidence_payload_json=payload,
        **runtime_fields(build, scope, operation, role),
    )


def reconcile_dynamic(tx, b, cases, attempts):
    """Combine original expectations across the role matrix, preserving static context."""
    last = {a["test_case_id"]: a for a in attempts if a["runner"] == "httpx"}
    boundary = [
        a
        for a in attempts
        if a["runner"] == "schemathesis"
        and a["exec_status"] in ("ASSERTION_FAILED", "PASSED")
        and (a["assertion_details_json"] or {}).get("engine") == "schemathesis"
    ]
    if b["input_snapshot_json"].get("teaching_pages") and boundary:
        failures = [
            a
            for a in boundary
            if a["actual_status"] == 500
            and a["assertion_details_json"]["sample"]["page"] in (0, -1)
        ]
        passed = len(boundary) == 3 and all(
            a["exec_status"] == "PASSED" for a in boundary
        )
        primary = (failures or boundary)[0]
        case = next(x for x in cases if x["id"] == primary["test_case_id"])
        tx.insert(
            "findings",
            id=uid(),
            batch_id=b["id"],
            checkpoint_id="CP-09",
            req_id="REQ-002",
            title="分页输入校验",
            category="impl_defect" if failures else "unverified",
            severity="High" if failures else "Info",
            is_blocking=bool(failures),
            verdict="fail_confirmed"
            if failures
            else "pass"
            if passed
            else "insufficient_evidence",
            evidence_source="dynamic_httpx",
            **dynamic_evidence(
                b,
                case,
                primary,
                "已批准教学分页契约",
                dict(
                    check="pagination", runner="schemathesis", test_case_id=case["id"]
                ),
            ),
            path_valid=True,
            evidence_support="supported_by_fact",
            evidence_verified=bool(failures or passed),
            next_action="核对分页输入校验",
            created_at=now(),
        )
    elif boundary:
        param_groups = defaultdict(list)
        for a in boundary:
            sample = (a["assertion_details_json"] or {}).get("sample") or {}
            if sample.get("param") is not None and sample.get("value") is not None:
                param_groups[(a["test_case_id"], sample["param"])].append(a)
        for (cid, pname), group in param_groups.items():
            failures = [
                a
                for a in group
                if (a["actual_status"] or 0) >= 500
                and a["assertion_details_json"]["sample"]["value"]
                < a["assertion_details_json"]["sample"]["minimum"]
            ]
            if not failures:
                continue
            primary = failures[0]
            case = next(x for x in cases if x["id"] == cid)
            req_id = (
                case["source_ref"].split(":")[0]
                if case["source_ref"].startswith("REQ-")
                else None
            )
            tx.insert(
                "findings",
                id=uid(),
                batch_id=b["id"],
                checkpoint_id=f"{case['source_ref']}:boundary:{pname}",
                req_id=req_id,
                title="分页输入校验" if pname == "page" else f"查询参数 {pname} 边界校验",
                category="impl_defect",
                severity="High",
                is_blocking=True,
                verdict="fail_confirmed",
                evidence_source="dynamic_httpx",
                **dynamic_evidence(
                    b,
                    case,
                    primary,
                    "已批准只读边界契约",
                    dict(
                        check="pagination" if pname == "page" else "boundary",
                        runner="schemathesis",
                        test_case_id=case["id"],
                        param=pname,
                    ),
                ),
                path_valid=True,
                evidence_support="supported_by_fact",
                evidence_verified=True,
                next_action="核对查询参数边界校验",
                created_at=now(),
            )
    groups = defaultdict(list)
    for case in cases:
        groups[case["source_ref"]].append(case)
    for source, rows in groups.items():
        if ":write:" not in source:
            continue
        for case in rows:
            result = last.get(case["id"], {})
            checks = result.get("assertion_details_json")
            if not checks:
                continue
            passed = checks["original_passed"] and result["exec_status"] == "PASSED"
            failed = (
                not checks["original_passed"] and 200 <= result["actual_status"] < 300
            )
            tx.insert(
                "findings",
                id=uid(),
                batch_id=b["id"],
                checkpoint_id=source,
                req_id=source.split(":")[0],
                title="写操作核对 · " + case["role"],
                category="impl_defect" if failed else "unverified",
                severity="High" if not passed else "Info",
                is_blocking=not passed,
                verdict="pass"
                if passed
                else "fail_confirmed"
                if failed
                else "needs_human_review",
                evidence_source="dynamic_httpx",
                **dynamic_evidence(
                    b,
                    case,
                    result,
                    "本批写操作原预期仅验证 HTTP 状态码",
                    {"test_case_id": case["id"]},
                ),
                path_valid=True,
                evidence_support="supported_by_fact",
                evidence_verified=True,
                next_action="核对报文",
                created_at=now(),
            )
    for f in tx.rows("findings", batch_id=b["id"]):
        rows = groups.get(f["checkpoint_id"])
        if not rows or f["evidence_payload_json"].get("check") != "access":
            continue
        records = [last.get(case["id"], {}) for case in rows]
        checks = [a.get("assertion_details_json") or {} for a in records]
        violations = [
            a
            for x, a in zip(checks, records)
            if x.get("original_passed") is False
            and a["actual_status"] != 401
            and (
                200 <= a["actual_status"] < 300
                or a["actual_status"] == 403
                and not any(row["param_state"] == "provided_unverified" for row in rows)
            )
        ]
        violation = bool(violations)
        passed = all(x.get("original_passed") for x in checks)
        if violation:
            verdict, title, category = (
                "fail_confirmed",
                "实跑与原访问要求不符",
                "impl_defect",
            )
        elif passed:
            verdict, title, category = "pass", "本批角色与样本验证通过", "unverified"
        else:
            verdict, title, category = (
                "insufficient_evidence",
                "缺角色、样本或可靠执行结果",
                "unverified",
            )
        if passed and any(row.get("exec_status") == "PASSED_CUSTOM" for row in records):
            passed = False
            verdict, title, category = (
                "needs_human_review",
                "自定义断言通过，须复核原要求",
                "unverified",
            )
        severity = "Info" if passed else "High"
        scope = "本批冻结版本、角色和样本；原预期仅验证 HTTP 状态码"
        if any(a.get("exec_status") == "PASSED_CUSTOM" for a in records):
            scope += "；自定义断言通过不替代原需求"
        # A custom-only failure or an unexpected 401 must not displace the
        # observation that actually satisfied the original violation predicate.
        if violation:
            candidates = violations
        elif passed:
            candidates = records
        elif verdict == "needs_human_review":
            candidates = [a for a in records if a["exec_status"] == "PASSED_CUSTOM"]
        else:
            candidates = [
                a
                for a, check in zip(records, checks)
                if a and not check.get("original_passed")
            ]
        payload = f["evidence_payload_json"]
        primary = primary_attempt(candidates, {})
        if primary:
            case = next(r for r in rows if r["id"] == primary["test_case_id"])
        else:
            case = min(
                (r for r in rows if r["id"] not in last), key=lambda r: r["role"]
            )
        tx.update(
            "findings",
            {"id": f["id"]},
            verdict=verdict,
            title=title,
            category=category,
            severity=severity,
            evidence_source="dynamic_httpx",
            **dynamic_evidence(b, case, primary, scope, payload),
            is_blocking=not passed
            and blocking(
                b["input_snapshot_json"]["blocking_policy"],
                severity,
                category,
                not violation,
            ),
            evidence_support="supported_by_fact"
            if passed or violation
            else "unverified_semantic",
            evidence_verified=bool(
                f["path_valid"]
                and f["symbol_aligned"] is not False
                and (passed or violation)
            ),
            next_action="核对报文" if not passed else "保留依据",
        )


def verdict_for(case, status, content_type, raw):
    body = raw.decode("utf8", errors="replace")
    original = case["original_expected_json"]
    custom = case["custom_expected_json"]
    expected = custom or original
    passed = matches(expected, status, content_type, body)
    original_ok = matches(original, status, content_type, body)
    unexpected = (
        case["role"] != "anonymous"
        and status == 401
        and 401 not in expected["expected_statuses"]
    )
    scope = "仅验证 HTTP 状态码" if len(expected) == 1 else "状态码及已声明响应断言"
    return dict(
        actual_status=status,
        exec_status=("PASSED_CUSTOM" if custom else "PASSED")
        if passed
        else "ASSERTION_FAILED",
        sanitized_response_json={
            "status": status,
            "content_type": content_type.partition(";")[0],
            "body": raw,
        },
        assertion_details_json=dict(
            original_passed=original_ok,
            passed=passed,
            unexpected_401=unexpected,
            original_expected=original,
            custom_expected=custom,
            evidence_scope=scope,
        ),
    )


class Execution(Models):
    def validate_approval(self, tx, b):
        bid = b["id"]
        cases = tx.rows("test_cases", batch_id=bid)
        c = b["input_snapshot_json"]
        a = tx.get(
            "approval_records",
            batch_id=bid,
            action="run_dynamic",
            plan_revision=b["plan_revision"],
        )
        selected = {x["id"]: x for x in cases if x["selected"]}
        conflict(
            b["execution_scope"] == "dynamic"
            and plan_digest(b, cases) == a["plan_digest"] == b["plan_digest"]
            and a["target_base_url"] == c["target_base_url"]
            and a["environment"] == c["environment"]
            and set(selected) == set(a["approved_case_ids_json"])
        )
        check_policy(b, selected.values(), a["confirm_mutating"])
        records = [
            r for r in tx.rows("execution_attempts", batch_id=bid) if r["approval_id"]
        ]
        regular = [r for r in records if r["runner"] == "httpx"]
        extra = [r for r in records if r["runner"] == "schemathesis"]
        conflict(
            len(records) == len(regular) + len(extra)
            and len(regular) == len(selected)
            and {r["test_case_id"] for r in regular} == selected.keys()
        )
        runtime = b["runtime_json"] or {}
        if extra or runtime.get("fuzz_plan", {}).get("enabled"):
            plan = proposal(b, cases, True)
            conflict(
                len(records) <= LIMIT
                and runtime["approved_plans"][a["id"]] == runtime["fuzz_plan"] == plan
            )
            conflict(
                [r["test_case_id"] for r in extra]
                == [s["case_id"] for s in plan["samples"]]
            )
            for row, sample in zip(extra, plan["samples"]):
                if row["exec_status"] == "PENDING":
                    conflict(row["assertion_details_json"] == dict(sample=sample))
                conflict(not row["is_mutating"] and row["role"] == sample["role"])
        for row in records:
            case = selected[row["test_case_id"]]
            conflict(
                row["approval_id"] == a["id"]
                and row["role"] == case["role"]
                and row["is_mutating"] == case["is_mutating"]
            )
            if row["exec_status"] == "PENDING":
                conflict(not row["dispatched_at"])
        return selected, records

    def execute(self, bid):
        start = monotonic()
        with self.store.transaction() as tx:
            b = self.batch(tx, bid)
            if b["cancel_requested"] or b["status"] != "DYNAMIC_TESTING":
                return
            cases, records = self.validate_approval(tx, b)
            pending = [
                cases[a["test_case_id"]]
                for a in records
                if a["exec_status"] == "PENDING"
            ]
            if missing_roles(self, b, pending):
                return
        asyncio.run(self.run_roles(bid, sorted({case["role"] for case in pending})))
        with self.store.transaction(True) as tx:
            b = self.batch(tx, bid)
            if b["cancel_requested"] or b["status"] != "DYNAMIC_TESTING":
                return
            records = tx.rows("execution_attempts", batch_id=bid)
            if any(a["exec_status"] in {"DISPATCHING", "PENDING"} for a in records):
                return
            reconcile_dynamic(tx, b, tx.rows("test_cases", batch_id=bid), records)
            advance(
                tx,
                b,
                "REPORT_GENERATING",
                stage_timings_json=b["stage_timings_json"]
                | {"dynamic_ms": int((monotonic() - start) * 1000)},
            )

    async def run_roles(self, bid, roles):
        async with asyncio.TaskGroup() as tasks:
            for role in roles:
                tasks.create_task(self.run_role(bid, role))

    def claim_target(self, bid, role):
        with self.store.transaction(True) as tx:
            b = self.batch(tx, bid)
            if b["cancel_requested"] or b["status"] != "DYNAMIC_TESTING":
                return
            records = tx.rows("execution_attempts", batch_id=bid, role=role)
            if any(a["exec_status"] == "DISPATCHING" for a in records):
                return
            row = next((a for a in records if a["exec_status"] == "PENDING"), None)
            if not row:
                return
            case = tx.get("test_cases", batch_id=bid, id=row["test_case_id"])
            if row["runner"] == "schemathesis":
                self.validate_approval(tx, b)
                if b["input_snapshot_json"].get("teaching_pages"):
                    conflict(
                        self.teaching_url == b["input_snapshot_json"]["target_base_url"]
                    )
            if missing_roles(self, b, [case]):
                return
            tx.update(
                "execution_attempts",
                {"id": row["id"], "exec_status": "PENDING", "dispatched_at": None},
                exec_status="DISPATCHING",
                dispatched_at=now(),
            )
            return b, row, case

    async def run_role(self, bid, role):
        while claim := self.claim_target(bid, role):
            b, row, case = claim
            auth = auth_for(b, role)
            path = render_path(case)
            start = monotonic()
            try:
                key = (
                    self.vault.get(
                        ("target", self.workspace, b["project_id"], role),
                        auth["secret_ref"],
                    )
                    if auth
                    else None
                )
                extra = row["runner"] == "schemathesis"
                if extra:
                    sample = row["assertion_details_json"]["sample"]
                    case = case | dict(
                        original_expected_json={"expected_statuses": sample["expected"]}
                    )
                    if (
                        sample.get("param") is not None
                        and sample.get("value") is not None
                    ):
                        path += "?" + sample["param"] + "=" + str(sample["value"])
                    elif sample.get("page") is not None:
                        path += "?page=" + str(sample["page"])
                response = await self.transport.target(
                    b["input_snapshot_json"]["target_base_url"], case, path, auth, key
                )
                result = verdict_for(case, *response)
                if extra:
                    actual = self.transport.contract_status(
                        case["method"], path, response[0], sample["expected"]
                    )
                    conflict(
                        actual == result["assertion_details_json"]["original_passed"]
                    )
                    result["assertion_details_json"].update(
                        sample=sample, engine="schemathesis"
                    )
            except Exception:
                result = dict(
                    exec_status="UNKNOWN_OUTCOME"
                    if row["is_mutating"]
                    else "NETWORK_ERROR",
                    error_code="NETWORK_ERROR",
                )
            result.update(
                sanitized_request_json=dict(
                    method=case["method"], path=path.partition("?")[0]
                ),
                duration_ms=int((monotonic() - start) * 1000),
            )
            self.save_result(bid, row, result)

    def save_result(self, bid, row, result):
        with self.store.transaction(True) as tx:
            b = self.batch(tx, bid)
            if b["status"] != "DYNAMIC_TESTING" or not tx.rows(
                "execution_attempts", id=row["id"], exec_status="DISPATCHING"
            ):
                return
            tx.update(
                "execution_attempts",
                {"id": row["id"], "exec_status": "DISPATCHING"},
                finished_at=now(),
                **result,
            )
            if result["exec_status"] == "UNKNOWN_OUTCOME":
                settle_attempts(tx, b, interrupt=False)
            streak = 0
            rows = tx.rows("execution_attempts", batch_id=bid, role=row["role"])
            for attempt in rows:
                if attempt["dispatched_at"]:
                    details = attempt["assertion_details_json"] or {}
                    streak = streak + 1 if details.get("unexpected_401") else 0
            if streak >= self.threshold:
                for attempt in rows:
                    if attempt["exec_status"] == "PENDING":
                        tx.update(
                            "execution_attempts",
                            {"id": attempt["id"], "exec_status": "PENDING"},
                            exec_status="CIRCUIT_BROKEN",
                            finished_at=now(),
                            error_code="UNEXPECTED_401",
                        )
                event(tx, b, "warning", "连续非预期 401，停止该角色后续执行")


def settle_attempts(tx, b, *, interrupt=True, cancel=True):
    """Record the uncertainty of each interrupted attempt."""
    bid = b["id"]
    linked = {
        x["evidence_payload_json"].get("attempt_id")
        for x in tx.rows("findings", batch_id=bid)
    }
    for attempt in tx.rows("execution_attempts", batch_id=bid):
        aid = attempt["id"]
        status = attempt["exec_status"]
        if interrupt and (status == "DISPATCHING" or cancel and status == "PENDING"):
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
                **dynamic_evidence(
                    b,
                    case,
                    attempt,
                    "仅确认派发记录，未确认目标结果",
                    {"attempt_id": aid, "test_case_id": case["id"]},
                ),
                path_valid=True,
                evidence_support="unverified_semantic",
                evidence_verified=True,
                next_action="线下核对，禁止重发",
                created_at=now(),
            )
