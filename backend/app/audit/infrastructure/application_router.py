from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import String, cast, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.selectable import CTE

from app.audit.application_analytics import (
    ApplicationAnalyticsResult, ApplicationCategory, ApplicationDetail, ApplicationHistoryEvent,
    ApplicationSummary, ApplicationSort, CategoryTotal, DetailField, MonthBasis, SPECS, SPEC_BY_RESOURCE,
    _employee_name, application_documents, application_item, detail_fields,
    month_window, monthly_applications, summary_columns,
)
from app.audit.infrastructure.application_models import ApplicationAuditEventModel
from app.audit.infrastructure.attendance_router import AuditorAccess, require_auditor
from app.audit.reporting import SortDirection, audit_csv_response, philippine_time
from app.auth.infrastructure.db_model import UserModel
from app.core.generics.mapper import ResponseEnvelope
from app.core.generics.uow import GenUnitOfWork, get_unit_of_work
from app.filemaintenance.employees.infrastructure.db_model import EmployeeModel

router = APIRouter(prefix="/attendance/audit/applications", tags=["Application Audit"])


async def _session_ready(session: AsyncSession) -> None:
    if await session.scalar(text("SELECT to_regclass('core.application_audit_events')")) is None:
        raise HTTPException(503, "Application audit is not configured. Apply the application audit SQL before using this page.")


def _search_filters(documents, employee_code: str | None, reviewer_code: str | None, company_ids: list[UUID]):
    conditions = []
    if employee_code is not None:
        if not employee_code.strip():
            raise HTTPException(422, "Enter an employee code or leave the filter empty.")
        conditions.append(documents.c.employee_code == employee_code.strip())
    if reviewer_code is not None:
        if not reviewer_code.strip():
            raise HTTPException(422, "Enter a reviewer employee code or leave the filter empty.")
        events = ApplicationAuditEventModel.__table__
        users = UserModel.__table__
        employees = EmployeeModel.__table__
        from app.auth.infrastructure.approval_routing_model import ApprovalRouteModel
        routes = ApprovalRouteModel.__table__
        matching_user_ids = select(users.c.id).join(employees, employees.c.id == users.c.employee_id).where(
            employees.c.employee_no == reviewer_code.strip(),
        )
        recorded_actor = select(events.c.id).where(
            events.c.resource_type == documents.c.resource_type, events.c.resource_id == documents.c.id,
            events.c.company_id.in_(company_ids),
            (events.c.actor_code == reviewer_code.strip()) | events.c.actor_id.in_(matching_user_ids),
            events.c.action.in_(("APPROVED", "REJECTED", "RETURNED")),
        ).exists()
        snapshot = documents.c.snapshot
        explicit_reviewer = func.coalesce(snapshot["approved_by_id"].astext, snapshot["reviewed_by"].astext)
        assigned_reviewer = select(routes.c.id).join(
            employees, employees.c.id == routes.c.approver_employee_id,
        ).where(
            routes.c.resource_type == documents.c.resource_type, routes.c.resource_id == documents.c.id,
            routes.c.is_current.is_(True), employees.c.employee_no == reviewer_code.strip(),
        ).exists()
        conditions.append(recorded_actor | assigned_reviewer | explicit_reviewer.in_(
            select(cast(users.c.id, String)).where(users.c.id.in_(matching_user_ids)),
        ))
    return conditions


def _application_queries(
    month: str, category: ApplicationCategory, basis: MonthBasis, employee_code: str | None,
    reviewer_code: str | None, application_status: str | None, access: AuditorAccess,
) -> tuple[CTE, CTE]:
    try:
        month_window(month)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    company_ids = [company.id for company in access.companies]
    documents = application_documents(company_ids, category, month, basis)
    monthly = monthly_applications(documents, month, basis, company_ids)
    filtered_month = select(monthly).where(*_search_filters(monthly, employee_code, reviewer_code, company_ids)).cte("searched_month")
    listing = select(filtered_month)
    if application_status:
        listing = listing.where(filtered_month.c.status == application_status)
    return filtered_month, listing.cte("application_listing")


