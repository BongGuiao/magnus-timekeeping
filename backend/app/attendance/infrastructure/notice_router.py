from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.attendance.domain.notice_content import response_deadline
from app.attendance.infrastructure.notice_models import NoticeModel
from app.auth.infrastructure.db_model import UserModel
from app.auth.infrastructure.dependencies import get_current_user_claims
from app.core.generics.mapper import ResponseEnvelope
from app.core.generics.uow import GenUnitOfWork, get_unit_of_work

router = APIRouter(prefix="/notices", tags=["Employee Notices"])


class NoticeSummary(BaseModel):
    id: UUID
    module: str
    template_name: str
    issued_at: datetime
    read_at: datetime | None
    received_at: datetime | None
    due_at: datetime | None


class NoticeDetail(NoticeSummary):
    rendered_html: str


async def _actor_employee(
    session: AsyncSession, claims: dict,
) -> tuple[UUID, UUID]:
    try:
        user_id = UUID(str(claims["sub"]))
    except (KeyError, TypeError, ValueError) as error:
        raise HTTPException(status_code=401, detail="Invalid user identity.") from error
    employee_id = await session.scalar(
        select(UserModel.employee_id).where(
            UserModel.id == user_id,
            UserModel.is_active.is_(True),
            UserModel.account_status == "ACTIVE",
        )
    )
    if employee_id is None:
        raise HTTPException(status_code=403, detail="An active employee account is required.")
    return user_id, employee_id


async def _owned_notice(
    session: AsyncSession, notice_id: UUID, employee_id: UUID,
) -> NoticeModel:
    notice = await session.scalar(
        select(NoticeModel).where(
            NoticeModel.id == notice_id,
            NoticeModel.employee_id == employee_id,
        )
    )
    if notice is None:
        raise HTTPException(status_code=404, detail="Notice not found.")
    return notice


@router.get("", response_model=ResponseEnvelope[list[NoticeSummary]])
async def list_notices(
    response: Response,
    claims: dict = Depends(get_current_user_claims),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
):
    async with uow as active:
        if active.session is None:
            raise RuntimeError("UnitOfWork session is not active.")
        _, employee_id = await _actor_employee(active.session, claims)
        rows = (
            await active.session.scalars(
                select(NoticeModel)
                .where(NoticeModel.employee_id == employee_id)
                .order_by(NoticeModel.issued_at.desc(), NoticeModel.id.desc())
            )
        ).all()
        notices = [
            NoticeSummary(
                id=row.id,
                module=row.module,
                template_name=row.template_name,
                issued_at=row.issued_at,
                read_at=row.read_at,
                received_at=row.received_at,
                due_at=row.due_at,
            )
            for row in rows
        ]
    response.headers["Cache-Control"] = "no-store"
    return ResponseEnvelope(status="success", data=notices)


@router.get("/{notice_id}", response_model=ResponseEnvelope[NoticeDetail])
async def get_notice(
    notice_id: UUID,
    response: Response,
    claims: dict = Depends(get_current_user_claims),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
):
    async with uow as active:
        if active.session is None:
            raise RuntimeError("UnitOfWork session is not active.")
        _, employee_id = await _actor_employee(active.session, claims)
        notice = await _owned_notice(active.session, notice_id, employee_id)
        detail = NoticeDetail(
            id=notice.id,
            module=notice.module,
            template_name=notice.template_name,
            issued_at=notice.issued_at,
            read_at=notice.read_at,
            received_at=notice.received_at,
            due_at=notice.due_at,
            rendered_html=notice.rendered_html,
        )
    response.headers["Cache-Control"] = "no-store"
    return ResponseEnvelope(status="success", data=detail)


@router.post("/{notice_id}/read", response_model=ResponseEnvelope[NoticeSummary])
async def mark_notice_read(
    notice_id: UUID,
    response: Response,
    claims: dict = Depends(get_current_user_claims),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
):
    async with uow as active:
        if active.session is None:
            raise RuntimeError("UnitOfWork session is not active.")
        _, employee_id = await _actor_employee(active.session, claims)
        notice = await _owned_notice(active.session, notice_id, employee_id)
        if notice.read_at is None:
            notice.read_at = datetime.now(timezone.utc)
            await active.session.flush()
        result = NoticeSummary(
            id=notice.id,
            module=notice.module,
            template_name=notice.template_name,
            issued_at=notice.issued_at,
            read_at=notice.read_at,
            received_at=notice.received_at,
            due_at=notice.due_at,
        )
    response.headers["Cache-Control"] = "no-store"
    return ResponseEnvelope(status="success", data=result)


@router.post("/{notice_id}/acknowledge", response_model=ResponseEnvelope[NoticeSummary])
async def acknowledge_notice(
    notice_id: UUID,
    response: Response,
    claims: dict = Depends(get_current_user_claims),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
):
    async with uow as active:
        if active.session is None:
            raise RuntimeError("UnitOfWork session is not active.")
        user_id, employee_id = await _actor_employee(active.session, claims)
        notice = await _owned_notice(active.session, notice_id, employee_id)
        if notice.received_at is None:
            received_at = datetime.now(timezone.utc)
            notice.received_at = received_at
            notice.due_at = response_deadline(received_at)
            notice.receipt_method = "MOBILE_APP"
            notice.receipt_recorded_by = user_id
            notice.receipt_recorded_at = received_at
            notice.read_at = notice.read_at or received_at
            await active.session.flush()
        result = NoticeSummary(
            id=notice.id,
            module=notice.module,
            template_name=notice.template_name,
            issued_at=notice.issued_at,
            read_at=notice.read_at,
            received_at=notice.received_at,
            due_at=notice.due_at,
        )
    response.headers["Cache-Control"] = "no-store"
    return ResponseEnvelope(status="success", data=result)
