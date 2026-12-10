from datetime import UTC, date, datetime, timedelta
from io import BytesIO
from types import SimpleNamespace

from cryptography.fernet import Fernet
from fastapi import HTTPException, UploadFile
from openpyxl import Workbook
from pydantic import SecretStr
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.v1.endpoints import attendance as attendance_endpoint
from app.api.v1.endpoints.attendance import (
    employee_monthly_attendance,
    import_attendance_excel,
    my_attendance,
    weekly_attendance,
)
from app.api.v1.endpoints.work_sessions import (
    SendOtpRequest,
    VerifyOtpRequest,
    current_work_session,
    send_session_otp,
    verify_session_otp,
    work_session_history,
)
from app.database.base import Base
from app.models.attendance import AttendancePunch, DailyAttendance, WorkSession, WorkSessionOtp
from app.models.hrms import (
    EmailDispatchOutbox,
    EmployeeEmploymentDetails,
    Permission,
    Role,
    RolePermission,
    User,
    UserRole,
)
from app.models.leave import LeavePolicy, LeaveRequestRecord
from app.services import email_dispatch, work_session_service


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
            EmailDispatchOutbox.__table__,
            AttendancePunch.__table__,
            DailyAttendance.__table__,
            WorkSession.__table__,
            WorkSessionOtp.__table__,
            LeaveRequestRecord.__table__,
            LeavePolicy.__table__,
        ],
    )
    return engine


