"""Read and import persisted employee attendance for HR and self-service views."""

from datetime import UTC, date, datetime, timedelta
from typing import Annotated
from math import ceil
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import func, inspect, or_, select
from sqlalchemy.orm import Session

from app.api.v1.endpoints.biometric_mapping import require_hr_or_admin
from app.core.dependencies import get_current_user, require_permission_codes
from app.database.session import get_db
from app.models.attendance import AttendancePunch, DailyAttendance, WorkSession
from app.models.hrms import EmployeeEmploymentDetails, User
from app.models.leave import LeavePolicy
from app.schemas.auth import ApiResponse
from app.services.attendance_import_service import (
    correct_finalized_attendance as save_attendance_correction,
    finalize_attendance as finalize_attendance_service,
    import_parsed_attendance,
    parse_attendance_workbook,
    read_xlsx_upload,
)
from app.services.attendance_reminder_service import (
    get_pending_upload_status,
    get_reminder_schedule_info,
    get_reminder_timezone,
    get_upload_history,
    get_upload_history_paginated,
    send_daily_attendance_upload_reminders,
    send_pending_attendance_upload_reminders,
)
from app.services.authorization_service import (
    apply_employee_scope,
    effective_permission_codes,
    has_super_admin_role,
)
from app.services.timesheet_service import (
    compute_team_attendance_kpis,
    create_correction_request,
    list_my_correction_requests,
    withdraw_correction_request,
)
from app.services.work_session_service import (
    _auto_close_minutes,
    auto_close_stale_running_sessions,
    to_app_tz,
)
from app.utils.responses import success_response

router = APIRouter(prefix="/attendance", tags=["Attendance"])
Db = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]


def _require_attendance_team_viewer(user: CurrentUser, db: Db) -> User:
    if has_super_admin_role(db, user.id):
        return user
    codes = effective_permission_codes(db, user.id)
    if "employees.view" in codes or "attendance.team.view" in codes:
        return user
    raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient permission")


Viewer = Annotated[User, Depends(_require_attendance_team_viewer)]
Manager = Annotated[User, Depends(require_permission_codes("employees.manage"))]


def _resolve_user_employee(
    db: Session, user: User
) -> EmployeeEmploymentDetails | None:
    """Resolve the active/non-deleted employee record belonging strictly to this user."""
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


