from dataclasses import dataclass
from datetime import date, datetime, timezone
from enum import Enum
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel
from sqlalchemy import Date, DateTime, Interval, String, and_, case, cast, exists, func, literal, null, select, union_all
from sqlalchemy.dialects.postgresql import JSONB, UUID as PGUUID

from app.auth.infrastructure.approval_resources import RESOURCE_MODELS
from app.audit.infrastructure.application_models import ApplicationAuditEventModel
from app.auth.infrastructure.approval_routing_model import ApprovalRouteModel
from app.auth.infrastructure.db_model import UserModel
from app.filemaintenance.employees.infrastructure.db_model import EmployeeModel

PH = ZoneInfo("Asia/Manila")


class ApplicationCategory(str, Enum):
    ALL = "ALL"
    OT = "OT"
    OB = "OB"
    CORRECTION = "CORRECTION"
    LEAVE = "LEAVE"
    EMERGENCY = "EMERGENCY"
    INCENTIVE = "INCENTIVE"
    SCHEDULE_UPLOAD = "SCHEDULE_UPLOAD"
    INVALID_ATTENDANCE = "INVALID_ATTENDANCE"


class MonthBasis(str, Enum):
    SUBMISSION = "SUBMISSION"
    DECISION = "DECISION"
    WORK = "WORK"


class ApplicationSort(str, Enum):
    EMPLOYEE = "employee_name"
    REFERENCE = "reference"
    WORK = "work_from"
    FILED = "filing_month_at"
    STATUS = "status"
    REVIEWER = "reviewer"
    DECISION = "decision_at"


@dataclass(frozen=True)
class ApplicationSpec:
    category: ApplicationCategory
    label: str
    resource: str
    employee_field: str
    work_start: str
    work_end: str
    created_field: str
    submitted_field: str | None
    creator_field: str | None
    decision_field: str | None
    reviewer_field: str | None
    status_field: str = "status"


SPECS = (
    ApplicationSpec(ApplicationCategory.OT, "OT / rest-day filing", "overtime_application", "employee_id",
                    "attendance_date", "attendance_date", "created_at", None, "created_by", None, "approved_by_id"),
    ApplicationSpec(ApplicationCategory.OB, "Official business", "official_business_request", "employee_id",
                    "start_at", "end_at", "created_at", None, "created_by", None, None),
    ApplicationSpec(ApplicationCategory.CORRECTION, "Attendance correction", "attendance_correction", "employee_id",
                    "work_date", "work_date", "created_at", "created_at", "user_id", "reviewed_at", "reviewed_by"),
    ApplicationSpec(ApplicationCategory.LEAVE, "Leave", "leave_application", "employee_id",
                    "start_at", "end_at", "created_at", "submitted_at", "created_by", "approved_at", "approved_by_id"),
    ApplicationSpec(ApplicationCategory.EMERGENCY, "Emergency schedule", "emergency_schedule_request", "employee_id",
                    "work_date", "work_date", "requested_at", "requested_at", "requested_by", "reviewed_at", "reviewed_by"),
    ApplicationSpec(ApplicationCategory.INCENTIVE, "Early-out incentive", "early_out_incentive", "employee_id",
                    "work_date", "work_date", "created_at", None, "created_by", "approved_at", "approved_by_id"),
    ApplicationSpec(ApplicationCategory.SCHEDULE_UPLOAD, "Schedule upload", "schedule_upload_batch", "supervisor_employee_id",
                    "submitted_at", "submitted_at", "submitted_at", "submitted_at", "uploaded_by", "reviewed_at", "reviewed_by"),
    ApplicationSpec(ApplicationCategory.INVALID_ATTENDANCE, "Invalid attendance review", "invalid_attendance", "user_id",
                    "work_date", "work_date", "created_at", None, None, "approved_at", "approved_by_id", "record_status"),
)
SPEC_BY_RESOURCE = {spec.resource: spec for spec in SPECS}

