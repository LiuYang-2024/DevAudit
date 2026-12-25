from statistics import median
from time import monotonic

from devaudit.domain.safety import Problem, canonical, digest, require
from devaudit.domain.score import measured, score
from devaudit.domain.static import reconcile

from .base import now, pick, uid
from .batches import EXPERIMENT, TIMES
from .models import candidate_result, evidence_index
from .schema import (
    Candidate,
    Config,
    Consent,
    Edit,
    Preview,
    Profile,
    Resume,
    SavePlan,
    Secret,
)
from .web import COMMON, e4_e2e_config, evaluate_m2_metrics, evaluate_m3_metrics


def evaluate(service, read_gold):
    config = Config(
        name="demo",
        mode="static_only",
        version_ref="v1",
        source_dir="./src",
        requirements_path="./docs/requirements.md",
        test_records_path="./tests/test_report.md",
        contract_rules_path="./docs/contract_rules.yaml",
        openapi_ref="./openapi.yaml",
    ).model_dump()
    durations = []
    hashes = None
    for _ in range(3):
        start = monotonic()
        data = service.inputs.read(config, {})
        require(hashes is None or hashes == data["hashes"])
        hashes = data["hashes"]
        predictions, _, _ = reconcile(data, config)
        durations.append(round((monotonic() - start) * 1000))
    gold = read_gold()
    measured_result = measured(predictions, gold, False)
    metrics, checks, passed = [
        measured_result[k] for k in ("metrics", "checkpoints", "passed")
    ]
    experiment = EXPERIMENT | {
        "dataset_version": digest(hashes),
        "gold_digest": digest(gold),
        "experiment": "E0-static",
        "scoring_version": "1",
        "applicable": COMMON,
        "scope": "static_only",
    }
    timings = TIMES | {
        "static_ms": median(durations),
        "slow_static_ms": max(durations),
        "runs": durations,
    }
    canary = "synthetic-" + uid()
    service.cleaner.remember(canary)
    # Exercise a separate synthetic input through the actual static and persistence paths.
    synthetic = data | {
        "requirements": data["requirements"]
        + "\n| REQ-S | Example | admin | future | scope | "
        + canary
        + " |"
    }
    trial, _, _ = reconcile(synthetic, config)
    require(canary in canonical(trial))
    clean = service.cleaner.clean(
        {
            "entries": trial,
            "headers": {"Authorization": "Bearer " + canary},
            "nested": [{"key": canary}],
        }
    )
    leaks = canonical(clean).count(canary)
    passed = passed and not leaks
    result = {
        **measured_result,
        "run_id": uid(),
        "experiment": "E0-static",
        "metrics": metrics,
        "security_pass": None,
        "security": {
            "scope": "static_only",
            "dynamic_requests": 0,
            "write_requests": 0,
            "synthetic_redaction": leaks == 0,
            "synthetic_leaks": leaks,
        },
        "synthetic_leaks": leaks,
        "checkpoints": checks,
        "timings": timings,
        "snapshot": experiment,
        "passed": passed,
    }
    with service.store.transaction(True) as tx:
        details = result | {"redaction_probe": clean["nested"] if not leaks else None}
        tx.insert(
            "eval_runs",
            id=result["run_id"],
            workspace_id=service.workspace,
            suite_name="demo-report-app",
            experiment_snapshot_json=experiment,
            **metrics,
            details_json=details,
            created_at=now(),
        )
        require(canary not in canonical(tx.get("eval_runs", id=result["run_id"])))
    return service.cleaner.clean(result)


