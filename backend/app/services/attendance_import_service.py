"""Parse Smart Office / HR attendance Excel workbooks, map active employees, and persist daily attendance."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from io import BytesIO
from itertools import islice
import re
import unicodedata
from uuid import UUID, uuid4
from zipfile import BadZipFile

from fastapi import HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.attendance import AttendancePunch, DailyAttendance
from app.models.hrms import EmployeeEmploymentDetails as Employee, User

MAX_XLSX_BYTES = 10_000_000
MAX_XLSX_ROWS = 50_000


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
    return " ".join(str(val or "").replace("_", " ").split()).casefold()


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


def _parse_header_date(val: object, fallback_year: int) -> date | None:
    parsed = _parse_date(val)
    if parsed is not None:
        return parsed
    text_val = " ".join(str(val or "").strip().split())
    if not text_val:
        return None
    # Match "MON 23" or "23 Nov" with fallback year
    for fmt in ("%d %b", "%d-%b", "%b %d", "%d %B"):
        try:
            d = datetime.strptime(text_val, fmt).date()
            return date(fallback_year, d.month, d.day)
        except ValueError:
            continue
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
    text_val = " ".join(str(val).strip().upper().split())
    if not text_val or text_val in {"-", "--", "—", "NA", "N/A", "00:00:00"}:
        return None
    # Handle full datetime string
    if " " in text_val and any(sep in text_val.split(" ")[0] for sep in ("-", "/")):
        text_val = text_val.split(" ", 1)[1].strip()
    for fmt in TIME_FORMATS:
        try:
            return datetime.strptime(text_val, fmt).time()
        except ValueError:
            continue
    return None


def _parse_duration_minutes(val: object) -> int | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        # If numeric hours (e.g., 8.5 -> 510 mins)
        if val >= 0:
            return int(round(val * 60)) if val <= 24 else int(round(val))
        return None
    if isinstance(val, time):
        return val.hour * 60 + val.minute
    if isinstance(val, timedelta):
        return max(0, int(round(val.total_seconds() // 60)))
    text_val = str(val).strip().casefold()
    if not text_val or text_val in {"-", "--", "—"}:
        return None
    hm_match = re.search(r"(\d+)\s*h(?:ours?|rs?)?\s*(\d+)?\s*m?", text_val)
    if hm_match:
        hours = int(hm_match.group(1))
        mins = int(hm_match.group(2) or 0)
        return hours * 60 + mins
    colon_match = re.match(r"^(\d{1,2}):(\d{2})(?::\d{2})?$", text_val)
    if colon_match:
        return int(colon_match.group(1)) * 60 + int(colon_match.group(2))
    return None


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


def parse_attendance_workbook(contents: bytes) -> ParsedWorkbook:
    """Parse an uploaded .xlsx file supporting both biometric mapping and daily attendance columns."""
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

        iterator = sheet.iter_rows(values_only=True)
        preamble: list[tuple] = []
        raw_header_row: tuple | None = None
        code_col = name_col = first_name_col = last_name_col = None
        date_col = status_col = active_col = in_col = out_col = duration_col = None
        saw_row = False

        for candidate in islice(iterator, 50):
            saw_row = True
            headers = [_normalize_header(v) for v in candidate]

            def col(*aliases: str) -> int | None:
                return next((headers.index(alias) for alias in aliases if alias in headers), None)

            c_col = col(
                "employee code",
                "biometric employee code",
                "smart office employee code",
                "emp code",
                "code",
                "emp id",
            )
            n_col = col("employee name", "name", "emp name", "full name")
            fn_col = col("first name", "firstname", "emp first name")
            ln_col = col("last name", "lastname", "emp last name")

            if c_col is not None and (n_col is not None or (fn_col is not None and ln_col is not None)):
                raw_header_row = candidate
                code_col = c_col
                name_col = n_col
                first_name_col = fn_col
                last_name_col = ln_col
                date_col = col(
                    "date",
                    "attendance date",
                    "work date",
                    "att date",
                    "punch date",
                    "log date",
                )
                status_col = col("status", "attendance status", "att status", "present status")
                active_col = col(
                    "employment status",
                    "employee status",
                    "emp status",
                    "active",
                    "is active",
                )
                in_col = col("in time", "in", "first in", "check in", "punch in", "clock in", "time in")
                out_col = col("out time", "out", "last out", "check out", "punch out", "clock out", "time out")
                duration_col = col("duration", "work dur", "worked hours", "total duration", "tot dur", "hours")
                break
            preamble.append(candidate)

        if not saw_row:
            raise HTTPException(422, "Active worksheet is empty")
        if code_col is None or (name_col is None and (first_name_col is None or last_name_col is None)):
            raise HTTPException(
                422,
                "Workbook requires Employee Code and Employee Name (or First Name and Last Name) columns within the first 50 rows",
            )

        # Detect horizontal date columns if no explicit Date column is present
        preamble_date = _extract_preamble_date(preamble)
        fallback_year = preamble_date.year if preamble_date else datetime.now(UTC).year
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
                )
                if c is not None
            }
            for idx, header_cell in enumerate(raw_header_row):
                if idx in reserved:
                    continue
                parsed_hdr_date = _parse_header_date(header_cell, fallback_year)
                if parsed_hdr_date is not None:
                    horizontal_date_cols.append((idx, parsed_hdr_date))

        employee_pairs: list[tuple[str, str]] = []
        attendance_rows: list[ParsedAttendanceRow] = []
        inactive_in_excel: set[str] = set()
        source_row_count = 0

        for row in iterator:
            if source_row_count >= MAX_XLSX_ROWS:
                raise HTTPException(413, "Workbook exceeds 50,000 rows")

            code_cell = row[code_col] if code_col < len(row) else None
            name_cell = row[name_col] if (name_col is not None and name_col < len(row)) else None
            fn_cell = row[first_name_col] if (first_name_col is not None and first_name_col < len(row)) else None
            ln_cell = row[last_name_col] if (last_name_col is not None and last_name_col < len(row)) else None

            if code_cell is None and name_cell is None and fn_cell is None and ln_cell is None:
                continue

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

            if not code or not full_name or len(code) > 100:
                raise HTTPException(422, "Every attendance row requires a code and name")

            source_row_count += 1
            excel_active = (
                _parse_excel_active_flag(row[active_col] if active_col < len(row) else None)
                if active_col is not None
                else None
            )
            if excel_active is False:
                inactive_in_excel.add(code)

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
                        )
                    )
            else:
                row_date = (
                    _parse_date(row[date_col] if date_col < len(row) else None)
                    if date_col is not None
                    else preamble_date
                )
                raw_status = row[status_col] if (status_col is not None and status_col < len(row)) else None
                parsed_status = _parse_attendance_status(raw_status)
                # Handle case where Status column itself holds Active/Inactive instead of attendance status
                if parsed_status is None and raw_status is not None and active_col is None:
                    flag = _parse_excel_active_flag(raw_status)
                    if flag is False:
                        excel_active = False
                        inactive_in_excel.add(code)

                in_t = _parse_time(row[in_col] if (in_col is not None and in_col < len(row)) else None)
                out_t = _parse_time(row[out_col] if (out_col is not None and out_col < len(row)) else None)
                dur_mins = (
                    _parse_duration_minutes(row[duration_col] if duration_col < len(row) else None)
                    if duration_col is not None
                    else None
                )

                if row_date is not None and (parsed_status is not None or in_t is not None or out_t is not None):
                    if dur_mins is None and in_t is not None and out_t is not None:
                        dt_in = datetime.combine(row_date, in_t)
                        dt_out = datetime.combine(row_date, out_t)
                        if dt_out >= dt_in:
                            dur_mins = int((dt_out - dt_in).total_seconds() // 60)
                    if parsed_status is None:
                        if in_t is not None and out_t is not None:
                            parsed_status = "half_day" if (dur_mins is not None and 0 < dur_mins < 240) else "present"
                        elif in_t is not None:
                            parsed_status = "incomplete"
                        else:
                            parsed_status = "absent"
                    if dur_mins is None:
                        dur_mins = 480 if parsed_status in {"present", "late"} else (240 if parsed_status == "half_day" else 0)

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
                            worked_minutes=max(0, dur_mins),
                        )
                    )

        if not employee_pairs:
            raise HTTPException(422, "Workbook has no employee attendance rows")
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
    actor: User,
) -> dict:
    """Persist attendance_punches and daily_attendance rows for mapped ACTIVE employees."""
    if not parsed.attendance_rows:
        return {
            "imported_count": 0,
            "punches_created": 0,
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
    inactive_names: set[str] = set()
    for e in employees:
        if not is_employee_active(e):
            for candidate_name in (employee_full_name(e), employee_first_last_name(e)):
                key_name = normalized_name(candidate_name)
                if key_name:
                    inactive_names.add(key_name)

    batch_id: UUID = uuid4()
    imported_count = 0
    punches_created = 0
    skipped_unmapped = 0
    skipped_inactive = 0
    touched_dates: set[date] = set()

    # Load existing daily attendance records for affected (employee_id, work_date)
    work_dates = sorted({r.work_date for r in parsed.attendance_rows if r.work_date is not None})
    candidate_emp_ids = [e.id for e in employees if is_employee_active(e)]
    existing_daily_map: dict[tuple[UUID, date], DailyAttendance] = {}
    if work_dates and candidate_emp_ids:
        existing_rows = db.scalars(
            select(DailyAttendance).where(
                DailyAttendance.employee_id.in_(candidate_emp_ids),
                DailyAttendance.work_date.in_(work_dates),
            )
        ).all()
        existing_daily_map = {(row.employee_id, row.work_date): row for row in existing_rows}

    existing_event_ids: set[str] = set()
    event_candidates: list[str] = []
    for item in parsed.attendance_rows:
        if item.work_date is None:
            continue
        if item.in_time is not None:
            event_candidates.append(
                f"xlsx:{item.biometric_code}:{item.work_date.isoformat()}:IN:{item.in_time.strftime('%H%M%S')}"
            )
        if item.out_time is not None:
            event_candidates.append(
                f"xlsx:{item.biometric_code}:{item.work_date.isoformat()}:OUT:{item.out_time.strftime('%H%M%S')}"
            )
    if event_candidates:
        existing_event_ids = set(
            db.scalars(
                select(AttendancePunch.source_event_id).where(
                    AttendancePunch.source == "biometric",
                    AttendancePunch.source_event_id.in_(event_candidates),
                )
            ).all()
        )

    for item in parsed.attendance_rows:
        if item.work_date is None or item.status not in VALID_ATTENDANCE_STATUSES:
            continue

        emp = by_bio_code.get(item.biometric_code) or by_emp_code.get(item.biometric_code)
        if emp is None:
            if item.excel_active is False or normalized_name(item.employee_name) in inactive_names:
                skipped_inactive += 1
            else:
                skipped_unmapped += 1
            continue

        if not is_employee_active(emp) or item.excel_active is False:
            skipped_inactive += 1
            continue

        first_in_dt = (
            datetime.combine(item.work_date, item.in_time, tzinfo=UTC)
            if item.in_time is not None
            else None
        )
        last_out_dt = (
            datetime.combine(item.work_date, item.out_time, tzinfo=UTC)
            if item.out_time is not None
            else None
        )
        if first_in_dt is not None and last_out_dt is not None and last_out_dt < first_in_dt:
            last_out_dt = first_in_dt

        # Insert raw punch evidence idempotently
        if first_in_dt is not None and item.in_time is not None:
            in_evt = f"xlsx:{item.biometric_code}:{item.work_date.isoformat()}:IN:{item.in_time.strftime('%H%M%S')}"
            if in_evt not in existing_event_ids:
                db.add(
                    AttendancePunch(
                        employee_id=emp.id,
                        biometric_employee_code=emp.biometric_employee_code or item.biometric_code,
                        punched_at=first_in_dt,
                        punch_type="IN",
                        source="biometric",
                        source_event_id=in_evt,
                        import_batch_id=batch_id,
                        created_by_user_id=actor.id,
                    )
                )
                existing_event_ids.add(in_evt)
                punches_created += 1

        if last_out_dt is not None and item.out_time is not None:
            out_evt = f"xlsx:{item.biometric_code}:{item.work_date.isoformat()}:OUT:{item.out_time.strftime('%H%M%S')}"
            if out_evt not in existing_event_ids:
                db.add(
                    AttendancePunch(
                        employee_id=emp.id,
                        biometric_employee_code=emp.biometric_employee_code or item.biometric_code,
                        punched_at=last_out_dt,
                        punch_type="OUT",
                        source="biometric",
                        source_event_id=out_evt,
                        import_batch_id=batch_id,
                        created_by_user_id=actor.id,
                    )
                )
                existing_event_ids.add(out_evt)
                punches_created += 1

        worked_mins = max(0, item.worked_minutes or 0)
        key = (emp.id, item.work_date)
        existing_daily = existing_daily_map.get(key)
        if existing_daily is not None:
            if not existing_daily.manual_override:
                existing_daily.first_in = first_in_dt or existing_daily.first_in
                existing_daily.last_out = last_out_dt or existing_daily.last_out
                if existing_daily.first_in and existing_daily.last_out and existing_daily.last_out < existing_daily.first_in:
                    existing_daily.last_out = existing_daily.first_in
                existing_daily.worked_minutes = worked_mins
                existing_daily.status = item.status
                existing_daily.source = "biometric"
                existing_daily.remarks = "Imported from Excel"
                imported_count += 1
                touched_dates.add(item.work_date)
        else:
            record = DailyAttendance(
                employee_id=emp.id,
                work_date=item.work_date,
                first_in=first_in_dt,
                last_out=last_out_dt,
                worked_minutes=worked_mins,
                status=item.status,
                source="biometric",
                remarks="Imported from Excel",
            )
            db.add(record)
            existing_daily_map[key] = record
            imported_count += 1
            touched_dates.add(item.work_date)

    if imported_count > 0 or punches_created > 0:
        db.commit()

    return {
        "imported_count": imported_count,
        "punches_created": punches_created,
        "skipped_unmapped": skipped_unmapped,
        "skipped_inactive": skipped_inactive,
        "dates": sorted(d.isoformat() for d in touched_dates),
    }
