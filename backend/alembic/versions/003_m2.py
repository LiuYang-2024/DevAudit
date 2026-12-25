"""Add M2 code_chunks, batch_graphs, project_inputs.retrieval_config_json, and findings RAG cap CHECK."""

import hashlib
import re
from pathlib import Path

import sqlalchemy as sa

from alembic import op

revision = "003_m2"
down_revision = "002_m1b"
DDL = Path(__file__).parents[1].joinpath("schema.sql").read_text("utf8")
BASE_TABLES = re.findall(r"CREATE TABLE (\w+)", DDL)
M1B_TABLES = [*BASE_TABLES, "ai_routing"]
M1B_INDEXES = set(re.findall(r"CREATE (?:UNIQUE )?INDEX (\w+)", DDL)) | {
    "ux_eval_batch",
    "ix_routing_profile",
    "ix_batch_history",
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
CAP_OLD = "evidence_source<>'llm_proposal' OR verdict IN ('needs_human_review','insufficient_evidence')"
CAP_NEW = (
    "evidence_source NOT IN ('llm_proposal','code_rag','graph_rag') "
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
    for name in M1B_TABLES:
        h = hashlib.sha256()
        for row in db.exec_driver_sql(f"SELECT * FROM {name} ORDER BY rowid"):
            values = tuple(row)
            if name == "project_inputs":
                values = values[:23]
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
        tables != set(M1B_TABLES)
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
    if M1B_INDEXES != actual or db.exec_driver_sql("PRAGMA foreign_key_check").first():
        raise RuntimeError("Unexpected indexes or foreign keys")
    before = snapshot(db)

    db.exec_driver_sql(
        "ALTER TABLE project_inputs ADD COLUMN retrieval_config_json TEXT "
        "CHECK(retrieval_config_json IS NULL OR json_valid(retrieval_config_json))"
    )
    rebuild_findings(db, True)
    db.exec_driver_sql(
        """CREATE TABLE code_chunks (
          id TEXT NOT NULL PRIMARY KEY,
          batch_id TEXT NOT NULL,
          file_path TEXT NOT NULL,
          symbol_name TEXT NOT NULL,
          chunk_kind TEXT NOT NULL CHECK(chunk_kind IN ('route_handler','dependency','middleware','service_fn','helper_fn','schema_class')),
          start_line INTEGER NOT NULL CHECK(start_line>=1),
          end_line INTEGER NOT NULL CHECK(end_line>=start_line),
          chunk_digest TEXT NOT NULL CHECK(length(chunk_digest)=64 AND chunk_digest NOT GLOB '*[^0-9a-f]*'),
          summary_text TEXT NOT NULL,
          tokens_json TEXT NOT NULL CHECK(json_valid(tokens_json)),
          calls_json TEXT NOT NULL CHECK(json_valid(calls_json)),
          embedding_json TEXT CHECK(embedding_json IS NULL OR json_valid(embedding_json)),
          created_at TEXT NOT NULL,
          FOREIGN KEY(batch_id) REFERENCES audit_batches(id) ON DELETE CASCADE,
          UNIQUE(batch_id, file_path, symbol_name, start_line)
        )"""
    )
    db.exec_driver_sql(
        """CREATE TABLE batch_graphs (
          batch_id TEXT NOT NULL PRIMARY KEY,
          graph_schema_version TEXT NOT NULL,
          graph_json TEXT NOT NULL CHECK(json_valid(graph_json)),
          broken_links_json TEXT NOT NULL CHECK(json_valid(broken_links_json)),
          stats_json TEXT NOT NULL CHECK(json_valid(stats_json)),
          purged INTEGER NOT NULL CHECK(purged IN (0,1)),
          updated_at TEXT NOT NULL,
          FOREIGN KEY(batch_id) REFERENCES audit_batches(id) ON DELETE CASCADE
        )"""
    )
    op.create_index(
        "ix_chunks_batch", "code_chunks", ["batch_id", "file_path", "start_line"]
    )
    op.create_index("ix_chunks_symbol", "code_chunks", ["batch_id", "symbol_name"])
    op.create_index(
        "ix_batch_graphs_purged", "batch_graphs", ["purged", "updated_at"]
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
        len(after_tables) != 18
        or len(after_indexes) != 21
        or "ix_evidence" not in after_indexes
        or snapshot(db) != before
    ):
        raise RuntimeError("Migration data or schema mismatch")


def downgrade():
    db = op.get_bind()
    for condition in (
        "code_chunks",
        "batch_graphs",
        "project_inputs WHERE retrieval_config_json IS NOT NULL",
        "findings WHERE evidence_source IN ('code_rag','graph_rag')",
        "eval_runs WHERE json_extract(experiment_snapshot_json,'$.experiment') IN ('E2','E3')",
        "audit_batches WHERE json_extract(input_snapshot_json,'$.retrieval_config.code_rag_enabled') = 1 OR json_extract(input_snapshot_json,'$.retrieval_config.graph_rag_enabled') = 1",
    ):
        if db.exec_driver_sql("SELECT 1 FROM " + condition + " LIMIT 1").first():
            raise RuntimeError("M2 data exists. Preserve backup and repair forward.")
    op.drop_index("ix_batch_graphs_purged")
    op.drop_index("ix_chunks_symbol")
    op.drop_index("ix_chunks_batch")
    op.drop_table("batch_graphs")
    op.drop_table("code_chunks")
    rebuild_findings(db, False)
    db.exec_driver_sql("ALTER TABLE project_inputs DROP COLUMN retrieval_config_json")
