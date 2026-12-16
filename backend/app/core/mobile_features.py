from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.attendance.application.clock import ph_today, utc_now
from app.attendance.infrastructure.incentive_eligibility import is_user_incentive_entitled
from app.auth.infrastructure.dependencies import get_current_user_claims
from app.core.config import settings
from app.core.generics.mapper import ResponseEnvelope
from app.core.generics.uow import GenUnitOfWork, get_unit_of_work

router = APIRouter(prefix="/mobile", tags=["Mobile features"])


class MobileFeatures(BaseModel):
    payslip_enabled: bool
    early_out_incentive_enabled: bool = False


@router.get("/features", response_model=ResponseEnvelope[MobileFeatures])
async def get_mobile_features(
    claims: dict = Depends(get_current_user_claims),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
) -> ResponseEnvelope[MobileFeatures]:
    try:
        user_id = UUID(str(claims["sub"]))
    except (KeyError, TypeError, ValueError) as error:
        raise HTTPException(status_code=401, detail="Invalid user identity.") from error
    async with uow as active:
        if active.session is None:
            raise RuntimeError("UnitOfWork session is not active.")
        incentive_enabled = await is_user_incentive_entitled(active.session, user_id, ph_today(utc_now()))
    return ResponseEnvelope[MobileFeatures](
        data=MobileFeatures(
            payslip_enabled=settings.MOBILE_PAYSLIP_ENABLED,
            early_out_incentive_enabled=incentive_enabled,
        ),
    )
