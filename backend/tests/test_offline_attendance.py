import base64
import hashlib
import json
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from uuid import UUID, uuid4

import jwt
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

from app.attendance.domain.offline import (
    OFFLINE_LIFETIME, EarlierPunch, capture_time_source, circle_contains, event_message, fingerprint,
    sequence_problem, validate_capture,
)
from app.attendance.infrastructure.offline_gateway import (
    SqlAlchemyOfflineAttendanceGateway, TransactionAttendanceUow, photo_cipher, snapshot_json,
)
from app.attendance.infrastructure.offline_models import OfflinePermitModel, OfflinePunchEventModel
from app.attendance.application.offline import OfflineReviewActor
from app.attendance.domain.exceptions import ConflictError, PermissionDeniedError
from app.auth.infrastructure.db_model import UserModel
from app.core.config import settings


class OfflinePolicyTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 10, 30, 1, tzinfo=timezone.utc)
        self.permit = {
            "issued_at": (self.now - timedelta(hours=1)).isoformat(),
            "expires_at": (self.now + timedelta(hours=23)).isoformat(),
        }
        self.payload = {
            "captured_at": self.now.isoformat(), "gps_at": self.now.isoformat(),
            "latitude": 14.6, "longitude": 121, "accuracy": 10,
            "action": "clock_in", "sequence": 1,
        }

    def test_permit_lifetime_and_original_capture_time_not_upload_time(self):
        self.assertEqual(OFFLINE_LIFETIME, timedelta(hours=24))
        validate_capture(self.payload, self.permit, self.now + timedelta(days=3))

    def test_expiry_is_exclusive_and_future_and_stale_gps_are_rejected(self):
        for changes in (
            {"captured_at": self.permit["expires_at"]},
            {"captured_at": (self.now + timedelta(minutes=3)).isoformat()},
            {"gps_at": (self.now - timedelta(seconds=61)).isoformat()},
            {"accuracy": 0}, {"latitude": float("nan")},
            {"longitude": 181}, {"sequence": 0}, {"action": "toggle"},
            {"captured_at": "2026-10-30T01:00:00"},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_capture({**self.payload, **changes}, self.permit, self.now)

    def test_prompt_receipt_verifies_the_time_when_the_phone_reference_is_lost(self):
        lost = {**self.payload, "clock_trusted": False}
        for delay, expected in (
            (timedelta(seconds=54), "server_receipt"), (timedelta(minutes=2), "server_receipt"),
            (timedelta(minutes=-2), "server_receipt"),
            (timedelta(minutes=2, seconds=1), None), (timedelta(minutes=-2, seconds=-1), None),
        ):
            with self.subTest(delay=delay):
                self.assertEqual(capture_time_source(lost, self.now + delay), expected)
        self.assertEqual(
            capture_time_source({**lost, "clock_trusted": True}, self.now + timedelta(hours=5)), "device")

    def test_circle_gps_uncertainty_and_max_accuracy_are_enforced(self):
        fence = {"shape": "CIRCLE", "latitude": 14.6, "longitude": 121,
                 "radius_meters": 100, "maximum_gps_accuracy_meters": 30}
        self.assertTrue(circle_contains(fence, 14.6, 121, 30))
        self.assertFalse(circle_contains(fence, 14.6, 121, 31))
        self.assertFalse(circle_contains(fence, 14.6, 121.0009, 20))
        self.assertFalse(circle_contains({**fence, "radius_meters": 0}, 14.6, 121, 10))

    def test_policy_fingerprint_is_stable_and_changes_with_boundary(self):
        self.assertEqual(fingerprint({"b": 2, "a": 1}), fingerprint({"a": 1, "b": 2}))
        self.assertNotEqual(fingerprint({"radius": 100}), fingerprint({"radius": 101}))

    def test_schedule_snapshot_uses_iso_timestamps_supported_by_native_javascript(self):
        self.assertEqual(snapshot_json({"start": self.now})["start"], "2026-10-30T01:00:00+00:00")


class OfflineSequenceTests(unittest.TestCase):
    def setUp(self):
        self.issued = datetime(2026, 12, 28, 0, 24, tzinfo=timezone.utc)
        self.permit = {"issued_at": self.issued.isoformat(), "last_attendance": None}
        self.captured = self.issued + timedelta(minutes=4)

    def earlier(self, accepted=False, awaiting_review=False):
        return EarlierPunch("clock_out", self.captured, accepted, awaiting_review)

    def test_a_day_without_punches_does_not_block_the_next_punch(self):
        # Employee 0788: absent December 26, last punched out December 24 at 5:30 PM.
        self.permit["last_attendance"] = {"work_date": "2026-12-26", "clock_in_at": None, "clock_out_at": None}
        last = datetime(2026, 12, 24, 9, 30, 40, tzinfo=timezone.utc)
        self.assertIsNone(sequence_problem(None, last, self.permit, []))

    def test_corrected_times_given_to_the_phone_do_not_block_the_next_punch(self):
        corrected = self.issued - timedelta(hours=15)
        self.permit["last_attendance"] = {
            "clock_in_at": (corrected - timedelta(hours=9)).isoformat(), "clock_out_at": corrected.isoformat(),
        }
        self.assertIsNone(sequence_problem(corrected, corrected - timedelta(hours=9), self.permit, []))

    def test_a_server_punch_the_phone_did_not_know_about_blocks(self):
        newer = self.issued + timedelta(minutes=2)
        self.assertIn("08:26 AM", sequence_problem(None, newer, self.permit, []))
        self.assertIn("after this phone last synced", sequence_problem(
            self.captured, self.captured + timedelta(minutes=1), self.permit, [self.earlier(accepted=True)],
        ))

    def test_an_earlier_pending_punch_is_named_and_must_be_reviewed_first(self):
        problem = sequence_problem(self.captured, None, self.permit, [self.earlier(awaiting_review=True)])
        self.assertIn("earlier offline clock out (Dec 28, 2026 08:28 AM) first", problem)

    def test_accepted_or_disapproved_earlier_punches_let_the_next_one_continue(self):
        old = self.issued - timedelta(days=1)
        self.assertIsNone(sequence_problem(
            self.captured, self.captured, self.permit, [self.earlier(accepted=True)]))
        self.assertIsNone(sequence_problem(self.captured, old, self.permit, [self.earlier()]))

    def test_a_missing_earlier_punch_blocks(self):
        self.assertIn("sequence is not ready", sequence_problem(self.captured, None, self.permit, []))


class FakeSession:
    def __init__(self):
        self.events = {}
        self.permits = {}
        self.pending = []
        self.flush = AsyncMock()
        self.scalar = AsyncMock(return_value=None)
        self.scalars = AsyncMock(return_value=SimpleNamespace(all=lambda: []))
        self.commit = AsyncMock()
        self.rollback = AsyncMock()
        self.close = AsyncMock()
        self.effects = []

    async def get(self, model, key):
        return (self.events if model is OfflinePunchEventModel else self.permits).get(key)

    def add(self, value):
        self.pending.append(value)

    def begin_nested(self):
        session = self

        class Savepoint:
            async def __aenter__(self):
                self.previous = list(session.effects)
                return self

            async def __aexit__(self, kind, value, traceback):
                if kind:
                    session.effects = self.previous
                return False
        return Savepoint()


class FakeUow:
    def __init__(self, session):
        self.session = session

    async def __aenter__(self):
        self.session.pending = []
        return self

    async def __aexit__(self, kind, value, traceback):
        if not kind:
            for event in self.session.pending:
                target = self.session.permits if isinstance(event, OfflinePermitModel) else self.session.events
                target[event.id] = event
        self.session.pending = []
        return False


class OfflineReviewListTests(unittest.IsolatedAsyncioTestCase):
    async def test_review_includes_employee_code_without_dropping_unlinked_events(self):
        from app.attendance.infrastructure.offline_router import list_offline_events

        actor_id, user_id = uuid4(), uuid4()
        now = datetime.now(timezone.utc)
        event = OfflinePunchEventModel(
            id=uuid4(), user_id=user_id, status="NEEDS_REVIEW", reason="Conflict",
            captured_at=now, received_at=now, payload={"action": "clock_out"},
        )
        unlinked = OfflinePunchEventModel(
            id=uuid4(), user_id=uuid4(), status="NEEDS_REVIEW", reason="Conflict",
            captured_at=now, received_at=now, payload={"action": "clock_in"},
        )
        session = FakeSession()
        session.execute = AsyncMock(return_value=SimpleNamespace(all=lambda: [
            (event, "EMP-001"), (unlinked, None),
        ]))
        result = await list_offline_events(
            review=True, limit=50, offset=0,
            claims={"sub": str(actor_id), "role": "admin"}, uow=FakeUow(session),
            authorization_use_case=SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(
                employee_id=uuid4(), role_codes=["HR_ADMIN"], permission_codes=[],
            ))),
        )
        self.assertEqual([item["employee_code"] for item in result.data], ["EMP-001", None])
        self.assertEqual(result.data[0]["user_id"], str(user_id))
        statement = str(session.execute.await_args.args[0])
        self.assertIn("LEFT OUTER JOIN identity.users", statement)
        self.assertIn("LEFT OUTER JOIN hr.employees", statement)
        self.assertIn("hr.employees.employee_no", statement)
        self.assertIn("hr.employees.employee_no ASC NULLS LAST", statement)
        self.assertIn("offline_punch_events.captured_at ASC", statement)
        self.assertIn("offline_punch_events.sequence ASC", statement)
        self.assertEqual(result.data[0]["sequence"], event.sequence)

    async def test_review_filters_employee_code_before_paginating(self):
        from app.attendance.infrastructure.offline_router import list_offline_events

        actor_id = uuid4()
        session = FakeSession()
        session.execute = AsyncMock(return_value=SimpleNamespace(all=lambda: []))
        await list_offline_events(
            review=True, limit=50, offset=0, employee_code="  emp-001 ",
            claims={"sub": str(actor_id)}, uow=FakeUow(session),
            authorization_use_case=SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(
                employee_id=uuid4(), role_codes=["HR_ADMIN"], permission_codes=[],
            ))),
        )
        statement = session.execute.await_args.args[0]
        self.assertIn("%emp-001%", statement.compile().params.values())
        self.assertIn("lower(hr.employees.employee_no) LIKE lower", str(statement))

    async def test_employee_event_list_keeps_its_existing_response(self):
        from app.attendance.infrastructure.offline_router import list_offline_events

        user_id = uuid4()
        now = datetime.now(timezone.utc)
        event = OfflinePunchEventModel(
            id=uuid4(), user_id=user_id, status="ACCEPTED",
            captured_at=now, received_at=now, payload={"action": "clock_in"},
        )
        session = FakeSession()
        session.scalars = AsyncMock(return_value=SimpleNamespace(all=lambda: [event]))
        result = await list_offline_events(
            review=False, limit=50, offset=0,
            claims={"sub": str(user_id), "employee_id": str(uuid4())}, uow=FakeUow(session),
        )
        self.assertNotIn("employee_code", result.data[0])
        self.assertEqual(result.data[0]["user_id"], str(user_id))
        self.assertIn("offline_punch_events.user_id", str(session.scalars.await_args.args[0]))


class OfflineApprovalTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.actor = OfflineReviewActor(uuid4(), uuid4(), True)
        self.user = SimpleNamespace(id=uuid4(), employee_id=uuid4(), is_active=True, account_status="ACTIVE")
        self.device = SimpleNamespace(
            id=uuid4(), device_uuid="phone", platform="ANDROID", is_active=True,
            registration_status="APPROVED", revoked_at=None,
        )
        self.now = datetime.now(timezone.utc)
        self.image = b"retained review photo"
        self.payload = {
            "user_id": str(self.user.id), "device_uuid": "phone", "action": "clock_out",
            "clock_trusted": False, "captured_at": self.now.isoformat(), "gps_at": self.now.isoformat(),
            "latitude": 14.6, "longitude": 121, "accuracy": 10, "sequence": 1,
            "photo_hash": hashlib.sha256(self.image).hexdigest(),
        }
        self.permit = OfflinePermitModel(
            id=uuid4(), user_id=self.user.id, device_id=self.device.id,
            snapshot={"issued_at": (self.now - timedelta(hours=1)).isoformat(),
                      "expires_at": (self.now + timedelta(hours=1)).isoformat()},
        )
        self.event = OfflinePunchEventModel(
            id=uuid4(), user_id=self.user.id, permit_id=self.permit.id,
            status="NEEDS_REVIEW", reason="The device clock reference was lost.",
            captured_at=self.now, received_at=self.now, payload=self.payload,
            encrypted_photo=photo_cipher().encrypt(self.image),
        )
        self.session = FakeSession()
        self.session.get = AsyncMock(side_effect=lambda model, key: {
            UserModel: self.user, OfflinePunchEventModel: self.event, OfflinePermitModel: self.permit,
        }.get(model))
        self.session.scalar = AsyncMock(return_value=self.event)
        self.gateway = SqlAlchemyOfflineAttendanceGateway(FakeUow(self.session), Mock())
        self.gateway._device = AsyncMock(return_value=(self.user, self.device, None))
        self.gateway._apply = AsyncMock(side_effect=self.apply)
        self.lock = patch("app.attendance.infrastructure.offline_gateway.lock_attendance_user", new=AsyncMock())
        self.lock.start()
        self.addCleanup(self.lock.stop)

    async def apply(self, session, user, device, permit, event, image, *, review):
        self.assertEqual(image, self.image)
        event.status, event.reason, event.encrypted_photo = "ACCEPTED", None, None
        event.attendance_id = uuid4()

    async def test_hr_approval_applies_original_event_and_records_review(self):
        result = await self.gateway.approve(self.event.id, self.actor, " Verified actual clock-out ")
        self.assertEqual(result["status"], "ACCEPTED")
        self.assertEqual(result["captured_at"], self.now.isoformat())
        self.assertEqual(self.event.reviewed_by, self.actor.user_id)
        self.assertIsNotNone(self.event.reviewed_at)
        self.assertEqual(self.event.review_notes, "Verified actual clock-out")
        review = self.gateway._apply.await_args.kwargs["review"]
        self.assertTrue(review["clock_reference_overridden"])
        self.assertTrue(review["capture_time_confirmed"])
        self.assertEqual(review["original_reason"], "The device clock reference was lost.")
        self.assertIsNone(self.event.encrypted_photo)
        self.assertTrue(self.session.scalar.await_args.args[0]._for_update_arg is not None)

    async def test_duplicate_closed_or_photo_less_events_cannot_be_applied(self):
        for changes in (
            {"status": "ACCEPTED"}, {"status": "REJECTED"}, {"reviewed_at": self.now},
            {"encrypted_photo": None},
        ):
            with self.subTest(changes=changes):
                old = {key: getattr(self.event, key) for key in changes}
                for key, value in changes.items():
                    setattr(self.event, key, value)
                with self.assertRaises(ConflictError):
                    await self.gateway.approve(self.event.id, self.actor, "Verified")
                for key, value in old.items():
                    setattr(self.event, key, value)
        self.gateway._apply.assert_not_awaited()

    async def test_invalid_photo_or_capture_time_cannot_be_approved(self):
        for changes in (
            {"photo_hash": "0" * 64},
            {"captured_at": (self.now + timedelta(days=2)).isoformat()},
        ):
            original = self.event.payload
            self.event.payload = {**original, **changes}
            with self.subTest(changes=changes), self.assertRaises(ConflictError):
                await self.gateway.approve(self.event.id, self.actor, "Verified")
            self.event.payload = original
        self.gateway._apply.assert_not_awaited()

    async def test_self_or_unassigned_approver_cannot_apply(self):
        from app.auth.infrastructure.approval_routing import OrgUnitApprover
        self_actor = OfflineReviewActor(self.user.id, self.user.employee_id, True)
        with self.assertRaises(PermissionDeniedError):
            await self.gateway.approve(self.event.id, self_actor, "Verified")
        team_actor = OfflineReviewActor(self.actor.user_id, self.actor.employee_id, False)
        with patch("app.attendance.infrastructure.offline_gateway.resolve_org_unit_approver",
                   new=AsyncMock(return_value=OrgUnitApprover(uuid4(), uuid4(), uuid4()))):
            with self.assertRaises(PermissionDeniedError):
                await self.gateway.approve(self.event.id, team_actor, "Verified")
        self.gateway._apply.assert_not_awaited()

    async def test_team_list_filters_scope_before_pagination(self):
        from app.auth.infrastructure.approval_routing import OrgUnitApprover
        from app.attendance.infrastructure.offline_router import list_offline_events

        actor_id, employee_id = uuid4(), uuid4()
        other_user = SimpleNamespace(id=uuid4(), employee_id=uuid4())
        self.session.scalars = AsyncMock(return_value=SimpleNamespace(all=lambda: [self.user, other_user]))
        self.session.execute = AsyncMock(return_value=SimpleNamespace(all=lambda: []))
        use_case = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(
            employee_id=employee_id, role_codes=["EMPLOYEE"],
            permission_codes=["attendance.approve_corrections_team"],
        )))
        with patch("app.attendance.infrastructure.offline_gateway.resolve_org_unit_approver",
                   new=AsyncMock(side_effect=[
                       OrgUnitApprover(employee_id, uuid4(), uuid4()),
                       OrgUnitApprover(uuid4(), uuid4(), uuid4()),
                   ])):
            await list_offline_events(True, 1, 0, {"sub": str(actor_id)}, FakeUow(self.session), use_case)
        statement = self.session.execute.await_args.args[0]
        parameters = statement.compile().params
        self.assertIn([self.user.id], list(parameters.values()))
        self.assertNotIn([other_user.id], list(parameters.values()))

    async def test_photo_and_disapproval_use_the_same_event_scope(self):
        from app.attendance.infrastructure.offline_router import (
            ReviewSchema, offline_event_attendance, offline_event_photo, disapprove_offline_event,
        )
        from app.auth.infrastructure.approval_routing import OrgUnitApprover
        from fastapi import HTTPException

        actor = OfflineReviewActor(self.actor.user_id, self.actor.employee_id, False)
        with patch("app.attendance.infrastructure.offline_gateway.resolve_org_unit_approver",
                   new=AsyncMock(return_value=OrgUnitApprover(uuid4(), uuid4(), uuid4()))):
            for operation in (
                offline_event_photo(self.event.id, actor, FakeUow(self.session)),
                disapprove_offline_event(self.event.id, ReviewSchema(notes="Incorrect punch"), actor, FakeUow(self.session)),
                offline_event_attendance(self.event.id, actor, FakeUow(self.session)),
            ):
                with self.assertRaises(HTTPException) as error:
                    await operation
                self.assertEqual(error.exception.status_code, 403)
        self.assertIsNone(self.event.reviewed_at)
        self.assertIsNotNone(self.event.encrypted_photo)

    async def test_review_attendance_is_scoped_to_event_user_and_philippine_week(self):
        from app.attendance.infrastructure.offline_router import offline_event_attendance
        from fastapi import HTTPException

        raw = datetime(2026, 12, 28, 0, tzinfo=timezone.utc)
        corrected = raw + timedelta(minutes=5)
        record = SimpleNamespace(
            id=uuid4(), work_date=raw.date(), record_status="VALID", is_absent=False,
            clock_in_at=raw, corrected_clock_in_at=corrected, clock_out_at=None, corrected_clock_out_at=None,
            first_break_out_at=None, first_break_in_at=None, meal_break_out_at=None, meal_break_in_at=None,
            second_break_out_at=None, second_break_in_at=None, ot_break_out_at=None, ot_break_in_at=None,
        )
        self.session.scalars = AsyncMock(return_value=SimpleNamespace(all=lambda: [record]))
        with patch("app.attendance.infrastructure.offline_router.datetime") as clock:
            clock.now.return_value = datetime(2026, 12, 29, 0, 30, tzinfo=timezone(timedelta(hours=8)))
            result = await offline_event_attendance(self.event.id, self.actor, FakeUow(self.session))
        params = self.session.scalars.await_args.args[0].compile().params.values()
        self.assertIn(self.user.id, params)
        self.assertIn(datetime(2026, 12, 22).date(), params)
        self.assertIn(datetime(2026, 12, 29).date(), params)
        self.assertEqual(result.data["records"][0]["clock_in_at"], corrected)
        self.assertTrue(result.data["records"][0]["clock_in_corrected"])
        self.assertIsNone(result.data["records"][0]["clock_out_at"])
        self.session.scalars.reset_mock()
        with self.assertRaises(HTTPException) as error:
            await offline_event_attendance(
                self.event.id, OfflineReviewActor(self.user.id, self.user.employee_id, True), FakeUow(self.session),
            )
        self.assertEqual(error.exception.status_code, 403)
        self.session.scalars.assert_not_awaited()

    async def test_disapproval_records_reason_and_never_applies_attendance(self):
        from app.attendance.infrastructure.offline_router import ReviewSchema, disapprove_offline_event
        from app.auth.infrastructure.approval_routing import OrgUnitApprover
        from fastapi import HTTPException

        actor = OfflineReviewActor(self.actor.user_id, self.actor.employee_id, False)
        with patch("app.attendance.infrastructure.offline_gateway.resolve_org_unit_approver",
                   new=AsyncMock(return_value=OrgUnitApprover(actor.employee_id, uuid4(), uuid4()))):
            with self.assertRaises(HTTPException) as error:
                await disapprove_offline_event(self.event.id, ReviewSchema(notes="   "), actor, FakeUow(self.session))
            self.assertEqual(error.exception.status_code, 422)
            result = await disapprove_offline_event(
                self.event.id, ReviewSchema(notes=" Incorrect punch "), actor, FakeUow(self.session),
            )
        self.assertEqual(result.data["status"], "REJECTED")
        self.assertIsNone(result.data["attendance_id"])
        self.assertEqual(self.event.review_notes, "Incorrect punch")
        self.assertEqual(self.event.reviewed_by, actor.user_id)
        self.assertIsNotNone(self.event.reviewed_at)
        self.assertIsNone(self.event.encrypted_photo)
        self.gateway._apply.assert_not_awaited()
        with self.assertRaises(HTTPException) as error:
            await disapprove_offline_event(self.event.id, ReviewSchema(notes="Again"), self.actor, FakeUow(self.session))
        self.assertEqual(error.exception.status_code, 409)

    async def test_legacy_review_endpoint_refuses_to_close_without_a_decision(self):
        from app.attendance.infrastructure.offline_router import ReviewSchema, review_offline_event
        from fastapi import HTTPException

        with self.assertRaises(HTTPException) as error:
            await review_offline_event(self.event.id, ReviewSchema(notes="Approved"), self.actor)
        self.assertEqual(error.exception.status_code, 409)
        self.assertEqual(self.event.status, "NEEDS_REVIEW")
        self.assertIsNone(self.event.reviewed_at)
        self.assertIsNotNone(self.event.encrypted_photo)

    async def test_hr_can_disapprove_another_employee_but_not_their_own_punch(self):
        from app.attendance.infrastructure.offline_router import ReviewSchema, disapprove_offline_event
        from fastapi import HTTPException

        self_actor = OfflineReviewActor(self.user.id, self.user.employee_id, True)
        with self.assertRaises(HTTPException) as error:
            await disapprove_offline_event(self.event.id, ReviewSchema(notes="Incorrect"), self_actor, FakeUow(self.session))
        self.assertEqual(error.exception.status_code, 403)
        self.assertEqual(self.event.status, "NEEDS_REVIEW")
        result = await disapprove_offline_event(self.event.id, ReviewSchema(notes="Incorrect"), self.actor, FakeUow(self.session))
        self.assertEqual(result.data["status"], "REJECTED")

    async def test_current_org_unit_approver_can_apply(self):
        from app.auth.infrastructure.approval_routing import OrgUnitApprover
        actor = OfflineReviewActor(self.actor.user_id, self.actor.employee_id, False)
        with patch("app.attendance.infrastructure.offline_gateway.resolve_org_unit_approver",
                   new=AsyncMock(return_value=OrgUnitApprover(actor.employee_id, uuid4(), uuid4()))):
            result = await self.gateway.approve(self.event.id, actor, "Verified")
        self.assertEqual(result["status"], "ACCEPTED")

    async def test_failed_validation_keeps_event_pending_and_photo_retained(self):
        from app.core.generics.uow import GenUnitOfWork

        self.gateway._uow = GenUnitOfWork(Mock(return_value=self.session))
        self.gateway._apply.side_effect = ValueError("Payroll is locked.")
        with self.assertRaisesRegex(ConflictError, "Payroll is locked"):
            await self.gateway.approve(self.event.id, self.actor, "Verified")
        self.session.rollback.assert_awaited_once()
        self.session.commit.assert_not_awaited()
        self.assertEqual(self.event.status, "NEEDS_REVIEW")
        self.assertIsNone(self.event.reviewed_at)
        self.assertIsNotNone(self.event.encrypted_photo)

    async def test_approval_endpoint_requires_confirmation_and_refreshes_after_success(self):
        from fastapi import HTTPException
        from app.attendance.infrastructure.offline_router import ApproveSchema, approve_offline_event
        gateway = SimpleNamespace(approve=AsyncMock(return_value={
            "event_id": str(self.event.id), "user_id": str(self.user.id),
            "status": "ACCEPTED", "attendance_id": str(uuid4()),
        }))
        with self.assertRaises(HTTPException) as error:
            await approve_offline_event(self.event.id, ApproveSchema(notes="Verified", capture_time_confirmed=False),
                                        self.actor, gateway, None)
        self.assertEqual(error.exception.status_code, 422)
        gateway.approve.assert_not_awaited()
        with patch("app.attendance.infrastructure.offline_router.CeleryRecentAttendanceRefresher") as refresher, \
             patch("app.attendance.infrastructure.offline_router.ElasticsearchAuditTrail") as audit:
            audit.return_value.record = AsyncMock()
            await approve_offline_event(self.event.id, ApproveSchema(notes="Verified", capture_time_confirmed=True),
                                        self.actor, gateway, None)
        refresher.return_value.request_refresh.assert_called_once_with(self.user.id)
        self.assertEqual(audit.return_value.record.await_args.kwargs["user_id"], self.actor.user_id)

    async def test_current_authorization_not_token_admin_role_controls_access(self):
        from fastapi import HTTPException
        from app.attendance.infrastructure.offline_router import get_offline_review_actor
        authorization = SimpleNamespace(
            employee_id=self.actor.employee_id, role_codes=["SYSTEM_ADMIN"], permission_codes=[],
        )
        use_case = SimpleNamespace(execute=AsyncMock(return_value=authorization))
        with self.assertRaises(HTTPException) as error:
            await get_offline_review_actor({"sub": str(self.actor.user_id), "role": "admin"}, use_case)
        self.assertEqual(error.exception.status_code, 403)
        authorization.role_codes = ["HR_ADMIN"]
        self.assertTrue((await get_offline_review_actor({"sub": str(self.actor.user_id)}, use_case)).organization_wide)
        authorization.role_codes = ["EMPLOYEE"]
        authorization.permission_codes = ["attendance.approve_corrections_team"]
        self.assertFalse((await get_offline_review_actor({"sub": str(self.actor.user_id)}, use_case)).organization_wide)

    async def test_clock_override_still_calls_the_full_clock_validation_pipeline(self):
        from dataclasses import asdict
        from app.attendance.application.use_case import PUNCH_FIELDS, ScheduleDayConfiguration

        previous = self.now - timedelta(hours=2)
        latest = SimpleNamespace(**{field: None for field in PUNCH_FIELDS})
        latest.id, latest.clock_in_at, latest.work_date, latest.is_locked = uuid4(), previous, self.now.date(), False
        schedule = ScheduleDayConfiguration(work_type="REG", expected_clock_in_at=None, expected_clock_out_at=None)
        fence = {"shape": "CIRCLE", "latitude": 14.6, "longitude": 121,
                 "radius_meters": 100, "maximum_gps_accuracy_meters": 30}
        self.permit.snapshot.update(geofences=[fence], schedules={self.now.date().isoformat(): snapshot_json(asdict(schedule))})
        self.event.payload["previous_at"] = previous.isoformat()
        self.session.scalar.side_effect = [latest, SimpleNamespace(id=uuid4(), record_status="VALID")]
        self.session.scalars = AsyncMock(return_value=SimpleNamespace(all=lambda: []))
        self.gateway._policy = AsyncMock(return_value=[fence])
        review = {"reviewed_by": str(self.actor.user_id), "capture_time_confirmed": True}
        with patch("app.attendance.infrastructure.offline_gateway.ClockAttendanceUseCase") as clock:
            clock.return_value._resolve_schedule_day = AsyncMock(return_value=schedule)
            clock.return_value.execute = AsyncMock(side_effect=ValueError("Face does not match."))
            with self.assertRaisesRegex(ValueError, "Face does not match"):
                await SqlAlchemyOfflineAttendanceGateway._apply(
                    self.gateway, self.session, self.user, self.device, self.permit, self.event, self.image,
                    review=review,
                )
            clock.return_value.execute.reset_mock(side_effect=True)
            for cutoff in (
                SimpleNamespace(id=uuid4(), status="LOCKED", locked_at=self.now, attendance_finalized_at=None),
                SimpleNamespace(id=uuid4(), status="OPEN", locked_at=None, attendance_finalized_at=self.now),
                SimpleNamespace(id=uuid4(), status="OPEN", locked_at=None, attendance_finalized_at=None),
            ):
                self.session.scalar.side_effect = [latest, uuid4() if cutoff.status == "OPEN" and not cutoff.attendance_finalized_at else None]
                self.session.scalars.return_value = SimpleNamespace(all=lambda: [cutoff])
                with self.assertRaisesRegex(ValueError, "Payroll is locked, finalized, or already processed"):
                    await SqlAlchemyOfflineAttendanceGateway._apply(
                        self.gateway, self.session, self.user, self.device, self.permit, self.event, self.image,
                        review=review,
                    )
            clock.return_value.execute.assert_not_awaited()
            self.session.scalar.side_effect = [latest, SimpleNamespace(id=latest.id, record_status="INVALID")]
            self.session.scalars.return_value = SimpleNamespace(all=lambda: [])
            clock.return_value.execute.return_value = SimpleNamespace(action="clock_out")
            with self.assertRaisesRegex(ValueError, "attendance record is not valid"):
                await SqlAlchemyOfflineAttendanceGateway._apply(
                    self.gateway, self.session, self.user, self.device, self.permit, self.event, self.image,
                    review=review,
                )
            self.assertEqual(self.event.status, "NEEDS_REVIEW")
            self.assertIsNone(self.event.attendance_id)
            self.assertIsNotNone(self.event.encrypted_photo)
            self.session.scalar.side_effect = [latest, None]
            with self.assertRaisesRegex(ValueError, "could not be verified"):
                await SqlAlchemyOfflineAttendanceGateway._apply(
                    self.gateway, self.session, self.user, self.device, self.permit, self.event, self.image,
                    review=review,
                )
            record = SimpleNamespace(id=latest.id, record_status="VALID")
            self.session.scalar.side_effect = [latest, record]
            await SqlAlchemyOfflineAttendanceGateway._apply(
                self.gateway, self.session, self.user, self.device, self.permit, self.event, self.image,
                review=review,
            )
            query = self.session.scalar.await_args.args[0]
            self.assertIn("clock_out_at", str(query))
            self.assertIn(str(self.event.id), query.compile().params.values())
        data = clock.return_value.execute.await_args.args[0]
        self.assertEqual(data.captured_at, self.now)
        self.assertEqual(data.requested_action, "clock_out")
        self.assertTrue(data.enforce_geofence)
        self.assertEqual(data.actor_id, self.actor.user_id)
        self.assertEqual(data.punch_metadata["offline_approval"], review)
        self.assertEqual(self.event.status, "ACCEPTED")
        self.assertEqual(self.event.attendance_id, record.id)

    async def test_reviewed_historical_clock_out_uses_original_shift_not_newer_clock_in(self):
        from dataclasses import asdict
        from app.attendance.application.use_case import PUNCH_FIELDS, ScheduleDayConfiguration

        captured = datetime(2026, 12, 30, 9, 6, 10, tzinfo=timezone.utc)
        previous = captured.replace(hour=0, minute=46, second=23)
        newer = datetime(2027, 1, 2, 0, 3, 31, tzinfo=timezone.utc)
        historical = SimpleNamespace(**{field: None for field in PUNCH_FIELDS})
        historical.id, historical.clock_in_at = uuid4(), previous
        historical.work_date, historical.is_locked = captured.date(), False
        latest = SimpleNamespace(**{field: None for field in PUNCH_FIELDS})
        latest.id, latest.clock_in_at = uuid4(), newer
        latest.work_date, latest.is_locked = newer.date(), False
        schedule = ScheduleDayConfiguration(work_type="REG", expected_clock_in_at=None, expected_clock_out_at=None)
        fence = {"shape": "CIRCLE", "latitude": 14.6, "longitude": 121,
                 "radius_meters": 100, "maximum_gps_accuracy_meters": 30}
        self.permit.snapshot.update(
            geofences=[fence], schedules={captured.date().isoformat(): snapshot_json(asdict(schedule))},
            last_attendance={"clock_in_at": previous.isoformat()},
        )
        self.event.captured_at = captured
        self.event.received_at = newer
        self.event.payload.update(captured_at=captured.isoformat(), gps_at=captured.isoformat(),
                                  previous_at=previous.isoformat())
        self.gateway._policy = AsyncMock(return_value=[fence])
        record = SimpleNamespace(id=historical.id, record_status="VALID")

        queries = []

        async def scalar(statement):
            queries.append(statement)
            if len(queries) == 1:
                return historical if captured in statement.compile().params.values() else latest
            return record

        self.session.scalar.side_effect = scalar
        review = {"reviewed_by": str(self.actor.user_id), "capture_time_confirmed": True}
        with patch("app.attendance.infrastructure.offline_gateway.ClockAttendanceUseCase") as clock:
            clock.return_value._resolve_schedule_day = AsyncMock(return_value=schedule)
            clock.return_value.execute = AsyncMock(return_value=SimpleNamespace(action="clock_out"))
            historical.is_locked = True
            with self.assertRaisesRegex(ValueError, "locked"):
                await SqlAlchemyOfflineAttendanceGateway._apply(
                    self.gateway, self.session, self.user, self.device, self.permit, self.event, self.image,
                    review=review,
                )
            clock.return_value.execute.assert_not_awaited()
            historical.is_locked = False
            queries.clear()
            await SqlAlchemyOfflineAttendanceGateway._apply(
                self.gateway, self.session, self.user, self.device, self.permit, self.event, self.image,
                review=review,
            )
        data = clock.return_value.execute.await_args.args[0]
        self.assertEqual(data.captured_at, captured)
        self.assertEqual(data.target_attendance_id, historical.id)
        self.assertEqual(self.event.attendance_id, historical.id)
        self.assertEqual(self.event.status, "ACCEPTED")

    async def test_historical_review_still_rejects_later_punch_on_original_shift(self):
        from app.attendance.application.use_case import PUNCH_FIELDS

        captured = self.now - timedelta(days=3)
        previous = captured - timedelta(hours=9)
        latest = SimpleNamespace(**{field: None for field in PUNCH_FIELDS})
        latest.id, latest.clock_in_at = uuid4(), previous
        latest.meal_break_in_at = captured + timedelta(minutes=5)
        latest.work_date, latest.is_locked = captured.date(), False
        fence = {"shape": "CIRCLE", "latitude": 14.6, "longitude": 121,
                 "radius_meters": 100, "maximum_gps_accuracy_meters": 30}
        self.permit.snapshot.update(
            geofences=[fence], issued_at=(previous - timedelta(minutes=1)).isoformat(),
            last_attendance={"clock_in_at": previous.isoformat()},
        )
        self.event.captured_at = captured
        self.event.payload.update(captured_at=captured.isoformat(), gps_at=captured.isoformat(),
                                  previous_at=previous.isoformat())
        self.gateway._policy = AsyncMock(return_value=[fence])
        self.session.scalar.return_value = latest
        with self.assertRaisesRegex(ValueError, "after this phone last synced"):
            await SqlAlchemyOfflineAttendanceGateway._apply(
                self.gateway, self.session, self.user, self.device, self.permit, self.event, self.image,
                review={"reviewed_by": str(self.actor.user_id), "capture_time_confirmed": True},
            )
        self.assertEqual(self.event.status, "NEEDS_REVIEW")

    async def test_time_confirmation_does_not_override_device_gps_or_sequence_failures(self):
        fence = {"shape": "CIRCLE", "latitude": 14.6, "longitude": 121,
                 "radius_meters": 100, "maximum_gps_accuracy_meters": 30}
        self.permit.snapshot["geofences"] = [fence]
        self.gateway._policy = AsyncMock(return_value=[fence])
        review = {"reviewed_by": str(self.actor.user_id), "capture_time_confirmed": True}
        self.device.is_active = False
        with self.assertRaisesRegex(ValueError, "eligibility"):
            await SqlAlchemyOfflineAttendanceGateway._apply(
                self.gateway, self.session, self.user, self.device, self.permit, self.event, self.image, review=review,
            )
        self.device.is_active = True
        self.event.payload["latitude"] = 0
        with self.assertRaisesRegex(ValueError, "boundary"):
            await SqlAlchemyOfflineAttendanceGateway._apply(
                self.gateway, self.session, self.user, self.device, self.permit, self.event, self.image, review=review,
            )
        self.event.payload["latitude"] = 14.6
        self.event.payload["previous_at"] = (self.now - timedelta(hours=2)).isoformat()
        self.session.scalar.return_value = None
        with self.assertRaisesRegex(ValueError, "Approve any earlier offline punch"):
            await SqlAlchemyOfflineAttendanceGateway._apply(
                self.gateway, self.session, self.user, self.device, self.permit, self.event, self.image, review=review,
            )


class OfflineIngestionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.user_id, self.device_id, self.permit_id = uuid4(), uuid4(), uuid4()
        self.private_key = ec.generate_private_key(ec.SECP256R1())
        numbers = self.private_key.public_key().public_numbers()

        def encoded(value):
            return base64.urlsafe_b64encode(value.to_bytes(32, "big")).decode().rstrip("=")
        self.credential = SimpleNamespace(public_key_jwk={
            "kty": "EC", "crv": "P-256", "x": encoded(numbers.x), "y": encoded(numbers.y),
        })
        self.user = SimpleNamespace(id=self.user_id, employee_id=uuid4(), is_active=True, account_status="ACTIVE")
        self.device = SimpleNamespace(
            id=self.device_id, device_uuid="phone", platform="ANDROID", is_active=True,
            registration_status="APPROVED", revoked_at=None,
        )
        self.session = FakeSession()
        self.gateway = SqlAlchemyOfflineAttendanceGateway(FakeUow(self.session), Mock())
        self.gateway._device = AsyncMock(return_value=(self.user, self.device, self.credential))
        self.gateway._apply = AsyncMock(side_effect=self.apply)
        now = datetime.now(timezone.utc)
        snapshot = {
            "issued_at": (now - timedelta(hours=1)).isoformat(),
            "expires_at": (now + timedelta(hours=23)).isoformat(),
        }
        self.session.permits[self.permit_id] = OfflinePermitModel(
            id=self.permit_id, user_id=self.user_id, device_id=self.device_id,
            snapshot=snapshot, issued_at=now - timedelta(hours=1), expires_at=now + timedelta(hours=23),
        )
        token = jwt.encode(
            {"aud": "magnus-offline-v1", "permit_id": str(self.permit_id), "snapshot_hash": fingerprint(snapshot)},
            settings.SECRET_KEY, algorithm=settings.ALGORITHM,
        )
        self.image = b"test photo bytes"
        self.payload = {
            "event_id": str(uuid4()), "user_id": str(self.user_id), "device_uuid": "phone",
            "permit_token": token, "captured_at": now.isoformat(), "gps_at": now.isoformat(),
            "latitude": 14.6, "longitude": 121, "accuracy": 10, "action": "clock_in",
            "sequence": 1, "photo_hash": hashlib.sha256(self.image).hexdigest(),
            "previous_at": None, "clock_trusted": True,
        }
        self.lock = patch("app.attendance.infrastructure.offline_gateway.lock_attendance_user", new=AsyncMock())
        self.lock.start()
        self.addCleanup(self.lock.stop)

    async def apply(self, session, user, device, permit, event, image):
        session.effects.append(event.id)
        event.status = "ACCEPTED"
        event.encrypted_photo = None

    def signed(self, payload=None):
        text = json.dumps(payload or self.payload, separators=(",", ":"))
        signature = self.private_key.sign(event_message(text), ec.ECDSA(hashes.SHA256()))
        r, s = decode_dss_signature(signature)
        raw = r.to_bytes(32, "big") + s.to_bytes(32, "big")
        return text, base64.urlsafe_b64encode(raw).decode().rstrip("=")

    async def submit(self, payload=None, image=None):
        text, signature = self.signed(payload)
        return await self.gateway.ingest(self.user_id, text, signature, image or self.image)

    async def test_duplicate_upload_returns_same_receipt_and_does_not_apply_twice(self):
        first = await self.submit()
        second = await self.submit()
        self.assertEqual(first, second)
        self.assertEqual(first["status"], "ACCEPTED")
        self.assertEqual(len(self.session.events), 1)
        self.assertEqual(len(self.session.effects), 1)
        self.gateway._apply.assert_awaited_once()

    async def test_event_id_reuse_with_changed_payload_is_rejected(self):
        await self.submit()
        with self.assertRaisesRegex(ValueError, "different content"):
            await self.submit({**self.payload, "accuracy": 11})

    async def test_tampered_signature_photo_and_employee_are_rejected(self):
        text, signature = self.signed()
        with self.assertRaisesRegex(ValueError, "signature"):
            await self.gateway.ingest(self.user_id, text.replace('"sequence":1', '"sequence":2'), signature, self.image)
        with self.assertRaisesRegex(ValueError, "photo"):
            await self.submit(image=b"changed photo")
        with self.assertRaisesRegex(ValueError, "authenticated employee"):
            await self.submit({**self.payload, "user_id": str(uuid4())})
        self.assertEqual(len(self.session.events), 0)

    async def test_locked_or_conflicting_event_is_retained_and_attendance_effect_is_rolled_back(self):
        async def locked(session, user, device, permit, event, image):
            session.effects.append("must be rolled back")
            raise ValueError("Payroll is locked; HR review required.")
        self.gateway._apply.side_effect = locked
        result = await self.submit()
        self.assertEqual(result["status"], "NEEDS_REVIEW")
        self.assertIn("locked", result["reason"])
        self.assertEqual(self.session.effects, [])
        stored = next(iter(self.session.events.values()))
        self.assertNotEqual(stored.encrypted_photo, self.image)
        self.assertEqual(photo_cipher().decrypt(stored.encrypted_photo), self.image)

    async def test_expired_capture_gets_durable_rejection_without_applying_attendance(self):
        permit = self.session.permits[self.permit_id]
        result = await self.submit({**self.payload, "captured_at": permit.snapshot["expires_at"]})
        self.assertEqual(result["status"], "REJECTED")
        self.gateway._apply.assert_not_awaited()
        self.assertIsNone(next(iter(self.session.events.values())).encrypted_photo)

    async def test_changed_permit_snapshot_is_rejected(self):
        self.session.permits[self.permit_id].snapshot["expires_at"] = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
        with self.assertRaisesRegex(ValueError, "authorization"):
            await self.submit()

    async def test_database_failure_does_not_return_a_success_receipt(self):
        self.session.flush.side_effect = RuntimeError("Database unavailable")
        with self.assertRaisesRegex(RuntimeError, "Database unavailable"):
            await self.submit()
        self.assertEqual(self.session.events, {})

    async def test_bound_attendance_uow_never_commits_or_closes_ingestion_session(self):
        async with TransactionAttendanceUow(self.session) as bound:
            self.assertIs(bound.session, self.session)
        self.session.commit.assert_not_awaited()
        self.session.rollback.assert_not_awaited()
        self.session.close.assert_not_awaited()

    async def test_preparation_issues_signed_24_hour_device_bound_snapshot(self):
        self.gateway._policy = AsyncMock(return_value=[{"shape": "CIRCLE"}])
        self.gateway._schedules = AsyncMock(return_value={})
        with patch("app.attendance.infrastructure.offline_gateway.GetLastAttendanceUseCase") as get_last:
            get_last.return_value.execute = AsyncMock(return_value=None)
            result = await self.gateway.prepare(self.user_id, self.device.device_uuid)
        snapshot = result["snapshot"]
        self.assertEqual(snapshot["user_id"], str(self.user_id))
        self.assertEqual(snapshot["device_uuid"], self.device.device_uuid)
        self.assertEqual(datetime.fromisoformat(snapshot["expires_at"]) - datetime.fromisoformat(snapshot["issued_at"]), timedelta(hours=24))
        claims = jwt.decode(result["token"], settings.SECRET_KEY, algorithms=[settings.ALGORITHM], audience="magnus-offline-v1")
        self.assertEqual(claims["snapshot_hash"], fingerprint(snapshot))
        self.assertIn(UUID(snapshot["permit_id"]), self.session.permits)

    async def test_preparation_does_not_authorize_web_unapproved_or_inactive_devices(self):
        for changes in ({"platform": "WEB"}, {"registration_status": "PENDING"}, {"is_active": False}):
            with self.subTest(changes=changes):
                original = {key: getattr(self.device, key) for key in changes}
                for key, value in changes.items():
                    setattr(self.device, key, value)
                with self.assertRaisesRegex(ValueError, "approved Android/iOS"):
                    await self.gateway.prepare(self.user_id, self.device.device_uuid)
                for key, value in original.items():
                    setattr(self.device, key, value)

    async def test_revoked_device_and_lost_clock_reference_require_review_before_punching(self):
        permit = self.session.permits[self.permit_id]
        event = OfflinePunchEventModel(id=uuid4(), payload=self.payload, received_at=datetime.now(timezone.utc))
        self.device.registration_status = "REVOKED"
        with self.assertRaisesRegex(ValueError, "eligibility changed"):
            await SqlAlchemyOfflineAttendanceGateway._apply(
                self.gateway, self.session, self.user, self.device, permit, event, self.image,
            )
        self.device.registration_status = "APPROVED"
        event.payload = {**self.payload, "clock_trusted": False}
        captured_at = datetime.fromisoformat(self.payload["captured_at"])
        event.received_at = captured_at + timedelta(minutes=30)
        with self.assertRaisesRegex(ValueError, "time reference"):
            await SqlAlchemyOfflineAttendanceGateway._apply(
                self.gateway, self.session, self.user, self.device, permit, event, self.image,
            )
        # Received promptly, the punch gets past the clock check to the next one.
        event.received_at = captured_at + timedelta(seconds=54)
        permit.snapshot["geofences"] = []
        self.gateway._policy = AsyncMock(return_value=[{"changed": True}])
        with self.assertRaisesRegex(ValueError, "location rules changed"):
            await SqlAlchemyOfflineAttendanceGateway._apply(
                self.gateway, self.session, self.user, self.device, permit, event, self.image,
            )

    async def test_conflicting_previous_punch_and_locked_attendance_are_preserved_for_review(self):
        from app.attendance.application.use_case import PUNCH_FIELDS
        permit = self.session.permits[self.permit_id]
        fence = {"shape": "CIRCLE", "latitude": 14.6, "longitude": 121,
                 "radius_meters": 100, "maximum_gps_accuracy_meters": 30}
        permit.snapshot["geofences"] = [fence]
        self.gateway._policy = AsyncMock(return_value=[fence])
        previous = datetime.now(timezone.utc) - timedelta(minutes=30)
        latest = SimpleNamespace(**{field: None for field in PUNCH_FIELDS})
        latest.clock_in_at = previous
        latest.is_locked = True
        self.session.scalar.return_value = latest
        event = OfflinePunchEventModel(id=uuid4(), payload=self.payload,
                                        captured_at=datetime.now(timezone.utc))
        with self.assertRaisesRegex(ValueError, "after this phone last synced"):
            await SqlAlchemyOfflineAttendanceGateway._apply(
                self.gateway, self.session, self.user, self.device, permit, event, self.image,
            )
        event.payload = {**self.payload, "action": "clock_out", "previous_at": previous.isoformat()}
        with self.assertRaisesRegex(ValueError, "locked"):
            await SqlAlchemyOfflineAttendanceGateway._apply(
                self.gateway, self.session, self.user, self.device, permit, event, self.image,
            )

    async def test_processed_payroll_blocks_mutation_even_if_attendance_is_not_locked(self):
        from dataclasses import asdict
        from app.attendance.application.use_case import PUNCH_FIELDS, ScheduleDayConfiguration
        captured = datetime.now(timezone.utc)
        previous = captured - timedelta(hours=2)
        latest = SimpleNamespace(**{field: None for field in PUNCH_FIELDS})
        latest.clock_in_at, latest.work_date, latest.is_locked = previous, captured.date(), False
        schedule = ScheduleDayConfiguration(work_type="REG", expected_clock_in_at=None, expected_clock_out_at=None)
        fence = {"shape": "CIRCLE", "latitude": 14.6, "longitude": 121,
                 "radius_meters": 100, "maximum_gps_accuracy_meters": 30}
        permit = self.session.permits[self.permit_id]
        permit.snapshot.update(geofences=[fence], schedules={captured.date().isoformat(): snapshot_json(asdict(schedule))})
        self.gateway._policy = AsyncMock(return_value=[fence])
        self.session.scalar.side_effect = [latest, uuid4()]
        self.session.scalars = AsyncMock(return_value=SimpleNamespace(all=lambda: [SimpleNamespace(
            id=uuid4(), status="OPEN", locked_at=None, attendance_finalized_at=None,
        )]))
        event = OfflinePunchEventModel(id=uuid4(), captured_at=captured, payload={
            **self.payload, "action": "clock_out", "previous_at": previous.isoformat(),
        })
        with patch("app.attendance.infrastructure.offline_gateway.ClockAttendanceUseCase._resolve_schedule_day",
                   new=AsyncMock(return_value=schedule)):
            with self.assertRaisesRegex(ValueError, "already processed"):
                await SqlAlchemyOfflineAttendanceGateway._apply(
                    self.gateway, self.session, self.user, self.device, permit, event, self.image,
                )
        self.assertIsNone(latest.clock_out_at)


