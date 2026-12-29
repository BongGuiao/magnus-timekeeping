from dataclasses import fields
from datetime import date, timedelta
from typing import Any, Optional, Sequence
from uuid import UUID

from sqlalchemy import and_, exists, false, func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.attendance.domain.entities.attendance_employee import AttendanceEmployee
from app.attendance.domain.entities.overtime import (
    OvertimeApplication,
    OvertimeApplicationRecord,
    OvertimeAttendance,
    OvertimeCutoff,
)
from app.attendance.domain.overtime_rules import OPEN_APPLICATION_STATUSES
from app.attendance.domain.exceptions import ConflictError
from app.attendance.infrastructure.db_model import (
    AttendanceModel,
    OfficialBusinessRequestModel,
    OvertimeApplicationModel,
    OvertimeApprovalReturnModel,
)
from app.attendance.infrastructure.attendance_merge_queries import not_merged_source
from app.attendance.infrastructure.entity_mapping import copy_fields as _copy_fields
from app.attendance.infrastructure.entity_mapping import to_attendance_employee as _employee
from app.auth.infrastructure.db_model import UserModel
from app.auth.infrastructure.approval_routing import (
    ApprovalRoutingError,
    approval_route_scope,
    assign_org_approval,
    legacy_supervisor_scope,
)
from app.filemaintenance.employees.infrastructure.db_model import EmployeeModel, EmploymentAssignmentModel
from app.filemaintenance.payroll_cutoffs.infrastructure.db_model import PayrollCutoffModel
from app.filemaintenance.schedule.infrastructure.db_model import (
    EmployeeScheduleAssignmentModel, RestDayPatternDayModel, RestDayPatternModel, ScheduleSegmentModel,
    ScheduleTemplateModel,
)

_ATTENDANCE_OVERTIME_FIELDS = (
    "calculated_ot_minutes",
    "overtime_hours",
    "regular_overtime_minutes",
    "regular_overtime_hours",
    "night_differential_overtime_minutes",
    "night_differential_overtime_hours",
    "expected_clock_in_at",
    "expected_clock_out_at",
    "late_minutes",
    "undertime_minutes",
    "night_differential_minutes",
    "night_differential_hours",
    "punch_metadata",
    "overtime_request_status",
    "requested_regular_overtime_minutes",
    "requested_night_differential_overtime_minutes",
    "requested_night_differential_minutes",
    "overtime_requested_at",
    "approved_regular_overtime_minutes",
    "approved_night_differential_overtime_minutes",
    "approved_night_differential_minutes",
    "overtime_approved_by_id",
    "overtime_approved_at",
    "approved_ot_worked",
    "approved_night_diff",
)
_APPLICATION_DECISION_FIELDS = (
    "status",
    "rejection_reason",
    "approved_by_id",
    "supervisor_approved_minutes",
    "final_payable_minutes",
    "break_policy",
    "updated_by",
    "row_version",
)


def current_overtime_cutoff_statement(employee_id: UUID, today: date):
    return (
        select(PayrollCutoffModel)
        .join(
            EmploymentAssignmentModel,
            EmploymentAssignmentModel.payroll_group_id == PayrollCutoffModel.payroll_group_id,
        )
        .where(
            EmploymentAssignmentModel.employee_id == employee_id,
            EmploymentAssignmentModel.is_active.is_(True),
            EmploymentAssignmentModel.status == "ACTIVE",
            EmploymentAssignmentModel.effective_from <= today,
            or_(EmploymentAssignmentModel.effective_to.is_(None), EmploymentAssignmentModel.effective_to >= today),
            or_(EmploymentAssignmentModel.separation_date.is_(None), EmploymentAssignmentModel.separation_date >= today),
            PayrollCutoffModel.is_active.is_(True),
            PayrollCutoffModel.period_start <= today,
            PayrollCutoffModel.period_end >= today,
        )
        .order_by(PayrollCutoffModel.period_start.desc(), PayrollCutoffModel.period_end.desc(), PayrollCutoffModel.id)
        .limit(1)
    )


