import unittest
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import httpx
from fastapi import FastAPI
from sqlalchemy import Column, Integer, JSON, MetaData, Table, create_engine, delete, update
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Session

from app.auth.infrastructure.db_model import RoleModel, UserModel
from app.auth.infrastructure.dependencies import get_current_user_claims
from app.core.database import init_db_models
from app.core.generics.uow import get_unit_of_work
from app.filemaintenance.companies.infrastructure.db_model import CompanyModel
from app.filemaintenance.employees.infrastructure.db_model import (
    EmployeeModel, EmployeePersonalDetailsModel, EmploymentAssignmentModel,
)
from app.filemaintenance.payroll_cutoffs.infrastructure.db_model import PayrollCutoffModel
from app.filemaintenance.payroll_groups.infrastructure.db_model import PayrollGroupModel
from app.filemaintenance.roles.infrastructure.db_model import UserRoleModel
from app.filemaintenance.schedule.infrastructure.db_model import PositiveMinutes
from app.payroll.infrastructure.db_model import (
    GrossPayResultModel, GrossPayRunModel, OffCyclePayrollLineModel, OffCyclePayrollRunModel,
)
from app.payroll.infrastructure.monthly_contribution_report_router import MANILA, router


class _AsyncReadSession:
    def __init__(self, session):
        self.session = session

    async def scalar(self, statement):
        return self.session.scalar(statement)

    async def scalars(self, statement):
        return self.session.scalars(statement)

    async def execute(self, statement):
        return self.session.execute(statement)


class _ReadUow:
    def __init__(self, session):
        self.session = _AsyncReadSession(session)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        pass


