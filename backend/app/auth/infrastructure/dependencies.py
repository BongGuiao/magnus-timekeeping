from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt

from app.core.generics.uow import get_unit_of_work, GenUnitOfWork
from app.audit.infrastructure.dependencies import get_audit_es_client
from app.auth.application.authorization import GetCurrentAuthorizationUseCase
from app.auth.application.change_password_use_case import ChangePasswordUseCase, LockoutPolicy
from app.auth.application.reset_password_use_case import ResetPasswordToDefaultUseCase
from app.auth.application.use_case import (
    LoginUseCase,
    SearchUserByEmployeeCodeUseCase,
    SignUpUseCase,
)
from app.auth.infrastructure.adapters import Argon2PasswordHasher, ElasticsearchAuditTrail
from app.auth.infrastructure.user_account_repository import SqlAlchemyUserAccountUnitOfWork
from app.core import security as security_service
from app.core.config import settings
from app.auth.domain.entities.user import Role, is_system_admin, resolve_app_role
from app.attendance.infrastructure.clock_policy import (
    AttendanceClockPolicy,
    optional_bearer_scheme,
    resolve_attendance_clock_policy,
)

bearer_scheme = HTTPBearer()

def get_login_use_case(
        uow: GenUnitOfWork = Depends(get_unit_of_work),
        es_client=Depends(get_audit_es_client),
        ) -> LoginUseCase:
    return LoginUseCase(uow, security_service, ElasticsearchAuditTrail(es_client))

def get_signup_use_case(uow: GenUnitOfWork = Depends(get_unit_of_work)) -> SignUpUseCase:
    return SignUpUseCase(uow, security_service)

def get_change_password_use_case(
        uow: GenUnitOfWork = Depends(get_unit_of_work),
        es_client=Depends(get_audit_es_client),
        ) -> ChangePasswordUseCase:
    return ChangePasswordUseCase(
        SqlAlchemyUserAccountUnitOfWork(uow),
        Argon2PasswordHasher(),
        ElasticsearchAuditTrail(es_client),
        LockoutPolicy(settings.AUTH_MAX_FAILED_LOGIN_ATTEMPTS, settings.AUTH_LOCKOUT_MINUTES),
    )

def get_reset_password_use_case(
        uow: GenUnitOfWork = Depends(get_unit_of_work),
        es_client=Depends(get_audit_es_client),
        ) -> ResetPasswordToDefaultUseCase:
    return ResetPasswordToDefaultUseCase(
        SqlAlchemyUserAccountUnitOfWork(uow),
        Argon2PasswordHasher(),
        ElasticsearchAuditTrail(es_client),
    )

def get_search_user_by_employee_code_use_case(
        uow: GenUnitOfWork = Depends(get_unit_of_work)
        ) -> SearchUserByEmployeeCodeUseCase:
    return SearchUserByEmployeeCodeUseCase(uow)

def get_current_authorization_use_case(
        uow: GenUnitOfWork = Depends(get_unit_of_work)
        ) -> GetCurrentAuthorizationUseCase:
    return GetCurrentAuthorizationUseCase(uow)


def require_permission(
    permission_code: str,
    *,
    verify_approval_identity: bool = False,
    allowed_role_codes: tuple[str, ...] = (),
):
    async def permission_checker(
        claims: dict = Depends(get_current_user_claims),
        use_case: GetCurrentAuthorizationUseCase = Depends(get_current_authorization_use_case),
    ) -> dict:
        try:
            user_id = UUID(str(claims["sub"]))
        except (KeyError, TypeError, ValueError) as error:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid user identity in authentication token.",
            ) from error
        authorization = await use_case.execute(user_id)
        role_codes = [role_code.strip().upper() for role_code in authorization.role_codes]
        if (
            permission_code not in authorization.permission_codes
            and not set(role_codes).intersection(allowed_role_codes)
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Permission denied.",
            )
        if verify_approval_identity:
            claimed_employee_id = claims.get("employee_id")
            try:
                token_employee_id = UUID(str(claimed_employee_id)) if claimed_employee_id is not None else None
            except (TypeError, ValueError) as error:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="The session employee profile is invalid. Sign in again.",
                ) from error
            if token_employee_id != authorization.employee_id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Your employee profile changed. Sign in again before reviewing approvals.",
                )
            return {**claims, "role_codes": role_codes, "role": resolve_app_role(role_codes).value}
        return claims

    return permission_checker


def require_approval_permission(permission_code: str, *, allow_hr_admin: bool = False):
    allowed_role_codes = ("HR_ADMIN",) if allow_hr_admin else ()
    return require_permission(
        permission_code,
        verify_approval_identity=True,
        allowed_role_codes=allowed_role_codes,
    )


def require_any_permission(*permission_codes: str):
    if not permission_codes:
        raise ValueError("At least one permission code must be provided.")

    async def permission_checker(
        claims: dict = Depends(get_current_user_claims),
        use_case: GetCurrentAuthorizationUseCase = Depends(get_current_authorization_use_case),
    ) -> dict:
        try:
            user_id = UUID(str(claims["sub"]))
        except (KeyError, TypeError, ValueError) as error:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid user identity in authentication token.",
            ) from error
        authorization = await use_case.execute(user_id)
        if not set(permission_codes).intersection(authorization.permission_codes):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Permission denied.",
            )
        return claims

    return permission_checker


def get_current_user_claims(credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme)) -> dict:
    try:
        return security_service.decode_access_token(credentials.credentials)
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has expired"
        )
    except jwt.PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials"
        )

def require_role(allowed_roles: list[Role]):
    def role_checker(claims: dict = Depends(get_current_user_claims)):
        user_role = claims.get("role")
        if user_role not in [role.value for role in allowed_roles]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Permission denied"
            )
        return claims
    return role_checker


def require_admin_or_kiosk_employee(
    request: Request,
    claims: dict = Depends(get_current_user_claims),
    credentials: HTTPAuthorizationCredentials | None = Depends(optional_bearer_scheme),
) -> dict:
    if claims.get("role") == Role.ADMIN.value:
        return claims

    policy: AttendanceClockPolicy = resolve_attendance_clock_policy(request, credentials)
    if claims.get("role") == Role.USER.value and policy.channel == "kiosk":
        return claims

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Permission denied",
    )


async def require_system_admin(
    claims: dict = Depends(get_current_user_claims),
    use_case: GetCurrentAuthorizationUseCase = Depends(get_current_authorization_use_case),
) -> dict:
    """Allows only users whose currently active roles include SYSTEM_ADMIN (checked against the database)."""
    try:
        user_id = UUID(str(claims["sub"]))
    except (KeyError, TypeError, ValueError) as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid user identity in authentication token.",
        ) from error
    authorization = await use_case.execute(user_id)
    if not is_system_admin(authorization.role_codes):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only system administrators can perform this action.",
        )
    return claims