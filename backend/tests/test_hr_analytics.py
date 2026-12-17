from datetime import datetime, time, timedelta, timezone
from decimal import Decimal

import httpx
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import event

from app.attendance.infrastructure.correction_db_model import AttendanceCorrectionModel
from app.attendance.infrastructure.db_model import (
    AttendanceMergeSourceModel, AttendanceModel, OfficialBusinessRequestModel, OvertimeApplicationModel,
)
from app.auth.infrastructure.db_model import RoleModel, UserModel
from app.filemaintenance.companies.infrastructure.db_model import CompanyModel
from app.filemaintenance.employees.infrastructure.db_model import (
    EmployeeModel, EmployeePersonalDetailsModel, EmploymentAssignmentModel,
)
from app.filemaintenance.leaves.infrastructure.leave_records_db_model import LeaveApplicationModel
from app.filemaintenance.org_unit.infrastructure.db_model import OrgUnit
from app.filemaintenance.payroll_cutoffs.infrastructure.db_model import PayrollCutoffModel
from app.filemaintenance.payroll_cutoffs.infrastructure.employee_cutoff_result_db_model import EmployeeCutoffResultModel
from app.payroll.infrastructure.db_model import EmployeeCompensationModel, GrossPayResultModel, GrossPayRunModel
from app.payroll.infrastructure.hr_analytics_router import get_analytics_cache, router
from tests.test_monthly_contribution_report import ReportDatabaseFixture


class _MemoryCache:
    def __init__(self):
        self.data = {}
        self.writes = []

    async def get(self, key):
        return self.data.get(key)

    async def set(self, key, value, *, ex):
        self.data[key] = value
        self.writes.append((key, ex))


