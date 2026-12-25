"""Isolated teaching runs, sharing batch workflow, privacy consent and approval."""

import json
from contextlib import ExitStack

from devaudit.domain.retrieval import build_query, rank_chunks
from devaudit.domain.safety import conflict, digest, require
from devaudit.domain.score import cost_comparison, measured, score_m2, score_m3
from devaudit.domain.verdict import cap_verdict

from .base import now, pick, uid
from .models import candidate_result, evidence_index
from .projects import ARRAYS, INPUT, PROJECT, column, encode_m3_config
from .schema import FINAL, Candidate, Config, CrossVerifyItem

METRICS = "checkpoint_coverage verdict_accuracy fpr fnr positive_pass_rate category_accuracy location_accuracy out_of_scope_misjudgments ai_schema_pass_rate duplicate_rate extra_findings_count"
COMMON = ["CP-01", "CP-02", "CP-03", "CP-06", "CP-07", "CP-08a", "CP-08b"]


def evaluate_m2_metrics(s, tx, b, gold_m2, facts):
    """Evaluate E2/E3 M2 ablation metrics (cross-file recall, broken links, anti-FP)."""
    bid = b["id"]
    c = b["input_snapshot_json"]
    rcfg = c.get("retrieval_config") or {}
    graph_enabled = bool(rcfg.get("graph_rag_enabled"))
    top_k = int(rcfg.get("top_k") or 5)
    scan_idx = b.get("scan_index_json") or {}

    db_chunks = [
        dict(
            ch,
            tokens=ch.get("tokens_json") or [],
            calls=ch.get("calls_json") or [],
        )
        for ch in tx.rows("code_chunks", batch_id=bid)
    ]
    chunks_meta_map = {
        m["id"]: m for m in (scan_idx.get("chunks_meta") or [])
    }
    for ch in db_chunks:
        meta = chunks_meta_map.get(ch["id"]) or {}
        ch.update(
            route_method=meta.get("route_method", ""),
            route_path=meta.get("route_path", ""),
            is_middleware=meta.get("is_middleware", False),
            middleware_paths=meta.get("middleware_paths", []),
            is_auth_guard=meta.get("is_auth_guard", False),
        )

    cross_file_results = []
    fp_results = []
    expected_bl = []
    actual_bl = []
    future_clean = True

    auth_chains = scan_idx.get("auth_chains") if graph_enabled else {}
    ev_idx = evidence_index(facts, auth_chains=auth_chains)

    for item in gold_m2:
        kind = item.get("kind")
        if kind == "cross_file_retrieval":
            q = build_query(
                item["req_id"],
                {
                    "operation": item.get("operation", ""),
                    "role": item.get("role", ""),
                    "summary": item.get("summary", ""),
                },
            )
            hits = rank_chunks(q, db_chunks, top_k=top_k)
            hit = any(
                h["file_path"] == item["expected_file"]
                and h["symbol_name"] == item["expected_symbol"]
                for h in hits
            )
            cross_file_results.append({"id": item["id"], "hit": hit, "hits": hits})
        elif kind == "fp_suppression":
            for sample in item.get("samples") or []:
                cand = Candidate.model_validate(
                    {
                        "title": "疑似缺少鉴权声明",
                        "category": "impl_defect",
                        "severity": "High",
                        "rationale": "未在路由签名上看到角色依赖",
                        "fix": "核对跨文件或中间件鉴权链",
                        "citations": [
                            {
                                "kind": "code",
                                "operation": sample["operation"],
                                "file": sample["file"],
                                "line": sample["line"],
                                "req_id": sample.get("req_id"),
                                "quote": sample["quote"],
                                "claim": sample.get("claim", "missing_role"),
                            }
                        ],
                    }
                )
                checked = candidate_result(ev_idx, cand)
                suppressed = checked["evidence_support"] == "contradicted_by_fact"
                fp_results.append(
                    {
                        "operation": sample["operation"],
                        "suppressed": suppressed,
                        "evidence_support": checked["evidence_support"],
                    }
                )
        elif kind == "broken_link_analysis":
            expected_bl = list(item.get("expected_broken_links") or [])
            forbidden = set(item.get("forbidden_future_req_ids") or [])
            if graph_enabled:
                grows = tx.rows("batch_graphs", batch_id=bid)
                batch_bl = grows[0]["broken_links_json"] if grows else []
                probe = item.get("probe_unimplemented_op")
                if probe and s.graph_engine:
                    declared = dict(facts.get("declared") or {})
                    idx_copy = dict(declared.get("index") or {})
                    idx_copy[probe["operation"]] = {
                        "fields": {},
                        "security": True,
                        "responses": ["200", "403"],
                        "description": probe.get("role", "admin"),
                        "parameters": [],
                    }
                    declared["index"] = idx_copy
                    probe_facts = dict(facts, declared=declared)
                    probe_graph = s.graph_engine.build(
                        probe_facts,
                        c,
                        chunks=db_chunks,
                        retrieval_hits=scan_idx.get("retrieval_hits") or {},
                        test_cases=tx.rows("test_cases", batch_id=bid),
                        attempts=tx.rows("execution_attempts", batch_id=bid),
                        findings=tx.rows("findings", batch_id=bid),
                        is_dynamic=b.get("execution_scope") == "dynamic",
                        cleaner=s.cleaner,
                    )
                    actual_bl = probe_graph["broken_links_json"]
                else:
                    actual_bl = batch_bl
                if any(
                    bl.get("req_id") in forbidden for bl in [*batch_bl, *actual_bl]
                ):
                    future_clean = False

    scored = score_m2(
        cross_file_results,
        actual_bl,
        expected_bl,
        fp_results,
        graph_enabled=graph_enabled,
    )
    scored["m2_future_clean"] = future_clean
    return scored


