"""Leave policy, balance, request and approval operations."""

from calendar import monthrange
from datetime import date, timedelta
import logging
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.models.attendance import DailyAttendance
from app.models.hrms import EmployeeEmploymentDetails, User
from app.models.leave import (
    EmployeeLeaveBalance,
    LeaveApprovalHistory,
    LeaveBalanceAdjustment,
    LeavePolicy,
    LeaveRequestRecord,
    LeaveTransaction,
)
from app.models.project import Project, ProjectManager, ProjectMember
from app.services import email_dispatch
from app.services.authorization_service import has_super_admin_role

logger = logging.getLogger(__name__)


def _leave_project_name(db: Session, employee_id: UUID) -> str:
    projects = db.scalars(
        select(Project)
        .join(ProjectMember, ProjectMember.project_id == Project.id)
        .where(ProjectMember.employee_id == employee_id, ProjectMember.is_active.is_(True))
        .order_by(Project.project_name)
    ).all()
    return ", ".join(project.project_name for project in projects) if projects else "Not assigned"


def _queue_leave_email(
    db: Session,
    *,
    request: LeaveRequestRecord,
    recipient: str | None,
    template_key: str,
    variables: dict,
) -> UUID | None:
    if not recipient:
        return None
    try:
        return email_dispatch.enqueue(
            db,
            entity_type="LEAVE_REQUEST",
            entity_id=request.id,
            recipient=recipient,
            template_key=template_key,
            variables=variables,
        ).id
    except Exception:
        logger.exception("Unable to queue leave email", extra={"request_id": str(request.id), "template_key": template_key})
        return None


def _dispatch_leave_emails(dispatch_ids: list[UUID]) -> None:
    for dispatch_id in dispatch_ids:
        try:
            email_dispatch.dispatch(dispatch_id)
        except Exception:
            logger.exception("Unable to dispatch leave email", extra={"dispatch_id": str(dispatch_id)})


def _queue_leave_submission_notifications(
    db: Session, request: LeaveRequestRecord, employee: EmployeeEmploymentDetails
) -> list[UUID]:
    project_name = _leave_project_name(db, employee.id)
    manager_ids = list(dict.fromkeys(
        manager_id for manager_id in (
            request.project_manager_employee_id,
            request.reporting_manager_employee_id,
        ) if manager_id is not None
    ))
    variables = {
        "manager_name": "Manager",
        "employee_name": f"{employee.first_name} {employee.last_name}".strip(),
        "employee_id": employee.employee_code,
        "project_name": project_name,
        "leave_type": request.leave_type,
        "from_date": request.from_date.isoformat(),
        "to_date": request.to_date.isoformat(),
        "days": float(request.days),
        "leave_reason": request.reason,
    }
    dispatch_ids = []
    for manager_id in manager_ids:
        manager = db.get(EmployeeEmploymentDetails, manager_id)
        manager_email = (
            manager.company_email or manager.user.email or manager.personal_email
            if manager else None
        )
        if not manager_email:
            continue
        manager_variables = {**variables, "manager_name": f"{manager.first_name} {manager.last_name}".strip()}
        dispatch_id = _queue_leave_email(
            db, request=request, recipient=manager_email,
            template_key="LEAVE_REQUEST_MANAGER",
            variables=manager_variables,
        )
        if dispatch_id:
            dispatch_ids.append(dispatch_id)
    return dispatch_ids


def _queue_leave_rejection_notification(
    db: Session, request: LeaveRequestRecord, employee: EmployeeEmploymentDetails,
    manager_name: str,
) -> UUID | None:
    return _queue_leave_email(
        db,
        request=request,
        recipient=employee.personal_email,
        template_key="LEAVE_REQUEST_REJECTED",
        variables={
            "employee_name": f"{employee.first_name} {employee.last_name}".strip(),
            "manager_name": manager_name or "Your manager",
            "employee_id": employee.employee_code,
            "project_name": _leave_project_name(db, employee.id),
            "leave_type": request.leave_type,
            "from_date": request.from_date.isoformat(),
            "to_date": request.to_date.isoformat(),
            "days": float(request.days),
        },
    )


def commit_read_initialization(db: Session) -> None:
    """Commit idempotent balance rows initialized by read endpoints."""
    db.commit()


def active_policy(db: Session) -> LeavePolicy:
    today = date.today()
    row = db.scalar(
        select(LeavePolicy)
        .where(
            LeavePolicy.active.is_(True),
            LeavePolicy.effective_date <= today,
            LeavePolicy.financial_year_start <= today,
            LeavePolicy.financial_year_end >= today,
        )
        .order_by(LeavePolicy.effective_date.desc(), LeavePolicy.version.desc())
    )
    if row is None:
        raise HTTPException(409, "No active leave policy is configured")
    return row


def _months_later(value: date, months: int) -> date:
    month = value.month - 1 + months
    year = value.year + month // 12
    month = month % 12 + 1
    return date(year, month, min(value.day, monthrange(year, month)[1]))


WEEKDAY_NAMES = ("MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY")


def weekly_off_weekdays(policy: LeavePolicy | None) -> set[int]:
    """Resolve configured weekly off days; legacy policies default to Sunday."""
    configured = (policy.settings or {}).get("weekly_off_days") if policy else None
    if not isinstance(configured, list):
        configured = ["SUNDAY"]
    names = {str(day).strip().upper() for day in configured}
    return {index for index, name in enumerate(WEEKDAY_NAMES) if name in names}


def policy_holiday_dates(policy: LeavePolicy | None) -> set[date]:
    """Resolve named or legacy ISO public-holiday values from policy settings."""
    values = ((policy.settings or {}).get("public_holidays") if policy else None) or []
    holidays: set[date] = set()
    for value in values:
        raw_date = value.get("date") if isinstance(value, dict) else value
        if not isinstance(raw_date, str):
            continue
        try:
            start = date.fromisoformat(raw_date)
            raw_end = value.get("end_date", raw_date) if isinstance(value, dict) else raw_date
            end = date.fromisoformat(raw_end) if isinstance(raw_end, str) else start
            if end < start:
                logger.warning("Ignoring reversed public holiday range in leave policy: %s - %s", raw_date, raw_end)
                continue
            holidays.update(start + timedelta(days=offset) for offset in range((end - start).days + 1))
        except ValueError:
            logger.warning("Ignoring invalid public holiday date in leave policy: %s", raw_date)
    return holidays


def working_days_between(
    start: date,
    end: date,
    weekly_off_days: set[int] | None = None,
    holidays: set[date] | None = None,
) -> int:
    """Count scheduled workdays excluding weekly offs and policy holidays."""
    if end < start:
        return 0
    off_days = {6} if weekly_off_days is None else weekly_off_days
    holiday_dates = holidays or set()
    return sum(
        1
        for offset in range((end - start).days + 1)
        if (day := start + timedelta(days=offset)).weekday() not in off_days
        and day not in holiday_dates
    )


