"""Add early-out incentive applications that excuse late and undertime after approval."""
from alembic import op

revision = "e5f7a9b1c3d5"
down_revision = "d4e6f8a0b2c4"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE attendance.early_out_incentive_applications (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            application_no varchar(50) NOT NULL UNIQUE,
            employee_id uuid NOT NULL REFERENCES hr.employees(id),
            attendance_record_id uuid NOT NULL
                REFERENCES attendance.attendance_records(id) ON DELETE CASCADE,
            work_date date NOT NULL,
            late_minutes integer NOT NULL,
            undertime_minutes integer NOT NULL,
            approved_minutes integer,
            job_order_reference varchar(100) NOT NULL,
            accomplishment_remarks text NOT NULL,
            status varchar(20) NOT NULL DEFAULT 'PENDING',
            rejection_reason text,
            approved_by_id uuid,
            approved_at timestamptz,
            created_by uuid,
            updated_by uuid,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            row_version integer NOT NULL DEFAULT 1,
            is_active boolean NOT NULL DEFAULT true,
            CONSTRAINT ck_early_out_incentive_status
                CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED', 'CANCELLED')),
            CONSTRAINT ck_early_out_incentive_minutes
                CHECK (late_minutes >= 0 AND undertime_minutes >= 0 AND late_minutes + undertime_minutes > 0),
            CONSTRAINT ck_early_out_incentive_approved_minutes
                CHECK (approved_minutes IS NULL OR approved_minutes = late_minutes + undertime_minutes),
            CONSTRAINT ck_early_out_incentive_details
                CHECK (length(btrim(job_order_reference)) > 0 AND length(btrim(accomplishment_remarks)) > 0)
        )
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_early_out_incentive_open_attendance
        ON attendance.early_out_incentive_applications (attendance_record_id)
        WHERE is_active AND status IN ('PENDING', 'APPROVED')
    """)
    op.execute("""
        CREATE INDEX ix_early_out_incentive_employee_date
        ON attendance.early_out_incentive_applications (employee_id, work_date)
    """)
    op.execute("""
        ALTER TABLE payroll.employee_cutoff_results
        ADD COLUMN incentive_waived_minutes core.positive_minutes NOT NULL DEFAULT 0
    """)
    op.execute("""
        INSERT INTO identity.permissions (permission_code, module_code, action_code, permission_name, description)
        VALUES
            ('incentive.submit_own', 'incentive', 'submit_own', 'File early-out incentive',
             'File an early-out incentive to excuse late and undertime for a completed job order.'),
            ('incentive.approve_team', 'incentive', 'approve_team', 'Approve early-out incentives',
             'Review early-out incentive applications routed to you.')
        ON CONFLICT (permission_code) DO NOTHING
    """)
    op.execute("""
        INSERT INTO identity.role_permissions (role_id, permission_id, allowed)
        SELECT role_row.id, permission_row.id, true
        FROM identity.roles AS role_row
        JOIN identity.permissions AS permission_row ON permission_row.permission_code = 'incentive.submit_own'
        WHERE upper(role_row.role_code) IN ('EMPLOYEE', 'SYSTEM_ADMIN')
        ON CONFLICT (role_id, permission_id) DO UPDATE SET allowed = EXCLUDED.allowed
    """)


def downgrade():
    op.execute("""
        DELETE FROM identity.permissions
        WHERE permission_code IN ('incentive.submit_own', 'incentive.approve_team')
    """)
    op.execute("DELETE FROM core.approval_routes WHERE resource_type = 'early_out_incentive'")
    op.execute("ALTER TABLE payroll.employee_cutoff_results DROP COLUMN IF EXISTS incentive_waived_minutes")
    op.execute("DROP TABLE IF EXISTS attendance.early_out_incentive_applications")
