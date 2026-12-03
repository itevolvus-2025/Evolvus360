"""Department, designation, user-type, and reporting hierarchy APIs."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.dependencies import require_permission_codes
from app.database.session import get_db
from app.models.hrms import User
from app.schemas.auth import ApiResponse
from app.schemas.organization import (
    DepartmentCreate,
    DepartmentUpdate,
    DesignationCreate,
    DesignationUpdate,
    EmployeeOrganizationUpdate,
    UserTypeAssignment,
    UserTypeCreate,
    UserTypeUpdate,
)
from app.services import organization_service
from app.utils.responses import success_response

router = APIRouter(tags=["Organization"])
DbSession = Annotated[Session, Depends(get_db)]
DepartmentReader = Annotated[User, Depends(require_permission_codes("departments.view"))]
DepartmentManager = Annotated[User, Depends(require_permission_codes("departments.manage"))]
DesignationReader = Annotated[User, Depends(require_permission_codes("designations.view"))]
DesignationManager = Annotated[User, Depends(require_permission_codes("designations.manage"))]
UserTypeReader = Annotated[User, Depends(require_permission_codes("user_types.view"))]
UserTypeManager = Annotated[User, Depends(require_permission_codes("user_types.manage"))]
EmployeeReader = Annotated[User, Depends(require_permission_codes("employees.view"))]
EmployeeOrganizationManager = Annotated[
    User, Depends(require_permission_codes("employees.organization.manage"))
]


@router.get("/departments", response_model=ApiResponse[list[dict]])
def list_departments(db: DbSession, _admin: DepartmentReader):
    return success_response("Departments fetched", organization_service.list_departments(db))


@router.post(
    "/departments", response_model=ApiResponse[dict], status_code=status.HTTP_201_CREATED
)
def create_department(payload: DepartmentCreate, db: DbSession, _admin: DepartmentManager):
    return success_response(
        "Department created",
        organization_service.create_department(db, payload),
        status.HTTP_201_CREATED,
    )


@router.get("/departments/{department_id}", response_model=ApiResponse[dict])
def get_department(department_id: UUID, db: DbSession, _admin: DepartmentReader):
    return success_response(
        "Department fetched", organization_service.get_department(db, department_id)
    )


@router.put("/departments/{department_id}", response_model=ApiResponse[dict])
def update_department(
    department_id: UUID,
    payload: DepartmentUpdate,
    db: DbSession,
    _admin: DepartmentManager,
):
    return success_response(
        "Department updated",
        organization_service.update_department(db, department_id, payload),
    )


@router.delete("/departments/{department_id}", response_model=ApiResponse[dict])
def deactivate_department(department_id: UUID, db: DbSession, _admin: DepartmentManager):
    return success_response(
        "Department deactivated",
        organization_service.deactivate_department(db, department_id),
    )


@router.get("/departments/{department_id}/employees", response_model=ApiResponse[list[dict]])
def list_department_employees(department_id: UUID, db: DbSession, admin: EmployeeReader):
    return success_response(
        "Department employees fetched",
        organization_service.list_department_employees(db, admin.id, department_id),
    )


@router.get("/designations", response_model=ApiResponse[list[dict]])
def list_designations(db: DbSession, _admin: DesignationReader):
    return success_response("Designations fetched", organization_service.list_designations(db))


@router.post(
    "/designations", response_model=ApiResponse[dict], status_code=status.HTTP_201_CREATED
)
def create_designation(payload: DesignationCreate, db: DbSession, _admin: DesignationManager):
    return success_response(
        "Designation created",
        organization_service.create_designation(db, payload),
        status.HTTP_201_CREATED,
    )


@router.get("/designations/{designation_id}", response_model=ApiResponse[dict])
def get_designation(designation_id: UUID, db: DbSession, _admin: DesignationReader):
    return success_response(
        "Designation fetched", organization_service.get_designation(db, designation_id)
    )


@router.put("/designations/{designation_id}", response_model=ApiResponse[dict])
def update_designation(
    designation_id: UUID,
    payload: DesignationUpdate,
    db: DbSession,
    _admin: DesignationManager,
):
    return success_response(
        "Designation updated",
        organization_service.update_designation(db, designation_id, payload),
    )


@router.delete("/designations/{designation_id}", response_model=ApiResponse[dict])
def deactivate_designation(designation_id: UUID, db: DbSession, _admin: DesignationManager):
    return success_response(
        "Designation deactivated",
        organization_service.deactivate_designation(db, designation_id),
    )


@router.get("/user-types", response_model=ApiResponse[list[dict]])
def list_user_types(db: DbSession, _admin: UserTypeReader):
    return success_response("User types fetched", organization_service.list_user_types(db))


@router.post(
    "/user-types", response_model=ApiResponse[dict], status_code=status.HTTP_201_CREATED
)
def create_user_type(payload: UserTypeCreate, db: DbSession, _admin: UserTypeManager):
    return success_response(
        "User type created",
        organization_service.create_user_type(db, payload),
        status.HTTP_201_CREATED,
    )


@router.put("/user-types/{user_type_id}", response_model=ApiResponse[dict])
def update_user_type(
    user_type_id: UUID, payload: UserTypeUpdate, db: DbSession, _admin: UserTypeManager
):
    return success_response(
        "User type updated",
        organization_service.update_user_type(db, user_type_id, payload),
    )


@router.delete("/user-types/{user_type_id}", response_model=ApiResponse[dict])
def deactivate_user_type(user_type_id: UUID, db: DbSession, _admin: UserTypeManager):
    return success_response(
        "User type deactivated",
        organization_service.deactivate_user_type(db, user_type_id),
    )


@router.put("/users/{user_id}/user-type", response_model=ApiResponse[dict])
def assign_user_type(
    user_id: UUID, payload: UserTypeAssignment, db: DbSession, _admin: UserTypeManager
):
    return success_response(
        "User type updated",
        organization_service.assign_user_type(db, user_id, payload.user_type_id),
    )


@router.get("/employees/{employee_id}/organization", response_model=ApiResponse[dict])
def get_employee_organization(employee_id: UUID, db: DbSession, admin: EmployeeReader):
    return success_response(
        "Employee organization fetched",
        organization_service.get_employee_organization(db, admin.id, employee_id),
    )


@router.put("/employees/{employee_id}/organization", response_model=ApiResponse[dict])
def update_employee_organization(
    employee_id: UUID,
    payload: EmployeeOrganizationUpdate,
    db: DbSession,
    admin: EmployeeOrganizationManager,
):
    return success_response(
        "Employee organization updated",
        organization_service.update_employee_organization(db, admin.id, employee_id, payload),
    )


@router.get("/employees/{employee_id}/manager", response_model=ApiResponse[dict])
def get_reporting_manager(employee_id: UUID, db: DbSession, admin: EmployeeReader):
    return success_response(
        "Reporting manager fetched",
        organization_service.get_reporting_manager(db, admin.id, employee_id),
    )


@router.get("/employees/{manager_id}/direct-reports", response_model=ApiResponse[list[dict]])
def list_direct_reports(manager_id: UUID, db: DbSession, admin: EmployeeReader):
    return success_response(
        "Direct reports fetched",
        organization_service.list_direct_reports(db, admin.id, manager_id),
    )
