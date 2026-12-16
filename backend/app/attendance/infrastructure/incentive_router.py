from datetime import date, datetime
from typing import Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from elasticsearch import AsyncElasticsearch
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import exists, false, select, true

from app.attendance.application.clock import ph_today, utc_now
from app.attendance.domain.worked_minutes import payroll_undertime_minutes
from app.attendance.infrastructure.attendance_merge_queries import not_merged_source
from app.attendance.infrastructure.db_model import AttendanceModel
from app.attendance.infrastructure.incentive_db_model import EarlyOutIncentiveApplicationModel
from app.attendance.infrastructure.incentive_eligibility import (
    APPROVE_PERMISSION,
    NOT_ENTITLED_DETAIL,
    SUBMIT_PERMISSION,
    application_company_uses_incentive,
    incentive_entitled_on,
    is_incentive_entitled,
)
from app.attendance.infrastructure.overtime_repository import current_overtime_cutoff_statement
from app.audit.infrastructure.dependencies import get_audit_es_client
from app.audit.service import log_entity_action
from app.auth.infrastructure.approval_routing import (
    ApprovalRoutingError,
    approval_route_scope,
    assign_org_approval,
)
from app.auth.infrastructure.db_model import UserModel
from app.auth.infrastructure.dependencies import require_approval_permission, require_permission
from app.core.generics.mapper import ResponseEnvelope
from app.core.generics.uow import GenUnitOfWork, get_unit_of_work
from app.core.rejection_reason import rejection_reason_for_decision
from app.filemaintenance.employees.infrastructure.db_model import EmployeeModel
from app.filemaintenance.payroll_cutoffs.application.deadline_policy import (
    CutoffDeadlineError,
    require_attendance_open,
    require_cutoff_open,
)
from app.filemaintenance.payroll_cutoffs.infrastructure.db_model import PayrollCutoffModel

router = APIRouter(prefix="/attendance/early-out-incentives", tags=["Early-Out Incentives"])

MANILA = ZoneInfo("Asia/Manila")
RESOURCE_TYPE = "early_out_incentive"
OPEN_STATUSES = ("PENDING", "APPROVED")


class IncentiveCreateSchema(BaseModel):
    attendance_record_id: UUID
    job_order_reference: str = Field(min_length=1, max_length=100)
    accomplishment_remarks: str = Field(min_length=1, max_length=5000)

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def trim(self) -> "IncentiveCreateSchema":
        self.job_order_reference = self.job_order_reference.strip()
        self.accomplishment_remarks = self.accomplishment_remarks.strip()
        if not self.job_order_reference:
            raise ValueError("job_order_reference cannot be blank.")
        if not self.accomplishment_remarks:
            raise ValueError("accomplishment_remarks cannot be blank.")
        return self


class IncentiveVersionSchema(BaseModel):
    row_version: int = Field(ge=1)

    model_config = ConfigDict(extra="forbid")


class IncentiveDecisionSchema(BaseModel):
    decision: Literal["APPROVED", "REJECTED"]
    row_version: int = Field(ge=1)
    rejection_reason: str | None = None

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def validate_reason(self) -> "IncentiveDecisionSchema":
        self.rejection_reason = rejection_reason_for_decision(self.decision, self.rejection_reason)
        return self


class IncentiveOptionSchema(BaseModel):
    attendance_record_id: UUID
    work_date: date
    expected_clock_in_at: datetime | None
    expected_clock_out_at: datetime | None
    clock_in_at: datetime
    clock_out_at: datetime
    late_minutes: int
    undertime_minutes: int
    total_minutes: int


class IncentiveSchema(BaseModel):
    id: UUID
    application_no: str
    employee_id: UUID
    employee_code: str
    employee_name: str
    attendance_record_id: UUID
    work_date: date
    clock_in_at: datetime | None
    clock_out_at: datetime | None
    late_minutes: int
    undertime_minutes: int
    total_minutes: int
    approved_minutes: int | None
    job_order_reference: str
    accomplishment_remarks: str
    status: str
    rejection_reason: str | None
    approved_at: datetime | None
    row_version: int
    created_at: datetime


def _user_id(claims: dict) -> UUID:
    try:
        return UUID(str(claims["sub"]))
    except (KeyError, TypeError, ValueError) as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User id claim missing or invalid in authentication token.",
        ) from error


