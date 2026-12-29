"""Store overtime break decisions."""
from alembic import op

revision = "a1b3d5f7c9e0"
down_revision = "e2a4c6e8f0b3"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE attendance.overtime_applications ADD COLUMN IF NOT EXISTS break_policy jsonb")
    op.execute("ALTER TABLE attendance.overtime_approval_returns ADD COLUMN IF NOT EXISTS previous_break_policy jsonb")


def downgrade():
    op.execute("ALTER TABLE attendance.overtime_approval_returns DROP COLUMN IF EXISTS previous_break_policy")
    op.execute("ALTER TABLE attendance.overtime_applications DROP COLUMN IF EXISTS break_policy")
