import html
import io
import json
import zipfile

import pytest
from conftest import key

from devaudit.application.evaluation import lab_project
from devaudit.application.plans import plan_digest
from devaudit.bootstrap import service_for
from devaudit.cli import SUITE
from devaudit.domain.safety import canonical, digest
from devaudit.infrastructure.lab import lab
from devaudit.infrastructure.vault import Vault


@pytest.fixture
def sandbox():
    with lab(SUITE) as state:
        yield state


def start(env, sandbox, exp="E0"):
    pid, _ = lab_project(env.s, sandbox, exp)
    bid = env.batch(pid)
    return f"batches/{bid}", bid


def edits(plan, export=False):
    return dict(
        expected_plan_revision=plan["plan_revision"],
        confirm_readonly_export=export,
        cases=[
            {
                k: case[k]
                for k in (
                    "case_id",
                    "selected",
                    "path_params",
                    "custom_expected",
                    "override_reason",
                )
            }
            for case in plan["cases"]
        ],
    )


def resume(plan, **extra):
    return dict(
        action="run_dynamic",
        expected_version=plan["version"],
        expected_plan_revision=plan["plan_revision"],
        plan_digest=plan["plan_digest"],
        **extra,
    )


def consent(env, url, decision="allow_once"):
    preview = env.client.get(url + "/privacy-preview").json()
    return dict(
        decision=decision,
        expected_version=env.client.get(url).json()["version"],
        payload_digest=preview["payload_digest"],
    )


@pytest.mark.parametrize("preset", ["ollama", "gemini", "openai_compatible"])
def test_model_probe_self_check(env, sandbox, preset):
    c = env.client
    profile = dict(
        label="local",
        provider_mode="byom_api",
        base_url=sandbox.model_url,
        preset_type=preset,
        model_name="tiny",
        declared_strict_local=True,
    )
    if preset != "ollama":
        profile["secret_ref"] = c.post(
            "secrets/session", json={"scope": "ai", "value": sandbox.model_key}
        ).json()["secret_ref"]
    mid = c.post("ai-profiles", json=profile, headers=key()).json()["id"]
    url = f"ai-profiles/{mid}/self-check"
    assert c.post(url, json={}).json()["status"] == "ok"
    assert "REQ-" not in canonical(sandbox.model_calls)
    sandbox.reply = "not json"
    bad = c.post(url, json={"strict_offline": True})
    assert bad.status_code == 200 and bad.json()["status"] == "failed"
    assert (
        bad.json()["error_code"] == "INVALID_MODEL_JSON"
        and bad.json()["json_valid"] is False
    )
    assert c.get("ai-profiles").json()["items"][0]["last_check_status"] == "failed"


def test_strict_or_and_local_declaration(env, sandbox):
    c = env.client
    profile = dict(
        label="local",
        provider_mode="byom_api",
        base_url=sandbox.model_url,
        preset_type="ollama",
        model_name="tiny",
    )
    mid = c.post("ai-profiles", json=profile, headers=key()).json()["id"]
    pid = env.project(env.dynamic)
    for payload in [
        {"strict_offline": True},
        {"project_id": pid, "strict_offline": False},
    ]:
        response = c.post(f"ai-profiles/{mid}/self-check", json=payload)
        assert (
            response.status_code == 400
            and response.json()["code"] == "STRICT_OFFLINE_CONFLICT"
        )
    assert (
        c.post(
            "ai-profiles",
            json=profile
            | {"declared_strict_local": True, "base_url": "https://example.invalid"},
            headers=key(),
        ).status_code
        == 400
    )
    disabled = c.post(
        "ai-profiles", json=dict(label="off", provider_mode="disabled"), headers=key()
    ).json()["id"]
    assert (
        c.post(f"ai-profiles/{disabled}/self-check", json={}).json()["status"]
        == "skipped"
    )
    assert not sandbox.model_calls
    c.patch(f"ai-profiles/{mid}", json={"declared_strict_local": True})
    bid = env.batch(
        env.project(
            env.dynamic | {"ai_provider_mode": "byom_api", "ai_profile_id": mid}
        )
    )
    assert env.state(bid)["status"] == "WAITING_HUMAN" and len(sandbox.model_calls) == 1


