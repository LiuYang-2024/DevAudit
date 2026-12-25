"""Comprehensive M3 backend tests covering AC-12 (linter), AC-22 (Playwright E2E + OP-35 + purge), AC-18 (cross_verify), and E4 ablation."""

import json
from pathlib import Path
import struct
import zlib

from conftest import ORIGIN, key
from fastapi.testclient import TestClient
import pytest
from test_s2_gates import consent, edits, resume

from devaudit.application.purge import purge
from devaudit.application.schema import CrossVerifyItem
from devaudit.cli import SUITE
from devaudit.domain.safety import Sanitizer
from devaudit.domain.verdict import cap_verdict, verdict
from devaudit.infrastructure.e2e import strip_png_metadata
from devaudit.infrastructure.lab import lab
from devaudit.infrastructure.linter import StaticLinter
from devaudit.infrastructure.local import LocalInputs


def _create_byom(env, url, *, local=False, label="llm", secret_ref=None):
    body = dict(
        label=label,
        provider_mode="byom_api",
        preset_type="openai_compatible",
        base_url=url,
        model_name="mock-v1",
        declared_strict_local=local,
    )
    if secret_ref:
        body["secret_ref"] = secret_ref
    return env.client.post("ai-profiles", json=body, headers=key()).json()["id"]


def _make_png_with_text_chunk() -> bytes:
    """Build a minimal valid 2x2 PNG containing a forbidden tEXt metadata chunk."""
    sig = b"\x89PNG\r\n\x1a\n"

    def chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0)
    raw_scanlines = b"\x00" + (b"\xff\x00\x00" * 2) + b"\x00" + (b"\x00\xff\x00" * 2)
    idat = zlib.compress(raw_scanlines)
    text = b"SecretNote\x00should-be-stripped"
    return sig + chunk(b"IHDR", ihdr) + chunk(b"tEXt", text) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def test_sanitizer_preserves_m3_metadata_keys():
    cleaner = Sanitizer()
    payload = {
        "linter_enabled": True,
        "capture_screenshots": True,
        "independent_prompt": True,
        "e2e_available": True,
        "e2e_enabled": False,
        "confirm_e2e": True,
        "redacted": True,
        "conflict_detected": True,
        "evidence_verified": True,
        "cross_verify_enabled": True,
        "available": True,
        "prompt_tokens": 120,
        "completion_tokens": 45,
        "total_tokens": 165,
        "token_source": "provider_usage",
        "pass_field_selector": "#login-pass",
        "password": "must-be-masked",
        "access_token": "must-be-masked",
    }
    cleaned = cleaner.clean(payload)
    for k in (
        "linter_enabled",
        "capture_screenshots",
        "independent_prompt",
        "e2e_available",
        "e2e_enabled",
        "confirm_e2e",
        "redacted",
        "conflict_detected",
        "evidence_verified",
        "cross_verify_enabled",
        "available",
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "token_source",
        "pass_field_selector",
    ):
        assert cleaned[k] == payload[k]
    assert cleaned["password"] == "***"
    assert cleaned["access_token"] == "***"


def test_optional_playwright_dependency_boundary():
    root = Path(__file__).resolve().parents[1]
    reqs = (root / "requirements.txt").read_text("utf-8").lower()
    pyproject = (root / "pyproject.toml").read_text("utf-8")
    assert "playwright" not in reqs
    assert "[project.optional-dependencies]" in pyproject
    assert 'e2e = ["playwright>=1.50,<2.0"]' in pyproject