def leave_days_for_range(
    start: date,
    end: date,
    half_day: bool = False,
    weekly_off_days: set[int] | None = None,
    holidays: set[date] | None = None,
) -> Decimal:
    """Return the debitable leave duration for an inclusive date range."""
    if end < start:
        return Decimal("0")
    if half_day:
        off_days = {6} if weekly_off_days is None else weekly_off_days
        if start != end or start.weekday() in off_days or start in (holidays or set()):
            return Decimal("0")
        return Decimal("0.5")
    return Decimal(working_days_between(start, end, weekly_off_days, holidays))


def required_advance_notice_days(leave_type: str, days: Decimal) -> int:
    if leave_type == "SL" or days == Decimal("0.5"):
        return 0
    return 6 if days >= Decimal("2") else 3


def entitlement(
    db: Session,
    employee: EmployeeEmploymentDetails,
    policy: LeavePolicy,
    leave_type: str,
) -> Decimal:
    if leave_type == "CL":
        # CL is earned monthly after its service eligibility date; the daily
        # accrual job adds credits to the balance ledger.
        return Decimal("0")
    if leave_type == "PL":
        eligible = _months_later(
            employee.employment_start_date, policy.pl_eligibility_months
        )
        return (
            Decimal(0) if eligible > date.today() else Decimal(0)
        )  # earned through verified working-day ledger
    return Decimal(0)


def initialize_employee_balances(
    db: Session, employee: EmployeeEmploymentDetails
) -> None:
    today = date.today()
    policy = db.scalar(
        select(LeavePolicy)
        .where(
            LeavePolicy.active.is_(True),
            LeavePolicy.effective_date <= today,
            LeavePolicy.financial_year_start <= today,
            LeavePolicy.financial_year_end >= today,
        )
        .order_by(LeavePolicy.effective_date.desc(), LeavePolicy.version.desc())
    )
    if policy is None:
        return
    for leave_type in policy.leave_types:
        if leave_type == "SL":
            continue  # Sick leave is unpaid and never has a balance row.
        if db.scalar(
            select(EmployeeLeaveBalance.id).where(
                EmployeeLeaveBalance.employee_id == employee.id,
                EmployeeLeaveBalance.policy_id == policy.id,
                EmployeeLeaveBalance.leave_type == leave_type,
            )
        ):
            continue
        db.add(
            EmployeeLeaveBalance(
                employee_id=employee.id,
                policy_id=policy.id,
                leave_type=leave_type,
                entitlement=entitlement(db, employee, policy, leave_type),
                consumed=0,
                pending=0,
                adjustments=0,
            )
        )


def balance_payload(
    db: Session, employee_id: UUID, policy: LeavePolicy | None = None
) -> list[dict]:
    policy = policy or active_policy(db)
    employee = db.get(EmployeeEmploymentDetails, employee_id)
    if employee:
        initialize_employee_balances(db, employee)
        db.flush()
    balances = db.scalars(
        select(EmployeeLeaveBalance).where(
            EmployeeLeaveBalance.employee_id == employee_id,
            EmployeeLeaveBalance.policy_id == policy.id,
        )
    ).all()
    result = []
    same_year_policy_ids = select(LeavePolicy.id).where(
        LeavePolicy.financial_year_start == policy.financial_year_start,
        LeavePolicy.financial_year_end == policy.financial_year_end,
    )
    for b in balances:
        if b.leave_type == "SL":
            continue
        consumed, adjustments, pending, available = _balance_totals(
            db, employee_id, b, policy, same_year_policy_ids
        )
        earned = float(b.entitlement)
        if (
            b.leave_type == "CL"
            and employee is not None
            and date.today()
            < _months_later(
                employee.employment_start_date,
                getattr(policy, "cl_eligibility_months", 3),
            )
        ):
            earned = 0.0
            available = Decimal("0")
        result.append(
            {
                "leave_type": b.leave_type,
                "entitlement": earned,
                "earned": earned,
                "consumed": float(consumed),
                "pending": float(pending),
                "adjustments": float(adjustments),
                "available": float(available),
            }
        )
    return result


def _balance_totals(
    db: Session,
    employee_id: UUID,
    balance: EmployeeLeaveBalance,
    policy: LeavePolicy,
    same_year_policy_ids=None,
) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    """Return consumed, adjustments, pending reservation, and spendable balance."""
    if same_year_policy_ids is None:
        same_year_policy_ids = select(LeavePolicy.id).where(
            LeavePolicy.financial_year_start == policy.financial_year_start,
            LeavePolicy.financial_year_end == policy.financial_year_end,
        )
    prior_consumed, prior_adjustments = _prior_policy_balance_effects(
        db, employee_id, policy, balance.leave_type
    )
    consumed = Decimal(str(balance.consumed)) + prior_consumed
    adjustments = Decimal(str(balance.adjustments)) + prior_adjustments
    pending = Decimal(str(db.scalar(
        select(func.coalesce(func.sum(LeaveRequestRecord.days), 0)).where(
            LeaveRequestRecord.employee_id == employee_id,
            LeaveRequestRecord.policy_id.in_(same_year_policy_ids),
            LeaveRequestRecord.leave_type == balance.leave_type,
            LeaveRequestRecord.status == "PENDING",
        )
    ) or 0))
    available = Decimal(str(balance.entitlement)) + adjustments - consumed - pending
    return consumed, adjustments, pending, available


def _prior_policy_balance_effects(
    db: Session,
    employee_id: UUID,
    policy: LeavePolicy,
    leave_type: str,
) -> tuple[Decimal, Decimal]:
    """Return net consumption and adjustments from earlier versions this FY."""
    net_consumption = func.coalesce(
        func.sum(
            case(
                (LeaveTransaction.transaction_type == "DEBIT", LeaveTransaction.days),
                (LeaveTransaction.transaction_type == "REVERSAL", -LeaveTransaction.days),
                else_=Decimal("0"),
            )
        ),
        Decimal("0"),
    )
    consumed = db.scalar(
        select(net_consumption)
        .select_from(LeaveTransaction)
        .join(
            EmployeeLeaveBalance,
            EmployeeLeaveBalance.id == LeaveTransaction.balance_id,
        )
        .join(LeavePolicy, LeavePolicy.id == EmployeeLeaveBalance.policy_id)
        .where(
            LeaveTransaction.employee_id == employee_id,
            LeaveTransaction.request_id.is_not(None),
            LeaveTransaction.transaction_type.in_(["DEBIT", "REVERSAL"]),
            EmployeeLeaveBalance.leave_type == leave_type,
            EmployeeLeaveBalance.policy_id != policy.id,
            LeavePolicy.financial_year_start == policy.financial_year_start,
            LeavePolicy.financial_year_end == policy.financial_year_end,
        )
    ) or Decimal("0")
    adjustments = db.scalar(
        select(func.coalesce(func.sum(LeaveBalanceAdjustment.adjustment_amount), 0))
        .select_from(LeaveBalanceAdjustment)
        .join(
            EmployeeLeaveBalance,
            EmployeeLeaveBalance.id == LeaveBalanceAdjustment.balance_id,
        )
        .join(LeavePolicy, LeavePolicy.id == EmployeeLeaveBalance.policy_id)
        .where(
            LeaveBalanceAdjustment.employee_id == employee_id,
            EmployeeLeaveBalance.leave_type == leave_type,
            EmployeeLeaveBalance.policy_id != policy.id,
            LeavePolicy.financial_year_start == policy.financial_year_start,
            LeavePolicy.financial_year_end == policy.financial_year_end,
        )
    ) or Decimal("0")
    return Decimal(str(consumed)), Decimal(str(adjustments))


