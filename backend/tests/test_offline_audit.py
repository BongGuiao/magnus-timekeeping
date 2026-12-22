import json
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import urlencode
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from sqlalchemy.dialects import postgresql

from app.attendance.infrastructure.offline_models import OfflinePunchEventModel
from app.audit.infrastructure.offline_router import _location_evidence, offline_attendance_audit, router
from app.auth.infrastructure.dependencies import get_current_authorization_use_case, get_current_user_claims
from app.core.generics.uow import get_unit_of_work


def uow_for(session):
    uow = MagicMock(session=session)
    uow.__aenter__ = AsyncMock(return_value=uow)
    uow.__aexit__ = AsyncMock(return_value=False)
    return uow


def compiled(statement):
    return str(statement.compile(
        dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True},
    ))


class OfflineAuditTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.user_id = uuid4()
        self.employee_id = uuid4()
        self.now = datetime.now(timezone.utc)
        self.session = SimpleNamespace(
            execute=AsyncMock(return_value=SimpleNamespace(mappings=lambda: SimpleNamespace(all=lambda: []))),
            scalars=AsyncMock(return_value=SimpleNamespace(all=lambda: [])),
        )
        self.uow = uow_for(self.session)
        self.authorization = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(
            role_codes=["HR_ADMIN"], permission_codes=[], employee_id=self.employee_id,
        )))

    async def report(self, **changes):
        arguments = {
            "from_date": self.now.date(), "to_date": self.now.date(), "scope": "hr",
            "state": "closed", "employee_code": None, "offset": 0, "limit": 50,
            "claims": {"sub": str(self.user_id)}, "authorization": self.authorization,
            "uow": self.uow,
        }
        arguments.update(changes)
        return await offline_attendance_audit(**arguments)

    async def test_closed_event_preserves_review_evidence_without_photo_or_payload(self):
        event = OfflinePunchEventModel(
            id=uuid4(), status="NEEDS_REVIEW", captured_at=self.now, received_at=self.now,
            reviewed_at=self.now, reason="Clock reference lost", review_notes="Handled by correction",
            payload={"action": "clock_in", "clock_trusted": False, "latitude": 14.6},
        )
        row = {
            "event_id": event.id, "employee_code": "0756", "reviewer_code": "SUP-1",
            "action": "clock_in", "clock_trusted": False, "status": event.status,
            "captured_at": event.captured_at, "received_at": event.received_at,
            "reviewed_at": event.reviewed_at, "reason": event.reason,
            "review_notes": event.review_notes, "attendance_id": None,
        }
        self.session.execute.return_value = SimpleNamespace(mappings=lambda: SimpleNamespace(all=lambda: [row]))
        result = await self.report()
        item = result.data["items"][0]
        self.assertEqual((item["employee_code"], item["reviewer_code"]), ("0756", "SUP-1"))
        self.assertEqual(item["review_notes"], "Handled by correction")
        self.assertIsNotNone(item["reviewed_at"])
        self.assertIsNone(item["attendance_id"])
        self.assertNotIn("payload", item)
        self.assertNotIn("encrypted_photo", item)
        statement = compiled(self.session.execute.await_args.args[0])
        self.assertIn("reviewed_at IS NOT NULL", statement)
        self.assertIn("NEEDS_REVIEW", statement)
        self.assertIn(str(self.user_id), statement)
        self.assertNotIn("encrypted_photo", statement)
        self.assertIn("offline_permits.snapshot", statement)
        self.assertNotIn("location.geofences", statement)

    def test_location_evidence_uses_saved_geofences_and_captured_gps(self):
        row = {
            "latitude": 0.0, "longitude": 0.001, "accuracy_meters": 10,
            "geofence_snapshots": [
                {"geofence_name": "Office", "location_type": "OFFICE", "shape": "CIRCLE",
                 "latitude": 0, "longitude": 0, "radius_meters": 130, "maximum_gps_accuracy_meters": 20},
                {"geofence_name": "Other", "location_type": "OFFICE", "shape": "CIRCLE",
                 "latitude": 0, "longitude": 0, "radius_meters": 100, "maximum_gps_accuracy_meters": 20},
                {"geofence_name": "Polygon site", "shape": "POLYGON"},
            ],
        }
        location = _location_evidence(row)
        self.assertEqual((location["latitude"], location["longitude"], location["accuracy_meters"]), (0, 0.001, 10))
        office, other, polygon = location["geofences"]
        self.assertEqual(office["name"], "Office")
        self.assertEqual(office["radius_meters"], 130)
        self.assertAlmostEqual(office["distance_meters"], 111.20, places=2)
        self.assertTrue(office["fits_snapshot"])
        self.assertFalse(other["fits_snapshot"])
        self.assertIsNone(polygon["radius_meters"])
        self.assertIsNone(polygon["distance_meters"])
        self.assertIsNone(polygon["fits_snapshot"])
        self.assertNotIn("geofence_snapshots", row)

    def test_missing_or_invalid_location_evidence_is_not_guessed(self):
        location = _location_evidence({
            "latitude": None, "longitude": 181, "accuracy_meters": 0,
            "geofence_snapshots": [{"geofence_name": "Old", "shape": "CIRCLE"}],
        })
        self.assertIsNone(location["latitude"])
        self.assertIsNone(location["longitude"])
        self.assertIsNone(location["accuracy_meters"])
        self.assertIsNone(location["geofences"][0]["distance_meters"])
        self.assertIsNone(location["geofences"][0]["fits_snapshot"])
        self.assertEqual(_location_evidence({})["geofences"], [])

    async def test_team_scope_filters_to_current_routed_employees_before_pagination(self):
        self.authorization.execute.return_value = SimpleNamespace(
            role_codes=["SUPERVISOR"], permission_codes=["attendance.approve_corrections_team"],
            employee_id=self.employee_id,
        )
        allowed, denied = SimpleNamespace(id=uuid4()), SimpleNamespace(id=uuid4())
        self.session.scalars.return_value = SimpleNamespace(all=lambda: [allowed, denied])
        with patch("app.audit.infrastructure.offline_router.can_review_offline_user",
                   new=AsyncMock(side_effect=[True, False])):
            await self.report(scope="team", state="all", limit=1)
        statement = compiled(self.session.execute.await_args.args[0])
        self.assertIn(str(allowed.id), statement)
        self.assertNotIn(str(denied.id), statement)
        self.assertIn("LIMIT 2", statement)

    async def test_auditor_scope_requires_unambiguous_authorized_company_on_capture_date(self):
        company_id = uuid4()
        with patch("app.audit.infrastructure.offline_router.require_auditor", new=AsyncMock(return_value=object())), \
             patch("app.audit.infrastructure.offline_router.require_auditor_company",
                   new=AsyncMock(return_value=SimpleNamespace(id=company_id))):
            await self.report(scope="auditor", state="all")
        statement = compiled(self.session.execute.await_args.args[0])
        self.assertIn(str(company_id), statement)
        self.assertIn("count(DISTINCT", statement)
        self.assertIn("Asia/Manila", statement)
        self.assertIn("effective_from", statement)
        self.assertIn("separation_date", statement)

    async def test_unauthorized_hr_or_team_scope_is_denied(self):
        self.authorization.execute.return_value = SimpleNamespace(
            role_codes=["EMPLOYEE"], permission_codes=[], employee_id=self.employee_id,
        )
        for scope in ("hr", "team"):
            with self.subTest(scope=scope), self.assertRaises(HTTPException) as error:
                await self.report(scope=scope)
            self.assertEqual(error.exception.status_code, 403)
        self.session.execute.assert_not_awaited()

    async def test_pagination_reports_more_rows_without_losing_closed_status(self):
        self.session.execute.return_value = SimpleNamespace(mappings=lambda: SimpleNamespace(all=lambda: [
            {"event_id": uuid4(), "employee_code": "A", "attendance_id": None},
            {"event_id": uuid4(), "employee_code": "B", "attendance_id": None},
        ]))
        result = await self.report(limit=1)
        self.assertEqual(len(result.data["items"]), 1)
        self.assertEqual(result.data["next_offset"], 1)

    async def test_invalid_date_range_is_rejected(self):
        with self.assertRaises(HTTPException) as error:
            await self.report(from_date=self.now.date(), to_date=self.now.date().replace(year=self.now.year - 1))
        self.assertEqual(error.exception.status_code, 422)

    async def test_http_endpoint_serializes_review_and_rejects_invalid_scope(self):
        event_id = uuid4()
        row = {
            "event_id": event_id, "employee_code": "0756", "action": "clock_in",
            "captured_at": self.now, "received_at": self.now, "status": "NEEDS_REVIEW",
            "reason": "Clock reference lost", "clock_trusted": False, "attendance_id": None,
            "reviewed_at": self.now, "reviewer_code": "SUP-1", "review_notes": "Handled",
            "latitude": 0.0, "longitude": 0.001, "accuracy_meters": 10,
            "geofence_snapshots": [
                {"geofence_name": "Office", "shape": "CIRCLE", "latitude": 0, "longitude": 0,
                 "radius_meters": 130, "maximum_gps_accuracy_meters": 20},
            ],
        }
        self.session.execute.return_value = SimpleNamespace(mappings=lambda: SimpleNamespace(all=lambda: [row]))
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_current_user_claims] = lambda: {"sub": str(self.user_id)}
        app.dependency_overrides[get_current_authorization_use_case] = lambda: self.authorization
        app.dependency_overrides[get_unit_of_work] = lambda: self.uow

        async def get(scope):
            messages = []
            params = urlencode({
                "from_date": self.now.date().isoformat(), "to_date": self.now.date().isoformat(),
                "scope": scope, "state": "closed",
            })
            async def receive():
                return {"type": "http.request", "body": b"", "more_body": False}
            async def send(message):
                messages.append(message)
            path = "/attendance/audit/offline"
            await app({
                "type": "http", "method": "GET", "path": path, "raw_path": path.encode(),
                "root_path": "", "query_string": params.encode(), "headers": [],
                "scheme": "http", "http_version": "1.1", "client": ("test", 1),
                "server": ("test", 80),
            }, receive, send)
            return messages[0]["status"], json.loads(messages[-1]["body"])

        status, response = await get("hr")
        self.assertEqual(status, 200)
        self.assertEqual(response["data"]["items"][0]["event_id"], str(event_id))
        self.assertEqual(response["data"]["items"][0]["reviewer_code"], "SUP-1")
        self.assertEqual(response["data"]["items"][0]["location"]["geofences"][0]["distance_meters"], 111.2)
        self.assertEqual((await get("unrestricted"))[0], 422)
