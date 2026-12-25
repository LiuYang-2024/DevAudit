"""Comprehensive M2 backend tests covering Code RAG, GraphRAG, OP-31, purge, and E2/E3."""

import json
import sqlite3

import pytest
from conftest import key
from test_s2_gates import consent, edits, resume

from devaudit.application.purge import purge
from devaudit.cli import SUITE
from devaudit.domain.safety import Sanitizer
from devaudit.domain.verdict import cap_verdict, verdict
from devaudit.infrastructure.lab import lab
from devaudit.infrastructure.local import LocalInputs


def _create_byom(env, url, *, local=False, label="emb"):
    return env.client.post(
        "ai-profiles",
        json=dict(
            label=label,
            provider_mode="byom_api",
            preset_type="openai_compatible",
            base_url=url,
            model_name="embed-v1",
            declared_strict_local=local,
        ),
        headers=key(),
    ).json()["id"]


def test_sanitizer_preserves_m2_metadata_booleans():
    cleaner = Sanitizer()
    payload = {
        "graph_ready": True,
        "has_broken_link": False,
        "purged": False,
        "code_rag_enabled": True,
        "graph_rag_enabled": True,
        "is_auth_guard": True,
        "comparable": True,
        "requires_secret": False,
        "api_key": "should-be-masked",
        "authorization": "Bearer secret123",
    }
    cleaned = cleaner.clean(payload)
    assert cleaned["graph_ready"] is True
    assert cleaned["has_broken_link"] is False
    assert cleaned["purged"] is False
    assert cleaned["code_rag_enabled"] is True
    assert cleaned["graph_rag_enabled"] is True
    assert cleaned["is_auth_guard"] is True
    assert cleaned["comparable"] is True
    assert cleaned["requires_secret"] is False
    assert cleaned["api_key"] == "***"
    assert cleaned["authorization"] == "***"


def test_retrieval_config_validation_and_defaults(env):
    c = env.client
    # Default all-off
    pid = env.project()
    proj = c.get(f"projects/{pid}").json()
    assert proj["config"]["retrieval_config"] == {
        "code_rag_enabled": False,
        "graph_rag_enabled": False,
        "top_k": 5,
    }
    # Historical row with NULL retrieval_config_json reads back default all-off
    with env.s.store.transaction(True) as tx:
        tx.update("project_inputs", {"project_id": pid}, retrieval_config_json=None)
    assert c.get(f"projects/{pid}").json()["config"]["retrieval_config"] == {
        "code_rag_enabled": False,
        "graph_rag_enabled": False,
        "top_k": 5,
    }
    # top_k out of range -> 400
    for bad_k in (0, 21, -1):
        r = c.post(
            "projects",
            json=env.config
            | {"retrieval_config": {"code_rag_enabled": True, "top_k": bad_k}},
            headers=key(),
        )
        assert r.status_code == 400
    # blackbox + code_rag_enabled=True -> 400 PROJECT_POLICY_VIOLATION
    blackbox = {
        "name": "bb",
        "version_ref": "v1",
        "mode": "blackbox",
        "environment": "local",
        "base_url": "http://127.0.0.1:8021",
        "openapi_ref": "./openapi.yaml",
        "requirements_path": "./docs/requirements.md",
        "retrieval_config": {"code_rag_enabled": True, "graph_rag_enabled": False, "top_k": 5},
    }
    r = c.post("projects", json=blackbox, headers=key())
    assert r.status_code == 400 and r.json()["code"] == "PROJECT_POLICY_VIOLATION"
    # blackbox + graph_rag_enabled=True -> allowed!
    blackbox_graph = blackbox | {
        "retrieval_config": {"code_rag_enabled": False, "graph_rag_enabled": True, "top_k": 5}
    }
    r2 = c.post("projects", json=blackbox_graph, headers=key())
    assert r2.status_code == 201
    bid = env.batch(r2.json()["project_id"])
    g = c.get(f"batches/{bid}/graph").json()
    assert g["graph_ready"] is True
    assert g["stats"]["nodes_by_kind"]["requirement"] == 10
    assert g["stats"]["nodes_by_kind"]["code_route"] == 0


