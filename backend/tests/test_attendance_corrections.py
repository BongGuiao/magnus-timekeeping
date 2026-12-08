import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select, text

from app.attendance.application.correction_calculation import recalculate_corrected_attendance
from app.attendance.application.correction_finalization import require_resolved_punches
from app.attendance.domain.entities.overtime import OvertimeAttendance
from app.attendance.infrastructure import correction_router as corrections
from app.attendance.infrastructure.correction_db_model import AttendanceCorrectionModel
from app.attendance.infrastructure.db_model import AttendanceModel
from app.auth.infrastructure.approval_routing_model import ApprovalRouteModel
from app.core.database import AsyncSessionLocal, engine, init_db_models
from app.filemaintenance.payroll_cutoffs.infrastructure.db_model import PayrollCutoffModel
from app.filemaintenance.payroll_cutoffs.infrastructure.employee_cutoff_result_db_model import EmployeeCutoffResultModel

MANILA = timezone(timedelta(hours=8))
WORK_DATE = date(2026, 10, 12)
START = datetime(2026, 10, 12, 9, tzinfo=MANILA)
END = datetime(2026, 10, 12, 18, tzinfo=MANILA)


def payload(**changes):
    values = dict(work_date=WORK_DATE, requested_clock_in_at=START, requested_clock_out_at=END, reason="Forgot clock-out")
    values.update(changes)
    return corrections.CorrectionCreate(**values)


def day(**changes):
    values = dict(
        id=uuid4(), user_id=uuid4(), work_date=WORK_DATE, expected_clock_in_at=START, expected_clock_out_at=END,
        punch_metadata={"schedule_context": {"ot_eligible": True, "grace_minutes": 5}},
    )
    values.update(changes)
    return OvertimeAttendance(**values)


