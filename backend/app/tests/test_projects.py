"""Focused project management service coverage."""

from datetime import date
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.dependencies import get_current_user, require_permission_codes
from app.database.base import Base
from app.database.session import get_db
from app.main import app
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

    for permission_code in ("projects.view", "projects.manage"):
        dependency = require_permission_codes(permission_code)
        with pytest.raises(HTTPException) as error:
            dependency(actor, db)
        assert error.value.status_code == 403

    def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: actor
    try:
        client = TestClient(app)
        path = "/api/v1/projects/00000000-0000-0000-0000-000000000001"
        assert client.delete(path).status_code == 403
        assert (
            client.delete(
                f"{path}/members/00000000-0000-0000-0000-000000000002"
            ).status_code
            == 403
        )
        assert (
            client.delete(
                f"{path}/managers/00000000-0000-0000-0000-000000000002"
            ).status_code
            == 403
        )
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)


def test_delete_releases_all_active_members_and_managers_with_history(db):
    actor = user(db, "owner")
    manager1 = employee(db, actor, "manager1")
    manager2 = employee(db, actor, "manager2")
    member1 = employee(db, actor, "member1")
    member2 = employee(db, actor, "member2")
    project = create(
        db,
        actor,
        "Delete me",
        manager_employee_ids=[manager1.id, manager2.id],
        employee_ids=[member1.id, member2.id],
    )
    target = create(db, actor, "Next project")

    project_service.delete_project(db, actor, project.id)

    assert db.get(Project, project.id).status == "DELETED"
    assert project_service.list_projects(db)
    assert all(
        not item.is_active and item.released_at is not None
        for item in db.scalars(
            select(ProjectMember).where(ProjectMember.project_id == project.id)
        ).all()
    )
    assert all(
        not item.is_active
        for item in db.scalars(
            select(ProjectManager).where(ProjectManager.project_id == project.id)
        ).all()
    )
    release_history = list(
        db.scalars(
            select(ProjectAssignmentHistory).where(
                ProjectAssignmentHistory.project_id == project.id,
                ProjectAssignmentHistory.action == "RELEASED",
            )
        ).all()
    )
    assert {item.employee_id for item in release_history} == {member1.id, member2.id}
    assert all(item.reason == "Project deleted" for item in release_history)
    assert project_service.add_members(db, actor, target.id, [member1.id, member2.id])
    assert project_service.add_managers(
        db, actor, target.id, [manager1.id, manager2.id]
    )
    assert db.get(EmployeeEmploymentDetails, manager1.id) is not None
    assert db.get(EmployeeEmploymentDetails, member1.id) is not None


def test_individual_member_detach_preserves_employee_and_allows_reassignment(db):
    actor = user(db, "owner")
    member = employee(db, actor, "member")
    first = create(db, actor, "First", employee_ids=[member.id])
    second = create(db, actor, "Second")

    project_service.release_member(db, actor, first.id, member.id, "work completed")
    assignment = db.scalar(
        select(ProjectMember).where(
            ProjectMember.project_id == first.id,
            ProjectMember.employee_id == member.id,
        )
    )
    history = db.scalar(
        select(ProjectAssignmentHistory).where(
            ProjectAssignmentHistory.employee_id == member.id,
            ProjectAssignmentHistory.action == "RELEASED",
        )
    )
    assert assignment.is_active is False
    assert assignment.released_at is not None
    assert history.reason == "work completed"
    assert history.created_at is not None
    assert db.get(EmployeeEmploymentDetails, member.id) is not None
    project_service.add_members(db, actor, second.id, [member.id])


def test_individual_manager_detach_preserves_employee_and_can_manage_another(db):
    actor = user(db, "owner")
    manager = employee(db, actor, "manager")
    first = create(db, actor, "First", manager_employee_ids=[manager.id])
    second = create(db, actor, "Second")

    project_service.deactivate_manager(db, first.id, manager.id)
    assignment = db.scalar(
        select(ProjectManager).where(
            ProjectManager.project_id == first.id,
            ProjectManager.manager_employee_id == manager.id,
        )
    )
    assert assignment.is_active is False
    assert db.get(EmployeeEmploymentDetails, manager.id) is not None
    assert project_service.add_managers(db, actor, second.id, [manager.id])


def test_invalid_detach_returns_not_found(db):
    actor = user(db, "owner")
    project = create(db, actor, "Project")
    employee_id = employee(db, actor, "employee").id

    with pytest.raises(HTTPException) as missing_project:
        project_service.delete_project(db, actor, uuid4())
    assert missing_project.value.status_code == 404
    with pytest.raises(HTTPException) as missing_member:
        project_service.release_member(db, actor, project.id, employee_id)
    assert missing_member.value.status_code == 404
    with pytest.raises(HTTPException) as missing_manager:
        project_service.deactivate_manager(db, project.id, employee_id)
    assert missing_manager.value.status_code == 404


def test_delete_project_rolls_back_every_change_on_failure(db, monkeypatch):
    actor = user(db, "owner")
    manager = employee(db, actor, "manager")
    member = employee(db, actor, "member")
    project = create(
        db,
        actor,
        "Rollback",
        manager_employee_ids=[manager.id],
        employee_ids=[member.id],
    )

    def fail_commit():
        db.flush()
        raise RuntimeError("simulated commit failure")

    monkeypatch.setattr(db, "commit", fail_commit)
    with pytest.raises(RuntimeError, match="simulated commit failure"):
        project_service.delete_project(db, actor, project.id)

    assert db.get(Project, project.id).status == "ACTIVE"
    assert db.scalar(
        select(ProjectMember).where(ProjectMember.employee_id == member.id)
    ).is_active
    assert db.scalar(
        select(ProjectManager).where(ProjectManager.manager_employee_id == manager.id)
    ).is_active
    assert (
        db.scalar(
            select(ProjectAssignmentHistory).where(
                ProjectAssignmentHistory.employee_id == member.id,
                ProjectAssignmentHistory.action == "RELEASED",
            )
        )
        is None
    )
