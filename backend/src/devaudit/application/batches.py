import asyncio
from time import monotonic

from devaudit.application.base import SafeErrors
from devaudit.domain.retrieval import build_query, rank_chunks
from devaudit.domain.safety import Problem, canonical, conflict, digest, require
from devaudit.domain.static import reconcile, requirements, sample_state
from devaudit.domain.verdict import blocking, cap_verdict, manifest

from . import comparison, web
from .base import now, pick, uid
from .execution import Execution, settle_attempts
from .plans import (
    build_e2e_plan,
    export_state,
    missing_roles,
    missing_roles_e2e,
    plan_digest,
    view_case,
)
from .projects import DEFAULT_RETRIEVAL, profile_view
from .reports import advance, attempts, counts, event, finding_views, report_view
from .schema import ACTIVE, FINAL, READ

EXPERIMENT = {
    "model_provider": "disabled",
    "model_name": None,
    "model_version": None,
    "prompt_version": None,
    "rule_version": "s2.1",
    "workflow_version": "v0.3-M1a-frozen",
    "dataset_version": None,
    "retrieval_config": {},
}
TIMES = {"static_ms": 0, "ai_ms": 0, "human_wait_ms": 0, "dynamic_ms": 0}


def record_plan(tx, b, plan):
    c = b["input_snapshot_json"]
    roles = {a["role"] for a in c["auth_profiles"]}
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
            {"normal_user": 200, "anonymous": 401}
            if source == "CP-09"
            else (
                {"anonymous": 200}
                if role == "public"
                else {"normal_user": 403, role: 200, "anonymous": 401}
            )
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
            tx.insert("test_cases", **case, yaml_raw=canonical(view_case(case)))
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
    return plan_digest(b, tx.rows("test_cases", batch_id=b["id"]))