def test_op14_embedding_validation_and_strict_offline(env, monkeypatch):
    from devaudit.infrastructure import agents
    from devaudit.infrastructure.lab import loopback
    from fastapi import FastAPI, Request

    c = env.client
    with lab(SUITE) as mock:
        ext_emb = _create_byom(env, mock.model_url, local=False, label="ext-emb")
        loc_emb = _create_byom(env, mock.model_url, local=True, label="loc-emb")
        dis_emb = c.post(
            "ai-profiles",
            json=dict(label="dis", provider_mode="disabled"),
            headers=key(),
        ).json()["id"]

        pid = env.project(
            env.config
            | {
                "strict_offline": True,
                "retrieval_config": {
                    "code_rag_enabled": True,
                    "graph_rag_enabled": False,
                    "top_k": 5,
                },
            }
        )
        # strict_offline=True + non-local embedding -> 400 STRICT_OFFLINE_CONFLICT
        r = c.put(
            "ai-routing",
            json=dict(
                project_id=pid,
                expected_revision=0,
                routes=dict(
                    embedding=ext_emb, alignment=None, test_gen=None, cross_verify=None
                ),
            ),
        )
        assert r.status_code == 400 and r.json()["code"] == "STRICT_OFFLINE_CONFLICT"
        assert "suggestion" in r.json()

        # strict_offline=True + declared_strict_local embedding -> 200 & active_nodes includes embedding
        r2 = c.put(
            "ai-routing",
            json=dict(
                project_id=pid,
                expected_revision=0,
                routes=dict(
                    embedding=loc_emb, alignment=None, test_gen=None, cross_verify=None
                ),
            ),
        )
        assert r2.status_code == 200 and "embedding" in r2.json()["active_nodes"]

        # disabled embedding -> 200 & active_nodes excludes embedding
        r3 = c.put(
            "ai-routing",
            json=dict(
                project_id=pid,
                expected_revision=1,
                routes=dict(
                    embedding=dis_emb, alignment=None, test_gen=None, cross_verify=None
                ),
            ),
        )
        assert r3.status_code == 200 and "embedding" not in r3.json()["active_nodes"]

        # Agent profile bound to embedding -> 400 INVALID_INPUT
        agent_app = FastAPI()

        @agent_app.post("/v1/proposals")
        async def _resp(req: Request):
            p = await req.json()
            return dict(version="0.3", task_id=p["task_id"], node_type=p["node_type"], proposals=[])

        with loopback(agent_app) as aurl:
            policy = {
                "agents": [
                    dict(
                        allowlist_id="mcp_emb_test",
                        label="agent",
                        provider_mode="http_mcp_agent",
                        base_url=aurl + "/v1/proposals",
                        requires_secret=False,
                        models=["m"],
                    )
                ]
            }
            monkeypatch.setattr(agents, "read", lambda *_: (json.dumps(policy).encode(), 1))
            aid = c.post(
                "ai-profiles",
                json=dict(
                    allowlist_id="mcp_emb_test",
                    label="mcp",
                    provider_mode="http_mcp_agent",
                    model_name="m",
                ),
                headers=key(),
            ).json()["id"]
            pid_online = env.project(env.config | {"strict_offline": False})
            r_agent = c.put(
                "ai-routing",
                json=dict(
                    project_id=pid_online,
                    expected_revision=0,
                    routes=dict(
                        embedding=aid, alignment=None, test_gen=None, cross_verify=None
                    ),
                ),
            )
            assert r_agent.status_code == 400 and r_agent.json()["code"] == "INVALID_INPUT"


