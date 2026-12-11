"""Organization masters and employee reporting hierarchy operations."""

from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.models.hrms import (
    Department,
    Designation,
    EmployeeEmploymentDetails,
    User,
    UserType,
)
from app.schemas.organization import (
    DepartmentCreate,
    DepartmentUpdate,
    DesignationCreate,
    DesignationUpdate,
    EmployeeOrganizationUpdate,
    UserTypeCreate,
    UserTypeUpdate,
)
from app.services.authorization_service import (
    apply_employee_scope,
    assert_department_scope,
    assert_employee_scope,
)


def _department_payload(row: Department) -> dict:
    return {
        "id": str(row.id),
        "name": row.name,
        "code": row.code,
        "description": row.description,
        "is_active": row.is_active,
    }


def _designation_payload(row: Designation) -> dict:
    return {
        "id": str(row.id),
        "designation_name": row.designation_name,
        "description": row.description,
        "is_active": row.is_active,
    }


def _user_type_payload(row: UserType) -> dict:
    return {"id": str(row.id), "type_name": row.type_name, "is_active": row.is_active}


def _check_department_unique(
    db: Session,
    *,
    name: str | None = None,
    code: str | None = None,
    excluding: UUID | None = None,
) -> None:
    for column, value, label in (
        (Department.name, name, "name"),
        (Department.code, code, "code"),
    ):
        if value is None:
            continue
        query = select(Department.id).where(func.lower(func.trim(column)) == value.casefold())
        if excluding is not None:
            query = query.where(Department.id != excluding)
        if db.scalar(query) is not None:
            raise HTTPException(
                status.HTTP_409_CONFLICT, f"A department with this {label} already exists"
            )


def list_departments(db: Session, *, active_only: bool = False) -> list[dict]:
    query = select(Department)
    if active_only:
        query = query.where(Department.is_active.is_(True))
    return [
        _department_payload(row)
        for row in db.scalars(query.order_by(Department.name, Department.id)).all()
    ]