def latest_configured_overtime_cutoff_statement(employee_id: UUID, today: date):
    return (
        select(PayrollCutoffModel)
        .join(
            EmploymentAssignmentModel,
            EmploymentAssignmentModel.payroll_group_id == PayrollCutoffModel.payroll_group_id,
        )
        .where(
            EmploymentAssignmentModel.employee_id == employee_id,
            EmploymentAssignmentModel.is_active.is_(True),
            EmploymentAssignmentModel.status == "ACTIVE",
            EmploymentAssignmentModel.effective_from <= today,
            or_(EmploymentAssignmentModel.effective_to.is_(None), EmploymentAssignmentModel.effective_to >= today),
            or_(EmploymentAssignmentModel.separation_date.is_(None), EmploymentAssignmentModel.separation_date >= today),
            PayrollCutoffModel.is_active.is_(True),
        )
        .order_by(
            PayrollCutoffModel.period_end.desc(),
            PayrollCutoffModel.period_start.desc(),
            PayrollCutoffModel.id,
        )
        .limit(1)
    )


def _record(row) -> OvertimeApplicationRecord:
    application, attendance, employee, official_business = row
    return OvertimeApplicationRecord(
        _copy_fields(application, OvertimeApplication),
        _copy_fields(attendance, OvertimeAttendance) if attendance is not None else None,
        _employee(employee),
        official_business_approved=(
            official_business is not None
            and official_business.status == "APPROVED"
            and official_business.is_active
        ),
    )


def _approval_scope(supervisor_employee_id: UUID | None, actor_employee_id: UUID | None):
    legacy_scope = (
        true() if supervisor_employee_id is None
        else legacy_supervisor_scope(
            EmployeeModel.id, supervisor_employee_id, OvertimeApplicationModel.attendance_date
        )
    )
    reviewer_id = supervisor_employee_id or actor_employee_id
    return and_(
        approval_route_scope("overtime_application", OvertimeApplicationModel.id, reviewer_id, legacy_scope),
        EmployeeModel.id != reviewer_id if reviewer_id is not None else true(),
    )


def _hr_admin_ob_scope(actor_employee_id: UUID | None):
    return and_(
        EmployeeModel.id != actor_employee_id if actor_employee_id is not None else true(),
        or_(
            and_(
                OvertimeApplicationModel.official_business_request_id.is_not(None),
                OfficialBusinessRequestModel.status == "APPROVED",
                OfficialBusinessRequestModel.is_active.is_(True),
            ),
            approval_route_scope(
                "overtime_application",
                OvertimeApplicationModel.id,
                actor_employee_id,
                false(),
            ),
        ),
    )


