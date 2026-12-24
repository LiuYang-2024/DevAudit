from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from devaudit.api.http import create_api
from devaudit.bootstrap import service_for
from devaudit.cli import SUITE

TOKEN = "local-automation-only"
ORIGIN = "http://127.0.0.1:8722"


def pytest_configure(config):
    # OS temp is often under AppData, deliberately outside permitted scan roots.
    if not config.option.basetemp:
        parent = Path(__file__).resolve().parents[1] / "logs"
        parent.mkdir(exist_ok=True)
        config.option.basetemp = str(parent / ("pytest-" + uuid4().hex))


def key():
    return {"Idempotency-Key": uuid4().hex}


def immediate(job, *args):
    job(*args)


@pytest.fixture
def env(tmp_path):
    db = tmp_path / "test.db"
    s = service_for(SUITE, db, immediate)
    app = create_api(s, 8722, TOKEN, "single-use-code")
    client = TestClient(
        app, base_url=ORIGIN + "/api/v1/", headers={"X-DevAudit-Token": TOKEN}
    )
    config = {
        "name": "教学报表",
        "version_ref": "v1",
        "mode": "static_only",
        "source_dir": "./src",
        "requirements_path": "./docs/requirements.md",
        "contract_rules_path": "./docs/contract_rules.yaml",
        "openapi_ref": "./openapi.yaml",
        "test_records_path": "./tests/test_report.md",
    }
    dynamic = config | {
        "environment": "local",
        "mode": "whitebox",
        "base_url": "http://127.0.0.1:8021",
        "sample_vars": {"report_id": "rpt-demo-001"},
        "strict_offline": True,
    }

    def project(c=None):
        result = client.post("projects", json=c or config, headers=key())
        assert result.status_code == 201, result.text
        return result.json()["project_id"]

    def batch(pid):
        result = client.post(f"projects/{pid}/batches", headers=key())
        assert result.status_code == 202, result.text
        return result.json()["batch_id"]

    def state(bid):
        return client.get(f"batches/{bid}").json()

    def entries(bid):
        return client.get(f"batches/{bid}/findings").json()["items"]

    with client:
        yield SimpleNamespace(**locals())
