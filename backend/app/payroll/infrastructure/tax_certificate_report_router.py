from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, or_, select

from app.auth.application.authorization import GetCurrentAuthorizationUseCase
from app.auth.infrastructure.db_model import UserModel
from app.auth.infrastructure.dependencies import (
    get_current_authorization_use_case,
    get_current_user_claims,
)
from app.core.generics.uow import GenUnitOfWork, get_unit_of_work
from app.core.generics.mapper import ResponseEnvelope
from app.filemaintenance.companies.infrastructure.db_model import CompanyModel
from app.filemaintenance.employees.infrastructure.db_model import (
    EmployeeModel,
    EmployeePersonalDetailsModel,
    EmploymentAssignmentModel,
)
from app.filemaintenance.payroll_cutoffs.infrastructure.db_model import PayrollCutoffModel
from app.filemaintenance.payroll_groups.infrastructure.db_model import PayrollGroupModel
from app.payroll.infrastructure.db_model import (
    GrossPayResultModel,
    GrossPayRunModel,
    OffCyclePayrollLineModel,
    OffCyclePayrollRunModel,
    PayrollOpeningYtdBalanceModel,
    PayrollPriorEmployerDeclarationModel,
)

router = APIRouter(prefix="/payroll/reports", tags=["Payroll reports"])


@dataclass(frozen=True)
class TaxCertificateReportActor:
    user_id: UUID
    employee_id: UUID
    dashboard_role_code: str


async def require_tax_certificate_report_access(
    dashboard_role_code: str = Query(...),
    claims: dict = Depends(get_current_user_claims),
    authorization_use_case: GetCurrentAuthorizationUseCase = Depends(
        get_current_authorization_use_case
    ),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
) -> TaxCertificateReportActor:
    if not claims.get("email"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Email claim missing from authentication token.",
        )
    try:
        user_id = UUID(str(claims["sub"]))
    except (KeyError, TypeError, ValueError) as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User id claim missing or invalid in authentication token.",
        ) from error

    authorization = await authorization_use_case.execute(user_id)
    role_codes = {code.strip().upper() for code in authorization.role_codes}
    requested_role = dashboard_role_code.strip().upper()
    if requested_role == "HR_ADMIN":
        if "HR_ADMIN" not in role_codes:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This report requires the HR_ADMIN role and dashboard.",
            )
    elif requested_role == "EMPLOYEE":
        if "EMPLOYEE" not in role_codes:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Employee mode requires an active EMPLOYEE role.",
            )
        if "payroll.read_own" not in authorization.permission_codes:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Employee mode requires payroll.read_own permission.",
            )
    else:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Permission denied.")

    employee_id = authorization.employee_id
    if employee_id is None and requested_role == "EMPLOYEE":
        async with uow as active_uow:
            if active_uow.session is None:
                raise RuntimeError("UnitOfWork session is not active.")
            employee_id = await active_uow.session.scalar(
                select(UserModel.employee_id).where(
                    UserModel.id == user_id,
                    UserModel.is_active.is_(True),
                )
            )
        if employee_id is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="No employee profile is linked to this account.",
            )
    if employee_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="An active employee profile is required for this report.",
        )
    return TaxCertificateReportActor(
        user_id=user_id,
        employee_id=employee_id,
        dashboard_role_code=requested_role,
    )


class TaxCertificateEmployer(BaseModel):
    legal_name: str
    tax_id: str | None
    address: str | None


class TaxCertificateEmployerOption(BaseModel):
    id: UUID
    legal_name: str


class PriorEmployerDeclaration(BaseModel):
    has_prior_employer: bool
    employer_name: str | None = Field(default=None, max_length=255)
    employer_tin: str | None = Field(default=None, max_length=32)
    employer_address: str | None = None
    taxable_compensation: Decimal = Field(default=Decimal(0), ge=0, max_digits=14, decimal_places=2)
    non_taxable_compensation: Decimal = Field(default=Decimal(0), ge=0, max_digits=14, decimal_places=2)
    tax_withheld: Decimal = Field(default=Decimal(0), ge=0, max_digits=14, decimal_places=2)

    @model_validator(mode="after")
    def _normalize(self) -> "PriorEmployerDeclaration":
        if not self.has_prior_employer:
            self.employer_name = self.employer_tin = self.employer_address = None
            self.taxable_compensation = self.non_taxable_compensation = self.tax_withheld = Decimal(0)
            return self
        self.employer_name = (self.employer_name or "").strip() or None
        self.employer_tin = (self.employer_tin or "").strip() or None
        self.employer_address = (self.employer_address or "").strip() or None
        if not self.employer_name or not self.employer_tin:
            raise ValueError("Prior employer name and TIN are required.")
        return self


