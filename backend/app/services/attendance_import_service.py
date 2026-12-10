"""Parse Smart Office / HR attendance Excel workbooks, map active employees, and persist daily attendance."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from io import BytesIO
from itertools import islice
from pathlib import Path
import re
import unicodedata
from uuid import UUID, uuid4
from zipfile import BadZipFile

from fastapi import HTTPException, UploadFile
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from app.models.attendance import AttendancePunch, AttendanceUploadLog, DailyAttendance
from app.models.hrms import EmployeeEmploymentDetails as Employee, User
from app.models.leave import LeaveRequestRecord
from app.services.attendance_reminder_service import get_reminder_timezone

MAX_XLSX_BYTES = 10_000_000
MAX_XLSX_ROWS = 50_000


def finalize_attendance(db: Session, user: User, from_date: date, to_date: date, employee_id: UUID | None = None) -> int:
    from app.models.attendance import DailyAttendance
    from sqlalchemy import select

    query = select(DailyAttendance).where(
        DailyAttendance.work_date >= from_date,
        DailyAttendance.work_date <= to_date,
        DailyAttendance.finalized_at.is_(None),
        DailyAttendance.status.in_(["present", "absent", "half_day", "late", "on_leave", "holiday", "week_off"]),
    )
    if employee_id:
        query = query.where(DailyAttendance.employee_id == employee_id)
    rows = db.scalars(query.with_for_update()).all()
    finalized_at = datetime.now(UTC)
    for row in rows:
        row.approved_by_user_id = user.id
        row.approved_at = finalized_at
        row.finalized_by_user_id = user.id
        row.finalized_at = finalized_at
        row.adjustment_history = [*(row.adjustment_history or []), {"kind": "finalized", "actor_user_id": str(user.id), "timestamp": finalized_at.isoformat()}]
    db.commit()
    return len(rows)


def correct_finalized_attendance(db: Session, attendance_id: int, user: User, payload: dict) -> dict:
    from app.models.attendance import DailyAttendance
    from sqlalchemy import select

    reason = str(payload.get("reason", "")).strip()
    if not reason:
        raise HTTPException(422, "Correction reason is required")
    row = db.scalar(select(DailyAttendance).where(DailyAttendance.id == attendance_id).with_for_update())
    if row is None:
        raise HTTPException(404, "Attendance record not found")
    before = {"status": row.status, "worked_minutes": row.worked_minutes, "first_in": row.first_in.isoformat() if row.first_in else None, "last_out": row.last_out.isoformat() if row.last_out else None}
    if "status" in payload:
        if payload["status"] not in {"present", "absent", "half_day", "late", "on_leave", "holiday", "week_off", "incomplete"}:
            raise HTTPException(422, "Invalid attendance status")
        row.status = payload["status"]
    if "worked_minutes" in payload:
        minutes = int(payload["worked_minutes"])
        if minutes < 0:
            raise HTTPException(422, "Worked minutes cannot be negative")
        row.worked_minutes = minutes
    row.adjustment_history = [*(row.adjustment_history or []), {"kind": "authorized_correction", "actor_user_id": str(user.id), "timestamp": datetime.now(UTC).isoformat(), "reason": reason, "before": before}]
    row.approved_by_user_id = row.approved_at = None
    row.finalized_by_user_id = row.finalized_at = None
    db.commit()
    return {"id": row.id, "status": row.status}


def read_xlsx_upload(file: UploadFile) -> bytes:
    """Validate .xlsx extension, read bounded bytes, and reject oversized files."""
    if not (file.filename or "").lower().endswith(".xlsx"):
        raise HTTPException(422, "Upload an .xlsx workbook")
    file.file.seek(0)
    contents = file.file.read(MAX_XLSX_BYTES + 1)
    if len(contents) > MAX_XLSX_BYTES:
        raise HTTPException(413, "Workbook exceeds 10 MB")
    return contents

VALID_ATTENDANCE_STATUSES = {
    "present",
    "absent",
    "half_day",
    "late",
    "on_leave",
    "holiday",
    "week_off",
    "incomplete",
}

STATUS_ALIASES: dict[str, str] = {
    "p": "present",
    "pr": "present",
    "present": "present",
    "present (p)": "present",
    "a": "absent",
    "ab": "absent",
    "absent": "absent",
    "absent (a)": "absent",
    "hd": "half_day",
    "half": "half_day",
    "half day": "half_day",
    "half-day": "half_day",
    "half_day": "half_day",
    "half day (hd)": "half_day",
    "1/2": "half_day",
    "l": "on_leave",
    "leave": "on_leave",
    "on leave": "on_leave",
    "on_leave": "on_leave",
    "approved leave": "on_leave",
    "approved leave (l)": "on_leave",
    "cl": "on_leave",
    "sl": "on_leave",
    "pl": "on_leave",
    "wo": "week_off",
    "w/o": "week_off",
    "week off": "week_off",
    "weekoff": "week_off",
    "week_off": "week_off",
    "weekend off": "week_off",
    "weekend off (wo)": "week_off",
    "off": "week_off",
    "h": "holiday",
    "ph": "holiday",
    "holiday": "holiday",
    "late": "late",
    "incomplete": "incomplete",
    "miss punch": "incomplete",
    "misspunch": "incomplete",
}

DATE_FORMATS = (
    "%Y-%m-%d",
    "%d-%m-%Y",
    "%d/%m/%Y",
    "%m/%d/%Y",
    "%d-%b-%Y",
    "%d %b %Y",
    "%d-%B-%Y",
    "%d %B %Y",
    "%d-%b-%y",
    "%d %b %y",
    "%d/%m/%y",
    "%d-%m-%y",
    "%Y/%m/%d",
    "%d.%m.%Y",
)

TIME_FORMATS = (
    "%H:%M:%S",
    "%H:%M",
    "%I:%M:%S %p",
    "%I:%M %p",
)


@dataclass
class ParsedAttendanceRow:
    biometric_code: str
    employee_name: str
    first_name: str
    last_name: str
    excel_active: bool | None
    work_date: date | None
    status: str | None
    in_time: time | None
    out_time: time | None
    worked_minutes: int | None
    worked_seconds: int = 0


@dataclass
class ParsedWorkbook:
    employee_pairs: list[tuple[str, str]]
    attendance_rows: list[ParsedAttendanceRow]
    source_row_count: int
    inactive_in_excel: set[str]


def normalized_name(value: str) -> str:
    value = unicodedata.normalize("NFKC", value or "").casefold()
    return " ".join(re.findall(r"[^\W_]+", value, flags=re.UNICODE))


def employee_full_name(employee: Employee) -> str:
    return " ".join(
        filter(None, (employee.first_name, employee.middle_name, employee.last_name))
    )


def employee_first_last_name(employee: Employee) -> str:
    return " ".join(filter(None, (employee.first_name, employee.last_name)))


def is_employee_active(employee: Employee) -> bool:
    status = str(getattr(employee, "employment_status", "ACTIVE") or "ACTIVE").strip().upper()
    deleted_at = getattr(employee, "deleted_at", None)
    return deleted_at is None and status == "ACTIVE"


def _normalize_header(val: object) -> str:
    text_val = str(val or "").replace("_", " ").replace("-", " ").replace(".", " ")
    text_val = re.sub(r"([a-z])([A-Z])", r"\1 \2", text_val)
    return " ".join(text_val.split()).casefold()


def _coerce_code(cell: object) -> str:
    if cell is None:
        return ""
    if isinstance(cell, bool):
        return ""
    if isinstance(cell, int):
        return str(cell)
    if isinstance(cell, float):
        if cell.is_integer():
            return str(int(cell))
        return str(cell).strip()
    return str(cell).strip()


def _parse_date(val: object) -> date | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    text_val = " ".join(str(val).strip().split())
    if not text_val:
        return None
    # Strip trailing time portion if ISO/datetime string
    date_part = text_val.split("T")[0].split(" ")[0] if (len(text_val) > 10 and ("T" in text_val or ":" in text_val)) else text_val
    for candidate in (text_val, date_part):
        for fmt in DATE_FORMATS:
            try:
                return datetime.strptime(candidate, fmt).date()
            except ValueError:
                continue
    return None


def _extract_preamble_month_year(preamble_rows: list[tuple]) -> tuple[int, int] | None:
    for row in preamble_rows:
        for cell in row:
            parsed = _parse_date(cell)
            if parsed is not None:
                return (parsed.year, parsed.month)
            if isinstance(cell, str):
                text_val = " ".join(cell.strip().split())
                for fmt in ("%B %Y", "%b %Y", "%B-%Y", "%b-%Y", "%m/%Y", "%m-%Y"):
                    match = re.search(
                        r"([A-Za-z]{3,9}[-\s]\d{4}|\d{1,2}[-/]\d{4})",
                        text_val,
                    )
                    if match:
                        try:
                            dt = datetime.strptime(match.group(1), fmt)
                            return (dt.year, dt.month)
                        except ValueError:
                            continue
    return None


def _parse_header_date(
    val: object,
    fallback_year: int,
    fallback_month: int | None = None,
) -> date | None:
    parsed = _parse_date(val)
    if parsed is not None:
        return parsed
    text_val = " ".join(str(val or "").strip().split())
    if not text_val:
        return None
    for fmt in ("%d %b", "%d-%b", "%b %d", "%b-%d", "%d %B", "%B %d"):
        try:
            d = datetime.strptime(f"{text_val} {fallback_year}", f"{fmt} %Y").date()
            return d
        except ValueError:
            continue
    if fallback_month is not None:
        weekday_day = re.match(
            r"^(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*[\s\-]+(\d{1,2})$",
            text_val,
            re.IGNORECASE,
        )
        if weekday_day:
            try:
                return date(fallback_year, fallback_month, int(weekday_day.group(1)))
            except ValueError:
                return None
    return None


def _parse_time(val: object) -> time | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, datetime):
        return val.time().replace(tzinfo=None)
    if isinstance(val, time):
        return val.replace(tzinfo=None)
    if isinstance(val, timedelta):
        total_secs = int(val.total_seconds())
        if 0 <= total_secs < 86400:
            return (datetime.min + timedelta(seconds=total_secs)).time()
        return None
    if isinstance(val, (int, float)):
        frac = float(val) % 1.0
        if 0 < float(val) < 1 or (isinstance(val, float) and float(val) >= 1):
            total_secs = int(round(frac * 86400)) % 86400
            return (datetime.min + timedelta(seconds=total_secs)).time()
        return None
    text_val = " ".join(str(val).strip().upper().split())
    text_val = re.sub(r"(\d)\s*(AM|PM)$", r"\1 \2", text_val)
    if not text_val or text_val in {"-", "--", "—", "NA", "N/A", "00:00:00"}:
        return None
    # Handle full datetime string
    if " " in text_val and any(sep in text_val.split(" ")[0] for sep in ("-", "/")):
        text_val = text_val.split(" ", 1)[1].strip()
    # Allow dot notation like 09.30 or 9.30 AM
    if re.match(r"^\d{1,2}\.\d{2}(?:\.\d{2})?(?:\s*(?:AM|PM))?$", text_val):
        text_val = text_val.replace(".", ":")
    for fmt in TIME_FORMATS:
        try:
            return datetime.strptime(text_val, fmt).time()
        except ValueError:
            continue
    return None


def _extract_in_out_from_punches(val: object) -> tuple[time | None, time | None]:
    if val is None:
        return None, None
    tokens = re.findall(r"\b\d{1,2}[:.]\d{2}(?::\d{2})?(?:\s*(?:AM|PM))?\b", str(val), flags=re.IGNORECASE)
    parsed = [t for t in (_parse_time(tok) for tok in tokens) if t is not None]
    if not parsed:
        return None, None
    if len(parsed) == 1:
        return parsed[0], None
    return min(parsed), max(parsed)


def _parse_duration_seconds(val: object) -> int | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        if val >= 0:
            return int(round(val * 3600)) if val <= 24 else int(round(val * 60))
        return None
    if isinstance(val, time):
        return val.hour * 3600 + val.minute * 60 + val.second
    if isinstance(val, timedelta):
        return max(0, int(round(val.total_seconds())))
    text_val = str(val).strip().casefold()
    if not text_val or text_val in {"-", "--", "—"}:
        return None
    colon_match = re.match(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$", text_val)
    if colon_match:
        hours = int(colon_match.group(1))
        mins = int(colon_match.group(2))
        secs = int(colon_match.group(3) or 0)
        return hours * 3600 + mins * 60 + secs
    hms_match = re.search(
        r"(\d+)\s*h(?:ours?|rs?)?(?:\s*(\d+)\s*m(?:ins?|inutes?)?)?(?:\s*(\d+)\s*s(?:ecs?|econds?)?)?",
        text_val,
    )
    if hms_match:
        hours = int(hms_match.group(1))
        mins = int(hms_match.group(2) or 0)
        secs = int(hms_match.group(3) or 0)
        return hours * 3600 + mins * 60 + secs
    return None


def _parse_duration_minutes(val: object) -> int | None:
    secs = _parse_duration_seconds(val)
    return (secs // 60) if secs is not None else None


def _parse_attendance_status(val: object) -> str | None:
    if val is None:
        return None
    norm = " ".join(str(val).replace("_", " ").split()).casefold()
    if not norm or norm in {"-", "--", "—"}:
        return None
    if norm in STATUS_ALIASES:
        return STATUS_ALIASES[norm]
    if "present" in norm:
        return "present"
    if "half" in norm:
        return "half_day"
    if "absent" in norm:
        return "absent"
    if "leave" in norm:
        return "on_leave"
    if "week" in norm and "off" in norm:
        return "week_off"
    if "holiday" in norm:
        return "holiday"
    if "late" in norm:
        return "late"
    return None


def _parse_excel_active_flag(val: object) -> bool | None:
    if val is None:
        return None
    if isinstance(val, bool):
        return val
    norm = " ".join(str(val).split()).casefold()
    if not norm:
        return None
    if norm in {"active", "yes", "true", "1", "y", "enabled"}:
        return True
    if norm in {"inactive", "terminated", "resigned", "disabled", "no", "false", "0", "n"}:
        return False
    return None


def _extract_preamble_date(preamble_rows: list[tuple]) -> date | None:
    for row in preamble_rows:
        for cell in row:
            parsed = _parse_date(cell)
            if parsed is not None:
                return parsed
            if isinstance(cell, str):
                match = re.search(
                    r"(\d{4}-\d{2}-\d{2}|\d{2}[-/]\d{2}[-/]\d{4}|\d{1,2}[-\s][A-Za-z]{3,9}[-\s]\d{4})",
                    cell,
                )
                if match:
                    found = _parse_date(match.group(1))
                    if found is not None:
                        return found
    return None


def parse_attendance_workbook(
    contents: bytes,
    require_attendance: bool = False,
) -> ParsedWorkbook:
    """Parse an uploaded .xlsx file, directly checking columns, names, and dates."""
    try:
        from openpyxl import load_workbook
        from openpyxl.utils.exceptions import InvalidFileException
    except ModuleNotFoundError as exc:
        raise HTTPException(
            503, "Workbook reader is unavailable in the running backend environment"
        ) from exc

    try:
        workbook = load_workbook(BytesIO(contents), read_only=True, data_only=True)
        sheet = workbook.active
        if sheet is None:
            raise HTTPException(422, "Workbook has no active worksheet")

        iterator = enumerate(sheet.iter_rows(values_only=True), start=1)
        preamble: list[tuple] = []
        raw_header_row: tuple | None = None
        code_col = name_col = first_name_col = last_name_col = None
        date_col = status_col = active_col = in_col = out_col = duration_col = idle_col = punches_col = None
        saw_row = False

        for row_num, candidate in islice(iterator, 50):
            saw_row = True
            headers = [_normalize_header(v) for v in candidate]

            def col(*aliases: str) -> int | None:
                return next((headers.index(alias) for alias in aliases if alias in headers), None)

            c_col = col(
                "employee code",
                "biometric employee code",
                "smart office employee code",
                "emp code",
                "e code",
                "code",
                "emp id",
                "employee id",
            )
            n_col = col("employee name", "name", "emp name", "full name", "staff name")
            fn_col = col("first name", "firstname", "emp first name")
            ln_col = col("last name", "lastname", "emp last name")
            d_col = col(
                "date",
                "attendance date",
                "work date",
                "att date",
                "punch date",
                "log date",
            )
            s_col = col("status", "attendance status", "att status", "present status")
            a_col = col(
                "employment status",
                "employee status",
                "emp status",
                "active",
                "is active",
            )
            i_col = col(
                "in time",
                "actual in time",
                "actual in",
                "a in time",
                "a in",
                "first in",
                "check in",
                "punch in",
                "punch in time",
                "in punch",
                "clock in",
                "time in",
                "first punch",
                "entry time",
                "arrival time",
                "arr time",
                "login time",
                "login",
                "start time",
                "s in time",
                "in",
            )
            o_col = col(
                "out time",
                "actual out time",
                "actual out",
                "a out time",
                "a out",
                "last out",
                "check out",
                "punch out",
                "punch out time",
                "out punch",
                "clock out",
                "time out",
                "last punch",
                "exit time",
                "departure time",
                "dep time",
                "logout time",
                "logout",
                "end time",
                "s out time",
                "out",
            )
            dur_col = col(
                "duration",
                "work dur",
                "worked hours",
                "worked time",
                "effective worked",
                "total duration",
                "tot dur",
                "hours",
                "working hours",
                "work hours",
            )
            idl_col = col(
                "idle time",
                "idle duration",
                "idle hours",
                "idle mins",
                "idle minutes",
                "idle",
                "break time",
                "break duration",
                "break",
                "inactive time",
            )
            p_col = col("punch records", "punches", "punch times", "all punches", "timings")

            has_name_col = n_col is not None or (fn_col is not None and ln_col is not None)
            if require_attendance:
                pre_my = _extract_preamble_month_year(preamble)
                pre_dt = _extract_preamble_date(preamble)
                yr = pre_my[0] if pre_my else (pre_dt.year if pre_dt else datetime.now(UTC).year)
                mo = pre_my[1] if pre_my else (pre_dt.month if pre_dt else None)
                has_horiz_date = any(
                    _parse_header_date(cell, yr, mo) is not None
                    for idx, cell in enumerate(candidate)
                    if idx not in {c_col, n_col, fn_col, ln_col, s_col, a_col, i_col, o_col, dur_col, idl_col, p_col}
                )
                header_ok = has_name_col and (
                    d_col is not None
                    or has_horiz_date
                    or s_col is not None
                    or i_col is not None
                    or o_col is not None
                    or p_col is not None
                    or c_col is not None
                )
            else:
                header_ok = c_col is not None and has_name_col

            if header_ok:
                raw_header_row = candidate
                code_col = c_col
                name_col = n_col
                first_name_col = fn_col
                last_name_col = ln_col
                date_col = d_col
                status_col = s_col
                active_col = a_col
                in_col = i_col
                out_col = o_col
                duration_col = dur_col
                idle_col = idl_col
                punches_col = p_col
                break
            preamble.append(candidate)

        if not saw_row:
            raise HTTPException(422, "Active worksheet is empty")
        if name_col is None and (first_name_col is None or last_name_col is None):
            raise HTTPException(
                422,
                "Missing required name column in Excel sheet. Include 'Employee Name' (or 'First Name' and 'Last Name').",
            )
        if not require_attendance and code_col is None:
            raise HTTPException(
                422,
                "Workbook requires Employee Code and Employee Name (or First Name and Last Name) columns within the first 50 rows",
            )

        # Detect horizontal date columns if no explicit Date column is present
        preamble_date = _extract_preamble_date(preamble)
        preamble_my = _extract_preamble_month_year(preamble)
        fallback_year = (
            preamble_my[0]
            if preamble_my
            else (preamble_date.year if preamble_date else datetime.now(UTC).year)
        )
        fallback_month = (
            preamble_my[1]
            if preamble_my
            else (preamble_date.month if preamble_date else None)
        )
        horizontal_date_cols: list[tuple[int, date]] = []
        if date_col is None and raw_header_row is not None:
            reserved = {
                c
                for c in (
                    code_col,
                    name_col,
                    first_name_col,
                    last_name_col,
                    status_col,
                    active_col,
                    in_col,
                    out_col,
                    duration_col,
                    idle_col,
                    punches_col,
                )
                if c is not None
            }
            for idx, header_cell in enumerate(raw_header_row):
                if idx in reserved:
                    continue
                parsed_hdr_date = _parse_header_date(header_cell, fallback_year, fallback_month)
                if parsed_hdr_date is not None:
                    horizontal_date_cols.append((idx, parsed_hdr_date))

        if require_attendance:
            if date_col is None and not horizontal_date_cols and preamble_date is None:
                raise HTTPException(
                    422,
                    "Missing date column or attendance date headers in Excel sheet. Include a 'Date' column or date headers.",
                )
            if not horizontal_date_cols and status_col is None and in_col is None and out_col is None and punches_col is None:
                raise HTTPException(
                    422,
                    "Missing attendance status or time columns in Excel sheet (e.g. 'Status', 'In Time', or 'Out Time').",
                )

        employee_pairs: list[tuple[str, str]] = []
        attendance_rows: list[ParsedAttendanceRow] = []
        inactive_in_excel: set[str] = set()
        source_row_count = 0

        for excel_row_num, row in iterator:
            if source_row_count >= MAX_XLSX_ROWS:
                raise HTTPException(413, "Workbook exceeds 50,000 rows")

            if all(cell is None or str(cell).strip() == "" for cell in row):
                continue

            code_cell = row[code_col] if (code_col is not None and code_col < len(row)) else None
            name_cell = row[name_col] if (name_col is not None and name_col < len(row)) else None
            fn_cell = row[first_name_col] if (first_name_col is not None and first_name_col < len(row)) else None
            ln_cell = row[last_name_col] if (last_name_col is not None and last_name_col < len(row)) else None

            if code_cell is not None and not isinstance(code_cell, (str, int, float)):
                raise HTTPException(422, "Employee Code cells must be text or numeric IDs")

            code = _coerce_code(code_cell)
            first_name = str(fn_cell or "").strip() if fn_cell is not None else ""
            last_name = str(ln_cell or "").strip() if ln_cell is not None else ""

            if name_cell is not None and str(name_cell).strip():
                full_name = " ".join(str(name_cell).strip().split())
                if not first_name and not last_name:
                    parts = full_name.split(" ")
                    first_name = parts[0]
                    last_name = " ".join(parts[1:]) if len(parts) > 1 else ""
            else:
                full_name = " ".join(filter(None, (first_name, last_name)))

            if not full_name:
                if require_attendance:
                    raise HTTPException(
                        422, f"Missing employee name in Excel row {excel_row_num}."
                    )
                raise HTTPException(422, "Every attendance row requires a code and name")

            if not require_attendance and (not code or len(code) > 100):
                raise HTTPException(422, "Every attendance row requires a code and name")

            source_row_count += 1
            excel_active = (
                _parse_excel_active_flag(row[active_col] if active_col < len(row) else None)
                if active_col is not None
                else None
            )
            if excel_active is False and code:
                inactive_in_excel.add(code)

            if code:
                employee_pairs.append((code, full_name))

            if horizontal_date_cols:
                for col_idx, col_date in horizontal_date_cols:
                    cell_val = row[col_idx] if col_idx < len(row) else None
                    parsed_status = _parse_attendance_status(cell_val)
                    if parsed_status is None:
                        continue
                    attendance_rows.append(
                        ParsedAttendanceRow(
                            biometric_code=code,
                            employee_name=full_name,
                            first_name=first_name,
                            last_name=last_name,
                            excel_active=excel_active,
                            work_date=col_date,
                            status=parsed_status,
                            in_time=None,
                            out_time=None,
                            worked_minutes=480 if parsed_status == "present" else (240 if parsed_status == "half_day" else 0),
                            worked_seconds=(480 * 60) if parsed_status == "present" else ((240 * 60) if parsed_status == "half_day" else 0),
                        )
                    )
            else:
                raw_date = row[date_col] if (date_col is not None and date_col < len(row)) else None
                row_date = _parse_date(raw_date) if date_col is not None else preamble_date
                if (
                    require_attendance
                    and date_col is not None
                    and raw_date is not None
                    and str(raw_date).strip() not in {"", "-", "--", "—"}
                    and row_date is None
                ):
                    raise HTTPException(
                        422, f"Invalid date '{raw_date}' in Excel row {excel_row_num}."
                    )

                raw_status = row[status_col] if (status_col is not None and status_col < len(row)) else None
                parsed_status = _parse_attendance_status(raw_status)
                # Handle case where Status column itself holds Active/Inactive instead of attendance status
                if parsed_status is None and raw_status is not None and active_col is None:
                    flag = _parse_excel_active_flag(raw_status)
                    if flag is False:
                        excel_active = False
                        if code:
                            inactive_in_excel.add(code)

                in_t = _parse_time(row[in_col] if (in_col is not None and in_col < len(row)) else None)
                out_t = _parse_time(row[out_col] if (out_col is not None and out_col < len(row)) else None)
                if (in_t is None or out_t is None) and punches_col is not None:
                    p_in, p_out = _extract_in_out_from_punches(
                        row[punches_col] if punches_col < len(row) else None
                    )
                    in_t = in_t or p_in
                    out_t = out_t or p_out

                dur_secs = (
                    _parse_duration_seconds(row[duration_col] if duration_col < len(row) else None)
                    if duration_col is not None
                    else None
                )
                idle_secs = (
                    _parse_duration_seconds(row[idle_col] if idle_col < len(row) else None)
                    if idle_col is not None
                    else None
                )

                if row_date is not None and (parsed_status is not None or in_t is not None or out_t is not None):
                    span_secs: int | None = None
                    if in_t is not None and out_t is not None:
                        dt_in = datetime.combine(row_date, in_t)
                        dt_out = datetime.combine(row_date, out_t)
                        if dt_out >= dt_in:
                            span_secs = int((dt_out - dt_in).total_seconds())
                    if dur_secs is None and span_secs is not None:
                        dur_secs = max(0, span_secs - max(0, idle_secs or 0))
                    elif dur_secs is not None and span_secs is not None and idle_secs is not None and idle_secs > 0 and dur_secs == span_secs:
                        dur_secs = max(0, span_secs - idle_secs)
                    if parsed_status is None:
                        dur_mins_check = (dur_secs // 60) if dur_secs is not None else None
                        if in_t is not None and out_t is not None:
                            parsed_status = "half_day" if (dur_mins_check is not None and 0 < dur_mins_check < 240) else "present"
                        elif in_t is not None:
                            parsed_status = "incomplete"
                        else:
                            parsed_status = "absent"
                    if dur_secs is None:
                        dur_secs = (480 * 60) if parsed_status in {"present", "late"} else ((240 * 60) if parsed_status == "half_day" else 0)

                    safe_secs = max(0, dur_secs)
                    attendance_rows.append(
                        ParsedAttendanceRow(
                            biometric_code=code,
                            employee_name=full_name,
                            first_name=first_name,
                            last_name=last_name,
                            excel_active=excel_active,
                            work_date=row_date,
                            status=parsed_status,
                            in_time=in_t,
                            out_time=out_t,
                            worked_minutes=safe_secs // 60,
                            worked_seconds=safe_secs,
                        )
                    )

        if source_row_count == 0 or (not require_attendance and not employee_pairs):
            raise HTTPException(422, "Workbook has no employee attendance rows")
        if require_attendance and not attendance_rows:
            raise HTTPException(
                422,
                "No valid attendance records with dates and statuses were found in the Excel sheet.",
            )
        workbook.close()
        return ParsedWorkbook(
            employee_pairs=employee_pairs,
            attendance_rows=attendance_rows,
            source_row_count=source_row_count,
            inactive_in_excel=inactive_in_excel,
        )
    except HTTPException:
        raise
    except (BadZipFile, InvalidFileException):
        raise HTTPException(
            422, "File is not a valid .xlsx workbook; export it again as Excel Workbook"
        ) from None
    except Exception as exc:
        raise HTTPException(
            422, "Could not read workbook; check that the first worksheet contains readable rows"
        ) from exc


def import_parsed_attendance(
    db: Session,
    parsed: ParsedWorkbook,
    actor: User | None = None,
    match_by_name_first: bool = False,
    file_name: str | None = None,
    upload_source: str = "hr_portal",
) -> dict:
    """Persist attendance_punches and daily_attendance rows for matched ACTIVE employees."""
    if not parsed.attendance_rows:
        return {
            "upload_log_id": None,
            "file_name": Path(file_name).name if file_name else None,
            "total_employees_present": 0,
            "imported_count": 0,
            "punches_created": 0,
            "matched_names": [],
            "unmatched_names": [],
            "unmatched_details": [],
            "skipped_unmapped": 0,
            "skipped_inactive": 0,
            "dates": [],
        }

    employees = list(
        db.scalars(select(Employee).where(Employee.deleted_at.is_(None))).all()
    )
    by_bio_code: dict[str, Employee] = {
        e.biometric_employee_code: e
        for e in employees
        if e.biometric_employee_code
    }
    by_emp_code: dict[str, Employee] = {
        e.employee_code: e for e in employees if e.employee_code
    }

    active_by_name: dict[str, dict[UUID, Employee]] = {}
    inactive_by_name: dict[str, dict[UUID, Employee]] = {}
    for e in employees:
        target = active_by_name if is_employee_active(e) else inactive_by_name
        for candidate_name in (employee_full_name(e), employee_first_last_name(e)):
            key_name = normalized_name(candidate_name)
            if key_name:
                target.setdefault(key_name, {})[e.id] = e

    resolved_rows: list[tuple[Employee, ParsedAttendanceRow]] = []
    matched_names: list[str] = []
    matched_seen: set[str] = set()
    unmatched_names: list[str] = []
    unmatched_reasons: dict[str, str] = {}
    skipped_unmapped = 0
    skipped_inactive = 0

    def record_unmatched(display_name: str, reason: str, inactive: bool = False) -> None:
        nonlocal skipped_inactive, skipped_unmapped
        if inactive:
            skipped_inactive += 1
        else:
            skipped_unmapped += 1
        if display_name not in unmatched_reasons:
            unmatched_names.append(display_name)
            unmatched_reasons[display_name] = reason

    for item in parsed.attendance_rows:
        if item.work_date is None or item.status not in VALID_ATTENDANCE_STATUSES:
            continue

        row_keys: list[str] = []
        fl_key = normalized_name(" ".join(filter(None, (item.first_name, item.last_name))))
        fn_key = normalized_name(item.employee_name)
        for k in (fl_key, fn_key):
            if k and k not in row_keys:
                row_keys.append(k)

        if item.excel_active is False:
            record_unmatched(item.employee_name, "Marked inactive in Excel sheet", inactive=True)
            continue

        emp: Employee | None = None
        if not match_by_name_first and item.biometric_code:
            emp = by_bio_code.get(item.biometric_code) or by_emp_code.get(item.biometric_code)
            if emp is not None and not is_employee_active(emp):
                record_unmatched(item.employee_name, "Employee is inactive", inactive=True)
                continue

        if emp is None:
            matched_active: dict[UUID, Employee] = {}
            for k in row_keys:
                matched_active.update(active_by_name.get(k, {}))

            if len(matched_active) == 1:
                emp = next(iter(matched_active.values()))
            elif len(matched_active) > 1:
                record_unmatched(
                    item.employee_name,
                    "Multiple active employees share this name",
                    inactive=False,
                )
                continue
            else:
                has_inactive = any(k in inactive_by_name for k in row_keys)
                if has_inactive:
                    record_unmatched(item.employee_name, "Employee is inactive", inactive=True)
                else:
                    record_unmatched(
                        item.employee_name,
                        "Employee name not found in active employees",
                        inactive=False,
                    )
                continue

        emp_display = employee_full_name(emp)
        if emp_display not in matched_seen:
            matched_seen.add(emp_display)
            matched_names.append(emp_display)
        resolved_rows.append((emp, item))

    batch_id: UUID = uuid4()
    imported_count = 0
    punches_created = 0
    touched_dates: set[date] = set()
    present_employee_ids: set[UUID] = set()

    work_dates = sorted({item.work_date for _, item in resolved_rows if item.work_date is not None})
    candidate_emp_ids = list({emp.id for emp, _ in resolved_rows})
    existing_daily_map: dict[tuple[UUID, date], DailyAttendance] = {}
    if work_dates and candidate_emp_ids:
        existing_rows = db.scalars(
            select(DailyAttendance).where(
                DailyAttendance.employee_id.in_(candidate_emp_ids),
                DailyAttendance.work_date.in_(work_dates),
            )
        ).all()
        existing_daily_map = {(row.employee_id, row.work_date): row for row in existing_rows}

    event_candidates: list[str] = []
    for emp, item in resolved_rows:
        assert item.work_date is not None
        date_iso = item.work_date.isoformat()
        code_tag = item.biometric_code or emp.biometric_employee_code or emp.employee_code
        if item.in_time is not None:
            hhmmss = item.in_time.strftime("%H%M%S")
            event_candidates.append(f"xlsx:{emp.id}:{date_iso}:IN:{hhmmss}")
            if item.biometric_code:
                event_candidates.append(f"xlsx:{code_tag}:{date_iso}:IN:{hhmmss}")
        if item.out_time is not None:
            hhmmss = item.out_time.strftime("%H%M%S")
            event_candidates.append(f"xlsx:{emp.id}:{date_iso}:OUT:{hhmmss}")
            if item.biometric_code:
                event_candidates.append(f"xlsx:{code_tag}:{date_iso}:OUT:{hhmmss}")

    existing_event_ids: set[str] = set()
    if event_candidates:
        existing_event_ids = set(
            db.scalars(
                select(AttendancePunch.source_event_id).where(
                    AttendancePunch.source == "biometric",
                    AttendancePunch.source_event_id.in_(event_candidates),
                )
            ).all()
        )

    app_tz = get_reminder_timezone()
    for emp, item in resolved_rows:
        assert item.work_date is not None
        date_iso = item.work_date.isoformat()
        punch_bio_code = emp.biometric_employee_code or item.biometric_code or emp.employee_code
        legacy_tag = item.biometric_code or emp.biometric_employee_code or emp.employee_code

        first_in_dt = (
            datetime.combine(item.work_date, item.in_time, tzinfo=app_tz)
            if item.in_time is not None
            else None
        )
        last_out_dt = (
            datetime.combine(item.work_date, item.out_time, tzinfo=app_tz)
            if item.out_time is not None
            else None
        )
        if first_in_dt is not None and last_out_dt is not None and last_out_dt < first_in_dt:
            last_out_dt = first_in_dt

        if first_in_dt is not None and item.in_time is not None:
            hhmmss = item.in_time.strftime("%H%M%S")
            in_evt = f"xlsx:{emp.id}:{date_iso}:IN:{hhmmss}"
            legacy_in_evt = f"xlsx:{legacy_tag}:{date_iso}:IN:{hhmmss}"
            if in_evt not in existing_event_ids and legacy_in_evt not in existing_event_ids:
                db.add(
                    AttendancePunch(
                        employee_id=emp.id,
                        biometric_employee_code=punch_bio_code,
                        punched_at=first_in_dt,
                        punch_type="IN",
                        source="biometric",
                        source_event_id=in_evt,
                        import_batch_id=batch_id,
                        created_by_user_id=actor.id if actor is not None else None,
                    )
                )
                existing_event_ids.add(in_evt)
                punches_created += 1

        if last_out_dt is not None and item.out_time is not None:
            hhmmss = item.out_time.strftime("%H%M%S")
            out_evt = f"xlsx:{emp.id}:{date_iso}:OUT:{hhmmss}"
            legacy_out_evt = f"xlsx:{legacy_tag}:{date_iso}:OUT:{hhmmss}"
            if out_evt not in existing_event_ids and legacy_out_evt not in existing_event_ids:
                db.add(
                    AttendancePunch(
                        employee_id=emp.id,
                        biometric_employee_code=punch_bio_code,
                        punched_at=last_out_dt,
                        punch_type="OUT",
                        source="biometric",
                        source_event_id=out_evt,
                        import_batch_id=batch_id,
                        created_by_user_id=actor.id if actor is not None else None,
                    )
                )
                existing_event_ids.add(out_evt)
                punches_created += 1

        worked_secs = max(
            0,
            item.worked_seconds
            if getattr(item, "worked_seconds", 0) > 0
            else (item.worked_minutes or 0) * 60,
        )
        worked_mins = worked_secs // 60
        key = (emp.id, item.work_date)
        existing_daily = existing_daily_map.get(key)
        approved_leave = db.scalar(
            select(LeaveRequestRecord.id)
            .where(
                LeaveRequestRecord.employee_id == emp.id,
                LeaveRequestRecord.status == "APPROVED",
                LeaveRequestRecord.from_date <= item.work_date,
                LeaveRequestRecord.to_date >= item.work_date,
            )
            .limit(1)
        )
        bio_snapshot = {
            "kind": "biometric_base",
            "first_in": first_in_dt.isoformat() if first_in_dt else None,
            "last_out": last_out_dt.isoformat() if last_out_dt else None,
            "worked_minutes": worked_mins,
            "worked_seconds": worked_secs,
            "status": item.status,
        }
        if existing_daily is not None:
            if existing_daily.finalized_at is not None:
                # Finalized records are immutable through routine imports. HR
                # must record an explicit correction before new source data lands.
                continue
            if not existing_daily.manual_override:
                if approved_leave is not None:
                    other_history = [
                        h for h in (existing_daily.adjustment_history or [])
                        if not (isinstance(h, dict) and h.get("kind") == "biometric_base")
                    ]
                    existing_daily.adjustment_history = [*other_history, bio_snapshot]
                    existing_daily.source = "combined"
                    existing_daily.remarks = "Approved leave; biometric import retained"
                    imported_count += 1
                    touched_dates.add(item.work_date)
                    continue
                other_history = [
                    h
                    for h in (existing_daily.adjustment_history or [])
                    if not (isinstance(h, dict) and h.get("kind") == "biometric_base")
                ]
                existing_daily.adjustment_history = [*other_history, bio_snapshot]
                existing_daily.first_in = first_in_dt or existing_daily.first_in
                existing_daily.last_out = last_out_dt or existing_daily.last_out
                if (
                    existing_daily.first_in
                    and existing_daily.last_out
                    and existing_daily.last_out < existing_daily.first_in
                ):
                    existing_daily.last_out = existing_daily.first_in
                existing_daily.worked_minutes = worked_mins
                existing_daily.worked_seconds = worked_secs
                existing_daily.status = item.status
                existing_daily.source = "biometric"
                existing_daily.remarks = "Imported from Excel"
                db.flush()
                from app.services.work_session_service import merge_daily_attendance

                merge_daily_attendance(db, emp.id, item.work_date)
                if existing_daily.status in {"present", "late"}:
                    present_employee_ids.add(emp.id)
                imported_count += 1
                touched_dates.add(item.work_date)
        else:
            record = DailyAttendance(
                employee_id=emp.id,
                work_date=item.work_date,
                first_in=first_in_dt,
                last_out=last_out_dt,
                worked_minutes=worked_mins,
                worked_seconds=worked_secs,
                status="on_leave" if approved_leave is not None else item.status,
                source="biometric",
                adjustment_history=[bio_snapshot],
                remarks=(
                    "Approved leave; imported from Excel"
                    if approved_leave is not None
                    else "Imported from Excel"
                ),
                manual_override=approved_leave is not None,
            )
            db.add(record)
            db.flush()
            existing_daily_map[key] = record
            from app.services.work_session_service import merge_daily_attendance

            merge_daily_attendance(db, emp.id, item.work_date)
            if record.status in {"present", "late"}:
                present_employee_ids.add(emp.id)
            imported_count += 1
            touched_dates.add(item.work_date)

    upload_log_id: str | None = None
    if (
        (imported_count > 0 or punches_created > 0)
        and inspect(db.connection()).has_table("attendance_upload_logs")
    ):
        safe_name = Path(file_name or "attendance_import.xlsx").name[:255]
        upload_log = AttendanceUploadLog(
            batch_id=batch_id,
            file_name=safe_name,
            total_employees_present=len(present_employee_ids),
            attendance_date=max(touched_dates) if touched_dates else None,
            attendance_dates=sorted(d.isoformat() for d in touched_dates),
            uploaded_at=datetime.now(UTC),
            uploaded_by_user_id=actor.id if actor is not None else None,
            upload_source=upload_source,
            total_rows_scanned=parsed.source_row_count,
            total_records_imported=imported_count,
            unmatched_count=len(unmatched_names),
        )
        db.add(upload_log)
        upload_log_id = str(upload_log.id)

    if imported_count > 0 or punches_created > 0:
        db.commit()
        if inspect(db.connection()).has_table("email_dispatch_outbox"):
            try:
                from app.core.config import get_settings
                from app.services.timesheet_service import (
                    _format_time_12h,
                    _resolve_employee_email,
                    send_shortfall_notifications_for_rows,
                )

                required_mins = get_settings().timesheet_required_minutes
                today_local = datetime.now(app_tz).date()
                shortfall_candidates: list[dict] = []
                for emp, item in resolved_rows:
                    assert item.work_date is not None
                    daily = existing_daily_map.get((emp.id, item.work_date))
                    if daily is None:
                        continue
                    is_completed = daily.work_date < today_local or daily.last_out is not None
                    if (
                        is_completed
                        and daily.status in {"present", "half_day", "late", "incomplete"}
                        and (daily.worked_minutes or 0) < required_mins
                    ):
                        shortfall_candidates.append(
                            {
                                "employee_id": emp.id,
                                "employee_name": employee_full_name(emp),
                                "email": _resolve_employee_email(db, emp),
                                "project_name": "Assigned Project",
                                "work_date": daily.work_date,
                                "in_time": _format_time_12h(daily.first_in),
                                "out_time": _format_time_12h(daily.last_out),
                                "worked_minutes": daily.worked_minutes or 0,
                            }
                        )
                if shortfall_candidates:
                    send_shortfall_notifications_for_rows(db, shortfall_candidates)
            except Exception:
                pass

    return {
        "upload_log_id": upload_log_id,
        "file_name": Path(file_name).name if file_name else None,
        "total_employees_present": len(present_employee_ids),
        "imported_count": imported_count,
        "punches_created": punches_created,
        "matched_names": matched_names,
        "unmatched_names": unmatched_names,
        "unmatched_details": [
            {"name": name, "reason": unmatched_reasons[name]}
            for name in unmatched_names
        ],
        "skipped_unmapped": skipped_unmapped,
        "skipped_inactive": skipped_inactive,
        "dates": sorted(d.isoformat() for d in touched_dates),
    }
