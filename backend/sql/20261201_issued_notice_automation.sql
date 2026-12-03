-- Manual SQL alternative for mixed/manual databases.
-- Run with:
--   psql -v ON_ERROR_STOP=1 -h <host> -U <user> -d <database> -f backend/sql/20261201_issued_notice_automation.sql
--
-- This script does not update public.alembic_version. If this database is later
-- returned to Alembic-managed operation, reconcile that migration state first.
BEGIN;
SET LOCAL lock_timeout = '10s';

DO $$
BEGIN
    IF to_regclass('attendance.issued_notices') IS NULL THEN
        RAISE EXCEPTION
            'attendance.issued_notices is missing; create the base notice workflow before running this script.';
    END IF;
    IF to_regclass('attendance.notice_templates') IS NULL
        OR to_regclass('attendance.tardiness_cases') IS NULL THEN
        RAISE EXCEPTION
            'The base notice workflow is incomplete; attendance.notice_templates and attendance.tardiness_cases are required.';
    END IF;
    IF to_regclass('attendance.absence_streak_alerts') IS NULL THEN
        RAISE EXCEPTION
            'attendance.absence_streak_alerts is missing; create the absence-alert workflow before running this script.';
    END IF;
END $$;

ALTER TABLE attendance.issued_notices
    ADD COLUMN IF NOT EXISTS absence_alert_id uuid;

ALTER TABLE attendance.issued_notices
    ADD COLUMN IF NOT EXISTS module varchar(40);

UPDATE attendance.issued_notices
SET module = 'TARDINESS'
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
