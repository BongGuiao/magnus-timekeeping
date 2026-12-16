import unittest
from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from fastapi import HTTPException

from app.attendance.infrastructure import incentive_router as incentives
from app.core.database import init_db_models


NOW = datetime(2026, 10, 15, 16, 1, tzinfo=timezone.utc)


class IncentiveCurrentCutoffTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        init_db_models()
        self.user_id = uuid4()
        self.employee = SimpleNamespace(id=uuid4())
        self.cutoff = SimpleNamespace(
            period_start=date(2026, 10, 16),
            period_end=date(2026, 10, 31),
            cutoff_code="OCT-2",
            employee_filing_deadline=None,
            attendance_deadline=None,
            attendance_finalized_at=None,
            locked_at=None,
            status="OPEN",
        )
        self.session = MagicMock()
        self.session.scalar = AsyncMock()
        self.session.scalars = AsyncMock()
        self.session.flush = AsyncMock()
        self.uow = MagicMock()
        self.uow.__aenter__ = AsyncMock(return_value=SimpleNamespace(session=self.session))
        self.uow.__aexit__ = AsyncMock(return_value=False)
        self.claims = {"sub": str(self.user_id)}
        self.clock = patch.object(incentives, "utc_now", return_value=NOW)
        self.employee_lookup = patch.object(
            incentives, "_employee_for_user", new_callable=AsyncMock, return_value=self.employee,
        )
        self.entitlement = patch.object(
            incentives, "is_incentive_entitled", new_callable=AsyncMock, return_value=True,
        )
        self.clock.start()
        self.employee_lookup.start()
        self.entitled = self.entitlement.start()
        self.addCleanup(self.clock.stop)
        self.addCleanup(self.employee_lookup.stop)
        self.addCleanup(self.entitlement.stop)

    async def test_options_only_list_days_in_an_entitled_operational_group(self):
        self.session.scalar.return_value = self.cutoff
        self.session.scalars.return_value = SimpleNamespace(all=lambda: [])
        await incentives.get_incentive_options(claims=self.claims, uow=self.uow)
        sql = str(self.session.scalars.call_args.args[0])
        self.assertIn("operational_groups.early_out_incentive_enabled IS true", sql)

        self.entitled.return_value = False
        with self.assertRaises(HTTPException) as raised:
            await incentives.get_incentive_options(claims=self.claims, uow=self.uow)
        self.assertEqual(raised.exception.status_code, 403)
        self.assertIn("operational group", raised.exception.detail)

    async def test_filing_is_rejected_when_work_date_group_is_not_entitled(self):
        record = SimpleNamespace(id=uuid4(), work_date=self.cutoff.period_start)
        self.session.scalar.side_effect = [record]
        self.entitled.return_value = False
        payload = incentives.IncentiveCreateSchema(
            attendance_record_id=record.id, job_order_reference="JO-1", accomplishment_remarks="Completed",
        )
        with self.assertRaises(HTTPException) as raised:
            await incentives.create_incentive_application(
                payload, claims=self.claims, uow=self.uow, es_client=None,
            )
        self.assertEqual(raised.exception.status_code, 403)
        self.entitled.assert_awaited_once_with(self.session, self.employee.id, record.work_date)
        self.session.add.assert_not_called()

    async def test_options_filter_to_current_cutoff_before_limit_using_manila_date(self):
        self.session.scalar.return_value = self.cutoff
        self.session.scalars.return_value = SimpleNamespace(all=lambda: [])
        result = await incentives.get_incentive_options(claims=self.claims, uow=self.uow)
        self.assertEqual(result.data, [])
        cutoff_params = self.session.scalar.call_args.args[0].compile().params.values()
        self.assertIn(date(2026, 10, 16), cutoff_params)
        statement = self.session.scalars.call_args.args[0]
        sql = str(statement)
        self.assertIn("work_date >=", sql)
        self.assertIn("work_date <=", sql)
        self.assertIn("LIMIT", sql)
        params = statement.compile().params.values()
        self.assertIn(self.cutoff.period_start, params)
        self.assertIn(self.cutoff.period_end, params)

    async def test_missing_or_closed_current_cutoff_is_explicit(self):
        for cutoff, message in ((None, "No current payroll cutoff"), (
            SimpleNamespace(**{**vars(self.cutoff), "status": "LOCKED"}), "already approved",
        )):
            with self.subTest(cutoff=cutoff):
                self.session.scalar.return_value = cutoff
                with self.assertRaises(HTTPException) as raised:
                    await incentives.get_incentive_options(claims=self.claims, uow=self.uow)
                self.assertEqual(raised.exception.status_code, 409)
                self.assertIn(message, raised.exception.detail)
        self.session.scalars.assert_not_awaited()

    async def test_previous_cutoff_cannot_be_filed_even_when_open(self):
        record = SimpleNamespace(id=uuid4(), work_date=date(2026, 10, 15))
        self.session.scalar.side_effect = [record, self.cutoff]
        payload = incentives.IncentiveCreateSchema(
            attendance_record_id=record.id, job_order_reference="JO-1", accomplishment_remarks="Completed",
        )
        with self.assertRaises(HTTPException) as raised:
            await incentives.create_incentive_application(
                payload, claims=self.claims, uow=self.uow, es_client=None,
            )
        self.assertEqual(raised.exception.status_code, 409)
        self.assertIn("current payroll cutoff", raised.exception.detail)
        self.session.add.assert_not_called()

    async def test_current_cutoff_boundaries_can_be_submitted(self):
        for work_date in (self.cutoff.period_start, self.cutoff.period_end):
            with self.subTest(work_date=work_date):
                record = SimpleNamespace(
                    id=uuid4(), work_date=work_date, late_minutes=0,
                    undertime_minutes=30, punch_metadata=None,
                )
                self.session.scalar.side_effect = [record, self.cutoff, None]
                payload = incentives.IncentiveCreateSchema(
                    attendance_record_id=record.id, job_order_reference="JO-1", accomplishment_remarks="Completed",
                )
                output = SimpleNamespace(id=uuid4(), model_dump=lambda **kwargs: {})
                with (
                    patch.object(incentives, "_require_open", new_callable=AsyncMock) as require_open,
                    patch.object(incentives, "assign_org_approval", new_callable=AsyncMock),
                    patch.object(incentives, "_refresh_output", new_callable=AsyncMock, return_value=output),
                    patch.object(incentives, "log_entity_action", new_callable=AsyncMock),
                ):
                    result = await incentives.create_incentive_application(
                        payload, claims=self.claims, uow=self.uow, es_client=None,
                    )
                    self.assertEqual(result.status, "success")
                    self.assertEqual(self.session.add.call_args.args[0].work_date, work_date)
                    require_open.assert_awaited_once_with(
                        self.session, self.employee.id, work_date, stage="FILING",
                    )


if __name__ == "__main__":
    unittest.main()
