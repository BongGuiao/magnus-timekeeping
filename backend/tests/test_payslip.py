import unittest
from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import uuid4

from app.payroll.application.payslip import (
    LoanBalance,
    PayslipNotAvailableError,
    PayslipNotFoundError,
    PayslipSource,
    build_payslip,
    mask_identifier,
)
from app.payroll.domain.entities.gross_payroll import (
    GrossPayLine,
    GrossPayResult,
    PayrollBenefitLine,
    PayrollContributionLine,
)


def _source(*, locked: bool = True, net: Decimal | None = Decimal("13730.00")) -> PayslipSource:
    loan_id = uuid4()
    result = GrossPayResult(
        employee_id=uuid4(),
        cutoff_result_id=uuid4(),
        currency="PHP",
        base_rate=Decimal("30000"),
        gross_amount=Decimal("14500.00"),
        status="READY",
        hold_reason=None,
        lines=(
            GrossPayLine("MONTHLY_BASE", 0, Decimal("1"), Decimal("15000.00")),
            GrossPayLine("UNPAID_TIME_DEDUCTION", 240, Decimal("1"), Decimal("-700.00")),
            GrossPayLine("ORDINARY_OT", 120, Decimal("1.25"), Decimal("200.00")),
            GrossPayLine("HOLIDAY", 0, Decimal("2"), Decimal("0")),
        ),
        source_minutes={},
        cash_benefit_amount=Decimal("1500.00"),
        employee_benefit_deductions=Decimal("1000.00"),
        taxable_income=Decimal("14000.00"),
        employee_contributions=Decimal("1020.00"),
        employer_contributions=Decimal("1900.00"),
        withholding_tax=Decimal("250.00"),
        net_amount=net,
        benefit_lines=(
            PayrollBenefitLine("RICE", "Rice allowance", "CASH_ALLOWANCE", "EXEMPT", Decimal("1000.00")),
            PayrollBenefitLine("TRANS", "Transport", "CASH_ALLOWANCE", "TAXABLE", Decimal("500.00")),
            PayrollBenefitLine("HMO", "HMO", "NON_CASH", "EXEMPT", Decimal("300.00")),
            PayrollBenefitLine("SSSLOAN", "SSS loan", "EMPLOYEE_DEDUCTION", "EXEMPT", Decimal("1000.00"), loan_id=loan_id),
        ),
        contribution_lines=(
            PayrollContributionLine("SSS", Decimal("750.00"), Decimal("1500.00")),
            PayrollContributionLine("PHILHEALTH", Decimal("170.00"), Decimal("300.00")),
            PayrollContributionLine("PAGIBIG", Decimal("100.00"), Decimal("100.00")),
        ),
    )
    return PayslipSource(
        company_name="Magnus", payroll_group_code="M", payroll_group_name="Monthly",
        rate_type="MONTHLY", pay_frequency="SEMIMONTHLY", cutoff_id=uuid4(),
        cutoff_code="C1", period_start=date(2026, 10, 1), period_end=date(2026, 10, 15),
        pay_date=date(2026, 10, 20),
        locked_at=datetime(2026, 10, 18, tzinfo=timezone.utc) if locked else None,
        calculated_at=datetime(2026, 10, 17, tzinfo=timezone.utc),
        employee_id=result.employee_id, employee_no="0003", employee_name="Juan Dela Cruz",
        position=None, department="IT", tin_no="123-456-789-000", sss_no="34-1234567-8",
        philhealth_no=None, pagibig_no="", time_result={"paid_days": Decimal("10"), "late_minutes": 30},
        result=result,
        loan_balances={loan_id: LoanBalance("L-1", Decimal("4000"))},
    )