def _session(active_uow):
    if active_uow.session is None:
        raise RuntimeError("UnitOfWork session is not active.")
    return active_uow.session


def _employee_name(employee: EmployeeModel) -> str:
    preferred_name = employee.preferred_name.strip() if employee.preferred_name else ""
    return preferred_name or " ".join(
        part
        for part in (employee.first_name, employee.middle_name, employee.last_name, employee.suffix)
        if part
    )


def _reviewer(claims: dict) -> tuple[UUID, bool, UUID | None]:
    actor_id = _user_id(claims)
    is_hr_admin = "HR_ADMIN" in claims.get("role_codes", [])
    try:
        employee_id = UUID(str(claims["employee_id"])) if claims.get("employee_id") else None
    except (TypeError, ValueError) as error:
        raise HTTPException(status_code=403, detail="Invalid employee profile in authentication token.") from error
    if employee_id is None and not is_hr_admin:
        raise HTTPException(status_code=403, detail="This account is not linked to an approver employee profile.")
    return actor_id, is_hr_admin, employee_id


def _reviewer_scope(is_hr_admin: bool, reviewer_employee_id: UUID | None):
    # HR Admin sees every pending incentive; other approvers only those routed to them through the org unit.
    if is_hr_admin:
        scope = true()
    else:
        scope = approval_route_scope(
            RESOURCE_TYPE, EarlyOutIncentiveApplicationModel.id, reviewer_employee_id, false(),
        )
    if reviewer_employee_id is not None:
        scope = scope & (EarlyOutIncentiveApplicationModel.employee_id != reviewer_employee_id)
    return scope & application_company_uses_incentive(
        EarlyOutIncentiveApplicationModel.employee_id, EarlyOutIncentiveApplicationModel.work_date,
    )


async def _employee_for_user(session, user_id: UUID, *, lock: bool = False) -> EmployeeModel:
    statement = (
        select(EmployeeModel)
        .join(UserModel, UserModel.employee_id == EmployeeModel.id)
        .where(
            UserModel.id == user_id,
            EmployeeModel.is_active.is_(True),
            EmployeeModel.record_status == "ACTIVE",
        )
    )
    if lock:
        statement = statement.with_for_update(of=EmployeeModel, key_share=True)
    employee = await session.scalar(statement)
    if employee is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account is not linked to an active employee profile.",
        )
    return employee


def _excused_minutes(record: AttendanceModel) -> tuple[int, int]:
    return max(record.late_minutes, 0), max(payroll_undertime_minutes(record.undertime_minutes, record.punch_metadata), 0)


def _eligible_attendance(employee_id: UUID):
    clock_in = AttendanceModel.corrected_clock_in_at.is_not(None) | AttendanceModel.clock_in_at.is_not(None)
    clock_out = AttendanceModel.corrected_clock_out_at.is_not(None) | AttendanceModel.clock_out_at.is_not(None)
    return (
        select(AttendanceModel)
        .join(UserModel, UserModel.id == AttendanceModel.user_id)
        .where(
            UserModel.employee_id == employee_id,
            AttendanceModel.record_status == "VALID",
            AttendanceModel.is_absent.is_(False),
            AttendanceModel.is_locked.is_(False),
            AttendanceModel.work_type != "REST",
            clock_in,
            clock_out,
            not_merged_source(),
        )
    )


def _no_open_application():
    return ~exists().where(
        EarlyOutIncentiveApplicationModel.attendance_record_id == AttendanceModel.id,
        EarlyOutIncentiveApplicationModel.is_active.is_(True),
        EarlyOutIncentiveApplicationModel.status.in_(OPEN_STATUSES),
    )


