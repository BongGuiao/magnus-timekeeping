import unittest
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.attendance.application.use_case import (
    calculate_break_policy,
    calculate_net_nonpayable_break_minutes,
)
from app.attendance.domain.worked_minutes import (
    ShiftCoverage,
    allocate_official_business_minutes,
    displayed_worked_minutes,
    official_business_meal_break_minutes,
    net_worked_minutes,
    requires_scheduled_work,
    scheduled_work_minutes,
)
from app.attendance.domain.entities.attendance import AttendanceEntity


class WorkedMinutesTests(unittest.TestCase):
    def test_official_business_falls_back_to_schedule_difference_only_without_a_meal_rule(self) -> None:
        start = datetime(2026, 12, 23, 9, tzinfo=timezone(timedelta(hours=8)))
        end = start + timedelta(hours=9)
        self.assertEqual(official_business_meal_break_minutes(start, end, 480, None), 60)
        self.assertEqual(official_business_meal_break_minutes(start, end, 480, 30), 30)
        self.assertEqual(official_business_meal_break_minutes(start, end, 480, 0), 0)
        self.assertEqual(official_business_meal_break_minutes(start, end, None, None), 0)

    def test_official_business_allocation_deducts_meal_without_consuming_request_budget(self) -> None:
        shift_start = datetime(2026, 12, 23, 9, tzinfo=timezone(timedelta(hours=8)))
        shift_end = datetime(2026, 12, 23, 18, tzinfo=timezone(timedelta(hours=8)))
        shift = ShiftCoverage(
            work_date=shift_start.date(),
            scheduled_start=shift_start,
            scheduled_end=shift_end,
            capacity_minutes=480,
            meal_break_minutes=60,
        )

        allocation = allocate_official_business_minutes(
            shift_start,
            shift_end,
            540,
            [shift],
        )

        self.assertEqual(allocation, {shift_start.date(): 480})

        net_approved_allocation = allocate_official_business_minutes(
            shift_start, shift_end, 480, [shift],
        )
        self.assertEqual(net_approved_allocation, {shift_start.date(): 480})

    def test_official_business_allocation_caps_at_net_approved_minutes(self) -> None:
        shift_start = datetime(2026, 12, 23, 9, tzinfo=timezone(timedelta(hours=8)))
        shift_end = datetime(2026, 12, 23, 18, tzinfo=timezone(timedelta(hours=8)))
        shift = ShiftCoverage(
            work_date=shift_start.date(),
            scheduled_start=shift_start,
            scheduled_end=shift_end,
            capacity_minutes=480,
            meal_break_minutes=60,
        )

        allocation = allocate_official_business_minutes(
            shift_start,
            shift_start + timedelta(hours=4),
            60,
            [shift],
        )

        self.assertEqual(allocation, {shift_start.date(): 60})

    def test_scheduled_work_minutes_excludes_lateness_and_undertime(self) -> None:
        self.assertEqual(scheduled_work_minutes(480, 0, 0), 480)
        self.assertEqual(scheduled_work_minutes(480, 15, 0), 465)
        self.assertEqual(scheduled_work_minutes(480, 15, 20), 445)
        self.assertEqual(scheduled_work_minutes(480, 300, 240), 0)
        self.assertEqual(scheduled_work_minutes(480, 0, 0, "REST", "REG"), 0)
        self.assertEqual(scheduled_work_minutes(480, 0, 0, "REG", "SNW"), 0)
        self.assertEqual(scheduled_work_minutes(480, 0, 0, "REG", "SWH"), 480)
        self.assertFalse(requires_scheduled_work("REST", "REG"))
        self.assertFalse(requires_scheduled_work("REG", "RH"))
        self.assertTrue(requires_scheduled_work("REG", "SWH"))
        self.assertIsNone(scheduled_work_minutes(None, 0, 0))

    def test_dashboard_matches_existing_attendance_break_formula(self) -> None:
        start = datetime(2026, 10, 12, 0, tzinfo=timezone.utc)
        end = start + timedelta(hours=9)
        for segment_type, allowance, duration, auto_deduct, expected_minutes in [
            ("PAID_BREAK", 15, 15, False, 540),
            ("PAID_BREAK", 15, 21, False, 534),
            ("UNPAID_BREAK", 60, 75, False, 465),
            ("UNPAID_BREAK", 60, None, True, 480),
            ("UNPAID_BREAK", 60, 70, True, 470),
            ("UNPAID_BREAK", 60, 30, False, 480),
        ]:
            with self.subTest(segment_type=segment_type, duration=duration, auto_deduct=auto_deduct):
                record = AttendanceEntity(user_id=uuid4(), work_date=start.date())
                rule = {
                    "break_slot": "MEAL_BREAK",
                    "segment_type": segment_type,
                    "break_minutes": allowance,
                    "auto_deduct": auto_deduct,
                }
                if duration is not None:
                    record.meal_break_out_at = start + timedelta(hours=4)
                    record.meal_break_in_at = record.meal_break_out_at + timedelta(minutes=duration)
                _, _, intervals = calculate_break_policy(record, [rule])
                saved_deduction = calculate_net_nonpayable_break_minutes(
                    record,
                    [rule],
                    intervals,
                    start,
                    end,
                )
                self.assertEqual(
                    net_worked_minutes(start, end, {
                        "break_calculation": {"net_nonpayable_minutes": saved_deduction},
                    }),
                    expected_minutes,
                )

    def test_net_minutes_deduct_only_nonpayable_breaks(self) -> None:
        start = datetime(2026, 10, 12, 0, tzinfo=timezone.utc)
        end = start + timedelta(hours=9, seconds=59)
        self.assertEqual(net_worked_minutes(start, end, None), 540)
        self.assertEqual(
            net_worked_minutes(start, end, {
                "break_calculation": {"net_nonpayable_minutes": 60},
            }),
            480,
        )
        self.assertEqual(
            net_worked_minutes(start, end, {
                "break_calculation": {"net_nonpayable_minutes": 600},
            }),
            0,
        )

    def test_displayed_minutes_remove_the_unpaid_break_once_on_regular_workdays(self) -> None:
        start = datetime(2026, 12, 21, 8, tzinfo=timezone(timedelta(hours=8)))
        meal_rule = {
            "break_slot": "MEAL_BREAK", "segment_type": "UNPAID_BREAK",
            "break_minutes": 60, "auto_deduct": True,
        }

        def shown(worked=540, span=540, required=480, metadata=None, work_type="REG", day_type="REG"):
            return displayed_worked_minutes(
                start, start + timedelta(minutes=worked), metadata,
                expected_clock_in_at=start, expected_clock_out_at=start + timedelta(minutes=span),
                required_minutes=required, work_type=work_type, day_type=day_type,
            )

        def deducted(**values):
            return {"break_calculation": values}

        for label, actual, expected in [
            ("full shift", shown(), 480),
            ("nine required hours", shown(worked=600, span=600, required=540), 540),
            ("short day matches payroll", shown(worked=240), 180),
            ("shorter than the break", shown(worked=20), 0),
            ("no linked schedule", shown(required=None), 480),
            ("schedule without a break", shown(worked=480, span=480), 480),
            ("special working day", shown(day_type="SWH"), 480),
            ("holiday", shown(day_type="RH"), 540),
            ("rest day", shown(work_type="REST"), 540),
            ("invalid 33-hour schedule", shown(span=1980), 540),
            ("already deducted", shown(metadata=deducted(net_nonpayable_minutes=60, unpaid_break_minutes=60)), 480),
            ("30-minute punched meal", shown(metadata=deducted(net_nonpayable_minutes=30, unpaid_break_minutes=30)), 480),
            ("paid-break excess is separate", shown(metadata=deducted(net_nonpayable_minutes=10, unpaid_break_minutes=0)), 470),
            ("configured meal rule", shown(metadata={
                "schedule_context": {"break_rules": [{**meal_rule, "break_minutes": 30}]},
                **deducted(net_nonpayable_minutes=30, unpaid_break_minutes=30),
            }), 510),
        ]:
            with self.subTest(label):
                self.assertEqual(actual, expected)

    def test_incomplete_or_reversed_punches_have_no_worked_minutes(self) -> None:
        start = datetime(2026, 10, 12, tzinfo=timezone.utc)
        self.assertIsNone(net_worked_minutes(None, start, None))
        self.assertIsNone(net_worked_minutes(start, None, None))
        self.assertIsNone(net_worked_minutes(start, start - timedelta(minutes=1), None))
        self.assertEqual(net_worked_minutes(start, start, None), 0)

    def test_overnight_and_offset_punches_use_full_elapsed_time(self) -> None:
        start = datetime.fromisoformat("2026-10-12T22:00:00+08:00")
        end = datetime.fromisoformat("2026-10-12T22:00:00+00:00")
        self.assertEqual(
            net_worked_minutes(start, end, {
                "break_calculation": {"net_nonpayable_minutes": 30},
            }),
            450,
        )