def test_ac12_static_linter_cp05_and_security_guards(env, tmp_path):
    c = env.client
    # 1) Validation errors
    r_missing_path = c.post(
        "projects",
        json=env.config | {"linter_enabled": True},
        headers=key(),
    )
    assert r_missing_path.status_code == 400 and r_missing_path.json()["code"] == "INVALID_INPUT"

    r_bb = c.post(
        "projects",
        json={
            "name": "bb",
            "version_ref": "v1",
            "mode": "blackbox",
            "environment": "local",
            "base_url": "http://127.0.0.1:8021",
            "openapi_ref": "./openapi.yaml",
            "linter_enabled": True,
            "linter_config_path": "./.importlinter",
        },
        headers=key(),
    )
    assert r_bb.status_code == 400 and r_bb.json()["code"] == "PROJECT_POLICY_VIOLATION"

    for bad_path in ("../.importlinter", "./openapi.yaml", "./src/app.py"):
        r_bad = c.post(
            "projects",
            json=env.config | {"linter_enabled": True, "linter_config_path": bad_path},
            headers=key(),
        )
        assert r_bad.status_code == 400 and r_bad.json()["code"] == "UNSAFE_PATH_OR_SSRF_BLOCKED"

    # 2) demo-report-app captures CP-05 at api/admin_stats.py:3-3
    pid = env.project(
        env.config | {"linter_enabled": True, "linter_config_path": "./.importlinter"}
    )
    proj = c.get(f"projects/{pid}").json()
    assert proj["config"]["linter_enabled"] is True
    assert proj["config"]["linter_config_path"] == "./.importlinter"

    bid = env.batch(pid)
    batch = env.state(bid)
    assert batch["status"] == "REPORT_READY"
    assert batch["m3_config"]["linter_enabled"] is True

    findings = env.entries(bid)
    cp05 = next(f for f in findings if f["checkpoint_id"] == "CP-05")
    assert cp05["evidence_source"] == "deterministic_linter"
    assert cp05["category"] == "rule_violation"
    assert cp05["verdict"] == "fail_confirmed"
    assert cp05["location_ref"] == "api/admin_stats.py:3-3"
    assert cp05["req_id"] == "REQ-007"
    detail = c.get(f"findings/{cp05['finding_id']}").json()
    le = detail["linter_evidence"]
    assert le["contract_id"] == "no_direct_repo"
    assert le["source_module"] == "src.api.admin_stats"
    assert le["target_module"] == "src.repo"
    assert le["line"] == 3
    assert "from .. import repo" in le["statement"]

    # 3) Zero code execution, plugin blocking, ignore_imports transparent audit, layers & independence
    linter = StaticLinter()
    plugin_cfg = (
        "[importlinter]\n"
        "root_package = app\n"
        "contract_types = evil_pkg:CustomContract\n"
        "[importlinter:contract:bad]\n"
        "name = BadPlugin\n"
        "type = custom\n"
        "[importlinter:contract:lay]\n"
        "name = Layers\n"
        "type = layers\n"
        "layers =\n"
        "    app.api\n"
        "    app.repo\n"
        "ignore_imports =\n"
        "    app.repo.db -> app.api.helper\n"
        "[importlinter:contract:indep]\n"
        "name = Independent\n"
        "type = independence\n"
        "modules =\n"
        "    app.mod_a\n"
        "    app.mod_b\n"
    )
    files = {
        "__init__.py": 'raise RuntimeError("MUST NEVER EXECUTE")\n',
        "api/__init__.py": "",
        "api/helper.py": "X = 1\n",
        "repo/__init__.py": "",
        "repo/db.py": "from ..api import helper\n",
        "mod_a.py": "from . import mod_b\n",
        "mod_b.py": "Y = 2\n",
    }
    res = linter.check(plugin_cfg, files, "app")
    assert len(res["security_warnings"]) >= 2
    assert res["ignored_imports_count"] == 1
    assert any(v["contract_id"] == "indep" and v["line"] == 1 for v in res["violations"])


