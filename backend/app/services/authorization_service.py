"""Database-backed resolution of effective application permissions."""

from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, aliased

from app.models.hrms import (
    EmployeeEmploymentDetails,
    Permission,
    Role,
    RolePermission,
    UserRole,
)


def effective_permission_codes(db: Session, user_id: UUID) -> set[str]:
    """Return distinct permissions granted by all active roles for a user."""

    statement = (
        select(Permission.permission_code)
        .join(RolePermission, RolePermission.permission_id == Permission.id)
        .join(Role, Role.id == RolePermission.role_id)
        .join(UserRole, UserRole.role_id == Role.id)
        .where(
            UserRole.user_id == user_id,
            Role.is_active.is_(True),
            Role.is_deleted.is_(False),
            Permission.is_active.is_(True),
            Permission.is_deleted.is_(False),
        )
        .distinct()
        .order_by(Permission.permission_code)
    )
    return {code for code in db.scalars(statement).all()}


SUPER_ADMIN_ROLE_CODES = {
    "SUPER_ADMIN",
    "SUPERADMIN",
    "SUPER_ADMINISTRATOR",
    "SYSTEM_ADMIN",
    "ADMIN",
}


def has_super_admin_role(db: Session, user_id: UUID) -> bool:
    statement = (
        select(Role.id)
        .join(UserRole, UserRole.role_id == Role.id)
        .where(
            UserRole.user_id == user_id,
            Role.is_active.is_(True),
            Role.is_deleted.is_(False),
            Role.role_code.in_(SUPER_ADMIN_ROLE_CODES),
        )
        .limit(1)
    )
    return db.scalar(statement) is not None


def require_explicit_permissions(
    db: Session, user_id: UUID, *permission_codes: str
) -> None:
    """Require explicit normalized grants without the Super Admin bypass."""

    required = {code.strip().lower() for code in permission_codes if code.strip()}
    if not required.issubset(effective_permission_codes(db, user_id)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient permission")


def employee_scope_predicates(
    db: Session,
    user_id: UUID,
    employee_model=EmployeeEmploymentDetails,
):
    """Return data-scope predicates independent from operation permissions."""

    if has_super_admin_role(db, user_id):
        return []  # Empty means unrestricted for the established SA bypass.
    codes = effective_permission_codes(db, user_id)
    if "employees.manage.global" in codes:
        return []

    actor_employee = db.scalar(
        select(EmployeeEmploymentDetails).where(
            EmployeeEmploymentDetails.user_id == user_id,
            EmployeeEmploymentDetails.deleted_at.is_(None),
        )
    )
    if actor_employee is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "No employee data scope is assigned")

    predicates = []
    if "employees.self.view" in codes or "employees.self.update" in codes:
        predicates.append(employee_model.user_id == user_id)
    if (
        actor_employee.department_id is not None
        and {"employees.view.department", "employees.manage.department"}.intersection(codes)
    ):
        predicates.append(employee_model.department_id == actor_employee.department_id)
    if {"employees.view.manager", "employees.manage.manager"}.intersection(codes):
        node = aliased(EmployeeEmploymentDetails)
        hierarchy = (
            select(EmployeeEmploymentDetails.id.label("employee_id"))
            .where(EmployeeEmploymentDetails.id == actor_employee.id)
            .cte("employee_scope_hierarchy", recursive=True)
        )
        hierarchy = hierarchy.union(
            select(node.id).where(
                node.reporting_manager_employee_id == hierarchy.c.employee_id,
                node.deleted_at.is_(None),
            )
        )
        predicates.append(
            employee_model.id.in_(
                select(hierarchy.c.employee_id).where(
                    hierarchy.c.employee_id != actor_employee.id
                )
            )
        )
    if not predicates:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "No employee data scope is assigned")
    return predicates


def apply_employee_scope(db: Session, user_id: UUID, statement, employee_model=EmployeeEmploymentDetails):
    predicates = employee_scope_predicates(db, user_id, employee_model)
    if predicates:
        statement = statement.where(or_(*predicates))
    return statement


def assert_department_scope(db: Session, user_id: UUID, department_id: UUID) -> None:
    """Ensure a department mutation stays within the actor's explicit data scope."""
    if has_super_admin_role(db, user_id):
        return
    codes = effective_permission_codes(db, user_id)
    if "employees.manage.global" in codes:
        return
    actor_department_id = db.scalar(
        select(EmployeeEmploymentDetails.department_id).where(
            EmployeeEmploymentDetails.user_id == user_id,
            EmployeeEmploymentDetails.deleted_at.is_(None),
        )
    )
    if (
        actor_department_id is None
        or actor_department_id != department_id
        or "employees.manage.department" not in codes
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee record not found")


def assert_employee_create_scope(
    db: Session,
    user_id: UUID,
    department_id: UUID,
    reporting_manager_employee_id: UUID | None,
) -> None:
    """Authorize a new employee's placement without trusting request filters."""
    if has_super_admin_role(db, user_id):
        return
    codes = effective_permission_codes(db, user_id)
    if "employees.manage.global" in codes:
        return
    actor = db.scalar(
        select(EmployeeEmploymentDetails).where(
            EmployeeEmploymentDetails.user_id == user_id,
            EmployeeEmploymentDetails.deleted_at.is_(None),
        )
    )
    if actor is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "No employee data scope is assigned")
    if (
        "employees.manage.department" in codes
        and actor.department_id == department_id
    ):
        return
    if (
        "employees.manage.manager" in codes
        and reporting_manager_employee_id == actor.id
    ):
        return
    raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee record not found")


def assert_employee_scope(
    db: Session,
    user_id: UUID,
    employee_id: UUID,
    *,
    target_is_user_id: bool = False,
) -> EmployeeEmploymentDetails:
    target_id_column = (
        EmployeeEmploymentDetails.user_id
        if target_is_user_id
        else EmployeeEmploymentDetails.id
    )
    statement = select(EmployeeEmploymentDetails).where(
        target_id_column == employee_id,
        EmployeeEmploymentDetails.deleted_at.is_(None),
    )
    predicates = employee_scope_predicates(db, user_id)
    if predicates:
        statement = statement.where(or_(*predicates))
    employee = db.scalar(statement)
    if employee is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee record not found")
    return employee


def assert_employee_or_user_scope(
    db: Session, user_id: UUID, employee_or_user_id: UUID
) -> EmployeeEmploymentDetails:
    statement = select(EmployeeEmploymentDetails).where(
        or_(
            EmployeeEmploymentDetails.id == employee_or_user_id,
            EmployeeEmploymentDetails.user_id == employee_or_user_id,
        ),
        EmployeeEmploymentDetails.deleted_at.is_(None),
    )
    predicates = employee_scope_predicates(db, user_id)
    if predicates:
        statement = statement.where(or_(*predicates))
    employee = db.scalar(statement)
    if employee is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee record not found")
    return employee
