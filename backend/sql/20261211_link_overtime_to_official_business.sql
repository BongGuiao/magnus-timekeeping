-- Mirrors Alembic revision d4e6f8a0b2c4 for databases maintained with manual SQL.
-- Lets approved official business generate overtime applications without attendance.
-- Back up first. Run with:
--   psql -v ON_ERROR_STOP=1 -h <host> -U <user> -d <database> -f backend/sql/20261211_link_overtime_to_official_business.sql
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
    IF to_regclass('attendance.overtime_applications') IS NULL
       OR to_regclass('attendance.official_business_requests') IS NULL THEN
        RAISE EXCEPTION 'A required overtime or official business table is missing.';
    END IF;
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'attendance'
          AND table_name = 'overtime_applications'
          AND column_name = 'official_business_request_id'
    ) THEN
        RAISE EXCEPTION 'official_business_request_id already exists; this script was already applied.';
    END IF;
END $$;

ALTER TABLE attendance.overtime_applications
    ALTER COLUMN attendance_record_id DROP NOT NULL;

ALTER TABLE attendance.overtime_applications
    ADD COLUMN official_business_request_id uuid
        REFERENCES attendance.official_business_requests(id) ON DELETE CASCADE,
    ADD CONSTRAINT ck_overtime_applications_exactly_one_source CHECK (
        (attendance_record_id IS NOT NULL AND official_business_request_id IS NULL)
        OR (attendance_record_id IS NULL AND official_business_request_id IS NOT NULL)
    );

CREATE INDEX ix_overtime_applications_ob_request_id
    ON attendance.overtime_applications (official_business_request_id);

CREATE UNIQUE INDEX uq_overtime_applications_ob_type
    ON attendance.overtime_applications (official_business_request_id, overtime_type)
    WHERE official_business_request_id IS NOT NULL;

COMMIT;
