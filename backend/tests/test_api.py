import logging
from uuid import uuid4

import pytest
from conftest import ORIGIN, TOKEN, key
from fastapi.testclient import TestClient

from devaudit.cli import SafeLog
from devaudit.infrastructure.vault import Vault


def test_gate_and_spa(env):
    c = TestClient(env.app, base_url=ORIGIN, follow_redirects=False)
    assert c.get("/api/v1/projects").status_code == 401
    for host in [
        "evil.test:8722",
        "127.0.0.1",
        "localhost:99",
        "127.0.0.1:8722.example",
    ]:
        assert c.get("/", headers={"Host": host}).status_code == 403
    r = c.get("/?code=single-use-code")
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert (
        "httponly" in r.headers["set-cookie"].lower()
        and "samesite=strict" in r.headers["set-cookie"].lower()
    )
    assert c.get("/?code=single-use-code").status_code == 401
    assert c.get("/api/v1/projects").status_code == 200
    assert (
        c.get("/api/v1/projects", headers={"X-DevAudit-Token": TOKEN}).status_code
        == 401
    )
    for h in [{}, {"Origin": "null"}, {"Origin": ORIGIN + ".example"}]:
        assert c.post("/api/v1/projects", json=env.config, headers=h).status_code == 403
    assert (
        c.post(
            "/api/v1/projects", json=env.config, headers={"Origin": ORIGIN, **key()}
        ).status_code
        == 201
    )
    assert c.get("/page", headers={"Accept": "text/html"}).status_code == 200
    assert (
        c.get("/api/none", headers={"Accept": "text/html"}).json()["code"]
        == "NOT_FOUND"
    )
    assert c.post("/api/v1/eval/runs", headers={"Origin": ORIGIN}).status_code == 400


@pytest.mark.parametrize(
    "patch",
    [
        {"name": "  "},
        {"version_ref": 12},
        {"mode": "other"},
        {"undefined": True},
        {"allowed_methods": []},
        {"sample_vars": {}},
        {"ai_profile_id": "bad"},
        {"strict_offline": "false"},
        {"blocking_policy": {"blocking_min_severity": "info"}},
        {"base_url": "http://localhost"},
    ],
)
def test_strict_requests(env, patch):
    c = env.client
    assert c.post("projects", json=env.config | patch, headers=key()).status_code == 400
    assert c.get("projects").json()["total"] == 0


def test_keys_alias_dual_version_filter(env):
    c = env.client
    assert c.post("projects", json=env.config).status_code == 400
    headers = key()
    data = env.config | {"source_dir": str(env.s.inputs.root / "src")}
    first = c.post("projects", json=data, headers=headers)
    assert first.status_code == 201 and first.json()["config"]["source_dir"] == "./src"
    assert c.post("projects", json=data, headers=headers).json() == first.json()
    assert (
        c.post("projects", json=env.config | {"name": "new"}, headers=headers).json()[
            "code"
        ]
        == "IDEMPOTENCY_CONFLICT"
    )
    pid = first.json()["project_id"]
    bid = env.batch(pid)
    current = c.get(f"projects/{pid}").json()["config"]
    updated = c.put(
        f"projects/{pid}/inputs", json=current | {"name": "demo", "version_ref": "v2"}
    ).json()
    assert updated["config"]["requirements_path"] == "./docs/requirements.md"
    page = c.get(
        "projects?mode=static_only&q=DeMo&status=REPORT_READY&page=1&page_size=1"
    ).json()
    assert page["total"] == 1
    item = page["items"][0]
    assert item["version_ref"] == "v2" and item["latest_batch"]["version_ref"] == "v1"
    assert (
        item["latest_batch"]["batch_id"] == bid
        and item["latest_batch"]["delivery_recommendation"] == "BLOCKED"
    )
    assert c.get("projects?page=2").json()["items"] == []
    for param in ["status=missing", "x=1", "page=0", "page_size=101", "page=1&page=1"]:
        assert c.get("projects?" + param).status_code == 400
    assert c.get("projects?status=WAITING_HUMAN").json()["total"] == 0
    env.s.workspace = "other"
    assert c.get("projects").json()["total"] == 0
    assert c.get(f"batches/{bid}").status_code == 404


