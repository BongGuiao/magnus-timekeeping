from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_, select

from app.audit.attendance_patterns import (
    AuditCompany, AttendanceAuditEntry, AttendanceAuditResult, AttendanceIndicator, AttendanceSort,
    annotate_patterns, apply_location_evidence, attributed_company, sort_attendance_entries,
)
from app.audit.reporting import SortDirection, audit_csv_response, philippine_time
from app.attendance.application.clock import ph_today, utc_now
from app.attendance.application.use_case import PH_TIMEZONE
from app.attendance.infrastructure.attendance_merge_queries import not_merged_source
from app.attendance.infrastructure.db_model import AttendanceModel, PunchExceptionModel
from app.auth.application.authorization import GetCurrentAuthorizationUseCase
from app.auth.infrastructure.db_model import RoleModel, UserModel
from app.auth.infrastructure.dependencies import (
    get_current_authorization_use_case, get_current_user_claims,
)
from app.core.employee_company_scope import get_active_employee_company_ids, get_latest_active_employee_company_id
from app.core.generics.mapper import ResponseEnvelope
from app.core.generics.uow import GenUnitOfWork, get_unit_of_work
from app.filemaintenance.companies.infrastructure.db_model import CompanyModel
from app.filemaintenance.employees.infrastructure.db_model import EmployeeModel, EmploymentAssignmentModel
from app.filemaintenance.roles.infrastructure.db_model import UserRoleModel

router = APIRouter(prefix="/attendance/audit", tags=["Attendance Audit"])
MAX_SOURCE_RECORDS = 500


@dataclass(frozen=True)
class AuditorAccess:
    user_id: UUID
    companies: tuple[AuditCompany, ...]


async def require_auditor(
    claims: dict = Depends(get_current_user_claims),
    authorization: GetCurrentAuthorizationUseCase = Depends(get_current_authorization_use_case),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
) -> AuditorAccess:
    try:
        user_id = UUID(str(claims["sub"]))
    except (KeyError, ValueError, TypeError) as error:
        raise HTTPException(401, "Invalid user identity.") from error
    current = await authorization.execute(user_id)
    if "AUDITOR" not in {code.strip().upper() for code in current.role_codes}:
        raise HTTPException(403, "Only users with the active AUDITOR role may view attendance audit evidence.")
    async with uow as active:
        if active.session is None:
            raise RuntimeError("UnitOfWork session is not active.")
        today = ph_today(utc_now())
        company_ids = await get_active_employee_company_ids(active.session, user_id, today)
        auditor_scope = select(UserRoleModel.id).join(RoleModel, RoleModel.id == UserRoleModel.role_id).where(
            UserRoleModel.user_id == user_id,
            RoleModel.role_code == "AUDITOR",
            RoleModel.is_active.is_(True),
            UserRoleModel.effective_from <= today,
            or_(UserRoleModel.effective_to.is_(None), UserRoleModel.effective_to >= today),
            UserRoleModel.org_unit_id.is_(None),
            or_(UserRoleModel.company_id.is_(None), UserRoleModel.company_id == CompanyModel.id),
        ).correlate(CompanyModel).exists()
        companies = (await active.session.scalars(select(CompanyModel).where(
            CompanyModel.id.in_(company_ids), CompanyModel.is_active.is_(True), CompanyModel.status == "ACTIVE",
            auditor_scope,
        ).order_by(CompanyModel.company_code))).all()
    if not companies:
        raise HTTPException(403, "No active company assignment authorizes this auditor to review attendance.")
    return AuditorAccess(user_id, tuple(
        AuditCompany(id=company.id, company_code=company.company_code, legal_name=company.legal_name)
        for company in companies
    ))


@router.get("/companies", response_model=ResponseEnvelope[list[AuditCompany]])
async def list_audit_companies(access: AuditorAccess = Depends(require_auditor)):
    return ResponseEnvelope(status="success", data=list(access.companies))