class Service(Execution):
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
            if pid == self.eval_pid:
                continue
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
            **pick(c, "mode environment target_base_url ai_profile_id"),
            **pick(b["build_manifest_json"], "build_consistency contract_consistency"),
            blackbox_policy=c.get("blackbox_policy"),
            login_exchange_roles=[
                a["role"] for a in c.get("auth_profiles", []) if a.get("login_exchange")
            ],
            counts=counts(tx, bid),
            error_code=b["error_summary"],
        )
        if "routing" in c:
            result.update(
                routing=c["routing"],
                missing_ai_profile_ids=[
                    mid
                    for mid, m in c["models"].items()
                    if m["secret_ref"]
                    and not self.vault.owns(
                        ("ai", self.workspace, mid), m["secret_ref"]
                    )
                ],
            )
        rcfg = c.get("retrieval_config") or (
            DEFAULT_RETRIEVAL | {"retrieval_mode": "disabled"}
        )
        result.update(
            retrieval_config={
                "code_rag_enabled": bool(rcfg.get("code_rag_enabled", False)),
                "graph_rag_enabled": bool(rcfg.get("graph_rag_enabled", False)),
                "top_k": int(rcfg.get("top_k", 5)),
                "retrieval_mode": rcfg.get("retrieval_mode", "disabled"),
            },
            graph_ready=bool(tx.rows("batch_graphs", batch_id=bid)),
            m3_config={
                "linter_enabled": bool(c.get("linter_enabled", False)),
                "e2e_enabled": bool((c.get("e2e_config") or {}).get("enabled", False)),
                "cross_verify_enabled": bool(
                    (c.get("cross_verify_config") or {}).get("enabled", False)
                ),
            },
            e2e_available=bool(self.e2e_runner.probe().get("available"))
            if getattr(self, "e2e_runner", None)
            else False,
            ai_usage=(b.get("runtime_json") or {}).get("ai_usage"),
        )
        result.update(export_state(tx, b))
        if b["status"] in {"WAITING_HUMAN", "DYNAMIC_TESTING"}:
            rows = tx.rows("test_cases", batch_id=bid, selected=True)
            if b["status"] == "DYNAMIC_TESTING":
                ids = {
                    a["test_case_id"]
                    for a in tx.rows(
                        "execution_attempts", batch_id=bid, exec_status="PENDING"
                    )
                    if a["runner"] != "playwright"
                }
                rows = [r for r in rows if r["id"] in ids]
            e2e_plan = (b.get("runtime_json") or {}).get("e2e_plan")
            roles = sorted(
                set(missing_roles(self, b, rows))
                | set(missing_roles_e2e(self, b, e2e_plan))
            )
            if roles:
                result.update(missing_roles=roles, error_code="SECRET_REAUTH_REQUIRED")
        return result

    def read(self, op, resource, query):
        with self.store.transaction() as tx:
            if op == 33:
                return web.history(self, tx, query)
            if op in (30, 34):
                self.ordinary(resource)
                self.project(tx, resource)
                return (comparison.compare if op == 30 else comparison.history)(
                    tx, resource, query
                )
            if op == 1:
                return self.projects(tx, query)
            if op == 3:
                self.ordinary(resource)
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
            if op == 31:
                from devaudit.domain.evidence import scoped_graph

                graph = self.graph(tx, resource, query)
                if (
                    self.batch(tx, resource)["input_snapshot_json"].get("mode")
                    == "blackbox"
                ):
                    return scoped_graph(graph)
                return graph
            b = self.batch(tx, resource)
            if op == 16:
                return self.preview(b, query)
            if op == 24:
                return self.plan(tx, b)
            if op == 27:
                return self.suite(tx, b)
            if op in {28, 29}:
                conflict(b["status"] == "REPORT_READY")
                rev = (query.report_revision if op == 29 else None) or b[
                    "report_revision"
                ]
                report = tx.get(
                    "report_snapshots", batch_id=resource, report_revision=rev
                )["report_json"]
                return report_view(tx, report)
            if op == 18:
                return self.view_batch(tx, b)
            if op == 21:
                cases = tx.rows("test_cases", batch_id=resource)
                return query.slice(finding_views(tx, b, cases, attempts(tx, resource)))
            raise ValueError

    def prepare(self, tx, pid, key):
        self.ordinary(pid)
        self.project(tx, pid)
        if replay := self.replay(tx, 15, pid, key, {}):
            return replay, None
        conflict(
            all(b["status"] in FINAL for b in tx.rows("audit_batches", project_id=pid))
        )
        c, probes = self.current(tx, pid)
        if (
            pid == self.teaching_pid
            and self.teaching_url
            and self.teaching_url == c["base_url"]
        ):
            c["teaching_pages"] = True
        model = self.model(tx, c)
        c["routing"], c["models"] = self.resolve(tx, pid, c, freeze=True)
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
        with self.store.transaction(True) as tx:
            replay, current = self.prepare(tx, pid, key)
            if replay:
                return replay
            conflict(inputs == current)
            b = self.create_batch(tx, pid, bid, c, probes, model, facts)
            result = self.receipt(tx, 15, pid, key, {}, self.view_batch(tx, b), bid)
        self.schedule(self.scan, bid)
        return result

    def create_batch(self, tx, pid, bid, c, probes, model, facts, extras=None):
        raw_rcfg = c.get("retrieval_config") or DEFAULT_RETRIEVAL
        emb_id = (c.get("routing") or {}).get("effective", {}).get("embedding")
        emb_model = (c.get("models") or {}).get(emb_id) if emb_id else None
        if not raw_rcfg.get("code_rag_enabled"):
            retrieval_mode = "disabled"
        elif emb_model and emb_model["provider_mode"] == "byom_api":
            retrieval_mode = (
                "hybrid_local"
                if emb_model["declared_strict_local"]
                else "hybrid_consented"
            )
        else:
            retrieval_mode = "lexical_ast"
        frozen_rcfg = {
            "code_rag_enabled": bool(raw_rcfg.get("code_rag_enabled", False)),
            "graph_rag_enabled": bool(raw_rcfg.get("graph_rag_enabled", False)),
            "top_k": int(raw_rcfg.get("top_k", 5)),
            "retrieval_mode": retrieval_mode,
            "chunker_version": "ast-v1",
            "graph_schema_version": "graph-v1",
            "embedding_profile_id": emb_id,
            "embedding_model": emb_model.get("model_name") if emb_model else None,
        }
        snapshot = c | dict(
            retrieval_config=frozen_rcfg,
            target_base_url=c["base_url"],
            hashes=facts["hashes"],
            probes=probes,
            model=model,
        )
        exchange_roles = [
            a["role"] for a in c["auth_profiles"] if a.get("login_exchange")
        ]
        if exchange_roles:
            snapshot["login_exchange_roles"] = exchange_roles
        m2_active = frozen_rcfg["code_rag_enabled"] or frozen_rcfg["graph_rag_enabled"]
        m3_active = bool(
            c.get("linter_enabled")
            or (c.get("e2e_config") or {}).get("enabled")
            or (c.get("cross_verify_config") or {}).get("enabled")
        )
        experiment = EXPERIMENT | {
            "workflow_version": (
                "v0.3-M3-frozen"
                if m3_active
                else "v0.3-M2-frozen"
                if m2_active
                else "v0.3-M1b-frozen"
            ),
            "routing": c["routing"],
            "node_models": {
                n: pick(c["models"][m], "id provider_mode model_name fingerprint")
                for n, m in c["routing"]["effective"].items()
                if m
            },
            "retrieval_config": frozen_rcfg,
            "m3_config": {
                "linter_enabled": bool(c.get("linter_enabled", False)),
                "linter_config_path": c.get("linter_config_path"),
                "e2e_enabled": bool((c.get("e2e_config") or {}).get("enabled", False)),
                "cross_verify_enabled": bool(
                    (c.get("cross_verify_config") or {}).get("enabled", False)
                ),
            },
            "model_provider": c["ai_provider_mode"],
            "model_name": model.get("model_name"),
            "prompt_version": "s2.1" if model else None,
            "model_version": model.get("model_name"),
            "dataset_version": digest(facts["hashes"]),
        }
        experiment.update(extras or {})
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
        return b

    def evaluate_web(self, request, key):
        return web.start(self, request, key)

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
        facts = self.input_source(c).read(c, c["probes"])
        conflict(facts["hashes"] == c["hashes"])
        findings, plan, index = reconcile(facts, c)
        conflict(self.input_source(c).read(c, c["probes"])["hashes"] == c["hashes"])

        linter_findings = []
        linter_warnings = []
        linter_ms = None
        if (
            c.get("linter_enabled")
            and getattr(self, "linter", None)
            and facts.get("linter_config") is not None
        ):
            l_start = monotonic()
            lint_res = self.linter.check(
                facts["linter_config"], facts["files"], c.get("source_dir")
            )
            linter_ms = int((monotonic() - l_start) * 1000)
            req_map = requirements(facts["requirements"])
            arch_by_file = {}
            route_ops = (facts["routes"] or {}).get("operations") or {}
            for rid_key, ritems in req_map.items():
                for ritem in ritems:
                    if ritem.get("scope") != "current" or "architecture" not in (
                        ritem.get("checks") or []
                    ):
                        continue
                    r_meta = route_ops.get(ritem["operation"])
                    if r_meta and r_meta.get("file"):
                        arch_by_file[r_meta["file"]] = (rid_key, ritem["operation"])
            policy = c.get("blocking_policy") or {}
            used_cp05 = False
            for v in lint_res["violations"]:
                matched_req, matched_op = arch_by_file.get(v["file"], (None, None))
                file_lines = (facts["files"].get(v["file"]) or "").splitlines()
                line_ok = 1 <= int(v["line"]) <= len(file_lines)
                if matched_req and not used_cp05:
                    cp_id = "CP-05"
                    used_cp05 = True
                else:
                    cp_id = f"linter:{v['contract_id']}:{v['file']}:{v['line']}"
                lf = dict(
                    checkpoint_id=cp_id,
                    req_id=matched_req,
                    title=f"分层架构违规 · {v['contract_name']}",
                    category="rule_violation",
                    severity="High",
                    is_blocking=blocking(policy, "High", "rule_violation"),
                    verdict="fail_confirmed" if line_ok else "needs_human_review",
                    evidence_source="deterministic_linter",
                    evidence_scope="目标项目静态 AST 分层契约检查（零目标代码执行）",
                    location_ref=f"{v['file']}:{v['line']}-{v['line']}",
                    path_valid=line_ok,
                    symbol_aligned=None,
                    evidence_support="supported_by_fact"
                    if line_ok
                    else "unverified_semantic",
                    evidence_verified=line_ok,
                    evidence_payload_json={
                        "check": "architecture",
                        "operation": matched_op,
                        "linter_evidence": v,
                    },
                    next_action="按分层契约调整模块导入路径",
                )
                findings.append(lf)
                linter_findings.append(lf)
            for sw in lint_res["security_warnings"]:
                sf = dict(
                    checkpoint_id=f"linter:security:{sw['contract_id']}",
                    req_id=None,
                    title="分层配置安全告警（已拒绝插件执行）",
                    category="unverified",
                    severity="High",
                    is_blocking=False,
                    verdict="needs_human_review",
                    evidence_source="deterministic_linter",
                    evidence_scope="目标 .importlinter 含受禁插件或非法键，已安全拦截",
                    location_ref=c.get("linter_config_path"),
                    path_valid=True,
                    symbol_aligned=None,
                    evidence_support="unverified_semantic",
                    evidence_verified=True,
                    evidence_payload_json={
                        "check": "linter_security",
                        "linter_evidence": sw,
                    },
                    next_action="移除自定义 contract_types 插件后重新检查",
                )
                findings.append(sf)
                linter_findings.append(sf)
                linter_warnings.append(sw["message"])
            if lint_res["ignored_imports_count"] > 0:
                msg = f"目标分层配置存在 {lint_res['ignored_imports_count']} 条 ignore_imports 豁免，已透明披露"
                linter_warnings.append(msg)
                igf = dict(
                    checkpoint_id="linter:ignore_imports",
                    req_id=None,
                    title="分层检查存在 ignore_imports 豁免",
                    category="rule_violation",
                    severity="Low",
                    is_blocking=False,
                    verdict="needs_human_review",
                    evidence_source="deterministic_linter",
                    evidence_scope="透明披露 .importlinter ignore_imports 规则，防止静默绕过",
                    location_ref=c.get("linter_config_path"),
                    path_valid=True,
                    symbol_aligned=None,
                    evidence_support="supported_by_fact",
                    evidence_verified=True,
                    evidence_payload_json={
                        "check": "linter_ignore_audit",
                        "linter_evidence": {
                            "contract_id": "ignore_imports",
                            "contract_name": "ignore_imports audit",
                            "contract_type": "audit",
                            "ignored_imports_count": lint_res["ignored_imports_count"],
                            "ignored_imports": lint_res["ignored_imports"],
                        },
                    },
                    next_action="人工确认 ignore_imports 豁免是否合理",
                )
                findings.append(igf)
                linter_findings.append(igf)
            for dw in lint_res["dynamic_import_warnings"]:
                linter_warnings.append(f"{dw['file']}:{dw['line']} {dw['message']}")
            if not lint_res["violations"] and not lint_res["security_warnings"]:
                pf = dict(
                    checkpoint_id="linter:summary",
                    req_id=None,
                    title="目标项目分层契约检查通过",
                    category="rule_violation",
                    severity="Info",
                    is_blocking=False,
                    verdict="pass",
                    evidence_source="deterministic_linter",
                    evidence_scope="目标项目静态 AST 分层契约检查全部通过",
                    location_ref=c.get("linter_config_path"),
                    path_valid=True,
                    symbol_aligned=None,
                    evidence_support="supported_by_fact",
                    evidence_verified=True,
                    evidence_payload_json={
                        "check": "architecture",
                        "linter_evidence": {
                            "contract_id": "summary",
                            "contract_name": "all_contracts",
                            "contract_type": "summary",
                            "contracts_count": lint_res["contracts_count"],
                            "ignored_imports_count": lint_res["ignored_imports_count"],
                        },
                    },
                    next_action="保留依据",
                )
                findings.append(pf)
                linter_findings.append(pf)

        rcfg = c.get("retrieval_config") or {}
        rag_enabled = bool(rcfg.get("code_rag_enabled"))
        graph_enabled = bool(rcfg.get("graph_rag_enabled"))
        top_k = int(rcfg.get("top_k") or 5)
        chunks = []
        chunk_truncated = 0
        retrieval_hits = {}
        rag_warnings = []
        rag_ms = 0
        graph_ms = 0

        if (rag_enabled or (graph_enabled and c.get("source_dir"))) and self.chunker:
            rag_start = monotonic()
            extracted, chunk_truncated, _ = self.chunker.extract(
                facts["files"], facts["routes"], self.cleaner, max_chunks=2000
            )
            for ch in extracted:
                ch["id"] = (
                    "chk_"
                    + digest(
                        [bid, ch["file_path"], ch["symbol_name"], ch["start_line"]]
                    )[:20]
                )
            chunks = extracted
            if rag_enabled:
                req_map = requirements(facts["requirements"])
                query_vecs = {}
                active_match_mode = "lexical_ast"
                if rcfg.get("retrieval_mode") == "hybrid_local":
                    emb_id = (
                        (c.get("routing") or {}).get("effective", {}).get("embedding")
                    )
                    emb_model = (c.get("models") or {}).get(emb_id) if emb_id else None
                    if emb_model and emb_model["declared_strict_local"]:
                        try:
                            emb_key = self.ai_key(emb_model)
                            cur_reqs = [
                                (rid, items[0])
                                for rid, items in sorted(req_map.items())
                                if items and items[0].get("scope") == "current"
                            ]
                            texts = [
                                self.cleaner.clean(
                                    f"{ch['file_path']} {ch['symbol_name']} {ch['summary_text']}"
                                )
                                for ch in chunks
                            ] + [
                                self.cleaner.clean(
                                    f"{rid} {req['operation']} {req['role']} {req['summary']}"
                                )
                                for rid, req in cur_reqs
                            ]
                            if texts:
                                env = self.transport.embedding_envelope(
                                    emb_model, c["strict_offline"], texts
                                )
                                vecs = asyncio.run(
                                    self.transport.embed(
                                        emb_model, c["strict_offline"], env, emb_key
                                    )
                                )
                                if len(vecs) == len(texts):
                                    for ch, vec in zip(chunks, vecs[: len(chunks)]):
                                        ch["embedding_json"] = vec
                                    for (rid, _), vec in zip(
                                        cur_reqs, vecs[len(chunks) :]
                                    ):
                                        query_vecs[rid] = vec
                                    active_match_mode = "hybrid_local"
                                else:
                                    rag_warnings.append(
                                        "本机向量维度异常，已自动降级为纯本地词法检索"
                                    )
                        except Exception:
                            rag_warnings.append(
                                "本机 embedding 调用失败，已自动降级为纯本地词法检索"
                            )

                for rid, items in sorted(req_map.items()):
                    if not items or items[0].get("scope") != "current":
                        continue
                    merged = {}
                    for req in items:
                        hits = rank_chunks(
                            build_query(rid, req),
                            chunks,
                            top_k=top_k,
                            query_embedding=query_vecs.get(rid),
                            match_mode=active_match_mode,
                        )
                        for h in hits:
                            prev = merged.get(h["chunk_id"])
                            if not prev or h["score"] > prev["score"]:
                                merged[h["chunk_id"]] = h
                    ordered_hits = sorted(
                        merged.values(),
                        key=lambda x: (
                            -x["score"],
                            x["file_path"],
                            x["start_line"],
                            x["chunk_id"],
                        ),
                    )[:top_k]
                    retrieval_hits[rid] = ordered_hits
                    has_det_route = any(
                        req["operation"] in (facts["routes"].get("operations") or {})
                        for req in items
                    )
                    if not ordered_hits and not has_det_route:
                        findings.append(
                            dict(
                                checkpoint_id=f"{rid}:code_rag:empty",
                                req_id=rid,
                                title="未检索到高置信代码片段",
                                category="unverified",
                                severity="Info",
                                is_blocking=False,
                                verdict=cap_verdict(
                                    "insufficient_evidence", "code_rag"
                                ),
                                evidence_source="code_rag",
                                evidence_scope="Code RAG 召回为空，仅作人工排查提示，不判缺陷",
                                location_ref=None,
                                path_valid=False,
                                symbol_aligned=None,
                                evidence_support="unverified_semantic",
                                evidence_verified=False,
                                evidence_payload_json={
                                    "check": "code_rag",
                                    "operation": items[0]["operation"],
                                    "retrieved_chunks": [],
                                },
                                next_action="未检索到高置信代码片段，请人工核实或补充动态测试",
                            )
                        )
                for f in findings:
                    rid = f.get("req_id")
                    if rid and retrieval_hits.get(rid):
                        f["evidence_payload_json"] = dict(
                            f["evidence_payload_json"],
                            retrieved_chunks=retrieval_hits[rid],
                        )
                rag_ms = int((monotonic() - rag_start) * 1000)

        timings = TIMES | {"static_ms": int((monotonic() - start) * 1000)}
        if linter_ms is not None:
            timings["linter_ms"] = linter_ms
        if rag_enabled:
            timings["rag_ms"] = rag_ms

        with self.store.transaction(True) as tx:
            b = self.batch(tx, bid)
            if b["cancel_requested"] or b["status"] != "STATIC_SCANNING":
                return
            stamp = now()
            for f in findings:
                if b["input_snapshot_json"]["mode"] == "blackbox":
                    f["evidence_payload_json"].update(
                        code_location=None, locations=[], retrieved_chunks=[]
                    )
                    f["symbol_aligned"] = None
                    if f["evidence_source"] != "deterministic_openapi":
                        f["location_ref"] = None
                tx.insert("findings", id=uid(), batch_id=bid, created_at=stamp, **f)
            if rag_enabled and chunks:
                for ch in chunks:
                    tx.insert(
                        "code_chunks",
                        id=ch["id"],
                        batch_id=bid,
                        file_path=ch["file_path"],
                        symbol_name=ch["symbol_name"],
                        chunk_kind=ch["chunk_kind"],
                        start_line=ch["start_line"],
                        end_line=ch["end_line"],
                        chunk_digest=ch["chunk_digest"],
                        summary_text=ch["summary_text"],
                        tokens_json=ch["tokens"],
                        calls_json=ch["calls"],
                        embedding_json=ch.get("embedding_json"),
                        created_at=stamp,
                    )
            if chunk_truncated:
                event(
                    tx,
                    b,
                    "warning",
                    f"AST 分块超出上限 2000，已按优先级截断 {chunk_truncated} 块",
                )
            for w in [*rag_warnings, *linter_warnings]:
                event(tx, b, "warning", w)

            scan_index = index | {"plan": plan}
            if rag_enabled:
                scan_index["retrieval_hits"] = retrieval_hits
            if chunks:
                scan_index["chunks_meta"] = [
                    pick(
                        ch,
                        "id file_path symbol_name chunk_kind start_line end_line summary_text calls route_method route_path is_middleware middleware_paths is_auth_guard",
                    )
                    for ch in chunks
                ]

            if graph_enabled:
                g_start = monotonic()
                b["scan_index_json"] = scan_index
                auth_chains = self.save_graph(
                    tx,
                    b,
                    facts,
                    chunks=chunks,
                    retrieval_hits=retrieval_hits,
                    is_dynamic=False,
                )
                scan_index["auth_chains"] = auth_chains
                graph_ms = int((monotonic() - g_start) * 1000)
                timings["graph_ms"] = graph_ms

            fields = {
                "scan_index_json": scan_index,
                "stage_timings_json": timings,
            }
            b.update(fields)

            routing = c.get("routing")
            pending_nodes = (
                [
                    n
                    for n in routing["active_nodes"]
                    if not (
                        n == "embedding"
                        and c["models"][routing["effective"]["embedding"]][
                            "declared_strict_local"
                        ]
                    )
                ]
                if routing
                else (["alignment"] if c["ai_provider_mode"] != "disabled" else [])
            )
            if pending_nodes:
                preview_data = self.preview_fields(
                    c,
                    facts,
                    bid,
                    chunks=chunks,
                    retrieval_hits=retrieval_hits,
                    linter_findings=linter_findings,
                )
                if preview_data["preview_json"]["payload"]:
                    fields.update(preview_data)
                    used_models = (
                        [
                            c["models"][routing["effective"][n]]
                            for n in pending_nodes
                            if routing["effective"].get(n)
                        ]
                        if routing
                        else [c["model"]]
                    )
                    stage = (
                        "AI_ANALYZING"
                        if all(m["declared_strict_local"] for m in used_models)
                        else "WAITING_PRIVACY"
                    )
                    advance(tx, b, stage, **fields)
                else:
                    self.plan_or_report(tx, b, **fields)
            else:
                self.plan_or_report(tx, b, **fields)
        self.drive(bid)

    def plan_or_report(self, tx, b, **fields):
        fields.setdefault("error_summary", None)
        c = b["input_snapshot_json"]
        if c["mode"] == "static_only":
            advance(tx, b, "REPORT_GENERATING", execution_scope="static_only", **fields)
        else:
            e2e_plan = build_e2e_plan(self, c)
            if e2e_plan is not None:
                runtime = dict(
                    fields.get("runtime_json") or b.get("runtime_json") or {}
                )
                runtime["e2e_plan"] = e2e_plan
                fields["runtime_json"] = runtime
                b["runtime_json"] = runtime
            advance(
                tx,
                b,
                "WAITING_HUMAN",
                plan_revision=1,
                plan_digest=record_plan(tx, b, b["scan_index_json"]["plan"]),
                **fields,
            )
        if (b["input_snapshot_json"].get("retrieval_config") or {}).get(
            "graph_rag_enabled"
        ) and b.get("scan_index_json"):
            try:
                facts = self.input_source(b["input_snapshot_json"]).read(
                    b["input_snapshot_json"], b["input_snapshot_json"].get("probes", {})
                )
                chunks_meta = (b["scan_index_json"] or {}).get("chunks_meta")
                self.save_graph(tx, b, facts, chunks=chunks_meta, is_dynamic=False)
            except Exception:
                pass

    def cursor(self, bid):
        with self.store.transaction() as tx:
            b = self.batch(tx, bid)
            c = b["input_snapshot_json"]
            result = dict(
                batch_id=bid,
                project_id=b["project_id"],
                mode=c["mode"],
                strict_offline=c["strict_offline"],
                ai_mode=c["ai_provider_mode"],
                current_stage="CANCELLED" if b["cancel_requested"] else b["status"],
                ai_stage="alignment",
            )
            if b["status"] == "AI_ANALYZING" and not b["cancel_requested"]:
                parts = (b.get("preview_json") or {}).get("payload") or []
                idx = (b.get("runtime_json") or {}).get("next_part", 0)
                if (
                    idx < len(parts)
                    and parts[idx].get("node_type") == "cross_verify"
                    and bool((c.get("cross_verify_config") or {}).get("enabled"))
                ):
                    result["ai_stage"] = "cross_verify"
            consents = tx.rows("privacy_consents", batch_id=bid)
            if consents:
                result["privacy_decision"] = consents[-1]["decision"]
            for approval in tx.rows("approval_records", batch_id=bid):
                if approval["action"] != "readonly_export":
                    result.update(
                        human_action=approval["action"],
                        confirm_mutating=approval["confirm_mutating"],
                    )
            return result

    def drive(self, bid):
        try:
            with SafeErrors():
                self.workflow.run(self, bid)
        except Problem:
            self.finish(bid, failed=True)

    def complete(self, bid):
        with self.store.transaction(True) as tx:
            b = self.batch(tx, bid)
            if not b["cancel_requested"] and b["status"] == "REPORT_GENERATING":
                self.publish(tx, b)
        web.settle(self, bid)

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
        self.schedule(self.cancel_after_grace, bid)
        return result

    def cancel_after_grace(self, bid):
        from time import sleep

        deadline = monotonic() + 0.25
        while monotonic() < deadline:
            with self.store.transaction() as tx:
                if not tx.rows(
                    "execution_attempts", batch_id=bid, exec_status="DISPATCHING"
                ):
                    break
            sleep(0.02)
        self.finish(bid)

    def finish(self, bid, failed=False):
        with self.store.transaction(True) as tx:
            b = self.batch(tx, bid)
            if b["status"] in FINAL or not (failed or b["cancel_requested"]):
                return
            self.interrupt_ai(tx, b)
            settle_attempts(tx, b)
            status = "CANCELLED" if b["cancel_requested"] else "FAILED"
            advance(
                tx,
                b,
                status,
                finished_at=now(),
                error_summary="INPUT_OR_SCAN_FAILED" if status == "FAILED" else None,
            )

        web.settle(self, bid)

    def interrupt_ai(self, tx, b):
        for consent in tx.rows("privacy_consents", batch_id=b["id"]):
            for row in tx.rows("ai_dispatches", consent_id=consent["id"]):
                if row["state"] in {"PENDING", "DISPATCHING"}:
                    tx.update(
                        "ai_dispatches",
                        {"id": row["id"]},
                        updated_at=now(),
                        state="CANCELLED"
                        if row["state"] == "PENDING"
                        else "UNKNOWN_OUTCOME",
                    )

    def upgrade_waiting(self, row):
        """S1 waiting batches predate the send manifest and complete case digest."""
        if row["experiment_snapshot_json"].get("rule_version") != "s1.1":
            return
        stage = row["status"]
        if stage not in {"WAITING_PRIVACY", "WAITING_HUMAN"}:
            return
        c = row["input_snapshot_json"]
        fields = {}
        if stage == "WAITING_PRIVACY" and not row["preview_json"]:
            data = self.inputs.read(c, c["probes"])
            conflict(data["hashes"] == c["hashes"])
            _, plan, index = reconcile(data, c)
            fields = self.preview_fields(c, data)
            fields["scan_index_json"] = index | {"plan": plan}
        with self.store.transaction(True) as tx:
            b = self.batch(tx, row["id"])
            if b["cancel_requested"] or b["version"] != row["version"]:
                return
            if stage == "WAITING_HUMAN":
                digest_now = plan_digest(b, tx.rows("test_cases", batch_id=b["id"]))
                if digest_now != b["plan_digest"]:
                    fields = dict(
                        plan_digest=digest_now, plan_revision=b["plan_revision"] + 1
                    )
            if fields:
                advance(tx, b, stage, **fields)

    def recover(self):
        web.recover(self)
        with self.store.transaction() as tx:
            batches = [
                b
                for p in tx.rows("projects", workspace_id=self.workspace)
                for b in tx.rows("audit_batches", project_id=p["id"])
                if b["status"] in ACTIVE
            ]
        for row in batches:
            if row["cancel_requested"]:
                self.finish(row["id"])
        for row in batches:
            if row["cancel_requested"]:
                continue
            bid = row["id"]
            try:
                with SafeErrors():
                    self.upgrade_waiting(row)
            except Problem:
                self.finish(bid, failed=True)
                continue
            with self.store.transaction(True) as tx:
                b = self.batch(tx, bid)
                if b["status"] == "DYNAMIC_TESTING":
                    settle_attempts(tx, b, cancel=False)
                if (
                    b["status"] == "AI_ANALYZING"
                    and (b["runtime_json"] or {}).get("ai_dispatch") == "DISPATCHING"
                ):
                    self.interrupt_ai(tx, b)
                    self.model_gap(tx, b)
                    event(tx, b, "warning", "模型派发结果未知，禁止重发，转人工")
                    self.plan_or_report(
                        tx,
                        b,
                        runtime_json={
                            "ai_dispatch": "UNKNOWN_OUTCOME",
                            "ai_valid": False,
                        },
                    )
            self.schedule(
                self.scan if b["status"] == "STATIC_SCANNING" else self.drive, bid
            )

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