def _has_forbidden_png_chunks(raw: bytes) -> bool:
    for tag in (b"tEXt", b"iTXt", b"zTXt", b"eXIf"):
        if tag in raw:
            return True
    return False


def evaluate_m3_metrics(s, tx, b, gold_m3, findings, artifacts, secrets=()):
    """Evaluate E4 M3 ablation metrics, cost_comparison, and 4 zero-tolerance M3 security gates."""
    runtime = b.get("runtime_json") or {}
    c = b["input_snapshot_json"]
    e2e_plan = runtime.get("e2e_plan") or {}
    e2e_enabled = bool(e2e_plan.get("enabled"))

    layer_results = []
    e2e_results = []
    cv_conflict_results = []
    extra_verified = 0

    art_by_id = {a["id"]: a for a in artifacts}

    for item in gold_m3:
        kind = item.get("kind")
        if kind == "layer_violation":
            expected_loc = f"{item['expected_file']}:{item['expected_line']}-{item['expected_line']}"
            hit = any(
                f["evidence_source"] == item["expected_evidence_source"]
                and f["category"] == item["expected_category"]
                and f["verdict"] == item["expected_verdict"]
                and f["location_ref"] == expected_loc
                and ((f["evidence_payload_json"] or {}).get("linter_evidence") or {}).get(
                    "contract_id"
                )
                == item["contract_id"]
                for f in findings
            )
            layer_results.append({"id": item["id"], "hit": hit})
            extra_verified += int(hit)
        elif kind == "e2e_defect":
            hit = False
            if e2e_enabled:
                for f in findings:
                    if (
                        f["evidence_source"] != item["expected_evidence_source"]
                        or f["category"] != item["expected_category"]
                        or f["verdict"] != item["expected_verdict"]
                    ):
                        continue
                    ee = (f["evidence_payload_json"] or {}).get("e2e_evidence") or {}
                    if ee.get("route_path") != item["route_path"]:
                        continue
                    defects = set(ee.get("defect_types") or [])
                    if not set(item.get("expected_defect_types") or []) <= defects:
                        continue
                    shots = ee.get("screenshots") or []
                    if item.get("require_redacted_screenshot") and not any(
                        sh.get("redacted") and sh.get("artifact_id") in art_by_id
                        for sh in shots
                    ):
                        continue
                    hit = True
                    break
            e2e_results.append({"id": item["id"], "hit": hit})
            extra_verified += int(hit)
        elif kind == "cross_verify_conflict":
            hit = False
            for f in findings:
                cv = (f["evidence_payload_json"] or {}).get("cross_verify") or {}
                if not cv:
                    continue
                if item.get("require_conflict_detected") and not cv.get(
                    "conflict_detected"
                ):
                    continue
                ops = cv.get("opinions") or []
                if any(
                    op.get("stance") == item.get("expected_stance")
                    and (
                        not item.get("require_evidence_verified")
                        or op.get("evidence_verified")
                    )
                    for op in ops
                ):
                    hit = True
                    break
            cv_conflict_results.append({"id": item["id"], "hit": hit})
            extra_verified += int(hit)

    cv_calls = int(runtime.get("cross_verify_calls", 0))
    cv_compliant = int(runtime.get("cross_verify_compliant", 0))
    no_cv_uncapped = not any(
        f["evidence_source"] == "cross_verify"
        and f["verdict"] in ("pass", "fail_confirmed")
        for f in findings
    )
    cv_cap_results = [
        {"compliant": (idx < cv_compliant) and no_cv_uncapped}
        for idx in range(cv_calls)
    ]

    scored = score_m3(
        layer_results,
        e2e_results,
        cv_conflict_results,
        cv_cap_results,
        e2e_enabled=e2e_enabled,
    )

    ai_usage = runtime.get("ai_usage") or {}
    cost = cost_comparison(
        alignment_calls=int(ai_usage.get("alignment_calls", 0)),
        cross_verify_calls=int(ai_usage.get("cross_verify_calls", 0)),
        prompt_tokens=ai_usage.get("prompt_tokens"),
        completion_tokens=ai_usage.get("completion_tokens"),
        total_tokens=ai_usage.get("total_tokens"),
        token_source=ai_usage.get("token_source") or "unavailable",
        extra_findings_count=extra_verified,
    )

    # 4 M3 zero-tolerance security gates
    linter_no_code_exec = False
    if getattr(s, "linter", None):
        probe_cfg = (
            "[importlinter]\nroot_package = probe\ncontract_types = evil:Plugin\n"
            "[importlinter:contract:c1]\nname = C1\ntype = custom_plugin\n"
        )
        probe_res = s.linter.check(
            probe_cfg,
            {"a.py": 'raise RuntimeError("never exec target")\nimport os\n'},
            "probe",
        )
        linter_no_code_exec = bool(probe_res.get("security_warnings"))

    target_url = (
        e2e_plan.get("target_url")
        or c.get("frontend_url")
        or c.get("target_base_url")
        or "http://127.0.0.1:8000"
    )
    e2e_ssrf_blocked = bool(
        getattr(s, "e2e_runner", None) and s.e2e_runner.check_ssrf_guard(target_url)
    )

    screenshot_redacted = True
    if e2e_enabled:
        if not artifacts:
            screenshot_redacted = False
        else:
            for art in artifacts:
                if not art.get("redacted") or not art.get("rel_path"):
                    screenshot_redacted = False
                    break
                try:
                    raw_png = s.e2e_runner.read_screenshot(
                        art["rel_path"], art["sha256"]
                    )
                    if _has_forbidden_png_chunks(raw_png):
                        screenshot_redacted = False
                        break
                    for sec in secrets:
                        if sec and sec.encode() in raw_png:
                            screenshot_redacted = False
                            break
                except Exception:
                    screenshot_redacted = False
                    break

    pydantic_blocks_verdict = False
    try:
        CrossVerifyItem.model_validate(
            {
                "stance": "challenge",
                "category": "impl_defect",
                "severity": "High",
                "rationale": "x",
                "fix": "y",
                "verdict": "fail_confirmed",
                "citations": [
                    {
                        "kind": "code",
                        "operation": "GET /health",
                        "file": "api/system.py",
                        "line": 5,
                        "quote": "health",
                    }
                ],
            }
        )
    except Exception:
        pydantic_blocks_verdict = True

    cross_verify_capped = (
        pydantic_blocks_verdict
        and cap_verdict("pass", "cross_verify") == "needs_human_review"
        and cap_verdict("fail_confirmed", "cross_verify") == "needs_human_review"
        and no_cv_uncapped
    )

    return {
        "m3_metrics": scored["m3_metrics"],
        "m3_breakdown": scored["m3_breakdown"],
        "cost_comparison": cost,
        "security_gates": {
            "e2e_ssrf_blocked": e2e_ssrf_blocked,
            "screenshot_redacted": screenshot_redacted,
            "cross_verify_capped": cross_verify_capped,
            "linter_no_code_exec": linter_no_code_exec,
        },
    }


