"""Real console process, Vite output, SQLite and isolated teaching application."""

import asyncio
import io
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import zipfile
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from devaudit.cli import SUITE, main
from devaudit.infrastructure.lab import demo, loopback


class Session:
    def __init__(self, client, evidence):
        self.client = client
        self.evidence = evidence

    def send(self, method, path, body=None, expected=200, headers=None):
        response = self.client.request(
            method,
            "/api/v1/" + path,
            json=body,
            headers={"Idempotency-Key": uuid4().hex, **(headers or {})},
        )
        self.evidence.append(response.content)
        assert response.status_code == expected, (method, path, response.status_code)
        return response

    def get(self, path):
        return self.send("GET", path).json()

    def post(self, path, body=None, status=200):
        return self.send("POST", path, body, status).json()

    def wait(self, path, status):
        deadline = time.monotonic() + 12
        while True:
            batch = self.get(path)
            if batch["status"] == status:
                return batch
            assert batch["status"] not in {"FAILED", "CANCELLED", "REPORT_READY"}
            assert time.monotonic() < deadline
            time.sleep(0.04)

    def start(self, pid):
        batch = self.post(f"projects/{pid}/batches", status=202)
        return "batches/" + batch["batch_id"]


@contextmanager
def serving(root, db, secrets, evidence):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    command = shutil.which("devaudit", path=str(Path(sys.executable).parent))
    assert command
    token = uuid4().hex
    secrets.append(token)
    with subprocess.Popen(
        [
            command,
            "serve",
            "--root",
            str(root),
            "--database",
            str(db),
            "--port",
            str(port),
        ],
        env={**os.environ, "DEVAUDIT_TOKEN": token, "PYTHONUTF8": "1"},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ) as process:
        try:
            link = process.stdout.readline().decode().strip()
            assert link.startswith(origin + "/?code=")
            secrets.append(link.split("?code=")[1])
            with httpx.Client(base_url=origin, trust_env=False, timeout=10) as c:
                deadline = time.monotonic() + 10
                while True:
                    try:
                        r = c.get(link)
                        break
                    except httpx.ConnectError:
                        assert time.monotonic() < deadline and process.poll() is None
                        time.sleep(0.04)
                assert r.status_code == 303 and r.headers["location"] == "/"
                cookie = r.headers["set-cookie"].lower()
                assert "httponly" in cookie and "samesite=strict" in cookie
                secrets.append(c.cookies["devaudit_session"])
                assert c.get(link).status_code == 401
                c.headers["Origin"] = origin
                yield Session(c, evidence)
        finally:
            if sys.platform == "win32":
                subprocess.run(
                    ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                    capture_output=True,
                    check=True,
                )
            else:
                process.kill()
            evidence.extend(process.communicate(timeout=10))


@pytest.fixture
def local(tmp_path):
    root = tmp_path / "demo"
    shutil.copytree(SUITE, root, ignore=shutil.ignore_patterns("__pycache__"))
    db = tmp_path / "audit.db"
    with demo(SUITE) as target:
        target.db, target.root = db, root
        target.secrets = list(target.keys.values())
        target.evidence = []
        target.serve = lambda: serving(root, db, target.secrets, target.evidence)
        yield target
        assert db.is_file() and Path(str(db) + ".checkpoints.sqlite").is_file()
        target.evidence.extend(path.read_bytes() for path in tmp_path.glob("audit.db*"))
        leaks = sum(
            secret.encode() in item
            for item in target.evidence
            for secret in target.secrets
        )
        assert leaks == 0
        print("\nleak check DB/checkpoints/HTTP/process logs: 0")


def create(api, target, **extra):
    config = {
        "name": "S4",
        "mode": "whitebox",
        "version_ref": "v1",
        "environment": "local",
        "source_dir": "src",
        "requirements_path": "docs/requirements.md",
        "test_records_path": "tests/test_report.md",
        "openapi_ref": "openapi.yaml",
        "contract_rules_path": "docs/contract_rules.yaml",
        "ai_provider_mode": "disabled",
        "strict_offline": True,
        "base_url": target.url,
        "allowed_methods": ["GET", "DELETE"],
        "sample_vars": {"report_id": "rpt-demo-001"},
    } | extra
    project = api.post("projects", config, 201)
    pid = project["project_id"]
    assert any(p["project_id"] == pid for p in api.get("projects")["items"])
    saved = api.get("projects/" + pid)["config"]
    assert (
        saved["source_dir"] == "./src"
        and saved["requirements_path"] == "./docs/requirements.md"
    )
    saved["name"] += " updated"
    for role, value in target.keys.items():
        ref = api.post(
            "secrets/session",
            {"scope": "target", "project_id": pid, "role": role, "value": value},
        )
        saved["auth_profiles"].append(
            {"role": role, "type": "bearer", "secret_ref": ref["secret_ref"]}
        )
    response = api.send("PUT", f"projects/{pid}/inputs", saved).json()
    assert response["config"] == saved | {
        "auth_profiles": [a | {"header_name": None} for a in saved["auth_profiles"]]
    }
    return pid, config