class PayslipBuilderTests(unittest.TestCase):
    def test_maps_lines_and_totals_reconcile(self):
        payslip = build_payslip(_source())
        codes = [line["code"] for line in payslip["earnings"]]
        self.assertEqual(codes, ["MONTHLY_BASE", "UNPAID_TIME_DEDUCTION", "ORDINARY_OT", "RICE", "TRANS"])
        kinds = {line["code"]: line["kind"] for line in payslip["earnings"]}
        self.assertEqual(kinds["RICE"], "NON_TAXABLE_BENEFIT")
        self.assertEqual(kinds["TRANS"], "TAXABLE_BENEFIT")
        deductions = {line["code"]: line for line in payslip["deductions"]}
        self.assertEqual(set(deductions), {"SSS", "PHILHEALTH", "PAGIBIG", "WITHHOLDING_TAX", "SSSLOAN"})
        self.assertEqual(deductions["SSSLOAN"]["remaining_balance"], Decimal("4000.00"))
        self.assertEqual(deductions["SSSLOAN"]["kind"], "LOAN")
        totals = payslip["totals"]
        self.assertEqual(totals["total_earnings"], Decimal("16000.00"))
        self.assertEqual(totals["total_deductions"], Decimal("2270.00"))
        self.assertEqual(totals["total_earnings"] - totals["total_deductions"], totals["net_pay"])
        self.assertEqual(totals["employer_contributions"], Decimal("1900.00"))
        self.assertEqual([item["code"] for item in payslip["non_cash_benefits"]], ["HMO"])
        self.assertEqual(payslip["time_summary"]["late_minutes"], 30)
        self.assertEqual(payslip["time_summary"]["absence_minutes"], 0)
        self.assertFalse(payslip["is_draft"])

    def test_masks_government_ids(self):
        self.assertEqual(mask_identifier("34-1234567-8"), "**-****567-8")
        self.assertEqual(mask_identifier("123456789000"), "********9000")
        self.assertIsNone(mask_identifier(""))
        employee = build_payslip(_source())["employee"]
        self.assertEqual(employee["tin_no"], "***-***-**9-000")
        self.assertIsNone(employee["philhealth_no"])
        self.assertIsNone(employee["pagibig_no"])

    def test_self_service_requires_approved_payroll(self):
        with self.assertRaises(PayslipNotAvailableError):
            build_payslip(_source(locked=False), self_service=True)
        self.assertEqual(build_payslip(_source(), self_service=True)["status"], "APPROVED")

    def test_hr_sees_unapproved_payslip_as_draft(self):
        payslip = build_payslip(_source(locked=False))
        self.assertTrue(payslip["is_draft"])
        self.assertEqual(payslip["status"], "CALCULATED")

    def test_missing_net_result_is_not_found(self):
        with self.assertRaises(PayslipNotFoundError):
            build_payslip(_source(net=None))




class _FakePayslipRepository:
    def __init__(self, employee_id):
        self.employee_id = employee_id
        self.requested_for = None

    async def employee_id_for_user(self, user_id):
        return self.employee_id

    async def list_available(self, employee_id):
        self.requested_for = employee_id
        return [{"cutoff_id": uuid4(), "net_amount": Decimal("100.00")}]


class MobilePayslipGatingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from app.core.config import settings
        from app.payroll.infrastructure import router

        self.router = router
        self.settings = settings
        self.original = settings.MOBILE_PAYSLIP_ENABLED
        self.employee_id = uuid4()
        self.repository = _FakePayslipRepository(self.employee_id)
        self.claims = {"sub": str(uuid4())}

    async def asyncTearDown(self):
        self.settings.MOBILE_PAYSLIP_ENABLED = self.original

    async def test_native_requests_blocked_when_disabled(self):
        from fastapi import HTTPException

        self.settings.MOBILE_PAYSLIP_ENABLED = False
        with self.assertRaises(HTTPException) as listing:
            await self.router.list_my_payslips(self.claims, self.repository, "native")
        with self.assertRaises(HTTPException) as detail:
            await self.router.get_my_payslip(uuid4(), self.claims, self.repository, "native")
        self.assertEqual(listing.exception.status_code, 403)
        self.assertEqual(detail.exception.status_code, 403)
        self.assertIn("mobile app", listing.exception.detail)

    async def test_web_requests_unaffected_when_disabled(self):
        self.settings.MOBILE_PAYSLIP_ENABLED = False
        response = await self.router.list_my_payslips(self.claims, self.repository, None)
        self.assertEqual(len(response.data), 1)

    async def test_native_list_uses_token_employee_when_enabled(self):
        self.settings.MOBILE_PAYSLIP_ENABLED = True
        response = await self.router.list_my_payslips(self.claims, self.repository, "native")
        self.assertEqual(self.repository.requested_for, self.employee_id)
        self.assertEqual(len(response.data), 1)

    async def test_mobile_features_reports_flag(self):
        from app.core.mobile_features import get_mobile_features

        self.settings.MOBILE_PAYSLIP_ENABLED = True
        self.assertTrue((await get_mobile_features()).data.payslip_enabled)
        self.settings.MOBILE_PAYSLIP_ENABLED = False
        self.assertFalse((await get_mobile_features()).data.payslip_enabled)


class AvailablePayslipsQueryTests(unittest.TestCase):
    def test_filters_own_employee_approved_current_runs_newest_first(self):
        from sqlalchemy.dialects import postgresql

        import main  # noqa: F401  (registers every ORM model so mappers configure)
        from app.payroll.infrastructure.payslip_repository import available_payslips_query

        employee_id = uuid4()
        query = available_payslips_query(employee_id)
        sql = str(query.compile(dialect=postgresql.dialect()))
        self.assertIn("locked_at IS NOT NULL", sql)
        self.assertIn("is_current IS true", sql)
        self.assertIn("net_amount IS NOT NULL", sql)
        self.assertIn("employee_id = %(employee_id_1)s", sql)
        self.assertIn("period_end DESC", sql)
        self.assertEqual(query.compile().params["employee_id_1"], employee_id)


if __name__ == "__main__":
    unittest.main()