class CorrectionValidationTests(unittest.TestCase):
    def test_requires_timezone_chronology_work_date_reason_and_no_ownership_fields(self):
        for changes in (
            {"requested_clock_in_at": START.replace(tzinfo=None)},
            {"requested_clock_out_at": START}, {"work_date": WORK_DATE + timedelta(days=1)},
            {"requested_clock_out_at": END + timedelta(days=2)}, {"reason": "   "}, {"employee_id": str(uuid4())},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                payload(**changes)

    def test_overnight_clock_out_is_allowed_on_next_day(self):
        payload(requested_clock_in_at=START.replace(hour=22),
                requested_clock_out_at=END.replace(hour=6) + timedelta(days=1))

    def test_cannot_change_present_punch_or_fill_already_completed_record(self):
        for record in (day(clock_in_at=START), day(clock_in_at=START, clock_out_at=END)):
            with self.assertRaises(HTTPException):
                corrections._validate_missing(record, payload(requested_clock_in_at=START + timedelta(minutes=1)))
        corrections._validate_missing(day(clock_in_at=START), payload())

    def test_breaks_must_fit_requested_working_period(self):
        with self.assertRaisesRegex(HTTPException, ""):
            corrections._validate_missing(day(clock_in_at=START, first_break_out_at=START - timedelta(minutes=1)), payload())

    def test_both_missing_punches_rejected(self):
        with self.assertRaises(HTTPException) as error:
            corrections._validate_missing(day(), payload())
        self.assertEqual(error.exception.status_code, 409)
        self.assertIn("At least one existing", error.exception.detail)

    def test_both_missing_punches_allowed_for_automatic_absence(self):
        record = day(punch_metadata={
            "automatic_absence": {"recorded_at": START.isoformat()},
            "schedule_context": {"ot_eligible": True},
        })
        corrections._validate_missing(record, payload())
        self.assertFalse(recalculate_corrected_attendance(record, START, END)["is_absent"])

    def test_recalculation_keeps_ot_separate_and_uses_schedule_metrics(self):
        values = recalculate_corrected_attendance(day(), START + timedelta(minutes=30), END + timedelta(hours=2))
        self.assertEqual(values["late_minutes"], 25)
        self.assertEqual(values["regular_overtime_minutes"], 120)
        self.assertNotIn("approved_regular_overtime_minutes", values)
        self.assertNotIn("approved_ot_worked", values)
        self.assertNotIn("clock_in_at", values)
        self.assertNotIn("clock_out_at", values)

    def test_missing_saved_schedule_is_explicit_error(self):
        with self.assertRaisesRegex(ValueError, "schedule policy"):
            recalculate_corrected_attendance(day(punch_metadata={}), START, END)

    def test_overnight_correction_recalculates_night_differential(self):
        start = START.replace(hour=22)
        end = END.replace(hour=6) + timedelta(days=1)
        values = recalculate_corrected_attendance(
            day(expected_clock_in_at=start, expected_clock_out_at=end), start, end,
        )
        self.assertEqual(values["night_differential_minutes"], 480)
        self.assertEqual(values["calculated_ot_minutes"], 0)

    def test_rejection_and_approval_require_notes_and_version(self):
        for decision in ("APPROVED", "REJECTED"):
            with self.assertRaises(ValidationError):
                corrections.CorrectionDecision(decision=decision, row_version=1, review_notes=" ")
        with self.assertRaises(ValidationError):
            corrections.CorrectionDecision(decision="APPROVED", row_version=0, review_notes="Verified")


class CorrectionFinalizationTests(unittest.IsolatedAsyncioTestCase):
    async def test_filing_and_approval_are_separate_and_cutoffs_are_locked(self):
        now = datetime.now(timezone.utc)
        cutoff = SimpleNamespace(
            id=uuid4(), cutoff_code="TEST", period_start=WORK_DATE, period_end=WORK_DATE,
            employee_filing_deadline=now - timedelta(minutes=1), attendance_deadline=now + timedelta(days=1),
            attendance_finalized_at=None, locked_at=None, status="SCHEDULED",
        )
        assignment = SimpleNamespace(effective_from=WORK_DATE, effective_to=None, separation_date=None)
        session = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(all=lambda: [(cutoff, assignment)])))
        with self.assertRaises(HTTPException) as filing:
            await corrections._open(session, uuid4(), WORK_DATE, "FILING")
        self.assertEqual(filing.exception.status_code, 409)
        self.assertEqual(await corrections._open(session, uuid4(), WORK_DATE, "APPROVAL"), [cutoff])
        self.assertTrue(session.execute.await_args.args[0]._for_update_arg is not None)
        cutoff.attendance_finalized_at = now
        with self.assertRaises(HTTPException):
            await corrections._open(session, uuid4(), WORK_DATE, "APPROVAL")

    async def test_pending_or_incomplete_attendance_blocks_finalization(self):
        cutoff = SimpleNamespace(payroll_group_id=uuid4(), period_start=WORK_DATE, period_end=WORK_DATE)
        for counts, message in (([1], "pending"), ([0, 1], "incomplete")):
            session = SimpleNamespace(scalar=AsyncMock(side_effect=counts))
            with self.assertRaisesRegex(ValueError, message):
                await require_resolved_punches(session, cutoff)
        session = SimpleNamespace(scalar=AsyncMock(side_effect=[0, 0]))
        await require_resolved_punches(session, cutoff)
        self.assertIn("corrected_clock_out_at", str(session.scalar.await_args.args[0]))
        self.assertIn("SCHEDULE_CREDITED", str(session.scalar.await_args.args[0].compile(compile_kwargs={"literal_binds": True})))


class HRExceptionTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_hr_admin_passes_the_role_gate(self):
        for role in ("SUPERVISOR", "SYSTEM_ADMIN", "MANAGER"):
            with self.subTest(role=role), self.assertRaises(HTTPException) as error:
                await corrections.require_hr_exception_access({"role_codes": [role]})
            self.assertEqual(error.exception.status_code, 403)
        claims = {"role_codes": ["HR_ADMIN"]}
        self.assertEqual(await corrections.require_hr_exception_access(claims), claims)

    async def test_schedule_preview_preserves_metadata_and_changes_when_policy_changes(self):
        request = SimpleNamespace(employee_id=uuid4(), work_date=WORK_DATE)
        record = day(clock_in_at=START, punch_metadata={"clock_in": {"channel": "web"}})
        template_id = uuid4()
        context = {"schedule_template_id": str(template_id), "ot_eligible": False, "break_rules": []}
        configured = SimpleNamespace(
            work_type="REG", attendance_mode="PUNCH_REQUIRED", expected_clock_in_at=START, expected_clock_out_at=END,
            schedule_template_id=template_id, schedule_context=context,
        )
        session = SimpleNamespace(get=AsyncMock(return_value=SimpleNamespace(
            schedule_code="OFFICE", effective_from=WORK_DATE, effective_to=None,
        )))
        with patch.object(corrections, "resolve_schedule_day", new=AsyncMock(return_value=configured)):
            prepared, first = await corrections._prepare_exception_schedule(session, request, record)
            self.assertEqual(prepared.punch_metadata["clock_in"], {"channel": "web"})
            self.assertNotIn("schedule_context", record.punch_metadata)
            self.assertEqual(prepared.schedule_template_id, template_id)
            self.assertEqual(recalculate_corrected_attendance(prepared, START, END)["approved_hours_worked"], 9)

            configured.schedule_context = {**context, "ot_eligible": True}
            _, second = await corrections._prepare_exception_schedule(session, request, record)
            self.assertNotEqual(first.schedule_fingerprint, second.schedule_fingerprint)

            configured.expected_clock_out_at = END + timedelta(hours=1)
            with self.assertRaisesRegex(HTTPException, "") as error:
                await corrections._prepare_exception_schedule(session, request, record)
            self.assertIn("conflicts", error.exception.detail)

    async def test_stale_review_cannot_write_and_confirmed_review_preserves_raw_punch(self):
        actor, employee_id, template_id = uuid4(), uuid4(), uuid4()
        original = day(clock_in_at=START, punch_metadata={})
        record = day(id=original.id, clock_in_at=START, punch_metadata={})
        request = SimpleNamespace(
            id=uuid4(), status="PENDING", row_version=1, employee_id=employee_id, user_id=record.user_id,
            work_date=WORK_DATE, attendance_record_id=record.id, original_clock_in_at=START,
            original_clock_out_at=None, requested_clock_in_at=START, requested_clock_out_at=END,
            reason="Forgot clock-out", supporting_reference=None, created_at=START,
        )
        cutoff = SimpleNamespace(
            id=uuid4(), export_batch_id=None, status="SCHEDULED", calculation_version="TIME_TOTALS_V1", row_version=1,
        )
        employee = SimpleNamespace(employee_no="test", first_name="Test", last_name="Employee")
        session = SimpleNamespace(scalar=AsyncMock(return_value=None), get=AsyncMock(return_value=employee),
                                  execute=AsyncMock(), flush=AsyncMock(), refresh=AsyncMock())
        prepared = day(schedule_template_id=template_id, clock_in_at=START)
        preview = SimpleNamespace(schedule_fingerprint="a" * 64)
        claims = {"sub": str(actor)}
        with patch.multiple(
            corrections,
            _exception_request=AsyncMock(return_value=(request, object())),
            _account=AsyncMock(return_value=corrections.CorrectionAccount(record.user_id, employee_id)),
            _open=AsyncMock(return_value=[cutoff]),
            _attendance=AsyncMock(return_value=record),
            _day=AsyncMock(return_value=original),
            _prepare_exception_schedule=AsyncMock(return_value=(prepared, preview)),
            queue_recent_attendance_refresh=lambda *_: None,
            log_entity_action=AsyncMock(),
        ):
            async def submit(fingerprint):
                return await corrections.resolve_hr_exception(
                    request.id, corrections.ExceptionDecision(
                        row_version=1, review_notes="Verified with supervisor", schedule_fingerprint=fingerprint,
                    ),
                    claims=claims, uow=TransactionUnitOfWork(session), es_client=None,
                )

            with self.assertRaises(HTTPException) as stale:
                await submit("b" * 64)
            self.assertIn("schedule changed", stale.exception.detail)
            self.assertIsNone(record.corrected_clock_out_at)
            self.assertEqual(request.status, "PENDING")
            cutoff.status = "CLOSED"
            with self.assertRaises(HTTPException) as closed:
                await submit("a" * 64)
            self.assertIn("closed or processed", closed.exception.detail)
            self.assertIsNone(record.corrected_clock_out_at)
            self.assertEqual(request.status, "PENDING")
            self.assertEqual(session.execute.await_count, 0)
            cutoff.status = "SCHEDULED"
            result = await submit("a" * 64)
            self.assertEqual(result.data.review_notes, "Verified with supervisor")
            self.assertEqual(record.clock_in_at, START)
            self.assertIsNone(record.clock_out_at)
            self.assertEqual(record.corrected_clock_out_at, END)
            self.assertEqual(record.schedule_template_id, template_id)
            self.assertEqual(record.punch_metadata["schedule_context"], prepared.punch_metadata["schedule_context"])
            self.assertEqual(request.status, "APPROVED")
            self.assertEqual(request.reviewed_by, actor)
            self.assertIsNone(cutoff.calculation_version)
            self.assertEqual(session.execute.await_count, 1)


class HRPunchEditTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.actor, self.employee_id = uuid4(), uuid4()
        self.record = day(clock_in_at=START, clock_out_at=END)
        self.row = SimpleNamespace(user_id=self.record.user_id, employee_id=self.employee_id, work_date=WORK_DATE)
        self.cutoff = SimpleNamespace(
            id=uuid4(), export_batch_id=None, status="SCHEDULED", calculation_version="TIME_TOTALS_V1", row_version=1,
        )
        self.session = SimpleNamespace(
            execute=AsyncMock(side_effect=[SimpleNamespace(one_or_none=lambda: self.row), None]),
            scalar=AsyncMock(return_value=None), flush=AsyncMock(),
        )
        self.patches = [
            patch.object(corrections, "_account", new=AsyncMock(return_value=corrections.CorrectionAccount(self.actor, uuid4()))),
            patch.object(corrections, "_open", new=AsyncMock(return_value=[self.cutoff])),
            patch.object(corrections, "_attendance", new=AsyncMock(return_value=self.record)),
            patch.object(corrections, "_day", new=AsyncMock(return_value=self.record)),
            patch.object(corrections, "queue_recent_attendance_refresh"),
            patch.object(corrections, "log_entity_action", new=AsyncMock()),
        ]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)

    def edit_payload(self, **changes):
        values = dict(
            work_date=WORK_DATE, original_clock_in_at=START, original_clock_out_at=END,
            requested_clock_in_at=START + timedelta(minutes=30), requested_clock_out_at=END,
            reason="Verified with employee",
        )
        values.update(changes)
        return corrections.HRPunchEdit(**values)

    async def submit(self, payload=None):
        return await corrections.edit_hr_punches(
            self.record.id, payload or self.edit_payload(), claims={"sub": str(self.actor)},
            uow=TransactionUnitOfWork(self.session), es_client=None,
        )

    async def test_edit_preserves_raw_punches_and_records_history_and_invalidates_cutoff(self):
        result = await self.submit()
        self.assertEqual(self.record.clock_in_at, START)
        self.assertEqual(self.record.clock_out_at, END)
        self.assertEqual(result.data.clock_in_at, START + timedelta(minutes=30))
        self.assertEqual(self.record.corrected_clock_in_at, result.data.clock_in_at)
        self.assertEqual(self.record.late_minutes, 25)
        event = self.record.punch_metadata["hr_punch_edits"][0]
        self.assertEqual(event["actor_id"], str(self.actor))
        self.assertEqual(event["reason"], "Verified with employee")
        self.assertEqual(event["original_clock_in_at"], START.isoformat())
        self.assertIsNone(self.cutoff.calculation_version)
        self.assertEqual(self.cutoff.row_version, 2)

    async def test_self_edit_and_stale_punch_are_rejected_without_writes(self):
        corrections._account.return_value = corrections.CorrectionAccount(self.actor, self.employee_id)
        with self.assertRaises(HTTPException) as error:
            await self.submit()
        self.assertEqual(error.exception.status_code, 403)
        self.session.flush.assert_not_awaited()

        corrections._account.return_value = corrections.CorrectionAccount(self.actor, uuid4())
        self.session.execute.side_effect = [SimpleNamespace(one_or_none=lambda: self.row)]
        with self.assertRaises(HTTPException) as error:
            await self.submit(self.edit_payload(original_clock_out_at=END - timedelta(minutes=1)))
        self.assertEqual(error.exception.status_code, 409)
        self.session.flush.assert_not_awaited()

    async def test_repeated_edits_keep_history_and_reject_no_change(self):
        await self.submit()
        self.session.execute.side_effect = [SimpleNamespace(one_or_none=lambda: self.row), None]
        changed_start = START + timedelta(minutes=30)
        with self.assertRaises(HTTPException) as error:
            await self.submit(self.edit_payload(original_clock_in_at=changed_start))
        self.assertEqual(error.exception.status_code, 422)
        self.session.execute.side_effect = [SimpleNamespace(one_or_none=lambda: self.row), None]
        await self.submit(self.edit_payload(
            original_clock_in_at=changed_start, requested_clock_in_at=START + timedelta(minutes=45),
        ))
        self.assertEqual(len(self.record.punch_metadata["hr_punch_edits"]), 2)
        self.assertEqual(self.record.punch_metadata["hr_punch_edits"][1]["original_clock_in_at"], changed_start.isoformat())
        self.assertEqual(self.record.clock_in_at, START)

    async def test_merged_overtime_and_pending_requests_block_edits(self):
        for blocking_query in range(3):
            with self.subTest(blocking_query=blocking_query):
                self.session.execute.side_effect = [SimpleNamespace(one_or_none=lambda: self.row)]
                self.session.scalar.side_effect = [None] * blocking_query + [uuid4()]
                with self.assertRaises(HTTPException) as error:
                    await self.submit()
                self.assertEqual(error.exception.status_code, 409)
                self.session.flush.assert_not_awaited()

    async def test_closed_cutoff_and_break_outside_new_punches_are_rejected(self):
        self.cutoff.status = "PROCESSED"
        with self.assertRaises(HTTPException) as error:
            await self.submit()
        self.assertEqual(error.exception.status_code, 409)
        self.cutoff.status = "SCHEDULED"
        self.record.first_break_out_at = START + timedelta(minutes=10)
        self.session.execute.side_effect = [SimpleNamespace(one_or_none=lambda: self.row)]
        with self.assertRaises(HTTPException) as error:
            await self.submit()
        self.assertEqual(error.exception.status_code, 409)
        self.session.flush.assert_not_awaited()