def adjust_balance(
    db: Session, admin: User, employee_id: UUID, leave_type: str,
    amount: Decimal, reason: str, idempotency_key: str, adjustment_type: str,
) -> dict:
    """Apply an auditable adjustment using a ledger entry and row lock."""
    reason = reason.strip()
    if not reason:
        raise HTTPException(422, "Adjustment reason is required")
    if (
        amount == 0
        or amount * 2 != (amount * 2).to_integral_value()
        or adjustment_type not in {"CREDIT", "DEBIT", "CORRECTION"}
    ):
        raise HTTPException(
            422, "Adjustments must use 0.5-day increments and a valid type"
        )
    try:
        existing = db.scalar(select(LeaveBalanceAdjustment).where(LeaveBalanceAdjustment.idempotency_key == idempotency_key))
        if existing:
            raise HTTPException(409, "Adjustment submission was already processed")
        policy = active_policy(db)
        balance = db.scalar(select(EmployeeLeaveBalance).where(
            EmployeeLeaveBalance.employee_id == employee_id,
            EmployeeLeaveBalance.policy_id == policy.id,
            EmployeeLeaveBalance.leave_type == leave_type,
        ).with_for_update())
        if balance is None:
            raise HTTPException(404, "Employee leave balance not found")
        _, _, _, previous = _balance_totals(db, employee_id, balance, policy)
        delta = abs(amount) if adjustment_type == "CREDIT" else -abs(amount) if adjustment_type == "DEBIT" else amount
        new_balance = previous + delta
        if new_balance < 0:
            raise HTTPException(409, "Adjustment cannot make available balance negative")
        balance.adjustments += delta
        audit = LeaveBalanceAdjustment(employee_id=employee_id, balance_id=balance.id, admin_user_id=admin.id, previous_balance=previous, adjustment_amount=delta, new_balance=new_balance, adjustment_type=adjustment_type, reason=reason, idempotency_key=idempotency_key)
        db.add(audit)
        db.flush()
        db.add(LeaveTransaction(employee_id=employee_id, balance_id=balance.id, adjustment_id=audit.id, transaction_type=adjustment_type, days=abs(delta), transaction_date=date.today(), idempotency_key=f"ADJUSTMENT:{idempotency_key}", remarks=reason))
        db.commit()
        return {"id": str(audit.id), "employee_id": str(employee_id), "leave_type": leave_type, "previous_balance": float(previous), "adjustment_amount": float(delta), "new_balance": float(new_balance), "adjustment_type": adjustment_type, "reason": reason, "admin_user_id": str(admin.id), "created_at": audit.created_at.isoformat() if audit.created_at else None}
    except BaseException:
        db.rollback()
        raise


def adjustment_history(db: Session, employee_id: UUID) -> list[dict]:
    rows = db.scalars(select(LeaveBalanceAdjustment).where(LeaveBalanceAdjustment.employee_id == employee_id).order_by(LeaveBalanceAdjustment.created_at.desc())).all()
    return [{"id": str(r.id), "balance_id": str(r.balance_id), "previous_balance": float(r.previous_balance), "adjustment_amount": float(r.adjustment_amount), "new_balance": float(r.new_balance), "adjustment_type": r.adjustment_type, "reason": r.reason, "admin_user_id": str(r.admin_user_id), "created_at": r.created_at.isoformat()} for r in rows]


def transaction_history(db: Session, employee_id: UUID) -> list[dict]:
    rows = db.scalars(select(LeaveTransaction).where(LeaveTransaction.employee_id == employee_id).order_by(LeaveTransaction.transaction_date.desc())).all()
    return [{"id": str(r.id), "leave_type": db.get(EmployeeLeaveBalance, r.balance_id).leave_type, "transaction_type": r.transaction_type, "days": float(r.days), "date": r.transaction_date.isoformat(), "remarks": r.remarks} for r in rows]


def project_manager_for_employee(db: Session, employee_id: UUID) -> UUID | None:
    return db.scalar(
        select(ProjectManager.manager_employee_id)
        .join(ProjectMember, ProjectMember.project_id == ProjectManager.project_id)
        .where(
            ProjectMember.employee_id == employee_id,
            ProjectMember.is_active.is_(True),
            ProjectManager.is_active.is_(True),
        )
        .limit(1)
    )


def approval_chain(
    project_manager_id: UUID | None, reporting_manager_id: UUID | None
) -> list[tuple[int, UUID]]:
    """Return manager decisions in workflow order."""
    chain: list[tuple[int, UUID]] = []
    if project_manager_id is not None:
        chain.append((1, project_manager_id))
    if reporting_manager_id is not None and reporting_manager_id != project_manager_id:
        chain.append((2 if project_manager_id is not None else 1, reporting_manager_id))
    return chain


def approval_transition(
    *,
    current_level: int,
    project_manager_id: UUID | None,
    reporting_manager_id: UUID | None,
    decision: str,
    is_cancellation: bool = False,
    requires_management_approval: bool = False,
) -> tuple[int, str]:
    """Return the next approval level and request status for one decision."""
    if decision == "REJECT":
        return current_level, "APPROVED" if is_cancellation else "REJECTED"
    if current_level == 0:
        return current_level, "CANCELLED" if is_cancellation else "APPROVED"
    if (
        current_level == 1
        and project_manager_id is not None
        and reporting_manager_id is not None
        and reporting_manager_id != project_manager_id
    ):
        return 2, "CANCEL_PENDING" if is_cancellation else "PENDING"
    if current_level in {1, 2} and requires_management_approval:
        return 0, "CANCEL_PENDING" if is_cancellation else "PENDING"
    return current_level, "CANCELLED" if is_cancellation else "APPROVED"


