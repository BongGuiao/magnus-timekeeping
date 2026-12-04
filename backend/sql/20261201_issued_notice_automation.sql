-- Manual SQL alternative for existing databases without Alembic tracking.
-- Back up first and run the entire script in a maintenance window.
-- Creates missing base notice/absence-alert tables and upgrades legacy notices.
-- Existing notice content, receipt timestamps, attendance and payroll are preserved.
-- Building the attendance index can temporarily block attendance writes.
-- Run with:
--   psql -v ON_ERROR_STOP=1 -h <host> -U <user> -d <database> -f backend/sql/20261201_issued_notice_automation.sql
--
-- This script does not update public.alembic_version. If this database is later
-- returned to Alembic-managed operation, reconcile that migration state first.
BEGIN;
SET LOCAL lock_timeout = '10s';

DO $$
DECLARE
    tracked boolean;
BEGIN
    IF to_regclass('public.alembic_version') IS NOT NULL THEN
        EXECUTE 'SELECT EXISTS (SELECT 1 FROM public.alembic_version)' INTO tracked;
        IF tracked THEN
            RAISE EXCEPTION 'Use Alembic for this tracked database, not the manual script.';
        END IF;
    END IF;
    IF to_regclass('attendance.attendance_records') IS NULL
        OR to_regclass('hr.employees') IS NULL
        OR to_regclass('identity.users') IS NULL
        OR to_regclass('core.companies') IS NULL THEN
        RAISE EXCEPTION
            'Required attendance, employee, user, or company table is missing; review the target database first.';
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS attendance.notice_templates (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name varchar(200) NOT NULL,
    module varchar(40) NOT NULL,
    sanitized_html text NOT NULL,
    is_active boolean NOT NULL DEFAULT false,
    created_by uuid NOT NULL REFERENCES identity.users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ck_notice_templates_module CHECK (module IN ('TARDINESS', 'RETURN_TO_WORK'))
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_notice_templates_active_module
    ON attendance.notice_templates (module) WHERE is_active;

CREATE TABLE IF NOT EXISTS attendance.tardiness_cases (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    employee_id uuid NOT NULL REFERENCES hr.employees(id),
    period_start date NOT NULL,
    period_end date NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_tardiness_case_employee_period UNIQUE (employee_id, period_start)
);

CREATE TABLE IF NOT EXISTS attendance.issued_notices (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id uuid NOT NULL REFERENCES attendance.tardiness_cases(id),
    employee_id uuid NOT NULL REFERENCES hr.employees(id),
    template_id uuid NOT NULL REFERENCES attendance.notice_templates(id),
    template_name varchar(200) NOT NULL,
    field_values jsonb NOT NULL,
    rendered_html text NOT NULL,
    issued_by uuid NOT NULL REFERENCES identity.users(id),
    issued_at timestamptz NOT NULL DEFAULT now(),
    read_at timestamptz,
    received_at timestamptz,
    due_at timestamptz,
    receipt_method varchar(200),
    receipt_recorded_by uuid REFERENCES identity.users(id),
    receipt_recorded_at timestamptz,
    response_text text,
    response_submitted_at timestamptz,
    CONSTRAINT uq_issued_notice_case UNIQUE (case_id),
    CONSTRAINT ck_notice_receipt_fields CHECK (
        (received_at IS NULL AND due_at IS NULL AND receipt_method IS NULL)
        OR
        (received_at IS NOT NULL AND due_at IS NOT NULL AND receipt_method IS NOT NULL)
    )
);

CREATE TABLE IF NOT EXISTS attendance.absence_streak_alerts (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    employee_id uuid NOT NULL REFERENCES hr.employees(id),
    company_id uuid NOT NULL REFERENCES core.companies(id),
    first_absence_date date NOT NULL,
    second_absence_date date NOT NULL,
    third_absence_date date NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    resolved_at timestamptz,
    CONSTRAINT uq_absence_streak_employee_start UNIQUE (employee_id, first_absence_date)
);

CREATE TABLE IF NOT EXISTS attendance.absence_streak_dismissals (
    alert_id uuid NOT NULL REFERENCES attendance.absence_streak_alerts(id),
    user_id uuid NOT NULL REFERENCES identity.users(id),
    dismissed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (alert_id, user_id)
);

CREATE INDEX IF NOT EXISTS ix_attendance_valid_absence_user_date
    ON attendance.attendance_records (user_id, work_date)
    WHERE is_absent AND record_status = 'VALID';

ALTER TABLE attendance.issued_notices
    ADD COLUMN IF NOT EXISTS absence_alert_id uuid;

ALTER TABLE attendance.issued_notices
    ADD COLUMN IF NOT EXISTS module varchar(40);

UPDATE attendance.issued_notices
SET module = CASE
    WHEN absence_alert_id IS NULL THEN 'TARDINESS'
    ELSE 'RETURN_TO_WORK'
END
WHERE module IS NULL;

ALTER TABLE attendance.issued_notices
    ALTER COLUMN case_id DROP NOT NULL,
    ALTER COLUMN issued_by DROP NOT NULL,
    ALTER COLUMN module SET NOT NULL;

DO $$
BEGIN
    ALTER TABLE attendance.issued_notices
        DROP CONSTRAINT IF EXISTS uq_issued_notice_case;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'attendance.issued_notices'::regclass
          AND conname = 'uq_issued_notice_tardiness_case'
    ) THEN
        ALTER TABLE attendance.issued_notices
            ADD CONSTRAINT uq_issued_notice_tardiness_case UNIQUE (case_id);
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'attendance.issued_notices'::regclass
          AND conname = 'uq_issued_notice_absence_alert'
    ) THEN
        ALTER TABLE attendance.issued_notices
            ADD CONSTRAINT uq_issued_notice_absence_alert UNIQUE (absence_alert_id);
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'attendance.issued_notices'::regclass
          AND conname = 'issued_notices_absence_alert_id_fkey'
    ) THEN
        ALTER TABLE attendance.issued_notices
            ADD CONSTRAINT issued_notices_absence_alert_id_fkey
            FOREIGN KEY (absence_alert_id)
            REFERENCES attendance.absence_streak_alerts(id);
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'attendance.issued_notices'::regclass
          AND conname = 'ck_issued_notice_source'
    ) THEN
        ALTER TABLE attendance.issued_notices
            ADD CONSTRAINT ck_issued_notice_source CHECK (
                (case_id IS NOT NULL AND absence_alert_id IS NULL)
                OR
                (case_id IS NULL AND absence_alert_id IS NOT NULL)
            );
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'attendance.issued_notices'::regclass
          AND conname = 'ck_issued_notice_module'
    ) THEN
        ALTER TABLE attendance.issued_notices
            ADD CONSTRAINT ck_issued_notice_module CHECK (
                module IN ('TARDINESS', 'RETURN_TO_WORK')
            );
    END IF;
END $$;

COMMIT;
