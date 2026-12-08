from types import SimpleNamespace
from datetime import date
from io import BytesIO
from uuid import uuid4

from fastapi import HTTPException, UploadFile
from openpyxl import Workbook
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.v1.endpoints.attendance import import_attendance_excel, weekly_attendance
from app.api.v1.endpoints.biometric_mapping import (
    normalized_name,
    preview,
    preview_rows,
    save_unique_exact_mappings,
)
from app.database.base import Base
from app.models.attendance import AttendancePunch, DailyAttendance
from app.models.leave import WfhAttendance
from app.models.hrms import (
    EmployeeEmploymentDetails,
    Permission,
    Role,
    RolePermission,
    User,
    UserRole,
)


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
            WfhAttendance.__table__,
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
            ("2026-11-23", "present"),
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
        assert emps[0]["days"] == {"2026-11-23": "present", "2026-11-24": "half_day"}
    engine.dispose()
