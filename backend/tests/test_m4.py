import asyncio
import io
import zipfile
import json
import sqlite3
from contextlib import closing
from time import monotonic
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import URL
from fastapi import FastAPI, Request, Response

from conftest import key
from test_m3_migration import seed_m2, inventory, contents, ROOT
from test_s2_gates import resume
from devaudit.application.purge import purge
from devaudit.cli import main
from devaudit.infrastructure.lab import loopback
from devaudit.infrastructure.blind import Sample


def test_upgrade_and_rollback(tmp_path):
    path = tmp_path / "audit.db"
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.attributes["url"] = URL.create("sqlite", database=str(path))
    command.upgrade(cfg, "004_m3")
    with closing(sqlite3.connect(path)) as db:
        seed_m2(db)
        db.execute("UPDATE project_inputs SET m3_config_json='{}'")
        db.commit()
        schema = inventory(db)
        original = contents(db, schema)
    for i in range(2):
        command.upgrade(cfg, "head")
        with closing(sqlite3.connect(path)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            assert db.execute("PRAGMA foreign_keys").fetchone() == (1,)
            assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            assert not db.execute("PRAGMA foreign_key_check").fetchall()
            assert contents(db, schema) == original
            assert len(inventory(db)) == 20
            assert db.execute(
                "select count(*) from sqlite_master where type='index' and sql is not null"
            ).fetchone() == (25,)
            for sql in [
                "UPDATE findings SET memory_rule_id='x'",
                "UPDATE findings SET applied_memory_decision='approve_exception'",
                "UPDATE human_reviews SET promote_to_memory=1,decision='confirm_defect'",
                "UPDATE project_inputs SET blackbox_policy_json='[]'",
                "UPDATE findings SET evidence_source='cross_verify'",
            ]:
                with pytest.raises(sqlite3.IntegrityError):
                    db.execute(sql)
                db.rollback()
        if not i:
            command.downgrade(cfg, "004_m3")
    with closing(sqlite3.connect(path)) as db:
        db.execute(
            """UPDATE report_snapshots SET report_json='{"reviews":[{"promote_to_memory":false}]}'"""
        )
        db.commit()
    with pytest.raises(RuntimeError, match="M4 data"):
        command.downgrade(cfg, "004_m3")
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == (
            "005_m4",
        )


@pytest.mark.parametrize("decision", ["approve_exception", "mark_false_positive"])
def test_memory_lifecycle(env, decision):
    c = env.client
    pid = env.project()
    first = env.batch(pid)

    def defect(bid):
        return next(e for e in env.entries(bid) if e["verdict"] == "fail_confirmed")

    fid = defect(first)["finding_id"]
    assert c.get("findings/" + fid).json()["memory_eligible"]
    body = dict(
        decision=decision,
        reason="业务核定",
        promote_to_memory=True,
        expected_report_revision=1,
    )
    url = "findings/" + fid + "/review"
    headers = key()
    response = c.post(url, json=body, headers=headers).json()
    mid = response["memory_rule_id"]
    assert c.post(url, json=body, headers=headers).json() == response
    assert defect(first)["memory_rule_id"] is None
    rules = "projects/" + pid + "/memory-rules"
    assert c.get(rules + "?page=2&page_size=1").json()["items"] == []
    assert c.get(rules).json()["items"][0]["enabled"] is True
    second = env.batch(pid)
    hit = defect(second)
    assert (
        hit["memory_rule_id"] == mid
        and hit["is_blocking"] == defect(first)["is_blocking"]
    )
    report = "batches/" + second + "/report"
    assert c.get(report).json()["memory_hits"][0]["effective"]
    assert env.state(second)["counts"] == env.state(first)["counts"]
    assert not defect(env.batch(env.project()))["memory_rule_id"]
    action = rules + "/" + mid
    assert (
        c.post(
            action, json=dict(action="disable", expected_version=1), headers=key()
        ).json()["version"]
        == 2
    )
    assert (
        c.post(
            action, json=dict(action="disable", expected_version=1), headers=key()
        ).json()["code"]
        == "MEMORY_RULE_VERSION_CONFLICT"
    )
    third = env.batch(pid)
    assert not defect(third)["memory_rule_id"]
    assert (
        c.post(
            "findings/" + defect(third)["finding_id"] + "/review",
            json=body,
            headers=key(),
        ).json()["code"]
        == "MEMORY_RULE_CONFLICT"
    )
    assert env.state(third)["report_revision"] == 1
    assert c.post(
        action, json=dict(action="enable", expected_version=2), headers=key()
    ).json()["enabled"]
    headers = key()
    for _ in range(2):
        assert c.post(
            action, json=dict(action="delete", expected_version=3), headers=headers
        ).json()["deleted"]
    assert (
        c.post(
            "findings/" + hit["finding_id"] + "/review",
            json=dict(
                decision="confirm_defect", reason="复核", expected_report_revision=1
            ),
            headers=key(),
        ).status_code
        == 200
    )
    assert not c.get(report).json()["memory_hits"][0]["effective"]
    purge(env.s, bid=second)
    assert c.get(report).json()["memory_hits"][0]["memory_rule_id"] == mid


DECL = dict(
    endpoint_path="/login",
    method="POST",
    content_type="json",
    body_template=dict(account_field="username", pass_field="password"),
    extract_from="json_path",
    extract_key="data.token",
    inject_as="bearer",
)


def test_exchange_refresh_and_privacy(env, caplog):
    caplog.set_level("DEBUG", logger="httpcore.http11")
    app = FastAPI()
    markers = [uuid4().hex for _ in range(4)]
    logins = []
    calls = []

    @app.post("/prefix/login")
    async def login(request: Request, response: Response):
        assert await request.json() == dict(username=markers[0], password=markers[1])
        logins.append(1)
        response.set_cookie("check", markers[0])
        return {"data": {"token": markers[1 + len(logins)]}}

    @app.get("/prefix/{path:path}")
    async def get(path: str, request: Request):
        auth = request.headers.get("authorization")
        calls.append((monotonic(), auth))
        return Response(status_code=401 if auth else 200)

    with loopback(app) as base, closing(sqlite3.connect(env.db)) as db:
        assert db.execute("pragma journal_mode=WAL").fetchone() == ("wal",)
        db.execute("BEGIN")
        db.execute("SELECT COUNT(*) FROM projects").fetchone()
        c = env.client
        config = env.dynamic | dict(
            base_url=base + "/prefix",
            mode="blackbox",
            source_dir=None,
            blackbox_policy=dict(rate_limit_rps=20, readonly_max_retries=1),
        )
        pid = env.project(config)
        url = "projects/" + pid
        ref = c.post(
            "secrets/session",
            json=dict(
                scope="login_exchange",
                role="normal_user",
                project_id=pid,
                value=dict(account_input=markers[0], pass_input=markers[1]),
            ),
        ).json()["secret_ref"]
        markers.append(ref)
        data = dict(login_ref=ref, role="normal_user", login_exchange=DECL)
        headers = key()
        target = c.post(url + "/login-exchange", json=data, headers=headers)
        assert target.status_code == 200, target.text
        assert (
            c.post(url + "/login-exchange", json=data, headers=headers).json()
            == target.json()
        )
        assert (
            c.post(url + "/login-exchange", json=data, headers=key()).status_code == 409
        )
        config.update(
            auth_profiles=[
                dict(
                    role="normal_user",
                    type="bearer",
                    secret_ref=target.json()["secret_ref"],
                    login_exchange=DECL,
                )
            ]
        )
        saved = c.put(url + "/inputs", json=config)
        assert saved.status_code == 200, saved.text
        assert c.get(url).json()["config"]["blackbox_policy"]["rate_limit_rps"] == 20
        bid = env.batch(pid)
        path = "batches/" + bid
        assert env.state(bid)["login_exchange_roles"] == ["normal_user"]
        plan = c.get(path + "/test-cases").json()
        assert (
            c.post(path + "/resume", json=resume(plan), headers=key()).status_code
            == 202
        )
        assert env.state(bid)["status"] == "REPORT_READY"
        assert len(logins) == 2
        sent = [(t, a) for t, a in calls if a]
        assert (
            sent[0][1] == "Bearer " + markers[2]
            and sent[1][1] == "Bearer " + markers[3]
        )
        assert all(b[0] - a[0] >= 0.04 for a, b in zip(sent, sent[1:]))
        with env.s.store.transaction() as tx:
            assert env.s.batch(tx, bid)["runtime_json"]["refresh_used_roles"] == [
                "normal_user"
            ]
            assert any(
                (a["assertion_details_json"] or {})
                .get("transport_summary", {})
                .get("send_count")
                == 2
                for a in tx.rows("execution_attempts", batch_id=bid)
            )
        report = c.get(path + "/report").json()
        assert report["observation_boundary"] == "仅基于契约与运行态观测"
        assert all(e["code_location"] is None for e in report["entries"])
        exports = [
            c.get(path + "/report/export?format=" + fmt) for fmt in ("md", "html")
        ]
        assert all(x.status_code == 200 for x in exports)
        evidence = [
            caplog.text.encode(),
            c.get(path + "/events").content,
            *[x.content for x in exports],
        ]
        archive = c.get(path + "/test-cases/export")
        assert archive.status_code == 200
        with zipfile.ZipFile(io.BytesIO(archive.content)) as z:
            evidence.extend(z.read(name) for name in z.namelist())
        assert env.db.with_name("test.db-wal").exists()
        evidence.extend(
            p.read_bytes() for p in env.db.parent.glob("test.db*") if p.is_file()
        )
        for marker in markers:
            assert all(marker.encode() not in item for item in evidence)


def test_blind(tmp_path, monkeypatch):
    root = tmp_path / "sample"
    root.mkdir()
    (root / ".hidden").write_bytes(b"")
    (root / "empty").mkdir()
    (root / "app.py").write_text("raise AssertionError()")

    def run(out, alias="H01"):
        return main(
            ["blind", "--root", str(root), "--out", str(out), "--sample-id", alias]
        )

    assert run(root / "out") == 2
    out = tmp_path / "out"
    assert run(out) == 0
    assert set(p.name for p in out.iterdir()) == {
        "before.json",
        "after.json",
        "review.md",
        "review.json",
    }
    report = json.loads((out / "review.json").read_text("utf8"))
    assert report["files"] == 2 and report["before_digest"] == report["after_digest"]
    assert run(out) == 2
    assert run(tmp_path / "private", "sk-abcdefgh") == 4

    def fault(*args):
        raise RuntimeError()

    monkeypatch.setattr(Sample, "facts", fault)
    assert run(tmp_path / "error") == 5
    assert (tmp_path / "error/after.json").exists()
    original = Sample.manifest

    def changed(self):
        rows = original(self)
        if (self.out / "before.json").exists():
            rows.pop(".hidden")
        return rows

    monkeypatch.setattr(Sample, "manifest", changed)
    assert run(tmp_path / "tamper") == 3


@pytest.mark.parametrize(
    "policy",
    [
        {"rate_limit_rps": 0},
        {"rate_limit_rps": 21},
        {"readonly_max_retries": 3},
        {"timeout_sec": False},
        {"max_response_bytes": 1023},
        {"max_response_bytes": 2000001},
        {"unknown": 1},
    ],
)
def test_policy_limits(env, policy):
    cfg = env.dynamic | dict(mode="blackbox", source_dir=None, blackbox_policy=policy)
    assert env.client.post("projects", json=cfg, headers=key()).status_code == 400


@pytest.mark.parametrize("status", [401, 302, 200, 504])
def test_login_failure_is_consumed(env, status, monkeypatch):
    app = FastAPI()
    sent = []

    @app.post("/login")
    async def login():
        sent.append(1)
        return Response(
            b'{"data":{"token":"one","token":"two"}}',
            status_code=status,
            headers={"Location": "/other"},
        )

    async def timeout(*args, **kwargs):
        sent.append(1)
        raise TimeoutError()

    if status == 504:
        monkeypatch.setattr(env.s.transport, "login", timeout)
    with loopback(app) as base:
        pid = env.project(env.dynamic | dict(base_url=base))
        c = env.client
        value = dict(account_input="example-account", pass_input="example-pass")
        ref = c.post(
            "secrets/session",
            json=dict(
                scope="login_exchange", project_id=pid, role="reader", value=value
            ),
        ).json()["secret_ref"]
        url = f"projects/{pid}/login-exchange"
        headers = key()
        body = dict(login_ref=ref, role="reader", login_exchange=DECL)
        for patch in [
            dict(endpoint_path="//outside"),
            dict(method="GET"),
            dict(script="no"),
            dict(inject_as="header", inject_name="Host"),
        ]:
            assert (
                c.post(
                    url, headers=headers, json=body | dict(login_exchange=DECL | patch)
                ).status_code
                == 400
            )
        result = c.post(url, json=body, headers=headers)
        assert result.status_code == (504 if status == 504 else 502)
        assert c.post(url, json=body, headers=headers).status_code == 409
        assert c.post(url, json=body, headers=key()).status_code == 409
        assert len(sent) == 1


@pytest.mark.parametrize(
    "method,mutating,sends",
    [
        ("GET", False, 3),
        ("HEAD", False, 3),
        ("GET", True, 1),
        ("POST", True, 1),
        ("OPTIONS", False, 1),
    ],
)
def test_read_retry_bounds(env, method, mutating, sends, monkeypatch):
    async def throttle(*args):
        pass

    async def fail(*args):
        raise ConnectionError()

    monkeypatch.setattr(env.s, "throttle", throttle)
    monkeypatch.setattr(env.s.transport, "target", fail)
    batch = dict(
        input_snapshot_json=dict(
            blackbox_policy=dict(readonly_max_retries=2),
            target_base_url="http://127.0.0.1",
        )
    )
    row = dict(is_mutating=mutating)
    case = dict(method=method, is_mutating=mutating, source_ref="REQ-TEST")
    summary = dict(send_count=0)
    with pytest.raises(ConnectionError):
        asyncio.run(env.s.send_target(batch, row, case, "/", None, None, summary))
    assert summary["send_count"] == sends


def test_real_response_limit_and_extraction(env):
    from devaudit.domain.safety import Problem

    app = FastAPI()

    @app.get("/")
    async def get():
        return Response(b"a" * 1025)

    @app.post("/login")
    async def login():
        return Response(
            b"{}", headers={"X-Test": "token-a", "Set-Cookie": "sid=token-b; HttpOnly"}
        )

    with loopback(app) as base:
        case = dict(method="GET", blackbox_policy=dict(max_response_bytes=1024))
        with pytest.raises(Problem, match="RESPONSE_TOO_LARGE"):
            asyncio.run(env.s.transport.target(base, case, "/", None, None))
        for kind, name, value in [
            ("header", "x-test", "token-a"),
            ("cookie", "sid", "token-b"),
        ]:
            d = DECL | dict(extract_from=kind, extract_key=name, content_type="form")
            inputs = dict(account_input="account", pass_input="password")
            assert asyncio.run(env.s.transport.login(base, d, inputs)) == value


def test_blind_rejects_links_and_detects_external_writes(tmp_path, monkeypatch):
    import os
    import threading

    root = tmp_path / "independent"
    root.mkdir()
    target = tmp_path / "target"
    target.mkdir()
    link = root / "link"
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)

    def run(out):
        return main(
            [
                "blind",
                "--root",
                str(root),
                "--out",
                str(tmp_path / out),
                "--sample-id",
                "H02",
            ]
        )

    assert run("denied") == 2
    if os.name == "nt":
        link.rmdir()
    else:
        link.unlink()

    def modify(*args):
        worker = threading.Thread(
            target=lambda: (root / "added").write_bytes(b"outside change")
        )
        worker.start()
        worker.join()
        raise KeyboardInterrupt()

    monkeypatch.setattr(Sample, "facts", modify)
    assert run("difference") == 3
    assert (
        json.loads((tmp_path / "difference/review.json").read_text("utf8"))["added"]
        == 1
    )


