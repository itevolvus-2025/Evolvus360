"""Notice Board service: CRUD, attachment security, recipient resolution, publication, email dispatch, and notifications."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
import io
import json
import logging
from pathlib import Path
from uuid import UUID, uuid4
import zipfile
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from cryptography.fernet import Fernet
from fastapi import HTTPException, status
from sqlalchemy import Select, func, inspect, or_, select, text
from sqlalchemy.orm import Session, joinedload

from app.core.config import get_settings
from app.database.session import SessionLocal
from app.models.hrms import (
    Department,
    EmailDispatchOutbox,
    EmployeeEmploymentDetails,
    Role,
    User,
    UserRole,
    UserType,
)
from app.models.notice import (
    Notice,
    NoticeAttachment,
    NoticeEmailLog,
    NoticeRecipient,
)
from app.models.project import Project, ProjectManager, ProjectMember
from app.schemas.notice import (
    BulkNoticeCreate,
    NoticeCreate,
    NoticeUpdate,
    RecipientSelection,
)
from app.services import email_client
from app.services.authorization_service import (
    effective_permission_codes,
    has_super_admin_role,
)
from app.utils.html_sanitizer import html_to_plain_text

logger = logging.getLogger(__name__)

ALLOWED_ATTACHMENT_SPECS: dict[str, dict[str, object]] = {
    ".png": {"mimes": {"image/png"}, "kind": "png", "previewable": True},
    ".jpg": {"mimes": {"image/jpeg"}, "kind": "jpeg", "previewable": True},
    ".jpeg": {"mimes": {"image/jpeg"}, "kind": "jpeg", "previewable": True},
    ".pdf": {"mimes": {"application/pdf"}, "kind": "pdf", "previewable": True},
    ".doc": {"mimes": {"application/msword"}, "kind": "ole2", "previewable": False},
    ".xls": {
        "mimes": {"application/vnd.ms-excel"},
        "kind": "ole2",
        "previewable": False,
    },
    ".ppt": {
        "mimes": {"application/vnd.ms-powerpoint"},
        "kind": "ole2",
        "previewable": False,
    },
    ".docx": {
        "mimes": {
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        },
        "kind": "zip_word",
        "previewable": False,
    },
    ".xlsx": {
        "mimes": {
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        },
        "kind": "zip_xl",
        "previewable": False,
    },
    ".pptx": {
        "mimes": {
            "application/vnd.openxmlformats-officedocument.presentationml.presentation"
        },
        "kind": "zip_ppt",
        "previewable": False,
    },
    ".txt": {"mimes": {"text/plain"}, "kind": "text", "previewable": False},
    ".csv": {
        "mimes": {"text/csv", "application/csv", "application/vnd.ms-excel", "text/plain"},
        "kind": "text",
        "previewable": False,
    },
}

OLE2_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
FORBIDDEN_TEXT_PREFIXES = (b"MZ", b"\x7fELF", b"\xfe\xed\xfa", b"\xcf\xfa\xed\xfe", b"PK\x03\x04", b"%PDF-", b"#!")
NOTICE_TEMPLATE_KEY = "NOTICE_BOARD_PUBLISHED"


def _user_display_name(user: User | None) -> str:
    if user is None:
        return "System"
    full = f"{user.first_name or ''} {user.last_name or ''}".strip()
    return full or user.email


def _format_published_timestamp(value: datetime | None) -> str:
    if value is None:
        return ""
    settings = get_settings()
    try:
        tz = ZoneInfo(settings.attendance_reminder_timezone)
    except ZoneInfoNotFoundError:
        tz = UTC
    aware = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    return aware.astimezone(tz).strftime("%d %b %Y, %I:%M %p %Z")


def _notice_url(notice_id: UUID) -> str:
    base = get_settings().frontend_notice_base_url.rstrip("/")
    return f"{base}/view/{notice_id}"


def _derive_recipient_type(selection: RecipientSelection) -> str:
    if selection.all_active_users:
        return "ALL_ACTIVE_USERS"
    selected_groups = [
        name
        for name, values in (
            ("SELECTED_USERS", selection.user_ids),
            ("DEPARTMENTS", selection.department_ids),
            ("USER_TYPES", selection.user_type_ids),
            ("ROLES", selection.role_ids),
            ("PROJECTS", selection.project_ids),
        )
        if values
    ]
    if not selected_groups:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Select at least one recipient group or choose All Active Users.",
        )
    return selected_groups[0] if len(selected_groups) == 1 else "MIXED"


def _serialize_filters(selection: RecipientSelection) -> dict:
    return {
        "all_active_users": bool(selection.all_active_users),
        "user_ids": [str(item) for item in selection.user_ids],
        "department_ids": [str(item) for item in selection.department_ids],
        "user_type_ids": [str(item) for item in selection.user_type_ids],
        "role_ids": [str(item) for item in selection.role_ids],
        "project_ids": [str(item) for item in selection.project_ids],
    }


def _selection_from_notice(notice: Notice) -> RecipientSelection:
    raw = notice.recipient_filters or {}
    return RecipientSelection.model_validate(
        {
            "all_active_users": bool(
                raw.get("all_active_users")
                or notice.recipient_type == "ALL_ACTIVE_USERS"
            ),
            "user_ids": raw.get("user_ids") or [],
            "department_ids": raw.get("department_ids") or [],
            "user_type_ids": raw.get("user_type_ids") or [],
            "role_ids": raw.get("role_ids") or [],
            "project_ids": raw.get("project_ids") or [],
        }
    )


def _has_global_notice_manage(db: Session, actor: User | None) -> bool:
    if actor is None:
        return True
    if has_super_admin_role(db, actor.id):
        return True
    return "notices.manage" in effective_permission_codes(db, actor.id)


def _has_project_tables(db: Session) -> bool:
    insp = inspect(db.connection())
    return (
        insp.has_table("projects")
        and insp.has_table("project_managers")
        and insp.has_table("project_members")
    )


def _get_actor_managed_projects(db: Session, actor: User) -> list[Project]:
    if not _has_project_tables(db):
        return []
    actor_emp = db.scalar(
        select(EmployeeEmploymentDetails).where(
            EmployeeEmploymentDetails.user_id == actor.id,
            EmployeeEmploymentDetails.deleted_at.is_(None),
        )
    )
    if actor_emp is None:
        return []
    return list(
        db.scalars(
            select(Project)
            .join(ProjectManager, ProjectManager.project_id == Project.id)
            .where(
                ProjectManager.manager_employee_id == actor_emp.id,
                ProjectManager.is_active.is_(True),
                Project.status == "ACTIVE",
            )
            .order_by(Project.project_name.asc())
        ).all()
    )


def _get_actor_managed_project_ids(
    db: Session, actor: User, *, include_inactive_projects: bool = False
) -> set[UUID]:
    if not _has_project_tables(db):
        return set()
    actor_emp = db.scalar(
        select(EmployeeEmploymentDetails).where(
            EmployeeEmploymentDetails.user_id == actor.id,
            EmployeeEmploymentDetails.deleted_at.is_(None),
        )
    )
    if actor_emp is None:
        return set()
    stmt = (
        select(ProjectManager.project_id)
        .join(Project, Project.id == ProjectManager.project_id)
        .where(
            ProjectManager.manager_employee_id == actor_emp.id,
            ProjectManager.is_active.is_(True),
        )
    )
    if not include_inactive_projects:
        stmt = stmt.where(Project.status == "ACTIVE")
    return set(db.scalars(stmt).all())


def _project_participant_user_ids(
    db: Session, project_ids: Sequence[UUID]
) -> set[UUID]:
    if not project_ids or not _has_project_tables(db):
        return set()
    emp_ids: set[UUID] = set()
    emp_ids.update(
        db.scalars(
            select(ProjectMember.employee_id)
            .join(Project, Project.id == ProjectMember.project_id)
            .where(
                ProjectMember.project_id.in_(project_ids),
                ProjectMember.is_active.is_(True),
                Project.status == "ACTIVE",
            )
        ).all()
    )
    emp_ids.update(
        db.scalars(
            select(ProjectManager.manager_employee_id)
            .join(Project, Project.id == ProjectManager.project_id)
            .where(
                ProjectManager.project_id.in_(project_ids),
                ProjectManager.is_active.is_(True),
                Project.status == "ACTIVE",
            )
        ).all()
    )
    if not emp_ids:
        return set()
    eligible_emp_user_ids = select(EmployeeEmploymentDetails.user_id).where(
        EmployeeEmploymentDetails.id.in_(emp_ids),
        EmployeeEmploymentDetails.user_id.is_not(None),
        EmployeeEmploymentDetails.deleted_at.is_(None),
        EmployeeEmploymentDetails.employment_status == "ACTIVE",
    )
    return set(
        db.scalars(
            _active_users_base_query()
            .where(User.id.in_(eligible_emp_user_ids))
            .with_only_columns(User.id)
        ).all()
    )


def _validate_selection_scope(
    db: Session, actor: User | None, selection: RecipientSelection
) -> None:
    """Enforce project-only scoping for managers who lack global notices.manage."""
    if _has_global_notice_manage(db, actor):
        return
    assert actor is not None
    managed_ids = _get_actor_managed_project_ids(db, actor)
    if not managed_ids:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "You must be assigned as an active project manager on at least one active project to manage project notices.",
        )
    if (
        selection.all_active_users
        or selection.department_ids
        or selection.user_type_ids
        or selection.role_ids
    ):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Project managers can only send notices to their assigned projects and project members.",
        )
    if not selection.project_ids and not selection.user_ids:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Select at least one managed project or project member.",
        )
    if selection.project_ids and not set(selection.project_ids).issubset(managed_ids):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "You can only publish notices to projects you actively manage.",
        )
    if selection.user_ids:
        allowed_user_ids = _project_participant_user_ids(db, list(managed_ids))
        if not set(selection.user_ids).issubset(allowed_user_ids):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "You can only select active members or managers from your assigned projects.",
            )


def _is_project_scoped_selection(selection: RecipientSelection) -> bool:
    return (
        not selection.all_active_users
        and not selection.department_ids
        and not selection.user_type_ids
        and not selection.role_ids
    )


def _can_actor_access_notice(
    db: Session,
    actor: User | None,
    notice: Notice,
    *,
    require_mutation_scope: bool = False,
) -> bool:
    if _has_global_notice_manage(db, actor):
        return True
    assert actor is not None
    sel = _selection_from_notice(notice)
    if not _is_project_scoped_selection(sel):
        return False
    if notice.created_by == actor.id:
        return True
    managed_ids = _get_actor_managed_project_ids(
        db, actor, include_inactive_projects=True
    )
    if not managed_ids or not sel.project_ids:
        return False
    notice_project_ids = set(sel.project_ids)
    if require_mutation_scope:
        return notice_project_ids.issubset(managed_ids)
    return bool(notice_project_ids.intersection(managed_ids))


def _assert_actor_notice_access(
    db: Session,
    actor: User | None,
    notice: Notice,
    *,
    require_mutation_scope: bool = False,
) -> None:
    if not _can_actor_access_notice(
        db, actor, notice, require_mutation_scope=require_mutation_scope
    ):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "You do not have permission to access or manage this notice.",
        )


def get_notice_access_summary(db: Session, actor: User) -> dict:
    codes = effective_permission_codes(db, actor.id)
    can_manage_global = has_super_admin_role(db, actor.id) or ("notices.manage" in codes)
    can_manage_project = "notices.project.manage" in codes
    managed_projects = _get_actor_managed_projects(db, actor) if can_manage_project else []
    has_own_notices = False
    if can_manage_project and not can_manage_global and not managed_projects:
        has_own_notices = (
            db.scalar(
                select(Notice.id).where(Notice.created_by == actor.id).limit(1)
            )
            is not None
        )
    can_manage = can_manage_global or (
        can_manage_project and (len(managed_projects) > 0 or has_own_notices)
    )
    return {
        "can_manage_global": can_manage_global,
        "can_manage_project": can_manage_project,
        "has_managed_projects": len(managed_projects) > 0,
        "managed_project_count": len(managed_projects),
        "can_manage": can_manage,
    }


def _active_users_base_query() -> Select[tuple[User]]:
    inactive_employee_exists = (
        select(EmployeeEmploymentDetails.id)
        .where(
            EmployeeEmploymentDetails.user_id == User.id,
            EmployeeEmploymentDetails.deleted_at.is_(None),
            EmployeeEmploymentDetails.employment_status != "ACTIVE",
        )
        .exists()
    )
    return select(User).where(
        User.deleted_at.is_(None),
        User.is_active.is_(True),
        User.account_status == "ACTIVE",
        ~inactive_employee_exists,
    )


def resolve_active_recipients(
    db: Session, selection: RecipientSelection
) -> list[User]:
    """Resolve deduplicated active users matching the notice recipient criteria."""
    _derive_recipient_type(selection)
    query = _active_users_base_query()

    if not selection.all_active_users:
        clauses = []
        if selection.user_ids:
            clauses.append(User.id.in_(selection.user_ids))
        if selection.user_type_ids:
            clauses.append(User.user_type_id.in_(selection.user_type_ids))
        if selection.department_ids:
            dept_match = (
                select(EmployeeEmploymentDetails.id)
                .where(
                    EmployeeEmploymentDetails.user_id == User.id,
                    EmployeeEmploymentDetails.deleted_at.is_(None),
                    EmployeeEmploymentDetails.employment_status == "ACTIVE",
                    EmployeeEmploymentDetails.department_id.in_(
                        selection.department_ids
                    ),
                )
                .exists()
            )
            clauses.append(dept_match)
        if selection.role_ids:
            role_match = (
                select(UserRole.id)
                .join(Role, UserRole.role_id == Role.id)
                .where(
                    UserRole.user_id == User.id,
                    UserRole.role_id.in_(selection.role_ids),
                    Role.is_active.is_(True),
                    Role.is_deleted.is_(False),
                )
                .exists()
            )
            clauses.append(role_match)
        if selection.project_ids:
            project_user_ids = _project_participant_user_ids(db, selection.project_ids)
            if project_user_ids:
                clauses.append(User.id.in_(project_user_ids))
            else:
                clauses.append(User.id.is_(None))
        query = query.where(or_(*clauses))

    rows = list(
        db.scalars(
            query.options(joinedload(User.employee))
            .order_by(User.first_name, User.last_name, User.email)
        ).all()
    )
    deduped: dict[UUID, User] = {}
    for row in rows:
        deduped.setdefault(row.id, row)
    return list(deduped.values())


def preview_recipients(
    db: Session, selection: RecipientSelection, *, actor: User | None = None
) -> dict:
    _validate_selection_scope(db, actor, selection)
    users = resolve_active_recipients(db, selection)
    return {
        "total_recipients": len(users),
        "sample": [
            {
                "id": str(user.id),
                "name": _user_display_name(user),
                "email": user.email,
            }
            for user in users[:10]
        ],
    }


def list_recipient_projects(
    db: Session, *, actor: User | None = None
) -> list[dict]:
    if not _has_project_tables(db):
        return []
    if _has_global_notice_manage(db, actor):
        projects = list(
            db.scalars(
                select(Project)
                .where(Project.status == "ACTIVE")
                .order_by(Project.project_name.asc())
            ).all()
        )
    else:
        assert actor is not None
        projects = _get_actor_managed_projects(db, actor)

    result: list[dict] = []
    for project in projects:
        member_ids = _project_participant_user_ids(db, [project.id])
        result.append(
            {
                "id": str(project.id),
                "name": project.project_name,
                "member_count": len(member_ids),
            }
        )
    return result


def list_active_recipient_users(
    db: Session, *, actor: User | None = None, search: str | None = None
) -> list[dict]:
    query = _active_users_base_query().options(
        joinedload(User.employee).joinedload(EmployeeEmploymentDetails.department),
        joinedload(User.user_type),
    )
    if not _has_global_notice_manage(db, actor):
        assert actor is not None
        managed_ids = _get_actor_managed_project_ids(db, actor)
        if not managed_ids:
            return []
        allowed_user_ids = _project_participant_user_ids(db, list(managed_ids))
        if not allowed_user_ids:
            return []
        query = query.where(User.id.in_(allowed_user_ids))
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        query = query.where(
            or_(
                User.first_name.ilike(pattern),
                User.last_name.ilike(pattern),
                func.concat(
                    func.coalesce(User.first_name, ""),
                    " ",
                    func.coalesce(User.last_name, ""),
                ).ilike(pattern),
                User.email.ilike(pattern),
            )
        )
    users = list(
        db.scalars(query.order_by(User.first_name, User.last_name, User.email)).all()
    )
    return [
        {
            "id": str(u.id),
            "name": _user_display_name(u),
            "email": u.email,
            "department": (
                u.employee.department.name
                if u.employee and u.employee.department
                else (u.employee.department_name if u.employee else "")
            ),
            "user_type": u.user_type.type_name if u.user_type else "",
        }
        for u in users
    ]


def _validate_attachment_content(
    filename: str, content_type: str | None, contents: bytes
) -> tuple[str, str, str]:
    clean_name = Path(filename.replace("\\", "/")).name[:255]
    if not clean_name:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "Attachment file name is required."
        )
    ext = Path(clean_name).suffix.lower()
    spec = ALLOWED_ATTACHMENT_SPECS.get(ext)
    if spec is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Unsupported attachment file format ({ext or 'unknown'}). Allowed: PNG, JPG, JPEG, DOC, DOCX, XLS, XLSX, PPT, PPTX, PDF, TXT, CSV.",
        )

    settings = get_settings()
    if len(contents) == 0:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "Attachment file cannot be empty."
        )
    if len(contents) > settings.max_notice_file_size_bytes:
        max_mb = max(1, settings.max_notice_file_size_bytes // (1024 * 1024))
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            f"Attachment '{clean_name}' exceeds the {max_mb} MB file size limit.",
        )

    allowed_mimes: set[str] = spec["mimes"]  # type: ignore[assignment]
    normalized_mime = (content_type or "").split(";")[0].strip().lower()
    if normalized_mime and normalized_mime not in allowed_mimes and normalized_mime != "application/octet-stream":
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Attachment '{clean_name}' MIME type ({normalized_mime}) does not match extension {ext}.",
        )

    kind: str = spec["kind"]  # type: ignore[assignment]
    valid_sig = False
    if kind == "png":
        valid_sig = contents.startswith(b"\x89PNG\r\n\x1a\n")
    elif kind == "jpeg":
        valid_sig = contents.startswith(b"\xff\xd8\xff")
    elif kind == "pdf":
        valid_sig = contents.startswith(b"%PDF-")
    elif kind == "ole2":
        valid_sig = contents.startswith(OLE2_SIGNATURE)
    elif kind.startswith("zip_"):
        required_prefix = {
            "zip_word": "word/",
            "zip_xl": "xl/",
            "zip_ppt": "ppt/",
        }[kind]
        if contents.startswith(b"PK\x03\x04"):
            try:
                with zipfile.ZipFile(io.BytesIO(contents)) as archive:
                    names = archive.namelist()
                    valid_sig = any(name.startswith(required_prefix) for name in names)
            except zipfile.BadZipFile:
                valid_sig = False
    elif kind == "text":
        if b"\x00" not in contents and not any(
            contents.startswith(prefix) for prefix in FORBIDDEN_TEXT_PREFIXES
        ):
            try:
                contents.decode("utf-8")
                valid_sig = True
            except UnicodeDecodeError:
                try:
                    contents.decode("latin-1")
                    valid_sig = True
                except UnicodeDecodeError:
                    valid_sig = False

    if not valid_sig:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Attachment '{clean_name}' failed security signature validation.",
        )

    resolved_mime = (
        normalized_mime
        if normalized_mime and normalized_mime in allowed_mimes
        else next(iter(sorted(allowed_mimes)))
    )
    return clean_name, ext, resolved_mime


def _serialize_attachment(att: NoticeAttachment) -> dict:
    spec = ALLOWED_ATTACHMENT_SPECS.get(att.file_extension.lower(), {})
    return {
        "id": str(att.id),
        "notice_id": str(att.notice_id),
        "original_file_name": att.original_file_name,
        "file_extension": att.file_extension,
        "mime_type": att.mime_type,
        "file_size": att.file_size,
        "is_previewable": bool(spec.get("previewable", False)),
        "created_at": att.created_at,
    }


def _describe_recipient_criteria(_db: Session, notice: Notice) -> dict:
    sel = _selection_from_notice(notice)
    if sel.all_active_users:
        return {"label": "All Active Users", "details": ["All Active Users"]}

    parts: list[str] = []
    if sel.project_ids:
        parts.append(f"Projects ({len(sel.project_ids)})")
    if sel.department_ids:
        parts.append(f"Departments ({len(sel.department_ids)})")
    if sel.user_type_ids:
        parts.append(f"User Types ({len(sel.user_type_ids)})")
    if sel.role_ids:
        parts.append(f"Roles ({len(sel.role_ids)})")
    if sel.user_ids:
        parts.append(f"Selected Users ({len(sel.user_ids)})")
    return {
        "label": " | ".join(parts) if parts else "Custom Selection",
        "details": parts,
    }


def can_user_access_notice_as_manager(
    db: Session, actor: User, notice_id: UUID
) -> bool:
    if _has_global_notice_manage(db, actor):
        return True
    codes = effective_permission_codes(db, actor.id)
    if "notices.project.manage" not in codes:
        return False
    notice = _get_notice_or_404(db, notice_id)
    return _can_actor_access_notice(db, actor, notice, require_mutation_scope=False)


def _get_notice_or_404(db: Session, notice_id: UUID, *, lock: bool = False) -> Notice:
    stmt = select(Notice).where(Notice.id == notice_id)
    if lock:
        stmt = stmt.with_for_update()
    notice = db.scalar(stmt)
    if notice is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Notice not found.")
    return notice


def create_notice(db: Session, actor: User, payload: NoticeCreate) -> dict:
    _validate_selection_scope(db, actor, payload.recipients)
    recipient_type = _derive_recipient_type(payload.recipients)
    notice = Notice(
        title=payload.title,
        message=payload.message,
        recipient_type=recipient_type,
        recipient_filters=_serialize_filters(payload.recipients),
        send_email=payload.send_email,
        status="DRAFT",
        created_by=actor.id,
        updated_by=actor.id,
    )
    db.add(notice)
    db.commit()
    db.refresh(notice)
    return get_notice_admin_detail(db, notice.id, actor=actor)


def create_notices_bulk(
    db: Session, actor: User, payload: BulkNoticeCreate
) -> list[dict]:
    """Create multiple draft notices in a single transaction."""
    for item in payload.notices:
        _validate_selection_scope(db, actor, item.recipients)
    created: list[Notice] = []
    for item in payload.notices:
        recipient_type = _derive_recipient_type(item.recipients)
        notice = Notice(
            title=item.title,
            message=item.message,
            recipient_type=recipient_type,
            recipient_filters=_serialize_filters(item.recipients),
            send_email=item.send_email,
            status="DRAFT",
            created_by=actor.id,
            updated_by=actor.id,
        )
        db.add(notice)
        created.append(notice)
    db.commit()
    for notice in created:
        db.refresh(notice)
    return [get_notice_admin_detail(db, notice.id, actor=actor) for notice in created]


def publish_notices_bulk(
    db: Session, actor: User, notice_ids: list[UUID]
) -> tuple[list[dict], list[UUID]]:
    """Publish a list of draft notices and return published details + queued email log IDs."""
    deduped_ids = list(dict.fromkeys(notice_ids))
    results: list[dict] = []
    all_queued_ids: list[UUID] = []
    for notice_id in deduped_ids:
        detail, queued_ids = publish_notice(db, actor, notice_id, commit=False)
        results.append(detail)
        all_queued_ids.extend(queued_ids)
    db.commit()
    return results, all_queued_ids


def update_notice(
    db: Session, actor: User, notice_id: UUID, payload: NoticeUpdate
) -> dict:
    notice = _get_notice_or_404(db, notice_id, lock=True)
    _assert_actor_notice_access(db, actor, notice, require_mutation_scope=True)
    if notice.status != "DRAFT":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Published or deactivated notices are read-only and cannot be edited.",
        )
    if payload.title is not None:
        notice.title = payload.title
    if payload.message is not None:
        notice.message = payload.message
    if payload.recipients is not None:
        _validate_selection_scope(db, actor, payload.recipients)
        notice.recipient_type = _derive_recipient_type(payload.recipients)
        notice.recipient_filters = _serialize_filters(payload.recipients)
    if payload.send_email is not None:
        notice.send_email = payload.send_email
    notice.updated_by = actor.id
    db.commit()
    return get_notice_admin_detail(db, notice.id, actor=actor)


def upload_notice_attachment(
    db: Session,
    actor: User,
    notice_id: UUID,
    filename: str,
    content_type: str | None,
    contents: bytes,
) -> dict:
    notice = _get_notice_or_404(db, notice_id, lock=True)
    _assert_actor_notice_access(db, actor, notice, require_mutation_scope=True)
    if notice.status != "DRAFT":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Attachments can only be modified on draft notices.",
        )
    settings = get_settings()
    existing_count = (
        db.scalar(
            select(func.count(NoticeAttachment.id)).where(
                NoticeAttachment.notice_id == notice.id
            )
        )
        or 0
    )
    if existing_count >= settings.max_notice_attachments:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Maximum of {settings.max_notice_attachments} attachments allowed per notice.",
        )

    clean_name, ext, mime_type = _validate_attachment_content(
        filename, content_type, contents
    )
    upload_root = Path(settings.private_upload_dir).resolve()
    notice_dir = upload_root / "notices" / str(notice.id)
    notice_dir.mkdir(parents=True, exist_ok=True)
    stored_name = f"{uuid4().hex}{ext}"
    target_path = (notice_dir / stored_name).resolve()
    target_path.relative_to(upload_root)
    with target_path.open("xb") as fh:
        fh.write(contents)

    storage_key = f"notices/{notice.id}/{stored_name}"
    attachment = NoticeAttachment(
        notice_id=notice.id,
        original_file_name=clean_name,
        stored_file_name=stored_name,
        storage_key=storage_key,
        file_extension=ext,
        mime_type=mime_type,
        file_size=len(contents),
        uploaded_by=actor.id,
    )
    try:
        db.add(attachment)
        notice.updated_by = actor.id
        db.commit()
        db.refresh(attachment)
    except Exception:
        db.rollback()
        target_path.unlink(missing_ok=True)
        raise
    return _serialize_attachment(attachment)


def delete_notice_attachment(
    db: Session, actor: User, notice_id: UUID, attachment_id: UUID
) -> None:
    notice = _get_notice_or_404(db, notice_id, lock=True)
    _assert_actor_notice_access(db, actor, notice, require_mutation_scope=True)
    if notice.status != "DRAFT":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Attachments can only be removed from draft notices.",
        )
    attachment = db.scalar(
        select(NoticeAttachment).where(
            NoticeAttachment.id == attachment_id,
            NoticeAttachment.notice_id == notice.id,
        )
    )
    if attachment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Attachment not found.")
    upload_root = Path(get_settings().private_upload_dir).resolve()
    file_path = (upload_root / attachment.storage_key).resolve()
    db.delete(attachment)
    notice.updated_by = actor.id
    db.commit()
    try:
        file_path.relative_to(upload_root)
        file_path.unlink(missing_ok=True)
    except ValueError:
        pass


def ensure_notice_email_template(db: Session) -> None:
    """Ensure NOTICE_BOARD_PUBLISHED template exists and is active when email_templates is in the same DB."""
    if not inspect(db.connection()).has_table("email_templates"):
        return
    required_vars = json.dumps(
        [
            "recipient_name",
            "notice_title",
            "notice_message",
            "published_by",
            "published_at",
            "company_name",
            "notice_url",
            "attachment_list",
        ]
    )
    body_html = (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        "<title>Evolvus 360</title></head>"
        '<body style="margin:0;padding:0;background:#F3F6FC;">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="#F3F6FC">'
        '<tr><td align="center" style="padding:32px 12px;">'
        '<table role="presentation" width="560" cellpadding="0" cellspacing="0" border="0" '
        'style="width:100%;max-width:560px;background:#FFFFFF;border:1px solid #E2E8F0;border-top:4px solid #2563EB;border-radius:12px;">'
        '<tr><td style="padding:26px 36px 18px;border-bottom:1px solid #E2E8F0;font-family:\'Poppins\',\'Segoe UI\',Helvetica,Arial,sans-serif;font-size:24px;font-weight:600;color:#0F172A;">'
        'evolvus <span style="color:#5BAA2D;">360</span></td></tr>'
        '<tr><td style="padding:30px 36px 20px;font-family:\'Poppins\',\'Segoe UI\',Helvetica,Arial,sans-serif;">'
        '<h1 style="margin:0 0 16px;font-size:22px;line-height:30px;font-weight:600;color:#0F172A;">$notice_title</h1>'
        '<p style="margin:0 0 14px;font-size:15px;line-height:24px;color:#334155;">Dear $recipient_name,</p>'
        '<p style="margin:0 0 14px;font-size:15px;line-height:24px;color:#334155;">A new notice has been published on Evolvus 360.</p>'
        '<div style="margin:14px 0 18px;padding:16px 18px;background:#F8FAFC;border:1px solid #E2E8F0;border-radius:8px;font-size:14px;line-height:22px;color:#334155;white-space:pre-line;">$notice_message</div>'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:8px 0 18px;">'
        '<tr><td style="background:#EFF6FF;border-left:4px solid #2563EB;border-radius:6px;padding:12px 16px;font-size:13px;line-height:20px;color:#1E3A8A;">'
        '<strong>Published By:</strong> $published_by<br>'
        '<strong>Published On:</strong> $published_at<br>'
        '<strong>Attachments:</strong> $attachment_list</td></tr></table>'
        '<p style="margin:0 0 14px;font-size:15px;line-height:24px;color:#334155;">Please log in to Evolvus 360 to view the complete notice and its attachments.</p>'
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:24px 0;"><tr><td align="center" bgcolor="#2563EB" style="border-radius:8px;">'
        '<a href="$notice_url" target="_blank" style="display:inline-block;padding:13px 30px;font-size:15px;font-weight:600;color:#FFFFFF;text-decoration:none;border-radius:8px;">View Notice</a>'
        '</td></tr></table>'
        '<p style="margin:0 0 14px;font-size:12px;line-height:18px;color:#64748B;">View Notice: <a href="$notice_url" style="color:#2563EB;word-break:break-all;">$notice_url</a></p>'
        '<p style="margin:0 0 14px;font-size:15px;line-height:24px;color:#334155;">Regards,<br><strong>$company_name</strong></p>'
        '</td></tr>'
        '<tr><td style="padding:18px 36px 26px;border-top:1px solid #E2E8F0;background:#F8FAFC;border-radius:0 0 12px 12px;font-size:12px;line-height:18px;color:#64748B;">'
        'This is an automated message from Evolvus 360. Please do not reply to this email.<br>&copy; Evolvus 360. All rights reserved.</td></tr>'
        "</table></td></tr></table></body></html>"
    )
    body_text = (
        "Dear $recipient_name,\n\n"
        "A new notice has been published on Evolvus 360.\n\n"
        "Notice Title: $notice_title\n\n"
        "$notice_message\n\n"
        "Published By: $published_by\n"
        "Published On: $published_at\n"
        "Attachments: $attachment_list\n\n"
        "Please log in to Evolvus 360 to view the complete notice and its attachments.\n\n"
        "View Notice: $notice_url\n\n"
        "Regards,\n$company_name"
    )
    db.execute(
        text(
            "INSERT INTO email_templates "
            "(id, template_key, name, subject, body_html, body_text, description, required_variables, allow_custom_subject, is_active, created_at, updated_at) "
            "VALUES (:id, :key, :name, :subject, :body_html, :body_text, :desc, CAST(:req AS jsonb), true, true, now(), now()) "
            "ON CONFLICT (template_key) DO UPDATE SET "
            "name = EXCLUDED.name, "
            "subject = EXCLUDED.subject, "
            "body_html = EXCLUDED.body_html, "
            "body_text = EXCLUDED.body_text, "
            "description = EXCLUDED.description, "
            "required_variables = EXCLUDED.required_variables, "
            "allow_custom_subject = EXCLUDED.allow_custom_subject, "
            "is_active = true, "
            "updated_at = now()"
        ),
        {
            "id": str(uuid4()),
            "key": NOTICE_TEMPLATE_KEY,
            "name": "Notice board published",
            "subject": "New Notice – $notice_title",
            "body_html": body_html,
            "body_text": body_text,
            "desc": "Notification sent when an HR or Admin notice is published.",
            "req": required_vars,
        },
    )


def _encrypt_variables(variables: dict) -> str:
    key = get_settings().pii_encryption_key
    if not key:
        raise RuntimeError("PII_ENCRYPTION_KEY is not configured")
    return (
        Fernet(key.get_secret_value().encode())
        .encrypt(json.dumps(variables).encode("utf-8"))
        .decode("utf-8")
    )


def _decrypt_variables(encrypted_payload: str) -> dict:
    key = get_settings().pii_encryption_key
    if not key:
        raise RuntimeError("PII_ENCRYPTION_KEY is not configured")
    return json.loads(
        Fernet(key.get_secret_value().encode())
        .decrypt(encrypted_payload.encode("utf-8"))
        .decode("utf-8")
    )


def _build_notice_email_variables(
    *,
    notice: Notice,
    recipient: User,
    publisher_name: str,
    attachment_names: list[str],
) -> dict:
    company_name = "Evolvus 360"
    if getattr(recipient, "employee", None) is not None and recipient.employee.entity_name:
        company_name = recipient.employee.entity_name
    return {
        "recipient_name": _user_display_name(recipient),
        "notice_title": notice.title,
        "notice_message": html_to_plain_text(notice.message),
        "published_by": publisher_name,
        "published_at": _format_published_timestamp(notice.published_at),
        "company_name": company_name,
        "notice_url": _notice_url(notice.id),
        "attachment_list": ", ".join(attachment_names) if attachment_names else "None",
    }


def publish_notice(
    db: Session, actor: User, notice_id: UUID, *, commit: bool = True
) -> tuple[dict, list[UUID]]:
    """Publish a draft notice transactionally, create recipients/logs, and queue outbox emails."""
    notice = _get_notice_or_404(db, notice_id, lock=True)
    _assert_actor_notice_access(db, actor, notice, require_mutation_scope=True)
    if notice.status == "ACTIVE":
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This notice has already been published."
        )
    if notice.status == "INACTIVE":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Inactive notices cannot be re-published. Create a new notice instead.",
        )

    if not notice.title.strip() or not html_to_plain_text(notice.message):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Notice title and message are required before publishing.",
        )

    selection = _selection_from_notice(notice)
    _validate_selection_scope(db, actor, selection)
    recipients = resolve_active_recipients(db, selection)
    if not recipients:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "No active recipients matched the selected criteria.",
        )

    now = datetime.now(UTC)
    notice.status = "ACTIVE"
    notice.published_by = actor.id
    notice.published_at = now
    notice.updated_by = actor.id

    attachment_names = list(
        db.scalars(
            select(NoticeAttachment.original_file_name)
            .where(NoticeAttachment.notice_id == notice.id)
            .order_by(NoticeAttachment.created_at)
        ).all()
    )
    publisher_name = _user_display_name(actor)

    recipient_rows: list[tuple[User, NoticeRecipient]] = []
    for user in recipients:
        rec = NoticeRecipient(
            notice_id=notice.id,
            user_id=user.id,
            is_read=False,
        )
        db.add(rec)
        recipient_rows.append((user, rec))
    db.flush()

    queued_email_log_ids: list[UUID] = []
    if notice.send_email:
        ensure_notice_email_template(db)

    for user, rec in recipient_rows:
        email_address = (user.email or "").strip()
        if not notice.send_email:
            db.add(
                NoticeEmailLog(
                    notice_recipient_id=rec.id,
                    recipient_email=email_address or "N/A",
                    email_status="SKIPPED",
                    error_message="Email notification disabled by publisher",
                )
            )
            continue

        if not email_address:
            db.add(
                NoticeEmailLog(
                    notice_recipient_id=rec.id,
                    recipient_email="",
                    email_status="SKIPPED",
                    error_message="Recipient does not have an email address",
                )
            )
            continue

        email_log = NoticeEmailLog(
            notice_recipient_id=rec.id,
            recipient_email=email_address,
            email_status="PENDING",
            retry_count=0,
        )
        db.add(email_log)
        db.flush()

        idempotency_key = f"notice-{notice.id}-recipient-{user.id}"
        variables = _build_notice_email_variables(
            notice=notice,
            recipient=user,
            publisher_name=publisher_name,
            attachment_names=attachment_names,
        )
        try:
            encrypted = _encrypt_variables(variables)
            db.add(
                EmailDispatchOutbox(
                    entity_type="NOTICE_EMAIL",
                    entity_id=email_log.id,
                    recipient_email=email_address,
                    template_key=NOTICE_TEMPLATE_KEY,
                    idempotency_key=idempotency_key,
                    encrypted_payload=encrypted,
                    status="PENDING",
                )
            )
            queued_email_log_ids.append(email_log.id)
        except Exception as exc:
            email_log.email_status = "FAILED"
            email_log.retry_count = 1
            email_log.last_attempt_at = now
            email_log.error_message = f"Failed to queue email: {type(exc).__name__}"

    if commit:
        db.commit()
    else:
        db.flush()
    return get_notice_admin_detail(db, notice.id, actor=actor), queued_email_log_ids


def _prepare_email_log_for_retry(
    db: Session, notice: Notice, actor: User, email_log: NoticeEmailLog
) -> None:
    outbox = db.scalar(
        select(EmailDispatchOutbox).where(
            EmailDispatchOutbox.entity_type == "NOTICE_EMAIL",
            EmailDispatchOutbox.entity_id == email_log.id,
        )
    )
    if outbox is not None and not outbox.encrypted_payload:
        recipient_rec = db.get(NoticeRecipient, email_log.notice_recipient_id)
        user = db.get(User, recipient_rec.user_id) if recipient_rec else None
        publisher = db.get(User, notice.published_by) if notice.published_by else actor
        attachment_names = list(
            db.scalars(
                select(NoticeAttachment.original_file_name)
                .where(NoticeAttachment.notice_id == notice.id)
                .order_by(NoticeAttachment.created_at)
            ).all()
        )
        if user is not None:
            variables = _build_notice_email_variables(
                notice=notice,
                recipient=user,
                publisher_name=_user_display_name(publisher),
                attachment_names=attachment_names,
            )
            outbox.encrypted_payload = _encrypt_variables(variables)
    email_log.email_status = "PENDING"
    email_log.error_message = None
    if outbox is not None:
        outbox.status = "PENDING"
        outbox.last_error = None


def dispatch_notice_email_log(
    email_log_id: UUID, db_session: Session | None = None
) -> bool:
    """Deliver a single queued notice email log safely with separate claim/finalize transactions."""
    owns_session = db_session is None
    recipient_email = ""
    idempotency_key = ""
    encrypted_payload = ""
    variables: dict | None = None

    claim_db = db_session if db_session is not None else SessionLocal()
    try:
        email_log = claim_db.scalar(
            select(NoticeEmailLog)
            .options(
                joinedload(NoticeEmailLog.recipient).joinedload(
                    NoticeRecipient.notice
                )
            )
            .where(NoticeEmailLog.id == email_log_id)
            .with_for_update(of=NoticeEmailLog)
        )
        if email_log is None:
            return False
        if email_log.email_status == "SENT":
            return True
        if email_log.email_status == "SKIPPED":
            return False

        recipient = email_log.recipient
        notice = recipient.notice if recipient else None
        outbox = claim_db.scalar(
            select(EmailDispatchOutbox).where(
                EmailDispatchOutbox.entity_type == "NOTICE_EMAIL",
                EmailDispatchOutbox.entity_id == email_log.id,
            )
        )

        if notice is None or notice.status != "ACTIVE":
            email_log.email_status = "SKIPPED"
            email_log.error_message = "Notice deactivated before dispatch"
            if outbox is not None and outbox.status != "DISPATCHED":
                claim_db.delete(outbox)
            claim_db.commit()
            return False

        now = datetime.now(UTC)
        if email_log.email_status == "PROCESSING" and email_log.last_attempt_at:
            last_attempt = email_log.last_attempt_at
            if last_attempt.tzinfo is None:
                last_attempt = last_attempt.replace(tzinfo=UTC)
            if (now - last_attempt) < timedelta(minutes=2):
                return False

        recipient_email = email_log.recipient_email
        idempotency_key = (
            outbox.idempotency_key
            if outbox
            else f"notice-{notice.id}-recipient-{recipient.user_id}"
        )
        encrypted_payload = outbox.encrypted_payload if outbox and outbox.encrypted_payload else ""
        if not encrypted_payload:
            user = claim_db.get(User, recipient.user_id)
            publisher = claim_db.get(User, notice.published_by) if notice.published_by else None
            attachment_names = list(
                claim_db.scalars(
                    select(NoticeAttachment.original_file_name)
                    .where(NoticeAttachment.notice_id == notice.id)
                    .order_by(NoticeAttachment.created_at)
                ).all()
            )
            variables = _build_notice_email_variables(
                notice=notice,
                recipient=user,  # type: ignore[arg-type]
                publisher_name=_user_display_name(publisher),
                attachment_names=attachment_names,
            )

        email_log.email_status = "PROCESSING"
        email_log.last_attempt_at = now
        claim_db.commit()
    finally:
        if owns_session:
            claim_db.close()

    delivered = False
    provider_message_id: str | None = None
    failure_message: str | None = None
    try:
        if variables is None:
            variables = _decrypt_variables(encrypted_payload)
        try:
            result = email_client.send_email_detailed(
                template_key=NOTICE_TEMPLATE_KEY,
                recipient=recipient_email,
                variables=variables,
                idempotency_key=idempotency_key,
            )
        except email_client.EmailTemplateNotFoundError:
            fallback_subject = f"New Notice – {variables['notice_title']}"[:255]
            fallback_body = (
                f"Dear {variables['recipient_name']},\n\n"
                "A new notice has been published on Evolvus 360.\n\n"
                f"Notice Title: {variables['notice_title']}\n\n"
                f"{variables['notice_message']}\n\n"
                f"Published By: {variables['published_by']}\n"
                f"Published On: {variables['published_at']}\n"
                f"Attachments: {variables['attachment_list']}\n\n"
                "Please log in to Evolvus 360 to view the complete notice and its attachments.\n\n"
                f"View Notice: {variables['notice_url']}\n\n"
                f"Regards,\n{variables['company_name']}"
            )
            result = email_client.send_email_detailed(
                template_key=None,
                recipient=recipient_email,
                idempotency_key=idempotency_key,
                subject=fallback_subject,
                body=fallback_body,
            )
        delivered = bool(result["delivered"])
        if delivered:
            provider_message_id = result.get("provider_message_id")
        else:
            failure_message = (result.get("error_code") or "Email delivery failed")[:500]
    except Exception as exc:
        failure_message = (str(exc) or type(exc).__name__)[:500]
        logger.warning(
            "Notice email delivery failed",
            extra={
                "notice_email_log_id": str(email_log_id),
                "exception_type": type(exc).__name__,
            },
        )

    finish_db = db_session if db_session is not None else SessionLocal()
    try:
        email_log = finish_db.scalar(
            select(NoticeEmailLog).where(NoticeEmailLog.id == email_log_id)
        )
        if email_log is None:
            return False
        outbox = finish_db.scalar(
            select(EmailDispatchOutbox).where(
                EmailDispatchOutbox.entity_type == "NOTICE_EMAIL",
                EmailDispatchOutbox.entity_id == email_log.id,
            )
        )
        if delivered:
            email_log.email_status = "SENT"
            email_log.sent_at = datetime.now(UTC)
            email_log.provider_message_id = provider_message_id
            email_log.error_message = None
            if outbox is not None:
                outbox.status = "DISPATCHED"
                outbox.dispatched_at = datetime.now(UTC)
                outbox.last_error = None
                outbox.encrypted_payload = ""
        else:
            email_log.email_status = "FAILED"
            email_log.retry_count += 1
            email_log.error_message = failure_message or "Email delivery failed"
            if outbox is not None:
                outbox.status = "FAILED"
                outbox.retry_count += 1
                outbox.last_error = (email_log.error_message or "Failed")[:120]
        finish_db.commit()
        return email_log.email_status == "SENT"
    finally:
        if owns_session:
            finish_db.close()


def dispatch_notice_emails_batch(email_log_ids: list[UUID]) -> None:
    for log_id in email_log_ids:
        dispatch_notice_email_log(log_id)


def process_pending_notice_emails(limit: int = 50) -> int:
    """Process pending, stale processing, and eligible retry notice emails."""
    settings = get_settings()
    now = datetime.now(UTC)
    stale_processing_cutoff = now - timedelta(minutes=2)
    retry_backoff_cutoff = now - timedelta(seconds=60)

    db = SessionLocal()
    try:
        ids = list(
            db.scalars(
                select(NoticeEmailLog.id)
                .join(
                    NoticeRecipient,
                    NoticeEmailLog.notice_recipient_id == NoticeRecipient.id,
                )
                .join(Notice, NoticeRecipient.notice_id == Notice.id)
                .where(
                    Notice.status == "ACTIVE",
                    or_(
                        NoticeEmailLog.email_status == "PENDING",
                        (
                            (NoticeEmailLog.email_status == "PROCESSING")
                            & (
                                (NoticeEmailLog.last_attempt_at.is_(None))
                                | (NoticeEmailLog.last_attempt_at < stale_processing_cutoff)
                            )
                        ),
                        (
                            (NoticeEmailLog.email_status == "FAILED")
                            & (NoticeEmailLog.retry_count < settings.notice_email_max_retries)
                            & (
                                (NoticeEmailLog.last_attempt_at.is_(None))
                                | (NoticeEmailLog.last_attempt_at < retry_backoff_cutoff)
                            )
                        ),
                    ),
                )
                .order_by(NoticeEmailLog.created_at)
                .limit(limit)
            ).all()
        )
    finally:
        db.close()

    sent = 0
    for log_id in ids:
        if dispatch_notice_email_log(log_id):
            sent += 1
    return sent


async def notice_email_worker_loop() -> None:
    """Durable background loop that drains any pending notice email outbox entries."""
    settings = get_settings()
    interval = max(5, settings.notice_email_dispatch_poll_seconds)
    while True:
        try:
            await asyncio.to_thread(process_pending_notice_emails)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Notice email background worker iteration failed")
        await asyncio.sleep(interval)


def retry_notice_email(
    db: Session, actor: User, notice_id: UUID, email_log_id: UUID
) -> dict:
    notice = _get_notice_or_404(db, notice_id)
    _assert_actor_notice_access(db, actor, notice, require_mutation_scope=True)
    if notice.status != "ACTIVE":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Emails can only be retried for active notices.",
        )
    email_log = db.scalar(
        select(NoticeEmailLog)
        .join(
            NoticeRecipient, NoticeEmailLog.notice_recipient_id == NoticeRecipient.id
        )
        .where(
            NoticeEmailLog.id == email_log_id,
            NoticeRecipient.notice_id == notice.id,
        )
    )
    if email_log is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Email delivery record not found.")
    if email_log.email_status != "FAILED":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Only FAILED email logs can be retried (current status: {email_log.email_status}).",
        )
    max_retries = get_settings().notice_email_max_retries
    if email_log.retry_count >= max_retries:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Maximum retry limit ({max_retries}) reached for this recipient.",
        )

    _prepare_email_log_for_retry(db, notice, actor, email_log)
    db.commit()

    dispatch_notice_email_log(email_log.id)
    db.expire_all()
    refreshed = db.get(NoticeEmailLog, email_log.id)
    return {
        "id": str(email_log.id),
        "email_status": refreshed.email_status if refreshed else "FAILED",
        "retry_count": refreshed.retry_count if refreshed else email_log.retry_count,
        "sent_at": refreshed.sent_at if refreshed else None,
        "last_attempt_at": refreshed.last_attempt_at if refreshed else None,
        "error_message": refreshed.error_message if refreshed else None,
        "provider_message_id": refreshed.provider_message_id if refreshed else None,
    }


def retry_all_failed_emails(db: Session, actor: User, notice_id: UUID) -> dict:
    notice = _get_notice_or_404(db, notice_id)
    _assert_actor_notice_access(db, actor, notice, require_mutation_scope=True)
    if notice.status != "ACTIVE":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Emails can only be retried for active notices.",
        )
    max_retries = get_settings().notice_email_max_retries
    failed_logs = list(
        db.scalars(
            select(NoticeEmailLog)
            .join(
                NoticeRecipient,
                NoticeEmailLog.notice_recipient_id == NoticeRecipient.id,
            )
            .where(
                NoticeRecipient.notice_id == notice.id,
                NoticeEmailLog.email_status == "FAILED",
                NoticeEmailLog.retry_count < max_retries,
            )
        ).all()
    )
    failed_ids = [log.id for log in failed_logs]
    for email_log in failed_logs:
        _prepare_email_log_for_retry(db, notice, actor, email_log)
    if failed_ids:
        db.commit()

    retried = len(failed_ids)
    sent = 0
    for log_id in failed_ids:
        if dispatch_notice_email_log(log_id):
            sent += 1
    return {"retried": retried, "sent": sent, "failed": retried - sent}


def deactivate_notice(
    db: Session, actor: User, notice_id: UUID, reason: str | None = None
) -> dict:
    notice = _get_notice_or_404(db, notice_id, lock=True)
    _assert_actor_notice_access(db, actor, notice, require_mutation_scope=True)
    if notice.status == "INACTIVE":
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Notice is already inactive."
        )
    if notice.status == "DRAFT":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Draft notices cannot be deactivated before publishing.",
        )

    now = datetime.now(UTC)
    notice.status = "INACTIVE"
    notice.deactivated_by = actor.id
    notice.deactivated_at = now
    notice.deactivation_reason = (reason or "").strip() or None
    notice.updated_by = actor.id

    pending_logs = list(
        db.scalars(
            select(NoticeEmailLog)
            .join(
                NoticeRecipient,
                NoticeEmailLog.notice_recipient_id == NoticeRecipient.id,
            )
            .where(
                NoticeRecipient.notice_id == notice.id,
                NoticeEmailLog.email_status.in_(("PENDING", "PROCESSING")),
            )
        ).all()
    )
    pending_ids = [log.id for log in pending_logs]
    for log in pending_logs:
        log.email_status = "SKIPPED"
        log.error_message = "Notice deactivated before dispatch"

    if pending_ids:
        db.query(EmailDispatchOutbox).filter(
            EmailDispatchOutbox.entity_type == "NOTICE_EMAIL",
            EmailDispatchOutbox.entity_id.in_(pending_ids),
            EmailDispatchOutbox.status != "DISPATCHED",
        ).delete(synchronize_session=False)

    db.commit()
    return get_notice_admin_detail(db, notice.id, actor=actor)


def _accessible_notice_ids_for_scoped_manager(db: Session, actor: User) -> list[UUID]:
    managed_ids = _get_actor_managed_project_ids(
        db, actor, include_inactive_projects=True
    )
    rows = list(
        db.scalars(
            select(Notice).where(
                or_(
                    Notice.created_by == actor.id,
                    Notice.recipient_type.in_(("PROJECTS", "MIXED")),
                )
            )
        ).all()
    )
    accessible: list[UUID] = []
    for notice in rows:
        sel = _selection_from_notice(notice)
        if not _is_project_scoped_selection(sel):
            continue
        if notice.created_by == actor.id or (
            managed_ids and bool(set(sel.project_ids).intersection(managed_ids))
        ):
            accessible.append(notice.id)
    return accessible


def list_notices_admin(
    db: Session,
    *,
    actor: User | None = None,
    search: str | None = None,
    status_filter: str | None = None,
    published_from: date | None = None,
    published_to: date | None = None,
    page: int = 1,
    page_size: int = 10,
) -> dict:
    is_global = _has_global_notice_manage(db, actor)
    scoped_ids: list[UUID] | None = None
    if not is_global:
        assert actor is not None
        scoped_ids = _accessible_notice_ids_for_scoped_manager(db, actor)
        if not scoped_ids:
            return {
                "items": [],
                "pagination": {
                    "page": page,
                    "page_size": page_size,
                    "total": 0,
                    "total_pages": 1,
                },
                "summary": {
                    "total_notices": 0,
                    "active_notices": 0,
                    "inactive_notices": 0,
                    "total_email_failures": 0,
                },
            }

    query = select(Notice)
    if scoped_ids is not None:
        query = query.where(Notice.id.in_(scoped_ids))
    if status_filter and status_filter.strip():
        normalized_status = status_filter.strip().upper()
        if normalized_status not in {"DRAFT", "ACTIVE", "INACTIVE"}:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY, "Invalid notice status filter."
            )
        query = query.where(Notice.status == normalized_status)

    if search and search.strip():
        pattern = f"%{search.strip()}%"
        query = query.where(
            or_(Notice.title.ilike(pattern), Notice.message.ilike(pattern))
        )

    if published_from:
        start_dt = datetime.combine(published_from, time.min, tzinfo=UTC)
        query = query.where(Notice.published_at >= start_dt)
    if published_to:
        end_dt = datetime.combine(published_to + timedelta(days=1), time.min, tzinfo=UTC)
        query = query.where(Notice.published_at < end_dt)

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = list(
        db.scalars(
            query.order_by(
                func.coalesce(Notice.published_at, Notice.created_at).desc(),
                Notice.created_at.desc(),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )

    notice_ids = [row.id for row in rows]
    attachments_by_notice: dict[UUID, list[NoticeAttachment]] = {}
    recipient_counts: dict[UUID, int] = {}
    email_counts_by_notice: dict[UUID, dict[str, int]] = {}

    if notice_ids:
        for att in db.scalars(
            select(NoticeAttachment)
            .where(NoticeAttachment.notice_id.in_(notice_ids))
            .order_by(NoticeAttachment.created_at)
        ).all():
            attachments_by_notice.setdefault(att.notice_id, []).append(att)

        for nid, cnt in db.execute(
            select(NoticeRecipient.notice_id, func.count(NoticeRecipient.id))
            .where(NoticeRecipient.notice_id.in_(notice_ids))
            .group_by(NoticeRecipient.notice_id)
        ).all():
            recipient_counts[nid] = int(cnt or 0)

        for nid, email_status, cnt in db.execute(
            select(
                NoticeRecipient.notice_id,
                NoticeEmailLog.email_status,
                func.count(NoticeEmailLog.id),
            )
            .join(
                NoticeEmailLog,
                NoticeEmailLog.notice_recipient_id == NoticeRecipient.id,
            )
            .where(NoticeRecipient.notice_id.in_(notice_ids))
            .group_by(NoticeRecipient.notice_id, NoticeEmailLog.email_status)
        ).all():
            bucket = email_counts_by_notice.setdefault(nid, {})
            bucket[email_status] = int(cnt or 0)

    if scoped_ids is not None:
        total_notices = (
            db.scalar(select(func.count(Notice.id)).where(Notice.id.in_(scoped_ids))) or 0
        )
        active_notices = (
            db.scalar(
                select(func.count(Notice.id)).where(
                    Notice.id.in_(scoped_ids), Notice.status == "ACTIVE"
                )
            )
            or 0
        )
        inactive_notices = (
            db.scalar(
                select(func.count(Notice.id)).where(
                    Notice.id.in_(scoped_ids), Notice.status == "INACTIVE"
                )
            )
            or 0
        )
        total_email_failures = (
            db.scalar(
                select(func.count(NoticeEmailLog.id))
                .join(
                    NoticeRecipient,
                    NoticeEmailLog.notice_recipient_id == NoticeRecipient.id,
                )
                .where(
                    NoticeRecipient.notice_id.in_(scoped_ids),
                    NoticeEmailLog.email_status == "FAILED",
                )
            )
            or 0
        )
    else:
        total_notices = db.scalar(select(func.count(Notice.id))) or 0
        active_notices = (
            db.scalar(select(func.count(Notice.id)).where(Notice.status == "ACTIVE")) or 0
        )
        inactive_notices = (
            db.scalar(select(func.count(Notice.id)).where(Notice.status == "INACTIVE")) or 0
        )
        total_email_failures = (
            db.scalar(
                select(func.count(NoticeEmailLog.id)).where(
                    NoticeEmailLog.email_status == "FAILED"
                )
            )
            or 0
        )

    items = []
    for row in rows:
        atts = attachments_by_notice.get(row.id, [])
        email_bucket = email_counts_by_notice.get(row.id, {})
        total_rec = recipient_counts.get(row.id, 0)
        criteria = _describe_recipient_criteria(db, row)
        items.append(
            {
                "id": str(row.id),
                "title": row.title,
                "status": row.status,
                "send_email": row.send_email,
                "recipient_type": row.recipient_type,
                "recipient_summary": (
                    f"All Active Users ({total_rec})"
                    if row.recipient_type == "ALL_ACTIVE_USERS"
                    else f"{total_rec} Recipient{'s' if total_rec != 1 else ''}"
                    if row.status != "DRAFT"
                    else criteria["label"]
                ),
                "total_recipients": total_rec,
                "attachment_count": len(atts),
                "attachment_names": [a.original_file_name for a in atts],
                "email_sent_count": email_bucket.get("SENT", 0),
                "email_failed_count": email_bucket.get("FAILED", 0),
                "email_pending_count": email_bucket.get("PENDING", 0)
                + email_bucket.get("PROCESSING", 0),
                "email_skipped_count": email_bucket.get("SKIPPED", 0),
                "published_at": row.published_at,
                "created_at": row.created_at,
                "updated_at": row.updated_at,
            }
        )

    return {
        "items": items,
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total": int(total),
            "total_pages": max(1, (int(total) + page_size - 1) // page_size),
        },
        "summary": {
            "total_notices": int(total_notices),
            "active_notices": int(active_notices),
            "inactive_notices": int(inactive_notices),
            "total_email_failures": int(total_email_failures),
        },
    }


def get_notice_admin_detail(
    db: Session,
    notice_id: UUID,
    *,
    actor: User | None = None,
    recipient_page: int = 1,
    recipient_page_size: int = 20,
    recipient_search: str | None = None,
) -> dict:
    notice = _get_notice_or_404(db, notice_id)
    _assert_actor_notice_access(db, actor, notice, require_mutation_scope=False)
    user_ids = {
        uid
        for uid in (
            notice.created_by,
            notice.updated_by,
            notice.published_by,
            notice.deactivated_by,
        )
        if uid is not None
    }
    users_by_id = (
        {
            u.id: u
            for u in db.scalars(select(User).where(User.id.in_(user_ids))).all()
        }
        if user_ids
        else {}
    )
    attachments = list(
        db.scalars(
            select(NoticeAttachment)
            .where(NoticeAttachment.notice_id == notice.id)
            .order_by(NoticeAttachment.created_at)
        ).all()
    )

    total_recipients = (
        db.scalar(
            select(func.count(NoticeRecipient.id)).where(
                NoticeRecipient.notice_id == notice.id
            )
        )
        or 0
    )
    read_count = (
        db.scalar(
            select(func.count(NoticeRecipient.id)).where(
                NoticeRecipient.notice_id == notice.id,
                NoticeRecipient.is_read.is_(True),
            )
        )
        or 0
    )
    email_counts = dict(
        db.execute(
            select(NoticeEmailLog.email_status, func.count(NoticeEmailLog.id))
            .join(
                NoticeRecipient,
                NoticeEmailLog.notice_recipient_id == NoticeRecipient.id,
            )
            .where(NoticeRecipient.notice_id == notice.id)
            .group_by(NoticeEmailLog.email_status)
        ).all()
    )

    report_query = (
        select(NoticeRecipient, User, EmployeeEmploymentDetails, NoticeEmailLog)
        .join(User, NoticeRecipient.user_id == User.id)
        .outerjoin(
            EmployeeEmploymentDetails,
            (EmployeeEmploymentDetails.user_id == User.id)
            & (EmployeeEmploymentDetails.deleted_at.is_(None)),
        )
        .outerjoin(
            NoticeEmailLog,
            NoticeEmailLog.notice_recipient_id == NoticeRecipient.id,
        )
        .where(NoticeRecipient.notice_id == notice.id)
    )
    if recipient_search and recipient_search.strip():
        pattern = f"%{recipient_search.strip()}%"
        report_query = report_query.where(
            or_(
                User.first_name.ilike(pattern),
                User.last_name.ilike(pattern),
                User.email.ilike(pattern),
                EmployeeEmploymentDetails.department_name.ilike(pattern),
            )
        )
    report_total = (
        db.scalar(select(func.count()).select_from(report_query.subquery())) or 0
    )
    report_rows = db.execute(
        report_query.order_by(User.first_name, User.last_name, User.email)
        .offset((recipient_page - 1) * recipient_page_size)
        .limit(recipient_page_size)
    ).all()

    criteria = _describe_recipient_criteria(db, notice)
    return {
        "id": str(notice.id),
        "title": notice.title,
        "message": notice.message,
        "message_plain": html_to_plain_text(notice.message),
        "recipient_type": notice.recipient_type,
        "recipient_filters": _serialize_filters(_selection_from_notice(notice)),
        "recipient_criteria": criteria,
        "send_email": notice.send_email,
        "status": notice.status,
        "created_by_name": _user_display_name(users_by_id.get(notice.created_by)),
        "updated_by_name": _user_display_name(users_by_id.get(notice.updated_by)),
        "published_by_name": (
            _user_display_name(users_by_id.get(notice.published_by))
            if notice.published_by
            else None
        ),
        "deactivated_by_name": (
            _user_display_name(users_by_id.get(notice.deactivated_by))
            if notice.deactivated_by
            else None
        ),
        "published_at": notice.published_at,
        "deactivated_at": notice.deactivated_at,
        "deactivation_reason": notice.deactivation_reason,
        "created_at": notice.created_at,
        "updated_at": notice.updated_at,
        "attachments": [_serialize_attachment(att) for att in attachments],
        "metrics": {
            "total_recipients": int(total_recipients),
            "read_count": int(read_count),
            "unread_count": max(0, int(total_recipients) - int(read_count)),
            "email_sent_count": int(email_counts.get("SENT", 0)),
            "email_pending_count": int(email_counts.get("PENDING", 0))
            + int(email_counts.get("PROCESSING", 0)),
            "email_failed_count": int(email_counts.get("FAILED", 0)),
            "email_skipped_count": int(email_counts.get("SKIPPED", 0)),
        },
        "recipient_report": {
            "items": [
                {
                    "recipient_id": str(rec.id),
                    "user_id": str(user.id),
                    "employee_name": _user_display_name(user),
                    "email": log.recipient_email if log else user.email,
                    "department": emp.department_name if emp and emp.department_name else "—",
                    "email_log_id": str(log.id) if log else None,
                    "email_status": log.email_status if log else "SKIPPED",
                    "sent_at": log.sent_at if log else None,
                    "last_attempt_at": log.last_attempt_at if log else None,
                    "retry_count": log.retry_count if log else 0,
                    "error_message": log.error_message if log else None,
                    "can_retry": bool(
                        notice.status == "ACTIVE"
                        and log is not None
                        and log.email_status == "FAILED"
                        and log.retry_count < get_settings().notice_email_max_retries
                    ),
                    "is_read": rec.is_read,
                    "read_at": rec.read_at,
                }
                for rec, user, emp, log in report_rows
            ],
            "pagination": {
                "page": recipient_page,
                "page_size": recipient_page_size,
                "total": int(report_total),
                "total_pages": max(
                    1, (int(report_total) + recipient_page_size - 1) // recipient_page_size
                ),
            },
        },
    }


def list_my_notices(
    db: Session,
    user: User,
    *,
    filter_by: str = "all",
    search: str | None = None,
    page: int = 1,
    page_size: int = 10,
) -> dict:
    query = (
        select(NoticeRecipient, Notice)
        .join(Notice, NoticeRecipient.notice_id == Notice.id)
        .where(
            NoticeRecipient.user_id == user.id,
            Notice.status == "ACTIVE",
        )
    )
    if filter_by == "unread":
        query = query.where(NoticeRecipient.is_read.is_(False))
    elif filter_by == "read":
        query = query.where(NoticeRecipient.is_read.is_(True))

    if search and search.strip():
        pattern = f"%{search.strip()}%"
        query = query.where(
            or_(Notice.title.ilike(pattern), Notice.message.ilike(pattern))
        )

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    unread_total = (
        db.scalar(
            select(func.count(NoticeRecipient.id))
            .join(Notice, NoticeRecipient.notice_id == Notice.id)
            .where(
                NoticeRecipient.user_id == user.id,
                Notice.status == "ACTIVE",
                NoticeRecipient.is_read.is_(False),
            )
        )
        or 0
    )

    rows = db.execute(
        query.order_by(Notice.published_at.desc(), Notice.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    notice_ids = [notice.id for _, notice in rows]
    publisher_ids = {notice.published_by for _, notice in rows if notice.published_by}
    publishers = (
        {
            u.id: u
            for u in db.scalars(select(User).where(User.id.in_(publisher_ids))).all()
        }
        if publisher_ids
        else {}
    )
    attachment_counts = (
        dict(
            db.execute(
                select(NoticeAttachment.notice_id, func.count(NoticeAttachment.id))
                .where(NoticeAttachment.notice_id.in_(notice_ids))
                .group_by(NoticeAttachment.notice_id)
            ).all()
        )
        if notice_ids
        else {}
    )

    items = []
    for rec, notice in rows:
        plain = html_to_plain_text(notice.message)
        preview = plain[:180].rstrip() + ("..." if len(plain) > 180 else "")
        items.append(
            {
                "id": str(notice.id),
                "title": notice.title,
                "message_preview": preview,
                "published_by_name": _user_display_name(
                    publishers.get(notice.published_by) if notice.published_by else None
                ),
                "published_at": notice.published_at,
                "attachment_count": int(attachment_counts.get(notice.id, 0)),
                "is_read": rec.is_read,
                "read_at": rec.read_at,
            }
        )

    return {
        "items": items,
        "unread_count": int(unread_total),
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total": int(total),
            "total_pages": max(1, (int(total) + page_size - 1) // page_size),
        },
    }


def get_my_notice_detail(db: Session, user: User, notice_id: UUID) -> dict:
    row = db.execute(
        select(NoticeRecipient, Notice)
        .join(Notice, NoticeRecipient.notice_id == Notice.id)
        .where(
            NoticeRecipient.notice_id == notice_id,
            NoticeRecipient.user_id == user.id,
            Notice.status == "ACTIVE",
        )
    ).first()
    if row is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "Notice not found or is no longer active.",
        )
    rec, notice = row
    if not rec.is_read:
        rec.is_read = True
        rec.read_at = datetime.now(UTC)
        db.commit()
        db.refresh(rec)

    publisher = db.get(User, notice.published_by) if notice.published_by else None
    attachments = list(
        db.scalars(
            select(NoticeAttachment)
            .where(NoticeAttachment.notice_id == notice.id)
            .order_by(NoticeAttachment.created_at)
        ).all()
    )
    return {
        "id": str(notice.id),
        "title": notice.title,
        "message": notice.message,
        "published_by_name": _user_display_name(publisher),
        "published_at": notice.published_at,
        "is_read": rec.is_read,
        "read_at": rec.read_at,
        "attachments": [_serialize_attachment(att) for att in attachments],
    }


def get_notifications(db: Session, user: User, *, limit: int = 10) -> dict:
    unread_count = (
        db.scalar(
            select(func.count(NoticeRecipient.id))
            .join(Notice, NoticeRecipient.notice_id == Notice.id)
            .where(
                NoticeRecipient.user_id == user.id,
                Notice.status == "ACTIVE",
                NoticeRecipient.is_read.is_(False),
            )
        )
        or 0
    )
    rows = db.execute(
        select(NoticeRecipient, Notice)
        .join(Notice, NoticeRecipient.notice_id == Notice.id)
        .where(
            NoticeRecipient.user_id == user.id,
            Notice.status == "ACTIVE",
        )
        .order_by(Notice.published_at.desc(), Notice.created_at.desc())
        .limit(limit)
    ).all()

    items = []
    for rec, notice in rows:
        plain = html_to_plain_text(notice.message)
        preview = plain[:110].rstrip() + ("..." if len(plain) > 110 else "")
        items.append(
            {
                "notice_id": str(notice.id),
                "title": notice.title,
                "message_preview": preview,
                "published_at": notice.published_at,
                "is_read": rec.is_read,
                "read_at": rec.read_at,
            }
        )
    return {"unread_count": int(unread_count), "items": items}


def mark_all_notifications_read(db: Session, user: User) -> dict:
    now = datetime.now(UTC)
    active_notice_ids = select(Notice.id).where(Notice.status == "ACTIVE")
    updated = (
        db.query(NoticeRecipient)
        .filter(
            NoticeRecipient.user_id == user.id,
            NoticeRecipient.is_read.is_(False),
            NoticeRecipient.notice_id.in_(active_notice_ids),
        )
        .update(
            {NoticeRecipient.is_read: True, NoticeRecipient.read_at: now},
            synchronize_session=False,
        )
    )
    db.commit()
    return {"marked_read": int(updated or 0), "unread_count": 0}


def get_attachment_for_access(
    db: Session,
    user: User,
    notice_id: UUID,
    attachment_id: UUID,
    *,
    is_manager: bool,
) -> tuple[NoticeAttachment, Path]:
    notice = _get_notice_or_404(db, notice_id)
    if not is_manager:
        if notice.status != "ACTIVE":
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "Attachments are unavailable because this notice is no longer active.",
            )
        recipient = db.scalar(
            select(NoticeRecipient).where(
                NoticeRecipient.notice_id == notice.id,
                NoticeRecipient.user_id == user.id,
            )
        )
        if recipient is None:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "You do not have access to this notice attachment.",
            )

    attachment = db.scalar(
        select(NoticeAttachment).where(
            NoticeAttachment.id == attachment_id,
            NoticeAttachment.notice_id == notice.id,
        )
    )
    if attachment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Attachment not found.")

    upload_root = Path(get_settings().private_upload_dir).resolve()
    file_path = (upload_root / attachment.storage_key).resolve()
    try:
        file_path.relative_to(upload_root)
    except ValueError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Attachment not found.") from None
    if not file_path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Attachment file is missing.")
    return attachment, file_path
