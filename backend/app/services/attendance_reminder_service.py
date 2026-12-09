"""Daily 10:00 AM attendance upload reminder dispatch for HR role users and configured emails."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, time, timedelta
import json
import logging
import re
from uuid import NAMESPACE_DNS, uuid4, uuid5
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import inspect, select, text
from sqlalchemy.orm import Session, selectinload

from app.core.config import get_settings
from app.database.session import SessionLocal
from app.models.attendance import AttendanceUploadLog, DailyAttendance
from app.models.hrms import EmailDispatchOutbox, User, UserRole
from app.services import email_dispatch

logger = logging.getLogger(__name__)

HR_ROLE_CODES = {
    "HR",
    "HR_MANAGER",
    "HR_ADMIN",
    "HR_LEAD",
    "HR_GENERALIST",
    "HR_OPERATIONS",
}

ATTENDANCE_TEMPLATE_KEY = "ATTENDANCE_UPLOAD_REMINDER"
ATTENDANCE_TEMPLATE_SUBJECT = "Action required: Upload daily attendance ($reminder_date)"
ATTENDANCE_TEMPLATE_HTML = (
    '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
    '<meta name="viewport" content="width=device-width,initial-scale=1">'
    "<title>Evolvus 360</title></head>"
    '<body style="margin:0;padding:0;background:#F3F6FC;">'
    '<div style="display:none;max-height:0;overflow:hidden;opacity:0;">'
    "Action required: upload today's employee attendance sheet.</div>"
    '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="#F3F6FC">'
    '<tr><td align="center" style="padding:32px 12px;">'
    '<table role="presentation" width="560" cellpadding="0" cellspacing="0" border="0" '
    'style="width:100%;max-width:560px;background:#FFFFFF;border:1px solid #E2E8F0;border-top:4px solid #2563EB;border-radius:12px;">'
    '<tr><td style="padding:26px 36px 18px;border-bottom:1px solid #E2E8F0;'
    'font-family:\'Poppins\',\'Segoe UI\',Helvetica,Arial,sans-serif;font-size:24px;font-weight:600;color:#0F172A;">'
    'evolvus <span style="color:#5BAA2D;">360</span></td></tr>'
    '<tr><td style="padding:30px 36px 20px;font-family:\'Poppins\',\'Segoe UI\',Helvetica,Arial,sans-serif;">'
    '<h1 style="margin:0 0 16px;font-size:22px;line-height:30px;font-weight:600;color:#0F172A;">'
    "Upload Daily Attendance</h1>"
    '<p style="margin:0 0 14px;font-size:15px;line-height:24px;color:#334155;">Dear HR Team,</p>'
    '<p style="margin:0 0 14px;font-size:15px;line-height:24px;color:#334155;">'
    "Please upload the biometric or daily employee attendance Excel sheet for <strong>$reminder_date</strong> "
    "to keep Evolvus 360 attendance records updated.</p>"
    '<p style="margin:0 0 14px;font-size:15px;line-height:24px;color:#334155;">'
    "Please use the direct button below to upload the .xlsx file directly without logging in.</p>"
    '<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:24px 0;">'
    '<tr><td align="center" bgcolor="#2563EB" style="border-radius:8px;">'
    '<a href="$upload_link" target="_blank" style="display:inline-block;padding:13px 30px;'
    'font-family:\'Poppins\',\'Segoe UI\',Helvetica,Arial,sans-serif;font-size:15px;font-weight:600;'
    'color:#FFFFFF;text-decoration:none;border-radius:8px;">Upload Attendance</a>'
    "</td></tr></table>"
    '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:8px 0 18px;">'
    '<tr><td style="background:#EFF6FF;border-left:4px solid #2563EB;border-radius:6px;padding:12px 16px;'
    'font-size:13px;line-height:20px;color:#1E3A8A;font-family:\'Poppins\',\'Segoe UI\',Helvetica,Arial,sans-serif;">'
    "Scheduled reminder: <strong>$schedule_label</strong>. Supported .xlsx columns include "
    "Employee Name (or First &amp; Last Name), Date, In Time, Out Time, Idle Time, and Status.</td></tr></table>"
    '<p style="margin:0;font-size:12px;line-height:18px;color:#64748B;">'
    "If the button doesn't work, copy and paste this link into your browser:<br>"
    '<a href="$upload_link" style="color:#2563EB;word-break:break-all;">$upload_link</a></p>'
    '<p style="margin:18px 0 0;font-size:13px;line-height:20px;color:#64748B;">'
    "If attendance for today has already been uploaded, you may disregard this reminder.</p>"
    "</td></tr>"
    '<tr><td style="padding:18px 36px 26px;border-top:1px solid #E2E8F0;background:#F8FAFC;border-radius:0 0 12px 12px;'
    'font-family:\'Poppins\',\'Segoe UI\',Helvetica,Arial,sans-serif;font-size:12px;line-height:18px;color:#64748B;">'
    "This is an automated message from Evolvus 360. Please do not reply to this email.<br>"
    "&copy; Evolvus 360. All rights reserved.</td></tr>"
    "</table></td></tr></table></body></html>"
)
ATTENDANCE_TEMPLATE_TEXT = (
    "Dear HR Team,\n\n"
    "Please upload the employee attendance Excel sheet for $reminder_date to keep Evolvus 360 attendance records updated.\n\n"
    "Use the direct link below to upload without logging in:\n\n"
    "$upload_link\n\n"
    "Scheduled reminder: $schedule_label\n\n"
    "Regards,\n"
    "Evolvus 360 Team"
)


def ensure_attendance_email_template(db: Session) -> None:
    """Create or update the onboarding-style ATTENDANCE_UPLOAD_REMINDER template when email_templates exists."""
    if not inspect(db.connection()).has_table("email_templates"):
        return
    required_vars = json.dumps(["upload_link", "schedule_label", "reminder_date"])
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
            "template_key": ATTENDANCE_TEMPLATE_KEY,
            "name": "Daily attendance upload reminder",
            "subject": ATTENDANCE_TEMPLATE_SUBJECT,
            "body_html": ATTENDANCE_TEMPLATE_HTML,
            "body_text": ATTENDANCE_TEMPLATE_TEXT,
            "description": "Direct upload link reminder for daily attendance Excel upload.",
            "required_variables": required_vars,
            "allow_custom_subject": True,
            "is_active": True,
        },
    )
    db.flush()


PENDING_ATTENDANCE_TEMPLATE_KEY = "ATTENDANCE_PENDING_UPLOAD_REMINDER"
PENDING_ATTENDANCE_TEMPLATE_SUBJECT = (
    "Action required: Pending attendance timesheet upload ($pending_count day(s) pending)"
)
PENDING_ATTENDANCE_TEMPLATE_HTML = (
    '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
    '<meta name="viewport" content="width=device-width,initial-scale=1">'
    "<title>Evolvus 360 - Pending Attendance Timesheet</title></head>"
    '<body style="margin:0;padding:0;background:#F3F6FC;">'
    '<div style="display:none;max-height:0;overflow:hidden;opacity:0;">'
    "Reminder: Attendance timesheet upload is pending for $pending_dates_display.</div>"
    '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="#F3F6FC">'
    '<tr><td align="center" style="padding:32px 12px;">'
    '<table role="presentation" width="560" cellpadding="0" cellspacing="0" border="0" '
    'style="width:100%;max-width:560px;background:#FFFFFF;border:1px solid #E2E8F0;border-top:4px solid #D97706;border-radius:12px;">'
    '<tr><td style="padding:26px 36px 18px;border-bottom:1px solid #E2E8F0;'
    'font-family:\'Poppins\',\'Segoe UI\',Helvetica,Arial,sans-serif;font-size:24px;font-weight:600;color:#0F172A;">'
    'evolvus <span style="color:#5BAA2D;">360</span></td></tr>'
    '<tr><td style="padding:30px 36px 20px;font-family:\'Poppins\',\'Segoe UI\',Helvetica,Arial,sans-serif;">'
    '<span style="display:inline-block;padding:4px 10px;border-radius:999px;background:#FEF3C7;color:#B45309;'
    'font-size:11px;font-weight:600;letter-spacing:0.04em;text-transform:uppercase;margin-bottom:12px;">'
    "Pending Timesheet Upload Reminder</span>"
    '<h1 style="margin:0 0 14px;font-size:21px;line-height:29px;font-weight:600;color:#0F172A;">'
    "Attendance Timesheet Upload Pending</h1>"
    '<p style="margin:0 0 14px;font-size:15px;line-height:24px;color:#334155;">Dear HR Team,</p>'
    '<p style="margin:0 0 14px;font-size:15px;line-height:24px;color:#334155;">'
    "Our attendance tracking system shows that attendance Excel timesheet upload is still pending for "
    "<strong>$pending_count working day(s)</strong>:</p>"
    '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:12px 0 18px;">'
    '<tr><td style="background:#FFFBEB;border:1px solid #FDE68A;border-left:4px solid #D97706;border-radius:8px;padding:14px 16px;'
    'font-family:\'Poppins\',\'Segoe UI\',Helvetica,Arial,sans-serif;font-size:13.5px;line-height:21px;color:#78350F;">'
    "<strong>Pending Attendance Date(s):</strong><br>$pending_dates_display<br><br>"
    "<strong>Last Recorded Upload:</strong> $last_upload_info</td></tr></table>"
    '<p style="margin:0 0 16px;font-size:14.5px;line-height:22px;color:#334155;">'
    "Please upload the attendance Excel file using the direct button below (no login required):</p>"
    '<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:20px 0;">'
    '<tr><td align="center" bgcolor="#2563EB" style="border-radius:8px;">'
    '<a href="$upload_link" target="_blank" style="display:inline-block;padding:13px 28px;'
    'font-family:\'Poppins\',\'Segoe UI\',Helvetica,Arial,sans-serif;font-size:15px;font-weight:600;'
    'color:#FFFFFF;text-decoration:none;border-radius:8px;">Upload Pending Attendance</a>'
    "</td></tr></table>"
    '<p style="margin:0 0 10px;font-size:12px;line-height:18px;color:#64748B;">'
    "Direct upload link:<br>"
    '<a href="$upload_link" style="color:#2563EB;word-break:break-all;">$upload_link</a></p>'
    '<p style="margin:14px 0 0;font-size:12.5px;line-height:19px;color:#64748B;">'
    "Notification schedule: <strong>$cadence_label</strong> until pending dates are uploaded.</p>"
    "</td></tr>"
    '<tr><td style="padding:18px 36px 26px;border-top:1px solid #E2E8F0;background:#F8FAFC;border-radius:0 0 12px 12px;'
    'font-family:\'Poppins\',\'Segoe UI\',Helvetica,Arial,sans-serif;font-size:12px;line-height:18px;color:#64748B;">'
    "This is an automated message from Evolvus 360. Please do not reply to this email.<br>"
    "&copy; Evolvus 360. All rights reserved.</td></tr>"
    "</table></td></tr></table></body></html>"
)
PENDING_ATTENDANCE_TEMPLATE_TEXT = (
    "Dear HR Team,\n\n"
    "Attendance Excel timesheet upload is pending for $pending_count working day(s):\n"
    "Pending Date(s): $pending_dates_display\n"
    "Last Recorded Upload: $last_upload_info\n\n"
    "Upload directly without logging in:\n"
    "$upload_link\n\n"
    "Reminder cadence: $cadence_label\n\n"
    "Regards,\n"
    "Evolvus 360 Team"
)


def ensure_pending_attendance_email_template(db: Session) -> None:
    """Create or update ATTENDANCE_PENDING_UPLOAD_REMINDER template when email_templates exists."""
    if not inspect(db.connection()).has_table("email_templates"):
        return
    required_vars = json.dumps(
        [
            "upload_link",
            "pending_dates_display",
            "pending_count",
            "last_upload_info",
            "cadence_label",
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
            "template_key": PENDING_ATTENDANCE_TEMPLATE_KEY,
            "name": "Pending attendance timesheet reminder (every 2 days)",
            "subject": PENDING_ATTENDANCE_TEMPLATE_SUBJECT,
            "body_html": PENDING_ATTENDANCE_TEMPLATE_HTML,
            "body_text": PENDING_ATTENDANCE_TEMPLATE_TEXT,
            "description": "Every-2-days reminder sent to HR when attendance timesheet upload is pending.",
            "required_variables": required_vars,
            "allow_custom_subject": True,
            "is_active": True,
        },
    )
    db.flush()


def get_reminder_timezone() -> ZoneInfo:
    tz_name = get_settings().attendance_reminder_timezone or "Asia/Kolkata"
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        logger.warning("Unknown attendance reminder timezone %s; falling back to UTC", tz_name)
        return ZoneInfo("UTC")


def _format_schedule_label(hour: int, minute: int, tz_name: str) -> str:
    label_time = time(hour=hour, minute=minute).strftime("%I:%M %p")
    return f"Daily at {label_time} ({tz_name})"


def _is_hr_role(role_code: str | None, role_name: str | None) -> bool:
    code = (role_code or "").strip().upper()
    if code in HR_ROLE_CODES:
        return True
    name_tokens = re.findall(r"[A-Z0-9]+", (role_name or "").upper())
    return "HR" in name_tokens


def resolve_hr_role_emails(db: Session) -> list[str]:
    """Return distinct active emails of users holding an active HR role."""
    users = db.scalars(
        select(User)
        .options(selectinload(User.role_assignments).joinedload(UserRole.role))
        .where(
            User.deleted_at.is_(None),
            User.is_active.is_(True),
            User.account_status == "ACTIVE",
        )
    ).all()

    seen: set[str] = set()
    emails: list[str] = []
    for user in users:
        has_hr = any(
            assignment.role is not None
            and assignment.role.is_active
            and not getattr(assignment.role, "is_deleted", False)
            and _is_hr_role(assignment.role.role_code, assignment.role.role_name)
            for assignment in user.role_assignments
        )
        if not has_hr or not user.email:
            continue
        email = user.email.strip()
        lower = email.casefold()
        if email and "@" in email and lower not in seen:
            seen.add(lower)
            emails.append(email)
    return emails


def resolve_attendance_reminder_recipients(db: Session) -> dict[str, list[str]]:
    """Combine active HR role user emails and configured .env emails, deduplicated."""
    settings = get_settings()
    hr_role_emails = resolve_hr_role_emails(db)
    configured_emails = settings.attendance_reminder_email_list

    seen: set[str] = set()
    all_recipients: list[str] = []
    for email in [*hr_role_emails, *configured_emails]:
        lower = email.casefold()
        if lower not in seen:
            seen.add(lower)
            all_recipients.append(email)

    return {
        "hr_role_emails": hr_role_emails,
        "configured_emails": configured_emails,
        "all_recipients": all_recipients,
    }


def get_reminder_schedule_info(db: Session) -> dict:
    settings = get_settings()
    recipients = resolve_attendance_reminder_recipients(db)
    tz_name = str(get_reminder_timezone())
    return {
        "enabled": settings.attendance_reminder_enabled,
        "hour": settings.attendance_reminder_hour,
        "minute": settings.attendance_reminder_minute,
        "timezone": tz_name,
        "schedule_label": _format_schedule_label(
            settings.attendance_reminder_hour,
            settings.attendance_reminder_minute,
            tz_name,
        ),
        "upload_url": settings.frontend_attendance_upload_url,
        **recipients,
    }


def send_daily_attendance_upload_reminders(
    db: Session | None = None,
    *,
    force: bool = False,
) -> dict:
    """Enqueue and dispatch the attendance upload link email to all HR recipients."""
    settings = get_settings()
    tz = get_reminder_timezone()
    now_local = datetime.now(tz)
    today = now_local.date()
    upload_url = settings.frontend_attendance_upload_url
    schedule_label = _format_schedule_label(
        settings.attendance_reminder_hour,
        settings.attendance_reminder_minute,
        str(tz),
    )

    if not force and not settings.attendance_reminder_enabled:
        return {
            "enabled": False,
            "date": today.isoformat(),
            "upload_url": upload_url,
            "recipients": [],
            "sent_count": 0,
            "failed_count": 0,
            "skipped_count": 0,
        }

    owns_session = db is None
    session = db or SessionLocal()
    try:
        ensure_attendance_email_template(session)
        recipients = resolve_attendance_reminder_recipients(session)["all_recipients"]
        if not recipients:
            return {
                "enabled": settings.attendance_reminder_enabled,
                "date": today.isoformat(),
                "upload_url": upload_url,
                "recipients": [],
                "sent_count": 0,
                "failed_count": 0,
                "skipped_count": 0,
            }

        existing_keys: set[str] = set()
        if not force:
            prefix = f"attendance-upload-reminder-{today.isoformat()}-"
            existing_keys = set(
                session.scalars(
                    select(EmailDispatchOutbox.idempotency_key).where(
                        EmailDispatchOutbox.entity_type == "ATTENDANCE_UPLOAD_REMINDER",
                        EmailDispatchOutbox.idempotency_key.like(f"{prefix}%"),
                    )
                ).all()
            )

        today_display = now_local.strftime("%d %b %Y")

        dispatches: list[tuple[str, object]] = []
        skipped_count = 0
        for recipient in recipients:
            daily_key = f"attendance-upload-reminder-{today.isoformat()}-{recipient.casefold()}"
            if not force and daily_key in existing_keys:
                skipped_count += 1
                continue

            row = email_dispatch.enqueue(
                session,
                entity_type="ATTENDANCE_UPLOAD_REMINDER",
                entity_id=uuid5(NAMESPACE_DNS, f"attendance-upload:{today.isoformat()}:{recipient.casefold()}"),
                recipient=recipient,
                template_key=ATTENDANCE_TEMPLATE_KEY,
                variables={
                    "upload_link": upload_url,
                    "schedule_label": schedule_label,
                    "reminder_date": today_display,
                },
            )
            if not force:
                row.idempotency_key = daily_key
            dispatches.append((recipient, row.id))

        if dispatches:
            session.commit()

        sent_count = 0
        failed_count = 0
        for _recipient, dispatch_id in dispatches:
            try:
                if email_dispatch.dispatch(dispatch_id):
                    sent_count += 1
                else:
                    failed_count += 1
            except Exception:
                failed_count += 1

        return {
            "enabled": settings.attendance_reminder_enabled,
            "date": today.isoformat(),
            "upload_url": upload_url,
            "recipients": recipients,
            "sent_count": sent_count,
            "failed_count": failed_count,
            "skipped_count": skipped_count,
        }
    finally:
        if owns_session:
            session.close()


async def attendance_reminder_scheduler_loop() -> None:
    """Background loop that triggers the HR attendance upload email daily at the configured 10:00 AM time."""
    while True:
        try:
            settings = get_settings()
            tz = get_reminder_timezone()
            now_local = datetime.now(tz)
            target_today = now_local.replace(
                hour=settings.attendance_reminder_hour,
                minute=settings.attendance_reminder_minute,
                second=0,
                microsecond=0,
            )

            # Fire immediately if within a 15-minute grace window after 10:00 AM; otherwise wait for next 10:00 AM
            elapsed = (now_local - target_today).total_seconds()
            if 0 <= elapsed <= 900:
                if settings.attendance_reminder_enabled:
                    summary = await asyncio.to_thread(
                        send_daily_attendance_upload_reminders, None, force=False
                    )
                    logger.info("Daily attendance reminder run completed: %s", summary)
                next_run = target_today + timedelta(days=1)
            elif elapsed < 0:
                next_run = target_today
            else:
                next_run = target_today + timedelta(days=1)

            while True:
                remaining = (next_run - datetime.now(tz)).total_seconds()
                if remaining <= 0:
                    break
                await asyncio.sleep(min(300.0, remaining))

            if get_settings().attendance_reminder_enabled:
                summary = await asyncio.to_thread(
                    send_daily_attendance_upload_reminders, None, force=False
                )
                logger.info("Scheduled 10 AM attendance reminder run completed: %s", summary)
            if get_settings().attendance_pending_reminder_enabled:
                pending_summary = await asyncio.to_thread(
                    send_pending_attendance_upload_reminders, None, force=False
                )
                logger.info("Scheduled pending attendance upload check completed: %s", pending_summary)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Attendance reminder scheduler encountered an error")
            await asyncio.sleep(60.0)


def _format_upload_log(
    row: AttendanceUploadLog,
    uploader_names: dict,
    tz: ZoneInfo,
) -> dict:
    uploaded_dt = row.uploaded_at
    if uploaded_dt.tzinfo is None:
        uploaded_dt = uploaded_dt.replace(tzinfo=ZoneInfo("UTC"))
    uploaded_local = uploaded_dt.astimezone(tz)
    att_date_iso = row.attendance_date.isoformat() if row.attendance_date else None
    att_date_display = (
        row.attendance_date.strftime("%d %b %Y") if row.attendance_date else "—"
    )
    return {
        "id": str(row.id),
        "batch_id": str(row.batch_id),
        "file_name": row.file_name,
        "total_employees_present": row.total_employees_present,
        "attendance_date": att_date_iso,
        "attendance_date_display": att_date_display,
        "attendance_dates": row.attendance_dates or [],
        "uploaded_at": uploaded_local.isoformat(),
        "uploaded_at_display": uploaded_local.strftime("%d %b %Y, %I:%M %p"),
        "upload_source": row.upload_source,
        "total_rows_scanned": row.total_rows_scanned,
        "total_records_imported": row.total_records_imported,
        "unmatched_count": row.unmatched_count,
        "uploaded_by_name": uploader_names.get(row.uploaded_by_user_id)
        or ("Public Link" if row.upload_source == "public_link" else "HR / System"),
    }


def get_upload_history(db: Session, *, limit: int = 50) -> list[dict]:
    """Return tracked Excel upload logs ordered newest-first."""
    if not inspect(db.connection()).has_table("attendance_upload_logs"):
        return []
    rows = db.scalars(
        select(AttendanceUploadLog)
        .order_by(AttendanceUploadLog.uploaded_at.desc())
        .limit(limit)
    ).all()
    if not rows:
        return []
    uploader_ids = {r.uploaded_by_user_id for r in rows if r.uploaded_by_user_id is not None}
    uploader_names: dict = {}
    if uploader_ids:
        users = db.scalars(select(User).where(User.id.in_(uploader_ids))).all()
        for u in users:
            full = " ".join(filter(None, [u.first_name, u.last_name])).strip()
            uploader_names[u.id] = full or u.email
    tz = get_reminder_timezone()
    return [_format_upload_log(row, uploader_names, tz) for row in rows]


def get_upload_history_paginated(
    db: Session,
    *,
    search: str | None = None,
    page: int = 1,
    page_size: int = 10,
) -> dict:
    """Return filtered and paginated Excel upload history logs from database."""
    all_rows = get_upload_history(db, limit=500)
    term = (search or "").strip().casefold()
    if term:
        all_rows = [
            row
            for row in all_rows
            if term in (row.get("file_name") or "").casefold()
            or term in (row.get("attendance_date_display") or "").casefold()
            or term in (row.get("attendance_date") or "").casefold()
            or term in (row.get("uploaded_at_display") or "").casefold()
            or term in (row.get("uploaded_by_name") or "").casefold()
        ]
    total = len(all_rows)
    start = max(0, (page - 1) * page_size)
    items = all_rows[start : start + page_size]
    total_pages = max(1, (total + page_size - 1) // page_size) if total else 1
    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
    }


def find_pending_attendance_dates(
    db: Session,
    *,
    as_of_date: date | None = None,
    lookback_days: int | None = None,
) -> list[date]:
    """Return recent working days (excluding Sundays) with no tracked Excel/biometric upload."""
    settings = get_settings()
    tz = get_reminder_timezone()
    today = as_of_date or datetime.now(tz).date()
    lookback = lookback_days or settings.attendance_pending_reminder_lookback_days
    window_end = today - timedelta(days=1)
    window_start = today - timedelta(days=lookback)
    if window_end < window_start:
        return []

    uploaded_dates: set[date] = set()
    conn = db.connection()

    if inspect(conn).has_table("attendance_upload_logs"):
        logs = db.scalars(select(AttendanceUploadLog)).all()
        for log in logs:
            if log.attendance_date is not None:
                uploaded_dates.add(log.attendance_date)
            for raw_iso in log.attendance_dates or []:
                try:
                    uploaded_dates.add(date.fromisoformat(str(raw_iso)))
                except ValueError:
                    continue

    if inspect(conn).has_table("daily_attendance"):
        bio_dates = db.scalars(
            select(DailyAttendance.work_date)
            .where(
                DailyAttendance.work_date >= window_start,
                DailyAttendance.work_date <= window_end,
                DailyAttendance.source.in_(["biometric", "combined"]),
            )
            .distinct()
        ).all()
        uploaded_dates.update(bio_dates)

    pending: list[date] = []
    cursor = window_start
    while cursor <= window_end:
        if cursor.weekday() != 6 and cursor not in uploaded_dates:
            pending.append(cursor)
        cursor += timedelta(days=1)
    return pending


def get_pending_upload_status(db: Session, *, as_of_date: date | None = None) -> dict:
    """Return pending attendance timesheet dates and 2-day reminder cadence info."""
    settings = get_settings()
    tz = get_reminder_timezone()
    today = as_of_date or datetime.now(tz).date()
    interval_days = settings.attendance_pending_reminder_interval_days
    lookback_days = settings.attendance_pending_reminder_lookback_days
    pending_dates = find_pending_attendance_dates(
        db, as_of_date=today, lookback_days=lookback_days
    )
    history = get_upload_history(db, limit=1)
    last_upload = history[0] if history else None
    recipients = resolve_attendance_reminder_recipients(db)["all_recipients"]

    last_reminded_at: str | None = None
    conn = db.connection()
    if inspect(conn).has_table("email_dispatch_outbox"):
        latest_outbox = db.scalar(
            select(EmailDispatchOutbox)
            .where(
                EmailDispatchOutbox.entity_type == "ATTENDANCE_PENDING_UPLOAD_REMINDER",
                EmailDispatchOutbox.status != "FAILED",
            )
            .order_by(EmailDispatchOutbox.created_at.desc())
        )
        if latest_outbox is not None and latest_outbox.created_at is not None:
            dt = latest_outbox.created_at
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=ZoneInfo("UTC"))
            last_reminded_at = dt.astimezone(tz).strftime("%d %b %Y, %I:%M %p")

    return {
        "enabled": settings.attendance_pending_reminder_enabled,
        "interval_days": interval_days,
        "lookback_days": lookback_days,
        "cadence_label": f"Every {interval_days} days when upload is pending",
        "pending_dates": [d.isoformat() for d in pending_dates],
        "pending_dates_display": ", ".join(d.strftime("%d %b %Y") for d in pending_dates),
        "pending_count": len(pending_dates),
        "is_pending": len(pending_dates) > 0,
        "last_upload": last_upload,
        "last_reminded_at": last_reminded_at,
        "recipients": recipients,
    }


def send_pending_attendance_upload_reminders(
    db: Session | None = None,
    *,
    force: bool = False,
    as_of_date: date | None = None,
) -> dict:
    """Send pending attendance timesheet reminder to HR every 2 days when uploads are missing."""
    settings = get_settings()
    tz = get_reminder_timezone()
    today = as_of_date or datetime.now(tz).date()
    interval_days = settings.attendance_pending_reminder_interval_days
    cadence_label = f"Every {interval_days} days when upload is pending"
    upload_url = settings.frontend_attendance_upload_url

    if not force and not settings.attendance_pending_reminder_enabled:
        return {
            "enabled": False,
            "status": "disabled",
            "date": today.isoformat(),
            "interval_days": interval_days,
            "pending_dates": [],
            "recipients": [],
            "sent_count": 0,
            "failed_count": 0,
            "skipped_count": 0,
        }

    owns_session = db is None
    session = db or SessionLocal()
    try:
        ensure_pending_attendance_email_template(session)
        pending_dates = find_pending_attendance_dates(session, as_of_date=today)
        if not pending_dates:
            return {
                "enabled": settings.attendance_pending_reminder_enabled,
                "status": "up_to_date",
                "date": today.isoformat(),
                "interval_days": interval_days,
                "pending_dates": [],
                "recipients": [],
                "sent_count": 0,
                "failed_count": 0,
                "skipped_count": 0,
            }

        recipients = resolve_attendance_reminder_recipients(session)["all_recipients"]
        if not recipients:
            return {
                "enabled": settings.attendance_pending_reminder_enabled,
                "status": "no_recipients",
                "date": today.isoformat(),
                "interval_days": interval_days,
                "pending_dates": [d.isoformat() for d in pending_dates],
                "recipients": [],
                "sent_count": 0,
                "failed_count": 0,
                "skipped_count": 0,
            }

        recent_recipients: set[str] = set()
        if not force and inspect(session.connection()).has_table("email_dispatch_outbox"):
            cooldown_start = today - timedelta(days=max(0, interval_days - 1))
            prior_rows = session.scalars(
                select(EmailDispatchOutbox).where(
                    EmailDispatchOutbox.entity_type == "ATTENDANCE_PENDING_UPLOAD_REMINDER",
                    EmailDispatchOutbox.status != "FAILED",
                )
            ).all()
            for prior in prior_rows:
                created_at = prior.created_at
                if created_at is None:
                    continue
                if created_at.tzinfo is None:
                    created_at = created_at.replace(tzinfo=ZoneInfo("UTC"))
                sent_local_date = created_at.astimezone(tz).date()
                if sent_local_date >= cooldown_start:
                    recent_recipients.add((prior.recipient_email or "").strip().casefold())

        history = get_upload_history(session, limit=1)
        if history:
            last = history[0]
            last_upload_info = (
                f"{last['file_name']} ({last['attendance_date_display']} uploaded on {last['uploaded_at_display']})"
            )
        else:
            last_upload_info = "No Excel attendance upload recorded yet"

        pending_dates_display = ", ".join(d.strftime("%d %b %Y") for d in pending_dates)
        dispatches: list[tuple[str, object]] = []
        skipped_count = 0

        for recipient in recipients:
            recip_key = recipient.casefold()
            if not force and recip_key in recent_recipients:
                skipped_count += 1
                continue

            cadence_key = (
                f"attendance-pending-upload-{today.isoformat()}-{recip_key}"
            )
            row = email_dispatch.enqueue(
                session,
                entity_type="ATTENDANCE_PENDING_UPLOAD_REMINDER",
                entity_id=uuid5(
                    NAMESPACE_DNS,
                    f"attendance-pending-upload:{today.isoformat()}:{recip_key}",
                ),
                recipient=recipient,
                template_key=PENDING_ATTENDANCE_TEMPLATE_KEY,
                variables={
                    "upload_link": upload_url,
                    "pending_dates_display": pending_dates_display,
                    "pending_count": str(len(pending_dates)),
                    "last_upload_info": last_upload_info,
                    "cadence_label": cadence_label,
                },
            )
            if not force:
                row.idempotency_key = cadence_key
            dispatches.append((recipient, row.id))

        if dispatches:
            session.commit()

        sent_count = 0
        failed_count = 0
        for _recipient, dispatch_id in dispatches:
            try:
                if email_dispatch.dispatch(dispatch_id):
                    sent_count += 1
                else:
                    failed_count += 1
            except Exception:
                failed_count += 1

        return {
            "enabled": settings.attendance_pending_reminder_enabled,
            "status": "dispatched" if sent_count > 0 else ("cooldown_skipped" if skipped_count > 0 else "failed"),
            "date": today.isoformat(),
            "interval_days": interval_days,
            "pending_dates": [d.isoformat() for d in pending_dates],
            "upload_url": upload_url,
            "recipients": recipients,
            "sent_count": sent_count,
            "failed_count": failed_count,
            "skipped_count": skipped_count,
        }
    finally:
        if owns_session:
            session.close()
