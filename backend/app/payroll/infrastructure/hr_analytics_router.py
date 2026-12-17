import logging
import re
from calendar import monthrange
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import and_, exists, or_, select
from sqlalchemy.orm import InstrumentedAttribute

from app.attendance.infrastructure.attendance_merge_queries import not_merged_source
from app.attendance.infrastructure.correction_db_model import AttendanceCorrectionModel
from app.attendance.infrastructure.db_model import (
    AttendanceModel, OfficialBusinessRequestModel, OvertimeApplicationModel,
)
from app.auth.infrastructure.db_model import UserModel
from app.core.config import settings
from app.core.generics.mapper import ResponseEnvelope
from app.core.generics.uow import GenUnitOfWork, get_unit_of_work
from app.filemaintenance.companies.infrastructure.db_model import CompanyModel
from app.filemaintenance.employees.infrastructure.db_model import (
    EmployeeModel, EmployeePersonalDetailsModel, EmploymentAssignmentModel,
)
from app.filemaintenance.leaves.infrastructure.leave_records_db_model import LeaveApplicationModel
from app.filemaintenance.org_unit.infrastructure.db_model import OrgUnit
from app.filemaintenance.payroll_cutoffs.infrastructure.db_model import PayrollCutoffModel
from app.filemaintenance.payroll_cutoffs.infrastructure.employee_cutoff_result_db_model import EmployeeCutoffResultModel
from app.filemaintenance.payroll_groups.infrastructure.db_model import PayrollGroupModel
from app.payroll.domain.entities.gross_payroll import PAY_COMPONENT_CODES
from app.payroll.infrastructure.db_model import (
    EmployeeCompensationModel, GrossPayResultModel, GrossPayRunModel,
)
from app.payroll.infrastructure.hr_report_access import MANILA, require_hr_report_company

router = APIRouter(prefix="/payroll/reports", tags=["HR analytics"])
logger = logging.getLogger(__name__)
ReportKind = Literal["headcount", "attendance", "overtime", "readiness", "completeness"]
Cell = str | int | Decimal | None
NumberFormat = Literal["integer", "hours", "money", "percent"]
CACHE_SECONDS = 60


class AnalyticsColumn(BaseModel):
    key: str
    label: str
    format: Literal["text", "integer", "hours", "money"] = "text"


class AnalyticsRow(BaseModel):
    id: str
    values: dict[str, Cell]


class AnalyticsTable(BaseModel):
    title: str
    description: str
    columns: list[AnalyticsColumn]
    rows: list[AnalyticsRow]
    totals: dict[str, Cell] = Field(default_factory=dict)


class AnalyticsMetric(BaseModel):
    label: str
    value: int | Decimal | None
    format: NumberFormat = "integer"
    detail: str


class AnalyticsPoint(BaseModel):
    label: str
    value: int | Decimal


class AnalyticsChart(BaseModel):
    title: str
    unit: str
    kind: Literal["bar", "trend"] = "bar"
    points: list[AnalyticsPoint]


class HRAnalyticsReport(BaseModel):
    report: ReportKind
    title: str
    company_name: str
    period_start: date
    period_end: date
    as_of: date
    generated_at: datetime
    basis: str
    metrics: list[AnalyticsMetric] = Field(default_factory=list)
    charts: list[AnalyticsChart] = Field(default_factory=list)
    tables: list[AnalyticsTable] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class _EarningLine(BaseModel):
    component_code: str
    minutes: int = Field(ge=0)
    amount: Decimal
    model_config = ConfigDict(allow_inf_nan=False)


_EARNING_LINES = TypeAdapter(list[_EarningLine])
Assignment = tuple[EmploymentAssignmentModel, EmployeeModel, str | None, str | None]


async def get_analytics_cache():
    client = Redis.from_url(
        settings.DASHBOARD_CACHE_REDIS_URL or f"redis://{settings.REDIS_HOST}:6379/1",
        decode_responses=True, socket_connect_timeout=1, socket_timeout=1,
    )
    try:
        yield client
    finally:
        await client.aclose()


def _column(key: str, label: str, format: Literal["text", "integer", "hours", "money"] = "text"):
    return AnalyticsColumn(key=key, label=label, format=format)


def _metric(label: str, value: int | Decimal | None, detail: str, format: NumberFormat = "integer"):
    return AnalyticsMetric(label=label, value=value, detail=detail, format=format)


def _hours(minutes: int) -> Decimal:
    return Decimal(minutes) / 60


def _month_offset(day: date, offset: int) -> date:
    year, month = divmod(day.year * 12 + day.month - 1 + offset, 12)
    return date(year, month + 1, 1)


def _covers(assignment: EmploymentAssignmentModel, day: date) -> bool:
    return (
        assignment.effective_from <= day
        and (assignment.hire_date is None or assignment.hire_date <= day)
        and (assignment.effective_to is None or assignment.effective_to >= day)
        and (assignment.separation_date is None or assignment.separation_date >= day)
    )


def _overlaps(assignment: EmploymentAssignmentModel, first: date, last: date) -> bool:
    return max(first, assignment.effective_from, assignment.hire_date or first) <= min(
        last, assignment.effective_to or last, assignment.separation_date or last,
    )


