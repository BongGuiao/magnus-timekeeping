from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from elasticsearch import AsyncElasticsearch
from app.core.config import settings
from app.core.request_logging import RequestLoggingMiddleware, configure_audit_logger
from app.core.exception_handlers import register_exception_handlers
from app.core.mobile_features import router as mobile_features_router
from app.core.mobile_update import router as mobile_update_router
from app.auth.infrastructure.router import router as auth_router
from app.audit.infrastructure.attendance_router import router as attendance_audit_router
from app.audit.infrastructure.application_router import router as application_audit_router
from app.audit.infrastructure.offline_router import router as offline_audit_router
from app.audit.application_context import ApplicationAuditActorMiddleware, install_application_audit_context
from app.core.database import engine
from app.backup.router import router as backup_router
from app.enrollment.infrastructure.router import router as enrollment_router
from app.attendance.infrastructure.router import router as attendance_router
from app.attendance.infrastructure.official_business_router import router as official_business_router
from app.attendance.infrastructure.incentive_router import router as incentive_router
from app.filemaintenance.companies.infrastructure.router import router as companies_router
from app.filemaintenance.org_unit.infrastructure.router import router as org_units_router
from app.filemaintenance.operational_groups.infrastructure.router import router as operational_groups_router
from app.filemaintenance.holidays.calendar.infrastructure.router import router as holiday_calendars_router
from app.filemaintenance.holidays.holiday.infrastructure.router import router as holidays_router
from app.filemaintenance.announcements.infrastructure.router import router as announcements_router
from app.filemaintenance.leaves.infrastructure.router import router as leave_types_router
from app.filemaintenance.leaves.infrastructure.leave_matrix_router import router as leave_matrix_router
from app.filemaintenance.leaves.infrastructure.leave_records_router import (
    applications_router as leave_applications_router,
    entitlements_router as employee_entitlements_router,
    ledger_router as leave_ledger_router,
)
from app.filemaintenance.location.infrastructure.router import router as locations_router
from app.filemaintenance.geofences.infrastructure.router import router as geofences_router
from app.filemaintenance.employees.infrastructure.router import router as employees_router
from app.filemaintenance.employees.infrastructure.related_router import assignments_router, skills_router
from app.filemaintenance.devices.infrastructure.router import router as devices_router
from app.filemaintenance.payroll_groups.infrastructure.router import router as payroll_groups_router
from app.filemaintenance.payroll_cutoffs.infrastructure.router import (
    acknowledgement_router as payroll_cutoff_acknowledgements_router,
    router as payroll_cutoffs_router,
)
from app.payroll.infrastructure.router import (
    payroll_employee_router,
    payroll_manage_router,
    payroll_system_parameters_router,
)
from app.payroll.infrastructure.statutory_schedule_router import router as statutory_schedules_router
from app.payroll.infrastructure.benefit_router import router as payroll_benefits_router
from app.payroll.infrastructure.loan_router import router as payroll_loans_router
from app.payroll.infrastructure.off_cycle_router import router as payroll_off_cycle_router
from app.payroll.infrastructure.tax_certificate_report_router import router as payroll_tax_certificate_report_router
from app.payroll.infrastructure.monthly_contribution_report_router import router as payroll_monthly_contribution_report_router
from app.payroll.infrastructure.hr_analytics_router import router as hr_analytics_router
from app.filemaintenance.roles.infrastructure.router import router as user_roles_router
from app.filemaintenance.roles.infrastructure.role_catalog_router import router as roles_router
from app.filemaintenance.schedule.infrastructure.router import router as schedule_templates_router
from app.filemaintenance.schedule.infrastructure.employee_schedule_assignment_router import (
    router as employee_schedule_assignments_router,
)
from app.filemaintenance.schedule.infrastructure.rest_day_pattern_router import (
    router as rest_day_patterns_router,
)
from app.filemaintenance.schedule.infrastructure.schedule_upload_router import (
    my_schedule_router as my_schedule_assignments_router,
    router as schedule_uploads_router,
)
from app.filemaintenance.schedule.infrastructure.emergency_schedule_router import (
    router as emergency_schedule_requests_router,
)
from app.psgc.infrastructure.router import router as psgc_router

@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_audit_logger(settings.REQUEST_LOG_DIRECTORY)
    audit_es_client = (
        AsyncElasticsearch(
            settings.ELASTICSEARCH_URL,
            request_timeout=3,
            max_retries=1,
            retry_on_timeout=False,
        )
        if settings.ELASTICSEARCH_URL
        else None
    )
    app.state.audit_es_client = audit_es_client
    try:
        yield
    finally:
        if audit_es_client is not None:
            await audit_es_client.close()

app = FastAPI(
    title="Magnus Time Keeping",
    lifespan=lifespan,
    # Configure root path if Nginx serves the API under a prefix (e.g. /api/v1)
    # root_path="/api/v1" 
)

install_application_audit_context(engine.sync_engine)
app.add_middleware(ApplicationAuditActorMiddleware)

# CORS configuration for Nginx reverse proxy setups
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Adjust for production origins
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"] if settings.REQUEST_LOGGING_ENABLED else [],
)

if settings.REQUEST_LOGGING_ENABLED:
    app.add_middleware(
        RequestLoggingMiddleware,
        log_directory=settings.REQUEST_LOG_DIRECTORY,
    )

app.include_router(auth_router)
app.include_router(mobile_update_router)
app.include_router(mobile_features_router)
app.include_router(backup_router)
app.include_router(enrollment_router)
app.include_router(official_business_router)
app.include_router(incentive_router)
app.include_router(attendance_router)
app.include_router(companies_router)
app.include_router(org_units_router)
app.include_router(operational_groups_router)
app.include_router(holiday_calendars_router)
app.include_router(holidays_router)
app.include_router(announcements_router)
app.include_router(leave_types_router)
app.include_router(leave_matrix_router)
app.include_router(employee_entitlements_router)
app.include_router(leave_applications_router)
app.include_router(leave_ledger_router)
app.include_router(locations_router)
app.include_router(geofences_router)
app.include_router(employees_router)
app.include_router(assignments_router)
app.include_router(skills_router)
app.include_router(devices_router)
app.include_router(payroll_groups_router)
app.include_router(payroll_cutoffs_router)
app.include_router(payroll_cutoff_acknowledgements_router)
app.include_router(payroll_manage_router)
app.include_router(payroll_system_parameters_router)
app.include_router(payroll_employee_router)
app.include_router(statutory_schedules_router)
app.include_router(payroll_benefits_router)
app.include_router(payroll_loans_router)
app.include_router(payroll_off_cycle_router)
app.include_router(payroll_tax_certificate_report_router)
app.include_router(payroll_monthly_contribution_report_router)
app.include_router(hr_analytics_router)
app.include_router(user_roles_router)
app.include_router(roles_router)
app.include_router(schedule_templates_router)
app.include_router(rest_day_patterns_router)
app.include_router(employee_schedule_assignments_router)
app.include_router(schedule_uploads_router)
app.include_router(my_schedule_assignments_router)
app.include_router(emergency_schedule_requests_router)
app.include_router(psgc_router)
app.include_router(attendance_audit_router)
app.include_router(application_audit_router)
app.include_router(offline_audit_router)
register_exception_handlers(app)