def get_department(db: Session, department_id: UUID) -> dict:
    row = db.get(Department, department_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Department not found")
    return _department_payload(row)


def create_department(db: Session, payload: DepartmentCreate) -> dict:
    _check_department_unique(db, name=payload.name, code=payload.code)
    row = Department(
        name=payload.name,
        code=payload.code,
        description=payload.description.strip() if payload.description else None,
    )
    db.add(row)
    db.flush()
    result = _department_payload(row)
    db.commit()
    return result


def update_department(
    db: Session, department_id: UUID, payload: DepartmentUpdate
) -> dict:
    row = db.get(Department, department_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Department not found")
    values = payload.model_dump(exclude_unset=True)
    if "name" in values and values["name"] is not None:
        _check_department_unique(db, name=values["name"], excluding=row.id)
    if "code" in values and values["code"] is not None:
        _check_department_unique(db, code=values["code"], excluding=row.id)
    previous_name = row.name
    for field, value in values.items():
        setattr(row, field, value.strip() if isinstance(value, str) else value)
    if row.name != previous_name:
        db.query(EmployeeEmploymentDetails).filter(
            EmployeeEmploymentDetails.department_id == row.id
        ).update(
            {EmployeeEmploymentDetails.department_name: row.name},
            synchronize_session=False,
        )
    db.flush()
    result = _department_payload(row)
    db.commit()
    return result


def deactivate_department(db: Session, department_id: UUID) -> dict:
    row = db.get(Department, department_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Department not found")
    row.is_active = False
    db.commit()
    return _department_payload(row)


def _check_unique_name(
    db: Session,
    model: type[Designation] | type[UserType],
    column,
    name: str,
    excluding: UUID | None = None,
) -> None:
    query = select(model.id).where(func.lower(func.trim(column)) == name.casefold())
    if excluding is not None:
        query = query.where(model.id != excluding)
    if db.scalar(query) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "A record with this name already exists")


def list_designations(db: Session, *, active_only: bool = False) -> list[dict]:
    query = select(Designation)
    if active_only:
        query = query.where(Designation.is_active.is_(True))
    return [
        _designation_payload(row)
        for row in db.scalars(
            query.order_by(Designation.designation_name, Designation.id)
        ).all()
    ]


def get_designation(db: Session, designation_id: UUID) -> dict:
    row = db.get(Designation, designation_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Designation not found")
    return _designation_payload(row)


def create_designation(db: Session, payload: DesignationCreate) -> dict:
    _check_unique_name(db, Designation, Designation.designation_name, payload.designation_name)
    row = Designation(
        designation_name=payload.designation_name,
        description=payload.description.strip() if payload.description else None,
    )
    db.add(row)
    db.flush()
    result = _designation_payload(row)
    db.commit()
    return result


def update_designation(
    db: Session, designation_id: UUID, payload: DesignationUpdate
) -> dict:
    row = db.get(Designation, designation_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Designation not found")
    values = payload.model_dump(exclude_unset=True)
    if values.get("designation_name") is not None:
        _check_unique_name(
            db,
            Designation,
            Designation.designation_name,
            values["designation_name"],
            excluding=row.id,
        )
    for field, value in values.items():
        setattr(row, field, value.strip() if isinstance(value, str) else value)
    if "designation_name" in values and values["designation_name"] is not None:
        db.query(EmployeeEmploymentDetails).filter(
            EmployeeEmploymentDetails.designation_id == row.id
        ).update(
            {EmployeeEmploymentDetails.designation: row.designation_name},
            synchronize_session=False,
        )
    db.flush()
    result = _designation_payload(row)
    db.commit()
    return result


def deactivate_designation(db: Session, designation_id: UUID) -> dict:
    row = db.get(Designation, designation_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Designation not found")
    row.is_active = False
    db.commit()
    return _designation_payload(row)


def resolve_designation(
    db: Session,
    designation_name: str,
    designation_id: UUID | None = None,
) -> Designation:
    """Resolve a normalized designation while accepting legacy text clients."""

    if designation_id is not None:
        row = db.scalar(
            select(Designation).where(
                Designation.id == designation_id,
                Designation.is_active.is_(True),
            )
        )
        if row is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Designation is not active")
        return row
    name = designation_name.strip()
    row = db.scalar(
        select(Designation).where(
            func.lower(func.trim(Designation.designation_name)) == name.casefold()
        )
    )
    if row is not None:
        if not row.is_active:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Designation is not active")
        return row
    # Temporary compatibility behavior for existing clients that submit free
    # text. New Angular screens will submit a managed designation ID.
    row = Designation(designation_name=name)
    db.add(row)
    db.flush()
    return row


def list_user_types(db: Session, *, active_only: bool = False) -> list[dict]:
    query = select(UserType)
    if active_only:
        query = query.where(UserType.is_active.is_(True))
    return [
        _user_type_payload(row)
        for row in db.scalars(query.order_by(UserType.type_name, UserType.id)).all()
    ]


def create_user_type(db: Session, payload: UserTypeCreate) -> dict:
    _check_unique_name(db, UserType, UserType.type_name, payload.type_name)
    row = UserType(type_name=payload.type_name)
    db.add(row)
    db.flush()
    result = _user_type_payload(row)
    db.commit()
    return result


def update_user_type(db: Session, user_type_id: UUID, payload: UserTypeUpdate) -> dict:
    row = db.get(UserType, user_type_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User type not found")
    values = payload.model_dump(exclude_unset=True)
    if values.get("type_name") is not None:
        _check_unique_name(db, UserType, UserType.type_name, values["type_name"], excluding=row.id)
    for field, value in values.items():
        setattr(row, field, value.strip() if isinstance(value, str) else value)
    db.flush()
    result = _user_type_payload(row)
    db.commit()
    return result


def deactivate_user_type(db: Session, user_type_id: UUID) -> dict:
    row = db.get(UserType, user_type_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User type not found")
    row.is_active = False
    db.commit()
    return _user_type_payload(row)


def assign_user_type(
    db: Session, user_id: UUID, user_type_id: UUID | None
) -> dict:
    user = db.scalar(select(User).where(User.id == user_id, User.deleted_at.is_(None)))
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    if user_type_id is None:
        user.user_type_id = None
        user.user_type = None
    else:
        user_type = db.scalar(
            select(UserType).where(
                UserType.id == user_type_id,
                UserType.is_active.is_(True),
            )
        )
        if user_type is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "User type is not active")
        user.user_type = user_type
    db.flush()
    result = {
        "id": str(user.id),
        "user_type": _user_type_payload(user.user_type) if user.user_type else None,
    }
    db.commit()
    return result


def _employee_summary(employee: EmployeeEmploymentDetails) -> dict:
    return {
        "id": str(employee.id),
        "user_id": str(employee.user_id) if employee.user_id else None,
        "employee_code": employee.employee_code,
        "name": " ".join(
            part for part in (employee.first_name, employee.middle_name, employee.last_name) if part
        ),
        "department_id": str(employee.department_id) if employee.department_id else None,
        "department_name": employee.department.name if employee.department else employee.department_name,
        "designation_id": str(employee.designation_id) if employee.designation_id else None,
        "designation": employee.designation_record.designation_name
        if employee.designation_record
        else employee.designation,
    }


def _get_active_employee(db: Session, employee_id: UUID) -> EmployeeEmploymentDetails:
    row = db.scalar(
        select(EmployeeEmploymentDetails).where(
            EmployeeEmploymentDetails.id == employee_id,
            EmployeeEmploymentDetails.deleted_at.is_(None),
        )
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee record not found")
    return row


def lock_reporting_hierarchy(db: Session) -> None:
    """Take a consistent lock before any existing reporting edge is changed."""
    db.scalars(
        select(EmployeeEmploymentDetails.id)
        .where(EmployeeEmploymentDetails.deleted_at.is_(None))
        .order_by(EmployeeEmploymentDetails.id)
        .with_for_update()
    ).all()
    db.expire_all()


def validate_reporting_manager(
    db: Session,
    manager_id: UUID | None,
    *,
    employee_id: UUID | None = None,
    lock_hierarchy: bool = False,
) -> EmployeeEmploymentDetails | None:
    if manager_id is None:
        return None
    if lock_hierarchy:
        # All hierarchy writers lock the same set in a stable order. This
        # serializes concurrent edge changes before checking for cycles.
        lock_reporting_hierarchy(db)
    manager = db.scalar(
        select(EmployeeEmploymentDetails)
        .join(User, User.id == EmployeeEmploymentDetails.user_id)
        .options(joinedload(EmployeeEmploymentDetails.user))
        .where(
            EmployeeEmploymentDetails.id == manager_id,
            EmployeeEmploymentDetails.deleted_at.is_(None),
        )
    )
    if manager is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee record not found")
    if employee_id is not None and manager.id == employee_id:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "An employee cannot report to themselves",
        )
    if (
        manager.employment_status != "ACTIVE"
        or not manager.user.is_active
        or manager.user.account_status != "ACTIVE"
    ):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Reporting manager must be an active employee",
        )

    seen: set[UUID] = set()
    current: EmployeeEmploymentDetails | None = manager
    while current is not None:
        if employee_id is not None and current.id == employee_id:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "Reporting relationship would create a cycle",
            )
        if current.id in seen:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Existing reporting hierarchy contains a cycle",
            )
        seen.add(current.id)
        current = (
            db.get(EmployeeEmploymentDetails, current.reporting_manager_employee_id)
            if current.reporting_manager_employee_id is not None
            else None
        )
    return manager


def get_employee_organization(db: Session, user_id: UUID, employee_id: UUID) -> dict:
    assert_employee_scope(db, user_id, employee_id)
    row = db.scalar(
        select(EmployeeEmploymentDetails)
        .options(
            joinedload(EmployeeEmploymentDetails.department),
            joinedload(EmployeeEmploymentDetails.designation_record),
            joinedload(EmployeeEmploymentDetails.reporting_manager),
        )
        .where(
            EmployeeEmploymentDetails.id == employee_id,
            EmployeeEmploymentDetails.deleted_at.is_(None),
        )
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee record not found")
    return {
        **_employee_summary(row),
        "reporting_manager": _employee_summary(row.reporting_manager)
        if row.reporting_manager
        else None,
    }


def update_employee_organization(
    db: Session,
    user_id: UUID,
    employee_id: UUID,
    payload: EmployeeOrganizationUpdate,
) -> dict:
    assert_employee_scope(db, user_id, employee_id)
    values = payload.model_dump(exclude_unset=True)
    if values.get("reporting_manager_employee_id") is not None:
        lock_reporting_hierarchy(db)
    row = _get_active_employee(db, employee_id)
    if "department_id" in values:
        if values["department_id"] is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Department is required")
        department = db.scalar(
            select(Department).where(
                Department.id == values["department_id"],
                Department.is_active.is_(True),
            )
        )
        if department is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Department is not active")
        assert_department_scope(db, user_id, department.id)
        row.department_id = department.id
        row.department_name = department.name
    if "designation_id" in values:
        if values["designation_id"] is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Designation is required")
        designation = db.scalar(
            select(Designation).where(
                Designation.id == values["designation_id"],
                Designation.is_active.is_(True),
            )
        )
        if designation is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Designation is not active")
        row.designation_id = designation.id
        row.designation = designation.designation_name
    if "reporting_manager_employee_id" in values:
        manager = validate_reporting_manager(
            db,
            values["reporting_manager_employee_id"],
            employee_id=row.id,
        )
        row.reporting_manager_employee_id = manager.id if manager else None
    db.flush()
    result = get_employee_organization(db, user_id, row.id)
    db.commit()
    return result


def get_reporting_manager(db: Session, user_id: UUID, employee_id: UUID) -> dict:
    assert_employee_scope(db, user_id, employee_id)
    row = _get_active_employee(db, employee_id)
    manager = (
        _get_active_employee(db, row.reporting_manager_employee_id)
        if row.reporting_manager_employee_id
        else None
    )
    if manager is not None:
        assert_employee_scope(db, user_id, manager.id)
    return _employee_summary(manager) if manager else {"employee_id": str(row.id), "manager": None}


def list_direct_reports(db: Session, user_id: UUID, manager_id: UUID) -> list[dict]:
    _get_active_employee(db, manager_id)
    query = (
        select(EmployeeEmploymentDetails)
        .options(
            joinedload(EmployeeEmploymentDetails.department),
            joinedload(EmployeeEmploymentDetails.designation_record),
        )
        .where(
            EmployeeEmploymentDetails.reporting_manager_employee_id == manager_id,
            EmployeeEmploymentDetails.deleted_at.is_(None),
        )
        .order_by(EmployeeEmploymentDetails.employee_code, EmployeeEmploymentDetails.id)
    )
    rows = db.scalars(
        apply_employee_scope(db, user_id, query)
    ).all()
    return [_employee_summary(row) for row in rows]


def list_department_employees(
    db: Session, user_id: UUID, department_id: UUID
) -> list[dict]:
    department = db.get(Department, department_id)
    if department is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Department not found")
    query = (
        select(EmployeeEmploymentDetails)
        .options(
            joinedload(EmployeeEmploymentDetails.department),
            joinedload(EmployeeEmploymentDetails.designation_record),
        )
        .where(
            EmployeeEmploymentDetails.department_id == department_id,
            EmployeeEmploymentDetails.deleted_at.is_(None),
        )
        .order_by(EmployeeEmploymentDetails.employee_code, EmployeeEmploymentDetails.id)
    )
    rows = db.scalars(
        apply_employee_scope(db, user_id, query)
    ).all()
    return [_employee_summary(row) for row in rows]
