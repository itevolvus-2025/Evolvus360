from types import SimpleNamespace
from datetime import date
from decimal import Decimal
from io import BytesIO
from uuid import uuid4

from fastapi import HTTPException, UploadFile
from openpyxl import Workbook
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.v1.endpoints.attendance import (
    import_attendance_excel,
    my_attendance,
    public_import_attendance_excel,
    weekly_attendance,
)
from app.services.attendance_reminder_service import (
    get_reminder_schedule_info,
    resolve_attendance_reminder_recipients,
    send_daily_attendance_upload_reminders,
)
from app.api.v1.endpoints.biometric_mapping import (
    normalized_name,
    preview,
    preview_rows,
    save_unique_exact_mappings,
)
from app.database.base import Base
from app.models.attendance import AttendancePunch, DailyAttendance, WorkSession
from app.models.hrms import (
    EmployeeEmploymentDetails,
    Permission,
    Role,
    RolePermission,
    User,
    UserRole,
)
from app.models.leave import LeavePolicy, LeaveRequestRecord


def employee(name, code=None):
    first, last = name.split(" ", 1)
    return SimpleNamespace(id=uuid4(), first_name=first, middle_name=None, last_name=last,
        employee_code="EV-001", biometric_employee_code=code, department_name="Engineering",
        designation="Engineer", biometric_mapping_history=[])


def test_preview_row_suggests_an_unmapped_exact_name():
    candidate = employee("Anita Rao")
    row = preview_rows([("0007A", "Anita Rao")], [candidate])[0]
    assert row["status"] == "SUGGESTED_MATCH"
    assert row["mapped_employee"] is None
    assert row["suggestions"][0]["id"] == str(candidate.id)


def test_upload_saves_only_unique_exact_name_and_reupload_is_idempotent():
    candidate = employee("Anita Rao")
    ambiguous_a = employee("Rohan Shah")
    ambiguous_b = employee("Rohan Shah")
    employees = [candidate, ambiguous_a, ambiguous_b]
    commits = []
    db = SimpleNamespace(scalars=lambda _: SimpleNamespace(all=lambda: employees),
                         commit=lambda: commits.append(True), rollback=lambda: None)
    actor = SimpleNamespace(id=uuid4())
    rows = [("001", " ANITA   RAO "), ("002", "Rohan Shah"), ("003", "Anita Rao")]
    _, saved = save_unique_exact_mappings(db, rows, actor)
    assert saved == 0  # The same person appears under two biometric codes.
    assert candidate.biometric_employee_code is None
    rows = [("001", " ANITA   RAO "), ("002", "Rohan Shah")]
    _, saved = save_unique_exact_mappings(db, rows, actor)
    assert saved == 1
    assert candidate.biometric_employee_code == "001"
    assert len(candidate.biometric_mapping_history) == 1
    assert preview_rows(rows, employees)[0]["status"] == "MAPPED"
    _, saved = save_unique_exact_mappings(db, rows, actor)
    assert saved == 0
    assert len(commits) == 1


def test_saved_code_and_conflicting_names():
    candidate = employee("Anita Rao", "0007A")
    assert preview_rows([("0007A", "Anita Rao")], [candidate])[0]["status"] == "MAPPED"
    assert preview_rows([("0007A", "Someone Else")], [candidate])[0]["status"] == "CONFLICT"
    assert preview_rows([("0007A", "Anita Rao"), ("0007A", "Other Person")], [candidate])[0]["status"] == "CONFLICT"
    assert normalized_name("  ANITA   Rao ") == normalized_name("Anita Rao")


def test_invalid_xlsx_has_specific_error():
    role = SimpleNamespace(role_code="HR", is_active=True, is_deleted=False)
    user = SimpleNamespace(role_assignments=[SimpleNamespace(role=role)])
    upload = UploadFile(file=BytesIO(b"not an xlsx file"), filename="attendance.xlsx")
    with pytest.raises(HTTPException, match="not a valid .xlsx workbook"):
        preview(upload, None, user)


