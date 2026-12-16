"""Entitle operational groups to file the Early Time Out Incentive."""
from alembic import op

revision = "d0f2a4b6c8e1"
down_revision = "c9e1f3a5b7d9"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE core.companies
            ADD COLUMN IF NOT EXISTS early_out_incentive_enabled boolean NOT NULL DEFAULT false;
        ALTER TABLE core.operational_groups
            ADD COLUMN IF NOT EXISTS early_out_incentive_enabled boolean NOT NULL DEFAULT false;
    """)


def downgrade():
    op.execute("""
        ALTER TABLE core.operational_groups DROP COLUMN IF EXISTS early_out_incentive_enabled;
        ALTER TABLE core.companies DROP COLUMN IF EXISTS early_out_incentive_enabled;
    """)