def _sync_approved_leave_to_attendance(
    db: Session, request: LeaveRequestRecord, policy: LeavePolicy | None = None
) -> None:
    """Persist approved leave for workdays; weekly offs and holidays stay untouched."""
    off_days = weekly_off_weekdays(policy)
    holidays = policy_holiday_dates(policy)
    current = request.from_date
    while current <= request.to_date:
        if current.weekday() not in off_days and current not in holidays:
            row = db.scalar(
                select(DailyAttendance)
                .where(
                    DailyAttendance.employee_id == request.employee_id,
                    DailyAttendance.work_date == current,
                )
                .with_for_update()
            )
            if row is None:
                db.add(
                    DailyAttendance(
                        employee_id=request.employee_id,
                        work_date=current,
                        worked_minutes=240 if request.half_day else 0,
                        status="on_leave",
                        source="manual",
                        manual_override=True,
                        adjustment_history=[
                            {"kind": "approved_leave", "request_id": str(request.id)}
                        ],
                        remarks=f"Approved {request.leave_type} leave",
                    )
                )
            elif row.finalized_at is None and not row.manual_override:
                row.status = "on_leave"
                row.worked_minutes = (
                    min(row.worked_minutes, 240) if request.half_day else 0
                )
                row.source = "manual"
                row.manual_override = True
                row.remarks = f"Approved {request.leave_type} leave"
                row.adjustment_history = [
                    *(row.adjustment_history or []),
                    {"kind": "approved_leave", "request_id": str(request.id)},
                ]
        current += timedelta(days=1)


def _cl_credit_dates(
    employment_start: date, policy: LeavePolicy, as_of: date
) -> list[date]:
    """Return eligible monthly CL anniversaries inside this policy period."""
    eligibility_month = getattr(policy, "cl_eligibility_months", 3)
    policy_start = max(policy.financial_year_start, policy.effective_date)
    latest_credit_date = min(as_of, policy.financial_year_end)
    offset = 0
    while _months_later(employment_start, eligibility_month + offset) < policy_start:
        offset += 1

    dates: list[date] = []
    while True:
        credit_date = _months_later(employment_start, eligibility_month + offset)
        if credit_date > latest_credit_date:
            break
        dates.append(credit_date)
        offset += 1
    return dates


def accrue_privilege_leave(db: Session, *, as_of: date | None = None) -> dict:
    """Idempotently accrue monthly CL and chain-based PL from approved records."""
    as_of = as_of or date.today()
    try:
        policy = active_policy(db)
        employees = db.scalars(
            select(EmployeeEmploymentDetails).where(
                EmployeeEmploymentDetails.deleted_at.is_(None),
                EmployeeEmploymentDetails.employment_status == "ACTIVE",
            )
        ).all()
        credited = 0
        weekly_offs = weekly_off_weekdays(policy)
        holidays = policy_holiday_dates(policy)
        cl_cap = Decimal(str(policy.cl_annual_entitlement or 0))
        pl_threshold = max(1, int(policy.pl_working_days_per_credit))
        for employee in employees:
            initialize_employee_balances(db, employee)

            if "CL" in policy.leave_types and cl_cap >= 1:
                cl_balance = db.scalar(
                    select(EmployeeLeaveBalance)
                    .where(
                        EmployeeLeaveBalance.employee_id == employee.id,
                        EmployeeLeaveBalance.policy_id == policy.id,
                        EmployeeLeaveBalance.leave_type == "CL",
                    )
                    .with_for_update()
                )
                if cl_balance is not None:
                    all_credit_dates = _cl_credit_dates(
                        employee.employment_start_date, policy, as_of
                    )
                    credit_dates = all_credit_dates[: int(cl_cap)]
                    credit_prefix = f"CL:{employee.id}:{policy.id}:"
                    existing_cl_keys = db.scalars(
                        select(LeaveTransaction.idempotency_key).where(
                            LeaveTransaction.employee_id == employee.id,
                            LeaveTransaction.balance_id == cl_balance.id,
                            LeaveTransaction.transaction_type == "CREDIT",
                            LeaveTransaction.idempotency_key.like(f"{credit_prefix}%"),
                        )
                    ).all()
                    opening_key = f"CL-OPENING:{employee.id}:{policy.id}"
                    if not existing_cl_keys and not db.scalar(
                        select(LeaveTransaction.id).where(
                            LeaveTransaction.idempotency_key == opening_key
                        )
                    ):
                        # Rebase legacy up-front CL grants to the monthly
                        # schedule while preserving already consumed leave.
                        prior_consumed, _ = _prior_policy_balance_effects(
                            db, employee.id, policy, "CL"
                        )
                        earned_to_date = Decimal(len(credit_dates))
                        opening_entitlement = max(
                            Decimal(str(cl_balance.consumed)) + prior_consumed,
                            earned_to_date,
                        )
                        preserved_consumption = opening_entitlement - earned_to_date
                        cl_balance.entitlement = opening_entitlement
                        for credit_date in credit_dates:
                            key = f"{credit_prefix}{credit_date.isoformat()}"
                            db.add(
                                LeaveTransaction(
                                    employee_id=employee.id,
                                    balance_id=cl_balance.id,
                                    transaction_type="CREDIT",
                                    days=Decimal("1.00"),
                                    transaction_date=credit_date,
                                    idempotency_key=key,
                                    remarks=f"Monthly CL credit after {getattr(policy, 'cl_eligibility_months', 3)} months of service",
                                )
                            )
                        if preserved_consumption > 0:
                            db.add(
                                LeaveTransaction(
                                    employee_id=employee.id,
                                    balance_id=cl_balance.id,
                                    transaction_type="CREDIT",
                                    days=preserved_consumption,
                                    transaction_date=policy.effective_date,
                                    idempotency_key=opening_key,
                                    remarks="Preserved prior CL consumption during monthly accrual transition",
                                )
                            )
                        credited += len(credit_dates)
                    else:
                        existing_cl_keys = set(existing_cl_keys)
                        for credit_date in credit_dates:
                            key = f"{credit_prefix}{credit_date.isoformat()}"
                            if key in existing_cl_keys:
                                continue
                            if cl_balance.entitlement + Decimal("1") > cl_cap:
                                break
                            cl_balance.entitlement += Decimal("1.00")
                            db.add(
                                LeaveTransaction(
                                    employee_id=employee.id,
                                    balance_id=cl_balance.id,
                                    transaction_type="CREDIT",
                                    days=Decimal("1.00"),
                                    transaction_date=credit_date,
                                    idempotency_key=key,
                                    remarks=f"Monthly CL credit after {getattr(policy, 'cl_eligibility_months', 3)} months of service",
                                )
                            )
                            credited += 1

            eligible_date = _months_later(
                employee.employment_start_date, policy.pl_eligibility_months
            )
            pl_balance = db.scalar(
                select(EmployeeLeaveBalance)
                .where(
                    EmployeeLeaveBalance.employee_id == employee.id,
                    EmployeeLeaveBalance.policy_id == policy.id,
                    EmployeeLeaveBalance.leave_type == "PL",
                )
                .with_for_update()
            ) if "PL" in policy.leave_types else None
            if pl_balance is None or eligible_date > as_of:
                continue

            # The job runs early daily, before today's work can be finalized.
            attendance_through = min(as_of - timedelta(days=1), policy.financial_year_end)
            if attendance_through < eligible_date:
                continue
            attendance_rows = db.scalars(
                select(DailyAttendance).where(
                    DailyAttendance.employee_id == employee.id,
                    DailyAttendance.work_date >= eligible_date,
                    DailyAttendance.work_date <= attendance_through,
                ).order_by(DailyAttendance.work_date)
            ).all()
            attendance_by_date = {row.work_date: row for row in attendance_rows}
            approved_leaves = db.scalars(
                select(LeaveRequestRecord).where(
                    LeaveRequestRecord.employee_id == employee.id,
                    LeaveRequestRecord.status == "APPROVED",
                    LeaveRequestRecord.to_date >= eligible_date,
                    LeaveRequestRecord.from_date <= attendance_through,
                )
            ).all()
            leave_dates: set[date] = set()
            for request in approved_leaves:
                start = max(request.from_date, eligible_date)
                end = min(request.to_date, attendance_through)
                leave_dates.update(
                    start + timedelta(days=offset)
                    for offset in range((end - start).days + 1)
                )

            legacy_prefix = f"PL:{employee.id}:{policy.id}:"
            prior_pl_keys = db.scalars(
                select(LeaveTransaction.idempotency_key).where(
                    LeaveTransaction.employee_id == employee.id,
                    LeaveTransaction.balance_id == pl_balance.id,
                    LeaveTransaction.transaction_type == "CREDIT",
                    LeaveTransaction.idempotency_key.like(f"{legacy_prefix}%"),
                )
            ).all()
            legacy_credit_count = sum(
                1
                for key in prior_pl_keys
                if key and key.removeprefix(legacy_prefix).isdigit()
            )

            streak = 0
            chain_credit_event = 0
            chain_start: date | None = None
            current = eligible_date
            credit_window_start = max(policy.financial_year_start, policy.effective_date)
            while current <= attendance_through:
                if current.weekday() in weekly_offs or current in holidays:
                    current += timedelta(days=1)
                    continue
                row = attendance_by_date.get(current)
                if current in leave_dates or (row is not None and row.status == "on_leave"):
                    streak = 0
                    chain_start = None
                elif row is not None and row.status in {"present", "late", "half_day"} and row.worked_minutes > 0 and row.approved_at is not None and row.finalized_at is not None:
                    if streak == 0:
                        chain_start = current
                    streak += 1
                    if streak % pl_threshold == 0 and current >= credit_window_start:
                        credit_no = streak // pl_threshold
                        chain_credit_event += 1
                        if chain_credit_event <= legacy_credit_count:
                            current += timedelta(days=1)
                            continue
                        key = f"PL:{employee.id}:{policy.id}:{chain_start.isoformat()}:{credit_no}"
                        if not db.scalar(
                            select(LeaveTransaction.id).where(
                                LeaveTransaction.idempotency_key == key
                            )
                        ):
                            pl_balance.entitlement += Decimal("1.00")
                            db.add(
                                LeaveTransaction(
                                    employee_id=employee.id,
                                    balance_id=pl_balance.id,
                                    transaction_type="CREDIT",
                                    days=Decimal("1.00"),
                                    transaction_date=current,
                                    idempotency_key=key,
                                    remarks=f"Accrued {credit_no * pl_threshold} consecutive scheduled workdays through {current.isoformat()}",
                                )
                            )
                            credited += 1
                else:
                    # A missed or unfinalized scheduled workday breaks the
                    # chain. Weekly offs and holidays above are skipped.
                    streak = 0
                    chain_start = None
                current += timedelta(days=1)
        db.commit()
        logger.info("Leave accrual completed", extra={"event": "leave_accrual_completed", "credited_days": credited, "employee_count": len(employees), "as_of": as_of.isoformat()})
    except BaseException:
        db.rollback()
        raise
    return {
        "credited_days": credited,
        "employee_count": len(employees),
        "as_of": as_of.isoformat(),
    }