def _application_order(listing: CTE, sort_by: ApplicationSort, direction: SortDirection):
    column = func.coalesce(listing.c.assigned_reviewer, listing.c.decision_by) if sort_by == ApplicationSort.REVIEWER else listing.c[sort_by.value]
    if sort_by in (ApplicationSort.EMPLOYEE, ApplicationSort.REFERENCE, ApplicationSort.STATUS, ApplicationSort.REVIEWER):
        column = func.lower(column)
    primary = column.desc() if direction == SortDirection.DESC else column.asc()
    return primary.nulls_last(), listing.c.resource_type, listing.c.id


async def _category_totals(
    session: AsyncSession, filtered_month: CTE, category: ApplicationCategory,
) -> list[CategoryTotal]:
    groups = (await session.execute(select(
        filtered_month.c.category, filtered_month.c.category_label.label("label"),
        *summary_columns(filtered_month)[:6],
    ).group_by(filtered_month.c.category, filtered_month.c.category_label))).mappings().all()
    totals = {row["category"]: CategoryTotal(**row) for row in groups}
    return [
        totals.get(spec.category.value, CategoryTotal(
            category=spec.category.value, label=spec.label, total=0, pending=0, approved=0, rejected=0, cancelled=0, other=0,
        )) for spec in SPECS if category == ApplicationCategory.ALL or category == spec.category
    ]


@router.get("", response_model=ResponseEnvelope[ApplicationAnalyticsResult])
async def application_analytics(
    month: str,
    category: ApplicationCategory = ApplicationCategory.ALL,
    basis: MonthBasis = MonthBasis.SUBMISSION,
    employee_code: Annotated[str | None, Query(max_length=30)] = None,
    reviewer_code: Annotated[str | None, Query(max_length=30)] = None,
    application_status: Annotated[str | None, Query(regex="^(PENDING|APPROVED|REJECTED|CANCELLED|ARCHIVED|DELETED)$")] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
    access: AuditorAccess = Depends(require_auditor),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
    sort_by: ApplicationSort = ApplicationSort.FILED,
    sort_direction: SortDirection = SortDirection.DESC,
):
    filtered_month, listing = _application_queries(
        month, category, basis, employee_code, reviewer_code, application_status, access,
    )
    async with uow as active:
        session = active.session
        if session is None:
            raise RuntimeError("UnitOfWork session is not active.")
        await _session_ready(session)
        summary_row = (await session.execute(select(*summary_columns(filtered_month)))).mappings().one()
        summary = ApplicationSummary(**summary_row)
        categories = await _category_totals(session, filtered_month, category)
        filtered_count = await session.scalar(select(func.count()).select_from(listing))
        rows = (await session.execute(select(listing).order_by(
            *_application_order(listing, sort_by, sort_direction),
        ).offset((page - 1) * page_size).limit(page_size))).mappings().all()
    codes = {company.id: company.company_code for company in access.companies}
    return ResponseEnvelope(status="success", data=ApplicationAnalyticsResult(
        month=month, basis=basis, companies=[company.company_code for company in access.companies],
        summary=summary, categories=categories, items=[application_item(row, codes) for row in rows],
        filtered_count=filtered_count, page=page, page_size=page_size,
    ))


