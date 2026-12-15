"""Leave management and self-service API."""

from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user, require_permission_codes
from app.database.session import get_db
from app.models.hrms import EmployeeEmploymentDetails, User
from app.models.leave import LeavePolicy, LeaveRequestRecord
from app.models.project import Project, ProjectManager, ProjectMember
from app.schemas.auth import ApiResponse
from app.services import leave_service
from app.services.authorization_service import (
    effective_permission_codes,
    has_super_admin_role,
)
from app.utils.responses import success_response

router = APIRouter(prefix="/leave", tags=["Leave management"])
Db = Annotated[Session, Depends(get_db)]
SelfReader = Annotated[User, Depends(require_permission_codes("leave.self.view"))]
AdminReader = Annotated[User, Depends(require_permission_codes("leave.admin.view"))]
TeamLeaveReader = Annotated[User, Depends(require_permission_codes("leave.team.view"))]
PolicyAdmin = Annotated[User, Depends(require_permission_codes("leave.policy.manage"))]
Approver = Annotated[User, Depends(require_permission_codes("leave.approvals.decide"))]
RequestReader = Annotated[User, Depends(get_current_user)]


def require_leave_request_permission(user: RequestReader, db: Db) -> User:
    """Require an explicit leave.request grant, without the admin bypass."""
    if "leave.request" not in effective_permission_codes(db, user.id):
        raise HTTPException(403, "Leave request permission is required")
    return user


Applicant = Annotated[User, Depends(require_leave_request_permission)]


class LeaveSubmission(BaseModel):
    leave_type: str = Field(min_length=1, max_length=30)
    from_date: date
    to_date: date
    days: Decimal = Field(gt=0, max_digits=7, decimal_places=2)
    half_day: bool = False
    half_day_shift: Literal["MORNING", "EVENING"] | None = None
    reason: str = Field(min_length=1, max_length=300)
    post_facto: bool = False
    written_approval_reference: str | None = Field(default=None, max_length=500)
    resumption_date: date | None = None
    additional_absence_occurrence: bool = False


class CancellationRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=300)


class BalanceAdjustmentInput(BaseModel):
    employee_id: UUID
    leave_type: str = Field(min_length=1, max_length=30)
    amount: Decimal = Field(max_digits=7, decimal_places=2)
    adjustment_type: str = Field(pattern="^(CREDIT|DEBIT|CORRECTION)$")
    reason: str = Field(min_length=1, max_length=300)
    idempotency_key: str = Field(min_length=8, max_length=120)


class PolicyInput(BaseModel):
    financial_year_start: date
    financial_year_end: date
    effective_date: date
    active: bool = False
    leave_types: list[str] = Field(default_factory=lambda: ["CL", "PL"], min_length=1)
    cl_annual_entitlement: Decimal = Field(default=Decimal("8"), ge=0)
    cl_eligibility_months: int = Field(default=3, ge=0)
    pl_eligibility_months: int = Field(default=11, ge=0)
    pl_working_days_per_credit: int = Field(default=20, ge=1)
    max_continuous_days: Decimal | None = Field(default=Decimal("3"), ge=0)
    advance_notice_days: int | None = Field(default=None, ge=0)
    post_facto_deadline_days: int | None = Field(default=None, ge=0)
    cl_carry_forward: bool = False
    pl_carry_forward_days: Decimal | None = Field(default=None, ge=0)
    encashment_allowed: bool = False
    encashment_approval_required: bool = True
    lop_allowance_days: Decimal | None = Field(default=None, ge=0)
    employee_categories: list[str] = Field(
        default_factory=lambda: ["PERMANENT", "TEMPORARY"], min_length=1
    )
    settings: dict = Field(default_factory=dict)
    change_reason: str | None = Field(default=None, max_length=300)


@router.get("/me/balances", response_model=ApiResponse[list[dict]])
def my_balances(db: Db, user: SelfReader):
    employee = leave_service._employee_for_user(db, user.id)
    result = leave_service.balance_payload(db, employee.id)
    leave_service.commit_read_initialization(db)
    return success_response("Leave balances fetched", result)


