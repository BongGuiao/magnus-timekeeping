-- Mirrors Alembic revision b8d0f2a4c6e8 for databases maintained with manual SQL.
-- Stores per-employee, per-tax-year prior-employer details (or a "no prior
-- employer" confirmation) used by the BIR Form 2316 supporting report.
-- Run with:
--   psql -v ON_ERROR_STOP=1 -U <user> -d <database> -f backend/sql/20261213_prior_employer_declarations.sql
-- Safe to re-run.
BEGIN;
SET LOCAL lock_timeout = '10s';

CREATE TABLE IF NOT EXISTS payroll.prior_employer_declarations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    employee_id uuid NOT NULL REFERENCES hr.employees(id),
    tax_year integer NOT NULL,
    has_prior_employer boolean NOT NULL,
    employer_name varchar(255) NULL,
    employer_tin varchar(32) NULL,
    employer_address text NULL,
    taxable_compensation numeric(14, 2) NOT NULL DEFAULT 0,
    non_taxable_compensation numeric(14, 2) NOT NULL DEFAULT 0,
    tax_withheld numeric(14, 2) NOT NULL DEFAULT 0,
    updated_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid NOT NULL REFERENCES identity.users(id),
    CONSTRAINT ck_payroll_prior_employer_tax_year CHECK (tax_year BETWEEN 1900 AND 9999),
    CONSTRAINT ck_payroll_prior_employer_nonnegative CHECK (
        taxable_compensation >= 0 AND non_taxable_compensation >= 0 AND tax_withheld >= 0
    ),
    CONSTRAINT ck_payroll_prior_employer_details CHECK (
        NOT has_prior_employer OR (employer_name IS NOT NULL AND employer_tin IS NOT NULL)
    ),
    CONSTRAINT uq_payroll_prior_employer_employee_year UNIQUE (employee_id, tax_year)
);

-- Opening YTD balances: gross compensation and employee contributions so the
-- 2316 report can show a complete breakdown. NULL = not yet provided.
ALTER TABLE payroll.opening_ytd_balances
    ADD COLUMN IF NOT EXISTS gross_compensation numeric(14, 2) NULL;
ALTER TABLE payroll.opening_ytd_balances
    ADD COLUMN IF NOT EXISTS employee_contributions numeric(14, 2) NULL;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_payroll_ytd_balance_breakdown_nonnegative') THEN
        ALTER TABLE payroll.opening_ytd_balances
            ADD CONSTRAINT ck_payroll_ytd_balance_breakdown_nonnegative
            CHECK (COALESCE(gross_compensation, 0) >= 0 AND COALESCE(employee_contributions, 0) >= 0);
    END IF;
END $$;

COMMIT;
