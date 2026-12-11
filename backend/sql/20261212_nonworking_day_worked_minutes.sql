-- Mirrors Alembic revision f6a8b0c2d4e6 for databases maintained with manual SQL.
-- Stores special/holiday minutes worked on non-working days so monthly payroll
-- cannot use them to offset late, undertime or absences on required workdays.
-- Run with:
--   psql -v ON_ERROR_STOP=1 -U <user> -d <database> -f backend/sql/20261212_nonworking_day_worked_minutes.sql
-- Safe to re-run. Recalculate open cutoffs afterwards.
BEGIN;
SET LOCAL lock_timeout = '10s';

ALTER TABLE payroll.employee_cutoff_results
    ADD COLUMN IF NOT EXISTS nonworking_day_worked_minutes core.positive_minutes NOT NULL DEFAULT 0;

COMMIT;
