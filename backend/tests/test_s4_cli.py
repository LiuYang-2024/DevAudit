import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest
import yaml
from conftest import key

from devaudit.application.noninteractive import EXIT
from devaudit.application.purge import purge
from devaudit.cli import SUITE, main
from devaudit.infrastructure.lab import demo, loopback


@pytest.mark.parametrize(
    "recommendation,expected",
    [("READY_TO_SHIP", 0), ("CONDITIONAL", 0), ("BLOCKED", 1), ("UNDETERMINED", 2)],
)
def test_scan_exit_contract(recommendation, expected):
    assert EXIT[recommendation] == expected


def test_real_console_exit_codes_and_yaml(tmp_path):
    root = tmp_path / "project"
    shutil.copytree(SUITE, root, ignore=shutil.ignore_patterns("__pycache__"))
    path = root / "devaudit.project.yaml"
    db = tmp_path / "test.db"
    command = shutil.which("devaudit", path=str(Path(sys.executable).parent))
    assert command
    config = {
        "project": {
            "name": "demo",
            "version_ref": "v1",
            "mode": "static_only",
            "strict_offline": True,
            "blocking_policy": {"min_severity": "High", "category_overrides": {}},
        },
        "inputs": {
            "source_dir": "./src",
            "openapi_ref": "openapi.yaml",
            "contract_rules_path": "docs/contract_rules.yaml",
        },
        "ai_provider": {"mode": "disabled"},
    }
    secret = uuid4().hex

    def run(code, *extra):
        path.write_text(yaml.safe_dump(config), encoding="utf8")
        result = subprocess.run(
            [
                command,
                "scan",
                "--project",
                str(path),
                "--database",
                str(db),
                "--non-interactive",
                *extra,
            ],
            capture_output=True,
            check=False,
            timeout=25,
            env={**os.environ, "PYTHONUTF8": "1", "S4_ROLE": secret},
        )
        assert secret.encode() not in result.stdout + result.stderr
        assert result.returncode == code, result.stdout
        value = json.loads(result.stdout)
        print(
            "scan",
            value.get("status"),
            value.get("delivery_recommendation", value.get("code")),
            "exit",
            code,
        )
        return value

    assert run(2)["delivery_recommendation"] == "UNDETERMINED"
    config["inputs"]["requirements_path"] = "docs/requirements.md"
    assert run(1)["delivery_recommendation"] == "BLOCKED"
    (root / "limited.md").write_text(
        "| REQ-001 | GET /health | public | current | access | Health |\n",
        encoding="utf8",
    )
    config["inputs"]["requirements_path"] = "limited.md"
    result = run(0)
    assert result["delivery_recommendation"] == "CONDITIONAL"
    assert result["execution_scope"] == "static_only" and result["report_revision"] == 1
    assert result["requirements"] == 1 and result["cases"] == 0
    config["project"].update(mode="whitebox", environment="local")
    config["runtime"] = {
        "base_url": "https://outside.invalid",
        "auth_profiles": [
            {"role": "admin", "type": "bearer", "secret_ref": "env:S4_ROLE"}
        ],
    }
    assert run(3, "--allow-env", "S4_ROLE")["code"] == "STRICT_OFFLINE_CONFLICT"
    with demo(SUITE) as app, loopback(app.app) as url:
        config["runtime"]["base_url"] = url
        assert run(2, "--allow-env", "S4_ROLE")["status"] == "WAITING_HUMAN"
        result = run(0, "--allow-env", "S4_ROLE", "--on-gate", "static-only")
        assert result["decisions"] == ["static_only_report"]
        assert not app.requests
    assert all(secret.encode() not in f.read_bytes() for f in tmp_path.glob("test.db*"))
    print(
        "YAML env reference: zero target requests, zero leaks in CLI output/logs, DB and checkpoints"
    )