def _declaration(model: PayrollPriorEmployerDeclarationModel) -> PriorEmployerDeclaration:
    return PriorEmployerDeclaration(
        has_prior_employer=model.has_prior_employer,
        employer_name=model.employer_name,
        employer_tin=model.employer_tin,
        employer_address=model.employer_address,
        taxable_compensation=model.taxable_compensation,
        non_taxable_compensation=model.non_taxable_compensation,
        tax_withheld=model.tax_withheld,
    )


class TaxCertificateEmployee(BaseModel):
    employee_id: UUID
    employee_no: str
    employee_name: str
    tin_no: str | None
    birth_date: date | None
    address: str | None
    gross_compensation: Decimal
    taxable_compensation: Decimal
    exempt_benefits: Decimal
    employee_contributions: Decimal
    tax_withheld: Decimal
    hired_in_tax_year: bool
    prior_employer: PriorEmployerDeclaration | None
    missing_fields: list[str]


class TaxCertificateReport(BaseModel):
    tax_year: int
    employer: TaxCertificateEmployer
    employees: list[TaxCertificateEmployee]


@dataclass
class _EmployeeTaxTotals:
    gross: Decimal = Decimal(0)
    taxable: Decimal = Decimal(0)
    exempt: Decimal = Decimal(0)
    contributions: Decimal = Decimal(0)
    tax: Decimal = Decimal(0)
    payroll_count: int = 0
    incomplete: bool = False


def _address(parts: list[str | None]) -> str | None:
    value = ", ".join(part.strip() for part in parts if part and part.strip())
    return value or None


@router.get(
    "/annual-tax-certificates/companies",
    response_model=ResponseEnvelope[list[TaxCertificateEmployerOption]],
)
async def list_tax_certificate_employers(
    tax_year: int = Query(..., ge=1900, le=9999),
    actor: TaxCertificateReportActor = Depends(require_tax_certificate_report_access),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
) -> ResponseEnvelope[list[TaxCertificateEmployerOption]]:
    async with uow as active_uow:
        session = active_uow.session
        if session is None:
            raise RuntimeError("UnitOfWork session is not active.")
        statement = select(CompanyModel.id, CompanyModel.legal_name)
        if actor.dashboard_role_code == "EMPLOYEE":
            year_start = date(tax_year, 1, 1)
            year_end = date(tax_year, 12, 31)
            statement = (
                statement.join(
                    EmploymentAssignmentModel,
                    EmploymentAssignmentModel.company_id == CompanyModel.id,
                )
                .where(
                    EmploymentAssignmentModel.employee_id == actor.employee_id,
                    EmploymentAssignmentModel.effective_from <= year_end,
                    or_(
                        EmploymentAssignmentModel.effective_to.is_(None),
                        EmploymentAssignmentModel.effective_to >= year_start,
                    ),
                    or_(
                        EmploymentAssignmentModel.separation_date.is_(None),
                        EmploymentAssignmentModel.separation_date >= year_start,
                    ),
                )
                .distinct()
            )
        else:
            statement = statement.where(
                CompanyModel.is_active.is_(True),
                CompanyModel.status == "ACTIVE",
            )
        companies = (
            await session.execute(statement.order_by(CompanyModel.legal_name))
        ).all()
        return ResponseEnvelope[list[TaxCertificateEmployerOption]](
            data=[
                TaxCertificateEmployerOption(id=company_id, legal_name=legal_name)
                for company_id, legal_name in companies
            ]
        )


