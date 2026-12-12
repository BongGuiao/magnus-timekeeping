"""Track which statutory schedule a draft was copied from."""
from alembic import op

revision = "a7c9e1f3b5d7"
down_revision = "f6a8b0c2d4e6"
branch_labels = None
depends_on = None

_TABLES = (
    ("statutory_contribution_schedules", "fk_payroll_contribution_schedule_copied_from"),
    ("withholding_tax_schedules", "fk_payroll_withholding_tax_schedule_copied_from"),
)


def upgrade():
    for table, constraint in _TABLES:
        op.execute(f"""
            ALTER TABLE payroll.{table}
                ADD COLUMN IF NOT EXISTS copied_from_schedule_id uuid NULL
        """)
        op.execute(f"""
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = '{constraint}') THEN
                    ALTER TABLE payroll.{table}
                        ADD CONSTRAINT {constraint} FOREIGN KEY (copied_from_schedule_id)
                        REFERENCES payroll.{table}(id) ON DELETE SET NULL;
                END IF;
            END $$
        """)


def downgrade():
    for table, constraint in _TABLES:
        op.execute(f"ALTER TABLE payroll.{table} DROP CONSTRAINT IF EXISTS {constraint}")
        op.execute(f"ALTER TABLE payroll.{table} DROP COLUMN IF EXISTS copied_from_schedule_id")
