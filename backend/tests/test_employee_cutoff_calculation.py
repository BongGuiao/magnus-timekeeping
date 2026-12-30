import unittest
from dataclasses import asdict, replace
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import create_engine, select, text

from app.filemaintenance.leaves.infrastructure.leave_records_db_model import LeaveApplicationModel
from app.filemaintenance.payroll_cutoffs.application.use_case import (
    CalculateEmployeeCutoffResultsUseCase,
    _effective_approved_hours,
    _leave_overlaps_period,
    _with_fallback_schedule_templates,
)
from app.filemaintenance.payroll_cutoffs.domain.entities.employee_cutoff_result import (
    AttendanceFact,
    ExceptionFact,
    LeaveDayFact,
    LeaveFact,
    OfficialBusinessFact,
    OvertimeFact,
    ScheduledDayFact,
    calculate_employee_cutoff_totals,
)


class EmployeeCutoffCalculationTests(unittest.TestCase):
    def test_approved_ob_excess_is_counted_as_overtime_separately_from_schedule_credit(self) -> None:
        employee_id = uuid4()
        timezone = ZoneInfo("Asia/Manila")
        start = datetime(2026, 12, 14, 9, tzinfo=timezone)
        end = datetime(2026, 12, 14, 20, tzinfo=timezone)
        totals = calculate_employee_cutoff_totals(
            employee_ids=[employee_id],
            attendance=[],
            leaves=[],
            overtime=[
                OvertimeFact(
                    employee_id,
                    date(2026, 12, 14),
                    60,
                    "REGULAR_OVERTIME",
                    "REG",
                    "REG",
                )
            ],
            official_business=[
                OfficialBusinessFact(employee_id, start, end, approved_minutes=540)
            ],
            exceptions=[],
            period_start=date(2026, 12, 1),
            period_end=date(2026, 12, 15),
            scheduled_days=[
                ScheduledDayFact(
                    employee_id=employee_id,
                    work_date=date(2026, 12, 14),
                    expected_clock_in_at=start,
                    expected_clock_out_at=datetime(2026, 12, 14, 18, tzinfo=timezone),
                    scheduled_minutes=480,
                    schedule_credited=True,
                    meal_break_minutes=60,
                )
            ],
        )[0]

        self.assertEqual(totals.official_business_minutes, 480)
        self.assertEqual(totals.ordinary_ot_minutes, 60)

    def test_payroll_lookup_includes_overnight_leave_by_work_date(self) -> None:
        employee_leave_id = uuid4()
        unrelated_id = uuid4()
        engine = create_engine("sqlite://")
        with engine.begin() as connection:
            connection.execute(text("ATTACH DATABASE ':memory:' AS leave_mgmt"))
            connection.execute(text(
                "CREATE TABLE leave_mgmt.leave_applications (id CHAR(32), start_at DATETIME, end_at DATETIME)"
            ))
            connection.execute(text(
                "CREATE TABLE leave_mgmt.leave_application_dates (id CHAR(32), leave_application_id CHAR(32), leave_date DATE)"
            ))
            connection.execute(text(
                "INSERT INTO leave_mgmt.leave_applications VALUES (:id, '2026-12-16 00:00:00.000000', '2026-12-16 05:00:00.000000')"
            ), [{"id": employee_leave_id.hex}, {"id": unrelated_id.hex}])
            connection.execute(text(
                "INSERT INTO leave_mgmt.leave_application_dates VALUES (:id, :application_id, '2026-12-15')"
            ), {"id": uuid4().hex, "application_id": employee_leave_id.hex})
            selected = connection.scalars(
                select(LeaveApplicationModel.id).where(_leave_overlaps_period(date(2026, 12, 1), date(2026, 12, 15)))
            ).all()
        engine.dispose()
        self.assertEqual(selected, [employee_leave_id])

    def test_leave_days_are_allocated_to_cutoffs_without_the_intervening_holiday(self) -> None:
        employee_id = uuid4()
        timezone = ZoneInfo("Asia/Manila")
        leave = LeaveFact(
            employee_id=employee_id,
            start_at=datetime(2026, 12, 14, 9, tzinfo=timezone),
            end_at=datetime(2026, 12, 16, 18, tzinfo=timezone),
            paid_minutes=600,
            unpaid_minutes=360,
            days=(LeaveDayFact(date(2026, 12, 14), 480, 0), LeaveDayFact(date(2026, 12, 16), 120, 360)),
        )
        def calculate(start, end):
            return calculate_employee_cutoff_totals(
                employee_ids=[employee_id], attendance=[], leaves=[leave], overtime=[],
                official_business=[], exceptions=[], period_start=start, period_end=end,
            )[0]
        first = calculate(date(2026, 12, 1), date(2026, 12, 15))
        second = calculate(date(2026, 12, 16), date(2026, 12, 31))
        self.assertEqual((first.paid_leave_minutes, first.unpaid_leave_minutes), (480, 0))
        self.assertEqual((second.paid_leave_minutes, second.unpaid_leave_minutes), (120, 360))

    def test_carries_forward_late_approved_paid_leave_from_previous_cutoff(self) -> None:
        employee_id = uuid4()
        timezone = ZoneInfo("Asia/Manila")
        totals = calculate_employee_cutoff_totals(
            employee_ids=[employee_id],
            attendance=[],
            leaves=[
                LeaveFact(
                    employee_id=employee_id,
                    start_at=datetime(2026, 10, 12, tzinfo=timezone),
                    end_at=datetime(2026, 10, 13, tzinfo=timezone),
                    paid_minutes=0,
                    unpaid_minutes=0,
                    days=(LeaveDayFact(date(2026, 10, 12), 480, 120),),
                    carry_forward=True,
                )
            ],
            overtime=[],
            official_business=[],
            exceptions=[],
            period_start=date(2026, 11, 1),
            period_end=date(2026, 11, 15),
        )

        self.assertEqual(totals[0].paid_leave_minutes, 480)
        self.assertEqual(totals[0].unpaid_leave_minutes, 120)
        self.assertEqual(totals[0].paid_days, 1)

    def test_does_not_include_previous_cutoff_leave_without_carry_forward(self) -> None:
        employee_id = uuid4()
        timezone = ZoneInfo("Asia/Manila")
        totals = calculate_employee_cutoff_totals(
            employee_ids=[employee_id],
            attendance=[],
            leaves=[
                LeaveFact(
                    employee_id=employee_id,
                    start_at=datetime(2026, 10, 12, tzinfo=timezone),
                    end_at=datetime(2026, 10, 13, tzinfo=timezone),
                    paid_minutes=0,
                    unpaid_minutes=0,
                    days=(LeaveDayFact(date(2026, 10, 12), 480, 0),),
                )
            ],
            overtime=[],
            official_business=[],
            exceptions=[],
            period_start=date(2026, 11, 1),
            period_end=date(2026, 11, 15),
        )

        self.assertEqual(totals[0].paid_leave_minutes, 0)

    def test_aggregates_valid_attendance_and_approved_request_facts(self) -> None:
        employee_id = uuid4()
        timezone = ZoneInfo("Asia/Manila")
        totals = calculate_employee_cutoff_totals(
            employee_ids=[employee_id],
            attendance=[
                AttendanceFact(
                    employee_id=employee_id,
                    work_date=date(2026, 10, 1),
                    is_absent=False,
                    approved_hours_worked=8.0,
                    approved_night_diff=0,
                    scheduled_minutes=480,
                    work_type="REG",
                    day_type="REG",
                    late_minutes=12,
                    undertime_minutes=0,
                ),
                AttendanceFact(
                    employee_id=employee_id,
                    work_date=date(2026, 10, 2),
                    is_absent=True,
                    approved_hours_worked=None,
                    approved_night_diff=None,
                    scheduled_minutes=480,
                    work_type="REG",
                    day_type="REG",
                    late_minutes=0,
                    undertime_minutes=0,
                    expected_clock_in_at=datetime(2026, 10, 2, 8, tzinfo=timezone),
                    expected_clock_out_at=datetime(2026, 10, 2, 17, tzinfo=timezone),
                ),
            ],
            leaves=[
                LeaveFact(
                    employee_id=employee_id,
                    start_at=datetime(2026, 10, 1, tzinfo=timezone),
                    end_at=datetime(2026, 10, 4, tzinfo=timezone),
                    paid_minutes=0,
                    unpaid_minutes=0,
                    days=(
                        LeaveDayFact(date(2026, 10, 1), 240, 0),
                        LeaveDayFact(date(2026, 10, 3), 90, 0),
                    ),
                )
            ],
            overtime=[
                OvertimeFact(
                    employee_id,
                    date(2026, 10, 1),
                    90,
                    "REGULAR_OVERTIME",
                    "REG",
                    "REG",
                )
            ],
            official_business=[
                OfficialBusinessFact(
                    employee_id,
                    datetime(2026, 10, 2, 9, tzinfo=timezone),
                    datetime(2026, 10, 2, 13, tzinfo=timezone),
                    120,
                )
            ],
            exceptions=[ExceptionFact(employee_id)],
            period_start=date(2026, 10, 1),
            period_end=date(2026, 10, 15),
        )

        self.assertEqual(len(totals), 1)
        self.assertEqual(totals[0].scheduled_days, 3)
        self.assertEqual(totals[0].required_work_minutes, 1050)
        self.assertEqual(totals[0].paid_days, 2)
        self.assertEqual(totals[0].regular_minutes, 468)
        self.assertEqual(totals[0].absence_minutes, 480)
        self.assertEqual(totals[0].late_minutes, 12)
        self.assertEqual(totals[0].paid_leave_minutes, 330)
        self.assertEqual(totals[0].ordinary_ot_minutes, 90)
        self.assertEqual(totals[0].official_business_minutes, 120)

    def test_caps_regular_work_to_schedule_less_lateness_and_undertime(self) -> None:
        employee_id = uuid4()
        totals = calculate_employee_cutoff_totals(
            employee_ids=[employee_id],
            attendance=[
                AttendanceFact(
                    employee_id=employee_id,
                    work_date=date(2026, 10, 1),
                    is_absent=False,
                    approved_hours_worked=9,
                    approved_night_diff=8,
                    scheduled_minutes=480,
                    work_type="REG",
                    day_type="REG",
                    late_minutes=15,
                    undertime_minutes=15,
                )
            ],
            leaves=[],
            overtime=[
                OvertimeFact(
                    employee_id,
                    date(2026, 10, 1),
                    60,
                    "REGULAR_OVERTIME",
                    "REG",
                    "REG",
                )
            ],
            official_business=[],
            exceptions=[],
            period_start=date(2026, 10, 1),
            period_end=date(2026, 10, 15),
        )

        self.assertEqual(totals[0].required_work_minutes, 480)
        self.assertEqual(totals[0].regular_minutes, 450)
        self.assertEqual(totals[0].night_regular_minutes, 450)
        self.assertEqual(totals[0].ordinary_ot_minutes, 60)

    def test_approved_incentive_excuses_late_and_undertime_up_to_approved_minutes(self) -> None:
        employee_id = uuid4()

        def totals_for(waived: int):
            return calculate_employee_cutoff_totals(
                employee_ids=[employee_id],
                attendance=[
                    AttendanceFact(
                        employee_id=employee_id,
                        work_date=date(2026, 10, 1),
                        is_absent=False,
                        approved_hours_worked=6.5,
                        approved_night_diff=0,
                        scheduled_minutes=480,
                        work_type="REG",
                        day_type="REG",
                        late_minutes=30,
                        undertime_minutes=60,
                        incentive_waived_minutes=waived,
                    )
                ],
                leaves=[],
                overtime=[],
                official_business=[],
                exceptions=[],
                period_start=date(2026, 10, 1),
                period_end=date(2026, 10, 15),
            )[0]

        full = totals_for(90)
        self.assertEqual((full.regular_minutes, full.late_minutes, full.undertime_minutes), (480, 0, 0))
        self.assertEqual(full.incentive_waived_minutes, 90)

        # Excused minutes are capped at the approved amount; undertime is excused before late.
        partial = totals_for(70)
        self.assertEqual((partial.late_minutes, partial.undertime_minutes), (20, 0))
        self.assertEqual(partial.regular_minutes, 460)
        self.assertEqual(partial.incentive_waived_minutes, 70)

        none = totals_for(0)
        self.assertEqual((none.regular_minutes, none.incentive_waived_minutes), (390, 0))

    def test_schedule_credited_day_splits_work_leave_and_official_business(self) -> None:
        employee_id = uuid4()
        timezone = ZoneInfo("Asia/Manila")
        work_date = date(2026, 10, 8)
        totals = calculate_employee_cutoff_totals(
            employee_ids=[employee_id],
            attendance=[],
            leaves=[
                LeaveFact(
                    employee_id=employee_id,
                    start_at=datetime(2026, 10, 8, 8, tzinfo=timezone),
                    end_at=datetime(2026, 10, 8, 10, tzinfo=timezone),
                    paid_minutes=60,
                    unpaid_minutes=60,
                    days=(LeaveDayFact(work_date, 60, 60),),
                )
            ],
            overtime=[],
            official_business=[
                OfficialBusinessFact(
                    employee_id,
                    datetime(2026, 10, 8, 13, tzinfo=timezone),
                    datetime(2026, 10, 8, 15, tzinfo=timezone),
                    120,
                )
            ],
            exceptions=[],
            period_start=work_date,
            period_end=work_date,
            scheduled_days=[
                ScheduledDayFact(
                    employee_id,
                    work_date,
                    datetime(2026, 10, 8, 8, tzinfo=timezone),
                    datetime(2026, 10, 8, 17, tzinfo=timezone),
                    480,
                    schedule_credited=True,
                )
            ],
        )

        self.assertEqual(totals[0].required_work_minutes, 480)
        self.assertEqual(totals[0].regular_minutes, 240)
        self.assertEqual(totals[0].paid_leave_minutes, 60)
        self.assertEqual(totals[0].unpaid_leave_minutes, 60)
        self.assertEqual(totals[0].official_business_minutes, 120)
        self.assertEqual(totals[0].absence_minutes, 0)
        self.assertEqual(totals[0].late_minutes, 0)
        self.assertEqual(totals[0].undertime_minutes, 0)
        self.assertEqual(totals[0].paid_days, 1)

    def test_schedule_credited_attendance_ignores_punch_tardiness_and_undertime(self) -> None:
        employee_id = uuid4()
        totals = calculate_employee_cutoff_totals(
            employee_ids=[employee_id],
            attendance=[
                AttendanceFact(
                    employee_id=employee_id,
                    work_date=date(2026, 10, 1),
                    is_absent=False,
                    approved_hours_worked=6,
                    approved_night_diff=0,
                    scheduled_minutes=480,
                    work_type="REG",
                    day_type="REG",
                    late_minutes=45,
                    undertime_minutes=75,
                    schedule_credited=True,
                )
            ],
            leaves=[],
            overtime=[],
            official_business=[],
            exceptions=[],
            period_start=date(2026, 10, 1),
            period_end=date(2026, 10, 15),
        )

        self.assertEqual(totals[0].regular_minutes, 480)
        self.assertEqual(totals[0].late_minutes, 0)
        self.assertEqual(totals[0].undertime_minutes, 0)
        self.assertEqual(totals[0].absence_minutes, 0)

    def test_schedule_credited_days_respect_holiday_work_requirements_and_type(self) -> None:
        employee_id = uuid4()
        timezone = ZoneInfo("Asia/Manila")
        totals = calculate_employee_cutoff_totals(
            employee_ids=[employee_id],
            attendance=[],
            leaves=[],
            overtime=[],
            official_business=[],
            exceptions=[],
            period_start=date(2026, 10, 1),
            period_end=date(2026, 10, 2),
            scheduled_days=[
                ScheduledDayFact(
                    employee_id,
                    date(2026, 10, 1),
                    datetime(2026, 10, 1, 8, tzinfo=timezone),
                    datetime(2026, 10, 1, 17, tzinfo=timezone),
                    480,
                    schedule_credited=True,
                    day_type="RH",
                ),
                ScheduledDayFact(
                    employee_id,
                    date(2026, 10, 2),
                    datetime(2026, 10, 2, 8, tzinfo=timezone),
                    datetime(2026, 10, 2, 17, tzinfo=timezone),
                    480,
                    schedule_credited=True,
                    day_type="SWH",
                ),
            ],
        )

        self.assertEqual(totals[0].scheduled_days, 1)
        self.assertEqual(totals[0].required_work_minutes, 480)
        self.assertEqual(totals[0].regular_minutes, 0)
        self.assertEqual(totals[0].special_day_minutes, 480)
        self.assertEqual(totals[0].holiday_minutes, 0)

    def test_maps_rest_holiday_night_overtime_and_exception_totals(self) -> None:
        employee_id = uuid4()
        totals = calculate_employee_cutoff_totals(
            employee_ids=[employee_id],
            attendance=[
                AttendanceFact(
                    employee_id=employee_id,
                    work_date=date(2026, 10, 1),
                    is_absent=False,
                    approved_hours_worked=8,
                    approved_night_diff=2,
                    scheduled_minutes=480,
                    work_type="REST",
                    day_type="REG",
                    late_minutes=0,
                    undertime_minutes=0,
                ),
                AttendanceFact(
                    employee_id=employee_id,
                    work_date=date(2026, 10, 2),
                    is_absent=False,
                    approved_hours_worked=8,
                    approved_night_diff=0,
                    scheduled_minutes=480,
                    work_type="REG",
                    day_type="RH",
                    late_minutes=0,
                    undertime_minutes=0,
                ),
            ],
            leaves=[],
            overtime=[
                OvertimeFact(employee_id, date(2026, 10, 1), 510, "REST_DAY_WORK", "REST", "REG", 120),
                OvertimeFact(employee_id, date(2026, 10, 2), 45, "REGULAR_OVERTIME", "REG", "RH"),
                OvertimeFact(employee_id, date(2026, 10, 2), 60, "NIGHT_DIFFERENTIAL_OVERTIME", "REG", "RH"),
            ],
            official_business=[],
            exceptions=[ExceptionFact(employee_id), ExceptionFact(employee_id)],
            period_start=date(2026, 10, 1),
            period_end=date(2026, 10, 15),
        )

        self.assertEqual(totals[0].rest_day_minutes, 480)
        self.assertEqual(totals[0].rest_day_ot_minutes, 30)
        self.assertEqual(totals[0].holiday_minutes, 480)
        self.assertEqual(totals[0].holiday_ot_minutes, 45)
        self.assertEqual(totals[0].night_regular_minutes, 120)
        self.assertEqual(totals[0].night_ot_minutes, 60)
        self.assertEqual(totals[0].exception_count, 2)
        self.assertEqual(totals[0].required_work_minutes, 0)

    def test_rest_day_approval_splits_without_double_counting_and_classifies_holidays(self) -> None:
        employee_id = uuid4()
        work_date = date(2026, 10, 1)
        record = AttendanceFact(
            employee_id=employee_id, work_date=work_date, is_absent=False,
            approved_hours_worked=12, approved_night_diff=2, scheduled_minutes=480,
            work_type="REST", day_type="REG", late_minutes=10, undertime_minutes=20,
        )
        for day_type, base_field, excess_field in (
            ("REG", "rest_day_minutes", "rest_day_ot_minutes"),
            ("RH", "holiday_rest_minutes", "holiday_rest_ot_minutes"),
            ("DBL", "double_holiday_rest_minutes", "double_holiday_rest_ot_minutes"),
            ("SNW", "special_rest_minutes", "special_rest_ot_minutes"),
        ):
            for approved, base, excess in ((0, 0, 0), (479, 479, 0), (480, 480, 0), (481, 480, 1), (717, 480, 237)):
                with self.subTest(day_type=day_type, approved=approved):
                    requests = [] if not approved else [
                        OvertimeFact(employee_id, work_date, approved, "REST_DAY_WORK", "REST", day_type)
                    ]
                    total = calculate_employee_cutoff_totals(
                        [employee_id], [replace(record, day_type=day_type)], [], requests, [], [],
                        work_date, work_date,
                    )[0]
                    self.assertEqual(getattr(total, base_field), base)
                    self.assertEqual(getattr(total, excess_field), excess)
                    self.assertEqual(total.late_minutes, 0)
                    self.assertEqual(total.undertime_minutes, 0)
                    self.assertEqual(total.night_regular_minutes, 0)
                    self.assertEqual(total.paid_days, 1 if approved else 0)

    def test_excludes_rest_and_nonworking_holidays_from_schedule_requirements(self) -> None:
        employee_id = uuid4()
        dates = [
            (date(2026, 10, 1), "REST", "REG"),
            (date(2026, 10, 2), "REG", "RH"),
            (date(2026, 10, 3), "REG", "DBL"),
            (date(2026, 10, 4), "REG", "SNW"),
            (date(2026, 10, 5), "REG", "LOC"),
            (date(2026, 10, 6), "REG", "REG"),
            (date(2026, 10, 7), "REG", "SWH"),
            (date(2026, 10, 8), "REG", "LOC"),
        ]
        worked_holiday_dates = {
            date(2026, 10, 7),
            date(2026, 10, 8),
        }
        totals = calculate_employee_cutoff_totals(
            employee_ids=[employee_id],
            attendance=[
                AttendanceFact(
                    employee_id=employee_id,
                    work_date=work_date,
                    is_absent=work_date not in worked_holiday_dates,
                    approved_hours_worked=8 if work_date in worked_holiday_dates else None,
                    approved_night_diff=0,
                    scheduled_minutes=480,
                    work_type=work_type,
                    day_type=day_type,
                    late_minutes=0,
                    undertime_minutes=0,
                )
                for work_date, work_type, day_type in dates
            ],
            leaves=[],
            overtime=[],
            official_business=[],
            exceptions=[],
            period_start=date(2026, 10, 1),
            period_end=date(2026, 10, 15),
        )

        self.assertEqual(totals[0].scheduled_days, 2)
        self.assertEqual(totals[0].required_work_minutes, 960)
        self.assertEqual(totals[0].absence_minutes, 480)
        self.assertEqual(totals[0].special_day_minutes, 960)

    def _official_business_totals(self, attendance, requests, scheduled_days=(), period=(1, 15)):
        employee_id = attendance[0].employee_id if attendance else scheduled_days[0].employee_id
        return calculate_employee_cutoff_totals(
            [employee_id],
            attendance,
            [],
            [],
            requests,
            [],
            date(2026, 10, period[0]),
            date(2026, 10, period[1]),
            list(scheduled_days),
        )[0]

    def _attendance(self, employee_id, work_date, start, end, *, punch_in=None, punch_out=None,
                    absent=False, late=0, undertime=0, meal_break_minutes=0):
        timezone = ZoneInfo("Asia/Manila")
        return AttendanceFact(
            employee_id=employee_id,
            work_date=work_date,
            is_absent=absent,
            approved_hours_worked=None if absent else 8.0,
            approved_night_diff=0,
            scheduled_minutes=480,
            work_type="REG",
            day_type="REG",
            late_minutes=late,
            undertime_minutes=undertime,
            expected_clock_in_at=start.replace(tzinfo=timezone),
            expected_clock_out_at=end.replace(tzinfo=timezone),
            clock_in_at=punch_in.replace(tzinfo=timezone) if punch_in else None,
            clock_out_at=punch_out.replace(tzinfo=timezone) if punch_out else None,
            meal_break_minutes=meal_break_minutes,
        )

    def test_official_business_outside_scheduled_shift_is_not_credited(self) -> None:
        # EMP-0001 2026-10-07: 5PM-2AM shift fully punched plus a 1PM-5PM official business.
        employee_id = uuid4()
        timezone = ZoneInfo("Asia/Manila")
        totals = self._official_business_totals(
            [
                self._attendance(
                    employee_id,
                    date(2026, 10, 7),
                    datetime(2026, 10, 7, 17),
                    datetime(2026, 10, 8, 2),
                    punch_in=datetime(2026, 10, 7, 17),
                    punch_out=datetime(2026, 10, 8, 2),
                )
            ],
            [
                OfficialBusinessFact(
                    employee_id,
                    datetime(2026, 10, 7, 13, tzinfo=timezone),
                    datetime(2026, 10, 7, 17, tzinfo=timezone),
                    240,
                )
            ],
        )

        self.assertEqual(totals.official_business_minutes, 0)
        self.assertEqual(totals.regular_minutes, 480)
        self.assertEqual(totals.required_work_minutes, 480)

    def test_official_business_excludes_time_already_punched(self) -> None:
        # Late 2 hours (10AM in); OB 8AM-12PM only covers the unpunched 8AM-10AM.
        employee_id = uuid4()
        timezone = ZoneInfo("Asia/Manila")
        totals = self._official_business_totals(
            [
                self._attendance(
                    employee_id,
                    date(2026, 10, 5),
                    datetime(2026, 10, 5, 8),
                    datetime(2026, 10, 5, 17),
                    punch_in=datetime(2026, 10, 5, 10),
                    punch_out=datetime(2026, 10, 5, 17),
                    late=120,
                )
            ],
            [
                OfficialBusinessFact(
                    employee_id,
                    datetime(2026, 10, 5, 8, tzinfo=timezone),
                    datetime(2026, 10, 5, 12, tzinfo=timezone),
                    240,
                )
            ],
        )

        self.assertEqual(totals.regular_minutes, 360)
        self.assertEqual(totals.official_business_minutes, 120)

    def test_official_business_is_capped_by_remaining_required_minutes(self) -> None:
        # Absent on a 9-hour window with 480 required minutes; two OBs cover the whole window.
        employee_id = uuid4()
        timezone = ZoneInfo("Asia/Manila")
        totals = self._official_business_totals(
            [
                self._attendance(
                    employee_id,
                    date(2026, 10, 6),
                    datetime(2026, 10, 6, 8),
                    datetime(2026, 10, 6, 17),
                    absent=True,
                )
            ],
            [
                OfficialBusinessFact(
                    employee_id,
                    datetime(2026, 10, 6, 12, tzinfo=timezone),
                    datetime(2026, 10, 6, 17, tzinfo=timezone),
                    300,
                ),
                OfficialBusinessFact(
                    employee_id,
                    datetime(2026, 10, 6, 8, tzinfo=timezone),
                    datetime(2026, 10, 6, 12, tzinfo=timezone),
                    240,
                ),
            ],
        )

        self.assertEqual(totals.official_business_minutes, 480)
        self.assertEqual(totals.absence_minutes, 480)

    def test_official_business_follows_configured_meal_break_for_any_duration(self) -> None:
        employee_id = uuid4()
        timezone = ZoneInfo("Asia/Manila")
        cases = (
            (10, 0, 120, 60, 60),
            (13, 0, 300, 60, 240),
            (13, 1, 301, 60, 241),
            (14, 0, 360, 60, 300),
            (14, 0, 360, 30, 330),
            (14, 0, 360, 0, 360),
        )
        for end_hour, end_minute, approved_minutes, meal_break_minutes, expected_minutes in cases:
            with self.subTest(
                end_hour=end_hour,
                end_minute=end_minute,
                meal_break_minutes=meal_break_minutes,
            ):
                totals = self._official_business_totals(
                    [
                        self._attendance(
                            employee_id,
                            date(2026, 10, 6),
                            datetime(2026, 10, 6, 8),
                            datetime(2026, 10, 6, 17),
                            absent=True,
                            meal_break_minutes=meal_break_minutes,
                        )
                    ],
                    [
                        OfficialBusinessFact(
                            employee_id,
                            datetime(2026, 10, 6, 8, tzinfo=timezone),
                            datetime(2026, 10, 6, end_hour, end_minute, tzinfo=timezone),
                            approved_minutes,
                        )
                    ],
                )

                self.assertEqual(totals.official_business_minutes, expected_minutes)

    def test_official_business_on_unrecorded_scheduled_day_requires_the_schedule(self) -> None:
        employee_id = uuid4()
        timezone = ZoneInfo("Asia/Manila")
        totals = self._official_business_totals(
            [],
            [
                OfficialBusinessFact(
                    employee_id,
                    datetime(2026, 10, 8, 8, tzinfo=timezone),
                    datetime(2026, 10, 8, 12, tzinfo=timezone),
                    240,
                )
            ],
            [
                ScheduledDayFact(
                    employee_id,
                    date(2026, 10, 8),
                    datetime(2026, 10, 8, 8, tzinfo=timezone),
                    datetime(2026, 10, 8, 17, tzinfo=timezone),
                    480,
                )
            ],
        )

        self.assertEqual(totals.official_business_minutes, 240)
        self.assertEqual(totals.scheduled_days, 1)
        self.assertEqual(totals.required_work_minutes, 480)

    def test_overnight_official_business_belongs_to_the_shift_work_date(self) -> None:
        employee_id = uuid4()
        timezone = ZoneInfo("Asia/Manila")
        request = OfficialBusinessFact(
            employee_id,
            datetime(2026, 10, 15, 22, tzinfo=timezone),
            datetime(2026, 10, 16, 2, tzinfo=timezone),
            120,
        )
        shift = ScheduledDayFact(
            employee_id,
            date(2026, 10, 15),
            datetime(2026, 10, 15, 22, tzinfo=timezone),
            datetime(2026, 10, 16, 7, tzinfo=timezone),
            480,
        )

        first = self._official_business_totals([], [request], [shift], period=(1, 15))
        second = self._official_business_totals([], [request], [shift], period=(16, 31))

        self.assertEqual(first.official_business_minutes, 120)
        self.assertEqual(second.official_business_minutes, 0)

    def test_employees_without_source_rows_receive_zero_totals(self) -> None:
        employee_id = uuid4()
        totals = calculate_employee_cutoff_totals(
            employee_ids=[employee_id],
            attendance=[],
            leaves=[],
            overtime=[],
            official_business=[],
            exceptions=[],
            period_start=date(2026, 10, 1),
            period_end=date(2026, 10, 15),
        )

        self.assertEqual(totals[0].employee_id, employee_id)
        self.assertEqual(totals[0].regular_minutes, 0)

    def test_non_absent_attendance_without_approved_time_is_marked_incomplete(self) -> None:
        employee_id = uuid4()
        totals = calculate_employee_cutoff_totals(
            employee_ids=[employee_id],
            attendance=[
                AttendanceFact(
                    employee_id=employee_id,
                    work_date=date(2026, 10, 1),
                    is_absent=False,
                    approved_hours_worked=None,
                    approved_night_diff=None,
                    scheduled_minutes=480,
                    work_type="REG",
                    day_type="REG",
                    late_minutes=0,
                    undertime_minutes=0,
                )
            ],
            leaves=[],
            overtime=[],
            official_business=[],
            exceptions=[],
            period_start=date(2026, 10, 1),
            period_end=date(2026, 10, 15),
        )

        self.assertEqual(totals[0].regular_minutes, 0)
        self.assertEqual(totals[0].incomplete_time_source_count, 1)