def test_preview_double_pause_ai_d3_and_replay(env, sandbox):
    url, bid = start(env, sandbox, "E1")
    c = env.client
    assert env.state(bid)["status"] == "WAITING_PRIVACY"
    mid = env.state(bid)["ai_profile_id"]
    preview = c.get(url + "/privacy-preview?include_payload=true").json()
    assert (
        c.get(url + "/privacy-preview?include_payload=true&page=2").json()["payload"][
            "items"
        ]
        == []
    )
    assert c.get(url + "/privacy-preview?download=true").status_code == 400
    download = c.get(url + "/privacy-preview?include_payload=true&download=true")
    assert "attachment" in download.headers["content-disposition"]
    assert download.json()["payload"] == preview["payload"]["items"]
    assert digest(download.json()["payload"]) == preview["payload_digest"]
    assert (
        sandbox.model_key not in download.text and "Authorization" not in download.text
    )
    body = consent(env, url)
    endpoint = url + "/privacy-consent"
    headers = key()
    assert (
        c.post(
            endpoint, json=body | {"payload_digest": "a" * 64}, headers=headers
        ).json()["code"]
        == "PAYLOAD_DIGEST_MISMATCH"
    )
    env.s.vault = Vault(env.s.cleaner)
    error = c.post(endpoint, json=body, headers=headers)
    assert (
        error.status_code == 409
        and error.json()["ai_profile_id"] == mid
        and not sandbox.model_calls
    )
    assert (
        c.post(
            "secrets/session",
            json={"scope": "ai", "ai_profile_id": mid, "value": sandbox.model_key},
        ).status_code
        == 200
    )
    fake = dict(
        title="proposal",
        category="unverified",
        severity="High",
        rationale="check",
        fix="review",
        citations=[
            dict(
                kind="code", file="ghost.py", line=2, operation="GET /health", quote="x"
            )
        ],
    )
    sandbox.reply = {"candidates": [fake]}
    response = c.post(endpoint, json=body, headers=headers)
    assert response.status_code == 202 and response.json()["ai_profile_id"] == mid
    assert c.post(endpoint, json=body, headers=headers).json() == response.json()
    assert env.state(bid)["status"] == "WAITING_HUMAN"
    assert sandbox.model_calls == [preview["payload"]["items"][0]["body"]]
    entry = next(x for x in env.entries(bid) if x["evidence_source"] == "llm_proposal")
    assert (
        not entry["evidence_verified"]
        and not entry["path_valid"]
        and "拦截" in entry["evidence_scope"]
    )
    with env.s.store.transaction() as tx:
        assert [r["state"] for r in tx.rows("ai_dispatches")] == ["DONE"]
    assert env.s.workflow.path.is_file()
    for path in [env.db, env.s.workflow.path]:
        assert sandbox.model_key.encode() not in path.read_bytes()
    assert b"REQ-003" not in env.s.workflow.path.read_bytes()


def test_ai_fallback_no_key_and_dispatch_interrupted(env, sandbox):
    url, bid = start(env, sandbox, "E1")
    env.s.vault = Vault(env.s.cleaner)
    assert (
        env.client.post(
            url + "/privacy-consent",
            json=consent(env, url, "fallback_deterministic"),
            headers=key(),
        ).json()["status"]
        == "WAITING_HUMAN"
    )
    url, bid = start(env, sandbox, "E1")
    env.s.schedule = lambda *args: None
    assert (
        env.client.post(
            url + "/privacy-consent", json=consent(env, url), headers=key()
        ).status_code
        == 202
    )
    with env.s.store.transaction(True) as tx:
        env.s.claim_model(tx, env.s.batch(tx, bid))
    recovered = service_for(SUITE, env.db, None)
    recovered.recover()
    recovered.recover()
    assert env.state(bid)["status"] == "WAITING_HUMAN" and sandbox.model_calls == []
    with env.s.store.transaction() as tx:
        assert [r["state"] for r in tx.rows("ai_dispatches")] == ["UNKNOWN_OUTCOME"]


@pytest.mark.parametrize("op", [17, 25, 26])
def test_cancel_before_gate_commit(env, sandbox, op):
    url, bid = start(env, sandbox, "E1" if op == 17 else "E0")
    c = env.client
    plan = c.get(url + "/test-cases").json() if op != 17 else None
    payload = (
        consent(env, url)
        if op == 17
        else edits(plan, True)
        if op == 25
        else resume(plan)
    )
    env.s.schedule = lambda *args: None
    assert (
        c.post(
            url + "/cancel",
            headers=key(),
            json=dict(expected_version=env.state(bid)["version"]),
        ).status_code
        == 202
    )
    path = {17: "privacy-consent", 25: "test-cases", 26: "resume"}[op]
    result = c.request(
        "PUT" if op == 25 else "POST", url + "/" + path, headers=key(), json=payload
    )
    assert result.status_code == 409 and result.json()["code"] == "STATE_CONFLICT"
    with env.s.store.transaction() as tx:
        assert not tx.rows("approval_records") and not tx.rows("privacy_consents")
    assert not sandbox.model_calls and not sandbox.requests


