"""Store existing-device decisions made during registration review."""
from alembic import op

revision = "b2d4f6a8c0e1"
down_revision = "a1b3d5f7c9e0"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE identity.device_review_decisions (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            pending_device_id uuid NOT NULL REFERENCES identity.devices(id),
            reviewed_device_id uuid NOT NULL REFERENCES identity.devices(id),
            employee_id uuid NOT NULL REFERENCES hr.employees(id),
            actor_id uuid NOT NULL REFERENCES identity.users(id),
            decision varchar(10) NOT NULL,
            reason text,
            decided_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT ck_device_review_decision CHECK (decision IN ('RETAIN', 'REVOKE')),
            CONSTRAINT ck_device_review_reason CHECK (
                (decision = 'RETAIN' AND reason IS NULL) OR
                (decision = 'REVOKE' AND reason IS NOT NULL AND length(trim(reason)) > 0)
            )
        )
    """)
    op.execute("""
        CREATE INDEX ix_device_review_decisions_pending
        ON identity.device_review_decisions (pending_device_id, decided_at)
    """)


def downgrade():
    op.execute("DROP TABLE identity.device_review_decisions")
