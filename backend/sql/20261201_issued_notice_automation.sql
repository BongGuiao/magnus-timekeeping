-- Manual SQL alternative for existing databases without Alembic tracking.
-- Back up first and run the entire script in a maintenance window.
-- Creates missing absence-alert storage and upgrades an existing notice workflow.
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
    IF to_regclass('attendance.issued_notices') IS NULL THEN
        RAISE EXCEPTION
            'attendance.issued_notices is missing; create the base notice workflow before running this script.';
    END IF;
    IF to_regclass('attendance.notice_templates') IS NULL
        OR to_regclass('attendance.tardiness_cases') IS NULL THEN
        RAISE EXCEPTION
            'The base notice workflow is incomplete; attendance.notice_templates and attendance.tardiness_cases are required.';
    END IF;
    IF to_regclass('attendance.attendance_records') IS NULL
        OR to_regclass('hr.employees') IS NULL
        OR to_regclass('identity.users') IS NULL
        OR to_regclass('core.companies') IS NULL THEN
        RAISE EXCEPTION
            'Required attendance, employee, user, or company table is missing; review the target database first.';
    END IF;
END $$;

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