def test_plan_export_intersection_revisions_no_credentials(env, sandbox):
    url, bid = start(env, sandbox)
    c = env.client
    path = url + "/test-cases"
    plan = c.get(path).json()
    assert c.get(path + "/export").status_code == 409
    payload = edits(plan, True)
    for row, case in zip(payload["cases"], plan["cases"]):
        if case["is_mutating"]:
            row["selected"] = True
    assert (
        c.put(
            path, json=payload | {"cases": payload["cases"][:-1]}, headers=key()
        ).status_code
        == 400
    )
    headers = key()
    saved = c.put(path, json=payload, headers=headers)
    assert saved.status_code == 200 and saved.json()["readonly_export_eligible"]
    assert c.put(path, json=payload, headers=headers).json() == saved.json()
    assert (
        c.post(url + "/resume", json=resume(plan), headers=key()).json()["code"]
        == "PLAN_MODIFIED"
    )
    export = c.get(path + "/export")
    assert (
        export.status_code == 200
        and export.headers["content-type"] == "application/zip"
    )
    with zipfile.ZipFile(io.BytesIO(export.content)) as archive:
        manifest = archive.read("manifest.json")
        code = archive.read("test_approved.py")
        compile(code, "test_approved.py", "exec")
        assert all(
            value.encode() not in manifest + code for value in sandbox.keys.values()
        )
        assert (
            b"secret_ref" not in manifest
            and b"DELETE" not in manifest
            and b"${ENV_ADMIN}" in manifest
        )
        assert len(json.loads(manifest)["case_ids"]) == 11
    new = c.get(path).json()
    assert (
        c.post(url + "/resume", json=resume(new), headers=key()).json()["code"]
        == "MUTATING_CONFIRM_REQUIRED"
    )
    assert not c.put(path, json=edits(new), headers=key()).json()[
        "readonly_export_eligible"
    ]
    assert not sandbox.requests


def test_ac16_independent_dynamic_and_static_batches(env, sandbox):
    pid, _ = lab_project(env.s, sandbox, "E0")
    c = env.client
    dynamic = env.batch(pid)
    url = f"batches/{dynamic}"
    plan = c.get(url + "/test-cases").json()
    assert c.get(url + "/report").status_code == 409
    headers = key()
    submitted = c.post(url + "/resume", json=resume(plan), headers=headers)
    assert (
        submitted.status_code == 202 and submitted.json()["status"] == "DYNAMIC_TESTING"
    )
    assert (
        c.post(url + "/resume", json=resume(plan), headers=headers).json()
        == submitted.json()
    )
    report = c.get(url + "/report").json()
    assert len(sandbox.requests) == 11 and report["by_status"] == {
        "PASSED": 10,
        "ASSERTION_FAILED": 1,
    }
    assert (
        report["requirements"] == 10
        and report["checkpoints"] == report["findings"] == 8
        and report["cases"] == 14
    )
    assert (
        report["execution_scope"] == "dynamic"
        and report["delivery_recommendation"] == "BLOCKED"
    )
    assert all(r["attempt_id"] for r in report["case_attempts_summary"])
    assert any(
        "仅验证 HTTP 状态码" in f["evidence_scope"]
        for f in report["entries"]
        if f["verdict"] == "pass"
    )
    assert c.get(url + "/test-cases").json()["readonly_export_eligible"]
    assert c.get(url + "/test-cases/export").status_code == 200
    static = env.batch(pid)
    assert static != dynamic
    env.s.vault = Vault(env.s.cleaner)
    url = f"batches/{static}"
    assert (
        c.post(
            url + "/resume",
            json=dict(
                action="static_only_report",
                expected_version=env.state(static)["version"],
            ),
            headers=key(),
        ).status_code
        == 202
    )
    assert c.get(url + "/report").json()["execution_scope"] == "static_only"
    assert len(sandbox.requests) == 11


