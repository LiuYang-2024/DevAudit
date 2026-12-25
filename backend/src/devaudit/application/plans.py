import re
from datetime import datetime
from urllib.parse import quote

from devaudit.domain.safety import canonical, conflict, digest, require

from .base import now, pick, uid
from .regression import proposal, summary
from .reports import Reports, advance
from .schema import READ


def risk(case):
    return (
        case["method"] not in READ
        or ":write:" in case["source_ref"]
        or case["is_mutating"]
    )


def plan_digest(b, cases):
    policy = pick(
        b["input_snapshot_json"],
        "mode environment target_base_url allowed_methods auth_profiles strict_offline blocking_policy",
    )
    value = [policy, sorted(cases, key=lambda x: x["id"])]
    extension = (b["runtime_json"] or {}).get("fuzz_plan", {})
    if extension.get("enabled"):
        value.append(extension)
    return digest(value)


def render_path(case):
    path = case["path"]
    require(
        path.startswith("/")
        and not path.startswith("//")
        and not re.search(r"[\s\\?#%\x00-\x1f]", path)
    )
    require(".." not in path.split("/") and "." not in path.split("/"))

    def substitute(match):
        value = case["path_params_json"][match[1]]
        require(value not in {".", ".."} and not re.search(r"[\\/%?#\x00-\x1f]", value))
        return quote(value, safe="")

    result = re.sub(r"{([^}:]+)(?::[^}]+)?}", substitute, path)
    require("{" not in result and "}" not in result)
    return result


def view_case(case):
    result = pick(
        case,
        "method path role selected param_state override_reason overridden_at overridden_by linked_req_version overrides_requirement_expectation",
    )
    result.update(case_id=case["id"], is_mutating=risk(case))
    for name in (
        "path_params",
        "original_expected",
        "custom_expected",
        "request_template",
    ):
        result[name] = case.get(name + "_json")
    return result


def exportable(tx, b):
    if (
        b["cancel_requested"]
        or b["status"] not in {"WAITING_HUMAN", "REPORT_READY"}
        or not b["plan_digest"]
    ):
        return [], "当前阶段不允许导出"
    c = b["input_snapshot_json"]
    cases = tx.rows("test_cases", batch_id=b["id"])
    if plan_digest(b, cases) != b["plan_digest"]:
        return [], "计划已变化"
    ids = set()
    for a in tx.rows(
        "approval_records",
        batch_id=b["id"],
        plan_revision=b["plan_revision"],
        plan_digest=b["plan_digest"],
    ):
        if (
            a["action"] in {"readonly_export", "run_dynamic"}
            and a["environment"] == c["environment"]
            and a["target_base_url"] == c["target_base_url"]
        ):
            ids.update(a["approved_case_ids_json"])
    current = tx.get("project_inputs", project_id=b["project_id"])
    allowed = set(c["allowed_methods"]) & set(current["allowed_methods_json"])
    rows = [
        case
        for case in cases
        if case["selected"]
        and case["id"] in ids
        and not risk(case)
        and case["method"] in allowed
        and case["param_state"] != "missing"
    ]
    return rows, None if rows else "没有已批准的只读用例"


def export_state(tx, b):
    rows, reason = exportable(tx, b)
    return dict(readonly_export_eligible=bool(rows), export_ineligible_reason=reason)


def auth_for(b, role):
    return next(
        (a for a in b["input_snapshot_json"]["auth_profiles"] if a["role"] == role),
        None,
    )


def missing_roles(service, b, cases):
    missing = set()
    for case in cases:
        role = case["role"]
        auth = auth_for(b, role)
        if auth and not service.vault.owns(
            ("target", service.workspace, b["project_id"], role), auth["secret_ref"]
        ):
            missing.add(role)
    return sorted(missing)


def approve(tx, b, action, ids, confirmed=False):
    aid = uid()
    tx.insert(
        "approval_records",
        id=aid,
        batch_id=b["id"],
        action=action,
        **pick(b, "plan_revision plan_digest"),
        **pick(b["input_snapshot_json"], "environment target_base_url"),
        approved_case_ids_json=ids,
        confirm_mutating=confirmed,
        approved_at=now(),
    )
    return aid


def check_version(b, request):
    require(
        b["version"] == request.expected_version,
        "BATCH_VERSION_CONFLICT",
        409,
        "刷新批次",
    )


def check_policy(b, selected, confirmed):
    c = b["input_snapshot_json"]
    require(c["mode"] != "static_only" and selected)
    for case in selected:
        require(
            case["method"] in c["allowed_methods"]
            and not (risk(case) and c["environment"] == "prod"),
            "PROJECT_POLICY_VIOLATION",
            400,
            "当前项目禁止该操作",
        )
        require(
            not risk(case) or confirmed,
            "MUTATING_CONFIRM_REQUIRED",
            400,
            "请二次确认写操作",
        )
        require(case["param_state"] != "missing" and not case["request_template_json"])
        require(
            case["role"] == "anonymous" or auth_for(b, case["role"]),
            "PROJECT_POLICY_VIOLATION",
        )
        render_path(case)


