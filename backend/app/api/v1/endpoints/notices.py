"""Notice Board management, employee notice board, attachments, and notification APIs."""

from __future__ import annotations

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Body,
    Depends,
    File,
    Query,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.dependencies import require_any_permission_codes
from app.database.session import get_db
from app.models.hrms import User
from app.schemas.auth import ApiResponse
from app.schemas.notice import (
    BulkNoticeCreate,
    BulkPublishRequest,
    EmployeeNoticeFilter,
    NoticeCreate,
    NoticeDeactivateRequest,
    NoticeStatusFilter,
    NoticeUpdate,
    RecipientPreviewRequest,
)
from app.services import notice_service
from app.utils.responses import success_response

router = APIRouter(prefix="/notices", tags=["Notice Board"])
DbSession = Annotated[Session, Depends(get_db)]
NoticeManager = Annotated[
    User,
    Depends(require_any_permission_codes("notices.manage", "notices.project.manage")),
]
NoticeViewer = Annotated[
    User,
    Depends(
        require_any_permission_codes(
            "notices.view", "notices.manage", "notices.project.manage"
        )
    ),
]


@router.get("/access", response_model=ApiResponse[dict])
def get_notice_access(db: DbSession, user: NoticeViewer):
    return success_response(
        "Notice Board access fetched",
        notice_service.get_notice_access_summary(db, user),
    )


@router.get("/my", response_model=ApiResponse[dict])
def list_my_notices(
    db: DbSession,
    user: NoticeViewer,
    filter_by: Annotated[EmployeeNoticeFilter, Query(alias="filter")] = "all",
    search: str | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=50)] = 10,
):
    return success_response(
        "Employee notices fetched",
        notice_service.list_my_notices(
            db,
            user,
            filter_by=filter_by,
            search=search,
            page=page,
            page_size=page_size,
        ),
    )


@router.get("/my/{notice_id}", response_model=ApiResponse[dict])
def get_my_notice_detail(notice_id: UUID, db: DbSession, user: NoticeViewer):
    return success_response(
        "Notice details fetched",
        notice_service.get_my_notice_detail(db, user, notice_id),
    )


@router.get("/notifications", response_model=ApiResponse[dict])
def get_notifications(
    db: DbSession,
    user: NoticeViewer,
    limit: Annotated[int, Query(ge=1, le=25)] = 10,
):
    return success_response(
        "Notifications fetched",
        notice_service.get_notifications(db, user, limit=limit),
    )


@router.post("/notifications/mark-all-read", response_model=ApiResponse[dict])
def mark_all_notifications_read(db: DbSession, user: NoticeViewer):
    return success_response(
        "All notice notifications marked as read",
        notice_service.mark_all_notifications_read(db, user),
    )


@router.post("/recipients/preview", response_model=ApiResponse[dict])
def preview_recipients(
    payload: RecipientPreviewRequest, db: DbSession, user: NoticeManager
):
    return success_response(
        "Recipient preview computed",
        notice_service.preview_recipients(db, payload.recipients, actor=user),
    )


@router.get("/recipient-options/projects", response_model=ApiResponse[list[dict]])
def list_recipient_projects(db: DbSession, user: NoticeManager):
    return success_response(
        "Active projects fetched",
        notice_service.list_recipient_projects(db, actor=user),
    )


@router.get("/recipient-options/users", response_model=ApiResponse[list[dict]])
def list_recipient_users(
    db: DbSession,
    user: NoticeManager,
    search: str | None = None,
):
    return success_response(
        "Active users fetched",
        notice_service.list_active_recipient_users(db, actor=user, search=search),
    )


@router.get("", response_model=ApiResponse[dict])
def list_notices(
    db: DbSession,
    user: NoticeManager,
    search: str | None = None,
    status_filter: Annotated[NoticeStatusFilter | None, Query(alias="status")] = None,
    published_from: date | None = None,
    published_to: date | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 10,
):
    return success_response(
        "Notices fetched",
        notice_service.list_notices_admin(
            db,
            actor=user,
            search=search,
            status_filter=status_filter,
            published_from=published_from,
            published_to=published_to,
            page=page,
            page_size=page_size,
        ),
    )


@router.post("", response_model=ApiResponse[dict], status_code=status.HTTP_201_CREATED)
def create_notice(payload: NoticeCreate, db: DbSession, user: NoticeManager):
    return success_response(
        "Notice draft created",
        notice_service.create_notice(db, user, payload),
        status.HTTP_201_CREATED,
    )


@router.post(
    "/bulk", response_model=ApiResponse[list[dict]], status_code=status.HTTP_201_CREATED
)
def create_notices_bulk(payload: BulkNoticeCreate, db: DbSession, user: NoticeManager):
    return success_response(
        "Notice drafts created",
        notice_service.create_notices_bulk(db, user, payload),
        status.HTTP_201_CREATED,
    )


