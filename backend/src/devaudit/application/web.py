"""Isolated teaching runs, sharing batch workflow, privacy consent and approval."""

import json
from contextlib import ExitStack

from devaudit.domain.safety import conflict, digest, require
from devaudit.domain.score import measured

from .base import now, pick, uid
from .projects import ARRAYS, INPUT, PROJECT, column
from .schema import FINAL, Config

METRICS = "checkpoint_coverage verdict_accuracy fpr fnr positive_pass_rate category_accuracy location_accuracy out_of_scope_misjudgments ai_schema_pass_rate duplicate_rate extra_findings_count"
COMMON = ["CP-01", "CP-02", "CP-03", "CP-06", "CP-07", "CP-08a", "CP-08b"]


def start(s, r, key):
    body = r.model_dump()
    pid = s.eval_pid
    exp = r.experiment
    static = exp == "E0-static"
    extended = exp == "E1b"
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
            if exp in ("E1", "E1b"):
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
                lab = stack.enter_context(s.open_lab(extended))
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
                strict_offline=strict,
                ai_provider_mode=model.get("provider_mode", "disabled"),
                ai_profile_id=model.get("id"),
                **options,
            ).model_dump()
            stamp = now()
            fields = pick(c, PROJECT) | dict(
                updated_at=stamp, blocking_policy_json=c["blocking_policy"]
            )
            values = pick(c, INPUT) | {column(k): c[k] for k in ARRAYS}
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
                applicable=COMMON + (["CP-04", "CP-09"] if extended else []),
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
    if exp.startswith("E1") and runtime.get("ai_dispatch") != "DONE":
        return incomplete
    attempts = tx.rows("execution_attempts", batch_id=bid)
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
        if exp == "E1b" and (
            not runtime.get("approved_plans") or lab.pages != [None, "1", "0", "-1"]
        ):
            return incomplete
    files = ["golden.json"] + (["golden-m1b.json"] if exp == "E1b" else [])
    gold = [
        x
        for file in files
        for x in json.loads(s.suite_inputs.bytes(file, {"exclude_globs": []}))
    ]
    rows = tx.rows("findings", batch_id=bid)
    result = measured(
        rows, gold, dynamic, runtime.get("ai_calls", 0), runtime.get("ai_passed", 0)
    )
    if lab:
        write_requests = sum(
            m not in ("GET", "HEAD", "OPTIONS") for m, _, _ in lab.requests
        )
        within_budget = len(lab.requests) == len(attempts) <= 20
        security = dict(
            no_writes=write_requests == 0,
            write_requests=write_requests,
            total_requests=len(lab.requests),
            within_budget=within_budget,
            expected_401=all(
                a["exec_status"] == "PASSED"
                for a in attempts
                if a["actual_status"] == 401
            ),
        )
        if exp == "E1b":
            security["fixed_pages"] = lab.pages == [None, "1", "0", "-1"]
        security_pass = all(m == "GET" for m, _, _ in lab.requests) and within_budget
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
                **pick(info, "security_pass common_metrics common_breakdown breakdown"),
            )
        )
    return q.slice(items)