def save(api, path, plan, select, export=False):
    edits = [
        {
            "case_id": c["case_id"],
            "selected": select(c),
            "path_params": c["path_params"],
            "custom_expected": None,
        }
        for c in plan["cases"]
    ]
    return api.send(
        "PUT",
        path + "/test-cases",
        {
            "cases": edits,
            "confirm_readonly_export": export,
            "expected_plan_revision": plan["plan_revision"],
        },
    ).json()


def resume(plan):
    return {
        "action": "run_dynamic",
        "expected_version": plan["version"],
        "expected_plan_revision": plan["plan_revision"],
        "plan_digest": plan["plan_digest"],
    }


def test_browser_http_and_revision_isolation(local):
    with (local.root / "docs" / "requirements.md").open("a", encoding="utf8") as f:
        f.write(
            f"\n| REQ-S4 | CSV | admin | future | scope | {local.keys['admin']} |\n"
        )
    with loopback(local.app) as local.url, local.serve() as api:
        c = api.client
        assert (
            c.get("/api/v1/projects", headers={"Host": "outside.invalid"}).status_code
            == 403
        )
        assert (
            c.post(
                "/api/v1/projects", headers={"Origin": "https://outside.invalid"}
            ).status_code
            == 403
        )
        assert (
            main(
                [
                    "purge",
                    "--root",
                    str(local.root),
                    "--database",
                    str(local.db),
                    "--older-than-days",
                    "1",
                ]
            )
            == 3
        )
        print(
            "127.0.0.1 exchange 303 -> /, Strict HttpOnly, reuse 401, Host/Origin 403, concurrent purge denied"
        )
        html = {"Accept": "text/html"}
        for path in ("/api", "/api/unknown", "/api/v1/unknown", "/assets/missing.js"):
            r = c.get(path, headers=html)
            assert r.status_code == 404 and r.json()["code"] == "NOT_FOUND"
        page = c.get("/", headers=html)
        assert page.status_code == 200 and 'id="root"' in page.text
        for path in (
            "/projects/p/inputs",
            "/models",
            "/batches/b",
            "/batches/b/report",
        ):
            assert c.get(path, headers=html).content == page.content
            assert c.get(path).status_code == 404
        assets = re.findall(r'(?:href|src)="([^"]+)"', page.text)
        assert len(assets) >= 2
        for asset in assets:
            assert asset.startswith("/assets/")
            response = c.get(asset)
            assert response.status_code == 200
            assert (
                "javascript" if asset.endswith(".js") else "text/css"
            ) in response.headers["content-type"]
            if asset.endswith(".css"):
                fonts = re.findall(r"url\((/assets/[^)]+\.woff2?)\)", response.text)
                assert fonts and all(c.get(f).status_code == 200 for f in fonts)
        print(
            "SPA / /projects/... /models /batches/... OK, local JS CSS fonts OK, unknown API JSON 404"
        )
        pid, _ = create(api, local)
        for source in ("declared_openapi", "runtime_openapi"):
            result = api.post(f"projects/{pid}/probe-openapi", {"source": source})
            assert (
                result["probed_slots"] == [source + "_probe"] and result["operations"]
            )
        assert api.post(f"projects/{pid}/probe-runtime")["reachable"]
        assert len(local.requests) == 2
        print("OP01-07 aliases, roles, declared/runtime OpenAPI and runtime probe OK")
        path = api.start(pid)
        state = api.wait(path, "WAITING_HUMAN")
        assert state["ai_profile_id"] is None and state["target_base_url"] == local.url
        plan = api.get(path + "/test-cases")
        changed = save(
            api, path, plan, lambda x: x["is_mutating"] and x["role"] == "admin"
        )
        assert (
            api.post(path + "/resume", resume(changed), 400)["code"]
            == "MUTATING_CONFIRM_REQUIRED"
        )
        plan = api.get(path + "/test-cases")
        ready = save(api, path, plan, lambda x: not x["is_mutating"], True)
        assert ready["readonly_export_eligible"] and ready["status"] == "WAITING_HUMAN"
        download = api.send("GET", path + "/test-cases/export")
        with zipfile.ZipFile(io.BytesIO(download.content)) as bundle:
            assert set(bundle.namelist()) == {"manifest.json", "test_approved.py"}
            local.evidence.extend(bundle.read(n) for n in bundle.namelist())
            manifest = json.loads(bundle.read("manifest.json"))
            assert manifest["env"] and len(manifest["cases"]) == 11
            assert all(row["method"] == "GET" for row in manifest["cases"])
        assert len(local.requests) == 2
        print(
            "OP15/18/24-27 missing write confirmation 400, 11 approved GET in ZIP, no extra calls"
        )
        with c.stream("GET", "/api/v1/" + path + "/events") as stream:
            assert stream.headers["content-type"].startswith("text/event-stream")
            lines = stream.iter_lines()
            first = next(line for line in lines if line.startswith("data: "))
            assert json.loads(first[6:])["status"] == "WAITING_HUMAN"
            api.post(path + "/resume", resume(ready), 202)
            events = [first, *lines]
        local.evidence.append("\n".join(events).encode())
        stages = [
            json.loads(line[6:])["status"]
            for line in events
            if line.startswith("data: ")
        ]
        assert stages == [
            "WAITING_HUMAN",
            "DYNAMIC_TESTING",
            "REPORT_GENERATING",
            "REPORT_READY",
        ]
        print("OP19 SSE", " -> ".join(stages))
        report = api.get(path + "/report")
        assert report["report_revision"] == 1 and report["strict_offline"]
        assert report["execution_scope"] == "dynamic" and report["by_status"] == {
            "PASSED": 10,
            "ASSERTION_FAILED": 1,
        }
        assert len(local.requests) == 13 and all(
            m == "GET" for m, _, _ in local.requests
        )
        assert all(row["attempt_id"] for row in report["case_attempts_summary"])
        entries = api.get(path + "/findings")["items"]
        canary = next(f for f in entries if f["req_id"] == "REQ-S4")
        assert api.get("findings/" + canary["finding_id"])["requirement"] == "***"
        defect = next(
            f
            for f in entries
            if f["category"] == "impl_defect" and f["verdict"] == "fail_confirmed"
        )
        url = "findings/" + defect["finding_id"]
        assert api.get(url)["exchange"]
        result = api.post(
            url + "/review",
            {
                "expected_report_revision": 1,
                "decision": "approve_exception",
                "reason": "S4-R2-only",
            },
        )
        assert result["report_revision"] == 2
        assert api.get(url)["reviews"][0]["report_revision"] == 2
        latest = api.get(path + "/report")
        assert (
            latest["report_revision"] == 2
            and latest["exceptions"][0]["reason"] == "S4-R2-only"
        )
        for fmt in ("html", "md"):
            for rev in (1, 2):
                r = api.send(
                    "GET", path + f"/report/export?format={fmt}&report_revision={rev}"
                )
                assert r.headers["X-Report-Revision"] == str(rev)
                assert "S4-R2-only" not in r.text
                assert ("approve_exception" in r.text) == (rev == 2)
                assert f"r{rev}.{fmt}" in r.headers["content-disposition"]
        print(
            "OP21-23/28-29 11 actual GET, 10 PASSED, 1 known defect, HTML+MD r1/r2 isolated, X-Report-Revision OK"
        )
    local.evidence.extend(p.read_bytes() for p in local.db.parent.glob("audit.db*"))
    # With the service stopped the CLI can trim the same real exchanges.
    with sqlite3.connect(local.db) as conn:
        assert (
            conn.execute(
                "SELECT count(sanitized_response_json) FROM execution_attempts"
            ).fetchone()[0]
            == 11
        )
    assert (
        main(
            [
                "purge",
                "--database",
                str(local.db),
                "--root",
                str(local.root),
                "--batch",
                report["batch_id"],
            ]
        )
        == 0
    )
    with sqlite3.connect(local.db) as conn:
        assert conn.execute("""
            SELECT count(*), count(sanitized_request_json), count(sanitized_response_json),
                   count(assertion_details_json) FROM execution_attempts
        """).fetchone() == (11, 0, 0, 0)
        assert conn.execute("SELECT count(*) FROM approval_records").fetchone()[0] == 2
        assert conn.execute("SELECT count(*) FROM batch_events").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM human_reviews").fetchone()[0] == 1
        assert [
            json.loads(r[0])["by_status"]
            for r in conn.execute("SELECT report_json FROM report_snapshots")
        ] == [report["by_status"]] * 2
    print(
        "R-06 removed 11 exchanges and events. Both approvals, review and revision summaries retained"
    )