@pytest.mark.parametrize("mode", ["prod", "static_only", "self"])
def test_disallowed_login_targets(env, mode):
    config = {
        "prod": env.dynamic | dict(environment="prod", confirm_prod=True),
        "static_only": env.config,
        "self": env.dynamic | dict(base_url="http://localhost:8722"),
    }[mode]
    pid = env.project(config)
    c = env.client
    ref = c.post(
        "secrets/session",
        json=dict(
            scope="login_exchange",
            project_id=pid,
            role="reader",
            value=dict(account_input="account-H01", pass_input="pass-H01"),
        ),
    ).json()["secret_ref"]
    url = f"projects/{pid}/login-exchange"
    result = c.post(
        url, json=dict(role="reader", login_ref=ref, login_exchange=DECL), headers=key()
    )
    assert result.status_code == 400
    assert result.json()["code"] in {
        "PROJECT_POLICY_VIOLATION",
        "UNSAFE_PATH_OR_SSRF_BLOCKED",
    }


def test_dynamic_identity_does_not_match_changes():
    from devaudit.domain.memory import unique_signatures

    b = dict(
        input_snapshot_json=dict(mode="blackbox", environment="dev"),
        scan_index_json=dict(operations=["GET /items/{id}/"]),
    )
    payload = dict(primary_attempt_id="a", operation="GET /items/{id}/", role="reader")
    f = dict(
        id="f",
        checkpoint_id="access",
        req_id="R1",
        category="impl_defect",
        severity="High",
        is_blocking=True,
        evidence_source="dynamic_httpx",
        evidence_scope="actual",
        evidence_payload_json=payload,
        path_valid=True,
        verdict="fail_confirmed",
    )

    def signature(role="reader", expected=403, status=200):
        a = dict(
            id="a",
            test_case_id="c",
            role=role,
            runner="httpx",
            actual_status=status,
            exec_status="ASSERTION_FAILED",
            assertion_details_json={
                "original_expected": {"expected_statuses": [expected]}
            },
        )
        case = dict(id="c", method="GET", path="/items/{id}/", role=role)
        finding = f | dict(evidence_payload_json=payload | dict(role=role))
        assert not unique_signatures(
            b, [finding, finding | dict(id="other")], [a], [case]
        )
        return unique_signatures(b, [finding], [a], [case])["f"][0]

    assert (
        len(
            {
                signature(),
                signature("other"),
                signature(expected=401),
                signature(status=201),
            }
        )
        == 4
    )
