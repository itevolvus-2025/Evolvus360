"""HR approval hub endpoints."""

from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Query, status
from fastapi.exceptions import HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.dependencies import require_permission_codes
from app.database.session import get_db
from app.models.hrms import EmployeeDocuments, EmployeeEmploymentDetails, User
from app.services.authorization_service import assert_employee_or_user_scope
from app.schemas.auth import ApiResponse
from app.services import approval_service
from app.utils.responses import success_response

router = APIRouter(prefix="/approvals/employees", tags=["Employee approvals"])
DbSession = Annotated[Session, Depends(get_db)]
ApprovalReader = Annotated[User, Depends(require_permission_codes("employees.approvals.view"))]
ApprovalDocumentReader = Annotated[User, Depends(require_permission_codes("employees.approvals.documents.view"))]
EmployeeApprover = Annotated[User, Depends(require_permission_codes("employees.approve"))]
EmployeeRejector = Annotated[User, Depends(require_permission_codes("employees.reject"))]
ApprovalEmailOperator = Annotated[User, Depends(require_permission_codes("employees.approvals.email.retry"))]
CredentialOperator = Annotated[User, Depends(require_permission_codes("employees.credentials.regenerate"))]


class RejectionRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=4000)


class CompanyEmailUpdateRequest(BaseModel):
    company_email: EmailStr


class ApproveEmployeeRequest(BaseModel):
    company_email: str | None = None

    @field_validator("company_email", mode="before")
    @classmethod
    def normalize_blank(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("company_email")
    @classmethod
    def validate_non_empty_email(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return value
        # Validate email syntax via Pydantic EmailStr adapter while allowing "" to clear/trigger 409 cleanly
        from pydantic import TypeAdapter

        return str(TypeAdapter(EmailStr).validate_python(value))


@router.get("", response_model=ApiResponse[dict])
def list_approvals(
    db: DbSession,
    user: ApprovalReader,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 10,
    search: str | None = None,
    onboarding_status: str | None = None,
):
    data = approval_service.list_pending(
        db,
        user,
        page=page,
        page_size=page_size,
        search=search,
        onboarding_status=onboarding_status,
    )
    return success_response("Employee approvals fetched", data)


@router.get("/{employee_id}", response_model=ApiResponse[dict])
def approval_details(employee_id: UUID, db: DbSession, user: ApprovalReader):
    return success_response(
        "Employee approval details fetched", approval_service.details(db, user, employee_id)
    )


@router.get("/{employee_id}/documents/{document_id}")
def download_document(
    employee_id: UUID, document_id: UUID, db: DbSession, user: ApprovalDocumentReader
):
    assert_employee_or_user_scope(db, user.id, employee_id)
    document = db.scalar(
        select(EmployeeDocuments)
        .join(EmployeeEmploymentDetails)
        .where(
            EmployeeDocuments.id == document_id,
            or_(
                EmployeeDocuments.employee_id == employee_id,
                EmployeeEmploymentDetails.user_id == employee_id,
            ),
            EmployeeEmploymentDetails.deleted_at.is_(None),
        )
    )
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    root = Path(get_settings().private_upload_dir).resolve()
    path = Path(document.storage_path).resolve()
    try:
        path.relative_to(root)
    except ValueError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found") from None
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    return FileResponse(
        path,
        media_type=document.mime_type,
        filename=document.original_filename,
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.patch("/{employee_id}/company-email", response_model=ApiResponse[dict])
def update_company_email(
    employee_id: UUID,
    payload: CompanyEmailUpdateRequest,
    db: DbSession,
    user: EmployeeApprover,
):
    result = approval_service.update_company_email(
        db, user, employee_id, str(payload.company_email)
    )
    return success_response("Company email updated", result)


@router.post("/{employee_id}/approve", response_model=ApiResponse[dict])
def approve_employee(
    employee_id: UUID,
    db: DbSession,
    user: EmployeeApprover,
    payload: ApproveEmployeeRequest | None = Body(default=None),
):
    result = approval_service.approve(
        db,
        user,
        employee_id,
        company_email=payload.company_email if payload else None,
    )
    return success_response("Employee approved", result)


@router.post("/{employee_id}/reject", response_model=ApiResponse[dict])
def reject_employee(
    employee_id: UUID, payload: RejectionRequest, db: DbSession, user: EmployeeRejector
):
    result = approval_service.reject(db, user, employee_id, payload.reason)
    return success_response("Employee rejected", result)


@router.post("/{employee_id}/emails/{event}/retry", response_model=ApiResponse[dict])
def retry_email(employee_id: UUID, event: str, db: DbSession, user: ApprovalEmailOperator):
    return success_response(
        "Email delivery retried", approval_service.retry_email(db, user, employee_id, event)
    )


@router.post("/{employee_id}/credentials/regenerate", response_model=ApiResponse[dict])
def regenerate_credentials(employee_id: UUID, db: DbSession, user: CredentialOperator):
    result = approval_service.regenerate_credentials(db, user, employee_id)
    return success_response("Temporary credential delivery retried", result)
