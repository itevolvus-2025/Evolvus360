"""Project management API."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.dependencies import require_permission_codes
from app.database.session import get_db
from app.models.hrms import User
from app.schemas.auth import ApiResponse
from app.schemas.project import (
    EmployeeBatch,
    ManagerBatch,
    ProjectCreate,
    ProjectListResponse,
    ProjectOut,
    ProjectStatus,
    ProjectUpdate,
)
from app.services import project_service
from app.utils.responses import paginated_response, success_response

router = APIRouter(tags=["Projects"])
Db = Annotated[Session, Depends(get_db)]
Reader = Annotated[User, Depends(require_permission_codes("projects.view"))]
Writer = Annotated[User, Depends(require_permission_codes("projects.manage"))]


@router.get("/projects/eligible-managers")
def project_manager_options(
    db: Db,
    _actor: Writer,
    search: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
):
    return success_response(
        "Eligible project managers fetched successfully",
        project_service.list_employee_options(
            db, manager_only=True, search=search, page=page, page_size=page_size
        ),
    )


@router.get("/projects/eligible-members")
def project_member_options(
    db: Db,
    _actor: Writer,
    search: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
):
    return success_response(
        "Eligible project members fetched successfully",
        project_service.list_employee_options(
            db, manager_only=False, search=search, page=page, page_size=page_size
        ),
    )


@router.post(
    "/projects",
    response_model=ApiResponse[ProjectOut],
    status_code=status.HTTP_201_CREATED,
)
def create_project(payload: ProjectCreate, db: Db, actor: Writer):
    project = project_service.create_project(db, actor, payload)
    return success_response("Project created successfully", project, 201)


@router.get("/projects", response_model=ProjectListResponse)
def list_projects(
    db: Db,
    _actor: Reader,
    search: str | None = None,
    status: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
):
    rows, total, summary = project_service.list_projects_paginated(
        db,
        search=search,
        status_filter=status,
        page=page,
        page_size=page_size,
    )
    payload = paginated_response(
        "Projects fetched successfully",
        rows,
        page=page,
        size=page_size,
        total=total,
    )
    payload["summary"] = summary
    return payload


@router.get("/projects/{project_id}")
def get_project(project_id: UUID, db: Db, _actor: Reader):
    return success_response(
        "Project fetched successfully", project_service.project_details(db, project_id)
    )


@router.delete("/projects/{project_id}")
def delete_project(project_id: UUID, db: Db, actor: Writer):
    project_service.delete_project(db, actor, project_id)
    return success_response("Project deleted successfully; active members and managers were released", None)


@router.put("/projects/{project_id}", response_model=ApiResponse[ProjectOut])
def update_project(project_id: UUID, payload: ProjectUpdate, db: Db, _actor: Writer):
    return success_response(
        "Project updated successfully",
        project_service.update_project(db, project_id, payload),
    )


@router.patch("/projects/{project_id}/status", response_model=ApiResponse[ProjectOut])
def update_project_status(
    project_id: UUID, payload: ProjectStatus, db: Db, _actor: Writer
):
    return success_response(
        "Project status updated successfully",
        project_service.set_status(db, project_id, payload.status),
    )


@router.post("/projects/{project_id}/managers", status_code=status.HTTP_201_CREATED)
def add_managers(project_id: UUID, payload: ManagerBatch, db: Db, actor: Writer):
    return success_response(
        "Project managers added successfully",
        project_service.add_managers(
            db, actor, project_id, payload.manager_employee_ids
        ),
        201,
    )


@router.get("/projects/{project_id}/managers")
def list_managers(
    project_id: UUID,
    db: Db,
    _actor: Reader,
    search: str | None = None,
    is_active: bool | None = True,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
):
    return success_response(
        "Project managers fetched successfully",
        project_service.list_managers(
            db,
            project_id,
            search=search,
            is_active=is_active,
            page=page,
            page_size=page_size,
        ),
    )


@router.delete("/projects/{project_id}/managers/{manager_employee_id}")
def delete_manager(project_id: UUID, manager_employee_id: UUID, db: Db, _actor: Writer):
    project_service.deactivate_manager(db, project_id, manager_employee_id)
    return success_response("Project manager deactivated successfully", None)


@router.post("/projects/{project_id}/members", status_code=status.HTTP_201_CREATED)
def add_members(project_id: UUID, payload: EmployeeBatch, db: Db, actor: Writer):
    data = project_service.add_members(
        db, actor, project_id, payload.employee_ids, payload.reason
    )
    return success_response("Project members assigned successfully", data, 201)


@router.get("/projects/{project_id}/members")
def list_members(
    project_id: UUID,
    db: Db,
    _actor: Reader,
    search: str | None = None,
    is_active: bool | None = True,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
):
    return success_response(
        "Project members fetched successfully",
        project_service.list_members(
            db,
            project_id,
            search=search,
            is_active=is_active,
            page=page,
            page_size=page_size,
        ),
    )


@router.delete("/projects/{project_id}/members/{employee_id}")
def delete_member(
    project_id: UUID,
    employee_id: UUID,
    db: Db,
    actor: Writer,
    reason: str | None = Query(default=None, max_length=1000),
):
    project_service.release_member(db, actor, project_id, employee_id, reason)
    return success_response("Project member released successfully", None)


@router.get("/employees/{employee_id}/project")
def employee_project(employee_id: UUID, db: Db, _actor: Reader):
    return success_response(
        "Employee project fetched successfully",
        project_service.current_project(db, employee_id),
    )
