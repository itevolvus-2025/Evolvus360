"""Leave management API."""

import csv
from datetime import date
from decimal import Decimal
from io import StringIO
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user, require_roles
from app.database.session import get_db
from app.models.hrms import User
from app.services import leave_service
from app.utils.responses import success_response

router = APIRouter(prefix="/leave", tags=["Leave Management"])
Db = Annotated[Session, Depends(get_db)]
Actor = Annotated[User, Depends(get_current_user)]
Admin = Annotated[User, Depends(require_roles("HR", "SUPER_ADMIN", allow_user_management=False))]


class PolicyIn(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    financial_year: str = Field(pattern=r"^\d{4}-\d{4}$")
    version: int | None = Field(default=None, ge=1)
    effective_from: date
    effective_to: date
    rules: list[dict]


class ApplyIn(BaseModel):
    leave_type: str = Field(min_length=1, max_length=50)
    start_date: date
    end_date: date
    chargeable_days: Decimal | None = Field(default=None, gt=0)
    half_day: bool = False
    half_day_period: str | None = Field(
        default=None, pattern=r"^(FIRST_HALF|SECOND_HALF)$"
    )
    reason: str = Field(min_length=1, max_length=2000)


class DecisionIn(BaseModel):
    remarks: str | None = Field(default=None, max_length=2000)


class AdjustmentIn(BaseModel):
    employee_id: UUID
    policy_id: UUID
    leave_type: str
    amount: Decimal
    remarks: str = Field(min_length=1, max_length=2000)


class WorkflowLevelIn(BaseModel):
    sequence: int = Field(ge=1)
    approver_type: str
    manager_user_id: UUID | None = None
    mandatory: bool = True
    enabled: bool = True
    effective_from: date
    effective_to: date | None = None


class WfhApplyIn(BaseModel):
    start_date: date
    end_date: date
    request_period: str = Field(pattern=r"^(FULL_DAY|FIRST_HALF|SECOND_HALF)$")
    reason: str = Field(min_length=1, max_length=2000)


@router.get("/policies")
def policies(db: Db, actor: Actor):
    return success_response("Leave policies", leave_service.list_policies(db))


@router.get("/summary")
def summary(db: Db, actor: Actor):
    return success_response("My leave summary", leave_service.my_summary(db, actor))


@router.get("/holidays")
def holidays(db: Db, actor: Actor):
    return success_response(
        "Upcoming company holidays", leave_service.my_upcoming_holidays(db, actor)
    )


@router.get("/admin/policies")
def admin_policies(db: Db, actor: Admin):
    return success_response(
        "Leave policies", leave_service.list_policies(db, include_drafts=True)
    )


@router.get("/balances")
def balances(db: Db, actor: Actor):
    return success_response(
        "Employee leave balances", leave_service.my_balances(db, actor)
    )


@router.post("/policies", status_code=status.HTTP_201_CREATED)
def create_policy(data: PolicyIn, db: Db, actor: Admin):
    if data.effective_to < data.effective_from:
        raise HTTPException(422, "Effective end must follow effective start")
    return success_response(
        "Draft policy created",
        leave_service.create_policy(db, actor, data.model_dump(exclude_none=True)),
        201,
    )


@router.post("/policies/{policy_id}/publish")
def publish(policy_id: UUID, db: Db, actor: Admin):
    return success_response(
        "Policy published", leave_service.publish_policy(db, policy_id)
    )


@router.put("/policies/{policy_id}")
def edit_policy(policy_id: UUID, data: PolicyIn, db: Db, actor: Admin):
    return success_response(
        "Draft policy updated",
        leave_service.edit_draft_policy(db, policy_id, data.model_dump(exclude_none=True)),
    )


@router.post("/policies/{policy_id}/versions", status_code=status.HTTP_201_CREATED)
def new_policy_version(policy_id: UUID, db: Db, actor: Admin):
    return success_response(
        "Draft policy version created",
        leave_service.create_policy_version(db, actor, policy_id),
        201,
    )


@router.post("/policies/{policy_id}/archive")
def archive_policy(policy_id: UUID, db: Db, actor: Admin):
    return success_response(
        "Policy archived", leave_service.archive_policy(db, policy_id)
    )


@router.get("/workflow-levels")
def workflow_levels(db: Db, actor: Admin):
    return success_response(
        "Leave approval workflow levels", leave_service.list_workflow_levels(db)
    )


@router.post("/workflow-levels", status_code=status.HTTP_201_CREATED)
def create_workflow_level(data: WorkflowLevelIn, db: Db, actor: Admin):
    return success_response(
        "Approval level created",
        leave_service.save_workflow_level(db, data.model_dump()),
        201,
    )


@router.put("/workflow-levels/{level_id}")
def update_workflow_level(level_id: UUID, data: WorkflowLevelIn, db: Db, actor: Admin):
    return success_response(
        "Approval level updated",
        leave_service.save_workflow_level(db, data.model_dump(), level_id),
    )


@router.delete("/workflow-levels/{level_id}")
def disable_workflow_level(level_id: UUID, db: Db, actor: Admin):
    return success_response(
        "Approval level disabled", leave_service.disable_workflow_level(db, level_id)
    )


@router.post("/applications", status_code=status.HTTP_201_CREATED)
def apply(data: ApplyIn, db: Db, actor: Actor):
    return success_response(
        "Leave application submitted",
        leave_service.apply(db, actor, data.model_dump()),
        201,
    )


@router.post("/wfh/applications", status_code=status.HTTP_201_CREATED)
def submit_wfh(data: WfhApplyIn, db: Db, actor: Actor):
    return success_response(
        "WFH request submitted",
        leave_service.submit_wfh(db, actor, data.model_dump()),
        201,
    )


@router.get("/wfh/applications")
def wfh_applications(
    db: Db,
    actor: Actor,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status_filter: str | None = Query(None, alias="status"),
):
    return success_response(
        "WFH requests",
        leave_service.list_wfh_applications(
            db, actor, page, page_size, status_filter=status_filter
        ),
    )


@router.get("/wfh/approvals")
def wfh_approvals(
    db: Db,
    actor: Actor,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    return success_response(
        "Assigned WFH approvals",
        leave_service.list_wfh_applications(db, actor, page, page_size, manager=True),
    )


@router.post("/wfh/applications/{application_id}/cancel")
def cancel_wfh(application_id: UUID, db: Db, actor: Actor):
    return success_response(
        "WFH request cancelled", leave_service.cancel_wfh(db, actor, application_id)
    )


@router.post("/wfh/applications/{application_id}/approve")
def approve_wfh(application_id: UUID, data: DecisionIn, db: Db, actor: Actor):
    return success_response(
        "WFH request approval recorded",
        leave_service.decide_wfh(db, actor, application_id, True, data.remarks),
    )


@router.post("/wfh/applications/{application_id}/reject")
def reject_wfh(application_id: UUID, data: DecisionIn, db: Db, actor: Actor):
    return success_response(
        "WFH request rejection recorded",
        leave_service.decide_wfh(db, actor, application_id, False, data.remarks),
    )


@router.get("/admin/wfh/applications")
def admin_wfh_applications(
    db: Db,
    actor: Admin,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status_filter: str | None = Query(None, alias="status"),
    search: str | None = Query(None, max_length=100),
    from_date: date | None = None,
    to_date: date | None = None,
):
    return success_response(
        "WFH requests",
        leave_service.list_wfh_applications(
            db,
            actor,
            page,
            page_size,
            admin=True,
            status_filter=status_filter,
            search=search,
            from_date=from_date,
            to_date=to_date,
        ),
    )


@router.get("/admin/wfh/attendance")
def admin_wfh_attendance(
    db: Db,
    actor: Admin,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    from_date: date | None = None,
    to_date: date | None = None,
    search: str | None = Query(None, max_length=100),
):
    return success_response(
        "Approved WFH attendance",
        leave_service.list_wfh_attendance(
            db, page, page_size, from_date, to_date, search
        ),
    )


@router.get("/admin/wfh/reports/export")
def export_admin_wfh_report(
    db: Db,
    actor: Admin,
    report_type: str = Query(pattern=r"^(REQUESTS|ATTENDANCE)$"),
    status_filter: str | None = Query(None, alias="status"),
    from_date: date | None = None,
    to_date: date | None = None,
    search: str | None = Query(None, max_length=100),
):
    if from_date and to_date and to_date < from_date:
        raise HTTPException(422, "Report end date must not precede its start date")

    def rows():
        page = 1
        headers = None
        while True:
            result = (
                leave_service.list_wfh_applications(
                    db,
                    actor,
                    page,
                    500,
                    admin=True,
                    status_filter=status_filter,
                    search=search,
                    from_date=from_date,
                    to_date=to_date,
                )
                if report_type == "REQUESTS"
                else leave_service.list_wfh_attendance(
                    db,
                    page,
                    500,
                    from_date=from_date,
                    to_date=to_date,
                    search=search,
                )
            )
            for item in result["items"]:
                if headers is None:
                    headers = list(item)
                    buffer = StringIO()
                    csv.writer(buffer).writerow(headers)
                    yield buffer.getvalue()
                buffer = StringIO()
                csv.writer(buffer).writerow(
                    [_csv_safe(item.get(key)) for key in headers]
                )
                yield buffer.getvalue()
            if page >= result["total_pages"]:
                break
            page += 1

    filename = f"wfh-{report_type.lower()}-{date.today().isoformat()}.csv"
    return StreamingResponse(
        rows(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/applications")
def applications(
    db: Db,
    actor: Actor,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status_filter: str | None = Query(None, alias="status"),
    from_date: date | None = None,
    to_date: date | None = None,
    search: str | None = Query(None, max_length=100),
):
    return success_response(
        "Leave applications",
        leave_service.list_my_requests(
            db,
            actor,
            page,
            page_size,
            status_filter=status_filter,
            from_date=from_date,
            to_date=to_date,
            search=search,
        ),
    )


@router.get("/approvals")
def approvals(
    db: Db,
    actor: Actor,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    return success_response(
        "Assigned leave approvals",
        leave_service.list_applications(db, actor, page, page_size, manager=True),
    )


@router.post("/applications/{application_id}/cancel")
def cancel_application(application_id: UUID, db: Db, actor: Actor):
    return success_response(
        "Leave application cancelled",
        leave_service.cancel_application(db, actor, application_id),
    )


@router.get("/admin/summary")
def admin_summary(db: Db, actor: Admin):
    return success_response("Leave dashboard summary", leave_service.admin_summary(db))


@router.get("/admin/applications")
def admin_applications(
    db: Db,
    actor: Admin,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status_filter: str | None = Query(None, alias="status"),
    employee_id: UUID | None = None,
    department_id: UUID | None = None,
    leave_type: str | None = Query(None, max_length=50),
    from_date: date | None = None,
    to_date: date | None = None,
    search: str | None = Query(None, max_length=100),
):
    return success_response(
        "Leave applications",
        leave_service.list_applications(
            db,
            actor,
            page,
            page_size,
            admin=True,
            status_filter=status_filter,
            employee_id=employee_id,
            department_id=department_id,
            leave_type=leave_type,
            from_date=from_date,
            to_date=to_date,
            search=search,
        ),
    )


@router.get("/admin/balances")
def admin_balances(
    db: Db,
    actor: Admin,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    employee_id: UUID | None = None,
    search: str | None = Query(None, max_length=100),
):
    return success_response(
        "Employee leave balances",
        leave_service.list_admin_balances(
            db, page, page_size, employee_id=employee_id, search=search
        ),
    )


@router.get("/admin/transactions")
def admin_transactions(
    db: Db,
    actor: Admin,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    employee_id: UUID | None = None,
):
    return success_response(
        "Leave balance transactions",
        leave_service.list_transactions(db, page, page_size, employee_id),
    )


def _report_rows(
    db: Session,
    report_type: str,
    page: int,
    page_size: int,
    from_date: date | None,
    to_date: date | None,
    department_id: UUID | None,
    search: str | None,
) -> dict:
    if from_date and to_date and to_date < from_date:
        raise HTTPException(422, "Report end date must not precede its start date")
    return leave_service.list_report(
        db,
        report_type,
        page,
        page_size,
        from_date=from_date,
        to_date=to_date,
        department_id=department_id,
        search=search,
    )


@router.get("/admin/reports")
def admin_report(
    db: Db,
    actor: Admin,
    report_type: str = Query(
        pattern=r"^(BALANCES|DEPARTMENT_SUMMARY|LEAVE_TAKEN|PENDING|REJECTED_CANCELLED|UTILIZATION|LWP|HALF_DAY|FULL_DAY)$"
    ),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    from_date: date | None = None,
    to_date: date | None = None,
    department_id: UUID | None = None,
    search: str | None = Query(None, max_length=100),
):
    return success_response(
        "Leave report",
        _report_rows(
            db, report_type, page, page_size, from_date, to_date, department_id, search
        ),
    )


@router.get("/admin/reports/export")
def export_admin_report(
    db: Db,
    actor: Admin,
    report_type: str = Query(
        pattern=r"^(BALANCES|DEPARTMENT_SUMMARY|LEAVE_TAKEN|PENDING|REJECTED_CANCELLED|UTILIZATION|LWP|HALF_DAY|FULL_DAY)$"
    ),
    from_date: date | None = None,
    to_date: date | None = None,
    department_id: UUID | None = None,
    search: str | None = Query(None, max_length=100),
):
    def rows():
        page = 1
        page_size = 500
        header_written = False
        while True:
            result = _report_rows(
                db,
                report_type,
                page,
                page_size,
                from_date,
                to_date,
                department_id,
                search,
            )
            items = result["items"]
            if items:
                buffer = StringIO()
                writer = csv.DictWriter(buffer, fieldnames=list(items[0]))
                if not header_written:
                    writer.writeheader()
                    header_written = True
                for item in items:
                    writer.writerow(
                        {key: _csv_safe(value) for key, value in item.items()}
                    )
                yield buffer.getvalue()
            if page >= result["total_pages"]:
                break
            page += 1

    filename = f"leave-{report_type.lower()}-{date.today().isoformat()}.csv"
    return StreamingResponse(
        rows(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _csv_safe(value: object) -> object:
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@")):
        try:
            Decimal(value)
        except Exception:
            return "'" + value
    return value


@router.post("/applications/{application_id}/approve")
def approve(application_id: UUID, data: DecisionIn, db: Db, actor: Actor):
    return success_response(
        "Leave approval recorded",
        leave_service.decide(db, actor, application_id, True, data.remarks),
    )


@router.post("/applications/{application_id}/reject")
def reject(application_id: UUID, data: DecisionIn, db: Db, actor: Actor):
    return success_response(
        "Leave rejection recorded",
        leave_service.decide(db, actor, application_id, False, data.remarks),
    )


@router.post("/adjustments")
def adjustment(data: AdjustmentIn, db: Db, actor: Admin):
    return success_response(
        "Leave balance adjusted",
        leave_service.adjust(
            db,
            data.employee_id,
            data.policy_id,
            data.leave_type,
            data.amount,
            data.remarks,
            actor,
        ),
    )


@router.post("/jobs/expire-overdue")
def expire(db: Db, actor: Admin):
    return success_response(
        "Overdue leave applications expired",
        {"expired": leave_service.expire_overdue(db)},
    )


@router.post("/jobs/accrue")
def accrue(db: Db, actor: Admin, on_date: Annotated[date, Query()]):
    return success_response(
        "Leave accrual run completed",
        {"transactions_created": leave_service.run_accruals(db, on_date)},
    )


@router.post("/jobs/year-end")
def year_end(db: Db, actor: Admin, on_date: Annotated[date, Query()]):
    return success_response(
        "Leave policy year-end run completed",
        {"balances_processed": leave_service.process_policy_year_end(db, on_date)},
    )
