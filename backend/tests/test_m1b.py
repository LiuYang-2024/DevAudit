import pytest
from conftest import key
from fastapi import FastAPI, Request
from test_s2_gates import consent, edits, resume

from devaudit.application.comparison import classify
from devaudit.application.evaluation import lab_project
from devaudit.application.regression import proposal
from devaudit.cli import SUITE
from devaudit.domain.safety import Problem
from devaudit.infrastructure import agents
from devaudit.infrastructure.lab import lab, loopback


def create_model(env, url):
    return env.client.post(
        "ai-profiles",
        json=dict(
            label="local",
            provider_mode="byom_api",
            preset_type="custom",
            base_url=url,
            model_name="demo",
        ),
        headers=key(),
    ).json()["id"]


def test_routing_freeze_and_consent(env):
    c = env.client
    with lab(SUITE) as mock:
        pid, _ = lab_project(env.s, mock, "E1")
        main = c.get(f"projects/{pid}").json()["config"]["ai_profile_id"]
        second = create_model(env, mock.model_url)
        routes = dict(
            embedding=None, alignment=main, test_gen=second, cross_verify=None
        )
        body = dict(project_id=pid, expected_revision=0, routes=routes)
        assert (
            c.put("ai-routing", json=body | {"routes": {"embedding": None}}).status_code
            == 400
        )
        assert c.put("ai-routing", json=body).json()["revision"] == 1
        assert c.put("ai-routing", json=body).json()["revision"] == 1
        assert c.delete(f"ai-profiles/{second}").status_code == 409
        bid = env.batch(pid)
        url = f"batches/{bid}"
        preview = c.get(url + "/privacy-preview?include_payload=true").json()
        assert preview["payload"]["total"] == 3
        assert {x["ai_profile_id"]: x["nodes"] for x in preview["receivers"]} == {
            main: ["alignment", "cross_verify"],
            second: ["test_gen"],
        }
        routes["test_gen"] = None
        assert c.put("ai-routing", json=body).status_code == 409
        assert (
            c.put("ai-routing", json=body | dict(expected_revision=1)).json()[
                "revision"
            ]
            == 2
        )
        assert env.state(bid)["routing"]["revision"] == 1
        assert c.delete(f"ai-profiles/{second}").status_code == 409
        approval = consent(env, url)
        assert (
            c.patch("ai-profiles/" + second, json={"model_name": "changed"}).status_code
            == 200
        )
        assert (
            c.post(url + "/privacy-consent", json=approval, headers=key()).json()[
                "code"
            ]
            == "PAYLOAD_DIGEST_MISMATCH"
        )
        assert not mock.model_calls
        c.patch("ai-profiles/" + second, json={"model_name": "demo"})
        assert (
            c.post(url + "/privacy-consent", json=approval, headers=key()).status_code
            == 202
        )
        assert mock.model_calls == [p["body"] for p in preview["payload"]["items"]]
        assert env.state(bid)["status"] == "WAITING_HUMAN"


def test_agent_policy(env, monkeypatch):
    c = env.client
    assert any(
        x["allowlist_id"] == "gemini"
        for x in c.get("ai-profiles/detect-local").json()["items"]
    )
    mock = FastAPI()
    packets = []

    @mock.post("/v1/proposals")
    async def respond(r: Request):
        p = await r.json()
        packets.append(p)
        return dict(
            version="0.3", task_id=p["task_id"], node_type=p["node_type"], proposals=[]
        )

    with loopback(mock) as url:
        policy = {
            "agents": [
                dict(
                    allowlist_id="local",
                    label="agent",
                    provider_mode="http_mcp_agent",
                    base_url=url + "/v1/proposals",
                    requires_secret=False,
                    models=["m"],
                )
            ]
        }
        import json

        monkeypatch.setattr(agents, "read", lambda *_: (json.dumps(policy).encode(), 1))
        assert (
            c.get("ai-profiles/detect-local").json()["items"][-1]["availability"]
            == "available"
        )
        body = dict(
            allowlist_id="local",
            label="model",
            provider_mode="http_mcp_agent",
            model_name="m",
        )
        for patch in (
            {"args": []},
            {"command": "abc"},
            {"base_url": url},
            {"allowlist_id": "unknown"},
            {"model_name": "bad"},
            {"declared_strict_local": True},
        ):
            assert (
                c.post("ai-profiles", json=body | patch, headers=key()).status_code
                == 400
            )
        mid = c.post("ai-profiles", json=body, headers=key()).json()["id"]
        assert (
            c.post(
                "ai-profiles/" + mid + "/self-check", json={"strict_offline": True}
            ).json()["code"]
            == "STRICT_OFFLINE_CONFLICT"
        )
        assert not packets
        assert (
            c.post("ai-profiles/" + mid + "/self-check", json={}).json()["status"]
            == "ok"
        )
        bid = env.batch(
            env.project(
                env.config | dict(ai_provider_mode="http_mcp_agent", ai_profile_id=mid)
            )
        )
        endpoint = "batches/" + bid
        decision = consent(env, endpoint)
        policy["agents"][0]["label"] = "changed"
        assert (
            c.post(
                endpoint + "/privacy-consent", json=decision, headers=key()
            ).status_code
            == 409
        )
        assert len(packets) == 1
        policy["agents"] *= 2
        assert len(c.get("ai-profiles/detect-local").json()["items"]) == 1


