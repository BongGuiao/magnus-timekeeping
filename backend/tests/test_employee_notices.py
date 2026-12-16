from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import httpx
from fastapi import FastAPI
from sqlalchemy import text, true
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool
import unittest

from app.attendance.infrastructure import notice_router
from app.attendance.infrastructure.notice_models import NoticeModel
from app.auth.infrastructure.dependencies import get_current_user_claims
from app.core.config import settings
from app.core.database import init_db_models
from app.core.generics.uow import get_unit_of_work


class EmployeeNoticeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        init_db_models()
        self.engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
        self.addAsyncCleanup(self.engine.dispose)
        self.connection = await self.engine.connect()
        self.addAsyncCleanup(self.connection.close)
        self.transaction = await self.connection.begin()
        self.addAsyncCleanup(self.transaction.rollback)
        await self.connection.execute(text(
            "CREATE TEMP TABLE users ("
            "id uuid PRIMARY KEY, employee_id uuid, is_active boolean, account_status text, "
            "username text, email text, password_hash text, failed_login_count int, locked_until timestamptz, "
            "last_login_at timestamptz, mfa_enabled boolean, password_changed_at timestamptz, created_at timestamptz, "
            "created_by uuid, updated_at timestamptz, updated_by uuid, row_version int)"
        ))
        await self.connection.execute(text(
            "CREATE TEMP TABLE employees (id uuid PRIMARY KEY, employee_no text, first_name text, last_name text, "
            "is_active boolean DEFAULT true, record_status text DEFAULT 'ACTIVE')"
        ))
        await self.connection.execute(text("CREATE TEMP TABLE tardiness_cases (id uuid PRIMARY KEY)"))
        await self.connection.execute(text(
            "CREATE TEMP TABLE absence_streak_alerts (id uuid PRIMARY KEY, employee_id uuid, company_id uuid)"
        ))
        await self.connection.execute(text(
            "CREATE TEMP TABLE roles (id uuid PRIMARY KEY, role_code text, is_active boolean)"
        ))
        await self.connection.execute(text(
            "CREATE TEMP TABLE user_roles (id uuid PRIMARY KEY, user_id uuid, role_id uuid, company_id uuid, "
            "org_unit_id uuid, effective_from date, effective_to date)"
        ))
        await self.connection.execute(text(
            "CREATE TEMP TABLE employment_assignments (id uuid PRIMARY KEY, employee_id uuid, company_id uuid, "
            "org_unit_id uuid, supervisor_employee_id uuid, is_active boolean, status text, "
            "effective_from date, effective_to date, separation_date date)"
        ))
        await self.connection.execute(text(
            "CREATE TEMP TABLE org_units (id uuid PRIMARY KEY, company_id uuid, parent_org_unit_id uuid, "
            "org_unit_code text, org_unit_name text, org_unit_type text, manager_employee_id uuid, "
            "manager_is_approver boolean DEFAULT true, excluded_approval_org_unit_ids uuid[] DEFAULT '{}', "
            "cost_center_code text, created_at timestamptz, created_by uuid, updated_at timestamptz, "
            "updated_by uuid, row_version int, deleted_by uuid, "
            "is_active boolean, status text, deleted_at timestamptz, effective_from date, effective_to date)"
        ))
        await self.connection.execute(text(
            "CREATE TEMP TABLE attendance_records ("
            "id uuid PRIMARY KEY, user_id uuid, work_date date, record_status text, "
            "clock_in_at timestamptz, clock_out_at timestamptz, "
            "corrected_clock_in_at timestamptz, corrected_clock_out_at timestamptz)"
        ))
        await self.connection.execute(text("CREATE TEMP TABLE notice_templates (id uuid PRIMARY KEY)"))
        self.connection = await self.connection.execution_options(
            schema_translate_map={
                "identity": "pg_temp",
                "hr": "pg_temp",
                "attendance": "pg_temp",
                "core": "pg_temp",
            }
        )
        await self.connection.run_sync(lambda conn: NoticeModel.__table__.create(conn))
        self.session = AsyncSession(bind=self.connection)
        self.addAsyncCleanup(self.session.close)

        self.user_id = uuid4()
        self.employee_id = uuid4()
        self.other_employee_id = uuid4()
        for employee_id in (self.employee_id, self.other_employee_id):
            await self.session.execute(
                text("INSERT INTO pg_temp.employees (id, employee_no, first_name, last_name) "
                     "VALUES (:id, 'E1', 'Test', 'Employee')"),
                {"id": employee_id},
            )
        await self.session.execute(
            text(
                "INSERT INTO pg_temp.users (id, employee_id, is_active, account_status) "
                "VALUES (:id, :employee_id, true, 'ACTIVE')"
            ),
            {"id": self.user_id, "employee_id": self.employee_id},
        )
        self.template_id = uuid4()
        self.case_id = uuid4()
        await self.session.execute(
            text("INSERT INTO pg_temp.notice_templates (id) VALUES (:id)"),
            {"id": self.template_id},
        )
        await self.session.execute(
            text("INSERT INTO pg_temp.tardiness_cases (id) VALUES (:id)"),
            {"id": self.case_id},
        )
        self.notice = NoticeModel(
            case_id=self.case_id,
            module="TARDINESS",
            employee_id=self.employee_id,
            template_id=self.template_id,
            template_name="Notice to Explain",
            field_values={},
            rendered_html="<p>Official notice</p>",
        )
        self.other_notice = NoticeModel(
            case_id=uuid4(),
            module="TARDINESS",
            employee_id=self.other_employee_id,
            template_id=self.template_id,
            template_name="Other notice",
            field_values={},
            rendered_html="<p>Private</p>",
        )
        await self.session.execute(
            text("INSERT INTO pg_temp.tardiness_cases (id) VALUES (:id)"),
            {"id": self.other_notice.case_id},
        )
        self.session.add_all((self.notice, self.other_notice))
        await self.session.flush()

        class UnitOfWork:
            async def __aenter__(inner):
                return SimpleNamespace(session=self.session)

            async def __aexit__(inner, *args):
                return False

        app = FastAPI()
        self.app = app
        app.include_router(notice_router.router)
        app.dependency_overrides[get_unit_of_work] = lambda: UnitOfWork()
        app.dependency_overrides[get_current_user_claims] = lambda: {"sub": str(self.user_id)}
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        )
        self.addAsyncCleanup(self.client.aclose)

    async def test_only_owned_notices_are_listed_and_opened(self):
        response = await self.client.get("/notices")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([item["id"] for item in response.json()["data"]], [str(self.notice.id)])
        self.assertEqual(
            (await self.client.get(f"/notices/{self.other_notice.id}")).status_code,
            404,
        )

    async def test_read_and_acknowledgement_are_recorded_once(self):
        read = await self.client.post(f"/notices/{self.notice.id}/read")
        self.assertEqual(read.status_code, 200, read.text)
        first_read_at = read.json()["data"]["read_at"]
        self.assertTrue(first_read_at)

        acknowledged = await self.client.post(f"/notices/{self.notice.id}/acknowledge")
        self.assertEqual(acknowledged.status_code, 200, acknowledged.text)
        result = acknowledged.json()["data"]
        self.assertTrue(result["received_at"])
        self.assertTrue(result["due_at"])
        self.assertEqual(result["read_at"], first_read_at)
        await self.session.refresh(self.notice)
        self.assertEqual(self.notice.receipt_method, "MOBILE_APP")
        self.assertEqual(self.notice.receipt_recorded_by, self.user_id)

        received_at = self.notice.received_at
        due_at = self.notice.due_at
        again = await self.client.post(f"/notices/{self.notice.id}/acknowledge")
        self.assertEqual(again.status_code, 200, again.text)
        await self.session.refresh(self.notice)
        self.assertEqual(self.notice.received_at, received_at)
        self.assertEqual(self.notice.due_at, due_at)
        self.assertLess(datetime.now(timezone.utc), due_at)

    async def test_return_to_work_monitoring_matches_first_effective_clock_in_after_receipt(self):
        received_at = datetime(2026, 12, 15, 2, tzinfo=timezone.utc)
        alert_ids = [uuid4(), uuid4(), uuid4()]
        for alert_id in alert_ids:
            await self.session.execute(
                text("INSERT INTO pg_temp.absence_streak_alerts (id, employee_id) VALUES (:id, :employee_id)"),
                {"id": alert_id, "employee_id": self.employee_id},
            )
        notices = [
            NoticeModel(
                absence_alert_id=alert_id, module="RETURN_TO_WORK", employee_id=self.employee_id,
                template_id=self.template_id, template_name="Return to Work",
                field_values={}, rendered_html="<p>Notice</p>",
                received_at=receipt, due_at=receipt + timedelta(days=5) if receipt else None,
                receipt_method="MOBILE_APP" if receipt else None,
            )
            for alert_id, receipt in zip(alert_ids, (received_at, None, received_at + timedelta(days=10)))
        ]
        self.session.add_all(notices)
        await self.session.flush()
        for start, status, corrected, end, corrected_end in (
            (received_at - timedelta(hours=1), "VALID", None, None, None),
            (received_at, "VALID", None, None, None),
            (received_at + timedelta(minutes=5), "INVALID", None, None, None),
            (received_at + timedelta(hours=2), "VALID", received_at + timedelta(hours=1),
             received_at + timedelta(hours=9), received_at + timedelta(hours=10)),
            (received_at + timedelta(hours=3), "VALID", None, None, None),
        ):
            await self.session.execute(
                text(
                    "INSERT INTO pg_temp.attendance_records "
                    "(id, user_id, work_date, record_status, clock_in_at, clock_out_at, "
                    "corrected_clock_in_at, corrected_clock_out_at) "
                    "VALUES (:id, :user_id, :work_date, :status, :start, :end, :corrected, :corrected_end)"
                ),
                {"id": uuid4(), "user_id": self.user_id, "work_date": start.date(),
                 "status": status, "start": start, "end": end, "corrected": corrected, "corrected_end": corrected_end},
            )
        with patch.object(notice_router, "_hr_alert_access", lambda *args: true()):
            response = await self.client.get("/notices/return-to-work-monitoring")
        self.assertEqual(response.status_code, 200, response.text)
        items = {item["id"]: item for item in response.json()["data"]}
        self.assertEqual(set(items), {str(notice.id) for notice in notices})
        first = items[str(notices[0].id)]
        self.assertEqual(datetime.fromisoformat(first["clock_in_at"]), received_at + timedelta(hours=1))
        self.assertEqual(datetime.fromisoformat(first["clock_out_at"]), received_at + timedelta(hours=10))
        self.assertIsNone(items[str(notices[1].id)]["clock_in_at"])
        self.assertIsNone(items[str(notices[2].id)]["clock_in_at"])

    async def test_return_to_work_monitoring_enforces_hr_company_and_team_scope(self):
        company, other_company, alert_id, role_id = uuid4(), uuid4(), uuid4(), uuid4()
        await self.session.execute(text(
            "INSERT INTO pg_temp.absence_streak_alerts (id, employee_id, company_id) "
            "VALUES (:id, :employee, :company)"
        ), {"id": alert_id, "employee": self.employee_id, "company": company})
        notice = NoticeModel(
            absence_alert_id=alert_id, module="RETURN_TO_WORK", employee_id=self.employee_id,
            template_id=self.template_id, template_name="Return to Work",
            field_values={}, rendered_html="<p>Notice</p>",
        )
        self.session.add(notice)
        await self.session.execute(text(
            "INSERT INTO pg_temp.roles (id, role_code, is_active) VALUES (:id, 'HR_ADMIN', true)"
        ), {"id": role_id})
        actors = {}
        for name in ("hr", "other_hr", "supervisor", "legacy_supervisor", "parent_manager", "unrelated"):
            employee_id, user_id = uuid4(), uuid4()
            actors[name] = (employee_id, user_id)
            await self.session.execute(text("INSERT INTO pg_temp.employees (id) VALUES (:id)"), {"id": employee_id})
            await self.session.execute(text(
                "INSERT INTO pg_temp.users (id, employee_id, is_active, account_status) "
                "VALUES (:id, :employee, true, 'ACTIVE')"
            ), {"id": user_id, "employee": employee_id})
        for name, assigned_company in (("hr", company), ("other_hr", other_company)):
            await self.session.execute(text(
                "INSERT INTO pg_temp.user_roles (id, user_id, role_id, company_id, effective_from) "
                "VALUES (:id, :user, :role, :company, '2020-01-01')"
            ), {"id": uuid4(), "user": actors[name][1], "role": role_id, "company": assigned_company})
        parent_unit, unit = uuid4(), uuid4()
        for unit_id, parent_id, manager in (
            (parent_unit, None, actors["parent_manager"][0]),
            (unit, parent_unit, actors["supervisor"][0]),
        ):
            await self.session.execute(text(
                "INSERT INTO pg_temp.org_units (id, company_id, parent_org_unit_id, manager_employee_id, "
                "is_active, status, effective_from) "
                "VALUES (:id, :company, :parent, :manager, true, 'ACTIVE', '2020-01-01')"
            ), {"id": unit_id, "company": company, "parent": parent_id, "manager": manager})
        await self.session.execute(text(
            "INSERT INTO pg_temp.employment_assignments "
            "(id, employee_id, company_id, org_unit_id, supervisor_employee_id, is_active, status, effective_from) "
            "VALUES (:id, :employee, :company, :unit, :supervisor, true, 'ACTIVE', '2020-01-01')"
        ), {"id": uuid4(), "employee": self.employee_id, "company": company, "unit": unit,
            "supervisor": actors["legacy_supervisor"][0]})
        await self.session.flush()
        for name, user_id, allowed in (
            ("hr", actors["hr"][1], True),
            ("supervisor", actors["supervisor"][1], True),
            ("legacy_supervisor", actors["legacy_supervisor"][1], False),
            ("parent_manager", actors["parent_manager"][1], False),
            ("other_hr", actors["other_hr"][1], False),
            ("unrelated", actors["unrelated"][1], False),
            ("employee", self.user_id, False),
        ):
            self.app.dependency_overrides[get_current_user_claims] = lambda user_id=user_id: {"sub": str(user_id)}
            response = await self.client.get("/notices/return-to-work-monitoring")
            self.assertEqual(response.status_code, 200, (name, response.text))
            self.assertEqual([item["id"] for item in response.json()["data"]], [str(notice.id)] if allowed else [], name)

        path = f"/notices/return-to-work-monitoring/{notice.id}/confirm-compliance"
        for name in ("supervisor", "other_hr", "unrelated"):
            self.app.dependency_overrides[get_current_user_claims] = lambda name=name: {"sub": str(actors[name][1])}
            self.assertEqual((await self.client.post(path)).status_code, 404, name)
        self.app.dependency_overrides[get_current_user_claims] = lambda: {"sub": str(self.user_id)}
        self.assertEqual((await self.client.post(path)).status_code, 404)
        self.assertIn(str(notice.id), [item["id"] for item in (await self.client.get("/notices")).json()["data"]])

        self.app.dependency_overrides[get_current_user_claims] = lambda: {"sub": str(actors["hr"][1])}
        self.assertEqual((await self.client.post(path)).status_code, 409)
        self.app.dependency_overrides[get_current_user_claims] = lambda: {"sub": str(self.user_id)}
        self.assertEqual((await self.client.post(f"/notices/{notice.id}/acknowledge")).status_code, 200)
        self.assertIn(str(notice.id), [item["id"] for item in (await self.client.get("/notices")).json()["data"]])
        self.app.dependency_overrides[get_current_user_claims] = lambda: {"sub": str(actors["hr"][1])}
        confirmed = await self.client.post(path)
        self.assertEqual(confirmed.status_code, 200, confirmed.text)
        confirmation_time = confirmed.json()["data"]["compliance_confirmed_at"]
        await self.session.refresh(notice)
        self.assertEqual(notice.compliance_confirmed_by, actors["hr"][1])
        self.assertEqual((await self.client.post(path)).json()["data"]["compliance_confirmed_at"], confirmation_time)
        monitoring = (await self.client.get("/notices/return-to-work-monitoring")).json()["data"]
        self.assertEqual(monitoring[0]["compliance_confirmed_at"], confirmation_time)
        self.assertTrue(monitoring[0]["can_confirm"])
        self.app.dependency_overrides[get_current_user_claims] = lambda: {"sub": str(self.user_id)}
        listed = (await self.client.get("/notices")).json()["data"]
        self.assertNotIn(str(notice.id), [item["id"] for item in listed])
        self.assertIn(str(self.notice.id), [item["id"] for item in listed])