def test_work_session_otp_lifecycle_history_and_half_day_biometric_merge(monkeypatch):
    engine = _setup_db()
    with Session(engine, expire_on_commit=False) as db:
        hr_user = User(
            email="hr@evolvus.test",
            first_name="HR",
            last_name="Admin",
            account_status="ACTIVE",
            is_active=True,
        )
        emp_user = User(
            email="anita.rao@evolvus.test",
            first_name="Anita",
            last_name="Rao",
            account_status="ACTIVE",
            is_active=True,
        )
        db.add_all([hr_user, emp_user])
        db.flush()

        hr_role = Role(role_code="HR", role_name="HR", is_active=True, is_deleted=False)
        perm = Permission(
            permission_code="employees.manage.global",
            permission_name="Manage all employees",
            module_name="employees",
            is_active=True,
            is_deleted=False,
        )
        db.add_all([hr_role, perm])
        db.flush()
        db.add_all(
            [
                UserRole(user_id=hr_user.id, role_id=hr_role.id),
                RolePermission(role_id=hr_role.id, permission_id=perm.id),
            ]
        )
        db.flush()

        anita = EmployeeEmploymentDetails(
            user_id=emp_user.id,
            employee_code="EI-010",
            first_name="Anita",
            last_name="Rao",
            department_name="Engineering",
            designation="Engineer",
            personal_email="anita.rao@evolvus.test",
            joining_date=date(2024, 1, 1),
            employment_start_date=date(2024, 1, 1),
            created_by_user_id=hr_user.id,
            employment_status="ACTIVE",
            profile_status="APPROVED",
            onboarding_status="APPROVED",
        )
        db.add(anita)
        db.commit()

        actor = db.scalar(select(User).where(User.id == hr_user.id))

        fake_settings = SimpleNamespace(
            jwt_secret_key=SecretStr("unit-test-secret-key-for-otp-hashing-123456"),
            secret_key=SecretStr("unit-test-secret-key"),
            pii_encryption_key=SecretStr(Fernet.generate_key().decode()),
            attendance_reminder_timezone="Asia/Kolkata",
        )
        monkeypatch.setattr(work_session_service, "get_settings", lambda: fake_settings)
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

        # 1. Send Start OTP and verify email template payload
        otp_res = send_session_otp(
            SendOtpRequest(mode="start", location="Work from Home"),
            db,
            emp_user,
        )
        assert otp_res["data"]["sent_to"] == "anita.rao@evolvus.test"
        assert sent_emails[-1]["template_key"] == "WORK_SESSION_OTP"
        assert sent_emails[-1]["recipient"] == "anita.rao@evolvus.test"
        start_code = sent_emails[-1]["variables"]["otp_code"]
        assert len(start_code) == 6
        assert sent_emails[-1]["variables"]["work_location"] == "Work from Home"

        # 2. Invalid OTP fails cleanly
        wrong_code = "000000" if start_code != "000000" else "111111"
        with pytest.raises(HTTPException, match="Invalid verification code"):
            verify_session_otp(
                VerifyOtpRequest(mode="start", otp=wrong_code, location="Work from Home"),
                db,
                emp_user,
            )

        # 3. Valid OTP starts the session
        start_res = verify_session_otp(
            VerifyOtpRequest(mode="start", otp=start_code, location="Work from Home"),
            db,
            emp_user,
        )
        assert start_res["data"]["is_running"] is True
        assert start_res["data"]["active_session"]["location"] == "Work from Home"

        cur_res = current_work_session(db, emp_user)
        assert cur_res["data"]["is_running"] is True

        # Adjust session start time back 4h 15m and work_date to 2026-12-08 to simulate afternoon half-day session
        running_row = db.scalar(
            select(WorkSession).where(
                WorkSession.user_id == emp_user.id,
                WorkSession.status == "Running",
            )
        )
        tz = work_session_service.get_reminder_timezone()
        running_row.work_date = date(2026, 12, 8)
        running_row.started_at = datetime(2026, 12, 8, 14, 0, tzinfo=tz)
        db.commit()

        # 4. Monkeypatch datetime.now inside work_session_service to 2026-12-08 18:15 IST before Stop OTP
        class FixedDateTime(datetime):
            @classmethod
            def now(cls, tzinfo=None):
                base = datetime(2026, 12, 8, 18, 15, tzinfo=tz)
                if tzinfo is None:
                    return base.replace(tzinfo=None)
                return base.astimezone(tzinfo)

        monkeypatch.setattr(work_session_service, "datetime", FixedDateTime)

        # Stop OTP -> Verify Stop -> closes session
        stop_otp_res = send_session_otp(SendOtpRequest(mode="stop"), db, emp_user)
        assert stop_otp_res["data"]["mode"] == "stop"
        stop_code = sent_emails[-1]["variables"]["otp_code"]

        stop_res = verify_session_otp(
            VerifyOtpRequest(mode="stop", otp=stop_code),
            db,
            emp_user,
        )
        assert stop_res["data"]["is_running"] is False
        assert stop_res["data"]["session"]["status"] == "Completed"
        assert stop_res["data"]["session"]["duration"] == "04h 15m 00s"

        hist = work_session_history(db, emp_user)
        assert len(hist["data"]) == 1
        assert hist["data"][0]["status"] == "Completed"
        assert hist["data"][0]["startTime"] == "02:00:00 PM"
        assert hist["data"][0]["endTime"] == "06:15:00 PM"

        # Before biometric punch: attendance is half_day (255 mins = 04h 15m)
        daily_before = db.scalar(
            select(DailyAttendance).where(
                DailyAttendance.employee_id == anita.id,
                DailyAttendance.work_date == date(2026, 12, 8),
            )
        )
        assert daily_before.status == "half_day"
        assert daily_before.source == "work_session"
        assert daily_before.worked_minutes == 255

        # 5. Now upload a half-day biometric punch from Excel for morning (09:00 AM - 01:00 PM = 240 mins)
        wb = Workbook()
        ws = wb.active
        ws.append(["Employee Name", "Date", "In Time", "Out Time", "Status"])
        ws.append(["Anita Rao", "2026-12-08", "09:00 AM", "01:00 PM", "Half Day"])
        buf = BytesIO()
        wb.save(buf)
        buf.seek(0)
        import_attendance_excel(UploadFile(file=buf, filename="halfday_biometric.xlsx"), db, actor)

        # Merged result: 09:00 AM - 06:15 PM, 495 mins (08h 15m), Idle 01h 00m, Present, Combined!
        my_res = my_attendance(db, emp_user, month="2026-12")
        day8 = my_res["data"]["days"]["2026-12-08"]
        assert day8["status"] == "present"
        assert day8["source"] == "combined"
        assert day8["in_time"] == "09:00:00 AM"
        assert day8["out_time"] == "06:15:00 PM"
        assert day8["worked_time"] == "08h 15m 00s"
        assert day8["idle_time"] == "01h 00m 00s"

        weekly = weekly_attendance(db, actor, week_start=date(2026, 12, 7))
        assert weekly["data"]["employees"][0]["days"]["2026-12-08"] == "present"
    engine.dispose()


