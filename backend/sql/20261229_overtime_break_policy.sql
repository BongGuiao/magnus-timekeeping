-- Mirrors Alembic revision a1b3d5f7c9e0 for manually maintained databases.
BEGIN;
SET LOCAL lock_timeout = '10s';
ALTER TABLE attendance.overtime_applications ADD COLUMN IF NOT EXISTS break_policy jsonb;
ALTER TABLE attendance.overtime_approval_returns ADD COLUMN IF NOT EXISTS previous_break_policy jsonb;
COMMIT;