@router.get(
    "/annual-tax-certificates",
    response_model=ResponseEnvelope[TaxCertificateReport],
)
async def get_annual_tax_certificates(
    company_id: UUID,
    tax_year: int = Query(..., ge=1900, le=9999),
    actor: TaxCertificateReportActor = Depends(require_tax_certificate_report_access),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
) -> ResponseEnvelope[TaxCertificateReport]:
    year_start = date(tax_year, 1, 1)
    year_end = date(tax_year, 12, 31)
    async with uow as active_uow:
        session = active_uow.session
        if session is None:
            raise RuntimeError("UnitOfWork session is not active.")

        company = await session.get(CompanyModel, company_id)
        if company is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Company not found.",
            )

        assignment_query = select(
            EmploymentAssignmentModel.employee_id,
            EmploymentAssignmentModel.hire_date,
        ).where(
            EmploymentAssignmentModel.company_id == company_id,
            EmploymentAssignmentModel.effective_from <= year_end,
            or_(
                EmploymentAssignmentModel.effective_to.is_(None),
                EmploymentAssignmentModel.effective_to >= year_start,
            ),
            or_(
                EmploymentAssignmentModel.separation_date.is_(None),
                EmploymentAssignmentModel.separation_date >= year_start,
            ),
        )
        if actor.dashboard_role_code == "EMPLOYEE":
            assignment_query = assignment_query.where(
                EmploymentAssignmentModel.employee_id == actor.employee_id
            )
        assignment_rows = (await session.execute(assignment_query)).all()
        if actor.dashboard_role_code == "EMPLOYEE" and not assignment_rows:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You can only view your own tax certificate for an employer you worked for.",
            )
        employee_ids: set[UUID] = set()
        hire_dates: dict[UUID, date] = {}
        for employee_id, hire_date in assignment_rows:
            employee_ids.add(employee_id)
            hire_dates[employee_id] = min(hire_dates.get(employee_id, hire_date), hire_date)

        result_rows = {employee_id: _EmployeeTaxTotals() for employee_id in employee_ids}

        if employee_ids:
            gross_rows = (
                await session.execute(
                    select(GrossPayResultModel)
                    .join(GrossPayRunModel, GrossPayRunModel.id == GrossPayResultModel.run_id)
                    .join(PayrollCutoffModel, PayrollCutoffModel.id == GrossPayRunModel.cutoff_id)
                    .join(PayrollGroupModel, PayrollGroupModel.id == PayrollCutoffModel.payroll_group_id)
                    .where(
                        PayrollGroupModel.company_id == company_id,
                        PayrollCutoffModel.pay_date >= year_start,
                        PayrollCutoffModel.pay_date <= year_end,
                        or_(
                            PayrollCutoffModel.locked_at.is_not(None),
                            func.upper(PayrollCutoffModel.status) == "LOCKED",
                        ),
                        GrossPayRunModel.is_current.is_(True),
                        GrossPayResultModel.status == "READY",
                        GrossPayResultModel.employee_id.in_(employee_ids),
                    )
                )
            ).scalars().all()
            for result in gross_rows:
                totals = result_rows[result.employee_id]
                totals.gross += (
                    Decimal(result.gross_amount or 0)
                    + Decimal(result.cash_benefit_amount or 0)
                    + Decimal(result.non_cash_benefit_amount or 0)
                )
                totals.taxable += Decimal(result.taxable_income or 0)
                totals.exempt += Decimal(result.exempt_limited_benefit_amount or 0)
                totals.contributions += Decimal(result.employee_contributions or 0)
                totals.tax += Decimal(result.withholding_tax or 0)
                totals.payroll_count += 1
                if any(
                    value is None
                    for value in (
                        result.gross_amount,
                        result.cash_benefit_amount,
                        result.non_cash_benefit_amount,
                        result.taxable_income,
                        result.exempt_limited_benefit_amount,
                        result.employee_contributions,
                        result.withholding_tax,
                    )
                ):
                    totals.incomplete = True

            off_cycle_rows = (
                await session.execute(
                    select(OffCyclePayrollLineModel)
                    .join(
                        OffCyclePayrollRunModel,
                        OffCyclePayrollRunModel.id == OffCyclePayrollLineModel.run_id,
                    )
                    .where(
                        OffCyclePayrollRunModel.company_id == company_id,
                        OffCyclePayrollRunModel.status == "PAID",
                        OffCyclePayrollRunModel.actual_payment_date >= year_start,
                        OffCyclePayrollRunModel.actual_payment_date <= year_end,
                        OffCyclePayrollLineModel.employee_id.in_(employee_ids),
                    )
                )
            ).scalars().all()
            for line in off_cycle_rows:
                totals = result_rows[line.employee_id]
                totals.gross += Decimal(line.amount)
                totals.taxable += Decimal(line.taxable_amount)
                totals.exempt += Decimal(line.exempt_limited_amount)
                totals.tax += Decimal(line.withholding_tax)
                totals.payroll_count += 1

            superseded_opening_ids = select(
                PayrollOpeningYtdBalanceModel.previous_balance_id
            ).where(
                PayrollOpeningYtdBalanceModel.employee_id.in_(employee_ids),
                PayrollOpeningYtdBalanceModel.tax_year == tax_year,
                PayrollOpeningYtdBalanceModel.previous_balance_id.is_not(None),
            )
            opening_rows = (
                await session.scalars(
                    select(PayrollOpeningYtdBalanceModel).where(
                        PayrollOpeningYtdBalanceModel.employee_id.in_(employee_ids),
                        PayrollOpeningYtdBalanceModel.tax_year == tax_year,
                        PayrollOpeningYtdBalanceModel.id.not_in(superseded_opening_ids),
                    )
                )
            ).all()
            for opening in opening_rows:
                totals = result_rows[opening.employee_id]
                totals.taxable += Decimal(opening.taxable_income)
                totals.exempt += Decimal(opening.exempt_limited_benefits)
                totals.tax += Decimal(opening.tax_withheld)
                if opening.gross_compensation is None or opening.employee_contributions is None:
                    totals.incomplete = True
                else:
                    totals.gross += Decimal(opening.gross_compensation)
                    totals.contributions += Decimal(opening.employee_contributions)

        declarations = {
            declaration.employee_id: declaration
            for declaration in (
                await session.scalars(
                    select(PayrollPriorEmployerDeclarationModel).where(
                        PayrollPriorEmployerDeclarationModel.employee_id.in_(employee_ids),
                        PayrollPriorEmployerDeclarationModel.tax_year == tax_year,
                    )
                )
            ).all()
        } if employee_ids else {}

        employee_rows = (
            await session.execute(
                select(EmployeeModel, EmployeePersonalDetailsModel)
                .outerjoin(
                    EmployeePersonalDetailsModel,
                    EmployeePersonalDetailsModel.employee_id == EmployeeModel.id,
                )
                .where(EmployeeModel.id.in_(employee_ids))
                .order_by(EmployeeModel.employee_no)
            )
        ).all() if employee_ids else []

        employer_address = _address(
            [
                company.address_line1,
                company.address_line2,
                company.barangay,
                company.city,
                company.province,
                company.postal_code,
            ]
        )
        employees: list[TaxCertificateEmployee] = []
        for employee, personal in employee_rows:
            totals = result_rows[employee.id]
            missing: list[str] = []
            if not (personal and personal.tin_no):
                missing.append("Employee TIN")
            if not employee.birth_date:
                missing.append("Employee birth date")
            employee_address = _address(
                [
                    personal.address_line_1 if personal else None,
                    personal.address_line_2 if personal else None,
                    personal.barangay if personal else None,
                    personal.city_municipality if personal else None,
                    personal.province if personal else None,
                    personal.postal_code if personal else None,
                ]
            )
            if not employee_address:
                missing.append("Employee address")
            if not company.tax_id:
                missing.append("Employer TIN")
            if not employer_address:
                missing.append("Employer address")
            if totals.payroll_count == 0:
                missing.append("No completed payroll or paid off-cycle data for this tax year")
            if totals.incomplete:
                missing.append("Payroll has incomplete totals or opening balances without compensation breakdown")
            hired_in_tax_year = hire_dates[employee.id] >= year_start
            declaration = declarations.get(employee.id)
            if hired_in_tax_year and declaration is None:
                missing.append("Prior-employer details or confirmation of no prior employer")
            employees.append(
                TaxCertificateEmployee(
                    employee_id=employee.id,
                    employee_no=employee.employee_no,
                    employee_name=" ".join(
                        part
                        for part in (
                            employee.first_name,
                            employee.middle_name,
                            employee.last_name,
                            employee.suffix,
                        )
                        if part
                    ),
                    tin_no=personal.tin_no if personal else None,
                    birth_date=employee.birth_date,
                    address=employee_address,
                    gross_compensation=totals.gross,
                    taxable_compensation=totals.taxable,
                    exempt_benefits=totals.exempt,
                    employee_contributions=totals.contributions,
                    tax_withheld=totals.tax,
                    hired_in_tax_year=hired_in_tax_year,
                    prior_employer=_declaration(declaration) if declaration else None,
                    missing_fields=missing,
                )
            )

        report = TaxCertificateReport(
            tax_year=tax_year,
            employer=TaxCertificateEmployer(
                legal_name=company.legal_name,
                tax_id=company.tax_id,
                address=employer_address,
            ),
            employees=employees,
        )
        return ResponseEnvelope[TaxCertificateReport](data=report)


