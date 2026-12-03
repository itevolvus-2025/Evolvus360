"""Project CRUD, team assignment, and assignment history operations."""

from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.hrms import (
    EmployeeEmploymentDetails,
    Role,
    User,
    UserRole,
)
from app.models.project import (
    Project,
    ProjectAssignmentHistory,
    ProjectManager,
    ProjectMember,
)


def list_employee_options(
    db: Session, *, manager_only: bool, search: str | None, page: int, page_size: int
) -> dict:
    """Search and paginate employee IDs for project assignment dropdowns."""
    query = (
        select(EmployeeEmploymentDetails)
        .outerjoin(User, EmployeeEmploymentDetails.user_id == User.id)
        .where(
            EmployeeEmploymentDetails.deleted_at.is_(None),
            EmployeeEmploymentDetails.employment_status == "ACTIVE",
        )
    )
    if manager_only:
        query = query.where(
            select(UserRole.id)
            .join(Role, UserRole.role_id == Role.id)
            .where(
                UserRole.user_id == User.id,
                func.upper(Role.role_code) == "MANAGER",
                Role.is_active.is_(True),
                Role.is_deleted.is_(False),
            )
            .exists()
        )
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        query = query.where(
            or_(
                EmployeeEmploymentDetails.first_name.ilike(pattern),
                EmployeeEmploymentDetails.middle_name.ilike(pattern),
                EmployeeEmploymentDetails.last_name.ilike(pattern),
                EmployeeEmploymentDetails.employee_code.ilike(pattern),
            )
        )
    total = db.scalar(select(func.count()).select_from(query.order_by(None).subquery())) or 0
    rows = db.scalars(
        query.order_by(EmployeeEmploymentDetails.first_name, EmployeeEmploymentDetails.last_name)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return {
        "items": [
            {
                "employee_id": str(row.id),
                "employee_code": row.employee_code,
                "first_name": row.first_name,
                "middle_name": row.middle_name,
                "last_name": row.last_name,
                "name": _employee_name(row),
            }
            for row in rows
        ],
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": (total + page_size - 1) // page_size,
        },
    }


def _employee(db: Session, employee_id: UUID) -> EmployeeEmploymentDetails:
    employee = db.scalar(
        select(EmployeeEmploymentDetails).where(
            EmployeeEmploymentDetails.id == employee_id,
            EmployeeEmploymentDetails.deleted_at.is_(None),
            EmployeeEmploymentDetails.employment_status == "ACTIVE",
        )
    )
    if employee is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Employee {employee_id} is not an active employee",
        )
    return employee


def _employee_name(employee: EmployeeEmploymentDetails) -> str:
    return " ".join(
        part
        for part in (employee.first_name, employee.middle_name, employee.last_name)
        if part
    )


def _project(db: Session, project_id: UUID) -> Project:
    project = db.get(Project, project_id)
    if project is None or project.status == "DELETED":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found")
    return project


def _lock_project(db: Session, project_id: UUID) -> Project:
    project = db.scalar(
        select(Project).where(Project.id == project_id).with_for_update()
    )
    if project is None or project.status == "DELETED":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found")
    return project


def _manager_names(db: Session, project_id: UUID) -> list[str]:
    rows = db.execute(
        select(EmployeeEmploymentDetails)
        .join(
            ProjectManager,
            ProjectManager.manager_employee_id == EmployeeEmploymentDetails.id,
        )
        .where(
            ProjectManager.project_id == project_id, ProjectManager.is_active.is_(True)
        )
    ).scalars()
    return [_employee_name(row) for row in rows]


def _conflicts(db: Session, employee_ids: list[UUID]) -> list[dict]:
    conflicts = []
    for employee_id in dict.fromkeys(employee_ids):
        employee = _employee(db, employee_id)
        assignment = db.scalar(
            select(ProjectMember).where(
                ProjectMember.employee_id == employee_id,
                ProjectMember.is_active.is_(True),
            )
        )
        if assignment is None:
            continue
        project = db.get(Project, assignment.project_id)
        if project is None:
            continue
        manager_names = _manager_names(db, project.id)
        employee_name = _employee_name(employee)
        manager_text = (
            ", ".join(manager_names) if manager_names else "no assigned manager"
        )
        conflicts.append(
            {
                "employee_id": employee_id,
                "employee_name": employee_name,
                "existing_project_id": project.id,
                "existing_project_name": project.project_name,
                "manager_names": manager_names,
                "message": (
                    f"{employee_name} is already assigned to {project.project_name} "
                    f"under manager {manager_text}. Please contact {manager_text} "
                    "before assigning this employee to another project."
                ),
            }
        )
    return conflicts


