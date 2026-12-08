"""Leave policy, balance, request, and sequential approval operations."""

import calendar
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import String, case, cast, func, literal, or_, select, text, union_all
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.attendance import DailyAttendance
from app.models.hrms import EmployeeEmploymentDetails, Role, User, UserRole
from app.models.leave import (
    LeaveApplication,
    LeaveBalance,
    LeavePolicy,
    LeaveStatusHistory,
    LeaveTransaction,
    LeaveWorkflowLevel,
    WfhApplication,
    WfhAttendance,
    WfhStatusHistory,
)
from app.models.project import ProjectManager, ProjectMember
from app.services import email_dispatch
from app.services.authorization_service import has_super_admin_role
from app.services.leave_policy_validation import validate_policy
from app.services.authorization_service import has_super_admin_role


def _company_today() -> date:
    return datetime.now(ZoneInfo(get_settings().company_timezone)).date()


def _queue_notification(
    db: Session,
    entity_id: UUID,
    recipient: str | None,
    subject: str,
    message: str,
    *,
    entity_type: str = "LEAVE_APPLICATION",
):
    if not recipient:
        return None
    row = email_dispatch.enqueue(
        db,
        entity_type=entity_type,
        entity_id=entity_id,
        recipient=recipient,
        template_key="GENERAL_NOTIFICATION",
        variables={"subject_line": subject, "message_text": message},
    )
    return row.id


def _dispatch_notifications(dispatch_ids: list[UUID]) -> None:
    for dispatch_id in dispatch_ids:
        email_dispatch.dispatch(dispatch_id)


def _notify_unresolved_l2(
    db: Session, employee: EmployeeEmploymentDetails, request_type: str = "Leave"
) -> None:
    admin = db.scalar(
        select(User)
        .join(UserRole, UserRole.user_id == User.id)
        .join(Role, Role.id == UserRole.role_id)
        .where(
            User.is_active.is_(True),
            User.deleted_at.is_(None),
            Role.is_active.is_(True),
            Role.is_deleted.is_(False),
            Role.role_code.in_(
                [
                    "HR",
                    "HR_MANAGER",
                    "HR_ADMIN",
                    "HR_LEAD",
                    "HR_GENERALIST",
                    "HR_OPERATIONS",
                    "SUPER_ADMIN",
                    "SUPERADMIN",
                    "SUPER_ADMINISTRATOR",
                    "SYSTEM_ADMIN",
                    "ADMIN",
                ]
            ),
        )
        .order_by(User.email)
    )
    recipient = admin.email if admin else None
    employee_id = employee.id
    employee_name = f"{employee.first_name} {employee.last_name}".strip()
    db.rollback()
    dispatch_id = _queue_notification(
        db,
        employee_id,
        recipient,
        f"{request_type} approval setup needs attention",
        (
            f"{employee_name} cannot submit {request_type.lower()} because "
            "no L2 reporting "
            "manager is configured."
        ),
        entity_type="LEAVE_VALIDATION",
    )
    if dispatch_id:
        db.commit()
        _dispatch_notifications([dispatch_id])


def active_policy(db: Session, on_date: date, leave_type: str | None = None) -> LeavePolicy:
    policies = db.scalars(
        select(LeavePolicy).where(
            LeavePolicy.status == "PUBLISHED",
            LeavePolicy.effective_from <= on_date,
            LeavePolicy.effective_to >= on_date,
        )
    ).all()
    matches = [policy for policy in policies if leave_type is None or any(
        str(rule.get("leave_type", "")).strip().upper() == leave_type.strip().upper()
        for rule in policy.rules
    )]
    if not matches:
        raise HTTPException(422, "No published leave policy applies to the requested dates and leave type")
    if len(matches) > 1:
        raise HTTPException(409, "Multiple published policies apply; ask HR to resolve the conflict")
    return matches[0]


def _rule(policy: LeavePolicy, leave_type: str) -> dict:
    return next(
        (
            r
            for r in policy.rules
            if r.get("leave_type", "").upper() == leave_type.upper()
        ),
        None,
    ) or (_ for _ in ()).throw(
        HTTPException(422, "Leave type is not configured in the applicable policy")
    )


def _balance(
    db: Session, employee_id: UUID, policy_id: UUID, leave_type: str, *, lock=False
) -> LeaveBalance:
    stmt = select(LeaveBalance).where(
        LeaveBalance.employee_id == employee_id,
        LeaveBalance.policy_id == policy_id,
        LeaveBalance.leave_type == leave_type,
    )
    if lock:
        stmt = stmt.with_for_update()
    balance = db.scalar(stmt)
    if not balance:
        balance = LeaveBalance(
            employee_id=employee_id, policy_id=policy_id, leave_type=leave_type
        )
        db.add(balance)
        db.flush()
    return balance


def calculate_chargeable_days(
    db: Session,
    employee_id: UUID,
    start: date,
    end: date,
    rule: dict,
    *,
    half_day: bool = False,
) -> Decimal:
    """Apply policy calendar switches against the existing daily attendance calendar."""
    if end < start:
        raise HTTPException(422, "End date must be on or after start date")
    if half_day and start != end:
        raise HTTPException(422, "Half-day leave must cover exactly one date")
    if half_day and not rule.get("half_day_eligible", False):
        raise HTTPException(422, "Half-day leave is not allowed by policy")
    attendance_rows = db.scalars(
        select(DailyAttendance).where(
            DailyAttendance.employee_id == employee_id,
            DailyAttendance.work_date >= start,
            DailyAttendance.work_date <= end,
        )
    ).all()
    statuses = {row.work_date: row.status.casefold() for row in attendance_rows}
    weekly_offs = {int(day) for day in rule.get("weekly_off_weekdays", [])}
    days = Decimal("0")
    current = start
    while current <= end:
        status = statuses.get(current, "")
        if rule.get("exclude_holidays", False) and status == "holiday":
            current += timedelta(days=1)
            continue
        if rule.get("exclude_weekly_offs", False) and (
            status == "week_off" or current.weekday() in weekly_offs
        ):
            current += timedelta(days=1)
            continue
        days += Decimal("0.5") if half_day else Decimal("1")
        current += timedelta(days=1)
    if days <= 0:
        raise HTTPException(422, "The selected dates contain no chargeable leave days")
    return days


def available(balance: LeaveBalance) -> Decimal:
    return (
        Decimal(balance.opening or 0)
        + Decimal(balance.accrued or 0)
        + Decimal(balance.adjustments or 0)
        - Decimal(balance.used or 0)
        - Decimal(balance.pending or 0)
    )


def _add_months(value: date, months: int) -> date:
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    return date(year, month, min(value.day, calendar.monthrange(year, month)[1]))


def privilege_leave_eligible(
    employment_start: date, eligibility_period_months: int, on_date: date
) -> bool:
    return on_date >= _add_months(employment_start, eligibility_period_months)


def calculate_cl_monthly_accrual(
    annual_entitlement: Decimal,
    employment_start: date,
    policy_start: date,
    on_date: date,
) -> Decimal:
    month_start = date(on_date.year, on_date.month, 1)
    month_end = date(
        on_date.year, on_date.month, calendar.monthrange(on_date.year, on_date.month)[1]
    )
    employed_start = max(employment_start, policy_start, month_start)
    active_days = max(0, (month_end - employed_start).days + 1)
    month_days = Decimal(calendar.monthrange(on_date.year, on_date.month)[1])
    return (
        annual_entitlement / Decimal("12") * Decimal(active_days) / month_days
    ).quantize(Decimal("0.01"))


def calculate_pl_workday_accrual(
    actual_worked_days: Decimal, days_per_leave: Decimal, accrued_to_date: Decimal
) -> Decimal:
    if days_per_leave <= 0:
        raise ValueError("days_per_leave must be positive")
    earned = (actual_worked_days / days_per_leave).to_integral_value(
        rounding="ROUND_FLOOR"
    )
    return max(Decimal("0"), earned - accrued_to_date)