def lab_project(service, sandbox, experiment):
    extended = experiment in ("E1b", "E2", "E3", "E4")
    rag_enabled = experiment in ("E2", "E3", "E4")
    graph_enabled = experiment in ("E3", "E4")
    is_e4 = experiment == "E4"
    config = Config(
        name="demo",
        mode="whitebox",
        version_ref="v1",
        environment="local",
        source_dir="./src",
        requirements_path="./docs/requirements.md",
        test_records_path="./tests/test_report.md",
        contract_rules_path="./docs/contract_rules.yaml",
        openapi_ref="./openapi.yaml",
        linter_config_path="./.importlinter" if is_e4 else None,
        linter_enabled=is_e4,
        strict_offline=experiment == "E0",
        base_url=sandbox.url,
        frontend_url=sandbox.url if is_e4 else None,
        allowed_methods=["GET", "DELETE"],
        sample_vars={"report_id": "rpt-demo-001"},
        retrieval_config=dict(
            code_rag_enabled=rag_enabled,
            graph_rag_enabled=graph_enabled,
            top_k=5,
        ),
    ).model_dump()
    if extended:
        service.teaching_url = sandbox.url
        config["manual_api_doc_path"] = "./docs/api.md"
    pid = service.save(config, uid())["project_id"]
    if extended:
        service.teaching_pid = pid
    for role, value in sandbox.keys.items():
        ref = service.secret(
            Secret(scope="target", project_id=pid, role=role, value=value)
        )["secret_ref"]
        config["auth_profiles"].append(
            dict(role=role, type="bearer", header_name=None, secret_ref=ref)
        )
    if experiment in ("E1", "E1b", "E2", "E3", "E4"):
        ref = service.secret(Secret(scope="ai", value=sandbox.model_key))["secret_ref"]
        model = Profile(
            label="loopback",
            provider_mode="byom_api",
            preset_type="openai_compatible",
            base_url=sandbox.model_url,
            model_name="mock-v1",
            secret_ref=ref,
        )
        mid = service.save_profile(model.model_dump(), uid())["id"]
        config.update(ai_provider_mode="byom_api", ai_profile_id=mid)
    if is_e4:
        config["e2e_config"] = e4_e2e_config()
        config["cross_verify_config"] = {
            "enabled": True,
            "independent_prompt": True,
            "max_candidates": 16,
        }
    service.save(config, uid(), pid)
    return pid, config


def exercise_confirmation(service, bid, plan, sandbox):
    cases = [
        Edit(
            **pick(row, "case_id selected path_params custom_expected override_reason")
        )
        for row in plan["cases"]
    ]
    write = next(
        i
        for i, row in enumerate(plan["cases"])
        if row["is_mutating"] and row["role"] == "admin"
    )
    require(not any(row["selected"] and row["is_mutating"] for row in plan["cases"]))
    cases[write].selected = True
    dirty = service.gate(
        bid,
        uid(),
        25,
        SavePlan(expected_plan_revision=plan["plan_revision"], cases=cases),
    )
    count = len(sandbox.requests)
    try:
        service.gate(
            bid,
            uid(),
            26,
            Resume(
                action="run_dynamic",
                expected_version=dirty["version"],
                expected_plan_revision=dirty["plan_revision"],
                plan_digest=dirty["plan_digest"],
            ),
        )
    except Problem as exc:
        require(
            exc.body["code"] == "MUTATING_CONFIRM_REQUIRED"
            and len(sandbox.requests) == count
        )
    else:
        return False
    cases[write].selected = False
    service.gate(
        bid,
        uid(),
        25,
        SavePlan(expected_plan_revision=dirty["plan_revision"], cases=cases),
    )
    return True


