"""Focused project management service coverage."""

from datetime import date

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.dependencies import require_permission_codes
from app.database.base import Base
from app.models.hrms import (
    EmployeeEmploymentDetails,
    Permission,
    Role,
    RolePermission,
    User,
    UserRole,
)
from app.models.project import (
    Project,
    ProjectAssignmentHistory,
    ProjectManager,
    ProjectMember,
)
from app.schemas.project import ProjectCreate, ProjectUpdate
from app.services import project_service


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(
        engine,
        tables=[
            User.__table__,
            Role.__table__,
            Permission.__table__,
            UserRole.__table__,
            RolePermission.__table__,
            EmployeeEmploymentDetails.__table__,
            Project.__table__,
            ProjectManager.__table__,
            ProjectMember.__table__,
            ProjectAssignmentHistory.__table__,
        ],
    )
    with Session(engine, expire_on_commit=False) as session:
        yield session
    engine.dispose()


def user(db: Session, code: str) -> User:
    row = User(
        email=f"{code}@example.test",
        first_name=code,
        last_name="User",
        account_status="ACTIVE",
        is_active=True,
    )
    db.add(row)
    db.flush()
    return row


def employee(db: Session, creator: User, code: str) -> EmployeeEmploymentDetails:
    row = EmployeeEmploymentDetails(
        employee_code=code,
        first_name=code,
        last_name="Employee",
        department_name="IT",
        designation="Engineer",
        personal_email=f"{code}@example.test",
        joining_date=date(2020, 1, 1),
        employment_start_date=date(2020, 1, 1),
        created_by_user_id=creator.id,
        employment_status="ACTIVE",
        profile_status="APPROVED",
        onboarding_status="APPROVED",
    )
    db.add(row)
    db.flush()
    return row


def create(db: Session, actor: User, name: str, **extra) -> Project:
    return project_service.create_project(
        db, actor, ProjectCreate(project_name=name, **extra)
    )


def test_project_can_have_multiple_managers_and_members(db):
    actor = user(db, "actor")
    first = employee(db, actor, "manager1")
    second = employee(db, actor, "manager2")
    member = employee(db, actor, "member")
    project = create(
        db,
        actor,
        "Migration",
        manager_employee_ids=[first.id, second.id],
        employee_ids=[member.id],
    )

    assert len(project_service.list_managers(db, project.id)) == 2
    assert [
        row["employee_id"] for row in project_service.list_members(db, project.id)
    ] == [member.id]


def test_batch_conflict_returns_all_and_assigns_none(db):
    actor = user(db, "actor")
    manager = employee(db, actor, "manager")
    one = employee(db, actor, "one")
    two = employee(db, actor, "two")
    source = create(
        db,
        actor,
        "Existing",
        manager_employee_ids=[manager.id],
        employee_ids=[one.id, two.id],
    )
    target = create(db, actor, "Target")
    newcomer = employee(db, actor, "new")

    with pytest.raises(HTTPException) as error:
        project_service.add_members(db, actor, target.id, [newcomer.id, one.id, two.id])

    assert error.value.status_code == 409
    assert len(error.value.detail["conflicts"]) == 2
    assert all(
        item["existing_project_id"] == source.id
        for item in error.value.detail["conflicts"]
    )
    assert (
        db.scalar(select(ProjectMember).where(ProjectMember.employee_id == newcomer.id))
        is None
    )


def test_release_allows_reassignment_and_preserves_history(db):
    actor = user(db, "actor")
    member = employee(db, actor, "member")
    source = create(db, actor, "Source", employee_ids=[member.id])
    target = create(db, actor, "Target")
    project_service.release_member(db, actor, source.id, member.id, "work completed")
    project_service.add_members(db, actor, target.id, [member.id], "new work")

    history = list(
        db.scalars(
            select(ProjectAssignmentHistory).where(
                ProjectAssignmentHistory.employee_id == member.id
            )
        ).all()
    )
    assert {item.action for item in history} == {"ASSIGNED", "RELEASED", "REASSIGNED"}
    reassignment = next(item for item in history if item.action == "REASSIGNED")
    assert reassignment.previous_project_id == source.id
    assert project_service.current_project(db, member.id)["project"].id == target.id