@router.get("/me/policy", response_model=ApiResponse[dict])
def my_policy(db: Db, _user: SelfReader):
    policy = leave_service.active_policy(db)
    holiday_rows = (policy.settings or {}).get("public_holidays", [])
    return success_response(
        "Active leave calendar settings fetched",
        {"weekly_off_days": [
            leave_service.WEEKDAY_NAMES[index]
            for index in sorted(leave_service.weekly_off_weekdays(policy))
        ], "holidays": [
            {"date": item.get("date"), "end_date": item.get("end_date", item.get("date")), "name": item.get("name", "Public holiday")}
            if isinstance(item, dict)
            else {"date": item, "end_date": item, "name": "Public holiday"}
            for item in holiday_rows
        ]},
    )


@router.get("/me/requests", response_model=ApiResponse[dict])
def my_history(
    db: Db,
    user: SelfReader,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
):
    employee = leave_service._employee_for_user(db, user.id)
    requests = leave_service.my_requests(db, user)
    total = len(requests)
    start = (page - 1) * page_size
    return success_response("Leave history fetched", {
        "requests": requests[start : start + page_size],
        "transactions": leave_service.transaction_history(db, employee.id),
        "pagination": {"page": page, "page_size": page_size, "total": total, "total_pages": (total + page_size - 1) // page_size},
    })


@router.post("/requests", response_model=ApiResponse[dict])
def submit_request(payload: LeaveSubmission, db: Db, user: Applicant):
    result = leave_service.submit(db, user, **payload.model_dump())
    return success_response("Leave request submitted for approval", result)


@router.get("/requests/{request_id}", response_model=ApiResponse[dict])
def request_detail(request_id: UUID, db: Db, user: RequestReader):
    from app.models.leave import LeaveRequestRecord

    row = db.get(LeaveRequestRecord, request_id)
    if row is None:
        from fastapi import HTTPException

        raise HTTPException(404, "Leave request not found")
    employee = db.scalar(
        select(EmployeeEmploymentDetails).where(
            EmployeeEmploymentDetails.user_id == user.id,
            EmployeeEmploymentDetails.deleted_at.is_(None),
        )
    )
    admin_access = "leave.admin.view" in effective_permission_codes(db, user.id)
    assigned_approver = employee is not None and employee.id in {
        row.project_manager_employee_id,
        row.reporting_manager_employee_id,
        row.management_approver_employee_id,
    }
    if (
        (employee is None or row.employee_id != employee.id)
        and not admin_access
        and not assigned_approver
    ):
        from fastapi import HTTPException

        raise HTTPException(403, "Insufficient permission")
    return success_response(
        "Leave request fetched", leave_service._serialize_request(db, row)
    )


@router.post("/requests/{request_id}/cancel", response_model=ApiResponse[dict])
def cancel_request(
    request_id: UUID, payload: CancellationRequest, db: Db, user: Applicant
):
    return success_response(
        "Leave cancellation recorded",
        leave_service.request_cancellation(
            db, user, request_id, payload.reason.strip()
        ),
    )


@router.get("/admin/requests", response_model=ApiResponse[dict])
def admin_requests(
    db: Db,
    _user: AdminReader,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    search: str | None = None,
    status_filter: str | None = None,
    leave_type: str | None = None,
):
    return success_response(
        "Leave requests fetched",
        leave_service.list_admin_requests(
            db,
            page=page,
            page_size=page_size,
            search=search,
            status_filter=status_filter,
            leave_type=leave_type,
        ),
    )


@router.get("/team/approved", response_model=ApiResponse[dict])
def team_approved_leaves(
    db: Db,
    user: TeamLeaveReader,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
):
    """List approved leaves for employees assigned to projects managed by the caller."""
    manager = db.scalar(
        select(EmployeeEmploymentDetails).where(
            EmployeeEmploymentDetails.user_id == user.id,
            EmployeeEmploymentDetails.deleted_at.is_(None),
        )
    )
    if manager is None:
        return success_response("Team leaves fetched", {"items": [], "page": page, "page_size": page_size, "total": 0, "total_pages": 0})

    rows = db.execute(
        select(LeaveRequestRecord, EmployeeEmploymentDetails, Project)
        .join(EmployeeEmploymentDetails, EmployeeEmploymentDetails.id == LeaveRequestRecord.employee_id)
        .join(ProjectMember, ProjectMember.employee_id == EmployeeEmploymentDetails.id)
        .join(Project, Project.id == ProjectMember.project_id)
        .join(ProjectManager, ProjectManager.project_id == Project.id)
        .where(
            ProjectManager.manager_employee_id == manager.id,
            ProjectManager.is_active.is_(True),
            ProjectMember.is_active.is_(True),
            Project.status == "ACTIVE",
            EmployeeEmploymentDetails.deleted_at.is_(None),
            LeaveRequestRecord.status == "APPROVED",
        )
        .order_by(LeaveRequestRecord.from_date.desc(), EmployeeEmploymentDetails.first_name)
    ).all()
    seen: set[tuple[UUID, UUID]] = set()
    result = []
    for request, employee, project in rows:
        key = (request.id, project.id)
        if key in seen:
            continue
        seen.add(key)
        result.append({
            "id": str(request.id),
            "employee_name": f"{employee.first_name} {employee.last_name}".strip(),
            "employee_code": employee.employee_code,
            "leave_type": request.leave_type,
            "from_date": request.from_date.isoformat(),
            "to_date": request.to_date.isoformat(),
            "days": float(request.days),
            "project_name": project.project_name,
        })
    total = len(result)
    start = (page - 1) * page_size
    return success_response("Team leaves fetched", {"items": result[start : start + page_size], "page": page, "page_size": page_size, "total": total, "total_pages": (total + page_size - 1) // page_size})


@router.get("/admin/statistics", response_model=ApiResponse[dict])
def admin_statistics(db: Db, _user: AdminReader):
    return success_response("Leave statistics fetched", leave_service.statistics(db))


@router.post("/admin/balances/adjustments", response_model=ApiResponse[dict])
def adjust_balance(payload: BalanceAdjustmentInput, db: Db, user: PolicyAdmin):
    return success_response("Leave balance adjusted", leave_service.adjust_balance(db, user, **payload.model_dump()))


@router.get("/admin/balances/{employee_id}/adjustments", response_model=ApiResponse[list[dict]])
def adjustment_history(employee_id: UUID, db: Db, _user: AdminReader):
    return success_response("Leave adjustment history fetched", leave_service.adjustment_history(db, employee_id))


@router.get("/admin/balances", response_model=ApiResponse[dict])
def admin_balances(
    db: Db,
    _user: AdminReader,
    employee_id: UUID | None = None,
    search: str | None = None,
    department: str | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
):
    if employee_id:
        employee = db.get(EmployeeEmploymentDetails, employee_id)
        balances = leave_service.balance_payload(db, employee_id)
        leave_service.commit_read_initialization(db)
        return success_response(
            "Leave balances fetched",
            [
                {
                    "employee_id": str(employee_id),
                    "employee_name": f"{employee.first_name} {employee.last_name}"
                    if employee
                    else "",
                    "balances": balances,
                }
            ],
        )
    query = select(EmployeeEmploymentDetails).where(
        EmployeeEmploymentDetails.deleted_at.is_(None)
    )
    if search and search.strip():
        # Search the displayed full name, so substrings spanning or inside
        # either name are matched; employee code is intentionally excluded.
        term = f"%{search.strip()}%"
        full_name = func.concat(
            EmployeeEmploymentDetails.first_name,
            " ",
            EmployeeEmploymentDetails.last_name,
        )
        query = query.where(full_name.ilike(term))
    if department:
        query = query.where(EmployeeEmploymentDetails.department_name == department)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    employees = db.scalars(
        query.order_by(EmployeeEmploymentDetails.employee_code)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    items = [
        {
            "employee_id": str(e.id),
            "employee_code": e.employee_code,
            "employee_name": f"{e.first_name} {e.last_name}",
            "department": e.department_name,
            "designation": e.designation,
            "balances": leave_service.balance_payload(db, e.id),
        }
        for e in employees
    ]
    leave_service.commit_read_initialization(db)
    return success_response(
        "Leave balances fetched",
        {"items": items, "page": page, "page_size": page_size, "total": total},
    )


@router.get("/policies", response_model=ApiResponse[list[dict]])
def policies(db: Db, _user: PolicyAdmin):
    rows = db.scalars(
        select(LeavePolicy).order_by(
            LeavePolicy.financial_year_start.desc(), LeavePolicy.version.desc()
        )
    ).all()
    return success_response(
        "Leave policies fetched",
        [
            {
                "id": str(r.id),
                "financial_year_start": r.financial_year_start.isoformat(),
                "financial_year_end": r.financial_year_end.isoformat(),
                "version": r.version,
                "effective_date": r.effective_date.isoformat(),
                "active": r.active,
                "leave_types": r.leave_types,
                "cl_annual_entitlement": float(r.cl_annual_entitlement),
                "cl_eligibility_months": r.cl_eligibility_months,
                "pl_eligibility_months": r.pl_eligibility_months,
                "pl_working_days_per_credit": r.pl_working_days_per_credit,
                "max_continuous_days": float(r.max_continuous_days)
                if r.max_continuous_days is not None
                else None,
                "advance_notice_days": r.advance_notice_days,
                "post_facto_deadline_days": r.post_facto_deadline_days,
                "cl_carry_forward": r.cl_carry_forward,
                "pl_carry_forward_days": float(r.pl_carry_forward_days)
                if r.pl_carry_forward_days is not None
                else None,
                "encashment_allowed": r.encashment_allowed,
                "encashment_approval_required": r.encashment_approval_required,
                "lop_allowance_days": float(r.lop_allowance_days)
                if r.lop_allowance_days is not None
                else None,
                "employee_categories": r.employee_categories,
                "change_reason": r.change_reason,
                "settings": r.settings,
                "weekly_off_days": [
                    leave_service.WEEKDAY_NAMES[index]
                    for index in sorted(leave_service.weekly_off_weekdays(r))
                ],
            }
            for r in rows
        ],
    )


@router.post("/policies", response_model=ApiResponse[dict])
def add_policy(payload: PolicyInput, db: Db, user: PolicyAdmin):
    if payload.financial_year_end <= payload.financial_year_start:
        from fastapi import HTTPException

        raise HTTPException(422, "Financial year end must follow start")
    settings = dict(payload.settings)
    raw_holidays = settings.get("public_holidays", [])
    if not isinstance(raw_holidays, list):
        raise HTTPException(422, "Public holidays must be a list of calendar dates")
    holidays: list[dict[str, str]] = []
    seen_dates: set[date] = set()
    for item in raw_holidays:
        raw_date = item.get("date") if isinstance(item, dict) else item
        raw_end_date = item.get("end_date", raw_date) if isinstance(item, dict) else raw_date
        name = str(item.get("name", "Public holiday")).strip() if isinstance(item, dict) else "Public holiday"
        try:
            holiday_date = date.fromisoformat(raw_date) if isinstance(raw_date, str) else None
            holiday_end_date = date.fromisoformat(raw_end_date) if isinstance(raw_end_date, str) else holiday_date
        except ValueError:
            holiday_date = holiday_end_date = None
        if holiday_date is None or holiday_end_date is None:
            raise HTTPException(422, "Each public holiday requires a valid start and end date")
        if holiday_end_date < holiday_date:
            raise HTTPException(422, "Public holiday end date must be on or after its start date")
        if not payload.financial_year_start <= holiday_date <= payload.financial_year_end or not payload.financial_year_start <= holiday_end_date <= payload.financial_year_end:
            raise HTTPException(422, "Public holiday dates must fall within the policy financial year")
        date_range = {holiday_date + timedelta(days=offset) for offset in range((holiday_end_date - holiday_date).days + 1)}
        if seen_dates.intersection(date_range):
            raise HTTPException(422, "Public holiday dates and ranges must not overlap")
        if not name:
            raise HTTPException(422, "Each public holiday requires a name")
        seen_dates.update(date_range)
        holidays.append({"date": holiday_date.isoformat(), "end_date": holiday_end_date.isoformat(), "name": name[:100]})
    holidays.sort(key=lambda item: item["date"])
    settings["public_holidays"] = holidays
    values = payload.model_dump()
    values["settings"] = settings
    return success_response(
        "Leave policy created",
        leave_service.create_policy(db, user, values),
    )


@router.get("/approvals/pending", response_model=ApiResponse[dict])
def pending_approvals(
    db: Db,
    user: Approver,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
    search: str | None = None,
):
    from app.models.leave import LeaveRequestRecord

    employee = db.scalar(
        select(EmployeeEmploymentDetails).where(
            EmployeeEmploymentDetails.user_id == user.id
        )
    )
    if employee is None and not has_super_admin_role(db, user.id):
        return success_response("Pending leave approvals fetched", [])
    rows = []
    if employee is not None:
        query = select(LeaveRequestRecord).join(
            EmployeeEmploymentDetails,
            EmployeeEmploymentDetails.id == LeaveRequestRecord.employee_id,
        ).where(
                LeaveRequestRecord.status == "PENDING",
                (
                    (LeaveRequestRecord.current_approval_level == 1)
                    & (
                        (LeaveRequestRecord.project_manager_employee_id == employee.id)
                        | (
                            LeaveRequestRecord.project_manager_employee_id.is_(None)
                            & (
                                LeaveRequestRecord.reporting_manager_employee_id
                                == employee.id
                            )
                        )
                    )
                )
                | (
                    (LeaveRequestRecord.current_approval_level == 2)
                    & (LeaveRequestRecord.reporting_manager_employee_id == employee.id)
                )
                | (
                    (LeaveRequestRecord.current_approval_level == 0)
                    & LeaveRequestRecord.requires_management_approval.is_(True)
                    & (LeaveRequestRecord.management_approver_employee_id == employee.id)
                ),
            )
        if search and search.strip():
            term = f"%{search.strip()}%"
            query = query.where(or_(
                EmployeeEmploymentDetails.first_name.ilike(term),
                EmployeeEmploymentDetails.last_name.ilike(term),
                EmployeeEmploymentDetails.employee_code.ilike(term),
                EmployeeEmploymentDetails.department_name.ilike(term),
                LeaveRequestRecord.reason.ilike(term),
                LeaveRequestRecord.leave_type.ilike(term),
            ))
        total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = db.scalars(
            query.order_by(LeaveRequestRecord.applied_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    else:
        total = 0
    if has_super_admin_role(db, user.id):
        elevated_query = select(LeaveRequestRecord).join(
            EmployeeEmploymentDetails,
            EmployeeEmploymentDetails.id == LeaveRequestRecord.employee_id,
        ).where(
                    LeaveRequestRecord.status == "PENDING",
                    LeaveRequestRecord.current_approval_level == 0,
                )
        if search and search.strip():
            term = f"%{search.strip()}%"
            elevated_query = elevated_query.where(or_(
                EmployeeEmploymentDetails.first_name.ilike(term),
                EmployeeEmploymentDetails.last_name.ilike(term),
                EmployeeEmploymentDetails.employee_code.ilike(term),
                EmployeeEmploymentDetails.department_name.ilike(term),
                LeaveRequestRecord.reason.ilike(term),
                LeaveRequestRecord.leave_type.ilike(term),
            ))
        elevated_total = db.scalar(select(func.count()).select_from(elevated_query.subquery())) or 0
        elevated_rows = db.scalars(
            elevated_query.order_by(LeaveRequestRecord.applied_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
        seen = {row.id for row in rows}
        rows.extend(row for row in elevated_rows if row.id not in seen)
        total += elevated_total
    return success_response(
        "Pending leave approvals fetched",
        {
            "items": [leave_service._serialize_request(db, r) for r in rows],
            "page": page,
            "page_size": page_size,
            "total": total,
        },
    )


@router.post("/approvals/{request_id}/decision", response_model=ApiResponse[dict])
def decide(
    request_id: UUID,
    decision: str,
    db: Db,
    user: Approver,
    comments: Annotated[str | None, Query(max_length=300)] = None,
):
    from fastapi import HTTPException

    value = decision.upper()
    if value not in {"APPROVE", "REJECT"}:
        raise HTTPException(422, "Decision must be APPROVE or REJECT")
    return success_response(
        "Leave approval recorded",
        leave_service.decide(db, user, request_id, value, comments),
    )
