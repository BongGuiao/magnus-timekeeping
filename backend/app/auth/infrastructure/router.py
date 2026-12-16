from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field
from elasticsearch import AsyncElasticsearch

from app.audit.infrastructure.dependencies import get_audit_es_client
from app.audit.service import log_entity_action
from app.auth.application.use_case import (
    LoginUseCase,
    LoginInputDTO,
    LoginOutputDTO,
    SignUpUseCase,
    SignUpInputDTO,
    SignUpOutputDTO,
    SearchUserByEmployeeCodeUseCase,
    SearchUserByEmployeeCodeInputDTO,
    SearchUserByEmployeeCodeOutputDTO,
)
from app.auth.application.authorization import (
    CurrentAuthorization,
    GetCurrentAuthorizationUseCase,
)
from app.auth.infrastructure.dependencies import (
    get_current_authorization_use_case,
    get_current_user_claims,
    get_login_use_case,
    get_signup_use_case,
    get_search_user_by_employee_code_use_case,
    require_admin_or_kiosk_employee,
    require_role,
)
from app.auth.domain.entities.user import DEFAULT_SIGNUP_ROLE_CODE, Role
from app.attendance.application.clock import ph_today, utc_now
from app.attendance.infrastructure.incentive_eligibility import (
    APPROVE_PERMISSION as INCENTIVE_APPROVE_PERMISSION,
    FEATURE_CODE as INCENTIVE_FEATURE_CODE,
    SUBMIT_PERMISSION as INCENTIVE_SUBMIT_PERMISSION,
    is_user_incentive_entitled,
    user_sees_incentive_feature,
)
from app.core.generics.mapper import ResponseEnvelope
from app.core.generics.uow import GenUnitOfWork, get_unit_of_work
from app.auth.infrastructure.password_router import router as password_router

router = APIRouter(prefix="/auth", tags=["Authentication"])
router.include_router(password_router)

class LoginRequestSchema(BaseModel):
    # Accepts either the account's email address or employee code
    identifier: str = Field(min_length=1)
    password: str

class SignUpRequestSchema(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8)
    employee_code: str = Field(min_length=1)
    # Kept for backward compatibility; the display name now comes from hr.employees.
    employee_name: Optional[str] = None
    role_code: str = Field(default=DEFAULT_SIGNUP_ROLE_CODE, min_length=1, max_length=50)

class TokenResponseSchema(BaseModel):
    access_token: str
    role: str
    role_code: list[str]
    expires_in_hours: int
    token_type: str
    employee_name: str
    must_change_password: bool = False

class UserResponseSchema(BaseModel):
    id: Optional[UUID] = None
    employee_id: Optional[UUID] = None
    email: str
    employee_code: str
    employee_name: str
    role: str
    role_codes: list[str] = []
    account_status: str
    is_active: bool
    photo_reference: str | None = None


class CurrentAuthorizationSchema(BaseModel):
    role_codes: list[str]
    permission_codes: list[str]
    employee_code: str | None = None
    # Optional modules switched on for the user's company; absent modules stay invisible.
    feature_codes: list[str] = []


@router.get(
    "/me/authorization",
    response_model=ResponseEnvelope[CurrentAuthorizationSchema],
)
async def get_my_authorization(
    claims: dict = Depends(get_current_user_claims),
    use_case: GetCurrentAuthorizationUseCase = Depends(get_current_authorization_use_case),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
):
    try:
        user_id = UUID(str(claims["sub"]))
    except (KeyError, TypeError, ValueError) as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid user identity in authentication token.",
        ) from error
    authorization: CurrentAuthorization = await use_case.execute(user_id)
    today = ph_today(utc_now())
    async with uow as active:
        if active.session is None:
            raise RuntimeError("UnitOfWork session is not active.")
        incentive_feature = await user_sees_incentive_feature(active.session, user_id, today)
        entitled = incentive_feature and await is_user_incentive_entitled(active.session, user_id, today)
    hidden = set()
    if not entitled:
        hidden.add(INCENTIVE_SUBMIT_PERMISSION)
    if not incentive_feature:
        hidden.add(INCENTIVE_APPROVE_PERMISSION)
    return ResponseEnvelope(
        status="success",
        data=CurrentAuthorizationSchema(
            role_codes=authorization.role_codes,
            permission_codes=[code for code in authorization.permission_codes if code not in hidden],
            employee_code=authorization.employee_code,
            feature_codes=[INCENTIVE_FEATURE_CODE] if incentive_feature else [],
        ),
    )