def test_manual_locations_and_clear(env):
    c = env.client
    cfg = env.config | dict(manual_api_doc_path=str(SUITE / "docs/api.md"))
    pid = env.project(cfg)
    assert (
        c.get("projects/" + pid).json()["config"]["manual_api_doc_path"]
        == "./docs/api.md"
    )
    f = next(x for x in env.entries(env.batch(pid)) if x["checkpoint_id"] == "CP-04")
    detail = c.get("findings/" + f["finding_id"]).json()
    loc = detail["locations"]
    assert detail["verdict"] == "fail_confirmed" and [x["kind"] for x in loc] == [
        "md",
        "openapi",
        "ast",
    ]
    assert loc[0]["start"] == 9 and loc[0]["ref"] == "docs/api.md#response"
    assert loc[1]["ref"].endswith("/properties/created_at")
    assert loc[2]["ref"] == "src/api/report.py" and loc[2]["start"] == 5
    for bad in ("../escape.md", "openapi.yaml", "https://invalid.invalid/doc.md"):
        assert (
            c.put(
                "projects/" + pid + "/inputs", json=cfg | dict(manual_api_doc_path=bad)
            ).status_code
            == 400
        )
    assert (
        c.put("projects/" + pid + "/inputs", json=env.config).json()["config"][
            "manual_api_doc_path"
        ]
        is None
    )
    assert not any(x["checkpoint_id"] == "CP-04" for x in env.entries(env.batch(pid)))


def test_web_approved_regression(env):
    c = env.client
    with lab(SUITE) as model:
        mid = create_model(env, model.model_url)
        request = dict(suite="demo-report-app", experiment="E1b", ai_profile_id=mid)
        headers = key()
        first = c.post("eval/runs", json=request, headers=headers)
        assert first.status_code == 202, first.text
        assert c.post("eval/runs", json=request, headers=headers).json() == first.json()
        assert c.post("eval/runs", json=request, headers=key()).status_code == 409
        bid = first.json()["batch_id"]
        url = "batches/" + bid
        assert c.get("projects").json()["total"] == 0
        assert c.get("projects/" + env.state(bid)["project_id"]).status_code == 404
        assert c.get("eval/runs").json()["items"][0]["metrics"] is None
        assert env.state(bid)["status"] == "WAITING_PRIVACY" and not model.model_calls
        assert (
            c.post(
                url + "/privacy-consent", json=consent(env, url), headers=key()
            ).status_code
            == 202
        )
        plan = c.get(url + "/test-cases").json()
        assert plan["fuzz"]["max_requests"] == 3 and not plan["fuzz"]["enabled"]
        approved = c.put(
            url + "/test-cases",
            json=edits(plan) | dict(fuzz_enabled=True),
            headers=key(),
        ).json()
        assert approved["plan_digest"] != plan["plan_digest"]
        assert (
            c.post(url + "/resume", json=resume(approved), headers=key()).json()["code"]
            == "PLAN_MODIFIED"
        )
        sandbox = env.s.labs[bid][1]
        assert not sandbox.requests
        assert (
            c.post(
                url + "/resume", json=resume(approved, confirm_fuzz=True), headers=key()
            ).status_code
            == 202
        )
        assert len(sandbox.requests) == 16 and all(
            m == "GET" for m, _, _ in sandbox.requests
        )
        assert sandbox.pages == [None, "1", "0", "-1"]
        report = c.get(url + "/report").json()
        assert [x["actual_status"] for x in report["extension_attempts"]] == [
            200,
            500,
            500,
        ]
        assert sum(report["by_status"].values()) == 13
        issue = next(f for f in report["entries"] if f["checkpoint_id"] == "CP-09")
        detail = c.get("findings/" + issue["finding_id"]).json()
        assert (
            detail["verdict"] == "fail_confirmed"
            and len(detail["attempts_summary"]) == 3
        )
        row = c.get("eval/runs?experiment=E1b").json()["items"][0]
        assert row["comparable"] and row["security_pass"], row
        assert row["breakdown"]["verdict_accuracy"] == dict(numerator=9, denominator=9)
        assert row["common_breakdown"]["verdict_accuracy"] == dict(
            numerator=7, denominator=7
        )
        assert not env.s.labs