def test_smart_office_report_header_after_title_rows():
    workbook = Workbook()
    sheet = workbook.active
    sheet.append([None, "Daily Detailed Attendance Report"])
    sheet.append([])
    sheet.append([None, None, None, "Employee Code", "Employee   Name"])
    sheet.append([None, None, None, "001", "Anita Rao"])
    content = BytesIO()
    workbook.save(content)
    content.seek(0)
    role = SimpleNamespace(role_code="HR", is_active=True, is_deleted=False)
    user = SimpleNamespace(role_assignments=[SimpleNamespace(role=role)])
    db = SimpleNamespace(scalars=lambda _: SimpleNamespace(all=lambda: []))
    result = preview(UploadFile(file=content, filename="attendance.xlsx"), db, user)
    assert result["data"]["row_count"] == 1
    assert result["data"]["employees"][0]["biometric_employee_code"] == "001"


def test_excel_upload_maps_active_first_last_names_and_persists_attendance():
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
            AttendancePunch.__table__,
            DailyAttendance.__table__,
            WorkSession.__table__,
            LeavePolicy.__table__,
            LeaveRequestRecord.__table__,
        ],
    )
    with Session(engine, expire_on_commit=False) as db:
        hr_user = User(
            email="hr@evolvus.test",
            first_name="HR",
            last_name="Admin",
            account_status="ACTIVE",
            is_active=True,
        )
        db.add(hr_user)
        db.flush()

        hr_role = Role(
            role_code="HR",
            role_name="HR",
            permissions=["Employee Attendance"],
            is_active=True,
            is_deleted=False,
        )
        db.add(hr_role)
        db.flush()
        global_perm = Permission(
            permission_code="employees.manage.global",
            permission_name="Manage all employees",
            module_name="employees",
            is_active=True,
            is_deleted=False,
        )
        db.add(global_perm)
        db.flush()
        db.add(UserRole(user_id=hr_user.id, role_id=hr_role.id))
        db.add(RolePermission(role_id=hr_role.id, permission_id=global_perm.id))
        db.flush()

        active_emp = EmployeeEmploymentDetails(
            employee_code="EI-001",
            first_name="Anita",
            last_name="Rao",
            department_name="Engineering",
            designation="Engineer",
            personal_email="anita@evolvus.test",
            joining_date=date(2024, 1, 1),
            employment_start_date=date(2024, 1, 1),
            created_by_user_id=hr_user.id,
            employment_status="ACTIVE",
            profile_status="APPROVED",
            onboarding_status="APPROVED",
        )
        inactive_emp = EmployeeEmploymentDetails(
            employee_code="EI-002",
            first_name="Vikram",
            last_name="Sen",
            department_name="Engineering",
            designation="Engineer",
            personal_email="vikram@evolvus.test",
            joining_date=date(2024, 1, 1),
            employment_start_date=date(2024, 1, 1),
            created_by_user_id=hr_user.id,
            employment_status="INACTIVE",
            profile_status="APPROVED",
            onboarding_status="APPROVED",
        )
        db.add_all([active_emp, inactive_emp])
        leave_policy = LeavePolicy(
            financial_year_start=date(2026, 1, 1),
            financial_year_end=date(2026, 12, 31),
            effective_date=date(2026, 1, 1),
            active=True,
            leave_types=["CL"],
        )
        db.commit()
        db.add(leave_policy)
        db.flush()
        db.add(
            LeaveRequestRecord(
                employee_id=active_emp.id,
                policy_id=leave_policy.id,
                leave_type="CL",
                from_date=date(2026, 11, 23),
                to_date=date(2026, 11, 23),
                days=Decimal("1"),
                half_day=False,
                reason="Approved test leave",
                status="APPROVED",
            )
        )
        db.commit()

        # Reload actor with role_assignments populated
        actor = db.scalar(select(User).where(User.id == hr_user.id))

        wb = Workbook()
        ws = wb.active
        ws.append(["Employee Code", "First Name", "Last Name", "Date", "In Time", "Out Time", "Status"])
        ws.append(["BIO-101", "Anita", "Rao", "2026-11-23", "09:15", "18:05", "Present"])
        ws.append(["BIO-101", "Anita", "Rao", "2026-11-24", "09:30", "13:30", "Half Day"])
        ws.append(["BIO-999", "Vikram", "Sen", "2026-11-23", "09:00", "18:00", "Present"])
        buf = BytesIO()
        wb.save(buf)
        buf.seek(0)

        upload = UploadFile(file=buf, filename="smart_office.xlsx")
        res = preview(upload, db, actor)
        data = res["data"]

        assert data["auto_mapped_count"] == 1
        assert data["imported_attendance_count"] == 2
        assert data["punches_created"] == 4
        assert data["skipped_inactive"] == 1

        db.refresh(active_emp)
        db.refresh(inactive_emp)
        assert active_emp.biometric_employee_code == "BIO-101"
        assert inactive_emp.biometric_employee_code is None

        daily_rows = db.scalars(
            select(DailyAttendance).where(DailyAttendance.employee_id == active_emp.id)
        ).all()
        assert {(r.work_date.isoformat(), r.status) for r in daily_rows} == {
            ("2026-11-23", "on_leave"),
            ("2026-11-24", "half_day"),
        }

        # Re-importing the exact same file does not duplicate punches or attendance
        buf.seek(0)
        reimport = import_attendance_excel(
            UploadFile(file=buf, filename="smart_office.xlsx"), db, actor
        )
        assert reimport["data"]["punches_created"] == 0

        # Weekly API returns the saved attendance for the active employee (and excludes inactive)
        weekly = weekly_attendance(db, actor, week_start=date(2026, 11, 23))
        emps = weekly["data"]["employees"]
        assert len(emps) == 1
        assert emps[0]["biometric_employee_code"] == "BIO-101"
        assert emps[0]["days"] == {"2026-11-23": "on_leave", "2026-11-24": "half_day"}

        # Direct Excel import without Employee Code: matches active names, rejects unmatched/inactive into unmatched_names
        wb2 = Workbook()
        ws2 = wb2.active
        ws2.append(["Employee Name", "Date", "In Time", "Out Time", "Status"])
        ws2.append(["Anita Rao", "2026-11-25", "09:10 AM", "06:15 PM", "Present"])
        ws2.append(["Vikram Sen", "2026-11-25", "09:00", "18:00", "Present"])
        ws2.append(["Unknown Person", "2026-11-25", "09:00", "18:00", "Present"])
        buf2 = BytesIO()
        wb2.save(buf2)
        buf2.seek(0)

        direct_res = import_attendance_excel(
            UploadFile(file=buf2, filename="direct.xlsx"), db, actor
        )
        direct_data = direct_res["data"]
        assert direct_data["imported_count"] == 1
        assert direct_data["punches_created"] == 2
        assert direct_data["matched_names"] == ["Anita Rao"]
        assert direct_data["unmatched_names"] == ["Vikram Sen", "Unknown Person"]
        assert direct_data["dates"] == ["2026-11-25"]

        # Missing Date column raises 422
        wb_no_date = Workbook()
        ws_no_date = wb_no_date.active
        ws_no_date.append(["Employee Name", "Status"])
        ws_no_date.append(["Anita Rao", "Present"])
        buf_no_date = BytesIO()
        wb_no_date.save(buf_no_date)
        buf_no_date.seek(0)
        with pytest.raises(HTTPException, match="Missing date column"):
            import_attendance_excel(
                UploadFile(file=buf_no_date, filename="no_date.xlsx"), db, actor
            )

        # Invalid Date cell raises 422
        wb_bad_date = Workbook()
        ws_bad_date = wb_bad_date.active
        ws_bad_date.append(["Employee Name", "Date", "Status"])
        ws_bad_date.append(["Anita Rao", "99-99-2026", "Present"])
        buf_bad_date = BytesIO()
        wb_bad_date.save(buf_bad_date)
        buf_bad_date.seek(0)
        with pytest.raises(HTTPException, match="Invalid date"):
            import_attendance_excel(
                UploadFile(file=buf_bad_date, filename="bad_date.xlsx"), db, actor
            )

        # Link Anita's employee row to an employee User account and verify /attendance/my returns ONLY her attendance
        anita_user = User(
            email="anita@evolvus.test",
            first_name="Anita",
            last_name="Rao",
            account_status="ACTIVE",
            is_active=True,
        )
        other_emp = EmployeeEmploymentDetails(
            employee_code="EI-003",
            first_name="Priya",
            last_name="Nair",
            department_name="Engineering",
            designation="Engineer",
            personal_email="priya@evolvus.test",
            joining_date=date(2024, 1, 1),
            employment_start_date=date(2024, 1, 1),
            created_by_user_id=hr_user.id,
            employment_status="ACTIVE",
            profile_status="APPROVED",
            onboarding_status="APPROVED",
        )
        db.add_all([anita_user, other_emp])
        db.flush()
        active_emp.user_id = anita_user.id
        db.flush()

        # Import attendance for both Anita and Priya on 2026-11-26
        wb3 = Workbook()
        ws3 = wb3.active
        ws3.append(["Employee Name", "Date", "In Time", "Out Time", "Duration", "Status"])
        ws3.append(["Anita Rao", "2026-11-26", "09:00 AM", "06:00 PM", "8h 00m", "Present"])
        ws3.append(["Priya Nair", "2026-11-26", "10:00 AM", "07:00 PM", "8h 00m", "Present"])
        buf3 = BytesIO()
        wb3.save(buf3)
        buf3.seek(0)
        import_attendance_excel(UploadFile(file=buf3, filename="both.xlsx"), db, actor)

        my_res = my_attendance(db, anita_user, month="2026-11")
        my_data = my_res["data"]
        assert my_data["has_employee_profile"] is True
        assert my_data["employee"]["id"] == str(active_emp.id)
        assert my_data["employee"]["name"] == "Anita Rao"
        assert "2026-11-26" in my_data["days"]
        day26 = my_data["days"]["2026-11-26"]
        assert day26["in_time"] == "09:00:00 AM"
        assert day26["out_time"] == "06:00:00 PM"
        assert day26["worked_time"] == "08h 00m 00s"
        assert day26["idle_time"] == "01h 00m 00s"
        assert day26["status"] == "present"

        # Test Actual In Time / Actual Out Time / Idle Time + camelCase/float times
        wb4 = Workbook()
        ws4 = wb4.active
        ws4.append(["Employee Name", "Date", "Actual In Time", "Actual Out Time", "Idle Time", "Status"])
        ws4.append(["Anita Rao", "2026-11-27", "09:30 AM", "06:30 PM", "00h 45m", "Present"])
        ws4.append(["Anita Rao", "2026-11-28", 0.375, 0.75, "00:30", "Present"])
        buf4 = BytesIO()
        wb4.save(buf4)
        buf4.seek(0)
        imp4 = import_attendance_excel(UploadFile(file=buf4, filename="timings.xlsx"), db, actor)
        assert imp4["data"]["imported_count"] == 2

        my_res2 = my_attendance(db, anita_user, month="2026-11")
        day27 = my_res2["data"]["days"]["2026-11-27"]
        assert day27["in_time"] == "09:30:00 AM"
        assert day27["out_time"] == "06:30:00 PM"
        assert day27["idle_time"] == "00h 45m 00s"
        assert day27["worked_time"] == "08h 15m 00s"
        day28 = my_res2["data"]["days"]["2026-11-28"]
        assert day28["in_time"] == "09:00:00 AM"
        assert day28["out_time"] == "06:00:00 PM"
        assert day28["idle_time"] == "00h 30m 00s"
        assert day28["worked_time"] == "08h 30m 00s"

        # Test SmartOffice dotted/camelCase headers (E. Code, A. InTime, A. OutTime, Work Dur.) + exact seconds
        wb5 = Workbook()
        ws5 = wb5.active
        ws5.append(["E. Code", "Employee Name", "Date", "A. InTime", "A. OutTime", "Work Dur.", "Status"])
        ws5.append(["BIO-101", "Anita Rao", "2026-11-29", "09:45", "18:45", "08:15", "Present"])
        ws5.append(["BIO-101", "Anita Rao", "2026-11-30", "09:15:32 AM", "06:20:47 PM", "09:05:15", "Present"])
        buf5 = BytesIO()
        wb5.save(buf5)
        buf5.seek(0)
        imp5 = import_attendance_excel(UploadFile(file=buf5, filename="essl.xlsx"), db, actor)
        assert imp5["data"]["imported_count"] == 2
        my_res3 = my_attendance(db, anita_user, month="2026-11")
        day29 = my_res3["data"]["days"]["2026-11-29"]
        assert day29["in_time"] == "09:45:00 AM"
        assert day29["out_time"] == "06:45:00 PM"
        assert day29["worked_time"] == "08h 15m 00s"
        assert day29["idle_time"] == "00h 45m 00s"
        day30_sec = my_res3["data"]["days"]["2026-11-30"]
        assert day30_sec["in_time"] == "09:15:32 AM"
        assert day30_sec["out_time"] == "06:20:47 PM"
        assert day30_sec["worked_seconds"] == 32715
        assert day30_sec["worked_time"] == "09h 05m 15s"
        assert day30_sec["idle_time"] == "00h 00m 00s"

        # Public static upload endpoint works without an authenticated user
        wb6 = Workbook()
        ws6 = wb6.active
        ws6.append(["Employee Name", "Date", "In Time", "Out Time", "Status"])
        ws6.append(["Anita Rao", "2026-11-30", "09:05 AM", "06:10 PM", "Present"])
        buf6 = BytesIO()
        wb6.save(buf6)
        buf6.seek(0)
        pub_res = public_import_attendance_excel(
            UploadFile(file=buf6, filename="public.xlsx"), db
        )
        assert pub_res["data"]["imported_count"] == 1
        assert pub_res["data"]["matched_names"] == ["Anita Rao"]
        assert my_attendance(db, anita_user, month="2026-11")["data"]["days"]["2026-11-30"]["in_time"] == "09:05:00 AM"

        # User without employee profile gets empty payload
        no_emp_user = User(
            email="outsider@evolvus.test",
            first_name="System",
            last_name="Admin",
            account_status="ACTIVE",
            is_active=True,
        )
        db.add(no_emp_user)
        db.flush()
        empty_res = my_attendance(db, no_emp_user, month="2026-11")
        assert empty_res["data"]["has_employee_profile"] is False
        assert empty_res["data"]["days"] == {}
    engine.dispose()