DETAIL_LABELS = {
    "overtime_type": "Overtime type", "reason": "Application reason", "purpose": "Business purpose",
    "work_accomplished": "Work accomplished", "destination": "Destination", "client_name": "Client",
    "jo_reference": "Job-order reference", "job_order_reference": "Job-order reference",
    "accomplishment_remarks": "Accomplishment", "requested_minutes": "Requested time",
    "supervisor_approved_minutes": "Approved time", "final_payable_minutes": "Payable time",
    "approved_minutes": "Approved time", "paid_minutes": "Paid leave", "unpaid_minutes": "Unpaid leave",
    "late_minutes": "Late time", "undertime_minutes": "Undertime",
    "duration_type": "Leave duration", "leave_type_id": "Leave type reference",
    "schedule_template_id": "Schedule template reference", "file_name": "Uploaded file", "row_count": "Schedule rows",
    "requested_start_at": "Requested start", "requested_end_at": "Requested end",
    "start_at": "Applicable start", "end_at": "Applicable end",
    "original_clock_in_at": "Original clock-in", "original_clock_out_at": "Original clock-out",
    "requested_clock_in_at": "Requested clock-in", "requested_clock_out_at": "Requested clock-out",
    "clock_in_at": "Original clock-in", "clock_out_at": "Original clock-out",
    "corrected_clock_in_at": "Corrected clock-in", "corrected_clock_out_at": "Corrected clock-out",
    "correction_reason": "Correction reason", "supporting_reference": "Supporting reference",
    "official_business_request_id": "Generated from OB request",
}


class ApplicationItem(BaseModel):
    id: UUID
    resource_type: str
    category: str
    category_label: str
    reference: str
    company_code: str
    employee_code: str | None
    employee_name: str | None
    status: str
    created_at: datetime | None
    submitted_at: datetime | None
    submission_time_known: bool
    work_from: date | None
    work_to: date | None
    decision_at: datetime | None
    decision_by: str | None
    assigned_reviewer: str | None
    history_started_at: datetime | None
    status_recorded_at: datetime | None
    reason: str | None


class CategoryTotal(BaseModel):
    category: str
    label: str
    total: int
    pending: int
    approved: int
    rejected: int
    cancelled: int
    other: int


class ApplicationSummary(BaseModel):
    total: int
    pending: int
    approved: int
    rejected: int
    cancelled: int
    other: int
    average_decision_hours: float | None
    turnaround_samples: int
    submission_time_missing: int


class ApplicationAnalyticsResult(BaseModel):
    month: str
    basis: MonthBasis
    companies: list[str]
    summary: ApplicationSummary
    categories: list[CategoryTotal]
    items: list[ApplicationItem]
    filtered_count: int
    page: int
    page_size: int


class DetailField(BaseModel):
    label: str
    value: str | None
    kind: str = "text"


class ApplicationHistoryEvent(BaseModel):
    id: int
    action: str
    at: datetime
    actor: str | None
    actor_code: str | None
    previous_status: str | None
    status: str | None
    reason: str | None
    changes: list[DetailField]


class ApplicationDetail(BaseModel):
    application: ApplicationItem
    created_by: str | None
    fields: list[DetailField]
    review_remarks: str | None
    events: list[ApplicationHistoryEvent]
    history_complete: bool


def month_window(value: str) -> tuple[date, date, datetime, datetime]:
    try:
        if len(value) != 7 or value[4] != "-" or not value[:4].isdigit() or not value[5:].isdigit():
            raise ValueError
        year, month = int(value[:4]), int(value[5:])
        if year < 1 or year > 9998:
            raise ValueError
        first = date(year, month, 1)
        following = date(year + (month == 12), month % 12 + 1, 1)
        start = datetime.combine(first, datetime.min.time(), PH).astimezone(timezone.utc)
        end = datetime.combine(following, datetime.min.time(), PH).astimezone(timezone.utc)
        return first, following, start, end
    except (ValueError, OverflowError) as error:
        raise ValueError("Choose a valid month and year.") from error


def _employee_name(table):
    return func.coalesce(func.nullif(table.c.preferred_name, ""), func.concat_ws(
        " ", table.c.first_name, table.c.middle_name, table.c.last_name, table.c.suffix,
    ))


def _work_date(snapshot, field: str, *, end: bool = False):
    value = snapshot[field].astext
    if field.endswith("_at"):
        stamp = cast(value, DateTime(timezone=True))
        if end:
            stamp = stamp - literal("1 microsecond").cast(Interval)
        return cast(func.timezone("Asia/Manila", stamp), Date)
    return cast(value, Date)


def _status(snapshot, spec: ApplicationSpec, *, deleted=False):
    value = snapshot[spec.status_field].astext
    return case(
        (deleted, literal("DELETED")),
        (snapshot["is_active"].astext == "false", literal("ARCHIVED")),
        (value.in_(("PENDING_APPROVAL", "INVALID")), literal("PENDING")),
        (and_(literal(spec.resource == "invalid_attendance"), value == "VALID"), literal("APPROVED")),
        else_=value,
    )


