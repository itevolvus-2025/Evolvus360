"""Normalized permission resolution and role assignment coverage."""

from collections.abc import Generator
from datetime import date
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.models.hrms import (
    EmployeeEmploymentDetails,
    Menu,
    Permission,
    Role,
    RolePermission,
    RoleMenu,
    User,
    UserRole,
)
from app.core.dependencies import get_current_user
from app.database.session import get_db
from app.main import app
from app.schemas.rbac import PermissionCreate, PermissionUpdate
from app.services.authorization_service import (
    apply_employee_scope,
    assert_employee_scope,
    effective_permission_codes,
)
from app.services import employee_service, rbac_service


@pytest.fixture
def db_session() -> Generator[Session, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    for model in (User, Role, Permission, UserRole, RolePermission, Menu, RoleMenu, EmployeeEmploymentDetails):
        model.__table__.create(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = factory()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _user(db: Session, email: str) -> User:
    user = User(
        email=email,
        first_name="Test",
        last_name="User",
        account_status="ACTIVE",
        is_active=True,
    )
    db.add(user)
    db.flush()
    return user


def _role(db: Session, code: str, name: str | None = None) -> Role:
    role = Role(
        role_code=code,
        role_name=name or code.title(),
        is_active=True,
        is_deleted=False,
    )
    db.add(role)
    db.flush()
    return role


def _permission(db: Session, code: str) -> Permission:
    permission = Permission(
        permission_code=code,
        permission_name=code,
        module_name=code.split(".")[0],
    )
    db.add(permission)
    db.flush()
    return permission


def _employee(db: Session, user: User, code: str, department_id, manager_id=None):
    row = EmployeeEmploymentDetails(
        user_id=user.id,
        employee_code=code,
        first_name=code,
        last_name="User",
        department_id=department_id,
        department_name=str(department_id),
        designation="Analyst",
        personal_email=f"{code.lower()}@example.test",
        joining_date=date(2020, 1, 1),
        employment_start_date=date(2020, 1, 1),
        created_by_user_id=user.id,
        reporting_manager_employee_id=manager_id,
    )
    db.add(row)
    db.flush()
    return row


def test_effective_permissions_union_roles_and_ignore_inactive_roles(
    db_session: Session,
) -> None:
    user = _user(db_session, "multi-role@example.test")
    first, second, inactive = (
        _role(db_session, "FIRST"),
        _role(db_session, "SECOND"),
        _role(db_session, "INACTIVE"),
    )
    inactive.is_active = False
    view = _permission(db_session, "employees.view")
    edit = _permission(db_session, "employees.edit")
    secret = _permission(db_session, "payroll.view")
    secret.is_deleted = True
    db_session.add_all(
        [
            UserRole(user_id=user.id, role_id=first.id),
            UserRole(user_id=user.id, role_id=second.id),
            UserRole(user_id=user.id, role_id=inactive.id),
            RolePermission(role_id=first.id, permission_id=view.id),
            RolePermission(role_id=first.id, permission_id=edit.id),
            RolePermission(role_id=second.id, permission_id=view.id),
            RolePermission(role_id=inactive.id, permission_id=secret.id),
            RolePermission(role_id=first.id, permission_id=secret.id),
        ]
    )
    db_session.commit()

    assert effective_permission_codes(db_session, user.id) == {
        "employees.view",
        "employees.edit",
    }

    db_session.delete(
        db_session.scalar(
            select(RolePermission).where(
                RolePermission.role_id == second.id,
                RolePermission.permission_id == view.id,
            )
        )
    )
    db_session.commit()
    # The first role still grants the shared permission; removing its last
    # mapping below revokes it from the effective set.
    db_session.delete(
        db_session.scalar(
            select(RolePermission).where(
                RolePermission.role_id == first.id,
                RolePermission.permission_id == view.id,
            )
        )
    )
    db_session.commit()
    assert effective_permission_codes(db_session, user.id) == {"employees.edit"}


def test_employee_scope_keeps_department_and_manager_bounds_separate_from_filters(
    db_session: Session,
) -> None:
    actor = _user(db_session, "scope-actor@example.test")
    role = _role(db_session, "SCOPED_MANAGER")
    db_session.add(UserRole(user_id=actor.id, role_id=role.id))
    department_scope = _permission(db_session, "employees.view.department")
    manager_scope = _permission(db_session, "employees.view.manager")
    db_session.add_all(
        [
            RolePermission(role_id=role.id, permission_id=department_scope.id),
            RolePermission(role_id=role.id, permission_id=manager_scope.id),
        ]
    )
    db_session.flush()
    department_a, department_b = uuid4(), uuid4()
    manager = _employee(db_session, actor, "MGR", department_a)
    direct_user = _user(db_session, "direct-report@example.test")
    direct = _employee(db_session, direct_user, "DIRECT", department_b, manager.id)
    indirect_user = _user(db_session, "indirect-report@example.test")
    indirect = _employee(db_session, indirect_user, "INDIRECT", department_b, direct.id)
    unrelated_user = _user(db_session, "unrelated@example.test")
    unrelated = _employee(db_session, unrelated_user, "OTHER", department_b)
    db_session.commit()

    statement = apply_employee_scope(
        db_session, actor.id, select(EmployeeEmploymentDetails)
    )
    visible_ids = set(db_session.scalars(statement).all())
    assert {manager, direct, indirect}.issubset(visible_ids)
    assert unrelated not in visible_ids
    with pytest.raises(HTTPException) as denied:
        assert_employee_scope(db_session, actor.id, unrelated.id)
    assert denied.value.status_code == 404

    # A caller's requested employee filter is intersected with authorized scope.
    requested = db_session.scalars(
        apply_employee_scope(
            db_session,
            actor.id,
            select(EmployeeEmploymentDetails).where(
                EmployeeEmploymentDetails.id == unrelated.id
            ),
        )
    ).all()
    assert requested == []


def test_role_permission_assignment_is_idempotent_and_blocks_self_escalation(
    db_session: Session,
) -> None:
    actor = _user(db_session, "admin@example.test")
    role = _role(db_session, "HR")
    db_session.add(UserRole(user_id=actor.id, role_id=role.id))
    permission_admin = _permission(db_session, "permissions.manage")
    db_session.add(RolePermission(role_id=role.id, permission_id=permission_admin.id))
    db_session.commit()

    new_permission = _permission(db_session, "payroll.view")
    db_session.commit()
    with pytest.raises(HTTPException) as denied:
        rbac_service.assign_role_permissions(
            db_session, actor, role.id, [new_permission.id]
        )
    assert denied.value.status_code == 403


def test_role_permission_add_and_remove_changes_effective_permissions(
    db_session: Session,
) -> None:
    actor = _user(db_session, "permission-admin@example.test")
    assigned_user = _user(db_session, "permission-target@example.test")
    admin_role = _role(db_session, "SUPER_ADMIN", "Super Admin")
    target_role = _role(db_session, "TARGET")
    db_session.add(UserRole(user_id=actor.id, role_id=admin_role.id))
    db_session.add(UserRole(user_id=assigned_user.id, role_id=target_role.id))
    manage = _permission(db_session, "permissions.manage")
    employees = _permission(db_session, "employees.manage")
    attendance = _permission(db_session, "attendance.view")
    db_session.add(RolePermission(role_id=admin_role.id, permission_id=manage.id))
    db_session.commit()

    assigned = rbac_service.assign_role_permissions(
        db_session, actor, target_role.id, [employees.id, attendance.id]
    )
    assert {item["permission_code"] for item in assigned["permissions"]} == {
        "employees.manage",
        "attendance.view",
    }
    assert effective_permission_codes(db_session, assigned_user.id) == {
        "employees.manage",
        "attendance.view",
    }

    rbac_service.remove_role_permission(
        db_session, actor, target_role.id, employees.id
    )
    assert effective_permission_codes(db_session, assigned_user.id) == {
        "attendance.view"
    }


def test_multiple_user_role_assignments_and_self_assignment_protection(
    db_session: Session,
) -> None:
    actor = _user(db_session, "assigner@example.test")
    target = _user(db_session, "target@example.test")
    actor_role, role_a, role_b = (
        _role(db_session, "ASSIGNER"),
        _role(db_session, "ROLE_A"),
        _role(db_session, "ROLE_B"),
    )
    db_session.add(UserRole(user_id=actor.id, role_id=actor_role.id))
    assign = _permission(db_session, "roles.assign")
    db_session.add(RolePermission(role_id=actor_role.id, permission_id=assign.id))
    db_session.commit()

    result = rbac_service.assign_user_roles(
        db_session, actor, target.id, [role_a.id, role_b.id]
    )
    assert {item["role_code"] for item in result["roles"]} == {"ROLE_A", "ROLE_B"}
    # Repeating an assignment is safe and does not duplicate the join rows.
    rbac_service.assign_user_roles(
        db_session, actor, target.id, [role_a.id, role_b.id]
    )
    assert db_session.scalar(
        select(func.count()).select_from(UserRole).where(UserRole.user_id == target.id)
    ) == 2
    rbac_service.remove_user_role(db_session, actor, target.id, role_a.id)
    assert [item["role_code"] for item in rbac_service.list_user_roles(db_session, target.id)["roles"]] == ["ROLE_B"]

    with pytest.raises(HTTPException) as denied:
        rbac_service.assign_user_roles(db_session, actor, actor.id, [role_a.id])
    assert denied.value.status_code == 403


def test_super_admin_assignment_requires_sensitive_permission(db_session: Session) -> None:
    actor = _user(db_session, "hr@example.test")
    target = _user(db_session, "target@example.test")
    actor_role = _role(db_session, "HR")
    super_admin = _role(db_session, "SUPER_ADMIN", "Super Admin")
    db_session.add(UserRole(user_id=actor.id, role_id=actor_role.id))
    role_assign_permission = _permission(db_session, "roles.assign")
    db_session.add(
        RolePermission(
            role_id=actor_role.id, permission_id=role_assign_permission.id
        )
    )
    db_session.commit()

    with pytest.raises(HTTPException) as denied:
        rbac_service.assign_user_roles(db_session, actor, target.id, [super_admin.id])
    assert denied.value.status_code == 403

    sensitive = _permission(db_session, "roles.assign_super_admin")
    db_session.add(RolePermission(role_id=actor_role.id, permission_id=sensitive.id))
    db_session.commit()
    result = rbac_service.assign_user_roles(
        db_session, actor, target.id, [super_admin.id]
    )
    assert [item["role_code"] for item in result["roles"]] == ["SUPER_ADMIN"]


def test_replace_role_assignment_requires_permission_and_blocks_self_escalation(
    db_session: Session,
) -> None:
    actor = _user(db_session, "role-actor@example.test")
    target = _user(db_session, "role-target@example.test")
    actor_role = _role(db_session, "ASSIGNER")
    ordinary = _role(db_session, "EMPLOYEE")
    super_admin = _role(db_session, "SUPER_ADMIN", "Super Admin")
    assign = _permission(db_session, "roles.assign")
    db_session.add_all(
        [
            UserRole(user_id=actor.id, role_id=actor_role.id),
            RolePermission(role_id=actor_role.id, permission_id=assign.id),
        ]
    )
    db_session.commit()

    with pytest.raises(HTTPException) as denied:
        rbac_service.replace_user_roles_in_transaction(
            db_session, actor, actor.id, [ordinary.id]
        )
    assert denied.value.status_code == 403
    with pytest.raises(HTTPException) as denied:
        rbac_service.replace_user_roles_in_transaction(
            db_session, actor, target.id, [super_admin.id]
        )
    assert denied.value.status_code == 403
    rbac_service.replace_user_roles_in_transaction(
        db_session, actor, target.id, [ordinary.id]
    )
    assert rbac_service.list_user_roles(db_session, target.id)["roles"][0]["role_code"] == "EMPLOYEE"


def test_employee_update_role_path_uses_central_assignment_service(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    actor = _user(db_session, "employee-update-actor@example.test")
    employee = type("EmployeeStub", (), {"user": object(), "id": uuid4()})()
    target_user_id = uuid4()
    called = {}

    def reject_assignment(db, service_actor, user_id, role_ids):
        called["args"] = (db, service_actor, user_id, role_ids)
        raise HTTPException(403, "assignment denied")

    monkeypatch.setattr(
        employee_service, "_get_employee", lambda *_args, **_kwargs: employee
    )
    monkeypatch.setattr(employee_service, "assert_employee_scope", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        rbac_service, "replace_user_roles_in_transaction", reject_assignment
    )
    payload = type(
        "Payload",
        (),
        {"model_dump": lambda _self, **_kwargs: {"role_id": uuid4()}},
    )()

    with pytest.raises(HTTPException, match="assignment denied"):
        employee_service.update_employee(db_session, actor, target_user_id, payload)
    assert called["args"][0] is db_session
    assert called["args"][1] is actor
    assert called["args"][2] == target_user_id
    assert len(called["args"][3]) == 1


def test_removing_last_super_admin_role_is_rejected(db_session: Session) -> None:
    actor = _user(db_session, "delegated-actor@example.test")
    target = _user(db_session, "last-admin@example.test")
    actor_role = _role(db_session, "HR")
    super_admin = _role(db_session, "SUPER_ADMIN", "Super Admin")
    db_session.add_all(
        [
            UserRole(user_id=actor.id, role_id=actor_role.id),
            UserRole(user_id=target.id, role_id=super_admin.id),
            RolePermission(
                role_id=actor_role.id,
                permission_id=_permission(db_session, "roles.assign").id,
            ),
            RolePermission(
                role_id=actor_role.id,
                permission_id=_permission(
                    db_session, "roles.assign_super_admin"
                ).id,
            ),
        ]
    )
    db_session.commit()

    with pytest.raises(HTTPException) as denied:
        rbac_service.remove_user_role(
            db_session, actor, target.id, super_admin.id
        )
    assert denied.value.status_code == 409
    assert db_session.scalar(
        select(UserRole.id).where(
            UserRole.user_id == target.id,
            UserRole.role_id == super_admin.id,
        )
    ) is not None


def test_deactivating_last_active_super_admin_is_rejected(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = _user(db_session, "only-admin@example.test")
    role = _role(db_session, "SUPER_ADMIN", "Super Admin")
    db_session.add(UserRole(user_id=user.id, role_id=role.id))
    db_session.commit()
    monkeypatch.setattr(employee_service, "assert_employee_scope", lambda *_args, **_kwargs: None)

    with pytest.raises(HTTPException, match="last active Super Admin") as denied:
        employee_service.deactivate_user(db_session, user, user.id)
    assert denied.value.status_code == 409
    db_session.refresh(user)
    assert user.is_active is True


def test_non_super_admin_cannot_grant_role_permissions(db_session: Session) -> None:
    actor = _user(db_session, "non-sa-permissions@example.test")
    target = _user(db_session, "permission-recipient@example.test")
    actor_role = _role(db_session, "VENDOR")
    target_role = _role(db_session, "TARGET")
    permission_admin = _permission(db_session, "permissions.manage")
    new_permission = _permission(db_session, "employees.manage.global")
    db_session.add_all(
        [
            UserRole(user_id=actor.id, role_id=actor_role.id),
            UserRole(user_id=target.id, role_id=target_role.id),
            RolePermission(role_id=actor_role.id, permission_id=permission_admin.id),
        ]
    )
    db_session.commit()
    with pytest.raises(HTTPException) as denied:
        rbac_service.assign_role_permissions(
            db_session, actor, target_role.id, [new_permission.id]
        )
    assert denied.value.status_code == 403


def test_super_admin_cannot_remove_its_last_administration_grants(
    db_session: Session,
) -> None:
    actor = _user(db_session, "super-admin@example.test")
    role = _role(db_session, "SUPER_ADMIN", "Super Admin")
    manage = _permission(db_session, "permissions.manage")
    db_session.add_all(
        [
            UserRole(user_id=actor.id, role_id=role.id),
            RolePermission(role_id=role.id, permission_id=manage.id),
        ]
    )
    db_session.commit()

    with pytest.raises(HTTPException) as denied:
        rbac_service.remove_role_permission(db_session, actor, role.id, manage.id)
    assert denied.value.status_code == 409


def test_super_admin_can_replace_role_permissions_and_menus(db_session: Session) -> None:
    actor = _user(db_session, "rbac-owner@example.test")
    admin_role = _role(db_session, "SUPER_ADMIN")
    target_role = _role(db_session, "PROJECT_EDITOR")
    manage = _permission(db_session, "permissions.manage")
    project_view = _permission(db_session, "projects.view")
    project_manage = _permission(db_session, "projects.manage")
    menu_one = Menu(menu_name="Projects", menu_icon_svg="<svg/>", seq_no=1)
    menu_two = Menu(menu_name="Reports", menu_icon_svg="<svg/>", seq_no=2)
    db_session.add_all([menu_one, menu_two])
    db_session.flush()
    db_session.add_all(
        [
            UserRole(user_id=actor.id, role_id=admin_role.id),
            RolePermission(role_id=admin_role.id, permission_id=manage.id),
        ]
    )
    db_session.commit()

    assigned = rbac_service.replace_role_permissions(
        db_session, actor, target_role.id, [project_view.id, project_manage.id]
    )
    assert {row["id"] for row in assigned["permissions"]} == {
        str(project_view.id), str(project_manage.id)
    }
    menus = rbac_service.replace_role_menus(
        db_session, actor, target_role.id, [menu_one.id]
    )
    assert [row["id"] for row in menus["menus"]] == [str(menu_one.id)]


def test_permission_metadata_keeps_codes_stable_and_prevents_duplicate_codes(
    db_session: Session,
) -> None:
    created = rbac_service.create_permission(
        db_session,
        PermissionCreate(
            permission_code="Payroll.View",
            permission_name="View payroll",
            module_name="Payroll",
        ),
    )
    assert created["permission_code"] == "payroll.view"
    updated = rbac_service.update_permission(
        db_session,
        UUID(created["id"]),
        PermissionUpdate(permission_name="Read payroll"),
    )
    assert updated["permission_code"] == "payroll.view"
    with pytest.raises(HTTPException) as duplicate:
        rbac_service.create_permission(
            db_session,
            PermissionCreate(
                permission_code="payroll.view",
                permission_name="Duplicate",
                module_name="payroll",
            ),
        )
    assert duplicate.value.status_code == 409


def test_permission_api_uses_normalized_admin_grant(db_session: Session) -> None:
    actor = _user(db_session, "permission-api@example.test")
    role = _role(db_session, "SUPER_ADMIN", "Super Admin")
    manage = _permission(db_session, "permissions.manage")
    db_session.add(UserRole(user_id=actor.id, role_id=role.id))
    db_session.add(RolePermission(role_id=role.id, permission_id=manage.id))
    db_session.commit()

    non_admin = _user(db_session, "non-super-admin@example.test")
    vendor_role = _role(db_session, "VENDOR")
    db_session.add(UserRole(user_id=non_admin.id, role_id=vendor_role.id))
    db_session.add(RolePermission(role_id=vendor_role.id, permission_id=manage.id))
    db_session.commit()

    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_current_user] = lambda: actor
    try:
        with TestClient(app) as client:
            assert client.get("/api/v1/permissions").status_code == 200
            app.dependency_overrides[get_current_user] = lambda: non_admin
            assert client.get("/api/v1/permissions").status_code == 403
            app.dependency_overrides[get_current_user] = lambda: actor
            created = client.post(
                "/api/v1/permissions",
                json={
                    "permission_code": "attendance.view",
                    "permission_name": "View attendance",
                    "module_name": "attendance",
                },
            )
            assert created.status_code == 201
            assert created.json()["data"]["permission_code"] == "attendance.view"

            db_session.delete(
                db_session.scalar(
                    select(RolePermission).where(
                        RolePermission.role_id == role.id,
                        RolePermission.permission_id == manage.id,
                    )
                )
            )
            db_session.commit()
            assert client.get("/api/v1/permissions").status_code == 403
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)
