"""Inspect the freshly migrated SQLite file without changing application data."""

import sqlite3
import sys
from pathlib import Path

from devaudit.domain.safety import Sanitizer
from devaudit.infrastructure.db import Store

path = Path(sys.argv[1])
assert path.is_file()
store = Store(path, Sanitizer())
print("SQLite", sqlite3.sqlite_version)
for n in range(2):
    with store.transaction() as tx:
        db = tx.conn
        fk = db.execute("pragma foreign_keys").fetchone()[0]
        errors = db.execute("pragma foreign_key_check").fetchall()
        integrity = db.execute("pragma integrity_check").fetchone()[0]
        print(
            f"connection {n + 1}: foreign_keys={fk}, foreign_key_check={len(errors)}, integrity_check={integrity}"
        )
        assert fk == 1 and not errors and integrity == "ok"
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
        assert len(tables) == len(indexes) == 15
        assert (
            db.execute("select version_num from alembic_version").fetchone()[0]
            == "001_frozen"
        )
        assert "attempt_id" in {
            r[1] for r in db.execute("pragma table_info(human_reviews)")
        }
print("business tables", len(tables), ", ".join(sorted(tables)))
print("explicit indexes", len(indexes), ", ".join(sorted(indexes)))
for name in [
    "ux_one_active_batch_per_project",
    "ux_review_report_rev",
    "ix_review_attempt",
]:
    sql = indexes[name]
    print(sql)
    if name.startswith("ux"):
        assert "UNIQUE" in sql and "WHERE" in sql
    else:
        assert "attempt_id" in sql
for name, term in [
    ("test_cases", "not_applicable"),
    ("human_reviews", "attempt_id"),
    ("human_reviews", "resolve_unknown_outcome"),
]:
    clauses = [line.strip() for line in tables[name].splitlines() if term in line]
    assert clauses
    print(name, *clauses)
print("schema checks passed")
