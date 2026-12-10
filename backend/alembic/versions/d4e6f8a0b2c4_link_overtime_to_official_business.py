"""Allow overtime applications generated from approved official business."""
from alembic import op

revision = "d4e6f8a0b2c4"
down_revision = "b3c4d5e6f7a8"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE attendance.overtime_applications
        ALTER COLUMN attendance_record_id DROP NOT NULL
    """)
    op.execute("""
        ALTER TABLE attendance.overtime_applications
        ADD COLUMN official_business_request_id uuid
        REFERENCES attendance.official_business_requests(id) ON DELETE CASCADE
    """)
    op.execute("""
        ALTER TABLE attendance.overtime_applications
        ADD CONSTRAINT ck_overtime_applications_exactly_one_source CHECK (
            (attendance_record_id IS NOT NULL AND official_business_request_id IS NULL)
            OR (attendance_record_id IS NULL AND official_business_request_id IS NOT NULL)
        )
    """)
    op.execute("""
        CREATE INDEX ix_overtime_applications_ob_request_id
        ON attendance.overtime_applications (official_business_request_id)
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_overtime_applications_ob_type
        ON attendance.overtime_applications (official_business_request_id, overtime_type)
        WHERE official_business_request_id IS NOT NULL
    """)


def downgrade():
    op.execute("""
        DELETE FROM attendance.overtime_approval_returns
        WHERE application_id IN (
            SELECT id FROM attendance.overtime_applications
            WHERE attendance_record_id IS NULL
        )
    """)
    op.execute("DELETE FROM attendance.overtime_applications WHERE attendance_record_id IS NULL")
    op.execute("DROP INDEX IF EXISTS attendance.uq_overtime_applications_ob_type")
    op.execute("DROP INDEX IF EXISTS attendance.ix_overtime_applications_ob_request_id")
    op.execute("""
        ALTER TABLE attendance.overtime_applications
        DROP CONSTRAINT IF EXISTS ck_overtime_applications_exactly_one_source
    """)
    op.execute("""
        ALTER TABLE attendance.overtime_applications
        DROP COLUMN IF EXISTS official_business_request_id
    """)
    op.execute("""
        ALTER TABLE attendance.overtime_applications
        ALTER COLUMN attendance_record_id SET NOT NULL
    """)
