-- Mirrors Alembic revision e5f7a9b1c3d5 for databases maintained with manual SQL.
-- Adds early-out incentive applications; approved ones excuse late and undertime in payroll.
-- Back up first. Run with:
--   psql -v ON_ERROR_STOP=1 -h <host> -U <user> -d <database> -f backend/sql/20261211_early_out_incentive_applications.sql
-- This script does not update public.alembic_version.
BEGIN;
SET LOCAL lock_timeout = '10s';

DO $$
DECLARE tracked boolean;
BEGIN
    IF to_regclass('public.alembic_version') IS NOT NULL THEN
        EXECUTE 'SELECT EXISTS (SELECT 1 FROM public.alembic_version)' INTO tracked;
        IF tracked THEN
            RAISE EXCEPTION 'Use Alembic for this tracked database, not the manual script.';
        END IF;
    END IF;
    IF to_regclass('attendance.attendance_records') IS NULL
       OR to_regclass('hr.employees') IS NULL
       OR to_regclass('payroll.employee_cutoff_results') IS NULL
       OR to_regclass('identity.permissions') IS NULL THEN
        RAISE EXCEPTION 'A required attendance, employee, payroll, or permission table is missing.';
    END IF;
    IF to_regclass('attendance.early_out_incentive_applications') IS NOT NULL THEN
        RAISE EXCEPTION 'early_out_incentive_applications already exists; this script was already applied.';
    END IF;
END $$;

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
);

CREATE UNIQUE INDEX uq_early_out_incentive_open_attendance
    ON attendance.early_out_incentive_applications (attendance_record_id)
    WHERE is_active AND status IN ('PENDING', 'APPROVED');

CREATE INDEX ix_early_out_incentive_employee_date
    ON attendance.early_out_incentive_applications (employee_id, work_date);

ALTER TABLE payroll.employee_cutoff_results
    ADD COLUMN IF NOT EXISTS incentive_waived_minutes core.positive_minutes NOT NULL DEFAULT 0;

INSERT INTO identity.permissions (permission_code, module_code, action_code, permission_name, description)
VALUES
    ('incentive.submit_own', 'incentive', 'submit_own', 'File early-out incentive',
     'File an early-out incentive to excuse late and undertime for a completed job order.'),
    ('incentive.approve_team', 'incentive', 'approve_team', 'Approve early-out incentives',
     'Review early-out incentive applications routed to you.')
ON CONFLICT (permission_code) DO NOTHING;

-- Approval rights come from being an org-unit manager or HR Admin, not from a role grant.
INSERT INTO identity.role_permissions (role_id, permission_id, allowed)
SELECT role_row.id, permission_row.id, true
FROM identity.roles AS role_row
JOIN identity.permissions AS permission_row ON permission_row.permission_code = 'incentive.submit_own'
WHERE upper(role_row.role_code) IN ('EMPLOYEE', 'SYSTEM_ADMIN')
ON CONFLICT (role_id, permission_id) DO UPDATE SET allowed = EXCLUDED.allowed;

COMMIT;