class CutoffResultEmployeeCodeTests(unittest.IsolatedAsyncioTestCase):
    async def test_saved_results_include_employee_code_not_internal_id(self) -> None:
        employee_id = uuid4()
        cutoff_id = uuid4()
        fields = (
            "scheduled_days", "paid_days", "regular_minutes", "late_minutes",
            "undertime_minutes", "absence_minutes", "paid_leave_minutes", "unpaid_leave_minutes",
            "ordinary_ot_minutes", "rest_day_minutes", "rest_day_ot_minutes",
            "special_day_minutes", "special_day_ot_minutes", "holiday_minutes",
            "holiday_ot_minutes", "night_regular_minutes", "night_ot_minutes",
            "official_business_minutes",
        )
        result_model = {"employee_id": employee_id, "cutoff_id": cutoff_id, **dict.fromkeys(fields, 0)}
        employee = SimpleNamespace(
            employee_no="EMP-0006", preferred_name=None, first_name="Philip",
            middle_name=None, last_name="Warren", suffix=None,
        )
        cutoff = SimpleNamespace(cutoff_code="0105", period_start=date(2026, 12, 21), period_end=date(2027, 1, 5))
        rows = SimpleNamespace(all=lambda: [(result_model, employee, cutoff, None, None, None)])
        session = SimpleNamespace(execute=AsyncMock(return_value=rows))

        results = await CalculateEmployeeCutoffResultsUseCase(None)._load_results_with_employee_names(
            session, cutoff_id
        )

        self.assertEqual(asdict(results[0])["employee_code"], "EMP-0006")
        self.assertEqual(results[0].employee_id, employee_id)


