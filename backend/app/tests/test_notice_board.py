"""Tests for Notice Board sanitization, attachment validation, publishing, email retry, deactivation, and notifications."""

from __future__ import annotations

import io
import zipfile
from datetime import date
from pathlib import Path
from shutil import rmtree
from uuid import UUID, uuid4

from cryptography.fernet import Fernet
from fastapi import HTTPException
import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.database.base import Base
from app.database.session import RequestSession
from app.main import app
from app.models.hrms import (
    Department,
    EmailDispatchOutbox,
    EmployeeEmploymentDetails,
    Entity,
    Permission,
    Role,
    RolePermission,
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
from app.schemas.notice import BulkNoticeCreate, NoticeCreate, NoticeUpdate, RecipientSelection
from app.services import notice_service
from app.utils.html_sanitizer import html_to_plain_text, sanitize_notice_html


@pytest.fixture
def db() -> Session:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(
        engine,
        tables=[
            UserType.__table__,
            User.__table__,
            Role.__table__,
            Permission.__table__,
            UserRole.__table__,
            RolePermission.__table__,
            Department.__table__,
            Entity.__table__,
            EmployeeEmploymentDetails.__table__,
            EmailDispatchOutbox.__table__,
            Notice.__table__,
            NoticeRecipient.__table__,
            NoticeAttachment.__table__,
            NoticeEmailLog.__table__,
            Project.__table__,
            ProjectManager.__table__,
            ProjectMember.__table__,
        ],
    )
    with Session(engine, expire_on_commit=False) as session:
        yield session
    engine.dispose()


def _make_user(
    db: Session,
    email: str,
    first: str,
    last: str,
    *,
    is_active: bool = True,
    account_status: str = "ACTIVE",
    user_type: UserType | None = None,
) -> User:
    user = User(
        email=email,
        first_name=first,
        last_name=last,
        is_active=is_active,
        account_status=account_status,
        user_type_id=user_type.id if user_type else None,
    )
    db.add(user)
    db.flush()
    return user


def _make_employee(
    db: Session,
    user: User,
    creator: User,
    code: str,
    dept: Department,
    *,
    employment_status: str = "ACTIVE",
) -> EmployeeEmploymentDetails:
    emp = EmployeeEmploymentDetails(
        user_id=user.id,
        employee_code=code,
        first_name=user.first_name or "Emp",
        last_name=user.last_name or "User",
        department_id=dept.id,
        department_name=dept.name,
        designation="Engineer",
        personal_email=f"p.{user.email}",
        joining_date=date(2025, 1, 1),
        employment_start_date=date(2025, 1, 1),
        employment_status=employment_status,
        created_by_user_id=creator.id,
    )
    db.add(emp)
    db.flush()
    return emp


def test_html_sanitizer_strips_xss_and_preserves_formatting() -> None:
    dirty = (
        '<p onclick="alert(1)">Hello <strong>Team</strong></p>'
        '<script>evil()</script>'
        '<ul><li>Point 1</li><li><a href="javascript:alert(2)">Bad</a> '
        '<a href="https://evolvus360.com/docs">Docs</a></li></ul>'
    )
    cleaned = sanitize_notice_html(dirty)
    assert "<script" not in cleaned
    assert "onclick" not in cleaned
    assert "javascript:" not in cleaned
    assert "<strong>Team</strong>" in cleaned
    assert "<ul><li>Point 1</li>" in cleaned
    assert 'href="https://evolvus360.com/docs"' in cleaned
    assert 'rel="noopener noreferrer"' in cleaned
    plain = html_to_plain_text(cleaned)
    assert "Hello Team" in plain
    assert "• Point 1" in plain

    with pytest.raises(ValidationError):
        NoticeCreate(
            title="   ",
            message="<p>Valid</p>",
            recipients=RecipientSelection(all_active_users=True),
        )
    with pytest.raises(ValidationError):
        NoticeCreate(
            title="Valid Title",
            message="<script>alert(1)</script><p>   </p>",
            recipients=RecipientSelection(all_active_users=True),
        )


def _grant_global_notice_manage(db: Session, user: User) -> None:
    perm = db.scalar(
        select(Permission).where(Permission.permission_code == "notices.manage")
    )
    if perm is None:
        perm = Permission(
            permission_code="notices.manage",
            permission_name="Manage notices",
            module_name="notices",
        )
        db.add(perm)
        db.flush()
    role = db.scalar(select(Role).where(Role.role_code == "HR_ADMIN_TEST"))
    if role is None:
        role = Role(
            role_code="HR_ADMIN_TEST",
            role_name="HR Admin Test",
            permissions=["notices.manage"],
            is_active=True,
            is_deleted=False,
        )
        db.add(role)
        db.flush()
        db.add(RolePermission(role_id=role.id, permission_id=perm.id))
        db.flush()
    db.add(UserRole(user_id=user.id, role_id=role.id))
    db.flush()


def test_attachment_validation_and_limits(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    private_root = Path.cwd() / f".pytest-notice-{uuid4().hex}"
    monkeypatch.setenv("PRIVATE_UPLOAD_DIR", str(private_root))
    monkeypatch.setenv("MAX_NOTICE_FILE_SIZE_BYTES", "2048")
    monkeypatch.setenv("MAX_NOTICE_ATTACHMENTS", "2")
    get_settings.cache_clear()
    try:
        admin = _make_user(db, "admin@example.com", "Admin", "User")
        _grant_global_notice_manage(db, admin)
        draft = notice_service.create_notice(
            db,
            admin,
            NoticeCreate(
                title="Policy Update",
                message="<p>Please review the policy.</p>",
                recipients=RecipientSelection(all_active_users=True),
            ),
        )
        notice_id = UUID(draft["id"])

        # Valid PNG
        png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
        att1 = notice_service.upload_notice_attachment(
            db, admin, notice_id, "banner.png", "image/png", png_bytes
        )
        assert att1["is_previewable"] is True

        # Valid DOCX
        docx_buf = io.BytesIO()
        with zipfile.ZipFile(docx_buf, "w") as zf:
            zf.writestr("word/document.xml", "<w:document/>")
        att2 = notice_service.upload_notice_attachment(
            db,
            admin,
            notice_id,
            "policy.docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            docx_buf.getvalue(),
        )
        assert att2["is_previewable"] is False

        # Exceeds max count (2)
        with pytest.raises(HTTPException) as count_err:
            notice_service.upload_notice_attachment(
                db, admin, notice_id, "third.txt", "text/plain", b"hello"
            )
        assert count_err.value.status_code == 422

        # Delete one and test unsafe/invalid files
        notice_service.delete_notice_attachment(db, admin, notice_id, UUID(att2["id"]))

        with pytest.raises(HTTPException) as exe_err:
            notice_service.upload_notice_attachment(
                db, admin, notice_id, "evil.exe", "application/octet-stream", b"MZ\x90\x00"
            )
        assert exe_err.value.status_code == 422

        with pytest.raises(HTTPException) as spoof_err:
            notice_service.upload_notice_attachment(
                db, admin, notice_id, "fake.pdf", "application/pdf", b"MZ\x90\x00notpdf"
            )
        assert spoof_err.value.status_code == 422

        with pytest.raises(HTTPException) as big_err:
            notice_service.upload_notice_attachment(
                db, admin, notice_id, "big.txt", "text/plain", b"a" * 3000
            )
        assert big_err.value.status_code == 413
    finally:
        get_settings.cache_clear()
        if private_root.resolve().parent == Path.cwd().resolve():
            rmtree(private_root, ignore_errors=True)


def test_recipient_dedup_publish_retry_notifications_and_deactivation(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    private_root = Path.cwd() / f".pytest-notice-{uuid4().hex}"
    monkeypatch.setenv("PRIVATE_UPLOAD_DIR", str(private_root))
    monkeypatch.setenv("PII_ENCRYPTION_KEY", Fernet.generate_key().decode())
    get_settings.cache_clear()
    try:
        dept_hr = Department(name="HR", code="HR", is_active=True)
        dept_eng = Department(name="Engineering", code="ENG", is_active=True)
        ut_emp = UserType(type_name="Employee", is_active=True)
        role_mgr = Role(role_code="MANAGER", role_name="Manager", is_active=True, is_deleted=False)
        db.add_all([dept_hr, dept_eng, ut_emp, role_mgr])
        db.flush()

        admin = _make_user(db, "admin@example.com", "Admin", "One")
        _grant_global_notice_manage(db, admin)
        alice = _make_user(db, "alice@example.com", "Alice", "Smith", user_type=ut_emp)
        bob = _make_user(db, "bob@example.com", "Bob", "Jones")
        inactive = _make_user(db, "inactive@example.com", "Old", "User", is_active=False, account_status="INACTIVE")
        inactive_emp_user = _make_user(db, "leaver@example.com", "Leaver", "User")

        _make_employee(db, alice, admin, "EV-001", dept_eng)
        _make_employee(db, bob, admin, "EV-002", dept_hr)
        _make_employee(db, inactive_emp_user, admin, "EV-003", dept_eng, employment_status="INACTIVE")
        db.add(UserRole(user_id=alice.id, role_id=role_mgr.id))
        db.commit()

        # Overlapping criteria: alice matches dept_eng, user_type, role, and user_ids; bob matches user_ids; inactive excluded
        selection = RecipientSelection(
            user_ids=[alice.id, bob.id, inactive.id, inactive_emp_user.id],
            department_ids=[dept_eng.id],
            user_type_ids=[ut_emp.id],
            role_ids=[role_mgr.id],
        )
        preview = notice_service.preview_recipients(db, selection)
        assert preview["total_recipients"] == 2

        draft = notice_service.create_notice(
            db,
            admin,
            NoticeCreate(
                title="Annual Townhall",
                message="<p>Join us on <strong>Friday</strong>.</p>",
                recipients=selection,
                send_email=True,
            ),
        )
        notice_id = UUID(draft["id"])
        att = notice_service.upload_notice_attachment(
            db, admin, notice_id, "agenda.pdf", "application/pdf", b"%PDF-1.7 agenda"
        )

        # Update draft works
        updated = notice_service.update_notice(
            db, admin, notice_id, NoticeUpdate(title="Annual Townhall 2026")
        )
        assert updated["title"] == "Annual Townhall 2026"

        # Publish
        published, queued_ids = notice_service.publish_notice(db, admin, notice_id)
        assert published["status"] == "ACTIVE"
        assert published["metrics"]["total_recipients"] == 2
        assert len(queued_ids) == 2

        # Duplicate publish blocked
        with pytest.raises(HTTPException) as dup_err:
            notice_service.publish_notice(db, admin, notice_id)
        assert dup_err.value.status_code == 409

        # Published notice cannot be edited
        with pytest.raises(HTTPException) as edit_err:
            notice_service.update_notice(db, admin, notice_id, NoticeUpdate(title="Edited"))
        assert edit_err.value.status_code == 409

        # First email succeeds, second email fails -> notice remains ACTIVE!
        call_count = 0

        def fake_send(**kwargs):
            nonlocal call_count
            call_count += 1
            if kwargs["recipient"] == "bob@example.com" and call_count == 2:
                return {"delivered": False, "error_code": "SMTPDown", "provider_message_id": None}
            return {"delivered": True, "error_code": None, "provider_message_id": f"<msg-{call_count}>"}

        monkeypatch.setattr(notice_service.email_client, "send_email_detailed", fake_send)
        for qid in queued_ids:
            notice_service.dispatch_notice_email_log(qid, db_session=db)

        detail_after_send = notice_service.get_notice_admin_detail(db, notice_id)
        assert detail_after_send["metrics"]["email_sent_count"] == 1
        assert detail_after_send["metrics"]["email_failed_count"] == 1

        # Retry failed email for Bob
        failed_row = next(
            row for row in detail_after_send["recipient_report"]["items"]
            if row["email"] == "bob@example.com"
        )
        # Re-point dispatch session to our test sqlite db for retry test
        orig_dispatch = notice_service.dispatch_notice_email_log
        monkeypatch.setattr(
            notice_service,
            "dispatch_notice_email_log",
            lambda log_id: orig_dispatch(log_id, db_session=db),
        )
        retry_res = notice_service.retry_notice_email(db, admin, notice_id, UUID(failed_row["email_log_id"]))
        assert retry_res["email_status"] == "SENT"

        # Notifications & employee Notice Board for Alice
        notif_before = notice_service.get_notifications(db, alice)
        assert notif_before["unread_count"] == 1
        my_list = notice_service.list_my_notices(db, alice, filter_by="unread")
        assert len(my_list["items"]) == 1

        # Opening notice marks as read
        opened = notice_service.get_my_notice_detail(db, alice, notice_id)
        assert opened["is_read"] is True
        assert len(opened["attachments"]) == 1
        notif_after = notice_service.get_notifications(db, alice)
        assert notif_after["unread_count"] == 0

        # Bob still has 1 unread -> mark all read
        assert notice_service.get_notifications(db, bob)["unread_count"] == 1
        notice_service.mark_all_notifications_read(db, bob)
        assert notice_service.get_notifications(db, bob)["unread_count"] == 0

        # Attachment access succeeds while ACTIVE
        _, path = notice_service.get_attachment_for_access(
            db, alice, notice_id, UUID(att["id"]), is_manager=False
        )
        assert path.is_file()

        # Deactivate notice
        deactivated = notice_service.deactivate_notice(db, admin, notice_id, "Event postponed")
        assert deactivated["status"] == "INACTIVE"
        assert deactivated["deactivation_reason"] == "Event postponed"

        # Removed from employee Notice Board & notifications, and attachment access blocked
        assert notice_service.list_my_notices(db, alice)["items"] == []
        assert notice_service.get_notifications(db, alice)["items"] == []
        with pytest.raises(HTTPException) as att_err:
            notice_service.get_attachment_for_access(
                db, alice, notice_id, UUID(att["id"]), is_manager=False
            )
        assert att_err.value.status_code == 403
    finally:
        get_settings.cache_clear()
        if private_root.resolve().parent == Path.cwd().resolve():
            rmtree(private_root, ignore_errors=True)


def _dispatch_with_db(log_id: UUID, db: Session) -> bool:
    return notice_service.dispatch_notice_email_log(log_id, db_session=db)


def test_bulk_notice_create_and_publish(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PII_ENCRYPTION_KEY", Fernet.generate_key().decode())
    get_settings.cache_clear()
    try:
        admin = _make_user(db, "hr@example.com", "HR", "Admin")
        _grant_global_notice_manage(db, admin)
        emp = _make_user(db, "emp@example.com", "Emp", "One")
        db.commit()

        created = notice_service.create_notices_bulk(
            db,
            admin,
            BulkNoticeCreate(
                notices=[
                    NoticeCreate(
                        title="Holiday Notice",
                        message="<p>Office closed Friday.</p>",
                        recipients=RecipientSelection(all_active_users=True),
                        send_email=False,
                    ),
                    NoticeCreate(
                        title="Security Training",
                        message="<p>Complete annual training.</p>",
                        recipients=RecipientSelection(user_ids=[emp.id]),
                        send_email=True,
                    ),
                ]
            ),
        )
        assert len(created) == 2
        assert all(item["status"] == "DRAFT" for item in created)

        published, queued = notice_service.publish_notices_bulk(
            db, admin, [UUID(item["id"]) for item in created]
        )
        assert len(published) == 2
        assert all(item["status"] == "ACTIVE" for item in published)
        # Only second notice enabled email (2 active users for 1st w/ email=False, 1 user for 2nd w/ email=True)
        assert len(queued) == 1
    finally:
        get_settings.cache_clear()


def test_recipient_summary_counts_only_and_template_missing_fallback(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PII_ENCRYPTION_KEY", Fernet.generate_key().decode())
    get_settings.cache_clear()
    try:
        admin = _make_user(db, "hr@example.com", "HR", "Admin")
        _grant_global_notice_manage(db, admin)
        alice = _make_user(db, "alice@example.com", "Alice", "SecretName")
        db.commit()

        draft = notice_service.create_notice(
            db,
            admin,
            NoticeCreate(
                title="Privacy Check",
                message="<p>Important update</p>",
                recipients=RecipientSelection(user_ids=[alice.id]),
                send_email=True,
            ),
        )
        notice_id = UUID(draft["id"])

        draft_list = notice_service.list_notices_admin(db)
        assert draft_list["items"][0]["recipient_summary"] == "Selected Users (1)"
        assert "SecretName" not in draft_list["items"][0]["recipient_summary"]

        published, queued = notice_service.publish_notice(db, admin, notice_id)
        assert published["recipient_criteria"]["label"] == "Selected Users (1)"
        published_list = notice_service.list_notices_admin(db)
        assert published_list["items"][0]["recipient_summary"] == "1 Recipient"

        calls: list[dict] = []

        def fake_send_detailed(**kwargs):
            calls.append(kwargs)
            if kwargs.get("template_key"):
                raise notice_service.email_client.EmailTemplateNotFoundError(
                    "Template missing"
                )
            return {
                "delivered": True,
                "error_code": None,
                "provider_message_id": "<fallback-msg-1>",
            }

        monkeypatch.setattr(
            notice_service.email_client, "send_email_detailed", fake_send_detailed
        )
        assert notice_service.dispatch_notice_email_log(queued[0], db_session=db) is True
        assert len(calls) == 2
        assert calls[1]["template_key"] is None
        assert calls[1]["subject"] == "New Notice – Privacy Check"
        assert "Important update" in calls[1]["body"]
    finally:
        get_settings.cache_clear()


def test_project_manager_scoped_notices_and_permissions(
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PII_ENCRYPTION_KEY", Fernet.generate_key().decode())
    get_settings.cache_clear()
    try:
        hr_user = _make_user(db, "hr@example.com", "HR", "Admin")
        pm_alpha_user = _make_user(db, "pm1@example.com", "Alice", "Manager")
        pm_co_user = _make_user(db, "pm2@example.com", "Bob", "CoManager")
        pm_other_user = _make_user(db, "pm3@example.com", "Carol", "OtherManager")
        pm_unassigned_user = _make_user(db, "pm4@example.com", "Dan", "BenchManager")
        member_alpha = _make_user(db, "dev1@example.com", "Dev", "One")
        member_inactive_emp = _make_user(db, "dev2@example.com", "Dev", "Inactive")
        member_beta = _make_user(db, "dev3@example.com", "Dev", "Beta")

        dept = Department(name="Engineering", code="ENG", is_active=True)
        db.add(dept)
        db.flush()

        pm_alpha_emp = _make_employee(db, pm_alpha_user, hr_user, "EMP-PM1", dept)
        pm_co_emp = _make_employee(db, pm_co_user, hr_user, "EMP-PM2", dept)
        pm_other_emp = _make_employee(db, pm_other_user, hr_user, "EMP-PM3", dept)
        _ = _make_employee(db, pm_unassigned_user, hr_user, "EMP-PM4", dept)
        mem_alpha_emp = _make_employee(db, member_alpha, hr_user, "EMP-DEV1", dept)
        mem_inact_emp = _make_employee(
            db, member_inactive_emp, hr_user, "EMP-DEV2", dept, employment_status="INACTIVE"
        )
        mem_beta_emp = _make_employee(db, member_beta, hr_user, "EMP-DEV3", dept)

        perm_global = Permission(permission_code="notices.manage", permission_name="Manage notices", module_name="notices")
        perm_project = Permission(permission_code="notices.project.manage", permission_name="Manage project notices", module_name="notices")
        perm_view = Permission(permission_code="notices.view", permission_name="View notices", module_name="notices")
        role_hr = Role(role_code="HR", role_name="HR", permissions=["notices.manage", "notices.view"])
        role_mgr = Role(role_code="MANAGER", role_name="Manager", permissions=["notices.project.manage", "notices.view"])
        db.add_all([perm_global, perm_project, perm_view, role_hr, role_mgr])
        db.flush()

        db.add_all([
            RolePermission(role_id=role_hr.id, permission_id=perm_global.id),
            RolePermission(role_id=role_hr.id, permission_id=perm_view.id),
            RolePermission(role_id=role_mgr.id, permission_id=perm_project.id),
            RolePermission(role_id=role_mgr.id, permission_id=perm_view.id),
            UserRole(user_id=hr_user.id, role_id=role_hr.id),
            UserRole(user_id=pm_alpha_user.id, role_id=role_mgr.id),
            UserRole(user_id=pm_co_user.id, role_id=role_mgr.id),
            UserRole(user_id=pm_other_user.id, role_id=role_mgr.id),
            UserRole(user_id=pm_unassigned_user.id, role_id=role_mgr.id),
        ])

        project_alpha = Project(project_name="Alpha App", status="ACTIVE", created_by_user_id=hr_user.id)
        project_beta = Project(project_name="Beta App", status="ACTIVE", created_by_user_id=hr_user.id)
        db.add_all([project_alpha, project_beta])
        db.flush()

        db.add_all([
            ProjectManager(project_id=project_alpha.id, manager_employee_id=pm_alpha_emp.id, assigned_by_user_id=hr_user.id, is_active=True),
            ProjectManager(project_id=project_alpha.id, manager_employee_id=pm_co_emp.id, assigned_by_user_id=hr_user.id, is_active=True),
            ProjectManager(project_id=project_beta.id, manager_employee_id=pm_other_emp.id, assigned_by_user_id=hr_user.id, is_active=True),
            ProjectMember(project_id=project_alpha.id, employee_id=mem_alpha_emp.id, assigned_by_user_id=hr_user.id, is_active=True),
            ProjectMember(project_id=project_alpha.id, employee_id=mem_inact_emp.id, assigned_by_user_id=hr_user.id, is_active=True),
            ProjectMember(project_id=project_beta.id, employee_id=mem_beta_emp.id, assigned_by_user_id=hr_user.id, is_active=True),
        ])
        db.commit()

        # Access capability check
        assert notice_service.get_notice_access_summary(db, pm_alpha_user)["can_manage"] is True
        assert notice_service.get_notice_access_summary(db, pm_alpha_user)["can_manage_global"] is False
        assert notice_service.get_notice_access_summary(db, pm_unassigned_user)["can_manage"] is False

        # Scoped projects & users
        alpha_projects = notice_service.list_recipient_projects(db, actor=pm_alpha_user)
        assert [p["name"] for p in alpha_projects] == ["Alpha App"]
        # Includes Alice Manager, Bob CoManager, and Dev One (excludes inactive employee)
        assert alpha_projects[0]["member_count"] == 3

        alpha_users = notice_service.list_active_recipient_users(db, actor=pm_alpha_user)
        alpha_emails = {u["email"] for u in alpha_users}
        assert alpha_emails == {"pm1@example.com", "pm2@example.com", "dev1@example.com"}

        # HR creates an org-wide notice; PM cannot see or access it in management view
        hr_notice = notice_service.create_notice(
            db,
            hr_user,
            NoticeCreate(
                title="Company Holiday",
                message="<p>Holiday announcement</p>",
                recipients=RecipientSelection(all_active_users=True),
                send_email=False,
            ),
        )
        notice_service.publish_notice(db, hr_user, UUID(hr_notice["id"]))

        # Blocked org-wide / cross-project attempts
        with pytest.raises(HTTPException) as exc_unassigned:
            notice_service.create_notice(
                db,
                pm_unassigned_user,
                NoticeCreate(
                    title="Blocked",
                    message="<p>Body</p>",
                    recipients=RecipientSelection(project_ids=[project_alpha.id]),
                    send_email=False,
                ),
            )
        assert exc_unassigned.value.status_code == 403

        with pytest.raises(HTTPException) as exc_all:
            notice_service.create_notice(
                db,
                pm_alpha_user,
                NoticeCreate(
                    title="Org Wide Blocked",
                    message="<p>Body</p>",
                    recipients=RecipientSelection(all_active_users=True),
                    send_email=False,
                ),
            )
        assert exc_all.value.status_code == 403

        with pytest.raises(HTTPException) as exc_other_proj:
            notice_service.create_notice(
                db,
                pm_alpha_user,
                NoticeCreate(
                    title="Other Project Blocked",
                    message="<p>Body</p>",
                    recipients=RecipientSelection(project_ids=[project_beta.id]),
                    send_email=False,
                ),
            )
        assert exc_other_proj.value.status_code == 403

        with pytest.raises(HTTPException) as exc_other_user:
            notice_service.create_notice(
                db,
                pm_alpha_user,
                NoticeCreate(
                    title="Other User Blocked",
                    message="<p>Body</p>",
                    recipients=RecipientSelection(user_ids=[member_beta.id]),
                    send_email=False,
                ),
            )
        assert exc_other_user.value.status_code == 403

        # PM creates & publishes project notice with overlapping project + member selection
        pm_notice = notice_service.create_notice(
            db,
            pm_alpha_user,
            NoticeCreate(
                title="Sprint Kickoff",
                message="<p>Sprint kickoff at 10 AM</p>",
                recipients=RecipientSelection(
                    project_ids=[project_alpha.id],
                    user_ids=[member_alpha.id],
                ),
                send_email=False,
            ),
        )
        pm_published, _ = notice_service.publish_notice(db, pm_alpha_user, UUID(pm_notice["id"]))
        assert pm_published["metrics"]["total_recipients"] == 3
        report_emails = {r["email"] for r in pm_published["recipient_report"]["items"]}
        assert report_emails == {"pm1@example.com", "pm2@example.com", "dev1@example.com"}

        # PM list only shows Alpha App notice (summary counts also scoped!)
        pm_list = notice_service.list_notices_admin(db, actor=pm_alpha_user)
        assert pm_list["summary"]["total_notices"] == 1
        assert [item["title"] for item in pm_list["items"]] == ["Sprint Kickoff"]

        # Co-manager on Alpha App sees and can inspect/deactivate the shared project notice
        co_list = notice_service.list_notices_admin(db, actor=pm_co_user)
        assert co_list["summary"]["total_notices"] == 1
        assert [item["title"] for item in co_list["items"]] == ["Sprint Kickoff"]
        co_detail = notice_service.get_notice_admin_detail(db, UUID(pm_notice["id"]), actor=pm_co_user)
        assert co_detail["title"] == "Sprint Kickoff"

        # Other PM (Beta App only) cannot see Alpha App or HR notice
        other_list = notice_service.list_notices_admin(db, actor=pm_other_user)
        assert other_list["summary"]["total_notices"] == 0
        assert other_list["items"] == []

        with pytest.raises(HTTPException) as exc_forbidden_detail:
            notice_service.get_notice_admin_detail(db, UUID(hr_notice["id"]), actor=pm_alpha_user)
        assert exc_forbidden_detail.value.status_code == 403

        # Co-manager can deactivate shared project notice; other PM cannot
        with pytest.raises(HTTPException):
            notice_service.deactivate_notice(db, pm_other_user, UUID(pm_notice["id"]), "No access")

        deactivated = notice_service.deactivate_notice(db, pm_co_user, UUID(pm_notice["id"]), "Done")
        assert deactivated["status"] == "INACTIVE"
    finally:
        get_settings.cache_clear()


def test_request_session_single_commit_for_dispatch_bulk_publish_and_retry_all(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PII_ENCRYPTION_KEY", Fernet.generate_key().decode())
    get_settings.cache_clear()
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(
        engine,
        tables=[
            UserType.__table__,
            User.__table__,
            Role.__table__,
            Permission.__table__,
            UserRole.__table__,
            RolePermission.__table__,
            Department.__table__,
            Entity.__table__,
            EmployeeEmploymentDetails.__table__,
            EmailDispatchOutbox.__table__,
            Notice.__table__,
            NoticeRecipient.__table__,
            NoticeAttachment.__table__,
            NoticeEmailLog.__table__,
        ],
    )
    try:
        with Session(engine, expire_on_commit=False) as setup_db:
            admin = _make_user(setup_db, "hr@example.com", "HR", "Admin")
            _grant_global_notice_manage(setup_db, admin)
            u1 = _make_user(setup_db, "u1@example.com", "User", "One")
            u2 = _make_user(setup_db, "u2@example.com", "User", "Two")
            setup_db.commit()

        # Bulk publish two notices inside one RequestSession (single commit allowed)
        with RequestSession(engine, expire_on_commit=False) as req_db:
            drafts = notice_service.create_notices_bulk(
                req_db,
                admin,
                BulkNoticeCreate(
                    notices=[
                        NoticeCreate(
                            title="Batch One",
                            message="<p>First body</p>",
                            recipients=RecipientSelection(user_ids=[u1.id, u2.id]),
                            send_email=True,
                        ),
                        NoticeCreate(
                            title="Batch Two",
                            message="<p>Second body</p>",
                            recipients=RecipientSelection(user_ids=[u1.id]),
                            send_email=False,
                        ),
                    ]
                ),
            )
        with RequestSession(engine, expire_on_commit=False) as pub_db:
            published, queued_ids = notice_service.publish_notices_bulk(
                pub_db, admin, [UUID(d["id"]) for d in drafts]
            )
            assert len(published) == 2
            assert len(queued_ids) == 2

        # dispatch_notice_email_log using RequestSession factory must not raise InvalidRequestError
        monkeypatch.setattr(
            notice_service,
            "SessionLocal",
            lambda: RequestSession(engine, expire_on_commit=False),
        )
        should_fail = True

        def fake_send(**kwargs):
            if should_fail:
                return {"delivered": False, "error_code": "TempFail", "provider_message_id": None}
            return {"delivered": True, "error_code": None, "provider_message_id": "<ok>"}

        monkeypatch.setattr(notice_service.email_client, "send_email_detailed", fake_send)
        for qid in queued_ids:
            assert notice_service.dispatch_notice_email_log(qid) is False

        # retry_all_failed_emails inside a single RequestSession for multiple failed recipients
        should_fail = False
        with RequestSession(engine, expire_on_commit=False) as retry_db:
            res = notice_service.retry_all_failed_emails(
                retry_db, admin, UUID(drafts[0]["id"])
            )
            assert res == {"retried": 2, "sent": 2, "failed": 0}
    finally:
        engine.dispose()
        get_settings.cache_clear()


def test_notice_routes_are_registered() -> None:
    paths = set(app.openapi()["paths"])
    assert {
        "/api/v1/notices",
        "/api/v1/notices/access",
        "/api/v1/notices/bulk",
        "/api/v1/notices/bulk-publish",
        "/api/v1/notices/{notice_id}",
        "/api/v1/notices/{notice_id}/attachments",
        "/api/v1/notices/{notice_id}/attachments/{attachment_id}",
        "/api/v1/notices/{notice_id}/attachments/{attachment_id}/download",
        "/api/v1/notices/{notice_id}/publish",
        "/api/v1/notices/{notice_id}/deactivate",
        "/api/v1/notices/{notice_id}/emails/{email_log_id}/retry",
        "/api/v1/notices/{notice_id}/emails/retry-failed",
        "/api/v1/notices/recipients/preview",
        "/api/v1/notices/recipient-options/projects",
        "/api/v1/notices/recipient-options/users",
        "/api/v1/notices/my",
        "/api/v1/notices/my/{notice_id}",
        "/api/v1/notices/notifications",
        "/api/v1/notices/notifications/mark-all-read",
    } <= paths