class HRAnalyticsTests(ReportDatabaseFixture):
    extra_schemas = ("attendance", "leave_mgmt")
    extra_models = (
        OrgUnit, AttendanceModel, AttendanceMergeSourceModel, AttendanceCorrectionModel,
        OvertimeApplicationModel, OfficialBusinessRequestModel, LeaveApplicationModel,
        EmployeeCutoffResultModel, EmployeeCompensationModel,
    )

    def setUp(self):
        super().setUp()
        self.start = (self.today.replace(day=1) - timedelta(days=1)).replace(day=1)
        self.end = self.today.replace(day=1) - timedelta(days=1)
        self.old = self.start - timedelta(days=365)
        self.unit = self.seed(OrgUnit, company_id=self.company, org_unit_name="Operations")
        self.other_unit = self.seed(OrgUnit, company_id=self.other_company, org_unit_name="SECRET UNIT")
        self.change(EmployeeModel, self.actor_employee, employee_no="HR001", first_name="Report", last_name="Admin")
        self.change(
            EmploymentAssignmentModel, self.job, effective_from=self.old, hire_date=self.old,
            payroll_group_id=self.second_group, org_unit_id=self.unit, employment_type="REGULAR",
        )
        self.change(EmployeeModel, self.employee, is_active=True, record_status="ACTIVE")
        self.employee_job = self.job_for(self.employee)
        self.other_job = self.job_for(
            self.other_employee, company_id=self.other_company, payroll_group_id=self.other_group,
        )
        self.employee_user = self.seed(UserModel, employee_id=self.employee)
        self.other_user = self.seed(UserModel, employee_id=self.other_employee)
        self.cache = _MemoryCache()
        self.app.include_router(router)
        self.app.dependency_overrides[get_analytics_cache] = lambda: self.cache

    def job_for(self, employee, **changes):
        return self.seed(EmploymentAssignmentModel, **{
            "employee_id": employee, "company_id": self.company, "payroll_group_id": self.group,
            "org_unit_id": self.unit, "effective_from": self.old, "hire_date": self.old,
            "is_active": True, "status": "ACTIVE", "employment_type": "REGULAR",
            "created_at": datetime.now(timezone.utc), **changes,
        })

    def rate_for(self, employee, **changes):
        return self.seed(EmployeeCompensationModel, **{
            "employee_id": employee, "payroll_group_id": self.group, "base_rate": Decimal(1000),
            "currency": "PHP", "effective_from": self.old, "is_active": True, **changes,
        })

    def attendance(self, day, **changes):
        first = datetime.combine(self.start + timedelta(days=day - 1), time(1), tzinfo=timezone.utc)
        return self.seed(AttendanceModel, **{
            "user_id": self.employee_user, "work_date": first.date(), "clock_in_at": first,
            "clock_out_at": first + timedelta(hours=9), "late_minutes": 0, "undertime_minutes": 0,
            "record_status": "VALID", "is_absent": False, **changes,
        })

    def overtime(self, **changes):
        return self.seed(OvertimeApplicationModel, **{
            "employee_id": self.employee, "attendance_date": self.start, "requested_minutes": 120,
            "supervisor_approved_minutes": 100, "final_payable_minutes": 90,
            "status": "APPROVED", "is_active": True, "overtime_type": "ORDINARY_OT", **changes,
        })

    async def analytics(self, kind, **params):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app), base_url="http://test",
        ) as client:
            return await client.get(
                f"/payroll/reports/analytics/{kind}",
                params={"year": self.start.year, "month": self.start.month, "refresh": True, **params},
            )

    @staticmethod
    def metrics(document):
        return {metric["label"]: metric["value"] for metric in document["metrics"]}

    async def test_all_five_reports_have_valid_contracts_and_reject_company_overrides(self):
        for kind in ("headcount", "attendance", "overtime", "readiness", "completeness"):
            with self.subTest(kind=kind):
                response = await self.analytics(kind)
                self.assertEqual(response.status_code, 200, response.text)
                document = response.json()["data"]
                self.assertEqual(response.headers["cache-control"], "no-store")
                self.assertEqual(document["company_name"], "Assigned Company")
                self.assertTrue(document["basis"])
                self.assertTrue(document["generated_at"])
                self.assertTrue(document["tables"])
                for table in document["tables"]:
                    keys = {column["key"] for column in table["columns"]}
                    for row in table["rows"]:
                        self.assertEqual(set(row["values"]), keys)
                self.assertNotIn("SECRET", response.text)
                self.assertEqual((await self.analytics(kind, company_id=str(self.other_company))).status_code, 422)
                self.assertEqual((await self.analytics(kind, payroll_group_id=str(self.other_group))).status_code, 422)

    async def test_role_assignment_and_company_status_are_rechecked_before_cache_access(self):
        for kind in ("headcount", "attendance", "overtime", "readiness", "completeness"):
            self.assertEqual((await self.analytics(kind, refresh=False)).status_code, 200)
        for role in ("EMPLOYEE", "SUPERVISOR", "HR_ASSISTANT", "ADMIN"):
            self.change(RoleModel, self.role, role_code=role)
            for kind in ("headcount", "attendance", "overtime", "readiness", "completeness"):
                self.assertEqual((await self.analytics(kind, refresh=False)).status_code, 403)
        self.change(RoleModel, self.role, role_code="HR_ADMIN")
        self.change(CompanyModel, self.company, is_active=False)
        self.assertEqual((await self.analytics("headcount", refresh=False)).status_code, 403)
        self.change(CompanyModel, self.company, is_active=True)
        self.change(EmploymentAssignmentModel, self.job, is_active=False)
        self.assertEqual((await self.analytics("headcount", refresh=False)).status_code, 403)

    async def test_headcount_deduplicates_dated_assignments_and_preserves_historical_departments(self):
        transfer_day = self.start + timedelta(days=14)
        self.change(EmploymentAssignmentModel, self.employee_job, effective_to=transfer_day - timedelta(days=1))
        new_unit = self.seed(OrgUnit, company_id=self.company, org_unit_name="New Department")
        self.job_for(self.employee, effective_from=transfer_day, org_unit_id=new_unit)
        self.job_for(self.employee, effective_from=transfer_day + timedelta(days=1), org_unit_id=new_unit)
        former = self.seed(EmployeeModel, employee_no="OLD", first_name="Former", last_name="Staff",
                           is_active=False, record_status="ARCHIVED")
        self.job_for(former, separation_date=self.start + timedelta(days=10))
        new = self.seed(EmployeeModel, employee_no="NEW", first_name="New", last_name="Staff", is_active=True, record_status="ACTIVE")
        self.job_for(new, effective_from=self.start + timedelta(days=20), hire_date=self.start + timedelta(days=20))
        response = await self.analytics("headcount")
        self.assertEqual(response.status_code, 200, response.text)
        document = response.json()["data"]
        metrics = self.metrics(document)
        self.assertEqual(metrics["Recorded headcount"], 3)
        self.assertEqual(metrics["Previous month-end"], 3)
        self.assertEqual(metrics["Recorded hires"], 1)
        self.assertEqual(metrics["Recorded separations"], 1)
        self.assertEqual(metrics["Overlapping assignments"], 1)
        rows = document["tables"][0]["rows"]
        employee = next(row["values"] for row in rows if row["id"] == str(self.employee))
        self.assertEqual(employee["department"], "New Department")
        self.assertIn("2 overlapping", employee["review"])
        self.assertEqual(len(document["charts"][0]["points"]), 6)

    async def test_attendance_counts_days_without_inventing_absences_or_double_counting_sessions(self):
        self.attendance(1, late_minutes=5, undertime_minutes=10)
        self.attendance(2, is_absent=True, clock_in_at=None, clock_out_at=None)
        self.attendance(3, leave_type="VL", clock_in_at=None, clock_out_at=None)
        self.attendance(4, clock_out_at=None)
        self.attendance(5, late_minutes=90)
        self.attendance(5, late_minutes=90)
        source = self.attendance(6, late_minutes=90)
        self.session.execute(self.tables[AttendanceMergeSourceModel].insert().values(source_attendance_id=source))
        self.attendance(6)
        self.attendance(7, user_id=self.other_user, late_minutes=999)
        self.attendance(8, record_status="VOID", late_minutes=999)
        self.job_for(
            self.employee, company_id=self.other_company, payroll_group_id=self.other_group,
            effective_from=self.start + timedelta(days=8), effective_to=self.start + timedelta(days=8),
        )
        self.attendance(9, late_minutes=999)
        response = await self.analytics("attendance")
        self.assertEqual(response.status_code, 200, response.text)
        document = response.json()["data"]
        self.assertEqual(len(document["tables"][0]["rows"]), 1)
        totals = document["tables"][0]["totals"]
        self.assertEqual(totals, {
            "recorded_days": 6, "present_days": 2, "absent_days": 1, "leave_days": 1,
            "late_days": 1, "late_minutes": 5, "undertime_minutes": 10,
            "incomplete_days": 1, "ambiguous_days": 1,
        })
        self.assertEqual(sum(point["value"] for point in document["charts"][0]["points"]), 1)
        self.assertNotIn("SECRET", response.text)

    async def test_missing_saved_lateness_stays_incomplete(self):
        self.attendance(1, late_minutes=None, undertime_minutes=None)
        document = (await self.analytics("attendance")).json()["data"]
        self.assertIsNone(self.metrics(document)["Late days"])
        self.assertIsNone(document["tables"][0]["totals"]["late_minutes"])
        self.assertIsNone(document["tables"][0]["totals"]["undertime_minutes"])

    async def test_overtime_separates_rest_day_hours_night_subsets_currencies_and_saved_runs(self):
        self.overtime()
        self.overtime(overtime_type="REST_DAY_WORK", requested_minutes=600, final_payable_minutes=540)
        self.overtime(status="PENDING", requested_minutes=60, final_payable_minutes=None)
        self.overtime(status="REJECTED", requested_minutes=30, final_payable_minutes=None)
        self.overtime(employee_id=self.other_employee, requested_minutes=9999)
        lines = [
            {"component_code": "MONTHLY_BASE", "minutes": 0, "amount": "10000"},
            {"component_code": "UNPAID_TIME_DEDUCTION", "minutes": 60, "amount": "-100"},
            {"component_code": "ORDINARY_OT", "minutes": 120, "amount": "250"},
            {"component_code": "NIGHT_OT", "minutes": 60, "amount": "20"},
        ]
        result = self.payroll(pay_date=self.start)
        self.change(GrossPayResultModel, result, currency="PHP", earning_lines=lines, gross_amount=Decimal(10170))
        second = self.payroll(pay_date=self.start)
        self.change(GrossPayResultModel, second, currency="USD", earning_lines=[lines[2] | {"amount": "5"}], gross_amount=Decimal(5))
        for parameters in (
            {"current": False}, {"locked": False}, {"status": "HOLD"},
            {"group": self.other_group, "employee": self.other_employee},
        ):
            excluded = self.payroll(pay_date=self.start, **parameters)
            self.change(GrossPayResultModel, excluded, currency="PHP", earning_lines=[lines[2] | {"amount": "999"}])
        response = await self.analytics("overtime")
        self.assertEqual(response.status_code, 200, response.text)
        document = response.json()["data"]
        metrics = self.metrics(document)
        self.assertEqual(metrics["OT applications"], 3)
        self.assertEqual(Decimal(metrics["Requested OT hours"]), Decimal("3.5"))
        self.assertEqual(Decimal(metrics["Final payable OT hours"]), Decimal("1.5"))
        self.assertEqual(Decimal(metrics["Locked OT cost (PHP)"]), 270)
        self.assertEqual(Decimal(metrics["Locked OT cost (USD)"]), 5)
        costs = document["tables"][1]["rows"]
        self.assertEqual(len(costs), 2)
        php = next(row["values"] for row in costs if row["values"]["currency"] == "PHP")
        self.assertEqual(Decimal(php["hours"]), 2)
        self.assertEqual(Decimal(php["night_hours"]), 1)

    async def test_invalid_payroll_breakdown_and_missing_final_ot_minutes_are_not_zero(self):
        self.overtime(final_payable_minutes=None)
        result = self.payroll(pay_date=self.start)
        self.change(GrossPayResultModel, result, currency="PHP", earning_lines=[{"component_code": "UNKNOWN"}])
        response = await self.analytics("overtime")
        self.assertEqual(response.status_code, 200, response.text)
        document = response.json()["data"]
        self.assertIsNone(self.metrics(document)["Final payable OT hours"])
        self.assertIsNone(self.metrics(document)["Locked OT cost (PHP)"])
        self.assertTrue(any("invalid earning" in warning for warning in document["warnings"]))
        self.change(GrossPayResultModel, result, gross_amount=Decimal(1000), earning_lines=[
            {"component_code": "REGULAR", "minutes": 480, "amount": "900"},
        ])
        document = (await self.analytics("overtime")).json()["data"]
        self.assertIsNone(self.metrics(document)["Locked OT cost (PHP)"])
        self.change(GrossPayResultModel, result, earning_lines=[
            {"component_code": "REGULAR", "minutes": 480, "amount": "1000"},
        ])
        document = (await self.analytics("overtime")).json()["data"]
        self.assertEqual(Decimal(self.metrics(document)["Locked OT cost (PHP)"]), 0)

    async def test_completeness_limits_duplicate_checks_to_company_and_dates_compensation(self):
        for employee in (self.employee, self.actor_employee):
            self.session.execute(self.tables[EmployeePersonalDetailsModel].insert().values(
                employee_id=employee, sss_no="10-20" if employee == self.employee else "1020",
                philhealth_no=f"PH-{employee}", pagibig_no=f"PI-{employee}", tin_no=f"TIN-{employee}",
            ))
        self.session.execute(self.tables[EmployeePersonalDetailsModel].insert().values(
            employee_id=self.other_employee, sss_no="SECRET", philhealth_no=f"PH-{self.employee}",
            pagibig_no="SECRET", tin_no="SECRET",
        ))
        self.rate_for(self.employee)
        self.rate_for(self.employee)
        self.rate_for(self.actor_employee, payroll_group_id=self.second_group, effective_from=self.end + timedelta(days=1))
        response = await self.analytics("completeness")
        self.assertEqual(response.status_code, 200, response.text)
        document = response.json()["data"]
        self.assertEqual(self.metrics(document)["Employees checked"], 2)
        self.assertEqual(self.metrics(document)["Duplicate identifiers"], 2)
        self.assertEqual(self.metrics(document)["Missing government IDs"], 0)
        rows = {row["id"]: row["values"] for row in document["tables"][0]["rows"]}
        self.assertIn("Overlapping effective compensation", rows[str(self.employee)]["issues"])
        self.assertNotIn("Duplicate PhilHealth", response.text)
        self.assertIn("No effective compensation", rows[str(self.actor_employee)]["issues"])
        self.assertNotIn("10-20", response.text)
        self.assertNotIn("SECRET", response.text)

    def ready_payroll(self):
        cutoff = self.seed(
            PayrollCutoffModel, payroll_group_id=self.group, cutoff_code="TEST-CUTOFF",
            period_start=self.start, period_end=self.end, pay_date=self.end, is_active=True,
            status="SCHEDULED", attendance_finalized_at=datetime.now(timezone.utc),
        )
        time_result = self.seed(
            EmployeeCutoffResultModel, cutoff_id=cutoff, employee_id=self.employee,
            payroll_status="READY", exception_count=0, incomplete_time_source_count=0,
            calculated_at=datetime.now(timezone.utc) - timedelta(minutes=2),
        )
        run = self.seed(GrossPayRunModel, cutoff_id=cutoff, is_current=True, calculated_at=datetime.now(timezone.utc))
        gross = self.seed(
            GrossPayResultModel, run_id=run, employee_id=self.employee, cutoff_result_id=time_result, status="READY",
        )
        self.rate_for(self.employee)
        return cutoff, time_result, gross

    async def test_readiness_includes_uncalculated_employees_and_pending_sources_and_stale_results(self):
        cutoff, time_result, gross = self.ready_payroll()
        new = self.seed(EmployeeModel, employee_no="NEW", first_name="New", last_name="Staff")
        self.job_for(new, effective_from=self.start + timedelta(days=5), hire_date=self.start + timedelta(days=5))
        response = await self.analytics("readiness")
        self.assertEqual(response.status_code, 200, response.text)
        document = response.json()["data"]
        self.assertEqual(self.metrics(document)["Employee-cutoff checks"], 2)
        self.assertEqual(self.metrics(document)["Ready for review"], 1)
        self.assertEqual(self.metrics(document)["Needs review"], 1)
        rows = {row["values"]["employee_no"]: row["values"] for row in document["tables"][0]["rows"]}
        self.assertIn("Time results not calculated", rows["NEW"]["issues"])
        self.assertIn("Payroll not calculated", rows["NEW"]["issues"])
        first = datetime.combine(self.start, time(1), tzinfo=timezone.utc)
        for model in (LeaveApplicationModel, OfficialBusinessRequestModel):
            self.seed(model, employee_id=self.employee, start_at=first, end_at=first + timedelta(hours=8),
                      status="PENDING", is_active=True)
        self.seed(
            LeaveApplicationModel, employee_id=self.employee, start_at=first, end_at=first + timedelta(hours=8),
            status="PENDING", is_active=True,
        )
        self.overtime(status="PENDING")
        self.seed(AttendanceCorrectionModel, employee_id=self.employee, work_date=self.start, status="PENDING")
        self.change(EmployeeCutoffResultModel, time_result, calculated_at=datetime.now(timezone.utc) + timedelta(minutes=1))
        self.change(GrossPayResultModel, gross, status="HOLD", hold_reason="Missing earning rule")
        self.change(PayrollCutoffModel, cutoff, attendance_finalized_at=None)
        document = (await self.analytics("readiness")).json()["data"]
        employee = next(row["values"] for row in document["tables"][0]["rows"] if row["values"]["employee_no"] == "E001")
        for issue in ("stale", "HOLD", "not finalized", "pending leave", "pending OT",
                      "pending official business", "pending attendance correction"):
            self.assertIn(issue, employee["issues"])
        self.assertIn("2 pending leave", employee["issues"])
        self.assertEqual(self.metrics(document)["Needs review"], 2)

    async def test_readiness_does_not_attribute_other_company_cutoffs_or_post_transfer_requests(self):
        self.ready_payroll()
        self.change(EmploymentAssignmentModel, self.employee_job, effective_to=self.start + timedelta(days=10))
        self.job_for(
            self.employee, company_id=self.other_company, payroll_group_id=self.other_group,
            effective_from=self.start + timedelta(days=11),
        )
        self.seed(
            PayrollCutoffModel, payroll_group_id=self.other_group, cutoff_code="SECRET CUTOFF",
            period_start=self.start, period_end=self.end, pay_date=self.end, is_active=True,
        )
        first = datetime.combine(self.start + timedelta(days=12), time(1), tzinfo=timezone.utc)
        self.seed(LeaveApplicationModel, employee_id=self.employee, start_at=first,
                  end_at=first + timedelta(hours=8), status="PENDING", is_active=True)
        statements = []
        event.listen(self.engine, "before_cursor_execute", lambda *args: statements.append(args[2]))
        response = await self.analytics("readiness")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertLessEqual(len(statements), 13)
        self.assertEqual(self.metrics(response.json()["data"])["Cutoffs"], 1)
        self.assertNotIn("SECRET", response.text)
        self.assertNotIn("pending leave", response.json()["data"]["tables"][0]["rows"][0]["values"]["issues"])

    async def test_cache_is_company_scoped_short_lived_and_refreshable_without_polling(self):
        statements = []
        event.listen(self.engine, "before_cursor_execute", lambda *args: statements.append(args[2]))
        initial = await self.analytics("headcount", refresh=False)
        first_queries = len(statements)
        self.assertLessEqual(first_queries, 5)
        self.assertEqual(self.cache.writes[0][1], 60)
        self.assertIn(str(self.company), self.cache.writes[0][0])
        cached = await self.analytics("headcount", refresh=False)
        self.assertEqual(cached.json(), initial.json())
        self.assertLess(len(statements) - first_queries, first_queries)
        self.assertEqual(len(self.cache.writes), 1)
        await self.analytics("headcount", refresh=True)
        self.assertEqual(len(self.cache.writes), 2)
        self.cache.data[self.cache.writes[0][0]] = "invalid json"
        with self.assertLogs("app.payroll.infrastructure.hr_analytics_router", level="WARNING"):
            repaired = await self.analytics("headcount", refresh=False)
        self.assertEqual(repaired.status_code, 200)

    async def test_cache_outage_is_logged_and_report_explicitly_identifies_live_source(self):
        async def unavailable(_key):
            raise RedisConnectionError("test outage")
        self.cache.get = unavailable
        with self.assertLogs("app.payroll.infrastructure.hr_analytics_router", level="WARNING"):
            response = await self.analytics("headcount", refresh=False)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(any("cache is unavailable" in item for item in response.json()["data"]["warnings"]))
