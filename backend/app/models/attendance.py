"""Raw punch evidence and one calculated attendance row per employee/day."""

from datetime import date, datetime, time
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    JSON,
    String,
    Text,
    Time,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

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
        CheckConstraint("worked_seconds >= 0", name="daily_attendance_seconds_nonnegative"),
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
    worked_seconds: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    status: Mapped[str] = mapped_column(String(20))
    source: Mapped[str] = mapped_column(String(20))
    manual_override: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    adjustment_history: Mapped[list] = mapped_column(JSON().with_variant(JSONB(), "postgresql"), default=list, server_default=text("'[]'"))
    approved_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finalized_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    finalized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    remarks: Mapped[str | None] = mapped_column(Text)


class WorkSession(TimestampMixin, Base):
    __tablename__ = "work_sessions"
    __table_args__ = (
        CheckConstraint(
            "location IN ('Office','Work from Home','Client Site')",
            name="work_session_location_valid",
        ),
        CheckConstraint(
            "status IN ('Running','Completed','Auto-Closed')",
            name="work_session_status_valid",
        ),
        CheckConstraint("duration_minutes >= 0", name="work_session_duration_nonnegative"),
        CheckConstraint("duration_seconds >= 0", name="work_session_duration_seconds_nonnegative"),
        Index(
            "uq_work_sessions_one_running",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'Running'"),
            sqlite_where=text("status = 'Running'"),
        ),
        Index("ix_work_sessions_user_date", "user_id", "work_date"),
        Index("ix_work_sessions_employee_date", "employee_id", "work_date"),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    employee_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("employee_employment_details.id", ondelete="RESTRICT")
    )
    work_date: Mapped[date] = mapped_column(Date)
    location: Mapped[str] = mapped_column(String(40))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_minutes: Mapped[int] = mapped_column(Integer, server_default="0")
    duration_seconds: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    status: Mapped[str] = mapped_column(String(20))


class WorkSessionOtp(Base):
    __tablename__ = "work_session_otps"
    __table_args__ = (
        CheckConstraint("mode IN ('start','stop')", name="work_session_otp_mode_valid"),
        Index("ix_work_session_otps_user_mode", "user_id", "mode"),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    mode: Mapped[str] = mapped_column(String(10))
    location: Mapped[str | None] = mapped_column(String(40))
    otp_hash: Mapped[str] = mapped_column(String(128))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempt_count: Mapped[int] = mapped_column(Integer, server_default="0")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class AttendanceUploadLog(Base):
    """Audit trail of uploaded attendance Excel workbooks and summary metrics."""

    __tablename__ = "attendance_upload_logs"
    __table_args__ = (
        CheckConstraint(
            "total_employees_present >= 0",
            name="attendance_upload_present_nonnegative",
        ),
        CheckConstraint(
            "total_records_imported >= 0",
            name="attendance_upload_imported_nonnegative",
        ),
        Index("ix_attendance_upload_logs_attendance_date", "attendance_date"),
        Index("ix_attendance_upload_logs_uploaded_at", "uploaded_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    batch_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    total_employees_present: Mapped[int] = mapped_column(Integer, server_default="0")
    attendance_date: Mapped[date | None] = mapped_column(Date)
    attendance_dates: Mapped[list] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
        default=list,
        server_default=text("'[]'"),
    )
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    uploaded_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    upload_source: Mapped[str] = mapped_column(String(30), server_default="hr_portal")
    total_rows_scanned: Mapped[int] = mapped_column(Integer, server_default="0")
    total_records_imported: Mapped[int] = mapped_column(Integer, server_default="0")
    unmatched_count: Mapped[int] = mapped_column(Integer, server_default="0")


class AttendanceCorrectionRequest(TimestampMixin, Base):
    """Employee attendance correction request routed to the respective Project Manager."""

    __tablename__ = "attendance_correction_requests"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING','APPROVED','REJECTED','WITHDRAWN')",
            name="attendance_correction_status_valid",
        ),
        CheckConstraint(
            "requested_out_time > requested_in_time",
            name="attendance_correction_times_valid",
        ),
        Index(
            "ix_attendance_correction_employee_date",
            "employee_id",
            "request_date",
        ),
        Index(
            "ix_attendance_correction_approver_status",
            "approver_employee_id",
            "status",
        ),
        Index("ix_attendance_correction_status", "status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    employee_id: Mapped[UUID] = mapped_column(
        ForeignKey("employee_employment_details.id", ondelete="RESTRICT"),
        nullable=False,
    )
    requested_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    project_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("projects.id", ondelete="SET NULL")
    )
    approver_employee_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("employee_employment_details.id", ondelete="SET NULL")
    )
    approver_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    request_date: Mapped[date] = mapped_column(Date, nullable=False)
    requested_in_time: Mapped[time] = mapped_column(Time, nullable=False)
    requested_out_time: Mapped[time] = mapped_column(Time, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default="PENDING"
    )
    review_remarks: Mapped[str | None] = mapped_column(Text)
    reviewed_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