def _raise_conflicts(conflicts: list[dict]) -> None:
    if conflicts:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "message": "One or more employees are already assigned",
                "conflicts": conflicts,
            },
        )


def _assignment_history(
    db: Session,
    project_id: UUID,
    employee_id: UUID,
    actor: User,
    reason: str | None = None,
) -> ProjectAssignmentHistory:
    prior = db.scalar(
        select(ProjectAssignmentHistory)
        .where(
            ProjectAssignmentHistory.employee_id == employee_id,
            ProjectAssignmentHistory.action == "RELEASED",
        )
        .order_by(ProjectAssignmentHistory.created_at.desc())
        .limit(1)
    )
    return ProjectAssignmentHistory(
        project_id=project_id,
        employee_id=employee_id,
        action="REASSIGNED" if prior else "ASSIGNED",
        previous_project_id=prior.project_id if prior else None,
        performed_by_user_id=actor.id,
        reason=reason,
    )


def _assign_members(
    db: Session,
    project: Project,
    actor: User,
    employee_ids: list[UUID],
    reason: str | None = None,
) -> None:
    project = _lock_project(db, project.id)
    ids = list(dict.fromkeys(employee_ids))
    for employee_id in ids:
        _employee(db, employee_id)
    _raise_conflicts(_conflicts(db, ids))
    try:
        for employee_id in ids:
            db.add(
                ProjectMember(
                    project_id=project.id,
                    employee_id=employee_id,
                    assigned_by_user_id=actor.id,
                )
            )
            db.add(_assignment_history(db, project.id, employee_id, actor, reason))
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "message": "An employee was concurrently assigned to another project",
                "conflicts": [],
            },
        ) from exc


def _add_managers(db: Session, project: Project, actor: User, ids: list[UUID]) -> None:
    project = _lock_project(db, project.id)
    unique_ids = list(dict.fromkeys(ids))
    for employee_id in unique_ids:
        _employee(db, employee_id)
    existing = (
        set(
            db.scalars(
                select(ProjectManager.manager_employee_id).where(
                    ProjectManager.project_id == project.id,
                    ProjectManager.is_active.is_(True),
                    ProjectManager.manager_employee_id.in_(unique_ids),
                )
            ).all()
        )
        if unique_ids
        else set()
    )
    try:
        for employee_id in unique_ids:
            if employee_id not in existing:
                db.add(
                    ProjectManager(
                        project_id=project.id,
                        manager_employee_id=employee_id,
                        assigned_by_user_id=actor.id,
                    )
                )
        db.commit()
    except IntegrityError:
        db.rollback()
        raise


def create_project(db: Session, actor: User, payload) -> Project:
    project = Project(
        project_name=payload.project_name,
        description=payload.description,
        start_date=payload.start_date,
        end_date=payload.end_date,
        created_by_user_id=actor.id,
    )
    try:
        for employee_id in dict.fromkeys(payload.manager_employee_ids):
            _employee(db, employee_id)
        for employee_id in dict.fromkeys(payload.employee_ids):
            _employee(db, employee_id)
        _raise_conflicts(_conflicts(db, payload.employee_ids))
        db.add(project)
        db.flush()
        for employee_id in dict.fromkeys(payload.manager_employee_ids):
            db.add(
                ProjectManager(
                    project_id=project.id,
                    manager_employee_id=employee_id,
                    assigned_by_user_id=actor.id,
                )
            )
        for employee_id in dict.fromkeys(payload.employee_ids):
            db.add(
                ProjectMember(
                    project_id=project.id,
                    employee_id=employee_id,
                    assigned_by_user_id=actor.id,
                )
            )
            db.add(_assignment_history(db, project.id, employee_id, actor))
        db.commit()
        db.refresh(project)
        return project
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "message": "An employee was concurrently assigned to another project",
                "conflicts": [],
            },
        ) from exc
    except Exception:
        db.rollback()
        raise


