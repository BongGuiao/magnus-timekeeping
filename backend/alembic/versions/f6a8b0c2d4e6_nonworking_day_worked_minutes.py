"""Track special/holiday minutes worked on non-working days so they never offset required work."""
from alembic import op

revision = "f6a8b0c2d4e6"
down_revision = "e5f7a9b1c3d5"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE payroll.employee_cutoff_results
            ADD COLUMN IF NOT EXISTS nonworking_day_worked_minutes core.positive_minutes NOT NULL DEFAULT 0
    """)


def downgrade():
    op.execute("ALTER TABLE payroll.employee_cutoff_results DROP COLUMN IF EXISTS nonworking_day_worked_minutes")
