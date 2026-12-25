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


MAX_E2E_PROBES = 10


def _slug(path):
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", path.strip("/")) or "root"
    return cleaned[:48]


def build_e2e_plan(service, c):
    e2e_cfg = c.get("e2e_config") or {}
    if not e2e_cfg.get("enabled"):
        return None
    probe_info = (
        service.e2e_runner.probe()
        if getattr(service, "e2e_runner", None)
        else {"available": False, "reason": "E2E 执行器未配置", "browser": None}
    )
    target_url = (c.get("frontend_url") or c.get("base_url") or "").rstrip("/")
    probes = []
    seen_ids = set()
    login_flow = e2e_cfg.get("login_flow")
    if login_flow:
        role = login_flow["role"]
        pid = f"e2e_login_{_slug(role)}"
        seen_ids.add(pid)
        probes.append(
            {
                "probe_id": pid,
                "kind": "login_check",
                "label": f"登录主流程验证（{role}）",
                "path": login_flow["login_path"],
                "role": role,
                "account_label": login_flow["account_label"],
                "username_selector": login_flow["username_selector"],
                "pass_field_selector": login_flow["pass_field_selector"],
                "submit_selector": login_flow["submit_selector"],
                "success_path_prefix": login_flow["success_path_prefix"],
                "is_mutating": False,
                "selected": False,
            }
        )
    for rt in e2e_cfg.get("routes") or []:
        if len(probes) >= MAX_E2E_PROBES:
            break
        role = rt.get("role") or "anonymous"
        base_id = f"e2e_route_{_slug(rt['path'])}"
        pid = base_id
        idx = 2
        while pid in seen_ids:
            pid = f"{base_id}_{idx}"
            idx += 1
        seen_ids.add(pid)
        probes.append(
            {
                "probe_id": pid,
                "kind": "route_render",
                "label": f"{rt['label']}（{role}）",
                "path": rt["path"],
                "role": role,
                "requires_auth": bool(rt.get("requires_auth", False)),
                "expected_text": rt.get("expected_text"),
                "is_mutating": False,
                "selected": False,
            }
        )
    plan = {
        "available": bool(probe_info.get("available")),
        "enabled": False,
        "target_url": target_url,
        "max_probes": MAX_E2E_PROBES,
        "reason": probe_info.get("reason"),
        "probes": probes,
    }
    plan["e2e_digest"] = digest(
        {
            "target_url": target_url,
            "enabled": False,
            "probes": [
                pick(p, "probe_id kind path role is_mutating selected") for p in probes
            ],
        }
    )
    return plan


def e2e_summary(e2e_plan):
    if not e2e_plan:
        return None
    return {
        "available": bool(e2e_plan.get("available")),
        "enabled": bool(e2e_plan.get("enabled")),
        "target_url": e2e_plan.get("target_url"),
        "max_probes": int(e2e_plan.get("max_probes", MAX_E2E_PROBES)),
        "e2e_digest": e2e_plan.get("e2e_digest"),
        "reason": e2e_plan.get("reason"),
        "probes": [
            pick(p, "probe_id kind label path role is_mutating selected")
            for p in (e2e_plan.get("probes") or [])
        ],
    }


def missing_roles_e2e(service, b, e2e_plan):
    if not e2e_plan or not e2e_plan.get("enabled"):
        return []
    missing = set()
    for p in e2e_plan.get("probes") or []:
        if not p.get("selected"):
            continue
        role = p.get("role")
        if not role or role == "anonymous":
            continue
        auth = auth_for(b, role)
        if auth and not service.vault.owns(
            ("target", service.workspace, b["project_id"], role), auth["secret_ref"]
        ):
            missing.add(role)
    return sorted(missing)


