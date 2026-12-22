from datetime import date, datetime, time, timedelta, timezone
from math import isfinite
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Date, cast, distinct, func, or_, select
from sqlalchemy.orm import aliased, load_only

from app.attendance.application.clock import ph_today, utc_now
from app.attendance.application.offline import OfflineReviewActor
from app.attendance.application.use_case import PH_TIMEZONE
from app.attendance.domain.offline import circle_contains, distance_meters
from app.attendance.infrastructure.offline_gateway import can_review_offline_user
from app.attendance.infrastructure.offline_models import OfflinePermitModel, OfflinePunchEventModel
from app.audit.infrastructure.attendance_router import require_auditor, require_auditor_company
from app.auth.application.authorization import GetCurrentAuthorizationUseCase
from app.auth.infrastructure.db_model import UserModel
from app.auth.infrastructure.dependencies import get_current_authorization_use_case, get_current_user_claims
from app.core.generics.mapper import ResponseEnvelope
from app.core.generics.uow import GenUnitOfWork, get_unit_of_work
from app.filemaintenance.employees.infrastructure.db_model import EmployeeModel, EmploymentAssignmentModel

router = APIRouter(prefix="/attendance/audit/offline", tags=["Offline Attendance Audit"])


def _number(value: object, minimum: float, maximum: float) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not isfinite(value) or not minimum <= value <= maximum:
        return None
    return float(value)


def _location_evidence(row: dict) -> dict:
    latitude = _number(row.pop("latitude", None), -90, 90)
    longitude = _number(row.pop("longitude", None), -180, 180)
    accuracy = _number(row.pop("accuracy_meters", None), 0, float("inf"))
    if accuracy == 0:
        accuracy = None
    snapshots = row.pop("geofence_snapshots", None)
    geofences = []
    if isinstance(snapshots, list):
        for fence in snapshots:
            if not isinstance(fence, dict):
                continue
            shape = fence.get("shape")
            radius = _number(fence.get("radius_meters"), 0, float("inf")) if shape == "CIRCLE" else None
            if radius == 0:
                radius = None
            center_lat = _number(fence.get("latitude"), -90, 90) if shape == "CIRCLE" else None
            center_lon = _number(fence.get("longitude"), -180, 180) if shape == "CIRCLE" else None
            maximum_accuracy = _number(fence.get("maximum_gps_accuracy_meters"), 0, float("inf"))
            if maximum_accuracy == 0:
                maximum_accuracy = None
            distance = (
                distance_meters(latitude, longitude, center_lat, center_lon)
                if latitude is not None and longitude is not None and center_lat is not None and center_lon is not None
                else None
            )
            fits = (
                circle_contains(fence, latitude, longitude, accuracy)
                if distance is not None and radius is not None and accuracy is not None and maximum_accuracy is not None
                else None
            )
            geofences.append({
                "name": fence.get("geofence_name") if isinstance(fence.get("geofence_name"), str) else None,
                "location_type": fence.get("location_type") if isinstance(fence.get("location_type"), str) else None,
                "shape": shape if isinstance(shape, str) else None,
                "radius_meters": radius,
                "distance_meters": round(distance, 2) if distance is not None else None,
                "fits_snapshot": fits,
            })
    return {"latitude": latitude, "longitude": longitude, "accuracy_meters": accuracy, "geofences": geofences}


