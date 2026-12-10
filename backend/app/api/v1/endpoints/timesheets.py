"""Project Manager weekly timesheets and attendance correction review endpoints."""

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.database.session import get_db
from app.models.hrms import User
from app.schemas.auth import ApiResponse
from app.services.authorization_service import effective_permission_codes, has_super_admin_role
from app.services.timesheet_service import (
    get_manager_weekly_timesheet,
    list_manager_correction_requests,
    review_correction_request,
)
from app.utils.responses import success_response

router = APIRouter(prefix="/timesheets", tags=["Employee Timesheets"])
Db = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]


def _require_timesheet_viewer(
    user: CurrentUser,
    db: Db,
) -> User:
    if has_super_admin_role(db, user.id):
        return user
    codes = effective_permission_codes(db, user.id)
    if "projects.view" in codes or "employees.view" in codes or "timesheets.view" in codes:
        return user
    raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient permission")


Viewer = Annotated[User, Depends(_require_timesheet_viewer)]


class CorrectionReviewPayload(BaseModel):
    remarks: str | None = Field(default=None, max_length=500)


class BulkCorrectionReviewPayload(BaseModel):
    request_ids: list[UUID] = Field(min_length=1, max_length=100)
    decision: str = Field(pattern="^(APPROVED|REJECTED)$")
    remarks: str | None = Field(default=None, max_length=500)


@router.get("/weekly", response_model=ApiResponse[dict])
def weekly_project_timesheet(
    db: Db,
    user: Viewer,
    week_start: date = Query(),
    notify_shortfalls: bool = True,
    search: str | None = None,
    page: Annotated[int | None, Query(ge=1)] = None,
    page_size: Annotated[int, Query(ge=1, le=100)] = 10,
):
    """Return weekly project-member attendance for Manager / PM with auto-approval and <9h shortfall emails."""
    return success_response(
        "Weekly employee timesheet",
        get_manager_weekly_timesheet(
            db,
            user,
            week_start,
            notify_shortfalls=notify_shortfalls,
            search=search,
            page=page,
            page_size=page_size,
        ),
    )


@router.get("/correction-requests", response_model=ApiResponse[list[dict] | dict])
def manager_correction_requests(
    db: Db,
    user: Viewer,
    search: str | None = None,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    page: Annotated[int | None, Query(ge=1)] = None,
    page_size: Annotated[int, Query(ge=1, le=100)] = 10,
):
    """Return attendance correction requests routed to the signed-in Project Manager (or global admin)."""
    return success_response(
        "Manager correction requests",
        list_manager_correction_requests(
            db,
            user,
            search=search,
            status_filter=status_filter,
            page=page,
            page_size=page_size,
        ),
    )


@router.post("/correction-requests/{request_id}/approve", response_model=ApiResponse[dict])
def approve_correction_request(
    request_id: UUID,
    db: Db,
    user: CurrentUser,
    payload: CorrectionReviewPayload | None = None,
):
    """Approve an attendance correction request and automatically update DailyAttendance."""
    updated = review_correction_request(
        db,
        user,
        request_id,
        decision="APPROVED",
        remarks=payload.remarks if payload else None,
    )
    return success_response("Attendance correction approved", updated)


@router.post("/correction-requests/{request_id}/reject", response_model=ApiResponse[dict])
def reject_correction_request(
    request_id: UUID,
    db: Db,
    user: CurrentUser,
    payload: CorrectionReviewPayload | None = None,
):
    """Reject an attendance correction request while leaving attendance unchanged."""
    updated = review_correction_request(
        db,
        user,
        request_id,
        decision="REJECTED",
        remarks=payload.remarks if payload else None,
    )
    return success_response("Attendance correction rejected", updated)


@router.post("/correction-requests/bulk-review", response_model=ApiResponse[list[dict]])
def bulk_review_correction_requests(
    payload: BulkCorrectionReviewPayload,
    db: Db,
    user: CurrentUser,
):
    """Approve or reject one or more selected correction requests."""
    results = [
        review_correction_request(
            db,
            user,
            req_id,
            decision=payload.decision,
            remarks=payload.remarks,
        )
        for req_id in payload.request_ids
    ]
    return success_response("Correction requests updated", results)