def test_employee_monthly_attendance_endpoint_month_filter_and_scope():
    from uuid import uuid4

    engine = _setup_db()
    with Session(engine, expire_on_commit=False) as db:
        hr_user = User(
            email="hr@evolvus.test",
            first_name="HR",
            last_name="Admin",
            account_status="ACTIVE",
            is_active=True,
        )
        scoped_user = User(
            email="viewer@evolvus.test",
            first_name="Self",
            last_name="Viewer",
            account_status="ACTIVE",
            is_active=True,
        )
        db.add_all([hr_user, scoped_user])
        db.flush()

        hr_role = Role(role_code="HR", role_name="HR", is_active=True, is_deleted=False)
        perm_global = Permission(
            permission_code="employees.manage.global",
            permission_name="Manage all employees",
            module_name="employees",
            is_active=True,
            is_deleted=False,
        )
        self_role = Role(role_code="EMP", role_name="Employee", is_active=True, is_deleted=False)
        perm_self = Permission(
            permission_code="employees.view.self",
            permission_name="View self",
            module_name="employees",
            is_active=True,
            is_deleted=False,
        )
        db.add_all([hr_role, perm_global, self_role, perm_self])
        db.flush()
        db.add_all(
            [
                UserRole(user_id=hr_user.id, role_id=hr_role.id),
                RolePermission(role_id=hr_role.id, permission_id=perm_global.id),
                UserRole(user_id=scoped_user.id, role_id=self_role.id),
                RolePermission(role_id=self_role.id, permission_id=perm_self.id),
            ]
        )
        db.flush()

        anita = EmployeeEmploymentDetails(
            employee_code="EVL101",
            first_name="Anita",
            last_name="Rao",
            company_email="anita.rao@evolvus.test",
            personal_email="anita.personal@evolvus.test",
            joining_date=date(2025, 1, 1),
            employment_start_date=date(2025, 1, 1),
            created_by_user_id=hr_user.id,
            employment_status="ACTIVE",
            profile_status="APPROVED",
            onboarding_status="APPROVED",
            department_name="Engineering",
            designation="Software Engineer",
        )
        other_emp = EmployeeEmploymentDetails(
            user_id=scoped_user.id,
            employee_code="EVL102",
            first_name="Self",
            last_name="Viewer",
            company_email="viewer@evolvus.test",
            personal_email="viewer.personal@evolvus.test",
            joining_date=date(2025, 1, 1),
            employment_start_date=date(2025, 1, 1),
            created_by_user_id=hr_user.id,
            employment_status="ACTIVE",
            profile_status="APPROVED",
            onboarding_status="APPROVED",
            department_name="Engineering",
            designation="QA Engineer",
        )
        db.add_all([anita, other_emp])
        db.flush()

        tz = work_session_service.get_reminder_timezone()
        db.add_all(
            [
                DailyAttendance(
                    employee_id=anita.id,
                    work_date=date(2026, 11, 20),
                    first_in=datetime(2026, 11, 20, 9, 30, tzinfo=tz),
                    last_out=datetime(2026, 11, 20, 18, 30, tzinfo=tz),
                    worked_minutes=540,
                    status="present",
                    source="biometric",
                ),
                DailyAttendance(
                    employee_id=anita.id,
                    work_date=date(2026, 12, 3),
                    first_in=datetime(2026, 12, 3, 10, 0, tzinfo=tz),
                    last_out=datetime(2026, 12, 3, 14, 0, tzinfo=tz),
                    worked_minutes=240,
                    status="half_day",
                    source="work_session",
                ),
            ]
        )
        db.commit()

        today = date.today()
        policy_year_start = date(today.year, 1, 1)
        db.add(
            LeavePolicy(
                financial_year_start=policy_year_start,
                financial_year_end=date(today.year, 12, 31),
                version=1,
                effective_date=policy_year_start,
                active=True,
                leave_types=["CL", "PL"],
                cl_annual_entitlement=8,
                settings={"weekly_off_days": ["SATURDAY", "SUNDAY"]},
            )
        )
        db.commit()

        nov = employee_monthly_attendance(anita.id, db, hr_user, month="2026-11")["data"]
        assert nov["weekly_off_days"] == ["SATURDAY", "SUNDAY"]
        assert nov["month"] == "2026-11"
        assert nov["employee"]["name"] == "Anita Rao"
        assert "2026-11-20" in nov["days"]
        assert "2026-12-03" not in nov["days"]
        assert nov["days"]["2026-11-20"]["in_time"] == "09:30:00 AM"
        assert nov["days"]["2026-11-20"]["out_time"] == "06:30:00 PM"
        available_vals = [m["value"] for m in nov["available_months"]]
        assert "2026-11" in available_vals
        assert "2026-12" in available_vals

        dec = employee_monthly_attendance(anita.id, db, hr_user, month="2026-12")["data"]
        assert dec["month"] == "2026-12"
        assert "2026-12-03" in dec["days"]
        assert "2026-11-20" not in dec["days"]
        assert dec["days"]["2026-12-03"]["status"] == "half_day"

        # Unscoped non-HR user cannot view Anita's monthly attendance (403/404)
        with pytest.raises(HTTPException) as exc_info:
            employee_monthly_attendance(anita.id, db, scoped_user, month="2026-12")
        assert exc_info.value.status_code in {403, 404}

        # Non-existent employee id also raises 404
        with pytest.raises(HTTPException) as missing_exc:
            employee_monthly_attendance(uuid4(), db, hr_user, month="2026-12")
        assert missing_exc.value.status_code == 404
    engine.dispose()