def _assignment_on_day(
    employee_id: InstrumentedAttribute[UUID], day: InstrumentedAttribute[date], company_id: UUID,
):
    a = EmploymentAssignmentModel
    dated = (
        a.employee_id == employee_id, a.is_active.is_(True), a.status == "ACTIVE",
        a.effective_from <= day, or_(a.hire_date.is_(None), a.hire_date <= day),
        or_(a.effective_to.is_(None), a.effective_to >= day),
        or_(a.separation_date.is_(None), a.separation_date >= day),
    )
    own = exists(
        select(CompanyModel.id).join(a, a.company_id == CompanyModel.id)
        .where(CompanyModel.id == company_id, *dated)
    )
    other = exists(select(a.id).where(a.company_id != company_id, *dated))
    return and_(own, ~other)


async def _assignments(session, company_id: UUID, start: date, end: date) -> list[Assignment]:
    a = EmploymentAssignmentModel
    return list((await session.execute(
        select(a, EmployeeModel, OrgUnit.org_unit_name, PayrollGroupModel.payroll_group_name)
        .select_from(CompanyModel)
        .join(a, a.company_id == CompanyModel.id)
        .join(EmployeeModel, EmployeeModel.id == a.employee_id)
        .outerjoin(OrgUnit, and_(OrgUnit.id == a.org_unit_id, OrgUnit.company_id == CompanyModel.id))
        .outerjoin(PayrollGroupModel, and_(
            PayrollGroupModel.id == a.payroll_group_id, PayrollGroupModel.company_id == CompanyModel.id,
        ))
        .where(
            CompanyModel.id == company_id, a.is_active.is_(True), a.status == "ACTIVE",
            a.effective_from <= end, or_(a.hire_date.is_(None), a.hire_date <= end),
            or_(a.effective_to.is_(None), a.effective_to >= start),
            or_(a.separation_date.is_(None), a.separation_date >= start),
        )
        .order_by(a.effective_from, a.created_at, a.id)
    )).tuples().all())


def _roster(assignments: list[Assignment], day: date) -> dict[UUID, list[Assignment]]:
    result: dict[UUID, list[Assignment]] = defaultdict(list)
    for row in assignments:
        if _covers(row[0], day):
            result[row[0].employee_id].append(row)
    return result


def _employee_values(employee: EmployeeModel) -> dict[str, Cell]:
    return {
        "employee_no": employee.employee_no,
        "employee": " ".join(part for part in (employee.first_name, employee.last_name, employee.suffix) if part),
    }


def _employee_columns() -> list[AnalyticsColumn]:
    return [_column("employee_no", "Employee number"), _column("employee", "Employee")]


def _headcount(report: HRAnalyticsReport, assignments: list[Assignment]) -> None:
    current = _roster(assignments, report.as_of)
    previous_day = report.period_start - timedelta(days=1)
    previous = _roster(assignments, previous_day)
    hires = {
        a.employee_id for a, *_ in assignments
        if a.hire_date is not None and report.period_start <= a.hire_date <= report.as_of
        and _covers(a, a.hire_date)
    }
    separations = {
        a.employee_id for a, *_ in assignments
        if a.separation_date is not None and report.period_start <= a.separation_date <= report.as_of
        and _covers(a, a.separation_date)
    }
    overlaps = sum(len(rows) > 1 for rows in current.values())
    report.metrics = [
        _metric("Recorded headcount", len(current), f"Effective assignments as of {report.as_of}."),
        _metric("Previous month-end", len(previous), f"Reconstructed as of {previous_day}."),
        _metric("Recorded hires", len(hires), "Distinct employees with a hire date in the selected month."),
        _metric("Recorded separations", len(separations), "Last employed day is included in headcount."),
        _metric("Overlapping assignments", overlaps, "Counted once; latest effective assignment supplies display labels."),
    ]
    points = []
    for offset in range(-5, 1):
        first = _month_offset(report.period_start, offset)
        last = min(first.replace(day=monthrange(first.year, first.month)[1]), report.as_of)
        points.append(AnalyticsPoint(label=first.strftime("%b %Y"), value=len(_roster(assignments, last))))
    departments: Counter[str] = Counter()
    rows = []
    for employee_id, matches in current.items():
        assignment, employee, unit, group = matches[-1]
        departments[unit or "Not assigned"] += 1
        issues = []
        if len(matches) > 1:
            issues.append(f"{len(matches)} overlapping assignments")
        if not employee.is_active or employee.record_status != "ACTIVE":
            issues.append("Employee profile disabled/archived")
        rows.append(AnalyticsRow(id=str(employee_id), values={
            **_employee_values(employee), "department": unit or "Not assigned",
            "type": assignment.employment_type or "Not recorded", "group": group or "Not assigned",
            "hire_date": assignment.hire_date.isoformat() if assignment.hire_date else None,
            "review": "; ".join(issues) or "No assignment warnings",
        }))
    report.charts = [
        AnalyticsChart(title="Reconstructed headcount", unit="employees", kind="trend", points=points),
        AnalyticsChart(title="By organizational unit", unit="employees", points=[
            AnalyticsPoint(label=name, value=count) for name, count in sorted(departments.items())
        ]),
    ]
    report.tables = [AnalyticsTable(
        title="Workforce register", description="One row per employee at the as-of date; labels use that date's assignment.",
        columns=[*_employee_columns(), _column("department", "Organizational unit"),
                 _column("type", "Employment type"), _column("group", "Payroll group"),
                 _column("hire_date", "Hire date"), _column("review", "Review")],
        rows=sorted(rows, key=lambda row: str(row.values["employee_no"])),
    )]
    report.warnings.append(
        "Historical headcount is reconstructed from currently retained ACTIVE assignment records, not audited snapshots. "
        "Record edits or disabled assignments can change prior months. Account/profile disablement is not treated as a separation."
    )


