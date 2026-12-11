from datetime import date, datetime
from uuid import UUID

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, String, Text, func, text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class EarlyOutIncentiveApplicationModel(Base):
    __tablename__ = "early_out_incentive_applications"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING', 'APPROVED', 'REJECTED', 'CANCELLED')",
            name="ck_early_out_incentive_status",
        ),
        CheckConstraint(
            "late_minutes >= 0 AND undertime_minutes >= 0 AND late_minutes + undertime_minutes > 0",
            name="ck_early_out_incentive_minutes",
        ),
        CheckConstraint(
            "approved_minutes IS NULL OR approved_minutes = late_minutes + undertime_minutes",
            name="ck_early_out_incentive_approved_minutes",
        ),
        CheckConstraint(
            "length(btrim(job_order_reference)) > 0 AND length(btrim(accomplishment_remarks)) > 0",
            name="ck_early_out_incentive_details",
        ),
        Index(
            "uq_early_out_incentive_open_attendance",
            "attendance_record_id",
            unique=True,
            postgresql_where=text("is_active AND status IN ('PENDING', 'APPROVED')"),
        ),
        Index("ix_early_out_incentive_employee_date", "employee_id", "work_date"),
        {"schema": "attendance"},
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    application_no: Mapped[str] = mapped_column(String(50), nullable=False, unique=True)
    employee_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("hr.employees.id"), nullable=False)
    attendance_record_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("attendance.attendance_records.id", ondelete="CASCADE"),
        nullable=False,
    )
    work_date: Mapped[date] = mapped_column(Date, nullable=False)
    late_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    undertime_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    approved_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    job_order_reference: Mapped[str] = mapped_column(String(100), nullable=False)
    accomplishment_remarks: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'PENDING'"))
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    approved_by_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    updated_by: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now(),
    )
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