class ReportDatabaseFixture(unittest.IsolatedAsyncioTestCase):
    extra_schemas = ()
    extra_models = ()

    def setUp(self):
        init_db_models()
        self.engine = create_engine("sqlite://")
        self.connection = self.engine.connect()
        for schema in ("core", "identity", "hr", "payroll", *self.extra_schemas):
            self.connection.exec_driver_sql(f"ATTACH DATABASE ':memory:' AS {schema}")
        metadata = MetaData()
        self.tables = {}
        models = (
            CompanyModel, EmployeeModel, EmployeePersonalDetailsModel, UserModel, EmploymentAssignmentModel, RoleModel,
            UserRoleModel, PayrollGroupModel, PayrollCutoffModel, GrossPayRunModel,
            GrossPayResultModel, OffCyclePayrollRunModel, OffCyclePayrollLineModel,
        ) + self.extra_models
        # Exercise the production SELECTs without PostgreSQL-only defaults and constraints.
        for model in models:
            original = model.__table__
            self.tables[model] = Table(
                original.name, metadata,
                *(Column(column.name, JSON() if isinstance(column.type, (ARRAY, JSONB))
                         else Integer() if isinstance(column.type, PositiveMinutes) else column.type,
                         primary_key=column.primary_key, nullable=True)
                  for column in original.columns),
                schema=original.schema,
            )
        metadata.create_all(self.connection)
        self.session = Session(bind=self.connection)
        self.today = datetime.now(MANILA).date()
        self.company = self.seed(CompanyModel, legal_name="Assigned Company", is_active=True, status="ACTIVE")
        self.other_company = self.seed(CompanyModel, legal_name="Other Company", is_active=True, status="ACTIVE")
        self.actor_employee = self.seed(EmployeeModel, is_active=True, record_status="ACTIVE")
        self.actor = self.seed(UserModel, employee_id=self.actor_employee, is_active=True, account_status="ACTIVE")
        self.job = self.seed(
            EmploymentAssignmentModel, employee_id=self.actor_employee, company_id=self.company,
            effective_from=self.today - timedelta(days=1), is_active=True, status="ACTIVE",
            created_at=datetime.now(timezone.utc),
        )
        self.role = self.seed(RoleModel, role_code="HR_ADMIN", is_active=True)
        self.role_assignment = self.seed(
            UserRoleModel, user_id=self.actor, role_id=self.role, company_id=self.company,
            effective_from=self.today - timedelta(days=1),
        )
        self.group = self.seed(PayrollGroupModel, company_id=self.company, payroll_group_name="Group A")
        self.second_group = self.seed(PayrollGroupModel, company_id=self.company, payroll_group_name="Group B")
        self.other_group = self.seed(PayrollGroupModel, company_id=self.other_company, payroll_group_name="Other Group")
        self.employee = self.seed(
            EmployeeModel, employee_no="E001", first_name="Example", last_name="Employee",
            is_active=False, record_status="INACTIVE",
        )
        self.other_employee = self.seed(EmployeeModel, employee_no="SECRET", first_name="Other", last_name="Employee")
        self.app = FastAPI()
        self.app.include_router(router)
        self.app.dependency_overrides.update({
            get_current_user_claims: lambda: {
                "sub": str(self.actor), "email": "hr@example.invalid",
                "company_id": str(self.other_company),
            },
            get_unit_of_work: lambda: _ReadUow(self.session),
        })

    def tearDown(self):
        self.session.close()
        self.connection.close()
        self.engine.dispose()

    def seed(self, model, **values):
        values.setdefault("id", uuid4())
        self.session.execute(self.tables[model].insert().values(**values))
        return values["id"]

    def change(self, model, row_id, **values):
        table = self.tables[model]
        self.session.execute(update(table).where(table.c.id == row_id).values(**values))
        self.session.expire_all()

    def payroll(self, *, group=None, employee=None, pay_date=date(2026, 12, 15),
                current=True, status="READY", locked=True, factor=1, lines=None, tax=10):
        cutoff = self.seed(
            PayrollCutoffModel, payroll_group_id=group or self.group,
            cutoff_code=f"PAY-{uuid4().hex[:6]}", pay_date=pay_date,
            status="LOCKED" if locked else "SCHEDULED",
        )
        run = self.seed(GrossPayRunModel, cutoff_id=cutoff, is_current=current)
        if lines is None:
            lines = [
                {"program_code": code, "employee_amount": str(amount * factor),
                 "employer_amount": str(amount * 2 * factor)}
                for code, amount in (("SSS", 100), ("PHILHEALTH", 50), ("PAGIBIG", 25))
            ]
        return self.seed(
            GrossPayResultModel, run_id=run, employee_id=employee or self.employee,
            status=status, contribution_lines=lines,
            employee_contributions=Decimal(175 * factor),
            employer_contributions=Decimal(350 * factor),
            withholding_tax=None if tax is None else Decimal(tax),
        )

    def off_cycle(self, *, company=None, group=None, employee=None, status="PAID",
                  pay_date=date(2026, 12, 20), tax=20):
        run = self.seed(
            OffCyclePayrollRunModel, company_id=company or self.company,
            payroll_group_id=group or self.group, status=status, actual_payment_date=pay_date,
        )
        self.seed(
            OffCyclePayrollLineModel, run_id=run, employee_id=employee or self.employee,
            withholding_tax=Decimal(tax),
        )

    async def request(self, **params):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app), base_url="http://test",
        ) as client:
            return await client.get(
                "/payroll/reports/monthly-contributions",
                params={"year": 2026, "month": 12, **params},
            )