async def _attendance(session, company_id: UUID, report: HRAnalyticsReport) -> None:
    a = AttendanceModel
    records = (await session.execute(
        select(a, EmployeeModel).select_from(CompanyModel)
        .join(a, a.work_date.between(report.period_start, report.as_of))
        .join(UserModel, a.user_id == UserModel.id)
        .join(EmployeeModel, EmployeeModel.id == UserModel.employee_id)
        .where(
            CompanyModel.id == company_id, a.work_date.between(report.period_start, report.as_of),
            a.record_status == "VALID", not_merged_source(a),
            _assignment_on_day(UserModel.employee_id, a.work_date, company_id),
        )
    )).tuples().all()
    days: dict[tuple[UUID, date], list[AttendanceModel]] = defaultdict(list)
    employees: dict[UUID, EmployeeModel] = {}
    for attendance, employee in records:
        days[(employee.id, attendance.work_date)].append(attendance)
        employees[employee.id] = employee
    counts: dict[UUID, Counter[str]] = defaultdict(Counter)
    daily: Counter[date] = Counter()
    for (employee_id, day), matches in days.items():
        count = counts[employee_id]
        count["recorded_days"] += 1
        if len(matches) != 1:
            count["ambiguous_days"] += 1
            continue
        record = matches[0]
        if record.is_absent:
            count["absent_days"] += 1
            daily[day] += 1
        elif record.leave_type:
            count["leave_days"] += 1
        else:
            clock_in = record.corrected_clock_in_at or record.clock_in_at
            clock_out = record.corrected_clock_out_at or record.clock_out_at
            if clock_in is None or clock_out is None:
                count["incomplete_days"] += 1
                continue
            count["present_days"] += 1
            if record.late_minutes is None:
                count["missing_late_days"] += 1
            else:
                count["late_days"] += int(record.late_minutes > 0)
                count["late_minutes"] += record.late_minutes
            if record.undertime_minutes is None:
                count["missing_undertime_days"] += 1
            else:
                count["undertime_minutes"] += record.undertime_minutes
    keys = ("recorded_days", "present_days", "absent_days", "leave_days", "late_days",
            "late_minutes", "undertime_minutes", "incomplete_days", "ambiguous_days")
    total = sum(counts.values(), Counter())

    def values(count: Counter[str]) -> dict[str, Cell]:
        return {
            **{key: count[key] for key in keys},
            "late_days": None if count["missing_late_days"] else count["late_days"],
            "late_minutes": None if count["missing_late_days"] else count["late_minutes"],
            "undertime_minutes": None if count["missing_undertime_days"] else count["undertime_minutes"],
        }

    report.metrics = [
        _metric("Recorded employee-days", total["recorded_days"], "Distinct employee / work-date combinations."),
        _metric("Recorded absences", total["absent_days"], "Explicit absence records only; missing punches do not prove absence."),
        _metric("Late days", None if total["missing_late_days"] else total["late_days"],
                "Complete, non-leave, non-absent days with saved lateness."),
        _metric("Incomplete punch days", total["incomplete_days"], "Excluded from present-day and lateness totals."),
        _metric("Ambiguous days", total["ambiguous_days"], "Multiple unmerged records; excluded from all classified totals."),
    ]
    report.charts = [AnalyticsChart(
        title="Recorded absences by work date", unit="employee-days", kind="trend",
        points=[AnalyticsPoint(label=(report.period_start + timedelta(days=index)).isoformat(),
                               value=daily[report.period_start + timedelta(days=index)])
                for index in range((report.as_of - report.period_start).days + 1)],
    )]
    report.tables = [AnalyticsTable(
        title="Attendance exceptions and trends",
        description="Saved attendance fields, not a recalculation of schedules, leave credits or payroll deductions.",
        columns=[*_employee_columns(),
                 *[_column(key, label, "integer") for key, label in (
                     ("recorded_days", "Recorded days"), ("present_days", "Complete punch days"),
                     ("absent_days", "Absent days"), ("leave_days", "Leave-coded days"),
                     ("late_days", "Late days"), ("late_minutes", "Late minutes"),
                     ("undertime_minutes", "Undertime minutes"), ("incomplete_days", "Incomplete days"),
                     ("ambiguous_days", "Ambiguous days"),
                 )]],
        rows=[AnalyticsRow(id=str(employee_id), values={
            **_employee_values(employees[employee_id]), **values(count),
        }) for employee_id, count in sorted(counts.items(), key=lambda item: employees[item[0]].employee_no)],
        totals=values(total),
    )]
    report.warnings.extend([
        "Attendance is attributed using the effective employment assignment on each work date. "
        "Dates with concurrent assignments to different companies are excluded because punches have no company field.",
        "No absence rate is calculated: missing records are not a reliable scheduled-day denominator. "
        "Null saved lateness/undertime is shown as incomplete, never zero.",
    ])