def test_code_rag_offline_ast_safety_and_external_embedding_d2_gate(env, tmp_path):
    c = env.client
    with lab(SUITE) as mock:
        ext_emb = _create_byom(env, mock.model_url, local=False, label="ext-emb")
        ext_llm = _create_byom(env, mock.model_url, local=False, label="ext-llm")
        loc_emb = _create_byom(env, mock.model_url, local=True, label="loc-emb")

        # 1) Pure offline lexical_ast + local embedding hybrid_local
        pid_loc = env.project(
            env.config
            | {
                "strict_offline": True,
                "retrieval_config": {
                    "code_rag_enabled": True,
                    "graph_rag_enabled": True,
                    "top_k": 5,
                },
            }
        )
        c.put(
            "ai-routing",
            json=dict(
                project_id=pid_loc,
                expected_revision=0,
                routes=dict(
                    embedding=loc_emb, alignment=None, test_gen=None, cross_verify=None
                ),
            ),
        )
        bid_loc = env.batch(pid_loc)
        assert env.state(bid_loc)["status"] == "REPORT_READY"
        assert len(mock.embedding_calls) == 1
        with env.s.store.transaction() as tx:
            chunks = tx.rows("code_chunks", batch_id=bid_loc)
            assert len(chunks) >= 5
            assert all(ch["embedding_json"] for ch in chunks)
            assert any(ch["file_path"] == "service.py" for ch in chunks)
            assert str(SUITE) not in json.dumps(chunks)

        # 2) External embedding + external alignment -> M2-D1: 0 calls in STATIC_SCANNING,
        #    included in D2 preview, fallback -> 0 calls, allow_once -> dispatches without mutating alignment body
        mock.embedding_calls.clear()
        mock.model_calls.clear()
        pid_ext = env.project(
            env.config
            | {
                "strict_offline": False,
                "ai_provider_mode": "byom_api",
                "ai_profile_id": ext_llm,
                "retrieval_config": {
                    "code_rag_enabled": True,
                    "graph_rag_enabled": True,
                    "top_k": 5,
                },
            }
        )
        c.put(
            "ai-routing",
            json=dict(
                project_id=pid_ext,
                expected_revision=0,
                routes=dict(
                    embedding=ext_emb, alignment=ext_llm, test_gen=None, cross_verify=None
                ),
            ),
        )

        # 2a) Reject / fallback_deterministic -> 0 external calls
        bid_fb = env.batch(pid_ext)
        assert env.state(bid_fb)["status"] == "WAITING_PRIVACY"
        assert len(mock.embedding_calls) == 0 and len(mock.model_calls) == 0
        prev = c.get(f"batches/{bid_fb}/privacy-preview?include_payload=true").json()
        assert "code_chunk" in prev["categories"]
        assert any("embedding" in r["nodes"] for r in prev["receivers"])
        assert (
            c.post(
                f"batches/{bid_fb}/privacy-consent",
                json=consent(env, f"batches/{bid_fb}", "fallback_deterministic"),
                headers=key(),
            ).status_code
            == 202
        )
        assert len(mock.embedding_calls) == 0 and len(mock.model_calls) == 0
        assert env.state(bid_fb)["status"] == "REPORT_READY"

        # 2b) allow_once -> dispatches embedding & alignment; all signed LLM bodies unchanged!
        bid_ok = env.batch(pid_ext)
        prev2 = c.get(f"batches/{bid_ok}/privacy-preview?include_payload=true").json()
        signed_llm_bodies = [
            p["body"]
            for p in prev2["payload"]["items"]
            if p["node_type"] != "embedding"
        ]
        assert (
            c.post(
                f"batches/{bid_ok}/privacy-consent",
                json=consent(env, f"batches/{bid_ok}", "allow_once"),
                headers=key(),
            ).status_code
            == 202
        )
        assert len(mock.embedding_calls) == 1
        assert mock.model_calls == signed_llm_bodies
        assert env.state(bid_ok)["status"] == "REPORT_READY"

        # Snapshot freeze: changing project retrieval_config does not affect bid_ok
        cfg_now = c.get(f"projects/{pid_ext}").json()["config"]
        cfg_now["retrieval_config"] = {
            "code_rag_enabled": False,
            "graph_rag_enabled": False,
            "top_k": 2,
        }
        assert c.put(f"projects/{pid_ext}/inputs", json=cfg_now).status_code == 200
        assert env.state(bid_ok)["retrieval_config"]["code_rag_enabled"] is True
        assert env.state(bid_ok)["retrieval_config"]["top_k"] == 5

        # OP-22 returns retrieved_chunks & graph_node_id
        findings = env.entries(bid_ok)
        f_req3 = next(f for f in findings if f["req_id"] == "REQ-003")
        detail = c.get(f"findings/{f_req3['finding_id']}").json()
        assert detail["graph_node_id"] == f"fnd:{f_req3['finding_id']}"
        assert len(detail["retrieved_chunks"]) >= 1
        assert detail["retrieved_chunks"][0]["purged"] is False