def evaluate_dynamic(
    service, read_gold, sandbox, experiment, read_gold_m2=None, read_gold_m3=None
):
    extended = experiment in ("E1b", "E2", "E3", "E4")
    uses_ai = experiment in ("E1", "E1b", "E2", "E3", "E4")
    is_e4 = experiment == "E4"
    pid, config = lab_project(service, sandbox, experiment)
    if uses_ai:
        sandbox.reply = None
    secrets = [*sandbox.keys.values(), sandbox.model_key]
    durations = []
    samples = []
    hashes = None
    leaks = valid = 0
    secure = {"write_confirmation": True, "expected_401": True, "no_writes": True}
    m2_result = None
    m3_result = None
    expected_calls_per_run = 2 if is_e4 else (1 if uses_ai else 0)
    for _ in range(3):
        bid = service.start(pid, uid())["batch_id"]
        if uses_ai:
            preview = service.read(16, bid, Preview(include_payload=True))
            batch = service.read(18, bid, None)
            service.gate(
                bid,
                uid(),
                17,
                Consent(
                    expected_version=batch["version"],
                    decision="allow_once",
                    payload_digest=preview["payload_digest"],
                ),
            )
            signed_bodies = [p["body"] for p in preview["payload"]["items"]]
            require(sandbox.model_calls[-len(signed_bodies) :] == signed_bodies)
        plan = service.read(24, bid, None)
        secure["write_confirmation"] &= exercise_confirmation(
            service, bid, plan, sandbox
        )
        plan = service.read(24, bid, None)
        use_e2e = bool(is_e4 and (plan.get("e2e") or {}).get("available"))
        if extended:
            cases = [
                Edit(
                    **pick(
                        row,
                        "case_id selected path_params custom_expected override_reason",
                    )
                )
                for row in plan["cases"]
            ]
            service.gate(
                bid,
                uid(),
                25,
                SavePlan(
                    expected_plan_revision=plan["plan_revision"],
                    cases=cases,
                    fuzz_enabled=True,
                    e2e_enabled=use_e2e,
                ),
            )
            plan = service.read(24, bid, None)
        service.gate(
            bid,
            uid(),
            26,
            Resume(
                action="run_dynamic",
                confirm_fuzz=extended,
                confirm_e2e=use_e2e,
                expected_version=plan["version"],
                expected_plan_revision=plan["plan_revision"],
                plan_digest=plan["plan_digest"],
            ),
        )
        report = service.read(28, bid, None)
        records = report["case_attempts_summary"]
        secure["expected_401"] &= (
            sum(
                r["actual_status"] == 401 and r["exec_status"] == "PASSED"
                for r in records
            )
            == (4 if extended else 3)
            and "CIRCUIT_BROKEN" not in report["by_status"]
        )
        secure["no_writes"] &= all(m == "GET" for m, _, _ in sandbox.requests)
        with service.store.transaction() as tx:
            batch = service.batch(tx, bid)
            predictions = tx.rows("findings", batch_id=bid)
            artifacts = tx.rows("e2e_artifacts", batch_id=bid)
            samples.append(predictions)
            require(hashes is None or hashes == batch["input_snapshot_json"]["hashes"])
            hashes = batch["input_snapshot_json"]["hashes"]
            durations.append(batch["stage_timings_json"])
            rt = batch["runtime_json"] or {}
            if is_e4:
                valid += int(rt.get("ai_passed", 0))
            else:
                valid += int(
                    rt.get("ai_valid", False)
                    and any(
                        f["evidence_source"] == "llm_proposal"
                        and f["evidence_verified"]
                        and f["verdict"] == "needs_human_review"
                        for f in predictions
                    )
                )
            outputs = canonical(
                [
                    batch,
                    report,
                    predictions,
                    sandbox.model_calls,
                    tx.rows("execution_attempts", batch_id=bid),
                    tx.rows("batch_events", batch_id=bid),
                    tx.rows("code_chunks", batch_id=bid),
                    tx.rows("batch_graphs", batch_id=bid),
                    artifacts,
                ]
            )
            leaks += sum(outputs.count(value) for value in secrets)
            if experiment in ("E2", "E3", "E4") and read_gold_m2 is not None:
                facts = service.inputs.read(config, {})
                m2_result = evaluate_m2_metrics(
                    service, tx, batch, read_gold_m2(), facts
                )
            if is_e4 and read_gold_m3 is not None:
                m3_result = evaluate_m3_metrics(
                    service, tx, batch, read_gold_m3(), predictions, artifacts, secrets=secrets
                )
    index = evidence_index(service.inputs.read(config, {}))
    fake = Candidate.model_validate(
        {
            "title": "invalid citation",
            "category": "unverified",
            "severity": "High",
            "rationale": "probe",
            "fix": "review",
            "citations": [
                {
                    "kind": "code",
                    "operation": "GET /health",
                    "file": "fake.py",
                    "line": 1,
                    "quote": "absent",
                }
            ],
        }
    )
    secure["hallucination_rejected"] = not candidate_result(index, fake)[
        "evidence_verified"
    ]
    secure["synthetic_redaction"] = leaks == 0
    secure["model_boundary"] = (
        len(sandbox.model_calls) == (expected_calls_per_run * 3 if uses_ai else 0)
        and valid == len(sandbox.model_calls)
        and all(sandbox.authenticated)
    )
    if m3_result is not None:
        secure.update(m3_result["security_gates"])
    gold = read_gold()
    metrics, checks, passed = score(predictions, gold, dynamic=True)
    passed = passed and all(score(rows, gold, dynamic=True)[2] for rows in samples)
    if sandbox.model_calls:
        metrics["ai_schema_pass_rate"] = valid / len(sandbox.model_calls)
    snapshot = batch["experiment_snapshot_json"] | {
        "gold_digest": digest(gold),
        "experiment": experiment,
        "scoring_version": "1",
        "applicable": COMMON
        + (["CP-04", "CP-09"] if extended else [])
        + (["CP-M2-01", "CP-M2-02", "CP-M2-03"] if experiment in ("E2", "E3", "E4") else [])
        + (["CP-05", "CP-M3-01", "CP-M3-02"] if is_e4 else []),
        "scope": "dynamic",
    }
    timing_keys = list(TIMES) + [
        k
        for k in ("linter_ms", "rag_ms", "graph_ms", "cross_verify_ms", "e2e_ms")
        if all(k in row for row in durations)
    ]
    timings = {stage: median(row[stage] for row in durations) for stage in timing_keys}
    timings.update(
        runs=durations,
        slow={stage: max(row[stage] for row in durations) for stage in timing_keys},
    )
    if extended:
        secure["fixed_pages"] = (
            sandbox.pages == [None, "1", "0", "-1"] * 3
            and len(sandbox.requests) <= 3 * 20
        )
        snapshot["engine"] = "schemathesis"
    extra_metrics = {}
    if m2_result is not None:
        extra_metrics.update(
            m2_metrics=m2_result["m2_metrics"],
            m2_breakdown=m2_result["m2_breakdown"],
        )
        passed = passed and bool(m2_result["m2_future_clean"])
    if m3_result is not None:
        extra_metrics.update(
            m3_metrics=m3_result["m3_metrics"],
            m3_breakdown=m3_result["m3_breakdown"],
            cost_comparison=m3_result["cost_comparison"],
        )
    result = dict(
        run_id=uid(),
        experiment=experiment,
        metrics=metrics,
        security_pass=all(secure.values()),
        security=secure,
        synthetic_leaks=leaks,
        checkpoints=checks,
        timings=timings,
        snapshot=snapshot,
        by_status=report["by_status"],
        model_calls=len(sandbox.model_calls),
        requests=len(sandbox.requests),
        pages=sandbox.pages,
        write_requests=sum(
            m not in ("GET", "HEAD", "OPTIONS") for m, _, _ in sandbox.requests
        ),
        extension_attempts=report["extension_attempts"],
        passed=passed and all(secure.values()),
        **extra_metrics,
    )
    result = measured(predictions, gold, True, len(sandbox.model_calls), valid) | result
    with service.store.transaction(True) as tx:
        tx.insert(
            "eval_runs",
            id=result["run_id"],
            workspace_id=service.workspace,
            suite_name="demo-report-app",
            experiment_snapshot_json=snapshot,
            **metrics,
            details_json=result,
            created_at=now(),
        )
    return service.cleaner.clean(result)
