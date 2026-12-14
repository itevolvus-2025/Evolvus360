"""Seed repeatable, clearly labeled records for local pagination checks.

Run from ``backend`` with ``.venv/Scripts/python -m app.commands.seed_pagination_data``.
The command only inserts missing records with the ``PAGINATION TEST`` prefix.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.session import SessionLocal
from app.models.attendance import (
    AttendanceCorrectionRequest,
    AttendanceUploadLog,
    DailyAttendance,
    WorkSession,
)
from app.models.hrms import EmployeeEmploymentDetails, Role, User, UserRole
from app.models.leave import EmployeeLeaveBalance, LeavePolicy, LeaveRequestRecord
from app.models.project import Project, ProjectManager, ProjectMember

COUNT = 100
PREFIX = "PAGINATION TEST"


def stable_id(kind: str, index: int) -> UUID:
    return uuid5(NAMESPACE_URL, f"evolvus360:{PREFIX}:{kind}:{index}")


def seed(db: Session) -> dict[str, int]:
    admin = db.scalar(
        select(User)
        .join(User.role_assignments)
        .join(Role)
        .where(Role.role_code == "SUPER_ADMIN", User.deleted_at.is_(None))
        .limit(1)
    )
    if admin is None:
        raise RuntimeError("No existing SUPER_ADMIN user found; no fixtures were inserted.")

    employee_role = db.scalar(
        select(Role).where(
            Role.role_code == "EMPLOYEE",
            Role.is_active.is_(True),
            Role.is_deleted.is_(False),
        )
    )
    if employee_role is None:
        raise RuntimeError("Active EMPLOYEE role not found; no fixtures were inserted.")

    today = date.today()
    week_start = today - timedelta(days=today.weekday())
    employees: list[EmployeeEmploymentDetails] = []
    users: list[User] = []
    for index in range(1, COUNT + 1):
        user_id = stable_id("user", index)
        employee_id = stable_id("employee", index)
        user = db.get(User, user_id)
        if user is None:
            user = User(
                id=user_id,
                email=f"pagination.test.{index:03}@example.invalid",
                first_name=f"Pagination{index:03}",
                last_name="Tester",
                account_status="ACTIVE",
                is_active=True,
            )
            db.add(user)
        else:
            # Attendance weekly queries correctly include active accounts only.
            user.account_status = "ACTIVE"
            user.is_active = True
        employee = db.get(EmployeeEmploymentDetails, employee_id)
        if employee is None:
            employee = EmployeeEmploymentDetails(
                id=employee_id,
                user_id=user_id,
                employee_code=f"PAG-TEST-{index:03}",
                first_name=f"Pagination{index:03}",
                last_name="Tester",
                department_name="Pagination Test Department",
                designation="Pagination Test Analyst",
                personal_email=f"pagination.test.{index:03}@example.invalid",
                joining_date=date(2024, 1, 1),
                employment_start_date=date(2024, 1, 1),
                created_by_user_id=admin.id,
                onboarding_status="PENDING_APPROVAL",
                profile_status="PENDING_APPROVAL",
                employment_status="ACTIVE",
            )
            db.add(employee)
        users.append(user)
        employees.append(employee)
    db.flush()

    # Make these fixture profiles visible in the project Assign Employee picker.
    for user in users:
        assignment = db.scalar(
            select(UserRole).where(
                UserRole.user_id == user.id,
                UserRole.role_id == employee_role.id,
            )
        )
        if assignment is None:
            db.add(UserRole(
                user_id=user.id,
                role_id=employee_role.id,
                assigned_by_user_id=admin.id,
            ))
    db.flush()

    for index in range(1, COUNT + 1):
        role_id = stable_id("role", index)
        if db.get(Role, role_id) is None:
            db.add(
                Role(
                    id=role_id,
                    role_code=f"PAGINATION_TEST_{index:03}",
                    role_name=f"Pagination Test Role {index:03}",
                    description="Local pagination verification fixture",
                    is_active=True,
                    is_deleted=False,
                    created_by=admin.id,
                )
            )

    policy_id = stable_id("leave-policy", 1)
    policy = db.get(LeavePolicy, policy_id)
    if policy is None:
        policy = LeavePolicy(
            id=policy_id,
            financial_year_start=date(today.year if today.month >= 4 else today.year - 1, 4, 1),
            financial_year_end=date(today.year + 1 if today.month >= 4 else today.year, 3, 31),
            version=1,
            effective_date=today,
            active=True,
            leave_types=["CL", "PL", "SL"],
            cl_annual_entitlement=Decimal("8"),
            sl_annual_entitlement=Decimal("0"),
            pl_eligibility_months=11,
            pl_working_days_per_credit=20,
            cl_carry_forward=False,
            encashment_allowed=False,
            encashment_approval_required=True,
            employee_categories=["PERMANENT", "TEMPORARY"],
            settings={"weekly_off_days": ["SUNDAY"]},
            changed_by_user_id=admin.id,
            change_reason="Pagination test data",
        )
        db.add(policy)
    db.flush()

    for employee in employees:
        for leave_type in ("CL", "PL"):
            balance_id = stable_id(f"balance-{leave_type}", int(employee.employee_code[-3:]))
            if db.get(EmployeeLeaveBalance, balance_id) is None:
                db.add(
                    EmployeeLeaveBalance(
                        id=balance_id,
                        employee_id=employee.id,
                        policy_id=policy.id,
                        leave_type=leave_type,
                        entitlement=Decimal("8"),
                        consumed=Decimal("0"),
                        pending=Decimal("0"),
                        adjustments=Decimal("0"),
                    )
                )

    projects: list[Project] = []
    for index in range(1, COUNT + 1):
        project_id = stable_id("project", index)
        project = db.get(Project, project_id)
        if project is None:
            project = Project(
                id=project_id,
                project_name=f"{PREFIX} {index:03}",
                description="Local pagination verification fixture",
                start_date=today,
                status="ACTIVE",
                created_by_user_id=admin.id,
            )
            db.add(project)
        projects.append(project)
    db.flush()

    # One active project with 100 members gives the project allocation and
    # weekly project timesheet views a full page of rows.
    manager = employees[0]
    for index, employee in enumerate(employees, 1):
        project_manager_id = stable_id("project-manager", index)
        if db.get(ProjectManager, project_manager_id) is None:
            db.add(ProjectManager(
                id=project_manager_id,
                project_id=projects[0].id,
                manager_employee_id=employee.id,
                assigned_by_user_id=admin.id,
                is_active=True,
            ))
        member_id = stable_id("project-member", index)
        if db.get(ProjectMember, member_id) is None:
            db.add(ProjectMember(
                id=member_id,
                project_id=projects[0].id,
                employee_id=employee.id,
                assigned_by_user_id=admin.id,
                is_active=True,
            ))
    db.flush()

    # Each employee has attendance in the current week, making the weekly view
    # show 100 rows. The first employee also gets 100 historical days.
    for index, employee in enumerate(employees, 1):
        if index == 1:
            for day_index in range(COUNT):
                work_date = today - timedelta(days=day_index)
                if db.scalar(select(DailyAttendance.id).where(
                    DailyAttendance.employee_id == employee.id,
                    DailyAttendance.work_date == work_date,
                )) is None:
                    db.add(DailyAttendance(
                        employee_id=employee.id,
                        work_date=work_date,
                        worked_minutes=480,
                        worked_seconds=28800,
                        status="present",
                        source="manual",
                        remarks=f"{PREFIX} daily fixture",
                    ))
        if index > 1 and db.scalar(select(DailyAttendance.id).where(
            DailyAttendance.employee_id == employee.id,
            DailyAttendance.work_date == week_start,
        )) is None:
            db.add(DailyAttendance(
                employee_id=employee.id,
                work_date=week_start,
                worked_minutes=480,
                worked_seconds=28800,
                status="present",
                source="manual",
                remarks=f"{PREFIX} weekly fixture",
            ))

    first_employee = employees[0]
    first_user = users[0]
    for index in range(COUNT):
        work_date = today - timedelta(days=index)
        session_id = stable_id("work-session", index + 1)
        if db.get(WorkSession, session_id) is None:
            started = datetime.combine(work_date, time(9), tzinfo=UTC)
            db.add(WorkSession(
                id=session_id,
                user_id=first_user.id,
                employee_id=first_employee.id,
                work_date=work_date,
                location="Office",
                started_at=started,
                ended_at=started + timedelta(hours=8),
                duration_minutes=480,
                duration_seconds=28800,
                status="Completed",
            ))

        upload_id = stable_id("attendance-upload", index + 1)
        if db.get(AttendanceUploadLog, upload_id) is None:
            uploaded_date = today - timedelta(days=index)
            db.add(AttendanceUploadLog(
                id=upload_id,
                batch_id=stable_id("attendance-upload-batch", index + 1),
                file_name=f"{PREFIX.replace(' ', '_')}_{index + 1:03}.xlsx",
                total_employees_present=COUNT,
                attendance_date=uploaded_date,
                attendance_dates=[uploaded_date.isoformat()],
                uploaded_by_user_id=admin.id,
                upload_source="hr_portal",
                total_rows_scanned=COUNT,
                total_records_imported=COUNT,
                unmatched_count=0,
            ))

        correction_id = stable_id("attendance-correction", index + 1)
        if db.get(AttendanceCorrectionRequest, correction_id) is None:
            correction_date = today - timedelta(days=index + 1)
            db.add(AttendanceCorrectionRequest(
                id=correction_id,
                employee_id=first_employee.id,
                requested_by_user_id=first_user.id,
                project_id=projects[0].id,
                approver_employee_id=manager.id,
                request_date=correction_date,
                requested_in_time=time(9),
                requested_out_time=time(18),
                reason=f"{PREFIX} correction request {index + 1:03}",
                status="PENDING",
            ))

        leave_id = stable_id("leave-request", index + 1)
        if db.get(LeaveRequestRecord, leave_id) is None:
            leave_date = today + timedelta(days=14 + index)
            db.add(LeaveRequestRecord(
                id=leave_id,
                employee_id=first_employee.id,
                policy_id=policy.id,
                leave_type="CL",
                from_date=leave_date,
                to_date=leave_date,
                days=Decimal("1"),
                half_day=False,
                reason=f"{PREFIX} leave request {index + 1:03}",
                status="PENDING",
                current_approval_level=1,
                total_approval_levels=1,
                reporting_manager_employee_id=manager.id,
                project_manager_employee_id=manager.id,
            ))

        approved_leave_id = stable_id("approved-leave-request", index)
        if db.get(LeaveRequestRecord, approved_leave_id) is None:
            approved_leave_date = today + timedelta(days=150 + index)
            db.add(LeaveRequestRecord(
                id=approved_leave_id,
                employee_id=employee.id,
                policy_id=policy.id,
                leave_type="CL",
                from_date=approved_leave_date,
                to_date=approved_leave_date,
                days=Decimal("1"),
                half_day=False,
                reason=f"{PREFIX} approved team leave {index:03}",
                status="APPROVED",
                current_approval_level=1,
                total_approval_levels=1,
                reporting_manager_employee_id=manager.id,
                project_manager_employee_id=manager.id,
            ))

    db.commit()
    return {
        "users_and_employees": COUNT,
        "roles": COUNT,
        "projects": COUNT,
        "project_members": COUNT,
        "project_managers": COUNT,
        "employee_balances": COUNT * 2,
        "leave_requests": COUNT * 2,
        "approved_team_leaves": COUNT,
        "daily_attendance_minimum": COUNT,
        "work_sessions": COUNT,
        "attendance_uploads": COUNT,
        "attendance_corrections": COUNT,
    }


def main() -> None:
    db = SessionLocal()
    try:
        for name, count in seed(db).items():
            print(f"{name}: at least {count}")
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