async def _outputs(session, rows: list[tuple[EarlyOutIncentiveApplicationModel, EmployeeModel]]) -> list[IncentiveSchema]:
    attendance_ids = {application.attendance_record_id for application, _ in rows}
    attendance = {
        record.id: record
        for record in (
            await session.scalars(select(AttendanceModel).where(AttendanceModel.id.in_(attendance_ids)))
        ).all()
    } if attendance_ids else {}
    outputs = []
    for application, employee in rows:
        record = attendance.get(application.attendance_record_id)
        outputs.append(IncentiveSchema(
            id=application.id,
            application_no=application.application_no,
            employee_id=employee.id,
            employee_code=employee.employee_no,
            employee_name=_employee_name(employee),
            attendance_record_id=application.attendance_record_id,
            work_date=application.work_date,
            clock_in_at=(record.corrected_clock_in_at or record.clock_in_at) if record else None,
            clock_out_at=(record.corrected_clock_out_at or record.clock_out_at) if record else None,
            late_minutes=application.late_minutes,
            undertime_minutes=application.undertime_minutes,
            total_minutes=application.late_minutes + application.undertime_minutes,
            approved_minutes=application.approved_minutes,
            job_order_reference=application.job_order_reference,
            accomplishment_remarks=application.accomplishment_remarks,
            status=application.status,
            rejection_reason=application.rejection_reason,
            approved_at=application.approved_at,
            row_version=application.row_version,
            created_at=application.created_at,
        ))
    return outputs


async def _refresh_output(session, application, employee) -> IncentiveSchema:
    await session.flush()
    await session.refresh(application)
    return (await _outputs(session, [(application, employee)]))[0]


async def _require_open(session, employee_id: UUID, work_date: date, *, stage: str) -> None:
    try:
        await require_attendance_open(session, employee_id, work_date, work_date, stage=stage)
    except CutoffDeadlineError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error


async def _current_filing_cutoff(session, employee_id: UUID, *, lock: bool = False) -> PayrollCutoffModel:
    now = utc_now()
    statement = current_overtime_cutoff_statement(employee_id, ph_today(now))
    if lock:
        statement = statement.with_for_update(of=PayrollCutoffModel)
    cutoff = await session.scalar(statement)
    if cutoff is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No current payroll cutoff is configured for your active payroll assignment. Contact HR.",
        )
    try:
        require_cutoff_open(cutoff, now, stage="FILING")
    except CutoffDeadlineError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    return cutoff


@router.get("/options", response_model=ResponseEnvelope[list[IncentiveOptionSchema]])
async def get_incentive_options(
    claims: dict = Depends(require_permission(SUBMIT_PERMISSION)),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
):
    user_id = _user_id(claims)
    async with uow as active_uow:
        session = _session(active_uow)
        employee = await _employee_for_user(session, user_id)
        cutoff = await _current_filing_cutoff(session, employee.id)
        records = (
            await session.scalars(
                _eligible_attendance(employee.id)
                .where(
                    _no_open_application(),
                    incentive_entitled_on(employee.id, AttendanceModel.work_date),
                    AttendanceModel.work_date >= cutoff.period_start,
                    AttendanceModel.work_date <= cutoff.period_end,
                )
                .order_by(AttendanceModel.work_date.desc())
                .limit(60)
            )
        ).all()
        if not records and not await is_incentive_entitled(session, employee.id, ph_today(utc_now())):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=NOT_ENTITLED_DETAIL)
        options = []
        for record in records:
            late, undertime = _excused_minutes(record)
            if late + undertime <= 0:
                continue
            options.append(IncentiveOptionSchema(
                attendance_record_id=record.id,
                work_date=record.work_date,
                expected_clock_in_at=record.expected_clock_in_at,
                expected_clock_out_at=record.expected_clock_out_at,
                clock_in_at=record.corrected_clock_in_at or record.clock_in_at,
                clock_out_at=record.corrected_clock_out_at or record.clock_out_at,
                late_minutes=late,
                undertime_minutes=undertime,
                total_minutes=late + undertime,
            ))
    return ResponseEnvelope(status="success", data=options)


@router.get("", response_model=ResponseEnvelope[list[IncentiveSchema]])
async def get_my_incentive_applications(
    claims: dict = Depends(require_permission(SUBMIT_PERMISSION)),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
):
    user_id = _user_id(claims)
    async with uow as active_uow:
        session = _session(active_uow)
        employee = await _employee_for_user(session, user_id)
        applications = (
            await session.scalars(
                select(EarlyOutIncentiveApplicationModel)
                .where(
                    EarlyOutIncentiveApplicationModel.employee_id == employee.id,
                    EarlyOutIncentiveApplicationModel.is_active.is_(True),
                )
                .order_by(
                    EarlyOutIncentiveApplicationModel.work_date.desc(),
                    EarlyOutIncentiveApplicationModel.created_at.desc(),
                )
            )
        ).all()
        result = await _outputs(session, [(application, employee) for application in applications])
    return ResponseEnvelope(status="success", data=result)