def test_models_and_reauth(env):
    c = env.client
    payload = {
        "label": "local",
        "provider_mode": "byom_api",
        "preset_type": "ollama",
        "declared_strict_local": True,
        "model_name": "mini",
        "base_url": "http://localhost:11434",
        "is_default": True,
        "secret_ref": None,
    }
    one = c.post("ai-profiles", json=payload, headers=key()).json()
    assert one["secret_mask"] is None and "secret_ref" not in one
    ref = c.post(
        "secrets/session", json={"scope": "ai", "value": "model-canary"}
    ).json()["secret_ref"]
    two = c.post(
        "ai-profiles", json=payload | {"secret_ref": ref}, headers=key()
    ).json()
    assert two["secret_mask"] == "***"
    assert (
        c.post(
            "ai-profiles", json=payload | {"secret_ref": ref}, headers=key()
        ).status_code
        == 400
    )
    assert sum(p["is_default"] for p in c.get("ai-profiles").json()["items"]) == 1
    mid = two["id"]
    assert (
        c.patch(f"ai-profiles/{mid}", json={"label": "renamed"}).json()["secret_mask"]
        == "***"
    )
    env.s.vault = Vault(env.s.cleaner)
    assert (
        c.post(
            "secrets/session",
            json={"scope": "ai", "ai_profile_id": mid, "value": "new-model-canary"},
        ).json()["secret_ref"]
        == ref
    )
    pid = env.project(
        env.dynamic | {"ai_provider_mode": "byom_api", "ai_profile_id": mid}
    )
    assert c.delete(f"ai-profiles/{mid}").status_code == 409
    assert (
        c.patch(
            f"ai-profiles/{mid}", json={"base_url": "http://localhost:11435"}
        ).json()["secret_mask"]
        is None
    )
    assert c.put(f"projects/{pid}/inputs", json=env.dynamic).status_code == 200
    assert c.delete(f"ai-profiles/{mid}").json() == {"deleted": True}
    assert c.delete(f"ai-profiles/{mid}").status_code == 404
    assert (
        c.post(
            "ai-profiles",
            json=payload | {"base_url": "https://example.invalid"},
            headers=key(),
        ).status_code
        == 400
    )


def test_d3_frozen_binding_and_role_isolation(env):
    c = env.client
    pid = env.project(env.dynamic)

    def secret(**args):
        return c.post(
            "secrets/session", json=dict(scope="target", value="target-canary", **args)
        )

    def bind(ref, role="admin"):
        return env.dynamic | {
            "auth_profiles": [{"role": role, "type": "bearer", "secret_ref": ref}]
        }

    original = secret(project_id=pid, role="admin").json()["secret_ref"]
    assert (
        c.put(f"projects/{pid}/inputs", json=bind(original, "normal_user")).status_code
        == 400
    )
    other = env.project(env.dynamic)
    assert c.put(f"projects/{other}/inputs", json=bind(original)).status_code == 400
    assert c.put(f"projects/{pid}/inputs", json=bind(original)).status_code == 200
    bid = env.batch(pid)
    second = secret(project_id=pid, role="admin").json()["secret_ref"]
    assert (
        c.put(
            f"projects/{pid}/inputs",
            json=bind(second) | {"base_url": "http://localhost:8888"},
        ).status_code
        == 200
    )
    env.s.vault = Vault(env.s.cleaner)
    old = env.state(bid)
    assert old["target_base_url"] == env.dynamic["base_url"] and old[
        "missing_roles"
    ] == ["admin"]
    assert secret(batch_id=bid, role="absent").status_code == 409
    assert secret(batch_id=bid, role="admin").json()["secret_ref"] == original
    assert env.state(bid)["error_code"] is None
    assert secret(project_id=pid, role="admin", secret_ref=original).status_code == 409
    assert (
        secret(project_id=pid, role="admin", secret_ref=second).json()["secret_ref"]
        == second
    )


def test_canary_all_s1_outputs(env, caplog):
    c = env.client
    secret = "canary-" + uuid4().hex
    response = c.post("secrets/session", json={"scope": "ai", "value": secret})
    assert secret not in response.text
    assert (
        c.post(
            "projects", json=env.config | {"name": secret}, headers=key()
        ).status_code
        == 400
    )
    assert (
        c.post(
            "projects", json=env.config | {"extra": secret}, headers=key()
        ).status_code
        == 400
    )
    bid = env.batch(env.project())
    with env.s.store.transaction(True) as tx:
        tx.insert(
            "batch_events",
            batch_id=bid,
            event_type="warning",
            payload_json={
                "message": "value " + secret,
                "headers": {"Cookie": secret},
                "binary": secret.encode(),
            },
            created_at="now",
        )
    assert secret not in str(env.entries(bid))
    assert (
        secret
        not in c.get(f"batches/{bid}/events", headers={"Last-Event-ID": "1"}).text
    )
    assert secret.encode() not in env.db.read_bytes()
    assert secret not in caplog.text
    record = logging.makeLogRecord({"msg": "data %s", "args": (secret,)})
    SafeLog(env.s.cleaner).filter(record)
    assert secret not in record.getMessage()