def _format_time_12h(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return to_app_tz(dt).strftime("%I:%M:%S %p")


def _format_hms(total_seconds: int) -> str:
    safe_secs = max(0, int(total_seconds))
    hours = safe_secs // 3600
    rem = safe_secs % 3600
    return f"{hours:02d}h {rem // 60:02d}m {rem % 60:02d}s"


def _format_hm(minutes: int) -> str:
    return _format_hms(max(0, int(minutes)) * 60)


SOURCE_LABELS = {
    "biometric": "Biometric Attendance",
    "manual": "Manual / Correction",
    "work_session": "Work Session",
    "combined": "Biometric + Work Session",
}


def _parse_month_bounds(month: str | None) -> tuple[str, date, date]:
    app_tz = get_reminder_timezone()
    target_month = month or to_app_tz(datetime.now(UTC), app_tz).date().strftime("%Y-%m")
    try:
        year_str, mon_str = target_month.split("-")
        year = int(year_str)
        mon = int(mon_str)
        month_start = date(year, mon, 1)
    except ValueError as exc:
        raise HTTPException(422, "Invalid month parameter; expected YYYY-MM") from exc

    next_month_start = (
        date(year + 1, 1, 1) if mon == 12 else date(year, mon + 1, 1)
    )
    return target_month, month_start, next_month_start


def _available_months_for_employee(
    db: Session,
    employee_id: UUID,
    target_month: str,
) -> list[dict[str, str]]:
    app_tz = get_reminder_timezone()
    today_local = to_app_tz(datetime.now(UTC), app_tz).date()
    base_first = date(today_local.year, today_local.month, 1)

    month_keys: set[str] = {target_month}
    for offset in range(-10, 2):
        total_months = (base_first.year * 12 + (base_first.month - 1)) + offset
        y, m0 = divmod(total_months, 12)
        month_keys.add(f"{y:04d}-{m0 + 1:02d}")

    recorded_dates = db.scalars(
        select(DailyAttendance.work_date)
        .where(DailyAttendance.employee_id == employee_id)
        .distinct()
    ).all()
    for work_date in recorded_dates:
        month_keys.add(work_date.strftime("%Y-%m"))

    recorded_punches = db.scalars(
        select(AttendancePunch.punched_at).where(
            AttendancePunch.employee_id == employee_id
        )
    ).all()
    for punched_at in recorded_punches:
        month_keys.add(to_app_tz(punched_at, app_tz).strftime("%Y-%m"))

    options: list[dict[str, str]] = []
    for ym in sorted(month_keys):
        y_str, m_str = ym.split("-")
        label = date(int(y_str), int(m_str), 1).strftime("%b %Y")
        options.append({"value": ym, "label": label})
    return options


def _build_monthly_attendance_payload(
    db: Session,
    employee: EmployeeEmploymentDetails,
    target_month: str,
    month_start: date,
    next_month_start: date,
) -> dict:
    daily_rows = db.scalars(
        select(DailyAttendance)
        .where(
            DailyAttendance.employee_id == employee.id,
            DailyAttendance.work_date >= month_start,
            DailyAttendance.work_date < next_month_start,
        )
        .order_by(DailyAttendance.work_date)
    ).all()

    app_tz = get_reminder_timezone()
    punch_rows = db.scalars(
        select(AttendancePunch)
        .where(
            AttendancePunch.employee_id.in_([employee.id]),
            AttendancePunch.punched_at
            >= datetime(month_start.year, month_start.month, month_start.day, tzinfo=app_tz),
            AttendancePunch.punched_at
            < datetime(
                next_month_start.year,
                next_month_start.month,
                next_month_start.day,
                tzinfo=app_tz,
            ),
        )
        .order_by(AttendancePunch.punched_at)
    ).all()

    punches_by_date: dict[date, list[AttendancePunch]] = {}
    for punch in punch_rows:
        punch_dt = to_app_tz(punch.punched_at, app_tz)
        punches_by_date.setdefault(punch_dt.date(), []).append(punch)

    daily_by_date: dict[date, DailyAttendance] = {
        row.work_date: row for row in daily_rows
    }

    sessions_by_date: dict[date, list[WorkSession]] = {}
    if inspect(db.connection()).has_table("work_sessions"):
        ws_filter = (
            or_(
                WorkSession.employee_id == employee.id,
                WorkSession.user_id == employee.user_id,
            )
            if employee.user_id is not None
            else (WorkSession.employee_id == employee.id)
        )
        session_rows = db.scalars(
            select(WorkSession)
            .where(
                ws_filter,
                WorkSession.work_date >= month_start,
                WorkSession.work_date < next_month_start,
            )
            .order_by(WorkSession.started_at)
        ).all()
        for ws in session_rows:
            sessions_by_date.setdefault(ws.work_date, []).append(ws)

    all_dates = sorted(
        set(daily_by_date.keys())
        | set(punches_by_date.keys())
        | set(sessions_by_date.keys())
    )
    now_local = datetime.now(app_tz)
    max_session_mins = _auto_close_minutes()

    days_payload: dict[str, dict] = {}
    for work_date in all_dates:
        daily = daily_by_date.get(work_date)
        day_punches = punches_by_date.get(work_date, [])
        day_sessions = sessions_by_date.get(work_date, [])
        running_sess = next(
            (s for s in reversed(day_sessions) if s.status == "Running"), None
        )

        in_punch = next(
            (p.punched_at for p in day_punches if p.punch_type == "IN"), None
        )
        out_punch = next(
            (p.punched_at for p in reversed(day_punches) if p.punch_type == "OUT"), None
        )
        if in_punch is None and day_punches:
            in_punch = day_punches[0].punched_at
        if out_punch is None and len(day_punches) > 1:
            out_punch = day_punches[-1].punched_at

        session_first_in = day_sessions[0].started_at if day_sessions else None
        session_last_out = next(
            (s.ended_at for s in reversed(day_sessions) if s.ended_at is not None),
            None,
        )

        first_in = (daily.first_in if daily else None) or in_punch or session_first_in
        if (
            first_in is not None
            and session_first_in is not None
            and to_app_tz(session_first_in, app_tz) < to_app_tz(first_in, app_tz)
        ):
            first_in = session_first_in
        last_out = (daily.last_out if daily else None) or out_punch or session_last_out
        if first_in is not None and last_out is not None:
            if to_app_tz(last_out, app_tz) < to_app_tz(first_in, app_tz):
                last_out = None

        status_val = (
            daily.status
            if daily
            else ("present" if (first_in and last_out) else "incomplete")
        )
        stored_secs = getattr(daily, "worked_seconds", 0) or 0 if daily else 0
        worked_seconds = (
            stored_secs
            if stored_secs > 0
            else (max(0, daily.worked_minutes) * 60 if daily else 0)
        )
        if worked_seconds == 0 and first_in is not None and last_out is not None and status_val in {"present", "half_day", "late"}:
            worked_seconds = max(0, int((to_app_tz(last_out, app_tz) - to_app_tz(first_in, app_tz)).total_seconds()))

        if running_sess is not None and running_sess.ended_at is None:
            started_local = to_app_tz(running_sess.started_at, app_tz)
            live_secs = min(
                max_session_mins * 60,
                max(0, int((now_local - started_local).total_seconds())),
            )
            worked_seconds = max(0, worked_seconds + live_secs)

        if first_in is not None and last_out is not None and to_app_tz(last_out, app_tz) >= to_app_tz(first_in, app_tz):
            span_seconds = max(0, int((to_app_tz(last_out, app_tz) - to_app_tz(first_in, app_tz)).total_seconds()))
            idle_seconds = max(0, span_seconds - worked_seconds)
        else:
            idle_seconds = 0

        worked_minutes = worked_seconds // 60
        idle_minutes = idle_seconds // 60

        source_key = daily.source if daily else ("work_session" if day_sessions else "biometric")
        source_note = SOURCE_LABELS.get(source_key, "Attendance Record")
        if daily and daily.remarks:
            source_note = f"{source_note} ({daily.remarks})"
        if running_sess is not None:
            started_label = _format_time_12h(running_sess.started_at)
            source_note = f"{source_note} • Session Running (started {started_label})"

        days_payload[work_date.isoformat()] = {
            "date": work_date.isoformat(),
            "status": status_val,
            "in_time": _format_time_12h(first_in),
            "out_time": _format_time_12h(last_out),
            "worked_minutes": worked_minutes,
            "worked_seconds": worked_seconds,
            "idle_minutes": idle_minutes,
            "idle_seconds": idle_seconds,
            "worked_time": _format_hms(worked_seconds),
            "idle_time": _format_hms(idle_seconds),
            "source": source_key,
            "source_note": source_note,
            "remarks": daily.remarks if daily else None,
        }

    emp_name = " ".join(
        filter(
            None,
            [employee.first_name, employee.middle_name, employee.last_name],
        )
    )
    month_end = next_month_start - timedelta(days=1)
    active_leave_policy = db.scalar(
        select(LeavePolicy)
        .where(
            LeavePolicy.effective_date <= month_end,
            LeavePolicy.financial_year_start <= month_start,
            LeavePolicy.financial_year_end >= month_end,
        )
        .order_by(LeavePolicy.effective_date.desc(), LeavePolicy.version.desc())
    )
    from app.services.leave_service import (
        WEEKDAY_NAMES,
        weekly_off_weekdays,
    )

    weekly_off_days = [
        WEEKDAY_NAMES[index]
        for index in sorted(weekly_off_weekdays(active_leave_policy))
    ]
    holiday_rows = (active_leave_policy.settings or {}).get("public_holidays", []) if active_leave_policy else []
    holidays = []
    for holiday in holiday_rows:
        if isinstance(holiday, dict):
            start_value = holiday.get("date")
            end_value = holiday.get("end_date", start_value)
            name = holiday.get("name") or "Public holiday"
        else:
            start_value = end_value = holiday
            name = "Public holiday"
        if not isinstance(start_value, str) or not isinstance(end_value, str):
            continue
        try:
            start_date = date.fromisoformat(start_value)
            end_date = date.fromisoformat(end_value)
        except ValueError:
            continue
        if end_date < start_date or end_date < month_start or start_date >= next_month_start:
            continue
        holidays.append({
            "date": max(start_date, month_start).isoformat(),
            "end_date": min(end_date, month_end).isoformat(),
            "name": str(name),
        })
    return {
        "month": target_month,
        "has_employee_profile": True,
        "employee": {
            "id": str(employee.id),
            "name": emp_name,
            "employee_code": employee.employee_code,
            "department": employee.department_name,
            "designation": employee.designation,
        },
        "available_months": _available_months_for_employee(
            db, employee.id, target_month
        ),
        "weekly_off_days": weekly_off_days,
        "holidays": holidays,
        "days": days_payload,
    }


@router.get("/my", response_model=ApiResponse[dict])
def my_attendance(
    db: Db,
    user: CurrentUser,
    month: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
):
    """Return monthly persisted attendance records strictly for the authenticated user's employee profile."""
    target_month, month_start, next_month_start = _parse_month_bounds(month)

    employee = _resolve_user_employee(db, user)
    if employee is None:
        return success_response(
            "My attendance",
            {
                "month": target_month,
                "has_employee_profile": False,
                "employee": None,
                "available_months": [],
                "days": {},
            },
        )

    if inspect(db.connection()).has_table("work_sessions"):
        auto_close_stale_running_sessions(db, user.id, commit=True)

    return success_response(
        "My attendance",
        _build_monthly_attendance_payload(
            db, employee, target_month, month_start, next_month_start
        ),
    )


@router.get("/employees/{employee_id}/monthly", response_model=ApiResponse[dict])
def employee_monthly_attendance(
    employee_id: UUID,
    db: Db,
    user: Viewer,
    month: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
):
    """Return monthly persisted attendance records for a scoped employee selected by HR/manager."""
    target_month, month_start, next_month_start = _parse_month_bounds(month)
    employee = db.scalar(
        apply_employee_scope(
            db,
            user.id,
            select(EmployeeEmploymentDetails).where(
                EmployeeEmploymentDetails.id == employee_id,
                EmployeeEmploymentDetails.deleted_at.is_(None),
            ),
        )
    )
    if employee is None:
        raise HTTPException(404, "Employee not found")

    if employee.user_id is not None and inspect(db.connection()).has_table("work_sessions"):
        auto_close_stale_running_sessions(db, employee.user_id, commit=True)

    return success_response(
        "Employee monthly attendance",
        _build_monthly_attendance_payload(
            db, employee, target_month, month_start, next_month_start
        ),
    )


@router.get("/weekly", response_model=ApiResponse[dict])
def weekly_attendance(
    db: Db,
    user: Viewer,
    week_start: date = Query(),
    search: str | None = None,
    page: Annotated[int | None, Query(ge=1)] = None,
    page_size: Annotated[int, Query(ge=1, le=100)] = 10,
):
    end = week_start + timedelta(days=7)
    app_tz = get_reminder_timezone()
    today_local = to_app_tz(datetime.now(UTC), app_tz).date()

    base_stmt = apply_employee_scope(
        db,
        user.id,
        select(EmployeeEmploymentDetails)
        .join(User, User.id == EmployeeEmploymentDetails.user_id)
        .where(
            EmployeeEmploymentDetails.deleted_at.is_(None),
            EmployeeEmploymentDetails.employment_status.in_(["ACTIVE", "ON_LEAVE"]),
            User.is_active.is_(True),
            User.account_status == "ACTIVE",
        ),
    )

    all_scoped_employees = list(db.scalars(base_stmt).all())
    all_scoped_ids = [emp.id for emp in all_scoped_employees]
    all_week_attendance = list(
        db.scalars(
            select(DailyAttendance).where(
                DailyAttendance.employee_id.in_(all_scoped_ids),
                DailyAttendance.work_date >= week_start,
                DailyAttendance.work_date < end,
            )
        ).all()
        if all_scoped_ids
        else []
    )
    summary_payload = compute_team_attendance_kpis(
        db,
        all_scoped_employees,
        all_week_attendance,
        today_local=today_local,
    )

    filtered_stmt = base_stmt
    term = (search or "").strip()
    if term:
        like_term = f"%{term}%"
        full_name_expr = func.trim(
            func.concat(
                func.coalesce(EmployeeEmploymentDetails.first_name, ""),
                " ",
                func.coalesce(EmployeeEmploymentDetails.last_name, ""),
            )
        )
        filtered_stmt = filtered_stmt.where(
            or_(
                EmployeeEmploymentDetails.first_name.ilike(like_term),
                EmployeeEmploymentDetails.middle_name.ilike(like_term),
                EmployeeEmploymentDetails.last_name.ilike(like_term),
                full_name_expr.ilike(like_term),
                EmployeeEmploymentDetails.employee_code.ilike(like_term),
                EmployeeEmploymentDetails.biometric_employee_code.ilike(like_term),
                EmployeeEmploymentDetails.designation.ilike(like_term),
            )
        )

    ordered_stmt = filtered_stmt.order_by(
        EmployeeEmploymentDetails.first_name, EmployeeEmploymentDetails.last_name
    )
    if page is not None:
        total = db.scalar(
            select(func.count()).select_from(filtered_stmt.subquery())
        ) or 0
        employees = db.scalars(
            ordered_stmt.offset((page - 1) * page_size).limit(page_size)
        ).all()
    else:
        employees = db.scalars(ordered_stmt).all()
        total = len(employees)

    employee_ids = [employee.id for employee in employees]
    attendance = (
        [d for d in all_week_attendance if d.employee_id in set(employee_ids)]
        if employee_ids
        else []
    )
    by_employee: dict[str, dict[str, str]] = {}
    for day in attendance:
        by_employee.setdefault(str(day.employee_id), {})[
            day.work_date.isoformat()
        ] = day.status
    effective_page = page or 1
    effective_size = page_size if page is not None else max(1, total)
    return success_response(
        "Weekly attendance",
        {
            "week_start": week_start.isoformat(),
            "total": total,
            "page": effective_page,
            "page_size": effective_size,
            "total_pages": max(1, ceil(total / effective_size)) if total else 1,
            "summary": summary_payload,
            "employees": [
                {
                    "id": str(employee.id),
                    "name": " ".join(
                        filter(
                            None,
                            [
                                employee.first_name,
                                employee.middle_name,
                                employee.last_name,
                            ],
                        )
                    ),
                    "employee_code": employee.employee_code,
                    "biometric_employee_code": employee.biometric_employee_code,
                    "employment_status": employee.employment_status,
                    "designation": employee.designation,
                    "days": by_employee.get(str(employee.id), {}),
                }
                for employee in employees
            ],
        },
    )


@router.post("/import", response_model=ApiResponse[dict])
def import_attendance_excel(
    file: Annotated[UploadFile, File()],
    db: Db,
    user: Manager,
):
    """Validate Excel columns/names/dates directly and save attendance for matching active employees."""
    require_hr_or_admin(user)
    contents = read_xlsx_upload(file)
    parsed = parse_attendance_workbook(contents, require_attendance=True)
    summary = import_parsed_attendance(
        db,
        parsed,
        user,
        match_by_name_first=True,
        file_name=file.filename,
        upload_source="hr_portal",
    )
    return success_response(
        "Attendance imported",
        {
            "row_count": parsed.source_row_count,
            **summary,
        },
    )


@router.post("/finalize", response_model=ApiResponse[dict])
def finalize_attendance(
    db: Db,
    user: Manager,
    from_date: date = Query(),
    to_date: date = Query(),
    employee_id: UUID | None = None,
):
    """Approve and finalize calculated attendance for a date range."""
    require_hr_or_admin(user)
    if to_date < from_date:
        raise HTTPException(422, "End date must be on or after start date")
    return success_response("Attendance finalized", {"finalized_count": finalize_attendance_service(db, user, from_date, to_date, employee_id)})


@router.post("/{attendance_id}/correction", response_model=ApiResponse[dict])
def correct_finalized_attendance(
    attendance_id: int,
    payload: dict,
    db: Db,
    user: Manager,
):
    """Apply an audited HR correction and reset approval for re-finalization."""
    require_hr_or_admin(user)
    result = save_attendance_correction(db, attendance_id, user, payload)
    return success_response("Attendance correction saved; record requires re-finalization", result)


@router.post("/public-import", response_model=ApiResponse[dict])
def public_import_attendance_excel(
    file: Annotated[UploadFile, File()],
    db: Db,
):
    """Public Excel attendance upload endpoint for the standalone HR upload link (no login required)."""
    contents = read_xlsx_upload(file)
    parsed = parse_attendance_workbook(contents, require_attendance=True)
    summary = import_parsed_attendance(
        db,
        parsed,
        actor=None,
        match_by_name_first=True,
        file_name=file.filename,
        upload_source="public_link",
    )
    return success_response(
        "Attendance imported",
        {
            "row_count": parsed.source_row_count,
            **summary,
        },
    )


@router.get("/upload-reminder-config", response_model=ApiResponse[dict])
def attendance_upload_reminder_config(db: Db, user: Manager):
    """Return configured daily 10 AM upload reminder schedule and HR recipients."""
    require_hr_or_admin(user)
    return success_response(
        "Attendance upload reminder config",
        get_reminder_schedule_info(db),
    )


@router.post("/send-upload-reminder", response_model=ApiResponse[dict])
def trigger_attendance_upload_reminder(db: Db, user: Manager):
    """Send the attendance upload page link email immediately to HR role users and configured emails."""
    require_hr_or_admin(user)
    result = send_daily_attendance_upload_reminders(db, force=True)
    return success_response("Attendance upload reminder processed", result)


@router.get("/upload-history", response_model=ApiResponse[list[dict] | dict])
def attendance_upload_history(
    db: Db,
    user: Viewer,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    search: str | None = None,
    page: Annotated[int | None, Query(ge=1)] = None,
    page_size: Annotated[int, Query(ge=1, le=100)] = 10,
):
    """Return tracked attendance Excel upload logs ordered newest-first (optionally paginated/filtered)."""
    if page is not None:
        return success_response(
            "Attendance upload history",
            get_upload_history_paginated(
                db, search=search, page=page, page_size=page_size
            ),
        )
    return success_response(
        "Attendance upload history",
        get_upload_history(db, limit=limit),
    )


@router.get("/pending-upload-status", response_model=ApiResponse[dict])
def attendance_pending_upload_status(db: Db, user: Manager):
    """Return pending attendance timesheet dates and every-2-days reminder configuration."""
    require_hr_or_admin(user)
    return success_response(
        "Pending attendance upload status",
        get_pending_upload_status(db),
    )


@router.post("/send-pending-upload-reminder", response_model=ApiResponse[dict])
def trigger_pending_attendance_upload_reminder(db: Db, user: Manager):
    """Check pending attendance uploads and dispatch the pending reminder email to HR."""
    require_hr_or_admin(user)
    result = send_pending_attendance_upload_reminders(db, force=True)
    return success_response("Pending attendance reminder processed", result)


class CorrectionRequestCreatePayload(BaseModel):
    correct_date: date
    start_time: str = Field(min_length=4, max_length=20)
    end_time: str = Field(min_length=4, max_length=20)
    reason: str = Field(min_length=1, max_length=1000)


@router.get("/correction-requests/my", response_model=ApiResponse[list[dict] | dict])
def my_correction_requests(
    db: Db,
    user: CurrentUser,
    search: str | None = None,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    page: Annotated[int | None, Query(ge=1)] = None,
    page_size: Annotated[int, Query(ge=1, le=100)] = 10,
):
    """Return attendance correction requests submitted by the authenticated employee."""
    return success_response(
        "My correction requests",
        list_my_correction_requests(
            db,
            user,
            search=search,
            status_filter=status_filter,
            page=page,
            page_size=page_size,
        ),
    )


@router.post("/correction-requests", response_model=ApiResponse[dict])
def submit_correction_request(
    payload: CorrectionRequestCreatePayload,
    db: Db,
    user: CurrentUser,
):
    """Submit an attendance correction request routed to the employee's Project Manager."""
    created = create_correction_request(
        db,
        user,
        request_date=payload.correct_date,
        in_time_str=payload.start_time,
        out_time_str=payload.end_time,
        reason=payload.reason,
    )
    return success_response("Correction request submitted", created)


@router.post("/correction-requests/{request_id}/withdraw", response_model=ApiResponse[dict])
def withdraw_my_correction_request(
    request_id: UUID,
    db: Db,
    user: CurrentUser,
):
    """Withdraw a pending correction request submitted by the authenticated employee."""
    updated = withdraw_correction_request(db, user, request_id)
    return success_response("Correction request withdrawn", updated)
