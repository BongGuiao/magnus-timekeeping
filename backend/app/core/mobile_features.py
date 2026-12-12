from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.auth.infrastructure.dependencies import get_current_user_claims
from app.core.config import settings
from app.core.generics.mapper import ResponseEnvelope

router = APIRouter(prefix="/mobile", tags=["Mobile features"])


class MobileFeatures(BaseModel):
    payslip_enabled: bool


@router.get(
    "/features",
    response_model=ResponseEnvelope[MobileFeatures],
    dependencies=[Depends(get_current_user_claims)],
)
async def get_mobile_features() -> ResponseEnvelope[MobileFeatures]:
    return ResponseEnvelope[MobileFeatures](
        data=MobileFeatures(payslip_enabled=settings.MOBILE_PAYSLIP_ENABLED),
    )