def edit_case(case, item):
    names = set(re.findall(r"{([^}:]+)(?::[^}]+)?}", case["path"]))
    params = item.path_params
    require(params.keys() <= names)
    state = (
        "not_applicable"
        if not names
        else "provided_unverified"
        if names == params.keys()
        else "missing"
    )
    if (
        case["param_state"] == "verified_precondition"
        and params == case["path_params_json"]
    ):
        state = "verified_precondition"
    custom = (
        item.custom_expected.model_dump(exclude_none=True)
        if item.custom_expected
        else None
    )
    if custom == case["original_expected_json"]:
        custom = None
    require(not custom or item.override_reason)
    changed = (
        custom != case["custom_expected_json"]
        or item.override_reason != case["override_reason"]
    )
    fields = dict(
        path_params_json=params,
        param_state=state,
        selected=item.selected,
        is_mutating=risk(case),
        custom_expected_json=custom,
        override_reason=item.override_reason if custom else None,
        overridden_at=(now() if changed else case["overridden_at"]) if custom else None,
        overridden_by="local_admin" if custom else None,
        overrides_requirement_expectation=bool(custom),
    )
    require(not item.selected or state != "missing")
    if state != "missing":
        render_path(case | fields)
    fields["yaml_raw"] = canonical(view_case(case | fields))
    return fields


