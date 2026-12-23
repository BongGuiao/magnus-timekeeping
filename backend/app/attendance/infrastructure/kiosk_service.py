import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from cryptography.exceptions import InvalidKey, InvalidSignature
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.attendance.infrastructure.kiosk_models import KioskChallengeModel, KioskDeviceModel
from app.auth.infrastructure.db_model import UserModel
from app.core.generics.uow import GenUnitOfWork
from app.filemaintenance.companies.infrastructure.db_model import CompanyModel
from app.filemaintenance.devices.application.device_proof import _jwk_public_key, verify_device_signature
from app.filemaintenance.employees.infrastructure.db_model import (
    EmployeeModel, EmploymentAssignmentModel, EmploymentAssignmentLocationModel,
)
from app.filemaintenance.location.infrastructure.db_model import Location

logger = logging.getLogger(__name__)
KIOSK_PUNCH_PURPOSES = ("CLOCK", "BREAK")
MAX_LIVENESS_FRAMES = 8


class KioskLivenessFrame(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    state: Literal["open", "closed", "look_left", "look_right"]
    captured_at: int = Field(gt=0)


class KioskLivenessEvidence(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    frames: list[KioskLivenessFrame] = Field(min_length=6, max_length=MAX_LIVENESS_FRAMES)
    required_blinks: int = Field(ge=2, le=3)
    minimum_interval_ms: int = Field(ge=450, le=750)
    required_gesture: Literal["look_left", "look_right"]


def payload_hash(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def clock_payload(user_id: UUID, action: str, image: bytes) -> str:
    return f"{user_id}\n{action}\n{hashlib.sha256(image).hexdigest()}"


def kiosk_punch_payload(user_id: UUID, action: str) -> str:
    return f"{user_id}\n{action}"


def signed_punch_payload(challenge_message: str, evidence_json: str) -> str:
    return f"{challenge_message}\n{evidence_json}"


def liveness_parameters(message: str) -> tuple[int, int, str]:
    parameters: dict[str, int | str] = {}
    for line in message.splitlines():
        key, separator, value = line.partition("=")
        if separator and key == "LIVENESS_GESTURE":
            parameters[key] = value
        elif separator and key in ("LIVENESS_BLINKS", "LIVENESS_INTERVAL_MS"):
            try:
                parameters[key] = int(value)
            except ValueError as error:
                raise HTTPException(403, "Invalid kiosk liveness challenge.") from error
    if set(parameters) != {"LIVENESS_BLINKS", "LIVENESS_INTERVAL_MS", "LIVENESS_GESTURE"}:
        raise HTTPException(403, "Kiosk liveness challenge is missing required actions.")
    return (
        int(parameters["LIVENESS_BLINKS"]),
        int(parameters["LIVENESS_INTERVAL_MS"]),
        str(parameters["LIVENESS_GESTURE"]),
    )


def validate_challenge(challenge: KioskChallengeModel, purpose: str, payload: str, now: datetime) -> None:
    if challenge.consumed_at is not None or challenge.expires_at <= now:
        raise HTTPException(403, "Kiosk proof has expired or was already used. Please try again.")
    if challenge.purpose != purpose or challenge.payload_hash != payload_hash(payload):
        raise HTTPException(403, "Kiosk proof does not match this request.")


async def require_active_location(session: AsyncSession, company_id: UUID, location_id: UUID) -> None:
    location = await session.scalar(
        select(Location.id).join(CompanyModel, CompanyModel.id == Location.company_id).where(
            Location.id == location_id, Location.company_id == company_id,
            Location.is_active.is_(True), Location.deleted_at.is_(None),
            Location.status == "ACTIVE",
            CompanyModel.is_active.is_(True), CompanyModel.status == "ACTIVE",
        )
    )
    if location is None:
        raise HTTPException(403, "The kiosk company or location is inactive or invalid.")


async def scoped_employee(
    session: AsyncSession, device: KioskDeviceModel, *, code: str | None = None, user_id: UUID | None = None,
) -> tuple[UserModel, EmployeeModel]:
    today = datetime.now(ZoneInfo("Asia/Manila")).date()
    assignment_location = select(EmploymentAssignmentLocationModel.assignment_id).where(
        EmploymentAssignmentLocationModel.location_id == device.location_id,
        EmploymentAssignmentLocationModel.company_id == device.company_id,
    )
    query = (
        select(UserModel, EmployeeModel)
        .join(EmployeeModel, EmployeeModel.id == UserModel.employee_id)
        .join(EmploymentAssignmentModel, EmploymentAssignmentModel.employee_id == EmployeeModel.id)
        .where(
            UserModel.is_active.is_(True), UserModel.account_status == "ACTIVE",
            EmployeeModel.is_active.is_(True),
            EmployeeModel.record_status == "ACTIVE",
            EmploymentAssignmentModel.company_id == device.company_id,
            EmploymentAssignmentModel.is_active.is_(True),
            EmploymentAssignmentModel.status == "ACTIVE",
            EmploymentAssignmentModel.effective_from <= today,
            or_(EmploymentAssignmentModel.effective_to.is_(None), EmploymentAssignmentModel.effective_to >= today),
            or_(EmploymentAssignmentModel.separation_date.is_(None), EmploymentAssignmentModel.separation_date >= today),
            or_(
                EmploymentAssignmentModel.primary_location_id == device.location_id,
                EmploymentAssignmentModel.id.in_(assignment_location),
            ),
        )
    )
    query = query.where(EmployeeModel.employee_no == code) if code is not None else query.where(UserModel.id == user_id)
    row = (await session.execute(query)).first()
    if row is None:
        raise HTTPException(403, "Employee is inactive or is not assigned to this kiosk's company and location.")
    return row[0], row[1]


async def current_user_company(session: AsyncSession, user_id: UUID) -> CompanyModel:
    today = datetime.now(ZoneInfo("Asia/Manila")).date()
    companies = (await session.scalars(
        select(CompanyModel)
        .join(EmploymentAssignmentModel, EmploymentAssignmentModel.company_id == CompanyModel.id)
        .join(EmployeeModel, EmployeeModel.id == EmploymentAssignmentModel.employee_id)
        .join(UserModel, UserModel.employee_id == EmployeeModel.id)
        .where(
            UserModel.id == user_id, UserModel.is_active.is_(True), UserModel.account_status == "ACTIVE",
            EmployeeModel.is_active.is_(True), EmployeeModel.record_status == "ACTIVE",
            EmploymentAssignmentModel.is_active.is_(True), EmploymentAssignmentModel.status == "ACTIVE",
            EmploymentAssignmentModel.effective_from <= today,
            or_(EmploymentAssignmentModel.effective_to.is_(None), EmploymentAssignmentModel.effective_to >= today),
            or_(EmploymentAssignmentModel.separation_date.is_(None), EmploymentAssignmentModel.separation_date >= today),
            CompanyModel.is_active.is_(True), CompanyModel.status == "ACTIVE",
        ).distinct()
    )).all()
    if len(companies) != 1:
        raise HTTPException(
            409,
            "Kiosk management requires exactly one active company in your current employment assignments. "
            "Contact HR to correct your assignment.",
        )
    return companies[0]


class KioskService:
    def __init__(self, uow: GenUnitOfWork):
        self.uow = uow

    async def enroll(self, device_id: UUID, name: str, jwk: dict) -> dict:
        try:
            _jwk_public_key(jwk)
        except (InvalidKey, KeyError, TypeError, ValueError) as error:
            raise HTTPException(422, "A valid public ECDSA P-256 key is required.") from error
        now = datetime.now(timezone.utc)
        async with self.uow as uow:
            session = uow.session
            if session is None:
                raise RuntimeError("UnitOfWork session is not active.")
            device = await session.get(KioskDeviceModel, device_id, with_for_update=True)
            if device is None:
                device = KioskDeviceModel(
                    id=device_id, device_name=name, public_key_jwk=jwk, status="PENDING",
                    pairing_code=secrets.token_hex(8).upper(), pairing_expires_at=now + timedelta(minutes=15),
                )
                session.add(device)
            elif _jwk_public_key(device.public_key_jwk).public_numbers() != _jwk_public_key(jwk).public_numbers():
                raise HTTPException(403, "This kiosk identifier already has a different key.")
            elif device.status == "PENDING" and device.pairing_expires_at <= now:
                device.pairing_code = secrets.token_hex(8).upper()
                device.pairing_expires_at = now + timedelta(minutes=15)
            # Pairing codes are returned only for pending devices, never for approved stations.
            return {
                "device_id": str(device.id), "status": device.status,
                "pairing_code": device.pairing_code if device.status == "PENDING" else None,
                "pairing_expires_at": device.pairing_expires_at.isoformat(),
            }

    async def challenge(self, device_id: UUID, purpose: str, digest: str) -> dict:
        now = datetime.now(timezone.utc)
        async with self.uow as uow:
            session = uow.session
            if session is None:
                raise RuntimeError("UnitOfWork session is not active.")
            device = await session.get(KioskDeviceModel, device_id, with_for_update=True)
            if device is None or device.status == "REVOKED":
                raise HTTPException(403, "Device not registered or kiosk authorization revoked.")
            if purpose != "STATUS" and device.status != "APPROVED":
                raise HTTPException(403, "Device not registered. Administrator approval is required.")
            await session.execute(delete(KioskChallengeModel).where(KioskChallengeModel.expires_at < now))
            outstanding = await session.scalar(
                select(func.count()).select_from(KioskChallengeModel).where(
                    KioskChallengeModel.device_id == device_id,
                    KioskChallengeModel.consumed_at.is_(None),
                )
            )
            if outstanding is not None and outstanding >= 30:
                raise HTTPException(429, "Too many outstanding kiosk requests. Please wait 90 seconds.")
            challenge_id = uuid4()
            expires = now + timedelta(seconds=90)
            liveness: dict[str, int | str] | None = None
            if purpose in KIOSK_PUNCH_PURPOSES:
                liveness = {
                    "required_blinks": secrets.choice((2, 3)),
                    "minimum_interval_ms": secrets.choice((450, 550, 650, 750)),
                    "required_gesture": secrets.choice(("look_left", "look_right")),
                }
            message = (
                f"magnus-kiosk-v1\n{challenge_id}\n{device_id}\n{purpose}\n{digest}\n"
                f"{int(expires.timestamp())}\n{secrets.token_urlsafe(24)}"
            )
            if liveness is not None:
                message += (
                    f"\nLIVENESS_BLINKS={liveness['required_blinks']}"
                    f"\nLIVENESS_INTERVAL_MS={liveness['minimum_interval_ms']}"
                    f"\nLIVENESS_GESTURE={liveness['required_gesture']}"
                )
            session.add(KioskChallengeModel(
                id=challenge_id, device_id=device_id, purpose=purpose, payload_hash=digest,
                message=message, expires_at=expires,
            ))
            return {"challenge_id": str(challenge_id), "message": message, **(liveness or {})}

    async def authorize(self, challenge_id: UUID, signature: str, purpose: str, payload: str) -> KioskDeviceModel:
        return await self._authorize(challenge_id, signature, purpose, payload)

    async def authorize_punch(
        self, challenge_id: UUID, signature: str, purpose: str, payload: str,
        evidence_json: str, frame_images: list[bytes],
    ) -> KioskDeviceModel:
        return await self._authorize(
            challenge_id, signature, purpose, payload,
            evidence_json=evidence_json, frame_images=frame_images,
        )

    async def _authorize(
        self, challenge_id: UUID, signature: str, purpose: str, payload: str,
        *, evidence_json: str | None = None, frame_images: list[bytes] | None = None,
    ) -> KioskDeviceModel:
        now = datetime.now(timezone.utc)
        invalid_signature = False
        async with self.uow as uow:
            session = uow.session
            if session is None:
                raise RuntimeError("UnitOfWork session is not active.")
            challenge = await session.get(KioskChallengeModel, challenge_id)
            if challenge is None:
                raise HTTPException(403, "Kiosk proof was not found.")
            # Use the same device-then-challenge lock order as challenge issuance.
            device = await session.get(KioskDeviceModel, challenge.device_id, with_for_update=True)
            if device is None or device.status == "REVOKED" or (purpose != "STATUS" and device.status != "APPROVED"):
                raise HTTPException(403, "Kiosk is not approved or has been revoked.")
            challenge = await session.get(
                KioskChallengeModel, challenge_id, with_for_update=True, populate_existing=True,
            )
            if challenge is None:
                raise HTTPException(403, "Kiosk proof was not found.")
            now = datetime.now(timezone.utc)
            validate_challenge(challenge, purpose, payload, now)
            signature_message = challenge.message
            if evidence_json is not None:
                self._validate_liveness(challenge, evidence_json, frame_images or [], now)
                signature_message = signed_punch_payload(challenge.message, evidence_json)
            try:
                verify_device_signature(device.public_key_jwk, signature_message.encode(), signature)
            except (InvalidKey, InvalidSignature, KeyError, TypeError, ValueError):
                logger.warning("Rejected kiosk signature for device %s", device.id)
                invalid_signature = True
            challenge.consumed_at = now
            if not invalid_signature:
                if device.status == "APPROVED":
                    if device.company_id is None or device.location_id is None:
                        raise HTTPException(403, "Kiosk company and location have not been configured.")
                    await require_active_location(session, device.company_id, device.location_id)
                device.last_seen_at = now
        if invalid_signature:
            raise HTTPException(403, "Invalid kiosk device signature.")
        return device

    @staticmethod
    def _validate_liveness(
        challenge: KioskChallengeModel, evidence_json: str, frame_images: list[bytes], now: datetime,
    ) -> None:
        try:
            evidence = KioskLivenessEvidence.model_validate_json(evidence_json)
        except ValidationError as error:
            raise HTTPException(422, "Invalid kiosk liveness evidence.") from error
        required_blinks, minimum_interval_ms, required_gesture = liveness_parameters(challenge.message)
        if (
            evidence.required_blinks != required_blinks
            or evidence.minimum_interval_ms != minimum_interval_ms
            or evidence.required_gesture != required_gesture
            or len(frame_images) != len(evidence.frames)
        ):
            raise HTTPException(403, "Kiosk liveness evidence does not match the issued challenge.")
        if len(evidence.frames) != 2 + required_blinks * 2:
            raise HTTPException(403, "The kiosk did not capture the full live blink sequence.")
        expected_states = [required_gesture, "open"]
        for _ in range(required_blinks):
            expected_states.extend(("closed", "open"))
        if [frame.state for frame in evidence.frames] != expected_states:
            raise HTTPException(403, "The kiosk blink sequence is invalid.")
        hashes = [hashlib.sha256(image).hexdigest() for image in frame_images]
        if hashes != [frame.hash for frame in evidence.frames] or len(set(hashes)) != len(hashes):
            raise HTTPException(403, "Kiosk liveness frames were modified or reused.")
        captured_at = [frame.captured_at for frame in evidence.frames]
        if captured_at != sorted(captured_at) or len(set(captured_at)) != len(captured_at):
            raise HTTPException(403, "Kiosk liveness frame timing is invalid.")
        if captured_at[-1] - captured_at[0] > 20_000:
            raise HTTPException(403, "Kiosk liveness capture took too long.")
        started_at_ms = int((challenge.expires_at - timedelta(seconds=90)).timestamp() * 1000)
        now_ms = int(now.timestamp() * 1000)
        if captured_at[0] < started_at_ms - 2_000 or captured_at[-1] > now_ms + 2_000:
            raise HTTPException(403, "Kiosk liveness frames are stale or outside the issued challenge.")
        closed_at = [captured_at[2 + blink * 2] for blink in range(required_blinks)]
        if any(current - previous < minimum_interval_ms for previous, current in zip(closed_at, closed_at[1:])):
            raise HTTPException(403, "Kiosk blinks did not satisfy the live challenge timing.")

    async def employee(
        self, device: KioskDeviceModel, *, code: str | None = None, user_id: UUID | None = None,
    ) -> tuple[UserModel, EmployeeModel]:
        async with self.uow as uow:
            if uow.session is None:
                raise RuntimeError("UnitOfWork session is not active.")
            return await scoped_employee(uow.session, device, code=code, user_id=user_id)
