import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.dialects import postgresql

from app.audit.infrastructure.dependencies import get_audit_es_client
from app.auth.infrastructure.dependencies import get_current_authorization_use_case, get_current_user_claims
from app.core.generics.uow import get_unit_of_work
from app.filemaintenance.devices.domain.entities.device import DeviceEntity
from app.filemaintenance.devices.infrastructure.db_model import DeviceModel, DeviceReviewDecisionModel
from app.filemaintenance.devices.infrastructure.router import router

MODULE = "app.filemaintenance.devices.infrastructure.router"


class MobileDeviceManagementTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.actor_id, self.device_id = uuid4(), uuid4()
        self.device = DeviceEntity(
            id=self.device_id, device_uuid="synthetic-phone", platform="ANDROID",
            device_name="Test phone", employee_id=uuid4(), registration_status="APPROVED",
            registered_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        )
        self.repo = SimpleNamespace(find_one=AsyncMock(return_value=self.device), update=AsyncMock(side_effect=lambda entity: entity))
        self.uow = AsyncMock()
        self.uow.__aenter__.return_value = self.uow
        self.uow.get_repo = MagicMock(return_value=self.repo)
        self.uow.session.scalar.return_value = 1
        self.authorization = AsyncMock()
        self.authorization.execute.return_value = SimpleNamespace(role_codes=["SYSTEM_ADMIN"])
        self.app = FastAPI()
        self.app.include_router(router)
        self.app.dependency_overrides[get_current_user_claims] = lambda: {
            "sub": str(self.actor_id), "email": "admin@example.invalid", "role": "admin",
        }
        self.app.dependency_overrides[get_current_authorization_use_case] = lambda: self.authorization
        self.app.dependency_overrides[get_unit_of_work] = lambda: self.uow
        self.app.dependency_overrides[get_audit_es_client] = lambda: None
        self.client = AsyncClient(transport=ASGITransport(app=self.app), base_url="http://test")

    async def asyncTearDown(self):
        await self.client.aclose()

    async def test_list_preserves_employee_details_unlinked_devices_and_all_statuses(self):
        linked = DeviceModel(
            id=self.device_id, device_uuid="synthetic-phone", device_name="Test phone",
            employee_id=self.device.employee_id, platform="ANDROID", registration_status="APPROVED", is_active=True,
        )
        unlinked = DeviceModel(
            id=uuid4(), device_uuid="unlinked-phone", platform="IOS",
            registration_status="REVOKED", is_active=False, revocation_reason="Replaced",
        )
        self.uow.session.execute.return_value = MagicMock(all=lambda: [
            (linked, "TEST-001", "Test", "Employee"), (unlinked, None, None, None),
        ])
        response = await self.client.get("/devices/mobile")
        self.assertEqual(response.status_code, 200, response.text)
        devices = response.json()["data"]
        self.assertEqual(devices[0]["employee_no"], "TEST-001")
        self.assertEqual(devices[0]["employee_first_name"], "Test")
        self.assertEqual(devices[1]["registration_status"], "REVOKED")
        self.assertIsNone(devices[1]["employee_no"])
        self.assertEqual(devices[1]["revocation_reason"], "Replaced")
        statement = self.uow.session.execute.await_args.args[0]
        sql = str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
        self.assertIn("LEFT OUTER JOIN hr.employees", sql)
        self.assertIn("platform IN ('ANDROID', 'IOS')", sql)
        self.assertNotIn("registration_status =", sql)
        self.assertNotIn("device_credentials", sql)

    async def test_approved_employee_devices_are_filtered_without_a_result_limit(self):
        device = DeviceModel(
            id=self.device_id, device_uuid="synthetic-phone", device_name="Test phone",
            employee_id=self.device.employee_id, platform="ANDROID", registration_status="APPROVED", is_active=True,
        )
        self.uow.session.scalars.return_value = MagicMock(all=lambda: [device])
        response = await self.client.get("/devices/approved", params={"employee_id": str(self.device.employee_id)})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["data"][0]["device_uuid"], "synthetic-phone")
        statement = self.uow.session.scalars.await_args.args[0]
        sql = str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
        self.assertIn(str(self.device.employee_id), sql)
        self.assertIn("registration_status = 'APPROVED'", sql)
        self.assertNotIn("LIMIT", sql)

    async def test_approved_employee_devices_require_admin(self):
        self.app.dependency_overrides[get_current_user_claims] = lambda: {
            "sub": str(self.actor_id), "email": "employee@example.invalid", "role": "employee",
        }
        response = await self.client.get("/devices/approved", params={"employee_id": str(self.device.employee_id)})
        self.assertEqual(response.status_code, 403)
        self.uow.session.scalars.assert_not_awaited()

    async def test_review_decisions_record_retain_and_revoke(self):
        pending = DeviceModel(
            id=uuid4(), employee_id=self.device.employee_id, device_uuid="new-phone",
            platform="ANDROID", registration_status="PENDING", is_active=True,
        )
        for choice in ("RETAIN", "REVOKE"):
            with self.subTest(choice=choice):
                existing = DeviceModel(
                    id=self.device_id, employee_id=self.device.employee_id, device_uuid="old-phone",
                    platform="ANDROID", registration_status="APPROVED", is_active=True,
                )
                self.uow.session.scalars.return_value = MagicMock(all=lambda: [pending, existing])
                self.uow.session.add = MagicMock()
                response = await self.client.post(f"/devices/{self.device_id}/review-decision", json={
                    "pending_device_id": str(pending.id), "decision": choice,
                    "reason": " Replaced " if choice == "REVOKE" else "  ",
                })
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["data"]["registration_status"],
                                 "APPROVED" if choice == "RETAIN" else "REVOKED")
                event = self.uow.session.add.call_args.args[0]
                self.assertIsInstance(event, DeviceReviewDecisionModel)
                self.assertEqual((event.pending_device_id, event.reviewed_device_id, event.actor_id, event.decision),
                                 (pending.id, existing.id, self.actor_id, choice))
                self.assertEqual(event.reason, "Replaced" if choice == "REVOKE" else None)
                self.assertEqual(existing.registration_status, "REVOKED" if choice == "REVOKE" else "APPROVED")
                if choice == "REVOKE":
                    self.assertEqual(existing.revoked_by, self.actor_id)
                    self.assertEqual(existing.revocation_reason, "Replaced")
                    self.assertIsNotNone(existing.revoked_at)
                statement = self.uow.session.scalars.await_args.args[0]
                self.assertIn("FOR UPDATE", str(statement.compile(dialect=postgresql.dialect())))

    async def test_review_rejects_stale_unrelated_or_invalid_devices(self):
        pending = DeviceModel(
            id=uuid4(), employee_id=self.device.employee_id, device_uuid="new-phone",
            platform="ANDROID", registration_status="PENDING", is_active=True,
        )
        existing = DeviceModel(
            id=self.device_id, employee_id=self.device.employee_id, device_uuid="old-phone",
            platform="ANDROID", registration_status="APPROVED", is_active=True,
        )
        self.uow.session.add = MagicMock()
        for pending_status, existing_status, employee_id in (
            ("REJECTED", "APPROVED", self.device.employee_id),
            ("PENDING", "REVOKED", self.device.employee_id),
            ("PENDING", "APPROVED", uuid4()),
        ):
            pending.registration_status = pending_status
            existing.registration_status = existing_status
            existing.employee_id = employee_id
            self.uow.session.scalars.return_value = MagicMock(all=lambda: [pending, existing])
            response = await self.client.post(f"/devices/{self.device_id}/review-decision", json={
                "pending_device_id": str(pending.id), "decision": "RETAIN",
            })
            self.assertEqual(response.status_code, 409, response.text)
        response = await self.client.post(f"/devices/{self.device_id}/review-decision", json={
            "pending_device_id": str(pending.id), "decision": "REVOKE", "reason": "  ",
        })
        self.assertEqual(response.status_code, 422)
        self.uow.session.add.assert_not_called()

    async def test_review_decision_requires_admin(self):
        self.app.dependency_overrides[get_current_user_claims] = lambda: {
            "sub": str(self.actor_id), "email": "employee@example.invalid", "role": "employee",
        }
        response = await self.client.post(f"/devices/{self.device_id}/review-decision", json={
            "pending_device_id": str(uuid4()), "decision": "RETAIN",
        })
        self.assertEqual(response.status_code, 403)
        self.uow.session.scalars.assert_not_awaited()

    async def test_current_system_admin_role_is_required_for_both_actions(self):
        for roles in (["EMPLOYEE"], ["HR_ADMIN"], []):
            with self.subTest(roles=roles):
                self.authorization.execute.return_value = SimpleNamespace(role_codes=roles)
                self.assertEqual((await self.client.get("/devices/mobile")).status_code, 403)
                response = await self.client.post(f"/devices/mobile/{self.device_id}/revoke", json={"reason": "Lost phone"})
                self.assertEqual(response.status_code, 403)
        self.uow.session.execute.assert_not_awaited()
        self.repo.update.assert_not_awaited()

    async def test_anonymous_access_is_rejected(self):
        self.app.dependency_overrides.pop(get_current_user_claims)
        self.assertIn((await self.client.get("/devices/mobile")).status_code, (401, 403))
        response = await self.client.post(f"/devices/mobile/{self.device_id}/revoke", json={"reason": "Lost phone"})
        self.assertIn(response.status_code, (401, 403))
        self.repo.update.assert_not_awaited()

    async def test_revoke_reuses_lifecycle_records_actor_reason_and_audit(self):
        with patch(f"{MODULE}.refresh_pending_device_snapshot") as snapshot, \
             patch(f"{MODULE}.log_entity_action", new_callable=AsyncMock) as audit:
            response = await self.client.post(f"/devices/mobile/{self.device_id}/revoke", json={"reason": " Lost phone "})
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()["data"]
        self.assertEqual(result["registration_status"], "REVOKED")
        self.assertEqual(result["revocation_reason"], "Lost phone")
        self.assertEqual(result["revoked_by"], str(self.actor_id))
        self.assertIsNotNone(result["revoked_at"])
        saved = self.repo.update.await_args.args[0]
        self.assertEqual(saved.registered_at, self.device.registered_at)
        self.assertEqual(saved.updated_by, self.actor_id)
        snapshot.delay.assert_called_once()
        audit.assert_awaited_once()
        self.assertEqual(audit.await_args.kwargs["resource_id"], self.device_id)

    async def test_blank_reason_missing_device_and_web_device_are_not_revoked(self):
        for reason in ("", "   "):
            response = await self.client.post(f"/devices/mobile/{self.device_id}/revoke", json={"reason": reason})
            self.assertEqual(response.status_code, 422)
        for device in (None, DeviceEntity(device_uuid="browser", platform="WEB")):
            self.repo.find_one.return_value = device
            response = await self.client.post(f"/devices/mobile/{self.device_id}/revoke", json={"reason": "Lost phone"})
            self.assertEqual(response.status_code, 404)
        self.repo.update.assert_not_awaited()
