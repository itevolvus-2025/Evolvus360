from datetime import date, datetime
from types import SimpleNamespace
from uuid import UUID

from cryptography.fernet import Fernet
from fastapi import HTTPException
from pydantic import SecretStr
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.v1.endpoints.attendance import (
    CorrectionRequestCreatePayload,
    attendance_upload_history,
    my_attendance,
    my_correction_requests,
    submit_correction_request,
    weekly_attendance,
)
from app.api.v1.endpoints.timesheets import (
    BulkCorrectionReviewPayload,
    CorrectionReviewPayload,
    approve_correction_request,
    bulk_review_correction_requests,
    manager_correction_requests,
    reject_correction_request,
    weekly_project_timesheet,
)
from app.api.v1.endpoints.work_sessions import work_session_history
from app.database.base import Base
from app.models.attendance import (
    AttendanceCorrectionRequest,
    AttendancePunch,
    AttendanceUploadLog,
    DailyAttendance,
    WorkSession,
)
from app.models.hrms import (
    EmailDispatchOutbox,
    EmployeeEmploymentDetails,
    Permission,
    Role,
    RolePermission,
    User,
    UserRole,
)
from app.models.project import Project, ProjectManager, ProjectMember
from app.services import email_dispatch, timesheet_service


def _setup_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(
        engine,
        tables=[
            User.__table__,
            Role.__table__,
            Permission.__table__,
            UserRole.__table__,
            RolePermission.__table__,
            EmployeeEmploymentDetails.__table__,
            Project.__table__,
            ProjectManager.__table__,
            ProjectMember.__table__,
            EmailDispatchOutbox.__table__,
            AttendancePunch.__table__,
            AttendanceUploadLog.__table__,
            DailyAttendance.__table__,
            WorkSession.__table__,
            AttendanceCorrectionRequest.__table__,
        ],
    )
    return engine


