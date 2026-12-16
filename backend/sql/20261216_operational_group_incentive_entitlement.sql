-- Mirrors Alembic revision d0f2a4b6c8e1 for databases maintained with manual SQL.
-- Early Time Out Incentive entitlement has two levels, both off by default:
--   1. core.companies.early_out_incentive_enabled  -- database-only switch, no UI.
--      While off, the company's users never see the incentive or its setup field.
--   2. core.operational_groups.early_out_incentive_enabled  -- set by HR in
--      Operational Groups setup once the company switch is on.
-- Run with:
--   psql -v ON_ERROR_STOP=1 -U <user> -d <database> -f backend/sql/20261216_operational_group_incentive_entitlement.sql
-- Safe to re-run.
BEGIN;
SET LOCAL lock_timeout = '10s';

ALTER TABLE core.companies
    ADD COLUMN IF NOT EXISTS early_out_incentive_enabled boolean NOT NULL DEFAULT false;

ALTER TABLE core.operational_groups
    ADD COLUMN IF NOT EXISTS early_out_incentive_enabled boolean NOT NULL DEFAULT false;

-- Turn the feature on for a company (find ids with: SELECT id, company_code, legal_name FROM core.companies;)
-- UPDATE core.companies SET early_out_incentive_enabled = true WHERE company_code = '<code>';

-- Optionally entitle groups directly instead of using the setup screen:
-- UPDATE core.operational_groups SET early_out_incentive_enabled = true
--  WHERE company_id = '<company id>' AND operational_group IN ('OG-020', 'OG-022');

COMMIT;
