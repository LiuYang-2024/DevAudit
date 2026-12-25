"""Run migration checks only on isolated, newly allocated SQLite databases."""

import hashlib
import json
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
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT IN ('alembic_version','sqlite_sequence') ORDER BY name"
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


def seed(db):
    db.executescript("""
    INSERT INTO projects VALUES('p','demo','whitebox','local',0,'{}',0,NULL,'w','now','now');
    INSERT INTO ai_profiles VALUES('m','w','M','byom_api','custom','http://127.0.0.1',1,'test',NULL,NULL,NULL,10,'[]',NULL,NULL,1);
    INSERT INTO project_inputs(id,project_id,workspace_id,version_ref,exclude_globs_json,allowed_methods_json,sample_vars_json,scoped_samples_json,auth_profiles_meta_json,ai_profile_id,confirm_remote,confirm_prod) VALUES('i','p','w','v1','[]','["GET"]','{}','[]','[]','m',0,0);
    INSERT INTO audit_batches(id,project_id,version_ref,status,version,plan_revision,report_revision,strict_offline_snapshot,input_snapshot_json,build_manifest_json,experiment_snapshot_json,delivery_reason_json,stage_timings_json,langgraph_thread_id,started_at,cancel_requested,delivery_recommendation) VALUES
    ('old','p','v1','REPORT_READY',3,0,1,0,'{}','{}','{}','[]','{}','old','now',0,'BLOCKED'),
    ('wait','p','v1','WAITING_PRIVACY',2,0,0,0,'{}','{}','{}','[]','{}','wait','now',0,NULL);
    INSERT INTO report_snapshots VALUES('r','old',1,'{}','now');
    INSERT INTO idempotency_keys VALUES('k','w','key','15','p','wait',printf('%064d',0),202,'{}','now');
    INSERT INTO eval_runs(id,workspace_id,suite_name,experiment_snapshot_json,details_json,out_of_scope_misjudgments,extra_findings_count,created_at) VALUES('run','w','demo-report-app','{}','{}',0,0,'now');
    """)


@pytest.mark.parametrize("populated", [False, True], ids=["empty", "existing"])
def test_upgrade(tmp_path, populated):
    dbfile = tmp_path / "upgrade.db"
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.attributes["url"] = URL.create("sqlite", database=str(dbfile))
    if populated:
        command.upgrade(cfg, "001_frozen")
        with closing(sqlite3.connect(dbfile)) as db:
            db.execute("pragma foreign_keys=ON")
            seed(db)
            prior = inventory(db)
            before = contents(db, prior)
    command.upgrade(cfg, "002_m1b")
    with closing(sqlite3.connect(dbfile)) as db:
        db.execute("pragma foreign_keys=ON")
        assert db.execute("pragma foreign_keys").fetchone() == (1,)
        assert db.execute("pragma integrity_check").fetchall() == [("ok",)]
        assert not db.execute("pragma foreign_key_check").fetchall()
        assert db.execute("select version_num from alembic_version").fetchone() == (
            "002_m1b",
        )
        schema = inventory(db)
        assert len(schema) == 16
        indexes = {
            k: v
            for row in schema.values()
            for k, v in row["indexes"].items()
            if not k.startswith("sqlite_")
        }
        assert len(indexes) == 18
        assert indexes["ix_batch_history"] == [
            0,
            0,
            ["project_id", "status", "started_at", "id"],
        ]
        assert indexes["ux_eval_batch"] == [1, 1, ["batch_id"]]
        assert indexes["ix_routing_profile"] == [
            0,
            0,
            ["workspace_id", "ai_profile_id"],
        ]
        assert len(schema["ai_routing"]["foreign_keys"]) == 4
        assert len(schema["eval_runs"]["foreign_keys"]) == 1
        if populated:
            for name, info in prior.items():
                assert info["indexes"].items() <= schema[name]["indexes"].items()
                assert (
                    info["foreign_keys"]
                    == schema[name]["foreign_keys"][: len(info["foreign_keys"])]
                )
            assert contents(db, prior) == before
            assert db.execute("select batch_id from eval_runs").fetchone() == (None,)
            for column, value in [
                ("allowlist_id", "cli"),
                ("provider_mode", "local_cli_agent"),
                ("timeout_sec", 0),
                ("is_default", 2),
                ("secret_mask", "visible"),
                ("last_check_status", "unknown"),
                ("capability_tags_json", "broken"),
            ]:
                with pytest.raises(sqlite3.IntegrityError):
                    db.execute(f"UPDATE ai_profiles SET {column}=?", (value,))
            db.rollback()
        print(
            json.dumps(
                dict(
                    existing=populated,
                    revision="002_m1b",
                    integrity="ok",
                    foreign_key_errors=0,
                    schema=schema,
                    contents=contents(db, schema),
                )
            )
        )
    command.downgrade(cfg, "001_frozen")
    if populated:
        with closing(sqlite3.connect(dbfile)) as db:
            assert contents(db, prior) == before
        command.upgrade(cfg, "002_m1b")
        with closing(sqlite3.connect(dbfile)) as db:
            db.execute("insert into ai_routing values('w','p','alignment','m',1,'now')")
            db.commit()
        with pytest.raises(RuntimeError):
            command.downgrade(cfg, "001_frozen")
