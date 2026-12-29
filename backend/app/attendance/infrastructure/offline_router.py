import base64
import binascii
from datetime import datetime, timedelta, timezone
from uuid import UUID
from zoneinfo import ZoneInfo

from anyio import to_thread
from fastapi import APIRouter, Depends, HTTPException, Response
from elasticsearch import AsyncElasticsearch
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select

from app.attendance.application.offline import OfflineReviewActor, PrepareOfflineAttendanceUseCase, SyncOfflineAttendanceUseCase
from app.attendance.domain.offline import OFFLINE_ACTIONS
from app.attendance.infrastructure.offline_gateway import (
    SqlAlchemyOfflineAttendanceGateway, can_review_offline_user, event_result, photo_cipher,
    require_offline_event_access,
)
from app.attendance.infrastructure.http_errors import http_errors
from app.attendance.infrastructure.offline_models import OfflinePunchEventModel
from app.attendance.infrastructure.db_model import AttendanceModel
from app.auth.infrastructure.db_model import UserModel
from app.auth.application.authorization import GetCurrentAuthorizationUseCase
from app.auth.infrastructure.dependencies import get_current_authorization_use_case, get_current_user_claims
from app.audit.infrastructure.dependencies import get_audit_es_client
from app.attendance.infrastructure.overtime_adapters import CeleryRecentAttendanceRefresher, ElasticsearchAuditTrail
from app.core import face_recognition_service
from app.core.generics.mapper import ResponseEnvelope
from app.core.generics.uow import GenUnitOfWork, get_unit_of_work
from app.filemaintenance.devices.application.device_proof import consume_device_challenge
from app.filemaintenance.employees.infrastructure.db_model import EmployeeModel

router = APIRouter(prefix="/offline")


class PrepareSchema(BaseModel):
    device_uuid: str = Field(min_length=1, max_length=200)
    challenge_id: UUID
    signature: str = Field(min_length=86, max_length=86)