class OfflineCaptureUseCaseTests(unittest.IsolatedAsyncioTestCase):
    async def test_targeted_clock_out_selects_original_open_shift(self):
        from backend.tests.test_early_clock_in import EarlyClockInUseCaseTests
        from app.attendance.application.use_case import ClockAttendanceInputDTO
        from app.attendance.domain.entities.attendance import AttendanceEntity

        fixture = EarlyClockInUseCaseTests()
        fixture.setUp()
        captured = fixture.start + timedelta(hours=9)
        original = AttendanceEntity(
            id=uuid4(), user_id=fixture.user_id, work_date=fixture.start.date(),
            clock_in_at=fixture.start, expected_clock_in_at=fixture.start,
            expected_clock_out_at=captured, record_status="VALID",
            punch_metadata={"schedule_context": {"ot_eligible": False}},
        )
        newer = AttendanceEntity(
            id=uuid4(), user_id=fixture.user_id, work_date=(fixture.start + timedelta(days=3)).date(),
            clock_in_at=fixture.start + timedelta(days=3),
        )

        async def find_all(*conditions, **kwargs):
            values = [value for condition in conditions for value in condition.compile().params.values()]
            return [original] if original.id in values else [newer]

        fixture.attendance.find_all.side_effect = find_all
        fixture.attendance.update = AsyncMock(side_effect=lambda record: record)
        with patch("app.attendance.application.use_case.resolve_record_break_rules", new=AsyncMock(return_value=[])):
            result = await fixture.use_case._execute(ClockAttendanceInputDTO(
                user_id=fixture.user_id, image_bytes=b"photo", captured_at=captured,
                requested_action="clock_out", target_attendance_id=original.id,
            ))
        self.assertEqual(result.action, "clock_out")
        self.assertEqual(original.clock_out_at, captured)
        self.assertIsNone(newer.clock_out_at)

    async def test_core_uses_verified_capture_time_instead_of_current_server_time(self):
        from backend.tests.test_early_clock_in import EarlyClockInUseCaseTests
        from app.attendance.application.use_case import ClockAttendanceInputDTO
        fixture = EarlyClockInUseCaseTests()
        fixture.setUp()
        captured_at = fixture.now.astimezone(timezone.utc)
        result = await fixture.use_case._execute(ClockAttendanceInputDTO(
            user_id=fixture.user_id, image_bytes=b"photo",
            captured_at=captured_at, requested_action="clock_in",
        ))
        self.assertEqual(datetime.fromisoformat(result.timestamp), captured_at)
        self.assertEqual(fixture.attendance.add.call_args.args[0].work_date, fixture.now.date())

    async def test_clock_out_event_cannot_turn_into_clock_in_when_no_shift_is_open(self):
        from backend.tests.test_early_clock_in import EarlyClockInUseCaseTests
        from app.attendance.application.use_case import ClockAttendanceInputDTO
        fixture = EarlyClockInUseCaseTests()
        fixture.setUp()
        with self.assertRaisesRegex(ValueError, "conflicts"):
            await fixture.use_case._execute(ClockAttendanceInputDTO(
                user_id=fixture.user_id, image_bytes=b"photo",
                captured_at=fixture.now.astimezone(timezone.utc), requested_action="clock_out",
            ))
        fixture.attendance.add.assert_not_awaited()

    async def test_stale_offline_clock_out_conflicts_instead_of_starting_a_new_shift(self):
        from backend.tests.test_early_clock_in import EarlyClockInUseCaseTests
        from app.attendance.application.use_case import ClockAttendanceInputDTO
        from app.attendance.domain.entities.attendance import AttendanceEntity

        fixture = EarlyClockInUseCaseTests()
        fixture.setUp()
        record = AttendanceEntity(
            user_id=fixture.user_id,
            work_date=(fixture.now - timedelta(days=1)).date(),
            clock_in_at=fixture.now - timedelta(hours=22),
        )
        fixture.attendance.find_all.return_value = [record]
        with self.assertRaisesRegex(ValueError, "conflicts"):
            await fixture.use_case._execute(ClockAttendanceInputDTO(
                user_id=fixture.user_id, image_bytes=b"photo",
                captured_at=fixture.now.astimezone(timezone.utc), requested_action="clock_out",
            ))
        self.assertIsNone(record.clock_out_at)
        fixture.attendance.add.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