@pytest.mark.parametrize("received", [0, 1])
def test_ac20_crash_registered_before_or_after_send(env, sandbox, received):
    import asyncio

    from devaudit.application.plans import auth_for, render_path

    url, bid = start(env, sandbox)
    c = env.client
    plan = c.get(url + "/test-cases").json()
    save = edits(plan)
    for row, case in zip(save["cases"], plan["cases"]):
        row["selected"] = case["is_mutating"] and case["role"] == "admin"
    submitted = c.put(url + "/test-cases", json=save, headers=key()).json()
    env.s.schedule = lambda *args: None
    assert (
        c.post(
            url + "/resume",
            json=resume(submitted, confirm_mutating=True),
            headers=key(),
        ).status_code
        == 202
    )
    b, attempt, case = env.s.claim_target(bid, "admin")
    if received:
        status, _, _ = asyncio.run(
            env.s.transport.target(
                sandbox.url,
                case,
                render_path(case),
                auth_for(b, "admin"),
                sandbox.keys["admin"],
            )
        )
        assert status == 200
    assert len(sandbox.requests) == received
    reboot = service_for(SUITE, env.db, None)
    reboot.recover()
    reboot.recover()
    assert len(sandbox.requests) == received
    report = c.get(url + "/report").json()
    assert report["by_status"] == {"UNKNOWN_OUTCOME": 1}
    entry = next(x for x in report["entries"] if x["title"] == "写入结果未知")
    assert entry["is_blocking"] and entry["verdict"] == "needs_human_review"
    detail = c.get("findings/" + entry["finding_id"]).json()
    assert detail["attempts_summary"] == report["case_attempts_summary"]
    assert detail["attempts_summary"][0]["attempt_id"] == attempt["id"]
    assert detail["exchange"]["attempt_id"] == attempt["id"]
    assert detail["exchange"]["role"] == "admin"
    with env.s.store.transaction() as tx:
        payload = tx.get("findings", id=entry["finding_id"])["evidence_payload_json"]
        assert payload["primary_attempt_id"] == payload["attempt_id"] == attempt["id"]
    assert (
        c.post(
            "findings/" + entry["finding_id"] + "/review",
            json=dict(
                attempt_id=attempt["id"],
                reason="手动核对",
                decision="resolve_unknown_outcome",
                expected_report_revision=1,
            ),
            headers=key(),
        ).status_code
        == 200
    )
    assert len(sandbox.requests) == received


def test_d3_rebind_frozen_target_retry_same_key_and_pending_recovery(env, sandbox):
    pid, config = lab_project(env.s, sandbox, "E0")
    c = env.client
    bid = env.batch(pid)
    url = f"batches/{bid}"
    plan = c.get(url + "/test-cases").json()
    assert c.put(f"projects/{pid}/inputs", json=env.dynamic).status_code == 200
    env.s.vault = Vault(env.s.cleaner)
    headers = key()

    def run():
        return c.post(url + "/resume", json=resume(plan), headers=headers)

    result = run()
    assert (
        result.status_code == 409
        and result.json()["roles"] == ["admin", "normal_user"]
        and not sandbox.requests
    )

    def refill():
        for auth in config["auth_profiles"]:
            role = auth["role"]
            req = dict(
                scope="target", batch_id=bid, role=role, value=sandbox.keys[role]
            )
            assert (
                c.post("secrets/session", json=req).json()["secret_ref"]
                == auth["secret_ref"]
            )

    refill()
    env.s.schedule = lambda *args: None
    assert run().status_code == 202 and not sandbox.requests
    reboot = service_for(SUITE, env.db, None)
    reboot.recover()
    assert (
        reboot.read(18, bid, None)["error_code"] == "SECRET_REAUTH_REQUIRED"
        and not sandbox.requests
    )
    from devaudit.application.schema import Secret

    for role, value in sandbox.keys.items():
        reboot.secret(Secret(scope="target", batch_id=bid, role=role, value=value))
    assert env.state(bid)["status"] == "REPORT_READY" and len(sandbox.requests) == 11
    assert run().status_code == 202 and len(sandbox.requests) == 11


def test_missing_roles_skip_without_blocking(env, sandbox):
    bid = env.batch(env.project(env.dynamic | {"base_url": sandbox.url}))
    url = f"batches/{bid}"
    plan = env.client.get(url + "/test-cases").json()
    assert (
        env.client.post(url + "/resume", json=resume(plan), headers=key()).status_code
        == 202
    )
    report = env.client.get(url + "/report").json()
    assert report["by_status"] == {"PASSED": 5, "SKIPPED_MISSING_CRED": 8}
    assert all(r[2] == "anonymous" for r in sandbox.requests)


@pytest.mark.parametrize("threshold,expected", [(1, 2), (2, 1), (3, 0)])
def test_401_per_role_threshold(env, sandbox, threshold, expected):
    url, bid = start(env, sandbox)
    env.s.threshold = threshold
    plan = env.client.get(url + "/test-cases").json()
    original = env.s.transport.target

    async def expire(base, case, path, auth, value):
        if case["role"] == "admin":
            return 401, "application/json", b"{}"
        return await original(base, case, path, auth, value)

    env.s.transport.target = expire
    assert (
        env.client.post(url + "/resume", json=resume(plan), headers=key()).status_code
        == 202
    )
    report = env.client.get(url + "/report").json()
    records = report["case_attempts_summary"]
    assert sum(r["exec_status"] == "CIRCUIT_BROKEN" for r in records) == expected
    assert (
        sum(
            r["actual_status"] == 401
            and r["role"] == "anonymous"
            and r["exec_status"] == "PASSED"
            for r in records
        )
        == 3
    )
    assert (
        sum(r["actual_status"] == 403 and r["role"] == "normal_user" for r in records)
        == 2
    )
    for r in records:
        if r["exec_status"] == "CIRCUIT_BROKEN":
            assert r["role"] == "admin"