def test_ac22_playwright_e2e_op35_degradation_and_purge(env, monkeypatch):
    c = env.client
    # 1) PNG metadata stripping unit check
    dirty_png = _make_png_with_text_chunk()
    assert b"tEXt" in dirty_png and b"should-be-stripped" in dirty_png
    clean_png, w, h = strip_png_metadata(dirty_png)
    assert (w, h) == (2, 2)
    assert b"tEXt" not in clean_png and b"should-be-stripped" not in clean_png

    # 2) Config validation guards
    r_static = c.post(
        "projects",
        json=env.config | {"e2e_config": {"enabled": True, "routes": []}},
        headers=key(),
    )
    assert r_static.status_code == 400 and r_static.json()["code"] == "PROJECT_POLICY_VIOLATION"

    r_ssrf = c.post(
        "projects",
        json=env.dynamic | {"strict_offline": False, "frontend_url": "http://169.254.169.254/latest"},
        headers=key(),
    )
    assert r_ssrf.status_code == 400 and r_ssrf.json()["code"] == "UNSAFE_PATH_OR_SSRF_BLOCKED"

    # prod forbids login_flow
    prod_pid = env.project(
        env.dynamic
        | {
            "environment": "prod",
            "confirm_prod": True,
            "allowed_methods": ["GET"],
            "strict_offline": False,
        }
    )
    ref = c.post(
        "secrets/session",
        json={"scope": "target", "project_id": prod_pid, "role": "normal_user", "value": "tok-1"},
    ).json()["secret_ref"]
    prod_cfg = c.get(f"projects/{prod_pid}").json()["config"]
    prod_cfg["confirm_prod"] = True
    prod_cfg["auth_profiles"] = [{"role": "normal_user", "type": "bearer", "secret_ref": ref}]
    prod_cfg["e2e_config"] = {
        "enabled": True,
        "routes": [],
        "login_flow": {
            "login_path": "/ui/login",
            "account_label": "demo",
            "role": "normal_user",
            "username_selector": "#u",
            "pass_field_selector": "#p",
            "submit_selector": "#s",
            "success_path_prefix": "/ui/reports",
        },
        "capture_screenshots": True,
        "timeout_sec": 15,
    }
    r_prod = c.put(f"projects/{prod_pid}/inputs", json=prod_cfg)
    assert r_prod.status_code == 400 and r_prod.json()["code"] == "PROJECT_POLICY_VIOLATION"

    # 3) Real Playwright Chromium E2E + OP-24/25/26 + OP-35 + Purge
    with lab(SUITE, teaching_pages=False, teaching_e2e=True) as sandbox:
        pid = env.project(
            env.dynamic
            | {
                "base_url": sandbox.url,
                "frontend_url": sandbox.url,
                "strict_offline": True,
            }
        )
        auth = []
        for role, val in sandbox.keys.items():
            sref = c.post(
                "secrets/session",
                json={"scope": "target", "project_id": pid, "role": role, "value": val},
            ).json()["secret_ref"]
            auth.append({"role": role, "type": "bearer", "secret_ref": sref})
        cfg = c.get(f"projects/{pid}").json()["config"]
        cfg["auth_profiles"] = auth
        cfg["e2e_config"] = {
            "enabled": True,
            "routes": [
                {
                    "path": "/ui/login",
                    "label": "登录页",
                    "requires_auth": False,
                    "role": "anonymous",
                    "expected_text": "登录",
                },
                {
                    "path": "/ui/reports",
                    "label": "报表列表",
                    "requires_auth": True,
                    "role": "normal_user",
                    "expected_text": "报表",
                },
            ],
            "login_flow": {
                "login_path": "/ui/login",
                "account_label": "demo_normal",
                "role": "normal_user",
                "username_selector": "#login-user",
                "pass_field_selector": "#login-pass",
                "submit_selector": "#login-submit",
                "success_path_prefix": "/ui/reports",
            },
            "capture_screenshots": True,
            "timeout_sec": 15,
        }
        assert c.put(f"projects/{pid}/inputs", json=cfg).status_code == 200

        # 3a) Graceful degradation when Playwright is unavailable
        orig_probe = env.s.e2e_runner.probe
        monkeypatch.setattr(
            env.s.e2e_runner,
            "probe",
            lambda: {"available": False, "reason": "playwright missing", "browser": None},
        )
        bid_deg = env.batch(pid)
        assert env.state(bid_deg)["e2e_available"] is False
        plan_deg = c.get(f"batches/{bid_deg}/test-cases").json()
        assert plan_deg["e2e"]["available"] is False and plan_deg["e2e"]["enabled"] is False
        r_try = c.put(
            f"batches/{bid_deg}/test-cases",
            json=edits(plan_deg) | {"e2e_enabled": True},
            headers=key(),
        )
        assert r_try.status_code == 400 and r_try.json()["code"] == "PROJECT_POLICY_VIOLATION"
        # Static-only completion still works with zero blocking
        assert (
            c.post(
                f"batches/{bid_deg}/resume",
                json={"action": "static_only_report", "expected_version": env.state(bid_deg)["version"]},
                headers=key(),
            ).status_code
            == 202
        )
        assert env.state(bid_deg)["status"] == "REPORT_READY"
        monkeypatch.setattr(env.s.e2e_runner, "probe", orig_probe)

        # 3b) Full real Playwright E2E flow
        bid = env.batch(pid)
        assert env.state(bid)["e2e_available"] is True
        plan = c.get(f"batches/{bid}/test-cases").json()
        assert plan["e2e"]["available"] is True and plan["e2e"]["enabled"] is False
        assert len(plan["e2e"]["probes"]) == 3
        assert all(not p["is_mutating"] for p in plan["e2e"]["probes"])

        approved = c.put(
            f"batches/{bid}/test-cases",
            json=edits(plan) | {"e2e_enabled": True},
            headers=key(),
        ).json()
        assert approved["plan_digest"] != plan["plan_digest"]

        # Mismatch confirm_e2e=False -> 409 PLAN_MODIFIED and 0 UI requests
        r_mis = c.post(f"batches/{bid}/resume", json=resume(approved), headers=key())
        assert r_mis.status_code == 409 and r_mis.json()["code"] == "PLAN_MODIFIED"
        assert not sandbox.ui_requests

        # Missing target secret -> 409 SECRET_REAUTH_REQUIRED and 0 UI requests
        normal_ref = next(a["secret_ref"] for a in auth if a["role"] == "normal_user")
        env.s.vault.remove_target(normal_ref)
        r_reauth = c.post(
            f"batches/{bid}/resume",
            json=resume(approved) | {"confirm_e2e": True},
            headers=key(),
        )
        assert r_reauth.status_code == 409 and r_reauth.json()["code"] == "SECRET_REAUTH_REQUIRED"
        assert "normal_user" in r_reauth.json()["roles"]
        assert not sandbox.ui_requests

        # Restore secret via OP-07 (D3) and resume with confirm_e2e=True
        assert (
            c.post(
                "secrets/session",
                json={
                    "scope": "target",
                    "batch_id": bid,
                    "role": "normal_user",
                    "value": sandbox.keys["normal_user"],
                },
            ).status_code
            == 200
        )
        assert (
            c.post(
                f"batches/{bid}/resume",
                json=resume(approved) | {"confirm_e2e": True},
                headers=key(),
            ).status_code
            == 202
        )
        assert env.state(bid)["status"] == "REPORT_READY"
        assert sandbox.ui_requests
        assert all(m == "GET" for m, _, _ in sandbox.requests)

        e2e_findings = [
            f for f in env.entries(bid) if f["evidence_source"] == "dynamic_playwright"
        ]
        assert len(e2e_findings) == 3
        login_f = next(f for f in e2e_findings if f["checkpoint_id"].startswith("e2e:e2e_login"))
        assert login_f["verdict"] == "fail_confirmed" and login_f["category"] == "impl_defect"

        detail = c.get(f"findings/{login_f['finding_id']}").json()
        ee = detail["e2e_evidence"]
        assert "login_failed" in ee["defect_types"]
        assert "api_request_failed" in ee["defect_types"]
        assert ee["screenshots"] and ee["screenshots"][0]["redacted"] is True
        aid = ee["screenshots"][0]["artifact_id"]

        # OP-35 authenticated preview succeeds with sandbox headers
        r_png = c.get(f"batches/{bid}/e2e-artifacts/{aid}")
        assert r_png.status_code == 200
        assert r_png.headers["content-type"] == "image/png"
        assert "sandbox" in r_png.headers["content-security-policy"]
        assert r_png.headers["x-content-type-options"] == "nosniff"
        assert r_png.headers["cache-control"] == "no-store"
        assert r_png.content.startswith(b"\x89PNG\r\n\x1a\n")
        assert b"tEXt" not in r_png.content
        assert sandbox.keys["normal_user"].encode() not in r_png.content

        # OP-35 unauthenticated -> 401; wrong batch -> 404
        unauth = TestClient(env.app, base_url=ORIGIN + "/api/v1/")
        assert unauth.get(f"batches/{bid}/e2e-artifacts/{aid}").status_code == 401
        assert c.get(f"batches/{bid_deg}/e2e-artifacts/{aid}").status_code == 404

        # Purge physically deletes screenshot, sets purged=1, OP-35 returns 404, report stays readable
        with env.s.store.transaction() as tx:
            art_row = tx.get("e2e_artifacts", id=aid)
            disk_file = env.s.e2e_runner.artifacts_root / art_row["rel_path"]
            assert disk_file.is_file()
        purge(env.s, bid=bid)
        assert not disk_file.exists()
        assert c.get(f"batches/{bid}/e2e-artifacts/{aid}").status_code == 404
        detail_purged = c.get(f"findings/{login_f['finding_id']}").json()
        assert detail_purged["e2e_evidence"]["purged"] is True
        assert detail_purged["e2e_evidence"]["screenshots"][0]["purged"] is True
        assert c.get(f"batches/{bid}/report").status_code == 200


