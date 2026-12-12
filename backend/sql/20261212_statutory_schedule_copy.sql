-- Mirrors Alembic revision a7c9e1f3b5d7 for databases maintained with manual SQL.
-- Records which schedule a statutory contribution / withholding tax draft was
-- copied from ("Copy to new draft").
-- Run with:
--   psql -v ON_ERROR_STOP=1 -U <user> -d <database> -f backend/sql/20261212_statutory_schedule_copy.sql
-- Safe to re-run.
BEGIN;
SET LOCAL lock_timeout = '10s';

ALTER TABLE payroll.statutory_contribution_schedules
    ADD COLUMN IF NOT EXISTS copied_from_schedule_id uuid NULL;

ALTER TABLE payroll.withholding_tax_schedules
    ADD COLUMN IF NOT EXISTS copied_from_schedule_id uuid NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'fk_payroll_contribution_schedule_copied_from'
    ) THEN
        ALTER TABLE payroll.statutory_contribution_schedules
            ADD CONSTRAINT fk_payroll_contribution_schedule_copied_from
            FOREIGN KEY (copied_from_schedule_id)
            REFERENCES payroll.statutory_contribution_schedules(id) ON DELETE SET NULL;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'fk_payroll_withholding_tax_schedule_copied_from'
    ) THEN
        ALTER TABLE payroll.withholding_tax_schedules
            ADD CONSTRAINT fk_payroll_withholding_tax_schedule_copied_from
            FOREIGN KEY (copied_from_schedule_id)
            REFERENCES payroll.withholding_tax_schedules(id) ON DELETE SET NULL;
    END IF;
END $$;

COMMIT;
