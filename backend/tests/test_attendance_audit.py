import json
import csv
import unittest
from io import StringIO
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4
from urllib.parse import urlencode

from fastapi import HTTPException
from sqlalchemy import create_engine, text

from app.audit.attendance_patterns import (
    AuditCompany, AttendanceAuditEntry, AttendanceSort, annotate_patterns, apply_location_evidence, attributed_company,
    sort_attendance_entries,
)
from app.audit.infrastructure.attendance_router import (
    AuditorAccess, MAX_SOURCE_RECORDS, export_attendance_patterns, get_attendance_patterns, require_auditor, require_auditor_company, router,
)
from app.audit.reporting import SortDirection, audit_csv_response
from app.filemaintenance.companies.infrastructure.db_model import CompanyModel

NOW = datetime(2026, 12, 18, tzinfo=timezone.utc)


def punch(**changes):
    values = dict(
        id=str(uuid4()), work_date=NOW.date(), punched_at=NOW,
        action="CLOCK_IN", outcome="RECORDED", latitude=14.6, longitude=121.0, accuracy_meters=5,
    )
    values.update(changes)
    return AttendanceAuditEntry(**values)


def unit_of_work(session):
    uow = MagicMock(session=session)
    uow.__aenter__ = AsyncMock(return_value=uow)
    uow.__aexit__ = AsyncMock(return_value=False)
    return uow


def rows(values):
    return SimpleNamespace(all=lambda: values)


class AttendancePatternTests(unittest.TestCase):
    def test_sorting_preserves_chronological_movement_evidence_and_puts_missing_last(self):
        entries = annotate_patterns([
            punch(id="first", accuracy_meters=5),
            punch(id="second", latitude=16, accuracy_meters=25, punched_at=NOW + timedelta(hours=1)),
            punch(id="missing", latitude=None, accuracy_meters=None, punched_at=NOW + timedelta(hours=2)),
        ])
        original = {entry.id: entry.model_dump() for entry in entries}
        for column in AttendanceSort:
            for direction in SortDirection:
                sorted_entries = sort_attendance_entries(entries, column, direction)
                self.assertEqual({entry.id: entry.model_dump() for entry in sorted_entries}, original)
        ordered = sort_attendance_entries(entries, AttendanceSort.ACCURACY, SortDirection.DESC)
        self.assertEqual([entry.id for entry in ordered], ["second", "first", "missing"])
        self.assertEqual(ordered[0].previous_event_id, "first")
        self.assertGreater(ordered[0].distance_from_previous_meters, 0)
        self.assertEqual(
            [entry.id for entry in sort_attendance_entries(entries, AttendanceSort.TIME, SortDirection.DESC)],
            ["missing", "second", "first"],
        )

    def test_csv_quotes_text_neutralizes_formulas_and_preserves_numeric_coordinates(self):
        values = [' =1+1', '+cmd', '-cmd', '@sum(1)', '\ttext', '\ntext', 'Reason, "quoted"\ncafé', None, -121.5]
        response = audit_csv_response(("Evidence",), ((value,) for value in values), "audit.csv")
        rows = list(csv.reader(StringIO(response.body.decode("utf-8-sig"))))
        self.assertEqual([row[0] for row in rows[1:]], [
            "' =1+1", "'+cmd", "'-cmd", "'@sum(1)", "'\ttext", "'\ntext", 'Reason, "quoted"\ncafé', "", "-121.5",
        ])

    def test_repeated_workplace_coordinates_are_information_not_spoofing_verdicts(self):
        entries = annotate_patterns([punch(punched_at=NOW + timedelta(hours=index)) for index in range(3)])
        self.assertTrue(all(entry.repeated_coordinate_count == 3 for entry in entries))
        self.assertTrue(all(all(indicator.level == "info" for indicator in entry.indicators) for entry in entries))

    def test_travel_warning_uses_accuracy_allowance_and_excludes_rejected_attempts(self):
        first = punch()
        rejected = punch(outcome="REJECTED", latitude=40, punched_at=NOW + timedelta(minutes=1))
        second = punch(punched_at=NOW + timedelta(hours=1))
        for minimum_distance, expected in ((200_000, False), (200_001, True)):
            with self.subTest(minimum_distance=minimum_distance):
                with patch("app.audit.attendance_patterns._distance_meters", return_value=minimum_distance + 10):
                    result = annotate_patterns([first.model_copy(deep=True), rejected.model_copy(deep=True), second.model_copy(deep=True)])
                self.assertEqual(result[2].previous_event_id, first.id)
                self.assertEqual(any(flag.code == "HIGH_TRAVEL_SPEED" for flag in result[2].indicators), expected)

    def test_unknown_accuracy_and_equal_timestamps_do_not_generate_travel_verdicts(self):
        first = punch(accuracy_meters=None)
        second = punch(latitude=40, punched_at=NOW + timedelta(seconds=1))
        results = annotate_patterns([first, second])
        self.assertFalse(any(flag.code == "HIGH_TRAVEL_SPEED" for flag in results[1].indicators))
        same_time = annotate_patterns([punch(id="a"), punch(id="b", latitude=40)])
        self.assertIsNone(same_time[1].speed_from_previous_kmh)

    def test_invalid_gps_is_missing_evidence_and_corrections_preserve_original_time(self):
        entry = punch(latitude=None, longitude=None, accuracy_meters=None, corrected_at=NOW + timedelta(minutes=5))
        apply_location_evidence(entry, uuid4(), {"location_report": {
            "latitude": True, "longitude": 999, "accuracy_meters": 1,
        }})
        result = annotate_patterns([entry])[0]
        self.assertEqual(result.punched_at, NOW)
        self.assertIsNone(result.latitude)
        self.assertEqual({flag.code for flag in result.indicators}, {"TIME_CORRECTED", "GPS_UNAVAILABLE"})

    def test_company_attribution_never_falls_back_from_conflicting_or_ambiguous_evidence(self):
        first, second = uuid4(), uuid4()
        self.assertEqual(attributed_company({}, {first}), first)
        self.assertIsNone(attributed_company({}, {first, second}))
        self.assertIsNone(attributed_company({"geofence_validation": {"company_id": str(second)}}, {first}))
        self.assertIsNone(attributed_company({"geofence_validation": {"company_id": "invalid"}}, {first}))
        self.assertEqual(attributed_company({"geofence_validation": {"company_id": str(first)}}, {first, second}), first)