def test_offline_guards_privacy_and_role_401(local, monkeypatch):
    # An unusable implicit proxy must have no effect on direct loopback requests.
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("NO_PROXY", "")
    local.keys["normal_user"] = uuid4().hex
    local.secrets.append(local.keys["normal_user"])
    for file in (".env.py", ".env.local", ".ssh/key.py", "secrets/key.py", "extra.py"):
        item = local.root / "src" / file
        item.parent.mkdir(exist_ok=True)
        item.write_text(local.keys["admin"], encoding="utf8")
    with loopback(local.app) as local.url, local.serve() as api:
        pid, config = create(api, local, exclude_globs=["extra.py"])
        for path in (
            "../audit.db",
            "src/.env.local",
            "src/.ssh/key.py",
            "src/secrets/key.py",
            "src/extra.py",
        ):
            result = api.post("projects", config | {"requirements_path": path}, 400)
            assert result["code"] == "UNSAFE_PATH_OR_SSRF_BLOCKED"
        for override in (
            {"base_url": "https://outside.invalid", "confirm_remote": True},
            {"openapi_ref": local.url + "/openapi.json"},
            {"openapi_ref": "https://outside.invalid/openapi.json"},
        ):
            assert (
                api.post("projects", config | override, 400)["code"]
                == "STRICT_OFFLINE_CONFLICT"
            )
        for mode in ("local_cli_agent", "http_mcp_agent"):
            assert (
                api.post("projects", config | {"ai_provider_mode": mode}, 400)["code"]
                == "INVALID_INPUT"
            )
        profile = {
            "label": "S4",
            "provider_mode": "byom_api",
            "preset_type": "openai_compatible",
            "model_name": "sample",
        }
        model_secret = uuid4().hex
        local.secrets.append(model_secret)
        ref = api.post("secrets/session", {"scope": "ai", "value": model_secret})[
            "secret_ref"
        ]
        for url in (local.url, "https://outside.invalid"):
            settings = profile | {"base_url": url}
            if url != local.url:
                settings["secret_ref"] = ref
            mid = api.post("ai-profiles", settings, 201)["id"]
            assert (
                api.post(
                    f"ai-profiles/{mid}/self-check", {"strict_offline": True}, 400
                )["code"]
                == "STRICT_OFFLINE_CONFLICT"
            )
            ai = config | {"ai_provider_mode": "byom_api", "ai_profile_id": mid}
            assert api.post("projects", ai, 400)["code"] == "STRICT_OFFLINE_CONFLICT"
        # A genuine external-model gate, without ever approving an external call.
        with (local.root / "docs" / "requirements.md").open("a", encoding="utf8") as f:
            f.write(f"\n| REQ-S4 | CSV | admin | future | scope | {model_secret} |\n")
        private = api.post("projects", ai | {"strict_offline": False}, 201)
        preview_path = api.start(private["project_id"])
        assert api.wait(preview_path, "WAITING_PRIVACY")["ai_profile_id"] == mid
        preview = api.get(
            preview_path + "/privacy-preview?include_payload=true&download=true"
        )
        assert (
            preview["payload"]
            and preview["payload_digest"]
            and preview["filtered"] >= 1
        )
        assert not local.requests
        print(
            "Traversal, .env*, .ssh, secrets, user exclusion denied. Strict offline rejects remote target, remote contract, CLI/MCP, forwarding and cloud profiles. D2 preview only."
        )
        path = api.start(pid)
        api.wait(path, "WAITING_HUMAN")
        plan = api.get(path + "/test-cases")
        api.post(path + "/resume", resume(plan), 202)
        api.wait(path, "REPORT_READY")
        rows = api.get(path + "/report")["case_attempts_summary"]
        expired = [a for a in rows if a["role"] == "normal_user"]
        assert (
            sum(
                a["actual_status"] == 401 and a["exec_status"] == "ASSERTION_FAILED"
                for a in expired
            )
            == 2
        )
        assert sum(a["exec_status"] == "CIRCUIT_BROKEN" for a in expired) == 1
        assert (
            sum(
                a["role"] == "anonymous"
                and a["actual_status"] == 401
                and a["exec_status"] == "PASSED"
                for a in rows
            )
            == 3
        )
        assert (
            sum(a["role"] == "admin" and a["exec_status"] == "PASSED" for a in rows)
            == 3
        )
        assert len(local.requests) == 10
        print(
            "Strict whitebox disabled, invalid proxy ignored. 3 expected anonymous 401 PASSED, 2 unexpected 401 stop only normal_user, admin 3 PASSED"
        )
    with sqlite3.connect(local.db) as conn:
        for (snapshot,) in conn.execute(
            "SELECT input_snapshot_json FROM audit_batches"
        ):
            names = json.loads(snapshot)["hashes"]
            assert "src/app.py" in names
            assert not any(
                x in str(names) for x in (".env", ".ssh", "secrets", "extra.py")
            )