@router.post("", response_model=ResponseEnvelope[IncentiveSchema], status_code=status.HTTP_201_CREATED)
async def create_incentive_application(
    payload: IncentiveCreateSchema,
    claims: dict = Depends(require_permission(SUBMIT_PERMISSION)),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
    es_client: AsyncElasticsearch | None = Depends(get_audit_es_client),
):
    user_id = _user_id(claims)
    async with uow as active_uow:
        session = _session(active_uow)
        employee = await _employee_for_user(session, user_id, lock=True)
        record = await session.scalar(
            _eligible_attendance(employee.id)
            .where(AttendanceModel.id == payload.attendance_record_id)
            .with_for_update(of=AttendanceModel)
        )
        if record is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Completed, unlocked attendance was not found for your account.",
            )
        if not await is_incentive_entitled(session, employee.id, record.work_date):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=NOT_ENTITLED_DETAIL)
        cutoff = await _current_filing_cutoff(session, employee.id, lock=True)
        if not cutoff.period_start <= record.work_date <= cutoff.period_end:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Incentive applications can only be filed for attendance in your current payroll cutoff.",
            )
        late, undertime = _excused_minutes(record)
        if late + undertime <= 0:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="This attendance has no late or undertime minutes to excuse.",
            )
        duplicate = await session.scalar(
            select(EarlyOutIncentiveApplicationModel.id).where(
                EarlyOutIncentiveApplicationModel.attendance_record_id == record.id,
                EarlyOutIncentiveApplicationModel.is_active.is_(True),
                EarlyOutIncentiveApplicationModel.status.in_(OPEN_STATUSES),
            )
        )
        if duplicate is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This attendance already has a pending or approved incentive application.",
            )
        await _require_open(session, employee.id, record.work_date, stage="FILING")
        application = EarlyOutIncentiveApplicationModel(
            application_no=f"EOI-{record.work_date:%Y%m%d}-{uuid4().hex[:12].upper()}",
            employee_id=employee.id,
            attendance_record_id=record.id,
            work_date=record.work_date,
            late_minutes=late,
            undertime_minutes=undertime,
            job_order_reference=payload.job_order_reference,
            accomplishment_remarks=payload.accomplishment_remarks,
            status="PENDING",
            created_by=user_id,
            updated_by=user_id,
        )
        session.add(application)
        await session.flush()
        try:
            await assign_org_approval(
                session,
                resource_type=RESOURCE_TYPE,
                resource_id=application.id,
                employee_id=employee.id,
                assigned_by=user_id,
                on_date=datetime.now(MANILA).date(),
                permission_code=APPROVE_PERMISSION,
                hold_unresolved=True,
            )
        except ApprovalRoutingError as error:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
        result = await _refresh_output(session, application, employee)

    await log_entity_action(
        es_client, user_id=user_id, action="SUBMIT", resource=RESOURCE_TYPE,
        resource_id=str(result.id), after=result.model_dump(mode="json"),
    )
    return ResponseEnvelope(status="success", data=result)


@router.post("/{application_id}/cancel", response_model=ResponseEnvelope[IncentiveSchema])
async def cancel_incentive_application(
    application_id: UUID,
    payload: IncentiveVersionSchema,
    claims: dict = Depends(require_permission(SUBMIT_PERMISSION)),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
    es_client: AsyncElasticsearch | None = Depends(get_audit_es_client),
):
    user_id = _user_id(claims)
    async with uow as active_uow:
        session = _session(active_uow)
        employee = await _employee_for_user(session, user_id)
        application = await session.scalar(
            select(EarlyOutIncentiveApplicationModel)
            .with_for_update()
            .where(
                EarlyOutIncentiveApplicationModel.id == application_id,
                EarlyOutIncentiveApplicationModel.employee_id == employee.id,
                EarlyOutIncentiveApplicationModel.is_active.is_(True),
            )
        )
        if application is None:
            raise HTTPException(status_code=404, detail="Incentive application was not found for your account.")
        if application.row_version != payload.row_version:
            raise HTTPException(status_code=409, detail="This application was changed by another session. Reload and try again.")
        if application.status != "PENDING":
            raise HTTPException(status_code=409, detail=f"A {application.status.lower()} application cannot be cancelled.")
        await _require_open(session, employee.id, application.work_date, stage="FILING")
        application.status = "CANCELLED"
        application.updated_by = user_id
        application.row_version += 1
        result = await _refresh_output(session, application, employee)

    await log_entity_action(
        es_client, user_id=user_id, action="CANCEL", resource=RESOURCE_TYPE,
        resource_id=str(application_id), before={"status": "PENDING"}, after={"status": result.status},
    )
    return ResponseEnvelope(status="success", data=result)