def run_accruals(db: Session, on_date: date) -> int:
    """Post configured periodic PL and CL accruals idempotently."""
    policies = db.scalars(
        select(LeavePolicy).where(
            LeavePolicy.status == "PUBLISHED",
            LeavePolicy.effective_from <= on_date,
            LeavePolicy.effective_to >= on_date,
        )
    ).all()
    employees = db.scalars(
        select(EmployeeEmploymentDetails).where(
            EmployeeEmploymentDetails.deleted_at.is_(None),
            EmployeeEmploymentDetails.employment_status == "ACTIVE",
        )
    ).all()
    posted = 0
    for policy in policies:
        for rule in policy.rules:
            leave_type = rule.get("leave_type", "").upper()
            method = rule.get("accrual_method", "").upper()
            frequency = rule.get("accrual_frequency", "").upper()
            if leave_type not in {"PL", "CL"} or method not in {
                "WORKING_DAYS",
                "ANNUAL_ENTITLEMENT",
            }:
                continue
            period = (
                on_date.isoformat()
                if frequency == "WORKING_DAYS"
                else on_date.strftime("%Y-%m")
            )
            if frequency == "ANNUAL" and on_date != policy.effective_to:
                continue
            if frequency == "MONTHLY" and on_date != date(
                on_date.year,
                on_date.month,
                calendar.monthrange(on_date.year, on_date.month)[1],
            ):
                continue
            if frequency not in {"MONTHLY", "ANNUAL", "WORKING_DAYS"}:
                continue
            for employee in employees:
                if employee.employment_start_date > on_date:
                    continue
                balance = _balance(db, employee.id, policy.id, leave_type, lock=True)
                key = f"accrual:{policy.id}:{employee.id}:{leave_type}:{period}"
                if db.scalar(
                    select(LeaveTransaction.id).where(
                        LeaveTransaction.idempotency_key == key
                    )
                ):
                    continue
                amount = Decimal("0")
                tx_type = (
                    "MONTHLY_ACCRUAL" if frequency == "MONTHLY" else "ANNUAL_ACCRUAL"
                )
                if leave_type == "CL":
                    entitlement = Decimal(str(rule.get("annual_entitlement", 0)))
                    if method == "ANNUAL_ENTITLEMENT":
                        amount = calculate_cl_monthly_accrual(
                            entitlement,
                            employee.employment_start_date,
                            policy.effective_from,
                            on_date,
                        )
                    if frequency == "ANNUAL":
                        fy_days = Decimal(
                            (policy.effective_to - policy.effective_from).days + 1
                        )
                        service_days = Decimal(
                            max(
                                0,
                                (
                                    policy.effective_to
                                    - max(
                                        employee.employment_start_date,
                                        policy.effective_from,
                                    )
                                ).days
                                + 1,
                            )
                        )
                        amount = (
                            entitlement * min(service_days, fy_days) / fy_days
                        ).quantize(Decimal("0.01"))
                elif leave_type == "PL" and method == "WORKING_DAYS":
                    required_months = int(rule.get("eligibility_period_months", 0))
                    threshold = Decimal(str(rule.get("working_days_per_leave", 0)))
                    commencement = rule.get("accrual_commencement_rule")
                    if (
                        required_months < 0
                        or threshold <= 0
                        or commencement
                        not in {
                            "ON_ELIGIBILITY_DATE",
                            "AFTER_ELIGIBILITY_DATE",
                            "FROM_NEXT_DAY",
                        }
                    ):
                        continue
                    eligibility_date = _add_months(
                        employee.employment_start_date, required_months
                    )
                    counted_from = max(eligibility_date, policy.effective_from)
                    if commencement in {"AFTER_ELIGIBILITY_DATE", "FROM_NEXT_DAY"}:
                        counted_from += timedelta(days=1)
                    worked = (
                        db.scalar(
                            select(
                                func.coalesce(
                                    func.sum(
                                        case(
                                            (DailyAttendance.status == "half_day", 0.5),
                                            else_=1,
                                        )
                                    ),
                                    0,
                                )
                            ).where(
                                DailyAttendance.employee_id == employee.id,
                                DailyAttendance.work_date >= counted_from,
                                DailyAttendance.work_date <= on_date,
                                DailyAttendance.status.in_(
                                    ["present", "late", "half_day"]
                                ),
                            )
                        )
                        or 0
                    )
                    amount = calculate_pl_workday_accrual(
                        Decimal(str(worked)),
                        threshold,
                        Decimal(balance.accrued or 0),
                    )
                    tx_type = "WORKING_DAY_ACCRUAL"
                if amount <= 0:
                    continue
                balance.accrued = Decimal(balance.accrued or 0) + amount
                db.add(
                    LeaveTransaction(
                        employee_id=employee.id,
                        balance_id=balance.id,
                        transaction_type=tx_type,
                        amount=amount,
                        idempotency_key=key,
                    )
                )
                posted += 1
    db.commit()
    return posted


def process_policy_year_end(db: Session, on_date: date) -> int:
    """Carry eligible balances forward and expire non-carried balances once."""
    ending = db.scalars(
        select(LeavePolicy).where(
            LeavePolicy.status == "PUBLISHED", LeavePolicy.effective_to == on_date
        )
    ).all()
    processed = 0
    for policy in ending:
        next_policy = db.scalar(
            select(LeavePolicy).where(
                LeavePolicy.name == policy.name,
                LeavePolicy.status == "PUBLISHED",
                LeavePolicy.effective_from == on_date + timedelta(days=1),
            )
        )
        for rule in policy.rules:
            leave_type = rule.get("leave_type", "").upper()
            if not leave_type:
                continue
            balances = db.scalars(
                select(LeaveBalance)
                .where(
                    LeaveBalance.policy_id == policy.id,
                    LeaveBalance.leave_type == leave_type,
                )
                .with_for_update()
            ).all()
            for old in balances:
                close_key = f"year-close:{policy.id}:{old.employee_id}:{leave_type}"
                if db.scalar(
                    select(LeaveTransaction.id).where(
                        LeaveTransaction.idempotency_key == close_key
                    )
                ):
                    continue
                remaining = max(Decimal("0"), available(old))
                carry_enabled = bool(rule.get("carry_forward_eligible", False))
                limit = rule.get("carry_forward_maximum")
                carry = (
                    min(remaining, Decimal(str(limit)))
                    if carry_enabled and limit is not None
                    else remaining
                    if carry_enabled
                    else Decimal("0")
                )
                expired = remaining - carry
                old.adjustments = Decimal(old.adjustments or 0) - remaining
                if carry > 0 and next_policy:
                    next_rule = next(
                        (
                            r
                            for r in next_policy.rules
                            if r.get("leave_type", "").upper() == leave_type
                        ),
                        None,
                    )
                    if next_rule:
                        new = _balance(
                            db, old.employee_id, next_policy.id, leave_type, lock=True
                        )
                        new.opening = Decimal(new.opening or 0) + carry
                        db.add(
                            LeaveTransaction(
                                employee_id=old.employee_id,
                                balance_id=old.id,
                                transaction_type="CARRY_FORWARD",
                                amount=-carry,
                                idempotency_key=f"{close_key}:out",
                            )
                        )
                        db.add(
                            LeaveTransaction(
                                employee_id=old.employee_id,
                                balance_id=new.id,
                                transaction_type="CARRY_FORWARD",
                                amount=carry,
                                idempotency_key=f"{close_key}:in",
                            )
                        )
                    else:
                        expired += carry
                elif carry > 0:
                    expired += carry
                if expired > 0:
                    db.add(
                        LeaveTransaction(
                            employee_id=old.employee_id,
                            balance_id=old.id,
                            transaction_type="EXPIRY",
                            amount=-expired,
                            idempotency_key=f"{close_key}:expiry",
                        )
                    )
                # This marker makes an all-zero balance close idempotent too.
                db.add(
                    LeaveTransaction(
                        employee_id=old.employee_id,
                        balance_id=old.id,
                        transaction_type="EXPIRY",
                        amount=Decimal("0"),
                        remarks="Policy year close processed",
                        idempotency_key=close_key,
                    )
                )
                processed += 1
    db.commit()
    return processed


def list_policies(db: Session, *, include_drafts: bool = False) -> list[dict]:
    stmt = select(LeavePolicy)
    if not include_drafts:
        stmt = stmt.where(LeavePolicy.status == "PUBLISHED")
    rows = db.scalars(
        stmt.order_by(LeavePolicy.financial_year.desc(), LeavePolicy.version.desc())
    ).all()
    return [
        dict(
            id=str(p.id),
            name=p.name,
            financial_year=p.financial_year,
            version=p.version,
            status=p.status,
            effective_from=p.effective_from.isoformat(),
            effective_to=p.effective_to.isoformat(),
            rules=p.rules,
        )
        for p in rows
    ]


def my_balances(db: Session, actor: User) -> list[dict]:
    employee = db.scalar(
        select(EmployeeEmploymentDetails).where(
            EmployeeEmploymentDetails.user_id == actor.id,
            EmployeeEmploymentDetails.deleted_at.is_(None),
        )
    )
    if not employee:
        if has_super_admin_role(db, actor.id):
            return []
        raise HTTPException(403, "No employee profile is linked to this account")
    rows = db.scalars(
        select(LeaveBalance).where(LeaveBalance.employee_id == employee.id)
    ).all()
    return [
        {
            "leave_type": b.leave_type,
            "policy_id": str(b.policy_id),
            "opening": str(b.opening),
            "accrued": str(b.accrued),
            "used": str(b.used),
            "pending": str(b.pending),
            "adjustments": str(b.adjustments),
            "available": str(available(b)),
        }
        for b in rows
    ]


def my_summary(db: Session, actor: User) -> dict:
    employee_id = db.scalar(
        select(EmployeeEmploymentDetails.id).where(
            EmployeeEmploymentDetails.user_id == actor.id,
            EmployeeEmploymentDetails.deleted_at.is_(None),
        )
    )
    if employee_id is None:
        if has_super_admin_role(db, actor.id):
            return {
                "pending": 0,
                "approved": 0,
                "rejected": 0,
                "expired": 0,
                "cancelled": 0,
                "available_days": "0",
            }
        raise HTTPException(403, "No employee profile is linked to this account")
    counts = dict(
        db.execute(
            select(LeaveApplication.status, func.count(LeaveApplication.id))
            .where(LeaveApplication.employee_id == employee_id)
            .group_by(LeaveApplication.status)
        ).all()
    )
    balances = db.scalars(
        select(LeaveBalance).where(LeaveBalance.employee_id == employee_id)
    ).all()
    return {
        "pending": counts.get("PENDING", 0),
        "approved": counts.get("APPROVED", 0),
        "rejected": counts.get("REJECTED", 0),
        "expired": counts.get("EXPIRED", 0),
        "cancelled": counts.get("CANCELLED", 0),
        "available_days": str(sum((available(b) for b in balances), Decimal("0"))),
    }


def my_upcoming_holidays(db: Session, actor: User) -> list[dict]:
    employee_id = db.scalar(
        select(EmployeeEmploymentDetails.id).where(
            EmployeeEmploymentDetails.user_id == actor.id,
            EmployeeEmploymentDetails.deleted_at.is_(None),
        )
    )
    if employee_id is None:
        if has_super_admin_role(db, actor.id):
            return {
                "pending": 0,
                "approved": 0,
                "rejected": 0,
                "expired": 0,
                "cancelled": 0,
                "available_days": "0",
            }
        raise HTTPException(403, "No employee profile is linked to this account")
    rows = db.scalars(
        select(DailyAttendance.work_date)
        .where(
            DailyAttendance.employee_id == employee_id,
            DailyAttendance.status == "holiday",
            DailyAttendance.work_date >= _company_today(),
        )
        .distinct()
        .order_by(DailyAttendance.work_date)
        .limit(12)
    ).all()
    return [{"date": day.isoformat(), "name": "Company holiday"} for day in rows]