def test_manager_weekly_timesheet_auto_approve_shortfall_mail_and_correction_workflow(
    monkeypatch,
):
    engine = _setup_db()
    with Session(engine, expire_on_commit=False) as db:
        pm_user = User(
            email="pm.vikas@evolvus.test",
            first_name="Vikas",
            last_name="Menon",
            account_status="ACTIVE",
            is_active=True,
        )
        other_pm_user = User(
            email="pm.other@evolvus.test",
            first_name="Other",
            last_name="Manager",
            account_status="ACTIVE",
            is_active=True,
        )
        dev1_user = User(
            email="aarav@evolvus.test",
            first_name="Aarav",
            last_name="Mehta",
            account_status="ACTIVE",
            is_active=True,
        )
        dev2_user = User(
            email="pavan@evolvus.test",
            first_name="Pavan",
            last_name="Kumar",
            account_status="ACTIVE",
            is_active=True,
        )
        outsider_user = User(
            email="outsider@evolvus.test",
            first_name="Outsider",
            last_name="Emp",
            account_status="ACTIVE",
            is_active=True,
        )
        db.add_all([pm_user, other_pm_user, dev1_user, dev2_user, outsider_user])
        db.flush()

        mgr_role = Role(role_code="MANAGER", role_name="Manager", is_active=True, is_deleted=False)
        perm_proj = Permission(
            permission_code="projects.view",
            permission_name="View projects",
            module_name="projects",
            is_active=True,
            is_deleted=False,
        )
        db.add_all([mgr_role, perm_proj])
        db.flush()
        db.add_all(
            [
                UserRole(user_id=pm_user.id, role_id=mgr_role.id),
                UserRole(user_id=other_pm_user.id, role_id=mgr_role.id),
                RolePermission(role_id=mgr_role.id, permission_id=perm_proj.id),
            ]
        )
        db.flush()

        pm_emp = EmployeeEmploymentDetails(
            user_id=pm_user.id,
            employee_code="EV-PM1",
            first_name="Vikas",
            last_name="Menon",
            company_email="pm.vikas@evolvus.test",
            personal_email="pm.vikas.p@evolvus.test",
            joining_date=date(2024, 1, 1),
            employment_start_date=date(2024, 1, 1),
            created_by_user_id=pm_user.id,
            employment_status="ACTIVE",
            profile_status="APPROVED",
            onboarding_status="APPROVED",
            department_name="Engineering",
            designation="Project Manager",
        )
        other_pm_emp = EmployeeEmploymentDetails(
            user_id=other_pm_user.id,
            employee_code="EV-PM2",
            first_name="Other",
            last_name="Manager",
            company_email="pm.other@evolvus.test",
            personal_email="pm.other.p@evolvus.test",
            joining_date=date(2024, 1, 1),
            employment_start_date=date(2024, 1, 1),
            created_by_user_id=pm_user.id,
            employment_status="ACTIVE",
            profile_status="APPROVED",
            onboarding_status="APPROVED",
            department_name="Engineering",
            designation="Project Manager",
        )
        aarav = EmployeeEmploymentDetails(
            user_id=dev1_user.id,
            employee_code="EMP-101",
            first_name="Aarav",
            last_name="Mehta",
            company_email="aarav@evolvus.test",
            personal_email="aarav.p@evolvus.test",
            joining_date=date(2024, 1, 1),
            employment_start_date=date(2024, 1, 1),
            created_by_user_id=pm_user.id,
            employment_status="ACTIVE",
            profile_status="APPROVED",
            onboarding_status="APPROVED",
            department_name="Engineering",
            designation="UI Engineer",
        )
        pavan = EmployeeEmploymentDetails(
            user_id=dev2_user.id,
            employee_code="EMP-102",
            first_name="Pavan",
            last_name="Kumar",
            company_email="pavan@evolvus.test",
            personal_email="pavan.p@evolvus.test",
            joining_date=date(2024, 1, 1),
            employment_start_date=date(2024, 1, 1),
            created_by_user_id=pm_user.id,
            employment_status="ACTIVE",
            profile_status="APPROVED",
            onboarding_status="APPROVED",
            department_name="Engineering",
            designation="Backend Engineer",
        )
        outsider = EmployeeEmploymentDetails(
            user_id=outsider_user.id,
            employee_code="EMP-999",
            first_name="Outsider",
            last_name="Emp",
            company_email="outsider@evolvus.test",
            personal_email="outsider.p@evolvus.test",
            joining_date=date(2024, 1, 1),
            employment_start_date=date(2024, 1, 1),
            created_by_user_id=pm_user.id,
            employment_status="ACTIVE",
            profile_status="APPROVED",
            onboarding_status="APPROVED",
            department_name="Engineering",
            designation="Other Team",
        )
        db.add_all([pm_emp, other_pm_emp, aarav, pavan, outsider])
        db.flush()

        proj = Project(
            project_name="Evolvus Core",
            description="Core HRMS",
            status="ACTIVE",
            created_by_user_id=pm_user.id,
        )
        other_proj = Project(
            project_name="Other Project",
            description="Other",
            status="ACTIVE",
            created_by_user_id=pm_user.id,
        )
        db.add_all([proj, other_proj])
        db.flush()

        db.add_all(
            [
                ProjectManager(
                    project_id=proj.id,
                    manager_employee_id=pm_emp.id,
                    assigned_by_user_id=pm_user.id,
                    is_active=True,
                ),
                ProjectManager(
                    project_id=other_proj.id,
                    manager_employee_id=other_pm_emp.id,
                    assigned_by_user_id=other_pm_user.id,
                    is_active=True,
                ),
                ProjectMember(
                    project_id=proj.id,
                    employee_id=aarav.id,
                    assigned_by_user_id=pm_user.id,
                    is_active=True,
                ),
                ProjectMember(
                    project_id=proj.id,
                    employee_id=pavan.id,
                    assigned_by_user_id=pm_user.id,
                    is_active=True,
                ),
                ProjectMember(
                    project_id=other_proj.id,
                    employee_id=outsider.id,
                    assigned_by_user_id=other_pm_user.id,
                    is_active=True,
                ),
            ]
        )
        db.flush()

        tz = timesheet_service.get_reminder_timezone()
        # Week of 2026-11-30:
        # Aarav worked 09:00 AM - 06:00 PM (540 mins = 9h) -> Auto-Approved
        # Pavan worked 10:00 AM - 05:00 PM (420 mins = 7h) -> Hours Shortfall (<9h -> triggers email)
        # Outsider is on Other Project -> must NOT appear for Vikas PM
        db.add_all(
            [
                DailyAttendance(
                    employee_id=aarav.id,
                    work_date=date(2026, 11, 30),
                    first_in=datetime(2026, 11, 30, 9, 0, tzinfo=tz),
                    last_out=datetime(2026, 11, 30, 18, 0, tzinfo=tz),
                    worked_minutes=540,
                    status="present",
                    source="biometric",
                ),
                DailyAttendance(
                    employee_id=pavan.id,
                    work_date=date(2026, 11, 30),
                    first_in=datetime(2026, 11, 30, 10, 0, tzinfo=tz),
                    last_out=datetime(2026, 11, 30, 17, 0, tzinfo=tz),
                    worked_minutes=420,
                    status="present",
                    source="biometric",
                ),
                DailyAttendance(
                    employee_id=outsider.id,
                    work_date=date(2026, 11, 30),
                    first_in=datetime(2026, 11, 30, 10, 0, tzinfo=tz),
                    last_out=datetime(2026, 11, 30, 14, 0, tzinfo=tz),
                    worked_minutes=240,
                    status="half_day",
                    source="biometric",
                ),
            ]
        )
        db.commit()

        fake_settings = SimpleNamespace(
            pii_encryption_key=SecretStr(Fernet.generate_key().decode()),
            attendance_reminder_timezone="Asia/Kolkata",
            timesheet_required_minutes=540,
            frontend_login_url="http://localhost:4200/auth/login",
            email_service_base_url="http://127.0.0.1:8001",
            email_service_api_key=SecretStr("test-key"),
            email_service_timeout_seconds=5,
            smtp_from_email="noreply@evolvus.test",
        )
        monkeypatch.setattr(timesheet_service, "get_settings", lambda: fake_settings)
        monkeypatch.setattr(email_dispatch, "get_settings", lambda: fake_settings)
        monkeypatch.setattr(
            email_dispatch,
            "SessionLocal",
            lambda: SimpleNamespace(
                scalar=db.scalar,
                commit=db.commit,
                close=lambda: None,
            ),
        )
        sent_emails = []
        monkeypatch.setattr(
            email_dispatch,
            "send_email",
            lambda **kwargs: sent_emails.append(kwargs) or True,
        )

        # 1. Manager fetches weekly project timesheet
        weekly = weekly_project_timesheet(
            db, pm_user, week_start=date(2026, 11, 30), notify_shortfalls=True
        )["data"]
        assert weekly["summary"]["total_employees"] == 2
        names = {e["employee_name"] for e in weekly["entries"]}
        assert names == {"Aarav Mehta", "Pavan Kumar"}
        assert "Outsider Emp" not in names

        by_name = {e["employee_name"]: e for e in weekly["entries"]}
        assert by_name["Aarav Mehta"]["timesheet_status"] == "Auto-Approved"
        assert by_name["Aarav Mehta"]["hours_completed"] is True
        assert by_name["Pavan Kumar"]["timesheet_status"] == "Hours Shortfall"
        assert by_name["Pavan Kumar"]["hours_completed"] is False
        assert by_name["Pavan Kumar"]["shortfall_mail_sent"] is True

        # Only Pavan received shortfall email (and repeat call does not duplicate)
        assert len(sent_emails) == 1
        assert sent_emails[0]["recipient"] == "pavan@evolvus.test"
        assert sent_emails[0]["template_key"] == "TIMESHEET_HOURS_SHORTFALL"
        assert sent_emails[0]["variables"]["worked_time"] == "07h 00m 00s"
        assert sent_emails[0]["variables"]["shortfall_time"] == "02h 00m 00s"

        weekly_again = weekly_project_timesheet(
            db, pm_user, week_start=date(2026, 11, 30), notify_shortfalls=True
        )["data"]
        assert weekly_again["newly_notified_shortfalls"] == 0
        assert len(sent_emails) == 1

        # 2. Pavan submits Attendance Correction Request -> forwarded strictly to Vikas Menon (PM)
        created = submit_correction_request(
            CorrectionRequestCreatePayload(
                correct_date=date(2026, 11, 30),
                start_time="09:00",
                end_time="18:30",
                reason="Morning punch missed at reception",
            ),
            db,
            dev2_user,
        )["data"]
        assert created["status"] == "Pending Approval"
        assert created["approver"] == "Vikas Menon"
        assert created["projectName"] == "Evolvus Core"

        my_reqs = my_correction_requests(db, dev2_user)["data"]
        assert len(my_reqs) == 1
        assert my_reqs[0]["status"] == "Pending Approval"

        # Other PM cannot see or approve Pavan's request
        assert manager_correction_requests(db, other_pm_user)["data"] == []
        with pytest.raises(HTTPException) as exc:
            approve_correction_request(UUID(created["id"]), db, other_pm_user)
        assert exc.value.status_code == 403

        # Vikas Menon sees and approves it -> DailyAttendance is automatically updated!
        pm_reqs = manager_correction_requests(db, pm_user)["data"]
        assert len(pm_reqs) == 1
        assert pm_reqs[0]["id"] == created["id"]

        approved = approve_correction_request(
            UUID(created["id"]),
            db,
            pm_user,
            CorrectionReviewPayload(remarks="Verified with biometric gate log"),
        )["data"]
        assert approved["status"] == "Approved"

        # Verify Pavan's DailyAttendance and My Attendance reflect updated 09:00 AM - 06:30 PM (570 mins)
        my_att = my_attendance(db, dev2_user, month="2026-11")["data"]
        day30 = my_att["days"]["2026-11-30"]
        assert day30["in_time"] == "09:00:00 AM"
        assert day30["out_time"] == "06:30:00 PM"
        assert day30["worked_time"] == "09h 30m 00s"
        assert day30["status"] == "present"

        # Verify rejection leaves attendance unchanged
        created2 = submit_correction_request(
            CorrectionRequestCreatePayload(
                correct_date=date(2026, 12, 1),
                start_time="09:00",
                end_time="18:00",
                reason="Test reject flow",
            ),
            db,
            dev2_user,
        )["data"]
        rejected = reject_correction_request(
            UUID(created2["id"]),
            db,
            pm_user,
            CorrectionReviewPayload(remarks="Invalid date"),
        )["data"]
        assert rejected["status"] == "Rejected"
        dec1_daily = db.scalar(
            select(DailyAttendance).where(
                DailyAttendance.employee_id == pavan.id,
                DailyAttendance.work_date == date(2026, 12, 1),
            )
        )
        assert dec1_daily is None

        # Verify bulk approval works as well
        created3 = submit_correction_request(
            CorrectionRequestCreatePayload(
                correct_date=date(2026, 12, 2),
                start_time="09:00",
                end_time="18:00",
                reason="Client site work",
            ),
            db,
            dev1_user,
        )["data"]
        bulk_res = bulk_review_correction_requests(
            BulkCorrectionReviewPayload(
                request_ids=[UUID(created3["id"])],
                decision="APPROVED",
                remarks="Approved in batch",
            ),
            db,
            pm_user,
        )["data"]
        assert len(bulk_res) == 1
        assert bulk_res[0]["status"] == "Approved"
        dec2_daily = db.scalar(
            select(DailyAttendance).where(
                DailyAttendance.employee_id == aarav.id,
                DailyAttendance.work_date == date(2026, 12, 2),
            )
        )
        assert dec2_daily is not None
        assert dec2_daily.worked_minutes == 540
        assert dec2_daily.status == "present"
        assert dec2_daily.manual_override is True

        # 3. Verify server-side search & pagination on timesheets, correction requests, and weekly attendance
        paged_ts = weekly_project_timesheet(
            db, pm_user, week_start=date(2026, 11, 30), notify_shortfalls=False, search="Pavan", page=1, page_size=1
        )["data"]
        assert paged_ts["total"] == 1
        assert len(paged_ts["entries"]) == 1
        assert paged_ts["entries"][0]["employee_name"] == "Pavan Kumar"
        assert paged_ts["summary"]["total_employees"] == 2

        paged_pm_reqs = manager_correction_requests(
            db, pm_user, search="Invalid date", status_filter="Rejected", page=1, page_size=1
        )["data"]
        assert paged_pm_reqs["total"] == 1
        assert len(paged_pm_reqs["items"]) == 1
        assert paged_pm_reqs["items"][0]["status"] == "Rejected"

        paged_my_reqs = my_correction_requests(
            db, dev2_user, search=None, status_filter="Approved", page=1, page_size=1
        )["data"]
        assert paged_my_reqs["total"] == 1
        assert paged_my_reqs["items"][0]["status"] == "Approved"
        assert paged_my_reqs["summary"]["total"] == 2

        # Upload history & weekly_attendance pagination/search
        from uuid import uuid4
        db.add_all(
            [
                AttendanceUploadLog(
                    batch_id=uuid4(),
                    file_name="sheet_alpha.xlsx",
                    total_employees_present=2,
                    attendance_date=date(2026, 12, 5),
                    attendance_dates=["2026-12-05"],
                ),
                AttendanceUploadLog(
                    batch_id=uuid4(),
                    file_name="sheet_beta.xlsx",
                    total_employees_present=3,
                    attendance_date=date(2026, 12, 7),
                    attendance_dates=["2026-12-07"],
                ),
            ]
        )
        db.commit()

        uh = attendance_upload_history(db, pm_user, search="beta", page=1, page_size=1)["data"]
        assert uh["total"] == 1
        assert len(uh["items"]) == 1
        assert uh["items"][0]["file_name"] == "sheet_beta.xlsx"

        # weekly_attendance backend search & pagination (global HR/admin scope)
        hr_role = Role(role_code="HR", role_name="HR", is_active=True, is_deleted=False)
        perm_global = Permission(
            permission_code="employees.manage.global",
            permission_name="Global scope",
            module_name="employees",
            is_active=True,
            is_deleted=False,
        )
        hr_user = User(
            email="hr.test@evolvus.test",
            first_name="HR",
            last_name="Tester",
            account_status="ACTIVE",
            is_active=True,
        )
        db.add_all([hr_role, perm_global, hr_user])
        db.flush()
        db.add_all(
            [
                UserRole(user_id=hr_user.id, role_id=hr_role.id),
                RolePermission(role_id=hr_role.id, permission_id=perm_global.id),
            ]
        )
        db.commit()

        wa = weekly_attendance(
            db, hr_user, week_start=date(2026, 11, 30), search="Pavan", page=1, page_size=1
        )["data"]
        assert wa["total"] == 1
        assert len(wa["employees"]) == 1
        assert wa["employees"][0]["name"] == "Pavan Kumar"
        assert wa["summary"]["total_employees"] == 5

        # Verify KPI calculation counts today's DailyAttendance (present/half_day) + live Running WorkSession
        today_local = timesheet_service.to_app_tz(
            datetime.now(timesheet_service.UTC), tz
        ).date()
        db.add_all(
            [
                DailyAttendance(
                    employee_id=aarav.id,
                    work_date=today_local,
                    first_in=datetime.combine(today_local, datetime.min.time(), tzinfo=tz),
                    worked_minutes=240,
                    status="half_day",
                    source="biometric",
                ),
                DailyAttendance(
                    employee_id=outsider.id,
                    work_date=date(2026, 12, 1),
                    worked_minutes=0,
                    status="on_leave",
                    source="manual",
                ),
                WorkSession(
                    user_id=dev2_user.id,
                    employee_id=pavan.id,
                    work_date=today_local,
                    location="Office",
                    started_at=datetime.combine(today_local, datetime.min.time(), tzinfo=tz),
                    duration_minutes=0,
                    status="Running",
                ),
            ]
        )
        db.commit()

        # Employee Attendance KPI (all 5 scoped employees)
        wa_kpis = weekly_attendance(db, hr_user, week_start=date(2026, 11, 30))["data"]["summary"]
        assert wa_kpis["total_employees"] == 5
        assert wa_kpis["present_today"] == 2  # Aarav (half_day today) + Pavan (Running WorkSession today)
        assert wa_kpis["on_leave_or_absent"] == 1  # Outsider on_leave in Nov 30 week

        # Employee Timesheet KPI (strictly PM's 2 project members: Aarav + Pavan)
        ts_kpis = weekly_project_timesheet(
            db, pm_user, week_start=date(2026, 11, 30), notify_shortfalls=False
        )["data"]["summary"]
        assert ts_kpis["total_employees"] == 2
        assert ts_kpis["present_today"] == 2
        assert ts_kpis["on_leave_or_absent"] == 0

        # work_session_history backend search & pagination
        db.add_all(
            [
                WorkSession(
                    user_id=dev2_user.id,
                    employee_id=pavan.id,
                    work_date=date(2026, 12, 1),
                    location="Office",
                    started_at=datetime(2026, 12, 1, 9, 0, tzinfo=tz),
                    ended_at=datetime(2026, 12, 1, 13, 0, tzinfo=tz),
                    duration_minutes=240,
                    status="Completed",
                ),
                WorkSession(
                    user_id=dev2_user.id,
                    employee_id=pavan.id,
                    work_date=date(2026, 12, 2),
                    location="Work from Home",
                    started_at=datetime(2026, 12, 2, 10, 0, tzinfo=tz),
                    ended_at=datetime(2026, 12, 2, 14, 0, tzinfo=tz),
                    duration_minutes=240,
                    status="Completed",
                ),
            ]
        )
        db.commit()
        sh = work_session_history(db, dev2_user, search="Home", page=1, page_size=1)["data"]
        assert sh["total"] == 1
        assert len(sh["items"]) == 1
        assert sh["items"][0]["location"] == "Work from Home"
    engine.dispose()
