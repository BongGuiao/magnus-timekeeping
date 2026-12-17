from calendar import monthrange
from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError
from sqlalchemy import func, or_, select

from app.core.generics.mapper import ResponseEnvelope
from app.core.generics.uow import GenUnitOfWork, get_unit_of_work
from app.filemaintenance.companies.infrastructure.db_model import CompanyModel
from app.filemaintenance.employees.infrastructure.db_model import EmployeeModel, EmployeePersonalDetailsModel
from app.filemaintenance.payroll_cutoffs.infrastructure.db_model import PayrollCutoffModel
from app.filemaintenance.payroll_groups.infrastructure.db_model import PayrollGroupModel
from app.payroll.infrastructure.hr_report_access import (
    MANILA,
    require_hr_report_company as require_contribution_report_company,
)
from app.payroll.infrastructure.db_model import (
    GrossPayResultModel,
    GrossPayRunModel,
    OffCyclePayrollLineModel,
    OffCyclePayrollRunModel,
)

router = APIRouter(prefix="/payroll/reports", tags=["Payroll reports"])
PROGRAM_FIELDS = {
    "SSS": ("sss_employee", "sss_employer"),
    "PHILHEALTH": ("philhealth_employee", "philhealth_employer"),
    "PAGIBIG": ("pagibig_employee", "pagibig_employer"),
}
AMOUNT_FIELDS = (
    "sss_employee", "sss_employer", "philhealth_employee", "philhealth_employer",
    "pagibig_employee", "pagibig_employer", "withholding_tax",
)


class ContributionAmounts(BaseModel):
    sss_employee: Decimal | None = Decimal(0)
    sss_employer: Decimal | None = Decimal(0)
    philhealth_employee: Decimal | None = Decimal(0)
    philhealth_employer: Decimal | None = Decimal(0)
    pagibig_employee: Decimal | None = Decimal(0)
    pagibig_employer: Decimal | None = Decimal(0)
    withholding_tax: Decimal | None = Decimal(0)


class MonthlyContributionEmployee(ContributionAmounts):
    employee_id: UUID
    employee_no: str
    employee_name: str
    sss_no: str | None
    philhealth_no: str | None
    pagibig_no: str | None
    tin_no: str | None
    warnings: list[str] = Field(default_factory=list)


class ReportPayrollGroup(BaseModel):
    id: UUID
    name: str


class MonthlyContributionReport(BaseModel):
    company_name: str
    year: int
    month: int
    payroll_group_id: UUID | None
    payroll_groups: list[ReportPayrollGroup]
    employees: list[MonthlyContributionEmployee]
    totals: ContributionAmounts


class _SavedContributionLine(BaseModel):
    program_code: Literal["SSS", "PHILHEALTH", "PAGIBIG"]
    employee_amount: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    employer_amount: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    model_config = ConfigDict(allow_inf_nan=False)


_CONTRIBUTION_LINES = TypeAdapter(list[_SavedContributionLine])


def _add_amount(target: ContributionAmounts, field: str, amount: Decimal | None) -> None:
    current: Decimal | None = getattr(target, field)
    setattr(target, field, None if current is None or amount is None else current + amount)


def _add_payroll_result(
    employee: MonthlyContributionEmployee, result: GrossPayResultModel, cutoff_code: str,
) -> None:
    try:
        lines = _CONTRIBUTION_LINES.validate_python(result.contribution_lines)
    except ValidationError:
        lines = []
        employee.warnings.append(f"{cutoff_code}: invalid saved contribution breakdown.")
    codes = [line.program_code for line in lines]
    complete = len(codes) == len(PROGRAM_FIELDS) and set(codes) == set(PROGRAM_FIELDS)
    if not complete:
        employee.warnings.append(f"{cutoff_code}: missing or duplicate contribution programs.")
    elif (
        sum((line.employee_amount for line in lines), Decimal(0)) != result.employee_contributions
        or sum((line.employer_amount for line in lines), Decimal(0)) != result.employer_contributions
    ):
        complete = False
        employee.warnings.append(f"{cutoff_code}: contribution breakdown does not match saved totals.")
    if complete:
        for line in lines:
            employee_field, employer_field = PROGRAM_FIELDS[line.program_code]
            _add_amount(employee, employee_field, line.employee_amount)
            _add_amount(employee, employer_field, line.employer_amount)
    else:
        for fields in PROGRAM_FIELDS.values():
            for field in fields:
                setattr(employee, field, None)
    _add_amount(employee, "withholding_tax", result.withholding_tax)
    if result.withholding_tax is None:
        employee.warnings.append(f"{cutoff_code}: missing saved withholding tax.")


