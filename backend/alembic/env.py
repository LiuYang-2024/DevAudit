import sqlite3
from pathlib import Path
from contextlib import closing
from uuid import uuid4
import os

from sqlalchemy import create_engine, event

from alembic import context
from devaudit.infrastructure.db import foreign_keys

config = context.config
engine = create_engine(
    config.attributes.get("url")
    or os.getenv("DEVAUDIT_DB_URL")
    or config.get_main_option("sqlalchemy.url"),
    hide_parameters=True,
)
event.listen(engine, "connect", foreign_keys)
with engine.connect() as conn:
    assert conn.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
    assert conn.exec_driver_sql("SELECT json_valid('{}')").scalar_one() == 1
    conn.commit()
    # Only the legacy batch rebuilds need foreign keys disabled.
    current = conn.exec_driver_sql(
        "SELECT 1 FROM sqlite_master WHERE name='alembic_version'"
    ).first()
    if current:
        current = conn.exec_driver_sql(
            "SELECT version_num FROM alembic_version"
        ).scalar()
    target = context.get_revision_argument()
    if (
        current == "004_m3"
        and target in ("head", "005_m4")
        and engine.url.database not in (None, ":memory:")
    ):
        path = Path(engine.url.database)
        backup = path.with_name(f"{path.name}.004_m3.{uuid4().hex}.bak")
        backup.touch(mode=0o600, exist_ok=False)
        with closing(sqlite3.connect(backup)) as dest:
            conn.connection.driver_connection.backup(dest)
            if dest.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise RuntimeError("Backup integrity failure")
    if current not in ("004_m3", "005_m4") or target not in (
        "head",
        "005_m4",
        "004_m3",
    ):
        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
    conn.commit()
    context.configure(connection=conn, transactional_ddl=True)
    with context.begin_transaction():
        conn.exec_driver_sql("BEGIN IMMEDIATE")
        context.run_migrations()
        if (
            conn.exec_driver_sql("PRAGMA foreign_key_check").first()
            or conn.exec_driver_sql("PRAGMA integrity_check").scalar() != "ok"
        ):
            raise RuntimeError("Migration integrity failure")
    conn.exec_driver_sql("PRAGMA foreign_keys=ON")
    assert conn.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
engine.dispose()