def test_custom_expected_separate_original_and_traceability(env, sandbox):
    url, bid = start(env, sandbox)
    c = env.client
    plan = c.get(url + "/test-cases").json()
    body = edits(plan)
    i = next(
        i
        for i, x in enumerate(plan["cases"])
        if x["role"] == "normal_user" and x["path"] == "/reports/export"
    )
    edit = body["cases"][i]
    edit["custom_expected"] = dict(
        expected_statuses=[200],
        content_type="application/json",
        json_path={"$[0]": "rpt-demo-001"},
        body_contains=["rpt-demo"],
        body_not_contains=["error"],
    )
    assert c.put(url + "/test-cases", json=body, headers=key()).status_code == 400
    edit["override_reason"] = "观察现状"
    assert c.put(url + "/test-cases", json=body, headers=key()).status_code == 200
    plan = c.get(url + "/test-cases").json()
    row = plan["cases"][i]
    assert (
        row["overrides_requirement_expectation"]
        and row["overridden_by"] == "local_admin"
        and row["overridden_at"]
    )
    assert (
        row["original_expected"] == {"expected_statuses": [403]}
        and row["linked_req_version"] == "v1"
    )
    assert c.post(url + "/resume", json=resume(plan), headers=key()).status_code == 202
    report = c.get(url + "/report").json()
    assert report["by_status"]["PASSED_CUSTOM"] == 1
    assert any(
        f["category"] == "impl_defect" and f["verdict"] == "fail_confirmed"
        for f in report["entries"]
    )


def test_revision_download_isolation_and_escape(env):
    bid = env.batch(env.project())
    c = env.client
    url = f"batches/{bid}/report"
    report = c.get(url).json()
    issue = next(r for r in report["entries"] if r["verdict"] == "fail_confirmed")
    reason = "<script>revision_two</script>"
    result = c.post(
        "findings/" + issue["finding_id"] + "/review",
        headers=key(),
        json=dict(
            decision="approve_exception", expected_report_revision=1, reason=reason
        ),
    )
    assert result.status_code == 200
    current = c.get(url).json()
    assert (
        current["counts"] == report["counts"]
        and current["exceptions"][0]["report_revision"] == 2
    )
    for fmt in ["html", "md"]:
        old = c.get(url + f"/export?format={fmt}&report_revision=1")
        latest = c.get(url + f"/export?format={fmt}")
        assert (
            old.headers["x-report-revision"] == "1"
            and latest.headers["x-report-revision"] == "2"
        )
        assert "revision_two" not in old.text and "revision_two" not in latest.text
        assert "approve_exception" not in old.text and "approve_exception" in latest.text
        assert "attachment" in old.headers["content-disposition"]
        if fmt == "html":
            assert "<script>" not in latest.text
    assert c.get(url + "/export?format=md&report_revision=9").status_code == 404
    assert c.get(url + "/export?format=pdf").status_code == 400


