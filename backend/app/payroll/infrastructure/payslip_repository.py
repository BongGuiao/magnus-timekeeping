from uuid import UUID

from sqlalchemy import select

from app.auth.infrastructure.db_model import UserModel
from app.core.generics.uow import GenUnitOfWork
from app.filemaintenance.companies.infrastructure.db_model import CompanyModel
from app.filemaintenance.employees.infrastructure.db_model import (
    EmployeeModel,
    EmployeePersonalDetailsModel,
    EmploymentAssignmentModel,
)
from app.filemaintenance.org_unit.infrastructure.db_model import OrgUnit
from app.filemaintenance.payroll_cutoffs.infrastructure.db_model import PayrollCutoffModel
from app.filemaintenance.payroll_cutoffs.infrastructure.employee_cutoff_result_db_model import (
    EmployeeCutoffResultModel,
)
from app.filemaintenance.payroll_groups.infrastructure.db_model import PayrollGroupModel
from app.payroll.application.payslip import (
    TIME_FIELDS,
    LoanBalance,
    PayslipNotFoundError,
    PayslipSource,
)
from app.payroll.infrastructure.db_model import GrossPayResultModel, GrossPayRunModel
from app.payroll.infrastructure.loan_db_model import EmployeeLoanModel
from app.payroll.infrastructure.repository import _run_entity


def _full_name(employee: EmployeeModel) -> str:
    parts = [employee.first_name, employee.middle_name, employee.last_name, employee.suffix]
    return " ".join(part for part in parts if part)


def available_payslips_query(employee_id: UUID):
    """Approved (locked) cutoffs where the employee has a calculated net pay, newest first."""
    return (
        select(
            PayrollCutoffModel.id,
            PayrollCutoffModel.cutoff_code,
            PayrollCutoffModel.period_start,
            PayrollCutoffModel.period_end,
            PayrollCutoffModel.pay_date,
            GrossPayResultModel.net_amount,
        )
        .join(GrossPayRunModel, GrossPayRunModel.cutoff_id == PayrollCutoffModel.id)
        .join(GrossPayResultModel, GrossPayResultModel.run_id == GrossPayRunModel.id)
        .where(
            PayrollCutoffModel.is_active.is_(True),
            PayrollCutoffModel.locked_at.is_not(None),
            GrossPayRunModel.is_current.is_(True),
            GrossPayResultModel.employee_id == employee_id,
            GrossPayResultModel.net_amount.is_not(None),
        )
        .order_by(PayrollCutoffModel.period_end.desc(), PayrollCutoffModel.pay_date.desc())
    )


class SqlAlchemyPayslipRepository:
    def __init__(self, uow: GenUnitOfWork) -> None:
        self._uow = uow

    async def list_available(self, employee_id: UUID) -> list[dict]:
        async with self._uow as uow:
            rows = (await uow.session.execute(available_payslips_query(employee_id))).all()
        return [
            {
                "cutoff_id": row.id,
                "cutoff_code": row.cutoff_code,
                "period_start": row.period_start,
                "period_end": row.period_end,
                "pay_date": row.pay_date,
                "net_amount": row.net_amount,
            }
            for row in rows
        ]

    async def employee_id_for_user(self, user_id: UUID) -> UUID | None:
        async with self._uow as uow:
            return await uow.session.scalar(
                select(UserModel.employee_id).where(
                    UserModel.id == user_id, UserModel.is_active.is_(True)
                )
            )

    async def load_source(self, cutoff_id: UUID, employee_id: UUID) -> PayslipSource:
        async with self._uow as uow:
            session = uow.session
            cutoff = await session.scalar(
                select(PayrollCutoffModel).where(
                    PayrollCutoffModel.id == cutoff_id,
                    PayrollCutoffModel.is_active.is_(True),
                )
            )
            if cutoff is None:
                raise PayslipNotFoundError("Payroll cutoff not found.")
            run = await session.scalar(
                select(GrossPayRunModel).where(
                    GrossPayRunModel.cutoff_id == cutoff_id,
                    GrossPayRunModel.is_current.is_(True),
                )
            )
            result_model = None
            if run is not None:
                result_model = await session.scalar(
                    select(GrossPayResultModel).where(
                        GrossPayResultModel.run_id == run.id,
                        GrossPayResultModel.employee_id == employee_id,
                    )
                )
            if run is None or result_model is None or result_model.net_amount is None:
                raise PayslipNotFoundError("No calculated net pay exists for this employee and cutoff.")
            result = _run_entity(run, [result_model]).results[0]

            group = await session.get(PayrollGroupModel, cutoff.payroll_group_id)
            company = await session.get(CompanyModel, group.company_id) if group else None
            employee = await session.get(EmployeeModel, employee_id)
            if employee is None:
                raise PayslipNotFoundError("Employee not found.")
            details = await session.scalar(
                select(EmployeePersonalDetailsModel).where(
                    EmployeePersonalDetailsModel.employee_id == employee_id
                )
            )
            assignment = await session.scalar(
                select(EmploymentAssignmentModel)
                .where(
                    EmploymentAssignmentModel.employee_id == employee_id,
                    EmploymentAssignmentModel.is_active.is_(True),
                    EmploymentAssignmentModel.effective_from <= cutoff.period_end,
                    (EmploymentAssignmentModel.effective_to.is_(None))
                    | (EmploymentAssignmentModel.effective_to >= cutoff.period_start),
                )
                .order_by(EmploymentAssignmentModel.effective_from.desc())
                .limit(1)
            )
            department = None
            if assignment is not None and assignment.org_unit_id is not None:
                department = await session.scalar(
                    select(OrgUnit.org_unit_name).where(OrgUnit.id == assignment.org_unit_id)
                )
            time_model = await session.get(EmployeeCutoffResultModel, result.cutoff_result_id)
            time_result = (
                {key: getattr(time_model, key) for key in TIME_FIELDS} if time_model else {}
            )
            loan_ids = [line.loan_id for line in result.benefit_lines if line.loan_id]
            loan_balances: dict[UUID, LoanBalance] = {}
            if loan_ids:
                for loan in (
                    await session.scalars(
                        select(EmployeeLoanModel).where(EmployeeLoanModel.id.in_(loan_ids))
                    )
                ).all():
                    loan_balances[loan.id] = LoanBalance(
                        reference_number=loan.reference_number,
                        outstanding_balance=loan.outstanding_balance,
                    )

            return PayslipSource(
                company_name=(company.trade_name or company.legal_name) if company else "",
                payroll_group_code=group.payroll_group_code if group else "",
                payroll_group_name=group.payroll_group_name if group else "",
                rate_type=group.rate_type if group else "",
                pay_frequency=group.pay_frequency if group else "",
                cutoff_id=cutoff.id,
                cutoff_code=cutoff.cutoff_code,
                period_start=cutoff.period_start,
                period_end=cutoff.period_end,
                pay_date=cutoff.pay_date,
                locked_at=cutoff.locked_at,
                calculated_at=run.calculated_at,
                employee_id=employee.id,
                employee_no=employee.employee_no,
                employee_name=_full_name(employee),
                position=None,
                department=department,
                tin_no=details.tin_no if details else None,
                sss_no=details.sss_no if details else None,
                philhealth_no=details.philhealth_no if details else None,
                pagibig_no=details.pagibig_no if details else None,
                time_result=time_result,
                result=result,
                loan_balances=loan_balances,
            )
