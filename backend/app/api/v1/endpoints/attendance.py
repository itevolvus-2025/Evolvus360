"""Read and import persisted employee attendance for HR and self-service views."""

from datetime import UTC, date, datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.v1.endpoints.biometric_mapping import require_hr_or_admin
from app.core.dependencies import get_current_user, require_permission_codes
from app.database.session import get_db
from app.models.attendance import AttendancePunch, DailyAttendance
from app.models.hrms import EmployeeEmploymentDetails, User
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
    send_daily_attendance_upload_reminders,
    send_pending_attendance_upload_reminders,
)
from app.services.authorization_service import apply_employee_scope
from app.services.work_session_service import to_app_tz
from app.utils.responses import success_response

router = APIRouter(prefix="/attendance", tags=["Attendance"])
Db = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]
Viewer = Annotated[User, Depends(require_permission_codes("employees.view"))]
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
    return to_app_tz(dt).strftime("%I:%M %p")


def _format_hm(minutes: int) -> str:
    safe_mins = max(0, int(minutes))
    return f"{safe_mins // 60:02d}h {safe_mins % 60:02d}m"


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
    all_dates = sorted(set(daily_by_date.keys()) | set(punches_by_date.keys()))

    days_payload: dict[str, dict] = {}
    for work_date in all_dates:
        daily = daily_by_date.get(work_date)
        day_punches = punches_by_date.get(work_date, [])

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

        first_in = (daily.first_in if daily else None) or in_punch
        last_out = (daily.last_out if daily else None) or out_punch
        if first_in is not None and last_out is not None:
            if to_app_tz(last_out, app_tz) < to_app_tz(first_in, app_tz):
                last_out = None

        status_val = daily.status if daily else ("present" if (first_in and last_out) else "incomplete")
        worked_minutes = daily.worked_minutes if daily else 0
        if worked_minutes == 0 and first_in is not None and last_out is not None and status_val in {"present", "half_day", "late"}:
            worked_minutes = max(0, int((to_app_tz(last_out, app_tz) - to_app_tz(first_in, app_tz)).total_seconds() // 60))

        if first_in is not None and last_out is not None and to_app_tz(last_out, app_tz) >= to_app_tz(first_in, app_tz):
            span_minutes = max(0, int((to_app_tz(last_out, app_tz) - to_app_tz(first_in, app_tz)).total_seconds() // 60))
            idle_minutes = max(0, span_minutes - worked_minutes)
        else:
            idle_minutes = 0

        source_key = daily.source if daily else "biometric"
        source_note = SOURCE_LABELS.get(source_key, "Attendance Record")
        if daily and daily.remarks:
            source_note = f"{source_note} ({daily.remarks})"

        days_payload[work_date.isoformat()] = {
            "date": work_date.isoformat(),
            "status": status_val,
            "in_time": _format_time_12h(first_in),
            "out_time": _format_time_12h(last_out),
            "worked_minutes": worked_minutes,
            "idle_minutes": idle_minutes,
            "worked_time": _format_hm(worked_minutes),
            "idle_time": _format_hm(idle_minutes),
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
):
    end = week_start + timedelta(days=7)
    employees = db.scalars(
        apply_employee_scope(
            db,
            user.id,
            select(EmployeeEmploymentDetails).where(
                EmployeeEmploymentDetails.deleted_at.is_(None),
                EmployeeEmploymentDetails.employment_status.in_(["ACTIVE", "ON_LEAVE"]),
            ),
        ).order_by(
            EmployeeEmploymentDetails.first_name, EmployeeEmploymentDetails.last_name
        )
    ).all()
    employee_ids = [employee.id for employee in employees]
    attendance = (
        db.scalars(
            select(DailyAttendance).where(
                DailyAttendance.employee_id.in_(employee_ids),
                DailyAttendance.work_date >= week_start,
                DailyAttendance.work_date < end,
            )
        ).all()
        if employee_ids
        else []
    )
    by_employee: dict[str, dict[str, str]] = {}
    for day in attendance:
        by_employee.setdefault(str(day.employee_id), {})[
            day.work_date.isoformat()
        ] = day.status
    return success_response(
        "Weekly attendance",
        {
            "week_start": week_start.isoformat(),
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


@router.get("/upload-history", response_model=ApiResponse[list[dict]])
def attendance_upload_history(
    db: Db,
    user: Viewer,
    limit: int = Query(default=50, ge=1, le=200),
):
    """Return tracked attendance Excel upload logs ordered newest-first."""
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