def _employee_for_user(db: Session, user_id: UUID) -> EmployeeEmploymentDetails:
    employee = db.scalar(
        select(EmployeeEmploymentDetails).where(
            EmployeeEmploymentDetails.user_id == user_id,
            EmployeeEmploymentDetails.deleted_at.is_(None),
        )
    )
    if employee is None:
        raise HTTPException(404, "Employee profile not found")
    return employee


def _serialize_request(db: Session, row: LeaveRequestRecord) -> dict:
    employee = db.get(EmployeeEmploymentDetails, row.employee_id)
    history = db.scalars(
        select(LeaveApprovalHistory)
        .where(LeaveApprovalHistory.request_id == row.id)
        .order_by(LeaveApprovalHistory.created_at)
    ).all()
    def approval_role(level: int) -> str:
        if level == 0:
            return "Management Approver" if row.management_approver_employee_id else "Administrator"
        if level == 2:
            return "Reporting Manager"
        return "Project Manager" if row.project_manager_employee_id else "Reporting Manager"

    approval_history = []
    for item in history:
        approver = db.get(User, item.approver_user_id)
        approver_employee = db.scalar(
            select(EmployeeEmploymentDetails).where(
                EmployeeEmploymentDetails.user_id == item.approver_user_id,
                EmployeeEmploymentDetails.deleted_at.is_(None),
            )
        )
        is_applicant = employee is not None and employee.user_id == item.approver_user_id
        name = (
            f"{approver.first_name or ''} {approver.last_name or ''}".strip()
            if approver
            else ""
        ) or (
            f"{approver_employee.first_name} {approver_employee.last_name}"
            if approver_employee
            else ""
        )
        approval_history.append(
            {
                "approver_user_id": str(item.approver_user_id),
                "approver_name": name or ("Employee" if is_applicant else "Approver"),
                "approver_role": "Employee" if is_applicant else approval_role(item.approval_level),
                "level": item.approval_level,
                "decision": item.decision,
                "comments": item.comments,
                "timestamp": item.created_at.isoformat(),
            }
        )

    pending_approval = None
    if row.status == "PENDING":
        pending_employee_id = (
            row.project_manager_employee_id or row.reporting_manager_employee_id
            if row.current_approval_level == 1
            else row.reporting_manager_employee_id
            if row.current_approval_level == 2
            else row.management_approver_employee_id
        )
        pending_employee = db.get(EmployeeEmploymentDetails, pending_employee_id) if pending_employee_id else None
        pending_approval = {
            "approver_name": (
                f"{pending_employee.first_name} {pending_employee.last_name}"
                if pending_employee
                else "Authorized administrator"
            ),
            "approver_role": approval_role(row.current_approval_level),
            "level": row.current_approval_level,
        }
    return {
        "id": str(row.id),
        "employee_id": str(row.employee_id),
        "employee_name": f"{employee.first_name} {employee.last_name}"
        if employee
        else "",
        "employee_code": employee.employee_code if employee else "",
        "department": employee.department_name if employee else "",
        "leave_type": row.leave_type,
        "pay_status": "UNPAID" if row.leave_type == "SL" else "PAID",
        "from_date": row.from_date.isoformat(),
        "to_date": row.to_date.isoformat(),
        "days": float(row.days),
        "half_day": row.half_day,
        "half_day_shift": row.half_day_shift,
        "reason": row.reason,
        "status": row.status,
        "applied_at": row.applied_at.isoformat(),
        "policy_id": str(row.policy_id),
        "approval_level": row.current_approval_level,
        "total_approval_levels": row.total_approval_levels,
        "pending_approval": pending_approval,
        "requires_management_approval": row.requires_management_approval,
        "post_facto": row.post_facto,
        "approval_history": approval_history,
    }