async def _overtime(session, company_id: UUID, report: HRAnalyticsReport) -> None:
    o = OvertimeApplicationModel
    applications = (await session.execute(
        select(o, EmployeeModel).select_from(CompanyModel)
        .join(o, o.attendance_date.between(report.period_start, report.as_of))
        .join(EmployeeModel, EmployeeModel.id == o.employee_id)
        .where(CompanyModel.id == company_id, o.is_active.is_(True),
               _assignment_on_day(EmployeeModel.id, o.attendance_date, company_id))
        .order_by(o.attendance_date, EmployeeModel.employee_no, o.id)
    )).tuples().all()
    genuine_ot = [item for item, _ in applications if item.overtime_type != "REST_DAY_WORK"]
    approved = [item for item in genuine_ot if item.status == "APPROVED"]
    missing_payable = any(item.final_payable_minutes is None for item in approved)
    payable = None if missing_payable else _hours(sum(item.final_payable_minutes for item in approved))
    statuses = Counter(item.status for item, _ in applications)
    report.metrics = [
        _metric("OT applications", len(genuine_ot), "Excludes REST_DAY_WORK applications."),
        _metric("Requested OT hours", _hours(sum(item.requested_minutes for item in genuine_ot)),
                "Application requests, including pending and rejected requests.", "hours"),
        _metric("Final payable OT hours", payable, "Approved OT only; not evidence of payment.", "hours"),
        _metric("Pending applications", statuses["PENDING"], "Includes rest-day work requiring review."),
    ]
    report.charts = [AnalyticsChart(title="Application status", unit="applications", points=[
        AnalyticsPoint(label=status, value=count) for status, count in sorted(statuses.items())
    ])]
    application_table = AnalyticsTable(
        title="OT and rest-day applications",
        description="Work-date basis. Rest-day requests can include a normal rest-day shift and are not counted as pure OT.",
        columns=[*_employee_columns(), _column("date", "Work date"), _column("type", "Application type"),
                 _column("status", "Status"), _column("requested", "Requested hours", "hours"),
                 _column("approved", "Supervisor hours", "hours"), _column("payable", "Final payable hours", "hours")],
        rows=[AnalyticsRow(id=str(item.id), values={
            **_employee_values(employee), "date": item.attendance_date.isoformat(),
            "type": item.overtime_type, "status": item.status, "requested": _hours(item.requested_minutes),
            "approved": _hours(item.supervisor_approved_minutes) if item.supervisor_approved_minutes is not None else None,
            "payable": _hours(item.final_payable_minutes)
            if item.status == "APPROVED" and item.final_payable_minutes is not None else None,
        }) for item, employee in applications],
    )
    saved = (await session.execute(
        select(GrossPayResultModel, PayrollCutoffModel, EmployeeModel)
        .select_from(CompanyModel)
        .join(PayrollGroupModel, PayrollGroupModel.company_id == CompanyModel.id)
        .join(PayrollCutoffModel, PayrollCutoffModel.payroll_group_id == PayrollGroupModel.id)
        .join(GrossPayRunModel, GrossPayRunModel.cutoff_id == PayrollCutoffModel.id)
        .join(GrossPayResultModel, GrossPayResultModel.run_id == GrossPayRunModel.id)
        .join(EmployeeModel, EmployeeModel.id == GrossPayResultModel.employee_id)
        .where(
            CompanyModel.id == company_id, PayrollCutoffModel.pay_date.between(report.period_start, report.period_end),
            or_(PayrollCutoffModel.locked_at.is_not(None), PayrollCutoffModel.status == "LOCKED"),
            GrossPayRunModel.is_current.is_(True), GrossPayResultModel.status == "READY",
        )
        .order_by(PayrollCutoffModel.pay_date, EmployeeModel.employee_no, GrossPayResultModel.id)
    )).tuples().all()
    report.metrics.append(_metric("Locked payroll results", len(saved),
                                  "Current READY employee results in locked payment-month cutoffs."))
    cost_rows = []
    currency_totals: dict[str, Decimal | None] = {}
    invalid = 0
    for result, cutoff, employee in saved:
        try:
            lines = _EARNING_LINES.validate_python(result.earning_lines)
            codes = [line.component_code for line in lines]
            allowed = {*PAY_COMPONENT_CODES, "MONTHLY_BASE", "UNPAID_TIME_DEDUCTION"}
            if len(set(codes)) != len(codes) or set(codes) - allowed:
                raise ValueError("Duplicate or unknown saved earning component.")
            if result.gross_amount is None or sum((line.amount for line in lines), Decimal(0)) != result.gross_amount:
                raise ValueError("Saved earnings do not reconcile to gross pay.")
        except (ValidationError, ValueError):
            invalid += 1
            amount = None
            minutes = None
            night_minutes = None
        else:
            ot_lines = [line for line in lines if line.component_code.endswith("_OT")]
            amount = sum((line.amount for line in ot_lines), Decimal(0))
            minutes = sum(line.minutes for line in ot_lines if line.component_code != "NIGHT_OT")
            night_minutes = sum(line.minutes for line in ot_lines if line.component_code == "NIGHT_OT")
        currency = result.currency or "Unspecified currency"
        previous = currency_totals.get(currency, Decimal(0))
        currency_totals[currency] = None if previous is None or amount is None else previous + amount
        cost_rows.append(AnalyticsRow(id=str(result.id), values={
            **_employee_values(employee), "cutoff": cutoff.cutoff_code, "pay_date": cutoff.pay_date.isoformat(),
            "currency": currency, "hours": None if minutes is None else _hours(minutes),
            "night_hours": None if night_minutes is None else _hours(night_minutes), "cost": amount,
        }))
    for currency, amount in sorted(currency_totals.items()):
        report.metrics.append(_metric(f"Locked OT cost ({currency})", amount,
                                      "Current READY results in locked cutoffs; payment-month basis.", "money"))
    report.tables = [application_table, AnalyticsTable(
        title="Saved locked OT costs",
        description="Payment-month basis, not work-month basis or proof of remittance. Currency totals are never combined.",
        columns=[*_employee_columns(), _column("cutoff", "Cutoff"), _column("pay_date", "Pay date"),
                 _column("currency", "Currency"), _column("hours", "OT hours", "hours"),
                 _column("night_hours", "Night OT subset hours", "hours"), _column("cost", "Saved OT cost", "money")],
        rows=cost_rows,
    )]
    report.warnings.extend([
        "Applications use dated employee-company assignments; concurrent cross-company assignment dates are excluded. "
        "Application hours and saved payroll costs have different periods and must not be reconciled as the same population.",
        "Saved OT cost includes OT earning lines and NIGHT_OT differential. Night OT hours overlap other OT hours "
        "and are shown separately, never added twice. This report does not calculate new pay or prove payment.",
    ])
    if invalid:
        report.warnings.append(f"{invalid} saved payroll result(s) have invalid earning breakdowns; affected cost totals are incomplete.")
    if missing_payable:
        report.warnings.append("Approved OT applications with missing final payable minutes make the payable-hours total incomplete.")


