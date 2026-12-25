"""Freeze first-publication memory decisions without changing historical facts."""

import hashlib
import json
import re
import sqlite3

from alembic import op

revision = "005_m4"
down_revision = "004_m3"

TABLES = set(
    "ai_dispatches ai_profiles ai_routing approval_records audit_batches batch_events batch_graphs code_chunks e2e_artifacts eval_runs execution_attempts findings human_reviews idempotency_keys privacy_consents project_inputs projects report_snapshots test_cases".split()
)
INDEXES = """CREATE INDEX ix_projects_workspace ON projects(workspace_id,created_at,id)
CREATE INDEX ix_input_model ON project_inputs(workspace_id,ai_profile_id)
CREATE INDEX ix_batch_latest ON audit_batches(project_id,started_at DESC,id)
CREATE UNIQUE INDEX ux_one_active_batch_per_project ON audit_batches(project_id) WHERE status NOT IN ('REPORT_READY','CANCELLED','FAILED')
CREATE INDEX ix_recovery ON audit_batches(status,cancel_requested)
CREATE INDEX ix_consent_scope ON privacy_consents(project_id,batch_id,payload_digest)
CREATE UNIQUE INDEX ux_review_report_rev ON human_reviews(finding_id,report_revision) WHERE report_revision IS NOT NULL
CREATE INDEX ix_review_attempt ON human_reviews(attempt_id,decision)
CREATE INDEX ix_cases_selected ON test_cases(batch_id,selected,role)
CREATE INDEX ix_pending ON execution_attempts(batch_id,exec_status,role,attempt_no)
CREATE INDEX ix_event_replay ON batch_events(batch_id,seq_id)
CREATE INDEX ix_key_purge ON idempotency_keys(batch_id)
CREATE INDEX ix_eval_history ON eval_runs(workspace_id,suite_name,created_at)
CREATE UNIQUE INDEX ux_default_model ON ai_profiles (workspace_id) WHERE is_default=1
CREATE UNIQUE INDEX ux_eval_batch ON eval_runs(batch_id) WHERE batch_id IS NOT NULL
CREATE INDEX ix_routing_profile ON ai_routing (workspace_id, ai_profile_id)
CREATE INDEX ix_batch_history ON audit_batches (project_id, status, started_at, id)
CREATE INDEX ix_chunks_batch ON code_chunks (batch_id, file_path, start_line)
CREATE INDEX ix_chunks_symbol ON code_chunks (batch_id, symbol_name)
CREATE INDEX ix_batch_graphs_purged ON batch_graphs (purged, updated_at)
CREATE INDEX ix_evidence ON findings (batch_id, checkpoint_id, verdict)
CREATE INDEX ix_e2e_artifacts_batch ON e2e_artifacts (batch_id, created_at, id)
CREATE INDEX ix_e2e_artifacts_purged ON e2e_artifacts (purged, created_at)""".splitlines()
NEW_INDEXES = [
    "CREATE UNIQUE INDEX ux_memory_signature ON memory_rules(workspace_id,project_id,fingerprint)",
    "CREATE INDEX ix_memory_list ON memory_rules(workspace_id,project_id,created_at DESC,id ASC)",
]
OLD = "CHECK(promote_to_memory=0)"
NEW = """CHECK(promote_to_memory=0 OR (decision IN ('approve_exception','mark_false_positive')
 AND report_revision IS NOT NULL AND attempt_id IS NULL AND reviewer='local_admin'))"""


# Frozen sqlite_master DDL for 004 and 005, excluding comments, quoting and whitespace.
SCHEMA = (
    "e31e07f27096abe9fe16510138b525d793cdb0001559e9429d2408db3706a580",
    "2be7b0df07f95d933e54157109a9292d8068738edcf0c7cfa154f63135142287",
)


def schema_digest(sql):
    rows = sql(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name NOT IN ('alembic_version','sqlite_sequence') ORDER BY name"
    )
    # SQLAlchemy may emit equivalent constraints in different orders.
    h = hashlib.sha256()
    for (ddl,) in rows:
        name, body = re.sub(r"--[^\n]*", "", ddl).partition("(")[::2]
        fields = []
        start = depth = 0
        for i, c in enumerate(body):
            if c == "," and not depth:
                fields.append(body[start:i])
                start = i + 1
            depth += (c == "(") - (c == ")")
        fields.append(body[start : body.rindex(")")])
        normalized = sorted(re.sub(r'\s+|"', "", field) for field in [name, *fields])
        h.update(repr(normalized).encode())
    return h.hexdigest()


def verify(sql, upgraded):
    tables = {
        r[0]
        for r in sql(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT IN ('alembic_version','sqlite_sequence')"
        )
    }
    indexes = [
        r[0]
        for r in sql(
            "SELECT sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL"
        )
    ]

    def normalized(items):
        return sorted(re.sub(r'\s+|"', "", item) for item in items)

    if (
        sqlite3.sqlite_version_info < (3, 35)
        or tables != TABLES.union({"memory_rules"} if upgraded else set())
        or normalized(indexes)
        != normalized(INDEXES + (NEW_INDEXES if upgraded else []))
        or sql("SELECT 1 FROM sqlite_master WHERE type='trigger'").first()
        or schema_digest(sql) != SCHEMA[int(upgraded)]
        or sql("PRAGMA foreign_key_check").first()
        or sql("PRAGMA integrity_check").scalar() != "ok"
    ):
        raise RuntimeError("Unexpected schema or integrity failure")


