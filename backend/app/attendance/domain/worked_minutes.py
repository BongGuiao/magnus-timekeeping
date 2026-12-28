from dataclasses import dataclass
from datetime import date, datetime
from typing import Any


NONWORKING_DAY_TYPES = frozenset({"RH", "DBL", "SNW", "LOC"})
DEFAULT_REQUIRED_MINUTES = 480
MAX_SHIFT_MINUTES = 24 * 60


@dataclass(frozen=True)
class ShiftCoverage:
    """A scheduled shift and how much of its required time is still uncovered."""

    work_date: date
    scheduled_start: datetime
    scheduled_end: datetime
    capacity_minutes: int
    worked_start: datetime | None = None
    worked_end: datetime | None = None
    meal_break_minutes: int = 0


def auto_deducted_meal_break_minutes(break_rules: list[dict[str, Any]]) -> int:
    """Return configured minutes for auto-deduct unpaid meal-break rules."""
    return sum(
        max(int(rule["break_minutes"]), 0)
        for rule in break_rules
        if rule.get("break_slot") == "MEAL_BREAK"
        and rule.get("segment_type") == "UNPAID_BREAK"
        and rule.get("auto_deduct") is True
    )


def official_business_meal_break_minutes(
    scheduled_start: datetime | None,
    scheduled_end: datetime | None,
    required_minutes: int | None,
    configured_minutes: int | None,
) -> int:
    if configured_minutes is not None:
        return max(configured_minutes, 0)
    if required_minutes is None or scheduled_start is None or scheduled_end is None:
        return 0
    scheduled_minutes = int((scheduled_end - scheduled_start).total_seconds() // 60)
    return max(0, scheduled_minutes - max(required_minutes, 0))


def payroll_undertime_minutes(undertime_minutes: int, punch_metadata: dict[str, Any] | None) -> int:
    """Undertime as payroll deducts it, including break excess when it was kept out of undertime."""
    break_calculation = (punch_metadata or {}).get("break_calculation") or {}
    if (
        isinstance(break_calculation, dict)
        and break_calculation.get("undertime_excludes_break_excess", False)
    ):
        excess = break_calculation.get(
            "excess_minutes_break",
            break_calculation.get("excess_undertime_minutes", 0),
        )
        return undertime_minutes + int(excess or 0)
    return undertime_minutes


def requires_scheduled_work(work_type: str, day_type: str) -> bool:
    return (
        work_type.upper() != "REST"
        and day_type.upper() not in NONWORKING_DAY_TYPES
    )


def scheduled_work_minutes(
    required_minutes: int | None,
    late_minutes: int,
    undertime_minutes: int,
    work_type: str = "REG",
    day_type: str = "REG",
) -> int | None:
    if required_minutes is None:
        return None
    if not requires_scheduled_work(work_type, day_type):
        return 0
    return max(
        0,
        required_minutes - max(late_minutes, 0) - max(undertime_minutes, 0),
    )


def net_worked_minutes(
    clock_in_at: datetime | None,
    clock_out_at: datetime | None,
    punch_metadata: dict[str, Any] | None,
) -> int | None:
    if clock_in_at is None or clock_out_at is None or clock_out_at < clock_in_at:
        return None
    elapsed_minutes = int((clock_out_at - clock_in_at).total_seconds() // 60)
    nonpayable_minutes = (punch_metadata or {}).get("break_calculation", {}).get(
        "net_nonpayable_minutes", 0
    )
    return max(0, elapsed_minutes - nonpayable_minutes)


def display_unpaid_break_minutes(
    expected_clock_in_at: datetime | None,
    expected_clock_out_at: datetime | None,
    required_minutes: int | None,
    break_rules: list[dict[str, Any]],
    work_type: str = "REG",
    day_type: str = "REG",
) -> int:
    """Unpaid break to remove from displayed hours; never used for pay or saved hours.

    A configured meal rule wins. Otherwise the break is the scheduled span beyond the
    required minutes, on days that require scheduled work only: payroll counts the full
    punched time on holidays and rest days.
    """
    meal_rules = [rule for rule in break_rules if rule.get("break_slot") == "MEAL_BREAK"]
    if meal_rules:
        return sum(
            max(int(rule["break_minutes"]), 0)
            for rule in meal_rules
            if rule.get("segment_type") == "UNPAID_BREAK"
        )
    if (
        expected_clock_in_at is None
        or expected_clock_out_at is None
        or not requires_scheduled_work(work_type, day_type)
    ):
        return 0
    span = int((expected_clock_out_at - expected_clock_in_at).total_seconds() // 60)
    if span > MAX_SHIFT_MINUTES:
        return 0
    required = DEFAULT_REQUIRED_MINUTES if required_minutes is None else required_minutes
    return max(0, span - required)


def displayed_worked_minutes(
    clock_in_at: datetime | None,
    clock_out_at: datetime | None,
    punch_metadata: dict[str, Any] | None,
    *,
    expected_clock_in_at: datetime | None,
    expected_clock_out_at: datetime | None,
    required_minutes: int | None,
    work_type: str = "REG",
    day_type: str = "REG",
) -> int | None:
    """Net worked minutes for display, less any unpaid break not already deducted."""
    minutes = net_worked_minutes(clock_in_at, clock_out_at, punch_metadata)
    if minutes is None:
        return None
    metadata = punch_metadata or {}
    break_rules = (metadata.get("schedule_context") or {}).get("break_rules") or []
    if any(rule.get("break_slot") == "MEAL_BREAK" for rule in break_rules):
        return minutes
    unpaid_break = display_unpaid_break_minutes(
        expected_clock_in_at, expected_clock_out_at, required_minutes, [], work_type, day_type,
    )
    break_calculation = metadata.get("break_calculation") or {}
    already_deducted = int(
        break_calculation.get(
            "unpaid_break_minutes", break_calculation.get("net_nonpayable_minutes", 0),
        ) or 0
    )
    return max(0, minutes - max(0, unpaid_break - already_deducted))


def shift_coverage(
    *,
    work_date: date,
    expected_clock_in_at: datetime | None,
    expected_clock_out_at: datetime | None,
    required_minutes: int | None,
    credited_work_minutes: int,
    work_type: str = "REG",
    day_type: str = "REG",
    clock_in_at: datetime | None = None,
    clock_out_at: datetime | None = None,
    meal_break_minutes: int = 0,
) -> ShiftCoverage | None:
    if (
        expected_clock_in_at is None
        or expected_clock_out_at is None
        or expected_clock_out_at <= expected_clock_in_at
        or not requires_scheduled_work(work_type, day_type)
    ):
        return None
    return ShiftCoverage(
        work_date=work_date,
        scheduled_start=expected_clock_in_at,
        scheduled_end=expected_clock_out_at,
        capacity_minutes=max(0, (required_minutes or 0) - max(credited_work_minutes, 0)),
        worked_start=clock_in_at,
        worked_end=clock_out_at,
        meal_break_minutes=max(meal_break_minutes, 0),
    )


def _overlap_seconds(
    first_start: datetime,
    first_end: datetime,
    second_start: datetime,
    second_end: datetime,
) -> float:
    return max(0.0, (min(first_end, second_end) - max(first_start, second_start)).total_seconds())


def official_business_window_seconds(
    start_at: datetime, end_at: datetime, meal_break_minutes: int,
) -> float:
    return max(0.0, (end_at - start_at).total_seconds() - max(meal_break_minutes, 0) * 60)


def allocate_official_business_minutes(
    start_at: datetime,
    end_at: datetime,
    approved_minutes: int,
    shifts: list[ShiftCoverage],
    used_minutes: dict[date, int] | None = None,
) -> dict[date, int]:
    """Credit official business only inside scheduled shifts and outside punched time.

    Credit per shift is capped at the shift's remaining required minutes, so
    worked time plus official business never exceeds the schedule. Pass the same
    ``used_minutes`` mapping across requests to share each shift's capacity.
    Scheduled meal deductions apply regardless of the OB period's duration.
    """
    used = used_minutes if used_minutes is not None else {}
    shift_windows: list[tuple[ShiftCoverage, datetime, datetime, int]] = []
    for shift in sorted(shifts, key=lambda item: item.scheduled_start):
        window_start = max(start_at, shift.scheduled_start)
        window_end = min(end_at, shift.scheduled_end)
        if window_end <= window_start:
            continue
        lunch_minutes = shift.meal_break_minutes
        shift_windows.append((shift, window_start, window_end, lunch_minutes))

    remaining = max(approved_minutes, 0)
    allocation: dict[date, int] = {}
    for shift, window_start, window_end, lunch_minutes in shift_windows:
        if remaining <= 0:
            break
        seconds = official_business_window_seconds(window_start, window_end, lunch_minutes)
        if shift.worked_start is not None:
            seconds -= _overlap_seconds(
                window_start,
                window_end,
                shift.worked_start,
                shift.worked_end or shift.scheduled_end,
            )
        capacity = shift.capacity_minutes - used.get(shift.work_date, 0)
        credited = min(max(int(seconds // 60), 0), capacity, remaining)
        if credited <= 0:
            continue
        allocation[shift.work_date] = allocation.get(shift.work_date, 0) + credited
        used[shift.work_date] = used.get(shift.work_date, 0) + credited
        remaining -= credited
    return allocation