def application_documents(
    company_ids: list[UUID], category: ApplicationCategory = ApplicationCategory.ALL,
    month: str | None = None, basis: MonthBasis = MonthBasis.SUBMISSION,
):
    events = ApplicationAuditEventModel.__table__
    employees = EmployeeModel.__table__
    users = UserModel.__table__
    selected_specs = [spec for spec in SPECS if category == ApplicationCategory.ALL or category == spec.category]
    scoped_events = events.c.company_id.in_(company_ids)
    latest_query = select(events).where(scoped_events)
    window = month_window(month) if month is not None else None
    if window is not None:
        first, following, start, end = window
        event_snapshot = case((events.c.action == "DELETED", events.c.before_values), else_=events.c.after_values)
        stored_filing = func.coalesce(*(cast(event_snapshot[field].astext, DateTime(timezone=True))
                                       for field in ("submitted_at", "requested_at", "created_at")))
        if basis == MonthBasis.WORK:
            event_work_from = func.coalesce(
                cast(event_snapshot["work_date"].astext, Date),
                cast(event_snapshot["attendance_date"].astext, Date),
                _work_date(event_snapshot, "start_at"), _work_date(event_snapshot, "submitted_at"),
            )
            event_work_to = func.coalesce(_work_date(event_snapshot, "end_at", end=True), event_work_from)
            candidate_condition = and_(event_work_from < following, event_work_to >= first)
        elif basis == MonthBasis.DECISION:
            stored_decision = func.coalesce(*(cast(event_snapshot[field].astext, DateTime(timezone=True))
                                             for field in ("approved_at", "reviewed_at")))
            candidate_condition = and_(events.c.action.in_(("APPROVED", "REJECTED")),
                                       events.c.occurred_at >= start, events.c.occurred_at < end) | and_(
                                           stored_decision >= start, stored_decision < end,
                                       )
        else:
            candidate_condition = and_(events.c.action == "SUBMITTED", events.c.occurred_at >= start,
                                       events.c.occurred_at < end) | and_(stored_filing >= start, stored_filing < end)
        candidates = select(events.c.resource_type, events.c.resource_id).where(
            scoped_events, candidate_condition,
        ).distinct().cte("month_candidates")
        latest_query = latest_query.where(exists(select(candidates.c.resource_id).where(
            candidates.c.resource_type == events.c.resource_type, candidates.c.resource_id == events.c.resource_id,
        )))
    latest = latest_query.distinct(
        events.c.resource_type, events.c.resource_id,
    ).order_by(events.c.resource_type, events.c.resource_id, events.c.occurred_at.desc(), events.c.id.desc()).cte("latest_audit")
    selections = []

    for spec in selected_specs:
        table = RESOURCE_MODELS[spec.resource][0].__table__
        fields = set(DETAIL_LABELS) | {
            "application_no", "request_no", "batch_no", spec.status_field,
            spec.created_field, spec.work_start, spec.work_end, "is_active",
            "rejection_reason", "review_notes", "review_remarks",
        } | {field for field in (spec.submitted_field, spec.creator_field, spec.decision_field, spec.reviewer_field) if field}
        snapshot = func.jsonb_build_object(*[
            value for field in sorted(fields) if field in table.c for value in (literal(field), table.c[field])
        ], type_=JSONB)
        subject = table.c[spec.employee_field]
        if spec.employee_field == "user_id":
            subject = select(users.c.employee_id).where(users.c.id == subject).scalar_subquery()
        work_from = _work_date(snapshot, spec.work_start)
        work_to = _work_date(snapshot, spec.work_end, end=spec.work_end == "end_at")
        company = func.core.application_audit_company(subject, work_from, work_to)
        if spec.resource == "schedule_upload_batch":
            from app.filemaintenance.schedule.infrastructure.schedule_upload_db_model import ScheduleUploadBatchRowModel
            batch_rows = ScheduleUploadBatchRowModel.__table__
            company = select(case(
                (and_(func.count() > 0, func.count(batch_rows.c.company_id) == func.count(),
                      func.count(func.distinct(batch_rows.c.company_id)) == 1),
                 cast(func.min(cast(batch_rows.c.company_id, String)), PGUUID(as_uuid=True))),
                else_=null(),
            )).where(batch_rows.c.batch_id == table.c.id).scalar_subquery()
        any_history = exists(select(events.c.id).where(
            events.c.resource_type == spec.resource, events.c.resource_id == table.c.id,
        ))
        legacy = select(
            literal(spec.resource).label("resource_type"), table.c.id.label("id"),
            company.label("company_id"), subject.label("employee_id"), snapshot.label("snapshot"),
            employees.c.employee_no.label("employee_code"), _employee_name(employees).label("employee_name"),
            cast(null(), DateTime(timezone=True)).label("status_recorded_at"),
            cast(null(), String).label("last_action"),
        ).select_from(table.join(employees, employees.c.id == subject)).where(
            company.in_(company_ids), ~any_history,
        )
        if spec.resource == "invalid_attendance":
            legacy = legacy.where(table.c.record_status == "INVALID")
        if window is not None:
            first, following, start, end = window
            if basis == MonthBasis.WORK:
                if spec.work_start.endswith("_at"):
                    if spec.work_end == spec.work_start:
                        legacy = legacy.where(table.c[spec.work_start] >= start, table.c[spec.work_start] < end)
                    else:
                        legacy = legacy.where(table.c[spec.work_start] < end, table.c[spec.work_end] > start)
                else:
                    legacy = legacy.where(table.c[spec.work_start] < following, table.c[spec.work_end] >= first)
            elif basis == MonthBasis.DECISION:
                legacy = legacy.where(table.c[spec.decision_field] >= start, table.c[spec.decision_field] < end) if spec.decision_field else legacy.where(literal(False))
            else:
                filing = func.coalesce(table.c[spec.submitted_field], table.c[spec.created_field]) if spec.submitted_field else table.c[spec.created_field]
                legacy = legacy.where(filing >= start, filing < end)
        selections.append(legacy)
        selections.append(select(
            latest.c.resource_type, latest.c.resource_id.label("id"), latest.c.company_id,
            latest.c.employee_id,
            case((latest.c.action == "DELETED", latest.c.before_values), else_=latest.c.after_values).label("snapshot"),
            latest.c.employee_code, latest.c.employee_name, latest.c.occurred_at.label("status_recorded_at"),
            latest.c.action.label("last_action"),
        ).where(latest.c.resource_type == spec.resource))

    raw = union_all(*selections).cte("application_snapshots")
    common = []
    for spec in selected_specs:
        snapshot = raw.c.snapshot
        matching_event = and_(
            events.c.resource_type == raw.c.resource_type, events.c.resource_id == raw.c.id, scoped_events,
        )
        first_submission = select(func.min(events.c.occurred_at)).where(
            matching_event, events.c.action == "SUBMITTED",
        ).correlate(raw).scalar_subquery()
        history_started = select(func.min(events.c.occurred_at)).where(matching_event).correlate(raw).scalar_subquery()
        stored_submission = cast(snapshot[spec.submitted_field].astext, DateTime(timezone=True)) if spec.submitted_field else cast(null(), DateTime(timezone=True))
        submitted = func.coalesce(first_submission, stored_submission)
        created = cast(snapshot[spec.created_field].astext, DateTime(timezone=True))
        status = _status(snapshot, spec, deleted=raw.c.last_action == "DELETED")
        decision_event = select(events.c.occurred_at).where(
            matching_event, events.c.action == status, events.c.action.in_(("APPROVED", "REJECTED")),
        ).order_by(events.c.occurred_at.desc(), events.c.id.desc()).limit(1).correlate(raw).scalar_subquery()
        decision_actor = select(events.c.actor_name).where(
            matching_event, events.c.action == status, events.c.action.in_(("APPROVED", "REJECTED")),
        ).order_by(events.c.occurred_at.desc(), events.c.id.desc()).limit(1).correlate(raw).scalar_subquery()
        stored_decision = cast(snapshot[spec.decision_field].astext, DateTime(timezone=True)) if spec.decision_field else cast(null(), DateTime(timezone=True))
        if spec.resource in ("leave_application", "early_out_incentive"):
            stored_decision = case((status == "APPROVED", stored_decision), else_=null())
        reviewer_id = cast(snapshot[spec.reviewer_field].astext, PGUUID(as_uuid=True)) if spec.reviewer_field else cast(null(), PGUUID(as_uuid=True))
        actor_employee = employees.alias(f"decision_{spec.category.value}")
        stored_actor = select(func.coalesce(_employee_name(actor_employee), users.c.username)).select_from(
            users.outerjoin(actor_employee, actor_employee.c.id == users.c.employee_id)
        ).where(users.c.id == reviewer_id).scalar_subquery()
        routes = ApprovalRouteModel.__table__
        assigned_employee = employees.alias(f"assigned_{spec.category.value}")
        assigned = select(_employee_name(assigned_employee)).select_from(
            routes.join(assigned_employee, assigned_employee.c.id == routes.c.approver_employee_id)
        ).where(
            routes.c.resource_type == raw.c.resource_type, routes.c.resource_id == raw.c.id,
            routes.c.is_current.is_(True),
        ).limit(1).correlate(raw).scalar_subquery()
        common.append(select(
            raw,
            literal(spec.category.value).label("category"), literal(spec.label).label("category_label"),
            func.coalesce(snapshot["application_no"].astext, snapshot["request_no"].astext,
                          snapshot["batch_no"].astext, cast(raw.c.id, String)).label("reference"),
            status.label("status"), created.label("created_at"), submitted.label("submitted_at"),
            submitted.is_not(None).label("submission_time_known"), func.coalesce(submitted, created).label("filing_month_at"),
            _work_date(snapshot, spec.work_start).label("work_from"),
            _work_date(snapshot, spec.work_end, end=spec.work_end == "end_at").label("work_to"),
            case((status.in_(("APPROVED", "REJECTED")), func.coalesce(decision_event, stored_decision)), else_=null()).label("decision_at"),
            case((status.in_(("APPROVED", "REJECTED")), func.coalesce(decision_actor, stored_actor)), else_=null()).label("decision_by"),
            case((status == "PENDING", assigned), else_=null()).label("assigned_reviewer"),
            history_started.label("history_started_at"),
            func.coalesce(snapshot["reason"].astext, snapshot["purpose"].astext,
                          snapshot["accomplishment_remarks"].astext, snapshot["correction_reason"].astext).label("reason"),
        ).where(raw.c.resource_type == spec.resource))
    return union_all(*common).cte("applications")


