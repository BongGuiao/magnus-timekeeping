"""Store prior-employer declarations and opening-balance breakdown for BIR Form 2316."""
from alembic import op

revision = "b8d0f2a4c6e8"
down_revision = "a7c9e1f3b5d7"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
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
""")
    op.execute("""
ALTER TABLE payroll.opening_ytd_balances
    ADD COLUMN IF NOT EXISTS gross_compensation numeric(14, 2) NULL,
    ADD COLUMN IF NOT EXISTS employee_contributions numeric(14, 2) NULL
""")
    op.execute("""
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_payroll_ytd_balance_breakdown_nonnegative') THEN
        ALTER TABLE payroll.opening_ytd_balances
            ADD CONSTRAINT ck_payroll_ytd_balance_breakdown_nonnegative
            CHECK (COALESCE(gross_compensation, 0) >= 0 AND COALESCE(employee_contributions, 0) >= 0);
    END IF;
END $$
""")


def downgrade():
    op.execute("""
ALTER TABLE payroll.opening_ytd_balances
    DROP CONSTRAINT IF EXISTS ck_payroll_ytd_balance_breakdown_nonnegative,
    DROP COLUMN IF EXISTS employee_contributions,
    DROP COLUMN IF EXISTS gross_compensation
""")
    op.execute("DROP TABLE IF EXISTS payroll.prior_employer_declarations")
