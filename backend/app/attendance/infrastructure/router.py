"""Attendance API: aggregates the feature routers under the /attendance prefix."""
from fastapi import APIRouter

from app.attendance.infrastructure.attendance_dashboard_router import router as attendance_dashboard_router
from app.attendance.infrastructure.attendance_review_router import router as attendance_review_router
from app.attendance.infrastructure.approval_routing_router import router as approval_routing_router
from app.attendance.infrastructure.attendance_merge_router import router as attendance_merge_router
from app.attendance.infrastructure.attendance_report_router import router as attendance_report_router
from app.attendance.infrastructure.authorized_location_router import router as authorized_location_router
from app.attendance.infrastructure.clock_router import router as clock_router
from app.attendance.infrastructure.device_challenge_router import router as device_challenge_router
from app.attendance.infrastructure.overtime_router import router as overtime_router
from app.attendance.infrastructure.offline_router import router as offline_router
from app.attendance.infrastructure.correction_router import router as correction_router
from app.attendance.infrastructure.kiosk_router import router as kiosk_router
from app.attendance.infrastructure.tardiness_review_router import router as tardiness_review_router
from app.attendance.infrastructure.notice_template_router import router as notice_template_router
from app.attendance.infrastructure.notice_router import router as notice_router
from app.attendance.infrastructure.absence_alert_router import router as absence_alert_router
from app.attendance.infrastructure.absence_push_router import router as absence_push_router

router = APIRouter(prefix="/attendance", tags=["Attendance"])

for feature_router in (
    kiosk_router,
    clock_router,
    correction_router,
    offline_router,
    device_challenge_router,
    overtime_router,
    attendance_review_router,
    approval_routing_router,
    attendance_merge_router,
    attendance_report_router,
    authorized_location_router,
    attendance_dashboard_router,
    tardiness_review_router,
    notice_template_router,
    notice_router,
    absence_alert_router,
    absence_push_router,
):
    router.include_router(feature_router)
