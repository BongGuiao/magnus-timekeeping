-- Mirrors Alembic revision c9e1f3a5b7d9 for manually maintained databases.
-- Run before deploying the application, using psql -v ON_ERROR_STOP=1.
-- Safe to re-run; existing notice records are preserved.
BEGIN;
SET LOCAL lock_timeout = '10s';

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

COMMIT;
