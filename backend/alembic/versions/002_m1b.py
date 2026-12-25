"""Replace only the frozen profile checks. Never rebuild attempts or rewrite JSON."""

import hashlib
import re
from pathlib import Path

import sqlalchemy as sa

from alembic import op

revision = "002_m1b"
down_revision = "001_frozen"
DDL = Path(__file__).parents[1].joinpath("schema.sql").read_text("utf8")
TABLES = re.findall(r"CREATE TABLE (\w+)", DDL)
MODES = """(provider_mode='disabled' AND allowlist_id IS NULL)
 OR (provider_mode='byom_api' AND allowlist_id IS NULL AND model_name IS NOT NULL
 AND base_url IS NOT NULL AND preset_type IS NOT NULL)
 OR (provider_mode IN ('local_cli_agent','http_mcp_agent')
 AND allowlist_id IS NOT NULL AND length(trim(allowlist_id,char(9,10,11,12,13,32)))>0
 AND model_name IS NOT NULL AND length(trim(model_name,char(9,10,11,12,13,32)))>0
 AND preset_type IS NOT NULL AND preset_type='custom' AND declared_strict_local=0
 AND ((provider_mode='local_cli_agent' AND base_url IS NULL AND secret_ref IS NULL)
 OR (provider_mode='http_mcp_agent' AND base_url IS NOT NULL AND length(trim(base_url,char(9,10,11,12,13,32)))>0)))"""


def profiles(db, forward):
    table = sa.Table("ai_profiles", sa.MetaData(), autoload_with=db)
    for check in list(table.constraints):
        if isinstance(check, sa.CheckConstraint):
            table.constraints.remove(check)
    checks = re.findall(
        r"CHECK\((.+)\)", DDL.split("CREATE TABLE ai_profiles (")[1].split(");")[0]
    )
    if len(checks) != 9:
        raise RuntimeError("Unexpected profile schema")
    for check in checks:
        if forward and check.startswith(("provider_mode", "allowlist_id")):
            continue
        table.append_constraint(sa.CheckConstraint(check))
    if forward:
        table.append_constraint(sa.CheckConstraint(MODES))
    with op.batch_alter_table("ai_profiles", copy_from=table, recreate="always"):
        pass


def snapshot(db):
    result = {}
    for name in TABLES:
        h = hashlib.sha256()
        for row in db.exec_driver_sql(f"SELECT * FROM {name} ORDER BY rowid"):
            values = tuple(row)
            if name == "eval_runs":
                values = values[:17]
            h.update(repr(values).encode())
        result[name] = h.digest()
    return result


def upgrade():
    db = op.get_bind()
    tables = {
        r[0]
        for r in db.exec_driver_sql(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT IN ('alembic_version','sqlite_sequence')"
        )
    }
    if (
        tables != set(TABLES)
        or db.exec_driver_sql(
            "SELECT 1 FROM sqlite_master WHERE type='trigger'"
        ).first()
    ):
        raise RuntimeError("Unexpected database schema")
    expected = set(re.findall(r"CREATE (?:UNIQUE )?INDEX (\w+)", DDL))
    actual = {
        r[0]
        for r in db.exec_driver_sql(
            "SELECT name FROM sqlite_master WHERE type='index' AND sql IS NOT NULL"
        )
    }
    if expected != actual or db.exec_driver_sql("PRAGMA foreign_key_check").first():
        raise RuntimeError("Unexpected indexes or foreign keys")
    before = snapshot(db)
    profiles(db, True)
    db.exec_driver_sql("""CREATE TABLE ai_routing(
      workspace_id TEXT NOT NULL,project_id TEXT NOT NULL,
      node_type TEXT NOT NULL CHECK(node_type IN ('embedding','alignment','test_gen','cross_verify')),
      ai_profile_id TEXT, revision INTEGER NOT NULL CHECK(revision>0),updated_at TEXT NOT NULL,
      PRIMARY KEY(workspace_id,project_id,node_type),
      FOREIGN KEY(workspace_id,project_id) REFERENCES projects(workspace_id,id) ON DELETE CASCADE,
      FOREIGN KEY(workspace_id,ai_profile_id) REFERENCES ai_profiles(workspace_id,id) ON DELETE RESTRICT)""")
    db.exec_driver_sql(
        "ALTER TABLE eval_runs ADD COLUMN batch_id TEXT REFERENCES audit_batches(id) ON DELETE RESTRICT"
    )
    db.exec_driver_sql(
        "CREATE UNIQUE INDEX ux_eval_batch ON eval_runs(batch_id) WHERE batch_id IS NOT NULL"
    )
    op.create_index(
        "ix_routing_profile", "ai_routing", ["workspace_id", "ai_profile_id"]
    )
    op.create_index(
        "ix_batch_history",
        "audit_batches",
        ["project_id", "status", "started_at", "id"],
    )
    if snapshot(db) != before:
        raise RuntimeError("Migration data mismatch")


def downgrade():
    db = op.get_bind()
    for condition in (
        "ai_routing",
        "ai_profiles WHERE allowlist_id IS NOT NULL",
        "eval_runs WHERE batch_id IS NOT NULL OR json_extract(details_json,'$.scoring_state') IS NOT NULL",
        "execution_attempts WHERE runner!='httpx'",
        "project_inputs WHERE manual_api_doc_path IS NOT NULL",
        "audit_batches WHERE json_extract(input_snapshot_json,'$.routing') IS NOT NULL OR json_extract(runtime_json,'$.fuzz_plan') IS NOT NULL",
        "idempotency_keys WHERE op_id='32' OR json_extract(response_body_json,'$.routing') IS NOT NULL",
    ):
        if db.exec_driver_sql("SELECT 1 FROM " + condition + " LIMIT 1").first():
            raise RuntimeError("M1b data exists. Preserve backup and repair forward.")
    op.drop_index("ix_batch_history")
    op.drop_index("ux_eval_batch")
    db.exec_driver_sql("ALTER TABLE eval_runs DROP COLUMN batch_id")
    op.drop_table("ai_routing")
    profiles(db, False)