def create_policy(db: Session, actor: User, data: dict) -> dict:
    data = validate_policy(data)
    latest = (
        db.scalar(
            select(func.max(LeavePolicy.version)).where(
                LeavePolicy.name == data["name"],
                LeavePolicy.financial_year == data["financial_year"],
            )
        )
        or 0
    )
    expected_version = latest + 1
    if data.get("version", expected_version) != expected_version:
        raise HTTPException(409, f"Next policy version must be {expected_version}")
    policy = LeavePolicy(
        name=data["name"],
        financial_year=data["financial_year"],
        version=expected_version,
        status="DRAFT",
        effective_from=data["effective_from"],
        effective_to=data["effective_to"],
        rules=data["rules"],
        created_by_user_id=actor.id,
    )
    db.add(policy)
    db.commit()
    db.refresh(policy)
    return dict(
        id=str(policy.id),
        name=policy.name,
        financial_year=policy.financial_year,
        version=policy.version,
        status=policy.status,
    )


def create_policy_version(db: Session, actor: User, policy_id: UUID) -> dict:
    source = db.get(LeavePolicy, policy_id)
    if source is None:
        raise HTTPException(404, "Policy not found")
    if source.status not in {"PUBLISHED", "ARCHIVED"}:
        raise HTTPException(409, "Only published policy versions can be revised")
    return create_policy(
        db,
        actor,
        {
            "name": source.name,
            "financial_year": source.financial_year,
            "effective_from": source.effective_from,
            "effective_to": source.effective_to,
            "rules": source.rules,
        },
    )


def edit_draft_policy(db: Session, policy_id: UUID, data: dict) -> dict:
    policy = db.scalar(
        select(LeavePolicy).where(LeavePolicy.id == policy_id).with_for_update()
    )
    if policy is None:
        raise HTTPException(404, "Policy not found")
    if policy.status != "DRAFT":
        raise HTTPException(
            409, "Published policies are immutable; create a new version"
        )
    data = validate_policy(data)
    if data.get("version", policy.version) != policy.version:
        raise HTTPException(409, "Draft editing cannot change the policy version")
    for field in ("name", "financial_year", "effective_from", "effective_to", "rules"):
        setattr(policy, field, data[field])
    db.commit()
    return {"id": str(policy.id), "version": policy.version, "status": policy.status}


def archive_policy(db: Session, policy_id: UUID) -> dict:
    policy = db.scalar(
        select(LeavePolicy).where(LeavePolicy.id == policy_id).with_for_update()
    )
    if policy is None:
        raise HTTPException(404, "Policy not found")
    if policy.status != "PUBLISHED":
        raise HTTPException(409, "Only published policies can be archived")
    policy.status = "ARCHIVED"
    db.commit()
    return {"id": str(policy.id), "status": policy.status}


ALLOWED_APPROVER_TYPES = {
    "PROJECT_MANAGER",
    "REPORTING_MANAGER",
    "ADDITIONAL_MANAGER",
    "SPECIFIC_USER",
}


def list_workflow_levels(db: Session) -> list[dict]:
    rows = db.scalars(
        select(LeaveWorkflowLevel).order_by(
            LeaveWorkflowLevel.effective_from, LeaveWorkflowLevel.sequence
        )
    ).all()
    return [
        {
            "id": str(row.id),
            "sequence": row.sequence,
            "approver_type": row.approver_type,
            "manager_user_id": str(row.manager_user_id)
            if row.manager_user_id
            else None,
            "mandatory": row.mandatory,
            "enabled": row.enabled,
            "effective_from": row.effective_from.isoformat(),
            "effective_to": row.effective_to.isoformat() if row.effective_to else None,
        }
        for row in rows
    ]


def save_workflow_level(db: Session, data: dict, level_id: UUID | None = None) -> dict:
    approver_type = data["approver_type"].upper()
    if approver_type not in ALLOWED_APPROVER_TYPES:
        raise HTTPException(422, "Unsupported approver type")
    if data.get("effective_to") and data["effective_to"] < data["effective_from"]:
        raise HTTPException(422, "Effective end must follow effective start")
    manager_id = data.get("manager_user_id")
    if approver_type == "SPECIFIC_USER" and manager_id is None:
        raise HTTPException(422, "A specific user is required for this approval level")
    if manager_id is not None and db.get(User, manager_id) is None:
        raise HTTPException(404, "Configured approver user was not found")
    row = db.get(LeaveWorkflowLevel, level_id) if level_id else None
    if level_id and row is None:
        raise HTTPException(404, "Approval level not found")
    if row is None:
        row = LeaveWorkflowLevel()
        db.add(row)
    for field in (
        "sequence",
        "approver_type",
        "manager_user_id",
        "mandatory",
        "enabled",
        "effective_from",
        "effective_to",
    ):
        setattr(row, field, data.get(field))
    row.approver_type = approver_type
    db.commit()
    return {
        "id": str(row.id),
        "sequence": row.sequence,
        "approver_type": row.approver_type,
    }


def disable_workflow_level(db: Session, level_id: UUID) -> dict:
    row = db.scalar(
        select(LeaveWorkflowLevel)
        .where(LeaveWorkflowLevel.id == level_id)
        .with_for_update()
    )
    if row is None:
        raise HTTPException(404, "Approval level not found")
    row.enabled = False
    db.commit()
    return {"id": str(row.id), "enabled": row.enabled}


def publish_policy(db: Session, policy_id: UUID) -> dict:
    # All publications serialize before reading conflicts under READ COMMITTED.
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(5136022772)"))
    p = db.scalar(
        select(LeavePolicy).where(LeavePolicy.id == policy_id).with_for_update()
    )
    if not p:
        raise HTTPException(404, "Policy not found")
    if p.status != "DRAFT":
        raise HTTPException(409, "Only draft policies can be published")
    validated = validate_policy({field: getattr(p, field) for field in (
        "name", "financial_year", "version", "effective_from", "effective_to", "rules"
    )})
    codes = {rule["leave_type"] for rule in validated["rules"]}
    conflicts = db.scalars(select(LeavePolicy).where(
        LeavePolicy.id != p.id,
        LeavePolicy.status == "PUBLISHED",
        LeavePolicy.effective_from <= p.effective_to,
        LeavePolicy.effective_to >= p.effective_from,
    )).all()
    for other in conflicts:
        other_codes = {str(rule.get("leave_type", "")).strip().upper() for rule in other.rules}
        if codes & other_codes:
            raise HTTPException(409, f"Conflicts with policy {other.name} ({other.id}), "
                                f"effective {other.effective_from} to {other.effective_to}")
    p.name = validated["name"]
    p.rules = validated["rules"]
    p.status = "PUBLISHED"
    p.published_at = datetime.now(UTC)
    db.commit()
    return {"id": str(p.id), "status": p.status}


def build_approval_snapshot(
    db: Session,
    employee: EmployeeEmploymentDetails,
    on_date: date,
    *,
    mandatory_pm_l2: bool = False,
) -> list[dict]:
    custom = db.scalars(
        select(LeaveWorkflowLevel)
        .where(
            LeaveWorkflowLevel.effective_from <= on_date,
            LeaveWorkflowLevel.effective_to.is_(None)
            | (LeaveWorkflowLevel.effective_to >= on_date),
        )
        .order_by(LeaveWorkflowLevel.sequence)
    ).all()
    anchors = {
        typ: next((level for level in custom if level.approver_type == typ), None)
        for typ in ("PROJECT_MANAGER", "REPORTING_MANAGER")
    }
    chain_rows = []
    if anchors["PROJECT_MANAGER"] is None or anchors["PROJECT_MANAGER"].enabled:
        members = db.scalars(
            select(ProjectMember).where(
                ProjectMember.employee_id == employee.id,
                ProjectMember.is_active.is_(True),
            )
        ).all()
        for member in members:
            pm = db.scalar(
                select(ProjectManager).where(
                    ProjectManager.project_id == member.project_id,
                    ProjectManager.is_active.is_(True),
                )
            )
            manager = (
                db.get(EmployeeEmploymentDetails, pm.manager_employee_id)
                if pm
                else None
            )
            if manager and manager.user_id:
                cfg = anchors["PROJECT_MANAGER"]
                chain_rows.append(
                    (
                        "PROJECT_MANAGER",
                        manager.user_id,
                        f"{manager.first_name} {manager.last_name}",
                        True if mandatory_pm_l2 else cfg.mandatory if cfg else True,
                    )
                )
    for level in custom:
        if not level.enabled or level.approver_type in {
            "PROJECT_MANAGER",
            "REPORTING_MANAGER",
        }:
            continue
        if (
            level.approver_type in {"SPECIFIC_USER", "ADDITIONAL_MANAGER"}
            and level.manager_user_id
        ):
            user = db.get(User, level.manager_user_id)
            if user:
                chain_rows.append(
                    (
                        level.approver_type,
                        user.id,
                        f"{user.first_name or ''} {user.last_name or ''}".strip(),
                        level.mandatory,
                    )
                )
            elif level.mandatory:
                raise HTTPException(
                    422, "A required approval level has no active approver"
                )
        elif level.mandatory:
            raise HTTPException(422, "A required additional manager is not configured")
    l2_cfg = anchors["REPORTING_MANAGER"]
    if (l2_cfg is None or l2_cfg.enabled) and employee.reporting_manager_employee_id:
        l2 = db.get(EmployeeEmploymentDetails, employee.reporting_manager_employee_id)
        if l2 and l2.user_id:
            chain_rows.append(
                (
                    "REPORTING_MANAGER",
                    l2.user_id,
                    f"{l2.first_name} {l2.last_name}",
                    True if mandatory_pm_l2 else l2_cfg.mandatory if l2_cfg else True,
                )
            )
    has_l2 = any(row[0] == "REPORTING_MANAGER" for row in chain_rows)
    l2_is_required = l2_cfg is None or (
        l2_cfg.enabled and (mandatory_pm_l2 or l2_cfg.mandatory)
    )
    if l2_is_required and not has_l2:
        _notify_unresolved_l2(db, employee, "WFH" if mandatory_pm_l2 else "Leave")
        raise HTTPException(
            422, "A reporting manager is required; HR/Admin must resolve the profile"
        )
    result, seen = [], set()
    for typ, uid, name, mandatory in chain_rows:
        if uid in seen:
            continue
        seen.add(uid)
        prior_required = any(row["status"] in {"PENDING", "WAITING"} for row in result)
        result.append(
            {
                "approver_user_id": str(uid),
                "approver_name": name,
                "approver_type": typ,
                "sequence": len(result) + 1,
                "status": "SKIPPED"
                if not mandatory
                else "WAITING"
                if prior_required
                else "PENDING",
                "mandatory": mandatory,
            }
        )
    if not result:
        raise HTTPException(422, "No approver is configured for this request")
    return result