def my_requests(db: Session, user: User) -> list[dict]:
    employee = _employee_for_user(db, user.id)
    return [
        _serialize_request(db, row)
        for row in db.scalars(
            select(LeaveRequestRecord)
            .where(LeaveRequestRecord.employee_id == employee.id)
            .order_by(LeaveRequestRecord.applied_at.desc())
        ).all()
    ]


def submit(
    db: Session,
    user: User,
    leave_type: str,
    from_date: date,
    to_date: date,
    days: Decimal,
    half_day: bool,
    reason: str,
    half_day_shift: str | None = None,
    post_facto: bool = False,
    written_approval_reference: str | None = None,
    resumption_date: date | None = None,
    additional_absence_occurrence: bool = False,
) -> dict:
    employee = _employee_for_user(db, user.id)
    policy = active_policy(db)
    off_days = weekly_off_weekdays(policy)
    holidays = policy_holiday_dates(policy)
    calculated_days = leave_days_for_range(from_date, to_date, half_day, off_days, holidays)
    if (
        to_date < from_date
        or calculated_days <= 0
        or days != calculated_days
    ):
        if to_date >= from_date and calculated_days <= 0:
            raise HTTPException(422, "The selected dates contain no scheduled working days")
        if to_date >= from_date and days != calculated_days:
            raise HTTPException(
                422,
                f"Leave duration must match scheduled working days: {calculated_days} day(s) for the selected dates.",
            )
        raise HTTPException(422, "Invalid leave dates or duration")
    # The date range is authoritative. Keep all policy, balance and debit
    # calculations tied to the server-derived number of scheduled workdays.
    days = calculated_days
    today = date.today()
    is_unpaid_sick_leave = leave_type == "SL"
    if (
        leave_type == "CL"
        and today
        < _months_later(
            employee.employment_start_date,
            getattr(policy, "cl_eligibility_months", 3),
        )
    ):
        raise HTTPException(409, "Casual Leave is available after the service eligibility period")
    if from_date < today or (from_date == today and not is_unpaid_sick_leave):
        raise HTTPException(422, "Leave dates must be after today. Select a future date.")
    if employee.employment_status == "TERMINATED" or employee.employment_status == "INACTIVE":
        raise HTTPException(409, "Leave is restricted for inactive or terminated employees")
    policy_settings = policy.settings or {}
    notice_period = bool(policy_settings.get("notice_period_employee_ids") and str(employee.id) in policy_settings["notice_period_employee_ids"])
    if notice_period and not written_approval_reference:
        raise HTTPException(409, "Leave during notice period requires authorized written approval")
    if post_facto:
        if not policy.post_facto_deadline_days:
            raise HTTPException(422, "Post-facto applications are not enabled by the active policy")
        if leave_type not in {"SL", "SICK", "EMERGENCY", "CL", "PL"} or not any(token in reason.casefold() for token in ("illness", "sick", "medical", "emergency", "unforeseen")):
            raise HTTPException(422, "Post-facto leave requires an illness or unforeseen absence reason")
        if resumption_date is None or resumption_date < to_date:
            raise HTTPException(422, "Post-facto requests require the date duties resumed")
        if working_days_between(resumption_date, today, off_days, holidays) > policy.post_facto_deadline_days:
            raise HTTPException(422, "Post-facto leave submission deadline has passed")
    notice_days = required_advance_notice_days(leave_type, days)
    if notice_days and from_date < today + timedelta(days=notice_days) and not is_unpaid_sick_leave:
        if days >= Decimal("2"):
            message = "Leave requests for 2 or more days must be submitted at least 6 days in advance."
        else:
            message = "One-day leave requests must be submitted at least 3 days in advance."
        raise HTTPException(422, message)
    if to_date < from_date:
        raise HTTPException(422, "Invalid leave dates")
    if additional_absence_occurrence:
        threshold = int(policy_settings.get("unauthorized_absence_warning_threshold", 0))
        if threshold <= 0:
            raise HTTPException(422, "Unauthorized absence tracking is not configured by the active policy")
        if threshold <= int(policy_settings.get("unauthorized_absence_occurrences", 0)) and not written_approval_reference:
            raise HTTPException(409, "Disciplinary warning threshold reached; authorized written approval is required")
    if leave_type not in policy.leave_types and not is_unpaid_sick_leave:
        raise HTTPException(422, "Leave type is not enabled by the active policy")
    if leave_type == "LOP":
        raise HTTPException(422, "Loss-of-pay leave cannot be requested as a balance-based leave type")
    overlap = db.scalar(
        select(LeaveRequestRecord.id).where(
            LeaveRequestRecord.employee_id == employee.id,
            LeaveRequestRecord.status.in_(["PENDING", "APPROVED", "CANCEL_PENDING"]),
            LeaveRequestRecord.from_date <= to_date,
            LeaveRequestRecord.to_date >= from_date,
        )
    )
    if overlap:
        raise HTTPException(
            409, "Leave dates overlap an existing pending or approved request"
        )
    pm_id = project_manager_for_employee(db, employee.id)
    reporting_id = employee.reporting_manager_employee_id
    chain = approval_chain(pm_id, reporting_id)
    continuous_limit = policy.max_continuous_days or Decimal("3")
    extra_management = leave_type != "CL" and days > continuous_limit
    if extra_management and not policy_settings.get("management_approver_employee_id"):
        raise HTTPException(409, "This request needs a configured management approver")
    manager_id = UUID(str(policy_settings["management_approver_employee_id"])) if extra_management else None
    chain = [*chain, (0, manager_id)] if manager_id and all(manager_id != person for _, person in chain) else chain
    level = chain[0][0] if chain else 0
    row = LeaveRequestRecord(
        employee_id=employee.id,
        policy_id=policy.id,
        leave_type=leave_type,
        from_date=from_date,
        to_date=to_date,
        days=days,
        half_day=half_day,
        half_day_shift=half_day_shift if half_day else None,
        reason=reason.strip(),
        status="PENDING",
        current_approval_level=level,
        total_approval_levels=len(chain),
        project_manager_employee_id=pm_id,
        reporting_manager_employee_id=reporting_id,
        management_approver_employee_id=manager_id,
        requires_management_approval=extra_management,
        post_facto=post_facto,
        written_approval_reference=written_approval_reference,
    )
    if extra_management:
        row.total_approval_levels += 1
    balance = None
    if not is_unpaid_sick_leave:
        balance = db.scalar(
            select(EmployeeLeaveBalance)
            .where(
                EmployeeLeaveBalance.employee_id == employee.id,
                EmployeeLeaveBalance.policy_id == policy.id,
                EmployeeLeaveBalance.leave_type == leave_type,
            )
            .with_for_update()
        )
        if balance is None:
            initialize_employee_balances(db, employee)
            db.flush()
            balance = db.scalar(
                select(EmployeeLeaveBalance)
                .where(
                    EmployeeLeaveBalance.employee_id == employee.id,
                    EmployeeLeaveBalance.policy_id == policy.id,
                    EmployeeLeaveBalance.leave_type == leave_type,
                )
                .with_for_update()
            )
    pending = (
        db.scalar(
            select(func.coalesce(func.sum(LeaveRequestRecord.days), 0)).where(
                LeaveRequestRecord.employee_id == employee.id,
                LeaveRequestRecord.policy_id.in_(
                    select(LeavePolicy.id).where(
                        LeavePolicy.financial_year_start == policy.financial_year_start,
                        LeavePolicy.financial_year_end == policy.financial_year_end,
                    )
                ),
                LeaveRequestRecord.leave_type == leave_type,
                LeaveRequestRecord.status == "PENDING",
            )
        )
        or 0
    )
    prior_consumed, prior_adjustments = (
        (Decimal("0"), Decimal("0"))
        if is_unpaid_sick_leave
        else _prior_policy_balance_effects(db, employee.id, policy, leave_type)
    )
    available = (
        Decimal("0")
        if balance is None
        else balance.entitlement
        + balance.adjustments
        + prior_adjustments
        - balance.consumed
        - prior_consumed
        - Decimal(str(pending))
    )
    if not is_unpaid_sick_leave and available < days:
        leave_label = {"CL": "Casual Leave", "PL": "Privilege Leave", "SL": "Sick Leave"}.get(leave_type, leave_type)
        raise HTTPException(
            409,
            f"{leave_label} balance unavailable: {available} day(s) available; {days} day(s) requested.",
        )
    db.add(row)
    db.flush()
    result = _serialize_request(db, row)
    notification_ids = _queue_leave_submission_notifications(db, row, employee)
    # Request sessions roll back when an endpoint exits without committing.
    # Persist the application before returning success so it appears in both
    # the employee history and the assigned manager's approval queue.
    db.commit()
    _dispatch_leave_emails(notification_ids)
    return result