def monthly_applications(documents, month: str, basis: MonthBasis, company_ids: list[UUID]):
    first, following, start, end = month_window(month)
    if basis == MonthBasis.WORK:
        condition = and_(documents.c.work_from < following, documents.c.work_to >= first)
    elif basis == MonthBasis.DECISION:
        events = ApplicationAuditEventModel.__table__
        decision_in_month = exists(select(events.c.id).where(
            events.c.resource_type == documents.c.resource_type, events.c.resource_id == documents.c.id,
            events.c.company_id.in_(company_ids), events.c.action.in_(("APPROVED", "REJECTED")),
            events.c.occurred_at >= start, events.c.occurred_at < end,
        ))
        condition = decision_in_month | and_(documents.c.decision_at >= start, documents.c.decision_at < end)
    else:
        condition = and_(documents.c.filing_month_at >= start, documents.c.filing_month_at < end)
    return select(documents).where(condition, documents.c.status != "DRAFT").cte("monthly_applications")


def summary_columns(documents):
    status = documents.c.status
    elapsed = func.extract("epoch", documents.c.decision_at - documents.c.submitted_at) / 3600
    valid_turnaround = and_(documents.c.submission_time_known, elapsed >= 0)
    return (
        func.count().label("total"),
        *(func.count().filter(status == value).label(value.lower()) for value in ("PENDING", "APPROVED", "REJECTED", "CANCELLED")),
        func.count().filter(status.not_in(("PENDING", "APPROVED", "REJECTED", "CANCELLED"))).label("other"),
        func.avg(elapsed).filter(valid_turnaround).label("average_decision_hours"),
        func.count().filter(valid_turnaround).label("turnaround_samples"),
        func.count().filter(~documents.c.submission_time_known).label("submission_time_missing"),
    )


