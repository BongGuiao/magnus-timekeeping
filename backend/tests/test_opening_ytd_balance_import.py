import unittest
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import uuid4

from app.auth.infrastructure.hr_dashboard_access import require_hr_dashboard_access
from app.payroll.application.use_cases import (
    PayrollSetupError,
    PayrollUseCases,
    SaveOpeningYtdBalanceImportRow,
)
from app.payroll.infrastructure.benefit_router import router


def _row(employee_no="0003", tax_year=2026, **amounts):
    values = {
        "taxable_income": Decimal("1000.00"),
        "tax_withheld": Decimal("100.00"),
        "exempt_limited_benefits": Decimal("0"),
        "gross_compensation": Decimal("1200.00"),
        "employee_contributions": Decimal("200.00"),
    } | amounts
    return SaveOpeningYtdBalanceImportRow(employee_no=employee_no, tax_year=tax_year, **values)


class OpeningYtdBalanceImportTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.repository = AsyncMock()
        self.repository.record_opening_ytd_balances.return_value = 2
        self.use_cases = PayrollUseCases.__new__(PayrollUseCases)
        self.use_cases._repository = self.repository

    async def test_imports_all_rows_in_one_repository_call(self):
        actor_id = uuid4()
        imported = await self.use_cases.import_opening_ytd_balances(
            [_row(" 0003 "), _row("0004")], actor_id
        )
        self.assertEqual(imported, 2)
        rows, called_actor = self.repository.record_opening_ytd_balances.await_args.args
        self.assertEqual(called_actor, actor_id)
        self.assertEqual(rows[0]["employee_no"], "0003")
        self.assertEqual(rows[0]["gross_compensation"], "1200.00")

    async def test_rejects_duplicate_employee_and_year(self):
        with self.assertRaisesRegex(PayrollSetupError, "Row 3: duplicate"):
            await self.use_cases.import_opening_ytd_balances([_row(), _row()], uuid4())
        self.repository.record_opening_ytd_balances.assert_not_awaited()

    async def test_rejects_negative_amounts(self):
        with self.assertRaisesRegex(PayrollSetupError, "Row 2"):
            await self.use_cases.import_opening_ytd_balances(
                [_row(employee_contributions=Decimal("-1"))], uuid4()
            )

    def test_import_route_requires_hr_admin_dashboard(self):
        route = next(r for r in router.routes if r.path.endswith("/ytd-balances/import"))
        self.assertTrue(
            any(d.call is require_hr_dashboard_access for d in route.dependant.dependencies)
        )