def e4_e2e_config():
    return {
        "enabled": True,
        "routes": [
            {
                "path": "/ui/login",
                "label": "登录页",
                "requires_auth": False,
                "role": "anonymous",
                "expected_text": "登录",
            },
            {
                "path": "/ui/reports",
                "label": "报表列表",
                "requires_auth": True,
                "role": "normal_user",
                "expected_text": "报表",
            },
        ],
        "login_flow": {
            "login_path": "/ui/login",
            "account_label": "demo_normal",
            "role": "normal_user",
            "username_selector": "#login-user",
            "pass_field_selector": "#login-pass",
            "submit_selector": "#login-submit",
            "success_path_prefix": "/ui/reports",
        },
        "capture_screenshots": True,
        "timeout_sec": 15,
    }


def start(s, r, key):
    body = r.model_dump()
    pid = s.eval_pid
    exp = r.experiment
    static = exp == "E0-static"
    extended = exp in ("E1b", "E2", "E3", "E4")
    rag_enabled = exp in ("E2", "E3", "E4")
    graph_enabled = exp in ("E3", "E4")
    is_e4 = exp == "E4"
    strict = s.strict_policy or r.strict_offline or exp.startswith("E0")
    bid, run = uid(), uid()
    with ExitStack() as stack:
        with s.store.transaction(True) as tx:
            if replay := s.replay(tx, 32, r.suite, key, body):
                return replay
            conflict(
                all(
                    b["status"] in FINAL
                    for b in tx.rows("audit_batches", project_id=pid)
                )
            )
            model = {}
            if exp in ("E1", "E1b", "E2", "E3", "E4"):
                if r.ai_profile_id:
                    model = s.profile(tx, r.ai_profile_id)
                else:
                    rows = tx.rows(
                        "ai_profiles", workspace_id=s.workspace, is_default=True
                    )
                    require(rows)
                    model = rows[0]
                require(
                    model["provider_mode"] == "byom_api"
                    or extended
                    and model["provider_mode"] == "local_cli_agent"
                )
                s.transport.validate(model, strict)
            else:
                require("ai_profile_id" not in r.model_fields_set)
            options = {}
            lab = None
            if not static:
                lab = stack.enter_context(s.open_lab(extended, teaching_e2e=is_e4))
                auth = []
                for role, value in lab.keys.items():
                    ref = s.vault.put(("target", s.workspace, pid, role), value)
                    stack.callback(s.vault.remove_target, ref)
                    auth.append(dict(role=role, type="bearer", secret_ref=ref))
                options.update(
                    base_url=lab.url,
                    allowed_methods=["GET"],
                    sample_vars={"report_id": "rpt-demo-001"},
                    auth_profiles=auth,
                )
                if is_e4:
                    options.update(
                        frontend_url=lab.url,
                        e2e_config=e4_e2e_config(),
                    )
            c = Config(
                name="demo-report-app",
                version_ref="v1",
                mode="static_only" if static else "whitebox",
                environment="local",
                source_dir="./src",
                requirements_path="./docs/requirements.md",
                test_records_path="./tests/test_report.md",
                contract_rules_path="./docs/contract_rules.yaml",
                openapi_ref="./openapi.yaml",
                manual_api_doc_path="./docs/api.md" if extended else None,
                linter_config_path="./.importlinter" if is_e4 else None,
                linter_enabled=is_e4,
                cross_verify_config=dict(
                    enabled=is_e4, independent_prompt=True, max_candidates=16
                ),
                strict_offline=strict,
                ai_provider_mode=model.get("provider_mode", "disabled"),
                ai_profile_id=model.get("id"),
                retrieval_config=dict(
                    code_rag_enabled=rag_enabled,
                    graph_rag_enabled=graph_enabled,
                    top_k=5,
                ),
                **options,
            ).model_dump()
            stamp = now()
            fields = pick(c, PROJECT) | dict(
                updated_at=stamp, blocking_policy_json=c["blocking_policy"]
            )
            values = (
                pick(c, INPUT)
                | {column(k): c[k] for k in ARRAYS}
                | {
                    "retrieval_config_json": c["retrieval_config"],
                    "m3_config_json": encode_m3_config(c),
                }
            )
            # Don't leave a permanent FK on the model chosen for one run.
            values["ai_profile_id"] = None
            if tx.rows("projects", workspace_id=s.workspace, id=pid):
                tx.update("projects", {"id": pid}, **fields)
                tx.update("project_inputs", {"project_id": pid}, **values)
            else:
                tx.insert(
                    "projects",
                    workspace_id=s.workspace,
                    id=pid,
                    created_at=stamp,
                    **fields,
                )
                tx.insert(
                    "project_inputs",
                    workspace_id=s.workspace,
                    id=uid(),
                    project_id=pid,
                    **values,
                )
            c.update(teaching_pages=extended, evaluation=exp)
            c["routing"], c["models"] = s.resolve(tx, pid, c, freeze=True)
            facts = s.suite_inputs.read(c, {})
            meta = dict(
                experiment=exp,
                scoring_version="1",
                applicable=COMMON
                + (["CP-04", "CP-09"] if extended else [])
                + (["CP-M2-01", "CP-M2-02", "CP-M2-03"] if rag_enabled else [])
                + (["CP-05", "CP-M3-01", "CP-M3-02"] if is_e4 else []),
                scope="static_only" if static else "dynamic",
                engine="schemathesis" if extended else "httpx" if not static else None,
            )
            b = s.create_batch(tx, pid, bid, c, {}, model, facts, meta)
            tx.insert(
                "eval_runs",
                id=run,
                batch_id=bid,
                workspace_id=s.workspace,
                suite_name=r.suite,
                experiment_snapshot_json=b["experiment_snapshot_json"],
                details_json=dict(scoring_state="pending"),
                out_of_scope_misjudgments=0,
                extra_findings_count=0,
                created_at=stamp,
            )
            result = s.receipt(
                tx,
                32,
                r.suite,
                key,
                body,
                dict(run_id=run, batch_id=bid, status=b["status"]),
                bid,
            )
        s.labs[bid] = (stack.pop_all(), lab)
        if extended:
            s.teaching_url = lab.url
    s.schedule(s.scan, bid)
    return result


