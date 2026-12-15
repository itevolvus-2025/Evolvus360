"""Policy-versioned employee leave records."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.hrms import JSON_DOCUMENT, _id


class LeavePolicy(Base):
    __tablename__ = "leave_policies"
    __table_args__ = (
        UniqueConstraint(
            "financial_year_start", "version", name="uq_leave_policy_year_version"
        ),
    )
    id: Mapped[UUID] = _id()
    financial_year_start: Mapped[date] = mapped_column(Date, nullable=False)
    financial_year_end: Mapped[date] = mapped_column(Date, nullable=False)
    version: Mapped[int] = mapped_column(nullable=False, default=1)
    effective_date: Mapped[date] = mapped_column(Date, nullable=False)
    active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    leave_types: Mapped[list] = mapped_column(
        JSON_DOCUMENT, nullable=False, default=lambda: ["CL", "PL"]
    )
    cl_annual_entitlement: Mapped[Decimal] = mapped_column(
        Numeric(7, 2), nullable=False, default=8
    )
    cl_eligibility_months: Mapped[int] = mapped_column(
        nullable=False, default=3, server_default=text("3")
    )
    sl_annual_entitlement: Mapped[Decimal] = mapped_column(
        Numeric(7, 2), nullable=False, default=0, server_default="0"
    )
    pl_eligibility_months: Mapped[int] = mapped_column(nullable=False, default=11)
    pl_working_days_per_credit: Mapped[int] = mapped_column(nullable=False, default=20)
    max_continuous_days: Mapped[Decimal | None] = mapped_column(Numeric(7, 2))
    advance_notice_days: Mapped[int | None] = mapped_column()
    post_facto_deadline_days: Mapped[int | None] = mapped_column()
    cl_carry_forward: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    pl_carry_forward_days: Mapped[Decimal | None] = mapped_column(Numeric(7, 2))
    encashment_allowed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    encashment_approval_required: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    lop_allowance_days: Mapped[Decimal | None] = mapped_column(Numeric(7, 2))
    employee_categories: Mapped[list] = mapped_column(
        JSON_DOCUMENT, nullable=False, default=lambda: ["PERMANENT", "TEMPORARY"]
    )
    settings: Mapped[dict] = mapped_column(JSON_DOCUMENT, nullable=False, default=dict)
    changed_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    change_reason: Mapped[str | None] = mapped_column(Text)


class EmployeeLeaveBalance(Base):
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
    id: Mapped[UUID] = _id()
    employee_id: Mapped[UUID] = mapped_column(
        ForeignKey("employee_employment_details.id", ondelete="CASCADE"), nullable=False
    )
    policy_id: Mapped[UUID] = mapped_column(
        ForeignKey("leave_policies.id", ondelete="RESTRICT"), nullable=False
    )
    leave_type: Mapped[str] = mapped_column(String(30), nullable=False)
    entitlement: Mapped[Decimal] = mapped_column(
        Numeric(7, 2), nullable=False, default=0
    )
    consumed: Mapped[Decimal] = mapped_column(Numeric(7, 2), nullable=False, default=0)
    pending: Mapped[Decimal] = mapped_column(Numeric(7, 2), nullable=False, default=0)
    adjustments: Mapped[Decimal] = mapped_column(
        Numeric(7, 2), nullable=False, default=0
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class LeaveRequestRecord(Base):
    __tablename__ = "leave_requests"
    __table_args__ = (
        Index("ix_leave_request_employee_status", "employee_id", "status"),
        Index("ix_leave_request_dates", "from_date", "to_date"),
        CheckConstraint("days > 0", name="leave_request_days_positive"),
    )
    id: Mapped[UUID] = _id()
    employee_id: Mapped[UUID] = mapped_column(
        ForeignKey("employee_employment_details.id", ondelete="CASCADE"), nullable=False
    )
    policy_id: Mapped[UUID] = mapped_column(
        ForeignKey("leave_policies.id", ondelete="RESTRICT"), nullable=False
    )
    leave_type: Mapped[str] = mapped_column(String(30), nullable=False)
    from_date: Mapped[date] = mapped_column(Date, nullable=False)
    to_date: Mapped[date] = mapped_column(Date, nullable=False)
    days: Mapped[Decimal] = mapped_column(Numeric(7, 2), nullable=False)
    half_day: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    half_day_shift: Mapped[str | None] = mapped_column(String(20))
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="PENDING")
    applied_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    current_approval_level: Mapped[int] = mapped_column(nullable=False, default=1)
    total_approval_levels: Mapped[int] = mapped_column(nullable=False, default=1)
    project_manager_employee_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("employee_employment_details.id", ondelete="SET NULL")
    )
    reporting_manager_employee_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("employee_employment_details.id", ondelete="SET NULL")
    )
    cancellation_reason: Mapped[str | None] = mapped_column(Text)
    requires_management_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    post_facto: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    written_approval_reference: Mapped[str | None] = mapped_column(String(500))
    management_approver_employee_id: Mapped[UUID | None] = mapped_column(ForeignKey("employee_employment_details.id", ondelete="SET NULL"))


class LeaveApprovalHistory(Base):
    __tablename__ = "leave_approval_history"
    id: Mapped[UUID] = _id()
    request_id: Mapped[UUID] = mapped_column(
        ForeignKey("leave_requests.id", ondelete="CASCADE"), nullable=False, index=True
    )
    approver_user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    approval_level: Mapped[int] = mapped_column(nullable=False)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    comments: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class LeaveTransaction(Base):
    __tablename__ = "leave_transactions"
    __table_args__ = (
        Index("ix_leave_transaction_employee_date", "employee_id", "transaction_date"),
    )
    id: Mapped[UUID] = _id()
    employee_id: Mapped[UUID] = mapped_column(
        ForeignKey("employee_employment_details.id", ondelete="RESTRICT"),
        nullable=False,
    )
    balance_id: Mapped[UUID] = mapped_column(
        ForeignKey("employee_leave_balances.id", ondelete="RESTRICT"), nullable=False
    )
    request_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("leave_requests.id", ondelete="RESTRICT")
    )
    transaction_type: Mapped[str] = mapped_column(String(20), nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(120), unique=True)
    adjustment_id: Mapped[UUID | None] = mapped_column(ForeignKey("leave_balance_adjustments.id", ondelete="RESTRICT"))
    days: Mapped[Decimal] = mapped_column(Numeric(7, 2), nullable=False)
    transaction_date: Mapped[date] = mapped_column(Date, nullable=False)
    remarks: Mapped[str | None] = mapped_column(Text)


class LeaveBalanceAdjustment(Base):
    """Append-only audit record for an administrator balance correction."""

    __tablename__ = "leave_balance_adjustments"
    __table_args__ = (UniqueConstraint("idempotency_key", name="uq_leave_adjustment_idempotency"),)
    id: Mapped[UUID] = _id()
    employee_id: Mapped[UUID] = mapped_column(ForeignKey("employee_employment_details.id", ondelete="RESTRICT"), nullable=False)
    balance_id: Mapped[UUID] = mapped_column(ForeignKey("employee_leave_balances.id", ondelete="RESTRICT"), nullable=False)
    admin_user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    previous_balance: Mapped[Decimal] = mapped_column(Numeric(7, 2), nullable=False)
    adjustment_amount: Mapped[Decimal] = mapped_column(Numeric(7, 2), nullable=False)
    new_balance: Mapped[Decimal] = mapped_column(Numeric(7, 2), nullable=False)
    adjustment_type: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