class SqlAlchemyOvertimeRepository:
    def __init__(self, session: AsyncSession):
        self._session = session

    async def get_active_employee_id_for_user(self, user_id: UUID) -> Optional[UUID]:
        return await self._session.scalar(
            select(EmployeeModel.id)
            .join(UserModel, UserModel.employee_id == EmployeeModel.id)
            .where(UserModel.id == user_id, EmployeeModel.is_active.is_(True), EmployeeModel.record_status == "ACTIVE")
        )

    async def get_user_id_for_employee(self, employee_id: UUID) -> Optional[UUID]:
        return await self._session.scalar(
            select(UserModel.id).where(UserModel.employee_id == employee_id).limit(1)
        )

    async def get_current_cutoff(self, employee_id: UUID, today: date) -> Optional[OvertimeCutoff]:
        cutoff = await self._session.scalar(current_overtime_cutoff_statement(employee_id, today))
        return _copy_fields(cutoff, OvertimeCutoff) if cutoff is not None else None

    async def get_latest_configured_cutoff(
        self, employee_id: UUID, today: date
    ) -> Optional[OvertimeCutoff]:
        cutoff = await self._session.scalar(
            latest_configured_overtime_cutoff_statement(employee_id, today)
        )
        return _copy_fields(cutoff, OvertimeCutoff) if cutoff is not None else None

    async def get_cutoff_for_employee_on_date(
        self,
        employee_id: UUID,
        work_date: date,
        *,
        lock_for_update: bool = False,
    ) -> Optional[OvertimeCutoff]:
        statement = current_overtime_cutoff_statement(employee_id, work_date)
        if lock_for_update:
            statement = statement.with_for_update(of=PayrollCutoffModel)
        cutoff = await self._session.scalar(statement)
        return _copy_fields(cutoff, OvertimeCutoff) if cutoff is not None else None

    async def list_completed_attendance_in_period(
        self, user_id: UUID, period_start: date, period_end: date
    ) -> list[OvertimeAttendance]:
        rows = (
            await self._session.execute(
                select(AttendanceModel)
                .where(
                    AttendanceModel.user_id == user_id,
                    AttendanceModel.record_status == "VALID",
                    not_merged_source(),
                    AttendanceModel.work_date >= period_start,
                    AttendanceModel.work_date <= period_end,
                    func.coalesce(AttendanceModel.corrected_clock_in_at, AttendanceModel.clock_in_at).is_not(None),
                    func.coalesce(AttendanceModel.corrected_clock_out_at, AttendanceModel.clock_out_at)
                    > func.coalesce(AttendanceModel.corrected_clock_in_at, AttendanceModel.clock_in_at),
                )
                .order_by(AttendanceModel.work_date.desc(), AttendanceModel.created_at.desc())
            )
        ).scalars().all()
        return [_copy_fields(row, OvertimeAttendance) for row in rows]

    async def list_rest_day_attendance(self, user_id: UUID, employee_id: UUID) -> list[OvertimeAttendance]:
        statement = (
            select(AttendanceModel)
            .where(
                AttendanceModel.user_id == user_id,
                AttendanceModel.work_type == "REST",
                AttendanceModel.is_absent.is_(False),
                AttendanceModel.record_status == "VALID",
                AttendanceModel.is_locked.is_(False),
                not_merged_source(),
                exists(
                    select(1)
                    .select_from(EmploymentAssignmentModel)
                    .join(PayrollCutoffModel, PayrollCutoffModel.payroll_group_id == EmploymentAssignmentModel.payroll_group_id)
                    .where(
                        EmploymentAssignmentModel.employee_id == employee_id,
                        EmploymentAssignmentModel.is_active.is_(True),
                        EmploymentAssignmentModel.status == "ACTIVE",
                        EmploymentAssignmentModel.effective_from <= AttendanceModel.work_date,
                        or_(EmploymentAssignmentModel.effective_to.is_(None), EmploymentAssignmentModel.effective_to >= AttendanceModel.work_date),
                        or_(EmploymentAssignmentModel.separation_date.is_(None), EmploymentAssignmentModel.separation_date >= AttendanceModel.work_date),
                        PayrollCutoffModel.is_active.is_(True),
                        PayrollCutoffModel.period_start <= AttendanceModel.work_date,
                        PayrollCutoffModel.period_end >= AttendanceModel.work_date,
                    )
                ),
                func.coalesce(AttendanceModel.corrected_clock_in_at, AttendanceModel.clock_in_at).is_not(None),
                func.coalesce(AttendanceModel.corrected_clock_out_at, AttendanceModel.clock_out_at)
                > func.coalesce(AttendanceModel.corrected_clock_in_at, AttendanceModel.clock_in_at),
            )
            .order_by(AttendanceModel.work_date.desc(), AttendanceModel.id)
        )
        return [_copy_fields(row, OvertimeAttendance) for row in (await self._session.scalars(statement)).all()]

    async def list_employee_attendance_in_range(
        self,
        employee_id: UUID,
        from_date: date,
        to_date: date,
        *,
        lock_for_update: bool = False,
    ) -> list[OvertimeAttendance]:
        statement = (
            select(AttendanceModel)
            .join(UserModel, UserModel.id == AttendanceModel.user_id)
            .where(
                UserModel.employee_id == employee_id,
                AttendanceModel.work_date >= from_date,
                AttendanceModel.work_date <= to_date,
                AttendanceModel.record_status == "VALID",
                not_merged_source(),
            )
            .order_by(AttendanceModel.work_date, AttendanceModel.created_at, AttendanceModel.id)
        )
        if lock_for_update:
            statement = statement.with_for_update(of=AttendanceModel)
        rows = (
            await self._session.execute(
                statement
            )
        ).scalars().all()
        return [_copy_fields(row, OvertimeAttendance) for row in rows]

    async def list_break_rules_for_template(
        self, schedule_template_id: UUID
    ) -> list[dict[str, Any]]:
        segments = (
            await self._session.scalars(
                select(ScheduleSegmentModel)
                .where(
                    ScheduleSegmentModel.schedule_template_id == schedule_template_id,
                    ScheduleSegmentModel.break_slot.is_not(None),
                )
                .order_by(ScheduleSegmentModel.segment_sequence)
            )
        ).all()
        return [
            {
                "break_slot": segment.break_slot,
                "segment_type": segment.segment_type,
                "break_minutes": segment.break_minutes,
                "auto_deduct": segment.auto_deduct,
            }
            for segment in segments
        ]

    async def previous_regular_break(
        self, employee_id: UUID, work_date: date,
    ) -> tuple[int, date | None, UUID | None, bool]:
        assignments = (await self._session.scalars(
            select(EmployeeScheduleAssignmentModel)
            .where(
                EmployeeScheduleAssignmentModel.employee_id == employee_id,
                EmployeeScheduleAssignmentModel.is_active.is_(True),
                EmployeeScheduleAssignmentModel.status == "APPROVED",
                EmployeeScheduleAssignmentModel.effective_from < work_date,
            )
            .order_by(EmployeeScheduleAssignmentModel.effective_from.desc(),
                      EmployeeScheduleAssignmentModel.created_at.desc())
        )).all()
        if not assignments:
            return 60, None, None, True
        pattern_ids = {item.rest_day_pattern_id for item in assignments if item.rest_day_pattern_id}
        patterns = {}
        days = {}
        if pattern_ids:
            patterns = {item.id: item for item in (await self._session.scalars(
                select(RestDayPatternModel).where(RestDayPatternModel.id.in_(pattern_ids))
            )).all()}
            days = {(item.pattern_id, item.cycle_day_no): item for item in (await self._session.scalars(
                select(RestDayPatternDayModel).where(RestDayPatternDayModel.pattern_id.in_(pattern_ids))
            )).all()}
        day = work_date - timedelta(days=1)
        first_date = min(item.effective_from for item in assignments)
        while day >= first_date:
            assignment = next((item for item in assignments if item.effective_from <= day
                               and (item.effective_to is None or day <= item.effective_to)), None)
            if assignment:
                template_id = assignment.schedule_template_id
                is_workday = True
                if assignment.rest_day_pattern_id:
                    pattern = patterns.get(assignment.rest_day_pattern_id)
                    if pattern is None:
                        raise RuntimeError("The assigned rest-day pattern could not be loaded.")
                    cycle = (day.weekday() + 1 if pattern.cycle_length_days == 7 else
                             (day - assignment.effective_from).days % pattern.cycle_length_days + 1)
                    pattern_day = days.get((pattern.id, cycle))
                    if pattern_day is None:
                        raise RuntimeError("The assigned rest-day pattern is missing a cycle day.")
                    is_workday = pattern_day.is_workday
                    template_id = pattern_day.schedule_template_id or template_id
                if is_workday:
                    rules = await self.list_break_rules_for_template(template_id)
                    unpaid = [rule["break_minutes"] for rule in rules
                              if rule["break_slot"] == "MEAL_BREAK"
                              and rule["segment_type"] == "UNPAID_BREAK"]
                    return (sum(unpaid) if unpaid else 60), day, template_id, not bool(unpaid)
            if day == first_date:
                break
            day -= timedelta(days=1)
        return 60, None, None, True

    async def pre_shift_overtime_allowed(self, schedule_template_id: UUID) -> bool:
        template = await self._session.get(ScheduleTemplateModel, schedule_template_id)
        if template is None:
            raise RuntimeError("The employee's assigned schedule template could not be loaded.")
        return template.pre_shift_ot_allowed

    async def lock_completed_attendance(
        self, attendance_id: UUID, user_id: UUID
    ) -> Optional[tuple[OvertimeAttendance, AttendanceEmployee]]:
        row = (
            await self._session.execute(
                select(AttendanceModel, EmployeeModel)
                .with_for_update(of=AttendanceModel)
                .join(UserModel, UserModel.id == AttendanceModel.user_id)
                .join(EmployeeModel, EmployeeModel.id == UserModel.employee_id)
                .where(
                    AttendanceModel.id == attendance_id,
                    AttendanceModel.user_id == user_id,
                    AttendanceModel.record_status == "VALID",
                    not_merged_source(),
                    or_(
                        AttendanceModel.corrected_clock_out_at.is_not(None),
                        AttendanceModel.clock_out_at.is_not(None),
                    ),
                    EmployeeModel.is_active.is_(True),
                    EmployeeModel.record_status == "ACTIVE",
                )
            )
        ).first()
        if row is None:
            return None
        attendance, employee = row
        return _copy_fields(attendance, OvertimeAttendance), _employee(employee)

    async def has_open_application(
        self,
        attendance_id: UUID,
        overtime_type: Optional[str] = None,
        exclude_application_id: Optional[UUID] = None,
    ) -> bool:
        statement = select(OvertimeApplicationModel.id).where(
            OvertimeApplicationModel.attendance_record_id == attendance_id,
            OvertimeApplicationModel.is_active.is_(True),
            OvertimeApplicationModel.status.in_(OPEN_APPLICATION_STATUSES),
        )
        if overtime_type is not None:
            statement = statement.where(OvertimeApplicationModel.overtime_type == overtime_type)
        if exclude_application_id is not None:
            statement = statement.where(OvertimeApplicationModel.id != exclude_application_id)
        return await self._session.scalar(statement.limit(1)) is not None

    async def add_application(self, application: OvertimeApplication) -> OvertimeApplication:
        values = {field.name: getattr(application, field.name) for field in fields(OvertimeApplication)}
        if values["id"] is None:
            del values["id"]
        model = OvertimeApplicationModel(**values)
        self._session.add(model)
        await self._session.flush()
        await self._session.refresh(model)
        return _copy_fields(model, OvertimeApplication)

    async def has_open_rest_day_application(
        self, employee_id: UUID, work_date: date, exclude_application_id: Optional[UUID] = None
    ) -> bool:
        statement = select(OvertimeApplicationModel.id).where(
            OvertimeApplicationModel.employee_id == employee_id,
            OvertimeApplicationModel.attendance_date == work_date,
            OvertimeApplicationModel.overtime_type == "REST_DAY_WORK",
            OvertimeApplicationModel.is_active.is_(True),
            OvertimeApplicationModel.status.in_(OPEN_APPLICATION_STATUSES),
        )
        if exclude_application_id is not None:
            statement = statement.where(OvertimeApplicationModel.id != exclude_application_id)
        return await self._session.scalar(statement.limit(1)) is not None

    async def assign_approver(
        self, application_id: UUID, employee_id: UUID, actor_id: UUID, on_date: date
    ) -> None:
        try:
            await assign_org_approval(
                self._session,
                resource_type="overtime_application",
                resource_id=application_id,
                employee_id=employee_id,
                assigned_by=actor_id,
                on_date=on_date,
                permission_code="overtime.approve_team",
                hold_unresolved=True,
            )
        except ApprovalRoutingError as error:
            raise ConflictError(str(error)) from error

    async def assign_return_approver(
        self, application_id: UUID, employee_id: UUID, actor_id: UUID, on_date: date
    ) -> None:
        try:
            await assign_org_approval(
                self._session, resource_type="overtime_application", resource_id=application_id,
                employee_id=employee_id, assigned_by=actor_id, on_date=on_date,
                permission_code="overtime.approve_team", hold_unresolved=False,
            )
        except ApprovalRoutingError as error:
            raise ConflictError(str(error)) from error

    async def record_approval_return(
        self, application: OvertimeApplication, actor_id: UUID, reason: str
    ) -> None:
        self._session.add(OvertimeApprovalReturnModel(
            application_id=application.id, actor_id=actor_id, reason=reason,
            previous_approved_minutes=application.supervisor_approved_minutes,
            previous_payable_minutes=application.final_payable_minutes,
            previous_break_policy=application.break_policy,
        ))
        await self._session.flush()

    async def lock_approved_application(self, application_id: UUID) -> Optional[OvertimeApplicationRecord]:
        statement = (
            select(
                OvertimeApplicationModel, AttendanceModel, EmployeeModel,
                OfficialBusinessRequestModel,
            )
            .outerjoin(AttendanceModel, AttendanceModel.id == OvertimeApplicationModel.attendance_record_id)
            .join(EmployeeModel, EmployeeModel.id == OvertimeApplicationModel.employee_id)
            .outerjoin(
                OfficialBusinessRequestModel,
                OfficialBusinessRequestModel.id == OvertimeApplicationModel.official_business_request_id,
            )
            .where(
                OvertimeApplicationModel.id == application_id,
                OvertimeApplicationModel.status == "APPROVED",
                OvertimeApplicationModel.is_active.is_(True),
            )
            .with_for_update(of=OvertimeApplicationModel)
        )
        row = (await self._session.execute(statement)).first()
        return await self._lock_attendance(row) if row is not None else None

    async def save_application(self, application: OvertimeApplication) -> None:
        model = await self._session.get(OvertimeApplicationModel, application.id)
        for name in (
            "requested_start_at",
            "requested_end_at",
            "potential_ot_minutes",
            "requested_minutes",
            "system_validated_minutes",
            "supervisor_approved_minutes",
            "final_payable_minutes",
            "overtime_type",
            "reason",
            "work_accomplished",
            "validation_status",
            *_APPLICATION_DECISION_FIELDS,
        ):
            setattr(model, name, getattr(application, name))
        await self._session.flush()

    async def save_attendance(self, attendance: OvertimeAttendance) -> None:
        model = await self._session.get(AttendanceModel, attendance.id)
        for name in _ATTENDANCE_OVERTIME_FIELDS:
            setattr(model, name, getattr(attendance, name))
        await self._session.flush()

    async def list_applications_for_attendance(self, attendance_id: UUID) -> Sequence[OvertimeApplication]:
        rows = (
            await self._session.scalars(
                select(OvertimeApplicationModel)
                .where(
                    OvertimeApplicationModel.attendance_record_id == attendance_id,
                    OvertimeApplicationModel.is_active.is_(True),
                )
                .order_by(OvertimeApplicationModel.updated_at.desc(), OvertimeApplicationModel.id.desc())
            )
        ).all()
        return [_copy_fields(row, OvertimeApplication) for row in rows]

    async def list_applications_for_user(self, user_id: UUID) -> list[OvertimeApplicationRecord]:
        statement = (
            select(
                OvertimeApplicationModel, AttendanceModel, EmployeeModel,
                OfficialBusinessRequestModel,
            )
            .outerjoin(AttendanceModel, AttendanceModel.id == OvertimeApplicationModel.attendance_record_id)
            .join(EmployeeModel, EmployeeModel.id == OvertimeApplicationModel.employee_id)
            .join(UserModel, UserModel.employee_id == EmployeeModel.id)
            .outerjoin(
                OfficialBusinessRequestModel,
                OfficialBusinessRequestModel.id == OvertimeApplicationModel.official_business_request_id,
            )
            .where(UserModel.id == user_id, OvertimeApplicationModel.is_active.is_(True))
            .order_by(
                OvertimeApplicationModel.attendance_date.desc(),
                OvertimeApplicationModel.created_at.desc(),
            )
        )
        return [_record(row) for row in (await self._session.execute(statement)).all()]

    async def list_pending_applications(
        self,
        supervisor_employee_id: Optional[UUID],
        actor_employee_id: Optional[UUID] = None,
        hr_admin_ob_access: bool = False,
    ) -> list[OvertimeApplicationRecord]:
        reviewer_scope = _approval_scope(supervisor_employee_id, actor_employee_id)
        if hr_admin_ob_access:
            scoped_team = (
                reviewer_scope if supervisor_employee_id is not None else false()
            )
            reviewer_scope = or_(scoped_team, _hr_admin_ob_scope(actor_employee_id))
        statement = (
            select(
                OvertimeApplicationModel, AttendanceModel, EmployeeModel,
                OfficialBusinessRequestModel,
            )
            .outerjoin(AttendanceModel, AttendanceModel.id == OvertimeApplicationModel.attendance_record_id)
            .join(EmployeeModel, EmployeeModel.id == OvertimeApplicationModel.employee_id)
            .outerjoin(
                OfficialBusinessRequestModel,
                OfficialBusinessRequestModel.id == OvertimeApplicationModel.official_business_request_id,
            )
            .where(
                OvertimeApplicationModel.status == "PENDING",
                OvertimeApplicationModel.is_active.is_(True),
                EmployeeModel.is_active.is_(True),
                EmployeeModel.record_status == "ACTIVE",
                reviewer_scope,
            )
            .order_by(OvertimeApplicationModel.created_at, EmployeeModel.employee_no)
        )
        return [_record(row) for row in (await self._session.execute(statement)).all()]

    async def lock_pending_application(
        self, application_id: UUID, supervisor_employee_id: Optional[UUID],
        actor_employee_id: Optional[UUID] = None,
        hr_admin_ob_access: bool = False,
    ) -> Optional[OvertimeApplicationRecord]:
        reviewer_scope = _approval_scope(supervisor_employee_id, actor_employee_id)
        if hr_admin_ob_access:
            scoped_team = (
                reviewer_scope if supervisor_employee_id is not None else false()
            )
            reviewer_scope = or_(scoped_team, _hr_admin_ob_scope(actor_employee_id))
        statement = (
            select(
                OvertimeApplicationModel, AttendanceModel, EmployeeModel,
                OfficialBusinessRequestModel,
            )
            .with_for_update(of=OvertimeApplicationModel)
            .outerjoin(AttendanceModel, AttendanceModel.id == OvertimeApplicationModel.attendance_record_id)
            .join(EmployeeModel, EmployeeModel.id == OvertimeApplicationModel.employee_id)
            .outerjoin(
                OfficialBusinessRequestModel,
                OfficialBusinessRequestModel.id == OvertimeApplicationModel.official_business_request_id,
            )
            .where(
                OvertimeApplicationModel.id == application_id,
                OvertimeApplicationModel.status == "PENDING",
                OvertimeApplicationModel.is_active.is_(True),
                reviewer_scope,
            )
        )
        row = (await self._session.execute(statement)).first()
        return await self._lock_attendance(row) if row is not None else None

    async def lock_owned_application(
        self, application_id: UUID, user_id: UUID
    ) -> Optional[OvertimeApplicationRecord]:
        statement = (
            select(
                OvertimeApplicationModel, AttendanceModel, EmployeeModel,
                OfficialBusinessRequestModel,
            )
            .with_for_update(of=OvertimeApplicationModel)
            .outerjoin(AttendanceModel, AttendanceModel.id == OvertimeApplicationModel.attendance_record_id)
            .join(EmployeeModel, EmployeeModel.id == OvertimeApplicationModel.employee_id)
            .join(UserModel, UserModel.employee_id == EmployeeModel.id)
            .outerjoin(
                OfficialBusinessRequestModel,
                OfficialBusinessRequestModel.id == OvertimeApplicationModel.official_business_request_id,
            )
            .where(
                OvertimeApplicationModel.id == application_id,
                OvertimeApplicationModel.is_active.is_(True),
                UserModel.id == user_id,
            )
        )
        row = (await self._session.execute(statement)).first()
        return await self._lock_attendance(row) if row is not None else None

    async def _lock_attendance(self, row) -> OvertimeApplicationRecord:
        record = _record(row)
        if record.attendance is not None:
            attendance = await self._session.scalar(
                select(AttendanceModel)
                .where(AttendanceModel.id == record.attendance.id)
                .with_for_update()
            )
            if attendance is None:
                record.attendance = None
            else:
                record.attendance = _copy_fields(attendance, OvertimeAttendance)
        return record