@router.post("/bulk-publish", response_model=ApiResponse[list[dict]])
def publish_notices_bulk(
    payload: BulkPublishRequest,
    background_tasks: BackgroundTasks,
    db: DbSession,
    user: NoticeManager,
):
    results, queued_email_ids = notice_service.publish_notices_bulk(
        db, user, payload.notice_ids
    )
    if queued_email_ids:
        background_tasks.add_task(
            notice_service.dispatch_notice_emails_batch, queued_email_ids
        )
    return success_response("Notices published successfully", results)


@router.get("/{notice_id}", response_model=ApiResponse[dict])
def get_notice_detail(
    notice_id: UUID,
    db: DbSession,
    user: NoticeManager,
    recipient_page: Annotated[int, Query(ge=1)] = 1,
    recipient_page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    recipient_search: str | None = None,
):
    return success_response(
        "Notice details fetched",
        notice_service.get_notice_admin_detail(
            db,
            notice_id,
            actor=user,
            recipient_page=recipient_page,
            recipient_page_size=recipient_page_size,
            recipient_search=recipient_search,
        ),
    )


@router.put("/{notice_id}", response_model=ApiResponse[dict])
def update_notice(
    notice_id: UUID, payload: NoticeUpdate, db: DbSession, user: NoticeManager
):
    return success_response(
        "Notice draft updated",
        notice_service.update_notice(db, user, notice_id, payload),
    )


@router.post(
    "/{notice_id}/attachments",
    response_model=ApiResponse[dict],
    status_code=status.HTTP_201_CREATED,
)
async def upload_attachment(
    notice_id: UUID,
    db: DbSession,
    user: NoticeManager,
    file: UploadFile = File(...),
):
    limit = get_settings().max_notice_file_size_bytes + 1
    contents = await file.read(limit)
    result = notice_service.upload_notice_attachment(
        db,
        user,
        notice_id,
        file.filename or "",
        file.content_type,
        contents,
    )
    return success_response(
        "Attachment uploaded", result, status.HTTP_201_CREATED
    )


@router.delete(
    "/{notice_id}/attachments/{attachment_id}", response_model=ApiResponse[None]
)
def delete_attachment(
    notice_id: UUID, attachment_id: UUID, db: DbSession, user: NoticeManager
):
    notice_service.delete_notice_attachment(db, user, notice_id, attachment_id)
    return success_response("Attachment removed", None)


@router.post("/{notice_id}/publish", response_model=ApiResponse[dict])
def publish_notice(
    notice_id: UUID,
    background_tasks: BackgroundTasks,
    db: DbSession,
    user: NoticeManager,
):
    detail, queued_email_ids = notice_service.publish_notice(db, user, notice_id)
    if queued_email_ids:
        background_tasks.add_task(
            notice_service.dispatch_notice_emails_batch, queued_email_ids
        )
    return success_response("Notice published successfully", detail)


@router.post("/{notice_id}/deactivate", response_model=ApiResponse[dict])
def deactivate_notice(
    notice_id: UUID,
    db: DbSession,
    user: NoticeManager,
    payload: NoticeDeactivateRequest | None = Body(default=None),
):
    detail = notice_service.deactivate_notice(
        db, user, notice_id, payload.reason if payload else None
    )
    return success_response("Notice deactivated successfully", detail)


@router.post(
    "/{notice_id}/emails/{email_log_id}/retry", response_model=ApiResponse[dict]
)
def retry_notice_email(
    notice_id: UUID, email_log_id: UUID, db: DbSession, user: NoticeManager
):
    result = notice_service.retry_notice_email(db, user, notice_id, email_log_id)
    return success_response("Email retry processed", result)


@router.post("/{notice_id}/emails/retry-failed", response_model=ApiResponse[dict])
def retry_failed_notice_emails(
    notice_id: UUID, db: DbSession, user: NoticeManager
):
    result = notice_service.retry_all_failed_emails(db, user, notice_id)
    return success_response("Failed emails retried", result)


@router.get("/{notice_id}/attachments/{attachment_id}/download")
def download_attachment(
    notice_id: UUID,
    attachment_id: UUID,
    db: DbSession,
    user: NoticeViewer,
    preview: bool = False,
):
    is_manager = notice_service.can_user_access_notice_as_manager(db, user, notice_id)
    attachment, file_path = notice_service.get_attachment_for_access(
        db,
        user,
        notice_id,
        attachment_id,
        is_manager=is_manager,
    )
    spec = notice_service.ALLOWED_ATTACHMENT_SPECS.get(
        attachment.file_extension.lower(), {}
    )
    disposition = (
        "inline" if preview and bool(spec.get("previewable", False)) else "attachment"
    )
    return FileResponse(
        file_path,
        media_type=attachment.mime_type,
        filename=attachment.original_file_name,
        content_disposition_type=disposition,
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