async def _compensations(
    session, company_id: UUID, start: date, end: date,
) -> dict[tuple[UUID, UUID], list[EmployeeCompensationModel]]:
    models = (await session.scalars(
        select(EmployeeCompensationModel).select_from(CompanyModel)
        .join(PayrollGroupModel, PayrollGroupModel.company_id == CompanyModel.id)
        .join(EmployeeCompensationModel, EmployeeCompensationModel.payroll_group_id == PayrollGroupModel.id)
        .where(
            CompanyModel.id == company_id, EmployeeCompensationModel.is_active.is_(True),
            EmployeeCompensationModel.effective_from <= end,
            or_(EmployeeCompensationModel.effective_to.is_(None), EmployeeCompensationModel.effective_to >= start),
        )
    )).all()
    result: dict[tuple[UUID, UUID], list[EmployeeCompensationModel]] = defaultdict(list)
    for model in models:
        result[model.employee_id, model.payroll_group_id].append(model)
    return result


def _rate_matches(
    compensations: dict[tuple[UUID, UUID], list[EmployeeCompensationModel]],
    employee_id: UUID, group_id: UUID | None, start: date, end: date,
) -> list[EmployeeCompensationModel]:
    if group_id is None:
        return []
    return [
        rate for rate in compensations.get((employee_id, group_id), [])
        if rate.effective_from <= start and (rate.effective_to is None or rate.effective_to >= end)
    ]


async def _completeness(session, company_id: UUID, report: HRAnalyticsReport, assignments: list[Assignment]) -> None:
    roster = _roster(assignments, report.as_of)
    details = (await session.execute(
        select(
            EmployeePersonalDetailsModel.employee_id, EmployeePersonalDetailsModel.sss_no,
            EmployeePersonalDetailsModel.philhealth_no, EmployeePersonalDetailsModel.pagibig_no,
            EmployeePersonalDetailsModel.tin_no,
        ).select_from(CompanyModel)
        .join(EmploymentAssignmentModel, EmploymentAssignmentModel.company_id == CompanyModel.id)
        .join(EmployeePersonalDetailsModel, EmployeePersonalDetailsModel.employee_id == EmploymentAssignmentModel.employee_id)
        .where(CompanyModel.id == company_id, EmploymentAssignmentModel.employee_id.in_(roster))
        .distinct()
    )).all() if roster else []
    identifiers = {row[0]: row[1:] for row in details}
    labels = ("SSS number", "PhilHealth number", "Pag-IBIG number", "TIN")
    buckets: dict[tuple[int, str], set[UUID]] = defaultdict(set)
    for employee_id, numbers in identifiers.items():
        for index, value in enumerate(numbers):
            normalized = re.sub(r"[^A-Za-z0-9]", "", value or "").upper()
            if normalized:
                buckets[index, normalized].add(employee_id)
    rates = await _compensations(session, company_id, report.as_of, report.as_of)
    rows = []
    missing_ids = duplicates = missing_payroll = issue_count = 0
    categories: Counter[str] = Counter()
    for employee_id, matches in roster.items():
        assignment, employee, unit, group = matches[-1]
        issues = []
        if len(matches) > 1:
            issues.append("Overlapping employment assignments")
        if not employee.is_active or employee.record_status != "ACTIVE":
            issues.append("Employee profile disabled/archived with an effective assignment")
        if unit is None:
            issues.append("Missing or cross-company organizational unit")
        if group is None:
            issues.append("Missing or cross-company payroll group")
            missing_payroll += 1
        numbers = identifiers.get(employee_id, (None, None, None, None))
        missing = duplicate = False
        for index, (label, number) in enumerate(zip(labels, numbers)):
            normalized = re.sub(r"[^A-Za-z0-9]", "", number or "").upper()
            if not normalized:
                issues.append(f"Missing {label}")
                missing = True
            elif len(buckets[index, normalized]) > 1:
                issues.append(f"Duplicate {label} within company")
                duplicate = True
        missing_ids += int(missing)
        duplicates += int(duplicate)
        covering = _rate_matches(rates, employee_id, assignment.payroll_group_id, report.as_of, report.as_of)
        if not covering:
            issues.append("No effective compensation for assigned payroll group")
        elif len(covering) > 1:
            issues.append("Overlapping effective compensation")
        elif covering[0].base_rate is None or covering[0].base_rate <= 0 or not covering[0].currency:
            issues.append("Invalid effective compensation")
        categories.update(issues)
        issue_count += len(issues)
        rows.append(AnalyticsRow(id=str(employee_id), values={
            **_employee_values(employee), "department": unit or "Not assigned", "group": group or "Not assigned",
            "status": "Needs review" if issues else "Complete", "issue_count": len(issues),
            "issues": "; ".join(issues) or "No missing fields or duplicate identifiers detected",
        }))
    affected = sum(row.values["status"] == "Needs review" for row in rows)
    report.metrics = [
        _metric("Employees checked", len(roster), f"Effective assignments as of {report.as_of}."),
        _metric("Needs review", affected, "At least one completeness or consistency issue."),
        _metric("Missing government IDs", missing_ids, "Employees missing one or more of the four government identifiers."),
        _metric("Duplicate identifiers", duplicates, "Within-company checks only; ignores spaces and punctuation."),
        _metric("Missing payroll group", missing_payroll, "No valid payroll group belonging to this company."),
    ]
    report.charts = [AnalyticsChart(title="Issues requiring attention", unit="employees affected", points=[
        AnalyticsPoint(label=label, value=count) for label, count in categories.most_common()
    ])]
    report.tables = [AnalyticsTable(
        title="Employee data quality register",
        description="A completeness check, not government number verification. Identifier values are not exported here.",
        columns=[*_employee_columns(), _column("department", "Organizational unit"), _column("group", "Payroll group"),
                 _column("status", "Status"), _column("issue_count", "Issues", "integer"), _column("issues", "Action required")],
        rows=sorted(rows, key=lambda row: str(row.values["employee_no"])), totals={"issue_count": issue_count},
    )]
    report.warnings.append(
        "Profile fields and identifiers reflect their current saved values; there is no historical profile snapshot. "
        "Only assignment and compensation selection are dated. No cross-company identifier comparisons are performed."
    )