@router.get(
    "/monthly-contributions",
    response_model=ResponseEnvelope[MonthlyContributionReport],
)
async def get_monthly_contributions(
    request: Request,
    response: Response,
    year: int = Query(..., ge=1900, le=9999),
    month: int = Query(..., ge=1, le=12),
    payroll_group_id: UUID | None = Query(default=None),
    company_id: UUID = Depends(require_contribution_report_company),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
) -> ResponseEnvelope[MonthlyContributionReport]:
    if set(request.query_params) - {"year", "month", "payroll_group_id"}:
        raise HTTPException(
            status_code=422,
            detail="Only year, month and payroll_group_id are accepted. Company is determined by your account.",
        )
    first_day = date(year, month, 1)
    last_day = date(year, month, monthrange(year, month)[1])
    async with uow:
        session = uow.session
        if session is None:
            raise RuntimeError("UnitOfWork session is not active.")
        company = await session.scalar(
            select(CompanyModel).where(
                CompanyModel.id == company_id,
                CompanyModel.is_active.is_(True),
                CompanyModel.status == "ACTIVE",
            )
        )
        if company is None:
            raise HTTPException(status_code=403, detail="Your assigned company is not active.")
        groups = list((await session.scalars(
            select(PayrollGroupModel)
            .where(PayrollGroupModel.company_id == company_id)
            .order_by(PayrollGroupModel.payroll_group_name, PayrollGroupModel.id)
        )).all())
        if payroll_group_id is not None and not any(group.id == payroll_group_id for group in groups):
            raise HTTPException(status_code=403, detail="Payroll group is outside your assigned company.")

        identifier_columns = (
            EmployeePersonalDetailsModel.sss_no,
            EmployeePersonalDetailsModel.philhealth_no,
            EmployeePersonalDetailsModel.pagibig_no,
            EmployeePersonalDetailsModel.tin_no,
        )
        regular_query = (
            select(GrossPayResultModel, EmployeeModel, PayrollCutoffModel.cutoff_code, *identifier_columns)
            .select_from(PayrollGroupModel)
            .join(PayrollCutoffModel, PayrollCutoffModel.payroll_group_id == PayrollGroupModel.id)
            .join(GrossPayRunModel, GrossPayRunModel.cutoff_id == PayrollCutoffModel.id)
            .join(GrossPayResultModel, GrossPayResultModel.run_id == GrossPayRunModel.id)
            .join(EmployeeModel, EmployeeModel.id == GrossPayResultModel.employee_id)
            .outerjoin(EmployeePersonalDetailsModel, EmployeePersonalDetailsModel.employee_id == EmployeeModel.id)
            .where(
                PayrollGroupModel.company_id == company_id,
                PayrollCutoffModel.pay_date >= first_day,
                PayrollCutoffModel.pay_date <= last_day,
                or_(
                    PayrollCutoffModel.locked_at.is_not(None),
                    func.upper(PayrollCutoffModel.status) == "LOCKED",
                ),
                GrossPayRunModel.is_current.is_(True),
                GrossPayResultModel.status == "READY",
            )
        )
        off_cycle_query = (
            select(OffCyclePayrollLineModel, EmployeeModel, *identifier_columns)
            .select_from(PayrollGroupModel)
            .join(OffCyclePayrollRunModel, OffCyclePayrollRunModel.payroll_group_id == PayrollGroupModel.id)
            .join(OffCyclePayrollLineModel, OffCyclePayrollLineModel.run_id == OffCyclePayrollRunModel.id)
            .join(EmployeeModel, EmployeeModel.id == OffCyclePayrollLineModel.employee_id)
            .outerjoin(EmployeePersonalDetailsModel, EmployeePersonalDetailsModel.employee_id == EmployeeModel.id)
            .where(
                PayrollGroupModel.company_id == company_id,
                OffCyclePayrollRunModel.company_id == company_id,
                OffCyclePayrollRunModel.status == "PAID",
                OffCyclePayrollRunModel.actual_payment_date >= first_day,
                OffCyclePayrollRunModel.actual_payment_date <= last_day,
            )
        )
        if payroll_group_id is not None:
            regular_query = regular_query.where(PayrollGroupModel.id == payroll_group_id)
            off_cycle_query = off_cycle_query.where(PayrollGroupModel.id == payroll_group_id)

        employees: dict[UUID, MonthlyContributionEmployee] = {}

        def employee_totals(
            employee: EmployeeModel,
            sss_no: str | None,
            philhealth_no: str | None,
            pagibig_no: str | None,
            tin_no: str | None,
        ) -> MonthlyContributionEmployee:
            if employee.id not in employees:
                employees[employee.id] = MonthlyContributionEmployee(
                    employee_id=employee.id,
                    employee_no=employee.employee_no,
                    employee_name=" ".join(
                        part for part in (
                            employee.first_name, employee.middle_name, employee.last_name, employee.suffix,
                        ) if part
                    ),
                    sss_no=(sss_no or "").strip() or None,
                    philhealth_no=(philhealth_no or "").strip() or None,
                    pagibig_no=(pagibig_no or "").strip() or None,
                    tin_no=(tin_no or "").strip() or None,
                )
            return employees[employee.id]

        for result, employee, cutoff_code, sss_no, philhealth_no, pagibig_no, tin_no in (
            await session.execute(regular_query)
        ).all():
            _add_payroll_result(
                employee_totals(employee, sss_no, philhealth_no, pagibig_no, tin_no), result, cutoff_code,
            )
        for line, employee, sss_no, philhealth_no, pagibig_no, tin_no in (
            await session.execute(off_cycle_query)
        ).all():
            _add_amount(
                employee_totals(employee, sss_no, philhealth_no, pagibig_no, tin_no),
                "withholding_tax", line.withholding_tax,
            )

        rows = sorted(employees.values(), key=lambda row: (row.employee_no, str(row.employee_id)))
        totals = ContributionAmounts()
        for employee in rows:
            for field in AMOUNT_FIELDS:
                _add_amount(totals, field, getattr(employee, field))
        report = MonthlyContributionReport(
            company_name=company.legal_name,
            year=year, month=month,
            payroll_group_id=payroll_group_id,
            payroll_groups=[ReportPayrollGroup(id=group.id, name=group.payroll_group_name) for group in groups],
            employees=rows, totals=totals,
        )
    response.headers["Cache-Control"] = "no-store"
    return ResponseEnvelope[MonthlyContributionReport](data=report)