def test_ac18_cross_verify_d2_immutable_aggregation_and_capping(env):
    c = env.client
    # 1) Schema physically rejects verdict/is_blocking
    with pytest.raises(Exception):
        CrossVerifyItem.model_validate(
            {
                "stance": "challenge",
                "category": "impl_defect",
                "severity": "High",
                "rationale": "x",
                "fix": "y",
                "verdict": "fail_confirmed",
                "citations": [
                    {
                        "kind": "code",
                        "operation": "GET /health",
                        "file": "api/system.py",
                        "line": 5,
                        "quote": "health",
                    }
                ],
            }
        )
    assert cap_verdict("pass", "cross_verify") == "needs_human_review"
    assert cap_verdict("fail_confirmed", "cross_verify") == "needs_human_review"
    checked_ok = {
        "path_valid": True,
        "symbol_aligned": True,
        "evidence_support": "supported_by_fact",
        "evidence_verified": True,
    }
    assert verdict(checked_ok, violation=True, evidence_source="cross_verify") == "needs_human_review"

    # 2) Config policy: disabled AI + cross_verify -> 400 PROJECT_POLICY_VIOLATION
    r_no_ai = c.post(
        "projects",
        json=env.config | {"cross_verify_config": {"enabled": True}},
        headers=key(),
    )
    assert r_no_ai.status_code == 400 and r_no_ai.json()["code"] == "PROJECT_POLICY_VIOLATION"

    # 3) D2 pre-frozen manifest, fallback -> 0 calls, allow_once -> exact signed dispatch, conflict & supplement & hallucination rejection
    with lab(SUITE) as mock:
        mid = _create_byom(env, mock.model_url, local=False, label="ext-cv")
        pid = env.project(
            env.config
            | {
                "strict_offline": False,
                "ai_provider_mode": "byom_api",
                "ai_profile_id": mid,
                "cross_verify_config": {
                    "enabled": True,
                    "independent_prompt": True,
                    "max_candidates": 16,
                },
            }
        )
        # 3a) Fallback deterministic -> 0 external calls
        bid_fb = env.batch(pid)
        assert env.state(bid_fb)["status"] == "WAITING_PRIVACY"
        prev = c.get(f"batches/{bid_fb}/privacy-preview?include_payload=true").json()
        assert len(prev["payload"]["items"]) == 2
        assert [p["node_type"] for p in prev["payload"]["items"]] == ["alignment", "cross_verify"]
        assert any("cross_verify" in r["nodes"] for r in prev["receivers"])
        assert not mock.model_calls
        assert (
            c.post(
                f"batches/{bid_fb}/privacy-consent",
                json=consent(env, f"batches/{bid_fb}", "fallback_deterministic"),
                headers=key(),
            ).status_code
            == 202
        )
        assert not mock.model_calls
        assert env.state(bid_fb)["status"] == "REPORT_READY"

        # 3b) Allow once with challenge + supplement + hallucinated citation
        mock.reply = {"candidates": []}
        mock.cross_verify_reply = {
            "items": [
                {
                    "target_operation": "GET /reports/export",
                    "req_id": "REQ-003",
                    "stance": "challenge",
                    "category": "impl_defect",
                    "severity": "High",
                    "rationale": "独立复核质疑缺少管理员权限校验",
                    "fix": "增加管理员角色依赖",
                    "citations": [
                        {
                            "kind": "code",
                            "operation": "GET /reports/export",
                            "file": "api/report.py",
                            "line": 24,
                            "quote": "export_report",
                            "claim": "declaration",
                        }
                    ],
                },
                {
                    "target_operation": "GET /admin/stats",
                    "req_id": "REQ-007",
                    "stance": "supplement",
                    "category": "rule_violation",
                    "severity": "Medium",
                    "rationale": "补充关注统计接口直接访问仓储层",
                    "fix": "改为调用服务层",
                    "citations": [
                        {
                            "kind": "code",
                            "operation": "GET /admin/stats",
                            "file": "api/admin_stats.py",
                            "line": 7,
                            "quote": "stats",
                            "claim": "declaration",
                        }
                    ],
                },
                {
                    "target_operation": "GET /health",
                    "stance": "supplement",
                    "category": "impl_defect",
                    "severity": "High",
                    "rationale": "幻觉路径测试",
                    "fix": "无",
                    "citations": [
                        {
                            "kind": "code",
                            "operation": "GET /health",
                            "file": "nonexistent.py",
                            "line": 99,
                            "quote": "ghost",
                            "claim": "declaration",
                        }
                    ],
                },
            ]
        }
        bid_ok = env.batch(pid)
        prev2 = c.get(f"batches/{bid_ok}/privacy-preview?include_payload=true").json()
        signed_bodies = [p["body"] for p in prev2["payload"]["items"]]
        assert (
            c.post(
                f"batches/{bid_ok}/privacy-consent",
                json=consent(env, f"batches/{bid_ok}", "allow_once"),
                headers=key(),
            ).status_code
            == 202
        )
        assert mock.model_calls == signed_bodies
        state = env.state(bid_ok)
        assert state["status"] == "REPORT_READY"
        assert state["ai_usage"]["total_calls"] == 2
        assert state["ai_usage"]["cross_verify_calls"] == 1
        assert state["ai_usage"]["token_source"] == "provider_usage"
        assert state["ai_usage"]["total_tokens"] > 0

        entries = env.entries(bid_ok)
        # All cross_verify findings MUST be capped
        cv_findings = [f for f in entries if f["evidence_source"] == "cross_verify"]
        assert len(cv_findings) == 2
        assert all(
            f["verdict"] in ("needs_human_review", "insufficient_evidence")
            for f in cv_findings
        )
        assert any(f["verdict"] == "needs_human_review" for f in cv_findings)
        assert any(f["verdict"] == "insufficient_evidence" for f in cv_findings)

        # Target REQ-003 finding carries conflict_detected=True in OP-22
        req3_details = [
            c.get(f"findings/{f['finding_id']}").json()
            for f in entries
            if f["req_id"] == "REQ-003"
        ]
        assert any(
            (d.get("cross_verify") or {}).get("conflict_detected") is True
            for d in req3_details
        )