def test_work_session_auto_closes_after_nine_hours_same_day_and_request_session_safe(
    monkeypatch,
):
    from app.database.session import RequestSession

    engine = _setup_db()
    with Session(engine, expire_on_commit=False) as seed_db:
        emp_user = User(
            email="rahul.dev@evolvus.test",
            first_name="Rahul",
            last_name="Dev",
            account_status="ACTIVE",
            is_active=True,
        )
        seed_db.add(emp_user)
        seed_db.flush()

        emp = EmployeeEmploymentDetails(
            user_id=emp_user.id,
            employee_code="EI-020",
            first_name="Rahul",
            last_name="Dev",
            department_name="Engineering",
            designation="Engineer",
            personal_email="rahul.dev@evolvus.test",
            joining_date=date(2024, 1, 1),
            employment_start_date=date(2024, 1, 1),
            created_by_user_id=emp_user.id,
            employment_status="ACTIVE",
            profile_status="APPROVED",
            onboarding_status="APPROVED",
        )
        seed_db.add(emp)
        seed_db.flush()

        tz = work_session_service.get_reminder_timezone()
        started_at = datetime(2026, 12, 9, 9, 0, tzinfo=tz)
        seed_db.add(
            WorkSession(
                user_id=emp_user.id,
                employee_id=emp.id,
                work_date=date(2026, 12, 9),
                location="Office",
                started_at=started_at,
                ended_at=None,
                duration_minutes=0,
                status="Running",
            )
        )
        seed_db.commit()
        emp_user_id = emp_user.id
        emp_id = emp.id

    fake_settings = SimpleNamespace(
        jwt_secret_key=SecretStr("unit-test-secret-key-for-otp-hashing-123456"),
        secret_key=SecretStr("unit-test-secret-key"),
        pii_encryption_key=SecretStr(Fernet.generate_key().decode()),
        attendance_reminder_timezone="Asia/Kolkata",
        work_session_auto_close_enabled=True,
        work_session_auto_close_minutes=540,
    )
    monkeypatch.setattr(work_session_service, "get_settings", lambda: fake_settings)
    monkeypatch.setattr(email_dispatch, "get_settings", lambda: fake_settings)

    class FixedNineHourPlusDateTime(datetime):
        @classmethod
        def now(cls, tzinfo=None):
            base = datetime(2026, 12, 9, 18, 25, tzinfo=tz)
            if tzinfo is None:
                return base.replace(tzinfo=None)
            return base.astimezone(tzinfo)

    monkeypatch.setattr(work_session_service, "datetime", FixedNineHourPlusDateTime)

    # 1. Background sweep closes the 09:00 AM session at exact 06:00 PM (9h = 540m) on the same day
    with Session(engine, expire_on_commit=False) as sweep_db:
        closed_count = work_session_service.auto_close_all_expired_sessions(sweep_db)
        assert closed_count == 1
        sess_row = sweep_db.scalar(
            select(WorkSession).where(WorkSession.user_id == emp_user_id)
        )
        assert sess_row.status == "Auto-Closed"
        assert sess_row.duration_minutes == 540
        assert work_session_service.to_app_tz(sess_row.ended_at, tz).hour == 18
        assert work_session_service.to_app_tz(sess_row.ended_at, tz).minute == 0

        daily = sweep_db.scalar(
            select(DailyAttendance).where(
                DailyAttendance.employee_id == emp_id,
                DailyAttendance.work_date == date(2026, 12, 9),
            )
        )
        assert daily is not None
        assert daily.status == "present"
        assert daily.worked_minutes == 540

        # Seed a second expired Running session to verify RequestSession single-commit safety in send_session_otp
        sweep_db.add(
            WorkSession(
                user_id=emp_user_id,
                employee_id=emp_id,
                work_date=date(2026, 12, 9),
                location="Work from Home",
                started_at=datetime(2026, 12, 9, 8, 30, tzinfo=tz),
                ended_at=None,
                duration_minutes=0,
                status="Running",
            )
        )
        sweep_db.commit()

    # 2. RequestSession must commit only once even when send_session_otp auto-closes an expired session
    with RequestSession(engine, expire_on_commit=False) as req_db:
        monkeypatch.setattr(
            email_dispatch,
            "SessionLocal",
            lambda: Session(engine, expire_on_commit=False),
        )
        monkeypatch.setattr(email_dispatch, "send_email", lambda **kwargs: True)
        req_user = req_db.scalar(select(User).where(User.id == emp_user_id))
        otp_res = send_session_otp(
            SendOtpRequest(mode="start", location="Office"),
            req_db,
            req_user,
        )
        assert otp_res["data"]["mode"] == "start"
        assert req_db._commit_performed is True
        closed_sessions = req_db.scalars(
            select(WorkSession).where(
                WorkSession.user_id == emp_user_id,
                WorkSession.status == "Auto-Closed",
            )
        ).all()
        assert len(closed_sessions) == 2

    engine.dispose()


