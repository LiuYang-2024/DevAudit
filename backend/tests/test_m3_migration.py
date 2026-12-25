"""Verify 003_m2 -> 004_m3 lossless migration, 4-source cap CHECK, e2e_artifacts constraints, and downgrade guard."""

import hashlib
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import URL

from alembic import command

ROOT = Path(__file__).resolve().parents[1]


def inventory(db):
    tables = [
        row[0]
        for row in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT IN ('alembic_version','sqlite_sequence') ORDER BY name"
        )
    ]
    return {
        table: dict(
            columns=[x[1] for x in db.execute(f"pragma table_info({table})")],
            indexes={
                r[1]: [
                    r[2],
                    r[4],
                    [x[2] for x in db.execute(f"pragma index_info({r[1]})")],
                ]
                for r in db.execute(f"pragma index_list({table})")
            },
            foreign_keys=list(db.execute(f"pragma foreign_key_list({table})")),
        )
        for table in tables
    }


def contents(db, schema):
    result = {}
    for name, info in schema.items():
        cols = ",".join(info["columns"])
        rows = list(db.execute(f"SELECT {cols} FROM {name} ORDER BY rowid"))
        result[name] = [len(rows), hashlib.sha256(repr(rows).encode()).hexdigest()]
    return result


def seed_m2(db):
    db.executescript("""
    INSERT INTO projects VALUES('p','demo','whitebox','local',0,'{}',0,NULL,'w','now','now');
    INSERT INTO ai_profiles VALUES('m','w','M','byom_api','custom','http://127.0.0.1',1,'test',NULL,NULL,NULL,10,'[]',NULL,NULL,1);
    INSERT INTO project_inputs(id,project_id,workspace_id,version_ref,exclude_globs_json,allowed_methods_json,sample_vars_json,scoped_samples_json,auth_profiles_meta_json,ai_profile_id,confirm_remote,confirm_prod,retrieval_config_json)
      VALUES('i','p','w','v1','[]','["GET"]','{}','[]','[]','m',0,0,'{"code_rag_enabled":true,"graph_rag_enabled":true,"top_k":5}');
    INSERT INTO ai_routing VALUES('w','p','alignment','m',1,'now');
    INSERT INTO audit_batches(id,project_id,version_ref,status,version,plan_revision,report_revision,strict_offline_snapshot,input_snapshot_json,build_manifest_json,experiment_snapshot_json,delivery_reason_json,stage_timings_json,langgraph_thread_id,started_at,cancel_requested,delivery_recommendation)
      VALUES('old','p','v1','REPORT_READY',3,0,1,0,'{}','{}','{}','[]','{}','old','now',0,'BLOCKED');
    INSERT INTO findings VALUES(
      'f1','old','CP-01','REQ-003','Missing 403','doc_missing','High',1,
      'fail_confirmed','deterministic_openapi','有效契约声明','GET /reports/export',
      1,NULL,'supported_by_fact',1,'{"check":"contract"}','补齐契约','now'
    );
    INSERT INTO human_reviews VALUES('hr1','f1',NULL,'approve_exception','历史人工复核保留','local_admin',0,'now',1);
    INSERT INTO code_chunks VALUES('chk1','old','service.py','service.guard','service_fn',1,10,'0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef','summary','["guard"]','[]',NULL,'now');
    INSERT INTO batch_graphs VALUES('old','graph-v1','{"nodes":[],"edges":[]}','[]','{}',0,'now');
    INSERT INTO report_snapshots VALUES('r','old',1,'{}','now');
    INSERT INTO eval_runs(id,workspace_id,suite_name,experiment_snapshot_json,details_json,out_of_scope_misjudgments,extra_findings_count,created_at,batch_id)
      VALUES('run','w','demo-report-app','{}','{}',0,0,'now','old');
    """)