class EventSchema(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    event_id: UUID
    user_id: UUID
    device_uuid: str = Field(min_length=1, max_length=200)
    permit_token: str = Field(max_length=4096)
    action: str = Field(max_length=40)
    sequence: int = Field(gt=0)
    captured_at: datetime
    gps_at: datetime
    latitude: float = Field(ge=-90, le=90, allow_inf_nan=False)
    longitude: float = Field(ge=-180, le=180, allow_inf_nan=False)
    accuracy: float = Field(gt=0, allow_inf_nan=False)
    photo_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    previous_at: datetime | None
    clock_trusted: bool


class UploadSchema(BaseModel):
    payload_json: str = Field(max_length=16384)
    signature: str = Field(min_length=86, max_length=86)
    photo_base64: str = Field(min_length=1, max_length=13981016)


def _actor(claims: dict) -> UUID:
    try:
        if not claims.get("employee_id"):
            raise ValueError("Missing employee")
        return UUID(claims["sub"])
    except (ValueError, KeyError, TypeError) as error:
        raise HTTPException(403, "An authenticated employee account is required.") from error


async def get_offline_review_actor(
    claims: dict = Depends(get_current_user_claims),
    authorization_use_case: GetCurrentAuthorizationUseCase = Depends(get_current_authorization_use_case),
) -> OfflineReviewActor:
    try:
        actor_id = UUID(str(claims["sub"]))
    except (ValueError, KeyError, TypeError) as error:
        raise HTTPException(401, "Invalid user identity in authentication token.") from error
    authorization = await authorization_use_case.execute(actor_id)
    is_hr = "HR_ADMIN" in {code.strip().upper() for code in authorization.role_codes}
    if authorization.employee_id is None or (
        not is_hr and "attendance.approve_corrections_team" not in authorization.permission_codes
    ):
        raise HTTPException(403, "HR Admin or org-unit attendance approval access is required.")
    return OfflineReviewActor(actor_id, authorization.employee_id, is_hr)


def _gateway(uow: GenUnitOfWork = Depends(get_unit_of_work)):
    return SqlAlchemyOfflineAttendanceGateway(uow, face_recognition_service)


@router.post("/prepare")
async def prepare_offline(
    payload: PrepareSchema, claims: dict = Depends(get_current_user_claims),
    gateway: SqlAlchemyOfflineAttendanceGateway = Depends(_gateway),
):
    actor = _actor(claims)
    proof = await consume_device_challenge(
        get_unit_of_work(), actor, payload.challenge_id, "CLOCK", payload.signature,
    )
    if proof["device_uuid"] != payload.device_uuid or proof["platform"] not in ("ANDROID", "IOS"):
        raise HTTPException(403, "Offline authorization requires this approved native device.")
    result = await PrepareOfflineAttendanceUseCase(gateway).execute(actor, payload.device_uuid)
    return ResponseEnvelope(data=result)


@router.post("/sync")
async def sync_offline(
    upload: UploadSchema,
    claims: dict = Depends(get_current_user_claims),
    gateway: SqlAlchemyOfflineAttendanceGateway = Depends(_gateway),
    es_client: AsyncElasticsearch | None = Depends(get_audit_es_client),
):
    try:
        payload = EventSchema.model_validate_json(upload.payload_json)
    except ValidationError as error:
        raise HTTPException(422, "Invalid offline event shape or GPS evidence.") from error
    if payload.action not in OFFLINE_ACTIONS:
        raise HTTPException(422, "Unknown offline attendance action.")
    try:
        image = base64.b64decode(upload.photo_base64, validate=True)
    except binascii.Error as error:
        raise HTTPException(422, "Invalid offline photo encoding.") from error
    if not image or len(image) > 10 * 1024 * 1024:
        raise HTTPException(413, "Offline photo must contain 1 byte to 10 MB.")
    result = await SyncOfflineAttendanceUseCase(gateway, CeleryRecentAttendanceRefresher(), ElasticsearchAuditTrail(es_client)).execute(
        _actor(claims), upload.payload_json, upload.signature, image,
    )
    return ResponseEnvelope(data=result)


@router.get("/events")
async def list_offline_events(
    review: bool = False, limit: int = 50, offset: int = 0,
    claims: dict = Depends(get_current_user_claims), uow: GenUnitOfWork = Depends(get_unit_of_work),
    authorization_use_case: GetCurrentAuthorizationUseCase = Depends(get_current_authorization_use_case),
    employee_code: str | None = None,
):
    reviewer = await get_offline_review_actor(claims, authorization_use_case) if review else None
    actor = reviewer.user_id if reviewer else _actor(claims)
    async with uow:
        if uow.session is None:
            raise RuntimeError("Offline review requires an active transaction.")
        if review:
            if reviewer is None:
                raise RuntimeError("Offline review requires a reviewer.")
            allowed_user_ids = None
            if not reviewer.organization_wide:
                candidates = (await uow.session.scalars(
                    select(UserModel).join(OfflinePunchEventModel, OfflinePunchEventModel.user_id == UserModel.id)
                    .where(OfflinePunchEventModel.status == "NEEDS_REVIEW",
                           OfflinePunchEventModel.reviewed_at.is_(None)).distinct()
                )).all()
                allowed_user_ids = [
                    user.id for user in candidates
                    if await can_review_offline_user(uow.session, reviewer, user)
                ]
            review_statement = (
                select(OfflinePunchEventModel, EmployeeModel.employee_no)
                .outerjoin(UserModel, UserModel.id == OfflinePunchEventModel.user_id)
                .outerjoin(EmployeeModel, EmployeeModel.id == UserModel.employee_id)
                .where(OfflinePunchEventModel.status == "NEEDS_REVIEW",
                       OfflinePunchEventModel.reviewed_at.is_(None),
                       OfflinePunchEventModel.user_id != actor)
                .order_by(
                    EmployeeModel.employee_no.asc().nulls_last(),
                    OfflinePunchEventModel.captured_at.asc(),
                    OfflinePunchEventModel.sequence.asc(),
                    OfflinePunchEventModel.received_at.asc(),
                )
                .limit(min(max(limit, 1), 100)).offset(max(offset, 0))
            )
            if allowed_user_ids is not None:
                review_statement = review_statement.where(OfflinePunchEventModel.user_id.in_(allowed_user_ids))
            if employee_code and employee_code.strip():
                review_statement = review_statement.where(
                    EmployeeModel.employee_no.ilike(f"%{employee_code.strip()}%")
                )
            events = (await uow.session.execute(review_statement)).all()
        else:
            own_statement = (
                select(OfflinePunchEventModel)
                .where(OfflinePunchEventModel.user_id == actor)
                .order_by(OfflinePunchEventModel.received_at.desc())
                .limit(min(max(limit, 1), 100)).offset(max(offset, 0))
            )
            own_events = (await uow.session.scalars(own_statement)).all()
            events = [(event, None) for event in own_events]
        return ResponseEnvelope(data=[{
            **event_result(event), "user_id": str(event.user_id), "action": event.payload["action"],
            "sequence": event.sequence,
            **({"employee_code": employee_code} if review else {}),
            **({"clock_trusted": event.payload.get("clock_trusted") is True} if review else {}),
            "payload": {key: event.payload.get(key) for key in (
                "device_uuid", "latitude", "longitude", "accuracy", "gps_at", "clock_trusted",
            )}, "review_notes": event.review_notes,
        } for event, employee_code in events])


class ReviewSchema(BaseModel):
    notes: str = Field(min_length=1, max_length=2000)


class ApproveSchema(ReviewSchema):
    capture_time_confirmed: bool


@router.post("/events/{event_id}/approve")
async def approve_offline_event(
    event_id: UUID, payload: ApproveSchema,
    actor: OfflineReviewActor = Depends(get_offline_review_actor),
    gateway: SqlAlchemyOfflineAttendanceGateway = Depends(_gateway),
    es_client: AsyncElasticsearch | None = Depends(get_audit_es_client),
):
    if not payload.capture_time_confirmed:
        raise HTTPException(422, "Confirm the original captured time before applying this punch.")
    with http_errors():
        result = await gateway.approve(event_id, actor, payload.notes)
    await to_thread.run_sync(CeleryRecentAttendanceRefresher().request_refresh, UUID(result["user_id"]))
    await ElasticsearchAuditTrail(es_client).record(
        user_id=actor.user_id, action="APPROVE", resource="offline_attendance",
        resource_id=str(event_id), after=result,
    )
    return ResponseEnvelope(data=result)


@router.post("/events/{event_id}/review")
async def review_offline_event(
    event_id: UUID, payload: ReviewSchema, actor: OfflineReviewActor = Depends(get_offline_review_actor),
):
    raise HTTPException(409, "This review action is no longer available. Refresh the page and choose approve or disapprove.")


@router.post("/events/{event_id}/disapprove")
async def disapprove_offline_event(
    event_id: UUID, payload: ReviewSchema, actor: OfflineReviewActor = Depends(get_offline_review_actor),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
):
    if not payload.notes.strip():
        raise HTTPException(422, "A reason for disapproval is required.")
    async with uow:
        if uow.session is None:
            raise RuntimeError("Offline review requires an active transaction.")
        event = await uow.session.scalar(select(OfflinePunchEventModel)
                                         .where(OfflinePunchEventModel.id == event_id).with_for_update())
        if event is None:
            raise HTTPException(404, "Offline event not found.")
        with http_errors():
            await require_offline_event_access(uow.session, actor, event)
        if event.status != "NEEDS_REVIEW" or event.reviewed_at:
            raise HTTPException(409, "This event does not require review.")
        if event.attendance_id is not None:
            raise HTTPException(409, "This event is already linked to attendance. Refresh the page.")
        event.status = "REJECTED"
        event.reviewed_by, event.reviewed_at = actor.user_id, datetime.now(timezone.utc)
        event.review_notes = payload.notes.strip()
        event.encrypted_photo = None
        return ResponseEnvelope(data=event_result(event))


@router.get("/events/{event_id}/photo")
async def offline_event_photo(
    event_id: UUID, actor: OfflineReviewActor = Depends(get_offline_review_actor),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
):
    async with uow:
        if uow.session is None:
            raise RuntimeError("Offline review requires an active transaction.")
        event = await uow.session.get(OfflinePunchEventModel, event_id)
        if event is None:
            raise HTTPException(404, "No retained review photo is available.")
        with http_errors():
            await require_offline_event_access(uow.session, actor, event)
        if event.encrypted_photo is None:
            raise HTTPException(404, "No retained review photo is available.")
        return Response(photo_cipher().decrypt(event.encrypted_photo), media_type="image/jpeg",
                        headers={"Cache-Control": "no-store"})


@router.get("/events/{event_id}/attendance")
async def offline_event_attendance(
    event_id: UUID, actor: OfflineReviewActor = Depends(get_offline_review_actor),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
):
    async with uow:
        if uow.session is None:
            raise RuntimeError("Offline review requires an active transaction.")
        event = await uow.session.get(OfflinePunchEventModel, event_id)
        if event is None:
            raise HTTPException(404, "Offline event not found.")
        with http_errors():
            await require_offline_event_access(uow.session, actor, event)
        today = datetime.now(ZoneInfo("Asia/Manila")).date()
        start = today - timedelta(days=7)
        records = (await uow.session.scalars(
            select(AttendanceModel)
            .where(AttendanceModel.user_id == event.user_id,
                   AttendanceModel.work_date >= start, AttendanceModel.work_date <= today)
            .order_by(AttendanceModel.work_date.desc(), AttendanceModel.clock_in_at.desc())
        )).all()
        return ResponseEnvelope(data={
            "from_date": start, "to_date": today,
            "records": [{
                "id": str(record.id), "work_date": record.work_date,
                "record_status": record.record_status, "is_absent": record.is_absent,
                "clock_in_at": record.corrected_clock_in_at or record.clock_in_at,
                "clock_out_at": record.corrected_clock_out_at or record.clock_out_at,
                "clock_in_corrected": record.corrected_clock_in_at is not None,
                "clock_out_corrected": record.corrected_clock_out_at is not None,
                "first_break_out_at": record.first_break_out_at, "first_break_in_at": record.first_break_in_at,
                "meal_break_out_at": record.meal_break_out_at, "meal_break_in_at": record.meal_break_in_at,
                "second_break_out_at": record.second_break_out_at, "second_break_in_at": record.second_break_in_at,
                "ot_break_out_at": record.ot_break_out_at, "ot_break_in_at": record.ot_break_in_at,
            } for record in records],
        })