def apply(db: Session, actor: User, data: dict) -> dict:
    employee = db.scalar(
        select(EmployeeEmploymentDetails)
        .where(
            EmployeeEmploymentDetails.user_id == actor.id,
            EmployeeEmploymentDetails.deleted_at.is_(None),
        )
        .with_for_update()
    )
    if not employee:
        raise HTTPException(403, "No employee profile is linked to this account")
    if employee.employment_status not in {"ACTIVE", "ON_LEAVE"}:
        raise HTTPException(403, "Active employment is required to submit a request")
    start, end = data["start_date"], data["end_date"]
    if end < start:
        raise HTTPException(422, "End date must be on or after start date")
    half_day = bool(data.get("half_day", False))
    half_day_period = data.get("half_day_period")
    if half_day and half_day_period not in {"FIRST_HALF", "SECOND_HALF"}:
        raise HTTPException(422, "Select first half or second half for half-day leave")
    if not half_day and half_day_period:
        raise HTTPException(422, "Half-day period requires a half-day request")
    overlap = db.scalar(
        select(LeaveApplication.id)
        .where(
            LeaveApplication.employee_id == employee.id,
            LeaveApplication.status.in_(["PENDING", "APPROVED"]),
            LeaveApplication.start_date <= end,
            LeaveApplication.end_date >= start,
        )
        .limit(1)
    )
    overlap = overlap or db.scalar(
        select(WfhApplication.id)
        .where(
            WfhApplication.employee_id == employee.id,
            WfhApplication.status.in_(["PENDING", "APPROVED"]),
            WfhApplication.start_date <= end,
            WfhApplication.end_date >= start,
        )
        .limit(1)
    )
    if overlap:
        raise HTTPException(409, "Dates overlap an existing leave application")
    policy = active_policy(db, start, data["leave_type"])
    rule = _rule(policy, data["leave_type"])
    if (
        data["leave_type"].upper() == "PL"
        and rule.get("eligibility_period_months") is not None
    ):
        months = int(rule["eligibility_period_months"])
        eligible_on = _add_months(employee.employment_start_date, months)
        if not privilege_leave_eligible(employee.employment_start_date, months, start):
            raise HTTPException(
                422, f"Privilege Leave eligibility begins on {eligible_on.isoformat()}"
            )
    days = calculate_chargeable_days(
        db, employee.id, start, end, rule, half_day=half_day
    )
    maximum = rule.get("max_consecutive_days")
    if maximum is not None and days > Decimal(str(maximum)):
        raise HTTPException(422, "Leave exceeds the configured consecutive-day limit")
    if end > policy.effective_to:
        raise HTTPException(422, "Leave dates cross the policy effective period")
    bal = _balance(db, employee.id, policy.id, data["leave_type"], lock=True)
    if data["leave_type"].upper() != "LWP" and available(bal) < days:
        raise HTTPException(422, "Insufficient available leave balance")
    if data["leave_type"].upper() == "LWP" and days > Decimal(
        str(rule.get("max_days", "Infinity"))
    ):
        raise HTTPException(422, "Leave exceeds the configured LWP maximum")
    chain = build_approval_snapshot(db, employee, start)
    app = LeaveApplication(
        employee_id=employee.id,
        policy_id=policy.id,
        leave_type=data["leave_type"],
        start_date=start,
        end_date=end,
        half_day_period=half_day_period,
        chargeable_days=days,
        reason=data["reason"],
        approval_chain=chain,
        status="PENDING",
    )
    db.add(app)
    db.flush()
    if data["leave_type"].upper() != "LWP":
        bal.pending = Decimal(bal.pending or 0) + days
        db.add(
            LeaveTransaction(
                employee_id=employee.id,
                balance_id=bal.id,
                application_id=app.id,
                transaction_type="RESERVATION",
                amount=days,
                idempotency_key=f"reserve:{app.id}",
            )
        )
    db.add(
        LeaveStatusHistory(
            application_id=app.id, status="PENDING", actor_user_id=actor.id
        )
    )
    ids = []
    employee_email = employee.company_email or employee.personal_email
    label = f"{employee.first_name} {employee.last_name}".strip()
    email_id = _queue_notification(
        db,
        app.id,
        employee_email,
        "Leave request submitted",
        (
            f"Your {app.leave_type} request from {start} through {end} "
            "was submitted for approval."
        ),
    )
    if email_id:
        ids.append(email_id)
    approver = db.get(User, UUID(chain[0]["approver_user_id"]))
    email_id = _queue_notification(
        db,
        app.id,
        approver.email if approver else None,
        "Leave request needs your approval",
        f"{label} submitted a {app.leave_type} request from {start} through {end}.",
    )
    if email_id:
        ids.append(email_id)
    db.commit()
    _dispatch_notifications(ids)
    return {
        "id": str(app.id),
        "status": app.status,
        "approval_chain": chain,
        "chargeable_days": str(days),
    }


def submit_wfh(db: Session, actor: User, data: dict) -> dict:
    employee = db.scalar(
        select(EmployeeEmploymentDetails)
        .where(
            EmployeeEmploymentDetails.user_id == actor.id,
            EmployeeEmploymentDetails.deleted_at.is_(None),
        )
        .with_for_update()
    )
    if not employee:
        raise HTTPException(403, "No employee profile is linked to this account")
    if employee.employment_status not in {"ACTIVE", "ON_LEAVE"}:
        raise HTTPException(403, "Active employment is required to submit a request")
    start, end = data["start_date"], data["end_date"]
    period = data["request_period"]
    if end < start:
        raise HTTPException(422, "End date must be on or after start date")
    if period not in {"FULL_DAY", "FIRST_HALF", "SECOND_HALF"}:
        raise HTTPException(422, "Select full day, first half, or second half")
    if period != "FULL_DAY" and start != end:
        raise HTTPException(422, "Half-day WFH must cover exactly one date")
    if not data["reason"].strip():
        raise HTTPException(422, "A reason is required")
    leave_overlap = db.scalar(
        select(LeaveApplication.id)
        .where(
            LeaveApplication.employee_id == employee.id,
            LeaveApplication.status.in_(["PENDING", "APPROVED"]),
            LeaveApplication.start_date <= end,
            LeaveApplication.end_date >= start,
        )
        .limit(1)
    )
    wfh_overlap = db.scalar(
        select(WfhApplication.id)
        .where(
            WfhApplication.employee_id == employee.id,
            WfhApplication.status.in_(["PENDING", "APPROVED"]),
            WfhApplication.start_date <= end,
            WfhApplication.end_date >= start,
        )
        .limit(1)
    )
    if leave_overlap or wfh_overlap:
        raise HTTPException(409, "Dates overlap an existing leave or WFH request")
    chain = build_approval_snapshot(db, employee, start, mandatory_pm_l2=True)
    app = WfhApplication(
        employee_id=employee.id,
        start_date=start,
        end_date=end,
        request_period=period,
        reason=data["reason"].strip(),
        approval_chain=chain,
        status="PENDING",
    )
    db.add(app)
    db.flush()
    db.add(
        WfhStatusHistory(
            application_id=app.id, status="PENDING", actor_user_id=actor.id
        )
    )
    ids = []
    employee_email = employee.company_email or employee.personal_email
    label = f"{employee.first_name} {employee.last_name}".strip()
    dispatch_id = _queue_notification(
        db,
        app.id,
        employee_email,
        "WFH request submitted",
        f"Your WFH request from {start} through {end} was submitted for approval.",
        entity_type="WFH_APPLICATION",
    )
    if dispatch_id:
        ids.append(dispatch_id)
    approver = db.get(User, UUID(chain[0]["approver_user_id"]))
    dispatch_id = _queue_notification(
        db,
        app.id,
        approver.email if approver else None,
        "WFH request needs your approval",
        f"{label} submitted a WFH request from {start} through {end}.",
        entity_type="WFH_APPLICATION",
    )
    if dispatch_id:
        ids.append(dispatch_id)
    db.commit()
    _dispatch_notifications(ids)
    return {
        "id": str(app.id),
        "status": app.status,
        "request_period": period,
        "approval_chain": chain,
    }