class AttendanceSourceFallbackTests(unittest.IsolatedAsyncioTestCase):
    def _record(self, **values):
        timezone = ZoneInfo("Asia/Manila")
        defaults = dict(
            id=uuid4(), work_date=date(2026, 11, 24), is_absent=False, approved_hours_worked=None,
            clock_in_at=datetime(2026, 11, 24, 8, 52, tzinfo=timezone),
            clock_out_at=datetime(2026, 11, 24, 18, 1, tzinfo=timezone),
            corrected_clock_in_at=None, corrected_clock_out_at=None, schedule_template_id=None,
            punch_metadata={"break_calculation": {"net_nonpayable_minutes": 60}},
        )
        defaults.update(values)
        return SimpleNamespace(**defaults)

    def test_completed_punches_without_approved_hours_use_net_punched_hours(self) -> None:
        self.assertAlmostEqual(_effective_approved_hours(self._record()), 489 / 60)
        self.assertEqual(_effective_approved_hours(self._record(approved_hours_worked=7.5)), 7.5)
        self.assertIsNone(_effective_approved_hours(self._record(clock_out_at=None)))
        self.assertIsNone(_effective_approved_hours(self._record(is_absent=True)))

    async def test_attendance_without_template_uses_saved_schedule_context(self) -> None:
        template_id = uuid4()
        employee_id = uuid4()
        record = self._record(punch_metadata={"schedule_context": {"schedule_template_id": str(template_id)}})
        session = SimpleNamespace(
            get=AsyncMock(return_value=SimpleNamespace(required_minutes=480)),
            scalar=AsyncMock(return_value=None),
        )
        with patch(
            "app.filemaintenance.payroll_cutoffs.application.use_case.resolve_schedule_day",
            AsyncMock(),
        ) as resolve:
            rows = await _with_fallback_schedule_templates(session, [(record, employee_id, None, None)])
        self.assertEqual(rows, [(record, employee_id, 480, None)])
        resolve.assert_not_awaited()

    async def test_attendance_without_saved_template_uses_schedule_assignment(self) -> None:
        template_id = uuid4()
        record = self._record(punch_metadata={})
        session = SimpleNamespace(
            get=AsyncMock(return_value=SimpleNamespace(required_minutes=480)),
            scalar=AsyncMock(return_value=None),
        )
        with patch(
            "app.filemaintenance.payroll_cutoffs.application.use_case.resolve_schedule_day",
            AsyncMock(return_value=SimpleNamespace(schedule_template_id=template_id)),
        ):
            rows = await _with_fallback_schedule_templates(session, [(record, uuid4(), None, None)])
        self.assertEqual(rows[0][2], 480)


