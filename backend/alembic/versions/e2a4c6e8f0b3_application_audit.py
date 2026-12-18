"""Persist immutable application and approval history."""

from pathlib import Path

from alembic import op

revision = "e2a4c6e8f0b3"
down_revision = "d0f2a4b6c8e1"
branch_labels = None
depends_on = None


def upgrade():
    sql = Path(__file__).resolve().parents[2] / "sql" / "20261218_application_audit.sql"
    for statement in sql.read_text(encoding="utf-8").split("-- migration:statement"):
        statement = statement.strip()
        if statement and statement not in {"BEGIN;", "COMMIT;"}:
            op.execute(statement)


def downgrade():
    raise RuntimeError("Application audit history must not be dropped by a downgrade.")