async def _pending_requests(session, company_id: UUID, start: date, end: date):
    start_at = datetime.combine(start, time.min, tzinfo=MANILA)
    end_at = datetime.combine(end + timedelta(days=1), time.min, tzinfo=MANILA)
    pending: dict[UUID, list[tuple[date, date, str]]] = defaultdict(list)
    for model, label in ((LeaveApplicationModel, "leave"), (OfficialBusinessRequestModel, "official business")):
        rows = (await session.execute(
            select(model.id, model.employee_id, model.start_at, model.end_at).select_from(CompanyModel)
            .join(EmploymentAssignmentModel, EmploymentAssignmentModel.company_id == CompanyModel.id)
            .join(model, model.employee_id == EmploymentAssignmentModel.employee_id)
            .where(
                CompanyModel.id == company_id, model.status == "PENDING", model.is_active.is_(True),
                model.start_at < end_at, model.end_at > start_at,
                EmploymentAssignmentModel.is_active.is_(True), EmploymentAssignmentModel.status == "ACTIVE",
                EmploymentAssignmentModel.effective_from <= end,
                or_(EmploymentAssignmentModel.effective_to.is_(None), EmploymentAssignmentModel.effective_to >= start),
                or_(EmploymentAssignmentModel.separation_date.is_(None), EmploymentAssignmentModel.separation_date >= start),
            ).distinct()
        )).tuples().all()
        for _, employee_id, first, last in rows:
            # Compare Philippine calendar dates, treating naive stored timestamps as UTC.
            first = first.replace(tzinfo=timezone.utc) if first.tzinfo is None else first
            last = last.replace(tzinfo=timezone.utc) if last.tzinfo is None else last
            pending[employee_id].append((
                first.astimezone(MANILA).date(), (last - timedelta(microseconds=1)).astimezone(MANILA).date(), label,
            ))
    for model, day, label in (
        (OvertimeApplicationModel, OvertimeApplicationModel.attendance_date, "OT"),
        (AttendanceCorrectionModel, AttendanceCorrectionModel.work_date, "attendance correction"),
    ):
        statement = (
            select(model.employee_id, day).select_from(CompanyModel)
            .join(model, _assignment_on_day(model.employee_id, day, company_id))
            .where(CompanyModel.id == company_id, model.status == "PENDING", day.between(start, end))
        )
        if model is OvertimeApplicationModel:
            statement = statement.where(OvertimeApplicationModel.is_active.is_(True))
        for employee_id, work_date in (await session.execute(statement)).tuples().all():
            pending[employee_id].append((work_date, work_date, label))
    return pending


