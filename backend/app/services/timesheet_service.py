"""Project Manager weekly timesheets, <9h shortfall emails, and attendance correction workflow."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
import json
import logging
from uuid import NAMESPACE_DNS, UUID, uuid4, uuid5

from fastapi import HTTPException
from sqlalchemy import func, inspect, or_, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.attendance import (
    AttendanceCorrectionRequest,
    AttendancePunch,
    DailyAttendance,
    WorkSession,
)
from app.models.hrms import EmailDispatchOutbox, EmployeeEmploymentDetails, User
from app.models.project import Project, ProjectManager, ProjectMember
from app.services import email_dispatch
from app.services.attendance_reminder_service import get_reminder_timezone
from app.services.authorization_service import (
    effective_permission_codes,
    has_super_admin_role,
)
from app.services.work_session_service import to_app_tz

logger = logging.getLogger(__name__)

SHORTFALL_TEMPLATE_KEY = "TIMESHEET_HOURS_SHORTFALL"
SHORTFALL_TEMPLATE_SUBJECT = (
    "Action required: Daily 9-hour attendance shortfall ($work_date_display)"
)
SHORTFALL_TEMPLATE_HTML = (
    '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
    '<meta name="viewport" content="width=device-width,initial-scale=1">'
    "<title>Evolvus 360 - Attendance Shortfall</title></head>"
    '<body style="margin:0;padding:0;background:#F3F6FC;">'
    '<div style="display:none;max-height:0;overflow:hidden;opacity:0;">'
    "Your daily 9-hour attendance requirement was not completed for $work_date_display.</div>"
    '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="#F3F6FC">'
    '<tr><td align="center" style="padding:32px 12px;">'
    '<table role="presentation" width="560" cellpadding="0" cellspacing="0" border="0" '
    'style="width:100%;max-width:560px;background:#FFFFFF;border:1px solid #E2E8F0;border-top:4px solid #DC2626;border-radius:12px;">'
    '<tr><td style="padding:26px 36px 18px;border-bottom:1px solid #E2E8F0;'
    'font-family:\'Poppins\',\'Segoe UI\',Helvetica,Arial,sans-serif;font-size:24px;font-weight:600;color:#0F172A;">'
    'evolvus <span style="color:#5BAA2D;">360</span></td></tr>'
    '<tr><td style="padding:30px 36px 20px;font-family:\'Poppins\',\'Segoe UI\',Helvetica,Arial,sans-serif;">'
    '<span style="display:inline-block;padding:4px 10px;border-radius:999px;background:#FEE2E2;color:#B91C1C;'
    'font-size:11px;font-weight:600;letter-spacing:0.04em;text-transform:uppercase;margin-bottom:12px;">'
    "Hours Not Completed Alert</span>"
    '<h1 style="margin:0 0 14px;font-size:21px;line-height:29px;font-weight:600;color:#0F172A;">'
    "Your 9 Hours Were Not Completed for $work_date_display</h1>"
    '<p style="margin:0 0 14px;font-size:15px;line-height:24px;color:#334155;">Dear $employee_name,</p>'
    '<p style="margin:0 0 14px;font-size:15px;line-height:24px;color:#334155;">'
    "Your recorded attendance hours for <strong>$work_date_display</strong> ($project_name) did not meet "
    "the standard daily requirement of <strong>$required_time</strong>.</p>"
    '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:14px 0 18px;">'
    '<tr><td style="background:#FEF2F2;border:1px solid #FECACA;border-left:4px solid #DC2626;border-radius:8px;padding:14px 16px;'
    'font-family:\'Poppins\',\'Segoe UI\',Helvetica,Arial,sans-serif;font-size:13.5px;line-height:22px;color:#7F1D1D;">'
    "<strong>In Time:</strong> $in_time &nbsp;|&nbsp; <strong>Out Time:</strong> $out_time<br>"
    "<strong>Worked Hours:</strong> $worked_time &nbsp;|&nbsp; <strong>Shortfall:</strong> $shortfall_time</td></tr></table>"
    '<p style="margin:0 0 16px;font-size:14.5px;line-height:22px;color:#334155;">'
    "If there was a missed punch or valid schedule adjustment, please submit an attendance correction request "
    "to your Project Manager from My Attendance.</p>"
    '<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:20px 0;">'
    '<tr><td align="center" bgcolor="#2563EB" style="border-radius:8px;">'
    '<a href="$attendance_url" target="_blank" style="display:inline-block;padding:12px 26px;'
    'font-family:\'Poppins\',\'Segoe UI\',Helvetica,Arial,sans-serif;font-size:14.5px;font-weight:600;'
    'color:#FFFFFF;text-decoration:none;border-radius:8px;">Review Attendance</a>'
    "</td></tr></table>"
    "</td></tr>"
    '<tr><td style="padding:18px 36px 26px;border-top:1px solid #E2E8F0;background:#F8FAFC;border-radius:0 0 12px 12px;'
    'font-family:\'Poppins\',\'Segoe UI\',Helvetica,Arial,sans-serif;font-size:12px;line-height:18px;color:#64748B;">'
    "This is an automated message from Evolvus 360. Please do not reply to this email.<br>"
    "&copy; Evolvus 360. All rights reserved.</td></tr>"
    "</table></td></tr></table></body></html>"
)
SHORTFALL_TEMPLATE_TEXT = (
    "Dear $employee_name,\n\n"
    "Your daily 9-hour attendance requirement ($required_time) was not completed for $work_date_display ($project_name).\n"
    "In Time: $in_time\n"
    "Out Time: $out_time\n"
    "Worked Hours: $worked_time\n"
    "Shortfall: $shortfall_time\n\n"
    "Please review your attendance or submit a correction request to your Project Manager:\n"
    "$attendance_url\n\n"
    "Regards,\n"
    "Evolvus 360 Team"
)


def _format_hms(total_seconds: int) -> str:
    safe_secs = max(0, int(total_seconds))
    hours = safe_secs // 3600
    rem = safe_secs % 3600
    return f"{hours:02d}h {rem // 60:02d}m {rem % 60:02d}s"


def _format_hm(minutes: int) -> str:
    return _format_hms(max(0, int(minutes)) * 60)


def _format_time_12h(dt: datetime | time | None) -> str | None:
    if dt is None:
        return None
    if isinstance(dt, datetime):
        return to_app_tz(dt).strftime("%I:%M:%S %p")
    return dt.strftime("%I:%M:%S %p")


def _employee_name(emp: EmployeeEmploymentDetails | None) -> str:
    if emp is None:
        return ""
    return " ".join(
        filter(None, [emp.first_name, emp.middle_name, emp.last_name])
    ).strip()


def _employee_initials(name: str) -> str:
    parts = [p for p in (name or "").split() if p]
    if len(parts) >= 2:
        return (parts[0][0] + parts[1][0]).upper()
    return (name[:2] or "EM").upper()


def _resolve_user_employee(
    db: Session, user: User
) -> EmployeeEmploymentDetails | None:
    employee = db.scalar(
        select(EmployeeEmploymentDetails).where(
            EmployeeEmploymentDetails.user_id == user.id,
            EmployeeEmploymentDetails.deleted_at.is_(None),
        )
    )
    if employee is not None:
        return employee
    if getattr(user, "email", None):
        email_norm = user.email.strip().casefold()
        return db.scalar(
            select(EmployeeEmploymentDetails).where(
                EmployeeEmploymentDetails.user_id.is_(None),
                EmployeeEmploymentDetails.deleted_at.is_(None),
                or_(
                    func.lower(EmployeeEmploymentDetails.company_email) == email_norm,
                    func.lower(EmployeeEmploymentDetails.personal_email) == email_norm,
                ),
            )
        )
    return None


def _resolve_employee_email(db: Session, emp: EmployeeEmploymentDetails) -> str | None:
    if emp.company_email and "@" in emp.company_email:
        return emp.company_email.strip()
    if emp.user_id is not None:
        user = db.get(User, emp.user_id)
        if user and user.email and "@" in user.email:
            return user.email.strip()
    if emp.personal_email and "@" in emp.personal_email:
        return emp.personal_email.strip()
    return None


def ensure_timesheet_shortfall_template(db: Session) -> None:
    """Create or update TIMESHEET_HOURS_SHORTFALL template when email_templates exists."""
    if not inspect(db.connection()).has_table("email_templates"):
        return
    required_vars = json.dumps(
        [
            "employee_name",
            "work_date_display",
            "project_name",
            "in_time",
            "out_time",
            "worked_time",
            "shortfall_time",
            "required_time",
            "attendance_url",
        ]
    )
    db.execute(
        text(
            "INSERT INTO email_templates "
            "(id, template_key, name, subject, body_html, body_text, description, required_variables, allow_custom_subject, is_active, created_at, updated_at) "
            "VALUES (:id, :template_key, :name, :subject, :body_html, :body_text, :description, CAST(:required_variables AS jsonb), :allow_custom_subject, :is_active, NOW(), NOW()) "
            "ON CONFLICT (template_key) DO UPDATE SET "
            "name = EXCLUDED.name, "
            "subject = EXCLUDED.subject, "
            "body_html = EXCLUDED.body_html, "
            "body_text = EXCLUDED.body_text, "
            "description = EXCLUDED.description, "
            "required_variables = EXCLUDED.required_variables, "
            "allow_custom_subject = EXCLUDED.allow_custom_subject, "
            "is_active = EXCLUDED.is_active, "
            "updated_at = NOW()"
        ),
        {
            "id": str(uuid4()),
            "template_key": SHORTFALL_TEMPLATE_KEY,
            "name": "Timesheet 9-hour shortfall alert",
            "subject": SHORTFALL_TEMPLATE_SUBJECT,
            "body_html": SHORTFALL_TEMPLATE_HTML,
            "body_text": SHORTFALL_TEMPLATE_TEXT,
            "description": "Sent automatically when an employee works less than the daily 9-hour requirement.",
            "required_variables": required_vars,
            "allow_custom_subject": True,
            "is_active": True,
        },
    )
    db.flush()


def _is_global_manager_viewer(db: Session, user: User) -> bool:
    if has_super_admin_role(db, user.id):
        return True
    codes = effective_permission_codes(db, user.id)
    return "employees.manage.global" in codes


def resolve_managed_project_members(
    db: Session, user: User
) -> tuple[list[tuple[EmployeeEmploymentDetails, Project | None]], list[UUID]]:
    """Return active project members belonging to projects managed by this user (or all project members for global admin)."""
    actor_emp = _resolve_user_employee(db, user)
    managed_project_ids: list[UUID] = []

    if actor_emp is not None and inspect(db.connection()).has_table("project_managers"):
        managed_project_ids = list(
            db.scalars(
                select(ProjectManager.project_id)
                .join(Project, Project.id == ProjectManager.project_id)
                .where(
                    ProjectManager.manager_employee_id == actor_emp.id,
                    ProjectManager.is_active.is_(True),
                    Project.status == "ACTIVE",
                )
            ).all()
        )

    members_rows: list[tuple[EmployeeEmploymentDetails, Project | None]] = []
    if inspect(db.connection()).has_table("project_members"):
        stmt = (
            select(EmployeeEmploymentDetails, Project)
            .join(ProjectMember, ProjectMember.employee_id == EmployeeEmploymentDetails.id)
            .join(Project, Project.id == ProjectMember.project_id)
            .where(
                ProjectMember.is_active.is_(True),
                Project.status == "ACTIVE",
                EmployeeEmploymentDetails.deleted_at.is_(None),
                EmployeeEmploymentDetails.employment_status.in_(["ACTIVE", "ON_LEAVE"]),
            )
            .order_by(
                EmployeeEmploymentDetails.first_name,
                EmployeeEmploymentDetails.last_name,
            )
        )
        if managed_project_ids:
            stmt = stmt.where(ProjectMember.project_id.in_(managed_project_ids))
        elif not _is_global_manager_viewer(db, user):
            # Also include direct reporting subordinates if the manager is not mapped on ProjectManager
            if actor_emp is not None:
                direct_reports = db.scalars(
                    select(EmployeeEmploymentDetails)
                    .where(
                        EmployeeEmploymentDetails.reporting_manager_employee_id == actor_emp.id,
                        EmployeeEmploymentDetails.deleted_at.is_(None),
                        EmployeeEmploymentDetails.employment_status.in_(["ACTIVE", "ON_LEAVE"]),
                    )
                    .order_by(
                        EmployeeEmploymentDetails.first_name,
                        EmployeeEmploymentDetails.last_name,
                    )
                ).all()
                return [(emp, None) for emp in direct_reports], managed_project_ids
            return [], managed_project_ids

        rows = db.execute(stmt).all()
        seen_emp: set[UUID] = set()
        for emp, proj in rows:
            if emp.id in seen_emp:
                continue
            seen_emp.add(emp.id)
            members_rows.append((emp, proj))

    return members_rows, managed_project_ids


def send_shortfall_notifications_for_rows(
    db: Session,
    candidates: list[dict],
) -> int:
    """Enqueue and dispatch <9h shortfall emails with strict (employee_id, work_date) deduplication."""
    if not candidates or not inspect(db.connection()).has_table("email_dispatch_outbox"):
        return 0

    ensure_timesheet_shortfall_template(db)
    settings = get_settings()
    required_minutes = settings.timesheet_required_minutes
    required_time_str = _format_hm(required_minutes)
    base_url = settings.frontend_login_url.split("/auth/")[0].rstrip("/")
    attendance_url = f"{base_url}/my-attendance"

    keys = [
        f"timesheet-shortfall-{c['employee_id']}-{c['work_date'].isoformat()}"
        for c in candidates
    ]
    existing_keys = set(
        db.scalars(
            select(EmailDispatchOutbox.idempotency_key).where(
                EmailDispatchOutbox.entity_type == "TIMESHEET_HOURS_SHORTFALL",
                EmailDispatchOutbox.idempotency_key.in_(keys),
            )
        ).all()
    )

    dispatches: list[object] = []
    for cand in candidates:
        key = f"timesheet-shortfall-{cand['employee_id']}-{cand['work_date'].isoformat()}"
        if key in existing_keys:
            continue
        email = cand.get("email")
        if not email or "@" not in email:
            continue

        shortfall_mins = max(1, required_minutes - cand["worked_minutes"])
        row = email_dispatch.enqueue(
            db,
            entity_type="TIMESHEET_HOURS_SHORTFALL",
            entity_id=uuid5(
                NAMESPACE_DNS,
                f"timesheet-shortfall:{cand['employee_id']}:{cand['work_date'].isoformat()}",
            ),
            recipient=email,
            template_key=SHORTFALL_TEMPLATE_KEY,
            variables={
                "employee_name": cand["employee_name"],
                "work_date_display": cand["work_date"].strftime("%d %b %Y"),
                "project_name": cand.get("project_name") or "Assigned Project",
                "in_time": cand.get("in_time") or "—",
                "out_time": cand.get("out_time") or "—",
                "worked_time": _format_hm(cand["worked_minutes"]),
                "shortfall_time": _format_hm(shortfall_mins),
                "required_time": required_time_str,
                "attendance_url": attendance_url,
            },
        )
        row.idempotency_key = key
        dispatches.append(row.id)
        existing_keys.add(key)

    if not dispatches:
        return 0

    db.commit()
    sent_count = 0
    for dispatch_id in dispatches:
        try:
            if email_dispatch.dispatch(dispatch_id):
                sent_count += 1
        except Exception:
            logger.exception("Failed dispatching timesheet shortfall email %s", dispatch_id)
    return sent_count


def compute_team_attendance_kpis(
    db: Session,
    employees: list[EmployeeEmploymentDetails],
    week_attendance: list[DailyAttendance],
    *,
    today_local: date | None = None,
) -> dict[str, int]:
    """Compute Total Employees, Present Today (DailyAttendance + live WorkSession), and On Leave/Absent KPIs."""
    app_tz = get_reminder_timezone()
    target_today = today_local or to_app_tz(datetime.now(UTC), app_tz).date()
    employee_ids = [emp.id for emp in employees]
    if not employee_ids:
        return {
            "total_employees": 0,
            "present_today": 0,
            "on_leave_or_absent": 0,
        }

    present_today_ids: set[UUID] = set(
        db.scalars(
            select(DailyAttendance.employee_id).where(
                DailyAttendance.employee_id.in_(employee_ids),
                DailyAttendance.work_date == target_today,
                DailyAttendance.status.in_(["present", "late", "half_day"]),
            )
        ).all()
    )

    if inspect(db.connection()).has_table("work_sessions"):
        session_emp_ids = db.scalars(
            select(WorkSession.employee_id).where(
                WorkSession.employee_id.in_(employee_ids),
                WorkSession.work_date == target_today,
                WorkSession.status.in_(["Running", "Completed", "Auto-Closed"]),
            )
        ).all()
        present_today_ids.update(eid for eid in session_emp_ids if eid is not None)

    leave_absent_ids: set[UUID] = {
        d.employee_id
        for d in week_attendance
        if d.status in {"absent", "on_leave"}
    }
    for emp in employees:
        if emp.employment_status == "ON_LEAVE" and emp.id not in present_today_ids:
            leave_absent_ids.add(emp.id)

    return {
        "total_employees": len(employee_ids),
        "present_today": len(present_today_ids),
        "on_leave_or_absent": len(leave_absent_ids),
    }


def get_manager_weekly_timesheet(
    db: Session,
    actor_user: User,
    week_start: date,
    *,
    notify_shortfalls: bool = True,
    search: str | None = None,
    page: int | None = None,
    page_size: int = 10,
) -> dict:
    """Return weekly project-member attendance for Manager / PM with auto-approval and <9h shortfall emails."""
    settings = get_settings()
    app_tz = get_reminder_timezone()
    today_local = to_app_tz(datetime.now(UTC), app_tz).date()
    required_minutes = settings.timesheet_required_minutes
    week_end = week_start + timedelta(days=6)
    query_end = week_start + timedelta(days=7)

    member_pairs, managed_project_ids = resolve_managed_project_members(db, actor_user)
    employee_ids = [emp.id for emp, _ in member_pairs]
    project_by_emp = {emp.id: proj for emp, proj in member_pairs}
    emp_by_id = {emp.id: emp for emp, _ in member_pairs}

    daily_rows: list[DailyAttendance] = []
    if employee_ids:
        daily_rows = list(
            db.scalars(
                select(DailyAttendance)
                .where(
                    DailyAttendance.employee_id.in_(employee_ids),
                    DailyAttendance.work_date >= week_start,
                    DailyAttendance.work_date < query_end,
                )
                .order_by(DailyAttendance.work_date.desc())
            ).all()
        )

    pending_corrections_count = len(
        [
            r
            for r in list_manager_correction_requests(db, actor_user)
            if r["status"] == "Pending Approval"
        ]
    )

    shortfall_candidates: list[dict] = []
    outbox_keys_to_check: list[str] = []
    for row in daily_rows:
        outbox_keys_to_check.append(
            f"timesheet-shortfall-{row.employee_id}-{row.work_date.isoformat()}"
        )
        worked_mins = max(0, row.worked_minutes or 0)
        if worked_mins == 0 and row.first_in is not None and row.last_out is not None and row.status in {"present", "half_day", "late"}:
            worked_mins = max(
                0,
                int((to_app_tz(row.last_out, app_tz) - to_app_tz(row.first_in, app_tz)).total_seconds() // 60),
            )
        is_completed_day = row.work_date < today_local or row.last_out is not None
        if (
            notify_shortfalls
            and is_completed_day
            and row.status in {"present", "half_day", "late", "incomplete"}
            and worked_mins < required_minutes
        ):
            emp = emp_by_id.get(row.employee_id)
            proj = project_by_emp.get(row.employee_id)
            if emp is not None:
                shortfall_candidates.append(
                    {
                        "employee_id": emp.id,
                        "employee_name": _employee_name(emp),
                        "email": _resolve_employee_email(db, emp),
                        "project_name": proj.project_name if proj else None,
                        "work_date": row.work_date,
                        "in_time": _format_time_12h(row.first_in),
                        "out_time": _format_time_12h(row.last_out),
                        "worked_minutes": worked_mins,
                    }
                )

    newly_notified = 0
    if notify_shortfalls and shortfall_candidates:
        newly_notified = send_shortfall_notifications_for_rows(db, shortfall_candidates)

    sent_shortfall_keys: set[str] = set()
    if outbox_keys_to_check and inspect(db.connection()).has_table("email_dispatch_outbox"):
        sent_shortfall_keys = set(
            db.scalars(
                select(EmailDispatchOutbox.idempotency_key).where(
                    EmailDispatchOutbox.entity_type == "TIMESHEET_HOURS_SHORTFALL",
                    EmailDispatchOutbox.idempotency_key.in_(outbox_keys_to_check),
                )
            ).all()
        )

    entries: list[dict] = []
    auto_approved_count = 0
    shortfall_count = 0
    team_kpis = compute_team_attendance_kpis(
        db,
        [emp for emp, _ in member_pairs],
        daily_rows,
        today_local=today_local,
    )

    for row in daily_rows:
        emp = emp_by_id.get(row.employee_id)
        if emp is None:
            continue
        proj = project_by_emp.get(emp.id)
        emp_name = _employee_name(emp)

        stored_secs = getattr(row, "worked_seconds", 0) or 0
        worked_secs = stored_secs if stored_secs > 0 else max(0, (row.worked_minutes or 0) * 60)
        if worked_secs == 0 and row.first_in is not None and row.last_out is not None and row.status in {"present", "half_day", "late"}:
            worked_secs = max(
                0,
                int((to_app_tz(row.last_out, app_tz) - to_app_tz(row.first_in, app_tz)).total_seconds()),
            )
        worked_mins = worked_secs // 60

        if row.first_in is not None and row.last_out is not None and to_app_tz(row.last_out, app_tz) >= to_app_tz(row.first_in, app_tz):
            span_secs = max(
                0,
                int((to_app_tz(row.last_out, app_tz) - to_app_tz(row.first_in, app_tz)).total_seconds()),
            )
            idle_secs = max(0, span_secs - worked_secs)
        else:
            idle_secs = 0
        idle_mins = idle_secs // 60

        required_secs = required_minutes * 60
        hours_completed = worked_secs >= required_secs
        shortfall_secs = max(0, required_secs - worked_secs)
        shortfall_mins = shortfall_secs // 60

        if row.status == "on_leave":
            timesheet_status = "On Leave"
        elif row.status == "absent":
            timesheet_status = "Absent"
        elif row.status in {"holiday", "week_off"}:
            timesheet_status = "Holiday / Off"
        elif hours_completed:
            timesheet_status = "Auto-Approved"
            auto_approved_count += 1
        elif row.manual_override:
            timesheet_status = "Approved Correction"
            auto_approved_count += 1
        else:
            timesheet_status = "Hours Shortfall"
            shortfall_count += 1

        outbox_key = f"timesheet-shortfall-{emp.id}-{row.work_date.isoformat()}"
        entries.append(
            {
                "id": f"{emp.id}:{row.work_date.isoformat()}",
                "employee_id": str(emp.id),
                "employee_name": emp_name,
                "initials": _employee_initials(emp_name),
                "employee_code": emp.employee_code,
                "designation": emp.designation or "Team Member",
                "project_id": str(proj.id) if proj else None,
                "project_name": proj.project_name if proj else "Direct Team",
                "date": row.work_date.isoformat(),
                "date_display": row.work_date.strftime("%d-%b-%Y"),
                "in_time": _format_time_12h(row.first_in) or "—",
                "out_time": _format_time_12h(row.last_out) or "—",
                "worked_minutes": worked_mins,
                "worked_seconds": worked_secs,
                "worked_time": _format_hms(worked_secs),
                "idle_minutes": idle_mins,
                "idle_seconds": idle_secs,
                "idle_time": _format_hms(idle_secs),
                "shortfall_minutes": shortfall_mins,
                "shortfall_seconds": shortfall_secs,
                "shortfall_time": _format_hms(shortfall_secs),
                "attendance_status": row.status,
                "timesheet_status": timesheet_status,
                "hours_completed": hours_completed,
                "shortfall_mail_sent": outbox_key in sent_shortfall_keys,
                "manual_override": bool(row.manual_override),
            }
        )

    members = [
        {
            "id": str(emp.id),
            "name": _employee_name(emp),
            "employee_code": emp.employee_code,
            "designation": emp.designation or "Team Member",
            "project_id": str(proj.id) if proj else None,
            "project_name": proj.project_name if proj else "Direct Team",
        }
        for emp, proj in member_pairs
    ]

    term = (search or "").strip().casefold()
    filtered_entries = (
        [
            e
            for e in entries
            if term
            in (
                f"{e['employee_name']} {e['employee_code']} {e['designation']} "
                f"{e['project_name']} {e['date_display']} {e['timesheet_status']}"
            ).casefold()
        ]
        if term
        else entries
    )
    total_entries = len(filtered_entries)
    if page is not None:
        start = max(0, (page - 1) * page_size)
        paged_entries = filtered_entries[start : start + page_size]
        eff_page = page
        eff_size = page_size
    else:
        paged_entries = filtered_entries
        eff_page = 1
        eff_size = max(1, total_entries)
    total_pages = max(1, (total_entries + eff_size - 1) // eff_size) if total_entries else 1

    return {
        "week_start": week_start.isoformat(),
        "week_end": week_end.isoformat(),
        "required_minutes": required_minutes,
        "required_time": _format_hm(required_minutes),
        "managed_project_count": len(managed_project_ids),
        "newly_notified_shortfalls": newly_notified,
        "total": total_entries,
        "page": eff_page,
        "page_size": eff_size,
        "total_pages": total_pages,
        "summary": {
            "total_employees": team_kpis["total_employees"],
            "present_today": team_kpis["present_today"],
            "on_leave_or_absent": team_kpis["on_leave_or_absent"],
            "auto_approved_count": auto_approved_count,
            "shortfall_count": shortfall_count,
            "pending_corrections_count": pending_corrections_count,
        },
        "members": members,
        "entries": paged_entries,
    }


def _resolve_correction_approver(
    db: Session, emp: EmployeeEmploymentDetails
) -> tuple[UUID | None, UUID | None, UUID | None, str]:
    """Resolve (project_id, approver_employee_id, approver_user_id, approver_name) from ProjectManager first."""
    if inspect(db.connection()).has_table("project_members") and inspect(db.connection()).has_table("project_managers"):
        pm_membership = db.execute(
            select(ProjectMember, Project)
            .join(Project, Project.id == ProjectMember.project_id)
            .where(
                ProjectMember.employee_id == emp.id,
                ProjectMember.is_active.is_(True),
                Project.status == "ACTIVE",
            )
            .order_by(ProjectMember.assigned_at.desc())
        ).first()
        if pm_membership is not None:
            _member, project = pm_membership
            manager_row = db.scalar(
                select(EmployeeEmploymentDetails)
                .join(
                    ProjectManager,
                    ProjectManager.manager_employee_id == EmployeeEmploymentDetails.id,
                )
                .where(
                    ProjectManager.project_id == project.id,
                    ProjectManager.is_active.is_(True),
                    EmployeeEmploymentDetails.deleted_at.is_(None),
                )
                .order_by(ProjectManager.assigned_at.asc())
            )
            if manager_row is not None:
                return (
                    project.id,
                    manager_row.id,
                    manager_row.user_id,
                    _employee_name(manager_row) or "Project Manager",
                )
            return project.id, None, None, "Project Manager"

    if emp.reporting_manager_employee_id is not None:
        mgr = db.get(EmployeeEmploymentDetails, emp.reporting_manager_employee_id)
        if mgr is not None and mgr.deleted_at is None:
            return None, mgr.id, mgr.user_id, _employee_name(mgr) or "Reporting Manager"

    return None, None, None, "Project Manager"


def _parse_hhmm(val: str) -> time:
    text_val = (val or "").strip()
    for fmt in ("%H:%M:%S", "%H:%M", "%I:%M:%S %p", "%I:%M %p"):
        try:
            return datetime.strptime(text_val, fmt).time().replace(microsecond=0)
        except ValueError:
            continue
    raise HTTPException(422, f"Invalid time format '{val}'; expected HH:MM or HH:MM:SS")


def _serialize_correction_request(
    db: Session,
    req: AttendanceCorrectionRequest,
    emp: EmployeeEmploymentDetails | None,
    project: Project | None,
    approver_emp: EmployeeEmploymentDetails | None,
    daily: DailyAttendance | None = None,
) -> dict:
    app_tz = get_reminder_timezone()
    status_labels = {
        "PENDING": "Pending Approval",
        "APPROVED": "Approved",
        "REJECTED": "Rejected",
        "WITHDRAWN": "Withdrawn",
    }
    in_dt = datetime.combine(req.request_date, req.requested_in_time, tzinfo=app_tz)
    out_dt = datetime.combine(req.request_date, req.requested_out_time, tzinfo=app_tz)
    requested_secs = max(0, int((out_dt - in_dt).total_seconds()))

    emp_name = _employee_name(emp) or "Employee"
    approver_name = _employee_name(approver_emp) or "Project Manager"
    created_local = to_app_tz(req.created_at, app_tz) if req.created_at else None

    return {
        "id": str(req.id),
        "employeeId": str(req.employee_id),
        "employeeName": emp_name,
        "initials": _employee_initials(emp_name),
        "employeeCode": emp.employee_code if emp else "",
        "designation": emp.designation if emp else "",
        "projectId": str(req.project_id) if req.project_id else None,
        "projectName": project.project_name if project else "Direct Team",
        "correctDate": req.request_date.isoformat(),
        "displayDate": req.request_date.strftime("%d %b %Y"),
        "startTime24": req.requested_in_time.strftime("%H:%M:%S"),
        "endTime24": req.requested_out_time.strftime("%H:%M:%S"),
        "startTime": _format_time_12h(req.requested_in_time),
        "endTime": _format_time_12h(req.requested_out_time),
        "requestedWorkedTime": _format_hms(requested_secs),
        "reason": req.reason,
        "approver": approver_name,
        "submittedOn": created_local.strftime("%d %b %Y, %I:%M %p") if created_local else "Today",
        "status": status_labels.get(req.status, req.status),
        "rawStatus": req.status,
        "reviewRemarks": req.review_remarks,
        "reviewedAt": to_app_tz(req.reviewed_at, app_tz).strftime("%d %b %Y, %I:%M %p")
        if req.reviewed_at
        else None,
        "currentInTime": _format_time_12h(daily.first_in) if daily and daily.first_in else "—",
        "currentOutTime": _format_time_12h(daily.last_out) if daily and daily.last_out else "—",
        "currentWorkedTime": _format_hms(
            (getattr(daily, "worked_seconds", 0) or 0) or (daily.worked_minutes * 60)
        )
        if daily
        else "00h 00m 00s",
        "currentStatus": daily.status if daily else "unrecorded",
    }


def create_correction_request(
    db: Session,
    user: User,
    *,
    request_date: date,
    in_time_str: str,
    out_time_str: str,
    reason: str,
) -> dict:
    emp = _resolve_user_employee(db, user)
    if emp is None:
        raise HTTPException(422, "No active employee profile linked to your account")

    in_t = _parse_hhmm(in_time_str)
    out_t = _parse_hhmm(out_time_str)
    if out_t <= in_t:
        raise HTTPException(422, "End time must be after start time")

    cleaned_reason = (reason or "").strip()
    if not cleaned_reason:
        raise HTTPException(422, "Reason is required")

    project_id, approver_emp_id, approver_user_id, _approver_name = (
        _resolve_correction_approver(db, emp)
    )

    req = AttendanceCorrectionRequest(
        employee_id=emp.id,
        requested_by_user_id=user.id,
        project_id=project_id,
        approver_employee_id=approver_emp_id,
        approver_user_id=approver_user_id,
        request_date=request_date,
        requested_in_time=in_t,
        requested_out_time=out_t,
        reason=cleaned_reason,
        status="PENDING",
    )
    db.add(req)
    db.commit()
    db.refresh(req)

    project = db.get(Project, project_id) if project_id else None
    approver_emp = (
        db.get(EmployeeEmploymentDetails, approver_emp_id) if approver_emp_id else None
    )
    daily = db.scalar(
        select(DailyAttendance).where(
            DailyAttendance.employee_id == emp.id,
            DailyAttendance.work_date == request_date,
        )
    )
    return _serialize_correction_request(db, req, emp, project, approver_emp, daily)


def _paginate_correction_items(
    items: list[dict],
    *,
    search: str | None = None,
    status_filter: str | None = None,
    page: int | None = None,
    page_size: int = 10,
) -> list[dict] | dict:
    summary = {
        "total": len(items),
        "pending": sum(1 for r in items if r.get("rawStatus") == "PENDING"),
        "approved": sum(1 for r in items if r.get("rawStatus") == "APPROVED"),
        "rejected": sum(1 for r in items if r.get("rawStatus") == "REJECTED"),
    }
    filtered = items
    status_norm = (status_filter or "").strip()
    if status_norm and status_norm.casefold() != "all":
        filtered = [
            r
            for r in filtered
            if r.get("status", "").casefold() == status_norm.casefold()
            or r.get("rawStatus", "").casefold() == status_norm.casefold()
        ]
    term = (search or "").strip().casefold()
    if term:
        filtered = [
            r
            for r in filtered
            if term
            in (
                f"{r.get('employeeName', '')} {r.get('employeeCode', '')} "
                f"{r.get('projectName', '')} {r.get('displayDate', '')} "
                f"{r.get('reason', '')} {r.get('reviewRemarks', '') or ''} "
                f"{r.get('approver', '')} {r.get('status', '')}"
            ).casefold()
        ]

    if page is None:
        return filtered
    total = len(filtered)
    start = max(0, (page - 1) * page_size)
    total_pages = max(1, (total + page_size - 1) // page_size) if total else 1
    return {
        "items": filtered[start : start + page_size],
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "summary": summary,
    }


def list_my_correction_requests(
    db: Session,
    user: User,
    *,
    search: str | None = None,
    status_filter: str | None = None,
    page: int | None = None,
    page_size: int = 10,
) -> list[dict] | dict:
    emp = _resolve_user_employee(db, user)
    if emp is None or not inspect(db.connection()).has_table("attendance_correction_requests"):
        return _paginate_correction_items([], search=search, status_filter=status_filter, page=page, page_size=page_size)

    rows = db.scalars(
        select(AttendanceCorrectionRequest)
        .where(AttendanceCorrectionRequest.employee_id == emp.id)
        .order_by(AttendanceCorrectionRequest.created_at.desc())
    ).all()
    if not rows:
        return _paginate_correction_items([], search=search, status_filter=status_filter, page=page, page_size=page_size)

    proj_ids = {r.project_id for r in rows if r.project_id}
    approver_ids = {r.approver_employee_id for r in rows if r.approver_employee_id}
    projects = (
        {p.id: p for p in db.scalars(select(Project).where(Project.id.in_(proj_ids))).all()}
        if proj_ids
        else {}
    )
    approvers = (
        {
            a.id: a
            for a in db.scalars(
                select(EmployeeEmploymentDetails).where(
                    EmployeeEmploymentDetails.id.in_(approver_ids)
                )
            ).all()
        }
        if approver_ids
        else {}
    )
    items = [
        _serialize_correction_request(
            db,
            r,
            emp,
            projects.get(r.project_id) if r.project_id else None,
            approvers.get(r.approver_employee_id) if r.approver_employee_id else None,
        )
        for r in rows
    ]
    return _paginate_correction_items(
        items,
        search=search,
        status_filter=status_filter,
        page=page,
        page_size=page_size,
    )


def withdraw_correction_request(
    db: Session, user: User, request_id: UUID
) -> dict:
    emp = _resolve_user_employee(db, user)
    if emp is None:
        raise HTTPException(404, "Correction request not found")

    req = db.scalar(
        select(AttendanceCorrectionRequest).where(
            AttendanceCorrectionRequest.id == request_id,
            AttendanceCorrectionRequest.employee_id == emp.id,
        )
    )
    if req is None:
        raise HTTPException(404, "Correction request not found")
    if req.status != "PENDING":
        raise HTTPException(422, f"Cannot withdraw request with status {req.status}")

    req.status = "WITHDRAWN"
    db.commit()
    db.refresh(req)

    project = db.get(Project, req.project_id) if req.project_id else None
    approver_emp = (
        db.get(EmployeeEmploymentDetails, req.approver_employee_id)
        if req.approver_employee_id
        else None
    )
    return _serialize_correction_request(db, req, emp, project, approver_emp)


def list_manager_correction_requests(
    db: Session,
    actor_user: User,
    *,
    search: str | None = None,
    status_filter: str | None = None,
    page: int | None = None,
    page_size: int = 10,
) -> list[dict] | dict:
    if not inspect(db.connection()).has_table("attendance_correction_requests"):
        return _paginate_correction_items([], search=search, status_filter=status_filter, page=page, page_size=page_size)

    actor_emp = _resolve_user_employee(db, actor_user)
    member_pairs, managed_project_ids = resolve_managed_project_members(db, actor_user)
    is_global = _is_global_manager_viewer(db, actor_user)

    stmt = select(AttendanceCorrectionRequest).order_by(
        AttendanceCorrectionRequest.created_at.desc()
    )
    if not is_global:
        predicates = [AttendanceCorrectionRequest.approver_user_id == actor_user.id]
        if actor_emp is not None:
            predicates.append(
                AttendanceCorrectionRequest.approver_employee_id == actor_emp.id
            )
        if managed_project_ids:
            predicates.append(
                AttendanceCorrectionRequest.project_id.in_(managed_project_ids)
            )
        member_emp_ids = [emp.id for emp, _ in member_pairs]
        if member_emp_ids:
            predicates.append(
                AttendanceCorrectionRequest.employee_id.in_(member_emp_ids)
            )
        stmt = stmt.where(or_(*predicates))

    rows = db.scalars(stmt).all()
    if not rows:
        return _paginate_correction_items([], search=search, status_filter=status_filter, page=page, page_size=page_size)

    emp_ids = {r.employee_id for r in rows}
    proj_ids = {r.project_id for r in rows if r.project_id}
    approver_ids = {r.approver_employee_id for r in rows if r.approver_employee_id}
    req_dates = {r.request_date for r in rows}

    employees = {
        e.id: e
        for e in db.scalars(
            select(EmployeeEmploymentDetails).where(
                EmployeeEmploymentDetails.id.in_(emp_ids | approver_ids)
            )
        ).all()
    }
    projects = (
        {p.id: p for p in db.scalars(select(Project).where(Project.id.in_(proj_ids))).all()}
        if proj_ids
        else {}
    )
    daily_rows = {
        (d.employee_id, d.work_date): d
        for d in db.scalars(
            select(DailyAttendance).where(
                DailyAttendance.employee_id.in_(emp_ids),
                DailyAttendance.work_date.in_(req_dates),
            )
        ).all()
    }

    # Pending items first, then newest
    sorted_rows = sorted(
        rows,
        key=lambda r: (0 if r.status == "PENDING" else 1, -(r.created_at.timestamp() if r.created_at else 0)),
    )
    items = [
        _serialize_correction_request(
            db,
            r,
            employees.get(r.employee_id),
            projects.get(r.project_id) if r.project_id else None,
            employees.get(r.approver_employee_id) if r.approver_employee_id else None,
            daily_rows.get((r.employee_id, r.request_date)),
        )
        for r in sorted_rows
    ]
    return _paginate_correction_items(
        items,
        search=search,
        status_filter=status_filter,
        page=page,
        page_size=page_size,
    )


def _can_review_correction_request(
    db: Session, actor_user: User, req: AttendanceCorrectionRequest
) -> bool:
    if _is_global_manager_viewer(db, actor_user):
        return True
    codes = effective_permission_codes(db, actor_user.id)
    if "employees.approve" in codes:
        return True
    if req.approver_user_id == actor_user.id:
        return True
    actor_emp = _resolve_user_employee(db, actor_user)
    if actor_emp is None:
        return False
    if req.approver_employee_id == actor_emp.id:
        return True
    if req.project_id is not None and inspect(db.connection()).has_table("project_managers"):
        is_pm = db.scalar(
            select(ProjectManager.id).where(
                ProjectManager.project_id == req.project_id,
                ProjectManager.manager_employee_id == actor_emp.id,
                ProjectManager.is_active.is_(True),
            )
        )
        if is_pm is not None:
            return True
    return False


def review_correction_request(
    db: Session,
    actor_user: User,
    request_id: UUID,
    *,
    decision: str,
    remarks: str | None = None,
) -> dict:
    """Approve or reject an attendance correction request; approved requests automatically update DailyAttendance."""
    if decision not in {"APPROVED", "REJECTED"}:
        raise HTTPException(422, "Invalid decision; must be APPROVED or REJECTED")

    req = db.get(AttendanceCorrectionRequest, request_id)
    if req is None:
        raise HTTPException(404, "Correction request not found")

    if not _can_review_correction_request(db, actor_user, req):
        raise HTTPException(403, "Only the assigned Project Manager or authorized approver can review this request")

    if req.status != "PENDING":
        raise HTTPException(422, f"Correction request is already {req.status.lower()}")

    app_tz = get_reminder_timezone()
    now_utc = datetime.now(UTC)

    req.status = decision
    req.reviewed_by_user_id = actor_user.id
    req.reviewed_at = now_utc
    req.review_remarks = (remarks or "").strip() or None

    if decision == "APPROVED":
        first_in_dt = datetime.combine(req.request_date, req.requested_in_time, tzinfo=app_tz)
        last_out_dt = datetime.combine(req.request_date, req.requested_out_time, tzinfo=app_tz)
        worked_seconds = max(0, int((last_out_dt - first_in_dt).total_seconds()))
        worked_minutes = worked_seconds // 60

        if worked_minutes >= 360:
            new_status = "present"
        elif worked_minutes >= 180:
            new_status = "half_day"
        else:
            new_status = "incomplete"

        daily = db.scalar(
            select(DailyAttendance).where(
                DailyAttendance.employee_id == req.employee_id,
                DailyAttendance.work_date == req.request_date,
            )
        )
        audit_entry = {
            "kind": "correction_approved",
            "correction_request_id": str(req.id),
            "requested_in_time": req.requested_in_time.strftime("%H:%M:%S"),
            "requested_out_time": req.requested_out_time.strftime("%H:%M:%S"),
            "worked_minutes": worked_minutes,
            "worked_seconds": worked_seconds,
            "new_status": new_status,
            "approved_by_user_id": str(actor_user.id),
            "approved_at": now_utc.isoformat(),
        }

        if daily is not None:
            audit_entry["previous_status"] = daily.status
            audit_entry["previous_worked_minutes"] = daily.worked_minutes
            daily.first_in = first_in_dt
            daily.last_out = last_out_dt
            daily.worked_minutes = worked_minutes
            daily.worked_seconds = worked_seconds
            daily.status = new_status
            daily.source = "manual"
            daily.manual_override = True
            daily.approved_by_user_id = actor_user.id
            daily.approved_at = now_utc
            daily.remarks = f"Approved correction: {req.reason}"
            daily.adjustment_history = [*(daily.adjustment_history or []), audit_entry]
        else:
            daily = DailyAttendance(
                employee_id=req.employee_id,
                work_date=req.request_date,
                first_in=first_in_dt,
                last_out=last_out_dt,
                worked_minutes=worked_minutes,
                worked_seconds=worked_seconds,
                status=new_status,
                source="manual",
                manual_override=True,
                approved_by_user_id=actor_user.id,
                approved_at=now_utc,
                remarks=f"Approved correction: {req.reason}",
                adjustment_history=[audit_entry],
            )
            db.add(daily)

    db.commit()
    db.refresh(req)

    emp = db.get(EmployeeEmploymentDetails, req.employee_id)
    project = db.get(Project, req.project_id) if req.project_id else None
    approver_emp = (
        db.get(EmployeeEmploymentDetails, req.approver_employee_id)
        if req.approver_employee_id
        else None
    )
    daily = db.scalar(
        select(DailyAttendance).where(
            DailyAttendance.employee_id == req.employee_id,
            DailyAttendance.work_date == req.request_date,
        )
    )
    return _serialize_correction_request(db, req, emp, project, approver_emp, daily)
