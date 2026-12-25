"""Verify 002_m1b -> 003_m2 lossless migration, findings RAG cap CHECK, and downgrade guard."""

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


def seed_m1b(db):
    db.executescript("""
    INSERT INTO projects VALUES('p','demo','whitebox','local',0,'{}',0,NULL,'w','now','now');
    INSERT INTO ai_profiles VALUES('m','w','M','byom_api','custom','http://127.0.0.1',1,'test',NULL,NULL,NULL,10,'[]',NULL,NULL,1);
    INSERT INTO project_inputs(id,project_id,workspace_id,version_ref,exclude_globs_json,allowed_methods_json,sample_vars_json,scoped_samples_json,auth_profiles_meta_json,ai_profile_id,confirm_remote,confirm_prod)
      VALUES('i','p','w','v1','[]','["GET"]','{}','[]','[]','m',0,0);
    INSERT INTO ai_routing VALUES('w','p','alignment','m',1,'now');
    INSERT INTO audit_batches(id,project_id,version_ref,status,version,plan_revision,report_revision,strict_offline_snapshot,input_snapshot_json,build_manifest_json,experiment_snapshot_json,delivery_reason_json,stage_timings_json,langgraph_thread_id,started_at,cancel_requested,delivery_recommendation)
      VALUES('old','p','v1','REPORT_READY',3,0,1,0,'{}','{}','{}','[]','{}','old','now',0,'BLOCKED');
    INSERT INTO findings VALUES(
      'f1','old','CP-01','REQ-003','Missing 403','doc_missing','High',1,
      'fail_confirmed','deterministic_openapi','有效契约声明','GET /reports/export',
      1,NULL,'supported_by_fact',1,'{"check":"contract"}','补齐契约','now'
    );
    INSERT INTO human_reviews VALUES('hr1','f1',NULL,'approve_exception','历史人工复核保留','local_admin',0,'now',1);
    INSERT INTO report_snapshots VALUES('r','old',1,'{}','now');
    INSERT INTO eval_runs(id,workspace_id,suite_name,experiment_snapshot_json,details_json,out_of_scope_misjudgments,extra_findings_count,created_at,batch_id)
      VALUES('run','w','demo-report-app','{}','{}',0,0,'now','old');
    """)


@pytest.mark.parametrize("populated", [False, True], ids=["empty", "existing_002_m1b"])
def test_m2_upgrade_constraints_and_downgrade(tmp_path, populated):
    dbfile = tmp_path / "m2_upgrade.db"
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.attributes["url"] = URL.create("sqlite", database=str(dbfile))

    if populated:
        command.upgrade(cfg, "002_m1b")
        with closing(sqlite3.connect(dbfile)) as db:
            db.execute("pragma foreign_keys=ON")
            seed_m1b(db)
            prior = inventory(db)
            before = contents(db, prior)

    command.upgrade(cfg, "003_m2")

    for _ in range(2):
        with closing(sqlite3.connect(dbfile)) as db:
            db.execute("pragma foreign_keys=ON")
            assert db.execute("pragma foreign_keys").fetchone() == (1,)
            assert db.execute("pragma integrity_check").fetchall() == [("ok",)]
            assert not db.execute("pragma foreign_key_check").fetchall()
            assert db.execute("select version_num from alembic_version").fetchone() == (
                "003_m2",
            )
            schema = inventory(db)
            assert len(schema) == 18
            indexes = {
                k: v
                for row in schema.values()
                for k, v in row["indexes"].items()
                if not k.startswith("sqlite_")
            }
            assert len(indexes) == 21
            assert "ix_evidence" in indexes
            assert "ix_chunks_batch" in indexes
            assert "ix_chunks_symbol" in indexes
            assert "ix_batch_graphs_purged" in indexes
            assert "retrieval_config_json" in schema["project_inputs"]["columns"]

            if populated:
                assert contents(db, prior) == before
                assert db.execute("select count(*) from findings").fetchone() == (1,)
                assert db.execute("select count(*) from human_reviews").fetchone() == (1,)
                assert db.execute(
                    "select retrieval_config_json from project_inputs"
                ).fetchone() == (None,)

    # Verify DB-level hard cap CHECK blocks code_rag/graph_rag with pass/fail_confirmed
    with closing(sqlite3.connect(dbfile)) as db:
        db.execute("pragma foreign_keys=ON")
        if not populated:
            seed_m1b(db)
            db.commit()
        for src in ("code_rag", "graph_rag", "llm_proposal"):
            for bad_verdict in ("pass", "fail_confirmed"):
                with pytest.raises(sqlite3.IntegrityError):
                    db.execute(
                        "INSERT INTO findings VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (
                            f"bad_{src}_{bad_verdict}",
                            "old",
                            "CP-M2",
                            "REQ-003",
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
            # Allowed capped verdicts must succeed
            db.execute(
                "INSERT INTO findings VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    f"ok_{src}",
                    "old",
                    "CP-M2",
                    "REQ-003",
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

    if populated:
        # Clean downgrade succeeds when no M2 data exists
        command.downgrade(cfg, "002_m1b")
        with closing(sqlite3.connect(dbfile)) as db:
            assert db.execute("select version_num from alembic_version").fetchone() == (
                "002_m1b",
            )
            assert contents(db, prior) == before
            assert db.execute("select count(*) from human_reviews").fetchone() == (1,)

        # Upgrade again, insert hot M2 data, and verify downgrade is blocked
        command.upgrade(cfg, "003_m2")
        with closing(sqlite3.connect(dbfile)) as db:
            db.execute("pragma foreign_keys=ON")
            db.execute(
                "INSERT INTO batch_graphs VALUES('old','graph-v1','{\"nodes\":[],\"edges\":[]}','[]','{}',0,'now')"
            )
            db.commit()
        with pytest.raises(RuntimeError):
            command.downgrade(cfg, "002_m1b")
