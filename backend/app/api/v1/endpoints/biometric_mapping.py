"""Map unique exact Smart Office names for active employees, persist biometric attendance, and surface ambiguous records for HR."""

from difflib import SequenceMatcher
from datetime import UTC, datetime
import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.dependencies import require_permission_codes
from app.database.session import get_db
from app.models.hrms import EmployeeEmploymentDetails as Employee, User
from app.schemas.auth import ApiResponse
from app.services.attendance_import_service import (
    employee_first_last_name,
    employee_full_name,
    import_parsed_attendance,
    is_employee_active,
    normalized_name,
    parse_attendance_workbook,
    read_xlsx_upload,
)
from app.utils.responses import success_response

router = APIRouter(prefix="/biometric-mapping", tags=["Biometric employee mapping"])
logger = logging.getLogger(__name__)
Manager = Annotated[User, Depends(require_permission_codes("employees.manage"))]
Db = Annotated[Session, Depends(get_db)]


def require_hr_or_admin(user: User) -> None:
    allowed = {
        "HR",
        "HR_MANAGER",
        "HR_ADMIN",
        "HR_LEAD",
        "HR_GENERALIST",
        "HR_OPERATIONS",
        "SUPER_ADMIN",
        "SUPERADMIN",
        "SUPER_ADMINISTRATOR",
        "SYSTEM_ADMIN",
    }
    if not any(
        assignment.role.role_code.upper() in allowed
        and assignment.role.is_active
        and not assignment.role.is_deleted
        for assignment in user.role_assignments
    ):
        raise HTTPException(403, "HR or Super Admin role required")


def employee_info(employee: Employee) -> dict:
    return {
        "id": str(employee.id),
        "name": employee_full_name(employee),
        "first_name": employee.first_name,
        "last_name": employee.last_name,
        "employee_code": employee.employee_code,
        "department": employee.department_name,
        "designation": employee.designation,
        "employment_status": getattr(employee, "employment_status", "ACTIVE"),
        "is_active": is_employee_active(employee),
        "biometric_employee_code": employee.biometric_employee_code,
    }


def _employee_name_keys(employee: Employee) -> set[str]:
    keys = {normalized_name(employee_full_name(employee)), normalized_name(employee_first_last_name(employee))}
    return {k for k in keys if k}


def preview_rows(
    rows: list[tuple[str, str]],
    employees: list[Employee],
    inactive_in_excel: set[str] | None = None,
) -> list[dict]:
    inactive_in_excel = inactive_in_excel or set()
    active_employees = [e for e in employees if is_employee_active(e)]
    inactive_employees = [e for e in employees if not is_employee_active(e)]

    by_code = {
        e.biometric_employee_code: e
        for e in active_employees
        if e.biometric_employee_code
    }
    inactive_by_code = {
        e.biometric_employee_code: e
        for e in inactive_employees
        if e.biometric_employee_code
    }
    name_keys = {e.id: _employee_name_keys(e) for e in employees}

    grouped: dict[str, set[str]] = {}
    for code, name in rows:
        grouped.setdefault(code, set()).add(normalized_name(name))

    name_codes: dict[str, set[str]] = {}
    for code, names_in_file in grouped.items():
        for name in names_in_file:
            name_codes.setdefault(name, set()).add(code)

    result = []
    for code, names_in_file in grouped.items():
        source_name = next(name for c, name in rows if c == code)
        mapped = by_code.get(code)
        inactive_mapped = inactive_by_code.get(code)

        exact_active = [
            e
            for e in active_employees
            if name_keys[e.id].intersection(names_in_file)
        ]
        exact_inactive = [
            e
            for e in inactive_employees
            if name_keys[e.id].intersection(names_in_file)
        ]
        similar = [
            e
            for e in active_employees
            if e not in exact_active
            and any(
                SequenceMatcher(None, k, n).ratio() >= 0.82
                for k in name_keys[e.id]
                for n in names_in_file
                if n
            )
        ]
        suggestions = exact_active + sorted(
            similar, key=lambda e: employee_info(e)["name"]
        )[:5]

        if code in inactive_in_excel or (
            not mapped and (inactive_mapped is not None or (not exact_active and len(exact_inactive) >= 1))
        ):
            status = "INACTIVE"
        elif (
            len(names_in_file) > 1
            or any(len(name_codes[name]) > 1 for name in names_in_file)
            or (mapped and not name_keys[mapped.id].intersection(names_in_file))
            or (not mapped and len(exact_active) == 1 and exact_active[0].biometric_employee_code)
        ):
            status = "CONFLICT"
        elif mapped:
            status = "MAPPED"
        elif len(exact_active) > 1:
            status = "MULTIPLE_MATCHES"
        elif suggestions:
            status = "SUGGESTED_MATCH"
        else:
            status = "UNMAPPED"

        result.append(
            {
                "biometric_employee_code": code,
                "biometric_employee_name": source_name,
                "status": status,
                "mapped_employee": employee_info(mapped)
                if mapped
                else (employee_info(inactive_mapped) if inactive_mapped else None),
                "suggestions": [employee_info(e) for e in suggestions[:6]],
            }
        )
    return result