def update_project(db: Session, project_id: UUID, payload) -> Project:
    project = _lock_project(db, project_id)
    changes = payload.model_dump(exclude_unset=True)
    if "project_name" in changes and changes["project_name"] is not None:
        changes["project_name"] = changes["project_name"].strip()
    start = changes.get("start_date", project.start_date)
    end = changes.get("end_date", project.end_date)
    if start and end and end < start:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "End date cannot precede start date"
        )
    for key, value in changes.items():
        setattr(project, key, value)
    db.commit()
    db.refresh(project)
    return project


def set_status(db: Session, project_id: UUID, value: str) -> Project:
    project = _project(db, project_id)
    project.status = value
    db.commit()
    db.refresh(project)
    return project


def list_projects(
    db: Session,
    *,
    search: str | None = None,
    status_filter: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> list[Project]:
    stmt = select(Project).where(Project.status != "DELETED")
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(
            Project.project_name.ilike(pattern) | Project.description.ilike(pattern)
        )
    if status_filter and status_filter.strip():
        stmt = stmt.where(Project.status == status_filter.strip().upper())
    offset = (max(page, 1) - 1) * max(page_size, 1)
    return list(
        db.scalars(
            stmt.order_by(Project.created_at.desc()).offset(offset).limit(page_size)
        ).all()
    )


def project_details(db: Session, project_id: UUID) -> dict:
    project = _project(db, project_id)
    return {
        "project": project,
        "managers": list_managers(db, project_id),
        "members": list_members(db, project_id),
    }


def add_managers(
    db: Session, actor: User, project_id: UUID, ids: list[UUID]
) -> list[dict]:
    project = _project(db, project_id)
    _add_managers(db, project, actor, ids)
    return list_managers(db, project_id)


def _manager_rows(
    db: Session,
    project_id: UUID,
    *,
    search: str | None,
    is_active: bool | None,
    page: int,
    page_size: int,
) -> list[tuple[ProjectManager, EmployeeEmploymentDetails]]:
    stmt = (
        select(ProjectManager, EmployeeEmploymentDetails)
        .join(
            EmployeeEmploymentDetails,
            EmployeeEmploymentDetails.id == ProjectManager.manager_employee_id,
        )
        .where(ProjectManager.project_id == project_id)
    )
    if is_active is not None:
        stmt = stmt.where(ProjectManager.is_active.is_(is_active))
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(
            EmployeeEmploymentDetails.first_name.ilike(pattern)
            | EmployeeEmploymentDetails.last_name.ilike(pattern)
        )
    offset = (max(page, 1) - 1) * max(page_size, 1)
    return list(db.execute(stmt.offset(offset).limit(page_size)).all())


def list_managers(
    db: Session,
    project_id: UUID,
    *,
    search: str | None = None,
    is_active: bool | None = True,
    page: int = 1,
    page_size: int = 20,
) -> list[dict]:
    _project(db, project_id)
    return [
        {
            "employee_id": assignment.manager_employee_id,
            "name": _employee_name(employee),
            "assigned_at": assignment.assigned_at,
        }
        for assignment, employee in _manager_rows(
            db,
            project_id,
            search=search,
            is_active=is_active,
            page=page,
            page_size=page_size,
        )
    ]


def deactivate_manager(db: Session, project_id: UUID, employee_id: UUID) -> None:
    _lock_project(db, project_id)
    assignment = db.scalar(
        select(ProjectManager).where(
            ProjectManager.project_id == project_id,
            ProjectManager.manager_employee_id == employee_id,
            ProjectManager.is_active.is_(True),
        )
    )
    if assignment is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "Active manager assignment not found"
        )
    assignment.is_active = False
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise


def add_members(
    db: Session,
    actor: User,
    project_id: UUID,
    ids: list[UUID],
    reason: str | None = None,
) -> list[dict]:
    project = _project(db, project_id)
    _assign_members(db, project, actor, ids, reason)
    return list_members(db, project_id)


