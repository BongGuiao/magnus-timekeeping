from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import httpx
from fastapi import FastAPI
from sqlalchemy import text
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
            "id uuid PRIMARY KEY, employee_id uuid, is_active boolean, account_status text)"
        ))
        await self.connection.execute(text("CREATE TEMP TABLE employees (id uuid PRIMARY KEY)"))
        await self.connection.execute(text("CREATE TEMP TABLE tardiness_cases (id uuid PRIMARY KEY)"))
        await self.connection.execute(text("CREATE TEMP TABLE absence_streak_alerts (id uuid PRIMARY KEY)"))
        await self.connection.execute(text("CREATE TEMP TABLE notice_templates (id uuid PRIMARY KEY)"))
        self.connection = await self.connection.execution_options(
            schema_translate_map={
                "identity": "pg_temp",
                "hr": "pg_temp",
                "attendance": "pg_temp",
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
                text("INSERT INTO pg_temp.employees (id) VALUES (:id)"),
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
