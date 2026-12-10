"""Work session lifecycle, email OTP verification, and biometric+session attendance merging."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, time, timedelta
import hashlib
import hmac
import json
import logging
import secrets
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy import inspect, or_, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.session import SessionLocal
from app.models.attendance import (
    AttendancePunch,
    DailyAttendance,
    WorkSession,
    WorkSessionOtp,
)
from app.models.hrms import EmployeeEmploymentDetails, User
from app.services import email_dispatch
from app.services.attendance_reminder_service import get_reminder_timezone

logger = logging.getLogger(__name__)

VALID_WORK_LOCATIONS = ("Office", "Work from Home", "Client Site")
WORK_SESSION_OTP_DISPLAY_SECONDS = 45
WORK_SESSION_OTP_BACKEND_TTL_SECONDS = 65
WORK_SESSION_OTP_MAX_ATTEMPTS = 5
WORK_SESSION_AUTO_CLOSE_MINUTES = 540
FULL_DAY_MINUTES = 420
HALF_DAY_MINUTES = 180

OTP_TEMPLATE_KEY = "WORK_SESSION_OTP"
OTP_TEMPLATE_SUBJECT = "Verification OTP ($otp_code) to $action_label work session"
OTP_TEMPLATE_HTML = (
    '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
    '<meta name="viewport" content="width=device-width,initial-scale=1">'
    "<title>Evolvus 360</title></head>"
    '<body style="margin:0;padding:0;background:#F3F6FC;">'
    '<div style="display:none;max-height:0;overflow:hidden;opacity:0;">'
    "Your verification OTP is $otp_code.</div>"
    '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="#F3F6FC">'
    '<tr><td align="center" style="padding:32px 12px;">'
    '<table role="presentation" width="560" cellpadding="0" cellspacing="0" border="0" '
    'style="width:100%;max-width:560px;background:#FFFFFF;border:1px solid #E2E8F0;border-top:4px solid #2563EB;border-radius:12px;">'
    '<tr><td style="padding:26px 36px 18px;border-bottom:1px solid #E2E8F0;'
    'font-family:\'Poppins\',\'Segoe UI\',Helvetica,Arial,sans-serif;font-size:24px;font-weight:600;color:#0F172A;">'
    'evolvus <span style="color:#5BAA2D;">360</span></td></tr>'
    '<tr><td style="padding:30px 36px 20px;font-family:\'Poppins\',\'Segoe UI\',Helvetica,Arial,sans-serif;">'
    '<h1 style="margin:0 0 16px;font-size:22px;line-height:30px;font-weight:600;color:#0F172A;">'
    "Work Session Verification OTP</h1>"
    '<p style="margin:0 0 14px;font-size:15px;line-height:24px;color:#334155;">Dear $employee_name,</p>'
    '<p style="margin:0 0 14px;font-size:15px;line-height:24px;color:#334155;">'
    "Use the 6-digit verification code below to <strong>$action_label</strong> your "
    "<strong>$work_location</strong> work session in Evolvus 360.</p>"
    '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:22px 0;">'
    '<tr><td align="center" style="background:#EFF6FF;border:1px solid #BFDBFE;border-radius:10px;padding:18px 24px;'
    'font-family:\'Cascadia Mono\',\'Roboto Mono\',Consolas,monospace;font-size:30px;font-weight:700;'
    'letter-spacing:8px;color:#1D4ED8;">$otp_code</td></tr></table>'
    '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:8px 0 18px;">'
    '<tr><td style="background:#EFF6FF;border-left:4px solid #2563EB;border-radius:6px;padding:12px 16px;'
    'font-size:13px;line-height:20px;color:#1E3A8A;font-family:\'Poppins\',\'Segoe UI\',Helvetica,Arial,sans-serif;">'
    "This verification code expires in <strong>$expiry_seconds seconds</strong>. "
    "For your security, do not share this OTP with anyone.</td></tr></table>"
    '<p style="margin:14px 0 0;font-size:13px;line-height:20px;color:#64748B;">'
    "If you did not request to $action_label a work session, please ignore this message or notify your administrator.</p>"
    "</td></tr>"
    '<tr><td style="padding:18px 36px 26px;border-top:1px solid #E2E8F0;background:#F8FAFC;border-radius:0 0 12px 12px;'
    'font-family:\'Poppins\',\'Segoe UI\',Helvetica,Arial,sans-serif;font-size:12px;line-height:18px;color:#64748B;">'
    "This is an automated message from Evolvus 360. Please do not reply to this email.<br>"
    "&copy; Evolvus 360. All rights reserved.</td></tr>"
    "</table></td></tr></table></body></html>"
)
OTP_TEMPLATE_TEXT = (
    "Dear $employee_name,\n\n"
    "Your Evolvus 360 verification OTP to $action_label your $work_location work session is:\n\n"
    "$otp_code\n\n"
    "This code expires in $expiry_seconds seconds. Do not share it with anyone.\n\n"
    "Regards,\n"
    "Evolvus 360 Team"
)


def to_app_tz(dt: datetime, app_tz: ZoneInfo | None = None) -> datetime:
    tz = app_tz or get_reminder_timezone()
    if dt.tzinfo is None:
        return dt.replace(tzinfo=tz)
    return dt.astimezone(tz)


def ensure_work_session_otp_template(db: Session) -> None:
    """Create or update the WORK_SESSION_OTP email template when email_templates exists."""
    if not inspect(db.connection()).has_table("email_templates"):
        return
    required_vars = json.dumps(
        ["employee_name", "otp_code", "action_label", "work_location", "expiry_seconds"]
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
            "template_key": OTP_TEMPLATE_KEY,
            "name": "Work session verification OTP",
            "subject": OTP_TEMPLATE_SUBJECT,
            "body_html": OTP_TEMPLATE_HTML,
            "body_text": OTP_TEMPLATE_TEXT,
            "description": "6-digit verification OTP sent before starting or stopping a work session.",
            "required_variables": required_vars,
            "allow_custom_subject": True,
            "is_active": True,
        },
    )
    db.flush()


def resolve_user_employee(db: Session, user: User) -> EmployeeEmploymentDetails | None:
    employee = db.scalar(
        select(EmployeeEmploymentDetails).where(
            EmployeeEmploymentDetails.user_id == user.id,
            EmployeeEmploymentDetails.deleted_at.is_(None),
        )
    )
    if employee is not None:
        return employee
    if getattr(user, "email", None):
        from sqlalchemy import func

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


def _hash_otp(user_id: UUID, otp: str) -> str:
    settings = get_settings()
    secret = (
        settings.jwt_secret_key.get_secret_value()
        if settings.jwt_secret_key
        else (settings.secret_key.get_secret_value() if settings.secret_key else "evolvus-otp-key")
    )
    return hmac.new(
        secret.encode("utf-8"),
        f"{user_id}:{otp}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _format_display_date(d: date) -> str:
    return d.strftime("%d %b %Y")


def _format_display_time(dt: datetime | None, app_tz: ZoneInfo | None = None) -> str:
    if dt is None:
        return "—"
    return to_app_tz(dt, app_tz).strftime("%I:%M:%S %p")


def _format_duration_seconds(seconds: int) -> str:
    secs = max(0, int(seconds))
    hours = secs // 3600
    rem = secs % 3600
    return f"{hours:02d}h {rem // 60:02d}m {rem % 60:02d}s"


def _format_duration(minutes: int) -> str:
    return _format_duration_seconds(max(0, int(minutes)) * 60)


def _session_duration_seconds(session_obj: WorkSession, app_tz: ZoneInfo) -> int:
    stored_secs = getattr(session_obj, "duration_seconds", 0) or 0
    if stored_secs > 0:
        return max(0, int(stored_secs))
    if session_obj.ended_at is not None:
        started_local = to_app_tz(session_obj.started_at, app_tz)
        ended_local = to_app_tz(session_obj.ended_at, app_tz)
        if ended_local >= started_local:
            return max(0, int((ended_local - started_local).total_seconds()))
    return max(0, int(session_obj.duration_minutes or 0) * 60)


def _serialize_session(session_obj: WorkSession, app_tz: ZoneInfo | None = None) -> dict:
    tz = app_tz or get_reminder_timezone()
    started_local = to_app_tz(session_obj.started_at, tz)
    ended_local = to_app_tz(session_obj.ended_at, tz) if session_obj.ended_at else None
    dur_secs = _session_duration_seconds(session_obj, tz)
    return {
        "id": str(session_obj.id),
        "date": _format_display_date(session_obj.work_date),
        "workDate": session_obj.work_date.isoformat(),
        "startTime": started_local.strftime("%I:%M:%S %p"),
        "endTime": ended_local.strftime("%I:%M:%S %p") if ended_local else "—",
        "startedAtMs": int(started_local.timestamp() * 1000),
        "endedAtMs": int(ended_local.timestamp() * 1000) if ended_local else None,
        "durationMinutes": dur_secs // 60,
        "durationSeconds": dur_secs,
        "duration": _format_duration_seconds(dur_secs),
        "location": session_obj.location,
        "status": session_obj.status,
    }


def _merge_intervals(intervals: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    cleaned = sorted((s, e) for s, e in intervals if e > s)
    if not cleaned:
        return []
    merged: list[tuple[datetime, datetime]] = [cleaned[0]]
    for start, end in cleaned[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return merged


def merge_daily_attendance(
    db: Session,
    employee_id: UUID,
    work_date: date,
) -> DailyAttendance | None:
    """Combine biometric machine punches/attendance with work sessions for (employee_id, work_date)."""
    app_tz = get_reminder_timezone()
    existing_daily = db.scalar(
        select(DailyAttendance).where(
            DailyAttendance.employee_id == employee_id,
            DailyAttendance.work_date == work_date,
        )
    )
    if existing_daily is not None and existing_daily.manual_override:
        return existing_daily
    if existing_daily is not None and existing_daily.finalized_at is not None:
        return existing_daily

    # Recover preserved biometric base snapshot if present
    history = list(existing_daily.adjustment_history or []) if existing_daily else []
    bio_base = next(
        (item for item in history if isinstance(item, dict) and item.get("kind") == "biometric_base"),
        None,
    )

    day_start = datetime.combine(work_date, time.min, tzinfo=app_tz)
    day_end = day_start + timedelta(days=1)

    punches = db.scalars(
        select(AttendancePunch)
        .where(
            AttendancePunch.employee_id == employee_id,
            AttendancePunch.source == "biometric",
            AttendancePunch.punched_at >= day_start,
            AttendancePunch.punched_at < day_end,
        )
        .order_by(AttendancePunch.punched_at)
    ).all()

    bio_in: datetime | None = None
    bio_out: datetime | None = None
    bio_secs = 0
    bio_idle_secs = 0
    bio_status: str | None = None

    if bio_base is not None:
        if bio_base.get("first_in"):
            bio_in = to_app_tz(datetime.fromisoformat(bio_base["first_in"]), app_tz)
        if bio_base.get("last_out"):
            bio_out = to_app_tz(datetime.fromisoformat(bio_base["last_out"]), app_tz)
        if bio_base.get("worked_seconds") is not None:
            bio_secs = max(0, int(bio_base.get("worked_seconds") or 0))
        else:
            bio_secs = max(0, int(bio_base.get("worked_minutes") or 0) * 60)
        bio_status = bio_base.get("status")
        if bio_in and bio_out and bio_out >= bio_in:
            bio_span_secs = int((bio_out - bio_in).total_seconds())
            bio_idle_secs = max(0, bio_span_secs - bio_secs)
    elif punches:
        in_p = next((p.punched_at for p in punches if p.punch_type == "IN"), punches[0].punched_at)
        out_p = next((p.punched_at for p in reversed(punches) if p.punch_type == "OUT"), None)
        if out_p is None and len(punches) > 1:
            out_p = punches[-1].punched_at
        bio_in = to_app_tz(in_p, app_tz)
        bio_out = to_app_tz(out_p, app_tz) if out_p else None
        if bio_in and bio_out and bio_out >= bio_in:
            bio_secs = int((bio_out - bio_in).total_seconds())
    elif existing_daily is not None and existing_daily.source == "biometric":
        bio_in = to_app_tz(existing_daily.first_in, app_tz) if existing_daily.first_in else None
        bio_out = to_app_tz(existing_daily.last_out, app_tz) if existing_daily.last_out else None
        stored_daily_secs = getattr(existing_daily, "worked_seconds", 0) or 0
        bio_secs = max(
            0,
            stored_daily_secs if stored_daily_secs > 0 else (existing_daily.worked_minutes * 60),
        )
        bio_status = existing_daily.status
        if bio_in and bio_out and bio_out >= bio_in:
            bio_span_secs = int((bio_out - bio_in).total_seconds())
            bio_idle_secs = max(0, bio_span_secs - bio_secs)

    has_sessions_table = inspect(db.connection()).has_table("work_sessions")
    sessions = (
        db.scalars(
            select(WorkSession)
            .where(
                WorkSession.employee_id == employee_id,
                WorkSession.work_date == work_date,
            )
            .order_by(WorkSession.started_at)
        ).all()
        if has_sessions_table
        else []
    )

    has_biometric = bool(bio_base is not None or punches or (existing_daily and existing_daily.source == "biometric"))
    has_sessions = bool(sessions)

    if not has_biometric and not has_sessions:
        return existing_daily

    intervals: list[tuple[datetime, datetime]] = []
    all_ins: list[datetime] = []
    all_outs: list[datetime] = []

    if bio_in is not None:
        all_ins.append(bio_in)
        if bio_out is not None and bio_out >= bio_in:
            all_outs.append(bio_out)
            intervals.append((bio_in, bio_out))

    closed_session_secs = 0
    for sess in sessions:
        s_start = to_app_tz(sess.started_at, app_tz)
        all_ins.append(s_start)
        if sess.ended_at is not None and sess.status in {"Completed", "Auto-Closed"}:
            s_end = to_app_tz(sess.ended_at, app_tz)
            if s_end >= s_start:
                all_outs.append(s_end)
                intervals.append((s_start, s_end))
                closed_session_secs += _session_duration_seconds(sess, app_tz)

    first_in = min(all_ins) if all_ins else None
    last_out = max(all_outs) if all_outs else None
    if first_in is not None and last_out is not None and last_out < first_in:
        last_out = first_in

    merged_intervals = _merge_intervals(intervals)
    interval_seconds = sum(
        int((e - s).total_seconds()) for s, e in merged_intervals
    )

    if bio_in is None and bio_out is None and bio_secs > 0:
        # Biometric was status-only (e.g., Half Day without timestamps); add session work seconds
        total_worked_secs = bio_secs + closed_session_secs
    else:
        total_worked_secs = max(0, interval_seconds - bio_idle_secs)

    if total_worked_secs == 0 and bio_in is None and bio_out is None and not has_sessions:
        total_worked_secs = bio_secs

    total_worked = total_worked_secs // 60

    # Determine status cleanly
    if not has_sessions and bio_status in {"absent", "on_leave", "holiday", "week_off"}:
        final_status = bio_status
    elif total_worked >= FULL_DAY_MINUTES:
        final_status = "late" if (not has_sessions and bio_status == "late") else "present"
    elif total_worked >= HALF_DAY_MINUTES:
        final_status = "half_day"
    elif not has_sessions and bio_status in {"present", "half_day", "late", "absent", "on_leave", "holiday", "week_off", "incomplete"}:
        final_status = bio_status
    elif bio_status in {"on_leave", "holiday", "week_off"} and closed_session_secs == 0:
        final_status = bio_status
    else:
        final_status = "incomplete"

    if has_biometric and has_sessions:
        final_source = "combined"
        final_remarks = "Biometric punch + Work session merged"
    elif has_sessions:
        final_source = "work_session"
        final_remarks = "Work session recorded"
    else:
        final_source = "biometric"
        final_remarks = existing_daily.remarks if existing_daily and existing_daily.remarks else "Imported from Excel"

    if existing_daily is not None:
        existing_daily.first_in = first_in
        existing_daily.last_out = last_out
        existing_daily.worked_minutes = max(0, total_worked)
        existing_daily.worked_seconds = max(0, total_worked_secs)
        existing_daily.status = final_status
        existing_daily.source = final_source
        existing_daily.remarks = final_remarks
        return existing_daily

    record = DailyAttendance(
        employee_id=employee_id,
        work_date=work_date,
        first_in=first_in,
        last_out=last_out,
        worked_minutes=max(0, total_worked),
        worked_seconds=max(0, total_worked_secs),
        status=final_status,
        source=final_source,
        remarks=final_remarks,
    )
    db.add(record)
    db.flush()
    return record


def _auto_close_minutes() -> int:
    raw = getattr(
        get_settings(),
        "work_session_auto_close_minutes",
        WORK_SESSION_AUTO_CLOSE_MINUTES,
    )
    return max(1, int(raw or WORK_SESSION_AUTO_CLOSE_MINUTES))


def _close_expired_sessions(
    db: Session,
    *,
    user_id: UUID | None = None,
    commit: bool = True,
) -> int:
    """Close running sessions past the 9-hour limit (or previous-day midnight rollover)."""
    app_tz = get_reminder_timezone()
    now_local = datetime.now(app_tz)
    today_local = now_local.date()
    max_duration = timedelta(minutes=_auto_close_minutes())

    stmt = select(WorkSession).where(WorkSession.status == "Running")
    if user_id is not None:
        stmt = stmt.where(WorkSession.user_id == user_id)

    running = db.scalars(stmt).all()
    if not running:
        return 0

    closed_count = 0
    touched_employees: set[tuple[UUID, date]] = set()
    for sess in running:
        started_local = to_app_tz(sess.started_at, app_tz)
        max_end = started_local + max_duration
        if now_local >= max_end:
            auto_end = max_end
        elif sess.work_date < today_local:
            day_end = datetime.combine(sess.work_date, time(23, 59, 59), tzinfo=app_tz)
            auto_end = max(started_local, day_end)
        else:
            continue

        elapsed_secs = max(0, int((auto_end - started_local).total_seconds()))
        sess.ended_at = auto_end
        sess.duration_seconds = elapsed_secs
        sess.duration_minutes = elapsed_secs // 60
        sess.status = "Auto-Closed"
        closed_count += 1
        if sess.employee_id is not None:
            touched_employees.add((sess.employee_id, sess.work_date))

    if closed_count == 0:
        return 0

    db.flush()
    for emp_id, wdate in touched_employees:
        merge_daily_attendance(db, emp_id, wdate)
    if commit:
        db.commit()
    return closed_count


def auto_close_stale_running_sessions(
    db: Session,
    user_id: UUID | None = None,
    *,
    commit: bool = True,
) -> bool:
    """Auto-close running sessions once 9 hours have elapsed (or at 23:59:59 on calendar rollover)."""
    return _close_expired_sessions(db, user_id=user_id, commit=commit) > 0


def auto_close_all_expired_sessions(db: Session | None = None) -> int:
    """Background sweep helper that closes all running sessions past the 9-hour limit."""
    owns_session = db is None
    session = db or SessionLocal()
    try:
        if not inspect(session.connection()).has_table("work_sessions"):
            return 0
        return _close_expired_sessions(session, user_id=None, commit=True)
    finally:
        if owns_session:
            session.close()


async def work_session_auto_close_loop(interval_seconds: float = 60.0) -> None:
    """Periodic background loop that auto-closes sessions exceeding 9 hours."""
    while True:
        try:
            if getattr(get_settings(), "work_session_auto_close_enabled", True):
                closed = await asyncio.to_thread(auto_close_all_expired_sessions, None)
                if closed:
                    logger.info("Auto-closed %s expired work session(s)", closed)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Work session auto-close loop encountered an error")
        await asyncio.sleep(interval_seconds)


def get_session_state(
    db: Session,
    user: User,
    *,
    run_auto_close: bool = True,
) -> dict:
    app_tz = get_reminder_timezone()
    if run_auto_close:
        auto_close_stale_running_sessions(db, user.id, commit=True)

    running = db.scalar(
        select(WorkSession).where(
            WorkSession.user_id == user.id,
            WorkSession.status == "Running",
        )
    )
    history_rows = db.scalars(
        select(WorkSession)
        .where(
            WorkSession.user_id == user.id,
            WorkSession.status.in_(["Completed", "Auto-Closed"]),
        )
        .order_by(WorkSession.started_at.desc())
        .limit(100)
    ).all()

    now_local = datetime.now(app_tz)
    elapsed_seconds = 0
    active_payload = None
    if running is not None:
        started_local = to_app_tz(running.started_at, app_tz)
        elapsed_seconds = max(0, int((now_local - started_local).total_seconds()))
        active_payload = _serialize_session(running, app_tz)

    return {
        "is_running": running is not None,
        "active_session": active_payload,
        "elapsed_seconds": elapsed_seconds,
        "auto_close_seconds": _auto_close_minutes() * 60,
        "history": [_serialize_session(row, app_tz) for row in history_rows],
    }


def get_session_history(
    db: Session,
    user: User,
    *,
    search: str | None = None,
    page: int | None = None,
    page_size: int = 10,
) -> list[dict] | dict:
    app_tz = get_reminder_timezone()
    auto_close_stale_running_sessions(db, user.id)
    rows = db.scalars(
        select(WorkSession)
        .where(
            WorkSession.user_id == user.id,
            WorkSession.status.in_(["Completed", "Auto-Closed"]),
        )
        .order_by(WorkSession.started_at.desc())
        .limit(500)
    ).all()
    serialized = [_serialize_session(row, app_tz) for row in rows]
    term = (search or "").strip().casefold()
    if term:
        serialized = [
            item
            for item in serialized
            if term
            in (
                f"{item.get('date', '')} {item.get('startTime', '')} "
                f"{item.get('endTime', '')} {item.get('duration', '')} "
                f"{item.get('location', '')} {item.get('status', '')}"
            ).casefold()
        ]
    if page is None:
        return serialized
    total = len(serialized)
    start = max(0, (page - 1) * page_size)
    total_pages = max(1, (total + page_size - 1) // page_size) if total else 1
    return {
        "items": serialized[start : start + page_size],
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
    }


def send_work_session_otp(
    db: Session,
    user: User,
    *,
    mode: str,
    location: str | None = None,
) -> dict:
    auto_close_stale_running_sessions(db, user.id, commit=False)
    running = db.scalar(
        select(WorkSession).where(
            WorkSession.user_id == user.id,
            WorkSession.status == "Running",
        )
    )

    if mode == "start":
        if running is not None:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "A work session is already running. Stop it before starting a new one.",
            )
        target_location = location or "Office"
        if target_location not in VALID_WORK_LOCATIONS:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "Invalid work location.",
            )
    elif mode == "stop":
        if running is None:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "No running work session found to stop.",
            )
        target_location = running.location
    else:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Invalid OTP mode.")

    if not user.email or "@" not in user.email:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "User email address is missing; cannot send verification OTP.",
        )

    ensure_work_session_otp_template(db)

    now = datetime.now(UTC)
    previous_otps = db.scalars(
        select(WorkSessionOtp).where(
            WorkSessionOtp.user_id == user.id,
            WorkSessionOtp.mode == mode,
            WorkSessionOtp.consumed_at.is_(None),
        )
    ).all()
    for prev in previous_otps:
        prev.consumed_at = now

    otp_code = f"{secrets.randbelow(900000) + 100000:06d}"
    otp_row = WorkSessionOtp(
        user_id=user.id,
        mode=mode,
        location=target_location,
        otp_hash=_hash_otp(user.id, otp_code),
        expires_at=now + timedelta(seconds=WORK_SESSION_OTP_BACKEND_TTL_SECONDS),
    )
    db.add(otp_row)

    display_name = " ".join(
        filter(None, (user.first_name, user.last_name))
    ).strip() or user.email.split("@")[0]

    dispatch_row = email_dispatch.enqueue(
        db,
        entity_type="WORK_SESSION_OTP",
        entity_id=user.id,
        recipient=user.email,
        template_key=OTP_TEMPLATE_KEY,
        variables={
            "employee_name": display_name,
            "otp_code": otp_code,
            "action_label": mode,
            "work_location": target_location,
            "expiry_seconds": str(WORK_SESSION_OTP_DISPLAY_SECONDS),
        },
    )
    db.commit()

    delivered = False
    try:
        delivered = email_dispatch.dispatch(dispatch_row.id)
    except Exception:
        delivered = False

    if not delivered:
        if getattr(db, "_commit_performed", False):
            cleanup_db = SessionLocal()
            try:
                persisted_otp = cleanup_db.get(WorkSessionOtp, otp_row.id)
                if persisted_otp is not None:
                    persisted_otp.consumed_at = datetime.now(UTC)
                    cleanup_db.commit()
            finally:
                cleanup_db.close()
        else:
            otp_row.consumed_at = datetime.now(UTC)
            db.commit()
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Unable to deliver verification OTP email right now. Please check the email service.",
        )

    return {
        "mode": mode,
        "location": target_location,
        "expires_in_seconds": WORK_SESSION_OTP_DISPLAY_SECONDS,
        "sent_to": user.email,
    }


def verify_work_session_otp(
    db: Session,
    user: User,
    *,
    mode: str,
    otp: str,
    location: str | None = None,
) -> dict:
    clean_otp = "".join(ch for ch in (otp or "") if ch.isdigit())
    if len(clean_otp) != 6:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Please enter all 6 digits of the verification OTP.",
        )

    otp_row = db.scalar(
        select(WorkSessionOtp)
        .where(
            WorkSessionOtp.user_id == user.id,
            WorkSessionOtp.mode == mode,
            WorkSessionOtp.consumed_at.is_(None),
        )
        .order_by(WorkSessionOtp.created_at.desc())
    )
    if otp_row is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "OTP expired or unavailable. Please click Resend OTP to get a new code.",
        )

    now_utc = datetime.now(UTC)
    expires_at = (
        otp_row.expires_at.replace(tzinfo=UTC)
        if otp_row.expires_at.tzinfo is None
        else otp_row.expires_at.astimezone(UTC)
    )
    if expires_at < now_utc:
        otp_row.consumed_at = now_utc
        db.commit()
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "OTP expired. Please click Resend OTP to generate a new code.",
        )

    if otp_row.attempt_count >= WORK_SESSION_OTP_MAX_ATTEMPTS:
        otp_row.consumed_at = now_utc
        db.commit()
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Maximum verification attempts exceeded. Please click Resend OTP.",
        )

    expected_hash = _hash_otp(user.id, clean_otp)
    if not hmac.compare_digest(otp_row.otp_hash, expected_hash):
        otp_row.attempt_count += 1
        db.commit()
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Invalid verification code. Please check the OTP sent to your email.",
        )

    otp_row.consumed_at = now_utc

    if mode == "start":
        return _start_running_session(
            db,
            user,
            location=location or otp_row.location,
            commit_on_conflict=True,
        )

    if mode == "stop":
        return _stop_running_session(db, user, commit_on_conflict=True)

    raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Invalid OTP mode.")


def _start_running_session(
    db: Session,
    user: User,
    *,
    location: str | None = None,
    commit_on_conflict: bool = False,
) -> dict:
    auto_close_stale_running_sessions(db, user.id, commit=False)
    app_tz = get_reminder_timezone()
    now_local = datetime.now(app_tz)
    employee = resolve_user_employee(db, user)

    existing_running = db.scalar(
        select(WorkSession).where(
            WorkSession.user_id == user.id,
            WorkSession.status == "Running",
        )
    )
    if existing_running is not None:
        if commit_on_conflict:
            db.commit()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "A work session is already running. Stop it before starting a new one.",
        )

    chosen_location = location or "Office"
    if chosen_location not in VALID_WORK_LOCATIONS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Invalid work location.",
        )

    session_obj = WorkSession(
        user_id=user.id,
        employee_id=employee.id if employee is not None else None,
        work_date=now_local.date(),
        location=chosen_location,
        started_at=now_local,
        ended_at=None,
        duration_minutes=0,
        duration_seconds=0,
        status="Running",
    )
    db.add(session_obj)
    db.flush()
    if employee is not None:
        merge_daily_attendance(db, employee.id, session_obj.work_date)
    db.commit()
    db.refresh(session_obj)
    state = get_session_state(db, user, run_auto_close=False)
    return {
        "mode": "start",
        "session": _serialize_session(session_obj, app_tz),
        **state,
    }


def _stop_running_session(
    db: Session,
    user: User,
    *,
    commit_on_conflict: bool = False,
) -> dict:
    auto_close_stale_running_sessions(db, user.id, commit=False)
    app_tz = get_reminder_timezone()
    now_local = datetime.now(app_tz)
    employee = resolve_user_employee(db, user)

    running = db.scalar(
        select(WorkSession).where(
            WorkSession.user_id == user.id,
            WorkSession.status == "Running",
        )
    )
    if running is None:
        if commit_on_conflict:
            db.commit()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "No running work session found to stop.",
        )

    started_local = to_app_tz(running.started_at, app_tz)
    ended_local = now_local if now_local >= started_local else started_local
    elapsed_secs = max(0, int((ended_local - started_local).total_seconds()))
    running.ended_at = ended_local
    running.duration_seconds = elapsed_secs
    running.duration_minutes = elapsed_secs // 60
    running.status = "Completed"
    if running.employee_id is None and employee is not None:
        running.employee_id = employee.id
    db.flush()
    target_emp_id = running.employee_id or (employee.id if employee is not None else None)
    if target_emp_id is not None:
        merge_daily_attendance(db, target_emp_id, running.work_date)
    db.commit()
    db.refresh(running)
    state = get_session_state(db, user, run_auto_close=False)
    return {
        "mode": "stop",
        "session": _serialize_session(running, app_tz),
        **state,
    }