class Plans(Reports):
    def plan(self, tx, b):
        conflict(
            b["plan_revision"] and b["status"] in {"WAITING_HUMAN", "REPORT_READY"}
        )
        rows = tx.rows("test_cases", batch_id=b["id"])
        return dict(
            batch_id=b["id"],
            **pick(b, "version plan_revision plan_digest"),
            fuzz=summary(b, rows),
            cases=[view_case(row) | {"yaml_raw": row["yaml_raw"]} for row in rows],
            **export_state(tx, b),
        )

    def gate(self, bid, key, op, request):
        body = request.model_dump()
        for name in ("fuzz_enabled", "confirm_fuzz"):
            if not body.get(name):
                body.pop(name, None)
        # Validation is repeated under BEGIN IMMEDIATE, after replay lookup.
        for write in (False, True):
            with self.store.transaction(write) as tx:
                b = self.batch(tx, bid)
                if replay := self.replay(tx, op, bid, key, body):
                    return replay
                conflict(
                    not b["cancel_requested"]
                    and b["status"]
                    == ("WAITING_PRIVACY" if op == 17 else "WAITING_HUMAN")
                )
                if op == 17:
                    self.consent(tx, b, request, write)
                elif op == 26 and request.action == "static_only_report":
                    require(not request.confirm_fuzz, "PLAN_MODIFIED", 409)
                    check_version(b, request)
                    if write:
                        approve(tx, b, request.action, [])
                        self.leave_human(tx, b, "REPORT_GENERATING", "static_only")
                else:
                    self.update_plan(tx, b, op, request, write)
                if write:
                    result = self.receipt(
                        tx, op, bid, key, body, self.view_batch(tx, b), bid
                    )
        if op != 25:
            self.schedule(self.drive, bid)
        return result

    def leave_human(self, tx, b, status, scope):
        events = tx.rows("batch_events", batch_id=b["id"], event_type="stage")
        entered = next(
            row for row in events if row["payload_json"]["status"] == "WAITING_HUMAN"
        )
        waited = datetime.fromisoformat(now()) - datetime.fromisoformat(
            entered["created_at"]
        )
        advance(
            tx,
            b,
            status,
            execution_scope=scope,
            stage_timings_json=b["stage_timings_json"]
            | {"human_wait_ms": int(waited.total_seconds() * 1000)},
        )

    def update_plan(self, tx, b, op, request, write):
        bid = b["id"]
        cases = tx.rows("test_cases", batch_id=bid)
        require(
            request.expected_plan_revision == b["plan_revision"]
            and (op == 25 or request.plan_digest == b["plan_digest"])
            and plan_digest(b, cases) == b["plan_digest"],
            "PLAN_MODIFIED",
            409,
            "计划已变化，请刷新",
        )
        if op == 25:
            edits = {item.case_id: item for item in request.cases}
            require(
                len(edits) == len(request.cases)
                and edits.keys() == {row["id"] for row in cases}
            )
            for case in cases:
                fields = edit_case(case, edits[case["id"]])
                if case["role"] != "anonymous" and not auth_for(b, case["role"]):
                    fields["selected"] = False
                    fields["yaml_raw"] = canonical(view_case(case | fields))
                case.update(fields)
                if write:
                    tx.update(
                        "test_cases", {"id": case["id"], "batch_id": bid}, **fields
                    )
                    if fields["param_state"] == "missing":
                        previous = tx.rows(
                            "execution_attempts", test_case_id=case["id"]
                        )
                        if (
                            not previous
                            or previous[-1]["exec_status"] != "SKIPPED_MISSING_PARAM"
                        ):
                            tx.insert(
                                "execution_attempts",
                                id=uid(),
                                batch_id=bid,
                                test_case_id=case["id"],
                                attempt_no=len(previous) + 1,
                                runner="httpx",
                                role=case["role"],
                                is_mutating=risk(case),
                                exec_status="SKIPPED_MISSING_PARAM",
                                finished_at=now(),
                            )
            extension = proposal(b, cases, request.fuzz_enabled)
            if write:
                b["runtime_json"] = (b["runtime_json"] or {}) | dict(
                    fuzz_plan=extension
                )
                advance(
                    tx,
                    b,
                    "WAITING_HUMAN",
                    runtime_json=b["runtime_json"],
                    plan_revision=b["plan_revision"] + 1,
                    plan_digest=plan_digest(b, cases),
                )
                if request.confirm_readonly_export:
                    approve(
                        tx,
                        b,
                        "readonly_export",
                        [
                            x["id"]
                            for x in cases
                            if x["selected"]
                            and not risk(x)
                            and x["param_state"] != "missing"
                        ],
                    )
            return
        check_version(b, request)
        selected = [c for c in cases if c["selected"]]
        extension = (b["runtime_json"] or {}).get("fuzz_plan", {})
        require(
            request.confirm_fuzz == extension.get("enabled", False),
            "PLAN_MODIFIED",
            409,
        )
        if request.confirm_fuzz:
            require(extension == proposal(b, cases, True), "PROJECT_POLICY_VIOLATION")
            require(not any(risk(x) for x in selected), "PROJECT_POLICY_VIOLATION")
        check_policy(b, selected, request.confirm_mutating)
        missing = missing_roles(self, b, selected)
        require(
            not missing,
            "SECRET_REAUTH_REQUIRED",
            409,
            "请补角色凭证",
            scope="target",
            roles=missing,
        )
        if not write:
            return
        aid = approve(
            tx, b, request.action, [x["id"] for x in selected], request.confirm_mutating
        )
        for case in selected:
            prior = tx.rows("execution_attempts", test_case_id=case["id"])
            conflict(all(a["exec_status"].startswith("SKIPPED_") for a in prior))
            tx.insert(
                "execution_attempts",
                id=uid(),
                batch_id=bid,
                test_case_id=case["id"],
                approval_id=aid,
                attempt_no=len(prior) + 1,
                runner="httpx",
                role=case["role"],
                is_mutating=risk(case),
                exec_status="PENDING",
            )
        if request.confirm_fuzz:
            runtime = b["runtime_json"]
            runtime.setdefault("approved_plans", {})[aid] = extension
            tx.update("audit_batches", {"id": bid}, runtime_json=runtime)
            for sample in extension["samples"]:
                cid = sample["case_id"]
                tx.insert(
                    "execution_attempts",
                    id=uid(),
                    batch_id=bid,
                    test_case_id=cid,
                    approval_id=aid,
                    attempt_no=1 + len(tx.rows("execution_attempts", test_case_id=cid)),
                    runner="schemathesis",
                    role=sample["role"],
                    is_mutating=False,
                    exec_status="PENDING",
                    assertion_details_json={"sample": sample},
                )
        self.leave_human(tx, b, "DYNAMIC_TESTING", "dynamic")

    def suite(self, tx, b):
        rows, _ = exportable(tx, b)
        conflict(rows)
        cases = []
        roles = {}
        for case in rows:
            role = case["role"]
            auth = auth_for(b, role)
            env = name = None
            prefix = ""
            if role != "anonymous":
                conflict(auth)
                var = re.sub(r"[^A-Z0-9_]", "_", role.upper())
                if var in roles and roles[var] != role:
                    var += "_" + digest(role)[:12]
                roles[var] = role
                env = "${ENV_" + var + "}"
                name = {"bearer": "Authorization", "cookie": "Cookie"}.get(
                    auth["type"], auth["header_name"]
                )
                prefix = "Bearer " if auth["type"] == "bearer" else ""
            cases.append(
                dict(
                    case_id=case["id"],
                    method=case["method"],
                    url=b["input_snapshot_json"]["target_base_url"] + render_path(case),
                    env=env,
                    name=name,
                    prefix=prefix,
                    expected=case["custom_expected_json"]
                    or case["original_expected_json"],
                )
            )
        return dict(
            cases=cases,
            case_ids=[x["case_id"] for x in cases],
            env=sorted({x["env"] for x in cases if x["env"]}),
        )