class MonthlyContributionReportTests(ReportDatabaseFixture):
    async def test_monthly_saved_totals_and_paid_off_cycle_tax_are_company_scoped(self):
        self.payroll(pay_date=date(2026, 12, 1))
        self.payroll(group=self.second_group, pay_date=date(2026, 12, 31), factor=2)
        self.off_cycle()
        self.payroll(group=self.other_group, employee=self.other_employee, factor=99)
        self.off_cycle(company=self.other_company, group=self.other_group, employee=self.other_employee)
        self.off_cycle(company=self.other_company, group=self.group)
        self.payroll(current=False, factor=90)
        self.payroll(status="HOLD", factor=90)
        self.payroll(locked=False, factor=90)
        self.payroll(pay_date=date(2026, 11, 30), factor=90)
        self.payroll(pay_date=date(2027, 1, 1), factor=90)
        self.off_cycle(status="APPROVED", tax=900)
        self.off_cycle(pay_date=date(2027, 1, 1), tax=900)

        response = await self.request()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        report = response.json()["data"]
        self.assertEqual(report["company_name"], "Assigned Company")
        self.assertEqual({group["id"] for group in report["payroll_groups"]},
                         {str(self.group), str(self.second_group)})
        self.assertEqual(len(report["employees"]), 1)
        self.assertEqual(report["employees"][0]["employee_no"], "E001")
        expected = {
            "sss_employee": 300, "sss_employer": 600,
            "philhealth_employee": 150, "philhealth_employer": 300,
            "pagibig_employee": 75, "pagibig_employer": 150, "withholding_tax": 40,
        }
        self.assertEqual({key: Decimal(value) for key, value in report["totals"].items()}, expected)
        self.assertEqual(report["employees"][0]["warnings"], [])

    async def test_group_filter_and_company_override_cannot_escape_assigned_company(self):
        self.payroll()
        self.payroll(group=self.second_group, factor=9)
        self.off_cycle(group=self.second_group, tax=900)
        response = await self.request(payroll_group_id=str(self.group))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(Decimal(response.json()["data"]["totals"]["sss_employee"]), 100)
        self.assertEqual(Decimal(response.json()["data"]["totals"]["withholding_tax"]), 10)
        self.assertEqual((await self.request(payroll_group_id=str(self.other_group))).status_code, 403)
        response = await self.request(company_id=str(self.other_company))
        self.assertEqual(response.status_code, 422)
        self.assertNotIn("SECRET", response.text)

    async def test_personal_identifiers_are_included_for_regular_and_off_cycle_only_employees(self):
        off_cycle_employee = self.seed(
            EmployeeModel, employee_no="E002", first_name="Offcycle", last_name="Employee",
        )
        self.session.execute(self.tables[EmployeePersonalDetailsModel].insert(), [
            {
                "employee_id": self.employee, "sss_no": " 0000000001 ",
                "philhealth_no": "000000000002", "pagibig_no": "000000000003",
                "tin_no": "000-000-004-000",
            },
            {
                "employee_id": off_cycle_employee, "sss_no": None,
                "philhealth_no": "", "pagibig_no": "   ", "tin_no": "000-000-005-000",
            },
            {
                "employee_id": self.other_employee, "sss_no": "OUTSIDE-SSS",
                "philhealth_no": "OUTSIDE-PHIC", "pagibig_no": "OUTSIDE-HDMF", "tin_no": "OUTSIDE-TIN",
            },
        ])
        self.payroll()
        self.off_cycle(employee=off_cycle_employee)
        self.payroll(group=self.other_group, employee=self.other_employee)
        self.off_cycle(company=self.other_company, group=self.other_group, employee=self.other_employee)

        response = await self.request()
        self.assertEqual(response.status_code, 200, response.text)
        rows = response.json()["data"]["employees"]
        self.assertEqual(len(rows), 2)
        self.assertEqual(
            {key: rows[0][key] for key in ("sss_no", "philhealth_no", "pagibig_no", "tin_no")},
            {
                "sss_no": "0000000001", "philhealth_no": "000000000002",
                "pagibig_no": "000000000003", "tin_no": "000-000-004-000",
            },
        )
        self.assertEqual(rows[1]["tin_no"], "000-000-005-000")
        self.assertTrue(all(rows[1][key] is None for key in ("sss_no", "philhealth_no", "pagibig_no")))
        self.assertNotIn("OUTSIDE-", response.text)

    async def test_only_current_company_wide_hr_admin_role_can_access(self):
        for code in ("EMPLOYEE", "SUPERVISOR", "HR_MANAGER", "SYSTEM_ADMIN"):
            with self.subTest(role=code):
                self.change(RoleModel, self.role, role_code=code)
                self.assertEqual((await self.request()).status_code, 403)
        self.change(RoleModel, self.role, role_code="HR_ADMIN", is_active=False)
        self.assertEqual((await self.request()).status_code, 403)
        self.change(RoleModel, self.role, is_active=True)
        self.change(UserRoleModel, self.role_assignment, company_id=self.other_company)
        self.assertEqual((await self.request()).status_code, 403)
        self.change(UserRoleModel, self.role_assignment, company_id=self.company, org_unit_id=uuid4())
        self.assertEqual((await self.request()).status_code, 403)
        self.change(UserRoleModel, self.role_assignment, org_unit_id=None, effective_to=self.today - timedelta(days=1))
        self.assertEqual((await self.request()).status_code, 403)
        self.change(UserRoleModel, self.role_assignment, effective_to=None, effective_from=self.today + timedelta(days=1))
        self.assertEqual((await self.request()).status_code, 403)
        self.change(UserRoleModel, self.role_assignment, effective_from=self.today, company_id=None)
        self.assertEqual((await self.request()).status_code, 200)

    async def test_user_company_comes_from_latest_active_assignment_not_token(self):
        self.seed(
            EmploymentAssignmentModel, employee_id=self.actor_employee, company_id=self.other_company,
            effective_from=self.today - timedelta(days=20), is_active=True, status="ACTIVE",
            created_at=datetime.now(timezone.utc),
        )
        self.seed(
            EmploymentAssignmentModel, employee_id=self.actor_employee, company_id=self.other_company,
            effective_from=self.today + timedelta(days=1), is_active=True, status="ACTIVE",
            created_at=datetime.now(timezone.utc),
        )
        self.assertEqual((await self.request()).json()["data"]["company_name"], "Assigned Company")
        self.change(UserModel, self.actor, is_active=False)
        self.assertEqual((await self.request()).status_code, 403)
        self.change(UserModel, self.actor, is_active=True)
        self.session.execute(delete(self.tables[EmploymentAssignmentModel]))
        self.assertEqual((await self.request()).status_code, 403)

    async def test_incomplete_breakdowns_and_tax_never_become_zero_totals(self):
        self.payroll()
        result = self.payroll()
        for lines in (
            [],
            [{"program_code": "SSS", "employee_amount": "100", "employer_amount": "200"}] * 3,
            [{"program_code": "UNKNOWN", "employee_amount": "bad", "employer_amount": "200"}],
            [
                {"program_code": code, "employee_amount": "1", "employer_amount": "2"}
                for code in ("SSS", "PHILHEALTH", "PAGIBIG")
            ],
        ):
            with self.subTest(lines=lines):
                self.change(GrossPayResultModel, result, contribution_lines=lines, withholding_tax=None)
                response = await self.request()
                self.assertEqual(response.status_code, 200, response.text)
                report = response.json()["data"]
                self.assertTrue(report["employees"][0]["warnings"])
                self.assertTrue(all(value is None for value in report["totals"].values()))

    async def test_paid_off_cycle_only_employee_is_included_and_empty_month_is_explicit(self):
        self.off_cycle(tax=45)
        response = await self.request()
        report = response.json()["data"]
        self.assertEqual(len(report["employees"]), 1)
        self.assertTrue(all(
            report["employees"][0][key] is None
            for key in ("sss_no", "philhealth_no", "pagibig_no", "tin_no")
        ))
        self.assertEqual(Decimal(report["totals"]["withholding_tax"]), 45)
        self.assertEqual(Decimal(report["totals"]["sss_employee"]), 0)
        response = await self.request(year=2024, month=2)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["data"]["employees"], [])
        self.assertEqual((await self.request(month=13)).status_code, 422)


if __name__ == "__main__":
    unittest.main()
