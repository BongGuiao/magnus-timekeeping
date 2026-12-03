from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.attendance.application.use_case import resolve_attendance_day_type, resolve_schedule_day
from app.attendance.domain.notice_content import render_notice
from app.attendance.domain.tardiness_screening import previous_calendar_month
from app.attendance.domain.worked_minutes import requires_scheduled_work
from app.attendance.infrastructure.absence_alert_models import AbsenceStreakAlertModel
from app.attendance.infrastructure.db_model import AttendanceModel
from app.attendance.infrastructure.notice_models import (
    NoticeModel,
    NoticeTemplateModel,
    TardinessCaseModel,
)
from app.attendance.infrastructure.tardiness_screening import (
    TardinessReviewCandidate,
    load_tardiness_review,
)
from app.auth.infrastructure.db_model import UserModel
from app.core.config import settings
from app.filemaintenance.employees.infrastructure.db_model import (
    EmployeeModel,
    EmployeePersonalDetailsModel,
)

MANILA = ZoneInfo("Asia/Manila")


def _employee_name(employee: EmployeeModel) -> str:
    preferred = (employee.preferred_name or "").strip()
    return preferred or " ".join(
        part
        for part in (
            employee.first_name,
            employee.middle_name,
            employee.last_name,
            employee.suffix,
        )
        if part
    )


def _employee_address(details: EmployeePersonalDetailsModel | None) -> str:
    if details is None:
        return "Address on file with Human Resources"
    return ", ".join(
        part
        for part in (
            details.address_line_1,
            details.address_line_2,
            details.barangay,
            details.city_municipality,
            details.province,
            details.postal_code,
        )
        if part
    ) or "Address on file with Human Resources"


async def _active_template(
    session: AsyncSession, module: str,
) -> NoticeTemplateModel | None:
    return await session.scalar(
        select(NoticeTemplateModel)
        .where(
            NoticeTemplateModel.module == module,
            NoticeTemplateModel.is_active.is_(True),
        )
        .limit(1)
    )


async def _employee(
    session: AsyncSession, employee_id,
) -> tuple[EmployeeModel, EmployeePersonalDetailsModel | None] | None:
    employee = await session.get(EmployeeModel, employee_id)
    if employee is None:
        return None
    if not employee.is_active or employee.record_status != "ACTIVE":
        return None
    details = await session.get(EmployeePersonalDetailsModel, employee_id)
    return employee, details


def _common_fields(
    employee: EmployeeModel, notice_date: date,
) -> dict[str, str]:
    return {
        "employee_name": _employee_name(employee),
        "employee_no": employee.employee_no,
        "employee_position": "Employee",
        "notice_date": notice_date.isoformat(),
        "signatory_name": settings.NOTICE_SIGNATORY_NAME,
        "signatory_title": settings.NOTICE_SIGNATORY_TITLE,
    }


def _tardiness_fields(
    employee: EmployeeModel,
    candidate: TardinessReviewCandidate,
    period_start: date,
    period_end: date,
    notice_date: date,
) -> dict[str, str]:
    records = sorted(candidate.records, key=lambda item: (item.work_date, item.attendance_id))
    record_lines = []
    for record in records:
        scheduled = record.expected_clock_in_at.isoformat() if record.expected_clock_in_at else "Not set"
        actual = record.clock_in_at.isoformat() if record.clock_in_at else "No punch"
        record_lines.append(
            f"{record.work_date.isoformat()}: scheduled {scheduled}; actual {actual}; "
            f"late {record.late_minutes} minute(s)"
        )
    return {
        **_common_fields(employee, notice_date),
        "period_start": period_start.isoformat(),
        "period_end": period_end.isoformat(),
        "late_dates": ", ".join(item.isoformat() for item in candidate.late_dates),
        "attendance_records": "\n".join(record_lines),
    }


async def _expected_return_date(session: AsyncSession, employee_id, after: date) -> date:
    work_date = after
    for _ in range(31):
        schedule = await resolve_schedule_day(session, employee_id, work_date)
        day_type = await resolve_attendance_day_type(session, employee_id, work_date)
        if (
            schedule.schedule_template_id is not None
            and schedule.expected_clock_in_at is not None
            and schedule.expected_clock_out_at is not None
            and requires_scheduled_work(schedule.work_type, day_type)
        ):
            return work_date
        work_date += timedelta(days=1)
    return after