def test_attendance_upload_reminder_recipients_and_daily_dedup(monkeypatch):
    from cryptography.fernet import Fernet
    from pydantic import SecretStr
    from app.models.hrms import EmailDispatchOutbox
    from app.services import attendance_reminder_service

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
            UserRole.__table__,
            EmailDispatchOutbox.__table__,
        ],
    )
    with Session(engine, expire_on_commit=False) as db:
        hr_user = User(
            email="hr.team@evolvus.test",
            first_name="HR",
            last_name="Team",
            account_status="ACTIVE",
            is_active=True,
        )
        emp_user = User(
            email="dev@evolvus.test",
            first_name="Dev",
            last_name="User",
            account_status="ACTIVE",
            is_active=True,
        )
        hr_role = Role(role_code="HR", role_name="HR", is_active=True, is_deleted=False)
        emp_role = Role(role_code="EMPLOYEE", role_name="Employee", is_active=True, is_deleted=False)
        db.add_all([hr_user, emp_user, hr_role, emp_role])
        db.flush()
        db.add_all([UserRole(user_id=hr_user.id, role_id=hr_role.id), UserRole(user_id=emp_user.id, role_id=emp_role.id)])
        db.commit()

        fake_settings = SimpleNamespace(
            attendance_reminder_enabled=True,
            attendance_reminder_emails="HR.Team@evolvus.test, hr.backup@evolvus.test",
            attendance_reminder_email_list=["HR.Team@evolvus.test", "hr.backup@evolvus.test"],
            attendance_reminder_hour=10,
            attendance_reminder_minute=0,
            attendance_reminder_timezone="Asia/Kolkata",
            frontend_attendance_upload_url="http://localhost:4200/upload-attendance",
            pii_encryption_key=SecretStr(Fernet.generate_key().decode()),
        )
        monkeypatch.setattr(attendance_reminder_service, "get_settings", lambda: fake_settings)
        from app.services import email_dispatch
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
        sent_calls = []
        monkeypatch.setattr(
            email_dispatch,
            "send_email",
            lambda **kwargs: sent_calls.append(kwargs) or True,
        )

        recips = resolve_attendance_reminder_recipients(db)
        assert recips["hr_role_emails"] == ["hr.team@evolvus.test"]
        assert recips["all_recipients"] == ["hr.team@evolvus.test", "hr.backup@evolvus.test"]

        info = get_reminder_schedule_info(db)
        assert info["schedule_label"] == "Daily at 10:00 AM (Asia/Kolkata)"
        assert info["upload_url"] == "http://localhost:4200/upload-attendance"

        first = send_daily_attendance_upload_reminders(db, force=False)
        assert first["sent_count"] == 2
        assert first["skipped_count"] == 0
        assert sent_calls[0]["template_key"] == "ATTENDANCE_UPLOAD_REMINDER"
        assert sent_calls[0]["variables"]["upload_link"] == "http://localhost:4200/upload-attendance"
        assert "schedule_label" in sent_calls[0]["variables"]
        assert "reminder_date" in sent_calls[0]["variables"]

        # Second scheduled run on the same day skips already-notified recipients
        second = send_daily_attendance_upload_reminders(db, force=False)
        assert second["sent_count"] == 0
        assert second["skipped_count"] == 2
    engine.dispose()