def _member_rows(
    db: Session,
    project_id: UUID,
    *,
    search: str | None,
    is_active: bool | None,
    page: int,
    page_size: int,
) -> list[tuple[ProjectMember, EmployeeEmploymentDetails]]:
    stmt = (
        select(ProjectMember, EmployeeEmploymentDetails)
        .join(
            EmployeeEmploymentDetails,
            EmployeeEmploymentDetails.id == ProjectMember.employee_id,
        )
        .where(ProjectMember.project_id == project_id)
    )
    if is_active is not None:
        stmt = stmt.where(ProjectMember.is_active.is_(is_active))
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(
            EmployeeEmploymentDetails.first_name.ilike(pattern)
            | EmployeeEmploymentDetails.last_name.ilike(pattern)
        )
    offset = (max(page, 1) - 1) * max(page_size, 1)
    return list(db.execute(stmt.offset(offset).limit(page_size)).all())


def list_members(
    db: Session,
    project_id: UUID,
    *,
    search: str | None = None,
    is_active: bool | None = True,
    page: int = 1,
    page_size: int = 20,
) -> list[dict]:
    _project(db, project_id)
    return [
        {
            "employee_id": assignment.employee_id,
            "name": _employee_name(employee),
            "assigned_at": assignment.assigned_at,
        }
        for assignment, employee in _member_rows(
            db,
            project_id,
            search=search,
            is_active=is_active,
            page=page,
            page_size=page_size,
        )
    ]


def release_member(
    db: Session,
    actor: User,
    project_id: UUID,
    employee_id: UUID,
    reason: str | None = None,
) -> None:
    _lock_project(db, project_id)
    assignment = db.scalar(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id,
            ProjectMember.employee_id == employee_id,
            ProjectMember.is_active.is_(True),
        )
    )
    if assignment is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "Active project assignment not found"
        )
    released_at = datetime.now(UTC)
    assignment.is_active = False
    assignment.released_at = released_at
    db.add(
        ProjectAssignmentHistory(
            project_id=project_id,
            employee_id=employee_id,
            action="RELEASED",
            previous_project_id=project_id,
            performed_by_user_id=actor.id,
            reason=reason,
            created_at=released_at,
        )
    )
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise


def delete_project(db: Session, actor: User, project_id: UUID) -> None:
    """Release all teams and soft-delete the project atomically.

    Assignment history keeps a restrictive FK to projects, so retain the row
    with the established DELETED status instead of deleting its audit target.
    """
    project = _lock_project(db, project_id)
    now = datetime.now(UTC)
    try:
        members = list(
            db.scalars(
                select(ProjectMember)
                .where(
                    ProjectMember.project_id == project_id,
                    ProjectMember.is_active.is_(True),
                )
                .with_for_update()
            ).all()
        )
        managers = list(
            db.scalars(
                select(ProjectManager)
                .where(
                    ProjectManager.project_id == project_id,
                    ProjectManager.is_active.is_(True),
                )
                .with_for_update()
            ).all()
        )
        for member in members:
            member.is_active = False
            member.released_at = now
            db.add(
                ProjectAssignmentHistory(
                    project_id=project_id,
                    employee_id=member.employee_id,
                    action="RELEASED",
                    previous_project_id=project_id,
                    performed_by_user_id=actor.id,
                    reason="Project deleted",
                    created_at=now,
                )
            )
        for manager in managers:
            manager.is_active = False
        project.status = "DELETED"
        db.commit()
    except Exception:
        db.rollback()
        raise


def current_project(db: Session, employee_id: UUID) -> dict | None:
    _employee(db, employee_id)
    row = db.execute(
        select(Project, ProjectMember)
        .join(ProjectMember, ProjectMember.project_id == Project.id)
        .where(
            ProjectMember.employee_id == employee_id,
            ProjectMember.is_active.is_(True),
            Project.status != "DELETED",
        )
    ).first()
    if row is None:
        return None
    project, member = row
    return {
        "project": project,
        "assigned_at": member.assigned_at,
        "managers": list_managers(db, project.id),
    }