@router.get("/export")
async def export_applications(
    month: str,
    category: ApplicationCategory = ApplicationCategory.ALL,
    basis: MonthBasis = MonthBasis.SUBMISSION,
    employee_code: Annotated[str | None, Query(max_length=30)] = None,
    reviewer_code: Annotated[str | None, Query(max_length=30)] = None,
    application_status: Annotated[str | None, Query(regex="^(PENDING|APPROVED|REJECTED|CANCELLED|ARCHIVED|DELETED)$")] = None,
    access: AuditorAccess = Depends(require_auditor),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
    sort_by: ApplicationSort = ApplicationSort.FILED,
    sort_direction: SortDirection = SortDirection.DESC,
):
    _, listing = _application_queries(month, category, basis, employee_code, reviewer_code, application_status, access)
    async with uow as active:
        if active.session is None:
            raise RuntimeError("UnitOfWork session is not active.")
        await _session_ready(active.session)
        fields = (
            "company_id", "employee_code", "employee_name", "category_label", "reference",
            "work_from", "work_to", "created_at", "submitted_at", "submission_time_known",
            "status", "status_recorded_at", "assigned_reviewer", "decision_by", "decision_at", "reason",
        )
        rows = (await active.session.execute(select(*(listing.c[field] for field in fields)).order_by(
            *_application_order(listing, sort_by, sort_direction),
        ))).mappings().all()
    codes = {company.id: company.company_code for company in access.companies}
    return audit_csv_response(
        ("Report month", "Month basis", "Company", "Employee code", "Employee", "Category", "Reference",
         "Work from", "Work to", "Created (PHT)", "Submitted (PHT)", "Submission time known",
         "Recorded status", "Status recorded (PHT)", "Assigned reviewer", "Decision by", "Decision time (PHT)", "Reason"),
        (
            (month, basis.value, codes[row["company_id"]], row["employee_code"], row["employee_name"],
             row["category_label"], row["reference"], row["work_from"], row["work_to"],
             philippine_time(row["created_at"]), philippine_time(row["submitted_at"]), row["submission_time_known"],
             row["status"], philippine_time(row["status_recorded_at"]), row["assigned_reviewer"], row["decision_by"],
             philippine_time(row["decision_at"]), row["reason"])
            for row in rows
        ),
        f"application-audit-{month}.csv",
    )


@router.get("/categories/export")
async def export_application_categories(
    month: str,
    category: ApplicationCategory = ApplicationCategory.ALL,
    basis: MonthBasis = MonthBasis.SUBMISSION,
    employee_code: Annotated[str | None, Query(max_length=30)] = None,
    reviewer_code: Annotated[str | None, Query(max_length=30)] = None,
    access: AuditorAccess = Depends(require_auditor),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
):
    filtered_month, _ = _application_queries(month, category, basis, employee_code, reviewer_code, None, access)
    async with uow as active:
        if active.session is None:
            raise RuntimeError("UnitOfWork session is not active.")
        await _session_ready(active.session)
        categories = await _category_totals(active.session, filtered_month, category)
    return audit_csv_response(
        ("Report month", "Month basis", "Company scope", "Employee filter", "Reviewer filter",
         "Category", "Applications", "Pending", "Approved", "Rejected", "Cancelled", "Other"),
        (
            (month, basis.value, "; ".join(company.company_code for company in access.companies),
             employee_code.strip() if employee_code else "", reviewer_code.strip() if reviewer_code else "",
             row.label, row.total, row.pending, row.approved, row.rejected, row.cancelled, row.other)
            for row in categories
        ),
        f"application-audit-categories-{month}.csv",
    )