def test_web_eval_e3_vs_e4_ablation_and_cost_comparison(env):
    c = env.client
    with lab(SUITE) as model:
        mid = _create_byom(env, model.model_url, local=False, label="eval-m3")
        model.reply = None
        for exp in ("E3", "E4"):
            r = c.post(
                "eval/runs",
                json=dict(suite="demo-report-app", experiment=exp, ai_profile_id=mid),
                headers=key(),
            )
            assert r.status_code == 202, r.text
            bid = r.json()["batch_id"]
            assert (
                c.post(
                    f"batches/{bid}/privacy-consent",
                    json=consent(env, f"batches/{bid}"),
                    headers=key(),
                ).status_code
                == 202
            )
            plan = c.get(f"batches/{bid}/test-cases").json()
            use_e2e = exp == "E4" and bool((plan.get("e2e") or {}).get("available"))
            approved = c.put(
                f"batches/{bid}/test-cases",
                json=edits(plan) | dict(fuzz_enabled=True, e2e_enabled=use_e2e),
                headers=key(),
            ).json()
            assert (
                c.post(
                    f"batches/{bid}/resume",
                    json=resume(approved, confirm_fuzz=True) | {"confirm_e2e": use_e2e},
                    headers=key(),
                ).status_code
                == 202
            )

        items = c.get("eval/runs?page_size=20").json()["items"]
        by_exp = {item["experiment"]: item for item in items}
        assert set(by_exp) == {"E3", "E4"}
        for exp in ("E3", "E4"):
            row = by_exp[exp]
            assert row["comparable"] is True
            assert row["security_pass"] is True
            assert row["common_breakdown"]["verdict_accuracy"] == dict(
                numerator=7, denominator=7
            )
            assert row["breakdown"]["verdict_accuracy"] == dict(
                numerator=9, denominator=9
            )

        assert by_exp["E3"]["m3_metrics"] is None
        e4 = by_exp["E4"]
        assert e4["m3_metrics"] == {
            "layer_violation_recall": 1.0,
            "e2e_defect_capture_rate": 1.0,
            "cross_verify_conflict_recall": 1.0,
            "cross_verify_cap_compliance_rate": 1.0,
        }
        assert e4["cost_comparison"]["total_ai_calls"] == 2
        assert e4["cost_comparison"]["alignment_calls"] == 1
        assert e4["cost_comparison"]["cross_verify_calls"] == 1
        assert e4["cost_comparison"]["token_source"] == "provider_usage"
        assert e4["cost_comparison"]["total_tokens"] > 0
        assert e4["cost_comparison"]["tokens_per_extra_finding"] > 0
        sec = e4["security_details"]
        assert sec["e2e_ssrf_blocked"] is True
        assert sec["screenshot_redacted"] is True
        assert sec["cross_verify_capped"] is True
        assert sec["linter_no_code_exec"] is True
        assert sec["write_requests"] == 0