@router.get("")
async def offline_attendance_audit(
    from_date: date,
    to_date: date,
    scope: Literal["auditor", "hr", "team"],
    state: Literal["all", "pending", "closed", "accepted", "rejected"] = "pending",
    employee_code: str | None = Query(default=None, max_length=30),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    claims: dict = Depends(get_current_user_claims),
    authorization: GetCurrentAuthorizationUseCase = Depends(get_current_authorization_use_case),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
):
    if to_date < from_date or (to_date - from_date).days >= 90 or to_date > ph_today(utc_now()):
        raise HTTPException(422, "Choose a past/current date range of at most 90 days.")
    if employee_code is not None and not employee_code.strip():
        raise HTTPException(422, "Enter an employee code or leave the filter empty.")
    try:
        user_id = UUID(str(claims["sub"]))
    except (KeyError, ValueError, TypeError) as error:
        raise HTTPException(401, "Invalid user identity.") from error

    company_id = None
    reviewer = None
    if scope == "auditor":
        access = await require_auditor(claims, authorization, uow)
        company_id = (await require_auditor_company(access, uow)).id
    else:
        current = await authorization.execute(user_id)
        is_hr = "HR_ADMIN" in {code.strip().upper() for code in current.role_codes}
        if current.employee_id is None or (
            scope == "hr" and not is_hr
        ) or (
            scope == "team" and "attendance.approve_corrections_team" not in current.permission_codes
        ):
            raise HTTPException(403, "This account cannot view offline attendance in the requested scope.")
        reviewer = OfflineReviewActor(user_id, current.employee_id, scope == "hr")

    try:
        start = datetime.combine(from_date, time.min, PH_TIMEZONE).astimezone(timezone.utc)
        end = datetime.combine(to_date + timedelta(days=1), time.min, PH_TIMEZONE).astimezone(timezone.utc)
    except OverflowError as error:
        raise HTTPException(422, "This date range cannot be represented in Philippine time.") from error

    conditions = [OfflinePunchEventModel.captured_at >= start, OfflinePunchEventModel.captured_at < end]
    if state == "pending":
        conditions.extend((OfflinePunchEventModel.status == "NEEDS_REVIEW", OfflinePunchEventModel.reviewed_at.is_(None)))
    elif state == "closed":
        conditions.extend((OfflinePunchEventModel.status == "NEEDS_REVIEW", OfflinePunchEventModel.reviewed_at.is_not(None)))
    elif state != "all":
        conditions.append(OfflinePunchEventModel.status == state.upper())
    if employee_code is not None:
        conditions.append(EmployeeModel.employee_no == employee_code.strip())
    if reviewer is not None:
        conditions.append(OfflinePunchEventModel.user_id != user_id)
    if company_id is not None:
        work_date = cast(func.timezone("Asia/Manila", OfflinePunchEventModel.captured_at), Date)
        assignments = EmploymentAssignmentModel
        company_count = select(func.count(distinct(assignments.company_id))).where(
            assignments.employee_id == UserModel.employee_id,
            assignments.is_active.is_(True),
            assignments.effective_from <= work_date,
            or_(assignments.effective_to.is_(None), assignments.effective_to >= work_date),
            or_(assignments.separation_date.is_(None), assignments.separation_date >= work_date),
        ).correlate(UserModel, OfflinePunchEventModel).scalar_subquery()
        company_match = select(assignments.id).where(
            assignments.employee_id == UserModel.employee_id,
            assignments.company_id == company_id,
            assignments.is_active.is_(True),
            assignments.effective_from <= work_date,
            or_(assignments.effective_to.is_(None), assignments.effective_to >= work_date),
            or_(assignments.separation_date.is_(None), assignments.separation_date >= work_date),
        ).correlate(UserModel, OfflinePunchEventModel).exists()
        conditions.extend((company_count == 1, company_match))

    reviewer_user = aliased(UserModel)
    reviewer_employee = aliased(EmployeeModel)
    async with uow as active:
        session = active.session
        if session is None:
            raise RuntimeError("Offline attendance audit requires an active transaction.")
        if reviewer is not None and not reviewer.organization_wide:
            candidates = (await session.scalars(
                select(UserModel).join(OfflinePunchEventModel, OfflinePunchEventModel.user_id == UserModel.id)
                .outerjoin(EmployeeModel, EmployeeModel.id == UserModel.employee_id)
                .options(load_only(UserModel.id, UserModel.employee_id))
                .where(*conditions).distinct()
            )).all()
            allowed = [
                candidate.id for candidate in candidates
                if await can_review_offline_user(session, reviewer, candidate)
            ]
            conditions.append(OfflinePunchEventModel.user_id.in_(allowed))
        rows = (await session.execute(
            select(
                OfflinePunchEventModel.id.label("event_id"),
                EmployeeModel.employee_no.label("employee_code"),
                OfflinePunchEventModel.payload["action"].astext.label("action"),
                OfflinePunchEventModel.captured_at, OfflinePunchEventModel.received_at,
                OfflinePunchEventModel.status, OfflinePunchEventModel.reason,
                OfflinePunchEventModel.payload["clock_trusted"].as_boolean().label("clock_trusted"),
                OfflinePunchEventModel.payload["latitude"].as_float().label("latitude"),
                OfflinePunchEventModel.payload["longitude"].as_float().label("longitude"),
                OfflinePunchEventModel.payload["accuracy"].as_float().label("accuracy_meters"),
                OfflinePermitModel.snapshot["geofences"].label("geofence_snapshots"),
                OfflinePunchEventModel.attendance_id, OfflinePunchEventModel.reviewed_at,
                reviewer_employee.employee_no.label("reviewer_code"),
                OfflinePunchEventModel.review_notes,
            )
            .join(UserModel, UserModel.id == OfflinePunchEventModel.user_id)
            .outerjoin(OfflinePermitModel, OfflinePermitModel.id == OfflinePunchEventModel.permit_id)
            .outerjoin(EmployeeModel, EmployeeModel.id == UserModel.employee_id)
            .outerjoin(reviewer_user, reviewer_user.id == OfflinePunchEventModel.reviewed_by)
            .outerjoin(reviewer_employee, reviewer_employee.id == reviewer_user.employee_id)
            .where(*conditions)
            .order_by(OfflinePunchEventModel.captured_at.desc(), OfflinePunchEventModel.id.desc())
            .offset(offset).limit(limit + 1)
        )).mappings().all()

    items = []
    for row in rows[:limit]:
        item = dict(row)
        location = _location_evidence(item)
        item["event_id"] = str(item["event_id"])
        item["attendance_id"] = str(item["attendance_id"]) if item["attendance_id"] else None
        item["location"] = location
        items.append(item)
    return ResponseEnvelope(status="success", data={
        "items": items,
        "next_offset": offset + limit if len(rows) > limit else None,
    })