async def _readiness(session, company_id: UUID, report: HRAnalyticsReport) -> None:
    cutoffs = list((await session.scalars(
        select(PayrollCutoffModel).select_from(CompanyModel)
        .join(PayrollGroupModel, PayrollGroupModel.company_id == CompanyModel.id)
        .join(PayrollCutoffModel, PayrollCutoffModel.payroll_group_id == PayrollGroupModel.id)
        .where(CompanyModel.id == company_id, PayrollCutoffModel.is_active.is_(True),
               PayrollCutoffModel.pay_date.between(report.period_start, report.period_end))
        .order_by(PayrollCutoffModel.pay_date, PayrollCutoffModel.cutoff_code)
    )).all())
    report.metrics = [
        _metric("Cutoffs", len(cutoffs), "Active cutoffs whose payment date falls in this month."),
    ]
    table = AnalyticsTable(
        title="Employee-cutoff readiness",
        description="Includes assigned employees with no saved calculations, plus employees already present in saved results.",
        columns=[*_employee_columns(), _column("cutoff", "Cutoff"), _column("pay_date", "Pay date"),
                 _column("status", "Readiness"), _column("issues", "Action required")], rows=[],
    )
    report.tables = [table]
    report.warnings.append(
        "Readiness is a preflight check of saved time/payroll results, effective compensation, attendance finalization "
        "and pending leave/OT/official-business/correction requests. It does not recalculate payroll, verify every "
        "schedule or replace payroll approval. Company transfers require an assignment covering the whole cutoff, "
        "consistent with payroll's compensation validation."
    )
    if not cutoffs:
        report.warnings.append("No active payroll cutoffs have a payment date in the selected month.")
        return
    start = min(cutoff.period_start for cutoff in cutoffs)
    end = max(cutoff.period_end for cutoff in cutoffs)
    assignments = await _assignments(session, company_id, start, end)
    assignments_by_employee: dict[UUID, list[EmploymentAssignmentModel]] = defaultdict(list)
    for assignment, *_ in assignments:
        assignments_by_employee[assignment.employee_id].append(assignment)
    rates = await _compensations(session, company_id, start, end)
    pending = await _pending_requests(session, company_id, start, end)
    cutoff_ids = [cutoff.id for cutoff in cutoffs]
    times = (await session.execute(
        select(EmployeeCutoffResultModel, EmployeeModel)
        .join(EmployeeModel, EmployeeModel.id == EmployeeCutoffResultModel.employee_id)
        .where(EmployeeCutoffResultModel.cutoff_id.in_(cutoff_ids))
    )).tuples().all()
    gross = (await session.execute(
        select(GrossPayResultModel, GrossPayRunModel, EmployeeModel)
        .join(GrossPayRunModel, GrossPayRunModel.id == GrossPayResultModel.run_id)
        .join(EmployeeModel, EmployeeModel.id == GrossPayResultModel.employee_id)
        .where(GrossPayRunModel.cutoff_id.in_(cutoff_ids), GrossPayRunModel.is_current.is_(True))
    )).tuples().all()
    time_by_key = {(time_result.cutoff_id, employee.id): time_result for time_result, employee in times}
    gross_by_key = {(run.cutoff_id, employee.id): (result, run) for result, run, employee in gross}
    saved_employees = {employee.id: employee for _, employee in times}
    saved_employees.update({employee.id: employee for _, _, employee in gross})
    statuses: Counter[str] = Counter()
    for cutoff in cutoffs:
        expected: dict[UUID, EmployeeModel] = {
            a.employee_id: employee for a, employee, _, _ in assignments
            if a.payroll_group_id == cutoff.payroll_group_id
            and _overlaps(a, cutoff.period_start, cutoff.period_end)
        }
        for saved_cutoff, employee_id in time_by_key.keys() | gross_by_key.keys():
            if saved_cutoff == cutoff.id:
                expected[employee_id] = saved_employees[employee_id]
        for employee_id, employee in sorted(expected.items(), key=lambda item: item[1].employee_no):
            key = cutoff.id, employee_id
            issues = []
            covering_assignments = [
                a for a in assignments_by_employee[employee_id]
                if a.payroll_group_id == cutoff.payroll_group_id
                and _covers(a, cutoff.period_start) and _covers(a, cutoff.period_end)
            ]
            if len(covering_assignments) != 1:
                issues.append("No single employment assignment covers the full cutoff")
            compensation = _rate_matches(rates, employee_id, cutoff.payroll_group_id, cutoff.period_start, cutoff.period_end)
            if len(compensation) != 1 or compensation[0].base_rate is None or compensation[0].base_rate <= 0 or not compensation[0].currency:
                issues.append("Missing, invalid or overlapping covering compensation")
            time_result = time_by_key.get(key)
            if time_result is None:
                issues.append("Time results not calculated")
            else:
                if time_result.payroll_status != "READY":
                    issues.append("Time result is not READY")
                if time_result.exception_count:
                    issues.append(f"{time_result.exception_count} time exception(s)")
                if time_result.incomplete_time_source_count:
                    issues.append(f"{time_result.incomplete_time_source_count} incomplete time source(s)")
            payroll = gross_by_key.get(key)
            if payroll is None:
                issues.append("Payroll not calculated")
            else:
                result, run = payroll
                if result.status != "READY":
                    issues.append(f"Payroll HOLD: {result.hold_reason or 'Review saved payroll result'}")
                if time_result is not None and (
                    result.cutoff_result_id != time_result.id
                    or (time_result.calculated_at is not None and run.calculated_at is not None
                        and time_result.calculated_at > run.calculated_at)
                ):
                    issues.append("Payroll is stale; time results changed")
            if cutoff.attendance_finalized_at is None:
                issues.append("Attendance not finalized")
            pending_labels = Counter(
                label for first, last, label in pending[employee_id]
                if first <= cutoff.period_end and last >= cutoff.period_start
                and any(
                    _overlaps(a, max(first, cutoff.period_start), min(last, cutoff.period_end))
                    for a in assignments_by_employee[employee_id]
                    if a.payroll_group_id == cutoff.payroll_group_id
                )
            )
            for label, count in sorted(pending_labels.items()):
                issues.append(f"{count} pending {label} request(s)")
            locked = cutoff.locked_at is not None or cutoff.status == "LOCKED"
            status = "Needs review" if issues else "Locked" if locked else "Ready for review"
            statuses[status] += 1
            table.rows.append(AnalyticsRow(id=f"{cutoff.id}:{employee_id}", values={
                **_employee_values(employee), "cutoff": cutoff.cutoff_code, "pay_date": cutoff.pay_date.isoformat(),
                "status": status, "issues": "; ".join(issues) or "No preflight issues found",
            }))
    report.metrics.extend([
        _metric("Employee-cutoff checks", len(table.rows), "An employee in two cutoffs is checked twice."),
        _metric("Needs review", statuses["Needs review"], "At least one detected preflight issue."),
        _metric("Ready for review", statuses["Ready for review"], "No detected preflight issues; cutoff is not locked."),
        _metric("Locked without issues", statuses["Locked"], "Saved locked results pass these preflight checks."),
    ])
    report.charts = [AnalyticsChart(title="Readiness overview", unit="employee-cutoff checks", points=[
        AnalyticsPoint(label=status, value=count) for status, count in sorted(statuses.items())
    ])]


