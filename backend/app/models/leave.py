"""Database-backed leave policies, balances, applications, and approval snapshots."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from app.database.base import Base

JSON_DOCUMENT = JSON().with_variant(JSONB(), "postgresql")


class LeavePolicy(Base):
    __tablename__ = "leave_policies"
    __table_args__ = (
        UniqueConstraint(
            "name", "financial_year", "version", name="uq_leave_policy_version"
        ),
        Index(
            "ix_leave_policy_effective",
            "financial_year",
            "status",
            "effective_from",
            "effective_to",
        ),
    )
    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    financial_year: Mapped[str] = mapped_column(String(9), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="DRAFT")
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date] = mapped_column(Date, nullable=False)
    rules: Mapped[list] = mapped_column(JSON_DOCUMENT, nullable=False, default=list)
    created_by_user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LeaveBalance(Base):
    __tablename__ = "employee_leave_balances"
    __table_args__ = (
        UniqueConstraint(
            "employee_id",
            "policy_id",
            "leave_type",
            name="uq_leave_balance_employee_policy_type",
        ),
        Index("ix_leave_balance_employee", "employee_id"),
    )
    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    employee_id: Mapped[UUID] = mapped_column(
        ForeignKey("employee_employment_details.id", ondelete="RESTRICT"),
        nullable=False,
    )
    policy_id: Mapped[UUID] = mapped_column(
        ForeignKey("leave_policies.id", ondelete="RESTRICT"), nullable=False
    )
    leave_type: Mapped[str] = mapped_column(String(50), nullable=False)
    opening: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False, default=0)
    accrued: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False, default=0)
    used: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False, default=0)
    pending: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False, default=0)
    adjustments: Mapped[Decimal] = mapped_column(
        Numeric(8, 2), nullable=False, default=0
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class LeaveApplication(Base):
    __tablename__ = "leave_applications"
    __table_args__ = (
        CheckConstraint("chargeable_days > 0", name="ck_leave_days_positive"),
        Index("ix_leave_app_employee_dates", "employee_id", "start_date", "end_date"),
        Index("ix_leave_app_status_created", "status", "created_at"),
    )
    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    employee_id: Mapped[UUID] = mapped_column(
        ForeignKey("employee_employment_details.id", ondelete="RESTRICT"),
        nullable=False,
    )
    policy_id: Mapped[UUID] = mapped_column(
        ForeignKey("leave_policies.id", ondelete="RESTRICT"), nullable=False
    )
    leave_type: Mapped[str] = mapped_column(String(50), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    half_day_period: Mapped[str | None] = mapped_column(String(20))
    chargeable_days: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="PENDING")
    approval_chain: Mapped[list] = mapped_column(
        JSON_DOCUMENT, nullable=False, default=list
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rejection_remarks: Mapped[str | None] = mapped_column(Text)
    expired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LeaveTransaction(Base):
    __tablename__ = "leave_balance_transactions"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_leave_transaction_idempotency"),
        Index("ix_leave_tx_employee_created", "employee_id", "created_at"),
    )
    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    employee_id: Mapped[UUID] = mapped_column(
        ForeignKey("employee_employment_details.id", ondelete="RESTRICT"),
        nullable=False,
    )
    balance_id: Mapped[UUID] = mapped_column(
        ForeignKey("employee_leave_balances.id", ondelete="RESTRICT"), nullable=False
    )
    application_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("leave_applications.id", ondelete="SET NULL")
    )
    transaction_type: Mapped[str] = mapped_column(String(30), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False)
    remarks: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(String(180), nullable=False)
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class LeaveWorkflowLevel(Base):
    __tablename__ = "leave_workflow_levels"
    __table_args__ = (
        UniqueConstraint(
            "sequence", "effective_from", name="uq_leave_workflow_sequence_effective"
        ),
        Index("ix_leave_workflow_active", "enabled", "effective_from", "effective_to"),
    )
    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    approver_type: Mapped[str] = mapped_column(String(30), nullable=False)
    manager_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    mandatory: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date)


class LeaveStatusHistory(Base):
    __tablename__ = "leave_application_status_history"
    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    application_id: Mapped[UUID] = mapped_column(
        ForeignKey("leave_applications.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    actor_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    remarks: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class WfhApplication(Base):
    """WFH approvals are separate from leave balances but share workflow snapshots."""

    __tablename__ = "wfh_applications"
    __table_args__ = (
        CheckConstraint("end_date >= start_date", name="wfh_dates_valid"),
        CheckConstraint(
            "request_period IN ('FULL_DAY', 'FIRST_HALF', 'SECOND_HALF')",
            name="wfh_request_period_valid",
        ),
        CheckConstraint(
            "request_period = 'FULL_DAY' OR start_date = end_date",
            name="wfh_half_day_single_date",
        ),
        Index("ix_wfh_app_employee_dates", "employee_id", "start_date", "end_date"),
        Index("ix_wfh_app_status_created", "status", "created_at"),
    )
    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    employee_id: Mapped[UUID] = mapped_column(
        ForeignKey("employee_employment_details.id", ondelete="RESTRICT"),
        nullable=False,
    )
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    request_period: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="PENDING")
    approval_chain: Mapped[list] = mapped_column(
        JSON_DOCUMENT, nullable=False, default=list
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WfhStatusHistory(Base):
    __tablename__ = "wfh_application_status_history"
    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    application_id: Mapped[UUID] = mapped_column(
        ForeignKey("wfh_applications.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    actor_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    remarks: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class WfhAttendance(Base):
    """Approved WFH date record; punches and daily aggregates stay intact."""

    __tablename__ = "wfh_attendance"
    __table_args__ = (
        UniqueConstraint(
            "employee_id", "work_date", name="uq_wfh_attendance_employee_date"
        ),
        UniqueConstraint(
            "application_id", "work_date", name="uq_wfh_attendance_application_date"
        ),
        CheckConstraint(
            "request_period IN ('FULL_DAY', 'FIRST_HALF', 'SECOND_HALF')",
            name="wfh_attendance_period_valid",
        ),
        Index("ix_wfh_attendance_work_date", "work_date"),
    )
    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    employee_id: Mapped[UUID] = mapped_column(
        ForeignKey("employee_employment_details.id", ondelete="RESTRICT"),
        nullable=False,
    )
    application_id: Mapped[UUID] = mapped_column(
        ForeignKey("wfh_applications.id", ondelete="RESTRICT"), nullable=False
    )
    work_date: Mapped[date] = mapped_column(Date, nullable=False)
    request_period: Mapped[str] = mapped_column(String(20), nullable=False)
    approved_by_user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    approved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    remarks: Mapped[str | None] = mapped_column(Text)
