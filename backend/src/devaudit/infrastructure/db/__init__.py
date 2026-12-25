import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from alembic.config import Config
from sqlalchemy import URL

from alembic import command
from devaudit.domain.safety import Problem, canonical, conflict


@contextmanager
def single_writer(path):
    """Hold an OS lock across service lifetime, including checkpoint commits."""
    path = path.resolve()
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with path.with_name(path.name + ".lock").open("a+b") as handle:
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Problem("DATABASE_BUSY", 409, "请先停止同库服务") from None
        yield


def foreign_keys(connection, record=None):
    connection.execute("PRAGMA foreign_keys=ON")


def migrate(path):
    config = Config(str(Path(__file__).resolve().parents[4] / "alembic.ini"))
    config.attributes["url"] = URL.create("sqlite", database=str(path))
    command.upgrade(config, "head")


BOOL = {
    "enabled",
    "strict_offline",
    "strong_build_check",
    "declared_strict_local",
    "is_default",
    "confirm_remote",
    "confirm_prod",
    "strict_offline_snapshot",
    "cancel_requested",
    "confirm_mutating",
    "is_blocking",
    "path_valid",
    "symbol_aligned",
    "evidence_verified",
    "promote_to_memory",
    "is_mutating",
    "selected",
    "overrides_requirement_expectation",
    "purged",
    "redacted",
}


def decode(row):
    return {
        key: (
            json.loads(value)
            if key.endswith("_json")
            else bool(value)
            if key in BOOL
            else value
        )
        if value is not None
        else None
        for key, value in dict(row).items()
    }


class Transaction:
    """Identifiers come only from the application. Values are always bound."""

    def __init__(self, connection, sanitizer):
        self.conn = connection
        self.sanitizer = sanitizer

    def encode(self, row):
        values = []
        for k, original in row.items():
            v = self.sanitizer.clean(original)
            values.append(canonical(v) if k.endswith("_json") and v is not None else v)
        return values

    def insert(self, table, **row):
        fields = ",".join(row)
        slots = ",".join("?" for _ in row)
        self.conn.execute(
            f"INSERT INTO {table} ({fields}) VALUES ({slots})", self.encode(row)
        )

    def where(self, criteria):
        return " AND ".join(f"{k} IS ?" for k in criteria) or "1"

    def rows(self, table, **criteria):
        cursor = self.conn.execute(
            f"SELECT * FROM {table} WHERE {self.where(criteria)} ORDER BY rowid",
            list(criteria.values()),
        )
        return [decode(row) for row in cursor]

    def get(self, table, **criteria):
        rows = self.rows(table, **criteria)
        if not rows:
            raise Problem("NOT_FOUND", 404, "资源不可见")
        return rows[0]

    def purge_candidates(self, workspace, bid, cutoff):
        rows = self.conn.execute(
            """
            SELECT b.id, CASE
              WHEN b.status NOT IN ('REPORT_READY','FAILED','CANCELLED')
                   OR julianday(b.finished_at) IS NULL THEN 'active_or_unfinished'
              WHEN EXISTS (
                SELECT 1 FROM execution_attempts ea
                 WHERE ea.batch_id=b.id AND ea.is_mutating=1
                   AND ea.exec_status='UNKNOWN_OUTCOME'
                   AND NOT EXISTS (
                     SELECT 1 FROM human_reviews hr
                      WHERE hr.attempt_id=ea.id
                        AND hr.decision='resolve_unknown_outcome'
                   )
              ) THEN 'unresolved_write'
              WHEN json_extract(b.runtime_json,'$.purge_state')='done' THEN 'done'
              ELSE 'eligible' END AS reason
            FROM audit_batches b JOIN projects p ON p.id=b.project_id
            WHERE p.workspace_id=? AND
                (b.id=? OR julianday(b.finished_at)<julianday(?))
            ORDER BY b.finished_at, b.id
            """,
            (workspace, bid, cutoff),
        )
        return [dict(row) for row in rows]

    def update(self, table, criteria, **row):
        assignments = ",".join(f"{k}=?" for k in row)
        count = self.conn.execute(
            f"UPDATE {table} SET {assignments} WHERE {self.where(criteria)}",
            self.encode(row) + list(criteria.values()),
        ).rowcount
        conflict(count == 1)

    def delete(self, table, **criteria):
        return self.conn.execute(
            f"DELETE FROM {table} WHERE {self.where(criteria)}", list(criteria.values())
        ).rowcount


class Store:
    def __init__(self, path, sanitizer):
        self.path = path
        self.sanitizer = sanitizer

    @contextmanager
    def transaction(self, write=False):
        conn = sqlite3.connect(self.path, timeout=10)
        try:
            conn.row_factory = sqlite3.Row
            foreign_keys(conn)
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield Transaction(conn, self.sanitizer)
            conn.commit()
        except sqlite3.IntegrityError:
            conflict(False)
        finally:
            conn.close()