@router.get("/{resource_type}/{application_id}", response_model=ResponseEnvelope[ApplicationDetail])
async def application_detail(
    resource_type: str, application_id: UUID,
    access: AuditorAccess = Depends(require_auditor),
    uow: GenUnitOfWork = Depends(get_unit_of_work),
):
    spec = SPEC_BY_RESOURCE.get(resource_type)
    if spec is None:
        raise HTTPException(404, "Application was not found in your authorized audit scope.")
    company_ids = [company.id for company in access.companies]
    documents = application_documents(company_ids, spec.category)
    async with uow as active:
        session = active.session
        if session is None:
            raise RuntimeError("UnitOfWork session is not active.")
        await _session_ready(session)
        row = (await session.execute(select(documents).where(
            documents.c.resource_type == resource_type, documents.c.id == application_id,
        ))).mappings().one_or_none()
        if row is None:
            raise HTTPException(404, "Application was not found in your authorized audit scope.")
        events = (await session.scalars(select(ApplicationAuditEventModel).where(
            ApplicationAuditEventModel.resource_type == resource_type,
            ApplicationAuditEventModel.resource_id == application_id,
            ApplicationAuditEventModel.company_id.in_(company_ids),
        ).order_by(ApplicationAuditEventModel.occurred_at, ApplicationAuditEventModel.id).limit(501))).all()
        if len(events) > 500:
            raise HTTPException(422, "This application has too many history events to display. Contact your administrator.")
        snapshot = row["snapshot"]
        fields = detail_fields(snapshot)
        if snapshot.get("leave_type_id"):
            from app.filemaintenance.leaves.infrastructure.db_model import LeaveTypeModel
            leave_type = (await session.execute(select(LeaveTypeModel.leave_code, LeaveTypeModel.leave_name).where(
                LeaveTypeModel.id == UUID(snapshot["leave_type_id"]), LeaveTypeModel.company_id == row["company_id"],
            ))).one_or_none()
            if leave_type:
                fields = [field for field in fields if field.label != "Leave type reference"]
                fields.append(DetailField(label="Leave type (current catalogue)", value=f"{leave_type.leave_code} - {leave_type.leave_name}"))
        if snapshot.get("schedule_template_id"):
            from app.filemaintenance.schedule.infrastructure.db_model import ScheduleTemplateModel
            template = (await session.execute(select(ScheduleTemplateModel.schedule_code, ScheduleTemplateModel.schedule_name).where(
                ScheduleTemplateModel.id == UUID(snapshot["schedule_template_id"]),
                ScheduleTemplateModel.company_id == row["company_id"],
            ))).one_or_none()
            if template:
                fields = [field for field in fields if field.label != "Schedule template reference"]
                fields.append(DetailField(label="Schedule template (current catalogue)", value=f"{template.schedule_code} - {template.schedule_name}"))
        creator_id = snapshot.get(spec.creator_field) if spec.creator_field else None
        creator = None
        if creator_id is not None:
            users = UserModel.__table__
            employees = EmployeeModel.__table__
            creator = await session.scalar(select(func.coalesce(_employee_name(employees), users.c.username)).select_from(
                users.outerjoin(employees, employees.c.id == users.c.employee_id),
            ).where(users.c.id == UUID(str(creator_id))))
        if events and events[0].action in ("CREATED", "SUBMITTED") and not events[0].before_values:
            creator = events[0].actor_name or creator
        outside_history = await session.scalar(select(select(ApplicationAuditEventModel.id).where(
            ApplicationAuditEventModel.resource_type == resource_type,
            ApplicationAuditEventModel.resource_id == application_id,
            ApplicationAuditEventModel.company_id.is_(None) | ApplicationAuditEventModel.company_id.not_in(company_ids),
        ).exists()))
    history = []
    for event in events:
        before, after = event.before_values, event.after_values
        reason_fields = (
            ("return_reason", "review_notes", "review_remarks") if event.action == "RETURNED"
            else ("rejection_reason", "review_notes", "review_remarks") if event.action == "REJECTED"
            else ("review_notes", "review_remarks") if event.action == "APPROVED"
            else ("reason", "purpose", "accomplishment_remarks", "correction_reason")
        )
        history.append(ApplicationHistoryEvent(
            id=event.id, action=event.action, at=event.occurred_at, actor=event.actor_name, actor_code=event.actor_code,
            previous_status=before.get(spec.status_field), status=after.get(spec.status_field),
            reason=next((after[field] for field in reason_fields if after.get(field)), None),
            changes=detail_fields(after, changes=before) if event.action == "EDITED" else [],
        ))
    return ResponseEnvelope(status="success", data=ApplicationDetail(
        application=application_item(row, {company.id: company.company_code for company in access.companies}),
        created_by=creator, fields=fields,
        review_remarks=next((snapshot[field] for field in ("return_reason", "rejection_reason", "review_notes", "review_remarks")
                            if snapshot.get(field)), None),
        events=history,
        history_complete=bool(events and events[0].action in ("CREATED", "SUBMITTED")
                              and not events[0].before_values and not outside_history),
    ))