def test_privacy_then_human_fallback_no_calls(env, capsys):
    with demo(SUITE) as target, loopback(target.app) as url:
        model = env.client.post(
            "ai-profiles",
            headers=key(),
            json={
                "provider_mode": "byom_api",
                "preset_type": "openai_compatible",
                "label": "external",
                "model_name": "external",
                "base_url": url,
            },
        ).json()
        c = env.dynamic | {
            "strict_offline": False,
            "base_url": url,
            "ai_profile_id": model["id"],
            "ai_provider_mode": "byom_api",
        }
        args = [
            "scan",
            "--root",
            str(SUITE),
            "--database",
            str(env.db),
            "--non-interactive",
            "--project-id",
        ]
        pid = env.project(c)
        assert main(args + [pid]) == 2
        paused = json.loads(capsys.readouterr().out)
        assert paused["status"] == "WAITING_PRIVACY" and not paused["decisions"]
        assert main(args + [pid]) == 3
        assert json.loads(capsys.readouterr().out)["code"] == "STATE_CONFLICT"
        assert main(args + [env.project(c), "--on-gate", "static-only"]) == 1
        result = json.loads(capsys.readouterr().out)
        assert result["delivery_recommendation"] == "BLOCKED"
        assert result["execution_scope"] == "static_only"
        assert result["decisions"] == ["fallback_deterministic", "static_only_report"]
        assert not target.requests
        with env.s.store.transaction() as tx:
            assert [x["decision"] for x in tx.rows("privacy_consents")] == [
                "fallback_deterministic"
            ]
            assert [x["action"] for x in tx.rows("approval_records")] == [
                "static_only_report"
            ]
            assert not tx.rows("ai_dispatches")
        print(
            "D2 default fail exit 2, static-only D2 fallback_deterministic -> P5 static_only_report -> BLOCKED exit 1, model/target calls 0"
        )


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["--batch", "a", "--older-than-days", "3"],
        ["--older-than-days", "0"],
        ["--older-than-days", "-1"],
        ["--older-than-days", "1.5"],
        ["--older-than-days", "text"],
    ],
)
def test_purge_invalid_selection(env, argv):
    assert main(["purge", "--database", str(env.db), "--root", str(SUITE), *argv]) == 3


def test_scan_publication_failure_is_runtime_error(env, capsys):
    pid = env.project()
    with sqlite3.connect(env.db) as conn:
        conn.execute("""CREATE TRIGGER fail_publish BEFORE INSERT ON report_snapshots
                        BEGIN SELECT RAISE(ABORT, 'fault'); END""")
    assert (
        main(
            [
                "scan",
                "--project-id",
                pid,
                "--root",
                str(SUITE),
                "--database",
                str(env.db),
                "--non-interactive",
            ]
        )
        == 3
    )
    result = json.loads(capsys.readouterr().out)
    assert (
        result["status"] == "FAILED" and result["error_code"] == "INPUT_OR_SCAN_FAILED"
    )
    print("scan report transaction failed safely, exit 3")


def test_purge_business_rollback_and_retry(env, capsys):
    bid = env.batch(env.project())
    args = ["purge", "--root", str(SUITE), "--database", str(env.db), "--batch", bid]
    with sqlite3.connect(env.db) as conn:
        conn.execute("""CREATE TRIGGER fail_trim BEFORE UPDATE ON report_snapshots
                        BEGIN SELECT RAISE(ABORT, 'fault'); END""")
    assert main(args) == 3
    assert "completed" not in capsys.readouterr().out
    with env.s.store.transaction() as tx:
        assert env.s.batch(tx, bid)["runtime_json"]["purge_state"] == "pending"
        assert tx.rows("batch_events", batch_id=bid)
    with sqlite3.connect(env.db) as conn:
        conn.execute("DROP TRIGGER fail_trim")
    assert main(args) == 0
    with env.s.store.transaction() as tx:
        assert env.s.batch(tx, bid)["runtime_json"]["purge_state"] == "done"
        assert not tx.rows("batch_events", batch_id=bid)
    print("purge business fault rolled back, pending -> done on retry")