async def require_auditor_company(
    access: AuditorAccess = Depends(require_auditor),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
) -> AuditCompany:
    async with uow as active:
        if active.session is None:
            raise RuntimeError("UnitOfWork session is not active.")
        company_id = await get_latest_active_employee_company_id(
            active.session, access.user_id, ph_today(utc_now()),
        )
    company = next((company for company in access.companies if company.id == company_id), None)
    if company is None:
        raise HTTPException(403, "Your current employee company is not authorized by an active company-wide AUDITOR role.")
    return company


def _metadata(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _assignment_companies(assignments: list[EmploymentAssignmentModel], work_date: date) -> set[UUID]:
    return {
        assignment.company_id for assignment in assignments
        if assignment.effective_from <= work_date
        and (assignment.effective_to is None or assignment.effective_to >= work_date)
        and (assignment.separation_date is None or assignment.separation_date >= work_date)
    }


@router.get("/patterns", response_model=ResponseEnvelope[AttendanceAuditResult])
async def get_attendance_patterns(
    from_date: date,
    to_date: date,
    employee_code: str = Query(min_length=1, max_length=50),
    company: AuditCompany = Depends(require_auditor_company),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
    sort_by: AttendanceSort = AttendanceSort.TIME,
    sort_direction: SortDirection = SortDirection.ASC,
):
    company_id = company.id
    if to_date < from_date or (to_date - from_date).days >= 90 or to_date > ph_today(utc_now()):
        raise HTTPException(422, "Choose a past/current date range of at most 90 days.")
    employee_code = employee_code.strip()
    if not employee_code:
        raise HTTPException(422, "Enter an employee code.")
    try:
        start = datetime.combine(from_date, time.min, PH_TIMEZONE).astimezone(timezone.utc)
        end = datetime.combine(to_date + timedelta(days=1), time.min, PH_TIMEZONE).astimezone(timezone.utc)
    except OverflowError as error:
        raise HTTPException(422, "This date range cannot be represented in Philippine time.") from error
    async with uow as active:
        session = active.session
        if session is None:
            raise RuntimeError("UnitOfWork session is not active.")
        employee = await session.scalar(select(EmployeeModel).where(
            EmployeeModel.employee_no == employee_code,
        ))
        if employee is None:
            raise HTTPException(404, "Employee was not found in the requested company and period.")
        assignments = list((await session.scalars(select(EmploymentAssignmentModel).where(
            EmploymentAssignmentModel.employee_id == employee.id,
            EmploymentAssignmentModel.is_active.is_(True),
            EmploymentAssignmentModel.effective_from <= to_date,
            or_(EmploymentAssignmentModel.effective_to.is_(None), EmploymentAssignmentModel.effective_to >= from_date),
            or_(EmploymentAssignmentModel.separation_date.is_(None), EmploymentAssignmentModel.separation_date >= from_date),
        ))).all())
        if not any(assignment.company_id == company_id for assignment in assignments):
            raise HTTPException(404, "Employee was not found in the requested company and period.")
        user_ids = select(UserModel.id).where(UserModel.employee_id == employee.id)
        records = (await session.scalars(select(AttendanceModel).where(
            AttendanceModel.user_id.in_(user_ids),
            AttendanceModel.work_date >= from_date, AttendanceModel.work_date <= to_date,
            not_merged_source(),
        ).order_by(AttendanceModel.work_date, AttendanceModel.id).limit(MAX_SOURCE_RECORDS + 1))).all()
        rejections = (await session.scalars(select(PunchExceptionModel).where(
            PunchExceptionModel.requested_user_id.in_(user_ids),
            PunchExceptionModel.attempted_at >= start, PunchExceptionModel.attempted_at < end,
            PunchExceptionModel.punch_action.in_(("CLOCK_IN", "CLOCK_OUT")),
        ).order_by(PunchExceptionModel.attempted_at, PunchExceptionModel.id).limit(MAX_SOURCE_RECORDS + 1))).all()
        if len(records) > MAX_SOURCE_RECORDS or len(rejections) > MAX_SOURCE_RECORDS:
            raise HTTPException(422, "Too many audit records for this period. Narrow the date range.")

        entries: list[AttendanceAuditEntry] = []
        for record in records:
            companies = _assignment_companies(assignments, record.work_date)
            metadata = _metadata(record.punch_metadata)
            for action, timestamp, corrected in (
                ("CLOCK_IN", record.clock_in_at, record.corrected_clock_in_at),
                ("CLOCK_OUT", record.clock_out_at, record.corrected_clock_out_at),
            ):
                event_time = timestamp if timestamp is not None else corrected
                if event_time is None:
                    continue
                action_metadata = _metadata(metadata.get(action.lower())) if timestamp is not None else {}
                if attributed_company(action_metadata, companies) != company_id:
                    continue
                entry = AttendanceAuditEntry(
                    id=f"attendance:{record.id}:{action}", work_date=record.work_date,
                    punched_at=event_time, action=action, outcome="RECORDED",
                    corrected_at=corrected, record_status=record.record_status,
                )
                if timestamp is None:
                    entry.indicators.append(AttendanceIndicator(
                        code="CORRECTION_ONLY", level="info",
                        message="The original punch is missing. This time comes from an attendance correction, "
                                "not an original GPS capture.",
                    ))
                apply_location_evidence(entry, record.id, action_metadata)
                entries.append(entry)
        for rejected in rejections:
            work_date = rejected.attempted_at.astimezone(PH_TIMEZONE).date()
            metadata = _metadata(rejected.punch_metadata)
            if attributed_company(metadata, _assignment_companies(assignments, work_date)) != company_id:
                continue
            entry = AttendanceAuditEntry(
                id=f"rejected:{rejected.id}", work_date=work_date, punched_at=rejected.attempted_at,
                action=rejected.punch_action, outcome="REJECTED", client_channel=rejected.client_channel,
                rule_code=rejected.rule_code, reason=rejected.reason,
            )
            apply_location_evidence(entry, rejected.id, metadata)
            entries.append(entry)
        employee_name = employee.preferred_name or " ".join(
            part for part in (employee.first_name, employee.middle_name, employee.last_name, employee.suffix) if part
        )
    entries = annotate_patterns(entries)
    return ResponseEnvelope(status="success", data=AttendanceAuditResult(
        company_id=company_id, company_code=company.company_code, employee_code=employee_code, employee_name=employee_name,
        from_date=from_date, to_date=to_date,
        recorded_count=sum(entry.outcome == "RECORDED" for entry in entries),
        rejected_count=sum(entry.outcome == "REJECTED" for entry in entries),
        review_count=sum(any(indicator.level == "review" for indicator in entry.indicators) for entry in entries),
        missing_gps_count=sum(entry.latitude is None for entry in entries),
        entries=sort_attendance_entries(entries, sort_by, sort_direction),
    ))


@router.get("/patterns/export")
async def export_attendance_patterns(
    from_date: date,
    to_date: date,
    employee_code: str = Query(min_length=1, max_length=50),
    company: AuditCompany = Depends(require_auditor_company),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
    sort_by: AttendanceSort = AttendanceSort.TIME,
    sort_direction: SortDirection = SortDirection.ASC,
):
    result = (await get_attendance_patterns(
        from_date, to_date, employee_code, company, uow, sort_by, sort_direction,
    )).data
    return audit_csv_response(
        ("Company", "Employee code", "Employee", "Work date", "Time (PHT)", "Action", "Outcome",
         "Record status", "Corrected time (PHT)", "Latitude", "Longitude", "Accuracy (m)",
         "Location", "Channel", "Distance from previous (m)", "Speed (km/h)", "Review indicators", "Rejection reason"),
        (
            (result.company_code, result.employee_code, result.employee_name, entry.work_date,
             philippine_time(entry.punched_at), entry.action, entry.outcome, entry.record_status,
             philippine_time(entry.corrected_at), entry.latitude, entry.longitude, entry.accuracy_meters,
             entry.location_name, entry.client_channel, entry.distance_from_previous_meters,
             entry.speed_from_previous_kmh, "; ".join(flag.message for flag in entry.indicators), entry.reason)
            for entry in result.entries
        ),
        f"attendance-audit-{from_date}-{to_date}.csv",
    )