def save_unique_exact_mappings(
    db: Session,
    rows: list[tuple[str, str]],
    actor: User,
    inactive_in_excel: set[str] | None = None,
) -> tuple[list[Employee], int]:
    """Lock active employee rows; assign only one-to-one exact First/Last name matches with unused codes."""
    inactive_in_excel = inactive_in_excel or set()
    employees = db.scalars(
        select(Employee).where(Employee.deleted_at.is_(None)).with_for_update()
    ).all()

    names: dict[str, list[Employee]] = {}
    for employee in employees:
        if not is_employee_active(employee):
            continue
        for key in _employee_name_keys(employee):
            names.setdefault(key, []).append(employee)

    code_names: dict[str, set[str]] = {}
    name_codes: dict[str, set[str]] = {}
    for code, source_name in rows:
        name = normalized_name(source_name)
        code_names.setdefault(code, set()).add(name)
        name_codes.setdefault(name, set()).add(code)

    used_codes = {
        e.biometric_employee_code
        for e in employees
        if e.biometric_employee_code
    }
    saved = 0
    try:
        for code, source_names in code_names.items():
            if code in inactive_in_excel or len(source_names) != 1 or code in used_codes:
                continue
            name = next(iter(source_names))
            matches = list({e.id: e for e in names.get(name, [])}.values())
            if len(name_codes[name]) != 1 or len(matches) != 1:
                continue
            employee = matches[0]
            if not is_employee_active(employee) or employee.biometric_employee_code:
                continue
            employee.biometric_employee_code = code
            employee.biometric_mapping_history = [
                *(employee.biometric_mapping_history or []),
                {
                    "code": code,
                    "actor_id": str(actor.id),
                    "reason": "Unique exact first/last name match for active employee during Excel upload",
                    "changed_at": datetime.now(UTC).isoformat(),
                },
            ]
            used_codes.add(code)
            saved += 1
        if saved:
            db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            409, "Another upload changed biometric mappings; retry preview"
        ) from exc
    return employees, saved


