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
    context.configure(connection=conn, transactional_ddl=True)
    with context.begin_transaction():
        conn.exec_driver_sql("BEGIN IMMEDIATE")
        context.run_migrations()
engine.dispose()