class AuditorAccessTests(unittest.IsolatedAsyncioTestCase):
    async def test_export_routes_require_auditor_scope_and_reject_unrecognized_sort_parameters(self):
        from fastapi import FastAPI
        from app.audit.infrastructure.application_router import router as application_router
        from app.core.generics.uow import get_unit_of_work

        app = FastAPI()
        app.include_router(router)
        app.include_router(application_router)
        uow = unit_of_work(MagicMock())
        app.dependency_overrides[get_unit_of_work] = lambda: uow

        def denied():
            raise HTTPException(403, "AUDITOR access is required.")

        app.dependency_overrides[require_auditor] = denied
        app.dependency_overrides[require_auditor_company] = denied
        company = AuditCompany(id=uuid4(), company_code="TEST", legal_name="Test company")

        async def get_status(path, params):
            messages = []

            async def receive():
                return {"type": "http.request", "body": b"", "more_body": False}

            async def send(message):
                messages.append(message)

            await app({
                "type": "http", "method": "GET", "path": path, "raw_path": path.encode(), "root_path": "",
                "query_string": urlencode(params).encode(), "headers": [], "scheme": "http", "http_version": "1.1",
                "client": ("test", 1), "server": ("test", 80),
            }, receive, send)
            return messages[0]["status"]

        for path, params in (
            ("/attendance/audit/patterns/export", {"from_date": "2026-12-18", "to_date": "2026-12-18", "employee_code": "TEST"}),
            ("/attendance/audit/applications/export", {"month": "2026-12"}),
        ):
            with self.subTest(path=path):
                self.assertEqual(await get_status(path, params), 403)
                app.dependency_overrides[require_auditor] = lambda: AuditorAccess(uuid4(), (company,))
                app.dependency_overrides[require_auditor_company] = lambda: company
                for invalid in ({"sort_by": "private_snapshot"}, {"sort_direction": "sideways"}):
                    self.assertEqual(await get_status(path, {**params, **invalid}), 422)
                app.dependency_overrides[require_auditor] = denied
                app.dependency_overrides[require_auditor_company] = denied
        self.assertEqual(await get_status(
            "/attendance/audit/applications/categories/export", {"month": "2026-12"},
        ), 403)
        uow.__aenter__.assert_not_awaited()

    async def test_default_company_uses_latest_active_employment_not_company_sort_order(self):
        first = AuditCompany(id=uuid4(), company_code="A", legal_name="First company")
        latest = AuditCompany(id=uuid4(), company_code="Z", legal_name="Current company")
        access = AuditorAccess(uuid4(), (first, latest))
        with patch("app.audit.infrastructure.attendance_router.get_latest_active_employee_company_id",
                   AsyncMock(return_value=latest.id)) as current_company:
            company = await require_auditor_company(access, unit_of_work(MagicMock()))
        self.assertEqual(company.id, latest.id)
        self.assertEqual(current_company.await_args.args[1], access.user_id)

    async def test_missing_or_unauthorized_current_company_does_not_fall_back_to_another_company(self):
        company = AuditCompany(id=uuid4(), company_code="A", legal_name="Authorized company")
        access = AuditorAccess(uuid4(), (company,))
        for current_id in (None, uuid4()):
            with self.subTest(current_id=current_id), patch(
                "app.audit.infrastructure.attendance_router.get_latest_active_employee_company_id",
                AsyncMock(return_value=current_id),
            ), self.assertRaises(HTTPException) as failure:
                await require_auditor_company(access, unit_of_work(MagicMock()))
            self.assertEqual(failure.exception.status_code, 403)

    async def test_current_database_role_not_token_claims_controls_access(self):
        authorization = MagicMock(execute=AsyncMock(return_value=SimpleNamespace(role_codes=["SYSTEM_ADMIN"])))
        with self.assertRaises(HTTPException) as failure:
            await require_auditor({"sub": str(uuid4()), "role_codes": ["AUDITOR"]}, authorization, MagicMock())
        self.assertEqual(failure.exception.status_code, 403)

    async def test_auditor_companies_come_only_from_active_employee_assignments(self):
        user_id, company_id = uuid4(), uuid4()
        authorization = MagicMock(execute=AsyncMock(return_value=SimpleNamespace(role_codes=["AUDITOR"])))
        company = SimpleNamespace(id=company_id, company_code="TEST", legal_name="Test company")
        session = MagicMock(scalars=AsyncMock(return_value=rows([company])))
        with patch("app.audit.infrastructure.attendance_router.get_active_employee_company_ids", AsyncMock(return_value=[company_id])) as scope:
            access = await require_auditor({"sub": str(user_id)}, authorization, unit_of_work(session))
        authorization.execute.assert_awaited_once_with(user_id)
        self.assertEqual(scope.await_args.args[1], user_id)
        self.assertEqual([company.id for company in access.companies], [company_id])

    async def test_missing_company_assignment_is_denied(self):
        authorization = MagicMock(execute=AsyncMock(return_value=SimpleNamespace(role_codes=["AUDITOR"])))
        session = MagicMock(scalars=AsyncMock(return_value=rows([])))
        with patch("app.audit.infrastructure.attendance_router.get_active_employee_company_ids", AsyncMock(return_value=[])):
            with self.assertRaises(HTTPException) as failure:
                await require_auditor({"sub": str(uuid4())}, authorization, unit_of_work(session))
        self.assertEqual(failure.exception.status_code, 403)

    async def test_company_scoped_role_cannot_grant_other_employment_company(self):
        user_id, first, second, role_id = (uuid4() for _ in range(4))
        authorization = MagicMock(execute=AsyncMock(return_value=SimpleNamespace(role_codes=["AUDITOR"])))
        company = SimpleNamespace(id=first, company_code="A", legal_name="Test company")
        session = MagicMock(scalars=AsyncMock(return_value=rows([company])))
        with patch("app.audit.infrastructure.attendance_router.get_active_employee_company_ids", AsyncMock(return_value=[first, second])):
            await require_auditor({"sub": str(user_id)}, authorization, unit_of_work(session))
        statement = session.scalars.await_args.args[0].with_only_columns(CompanyModel.id)
        engine = create_engine("sqlite://")
        try:
            with engine.begin() as connection:
                connection.execute(text("ATTACH DATABASE ':memory:' AS identity"))
                connection.execute(text("ATTACH DATABASE ':memory:' AS core"))
                connection.execute(text("CREATE TABLE core.companies (id TEXT, company_code TEXT, is_active BOOLEAN, status TEXT)"))
                connection.execute(text("CREATE TABLE identity.roles (id TEXT, role_code TEXT, is_active BOOLEAN)"))
                connection.execute(text(
                    "CREATE TABLE identity.user_roles (id TEXT, user_id TEXT, role_id TEXT, company_id TEXT, "
                    "org_unit_id TEXT, effective_from DATE, effective_to DATE)"
                ))
                for company_id, code in ((first, "A"), (second, "B")):
                    connection.execute(text("INSERT INTO core.companies VALUES (:id, :code, 1, 'ACTIVE')"),
                                       {"id": company_id.hex, "code": code})
                connection.execute(text("INSERT INTO identity.roles VALUES (:id, 'AUDITOR', 1)"), {"id": role_id.hex})
                connection.execute(text(
                    "INSERT INTO identity.user_roles VALUES (:id, :user, :role, :company, NULL, '2000-01-01', NULL)"
                ), {"id": uuid4().hex, "user": user_id.hex, "role": role_id.hex, "company": first.hex})
                self.assertEqual(connection.execute(statement).scalars().all(), [first])
                connection.execute(text("UPDATE identity.user_roles SET company_id = NULL"))
                self.assertEqual(connection.execute(statement).scalars().all(), [first, second])
                connection.execute(text("UPDATE identity.user_roles SET org_unit_id = :unit"), {"unit": uuid4().hex})
                self.assertEqual(connection.execute(statement).scalars().all(), [])
                connection.execute(text("UPDATE identity.user_roles SET org_unit_id = NULL, effective_to = '2001-01-01'"))
                self.assertEqual(connection.execute(statement).scalars().all(), [])
                connection.execute(text("UPDATE identity.user_roles SET effective_to = NULL"))
                connection.execute(text("UPDATE identity.roles SET is_active = 0"))
                self.assertEqual(connection.execute(statement).scalars().all(), [])
                connection.execute(text("UPDATE identity.roles SET is_active = 1, role_code = 'HR_ADMIN'"))
                self.assertEqual(connection.execute(statement).scalars().all(), [])
        finally:
            engine.dispose()


class AttendanceAuditEndpointTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        clock = patch("app.audit.infrastructure.attendance_router.utc_now", return_value=NOW)
        clock.start()
        self.addCleanup(clock.stop)
        self.company_id = uuid4()
        self.other_company_id = uuid4()
        self.access = AuditorAccess(uuid4(), (
            AuditCompany(id=self.company_id, company_code="TEST", legal_name="Test company"),
        ))
        self.employee = SimpleNamespace(
            id=uuid4(), preferred_name=None, first_name="Test", middle_name=None, last_name="Employee", suffix=None,
        )

    def assignment(self, company_id):
        return SimpleNamespace(
            company_id=company_id, effective_from=date(2026, 12, 1), effective_to=None, separation_date=None,
        )

    def record(self, metadata):
        return SimpleNamespace(
            id=uuid4(), work_date=NOW.date(), punch_metadata=metadata,
            clock_in_at=NOW, clock_out_at=None, corrected_clock_in_at=None, corrected_clock_out_at=None,
            record_status="VALID",
        )

    async def execute(self, assignments, records, rejections=None, **sorting):
        session = MagicMock(
            scalar=AsyncMock(return_value=self.employee),
            scalars=AsyncMock(side_effect=[rows(assignments), rows(records), rows(rejections or [])]),
        )
        return await get_attendance_patterns(
            NOW.date(), NOW.date(), "TEST", self.access.companies[0], unit_of_work(session), **sorting,
        )

    async def test_csv_exports_all_entries_and_reuses_authorized_evidence_and_sorting(self):
        records = [self.record({}) for _ in range(26)]
        for record in records:
            record.clock_out_at = NOW + timedelta(hours=1)
        records.append(self.record({"clock_in": {"geofence_validation": {"company_id": str(self.other_company_id)}}}))
        session = MagicMock(
            scalar=AsyncMock(return_value=self.employee),
            scalars=AsyncMock(side_effect=[rows([self.assignment(self.company_id)]), rows(records), rows([])]),
        )
        response = await export_attendance_patterns(
            NOW.date(), NOW.date(), "TEST", self.access.companies[0], unit_of_work(session),
            AttendanceSort.TIME, SortDirection.DESC,
        )
        exported = list(csv.DictReader(StringIO(response.body.decode("utf-8-sig"))))
        self.assertEqual(len(exported), 52)
        self.assertEqual(exported[0]["Action"], "CLOCK_OUT")
        self.assertTrue(all(row["Company"] == "TEST" for row in exported))
        self.assertTrue(all(row["Time (PHT)"].endswith("+0800") for row in exported))

    async def test_client_company_parameter_cannot_override_the_default_company(self):
        from fastapi import FastAPI
        from app.core.generics.uow import get_unit_of_work
        session = MagicMock(
            scalar=AsyncMock(return_value=self.employee),
            scalars=AsyncMock(side_effect=[
                rows([self.assignment(self.company_id), self.assignment(self.other_company_id)]),
                rows([self.record({"clock_in": {"geofence_validation": {"company_id": str(self.other_company_id)}}})]),
                rows([]),
            ]),
        )
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[require_auditor_company] = lambda: self.access.companies[0]
        app.dependency_overrides[get_unit_of_work] = lambda: unit_of_work(session)
        messages = []

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            messages.append(message)

        await app({
            "type": "http", "method": "GET", "path": "/attendance/audit/patterns",
            "raw_path": b"/attendance/audit/patterns", "root_path": "",
            "query_string": f"from_date=2026-12-18&to_date=2026-12-18&employee_code=TEST&company_id={self.other_company_id}".encode(),
            "headers": [], "scheme": "http", "http_version": "1.1",
            "client": ("test", 1), "server": ("test", 80),
        }, receive, send)
        self.assertEqual(messages[0]["status"], 200)
        body = json.loads(b"".join(message.get("body", b"") for message in messages))
        self.assertEqual(body["data"]["company_id"], str(self.company_id))
        self.assertEqual(body["data"]["company_code"], "TEST")
        self.assertEqual(body["data"]["entries"], [])

    async def test_other_company_and_ambiguous_gps_records_are_withheld(self):
        own = self.record({"clock_in": {"geofence_validation": {
            "company_id": str(self.company_id), "latitude": 14.6, "longitude": 121, "accuracy_meters": 5,
        }}})
        other = self.record({"clock_in": {"geofence_validation": {
            "company_id": str(self.other_company_id), "latitude": 40, "longitude": 80, "accuracy_meters": 5,
        }}})
        ambiguous = self.record({"clock_in": {"location_report": {"latitude": 30, "longitude": 70}}})
        response = await self.execute(
            [self.assignment(self.company_id), self.assignment(self.other_company_id)], [own, other, ambiguous],
        )
        self.assertEqual(len(response.data.entries), 1)
        self.assertEqual(response.data.entries[0].latitude, 14.6)
        self.assertNotIn("punch_metadata", response.data.entries[0].model_dump())

    async def test_rejections_and_missing_gps_are_visible_with_single_company_attribution(self):
        rejected = SimpleNamespace(
            id=uuid4(), attempted_at=NOW, punch_metadata={}, punch_action="CLOCK_OUT",
            client_channel="mobile", rule_code="PUNCH_VALIDATION_FAILED", reason="Outside the permitted area.",
        )
        response = await self.execute([self.assignment(self.company_id)], [self.record({})], [rejected])
        self.assertEqual(response.data.recorded_count, 1)
        self.assertEqual(response.data.rejected_count, 1)
        self.assertEqual(response.data.missing_gps_count, 2)
        self.assertEqual(response.data.review_count, 1)

    async def test_oversized_period_and_result_fail_explicitly(self):
        with self.assertRaises(HTTPException) as failure:
            await get_attendance_patterns(
                NOW.date() - timedelta(days=90), NOW.date(), "TEST", self.access.companies[0], MagicMock(),
            )
        self.assertEqual(failure.exception.status_code, 422)
        with self.assertRaises(HTTPException) as failure:
            await self.execute([self.assignment(self.company_id)], [self.record({})] * (MAX_SOURCE_RECORDS + 1))
        self.assertEqual(failure.exception.status_code, 422)
        with self.assertRaises(HTTPException) as failure:
            await get_attendance_patterns(date.max, date.max, "TEST", self.access.companies[0], MagicMock())
        self.assertEqual(failure.exception.status_code, 422)

    async def test_ninety_inclusive_days_are_allowed(self):
        session = MagicMock(
            scalar=AsyncMock(return_value=self.employee),
            scalars=AsyncMock(side_effect=[rows([self.assignment(self.company_id)]), rows([]), rows([])]),
        )
        response = await get_attendance_patterns(
            NOW.date() - timedelta(days=89), NOW.date(), "TEST", self.access.companies[0], unit_of_work(session),
        )
        self.assertEqual(response.data.entries, [])

    async def test_correction_only_attendance_does_not_claim_original_gps_capture(self):
        record = self.record({"clock_in": {"location_report": {
            "latitude": 14.6, "longitude": 121, "accuracy_meters": 5,
        }}})
        record.clock_in_at = None
        record.corrected_clock_in_at = NOW
        response = await self.execute([self.assignment(self.company_id)], [record])
        entry = response.data.entries[0]
        self.assertEqual(entry.punched_at, NOW)
        self.assertIsNone(entry.latitude)
        self.assertIn("CORRECTION_ONLY", {flag.code for flag in entry.indicators})
