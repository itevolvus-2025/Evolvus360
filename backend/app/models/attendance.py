"""Raw punch evidence and one calculated attendance row per employee/day."""

from datetime import date, datetime
from uuid import UUID

from sqlalchemy import BigInteger, Boolean, CheckConstraint, Date, DateTime, ForeignKey, Identity, Index, Integer, JSON, String, Text, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.mixins import TimestampMixin


class AttendancePunch(TimestampMixin, Base):
    __tablename__ = "attendance_punches"
    __table_args__ = (
        CheckConstraint("source IN ('biometric','manual','web','mobile')", name="attendance_punch_source"),
        CheckConstraint("punch_type IS NULL OR punch_type IN ('IN','OUT')", name="attendance_punch_type"),
        CheckConstraint("source != 'biometric' OR source_event_id IS NOT NULL", name="biometric_punch_event_id_required"),
        UniqueConstraint("source", "source_event_id", name="uq_attendance_punch_source_event"),
        Index("ix_attendance_punch_employee_time", "employee_id", "punched_at"),
        Index("ix_attendance_punch_batch", "import_batch_id"),
    )
    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer(), "sqlite"),
        Identity(),
        primary_key=True,
    )
    employee_id: Mapped[UUID] = mapped_column(ForeignKey("employee_employment_details.id", ondelete="RESTRICT"))
    biometric_employee_code: Mapped[str] = mapped_column(String(100))
    punched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    punch_type: Mapped[str | None] = mapped_column(String(10))
    source: Mapped[str] = mapped_column(String(20))
    source_event_id: Mapped[str | None] = mapped_column(String(200))
    import_batch_id: Mapped[UUID | None]
    created_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class DailyAttendance(TimestampMixin, Base):
    __tablename__ = "daily_attendance"
    __table_args__ = (
        CheckConstraint("worked_minutes >= 0", name="daily_attendance_minutes_nonnegative"),
        CheckConstraint("last_out IS NULL OR first_in IS NULL OR last_out >= first_in", name="daily_attendance_times_valid"),
        CheckConstraint("status IN ('present','absent','half_day','late','on_leave','holiday','week_off','incomplete')", name="daily_attendance_status"),
        CheckConstraint("source IN ('biometric','manual','work_session','combined')", name="daily_attendance_source"),
        UniqueConstraint("employee_id", "work_date", name="uq_daily_attendance_employee_date"),
        Index("ix_daily_attendance_work_date", "work_date"),
    )
    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer(), "sqlite"),
        Identity(),
        primary_key=True,
    )
    employee_id: Mapped[UUID] = mapped_column(ForeignKey("employee_employment_details.id", ondelete="RESTRICT"))
    work_date: Mapped[date] = mapped_column(Date)
    first_in: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_out: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    worked_minutes: Mapped[int] = mapped_column(Integer, server_default="0")
    status: Mapped[str] = mapped_column(String(20))
    source: Mapped[str] = mapped_column(String(20))
    manual_override: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    adjustment_history: Mapped[list] = mapped_column(JSON().with_variant(JSONB(), "postgresql"), default=list, server_default=text("'[]'"))
    approved_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    remarks: Mapped[str | None] = mapped_column(Text)