def application_item(row: Any, company_codes: dict[UUID, str]) -> ApplicationItem:
    return ApplicationItem(**{
        field: row[field] for field in ApplicationItem.model_fields if field != "company_code"
    }, company_code=company_codes[row["company_id"]])


def detail_fields(snapshot: dict[str, Any], *, changes: dict[str, Any] | None = None) -> list[DetailField]:
    result = []
    for field, label in DETAIL_LABELS.items():
        if field not in snapshot or (changes is not None and snapshot.get(field) == changes.get(field)):
            continue
        value = snapshot[field]
        kind = "datetime" if field.endswith("_at") else "text"
        if value is not None and field.endswith("_minutes"):
            minutes = int(value)
            value = f"{minutes // 60}h {minutes % 60}m ({minutes} minutes)"
        elif value is not None:
            value = str(value).replace("_", " ") if field in ("overtime_type", "duration_type") else str(value)
        if changes is not None:
            previous = changes.get(field)
            previous_display = "Not recorded" if previous is None else str(previous)
            if previous is not None and field.endswith("_minutes"):
                minutes = int(previous)
                previous_display = f"{minutes // 60}h {minutes % 60}m ({minutes} minutes)"
            if field.endswith("_at"):
                if previous is not None:
                    previous_display = datetime.fromisoformat(str(previous)).astimezone(PH).strftime("%b %d, %Y %I:%M %p PHT")
                if value is not None:
                    value = datetime.fromisoformat(str(value)).astimezone(PH).strftime("%b %d, %Y %I:%M %p PHT")
            value = f"{previous_display} -> {value if value is not None else 'Not recorded'}"
            kind = "text"
        result.append(DetailField(label=label, value=value, kind=kind))
    return result