@pytest.mark.parametrize("custom", [False, True])
@pytest.mark.parametrize("normal, admin", [("a", "z"), ("z", "a")])
@pytest.mark.parametrize(
    "build",
    ["verified_match", "user_declared_only", "unverifiable", "mismatch_detected"],
)
def test_dynamic_review_evidence(env, sandbox, build, custom, normal, admin):
    url, bid = start(env, sandbox)
    c = env.client
    checkpoint = "REQ-003:access:GET /reports/export"
    original = next(x for x in env.entries(bid) if x["checkpoint_id"] == checkpoint)
    fid = original["finding_id"]
    source = "api/report.py:24-25"
    assert original["evidence_source"] == "deterministic_ast"
    assert c.get("findings/" + fid).json()["code_location"] == source

    # Reverse the case ID order and seal the corresponding plan before OP-25.
    with env.s.store.transaction(True) as tx:
        manifest = env.s.batch(tx, bid)["build_manifest_json"]
        tx.update(
            "audit_batches",
            {"id": bid},
            build_manifest_json=manifest | {"build_consistency": build},
        )
        for role, case_id in [
            ("admin", admin),
            ("normal_user", normal),
            ("anonymous", "m"),
        ]:
            case = tx.get("test_cases", batch_id=bid, source_ref=checkpoint, role=role)
            tx.update("test_cases", {"id": case["id"]}, id=case_id)
        digest = plan_digest(env.s.batch(tx, bid), tx.rows("test_cases", batch_id=bid))
        tx.update("audit_batches", {"id": bid}, plan_digest=digest)
    body = edits(c.get(url + "/test-cases").json())
    if custom:
        row = next(x for x in body["cases"] if x["case_id"] == normal)
        row.update(
            custom_expected={"expected_statuses": [200]}, override_reason="观察现状"
        )
    plan = c.put(url + "/test-cases", json=body, headers=key()).json()
    assert c.post(url + "/resume", json=resume(plan), headers=key()).status_code == 202
    with env.s.store.transaction() as tx:
        finding = tx.get("findings", id=fid)
        attempt = tx.get("execution_attempts", test_case_id=normal)
        payload = finding["evidence_payload_json"]
        assert payload["primary_attempt_id"] == attempt["id"]
        assert attempt["exec_status"] == (
            "PASSED_CUSTOM" if custom else "ASSERTION_FAILED"
        )

    verified = build == "verified_match"
    location = source if verified else "GET /reports/export [role=normal_user]"

    def check(entry):
        assert entry["verdict"] == "fail_confirmed"
        assert entry["location_ref"] == location
        assert entry["symbol_aligned"] is (True if verified else None)
        if not verified:
            assert (
                build in entry["evidence_scope"] and "未核验" in entry["evidence_scope"]
            )

    check(finding)
    assert payload.get("code_location") == (source if verified else None)
    for legacy in [False, True]:
        if legacy:
            # Simulate an unmodified pre-fix database and its published revision.
            with env.s.store.transaction(True) as tx:
                old = dict(
                    location_ref=source, symbol_aligned=True, evidence_scope="旧实跑"
                )
                tx.update(
                    "findings",
                    {"id": fid},
                    **old,
                    evidence_payload_json={
                        "operation": "GET /reports/export",
                        "check": "access",
                        "code_location": source,
                    },
                )
                snap = tx.get("report_snapshots", batch_id=bid, report_revision=1)
                report = snap["report_json"]
                next(x for x in report["entries"] if x["finding_id"] == fid).update(old)
                tx.update("report_snapshots", {"id": snap["id"]}, report_json=report)
        detail = c.get("findings/" + fid).json()
        check(detail)
        assert detail["code_location"] == (source if verified else None)
        exchange = detail["exchange"]
        assert (
            exchange["attempt_id"] == attempt["id"]
            and exchange["role"] == "normal_user"
        )
        assert exchange["response"]["status"] == 200
        assert exchange["assertions"]["original_expected"] == {
            "expected_statuses": [403]
        }
        assert exchange["assertions"]["original_passed"] is False
        assert exchange["assertions"]["passed"] is custom
        assert len(detail["attempts_summary"]) == 3
        check(next(x for x in env.entries(bid) if x["finding_id"] == fid))
        report = c.get(url + "/report").json()
        check(next(x for x in report["entries"] if x["finding_id"] == fid))
        for fmt in ["html", "md"]:
            export = c.get(url + f"/report/export?format={fmt}&report_revision=1")
            assert export.headers["x-report-revision"] == "1"
            raw = html.unescape(export.text)
            assert build in raw and source not in raw
            assert all(f"{k} · {v}" in raw for k,v in report["counts"].items())
            assert all(f"finding_id={e['finding_id']}" in raw for e in report["entries"])
            assert "verdict=fail_confirmed" in raw
    with env.s.store.transaction() as tx:
        assert tx.get("findings", id=fid)["location_ref"] == source
        assert (
            tx.get("report_snapshots", batch_id=bid)["report_json"]
            == snap["report_json"]
        )


def test_unselected_role_does_not_show_another_roles_success(env, sandbox):
    url, bid = start(env, sandbox)
    c = env.client
    plan = c.get(url + "/test-cases").json()
    body = edits(plan)
    for row, case in zip(body["cases"], plan["cases"]):
        if case["path"] == "/reports/export" and case["role"] == "normal_user":
            row["selected"] = False
        if case["is_mutating"] and case["role"] == "admin":
            row["selected"] = True
    saved = c.put(url + "/test-cases", json=body, headers=key()).json()
    assert (
        c.post(
            url + "/resume", json=resume(saved, confirm_mutating=True), headers=key()
        ).status_code
        == 202
    )
    entries = env.entries(bid)
    issue = next(
        x for x in entries if x["checkpoint_id"] == "REQ-003:access:GET /reports/export"
    )
    detail = c.get("findings/" + issue["finding_id"]).json()
    assert detail["verdict"] == "insufficient_evidence"
    assert detail["exchange"] is None and len(detail["attempts_summary"]) == 2
    assert detail["location_ref"] == "GET /reports/export [role=normal_user]"
    write = next(x for x in entries if ":write:" in x["checkpoint_id"])
    detail = c.get("findings/" + write["finding_id"]).json()
    with env.s.store.transaction() as tx:
        payload = tx.get("findings", id=write["finding_id"])["evidence_payload_json"]
        assert payload["primary_attempt_id"] == detail["exchange"]["attempt_id"]
    assert detail["exchange"]["role"] == "admin" and detail["code_location"] is None