class TransactionUnitOfWork:
    def __init__(self, session):
        self.session = session

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class CorrectionDatabaseTests(unittest.IsolatedAsyncioTestCase):
    """Exercises real persistence; schema and fixture changes are always rolled back."""

    async def asyncSetUp(self):
        init_db_models()
        self.patches = []
        self.session = AsyncSessionLocal()
        self.addAsyncCleanup(self.cleanup)
        await self.session.begin()
        connection = await self.session.connection()
        raw = await connection.get_raw_connection()
        script = Path("sql/20261101_attendance_correction_requests.sql").read_text().replace("BEGIN;", "").replace("COMMIT;", "")
        await raw.driver_connection.execute("SET LOCAL lock_timeout='5s'; SET LOCAL statement_timeout='20s';")
        await raw.driver_connection.execute(script)
        await raw.driver_connection.execute(script)
        pair = (await self.session.execute(text("""
            SELECT employee_user.id AS user_id, employee_user.employee_id, supervisor_user.id AS reviewer_id,
                   a.payroll_group_id
            FROM hr.employment_assignments a
            JOIN identity.users employee_user ON employee_user.employee_id=a.employee_id
            JOIN identity.users supervisor_user ON supervisor_user.employee_id=a.supervisor_employee_id
            WHERE a.is_active AND a.status='ACTIVE' AND a.effective_from <= current_date
              AND (a.effective_to IS NULL OR a.effective_to >= current_date)
              AND (a.separation_date IS NULL OR a.separation_date >= current_date)
              AND a.employee_id <> a.supervisor_employee_id AND a.payroll_group_id IS NOT NULL
            LIMIT 1
        """))).first()
        if pair is None:
            self.skipTest("Integration database needs an employee and current supervisor with linked accounts.")
        self.user_id, self.employee_id, self.reviewer_id, payroll_group_id = pair
        self.cutoff = PayrollCutoffModel(
            id=uuid4(), payroll_group_id=payroll_group_id, cutoff_code=f"CORRECTION-TEST-{uuid4().hex[:8]}",
            period_start=WORK_DATE, period_end=WORK_DATE, pay_date=WORK_DATE,
            attendance_deadline=datetime.now(timezone.utc) + timedelta(days=1), calculation_version="TIME_TOTALS_V1",
        )
        self.session.add(self.cutoff)
        await self.session.flush()
        self.uow = TransactionUnitOfWork(self.session)
        self.patches = [
            patch.object(corrections, "_open", new=AsyncMock(return_value=[self.cutoff])),
            patch.object(corrections, "log_entity_action", new=AsyncMock()),
            patch.object(corrections, "queue_recent_attendance_refresh"),
        ]
        # A distinct account/date fixture avoids editing existing employee punches.
        self.work_date = (await self.session.execute(text("""
            SELECT d::date FROM generate_series(date '2026-10-01', date '2026-10-30', interval '1 day') d
            WHERE NOT EXISTS (
                SELECT 1 FROM attendance.attendance_records r WHERE r.user_id=:user AND r.work_date=d::date
            ) AND NOT EXISTS (
                SELECT 1 FROM attendance.correction_requests c WHERE c.employee_id=:employee AND c.work_date=d::date
            ) LIMIT 1
        """), {"user": self.user_id, "employee": self.employee_id})).scalar_one()
        self.start = datetime.combine(self.work_date, START.timetz())
        self.end = datetime.combine(self.work_date, END.timetz())
        self.cutoff.period_start = self.work_date
        self.cutoff.period_end = self.work_date
        for item in self.patches:
            item.start()

    async def cleanup(self):
        for item in reversed(getattr(self, "patches", [])):
            item.stop()
        await self.session.rollback()
        await self.session.close()
        await engine.dispose()

    async def create(self):
        response = await corrections.create_correction(
            payload(work_date=self.work_date, requested_clock_in_at=self.start, requested_clock_out_at=self.end),
            claims={"sub": str(self.user_id)}, uow=self.uow, es_client=None,
        )
        return response.data

    async def seed_incomplete(self):
        record = AttendanceModel(
            user_id=self.user_id, work_date=self.work_date, clock_in_at=self.start,
            expected_clock_in_at=self.start, expected_clock_out_at=self.end,
            punch_metadata={"schedule_context": {"ot_eligible": True}},
        )
        self.session.add(record)
        await self.session.flush()
        return record

    async def decide(self, request, decision="APPROVED", reviewer=None):
        return await corrections.decide_correction(
            request.id, corrections.CorrectionDecision(decision=decision, row_version=request.row_version, review_notes="Verified with employee"),
            claims={"sub": str(reviewer or self.reviewer_id)}, uow=self.uow, es_client=None,
        )

    async def test_no_attendance_or_both_missing_punches_cannot_be_filed(self):
        with self.assertRaises(HTTPException) as missing_record:
            await self.create()
        self.assertEqual(missing_record.exception.status_code, 409)
        record = await self.seed_incomplete()
        record.clock_in_at = None
        await self.session.flush()
        with self.assertRaises(HTTPException) as no_punches:
            await self.create()
        self.assertIn("At least one existing", no_punches.exception.detail)
        with self.assertRaises(HTTPException):
            await corrections.correction_day(
                work_date=self.work_date, claims={"sub": str(self.user_id)}, uow=self.uow,
            )
        self.assertIsNone(await self.session.scalar(select(AttendanceCorrectionModel.id).where(
            AttendanceCorrectionModel.employee_id == self.employee_id,
            AttendanceCorrectionModel.work_date == self.work_date,
        )))

    async def test_legacy_both_missing_request_cannot_be_approved_but_can_be_rejected(self):
        request = AttendanceCorrectionModel(
            employee_id=self.employee_id, user_id=self.user_id, work_date=self.work_date,
            requested_clock_in_at=self.start, requested_clock_out_at=self.end, reason="Legacy request",
        )
        self.session.add(request)
        await self.session.flush()
        await self.session.refresh(request)
        self.session.add(ApprovalRouteModel(
            resource_type="attendance_correction", resource_id=request.id, routing_mode="LEGACY",
        ))
        await self.session.flush()
        employee = await self.session.get(corrections.EmployeeModel, self.employee_id)
        output = corrections._output(request, employee)
        with self.assertRaises(HTTPException) as missing:
            await self.decide(output)
        self.assertEqual(missing.exception.status_code, 409)
        record = await self.seed_incomplete()
        record.clock_in_at = None
        await self.session.flush()
        with self.assertRaises(HTTPException) as no_punches:
            await self.decide(output)
        self.assertIn("At least one existing", no_punches.exception.detail)
        self.assertIsNone(record.corrected_clock_in_at)
        self.assertIsNone(record.corrected_clock_out_at)
        self.assertEqual((await self.decide(output, "REJECTED")).data.status, "REJECTED")

    async def test_existing_clock_in_is_preserved_and_cutoff_results_invalidated(self):
        record = AttendanceModel(
            user_id=self.user_id, work_date=self.work_date, clock_in_at=self.start,
            expected_clock_in_at=self.start, expected_clock_out_at=self.end,
            punch_metadata={"schedule_context": {"ot_eligible": True}},
        )
        self.session.add(record)
        self.session.add(EmployeeCutoffResultModel(
            cutoff_id=self.cutoff.id, employee_id=self.employee_id, calculated_at=datetime.now(timezone.utc),
            payroll_status="READY",
        ))
        await self.session.flush()
        request = await self.create()
        await self.decide(request)
        self.assertEqual(record.clock_in_at, self.start)
        self.assertIsNone(record.clock_out_at)
        self.assertIsNone(record.corrected_clock_in_at)
        self.assertEqual(record.corrected_clock_out_at, self.end)
        result = await self.session.scalar(select(EmployeeCutoffResultModel).where(EmployeeCutoffResultModel.cutoff_id == self.cutoff.id))
        self.assertEqual(result.payroll_status, "HOLD")
        self.assertIsNone(self.cutoff.calculation_version)

    async def test_automatic_absence_allows_correction_of_both_punches(self):
        record = AttendanceModel(
            user_id=self.user_id, work_date=self.work_date, is_absent=True,
            expected_clock_in_at=self.start, expected_clock_out_at=self.end,
            punch_metadata={
                "automatic_absence": {"recorded_at": self.start.isoformat()},
                "schedule_context": {"ot_eligible": True},
            },
        )
        self.session.add(record)
        await self.session.flush()
        request = await self.create()
        await self.decide(request)
        self.assertFalse(record.is_absent)
        self.assertEqual(record.corrected_clock_in_at, self.start)
        self.assertEqual(record.corrected_clock_out_at, self.end)

    async def test_existing_clock_out_is_preserved_when_clock_in_is_missing(self):
        record = AttendanceModel(
            user_id=self.user_id, work_date=self.work_date, clock_out_at=self.end,
            expected_clock_in_at=self.start, expected_clock_out_at=self.end,
            punch_metadata={"schedule_context": {"ot_eligible": True}},
        )
        self.session.add(record)
        await self.session.flush()
        await self.decide(await self.create())
        self.assertEqual(record.clock_out_at, self.end)
        self.assertIsNone(record.corrected_clock_out_at)
        self.assertIsNone(record.clock_in_at)
        self.assertEqual(record.corrected_clock_in_at, self.start)

    async def test_rejection_does_not_create_attendance_and_allows_refiling(self):
        record = await self.seed_incomplete()
        request = await self.create()
        self.assertEqual((await self.decide(request, "REJECTED")).data.status, "REJECTED")
        self.assertEqual(record.clock_in_at, self.start)
        self.assertIsNone(record.corrected_clock_out_at)
        self.assertEqual((await self.create()).status, "PENDING")
        self.assertEqual(self.cutoff.calculation_version, "TIME_TOTALS_V1")

    async def test_history_and_supervisor_pending_list_are_scoped(self):
        await self.seed_incomplete()
        request = await self.create()
        own = await corrections.list_corrections(claims={"sub": str(self.user_id)}, uow=self.uow)
        team = await corrections.pending_corrections(claims={"sub": str(self.reviewer_id)}, uow=self.uow)
        self.assertIn(request.id, [item.id for item in own.data])
        self.assertIn(request.id, [item.id for item in team.data])
        supervisor_history = await corrections.list_corrections(claims={"sub": str(self.reviewer_id)}, uow=self.uow)
        self.assertNotIn(request.id, [item.id for item in supervisor_history.data])
        await self.decide(request, "REJECTED")
        team = await corrections.pending_corrections(claims={"sub": str(self.reviewer_id)}, uow=self.uow)
        self.assertNotIn(request.id, [item.id for item in team.data])

    async def test_finalization_detects_pending_and_missing_punches_in_database(self):
        record = await self.seed_incomplete()
        request = await self.create()
        with self.assertRaisesRegex(ValueError, "pending"):
            await require_resolved_punches(self.session, self.cutoff)
        await self.decide(request, "REJECTED")
        with self.assertRaisesRegex(ValueError, "incomplete"):
            await require_resolved_punches(self.session, self.cutoff)
        record.corrected_clock_out_at = self.end
        await self.session.flush()
        await require_resolved_punches(self.session, self.cutoff)

    async def test_self_approval_is_denied_and_changed_punches_cannot_be_overwritten(self):
        record = await self.seed_incomplete()
        request = await self.create()
        with self.assertRaises(HTTPException) as own:
            await self.decide(request, reviewer=self.user_id)
        self.assertEqual(own.exception.status_code, 404)
        record.clock_in_at = self.start + timedelta(minutes=1)
        await self.session.flush()
        with self.assertRaises(HTTPException) as changed:
            await self.decide(request)
        self.assertEqual(changed.exception.status_code, 409)
        pending = await self.session.get(AttendanceCorrectionModel, request.id)
        self.assertEqual(pending.status, "PENDING")
