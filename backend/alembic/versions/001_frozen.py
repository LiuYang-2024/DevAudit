"""v0.3-M1a-frozen. Keep the first revision independent of live models."""

import re
from pathlib import Path

from alembic import op

revision = "001_frozen"
down_revision = None
ddl = Path(__file__).parents[1].joinpath("schema.sql").read_text(encoding="utf8")


def upgrade():
    for sql in ddl.split(";"):
        if sql.strip():
            op.get_bind().exec_driver_sql(sql)


def downgrade():
    db = op.get_bind()
    tables = re.findall(r"CREATE TABLE (\w+)", ddl)
    if any(
        db.exec_driver_sql(f"SELECT 1 FROM {name} LIMIT 1").first() for name in tables
    ):
        raise RuntimeError("Non-empty database, restore a verified backup")
    for table in reversed(tables):
        op.drop_table(table)