def test_web_static_and_cancel(env):
    c = env.client
    body = dict(suite="demo-report-app", experiment="E0-static")
    for patch in (
        dict(experiment="E1"),
        dict(ai_profile_id="x"),
        dict(base_url="http://127.0.0.1"),
    ):
        assert c.post("eval/runs", json=body | patch, headers=key()).status_code == 400
    assert c.post("eval/runs", json=body, headers=key()).status_code == 202
    row = c.get("eval/runs").json()["items"][0]
    assert (
        row["status"] == "REPORT_READY"
        and row["metrics"]["ai_schema_pass_rate"] is None
    )
    bid = c.post("eval/runs", json=body | dict(experiment="E0"), headers=key()).json()[
        "batch_id"
    ]
    assert env.state(bid)["status"] == "WAITING_HUMAN"
    c.post(
        f"batches/{bid}/cancel",
        json={"expected_version": env.state(bid)["version"]},
        headers=key(),
    )
    row = c.get("eval/runs?page_size=1").json()["items"][0]
    assert (
        row["status"] == "CANCELLED"
        and row["metrics"] is None
        and not row["comparable"]
    )


def test_history_and_locks(env):
    c = env.client
    pid = env.project()
    one, two = env.batch(pid), env.batch(pid)
    assert (
        c.get(f"projects/{pid}/batches?page_size=1").json()["items"][0]["batch_id"]
        == two
    )
    url = f"projects/{pid}/compare?base_batch_id={one}&target_batch_id={two}"
    assert sum(c.get(url).json()["counts"].values()) == 0
    assert c.get(url + "&page=2").status_code == 400
    assert (
        c.get(url + "&base_revision=1&target_revision=2").json()["code"]
        == "BATCH_VERSION_CONFLICT"
    )
    assert c.get(url + "&base_revision=1&target_revision=1&page=2").status_code == 200
    other = env.batch(env.project())
    assert c.get(url.replace(two, other)).status_code == 404


@pytest.mark.parametrize(
    "base,target,kind",
    [
        ("fail_confirmed", "pass", "fixed_verified"),
        ("pass", "fail_confirmed", "regressed"),
        ("insufficient_evidence", "fail_confirmed", "evidence_upgraded"),
        (None, "fail_confirmed", "new_issue"),
        ("fail_confirmed", None, "untested_in_target"),
    ],
)
def test_priority(base, target, kind):
    def row(v):
        return (
            [
                dict(
                    verdict=v,
                    scope="same",
                    verified=v != "insufficient_evidence",
                    dynamic=True,
                    passed=v == "pass",
                )
            ]
            if v
            else []
        )

    assert classify(row(base), row(target))[0] == kind
    incomplete = row("pass")
    incomplete[0]["passed"] = False
    assert classify(row("fail_confirmed"), incomplete)[0] == "untested_in_target"


def test_extension_policy(env):
    with lab(SUITE) as sandbox:
        pid, _ = lab_project(env.s, sandbox, "E0")
        bid = env.batch(pid)
        with env.s.store.transaction() as tx:
            b = env.s.batch(tx, bid)
            rows = tx.rows("test_cases", batch_id=bid)
        with pytest.raises(Problem):
            proposal(b, rows, True)
        for x in rows:
            x["selected"] = True
        samples = proposal(b, rows)["case_ids"]
        assert not set(samples) & {x["id"] for x in rows if x["is_mutating"]}
        for setting in (
            dict(environment="dev"),
            dict(target_base_url="https://example.invalid"),
        ):
            with pytest.raises(Problem):
                proposal(
                    b | dict(input_snapshot_json=b["input_snapshot_json"] | setting),
                    rows[:1],
                    True,
                )
        assert not sandbox.requests