def test_purge_retention_retry_and_history(env, tmp_path, capsys):
    active = env.batch(env.project(env.dynamic))
    recent = env.batch(env.project())
    bid = env.batch(env.project())
    fid = env.entries(bid)[0]["finding_id"]
    review = "findings/" + fid + "/review"
    decision = {
        "expected_report_revision": 1,
        "decision": "mark_false_positive",
        "reason": "r2 review",
    }
    assert env.client.post(review, json=decision, headers=key()).status_code == 200
    export = tmp_path / "export.html"
    download = env.client.get(f"batches/{bid}/report/export?format=html").content
    export.write_bytes(download)
    marker = uuid4().hex
    with env.s.store.transaction(True) as tx:
        tx.update(
            "audit_batches",
            {"id": bid},
            finished_at="2001-01-01T00:00:00Z",
            preview_json={"payload": marker},
        )
        tx.update("audit_batches", {"id": recent}, started_at="2000-01-01T00:00:00Z")
        for row in tx.rows("report_snapshots", batch_id=bid):
            report = row["report_json"]
            report["entries"][0]["exchange"] = marker
            report["preview"] = marker
            tx.update("report_snapshots", {"id": row["id"]}, report_json=report)
        event = tx.rows("batch_events", batch_id=bid)[0]
        tx.update(
            "batch_events",
            {"seq_id": event["seq_id"]},
            payload_json={"message": marker},
        )
    args = ["purge", "--root", str(SUITE), "--database", str(env.db)]
    before = env.db.read_bytes()
    assert main(args + ["--older-than-days", "1", "--dry-run"]) == 0
    assert json.loads(capsys.readouterr().out)["batches"] == [
        {"id": bid, "reason": "eligible"}
    ]
    assert main(args + ["--batch", active]) == 0
    assert "active_or_unfinished" in capsys.readouterr().out
    assert before == env.db.read_bytes()
    # Exercise a real checkpoint deletion failure without touching the audit DB.
    file = env.s.workflow.path
    backup = file.with_suffix(".backup")
    file.rename(backup)
    file.mkdir()
    try:
        with pytest.raises(sqlite3.OperationalError):
            purge(env.s, bid=bid)
    finally:
        file.rmdir()
        backup.rename(file)
    with env.s.store.transaction() as tx:
        b = env.s.batch(tx, bid)
        assert b["runtime_json"]["purge_state"] == "pending"
        assert b["preview_json"] is None and b["scan_index_json"] is None
        assert not tx.rows("batch_events", batch_id=bid)
        assert not tx.rows("idempotency_keys", batch_id=bid)
        assert marker not in str(tx.rows("report_snapshots", batch_id=bid))
    assert main(args + ["--older-than-days", "1"]) == 0
    assert "eligible" in capsys.readouterr().out
    assert main(args + ["--batch", bid]) == 0
    assert "done" in capsys.readouterr().out
    with env.s.store.transaction() as tx:
        assert env.s.batch(tx, bid)["runtime_json"]["purge_state"] == "done"
        assert (
            env.s.batch(tx, recent)["scan_index_json"]
            and env.s.batch(tx, active)["scan_index_json"]
        )
        assert len(tx.rows("human_reviews", finding_id=fid)) == 1
        assert len(tx.rows("report_snapshots", batch_id=bid)) == 2
    with sqlite3.connect(file) as conn:
        for table in ("checkpoints", "writes"):
            assert not conn.execute(
                f"SELECT 1 FROM {table} WHERE thread_id=?", (bid,)
            ).fetchall()
        assert conn.execute(
            "SELECT 1 FROM checkpoints WHERE thread_id=?", (active,)
        ).fetchall()
    assert export.read_bytes() == download
    assert (
        env.client.get(f"batches/{bid}/report").json()["reviews"][0]["reason"]
        == "r2 review"
    )
    assert (
        env.client.get(
            f"batches/{bid}/report/export?format=md&report_revision=1"
        ).content.find(b"r2 review")
        < 0
    )
    assert (
        env.client.post(
            review, json=decision | {"expected_report_revision": 2}, headers=key()
        ).json()["report_revision"]
        == 3
    )
    print(
        "purge finished_at, active skip, dry-run unchanged, checkpoint fault pending -> done, independent export and revision history retained"
    )