def list_wfh_applications(
    db: Session,
    actor: User,
    page: int,
    page_size: int,
    *,
    manager: bool = False,
    admin: bool = False,
    status_filter: str | None = None,
    search: str | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
) -> dict:
    stmt = select(WfhApplication).join(
        EmployeeEmploymentDetails,
        WfhApplication.employee_id == EmployeeEmploymentDetails.id,
    )
    if manager:
        stmt = stmt.where(
            WfhApplication.status == "PENDING",
            cast(WfhApplication.approval_chain, JSONB).contains(
                [{"approver_user_id": str(actor.id), "status": "PENDING"}]
            ),
        )
    elif not admin:
        stmt = stmt.where(EmployeeEmploymentDetails.user_id == actor.id)
    if status_filter:
        stmt = stmt.where(WfhApplication.status == status_filter.upper())
    if from_date:
        stmt = stmt.where(WfhApplication.end_date >= from_date)
    if to_date:
        stmt = stmt.where(WfhApplication.start_date <= to_date)
    if search:
        term = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                EmployeeEmploymentDetails.first_name.ilike(term),
                EmployeeEmploymentDetails.last_name.ilike(term),
                EmployeeEmploymentDetails.employee_code.ilike(term),
                WfhApplication.reason.ilike(term),
            )
        )
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(WfhApplication.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    employee_ids = {row.employee_id for row in rows}
    employees = (
        {
            e.id: e
            for e in db.scalars(
                select(EmployeeEmploymentDetails).where(
                    EmployeeEmploymentDetails.id.in_(employee_ids)
                )
            ).all()
        }
        if employee_ids
        else {}
    )
    ids = [row.id for row in rows]
    histories = (
        db.scalars(
            select(WfhStatusHistory)
            .where(WfhStatusHistory.application_id.in_(ids))
            .order_by(WfhStatusHistory.created_at)
        ).all()
        if ids
        else []
    )
    history_by_id: dict[UUID, list] = {}
    for event in histories:
        history_by_id.setdefault(event.application_id, []).append(
            {
                "status": event.status,
                "actor_user_id": str(event.actor_user_id)
                if event.actor_user_id
                else None,
                "remarks": event.remarks,
                "created_at": event.created_at.isoformat()
                if event.created_at
                else None,
            }
        )
    items = []
    for row in rows:
        employee = employees.get(row.employee_id)
        items.append(
            {
                "id": str(row.id),
                "request_type": "WFH",
                "employee_id": str(row.employee_id),
                "employee_name": f"{employee.first_name} {employee.last_name}".strip()
                if employee
                else None,
                "employee_code": employee.employee_code if employee else None,
                "department": employee.department.name
                if employee and employee.department
                else None,
                "department_id": str(employee.department_id)
                if employee and employee.department_id
                else None,
                "start_date": row.start_date.isoformat(),
                "end_date": row.end_date.isoformat(),
                "request_period": row.request_period,
                "reason": row.reason,
                "status": row.status,
                "approval_chain": row.approval_chain,
                "status_history": history_by_id.get(row.id, []),
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "decided_at": row.decided_at.isoformat() if row.decided_at else None,
            }
        )
    return _page(items, page, page_size, total)


def cancel_wfh(db: Session, actor: User, application_id: UUID) -> dict:
    employee = db.scalar(
        select(EmployeeEmploymentDetails).where(
            EmployeeEmploymentDetails.user_id == actor.id,
            EmployeeEmploymentDetails.deleted_at.is_(None),
        )
    )
    app = db.scalar(
        select(WfhApplication)
        .where(WfhApplication.id == application_id)
        .with_for_update()
    )
    if not employee or not app or app.employee_id != employee.id:
        raise HTTPException(404, "WFH request not found")
    if app.status != "PENDING":
        raise HTTPException(409, "Only pending WFH requests can be cancelled")
    if app.start_date < _company_today():
        expire_wfh(db, app)
        db.commit()
        raise HTTPException(409, "WFH request expired and cannot be cancelled")
    app.status, app.decided_at = "CANCELLED", datetime.now(UTC)
    chain = [
        dict(step, status="SKIPPED")
        if step["status"] in {"PENDING", "WAITING"}
        else step
        for step in app.approval_chain
    ]
    app.approval_chain = chain
    db.add(
        WfhStatusHistory(
            application_id=app.id,
            status="CANCELLED",
            actor_user_id=actor.id,
            remarks="Cancelled by employee",
        )
    )
    employee_email = employee.company_email or employee.personal_email
    dispatch_id = _queue_notification(
        db,
        app.id,
        employee_email,
        "WFH request cancelled",
        f"Your WFH request {app.id} was cancelled.",
        entity_type="WFH_APPLICATION",
    )
    db.commit()
    if dispatch_id:
        _dispatch_notifications([dispatch_id])
    return {"id": str(app.id), "status": app.status}


def decide_wfh(
    db: Session, actor: User, application_id: UUID, approve: bool, remarks: str | None
) -> dict:
    app = db.scalar(
        select(WfhApplication)
        .where(WfhApplication.id == application_id)
        .with_for_update()
    )
    if not app or app.status != "PENDING":
        raise HTTPException(409, "WFH request is no longer actionable")
    if app.start_date < _company_today():
        ids = expire_wfh(db, app)
        db.commit()
        _dispatch_notifications(ids)
        raise HTTPException(409, "WFH request expired")
    now = datetime.now(UTC)
    chain, next_step, final_approval = advance_approval_snapshot(
        app, actor, approve, remarks, now,
    )
    ids = []
    if not approve:
        app.status = "REJECTED"
    else:
        if final_approval:
            db.scalar(
                select(EmployeeEmploymentDetails.id)
                .where(EmployeeEmploymentDetails.id == app.employee_id)
                .with_for_update()
            )
            overlap = db.scalar(
                select(LeaveApplication.id)
                .where(
                    LeaveApplication.employee_id == app.employee_id,
                    LeaveApplication.status.in_(["PENDING", "APPROVED"]),
                    LeaveApplication.start_date <= app.end_date,
                    LeaveApplication.end_date >= app.start_date,
                )
                .limit(1)
            )
            if overlap:
                raise HTTPException(
                    409, "Pending or approved leave overlaps this WFH request"
                )
            overlapping_wfh = db.scalar(
                select(WfhApplication.id)
                .where(
                    WfhApplication.employee_id == app.employee_id,
                    WfhApplication.id != app.id,
                    WfhApplication.status.in_(["PENDING", "APPROVED"]),
                    WfhApplication.start_date <= app.end_date,
                    WfhApplication.end_date >= app.start_date,
                )
                .limit(1)
            )
            if overlapping_wfh:
                raise HTTPException(
                    409, "Another pending or approved WFH request overlaps this request"
                )
            app.status, app.decided_at = "APPROVED", now
            cursor = app.start_date
            while cursor <= app.end_date:
                db.add(
                    WfhAttendance(
                        employee_id=app.employee_id,
                        application_id=app.id,
                        work_date=cursor,
                        request_period=app.request_period,
                        approved_by_user_id=actor.id,
                        approved_at=now,
                        remarks=remarks,
                    )
                )
                cursor += timedelta(days=1)
    app.approval_chain = chain
    db.add(
        WfhStatusHistory(
            application_id=app.id,
            status=app.status,
            actor_user_id=actor.id,
            remarks=remarks,
        )
    )
    employee = db.get(EmployeeEmploymentDetails, app.employee_id)
    email = (employee.company_email or employee.personal_email) if employee else None
    if not approve:
        dispatch_id = _queue_notification(
            db,
            app.id,
            email,
            "WFH request rejected",
            f"Your WFH request {app.id} was rejected. Remarks: {remarks}",
            entity_type="WFH_APPLICATION",
        )
        if dispatch_id:
            ids.append(dispatch_id)
    elif next_step:
        approver_type = next(
            (
                step["approver_type"]
                for step in chain
                if step["approver_user_id"] == str(actor.id)
                and step["status"] == "APPROVED"
            ),
            "approver",
        )
        dispatch_id = _queue_notification(
            db,
            app.id,
            email,
            "WFH approval step completed",
            (
                f"Your WFH request {app.id} was approved at the "
                f"{approver_type} level and is continuing to the next approver."
            ),
            entity_type="WFH_APPLICATION",
        )
        if dispatch_id:
            ids.append(dispatch_id)
        user = db.get(User, UUID(next_step["approver_user_id"]))
        dispatch_id = _queue_notification(
            db,
            app.id,
            user.email if user else None,
            "WFH request needs your approval",
            f"WFH request {app.id} is awaiting your approval.",
            entity_type="WFH_APPLICATION",
        )
        if dispatch_id:
            ids.append(dispatch_id)
    else:
        dispatch_id = _queue_notification(
            db,
            app.id,
            email,
            "WFH request approved",
            f"Your WFH request {app.id} has been fully approved.",
            entity_type="WFH_APPLICATION",
        )
        if dispatch_id:
            ids.append(dispatch_id)
    db.commit()
    _dispatch_notifications(ids)
    return {"id": str(app.id), "status": app.status, "approval_chain": chain}


def expire_wfh(db: Session, app: WfhApplication) -> list[UUID]:
    current = next(
        (step for step in app.approval_chain if step["status"] == "PENDING"), None
    )
    app.status, app.expired_at = "EXPIRED", datetime.now(UTC)
    app.approval_chain = [
        dict(step, status="SKIPPED")
        if step["status"] in {"PENDING", "WAITING"}
        else step
        for step in app.approval_chain
    ]
    db.add(WfhStatusHistory(application_id=app.id, status="EXPIRED"))
    employee = db.get(EmployeeEmploymentDetails, app.employee_id)
    ids = []
    email = (employee.company_email or employee.personal_email) if employee else None
    dispatch_id = _queue_notification(
        db,
        app.id,
        email,
        "WFH request expired",
        f"Your WFH request {app.id} expired before approval was completed.",
        entity_type="WFH_APPLICATION",
    )
    if dispatch_id:
        ids.append(dispatch_id)
    if current:
        approver = db.get(User, UUID(current["approver_user_id"]))
        dispatch_id = _queue_notification(
            db,
            app.id,
            approver.email if approver else None,
            "WFH request expired",
            f"WFH request {app.id} expired before your approval.",
            entity_type="WFH_APPLICATION",
        )
        if dispatch_id:
            ids.append(dispatch_id)
    return ids


def expire_overdue_wfh(db: Session) -> int:
    rows = db.scalars(
        select(WfhApplication)
        .where(
            WfhApplication.status == "PENDING",
            WfhApplication.start_date < _company_today(),
        )
        .with_for_update(skip_locked=True)
    ).all()
    ids = []
    for row in rows:
        ids.extend(expire_wfh(db, row))
    db.commit()
    _dispatch_notifications(ids)
    return len(rows)


def list_wfh_attendance(
    db: Session,
    page: int,
    page_size: int,
    from_date: date | None = None,
    to_date: date | None = None,
    search: str | None = None,
) -> dict:
    stmt = select(WfhAttendance).join(
        EmployeeEmploymentDetails,
        WfhAttendance.employee_id == EmployeeEmploymentDetails.id,
    )
    if from_date:
        stmt = stmt.where(WfhAttendance.work_date >= from_date)
    if to_date:
        stmt = stmt.where(WfhAttendance.work_date <= to_date)
    if search:
        term = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                EmployeeEmploymentDetails.first_name.ilike(term),
                EmployeeEmploymentDetails.last_name.ilike(term),
                EmployeeEmploymentDetails.employee_code.ilike(term),
                EmployeeEmploymentDetails.department_name.ilike(term),
            )
        )
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(
        stmt.add_columns(
            EmployeeEmploymentDetails.first_name,
            EmployeeEmploymentDetails.last_name,
            EmployeeEmploymentDetails.employee_code,
            EmployeeEmploymentDetails.department_name,
        )
        .order_by(WfhAttendance.work_date.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return _page(
        [
            {
                "employee_id": str(row.employee_id),
                "employee": f"{first} {last}".strip(),
                "employee_code": code,
                "department": department,
                "application_id": str(row.application_id),
                "work_date": row.work_date.isoformat(),
                "request_period": row.request_period,
                "approved_by_user_id": str(row.approved_by_user_id),
                "approved_at": row.approved_at.isoformat(),
                "remarks": row.remarks,
            }
            for row, first, last, code, department in rows
        ],
        page,
        page_size,
        total,
    )


def list_my_requests(
    db: Session,
    actor: User,
    page: int,
    page_size: int,
    *,
    status_filter: str | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
    search: str | None = None,
) -> dict:
    employee = db.scalar(
        select(EmployeeEmploymentDetails).where(
            EmployeeEmploymentDetails.user_id == actor.id,
            EmployeeEmploymentDetails.deleted_at.is_(None),
        )
    )
    if not employee:
        if has_super_admin_role(db, actor.id):
            return []
        raise HTTPException(403, "No employee profile is linked to this account")
    common = (
        LeaveApplication.employee_id.label("employee_id"),
        EmployeeEmploymentDetails.first_name.label("first_name"),
        EmployeeEmploymentDetails.last_name.label("last_name"),
        EmployeeEmploymentDetails.employee_code.label("employee_code"),
        EmployeeEmploymentDetails.department_name.label("department"),
        EmployeeEmploymentDetails.department_id.label("department_id"),
    )
    leave_query = (
        select(
            LeaveApplication.id.label("id"),
            literal("LEAVE").label("request_type"),
            *common,
            LeaveApplication.leave_type.label("leave_type"),
            LeaveApplication.start_date.label("start_date"),
            LeaveApplication.end_date.label("end_date"),
            cast(LeaveApplication.chargeable_days, String).label("chargeable_days"),
            case(
                (LeaveApplication.half_day_period.is_(None), "FULL_DAY"),
                else_=LeaveApplication.half_day_period,
            ).label("request_period"),
            LeaveApplication.half_day_period.label("half_day_period"),
            LeaveApplication.reason.label("reason"),
            LeaveApplication.status.label("status"),
            LeaveApplication.approval_chain.label("approval_chain"),
            LeaveApplication.created_at.label("created_at"),
            LeaveApplication.decided_at.label("decided_at"),
            LeaveApplication.expired_at.label("expired_at"),
            LeaveApplication.rejection_remarks.label("rejection_remarks"),
        )
        .join(
            EmployeeEmploymentDetails,
            LeaveApplication.employee_id == EmployeeEmploymentDetails.id,
        )
        .where(LeaveApplication.employee_id == employee.id)
    )
    wfh_query = (
        select(
            WfhApplication.id.label("id"),
            literal("WFH").label("request_type"),
            WfhApplication.employee_id.label("employee_id"),
            EmployeeEmploymentDetails.first_name.label("first_name"),
            EmployeeEmploymentDetails.last_name.label("last_name"),
            EmployeeEmploymentDetails.employee_code.label("employee_code"),
            EmployeeEmploymentDetails.department_name.label("department"),
            EmployeeEmploymentDetails.department_id.label("department_id"),
            literal("WFH").label("leave_type"),
            WfhApplication.start_date.label("start_date"),
            WfhApplication.end_date.label("end_date"),
            literal(None, type_=String).label("chargeable_days"),
            WfhApplication.request_period.label("request_period"),
            case(
                (WfhApplication.request_period == "FULL_DAY", None),
                else_=WfhApplication.request_period,
            ).label("half_day_period"),
            WfhApplication.reason.label("reason"),
            WfhApplication.status.label("status"),
            WfhApplication.approval_chain.label("approval_chain"),
            WfhApplication.created_at.label("created_at"),
            WfhApplication.decided_at.label("decided_at"),
            WfhApplication.expired_at.label("expired_at"),
            literal(None, type_=String).label("rejection_remarks"),
        )
        .join(
            EmployeeEmploymentDetails,
            WfhApplication.employee_id == EmployeeEmploymentDetails.id,
        )
        .where(WfhApplication.employee_id == employee.id)
    )
    combined = union_all(leave_query, wfh_query).subquery("leave_and_wfh_requests")
    stmt = select(combined)
    if status_filter:
        statuses = [value.strip().upper() for value in status_filter.split(",")]
        stmt = stmt.where(combined.c.status.in_(statuses))
    if from_date:
        stmt = stmt.where(combined.c.end_date >= from_date)
    if to_date:
        stmt = stmt.where(combined.c.start_date <= to_date)
    if search:
        term = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                combined.c.leave_type.ilike(term),
                combined.c.reason.ilike(term),
                combined.c.employee_code.ilike(term),
            )
        )
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(
        stmt.order_by(combined.c.created_at.desc(), combined.c.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    leave_ids = [row.id for row in rows if row.request_type == "LEAVE"]
    wfh_ids = [row.id for row in rows if row.request_type == "WFH"]
    history_by_id: dict[UUID, list[dict]] = {}
    history_models = []
    if leave_ids:
        history_models.extend(
            db.scalars(
                select(LeaveStatusHistory)
                .where(LeaveStatusHistory.application_id.in_(leave_ids))
                .order_by(LeaveStatusHistory.created_at)
            ).all()
        )
    if wfh_ids:
        history_models.extend(
            db.scalars(
                select(WfhStatusHistory)
                .where(WfhStatusHistory.application_id.in_(wfh_ids))
                .order_by(WfhStatusHistory.created_at)
            ).all()
        )
    for event in history_models:
        history_by_id.setdefault(event.application_id, []).append(
            {
                "status": event.status,
                "actor_user_id": str(event.actor_user_id)
                if event.actor_user_id
                else None,
                "remarks": event.remarks,
                "created_at": event.created_at.isoformat()
                if event.created_at
                else None,
            }
        )
    return _page(
        [
            {
                "id": str(row.id),
                "request_type": row.request_type,
                "employee_id": str(row.employee_id),
                "employee_name": f"{row.first_name} {row.last_name}".strip(),
                "employee_code": row.employee_code,
                "department": row.department,
                "department_id": str(row.department_id) if row.department_id else None,
                "leave_type": row.leave_type,
                "start_date": row.start_date.isoformat(),
                "end_date": row.end_date.isoformat(),
                "chargeable_days": row.chargeable_days,
                "request_period": row.request_period,
                "half_day_period": row.half_day_period,
                "reason": row.reason,
                "status": row.status,
                "approval_chain": row.approval_chain,
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "decided_at": row.decided_at.isoformat() if row.decided_at else None,
                "expired_at": row.expired_at.isoformat() if row.expired_at else None,
                "rejection_remarks": row.rejection_remarks,
                "status_history": history_by_id.get(row.id, []),
            }
            for row in rows
        ],
        page,
        page_size,
        total,
    )


def list_applications(
    db: Session,
    actor: User | None,
    page: int,
    page_size: int,
    *,
    manager: bool = False,
    admin: bool = False,
    status_filter: str | None = None,
    employee_id: UUID | None = None,
    department_id: UUID | None = None,
    leave_type: str | None = None,
    leave_types: set[str] | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
    search: str | None = None,
) -> dict:
    employee = None
    if not admin and not manager:
        employee = db.scalar(
            select(EmployeeEmploymentDetails).where(
                EmployeeEmploymentDetails.user_id == actor.id,
                EmployeeEmploymentDetails.deleted_at.is_(None),
            )
        )
    stmt = select(LeaveApplication).join(
        EmployeeEmploymentDetails,
        EmployeeEmploymentDetails.id == LeaveApplication.employee_id,
    )
    if manager:
        stmt = stmt.where(
            LeaveApplication.status == "PENDING",
            cast(LeaveApplication.approval_chain, JSONB).contains(
                [{"approver_user_id": str(actor.id), "status": "PENDING"}]
            ),
        )
    elif admin:
        pass
    elif employee:
        stmt = stmt.where(LeaveApplication.employee_id == employee.id)
    else:
        raise HTTPException(403, "No employee data scope is assigned")
    if status_filter:
        statuses = [value.strip().upper() for value in status_filter.split(",")]
        stmt = stmt.where(
            LeaveApplication.status.in_(statuses)
            if len(statuses) > 1
            else LeaveApplication.status == statuses[0]
        )
    if employee_id:
        stmt = stmt.where(LeaveApplication.employee_id == employee_id)
    if department_id:
        stmt = stmt.where(EmployeeEmploymentDetails.department_id == department_id)
    if leave_type:
        stmt = stmt.where(LeaveApplication.leave_type == leave_type)
    if leave_types:
        stmt = stmt.where(func.upper(LeaveApplication.leave_type).in_(leave_types))
    if from_date:
        stmt = stmt.where(LeaveApplication.end_date >= from_date)
    if to_date:
        stmt = stmt.where(LeaveApplication.start_date <= to_date)
    if search:
        term = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                EmployeeEmploymentDetails.first_name.ilike(term),
                EmployeeEmploymentDetails.last_name.ilike(term),
                EmployeeEmploymentDetails.employee_code.ilike(term),
                LeaveApplication.leave_type.ilike(term),
                cast(LeaveApplication.id, String).ilike(term),
                cast(LeaveApplication.approval_chain, String).ilike(term),
            )
        )
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(
        stmt.order_by(LeaveApplication.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    app_ids = [row[0].id for row in rows]
    history_rows = (
        db.scalars(
            select(LeaveStatusHistory)
            .where(LeaveStatusHistory.application_id.in_(app_ids))
            .order_by(LeaveStatusHistory.created_at)
        ).all()
        if app_ids
        else []
    )
    history_by_app: dict[UUID, list[dict]] = {}
    for history in history_rows:
        history_by_app.setdefault(history.application_id, []).append(
            {
                "status": history.status,
                "actor_user_id": (
                    str(history.actor_user_id) if history.actor_user_id else None
                ),
                "remarks": history.remarks,
                "created_at": history.created_at.isoformat(),
            }
        )
    return {
        "items": [
            {
                "id": str(x.id),
                "request_type": "LEAVE",
                "employee_id": str(x.employee_id),
                "employee_name": (
                    f"{employee_row.first_name} {employee_row.last_name}".strip()
                ),
                "employee_code": employee_row.employee_code,
                "department_id": (
                    str(employee_row.department_id)
                    if employee_row.department_id
                    else None
                ),
                "department": employee_row.department_name,
                "leave_type": x.leave_type,
                "start_date": x.start_date.isoformat(),
                "end_date": x.end_date.isoformat(),
                "half_day_period": x.half_day_period,
                "chargeable_days": str(x.chargeable_days),
                "status": x.status,
                "reason": x.reason,
                "approval_chain": x.approval_chain,
                "created_at": x.created_at.isoformat(),
                "decided_at": x.decided_at.isoformat() if x.decided_at else None,
                "expired_at": x.expired_at.isoformat() if x.expired_at else None,
                "rejection_remarks": x.rejection_remarks,
                "status_history": history_by_app.get(x.id, []),
            }
            for x, employee_row in rows
        ],
        "page": page,
        "page_size": page_size,
        "total_records": total,
        "total_pages": (total + page_size - 1) // page_size,
    }


def list_admin_balances(
    db: Session,
    page: int,
    page_size: int,
    *,
    employee_id: UUID | None = None,
    search: str | None = None,
    leave_type: str | None = None,
    leave_types: set[str] | None = None,
    department_id: UUID | None = None,
) -> dict:
    stmt = select(LeaveBalance, EmployeeEmploymentDetails).join(
        EmployeeEmploymentDetails,
        EmployeeEmploymentDetails.id == LeaveBalance.employee_id,
    )
    if employee_id:
        stmt = stmt.where(LeaveBalance.employee_id == employee_id)
    if department_id:
        stmt = stmt.where(EmployeeEmploymentDetails.department_id == department_id)
    if leave_type:
        stmt = stmt.where(LeaveBalance.leave_type == leave_type)
    if leave_types:
        stmt = stmt.where(func.upper(LeaveBalance.leave_type).in_(leave_types))
    if search:
        term = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                EmployeeEmploymentDetails.first_name.ilike(term),
                EmployeeEmploymentDetails.last_name.ilike(term),
                EmployeeEmploymentDetails.employee_code.ilike(term),
                LeaveBalance.leave_type.ilike(term),
            )
        )
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(
        stmt.order_by(EmployeeEmploymentDetails.employee_code, LeaveBalance.leave_type)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return {
        "items": [
            {
                "employee_id": str(employee.id),
                "employee_name": f"{employee.first_name} {employee.last_name}".strip(),
                "employee_code": employee.employee_code,
                "department": employee.department_name,
                "balance_id": str(balance.id),
                "policy_id": str(balance.policy_id),
                "leave_type": balance.leave_type,
                "opening": str(balance.opening),
                "accrued": str(balance.accrued),
                "used": str(balance.used),
                "pending": str(balance.pending),
                "adjustments": str(balance.adjustments),
                "available": str(available(balance)),
            }
            for balance, employee in rows
        ],
        "page": page,
        "page_size": page_size,
        "total_records": total,
        "total_pages": (total + page_size - 1) // page_size,
    }


def list_report(
    db: Session,
    report_type: str,
    page: int,
    page_size: int,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
    department_id: UUID | None = None,
    search: str | None = None,
) -> dict:
    """Return a bounded, permission-gated HR report page."""
    report_type = report_type.upper()
    if report_type in {"BALANCES", "UTILIZATION"}:
        return list_admin_balances(
            db,
            page,
            page_size,
            search=search,
            leave_types={"CL", "PL"} if report_type == "UTILIZATION" else None,
            department_id=department_id,
        )

    if report_type == "DEPARTMENT_SUMMARY":
        application_join = LeaveApplication.employee_id == EmployeeEmploymentDetails.id
        if from_date:
            application_join = application_join & (
                LeaveApplication.end_date >= from_date
            )
        if to_date:
            application_join = application_join & (
                LeaveApplication.start_date <= to_date
            )
        stmt = (
            select(
                EmployeeEmploymentDetails.department_name.label("department"),
                func.count(func.distinct(EmployeeEmploymentDetails.id)).label(
                    "employee_count"
                ),
                func.count(LeaveApplication.id).label("application_count"),
                func.coalesce(
                    func.sum(
                        case(
                            (
                                LeaveApplication.status == "APPROVED",
                                LeaveApplication.chargeable_days,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ).label("approved_days"),
                func.sum(
                    case((LeaveApplication.status == "PENDING", 1), else_=0)
                ).label("pending"),
            )
            .outerjoin(
                LeaveApplication,
                application_join,
            )
            .where(EmployeeEmploymentDetails.deleted_at.is_(None))
            .group_by(EmployeeEmploymentDetails.department_name)
        )
        if department_id:
            stmt = stmt.where(EmployeeEmploymentDetails.department_id == department_id)
        if search:
            stmt = stmt.where(
                EmployeeEmploymentDetails.department_name.ilike(f"%{search.strip()}%")
            )
        total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        rows = db.execute(
            stmt.order_by(EmployeeEmploymentDetails.department_name)
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
        items = [
            {
                "department": row.department or "Unassigned",
                "employee_count": row.employee_count,
                "application_count": row.application_count,
                "approved_days": str(row.approved_days),
                "pending": row.pending or 0,
            }
            for row in rows
        ]
        return _page(items, page, page_size, total)

    if report_type in {"HALF_DAY", "FULL_DAY"}:
        stmt = select(LeaveApplication).join(
            EmployeeEmploymentDetails,
            LeaveApplication.employee_id == EmployeeEmploymentDetails.id,
        )
        stmt = stmt.where(LeaveApplication.status == "APPROVED")
        stmt = stmt.where(
            LeaveApplication.half_day_period.is_not(None)
            if report_type == "HALF_DAY"
            else LeaveApplication.half_day_period.is_(None)
        )
        if from_date:
            stmt = stmt.where(LeaveApplication.start_date >= from_date)
        if to_date:
            stmt = stmt.where(LeaveApplication.end_date <= to_date)
        if department_id:
            stmt = stmt.where(EmployeeEmploymentDetails.department_id == department_id)
        if search:
            term = f"%{search.strip()}%"
            stmt = stmt.where(
                or_(
                    EmployeeEmploymentDetails.first_name.ilike(term),
                    EmployeeEmploymentDetails.last_name.ilike(term),
                    EmployeeEmploymentDetails.employee_code.ilike(term),
                    LeaveApplication.leave_type.ilike(term),
                )
            )
        total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        rows = db.execute(
            stmt.order_by(LeaveApplication.start_date.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
        return _page(
            [
                {
                    "employee": f"{employee.first_name} {employee.last_name}".strip(),
                    "employee_code": employee.employee_code,
                    "department": employee.department_name,
                    "leave_type": app.leave_type,
                    "start_date": app.start_date.isoformat(),
                    "end_date": app.end_date.isoformat(),
                    "duration_days": str(app.chargeable_days),
                    "day_part": app.half_day_period or "FULL_DAY",
                    "reason": app.reason,
                }
                for app, employee in rows
            ],
            page,
            page_size,
            total,
        )

    status_filter = None
    leave_type = None
    if report_type == "LEAVE_TAKEN":
        status_filter = "APPROVED"
    elif report_type == "PENDING":
        status_filter = "PENDING"
    elif report_type == "REJECTED_CANCELLED":
        status_filter = "REJECTED,CANCELLED"
    elif report_type == "LWP":
        status_filter = "APPROVED"
    else:
        raise HTTPException(422, "Unsupported leave report type")

    applications = list_applications(
        db,
        actor=None,  # admin=True removes employee scoping
        page=page,
        page_size=page_size,
        admin=True,
        status_filter=status_filter,
        department_id=department_id,
        leave_type=leave_type,
        leave_types={"LWP", "UNPAID"} if report_type == "LWP" else None,
        from_date=from_date,
        to_date=to_date,
        search=search,
    )
    if report_type == "LWP":
        # LWP is represented only when an organization has configured it as a
        # leave type; there is no payroll deduction/LWP ledger in this model.
        return applications
    return applications


def _page(items: list[dict], page: int, page_size: int, total: int) -> dict:
    return {
        "items": items,
        "page": page,
        "page_size": page_size,
        "total_records": total,
        "total_pages": (total + page_size - 1) // page_size,
    }


def list_transactions(
    db: Session, page: int, page_size: int, employee_id: UUID | None = None
) -> dict:
    stmt = select(LeaveTransaction)
    if employee_id:
        stmt = stmt.where(LeaveTransaction.employee_id == employee_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(LeaveTransaction.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return {
        "items": [
            {
                "id": str(row.id),
                "employee_id": str(row.employee_id),
                "balance_id": str(row.balance_id),
                "application_id": (
                    str(row.application_id) if row.application_id else None
                ),
                "transaction_type": row.transaction_type,
                "amount": str(row.amount),
                "remarks": row.remarks,
                "created_at": row.created_at.isoformat(),
            }
            for row in rows
        ],
        "page": page,
        "page_size": page_size,
        "total_records": total,
        "total_pages": (total + page_size - 1) // page_size,
    }


def admin_summary(db: Session) -> dict:
    today = _company_today()
    total_employees = (
        db.scalar(
            select(func.count(EmployeeEmploymentDetails.id)).where(
                EmployeeEmploymentDetails.deleted_at.is_(None),
                EmployeeEmploymentDetails.employment_status == "ACTIVE",
            )
        )
        or 0
    )
    counts = dict(
        db.execute(
            select(LeaveApplication.status, func.count(LeaveApplication.id)).group_by(
                LeaveApplication.status
            )
        ).all()
    )
    on_leave = (
        db.scalar(
            select(func.count(func.distinct(LeaveApplication.employee_id))).where(
                LeaveApplication.status == "APPROVED",
                LeaveApplication.start_date <= today,
                LeaveApplication.end_date >= today,
            )
        )
        or 0
    )
    distributions = db.execute(
        select(LeaveApplication.leave_type, func.count(LeaveApplication.id))
        .where(
            LeaveApplication.start_date <= today,
            LeaveApplication.end_date >= today,
            LeaveApplication.status == "APPROVED",
        )
        .group_by(LeaveApplication.leave_type)
        .order_by(LeaveApplication.leave_type)
    ).all()
    return {
        "total_employees": total_employees,
        "employees_currently_on_leave": on_leave,
        "pending_applications": counts.get("PENDING", 0),
        "approved_applications": counts.get("APPROVED", 0),
        "rejected_applications": counts.get("REJECTED", 0),
        "expired_applications": counts.get("EXPIRED", 0),
        "cancelled_applications": counts.get("CANCELLED", 0),
        "leave_type_distribution": [
            {"leave_type": leave_type, "count": count}
            for leave_type, count in distributions
        ],
    }


def cancel_application(db: Session, actor: User, application_id: UUID) -> dict:
    employee = db.scalar(
        select(EmployeeEmploymentDetails).where(
            EmployeeEmploymentDetails.user_id == actor.id,
            EmployeeEmploymentDetails.deleted_at.is_(None),
        )
    )
    if not employee:
        raise HTTPException(403, "No employee profile is linked to this account")
    app = db.scalar(
        select(LeaveApplication)
        .where(LeaveApplication.id == application_id)
        .with_for_update()
    )
    if app is None or app.employee_id != employee.id:
        raise HTTPException(404, "Leave application not found")
    if app.status != "PENDING":
        raise HTTPException(409, "Only pending leave applications can be cancelled")
    if app.start_date < _company_today():
        dispatch_ids = _expire(db, app)
        db.commit()
        _dispatch_notifications(dispatch_ids)
        raise HTTPException(409, "Leave application expired and cannot be cancelled")
    app.status = "CANCELLED"
    app.decided_at = datetime.now(UTC)
    chain = list(app.approval_chain)
    for step in chain:
        if step["status"] in {"PENDING", "WAITING"}:
            step["status"] = "SKIPPED"
    app.approval_chain = chain
    _release(db, app)
    db.add(
        LeaveStatusHistory(
            application_id=app.id,
            status="CANCELLED",
            actor_user_id=actor.id,
            remarks="Cancelled by employee",
        )
    )
    db.commit()
    return {"id": str(app.id), "status": app.status}


def advance_approval_snapshot(
    app, actor: User, approve: bool, remarks: str | None, now: datetime,
) -> tuple[list[dict], dict | None, bool]:
    """Make one decision against the request's saved sequential approver chain."""
    chain = [dict(step) for step in app.approval_chain]
    current = next((step for step in chain if step["status"] == "PENDING"), None)
    if not current or current["approver_user_id"] != str(actor.id):
        raise HTTPException(
            403, "This request is not assigned to you at its current approval level"
        )
    if not approve and not (remarks or "").strip():
        raise HTTPException(422, "Rejection remarks are required")
    current["acted_by_user_id"] = str(actor.id)
    current["status"] = "APPROVED" if approve else "REJECTED"
    current["remarks"], current["acted_at"] = remarks, now.isoformat()
    if not approve:
        for step in chain:
            if step["status"] == "WAITING":
                step["status"] = "SKIPPED"
        return chain, None, False
    nxt = next((step for step in chain if step["status"] == "WAITING"), None)
    if nxt:
        nxt["status"] = "PENDING"
        return chain, nxt, False
    return chain, None, True


def decide(
    db: Session, actor: User, application_id: UUID, approve: bool, remarks: str | None
):
    app = db.scalar(
        select(LeaveApplication)
        .where(LeaveApplication.id == application_id)
        .with_for_update()
    )
    if not app or app.status != "PENDING":
        raise HTTPException(409, "Application is no longer actionable")
    if app.start_date < _company_today():
        dispatch_ids = _expire(db, app)
        db.commit()
        _dispatch_notifications(dispatch_ids)
        raise HTTPException(409, "Leave application expired")
    chain, nxt, final_approval = advance_approval_snapshot(
        app, actor, approve, remarks, datetime.now(UTC),
    )
    if not approve:
        app.status = "REJECTED"
        app.rejection_remarks = remarks
        _release(db, app)
    else:
        if final_approval:
            db.scalar(
                select(EmployeeEmploymentDetails.id)
                .where(EmployeeEmploymentDetails.id == app.employee_id)
                .with_for_update()
            )
            conflicting_wfh = db.scalar(
                select(WfhApplication.id)
                .where(
                    WfhApplication.employee_id == app.employee_id,
                    WfhApplication.status.in_(["PENDING", "APPROVED"]),
                    WfhApplication.start_date <= app.end_date,
                    WfhApplication.end_date >= app.start_date,
                )
                .limit(1)
            )
            if conflicting_wfh:
                raise HTTPException(
                    409,
                    "A pending or approved WFH request overlaps this leave application",
                )
            app.status = "APPROVED"
            app.decided_at = datetime.now(UTC)
            if app.leave_type.upper() != "LWP":
                b = _balance(
                    db, app.employee_id, app.policy_id, app.leave_type, lock=True
                )
                b.pending -= app.chargeable_days
                b.used += app.chargeable_days
                db.add(
                    LeaveTransaction(
                        employee_id=app.employee_id,
                        balance_id=b.id,
                        application_id=app.id,
                        transaction_type="LEAVE_DEDUCTION",
                        amount=-app.chargeable_days,
                        idempotency_key=f"deduct:{app.id}",
                    )
                )
    app.approval_chain = chain
    dispatch_ids: list[UUID] = []
    employee = db.get(EmployeeEmploymentDetails, app.employee_id)
    employee_email = (
        (employee.company_email or employee.personal_email) if employee else None
    )
    if not approve:
        email_id = _queue_notification(
            db,
            app.id,
            employee_email,
            "Leave request rejected",
            f"Your leave request {app.id} was rejected. Remarks: {remarks}",
        )
        if email_id:
            dispatch_ids.append(email_id)
    elif nxt:
        next_user = db.get(User, UUID(nxt["approver_user_id"]))
        email_id = _queue_notification(
            db,
            app.id,
            next_user.email if next_user else None,
            "Leave request needs your approval",
            f"Leave request {app.id} is awaiting your approval.",
        )
        if email_id:
            dispatch_ids.append(email_id)
    else:
        email_id = _queue_notification(
            db,
            app.id,
            employee_email,
            "Leave request approved",
            f"Your leave request {app.id} has been fully approved.",
        )
        if email_id:
            dispatch_ids.append(email_id)
    db.add(
        LeaveStatusHistory(
            application_id=app.id,
            status=app.status,
            actor_user_id=actor.id,
            remarks=remarks,
        )
    )
    db.commit()
    _dispatch_notifications(dispatch_ids)
    return {"id": str(app.id), "status": app.status, "approval_chain": chain}


def _release(db, app):
    if app.leave_type.upper() == "LWP":
        return
    key = f"release:{app.id}"
    if db.scalar(
        select(LeaveTransaction.id).where(LeaveTransaction.idempotency_key == key)
    ):
        return
    b = _balance(db, app.employee_id, app.policy_id, app.leave_type, lock=True)
    b.pending = max(Decimal(0), Decimal(b.pending) - app.chargeable_days)
    db.add(
        LeaveTransaction(
            employee_id=app.employee_id,
            balance_id=b.id,
            application_id=app.id,
            transaction_type="RESERVATION_RELEASE",
            amount=-app.chargeable_days,
            idempotency_key=key,
        )
    )


def _expire(db, app) -> list[UUID]:
    chain = list(app.approval_chain)
    current = next((row for row in chain if row.get("status") == "PENDING"), None)
    app.status = "EXPIRED"
    app.expired_at = datetime.now(UTC)
    for step in chain:
        if step["status"] in {"PENDING", "WAITING"}:
            step["status"] = "SKIPPED"
    app.approval_chain = chain
    _release(db, app)
    db.add(LeaveStatusHistory(application_id=app.id, status="EXPIRED"))
    dispatch_ids = []
    employee = db.get(EmployeeEmploymentDetails, app.employee_id)
    email_id = _queue_notification(
        db,
        app.id,
        (employee.company_email or employee.personal_email) if employee else None,
        "Leave request expired",
        (
            f"Your leave request {app.id} expired because its start date "
            "passed before approval."
        ),
    )
    if email_id:
        dispatch_ids.append(email_id)
    if current:
        approver = db.get(User, UUID(current["approver_user_id"]))
        email_id = _queue_notification(
            db,
            app.id,
            approver.email if approver else None,
            "Leave request expired",
            f"Leave request {app.id} expired before your approval was completed.",
        )
        if email_id:
            dispatch_ids.append(email_id)
    return dispatch_ids


def expire_overdue(db: Session) -> int:
    rows = db.scalars(
        select(LeaveApplication)
        .where(
            LeaveApplication.status == "PENDING",
            LeaveApplication.start_date < _company_today(),
        )
        .with_for_update(skip_locked=True)
    ).all()
    dispatch_ids = []
    for app in rows:
        dispatch_ids.extend(_expire(db, app))
    db.commit()
    _dispatch_notifications(dispatch_ids)
    return len(rows)


def adjust(
    db: Session,
    employee_id: UUID,
    policy_id: UUID,
    leave_type: str,
    amount: Decimal,
    remarks: str,
    actor: User,
):
    if not remarks.strip():
        raise HTTPException(422, "Adjustment remarks are required")
    b = _balance(db, employee_id, policy_id, leave_type, lock=True)
    b.adjustments += amount
    db.add(
        LeaveTransaction(
            employee_id=employee_id,
            balance_id=b.id,
            transaction_type="HR_ADJUSTMENT",
            amount=amount,
            remarks=remarks,
            idempotency_key=f"adjust:{uuid4()}",
            created_by_user_id=actor.id,
        )
    )
    employee = db.get(EmployeeEmploymentDetails, employee_id)
    dispatch_id = None
    if employee:
        dispatch_id = _queue_notification(
            db,
            b.id,
            employee.company_email or employee.personal_email,
            "Leave balance adjusted",
            f"Your {leave_type} balance was adjusted by {amount}. Remarks: {remarks}",
            entity_type="LEAVE_BALANCE",
        )
    db.commit()
    if dispatch_id:
        _dispatch_notifications([dispatch_id])
    return {"balance_id": str(b.id), "available": str(available(b))}