def test_otp_work_session_start_requires_verification_and_shows_live_in_my_attendance(
    monkeypatch,
):
    engine = _setup_db()
    tz = work_session_service.get_reminder_timezone()

    with Session(engine, expire_on_commit=False) as db:
        emp_user = User(
            email="kiran.patel@evolvus.test",
            first_name="Kiran",
            last_name="Patel",
            account_status="ACTIVE",
            is_active=True,
        )
        db.add(emp_user)
        db.flush()

        emp = EmployeeEmploymentDetails(
            user_id=emp_user.id,
            employee_code="EI-030",
            first_name="Kiran",
            last_name="Patel",
            department_name="Engineering",
            designation="Engineer",
            personal_email="kiran.patel@evolvus.test",
            joining_date=date(2024, 1, 1),
            employment_start_date=date(2024, 1, 1),
            created_by_user_id=emp_user.id,
            employment_status="ACTIVE",
            profile_status="APPROVED",
            onboarding_status="APPROVED",
        )
        db.add(emp)
        db.commit()

        fake_settings = SimpleNamespace(
            jwt_secret_key=SecretStr("unit-test-secret-key"),
            secret_key=SecretStr("unit-test-secret-key"),
            pii_encryption_key=SecretStr(Fernet.generate_key().decode()),
            attendance_reminder_timezone="Asia/Kolkata",
            work_session_auto_close_enabled=True,
            work_session_auto_close_minutes=540,
        )
        monkeypatch.setattr(work_session_service, "get_settings", lambda: fake_settings)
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

        current_time = [datetime(2026, 12, 10, 10, 0, 15, tzinfo=tz)]

        class MutableDateTime(datetime):
            @classmethod
            def now(cls, tzinfo=None):
                base = current_time[0]
                if tzinfo is None:
                    return base.replace(tzinfo=None)
                return base.astimezone(tzinfo)

        monkeypatch.setattr(work_session_service, "datetime", MutableDateTime)
        monkeypatch.setattr(attendance_endpoint, "datetime", MutableDateTime)

        # 1. Sending Start OTP must NOT start the counter or write a WorkSession row yet
        send_session_otp(SendOtpRequest(mode="start", location="Office"), db, emp_user)
        assert current_work_session(db, emp_user)["data"]["is_running"] is False
        assert db.scalar(select(WorkSession).where(WorkSession.user_id == emp_user.id)) is None
        start_otp = sent_emails[-1]["variables"]["otp_code"]

        # 2. Verifying Start OTP starts the counter in DB AND shows live in My Attendance
        start_res = verify_session_otp(
            VerifyOtpRequest(mode="start", otp=start_otp, location="Office"),
            db,
            emp_user,
        )
        assert start_res["data"]["is_running"] is True
        assert start_res["data"]["session"]["status"] == "Running"

        ws_row = db.scalar(
            select(WorkSession).where(WorkSession.user_id == emp_user.id)
        )
        assert ws_row is not None
        assert ws_row.status == "Running"
        assert ws_row.employee_id == emp.id

        # Advance 90 minutes while Running -> must appear in My Attendance immediately
        current_time[0] = datetime(2026, 12, 10, 11, 30, 35, tzinfo=tz)
        my_during = my_attendance(db, emp_user, month="2026-12")["data"]
        assert "2026-12-10" in my_during["days"]
        day_running = my_during["days"]["2026-12-10"]
        assert day_running["in_time"] == "10:00:15 AM"
        assert day_running["worked_minutes"] == 90
        assert day_running["worked_seconds"] == 5420
        assert day_running["worked_time"] == "01h 30m 20s"
        assert "Session Running" in day_running["source_note"]

        # 3. Sending Stop OTP must NOT stop the running session until OTP is verified
        current_time[0] = datetime(2026, 12, 10, 14, 30, 45, tzinfo=tz)
        send_session_otp(SendOtpRequest(mode="stop"), db, emp_user)
        assert current_work_session(db, emp_user)["data"]["is_running"] is True
        stop_otp = sent_emails[-1]["variables"]["otp_code"]

        # 4. Verifying Stop OTP completes session in DB -> History + My Attendance updated
        stop_res = verify_session_otp(
            VerifyOtpRequest(mode="stop", otp=stop_otp),
            db,
            emp_user,
        )
        assert stop_res["data"]["is_running"] is False
        assert stop_res["data"]["session"]["status"] == "Completed"
        assert stop_res["data"]["session"]["durationMinutes"] == 270
        assert stop_res["data"]["session"]["durationSeconds"] == 16230

        hist = work_session_history(db, emp_user)["data"]
        assert len(hist) == 1
        assert hist[0]["status"] == "Completed"
        assert hist[0]["duration"] == "04h 30m 30s"

        my_after = my_attendance(db, emp_user, month="2026-12")["data"]
        day_done = my_after["days"]["2026-12-10"]
        assert day_done["status"] == "half_day"
        assert day_done["in_time"] == "10:00:15 AM"
        assert day_done["out_time"] == "02:30:45 PM"
        assert day_done["worked_seconds"] == 16230
        assert day_done["worked_time"] == "04h 30m 30s"

    engine.dispose()