TITLES: dict[ReportKind, str] = {
    "headcount": "Headcount & Workforce",
    "attendance": "Attendance Trends",
    "overtime": "Overtime & Saved Costs",
    "readiness": "Payroll Readiness",
    "completeness": "Employee Data Completeness",
}
BASES: dict[ReportKind, str] = {
    "headcount": "Effective employment assignments at the as-of date; prior points are reconstructed month ends.",
    "attendance": "Saved VALID attendance on work dates from month start through the as-of date, excluding merged sources.",
    "overtime": "Applications by work date through as-of; saved locked payroll costs by cutoff payment month.",
    "readiness": "Active cutoffs by payment month; checks use their full attendance periods and current saved results.",
    "completeness": "Effective assignments and compensation at as-of, with current saved employee profile and identifier data.",
}


@router.get("/analytics/{report_kind}", response_model=ResponseEnvelope[HRAnalyticsReport])
async def get_hr_analytics(
    report_kind: ReportKind, request: Request, response: Response,
    year: int = Query(..., ge=2000, le=9998), month: int = Query(..., ge=1, le=12),
    refresh: bool = Query(default=False),
    company_id: UUID = Depends(require_hr_report_company),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
    cache: Redis = Depends(get_analytics_cache),
) -> ResponseEnvelope[HRAnalyticsReport]:
    response.headers["Cache-Control"] = "no-store"
    if set(request.query_params) - {"year", "month", "refresh"}:
        raise HTTPException(status_code=422, detail="Only year, month and refresh are accepted. Company comes from your account.")
    first = date(year, month, 1)
    today = datetime.now(MANILA).date()
    if first > today:
        raise HTTPException(status_code=422, detail="Select the current month or an earlier month.")
    last = first.replace(day=monthrange(year, month)[1])
    key = f"hr-analytics:v1:{company_id}:{report_kind}:{year}:{month}:{today}"
    cache_unavailable = False
    async with uow:
        session = uow.session
        if session is None:
            raise RuntimeError("UnitOfWork session is not active.")
        company = await session.scalar(select(CompanyModel).where(
            CompanyModel.id == company_id, CompanyModel.is_active.is_(True), CompanyModel.status == "ACTIVE",
        ))
        if company is None:
            raise HTTPException(status_code=403, detail="Your assigned company is not active.")
        if not refresh:
            try:
                cached = await cache.get(key)
            except RedisError as error:
                logger.warning("HR analytics cache read failed (%s); generating live.", type(error).__name__)
                cache_unavailable = True
            else:
                if cached is not None:
                    try:
                        document = HRAnalyticsReport.model_validate_json(cached)
                    except ValidationError:
                        logger.warning("Invalid HR analytics cache entry; regenerating report.")
                    else:
                        return ResponseEnvelope[HRAnalyticsReport](data=document)
        document = HRAnalyticsReport(
            report=report_kind, title=TITLES[report_kind], company_name=company.legal_name,
            period_start=first, period_end=last, as_of=min(last, today),
            generated_at=datetime.now(timezone.utc), basis=BASES[report_kind],
        )
        if report_kind in ("headcount", "completeness"):
            assignments = await _assignments(session, company_id, _month_offset(first, -5), document.as_of)
            if report_kind == "headcount":
                _headcount(document, assignments)
            else:
                await _completeness(session, company_id, document, assignments)
        elif report_kind == "attendance":
            await _attendance(session, company_id, document)
        elif report_kind == "overtime":
            await _overtime(session, company_id, document)
        else:
            await _readiness(session, company_id, document)
    try:
        await cache.set(key, document.model_dump_json(), ex=CACHE_SECONDS)
    except RedisError as error:
        logger.warning("HR analytics cache write failed (%s).", type(error).__name__)
        cache_unavailable = True
    if cache_unavailable:
        document.warnings.append("The short-term report cache is unavailable. This report was generated directly from saved data.")
    return ResponseEnvelope[HRAnalyticsReport](data=document)