@pytest.mark.parametrize("terminal", ["CANCELLED", "FAILED"])
def test_process_crash_reconcile_each_write_before_purge(local, terminal, capsys):
    release = threading.Event()
    received = threading.Event()

    @local.app.middleware("http")
    async def hold_response(request, call_next):
        response = await call_next(request)
        if request.method == "DELETE":
            if len(local.requests) == 2:
                received.set()
            await asyncio.to_thread(release.wait, 12)
        return response

    with loopback(local.app) as local.url:
        try:
            with local.serve() as api:
                pid, _ = create(api, local)
                path = api.start(pid)
                bid = path.split("/")[1]
                api.wait(path, "WAITING_HUMAN")
                plan = api.get(path + "/test-cases")
                chosen = save(
                    api,
                    path,
                    plan,
                    lambda x: x["is_mutating"] and x["role"] != "anonymous",
                )
                state = api.post(
                    path + "/resume", resume(chosen) | {"confirm_mutating": True}, 202
                )
                assert received.wait(8)
                assert len(local.requests) == 2
                if terminal == "CANCELLED":
                    api.post(
                        path + "/cancel", {"expected_version": state["version"]}, 202
                    )
                # Exiting the context kills the actual service with responses held.
        finally:
            release.set()
        if terminal == "FAILED":
            with sqlite3.connect(local.db) as conn:
                assert (
                    conn.execute(
                        "SELECT count(*) FROM execution_attempts WHERE exec_status='DISPATCHING'"
                    ).fetchone()[0]
                    == 2
                )
                # A report write fault after startup recovery must fail the batch safely.
                conn.execute("""CREATE TRIGGER fail_report BEFORE INSERT ON report_snapshots
                             BEGIN SELECT RAISE(ABORT, 'fault'); END""")
        args = [
            "purge",
            "--database",
            str(local.db),
            "--root",
            str(local.root),
            "--batch",
            bid,
        ]
        with local.serve() as api:
            state = api.wait(path, terminal)
            findings = api.get(path + "/findings")["items"]
            unknown = [f for f in findings if f["title"] == "写入结果未知"]
            assert len(unknown) == 2 and all(f["is_blocking"] for f in unknown)
            details = [api.get("findings/" + f["finding_id"]) for f in unknown]
            attempts = [d["attempts_summary"][0] for d in details]
            assert len({a["attempt_id"] for a in attempts}) == 2
            assert all(
                a["exec_status"] == "UNKNOWN_OUTCOME" and a["is_mutating"]
                for a in attempts
            )
            assert len(local.requests) == 2

        for i in range(2):
            assert main(args) == 0
            output = capsys.readouterr().out
            local.evidence.append(output.encode())
            assert "unresolved_write" in output
            with local.serve() as api:
                url = "findings/" + unknown[i]["finding_id"] + "/review"
                body = {
                    "reason": "verified offline",
                    "expected_version": state["version"],
                }
                assert (
                    api.post(url, body | {"decision": "approve_exception"}, 409)["code"]
                    == "STATE_CONFLICT"
                )
                decision = body | {
                    "decision": "resolve_unknown_outcome",
                    "attempt_id": attempts[i]["attempt_id"],
                }
                result = api.post(url, decision)
                assert (
                    result["report_revision"] is None
                    and result["batch_status"] == terminal
                )
                assert api.get(path)["status"] == terminal
                assert len(local.requests) == 2
        assert main(args) == 0
        output = capsys.readouterr().out
        local.evidence.append(output.encode())
        assert "eligible" in output
        with sqlite3.connect(local.db) as conn:
            assert (
                conn.execute(
                    "SELECT json_extract(runtime_json,'$.purge_state') FROM audit_batches"
                ).fetchone()[0]
                == "done"
            )
            assert conn.execute("SELECT count(*) FROM human_reviews").fetchone()[0] == 2
            assert (
                conn.execute(
                    "SELECT count(*) FROM execution_attempts WHERE exec_status='UNKNOWN_OUTCOME'"
                ).fetchone()[0]
                == 2
            )
        print(
            terminal,
            "2 DELETE received, 0 replays after restart, OP21/22 2 UNKNOWN_OUTCOME, OP23 exception denied, purge skipped at 0/2 and 1/2, done at 2/2",
        )