def plan_digest(b, cases):
    policy = pick(
        b["input_snapshot_json"],
        "mode environment target_base_url allowed_methods auth_profiles strict_offline blocking_policy",
    )
    if b["input_snapshot_json"].get("blackbox_policy"):
        policy["blackbox_policy"] = b["input_snapshot_json"]["blackbox_policy"]
    value = [policy, sorted(cases, key=lambda x: x["id"])]
    runtime = b["runtime_json"] or {}
    extension = runtime.get("fuzz_plan", {})
    if extension.get("enabled"):
        value.append(extension)
    e2e_plan = runtime.get("e2e_plan") or {}
    if e2e_plan.get("enabled"):
        value.append({"e2e_plan": e2e_plan})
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
        runtime = b["runtime_json"] or {}
        result = dict(
            batch_id=b["id"],
            **pick(b, "version plan_revision plan_digest"),
            fuzz=summary(b, rows),
            cases=[view_case(row) | {"yaml_raw": row["yaml_raw"]} for row in rows],
            **export_state(tx, b),
        )
        if runtime.get("e2e_plan") is not None:
            result["e2e"] = e2e_summary(runtime["e2e_plan"])
        return result

    def gate(self, bid, key, op, request):
        body = request.model_dump()
        for name in ("fuzz_enabled", "confirm_fuzz", "e2e_enabled", "confirm_e2e"):
            if not body.get(name):
                body.pop(name, None)
        if body.get("e2e_probe_ids") is None:
            body.pop("e2e_probe_ids", None)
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
                    require(
                        not request.confirm_fuzz and not request.confirm_e2e,
                        "PLAN_MODIFIED",
                        409,
                    )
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
            runtime = dict(b["runtime_json"] or {})
            e2e_plan = runtime.get("e2e_plan")
            if request.e2e_enabled:
                require(
                    e2e_plan is not None and e2e_plan.get("available"),
                    "PROJECT_POLICY_VIOLATION",
                    400,
                    "当前环境或项目未启用可用 Playwright E2E 能力",
                )
                probes = [dict(p) for p in (e2e_plan.get("probes") or [])]
                require(1 <= len(probes) <= MAX_E2E_PROBES, "PROJECT_POLICY_VIOLATION")
                valid_ids = {p["probe_id"] for p in probes}
                if request.e2e_probe_ids is not None:
                    require(
                        bool(request.e2e_probe_ids)
                        and set(request.e2e_probe_ids) <= valid_ids
                        and len(request.e2e_probe_ids)
                        == len(set(request.e2e_probe_ids)),
                        "INVALID_INPUT",
                        400,
                        "E2E 探针列表无效",
                    )
                    chosen_ids = set(request.e2e_probe_ids)
                else:
                    chosen_ids = valid_ids
                for p in probes:
                    require(not p.get("is_mutating"), "PROJECT_POLICY_VIOLATION")
                    p["selected"] = p["probe_id"] in chosen_ids
                updated_e2e = dict(e2e_plan, enabled=True, probes=probes)
                updated_e2e["e2e_digest"] = digest(
                    {
                        "target_url": updated_e2e["target_url"],
                        "enabled": True,
                        "probes": [
                            pick(p, "probe_id kind path role is_mutating selected")
                            for p in probes
                        ],
                    }
                )
                runtime["e2e_plan"] = updated_e2e
            elif e2e_plan is not None:
                probes = [
                    dict(p, selected=False) for p in (e2e_plan.get("probes") or [])
                ]
                updated_e2e = dict(e2e_plan, enabled=False, probes=probes)
                updated_e2e["e2e_digest"] = digest(
                    {
                        "target_url": updated_e2e["target_url"],
                        "enabled": False,
                        "probes": [
                            pick(p, "probe_id kind path role is_mutating selected")
                            for p in probes
                        ],
                    }
                )
                runtime["e2e_plan"] = updated_e2e
            if write:
                runtime["fuzz_plan"] = extension
                b["runtime_json"] = runtime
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
        runtime = b["runtime_json"] or {}
        extension = runtime.get("fuzz_plan", {})
        e2e_plan = runtime.get("e2e_plan") or {}
        require(
            request.confirm_fuzz == extension.get("enabled", False),
            "PLAN_MODIFIED",
            409,
        )
        require(
            request.confirm_e2e == bool(e2e_plan.get("enabled", False)),
            "PLAN_MODIFIED",
            409,
        )
        if request.confirm_fuzz:
            require(extension == proposal(b, cases, True), "PROJECT_POLICY_VIOLATION")
            require(not any(risk(x) for x in selected), "PROJECT_POLICY_VIOLATION")
        selected_e2e = [p for p in (e2e_plan.get("probes") or []) if p.get("selected")]
        if request.confirm_e2e:
            require(
                e2e_plan.get("available")
                and 1 <= len(selected_e2e) <= MAX_E2E_PROBES
                and not any(p.get("is_mutating") for p in selected_e2e),
                "PROJECT_POLICY_VIOLATION",
            )
        check_policy(b, selected, request.confirm_mutating)
        missing = sorted(
            set(missing_roles(self, b, selected))
            | set(missing_roles_e2e(self, b, e2e_plan) if request.confirm_e2e else [])
        )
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
            runtime = dict(b["runtime_json"] or {})
            runtime.setdefault("approved_plans", {})[aid] = extension
            b["runtime_json"] = runtime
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
        if request.confirm_e2e:
            runtime = dict(b["runtime_json"] or {})
            runtime.setdefault("approved_e2e_plans", {})[aid] = e2e_plan
            b["runtime_json"] = runtime
            tx.update("audit_batches", {"id": bid}, runtime_json=runtime)
            anchor_cid = selected[0]["id"]
            for probe in selected_e2e:
                tx.insert(
                    "execution_attempts",
                    id=uid(),
                    batch_id=bid,
                    test_case_id=anchor_cid,
                    approval_id=aid,
                    attempt_no=1
                    + len(tx.rows("execution_attempts", test_case_id=anchor_cid)),
                    runner="playwright",
                    role=probe["role"],
                    is_mutating=False,
                    exec_status="PENDING",
                    assertion_details_json={"e2e_probe": probe},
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