async def issue_tardiness_notices(
    session: AsyncSession, today: date,
) -> int:
    period_start, period_end = previous_calendar_month(today)
    review = await load_tardiness_review(session, period_start, period_end)
    template = await _active_template(session, "TARDINESS")
    if template is None:
        return 0
    created = 0
    for candidate in review.candidates:
        if candidate.duplicate_dates or candidate.pending_correction_dates:
            continue
        employee_result = await _employee(session, candidate.employee_id)
        if employee_result is None:
            continue
        employee, _ = employee_result
        case = await session.scalar(
            select(TardinessCaseModel).where(
                TardinessCaseModel.employee_id == candidate.employee_id,
                TardinessCaseModel.period_start == period_start,
            )
        )
        if case is None:
            case = TardinessCaseModel(
                employee_id=candidate.employee_id,
                period_start=period_start,
                period_end=period_end,
            )
            session.add(case)
            await session.flush()
        exists_notice = await session.scalar(
            select(NoticeModel.id).where(NoticeModel.case_id == case.id).limit(1)
        )
        if exists_notice is not None:
            continue
        values = _tardiness_fields(
            employee, candidate, period_start, period_end, today
        )
        if not settings.NOTICE_SIGNATURE_PNG_BASE64:
            raise RuntimeError(
                "NOTICE_SIGNATURE_PNG_BASE64 must be configured before automatic notices are issued."
            )
        rendered = render_notice(
            template.sanitized_html,
            values,
            settings.NOTICE_SIGNATURE_PNG_BASE64,
            "TARDINESS",
        )
        session.add(
            NoticeModel(
                case_id=case.id,
                module="TARDINESS",
                employee_id=employee.id,
                template_id=template.id,
                template_name=template.name,
                field_values=values,
                rendered_html=rendered,
            )
        )
        created += 1
    await session.flush()
    return created


async def issue_return_to_work_notices(
    session: AsyncSession, today: date,
) -> int:
    template = await _active_template(session, "RETURN_TO_WORK")
    if template is None:
        return 0
    alerts = (
        await session.scalars(
            select(AbsenceStreakAlertModel)
            .where(
                AbsenceStreakAlertModel.resolved_at.is_(None),
                ~exists(
                    select(NoticeModel.id).where(
                        NoticeModel.absence_alert_id == AbsenceStreakAlertModel.id
                    )
                ),
            )
            .order_by(AbsenceStreakAlertModel.created_at, AbsenceStreakAlertModel.id)
            .limit(200)
        )
    ).all()
    created = 0
    for alert in alerts:
        employee_result = await _employee(session, alert.employee_id)
        if employee_result is None:
            continue
        employee, details = employee_result
        return_date = await _expected_return_date(
            session, alert.employee_id, alert.third_absence_date + timedelta(days=1)
        )
        last_attendance = await session.scalar(
            select(func.max(func.coalesce(AttendanceModel.corrected_clock_in_at, AttendanceModel.clock_in_at)))
            .join(UserModel, UserModel.id == AttendanceModel.user_id)
            .where(
                UserModel.employee_id == alert.employee_id,
                AttendanceModel.work_date < alert.first_absence_date,
                AttendanceModel.record_status == "VALID",
            )
        )
        values = {
            **_common_fields(employee, today),
            "employee_address": _employee_address(details),
            "salutation": f"Dear {_employee_name(employee)},",
            "last_attendance_date": (
                last_attendance.astimezone(MANILA).date().isoformat()
                if last_attendance
                else "No prior punch on record"
            ),
            "consecutive_absence_days": ", ".join(
                value.isoformat()
                for value in (
                    alert.first_absence_date,
                    alert.second_absence_date,
                    alert.third_absence_date,
                )
            ),
            "expected_return_date": return_date.isoformat(),
            "signatory_contact": settings.NOTICE_SIGNATORY_CONTACT,
        }
        if not settings.NOTICE_SIGNATURE_PNG_BASE64:
            raise RuntimeError(
                "NOTICE_SIGNATURE_PNG_BASE64 must be configured before automatic notices are issued."
            )
        rendered = render_notice(
            template.sanitized_html,
            values,
            settings.NOTICE_SIGNATURE_PNG_BASE64,
            "RETURN_TO_WORK",
        )
        session.add(
            NoticeModel(
                absence_alert_id=alert.id,
                module="RETURN_TO_WORK",
                employee_id=employee.id,
                template_id=template.id,
                template_name=template.name,
                field_values=values,
                rendered_html=rendered,
            )
        )
        created += 1
    await session.flush()
    return created


async def issue_automatic_notices(session: AsyncSession, now: datetime) -> dict[str, int]:
    today = now.astimezone(MANILA).date()
    return {
        "tardiness": await issue_tardiness_notices(session, today),
        "return_to_work": await issue_return_to_work_notices(session, today),
    }
