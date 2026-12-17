from datetime import datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import Depends, HTTPException
from sqlalchemy import or_, select

from app.auth.infrastructure.db_model import RoleModel
from app.auth.infrastructure.dependencies import get_current_user_claims
from app.core.employee_company_scope import get_latest_active_employee_company_id
from app.core.generics.uow import GenUnitOfWork, get_unit_of_work
from app.filemaintenance.roles.infrastructure.db_model import UserRoleModel

MANILA = ZoneInfo("Asia/Manila")


async def require_hr_report_company(
    claims: dict = Depends(get_current_user_claims),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
) -> UUID:
    try:
        user_id = UUID(str(claims["sub"]))
    except (KeyError, TypeError, ValueError) as error:
        raise HTTPException(status_code=401, detail="Invalid user identity.") from error
    today = datetime.now(MANILA).date()
    async with uow:
        if uow.session is None:
            raise RuntimeError("UnitOfWork session is not active.")
        company_id = await get_latest_active_employee_company_id(uow.session, user_id, today)
        if company_id is None:
            raise HTTPException(
                status_code=403,
                detail="No active employee company assignment was found. Contact HR.",
            )
        role_id = await uow.session.scalar(
            select(UserRoleModel.id)
            .join(RoleModel, RoleModel.id == UserRoleModel.role_id)
            .where(
                UserRoleModel.user_id == user_id,
                UserRoleModel.effective_from <= today,
                or_(UserRoleModel.effective_to.is_(None), UserRoleModel.effective_to >= today),
                or_(UserRoleModel.company_id == company_id, UserRoleModel.company_id.is_(None)),
                UserRoleModel.org_unit_id.is_(None),
                RoleModel.role_code == "HR_ADMIN",
                RoleModel.is_active.is_(True),
            )
            .limit(1)
        )
        if role_id is None:
            raise HTTPException(
                status_code=403,
                detail="Only HR Admins for your assigned company can view this report.",
            )
    return company_id