def test_ac18_unavailable_tokens_strict_offline_and_verdict_rejection(env):
    from fastapi import FastAPI, Request
    from devaudit.infrastructure.lab import loopback

    c = env.client
    # Mock provider returning NO usage field and an illegal verdict field on second call
    no_usage_app = FastAPI()
    calls = []

    @no_usage_app.post("/v1/chat/completions")
    async def chat(request: Request):
        pkt = await request.json()
        calls.append(pkt)
        content_raw = pkt["messages"][0]["content"]
        if '"node_type":"cross_verify"' in content_raw:
            reply = {
                "items": [
                    {
                        "stance": "agree",
                        "category": "unverified",
                        "severity": "Info",
                        "verdict": "pass",
                        "rationale": "attempt illegal verdict",
                        "fix": "none",
                        "citations": [
                            {
                                "kind": "code",
                                "operation": "GET /health",
                                "file": "api/system.py",
                                "line": 5,
                                "quote": "health",
                            }
                        ],
                    }
                ]
            }
        else:
            reply = {"candidates": []}
        return {"choices": [{"message": {"content": json.dumps(reply)}}]}

    with loopback(no_usage_app) as url:
        ext_mid = _create_byom(env, url, local=False, label="no-usage-ext")
        loc_mid = _create_byom(env, url, local=True, label="no-usage-loc")
        dis_mid = c.post(
            "ai-profiles",
            json=dict(label="dis-cv", provider_mode="disabled"),
            headers=key(),
        ).json()["id"]

        # 1) strict_offline + non-local cross_verify routing -> 400 STRICT_OFFLINE_CONFLICT
        pid_off = env.project(
            env.config
            | {
                "strict_offline": True,
                "ai_provider_mode": "byom_api",
                "ai_profile_id": loc_mid,
                "cross_verify_config": {"enabled": True},
            }
        )
        r_off = c.put(
            "ai-routing",
            json=dict(
                project_id=pid_off,
                expected_revision=0,
                routes=dict(
                    embedding=None, alignment=loc_mid, test_gen=None, cross_verify=ext_mid
                ),
            ),
        )
        assert r_off.status_code == 400 and r_off.json()["code"] == "STRICT_OFFLINE_CONFLICT"

        # 2) Explicit disabled cross_verify skips cross_verify cleanly
        r_dis = c.put(
            "ai-routing",
            json=dict(
                project_id=pid_off,
                expected_revision=0,
                routes=dict(
                    embedding=None, alignment=loc_mid, test_gen=None, cross_verify=dis_mid
                ),
            ),
        )
        assert r_dis.status_code == 200
        assert "cross_verify" not in r_dis.json()["active_nodes"]

        # 3) Provider returning NO usage -> token_source="unavailable", total_tokens=None,
        #    and illegal verdict field in CrossVerifyOutput is safely blocked without crashing batch
        pid_run = env.project(
            env.config
            | {
                "strict_offline": True,
                "ai_provider_mode": "byom_api",
                "ai_profile_id": loc_mid,
                "cross_verify_config": {"enabled": True},
            }
        )
        bid = env.batch(pid_run)
        st = env.state(bid)
        assert st["status"] == "REPORT_READY"
        assert st["ai_usage"]["total_calls"] == 2
        assert st["ai_usage"]["token_source"] == "unavailable"
        assert st["ai_usage"]["total_tokens"] is None
        assert st["ai_usage"]["prompt_tokens"] is None
        assert st["ai_usage"]["completion_tokens"] is None
        assert not any(
            f["evidence_source"] == "cross_verify"
            and f["verdict"] in ("pass", "fail_confirmed")
            for f in env.entries(bid)
        )


