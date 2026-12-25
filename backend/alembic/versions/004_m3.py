"""Add M3 e2e_artifacts, project_inputs.m3_config_json, and findings 4-source cap CHECK."""

import hashlib
import re
from pathlib import Path

import sqlalchemy as sa

from alembic import op

revision = "004_m3"
down_revision = "003_m2"
DDL = Path(__file__).parents[1].joinpath("schema.sql").read_text("utf8")
BASE_TABLES = re.findall(r"CREATE TABLE (\w+)", DDL)
M2_TABLES = [*BASE_TABLES, "ai_routing", "code_chunks", "batch_graphs"]
M2_INDEXES = set(re.findall(r"CREATE (?:UNIQUE )?INDEX (\w+)", DDL)) | {
    "ux_eval_batch",
    "ix_routing_profile",
    "ix_batch_history",
    "ix_chunks_batch",
    "ix_chunks_symbol",
    "ix_batch_graphs_purged",
}

FINDINGS_COMMON_CHECKS = (
    "is_blocking IN (0,1)",
    "path_valid IN (0,1)",
    "symbol_aligned IN (0,1)",
    "evidence_verified IN (0,1)",
    "json_valid(evidence_payload_json)",
    "category IN ('doc_missing','impl_defect','test_insufficient','rule_violation','contract_mismatch','unverified')",
    "severity IN ('Critical','High','Medium','Low','Info')",
    "verdict IN ('pass','fail_confirmed','insufficient_evidence','needs_human_review')",
    "evidence_support IN ('supported_by_fact','contradicted_by_fact','unverified_semantic')",
    "evidence_verified=0 OR (path_valid=1 AND COALESCE(symbol_aligned,1)=1 AND evidence_support<>'contradicted_by_fact')",
)
CAP_OLD = (
    "evidence_source NOT IN ('llm_proposal','code_rag','graph_rag') "
    "OR verdict IN ('needs_human_review','insufficient_evidence')"
)
CAP_NEW = (
    "evidence_source NOT IN ('llm_proposal','code_rag','graph_rag','cross_verify') "
    "OR verdict IN ('needs_human_review','insufficient_evidence')"
)


def rebuild_findings(db, forward):
    table = sa.Table("findings", sa.MetaData(), autoload_with=db)
    for check in list(table.constraints):
        if isinstance(check, sa.CheckConstraint):
            table.constraints.remove(check)
    for check in FINDINGS_COMMON_CHECKS:
        table.append_constraint(sa.CheckConstraint(check))
    table.append_constraint(sa.CheckConstraint(CAP_NEW if forward else CAP_OLD))
    with op.batch_alter_table("findings", copy_from=table, recreate="always"):
        pass


def snapshot(db):
    result = {}
    for name in M2_TABLES:
        h = hashlib.sha256()
        for row in db.exec_driver_sql(f"SELECT * FROM {name} ORDER BY rowid"):
            values = tuple(row)
            if name == "project_inputs":
                values = values[:24]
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
        tables != set(M2_TABLES)
        or db.exec_driver_sql(
            "SELECT 1 FROM sqlite_master WHERE type='trigger'"
        ).first()
    ):
        raise RuntimeError("Unexpected database schema")
    actual = {
        r[0]
        for r in db.exec_driver_sql(
            "SELECT name FROM sqlite_master WHERE type='index' AND sql IS NOT NULL"
        )
    }
    if M2_INDEXES != actual or db.exec_driver_sql("PRAGMA foreign_key_check").first():
        raise RuntimeError("Unexpected indexes or foreign keys")
    before = snapshot(db)

    db.exec_driver_sql(
        "ALTER TABLE project_inputs ADD COLUMN m3_config_json TEXT "
        "CHECK(m3_config_json IS NULL OR json_valid(m3_config_json))"
    )
    rebuild_findings(db, True)
    db.exec_driver_sql(
        """CREATE TABLE e2e_artifacts (
          id TEXT NOT NULL PRIMARY KEY,
          batch_id TEXT NOT NULL,
          attempt_id TEXT,
          probe_id TEXT NOT NULL,
          route_path TEXT NOT NULL,
          artifact_kind TEXT NOT NULL CHECK(artifact_kind IN ('screenshot')),
          rel_path TEXT,
          sha256 TEXT NOT NULL CHECK(length(sha256)=64 AND sha256 NOT GLOB '*[^0-9a-f]*'),
          byte_size INTEGER NOT NULL CHECK(byte_size>=0 AND byte_size<=2097152),
          width INTEGER NOT NULL CHECK(width>0 AND width<=4096),
          height INTEGER NOT NULL CHECK(height>0 AND height<=4096),
          redacted INTEGER NOT NULL CHECK(redacted=1),
          purged INTEGER NOT NULL CHECK(purged IN (0,1)),
          created_at TEXT NOT NULL,
          CHECK((purged=0 AND rel_path IS NOT NULL AND byte_size>0) OR (purged=1 AND rel_path IS NULL AND byte_size=0)),
          FOREIGN KEY(batch_id) REFERENCES audit_batches(id) ON DELETE CASCADE,
          FOREIGN KEY(attempt_id) REFERENCES execution_attempts(id) ON DELETE SET NULL
        )"""
    )
    op.create_index(
        "ix_e2e_artifacts_batch", "e2e_artifacts", ["batch_id", "created_at", "id"]
    )
    op.create_index(
        "ix_e2e_artifacts_purged", "e2e_artifacts", ["purged", "created_at"]
    )

    after_tables = {
        r[0]
        for r in db.exec_driver_sql(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT IN ('alembic_version','sqlite_sequence')"
        )
    }
    after_indexes = {
        r[0]
        for r in db.exec_driver_sql(
            "SELECT name FROM sqlite_master WHERE type='index' AND sql IS NOT NULL"
        )
    }
    if (
        len(after_tables) != 19
        or len(after_indexes) != 23
        or "ix_evidence" not in after_indexes
        or snapshot(db) != before
    ):
        raise RuntimeError("Migration data or schema mismatch")


def downgrade():
    db = op.get_bind()
    for condition in (
        "e2e_artifacts",
        "project_inputs WHERE m3_config_json IS NOT NULL OR linter_config_path IS NOT NULL OR frontend_url IS NOT NULL",
        "findings WHERE evidence_source IN ('deterministic_linter','dynamic_playwright','cross_verify')",
        "execution_attempts WHERE runner = 'playwright'",
        "eval_runs WHERE json_extract(experiment_snapshot_json,'$.experiment') = 'E4'",
        "audit_batches WHERE json_extract(input_snapshot_json,'$.linter_enabled') = 1 OR json_extract(input_snapshot_json,'$.e2e_config.enabled') = 1 OR json_extract(input_snapshot_json,'$.cross_verify_config.enabled') = 1",
    ):
        if db.exec_driver_sql("SELECT 1 FROM " + condition + " LIMIT 1").first():
            raise RuntimeError("M3 data exists. Preserve backup and repair forward.")
    op.drop_index("ix_e2e_artifacts_purged")
    op.drop_index("ix_e2e_artifacts_batch")
    op.drop_table("e2e_artifacts")
    rebuild_findings(db, False)
    db.exec_driver_sql("ALTER TABLE project_inputs DROP COLUMN m3_config_json")
