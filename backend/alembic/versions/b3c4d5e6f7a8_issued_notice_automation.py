"""Link automatically issued notices to tardiness cases and absence alerts."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "b3c4d5e6f7a8"
down_revision = "a2c4e6f8b0d1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    uuid = postgresql.UUID(as_uuid=True)
    op.drop_constraint("uq_issued_notice_case", "issued_notices", schema="attendance")
    op.alter_column("issued_notices", "case_id", schema="attendance", nullable=True)
    op.alter_column("issued_notices", "issued_by", schema="attendance", nullable=True)
    op.add_column(
        "issued_notices",
        sa.Column("absence_alert_id", uuid, sa.ForeignKey("attendance.absence_streak_alerts.id")),
        schema="attendance",
    )
    op.add_column(
        "issued_notices",
        sa.Column("module", sa.String(40), nullable=True),
        schema="attendance",
    )
    op.execute("UPDATE attendance.issued_notices SET module = 'TARDINESS'")
    op.alter_column("issued_notices", "module", schema="attendance", nullable=False)
    op.create_unique_constraint(
        "uq_issued_notice_tardiness_case",
        "issued_notices",
        ["case_id"],
        schema="attendance",
    )
    op.create_unique_constraint(
        "uq_issued_notice_absence_alert",
        "issued_notices",
        ["absence_alert_id"],
        schema="attendance",
    )
    op.create_check_constraint(
        "ck_issued_notice_source",
        "issued_notices",
        "(case_id IS NOT NULL AND absence_alert_id IS NULL) OR "
        "(case_id IS NULL AND absence_alert_id IS NOT NULL)",
        schema="attendance",
    )
    op.create_check_constraint(
        "ck_issued_notice_module",
        "issued_notices",
        "module IN ('TARDINESS', 'RETURN_TO_WORK')",
        schema="attendance",
    )


def downgrade() -> None:
    op.execute(
        "DO $$ BEGIN IF EXISTS ("
        "SELECT 1 FROM attendance.issued_notices "
        "WHERE absence_alert_id IS NOT NULL OR issued_by IS NULL"
        ") THEN RAISE EXCEPTION "
        "'Cannot remove automatically issued notices while records exist'; END IF; END $$"
    )
    op.drop_constraint("ck_issued_notice_module", "issued_notices", schema="attendance")
    op.drop_constraint("ck_issued_notice_source", "issued_notices", schema="attendance")
    op.drop_constraint("uq_issued_notice_absence_alert", "issued_notices", schema="attendance")
    op.drop_constraint("uq_issued_notice_tardiness_case", "issued_notices", schema="attendance")
    op.drop_column("issued_notices", "module", schema="attendance")
    op.drop_column("issued_notices", "absence_alert_id", schema="attendance")
    op.alter_column("issued_notices", "issued_by", schema="attendance", nullable=False)
    op.alter_column("issued_notices", "case_id", schema="attendance", nullable=False)
    op.create_unique_constraint(
        "uq_issued_notice_case",
        "issued_notices",
        ["case_id"],
        schema="attendance",
    )