def list_admin_requests(
    db: Session,
    *,
    page: int,
    page_size: int,
    search: str | None,
    status_filter: str | None,
    leave_type: str | None,
) -> dict:
    query = select(LeaveRequestRecord).join(
        EmployeeEmploymentDetails,
        LeaveRequestRecord.employee_id == EmployeeEmploymentDetails.id,
    )
    if status_filter:
        query = query.where(LeaveRequestRecord.status == status_filter.upper())
    if leave_type:
        query = query.where(LeaveRequestRecord.leave_type == leave_type)
    if search:
        term = f"%{search.strip()}%"
        query = query.where(
            or_(
                EmployeeEmploymentDetails.first_name.ilike(term),
                EmployeeEmploymentDetails.last_name.ilike(term),
                EmployeeEmploymentDetails.employee_code.ilike(term),
                EmployeeEmploymentDetails.department_name.ilike(term),
            )
        )
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(
        query.order_by(LeaveRequestRecord.applied_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return {
        "items": [_serialize_request(db, row) for row in rows],
        "page": page,
        "page_size": page_size,
        "total": total,
    }


def decide(
    db: Session, user: User, request_id: UUID, decision: str, comments: str | None
) -> dict:
    try:
        row = db.scalar(
            select(LeaveRequestRecord)
            .where(LeaveRequestRecord.id == request_id)
            .with_for_update()
        )
        if row is None:
            raise HTTPException(404, "Leave request not found")
        if row.status != "PENDING":
            raise HTTPException(409, "Request is no longer awaiting a decision")
        is_cancellation = False
        approver = db.scalar(
            select(EmployeeEmploymentDetails).where(
                EmployeeEmploymentDetails.user_id == user.id
            )
        )
        if row.current_approval_level == 0:
            if row.requires_management_approval and row.management_approver_employee_id:
                if approver is None or approver.id != row.management_approver_employee_id:
                    raise HTTPException(403, "You are not the configured management approver")
            elif not has_super_admin_role(db, user.id):
                raise HTTPException(
                    403, "Escalated request requires an authorized administrator"
                )
        else:
            expected = (
                row.project_manager_employee_id
                if row.current_approval_level == 1
                else row.reporting_manager_employee_id
            )
            if expected is None and row.current_approval_level == 1:
                expected = row.reporting_manager_employee_id
            if approver is None or expected != approver.id:
                raise HTTPException(
                    403, "You are not the assigned approver for this approval level"
                )
        db.add(
            LeaveApprovalHistory(
                request_id=row.id,
                approver_user_id=user.id,
                approval_level=row.current_approval_level or 1,
                decision=decision,
                comments=comments,
            )
        )
        previous_status = row.status
        row.current_approval_level, row.status = approval_transition(
            current_level=row.current_approval_level,
            project_manager_id=row.project_manager_employee_id,
            reporting_manager_id=row.reporting_manager_employee_id,
            decision=decision,
            is_cancellation=is_cancellation,
            requires_management_approval=row.requires_management_approval,
        )
        if is_cancellation and decision == "APPROVE" and row.status == "CANCELLED":
            balance = db.scalar(
                select(EmployeeLeaveBalance)
                .where(
                    EmployeeLeaveBalance.employee_id == row.employee_id,
                    EmployeeLeaveBalance.policy_id == row.policy_id,
                    EmployeeLeaveBalance.leave_type == row.leave_type,
                )
                .with_for_update()
            )
            if balance:
                balance.consumed -= row.days
                db.add(
                    LeaveTransaction(
                        employee_id=row.employee_id,
                        balance_id=balance.id,
                        request_id=row.id,
                        transaction_type="REVERSAL",
                        days=row.days,
                        transaction_date=date.today(),
                        idempotency_key=f"REQUEST:{row.id}:REVERSAL",
                        remarks=row.cancellation_reason
                        or "Approved leave cancellation",
                    )
                )
        elif not is_cancellation and row.status == "APPROVED" and row.leave_type != "SL":
            request_balance = db.scalar(
                select(EmployeeLeaveBalance)
                .where(
                    EmployeeLeaveBalance.employee_id == row.employee_id,
                    EmployeeLeaveBalance.policy_id == row.policy_id,
                    EmployeeLeaveBalance.leave_type == row.leave_type,
                )
                .with_for_update()
            )
            policy = active_policy(db)
            active_balance = db.scalar(
                select(EmployeeLeaveBalance)
                .where(
                    EmployeeLeaveBalance.employee_id == row.employee_id,
                    EmployeeLeaveBalance.policy_id == policy.id,
                    EmployeeLeaveBalance.leave_type == row.leave_type,
                )
                .with_for_update()
            )
            if active_balance is None:
                employee = db.get(EmployeeEmploymentDetails, row.employee_id)
                if employee:
                    initialize_employee_balances(db, employee)
                    db.flush()
                    active_balance = db.scalar(
                        select(EmployeeLeaveBalance)
                        .where(
                            EmployeeLeaveBalance.employee_id == row.employee_id,
                            EmployeeLeaveBalance.policy_id == policy.id,
                            EmployeeLeaveBalance.leave_type == row.leave_type,
                        )
                        .with_for_update()
                    )
            if active_balance:
                prior_consumed, prior_adjustments = _prior_policy_balance_effects(
                    db, row.employee_id, policy, row.leave_type
                )
                available_at_current_policy = (
                    active_balance.entitlement
                    + active_balance.adjustments
                    + prior_adjustments
                    - active_balance.consumed
                    - prior_consumed
                )
                if available_at_current_policy < row.days:
                    raise HTTPException(409, "Insufficient balance at final approval")
            if request_balance:
                request_balance.consumed += row.days
                db.add(
                    LeaveTransaction(
                        employee_id=row.employee_id,
                        balance_id=request_balance.id,
                        request_id=row.id,
                        transaction_type="DEBIT",
                        days=row.days,
                        transaction_date=date.today(),
                        idempotency_key=f"REQUEST:{row.id}:DEBIT",
                        remarks="Final leave approval",
                    )
                )
        if not is_cancellation and row.status == "APPROVED":
            _sync_approved_leave_to_attendance(db, row, db.get(LeavePolicy, row.policy_id))
        rejection_email_id = None
        if previous_status != "REJECTED" and row.status == "REJECTED":
            employee = db.get(EmployeeEmploymentDetails, row.employee_id)
            manager_name = (
                f"{approver.first_name} {approver.last_name}".strip()
                if approver else "Your manager"
            )
            if employee is not None:
                rejection_email_id = _queue_leave_rejection_notification(
                    db, row, employee, manager_name
                )
        result = _serialize_request(db, row)
        db.commit()
        if rejection_email_id:
            _dispatch_leave_emails([rejection_email_id])
        return result
    except BaseException:
        db.rollback()
        raise


def statistics(db: Session) -> dict:
    rows = db.scalars(select(LeaveRequestRecord)).all()
    return {
        "total": len(rows),
        "pending": sum(r.status == "PENDING" for r in rows),
        "approved": sum(r.status == "APPROVED" for r in rows),
        "rejected": sum(r.status == "REJECTED" for r in rows),
        "full_day": sum(not r.half_day for r in rows),
        "half_day": sum(r.half_day for r in rows),
    }


def request_cancellation(
    db: Session, user: User, request_id: UUID, reason: str
) -> dict:
    employee = _employee_for_user(db, user.id)
    row = db.scalar(
        select(LeaveRequestRecord)
        .where(LeaveRequestRecord.id == request_id)
        .with_for_update()
    )
    if row is None or row.employee_id != employee.id:
        raise HTTPException(404, "Leave request not found")
    if row.status == "PENDING":
        row.status = "CANCELLED"
        row.cancellation_reason = reason
    else:
        raise HTTPException(
            409, "This request cannot be cancelled in its current state"
        )
    db.add(
        LeaveApprovalHistory(
            request_id=row.id,
            approver_user_id=user.id,
            approval_level=0,
            decision="CANCEL_REQUESTED",
            comments=reason,
        )
    )
    db.commit()
    return _serialize_request(db, row)


def create_policy(db: Session, actor: User, values: dict) -> dict:
    row = LeavePolicy(**values, version=1, changed_by_user_id=actor.id)
    prior = db.scalar(
        select(LeavePolicy)
        .where(LeavePolicy.financial_year_start == row.financial_year_start)
        .order_by(LeavePolicy.version.desc())
    )
    row.version = prior.version + 1 if prior else 1
    if row.active:
        db.query(LeavePolicy).filter(
            LeavePolicy.financial_year_start == row.financial_year_start,
            LeavePolicy.effective_date <= row.effective_date,
            LeavePolicy.active.is_(True),
        ).update({"active": False})
    db.add(row)
    db.commit()
    db.refresh(row)
    return {
        "id": str(row.id),
        "version": row.version,
        "financial_year_start": row.financial_year_start.isoformat(),
        "financial_year_end": row.financial_year_end.isoformat(),
        "effective_date": row.effective_date.isoformat(),
        "active": row.active,
        "leave_types": row.leave_types,
        "cl_annual_entitlement": float(row.cl_annual_entitlement),
        "cl_eligibility_months": row.cl_eligibility_months,
        "pl_eligibility_months": row.pl_eligibility_months,
        "pl_working_days_per_credit": row.pl_working_days_per_credit,
        "max_continuous_days": float(row.max_continuous_days)
        if row.max_continuous_days is not None
        else None,
        "advance_notice_days": row.advance_notice_days,
        "post_facto_deadline_days": row.post_facto_deadline_days,
        "cl_carry_forward": row.cl_carry_forward,
        "pl_carry_forward_days": float(row.pl_carry_forward_days)
        if row.pl_carry_forward_days is not None
        else None,
        "encashment_allowed": row.encashment_allowed,
        "encashment_approval_required": row.encashment_approval_required,
        "lop_allowance_days": float(row.lop_allowance_days)
        if row.lop_allowance_days is not None
        else None,
        "employee_categories": row.employee_categories,
        "change_reason": row.change_reason,
        "settings": row.settings,
        "weekly_off_days": [
            WEEKDAY_NAMES[index] for index in sorted(weekly_off_weekdays(row))
        ],
    }