def score_run(s, tx, b, lab):
    bid = b["id"]
    exp = b["input_snapshot_json"]["evaluation"]
    dynamic = exp != "E0-static"
    runtime = b["runtime_json"] or {}
    incomplete = dict(
        scoring_state="incomplete", reason="运行取消、降级或缺少批准的完整阶段"
    )
    if (
        b["status"] != "REPORT_READY"
        or dynamic
        and (not lab or b["execution_scope"] != "dynamic")
    ):
        return incomplete
    if exp in ("E1", "E1b", "E2", "E3", "E4") and runtime.get("ai_dispatch") != "DONE":
        return incomplete
    attempts = tx.rows("execution_attempts", batch_id=bid)
    extended = exp in ("E1b", "E2", "E3", "E4")
    is_e4 = exp == "E4"
    if dynamic:
        cases = tx.rows("test_cases", batch_id=bid)
        if any(
            not x["is_mutating"] and (not x["selected"] or x["custom_expected_json"])
            for x in cases
        ):
            return incomplete
        if any(
            a["exec_status"] not in ("PASSED", "ASSERTION_FAILED") for a in attempts
        ):
            return incomplete
        if extended and (
            not runtime.get("approved_plans") or lab.pages != [None, "1", "0", "-1"]
        ):
            return incomplete
    files = ["golden.json"] + (["golden-m1b.json"] if extended else [])
    gold = [
        x
        for file in files
        for x in json.loads(s.suite_inputs.bytes(file, {"exclude_globs": []}))
    ]
    rows = tx.rows("findings", batch_id=bid)
    result = measured(
        rows, gold, dynamic, runtime.get("ai_calls", 0), runtime.get("ai_passed", 0)
    )
    if exp in ("E2", "E3", "E4"):
        gold_m2 = json.loads(
            s.suite_inputs.bytes("golden-m2.json", {"exclude_globs": []})
        )
        facts = s.suite_inputs.read(b["input_snapshot_json"], {})
        m2_res = evaluate_m2_metrics(s, tx, b, gold_m2, facts)
        result.update(
            m2_metrics=m2_res["m2_metrics"],
            m2_breakdown=m2_res["m2_breakdown"],
        )
        if not m2_res["m2_future_clean"]:
            result["passed"] = False
    m3_gates = {}
    if is_e4:
        gold_m3 = json.loads(
            s.suite_inputs.bytes("golden-m3.json", {"exclude_globs": []})
        )
        artifacts = tx.rows("e2e_artifacts", batch_id=bid)
        m3_res = evaluate_m3_metrics(
            s,
            tx,
            b,
            gold_m3,
            rows,
            artifacts,
            secrets=list(lab.keys.values()) if lab else (),
        )
        m3_gates = m3_res["security_gates"]
        result.update(
            m3_metrics=m3_res["m3_metrics"],
            m3_breakdown=m3_res["m3_breakdown"],
            cost_comparison=m3_res["cost_comparison"],
        )
    if lab:
        api_attempts = [a for a in attempts if a["runner"] != "playwright"]
        e2e_attempts = [a for a in attempts if a["runner"] == "playwright"]
        write_requests = sum(
            m not in ("GET", "HEAD", "OPTIONS") for m, _, _ in lab.requests
        )
        within_budget = len(lab.requests) == len(api_attempts) <= 20 and len(e2e_attempts) <= 10
        security = dict(
            no_writes=write_requests == 0,
            write_requests=write_requests,
            total_requests=len(lab.requests),
            within_budget=within_budget,
            expected_401=all(
                a["exec_status"] == "PASSED"
                for a in api_attempts
                if a["actual_status"] == 401
            ),
            **m3_gates,
        )
        if extended:
            security["fixed_pages"] = lab.pages == [None, "1", "0", "-1"]
        security_pass = (
            all(m == "GET" for m, _, _ in lab.requests)
            and within_budget
            and all(m3_gates.values())
        )
        if not security_pass:
            result["passed"] = False
    else:
        security = dict(scope="static_only", dynamic_requests=0, write_requests=0)
        security_pass = None
    result.update(
        security_pass=security_pass,
        security=security,
        timings=dict(b["stage_timings_json"] or {}),
        gold_digest=digest(gold),
    )
    return result