def test_graph_rag_op31_filters_broken_links_and_purge(env, tmp_path):
    c = env.client
    # 1) Unenabled batch -> OP-31 returns 200 + graph_ready=False + honest reason + zero stats
    pid_off = env.project()
    bid_off = env.batch(pid_off)
    assert env.state(bid_off)["graph_ready"] is False
    g_off = c.get(f"batches/{bid_off}/graph")
    assert g_off.status_code == 200
    body_off = g_off.json()
    assert body_off["graph_ready"] is False and body_off["reason"]
    assert body_off["nodes"] == [] and body_off["edges"] == [] and body_off["broken_links"] == []
    assert sum(body_off["stats"]["nodes_by_kind"].values()) == 0
    # Unknown query param -> 400
    assert c.get(f"batches/{bid_off}/graph?unknown=1").status_code == 400
    # DRAFT state -> 409 STATE_CONFLICT
    with env.s.store.transaction(True) as tx:
        tx.update("audit_batches", {"id": bid_off}, status="DRAFT")
    assert c.get(f"batches/{bid_off}/graph").status_code == 409

    # 2) Enabled batch on demo-report-app -> GraphRAG snapshot + filtering + purge
    pid_on = env.project(
        env.config
        | {
            "retrieval_config": {
                "code_rag_enabled": True,
                "graph_rag_enabled": True,
                "top_k": 5,
            }
        }
    )
    bid_on = env.batch(pid_on)
    assert env.state(bid_on)["graph_ready"] is True
    g_full = c.get(f"batches/{bid_on}/graph").json()
    assert g_full["graph_ready"] is True and g_full["purged"] is False
    assert g_full["stats"]["nodes_by_kind"]["requirement"] == 10
    assert g_full["stats"]["edges_by_origin"]["deterministic"] > 0
    assert g_full["stats"]["edges_by_origin"]["retrieved"] > 0
    assert all(e["origin"] in ("deterministic", "retrieved") for e in g_full["edges"])
    # REQ-010 (scope=future) MUST NOT be flagged as req_unmapped
    assert not any(bl["req_id"] == "REQ-010" for bl in g_full["broken_links"])
    assert any(
        bl["type"] == "restricted_untested" and bl["req_id"] == "REQ-003"
        for bl in g_full["broken_links"]
    )

    # Filter by req_id, only_broken, kind (stats stays full-graph)
    g_req3 = c.get(f"batches/{bid_on}/graph?req_id=REQ-003").json()
    assert g_req3["stats"] == g_full["stats"]
    assert len(g_req3["nodes"]) < len(g_full["nodes"])
    g_broken = c.get(f"batches/{bid_on}/graph?only_broken=true").json()
    assert g_broken["stats"] == g_full["stats"]
    assert all(n["has_broken_link"] for n in g_broken["nodes"])
    g_kind = c.get(f"batches/{bid_on}/graph?kind=requirement").json()
    assert all(n["kind"] == "requirement" for n in g_kind["nodes"])

    # Purge deletes code_chunks and trims batch_graphs snippets while preserving topology
    with env.s.store.transaction() as tx:
        assert len(tx.rows("code_chunks", batch_id=bid_on)) > 0
    purge(env.s, bid=bid_on)
    with env.s.store.transaction() as tx:
        assert tx.rows("code_chunks", batch_id=bid_on) == []
    g_purged = c.get(f"batches/{bid_on}/graph").json()
    assert g_purged["graph_ready"] is True and g_purged["purged"] is True
    assert len(g_purged["nodes"]) == len(g_full["nodes"])
    assert len(g_purged["broken_links"]) == len(g_full["broken_links"])
    assert all(n["snippet"] is None for n in g_purged["nodes"])
    f_req3 = next(f for f in env.entries(bid_on) if f["req_id"] == "REQ-003")
    detail_purged = c.get(f"findings/{f_req3['finding_id']}").json()
    assert detail_purged["graph_node_id"] == f"fnd:{f_req3['finding_id']}"
    assert all(
        ch["summary"] is None and ch["purged"] is True
        for ch in detail_purged["retrieved_chunks"]
    )