@router.get("/pending", response_model=ResponseEnvelope[list[IncentiveSchema]])
async def get_pending_incentive_applications(
    claims: dict = Depends(require_approval_permission(APPROVE_PERMISSION, allow_hr_admin=True)),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
):
    _, is_hr_admin, reviewer_employee_id = _reviewer(claims)
    async with uow as active_uow:
        session = _session(active_uow)
        rows = (
            await session.execute(
                select(EarlyOutIncentiveApplicationModel, EmployeeModel)
                .join(EmployeeModel, EmployeeModel.id == EarlyOutIncentiveApplicationModel.employee_id)
                .where(
                    EarlyOutIncentiveApplicationModel.status == "PENDING",
                    EarlyOutIncentiveApplicationModel.is_active.is_(True),
                    EmployeeModel.is_active.is_(True),
                    EmployeeModel.record_status == "ACTIVE",
                    _reviewer_scope(is_hr_admin, reviewer_employee_id),
                )
                .order_by(EarlyOutIncentiveApplicationModel.created_at, EmployeeModel.employee_no)
            )
        ).all()
        result = await _outputs(session, [tuple(row) for row in rows])
    return ResponseEnvelope(status="success", data=result)


@router.post("/{application_id}/decision", response_model=ResponseEnvelope[IncentiveSchema])
async def decide_incentive_application(
    application_id: UUID,
    payload: IncentiveDecisionSchema,
    claims: dict = Depends(require_approval_permission(APPROVE_PERMISSION, allow_hr_admin=True)),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
    es_client: AsyncElasticsearch | None = Depends(get_audit_es_client),
):
    actor_id, is_hr_admin, reviewer_employee_id = _reviewer(claims)
    async with uow as active_uow:
        session = _session(active_uow)
        row = (
            await session.execute(
                select(EarlyOutIncentiveApplicationModel, EmployeeModel)
                .with_for_update(of=EarlyOutIncentiveApplicationModel)
                .join(EmployeeModel, EmployeeModel.id == EarlyOutIncentiveApplicationModel.employee_id)
                .where(
                    EarlyOutIncentiveApplicationModel.id == application_id,
                    EarlyOutIncentiveApplicationModel.status == "PENDING",
                    EarlyOutIncentiveApplicationModel.is_active.is_(True),
                    _reviewer_scope(is_hr_admin, reviewer_employee_id),
                )
            )
        ).first()
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Pending incentive application was not found for your assigned employees.",
            )
        application, employee = row
        if application.row_version != payload.row_version:
            raise HTTPException(status_code=409, detail="This application was changed by another session. Reload and try again.")
        await _require_open(session, employee.id, application.work_date, stage="APPROVAL")
        if payload.decision == "APPROVED":
            record = await session.get(AttendanceModel, application.attendance_record_id)
            if record is None or record.record_status != "VALID" or record.is_locked:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="The attendance for this application is no longer valid or is locked.",
                )
            application.approved_minutes = application.late_minutes + application.undertime_minutes
            application.approved_by_id = actor_id
            application.approved_at = utc_now()
        application.status = payload.decision
        application.rejection_reason = payload.rejection_reason
        application.updated_by = actor_id
        application.row_version += 1
        result = await _refresh_output(session, application, employee)

    await log_entity_action(
        es_client, user_id=actor_id, action=payload.decision, resource=RESOURCE_TYPE,
        resource_id=str(application_id),
        after={"status": result.status, "approved_minutes": result.approved_minutes, "rejection_reason": result.rejection_reason},
    )
    return ResponseEnvelope(status="success", data=result)
