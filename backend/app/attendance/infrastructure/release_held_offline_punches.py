"""Recovery for offline punches held by the December 23, 2026 liveness change, a lost phone
clock, or the sequence check that rejected punches following a day without punches.

Each held punch goes through the automatic checks it would normally have had on sync.
Punches that fail stay in HR review with the actual reason. Nothing is saved without --apply.

    python -m app.attendance.infrastructure.release_held_offline_punches [--apply]
"""
import argparse
import asyncio
import hashlib
from collections import Counter
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import or_, select

from app.attendance.application.use_case import lock_attendance_user
from app.attendance.domain.offline import validate_capture
from app.attendance.infrastructure.offline_gateway import (
    PH, SqlAlchemyOfflineAttendanceGateway, photo_cipher,
)
from app.attendance.infrastructure.offline_models import OfflinePermitModel, OfflinePunchEventModel
from app.attendance.infrastructure.overtime_adapters import CeleryRecentAttendanceRefresher
from app.auth.infrastructure.db_model import UserModel
from app.core import face_recognition_service
from app.core.database import init_db_models
from app.core.generics.uow import GenUnitOfWork, get_unit_of_work
from app.filemaintenance.employees.infrastructure.db_model import EmployeeModel

HELD_REASONS = (
    "Offline multi-frame liveness verification is unavailable.",
    "The device clock changed or its time reference was lost.",
    "Another punch changed the attendance sequence.",
    "The attendance sequence is not ready for this punch.",
)


@dataclass(frozen=True)
class ReleaseResult:
    captured_at: str
    action: str
    accepted: bool
    reason: str | None


def held_events():
    return (
        OfflinePunchEventModel.status == "NEEDS_REVIEW",
        OfflinePunchEventModel.reviewed_at.is_(None),
        or_(*(OfflinePunchEventModel.reason.startswith(reason) for reason in HELD_REASONS)),
    )


async def release_employee(
    uow: GenUnitOfWork, gateway: SqlAlchemyOfflineAttendanceGateway, user_id: UUID,
    *, apply: bool,
) -> list[ReleaseResult]:
    """Processes one employee's punches, oldest first, in a single transaction."""
    results = []
    async with uow as active:
        session = active.session
        user = await session.get(UserModel, user_id)
        await lock_attendance_user(session, user_id, user.employee_id)
        events = (await session.scalars(
            select(OfflinePunchEventModel)
            .where(OfflinePunchEventModel.user_id == user_id, *held_events())
            .order_by(OfflinePunchEventModel.captured_at, OfflinePunchEventModel.sequence)
            .with_for_update()
        )).all()
        for event in events:
            try:
                async with session.begin_nested():
                    if event.encrypted_photo is None:
                        raise ValueError("No retained photo is available. Use the HR attendance correction process.")
                    image = photo_cipher().decrypt(event.encrypted_photo)
                    if hashlib.sha256(image).hexdigest() != event.payload.get("photo_hash"):
                        raise ValueError("The retained photo does not match the offline event.")
                    user, device, _ = await gateway._device(session, user_id, event.payload["device_uuid"])
                    permit = await session.get(OfflinePermitModel, event.permit_id)
                    validate_capture(event.payload, permit.snapshot, event.received_at)
                    await gateway._apply(session, user, device, permit, event, image)
                accepted, reason = True, None
            except ValueError as error:
                accepted, reason = False, str(error)
                event.status, event.reason = "NEEDS_REVIEW", reason
            results.append(ReleaseResult(
                f"{event.captured_at.astimezone(PH):%Y-%m-%d %H:%M}", event.payload["action"], accepted, reason,
            ))
        await session.flush()
        if not apply:
            await session.rollback()
    return results


async def main(apply: bool) -> None:
    init_db_models()
    async with get_unit_of_work() as uow:
        employees = (await uow.session.execute(
            select(OfflinePunchEventModel.user_id, EmployeeModel.employee_no)
            .join(UserModel, UserModel.id == OfflinePunchEventModel.user_id)
            .outerjoin(EmployeeModel, EmployeeModel.id == UserModel.employee_id)
            .where(*held_events()).distinct().order_by(EmployeeModel.employee_no)
        )).all()

    print("APPLYING CHANGES" if apply else "PREVIEW ONLY - nothing will be saved")
    totals: Counter[str] = Counter()
    for user_id, employee_no in employees:
        gateway = SqlAlchemyOfflineAttendanceGateway(get_unit_of_work(), face_recognition_service)
        try:
            results = await release_employee(get_unit_of_work(), gateway, user_id, apply=apply)
        except Exception as error:
            # One employee's unexpected failure rolls back only that employee.
            totals["errors (unchanged)"] += 1
            print(f"{employee_no}  ERROR, left unchanged: {type(error).__name__}: {error}")
            continue
        for result in results:
            totals["accepted" if result.accepted else "still needs HR"] += 1
            print(
                f"{employee_no}  {result.captured_at}  {result.action:<20} "
                f"{'ACCEPTED' if result.accepted else 'NEEDS HR: ' + str(result.reason)}"
            )
        if apply and any(result.accepted for result in results):
            await asyncio.to_thread(CeleryRecentAttendanceRefresher().request_refresh, user_id)
    print(f"\n{len(employees)} employee(s): {dict(totals)}")
    if not apply:
        print("Preview only. Run again with --apply to save these results.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="save the results (default: preview only)")
    asyncio.run(main(parser.parse_args().apply))