def test_excel_upload_records_upload_tracking_log():
    from io import BytesIO
    from fastapi import UploadFile
    from openpyxl import Workbook
    from app.api.v1.endpoints.attendance import import_attendance_excel
    from app.models.attendance import AttendancePunch, AttendanceUploadLog, DailyAttendance, WorkSession
    from app.services.attendance_reminder_service import get_upload_history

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
            AttendancePunch.__table__,
            DailyAttendance.__table__,
            WorkSession.__table__,
            AttendanceUploadLog.__table__,
            LeaveRequestRecord.__table__,
        ],
    )
    with Session(engine, expire_on_commit=False) as db:
        actor = User(
            email="hr.admin@evolvus.test",
            first_name="HR",
            last_name="Admin",
            account_status="ACTIVE",
            is_active=True,
        )
        db.add(actor)
        db.flush()
        hr_role = Role(
            role_code="HR",
            role_name="HR",
            permissions=["Employee Attendance"],
            is_active=True,
            is_deleted=False,
        )
        global_perm = Permission(
            permission_code="employees.manage.global",
            permission_name="Manage all employees",
            module_name="employees",
            is_active=True,
            is_deleted=False,
        )
        db.add_all([hr_role, global_perm])
        db.flush()
        db.add_all(
            [
                UserRole(user_id=actor.id, role_id=hr_role.id),
                RolePermission(role_id=hr_role.id, permission_id=global_perm.id),
            ]
        )
        db.flush()
        emp1 = EmployeeEmploymentDetails(
            employee_code="EVL201",
            first_name="Neha",
            last_name="Verma",
            department_name="Engineering",
            designation="Developer",
            personal_email="neha@evolvus.test",
            joining_date=date(2025, 1, 1),
            employment_start_date=date(2025, 1, 1),
            created_by_user_id=actor.id,
            employment_status="ACTIVE",
            profile_status="APPROVED",
            onboarding_status="APPROVED",
        )
        emp2 = EmployeeEmploymentDetails(
            employee_code="EVL202",
            first_name="Arjun",
            last_name="Nair",
            department_name="Engineering",
            designation="QA",
            personal_email="arjun@evolvus.test",
            joining_date=date(2025, 1, 1),
            employment_start_date=date(2025, 1, 1),
            created_by_user_id=actor.id,
            employment_status="ACTIVE",
            profile_status="APPROVED",
            onboarding_status="APPROVED",
        )
        emp3 = EmployeeEmploymentDetails(
            employee_code="EVL203",
            first_name="Kiran",
            last_name="Patel",
            department_name="HR",
            designation="Executive",
            personal_email="kiran@evolvus.test",
            joining_date=date(2025, 1, 1),
            employment_start_date=date(2025, 1, 1),
            created_by_user_id=actor.id,
            employment_status="ACTIVE",
            profile_status="APPROVED",
            onboarding_status="APPROVED",
        )
        db.add_all([emp1, emp2, emp3])
        db.commit()

        wb = Workbook()
        ws = wb.active
        ws.append(["Employee Name", "Date", "In Time", "Out Time", "Status"])
        ws.append(["Neha Verma", "2026-12-07", "09:15 AM", "06:15 PM", "Present"])
        ws.append(["Arjun Nair", "2026-12-07", "09:30 AM", "06:30 PM", "Present"])
        ws.append(["Kiran Patel", "2026-12-07", "09:30 AM", "01:30 PM", "Half Day"])
        buf = BytesIO()
        wb.save(buf)
        buf.seek(0)

        res = import_attendance_excel(
            UploadFile(file=buf, filename="dec_07_biometric.xlsx"),
            db,
            actor,
        )
        assert res["data"]["imported_count"] == 3
        assert res["data"]["total_employees_present"] == 2
        assert res["data"]["file_name"] == "dec_07_biometric.xlsx"
        assert res["data"]["upload_log_id"] is not None

        logs = db.scalars(select(AttendanceUploadLog)).all()
        assert len(logs) == 1
        assert logs[0].file_name == "dec_07_biometric.xlsx"
        assert logs[0].total_employees_present == 2
        assert logs[0].attendance_date == date(2026, 12, 7)
        assert logs[0].uploaded_at is not None

        history = get_upload_history(db)
        assert len(history) == 1
        assert history[0]["file_name"] == "dec_07_biometric.xlsx"
        assert history[0]["total_employees_present"] == 2
        assert history[0]["attendance_date"] == "2026-12-07"
        assert history[0]["uploaded_by_name"] == "HR Admin"
    engine.dispose()


