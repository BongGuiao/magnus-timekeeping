from datetime import date
from uuid import UUID

from sqlalchemy import and_, column, exists, or_, select, table
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.auth.infrastructure.approval_routing import active_assignment_conditions
from app.auth.infrastructure.db_model import UserModel
from app.filemaintenance.employees.infrastructure.db_model import EmploymentAssignmentModel
from app.filemaintenance.operational_groups.infrastructure.db_model import OperationalGroupModel
from app.filemaintenance.roles.infrastructure.db_model import UserRoleModel

SUBMIT_PERMISSION = "incentive.submit_own"
APPROVE_PERMISSION = "incentive.approve_team"
FEATURE_CODE = "early_out_incentive"
NOT_ENTITLED_DETAIL = "Your operational group is not entitled to the Early Time Out Incentive."

# Database-only switch (no UI, deliberately kept off the Company ORM/API):
#   UPDATE core.companies SET early_out_incentive_enabled = true WHERE id = '<company id>';
_companies = table("companies", column("id"), column("early_out_incentive_enabled"), schema="core")


def company_incentive_enabled(company_id: UUID | ColumnElement[UUID]) -> ColumnElement[bool]:
    return exists(
        select(_companies.c.id).where(
            _companies.c.id == company_id,
            _companies.c.early_out_incentive_enabled.is_(True),
        )
    )


async def is_company_incentive_enabled(session: AsyncSession, company_id: UUID) -> bool:
    return bool(await session.scalar(select(company_incentive_enabled(company_id))))


def incentive_entitled_on(
    employee_id: UUID | ColumnElement[UUID],
    on_date: date | ColumnElement[date],
) -> ColumnElement[bool]:
    """Employee's active assignment on the date is in an entitled group of a company using the incentive."""
    assignment = EmploymentAssignmentModel
    group = OperationalGroupModel
    return exists(
        select(assignment.id)
        .join(group, and_(
            group.company_id == assignment.company_id,
            group.operational_group == assignment.operational_group,
        ))
        .where(
            assignment.employee_id == employee_id,
            *active_assignment_conditions(on_date),
            group.early_out_incentive_enabled.is_(True),
            group.is_active.is_(True),
            group.deleted_at.is_(None),
            company_incentive_enabled(assignment.company_id),
        )
    )


async def is_incentive_entitled(session: AsyncSession, employee_id: UUID, on_date: date) -> bool:
    return bool(await session.scalar(select(incentive_entitled_on(employee_id, on_date))))


async def is_user_incentive_entitled(session: AsyncSession, user_id: UUID, on_date: date) -> bool:
    employee_id = await session.scalar(select(UserModel.employee_id).where(UserModel.id == user_id))
    if employee_id is None:
        return False
    return await is_incentive_entitled(session, employee_id, on_date)


def application_company_uses_incentive(
    employee_id: ColumnElement[UUID], work_date: ColumnElement[date],
) -> ColumnElement[bool]:
    """The employee's company on the application work date has the feature switched on."""
    assignment = EmploymentAssignmentModel
    return exists(select(assignment.id).where(
        assignment.employee_id == employee_id,
        *active_assignment_conditions(work_date),
        company_incentive_enabled(assignment.company_id),
    ))


async def user_sees_incentive_feature(session: AsyncSession, user_id: UUID, on_date: date) -> bool:
    """Whether any company the user works in or administers has the feature switched on."""
    assignment = EmploymentAssignmentModel
    employee_company = exists(
        select(assignment.id)
        .join(UserModel, UserModel.employee_id == assignment.employee_id)
        .where(
            UserModel.id == user_id,
            *active_assignment_conditions(on_date),
            company_incentive_enabled(assignment.company_id),
        )
    )
    role_company = exists(
        select(UserRoleModel.id).where(
            UserRoleModel.user_id == user_id,
            UserRoleModel.effective_from <= on_date,
            or_(UserRoleModel.effective_to.is_(None), UserRoleModel.effective_to >= on_date),
            or_(
                company_incentive_enabled(UserRoleModel.company_id),
                and_(
                    UserRoleModel.company_id.is_(None),
                    exists(select(_companies.c.id).where(_companies.c.early_out_incentive_enabled.is_(True))),
                ),
            ),
        )
    )
    return bool(await session.scalar(select(or_(employee_company, role_company))))
