from datetime import date, datetime, timezone
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import false, func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.attendance.domain.notice_content import response_deadline
from app.attendance.infrastructure.absence_alert_models import AbsenceStreakAlertModel
from app.attendance.infrastructure.absence_alert_router import _actor_id, _hr_alert_access, _visible_alerts
from app.attendance.infrastructure.db_model import AttendanceModel
from app.attendance.infrastructure.notice_models import NoticeModel
from app.auth.infrastructure.approval_routing import (
    ApprovalRoutingError,
    active_org_unit_manager_condition,
    resolve_org_unit_approver,
)
from app.auth.infrastructure.db_model import UserModel
from app.auth.infrastructure.dependencies import get_current_user_claims
from app.core.generics.mapper import ResponseEnvelope
from app.core.generics.uow import GenUnitOfWork, get_unit_of_work
from app.filemaintenance.employees.infrastructure.db_model import EmployeeModel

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


class ReturnToWorkMonitoringItem(BaseModel):
    id: UUID
    employee_no: str
    employee_name: str
    issued_at: datetime
    read_at: datetime | None
    received_at: datetime | None
    compliance_confirmed_at: datetime | None
    can_confirm: bool
    work_date: date | None
    clock_in_at: datetime | None
    clock_out_at: datetime | None


class ComplianceConfirmation(BaseModel):
    compliance_confirmed_at: datetime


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


async def _active_actor_employee_id(session: AsyncSession, user_id: UUID) -> UUID | None:
    user = await session.scalar(select(UserModel).where(
        UserModel.id == user_id,
        UserModel.is_active.is_(True),
        UserModel.account_status == "ACTIVE",
    ))
    if user is None:
        raise HTTPException(status_code=403, detail="Your account is not active.")
    if user.employee_id is None:
        return None
    return await session.scalar(select(EmployeeModel.id).where(
        EmployeeModel.id == user.employee_id,
        EmployeeModel.is_active.is_(True),
        EmployeeModel.record_status == "ACTIVE",
    ))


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
                .where(
                    NoticeModel.employee_id == employee_id,
                    or_(NoticeModel.module != "RETURN_TO_WORK", NoticeModel.compliance_confirmed_at.is_(None)),
                )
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


@router.get("/return-to-work-monitoring", response_model=ResponseEnvelope[list[ReturnToWorkMonitoringItem]])
async def list_return_to_work_monitoring(
    response: Response,
    claims: dict = Depends(get_current_user_claims),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
):
    async with uow as active:
        if active.session is None:
            raise RuntimeError("UnitOfWork session is not active.")
        user_id = _actor_id(claims)
        today = datetime.now(ZoneInfo("Asia/Manila")).date()
        actor_employee_id = await _active_actor_employee_id(active.session, user_id)
        hr_access = _hr_alert_access(user_id, today)
        visibility = or_(
            hr_access,
            active_org_unit_manager_condition(actor_employee_id, today, approval_only=True)
            if actor_employee_id is not None else false(),
        )
        clock_in = func.coalesce(AttendanceModel.corrected_clock_in_at, AttendanceModel.clock_in_at)
        first_attendance = (
            select(
                AttendanceModel.work_date.label("work_date"),
                clock_in.label("clock_in_at"),
                func.coalesce(AttendanceModel.corrected_clock_out_at, AttendanceModel.clock_out_at).label("clock_out_at"),
            )
            .join(UserModel, UserModel.id == AttendanceModel.user_id)
            .where(
                UserModel.employee_id == NoticeModel.employee_id,
                AttendanceModel.record_status == "VALID",
                clock_in > NoticeModel.received_at,
            )
            .order_by(clock_in, AttendanceModel.id)
            .limit(1)
            .correlate(NoticeModel)
            .lateral()
        )
        rows = (await active.session.execute(
            select(
                NoticeModel.id, NoticeModel.employee_id, EmployeeModel.employee_no, EmployeeModel.first_name, EmployeeModel.last_name,
                NoticeModel.issued_at, NoticeModel.read_at, NoticeModel.received_at,
                NoticeModel.compliance_confirmed_at, hr_access.label("can_confirm"),
                first_attendance.c.work_date, first_attendance.c.clock_in_at, first_attendance.c.clock_out_at,
            )
            .join(
                AbsenceStreakAlertModel,
                (AbsenceStreakAlertModel.id == NoticeModel.absence_alert_id)
                & (AbsenceStreakAlertModel.employee_id == NoticeModel.employee_id),
            )
            .join(EmployeeModel, EmployeeModel.id == NoticeModel.employee_id)
            .outerjoin(first_attendance, true())
            .where(NoticeModel.module == "RETURN_TO_WORK", visibility)
            .order_by(NoticeModel.issued_at.desc(), NoticeModel.id.desc())
        )).all()
        if actor_employee_id is not None:
            approvers: dict[UUID, UUID | None] = {}
            for employee_id in {row.employee_id for row in rows if not row.can_confirm}:
                try:
                    approver = await resolve_org_unit_approver(active.session, employee_id, today, None)
                    approvers[employee_id] = approver.employee_id
                except ApprovalRoutingError:
                    approvers[employee_id] = None
            rows = [
                row for row in rows
                if row.can_confirm or approvers.get(row.employee_id) == actor_employee_id
            ]
        result = [
            ReturnToWorkMonitoringItem(
                id=row.id, employee_no=row.employee_no,
                employee_name=" ".join(part for part in (row.first_name, row.last_name) if part),
                issued_at=row.issued_at, read_at=row.read_at, received_at=row.received_at,
                compliance_confirmed_at=row.compliance_confirmed_at, can_confirm=row.can_confirm,
                work_date=row.work_date, clock_in_at=row.clock_in_at, clock_out_at=row.clock_out_at,
            )
            for row in rows
        ]
    response.headers["Cache-Control"] = "no-store"
    return ResponseEnvelope(status="success", data=result)


@router.post(
    "/return-to-work-monitoring/{notice_id}/confirm-compliance",
    response_model=ResponseEnvelope[ComplianceConfirmation],
)
async def confirm_return_to_work_compliance(
    notice_id: UUID,
    response: Response,
    claims: dict = Depends(get_current_user_claims),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
):
    async with uow as active:
        if active.session is None:
            raise RuntimeError("UnitOfWork session is not active.")
        user_id = _actor_id(claims)
        today = datetime.now(ZoneInfo("Asia/Manila")).date()
        await _visible_alerts(active.session, user_id, today, include_own=False)
        notice = await active.session.scalar(
            select(NoticeModel)
            .join(
                AbsenceStreakAlertModel,
                (AbsenceStreakAlertModel.id == NoticeModel.absence_alert_id)
                & (AbsenceStreakAlertModel.employee_id == NoticeModel.employee_id),
            )
            .where(
                NoticeModel.id == notice_id,
                NoticeModel.module == "RETURN_TO_WORK",
                _hr_alert_access(user_id, today),
            )
            .with_for_update(of=NoticeModel)
        )
        if notice is None:
            raise HTTPException(status_code=404, detail="Notice not found.")
        if notice.received_at is None:
            raise HTTPException(status_code=409, detail="The employee must acknowledge the notice first.")
        if notice.compliance_confirmed_at is None:
            notice.compliance_confirmed_at = datetime.now(timezone.utc)
            notice.compliance_confirmed_by = user_id
            await active.session.flush()
        result = ComplianceConfirmation(compliance_confirmed_at=notice.compliance_confirmed_at)
    response.headers["Cache-Control"] = "no-store"
    return ResponseEnvelope(status="success", data=result)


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