@router.post("/preview", response_model=ApiResponse[dict])
def preview(file: Annotated[UploadFile, File()], db: Db, _user: Manager):
    require_hr_or_admin(_user)
    contents = read_xlsx_upload(file)
    parsed = parse_attendance_workbook(contents)
    employees, auto_mapped_count = save_unique_exact_mappings(
        db,
        parsed.employee_pairs,
        _user,
        inactive_in_excel=parsed.inactive_in_excel,
    )
    mapping = preview_rows(
        parsed.employee_pairs,
        employees,
        inactive_in_excel=parsed.inactive_in_excel,
    )
    import_summary = import_parsed_attendance(
        db,
        parsed,
        _user,
        file_name=file.filename,
        upload_source="biometric_mapping",
    )

    return success_response(
        "Mapping preview",
        {
            "row_count": parsed.source_row_count,
            "auto_mapped_count": auto_mapped_count,
            "imported_attendance_count": import_summary["imported_count"],
            "punches_created": import_summary["punches_created"],
            "skipped_unmapped": import_summary["skipped_unmapped"],
            "skipped_inactive": import_summary["skipped_inactive"],
            "imported_dates": import_summary["dates"],
            "employees": mapping,
            "counts": {
                key: sum(item["status"] == key for item in mapping)
                for key in (
                    "MAPPED",
                    "SUGGESTED_MATCH",
                    "MULTIPLE_MATCHES",
                    "UNMAPPED",
                    "CONFLICT",
                    "INACTIVE",
                )
            },
        },
    )


@router.get("/employees", response_model=ApiResponse[list[dict]])
def search_employees(db: Db, _user: Manager, q: str = ""):
    require_hr_or_admin(_user)
    employees = db.scalars(
        select(Employee)
        .where(
            Employee.deleted_at.is_(None),
            Employee.employment_status == "ACTIVE",
        )
        .order_by(Employee.first_name)
        .limit(500)
    ).all()
    term = q.casefold().strip()
    return success_response(
        "Employees",
        [
            employee_info(e)
            for e in employees
            if term in (employee_info(e)["name"] + " " + e.employee_code).casefold()
        ][:50],
    )


class MappingDecision(BaseModel):
    biometric_employee_code: str = Field(min_length=1, max_length=100)
    employee_id: UUID


class ConfirmMappings(BaseModel):
    mappings: list[MappingDecision] = Field(min_length=1, max_length=500)
    reason: str = Field(min_length=3, max_length=1000)


@router.post("/confirm", response_model=ApiResponse[dict])
def confirm(payload: ConfirmMappings, db: Db, user: Manager):
    require_hr_or_admin(user)
    codes = [m.biometric_employee_code.strip() for m in payload.mappings]
    ids = [m.employee_id for m in payload.mappings]
    if len(set(codes)) != len(codes) or len(set(ids)) != len(ids):
        raise HTTPException(422, "Each code and employee may appear only once")
    try:
        employees = db.scalars(
            select(Employee)
            .where(
                Employee.id.in_(ids),
                Employee.deleted_at.is_(None),
                Employee.employment_status == "ACTIVE",
            )
            .with_for_update()
        ).all()
        by_id = {e.id: e for e in employees}
        if len(by_id) != len(ids):
            raise HTTPException(404, "Active employee not found")
        conflicts = db.scalars(
            select(Employee)
            .where(
                Employee.biometric_employee_code.in_(codes),
                Employee.deleted_at.is_(None),
            )
            .with_for_update()
        ).all()
        for existing in conflicts:
            if (
                existing.id not in ids
                or codes[ids.index(existing.id)] != existing.biometric_employee_code
            ):
                raise HTTPException(
                    409, "A biometric code is already assigned to another employee"
                )
        for mapping, code in zip(payload.mappings, codes):
            employee = by_id[mapping.employee_id]
            if employee.biometric_employee_code and employee.biometric_employee_code != code:
                raise HTTPException(409, "Employee already has a biometric code")
            employee.biometric_employee_code = code
            if (
                not employee.biometric_mapping_history
                or employee.biometric_mapping_history[-1].get("code") != code
            ):
                employee.biometric_mapping_history = [
                    *(employee.biometric_mapping_history or []),
                    {
                        "code": code,
                        "actor_id": str(user.id),
                        "reason": payload.reason.strip(),
                        "changed_at": datetime.now(UTC).isoformat(),
                    },
                ]
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Biometric code is already assigned") from exc
    except Exception:
        db.rollback()
        raise
    return success_response("Mappings confirmed", {"confirmed": len(ids)})