def test_pending_attendance_upload_reminder_every_two_days(monkeypatch):
    from datetime import datetime
    from uuid import uuid4
    from cryptography.fernet import Fernet
    from pydantic import SecretStr
    from app.models.attendance import AttendanceUploadLog, DailyAttendance
    from app.models.hrms import EmailDispatchOutbox
    from app.services import attendance_reminder_service, email_dispatch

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
            UserRole.__table__,
            EmployeeEmploymentDetails.__table__,
            EmailDispatchOutbox.__table__,
            DailyAttendance.__table__,
            AttendanceUploadLog.__table__,
        ],
    )
    with Session(engine, expire_on_commit=False) as db:
        hr_user = User(
            email="hr.lead@evolvus.test",
            first_name="HR",
            last_name="Lead",
            account_status="ACTIVE",
            is_active=True,
        )
        hr_role = Role(role_code="HR", role_name="HR", is_active=True, is_deleted=False)
        db.add_all([hr_user, hr_role])
        db.flush()
        db.add(UserRole(user_id=hr_user.id, role_id=hr_role.id))

        # Only Saturday 2026-12-05 was uploaded; Sunday 2026-12-06 is week off; Monday 2026-12-07 is pending!
        db.add(
            AttendanceUploadLog(
                batch_id=uuid4(),
                file_name="dec_05_sheet.xlsx",
                total_employees_present=10,
                attendance_date=date(2026, 12, 5),
                attendance_dates=["2026-12-05"],
            )
        )
        db.commit()

        fake_settings = SimpleNamespace(
            pii_encryption_key=SecretStr(Fernet.generate_key().decode()),
            attendance_reminder_enabled=True,
            attendance_reminder_emails="",
            attendance_reminder_email_list=[],
            attendance_reminder_hour=10,
            attendance_reminder_minute=0,
            attendance_reminder_timezone="Asia/Kolkata",
            attendance_pending_reminder_enabled=True,
            attendance_pending_reminder_interval_days=2,
            attendance_pending_reminder_lookback_days=3,
            frontend_attendance_upload_url="http://localhost:4200/upload-attendance",
            email_service_base_url="http://127.0.0.1:8001",
            email_service_api_key=SecretStr("test-key"),
            email_service_timeout_seconds=5,
            smtp_from_email="noreply@evolvus.test",
        )
        monkeypatch.setattr(attendance_reminder_service, "get_settings", lambda: fake_settings)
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
        sent_calls = []
        monkeypatch.setattr(
            email_dispatch,
            "send_email",
            lambda **kwargs: sent_calls.append(kwargs) or True,
        )

        # Day 1 (Tue 2026-12-08): Mon 2026-12-07 is pending -> sends email
        tz = attendance_reminder_service.get_reminder_timezone()
        day1 = attendance_reminder_service.send_pending_attendance_upload_reminders(
            db, force=False, as_of_date=date(2026, 12, 8)
        )
        assert day1["status"] == "dispatched"
        assert day1["sent_count"] == 1
        assert day1["pending_dates"] == ["2026-12-07"]
        assert sent_calls[0]["template_key"] == "ATTENDANCE_PENDING_UPLOAD_REMINDER"
        assert sent_calls[0]["variables"]["pending_count"] == "1"
        assert "07 Dec 2026" in sent_calls[0]["variables"]["pending_dates_display"]
        assert sent_calls[0]["variables"]["cadence_label"] == "Every 2 days when upload is pending"

        # Align outbox created_at to 2026-12-08 10:00 IST for deterministic 2-day cooldown checks
        outbox_row = db.scalar(
            select(EmailDispatchOutbox).where(
                EmailDispatchOutbox.entity_type == "ATTENDANCE_PENDING_UPLOAD_REMINDER"
            )
        )
        outbox_row.created_at = datetime(2026, 12, 8, 10, 0, tzinfo=tz)
        db.commit()

        # Day 2 (Wed 2026-12-09): within 2-day window -> skipped!
        day2 = attendance_reminder_service.send_pending_attendance_upload_reminders(
            db, force=False, as_of_date=date(2026, 12, 9)
        )
        assert day2["status"] == "cooldown_skipped"
        assert day2["sent_count"] == 0
        assert day2["skipped_count"] == 1

        # Day 3 (Thu 2026-12-10): 2 days after Day 1 -> sends reminder again!
        day3 = attendance_reminder_service.send_pending_attendance_upload_reminders(
            db, force=False, as_of_date=date(2026, 12, 10)
        )
        assert day3["status"] == "dispatched"
        assert day3["sent_count"] == 1

        # Once HR uploads the missing dates (Dec 07, 08, 09), status is up_to_date and no mail is sent
        for uploaded_day in (date(2026, 12, 7), date(2026, 12, 8), date(2026, 12, 9)):
            db.add(
                AttendanceUploadLog(
                    batch_id=uuid4(),
                    file_name=f"{uploaded_day.isoformat()}.xlsx",
                    total_employees_present=12,
                    attendance_date=uploaded_day,
                    attendance_dates=[uploaded_day.isoformat()],
                )
            )
        db.commit()

        resolved = attendance_reminder_service.send_pending_attendance_upload_reminders(
            db, force=False, as_of_date=date(2026, 12, 10)
        )
        assert resolved["status"] == "up_to_date"
        assert resolved["sent_count"] == 0
    engine.dispose()