@pytest.mark.parametrize("populated", [False, True], ids=["empty", "existing_003_m2"])
def test_m3_upgrade_constraints_and_downgrade(tmp_path, populated):
    dbfile = tmp_path / "m3_upgrade.db"
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.attributes["url"] = URL.create("sqlite", database=str(dbfile))

    if populated:
        command.upgrade(cfg, "003_m2")
        with closing(sqlite3.connect(dbfile)) as db:
            db.execute("pragma foreign_keys=ON")
            seed_m2(db)
            prior = inventory(db)
            before = contents(db, prior)

    command.upgrade(cfg, "004_m3")

    for _ in range(2):
        with closing(sqlite3.connect(dbfile)) as db:
            db.execute("pragma foreign_keys=ON")
            assert db.execute("pragma foreign_keys").fetchone() == (1,)
            assert db.execute("pragma integrity_check").fetchall() == [("ok",)]
            assert not db.execute("pragma foreign_key_check").fetchall()
            assert db.execute("select version_num from alembic_version").fetchone() == (
                "004_m3",
            )
            schema = inventory(db)
            assert len(schema) == 19
            indexes = {
                k: v
                for row in schema.values()
                for k, v in row["indexes"].items()
                if not k.startswith("sqlite_")
            }
            assert len(indexes) == 23
            assert "ix_evidence" in indexes
            assert "ix_e2e_artifacts_batch" in indexes
            assert "ix_e2e_artifacts_purged" in indexes
            assert "m3_config_json" in schema["project_inputs"]["columns"]
            assert "e2e_artifacts" in schema

            if populated:
                assert contents(db, prior) == before
                assert db.execute("select count(*) from findings").fetchone() == (1,)
                assert db.execute("select count(*) from human_reviews").fetchone() == (1,)
                assert db.execute("select count(*) from code_chunks").fetchone() == (1,)
                assert db.execute("select count(*) from batch_graphs").fetchone() == (1,)
                assert db.execute(
                    "select m3_config_json from project_inputs"
                ).fetchone() == (None,)

    # Verify DB-level 4-source cap CHECK and e2e_artifacts CHECK constraints
    with closing(sqlite3.connect(dbfile)) as db:
        db.execute("pragma foreign_keys=ON")
        if not populated:
            seed_m2(db)
            db.commit()
        for src in ("llm_proposal", "code_rag", "graph_rag", "cross_verify"):
            for bad_verdict in ("pass", "fail_confirmed"):
                with pytest.raises(sqlite3.IntegrityError):
                    db.execute(
                        "INSERT INTO findings VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (
                            f"bad_{src}_{bad_verdict}",
                            "old",
                            "CP-M3",
                            "REQ-007",
                            "bad",
                            "unverified",
                            "Info",
                            0,
                            bad_verdict,
                            src,
                            "scope",
                            None,
                            0,
                            None,
                            "unverified_semantic",
                            0,
                            "{}",
                            "review",
                            "now",
                        ),
                    )
                db.rollback()
            db.execute(
                "INSERT INTO findings VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    f"ok_{src}",
                    "old",
                    "CP-M3",
                    "REQ-007",
                    "ok",
                    "unverified",
                    "Info",
                    0,
                    "needs_human_review",
                    src,
                    "scope",
                    None,
                    0,
                    None,
                    "unverified_semantic",
                    0,
                    "{}",
                    "review",
                    "now",
                ),
            )
            db.rollback()

        sha = "a" * 64
        # redacted=0 must be rejected
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "INSERT INTO e2e_artifacts VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("a1", "old", None, "p1", "/ui/login", "screenshot", "w/old/a1.png", sha, 100, 1280, 720, 0, 0, "now"),
            )
        db.rollback()
        # byte_size > 2MB must be rejected
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "INSERT INTO e2e_artifacts VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("a2", "old", None, "p1", "/ui/login", "screenshot", "w/old/a2.png", sha, 2097153, 1280, 720, 1, 0, "now"),
            )
        db.rollback()
        # purged=1 with non-null rel_path must be rejected
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "INSERT INTO e2e_artifacts VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("a3", "old", None, "p1", "/ui/login", "screenshot", "w/old/a3.png", sha, 0, 1280, 720, 1, 1, "now"),
            )
        db.rollback()
        # valid redacted unpurged and purged rows succeed
        db.execute(
            "INSERT INTO e2e_artifacts VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("a_ok1", "old", None, "p1", "/ui/login", "screenshot", "w/old/a_ok1.png", sha, 1024, 1280, 720, 1, 0, "now"),
        )
        db.execute(
            "INSERT INTO e2e_artifacts VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("a_ok2", "old", None, "p1", "/ui/login", "screenshot", None, sha, 0, 1280, 720, 1, 1, "now"),
        )
        db.rollback()

    if populated:
        command.downgrade(cfg, "003_m2")
        with closing(sqlite3.connect(dbfile)) as db:
            assert db.execute("select version_num from alembic_version").fetchone() == (
                "003_m2",
            )
            assert contents(db, prior) == before
            assert db.execute("select count(*) from human_reviews").fetchone() == (1,)
            assert db.execute("select count(*) from code_chunks").fetchone() == (1,)
            assert db.execute("select count(*) from batch_graphs").fetchone() == (1,)

        command.upgrade(cfg, "004_m3")
        with closing(sqlite3.connect(dbfile)) as db:
            db.execute("pragma foreign_keys=ON")
            db.execute(
                "INSERT INTO e2e_artifacts VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("a_hot", "old", None, "p1", "/ui/login", "screenshot", "w/old/a_hot.png", "a" * 64, 1024, 1280, 720, 1, 0, "now"),
            )
            db.commit()
        with pytest.raises(RuntimeError):
            command.downgrade(cfg, "003_m2")


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO e2e_artifacts VALUES('a_hot','old',NULL,'p1','/ui/login','screenshot','w/old/a_hot.png','aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',100,1280,720,1,0,'now')",
        "UPDATE project_inputs SET m3_config_json='{\"linter_enabled\":true}' WHERE id='i'",
        "INSERT INTO findings VALUES('f_m3','old','CP-05','REQ-007','L','rule_violation','High',1,'fail_confirmed','deterministic_linter','s','api/admin_stats.py:3-3',1,NULL,'supported_by_fact',1,'{}','n','now')",
        "INSERT INTO test_cases VALUES('tc1','old','CP-01','v1','GET','/health','anonymous','{}','not_applicable',0,1,'{}','{\"expected_statuses\":[200]}',NULL,0,NULL,NULL,NULL,'rule','{}'); INSERT INTO approval_records VALUES('ap1','old',1,'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa','run_dynamic','local','http://127.0.0.1','[\"tc1\"]',0,'now'); INSERT INTO execution_attempts(id,batch_id,test_case_id,approval_id,attempt_no,runner,role,is_mutating,exec_status) VALUES('ea1','old','tc1','ap1',1,'playwright','anonymous',0,'PENDING')",
        "INSERT INTO eval_runs(id,workspace_id,suite_name,experiment_snapshot_json,details_json,out_of_scope_misjudgments,extra_findings_count,created_at) VALUES('r_e4','w','demo-report-app','{\"experiment\":\"E4\"}','{}',0,0,'now')",
        "UPDATE audit_batches SET input_snapshot_json='{\"linter_enabled\":true}' WHERE id='old'",
    ],
    ids=[
        "e2e_artifacts",
        "project_inputs_m3",
        "findings_m3_source",
        "attempts_playwright",
        "eval_runs_e4",
        "batches_m3_snapshot",
    ],
)
def test_m3_downgrade_blocks_all_six_hot_data_guards(tmp_path, sql):
    dbfile = tmp_path / "guard.db"
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.attributes["url"] = URL.create("sqlite", database=str(dbfile))
    command.upgrade(cfg, "003_m2")
    with closing(sqlite3.connect(dbfile)) as db:
        db.execute("pragma foreign_keys=ON")
        seed_m2(db)
        db.commit()
    command.upgrade(cfg, "004_m3")
    with closing(sqlite3.connect(dbfile)) as db:
        db.execute("pragma foreign_keys=ON")
        db.executescript(sql)
        db.commit()
    with pytest.raises(RuntimeError):
        command.downgrade(cfg, "003_m2")

