"""Record irreversible HR confirmation of return-to-work compliance."""
from alembic import op

revision = "c9e1f3a5b7d9"
down_revision = "b8d0f2a4c6e8"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE attendance.issued_notices
            ADD COLUMN IF NOT EXISTS compliance_confirmed_at timestamptz,
            ADD COLUMN IF NOT EXISTS compliance_confirmed_by uuid;
        DO $$ BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint
                WHERE conrelid = 'attendance.issued_notices'::regclass
                  AND conname = 'fk_notice_compliance_confirmed_by'
            ) THEN
                ALTER TABLE attendance.issued_notices
                    ADD CONSTRAINT fk_notice_compliance_confirmed_by
                    FOREIGN KEY (compliance_confirmed_by) REFERENCES identity.users(id);
            END IF;
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint
                WHERE conrelid = 'attendance.issued_notices'::regclass
                  AND conname = 'ck_notice_compliance_fields'
            ) THEN
                ALTER TABLE attendance.issued_notices
                    ADD CONSTRAINT ck_notice_compliance_fields CHECK (
                        (compliance_confirmed_at IS NULL AND compliance_confirmed_by IS NULL)
                        OR (compliance_confirmed_at IS NOT NULL AND compliance_confirmed_by IS NOT NULL
                            AND received_at IS NOT NULL AND module = 'RETURN_TO_WORK')
                    );
            END IF;
        END $$;
    """)


def downgrade():
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM attendance.issued_notices WHERE compliance_confirmed_at IS NOT NULL) THEN
                RAISE EXCEPTION 'Cannot remove recorded return-to-work compliance confirmations.';
            END IF;
        END $$;
        ALTER TABLE attendance.issued_notices
            DROP CONSTRAINT IF EXISTS ck_notice_compliance_fields,
            DROP CONSTRAINT IF EXISTS fk_notice_compliance_confirmed_by,
            DROP COLUMN IF EXISTS compliance_confirmed_at,
            DROP COLUMN IF EXISTS compliance_confirmed_by;
    """)