def test_database_partial_index_rejects_duplicate_active_assignment(db):
    actor = user(db, "actor")
    member = employee(db, actor, "member")
    first = create(db, actor, "First", employee_ids=[member.id])
    second = create(db, actor, "Second")
    db.add(
        ProjectMember(
            project_id=second.id, employee_id=member.id, assigned_by_user_id=actor.id
        )
    )
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()
    assert (
        db.scalar(
            select(ProjectMember).where(
                ProjectMember.project_id == first.id, ProjectMember.is_active.is_(True)
            )
        )
        is not None
    )


def test_project_crud_and_rbac_gate(db):
    actor = user(db, "actor")
    project = create(db, actor, "Initial")
    updated = project_service.update_project(
        db,
        project.id,
        ProjectUpdate(project_name="Renamed", start_date=date(2024, 1, 1)),
    )
    updated = project_service.set_status(db, project.id, "ON_HOLD")
    assert updated.project_name == "Renamed"
    assert updated.status == "ON_HOLD"
    assert project_service.project_details(db, project.id)["project"].id == project.id
    assert project.id in {item.id for item in project_service.list_projects(db)}

    dependency = require_permission_codes("projects.view")
    with pytest.raises(HTTPException) as error:
        dependency(actor, db)
    assert error.value.status_code == 403

    hr_role = Role(
        role_code="HR",
        role_name="HR",
        permissions=["Project"],
        is_active=True,
        is_deleted=False,
    )
    view_perm = Permission(
        permission_code="projects.view",
        permission_name="View projects",
        module_name="projects",
        is_active=True,
        is_deleted=False,
    )
    manage_perm = Permission(
        permission_code="projects.manage",
        permission_name="Manage projects",
        module_name="projects",
        is_active=True,
        is_deleted=False,
    )
    db.add_all([hr_role, view_perm, manage_perm])
    db.flush()
    db.add_all(
        [
            UserRole(user_id=actor.id, role_id=hr_role.id),
            RolePermission(role_id=hr_role.id, permission_id=view_perm.id),
            RolePermission(role_id=hr_role.id, permission_id=manage_perm.id),
        ]
    )
    db.flush()

    assert require_permission_codes("projects.view")(actor, db).id == actor.id
    assert require_permission_codes("projects.manage")(actor, db).id == actor.id


def test_list_projects_paginated_search_filter_and_summary(db):
    actor = user(db, "actor")
    mgr = employee(db, actor, "Alice")
    alpha = create(db, actor, "Alpha Portal", manager_employee_ids=[mgr.id])
    beta = create(db, actor, "Beta Pipeline")
    gamma = create(db, actor, "Gamma Analytics")
    project_service.set_status(db, gamma.id, "COMPLETED")

    rows, total, summary = project_service.list_projects_paginated(
        db, search="Alice", page=1, page_size=10
    )
    assert [row.id for row in rows] == [alpha.id]
    assert total == 1
    assert summary == {"total": 3, "active": 2, "completed": 1}

    comp_rows, comp_total, _ = project_service.list_projects_paginated(
        db, status_filter="COMPLETED", page=1, page_size=10
    )
    assert [row.id for row in comp_rows] == [gamma.id]
    assert comp_total == 1

    page1, all_total, _ = project_service.list_projects_paginated(
        db, page=1, page_size=2
    )
    page2, _, _ = project_service.list_projects_paginated(
        db, page=2, page_size=2
    )
    assert all_total == 3
    assert len(page1) == 2
    assert len(page2) == 1
    assert {row.id for row in page1 + page2} == {alpha.id, beta.id, gamma.id}