def test_production_policy_server_rejects_confirmed_write(env, sandbox):
    bid = env.batch(
        env.project(
            env.dynamic
            | {"environment": "prod", "confirm_prod": True, "base_url": sandbox.url}
        )
    )
    url = f"batches/{bid}"
    plan = env.client.get(url + "/test-cases").json()
    body = edits(plan)
    for row, case in zip(body["cases"], plan["cases"]):
        if case["is_mutating"] and case["role"] == "anonymous":
            row["selected"] = True
    submitted = env.client.put(url + "/test-cases", json=body, headers=key()).json()
    error = env.client.post(
        url + "/resume", json=resume(submitted, confirm_mutating=True), headers=key()
    )
    assert (
        error.status_code == 400 and error.json()["code"] == "PROJECT_POLICY_VIOLATION"
    )
    assert not sandbox.requests and env.state(bid)["status"] == "WAITING_HUMAN"


def test_cancel_during_write_and_late_success(env, sandbox):
    from devaudit.application.schema import Cancel

    url, bid = start(env, sandbox)
    plan = env.client.get(url + "/test-cases").json()
    body = edits(plan)
    for row, case in zip(body["cases"], plan["cases"]):
        row["selected"] = case["is_mutating"] and case["role"] == "admin"
    saved = env.client.put(url + "/test-cases", json=body, headers=key()).json()
    env.s.schedule = lambda *args: None
    accepted = env.client.post(
        url + "/resume", json=resume(saved, confirm_mutating=True), headers=key()
    ).json()
    _, row, _ = env.s.claim_target(bid, "admin")
    env.s.cancel(bid, "cancel", Cancel(expected_version=accepted["version"]))
    env.s.cancel_after_grace(bid)
    env.s.save_result(bid, row, {"exec_status": "PASSED", "actual_status": 200})
    assert env.state(bid)["status"] == "CANCELLED"
    with env.s.store.transaction() as tx:
        assert (
            tx.get("execution_attempts", id=row["id"])["exec_status"]
            == "UNKNOWN_OUTCOME"
        )
        assert (
            tx.get("findings", title="写入结果未知")["evidence_payload_json"][
                "attempt_id"
            ]
            == row["id"]
        )


def test_assertion_failures_and_expected_401_reset():
    from devaudit.application.execution import verdict_for

    original = {"expected_statuses": [200]}
    case = {
        "original_expected_json": original,
        "custom_expected_json": None,
        "role": "admin",
    }
    for clause in [
        {"body_contains": ["absent"]},
        {"body_not_contains": ["error"]},
        {"json_path": {"$.a": True}},
        {"json_path": {"$.a[9]": 4}},
        {"content_type": "text/plain"},
    ]:
        result = verdict_for(
            case | {"custom_expected_json": original | clause},
            200,
            "application/json",
            b'{"a":1,"error":true}',
        )
        assert (
            result["exec_status"] == "ASSERTION_FAILED"
            and result["assertion_details_json"]["original_passed"]
        )
    denied = verdict_for(
        case | {"original_expected_json": {"expected_statuses": [401]}}, 401, "", b""
    )
    assert (
        denied["exec_status"] == "PASSED"
        and not denied["assertion_details_json"]["unexpected_401"]
    )


def test_e1_candidates_facts_and_redaction(env, sandbox):
    url, bid = start(env, sandbox, "E1")
    candidate = {
        "title": "check",
        "rationale": "review",
        "category": "unverified",
        "severity": "Medium",
        "fix": "review",
    }
    citations = [
        dict(
            kind="code",
            operation="GET /reports/export",
            file="api/report.py",
            line=1,
            quote="from",
        ),
        dict(
            kind="contract",
            operation="GET /admin/audit-logs",
            quote="responses",
            claim="missing_403",
        ),
        dict(
            kind="code",
            operation="GET /reports/export",
            file="api/report.py",
            line=24,
            quote="export_report",
            claim="declaration",
        ),
    ]
    sandbox.reply = {
        "candidates": [
            candidate | {"citations": [ref], "rationale": sandbox.model_key}
            for ref in citations
        ]
    }
    response = env.client.post(
        url + "/privacy-consent", json=consent(env, url), headers=key()
    )
    assert response.status_code == 202
    findings = [x for x in env.entries(bid) if x["evidence_source"] == "llm_proposal"]
    assert [x["evidence_verified"] for x in findings] == [False, False, True]
    assert (
        findings[0]["symbol_aligned"] is False
        and findings[1]["evidence_support"] == "contradicted_by_fact"
    )
    assert (
        findings[2]["verdict"] == "needs_human_review"
        and findings[2]["evidence_support"] == "supported_by_fact"
    )
    assert sandbox.model_key.encode() not in env.db.read_bytes()