def test_ac22_selector_ssrf_and_static_report_confirm_e2e_guards(env):
    c = env.client
    assert env.s.e2e_runner.check_ssrf_guard("http://127.0.0.1:8000") is True

    # Invalid CSS selector containing sensitive assignment or unsafe characters -> 400
    pid = env.project(env.dynamic)
    ref = c.post(
        "secrets/session",
        json={"scope": "target", "project_id": pid, "role": "normal_user", "value": "val-1"},
    ).json()["secret_ref"]
    cfg = c.get(f"projects/{pid}").json()["config"]
    cfg["auth_profiles"] = [{"role": "normal_user", "type": "bearer", "secret_ref": ref}]
    for bad_sel in ("input[password=1]", "javascript:alert(1)", "#a;drop"):
        bad_cfg = cfg | {
            "e2e_config": {
                "enabled": True,
                "routes": [],
                "login_flow": {
                    "login_path": "/ui/login",
                    "account_label": "demo",
                    "role": "normal_user",
                    "username_selector": "#u",
                    "pass_field_selector": bad_sel,
                    "submit_selector": "#s",
                    "success_path_prefix": "/ui/reports",
                },
            }
        }
        assert c.put(f"projects/{pid}/inputs", json=bad_cfg).status_code == 400

    # OP-26 static_only_report + confirm_e2e=True -> 409 PLAN_MODIFIED
    bid = env.batch(pid)
    st = env.state(bid)
    r_bad_resume = c.post(
        f"batches/{bid}/resume",
        json={
            "action": "static_only_report",
            "expected_version": st["version"],
            "confirm_e2e": True,
        },
        headers=key(),
    )
    assert r_bad_resume.status_code == 409 and r_bad_resume.json()["code"] == "PLAN_MODIFIED"