@router.put(
    "/annual-tax-certificates/prior-employer",
    response_model=ResponseEnvelope[PriorEmployerDeclaration],
)
async def save_prior_employer_declaration(
    payload: PriorEmployerDeclaration,
    employee_id: UUID,
    tax_year: int = Query(..., ge=1900, le=9999),
    actor: TaxCertificateReportActor = Depends(require_tax_certificate_report_access),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
) -> ResponseEnvelope[PriorEmployerDeclaration]:
    if actor.dashboard_role_code != "HR_ADMIN":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only HR Admin can record prior-employer details.",
        )
    async with uow as active_uow:
        session = active_uow.session
        if session is None:
            raise RuntimeError("UnitOfWork session is not active.")
        if await session.get(EmployeeModel, employee_id) is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Employee not found.")
        declaration = await session.scalar(
            select(PayrollPriorEmployerDeclarationModel).where(
                PayrollPriorEmployerDeclarationModel.employee_id == employee_id,
                PayrollPriorEmployerDeclarationModel.tax_year == tax_year,
            )
        )
        if declaration is None:
            declaration = PayrollPriorEmployerDeclarationModel(
                employee_id=employee_id, tax_year=tax_year
            )
            session.add(declaration)
        for field, value in payload.model_dump().items():
            setattr(declaration, field, value)
        declaration.updated_by = actor.user_id
        declaration.updated_at = func.now()
        await session.flush()
        return ResponseEnvelope[PriorEmployerDeclaration](data=payload)
