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
from app.api.v1.endpoints import projects as projects_endpoints
from app.schemas.project import EmployeeBatch, ProjectCreate, ProjectUpdate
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


def test_project_employee_options_filter_managers_and_keep_unlinked_employees(db):
    creator = user(db, "creator")
    manager_user = user(db, "manager-user")
    other_user = user(db, "employee-user")
    manager = employee(db, creator, "MGR-01")
    manager.user_id = manager_user.id
    ordinary_employee = employee(db, creator, "EMP-01")
    ordinary_employee.user_id = other_user.id
    unlinked_employee = employee(db, creator, "EMP-02")
    manager_role = Role(
        role_code="MANAGER", role_name="Manager", is_active=True, is_deleted=False
    )
    employee_role = Role(
        role_code="EMPLOYEE", role_name="Employee", is_active=True, is_deleted=False
    )
    db.add_all([manager_role, employee_role])
    db.flush()
    db.add_all(
        [
            UserRole(user_id=manager_user.id, role_id=manager_role.id),
            UserRole(user_id=other_user.id, role_id=employee_role.id),
        ]
    )
    db.flush()

    managers = project_service.list_employee_options(
        db, manager_only=True, search="MGR", page=1, page_size=10
    )
    members = project_service.list_employee_options(
        db, manager_only=False, search="Employee", page=1, page_size=1
    )
    assert [item["employee_id"] for item in managers["items"]] == [str(manager.id)]
    assert managers["items"][0]["employee_code"] == "MGR-01"
    assert members["pagination"] == {
        "page": 1, "page_size": 1, "total": 3, "total_pages": 3
    }
    assert members["items"][0]["employee_id"] not in {
        str(manager_user.id), str(other_user.id)
    }
    unlinked = project_service.list_employee_options(
        db, manager_only=False, search="EMP-02", page=1, page_size=10
    )
    assert unlinked["pagination"]["total"] == 1
    assert unlinked["items"][0]["employee_id"] == str(unlinked_employee.id)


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


def test_delete_project_releases_team_and_preserves_member_history(db):
    actor = user(db, "actor")
    managers = [employee(db, actor, f"manager{i}") for i in range(2)]
    members = [employee(db, actor, f"member{i}") for i in range(3)]
    source = create(
        db,
        actor,
        "Source",
        manager_employee_ids=[item.id for item in managers],
        employee_ids=[item.id for item in members],
    )
    target = create(db, actor, "Target")

    project_service.delete_project(db, actor, source.id)

    assert db.get(Project, source.id) is None
    assert db.scalar(
        select(ProjectMember).where(
            ProjectMember.project_id == source.id,
            ProjectMember.is_active.is_(True),
        )
    ) is None
    assert db.scalar(
        select(ProjectManager).where(
            ProjectManager.project_id == source.id,
            ProjectManager.is_active.is_(True),
        )
    ) is None
    released = list(
        db.scalars(
            select(ProjectAssignmentHistory).where(
                ProjectAssignmentHistory.employee_id.in_([item.id for item in members])
            )
        ).all()
    )
    assert len(released) == 6  # original ASSIGNED plus RELEASED for each member
    assert sum(item.action == "RELEASED" for item in released) == len(members)
    assert all(item.project_id is None for item in released if item.action == "RELEASED")

    project_service.add_members(db, actor, target.id, [item.id for item in members])
    assert all(project_service.current_project(db, item.id)["project"].id == target.id for item in members)


def test_member_and_manager_detach_reject_duplicates_and_keep_employees(db):
    actor = user(db, "actor")
    member = employee(db, actor, "member")
    manager = employee(db, actor, "manager")
    project = create(
        db,
        actor,
        "Source",
        manager_employee_ids=[manager.id],
        employee_ids=[member.id],
    )

    project_service.release_member(db, actor, project.id, member.id, "completed")
    project_service.deactivate_manager(db, project.id, manager.id)
    released_assignment = db.scalar(
        select(ProjectMember).where(
            ProjectMember.project_id == project.id,
            ProjectMember.employee_id == member.id,
        )
    )
    release_event = db.scalar(
        select(ProjectAssignmentHistory).where(
            ProjectAssignmentHistory.employee_id == member.id,
            ProjectAssignmentHistory.action == "RELEASED",
        )
    )
    assert released_assignment is not None and released_assignment.released_at is not None
    assert release_event is not None and release_event.reason == "completed"
    assert db.get(EmployeeEmploymentDetails, member.id) is not None
    assert db.get(EmployeeEmploymentDetails, manager.id) is not None
    with pytest.raises(HTTPException) as member_error:
        project_service.release_member(db, actor, project.id, member.id)
    with pytest.raises(HTTPException) as manager_error:
        project_service.deactivate_manager(db, project.id, manager.id)
    assert member_error.value.status_code == manager_error.value.status_code == 404


def test_delete_project_rolls_back_on_database_failure(db, monkeypatch):
    actor = user(db, "actor")
    member = employee(db, actor, "member")
    manager = employee(db, actor, "manager")
    project = create(
        db,
        actor,
        "Rollback",
        manager_employee_ids=[manager.id],
        employee_ids=[member.id],
    )
    original_commit = db.commit

    def failing_commit():
        raise RuntimeError("simulated commit failure")

    monkeypatch.setattr(db, "commit", failing_commit)
    with pytest.raises(RuntimeError):
        project_service.delete_project(db, actor, project.id)
    monkeypatch.setattr(db, "commit", original_commit)

    assert db.get(Project, project.id) is not None
    assert project_service.current_project(db, member.id)["project"].id == project.id
    assert db.scalar(
        select(ProjectManager).where(
            ProjectManager.project_id == project.id,
            ProjectManager.manager_employee_id == manager.id,
            ProjectManager.is_active.is_(True),
        )
    ) is not None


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

    manage_dependency = require_permission_codes("projects.manage")
    with pytest.raises(HTTPException) as manage_error:
        manage_dependency(actor, db)
    assert manage_error.value.status_code == 403


def test_add_and_delete_member_endpoints_release_allocation(db):
    actor = user(db, "hr_actor")
    emp1 = employee(db, actor, "emp1")
    emp2 = employee(db, actor, "emp2")
    project = create(db, actor, "AllocProject")

    added = projects_endpoints.add_members(
        project.id,
        EmployeeBatch(employee_ids=[emp1.id, emp2.id]),
        db,
        actor,
    )
    assert added["statusCode"] == 201
    assert {item["employee_id"] for item in added["data"]} == {emp1.id, emp2.id}
    assert {item["employee_code"] for item in added["data"]} == {"emp1", "emp2"}

    removed_no_reason = projects_endpoints.delete_member(
        project.id, emp1.id, db, actor, reason=None
    )
    assert removed_no_reason["statusCode"] == 200
    assert removed_no_reason["message"] == "Project member released successfully"

    removed_with_reason = projects_endpoints.delete_member(
        project.id, emp2.id, db, actor, reason="Completed milestone"
    )
    assert removed_with_reason["statusCode"] == 200
    assert project_service.list_members(db, project.id) == []

    history_rows = list(
        db.scalars(
            select(ProjectAssignmentHistory).where(
                ProjectAssignmentHistory.project_id == project.id,
                ProjectAssignmentHistory.action == "RELEASED",
            )
        ).all()
    )
    assert len(history_rows) == 2
    assert any(h.reason == "Completed milestone" for h in history_rows)