@router.post("/login", response_model=ResponseEnvelope[TokenResponseSchema])
async def login(
    request: LoginRequestSchema, 
    use_case: LoginUseCase = Depends(get_login_use_case)
):
    input_dto = LoginInputDTO(identifier=request.identifier, password=request.password)
    # Invoking execute() triggers logger.info, error catching, and calls _execute()
    result: LoginOutputDTO = await use_case.execute(input_dto)

    return ResponseEnvelope[TokenResponseSchema](
        data=TokenResponseSchema(
            access_token=result.access_token,
            token_type=result.token_type,
            expires_in_hours=result.expires_in_hours,
            role=result.role,
            role_code=result.role_code,
            employee_name=result.employee_name,
            must_change_password=result.must_change_password,
        )
    )

@router.post("/signup", response_model=TokenResponseSchema, status_code=status.HTTP_201_CREATED)
async def signup(
    request: SignUpRequestSchema,
    claims: dict = Depends(require_role([Role.ADMIN])),
    use_case: SignUpUseCase = Depends(get_signup_use_case),
    es_client: AsyncElasticsearch | None = Depends(get_audit_es_client),
):
    try:
        actor_id = UUID(str(claims["sub"]))
    except (KeyError, TypeError, ValueError) as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid user identity in authentication token.",
        ) from error

    input_dto = SignUpInputDTO(
        email=request.email,
        password=request.password,
        employee_code=request.employee_code,
        role_code=request.role_code,
        created_by=actor_id,
        updated_by=actor_id,
    )
    result: SignUpOutputDTO = await use_case.execute(input_dto)
    await log_entity_action(
        es_client,
        user_id=actor_id,
        action="CREATE",
        resource="user",
        resource_id=request.employee_code,
        after={
            "email": request.email,
            "employee_code": request.employee_code,
            "employee_name": result.employee_name,
            "role": result.role,
            "role_code": result.role_code,
        },
    )

    return TokenResponseSchema(
        access_token=result.access_token,
        token_type=result.token_type,
        expires_in_hours=result.expires_in_hours,
        role=result.role,
        role_code=result.role_code,
        employee_name=result.employee_name,
        must_change_password=False,
    )

@router.get("/users/search", response_model=ResponseEnvelope[UserResponseSchema])
async def search_user_by_employee_code(
    employee_code: str,
    claims: dict = Depends(require_admin_or_kiosk_employee),
    use_case: SearchUserByEmployeeCodeUseCase = Depends(get_search_user_by_employee_code_use_case),
):
    input_dto = SearchUserByEmployeeCodeInputDTO(employee_code=employee_code.strip())
    user: SearchUserByEmployeeCodeOutputDTO = await use_case.execute(input_dto)

    return ResponseEnvelope[UserResponseSchema](
        data=UserResponseSchema(
            id=user.id,
            employee_id=user.employee_id,
            email=user.email,
            employee_code=user.employee_code,
            employee_name=user.employee_name,
            role=user.role.value,
            role_codes=user.role_codes,
            account_status=user.account_status,
            is_active=user.is_active,
            photo_reference=user.photo_reference,
        )
    )

@router.get("/admin-dashboard")
def admin_dashboard(claims: dict = Depends(require_role([Role.ADMIN]))):
    return {"message": f"Welcome Admin {claims['email']}!"}