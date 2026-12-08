"""Read and import persisted employee attendance for the HR weekly grid."""

from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, File, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.endpoints.biometric_mapping import (
    require_hr_or_admin,
    save_unique_exact_mappings,
)
from app.core.dependencies import require_permission_codes
from app.database.session import get_db
from app.models.attendance import DailyAttendance
from app.models.hrms import EmployeeEmploymentDetails, User
from app.models.leave import WfhAttendance
from app.schemas.auth import ApiResponse
from app.services.attendance_import_service import (
    import_parsed_attendance,
    parse_attendance_workbook,
    read_xlsx_upload,
)
from app.services.authorization_service import apply_employee_scope
from app.utils.responses import success_response

router = APIRouter(prefix="/attendance", tags=["Attendance"])
Db = Annotated[Session, Depends(get_db)]
Viewer = Annotated[User, Depends(require_permission_codes("employees.view"))]
Manager = Annotated[User, Depends(require_permission_codes("employees.manage"))]


@router.get("/weekly", response_model=ApiResponse[dict])
def weekly_attendance(
    db: Db,
    user: Viewer,
    week_start: date,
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
        by_employee.setdefault(str(day.employee_id), {})[day.work_date.isoformat()] = (
            day.status
        )
    wfh_rows = (
        db.scalars(
            select(WfhAttendance).where(
                WfhAttendance.employee_id.in_(employee_ids),
                WfhAttendance.work_date >= week_start,
                WfhAttendance.work_date < end,
            )
        ).all()
        if employee_ids
        else []
    )
    wfh_by_employee: dict[str, dict[str, str]] = {}
    for row in wfh_rows:
        wfh_by_employee.setdefault(str(row.employee_id), {})[
            row.work_date.isoformat()
        ] = row.request_period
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
                    "wfh_days": wfh_by_employee.get(str(employee.id), {}),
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
    """Map active employees by exact name and persist attendance records."""
    require_hr_or_admin(user)
    contents = read_xlsx_upload(file)
    parsed = parse_attendance_workbook(contents)
    _, auto_mapped_count = save_unique_exact_mappings(
        db,
        parsed.employee_pairs,
        user,
        inactive_in_excel=parsed.inactive_in_excel,
    )
    summary = import_parsed_attendance(db, parsed, user)
    return success_response(
        "Attendance imported",
        {
            "row_count": parsed.source_row_count,
            "auto_mapped_count": auto_mapped_count,
            **summary,
        },
    )
