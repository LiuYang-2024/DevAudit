import pytest

from devaudit.domain.safety import Problem


def test_migration(env):
    for _ in range(2):
        with env.s.store.transaction() as tx:
            db = tx.conn
            assert db.execute("pragma foreign_keys").fetchone()[0] == 1
            assert not db.execute("pragma foreign_key_check").fetchall()
            assert db.execute("pragma integrity_check").fetchone()[0] == "ok"
            tables = dict(
                db.execute(
                    "select name,sql from sqlite_master where type='table' and name not in ('alembic_version','sqlite_sequence')"
                )
            )
            indexes = dict(
                db.execute(
                    "select name,sql from sqlite_master where type='index' and sql is not null"
                )
            )
            assert len(tables) == 20 and len(indexes) == 25
            assert "code_chunks" in tables and "batch_graphs" in tables
            assert "e2e_artifacts" in tables
            assert (
                "code_rag" in tables["findings"]
                and "graph_rag" in tables["findings"]
                and "cross_verify" in tables["findings"]
            )
            assert "not_applicable" in tables["test_cases"]
            assert "resolve_unknown_outcome" in tables["human_reviews"]
            assert "attempt_id" in {
                r[1] for r in db.execute("pragma table_info(human_reviews)")
            }
            assert "WHERE" in indexes["ux_one_active_batch_per_project"]
            assert "WHERE" in indexes["ux_review_report_rev"]
            assert "attempt_id" in indexes["ix_review_attempt"]
    bid = env.batch(env.project(env.dynamic))
    with pytest.raises(Problem), env.s.store.transaction(True) as tx:
        tx.update("audit_batches", {"id": bid}, project_id="missing")
    with pytest.raises(Problem), env.s.store.transaction(True) as tx:
        batch = env.s.batch(tx, bid)
        tx.insert(
            "audit_batches",
            **(batch | {"id": "another", "langgraph_thread_id": "another"}),
        )
    with pytest.raises(Problem), env.s.store.transaction(True) as tx:
        tx.update(
            "test_cases",
            {"id": tx.get("test_cases", batch_id=bid)["id"]},
            param_state="other",
        )