def test_s1_waiting_digest_upgrade_once(env):
    bid = env.batch(env.project(env.dynamic))
    with env.s.store.transaction(True) as tx:
        tx.update(
            "audit_batches",
            {"id": bid},
            experiment_snapshot_json={"rule_version": "s1.1"},
            plan_digest="a" * 64,
        )
    env.s.recover()
    env.s.recover()
    plan = env.client.get(f"batches/{bid}/test-cases").json()
    assert plan["plan_revision"] == 2 and plan["plan_digest"] != "a" * 64


@pytest.mark.parametrize("experiment", ["E0", "E1"])
def test_cli_dynamic_regression(tmp_path, capsys, experiment):
    from devaudit.cli import main

    assert (
        main(
            [
                "eval",
                "--suite",
                "demo-report-app",
                "--experiment",
                experiment,
                "--database",
                str(tmp_path / "eval.db"),
            ]
        )
        == 0
    )
    result = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert (
        result["security_pass"]
        and result["requests"] == 33
        and result["synthetic_leaks"] == 0
    )
    assert (
        result["metrics"]["positive_pass_rate"] == 1 and result["metrics"]["fpr"] == 0
    )
    assert result["model_calls"] == (3 if experiment == "E1" else 0)
    assert result["metrics"]["location_accuracy"] == 1
    assert (
        result["checkpoints"]["CP-02"]["location"]
        == "GET /reports/export [role=normal_user]"
    )


def test_exported_suite_actual_loopback_execution(env, sandbox, tmp_path):
    import os
    import subprocess
    import sys

    url, _ = start(env, sandbox)
    path = url + "/test-cases"
    plan = env.client.get(path).json()
    body = edits(plan, True)
    for row, case in zip(body["cases"], plan["cases"]):
        row["selected"] = case["path"] in {"/health", "/reports/export"} and case[
            "role"
        ] in {"admin", "anonymous"}
    assert env.client.put(path, json=body, headers=key()).status_code == 200
    response = env.client.get(path + "/export")
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert set(archive.namelist()) == {"test_approved.py", "manifest.json"}
        for name in archive.namelist():
            (tmp_path / name).write_bytes(archive.read(name))
    child_env = {
        k: v
        for k, v in os.environ.items()
        if k.upper() in {"SYSTEMROOT", "TEMP", "TMP", "PATH"}
    }
    child_env["ENV_ADMIN"] = sandbox.keys["admin"]
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "test_approved.py"],
        cwd=tmp_path,
        env=child_env,
        capture_output=True,
        timeout=30,
    )
    assert sandbox.keys["admin"].encode() not in run.stdout + run.stderr
    assert run.returncode == 0 and len(sandbox.requests) == 3


def test_gate_same_key_concurrent_single_approval(env, sandbox):
    from concurrent.futures import ThreadPoolExecutor

    url, bid = start(env, sandbox)
    plan = env.client.get(url + "/test-cases").json()
    env.s.schedule = lambda *args: None
    headers = key()

    def submit():
        return env.client.post(url + "/resume", headers=headers, json=resume(plan))

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(submit) for _ in range(2)]
        results = [job.result(timeout=8) for job in futures]
    assert all(r.status_code == 202 for r in results)
    assert results[0].json() == results[1].json()
    with env.s.store.transaction() as tx:
        assert len(tx.rows("approval_records", batch_id=bid)) == 1
        assert (
            len(tx.rows("execution_attempts", batch_id=bid, exec_status="PENDING"))
            == 11
        )


def test_missing_sample_edit_and_skipped_attempt(env, sandbox):
    url, bid = start(env, sandbox)
    plan = env.client.get(url + "/test-cases").json()
    payload = edits(plan, True)
    index = next(
        i
        for i, row in enumerate(plan["cases"])
        if row["role"] == "admin" and row["path"].endswith("/summary")
    )
    row = payload["cases"][index]
    row.update(selected=False, path_params={})
    assert (
        env.client.put(url + "/test-cases", headers=key(), json=payload).status_code
        == 200
    )
    assert (
        env.client.get(url + "/test-cases").json()["cases"][index]["param_state"]
        == "missing"
    )
    with env.s.store.transaction() as tx:
        assert (
            tx.get("execution_attempts", test_case_id=row["case_id"])["exec_status"]
            == "SKIPPED_MISSING_PARAM"
        )
    assert not sandbox.requests