def test_manual_missing_and_serialization_alias(env):
    from devaudit.domain.manual import differences
    from devaudit.infrastructure.contracts import contract
    from devaudit.infrastructure.syntax import parse_routes

    cfg = dict(source_dir="./src", manual_api_doc_path="./api.md", blocking_policy={})
    data = dict(
        manual="# GET /reports\n## Response 200\n- createdAt",
        declared=None,
        routes={"operations": {}},
        hashes={},
    )
    assert list(differences(data, cfg, {}))[0]["verdict"] == "insufficient_evidence"
    data["routes"] = parse_routes(
        {
            "app.py": 'app=FastAPI()\nclass Row(BaseModel):\n    created_at:str=Field(serialization_alias="createdAt")\n@app.get("/reports",response_model=Row)\ndef reports(): pass'
        }
    )
    assert data["routes"]["operations"]["GET /reports"]["response_fields"]["createdAt"]
    assert not list(differences(data, cfg, {}))
    data["routes"] = {"operations": {}}
    spec = """openapi: 3.1.0
components:
  schemas:
    Row: {type: object, properties: {created_at: {type: string}}}
paths:
  /reports:
    get:
      responses:
        '200':
          description: OK
          content:
            application/json:
              schema: {$ref: '#/components/schemas/Row'}
"""
    data["declared"] = contract(spec, "./spec.yaml", env.s.cleaner)
    f = list(differences(data, cfg, {}))[0]
    assert (
        f["evidence_payload_json"]["locations"][1]["ref"]
        == "spec.yaml#/components/schemas/Row/properties/created_at"
    )


def test_real_comparison_and_custom_exclusion(env):
    c = env.client
    with lab(SUITE) as sandbox:
        pid, _ = lab_project(env.s, sandbox, "E0")

        def run(custom=False):
            bid = env.batch(pid)
            url = "batches/" + bid
            plan = c.get(url + "/test-cases").json()
            if custom:
                body = edits(plan)
                for item, case in zip(body["cases"], plan["cases"]):
                    if (
                        case["path"] == "/reports/export"
                        and case["role"] == "normal_user"
                    ):
                        item.update(
                            custom_expected=dict(expected_statuses=[403, 404]),
                            override_reason="test",
                        )
                plan = c.put(url + "/test-cases", json=body, headers=key()).json()
            assert (
                c.post(url + "/resume", json=resume(plan), headers=key()).status_code
                == 202
            )
            return bid

        first = run()
        original = env.s.transport.target

        async def corrected(base, case, path, auth, key):
            if path == "/reports/export" and case["role"] == "normal_user":
                return 403, "application/json", b"{}"
            return await original(base, case, path, auth, key)

        env.s.transport.target = corrected
        fixed = run()
        custom = run(True)

        def compare(a, b):
            return c.get(
                f"projects/{pid}/compare?base_batch_id={a}&target_batch_id={b}"
            ).json()

        assert compare(first, fixed)["counts"]["fixed_verified"] == 1
        assert compare(fixed, first)["counts"]["regressed"] == 1
        assert compare(first, custom)["counts"]["untested_in_target"] == 1
        assert not compare(first, custom)["counts"]["fixed_verified"]


def test_cli_closed_when_isolation_unavailable(env, monkeypatch):
    monkeypatch.setattr(
        agents,
        "read",
        lambda *_: (
            b"agents: [{allowlist_id: test, label: test, provider_mode: local_cli_agent, models: [m], executable: relative, sha256: fake, args: [--offline, --no-tools, --json]}]",
            1,
        ),
    )
    c = env.client
    assert (
        c.get("ai-profiles/detect-local").json()["items"][-1]["availability"]
        == "blocked"
    )
    for patch in (
        {},
        {"secret_ref": None},
        {"args": []},
        {"base_url": None},
        {"preset_type": "custom"},
    ):
        assert (
            c.post(
                "ai-profiles",
                json=dict(
                    label="test",
                    provider_mode="local_cli_agent",
                    allowlist_id="test",
                    model_name="m",
                )
                | patch,
                headers=key(),
            ).status_code
            == 400
        )


def test_unapproved_web_no_score(env):
    c = env.client
    with lab(SUITE) as mock:
        mid = create_model(env, mock.model_url)
        req = dict(suite="demo-report-app", experiment="E1b", ai_profile_id=mid)
        assert (
            c.post(
                "eval/runs", json=req | dict(strict_offline=True), headers=key()
            ).json()["code"]
            == "STRICT_OFFLINE_CONFLICT"
        )
        result = c.post("eval/runs", json=req, headers=key()).json()
        url = "batches/" + result["batch_id"]
        c.post(
            url + "/privacy-consent",
            json=consent(env, url, "fallback_deterministic"),
            headers=key(),
        )
        c.post(
            url + "/resume",
            json=dict(
                action="static_only_report",
                expected_version=c.get(url).json()["version"],
            ),
            headers=key(),
        )
        row = c.get("eval/runs").json()["items"][0]
        assert not row["comparable"] and row["metrics"] is None and not mock.model_calls