def snapshot(sql):
    result = {}
    for table in sorted(TABLES):
        info = list(sql(f"PRAGMA table_info({table})"))
        fields = ",".join(
            r[1]
            for r in info
            if r[1]
            not in {"memory_rule_id", "applied_memory_decision", "blackbox_policy_json"}
        )
        order = ",".join(r[1] for r in sorted(info, key=lambda x: x[5]) if r[5])
        h = hashlib.sha256()
        count = 0
        for row in sql(f"SELECT {fields} FROM {table} ORDER BY {order or 'rowid'}"):
            count += 1
            h.update(repr(tuple(row)).encode())
        result[table] = (count, h.digest())
    return result


def rebuild(sql, forward):
    ddl = sql("SELECT sql FROM sqlite_master WHERE name='human_reviews'").scalar_one()
    old, new = (OLD, NEW) if forward else (NEW, OLD)
    if ddl.count(old) != 1:
        raise RuntimeError("Unexpected review constraint")
    sql(ddl.replace(old, new).replace("human_reviews", "reviews_tmp", 1))
    sql("INSERT INTO reviews_tmp SELECT * FROM human_reviews ORDER BY rowid")
    sql("DROP TABLE human_reviews")
    sql("ALTER TABLE reviews_tmp RENAME TO human_reviews")
    for statement in INDEXES:
        if " ON human_reviews" in statement:
            sql(statement)


def upgrade():
    sql = op.get_bind().exec_driver_sql
    verify(sql, False)
    before = snapshot(sql)
    rebuild(sql, True)
    sql("ALTER TABLE findings ADD COLUMN memory_rule_id TEXT")
    sql("""ALTER TABLE findings ADD COLUMN applied_memory_decision TEXT CHECK(
        (memory_rule_id IS NULL AND applied_memory_decision IS NULL) OR
        (memory_rule_id IS NOT NULL AND length(trim(memory_rule_id))>0 AND applied_memory_decision IS NOT NULL
        AND applied_memory_decision IN ('approve_exception','mark_false_positive')))""")
    sql("""ALTER TABLE project_inputs ADD COLUMN blackbox_policy_json TEXT CHECK(
        blackbox_policy_json IS NULL OR (json_valid(blackbox_policy_json) AND json_type(blackbox_policy_json)='object'))""")
    sql("""CREATE TABLE memory_rules (
        id TEXT NOT NULL PRIMARY KEY,
        workspace_id TEXT NOT NULL,
        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        source_review_id TEXT NOT NULL REFERENCES human_reviews(id) ON DELETE RESTRICT,
        signature_json TEXT NOT NULL CHECK(json_valid(signature_json) AND json_type(signature_json)='object'),
        fingerprint TEXT NOT NULL CHECK(length(fingerprint)=64 AND fingerprint NOT GLOB '*[^0-9a-f]*'),
        decision TEXT NOT NULL CHECK(decision IN ('approve_exception','mark_false_positive')),
        enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),
        version INTEGER NOT NULL DEFAULT 1 CHECK(version>=1),
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""")
    for statement in NEW_INDEXES:
        sql(statement)
    verify(sql, True)
    if (
        snapshot(sql) != before
        or sql("""SELECT 1 FROM memory_rules UNION ALL
        SELECT 1 FROM findings WHERE memory_rule_id IS NOT NULL OR applied_memory_decision IS NOT NULL UNION ALL
        SELECT 1 FROM project_inputs WHERE blackbox_policy_json IS NOT NULL""").first()
    ):
        raise RuntimeError("Migration data mismatch")


def guard(sql):
    message = "M4 data exists. Preserve backup and repair forward."
    for source in (
        "memory_rules",
        "human_reviews WHERE promote_to_memory<>0",
        "findings WHERE memory_rule_id IS NOT NULL OR applied_memory_decision IS NOT NULL",
        "project_inputs WHERE blackbox_policy_json IS NOT NULL",
        "idempotency_keys WHERE op_id='37'",
    ):
        if sql("SELECT 1 FROM " + source + " LIMIT 1").first():
            raise RuntimeError(message)
    keys = set(
        "login_exchange login_exchange_roles blackbox_policy refresh_used_roles transport_summary memory_hits observation_boundary memory_rule_id applied_memory_decision memory_eligible promote_to_memory".split()
    )

    def inspect(value):
        if isinstance(value, dict):
            if keys.intersection(value) or value.get("purge_state") not in (
                None,
                "done",
            ):
                raise RuntimeError(message)
            for child in value.values():
                inspect(child)
        if isinstance(value, list):
            for child in value:
                inspect(child)

    for table in TABLES:
        for _, field, *_ in sql(f"PRAGMA table_info({table})"):
            if not field.endswith("_json"):
                continue
            for (raw,) in sql(f"SELECT {field} FROM {table} WHERE {field} IS NOT NULL"):
                try:
                    data = json.loads(raw)
                    if field in (
                        "input_snapshot_json",
                        "runtime_json",
                        "assertion_details_json",
                        "report_json",
                        "response_body_json",
                    ) and not isinstance(data, dict):
                        raise ValueError
                    if field == "auth_profiles_meta_json" and not isinstance(
                        data, list
                    ):
                        raise ValueError
                except ValueError:
                    raise RuntimeError(message) from None
                if field == "report_json" and (
                    not isinstance(data, dict) or "mode" in data
                ):
                    raise RuntimeError(message)
                inspect(data)


def downgrade():
    sql = op.get_bind().exec_driver_sql
    verify(sql, True)
    guard(sql)
    before = snapshot(sql)
    sql("DROP TABLE memory_rules")
    sql("ALTER TABLE findings DROP COLUMN applied_memory_decision")
    sql("ALTER TABLE findings DROP COLUMN memory_rule_id")
    sql("ALTER TABLE project_inputs DROP COLUMN blackbox_policy_json")
    rebuild(sql, False)
    verify(sql, False)
    if snapshot(sql) != before:
        raise RuntimeError("Rollback data mismatch")
