import asyncio
import csv
import json
import os
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from io import StringIO
from uuid import uuid4
from unittest.mock import patch

import asyncpg
from sqlalchemy import Column, MetaData, Table, func, insert, select, text, update
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.audit.application_analytics import (
    ApplicationCategory, ApplicationSort, MonthBasis, application_documents, month_window, monthly_applications, summary_columns,
)
from app.audit.application_context import ApplicationAuditActorMiddleware, application_actor, install_application_audit_context
from app.audit.attendance_patterns import AuditCompany
from app.audit.infrastructure.application_models import ApplicationAuditEventModel
from app.audit.infrastructure.application_router import (
    application_analytics, application_detail, export_application_categories, export_applications,
)
from app.audit.reporting import SortDirection
from app.audit.infrastructure.attendance_router import AuditorAccess
from app.auth.infrastructure.approval_resources import RESOURCE_MODELS
from app.auth.infrastructure.approval_routing_model import ApprovalRouteModel
from app.auth.infrastructure.db_model import UserModel
from app.core.generics.uow import GenUnitOfWork
from app.filemaintenance.companies.infrastructure.db_model import CompanyModel
from app.filemaintenance.employees.infrastructure.db_model import EmployeeModel, EmploymentAssignmentModel
from app.filemaintenance.leaves.infrastructure.leave_records_db_model import LeaveLedgerModel
from app.filemaintenance.leaves.infrastructure.db_model import LeaveTypeModel
from app.filemaintenance.schedule.infrastructure.db_model import ScheduleTemplateModel
from app.filemaintenance.schedule.infrastructure.schedule_upload_db_model import ScheduleUploadBatchRowModel
from app.attendance.infrastructure.db_model import OvertimeApplicationModel, OvertimeApprovalReturnModel


class MonthWindowTests(unittest.TestCase):
    def test_month_boundaries_use_philippine_time_and_december_rollover(self):
        first, next_month, start, end = month_window("2026-12")
        self.assertEqual((first, next_month), (date(2026, 12, 1), date(2027, 1, 1)))
        self.assertEqual(start, datetime(2026, 11, 30, 16, tzinfo=timezone.utc))
        self.assertEqual(end, datetime(2026, 12, 31, 16, tzinfo=timezone.utc))
        for invalid in ("2026-13", "2026-1", "9999-12", "2026-00", "2026-+1", "invalid"):
            with self.subTest(month=invalid), self.assertRaises(ValueError):
                month_window(invalid)


class ApplicationActorContextTests(unittest.IsolatedAsyncioTestCase):
    async def test_concurrent_requests_keep_their_verified_actor_and_reset_afterward(self):
        first, second = uuid4(), uuid4()
        seen = {}

        async def application(scope, receive, send):
            await asyncio.sleep(0)
            seen[scope["path"]] = application_actor.get()

        async def unused():
            return {}

        middleware = ApplicationAuditActorMiddleware(application)
        with patch("app.audit.application_context.decode_access_token", side_effect=lambda token: {"sub": str(first if token == "first" else second)}):
            await asyncio.gather(*[
                middleware({"type": "http", "path": token, "headers": [(b"authorization", f"Bearer {token}".encode())]}, unused, unused)
                for token in ("first", "second")
            ])
        self.assertEqual(seen, {"first": first, "second": second})
        self.assertIsNone(application_actor.get())

    async def test_invalid_token_never_inherits_a_previous_actor(self):
        import jwt
        seen = []

        async def application(scope, receive, send):
            seen.append(application_actor.get())

        async def unused():
            return {}

        previous = application_actor.set(uuid4())
        try:
            with patch("app.audit.application_context.decode_access_token", side_effect=jwt.InvalidTokenError):
                await ApplicationAuditActorMiddleware(application)(
                    {"type": "http", "headers": [(b"authorization", b"Bearer invalid")]}, unused, unused,
                )
            self.assertEqual(seen, [None])
        finally:
            application_actor.reset(previous)


class ApplicationAuditDatabaseTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.database_name = "magnus_application_audit_test_" + uuid4().hex
        cls.base_url = make_url(os.environ["DATABASE_URL"])
        cls.url = cls.base_url.set(database=cls.database_name)
        asyncio.run(cls._create_database())

    @classmethod
    async def _create_database(cls):
        admin = await asyncpg.connect(cls.base_url.set(drivername="postgresql").render_as_string(hide_password=False))
        try:
            await admin.execute(f'CREATE DATABASE "{cls.database_name}"')
        finally:
            await admin.close()
        engine = create_async_engine(cls.url, poolclass=NullPool)
        configured = False
        try:
            metadata = MetaData()
            models = {entry[0] for entry in RESOURCE_MODELS.values()} | {
                EmployeeModel, EmploymentAssignmentModel, UserModel, CompanyModel, ApprovalRouteModel,
                OvertimeApprovalReturnModel, LeaveLedgerModel, ScheduleUploadBatchRowModel,
                LeaveTypeModel, ScheduleTemplateModel,
            }
            for model in models:
                source = model.__table__
                Table(source.name, metadata, *[Column(column.name, column.type, nullable=True)
                                               for column in source.columns], schema=source.schema)
            async with engine.begin() as connection:
                for schema in sorted({table.schema for table in metadata.tables.values()}):
                    await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
                await connection.execute(text("CREATE DOMAIN core.positive_minutes AS integer"))
                await connection.run_sync(metadata.create_all)
            sql = (Path(__file__).resolve().parents[1] / "sql" / "20261218_application_audit.sql").read_text()
            async with engine.begin() as connection:
                for statement in sql.split("-- migration:statement"):
                    statement = statement.strip()
                    if statement and statement not in ("BEGIN;", "COMMIT;"):
                        await connection.execute(text(statement))
                # Freeze only this isolated database's audit clock for deterministic monthly tests.
                await connection.execute(text(
                    "ALTER TABLE core.application_audit_events ALTER COLUMN occurred_at "
                    "SET DEFAULT timestamptz '2026-12-18 02:00:00+00'"
                ))
            configured = True
        finally:
            await engine.dispose()
            if not configured:
                await cls._drop_database()

    @classmethod
    async def _drop_database(cls):
        admin = await asyncpg.connect(cls.base_url.set(drivername="postgresql").render_as_string(hide_password=False))
        try:
            await admin.execute(f'DROP DATABASE "{cls.database_name}"')
        finally:
            await admin.close()

    @classmethod
    def tearDownClass(cls):
        asyncio.run(cls._drop_database())

    async def asyncSetUp(self):
        self.engine = create_async_engine(self.url, poolclass=NullPool)
        install_application_audit_context(self.engine.sync_engine)
        self.factory = async_sessionmaker(self.engine, expire_on_commit=False)
        self.company, self.other_company, self.employee, self.other_employee, self.actor, self.actor_employee = (uuid4() for _ in range(6))
        self.access = AuditorAccess(self.actor, (AuditCompany(id=self.company, company_code="TEST", legal_name="Synthetic company"),))
        async with self.engine.begin() as connection:
            for company in (self.company, self.other_company):
                await connection.execute(insert(CompanyModel).values(id=company, company_code=company.hex[:20], status="ACTIVE", is_active=True))
            for employee, code, name in (
                (self.employee, "TEST-EMP", "Synthetic employee"),
                (self.other_employee, "OTHER-EMP", "Other synthetic employee"),
                (self.actor_employee, "TEST-AUDITOR", "Synthetic auditor"),
            ):
                await connection.execute(insert(EmployeeModel).values(
                    id=employee, employee_no=code, first_name=name, last_name="Test", is_active=True, record_status="ACTIVE",
                ))
            await connection.execute(insert(UserModel).values(id=self.actor, employee_id=self.actor_employee, username="synthetic-auditor"))
            for employee, company in ((self.employee, self.company), (self.other_employee, self.other_company)):
                await connection.execute(insert(EmploymentAssignmentModel).values(
                    id=uuid4(), employee_id=employee, company_id=company, is_active=True, status="ACTIVE",
                    effective_from=date(2020, 1, 1),
                ))

    async def asyncTearDown(self):
        await self.engine.dispose()

    async def application(self, *, employee=None, status="PENDING", created=None, reason="Finish assigned work"):
        application_id = uuid4()
        actor = application_actor.set(self.actor)
        try:
            async with self.engine.begin() as connection:
                await connection.execute(insert(OvertimeApplicationModel).values(
                    id=application_id, employee_id=employee or self.employee, application_no=f"TEST-{application_id}",
                    attendance_date=date(2026, 12, 18), requested_start_at=datetime(2026, 12, 18, 9, tzinfo=timezone.utc),
                    requested_end_at=datetime(2026, 12, 18, 10, tzinfo=timezone.utc), requested_minutes=60,
                    status=status, reason=reason, overtime_type="REGULAR_OVERTIME", is_active=True,
                    created_at=created or datetime(2026, 12, 18, tzinfo=timezone.utc), created_by=self.actor,
                ))
        finally:
            application_actor.reset(actor)
        return application_id

    async def report(self, basis=MonthBasis.SUBMISSION, category=ApplicationCategory.ALL, **filters):
        return (await application_analytics(
            "2026-12", category, basis, filters.get("employee_code"), filters.get("reviewer_code"), filters.get("application_status"),
            filters.get("page", 1), filters.get("page_size", 25), self.access, GenUnitOfWork(self.factory),
            filters.get("sort_by", ApplicationSort.FILED), filters.get("sort_direction", SortDirection.DESC),
        )).data

    async def test_sorting_precedes_pagination_and_csv_exports_every_scoped_filtered_row(self):
        reason = '=SUM(1,2)\nQuoted "reason", café'
        own = {await self.application(reason=reason) for _ in range(27)}
        await self.application(employee=self.other_employee, reason="Other company private reason")
        await self.application(status="APPROVED", reason="Excluded status")
        pages = [await self.report(
            page=page, sort_by=ApplicationSort.REFERENCE, sort_direction=SortDirection.ASC,
            employee_code=" TEST-EMP ", application_status="PENDING",
        ) for page in (1, 2)]
        items = [item for page in pages for item in page.items]
        self.assertEqual([len(page.items) for page in pages], [25, 2])
        self.assertEqual({item.id for item in items}, own)
        self.assertEqual([item.reference for item in items], sorted(item.reference for item in items))
        descending = await self.report(
            sort_by=ApplicationSort.REFERENCE, sort_direction=SortDirection.DESC, application_status="PENDING",
        )
        self.assertEqual(descending.items[0].id, items[-1].id)
        response = await export_applications(
            month="2026-12", category=ApplicationCategory.OT, basis=MonthBasis.WORK,
            employee_code=" TEST-EMP ", reviewer_code=None, application_status="PENDING",
            access=self.access, uow=GenUnitOfWork(self.factory),
            sort_by=ApplicationSort.REFERENCE, sort_direction=SortDirection.ASC,
        )
        body = response.body.decode("utf-8-sig")
        exported = list(csv.DictReader(StringIO(body)))
        self.assertEqual(len(exported), 27)
        self.assertEqual([row["Reference"] for row in exported], [item.reference for item in items])
        self.assertEqual({row["Reason"] for row in exported}, {"'" + reason})
        self.assertTrue(all(row["Created (PHT)"].endswith("+0800") for row in exported))
        self.assertNotIn("Other company private reason", body)
        self.assertNotIn("Excluded status", body)
        self.assertEqual(response.headers["cache-control"], "no-store")
        empty = await export_applications(
            "2026-12", ApplicationCategory.OT, MonthBasis.WORK, "TEST-EMP", "OTHER-EMP", "PENDING",
            self.access, GenUnitOfWork(self.factory),
        )
        self.assertEqual(list(csv.DictReader(StringIO(empty.body.decode("utf-8-sig")))), [])

    async def test_sort_columns_handle_nulls_and_ties_consistently(self):
        first = await self.application()
        second = await self.application()
        for column in ApplicationSort:
            with self.subTest(column=column):
                result = await self.report(sort_by=column, sort_direction=SortDirection.ASC)
                self.assertEqual([item.id for item in result.items], sorted((first, second)))
        approved = await self.application()
        async with self.engine.begin() as connection:
            await connection.execute(update(OvertimeApplicationModel).where(
                OvertimeApplicationModel.id == approved,
            ).values(status="APPROVED", approved_by_id=self.actor))
        for direction in SortDirection:
            result = await self.report(sort_by=ApplicationSort.DECISION, sort_direction=direction)
            self.assertEqual(result.items[0].id, approved)
            self.assertIsNotNone(result.items[0].decision_at)
            self.assertTrue(all(item.decision_at is None for item in result.items[1:]))

    async def test_automatic_company_scope_counts_and_history_do_not_leak_other_company(self):
        own = await self.application()
        other = await self.application(employee=self.other_employee, reason="Other company private reason")
        report = await self.report()
        self.assertEqual(report.summary.total, 1)
        self.assertEqual([item.id for item in report.items], [own])
        self.assertEqual(report.categories[0].total, 1)
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as denied:
            await application_detail("overtime_application", other, self.access, GenUnitOfWork(self.factory))
        self.assertEqual(denied.exception.status_code, 404)
        detail = (await application_detail("overtime_application", own, self.access, GenUnitOfWork(self.factory))).data
        self.assertEqual(detail.events[0].action, "SUBMITTED")
        self.assertEqual(detail.events[0].actor_code, "TEST-AUDITOR")
        self.assertTrue(detail.history_complete)
        self.assertEqual((await self.report(employee_code=" TEST-EMP ")).summary.total, 1)
        self.assertEqual((await self.report(employee_code="OTHER-EMP")).summary.total, 0)
        self.assertEqual((await self.report(reviewer_code="TEST-AUDITOR")).summary.total, 0)

    async def test_decision_and_return_events_preserve_actor_time_reason_and_prior_approval(self):
        application_id = await self.application()
        actor = application_actor.set(self.actor)
        try:
            async with self.engine.begin() as connection:
                await connection.execute(update(OvertimeApplicationModel).where(OvertimeApplicationModel.id == application_id).values(
                    status="APPROVED", approved_by_id=self.actor, supervisor_approved_minutes=60, final_payable_minutes=60,
                ))
            approved = await self.report()
            self.assertEqual(approved.summary.approved, 1)
            self.assertIsNotNone(approved.items[0].decision_at)
            self.assertIsNotNone(approved.items[0].decision_by)
            self.assertEqual(approved.summary.turnaround_samples, 1)
            self.assertEqual((await self.report(reviewer_code="TEST-AUDITOR")).summary.total, 1)
            self.assertEqual((await self.report(reviewer_code="OTHER-EMP")).summary.total, 0)
            async with self.engine.begin() as connection:
                await connection.execute(insert(OvertimeApprovalReturnModel).values(
                    id=uuid4(), application_id=application_id, actor_id=self.actor, reason="Recheck payable hours",
                    returned_at=func.now(),
                ))
                await connection.execute(update(OvertimeApplicationModel).where(OvertimeApplicationModel.id == application_id).values(
                    status="PENDING", approved_by_id=None, supervisor_approved_minutes=None, final_payable_minutes=None,
                ))
        finally:
            application_actor.reset(actor)
        report = await self.report(basis=MonthBasis.DECISION)
        self.assertEqual(report.summary.pending, 1)
        self.assertIsNone(report.items[0].decision_at)
        detail = (await application_detail("overtime_application", application_id, self.access, GenUnitOfWork(self.factory))).data
        self.assertEqual([event.action for event in detail.events], ["SUBMITTED", "APPROVED", "RETURNED"])
        self.assertEqual(detail.events[-1].reason, "Recheck payable hours")

    async def test_failed_transaction_has_no_history_and_technical_updates_have_no_fake_edits(self):
        application_id = await self.application()
        with self.assertRaises(ValueError):
            async with self.engine.begin() as connection:
                await connection.execute(update(OvertimeApplicationModel).where(OvertimeApplicationModel.id == application_id).values(status="APPROVED"))
                raise ValueError("Synthetic rollback")
        async with self.engine.begin() as connection:
            await connection.execute(update(OvertimeApplicationModel).where(OvertimeApplicationModel.id == application_id).values(payroll_posted=True))
        detail = (await application_detail("overtime_application", application_id, self.access, GenUnitOfWork(self.factory))).data
        self.assertEqual([event.action for event in detail.events], ["SUBMITTED"])
        self.assertEqual(detail.application.status, "PENDING")

    async def test_audit_history_rejects_update_and_delete(self):
        await self.application()
        from sqlalchemy.exc import DBAPIError
        for mutation in ("UPDATE core.application_audit_events SET action = 'EDITED'", "DELETE FROM core.application_audit_events"):
            with self.subTest(mutation=mutation), self.assertRaises(DBAPIError):
                async with self.engine.begin() as connection:
                    await connection.execute(text(mutation))

    async def test_archiving_has_an_explicit_action_and_preserves_history(self):
        application_id = await self.application()
        async with self.engine.begin() as connection:
            await connection.execute(update(OvertimeApplicationModel).where(
                OvertimeApplicationModel.id == application_id,
            ).values(is_active=False))
        detail = (await application_detail("overtime_application", application_id, self.access, GenUnitOfWork(self.factory))).data
        self.assertEqual(detail.application.status, "ARCHIVED")
        self.assertEqual([event.action for event in detail.events], ["SUBMITTED", "ARCHIVED"])

    async def test_leave_return_records_the_flushed_reversal_remarks(self):
        model = RESOURCE_MODELS["leave_application"][0]
        application_id = uuid4()
        async with self.engine.begin() as connection:
            await connection.execute(insert(model).values(
                id=application_id, employee_id=self.employee, status="APPROVED",
                start_at=datetime(2026, 12, 18, tzinfo=timezone.utc),
                end_at=datetime(2026, 12, 18, 8, tzinfo=timezone.utc),
                application_no="LEAVE-RETURN", reason="Synthetic leave",
            ))
        async with self.engine.begin() as connection:
            await connection.execute(insert(LeaveLedgerModel).values(
                id=uuid4(), reference_type="LEAVE_APPLICATION", reference_id=application_id,
                transaction_type="LEAVE_REVERSAL", posted_at=func.now(), remarks="Recheck leave charge",
            ))
            await connection.execute(update(model).where(model.id == application_id).values(status="PENDING"))
        detail = (await application_detail("leave_application", application_id, self.access, GenUnitOfWork(self.factory))).data
        self.assertEqual(detail.events[-1].action, "RETURNED")
        self.assertEqual(detail.events[-1].reason, "Recheck leave charge")

    async def test_work_month_and_status_drilldown_keep_monthly_totals(self):
        await self.application(created=datetime(2026, 11, 15, tzinfo=timezone.utc), status="DRAFT")
        await self.application()
        report = await self.report(basis=MonthBasis.WORK, application_status="APPROVED")
        self.assertEqual(report.summary.total, 1)
        self.assertEqual(report.filtered_count, 0)
        self.assertEqual(report.items, [])

    async def test_ambiguous_company_is_withheld_and_old_values_are_redacted_after_company_change(self):
        async with self.engine.begin() as connection:
            await connection.execute(insert(EmploymentAssignmentModel).values(
                id=uuid4(), employee_id=self.employee, company_id=self.other_company,
                is_active=True, effective_from=date(2020, 1, 1),
            ))
        await self.application()
        self.assertEqual((await self.report()).summary.total, 0)
        application_id = await self.application(employee=self.other_employee, reason="Other company private reason")
        actor = application_actor.set(self.actor)
        try:
            async with self.engine.begin() as connection:
                third = uuid4()
                await connection.execute(insert(EmployeeModel).values(id=third, employee_no="THIRD", first_name="Synthetic", last_name="Target"))
                await connection.execute(insert(EmploymentAssignmentModel).values(
                    id=uuid4(), employee_id=third, company_id=self.company, is_active=True, effective_from=date(2020, 1, 1),
                ))
                await connection.execute(update(OvertimeApplicationModel).where(OvertimeApplicationModel.id == application_id).values(
                    employee_id=third, reason="New company reason",
                ))
        finally:
            application_actor.reset(actor)
        detail = (await application_detail("overtime_application", application_id, self.access, GenUnitOfWork(self.factory))).data
        self.assertNotIn("Other company private reason", detail.model_dump_json())
        self.assertFalse(detail.history_complete)
        both = AuditorAccess(self.actor, (
            self.access.companies[0],
            AuditCompany(id=self.other_company, company_code="OTHER", legal_name="Other synthetic company"),
        ))
        report = (await application_analytics(
            "2026-12", ApplicationCategory.ALL, MonthBasis.SUBMISSION, None, None, None,
            1, 25, both, GenUnitOfWork(self.factory),
        )).data
        self.assertEqual([item.id for item in report.items].count(application_id), 1)

    async def test_legacy_creation_and_update_times_are_not_invented_submission_or_approval_times(self):
        application_id = uuid4()
        async with self.engine.begin() as connection:
            await connection.execute(text("ALTER TABLE attendance.overtime_applications DISABLE TRIGGER capture_application_audit"))
            await connection.execute(insert(OvertimeApplicationModel).values(
                id=application_id, employee_id=self.employee, application_no=f"OLD-{application_id}",
                attendance_date=date(2026, 12, 18), status="APPROVED", approved_by_id=self.actor,
                reason="Legacy record", overtime_type="REGULAR_OVERTIME", is_active=True,
                created_at=datetime(2026, 12, 1, tzinfo=timezone.utc), updated_at=datetime(2026, 12, 18, tzinfo=timezone.utc),
            ))
            await connection.execute(text("ALTER TABLE attendance.overtime_applications ENABLE TRIGGER capture_application_audit"))
        report = await self.report()
        self.assertEqual(report.summary.total, 1)
        self.assertEqual(report.summary.submission_time_missing, 1)
        self.assertEqual(report.summary.turnaround_samples, 0)
        self.assertIsNone(report.items[0].submitted_at)
        self.assertIsNone(report.items[0].decision_at)
        self.assertIsNone(report.summary.average_decision_hours)
        self.assertEqual((await self.report(basis=MonthBasis.DECISION)).summary.total, 0)

    async def test_all_supported_filing_categories_are_counted_without_mixing_time_quantities(self):
        stamp = datetime(2026, 12, 18, tzinfo=timezone.utc)
        user = uuid4()
        batch = uuid4()
        resources = {
            "official_business_request": dict(employee_id=self.employee, request_no="OB-TEST", start_at=stamp,
                                              end_at=stamp.replace(hour=1), purpose="Client visit"),
            "leave_application": dict(employee_id=self.employee, application_no="LV-TEST", start_at=stamp,
                                      end_at=stamp.replace(hour=1), submitted_at=stamp, reason="Leave"),
            "attendance_correction": dict(employee_id=self.employee, user_id=user, work_date=stamp.date(), reason="Missing punch"),
            "emergency_schedule_request": dict(employee_id=self.employee, work_date=stamp.date(), requested_at=stamp, reason="Change shift"),
            "early_out_incentive": dict(employee_id=self.employee, application_no="INC-TEST", work_date=stamp.date(),
                                       job_order_reference="TEST-JO", accomplishment_remarks="Completed work"),
            "schedule_upload_batch": dict(id=batch, supervisor_employee_id=self.employee, submitted_at=stamp,
                                         batch_no="UP-TEST", file_name="test.csv", row_count=1),
            "invalid_attendance": dict(user_id=user, work_date=stamp.date(), record_status="INVALID"),
        }
        await self.application()
        actor = application_actor.set(self.actor)
        try:
            async with self.engine.begin() as connection:
                await connection.execute(insert(UserModel).values(id=user, employee_id=self.employee, username="synthetic-employee"))
                for resource, fields in resources.items():
                    model, status_field, pending, _ = RESOURCE_MODELS[resource]
                    values = dict(fields)
                    values.setdefault("id", uuid4())
                    values[status_field] = pending
                    if "created_at" in model.__table__.c:
                        values["created_at"] = stamp
                    await connection.execute(insert(model).values(**values))
                await connection.execute(insert(ScheduleUploadBatchRowModel).values(id=uuid4(), batch_id=batch, company_id=self.company))
                model = RESOURCE_MODELS["schedule_upload_batch"][0]
                await connection.execute(update(model).where(model.id == batch).values(file_name="confirmed.csv"))
        finally:
            application_actor.reset(actor)
        report = await self.report()
        self.assertEqual(report.summary.total, 8)
        self.assertEqual(report.summary.pending, 8)
        self.assertTrue(all(category.total == 1 for category in report.categories))
        self.assertEqual((await self.report(category=ApplicationCategory.OB)).summary.total, 1)
        exported = await export_application_categories(
            "2026-12", ApplicationCategory.ALL, MonthBasis.SUBMISSION, None, None,
            self.access, GenUnitOfWork(self.factory),
        )
        categories = list(csv.DictReader(StringIO(exported.body.decode("utf-8-sig"))))
        self.assertEqual([row["Category"] for row in categories], [row.label for row in report.categories])
        self.assertTrue(all(row["Applications"] == "1" and row["Pending"] == "1" for row in categories))

    async def test_category_export_retains_summary_statuses_zero_categories_and_company_filters(self):
        await self.application()
        await self.application(status="APPROVED")
        await self.application(employee=self.other_employee)
        report = await self.report(application_status="PENDING")
        self.assertEqual(report.filtered_count, 1)
        response = await export_application_categories(
            "2026-12", ApplicationCategory.ALL, MonthBasis.SUBMISSION, " TEST-EMP ", None,
            self.access, GenUnitOfWork(self.factory),
        )
        categories = list(csv.DictReader(StringIO(response.body.decode("utf-8-sig"))))
        self.assertEqual(len(categories), 8)
        self.assertEqual(
            [(int(row["Applications"]), int(row["Pending"]), int(row["Approved"])) for row in categories],
            [(row.total, row.pending, row.approved) for row in report.categories],
        )
        self.assertEqual(categories[0]["Employee filter"], "TEST-EMP")
        for employee, reviewer in (("OTHER-EMP", None), (None, "OTHER-EMP")):
            response = await export_application_categories(
                "2026-12", ApplicationCategory.OT, MonthBasis.WORK, employee, reviewer,
                self.access, GenUnitOfWork(self.factory),
            )
            filtered = list(csv.DictReader(StringIO(response.body.decode("utf-8-sig"))))
            self.assertEqual(len(filtered), 1)
            self.assertEqual(filtered[0]["Applications"], "0")

    async def test_caller_company_parameter_cannot_override_server_scope(self):
        from fastapi import FastAPI
        from app.audit.infrastructure.application_router import router
        from app.audit.infrastructure.attendance_router import require_auditor
        from app.core.generics.uow import get_unit_of_work
        await self.application()
        other = await self.application(employee=self.other_employee)
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[require_auditor] = lambda: self.access
        app.dependency_overrides[get_unit_of_work] = lambda: GenUnitOfWork(self.factory)
        messages = []

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            messages.append(message)

        await app({
            "type": "http", "method": "GET", "path": "/attendance/audit/applications",
            "raw_path": b"/attendance/audit/applications", "root_path": "",
            "query_string": f"month=2026-12&company_id={self.other_company}".encode(),
            "headers": [], "scheme": "http", "http_version": "1.1",
            "client": ("test", 1), "server": ("test", 80),
        }, receive, send)
        self.assertEqual(messages[0]["status"], 200)
        body = json.loads(b"".join(message.get("body", b"") for message in messages))
        self.assertEqual(body["data"]["summary"]["total"], 1)
        self.assertNotIn(str(other), json.dumps(body))

    async def test_reapplying_schema_preserves_existing_history(self):
        application_id = await self.application()
        sql = (Path(__file__).resolve().parents[1] / "sql" / "20261218_application_audit.sql").read_text()
        async with self.engine.begin() as connection:
            for statement in sql.split("-- migration:statement"):
                statement = statement.strip()
                if statement and statement not in ("BEGIN;", "COMMIT;"):
                    await connection.execute(text(statement))
        detail = (await application_detail("overtime_application", application_id, self.access, GenUnitOfWork(self.factory))).data
        self.assertEqual([event.action for event in detail.events], ["SUBMITTED"])

    async def test_server_capture_time_is_the_actual_database_event_time(self):
        async with self.engine.begin() as connection:
            await connection.execute(text("ALTER TABLE core.application_audit_events ALTER COLUMN occurred_at SET DEFAULT clock_timestamp()"))
        try:
            async with self.engine.begin() as connection:
                before = await connection.scalar(text("SELECT clock_timestamp()"))
                application_id = await self.application()
                captured = await connection.scalar(select(ApplicationAuditEventModel.occurred_at).where(
                    ApplicationAuditEventModel.resource_id == application_id,
                ))
                after = await connection.scalar(text("SELECT clock_timestamp()"))
                self.assertLessEqual(before, captured)
                self.assertLessEqual(captured, after)
        finally:
            async with self.engine.begin() as connection:
                await connection.execute(text(
                    "ALTER TABLE core.application_audit_events ALTER COLUMN occurred_at "
                    "SET DEFAULT timestamptz '2026-12-18 02:00:00+00'"
                ))