class NonworkingDayWorkedMinutesTests(unittest.TestCase):
    def test_only_work_on_nonworking_special_days_is_tracked(self) -> None:
        employee_id = uuid4()

        def fact(work_date, day_type):
            return AttendanceFact(
                employee_id=employee_id, work_date=work_date, is_absent=False, approved_hours_worked=8.0,
                approved_night_diff=0, scheduled_minutes=480, work_type="REG", day_type=day_type,
                late_minutes=30, undertime_minutes=0,
            )

        totals = calculate_employee_cutoff_totals(
            employee_ids=[employee_id],
            attendance=[fact(date(2026, 11, 26), "REG"), fact(date(2026, 11, 27), "LOC")],
            leaves=[], overtime=[], official_business=[], exceptions=[],
            period_start=date(2026, 11, 21), period_end=date(2026, 12, 5),
        )[0]

        self.assertEqual(totals.regular_minutes, 450)
        self.assertEqual(totals.special_day_minutes, 480)
        self.assertEqual(totals.nonworking_day_worked_minutes, 480)
        self.assertEqual(totals.required_work_minutes, 480)


class LeaveDayRequiredMinutesTests(unittest.TestCase):
    def test_leave_day_without_attendance_counts_as_required_work(self) -> None:
        employee_id = uuid4()
        timezone = ZoneInfo("Asia/Manila")
        totals = calculate_employee_cutoff_totals(
            employee_ids=[employee_id],
            attendance=[AttendanceFact(
                employee_id=employee_id, work_date=date(2026, 10, 6), is_absent=False, approved_hours_worked=7.6,
                approved_night_diff=0, scheduled_minutes=480, work_type="REG", day_type="REG",
                late_minutes=25, undertime_minutes=0,
            )],
            leaves=[LeaveFact(
                employee_id=employee_id,
                start_at=datetime(2026, 10, 12, 8, tzinfo=timezone),
                end_at=datetime(2026, 10, 12, 17, tzinfo=timezone),
                paid_minutes=480, unpaid_minutes=0,
                days=(LeaveDayFact(leave_date=date(2026, 10, 12), paid_minutes=480, unpaid_minutes=0),),
            )],
            overtime=[], official_business=[], exceptions=[],
            period_start=date(2026, 10, 1), period_end=date(2026, 10, 15),
        )[0]

        self.assertEqual(totals.required_work_minutes, 960)
        self.assertEqual(totals.scheduled_days, 2)
        self.assertEqual(totals.regular_minutes + totals.paid_leave_minutes, 935)
