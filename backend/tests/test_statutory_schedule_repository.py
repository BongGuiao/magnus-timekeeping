import unittest
from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

from app.payroll.infrastructure.statutory_schedule_repository import (
    SqlAlchemyStatutoryScheduleRepository,
)


class FakeUnitOfWork:
    def __init__(self, session) -> None:
        self.session = session

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        return None


def draft_schedule(*, program_code: str | None = None, effective_to: date | None = None):
    now = datetime.now(timezone.utc)
    return SimpleNamespace(
        id=uuid4(),
        program_code=program_code,
        schedule_name="Test schedule",
        effective_from=date(2026, 1, 1),
        effective_to=effective_to,
        source_reference="Test source",
        status="DRAFT",
        created_at=now,
        created_by=None,
        updated_at=now,
        updated_by=None,
        row_version=1,
        calculation_basis="ANNUAL_YTD",
    )


class StatutoryScheduleRepositoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_activate_open_ended_contribution_schedule(self) -> None:
        schedule = draft_schedule(program_code="PAGIBIG")
        bracket = SimpleNamespace(
            bracket_number=1,
            compensation_min=Decimal("0"),
            compensation_max=None,
        )
        session = SimpleNamespace(
            scalar=AsyncMock(side_effect=[schedule, None]),
            scalars=AsyncMock(side_effect=[[bracket], []]),
            flush=AsyncMock(),
        )
        repository = SqlAlchemyStatutoryScheduleRepository(FakeUnitOfWork(session))

        result = await repository.set_contribution_schedule_status(
            schedule.id, "ACTIVE", uuid4()
        )

        self.assertEqual(result.status, "ACTIVE")
        self.assertEqual(result.row_version, 2)
        self.assertEqual(session.scalar.await_count, 2)

    def _activation_session(self, schedule, *, locked_through=None, overlapping=()):
        bracket = SimpleNamespace(
            bracket_number=1, compensation_min=Decimal("0"), compensation_max=None
        )
        return SimpleNamespace(
            scalar=AsyncMock(side_effect=[schedule, locked_through]),
            scalars=AsyncMock(side_effect=[[bracket], list(overlapping)]),
            flush=AsyncMock(),
        )

    async def test_activation_closes_active_predecessor(self) -> None:
        schedule = draft_schedule(program_code="SSS")
        predecessor = draft_schedule(program_code="SSS")
        predecessor.status = "ACTIVE"
        predecessor.effective_from = date(2025, 1, 1)
        session = self._activation_session(schedule, overlapping=[predecessor])
        repository = SqlAlchemyStatutoryScheduleRepository(FakeUnitOfWork(session))

        result = await repository.set_contribution_schedule_status(
            schedule.id, "ACTIVE", uuid4()
        )

        self.assertEqual(result.status, "ACTIVE")
        self.assertEqual(predecessor.status, "ACTIVE")
        self.assertEqual(predecessor.effective_to, date(2025, 12, 31))

    async def test_activation_rejects_active_schedule_starting_on_or_after(self) -> None:
        schedule = draft_schedule(program_code="SSS")
        later = draft_schedule(program_code="SSS")
        later.status = "ACTIVE"
        session = self._activation_session(schedule, overlapping=[later])
        repository = SqlAlchemyStatutoryScheduleRepository(FakeUnitOfWork(session))

        with self.assertRaisesRegex(ValueError, "starting on or after 2026-01-01"):
            await repository.set_contribution_schedule_status(schedule.id, "ACTIVE", uuid4())

        self.assertEqual(schedule.status, "DRAFT")
        self.assertIsNone(later.effective_to)

    async def test_activation_rejects_start_within_locked_payroll(self) -> None:
        schedule = draft_schedule()
        schedule.tax_exempt_benefit_limit = Decimal("0")
        bracket = SimpleNamespace(
            bracket_number=1, annual_income_min=Decimal("0"), annual_income_max=None
        )
        session = SimpleNamespace(
            scalar=AsyncMock(side_effect=[schedule, date(2026, 1, 15)]),
            scalars=AsyncMock(side_effect=[[bracket], []]),
            flush=AsyncMock(),
        )
        repository = SqlAlchemyStatutoryScheduleRepository(FakeUnitOfWork(session))

        with self.assertRaisesRegex(ValueError, "locked through 2026-01-15"):
            await repository.set_withholding_tax_schedule_status(
                schedule.id, "ACTIVE", uuid4()
            )

        self.assertEqual(schedule.status, "DRAFT")

    async def test_copy_contribution_schedule_duplicates_every_bracket(self) -> None:
        source = draft_schedule(program_code="PAGIBIG")
        source.status = "RETIRED"
        bracket = SimpleNamespace(
            bracket_number=1,
            compensation_min=Decimal("0"),
            compensation_max=None,
            contribution_base=Decimal("10000"),
            employee_rate=Decimal("0.02"),
            employer_rate=Decimal("0.02"),
            employee_fixed_amount=Decimal("1"),
            employer_fixed_amount=Decimal("2"),
            employer_additional_fixed_amount=Decimal("3"),
            employee_contribution_cap=Decimal("200"),
            employer_contribution_cap=Decimal("200"),
        )
        added = []

        async def flush():
            for model in added:
                if getattr(model, "id", None) is None:
                    model.id = uuid4()
                    model.created_at = model.updated_at = datetime.now(timezone.utc)
                    model.row_version = 1

        session = SimpleNamespace(
            get=AsyncMock(return_value=source),
            scalars=AsyncMock(return_value=[bracket]),
            add=added.append,
            flush=AsyncMock(side_effect=flush),
        )
        repository = SqlAlchemyStatutoryScheduleRepository(FakeUnitOfWork(session))

        result = await repository.copy_contribution_schedule(
            source_id=source.id, effective_from=date(2027, 1, 1), actor_id=uuid4()
        )

        self.assertEqual(result.status, "DRAFT")
        self.assertEqual(result.schedule_name, "Test schedule (copy)")
        self.assertEqual(result.program_code, "PAGIBIG")
        self.assertEqual(result.effective_from, date(2027, 1, 1))
        self.assertIsNone(result.effective_to)
        self.assertEqual(result.copied_from_schedule_id, source.id)
        copied = added[1]
        self.assertEqual(copied.schedule_id, result.id)
        for name, value in vars(bracket).items():
            self.assertEqual(getattr(copied, name), value, name)

    async def test_activate_open_ended_withholding_tax_schedule(self) -> None:
        schedule = draft_schedule()
        schedule.tax_exempt_benefit_limit = Decimal("0")
        bracket = SimpleNamespace(
            bracket_number=1,
            annual_income_min=Decimal("0"),
            annual_income_max=None,
        )
        session = SimpleNamespace(
            scalar=AsyncMock(side_effect=[schedule, None]),
            scalars=AsyncMock(side_effect=[[bracket], []]),
            flush=AsyncMock(),
        )
        repository = SqlAlchemyStatutoryScheduleRepository(FakeUnitOfWork(session))

        result = await repository.set_withholding_tax_schedule_status(
            schedule.id, "ACTIVE", uuid4()
        )

        self.assertEqual(result.status, "ACTIVE")
        self.assertEqual(result.row_version, 2)
        self.assertEqual(session.scalar.await_count, 2)