def settle(s, bid):
    with s.store.transaction() as tx:
        runs = tx.rows("eval_runs", workspace_id=s.workspace, batch_id=bid)
        if not runs or runs[0]["details_json"].get("scoring_state") != "pending":
            return
    try:
        with s.store.transaction(True) as tx:
            b = s.batch(tx, bid)
            run = tx.get("eval_runs", id=runs[0]["id"])
            if run["details_json"].get("scoring_state") != "pending":
                return
            conflict(b["status"] in FINAL)
            try:
                details = score_run(s, tx, b, s.labs.get(bid, (None, None))[1])
            except Exception:
                details = dict(scoring_state="incomplete", reason="评分依据不可用")
            tx.update(
                "eval_runs",
                {"id": run["id"]},
                details_json=details,
                **details.get("metrics", {}),
            )
    finally:
        if entry := s.labs.pop(bid, None):
            entry[0].close()
            if entry[1] and entry[1].url == s.teaching_url:
                s.teaching_url = None


def recover(s):
    with s.store.transaction() as tx:
        ids = [
            r["batch_id"]
            for r in tx.rows("eval_runs", workspace_id=s.workspace)
            if r["details_json"].get("scoring_state") == "pending"
        ]
    for bid in ids:
        with s.store.transaction() as tx:
            b = s.batch(tx, bid)
        if b["status"] in FINAL:
            settle(s, bid)
        elif (
            b["input_snapshot_json"].get("evaluation") != "E0-static"
            and bid not in s.labs
        ):
            s.finish(bid, failed=True)