def test_custom_project_all_four_broken_links_and_zero_hit_cap(env, tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text(
        'raise RuntimeError("never import target")\n'
        "from fastapi import FastAPI\n"
        "app = FastAPI()\n"
        '@app.get("/undoc")\n'
        "def undoc_route():\n"
        "    return {'ok': True}\n",
        encoding="utf-8",
    )
    (tmp_path / "openapi.yaml").write_text(
        "openapi: 3.1.0\n"
        "info: {title: Custom, version: v1}\n"
        "paths:\n"
        "  /ghost:\n"
        "    get:\n"
        "      responses: {'200': {description: OK}}\n",
        encoding="utf-8",
    )
    (tmp_path / "requirements.md").write_text(
        "| ID | 操作 | 允许角色 | 范围 | 核对项 | 说明 |\n"
        "|---|---|---|---|---|---|\n"
        "| REQ-01 | GET /unmapped | admin | current | access | 未映射需求 |\n"
        "| REQ-02 | GET /ghost | admin | current | access | 未实现操作 |\n"
        "| REQ-FUT | GET /future | admin | future | scope | 远期规划 |\n",
        encoding="utf-8",
    )
    env.s.inputs = LocalInputs(tmp_path, env.s.cleaner)
    pid = env.project(
        {
            "name": "custom-bl",
            "version_ref": "v1",
            "mode": "static_only",
            "source_dir": "./src",
            "openapi_ref": "./openapi.yaml",
            "requirements_path": "./requirements.md",
            "retrieval_config": {
                "code_rag_enabled": True,
                "graph_rag_enabled": True,
                "top_k": 5,
            },
        }
    )
    bid = env.batch(pid)
    g = env.client.get(f"batches/{bid}/graph").json()
    types = {bl["type"] for bl in g["broken_links"]}
    assert types == {
        "req_unmapped",
        "op_unimplemented",
        "route_undocumented",
        "restricted_untested",
    }
    assert not any(bl["req_id"] == "REQ-FUT" for bl in g["broken_links"])
    # Verify Verdict Engine capping for code_rag / graph_rag
    checked = {
        "path_valid": True,
        "symbol_aligned": True,
        "evidence_support": "supported_by_fact",
        "evidence_verified": True,
    }
    for src in ("code_rag", "graph_rag"):
        assert verdict(checked, violation=True, evidence_source=src) == "needs_human_review"
        assert verdict(checked, violation=False, evidence_source=src) == "needs_human_review"
        assert cap_verdict("pass", src) == "needs_human_review"
        assert cap_verdict("fail_confirmed", src) == "needs_human_review"


def test_web_eval_e2_vs_e3_ablation_and_comparability(env):
    c = env.client
    with lab(SUITE) as model:
        mid = _create_byom(env, model.model_url, local=False, label="eval-model")
        model.reply = None
        for exp in ("E1b", "E2", "E3"):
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
            approved = c.put(
                f"batches/{bid}/test-cases",
                json=edits(plan) | dict(fuzz_enabled=True),
                headers=key(),
            ).json()
            assert (
                c.post(
                    f"batches/{bid}/resume",
                    json=resume(approved, confirm_fuzz=True),
                    headers=key(),
                ).status_code
                == 202
            )

        items = c.get("eval/runs?page_size=20").json()["items"]
        by_exp = {item["experiment"]: item for item in items}
        assert set(by_exp) == {"E1b", "E2", "E3"}
        for exp in ("E1b", "E2", "E3"):
            row = by_exp[exp]
            assert row["comparable"] is True
            assert row["security_pass"] is True
            assert row["common_breakdown"]["verdict_accuracy"] == dict(
                numerator=7, denominator=7
            )
            assert row["breakdown"]["verdict_accuracy"] == dict(
                numerator=9, denominator=9
            )

        e2_m2 = by_exp["E2"]["m2_metrics"]
        e3_m2 = by_exp["E3"]["m2_metrics"]
        assert e2_m2["cross_file_recall_at_k"] == 1.0
        assert e2_m2["broken_link_precision"] is None
        assert e2_m2["broken_link_recall"] is None
        assert e2_m2["rag_fp_suppression_rate"] == 0.5
        assert e3_m2["cross_file_recall_at_k"] == 1.0
        assert e3_m2["broken_link_precision"] == 1.0
        assert e3_m2["broken_link_recall"] == 1.0
        assert e3_m2["rag_fp_suppression_rate"] == 1.0
        assert e3_m2["rag_fp_suppression_rate"] > e2_m2["rag_fp_suppression_rate"]
        assert by_exp["E1b"]["m2_metrics"] is None


def test_graph_rag_suppresses_middleware_missing_role_ai_fp(env):
    c = env.client
    with lab(SUITE) as mock:
        mid = _create_byom(env, mock.model_url, local=True, label="loc-llm")
        mock.reply = {
            "candidates": [
                {
                    "title": "缺少鉴权声明",
                    "category": "impl_defect",
                    "severity": "High",
                    "rationale": "audit_logs 函数未声明 Depends 鉴权",
                    "fix": "补充管理员校验",
                    "citations": [
                        {
                            "kind": "code",
                            "operation": "GET /admin/audit-logs",
                            "file": "api/audit.py",
                            "line": 5,
                            "req_id": "REQ-005",
                            "quote": "audit_logs",
                            "claim": "missing_role",
                        }
                    ],
                }
            ]
        }
        pid = env.project(
            env.config
            | {
                "strict_offline": True,
                "ai_provider_mode": "byom_api",
                "ai_profile_id": mid,
                "retrieval_config": {
                    "code_rag_enabled": True,
                    "graph_rag_enabled": True,
                    "top_k": 5,
                },
            }
        )
        bid = env.batch(pid)
        ai_entry = next(
            f for f in env.entries(bid) if f["evidence_source"] == "llm_proposal"
        )
        assert ai_entry["evidence_support"] == "contradicted_by_fact"
        assert ai_entry["evidence_verified"] is False
        assert ai_entry["verdict"] == "insufficient_evidence"
        assert ai_entry["is_blocking"] is False
