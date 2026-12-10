"""Work session tracking, email OTP verification, and session history endpoints."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.database.session import get_db
from app.models.hrms import User
from app.schemas.auth import ApiResponse
from app.services import work_session_service
from app.utils.responses import success_response

router = APIRouter(prefix="/work-sessions", tags=["Work Sessions"])
Db = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]


class SendOtpRequest(BaseModel):
    mode: Literal["start", "stop"]
    location: str | None = Field(default=None, max_length=40)


class VerifyOtpRequest(BaseModel):
    mode: Literal["start", "stop"]
    otp: str = Field(min_length=6, max_length=12)
    location: str | None = Field(default=None, max_length=40)


@router.get("/current", response_model=ApiResponse[dict])
def current_work_session(db: Db, user: CurrentUser):
    """Return active running work session state and session history for the current user."""
    return success_response(
        "Work session state",
        work_session_service.get_session_state(db, user),
    )


@router.get("/history", response_model=ApiResponse[list[dict] | dict])
def work_session_history(
    db: Db,
    user: CurrentUser,
    search: str | None = None,
    page: Annotated[int | None, Query(ge=1)] = None,
    page_size: Annotated[int, Query(ge=1, le=100)] = 10,
):
    """Return persisted work session history strictly for the authenticated user."""
    return success_response(
        "Work session history",
        work_session_service.get_session_history(
            db, user, search=search, page=page, page_size=page_size
        ),
    )


@router.post("/otp/send", response_model=ApiResponse[dict])
def send_session_otp(payload: SendOtpRequest, db: Db, user: CurrentUser):
    """Generate and email a 6-digit verification OTP to the authenticated user's email."""
    result = work_session_service.send_work_session_otp(
        db,
        user,
        mode=payload.mode,
        location=payload.location,
    )
    return success_response("Verification OTP sent to your email", result)


@router.post("/otp/verify", response_model=ApiResponse[dict])
def verify_session_otp(payload: VerifyOtpRequest, db: Db, user: CurrentUser):
    """Verify the email OTP and start or stop the user's work session."""
    result = work_session_service.verify_work_session_otp(
        db,
        user,
        mode=payload.mode,
        otp=payload.otp,
        location=payload.location,
    )
    message = (
        "Work session started"
        if payload.mode == "start"
        else "Work session stopped and merged with attendance"
    )
    return success_response(message, result)