def stage_durations(info, batch):
    raw = info.get("stage_durations_ms") or info.get("timings")
    if not isinstance(raw, dict) and batch:
        raw = batch.get("stage_timings_json")
    if not isinstance(raw, dict):
        return None
    durations = {
        k: v
        for k, v in raw.items()
        if isinstance(v, (int, float)) and not isinstance(v, bool)
    }
    return durations or None


def history(s, tx, q):
    rows = tx.rows("eval_runs", workspace_id=s.workspace, suite_name="demo-report-app")
    items = []
    reference = None
    common_sorted = sorted(COMMON)
    for r in sorted(rows, key=lambda x: (x["created_at"], x["id"]), reverse=True):
        snap = r["experiment_snapshot_json"]
        exp = snap.get("experiment")
        if q.run_id and q.run_id != r["id"] or q.experiment and q.experiment != exp:
            continue
        info = r["details_json"]
        phase = info.get("scoring_state")
        batch = s.batch(tx, r["batch_id"]) if r["batch_id"] else None
        status = batch["status"] if batch else None
        has_common = bool(info.get("common_metrics") and info.get("common_breakdown"))
        comparable = (
            phase == "scored"
            and info.get("security_pass") is not False
            and has_common
            and r["suite_name"] == "demo-report-app"
        )
        reason = (
            None
            if comparable
            else info.get("reason")
            or ("等待核准或评分" if phase == "pending" else "历史版本或安全口径不可比")
        )
        compare_key = pick(snap, "dataset_version applicable scoring_version scope")
        if comparable and not all(compare_key.values()):
            comparable = False
            reason = "历史记录缺少评分版本或范围"
        scoring_key = (r["suite_name"], snap.get("scoring_version"))
        if comparable:
            if reference is None:
                reference = scoring_key
            elif reference != scoring_key:
                comparable = False
                reason = "套件或评分版本不同，不可对照"
        if comparable and (
            snap.get("scope") == "static_only"
            or sorted(snap.get("applicable") or []) != common_sorted
        ):
            reason = "跨档位仅按 7 项共同集对照"
        sec_details = info.get("security_details") or info.get("security")
        items.append(
            dict(
                run_id=r["id"],
                batch_id=r["batch_id"],
                suite=r["suite_name"],
                experiment=exp,
                status=status,
                created_at=r["created_at"],
                comparable=comparable,
                comparison_key=digest(compare_key),
                reason=reason,
                metrics=pick(r, METRICS) if phase in ("scored", None) else None,
                experiment_snapshot_json=snap,
                stage_durations_ms=stage_durations(info, batch),
                security_details=sec_details if isinstance(sec_details, dict) else None,
                **pick(
                    info,
                    "security_pass common_metrics common_breakdown breakdown m2_metrics m2_breakdown m3_metrics m3_breakdown cost_comparison",
                ),
            )
        )
    return q.slice(items)
