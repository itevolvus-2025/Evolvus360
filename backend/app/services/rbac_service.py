"""Persistence operations for permissions and many-to-many RBAC links."""

from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.hrms import Menu, Permission, Role, RoleMenu, RolePermission, User, UserRole
from app.schemas.rbac import PermissionCreate, PermissionUpdate
from app.services.authorization_service import (
    effective_permission_codes,
    has_super_admin_role,
    require_explicit_permissions,
)


def _permission_payload(permission: Permission) -> dict:
    return {
        "id": str(permission.id),
        "permission_code": permission.permission_code,
        "permission_name": permission.permission_name,
        "module_name": permission.module_name,
        "description": permission.description,
        "is_active": permission.is_active,
    }


def _role_permission_payload(role: Role, permissions: list[Permission]) -> dict:
    permissions.sort(key=lambda permission: permission.permission_code)
    return {
        "role_id": str(role.id),
        "role_code": role.role_code,
        "role_name": role.role_name,
        "permissions": [_permission_payload(item) for item in permissions],
    }


def list_permissions(db: Session) -> list[dict]:
    rows = db.scalars(
        select(Permission)
        .where(Permission.is_active.is_(True), Permission.is_deleted.is_(False))
        .order_by(Permission.module_name, Permission.permission_code)
    ).all()
    return [_permission_payload(row) for row in rows]


def list_menus(db: Session) -> list[dict]:
    return [
        {"id": str(row.id), "menu_name": row.menu_name, "seq_no": row.seq_no}
        for row in db.scalars(select(Menu).order_by(Menu.seq_no, Menu.menu_name)).all()
    ]


def get_role_menus(db: Session, role_id: UUID) -> dict:
    role = db.scalar(select(Role).where(Role.id == role_id, Role.is_deleted.is_(False)))
    if role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Role not found")
    menus = db.scalars(
        select(Menu).join(RoleMenu, RoleMenu.menu_id == Menu.id)
        .where(RoleMenu.role_id == role_id).order_by(Menu.seq_no, Menu.menu_name)
    ).all()
    return {"role_id": str(role.id), "menus": [
        {"id": str(row.id), "menu_name": row.menu_name, "seq_no": row.seq_no}
        for row in menus
    ]}


def replace_role_menus(db: Session, actor: User, role_id: UUID, menu_ids: list[UUID]) -> dict:
    if not has_super_admin_role(db, actor.id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Super Admin access required")
    require_explicit_permissions(db, actor.id, "permissions.manage")
    role = db.scalar(select(Role).where(Role.id == role_id, Role.is_active.is_(True), Role.is_deleted.is_(False)).with_for_update())
    if role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Active role not found")
    menus = db.scalars(select(Menu).where(Menu.id.in_(menu_ids))).all() if menu_ids else []
    if len(menus) != len(menu_ids):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown menu ID")
    db.query(RoleMenu).filter(RoleMenu.role_id == role_id).delete(synchronize_session=False)
    db.add_all(RoleMenu(role_id=role_id, menu_id=menu_id) for menu_id in menu_ids)
    db.flush()
    result = get_role_menus(db, role_id)
    db.commit()
    return result


def get_permission(db: Session, permission_id: UUID) -> dict:
    row = db.get(Permission, permission_id)
    if row is None or not row.is_active or row.is_deleted:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Permission not found")
    return _permission_payload(row)


def create_permission(db: Session, payload: PermissionCreate) -> dict:
    permission = Permission(
        permission_code=payload.permission_code,
        permission_name=payload.permission_name,
        module_name=payload.module_name,
        description=payload.description.strip() if payload.description else None,
    )
    db.add(permission)
    try:
        db.flush()
        result = _permission_payload(permission)
        db.commit()
        return result
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Permission code already exists"
        ) from None


def update_permission(
    db: Session, permission_id: UUID, payload: PermissionUpdate
) -> dict:
    permission = db.get(Permission, permission_id)
    if permission is None or not permission.is_active or permission.is_deleted:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Permission not found")
    values = payload.model_dump(exclude_unset=True)
    for field, value in values.items():
        setattr(permission, field, value.strip() if isinstance(value, str) else value)
    db.flush()
    result = _permission_payload(permission)
    db.commit()
    return result


def delete_permission(db: Session, permission_id: UUID) -> None:
    permission = db.get(Permission, permission_id)
    if permission is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Permission not found")
    if db.scalar(
        select(RolePermission.id).where(RolePermission.permission_id == permission_id)
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Permission is assigned to a role and cannot be deleted",
        )
    permission.is_active = False
    permission.is_deleted = True
    db.commit()


def get_role_permissions(db: Session, role_id: UUID) -> dict:
    role = db.scalar(
        select(Role).where(
            Role.id == role_id,
            Role.is_active.is_(True),
            Role.is_deleted.is_(False),
        )
    )
    if role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Role not found")
    permissions = db.scalars(
        select(Permission)
        .join(RolePermission, RolePermission.permission_id == Permission.id)
        .where(
            RolePermission.role_id == role_id,
            Permission.is_active.is_(True),
            Permission.is_deleted.is_(False),
        )
    ).all()
    return _role_permission_payload(role, list(permissions))


def assign_role_permissions(
    db: Session,
    actor: User,
    role_id: UUID,
    permission_ids: list[UUID],
) -> dict:
    if not has_super_admin_role(db, actor.id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Super Admin access required")
    require_explicit_permissions(db, actor.id, "permissions.manage")
    role = db.scalar(
        select(Role).where(
            Role.id == role_id, Role.is_active.is_(True), Role.is_deleted.is_(False)
        )
        .with_for_update()
    )
    if role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Active role not found")
    permissions = db.scalars(
        select(Permission).where(
            Permission.id.in_(permission_ids),
            Permission.is_active.is_(True),
            Permission.is_deleted.is_(False),
        )
    ).all()
    if len(permissions) != len(permission_ids):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown permission ID")

    assigned_to_actor = db.scalar(
        select(UserRole.id).where(
            UserRole.user_id == actor.id,
            UserRole.role_id == role.id,
        )
    ) is not None
    existing_ids = {link.permission_id for link in role.permission_assignments}
    adding_ids = set(permission_ids) - existing_ids
    if assigned_to_actor and adding_ids:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "You cannot grant permissions to a role assigned to your own account",
        )

    for permission_id in adding_ids:
        db.add(RolePermission(role_id=role.id, permission_id=permission_id))
    try:
        db.flush()
        result = get_role_permissions(db, role.id)
        role.permissions = [p["permission_code"] for p in result["permissions"]]
        db.commit()
        return result
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Role permission assignment conflicted"
        ) from None


def replace_role_permissions(
    db: Session, actor: User, role_id: UUID, permission_ids: list[UUID]
) -> dict:
    if not has_super_admin_role(db, actor.id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Super Admin access required")
    require_explicit_permissions(db, actor.id, "permissions.manage")
    role = db.scalar(
        select(Role).where(
            Role.id == role_id, Role.is_active.is_(True), Role.is_deleted.is_(False)
        ).with_for_update()
    )
    if role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Active role not found")
    permissions = db.scalars(
        select(Permission).where(
            Permission.id.in_(permission_ids),
            Permission.is_active.is_(True),
            Permission.is_deleted.is_(False),
        )
    ).all() if permission_ids else []
    if len(permissions) != len(permission_ids):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown permission ID")

    current_ids = set(
        db.scalars(
            select(RolePermission.permission_id).where(RolePermission.role_id == role_id)
        ).all()
    )
    requested_ids = set(permission_ids)
    actor_is_assigned = db.scalar(
        select(UserRole.id).where(
            UserRole.user_id == actor.id, UserRole.role_id == role_id
        )
    ) is not None
    if actor_is_assigned and current_ids != requested_ids:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "You cannot change permissions on a role assigned to your own account",
        )
    if role.role_code.strip().upper() in {
        "SUPER_ADMIN", "SUPERADMIN", "SUPER_ADMINISTRATOR", "SYSTEM_ADMIN", "ADMIN"
    }:
        protected_codes = {
            "roles.assign_super_admin", "permissions.manage", "roles.manage", "roles.assign"
        }
        protected_ids = set(
            db.scalars(
                select(Permission.id).where(
                    Permission.permission_code.in_(protected_codes),
                    Permission.is_active.is_(True),
                    Permission.is_deleted.is_(False),
                )
            ).all()
        )
        if not protected_ids.issubset(requested_ids):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Required Super Admin permissions cannot be removed",
            )
    try:
        links = db.query(RolePermission).filter(RolePermission.role_id == role_id)
        if requested_ids:
            links = links.filter(RolePermission.permission_id.not_in(requested_ids))
        links.delete(synchronize_session=False)
        db.add_all(
            RolePermission(role_id=role_id, permission_id=permission_id)
            for permission_id in requested_ids - current_ids
        )
        db.flush()
        result = get_role_permissions(db, role_id)
        role.permissions = [p["permission_code"] for p in result["permissions"]]
        db.commit()
        return result
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Role permission assignment conflicted"
        ) from None


def remove_role_permission(
    db: Session, actor: User, role_id: UUID, permission_id: UUID
) -> dict:
    if not has_super_admin_role(db, actor.id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Super Admin access required")
    require_explicit_permissions(db, actor.id, "permissions.manage")
    role = db.scalar(
        select(Role)
        .where(Role.id == role_id, Role.is_active.is_(True), Role.is_deleted.is_(False))
        .with_for_update()
    )
    if role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Role not found")
    link = db.scalar(
        select(RolePermission).where(
            RolePermission.role_id == role_id,
            RolePermission.permission_id == permission_id,
        )
    )
    if link is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Role permission not found")
    permission = db.get(Permission, permission_id)
    if (
        permission is not None
        and permission.permission_code in {
            "roles.assign_super_admin",
            "permissions.manage",
            "roles.manage",
            "roles.assign",
        }
        and role.role_code.strip().upper() in {
            "SUPER_ADMIN", "SUPERADMIN", "SUPER_ADMINISTRATOR", "SYSTEM_ADMIN", "ADMIN"
        }
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "A required Super Admin permission cannot be removed from the Super Admin role",
        )
    db.delete(link)
    db.flush()
    result = get_role_permissions(db, role_id)
    db.commit()
    return result


def list_user_roles(db: Session, user_id: UUID) -> dict:
    user = db.scalar(select(User).where(User.id == user_id, User.deleted_at.is_(None)))
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    roles = sorted(
        db.scalars(
            select(Role)
            .join(UserRole, UserRole.role_id == Role.id)
            .where(
                UserRole.user_id == user_id,
                Role.is_active.is_(True),
                Role.is_deleted.is_(False),
            )
        ).all(),
        key=lambda role: role.role_code,
    )
    return {
        "user_id": str(user.id),
        "roles": [
            {"id": str(role.id), "role_code": role.role_code, "role_name": role.role_name}
            for role in roles
        ],
    }


def list_role_users(db: Session, role_id: UUID) -> dict:
    role = db.get(Role, role_id)
    if role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Role not found")
    if role.is_deleted:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Role not found")
    rows = db.scalars(
        select(User)
        .join(UserRole, UserRole.user_id == User.id)
        .where(
            UserRole.role_id == role_id,
            User.deleted_at.is_(None),
        )
        .order_by(User.email, User.id)
    ).all()
    return {
        "role_id": str(role.id),
        "users": [
            {"id": str(user.id), "email": user.email, "first_name": user.first_name,
             "last_name": user.last_name}
            for user in rows
        ],
    }


def _is_super_admin(role: Role) -> bool:
    return role.role_code.strip().upper() in {
        "SUPER_ADMIN", "SUPERADMIN", "SUPER_ADMINISTRATOR", "SYSTEM_ADMIN", "ADMIN"
    }


def _require_role_assignment_permission(db: Session, actor: User) -> None:
    require_explicit_permissions(db, actor.id, "roles.assign")


def _active_roles_for_ids(db: Session, role_ids: set[UUID]) -> list[Role]:
    if not role_ids:
        return []
    roles = db.scalars(
        select(Role)
        .where(
            Role.id.in_(role_ids),
            Role.is_active.is_(True),
            Role.is_deleted.is_(False),
        )
        .with_for_update()
    ).all()
    if len(roles) != len(role_ids):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Unknown or inactive role ID",
        )
    return list(roles)


def _guard_super_admin_role_change(
    db: Session,
    actor: User,
    target: User,
    current_roles: list[Role],
    next_roles: list[Role],
) -> None:
    current_super = {role.id for role in current_roles if _is_super_admin(role)}
    next_super = {role.id for role in next_roles if _is_super_admin(role)}
    if current_super == next_super:
        return
    require_explicit_permissions(db, actor.id, "roles.assign_super_admin")

    # Serialize Super Admin membership transitions to prevent two concurrent
    # removals from both observing a different "last" administrator.
    super_roles = db.scalars(
        select(Role)
        .where(Role.role_code.in_(
            ("SUPER_ADMIN", "SUPERADMIN", "SUPER_ADMINISTRATOR", "SYSTEM_ADMIN", "ADMIN")
        ))
        .order_by(Role.id)
        .with_for_update()
    ).all()
    super_role_ids = [role.id for role in super_roles]
    if not current_super or next_super or not target.is_active or target.account_status != "ACTIVE":
        return
    remaining = db.scalar(
        select(UserRole.id)
        .join(User, User.id == UserRole.user_id)
        .where(
            UserRole.role_id.in_(super_role_ids),
            User.id != target.id,
            User.deleted_at.is_(None),
            User.is_active.is_(True),
            User.account_status == "ACTIVE",
        )
        .limit(1)
    ) if super_role_ids else None
    if remaining is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Cannot remove the last active Super Admin",
        )


def replace_user_roles_in_transaction(
    db: Session, actor: User, user_id: UUID, role_ids: list[UUID]
) -> dict:
    """Replace a user's roles inside the caller's transaction."""

    _require_role_assignment_permission(db, actor)
    target = db.scalar(
        select(User)
        .where(User.id == user_id, User.deleted_at.is_(None))
        .with_for_update()
    )
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    if target.id == actor.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You cannot assign roles to yourself")
    if len(role_ids) != len(set(role_ids)):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Duplicate role ID")

    current_roles = list(
        db.scalars(
            select(Role)
            .join(UserRole, UserRole.role_id == Role.id)
            .where(
                UserRole.user_id == target.id,
                Role.is_active.is_(True),
                Role.is_deleted.is_(False),
            )
            .with_for_update()
        ).all()
    )
    next_roles = _active_roles_for_ids(db, set(role_ids))
    _guard_super_admin_role_change(db, actor, target, current_roles, next_roles)

    db.query(UserRole).filter(UserRole.user_id == target.id).delete(
        synchronize_session=False
    )
    for role in next_roles:
        db.add(
            UserRole(
                user_id=target.id,
                role_id=role.id,
                assigned_by_user_id=actor.id,
            )
        )
    db.flush()
    return list_user_roles(db, target.id)


def assign_user_roles(
    db: Session, actor: User, user_id: UUID, role_ids: list[UUID]
) -> dict:
    _require_role_assignment_permission(db, actor)
    target = db.scalar(
        select(User)
        .where(User.id == user_id, User.deleted_at.is_(None))
        .with_for_update()
    )
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    if target.id == actor.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You cannot assign roles to yourself")
    if len(role_ids) != len(set(role_ids)):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Duplicate role ID")
    next_roles = _active_roles_for_ids(db, set(role_ids))
    current_roles = list(
        db.scalars(
            select(Role)
            .join(UserRole, UserRole.role_id == Role.id)
            .where(
                UserRole.user_id == target.id,
                Role.is_active.is_(True),
                Role.is_deleted.is_(False),
            )
            .with_for_update()
        ).all()
    )
    _guard_super_admin_role_change(db, actor, target, current_roles, current_roles + next_roles)
    try:
        existing_ids = set(
            db.scalars(
                select(UserRole.role_id).where(
                    UserRole.user_id == target.id,
                    UserRole.role_id.in_(set(role_ids)),
                )
            ).all()
        ) if role_ids else set()
        for role in next_roles:
            if role.id not in existing_ids:
                db.add(
                    UserRole(
                        user_id=target.id,
                        role_id=role.id,
                        assigned_by_user_id=actor.id,
                    )
                )
        db.flush()
        result = list_user_roles(db, target.id)
        db.commit()
        return result
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Role assignment conflicted") from None


def remove_user_role(db: Session, actor: User, user_id: UUID, role_id: UUID) -> dict:
    _require_role_assignment_permission(db, actor)
    target = db.scalar(
        select(User)
        .where(User.id == user_id, User.deleted_at.is_(None))
        .with_for_update()
    )
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    if target.id == actor.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You cannot remove your own roles")
    current_roles = list(
        db.scalars(
            select(Role)
            .join(UserRole, UserRole.role_id == Role.id)
            .where(
                UserRole.user_id == target.id,
                Role.is_active.is_(True),
                Role.is_deleted.is_(False),
            )
            .with_for_update()
        ).all()
    )
    role = next((candidate for candidate in current_roles if candidate.id == role_id), None)
    if role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User role assignment not found")
    next_roles = [candidate for candidate in current_roles if candidate.id != role_id]
    _guard_super_admin_role_change(db, actor, target, current_roles, next_roles)
    link = db.scalar(
        select(UserRole)
        .where(UserRole.user_id == user_id, UserRole.role_id == role_id)
        .with_for_update()
    )
    if link is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User role assignment not found")
    db.delete(link)
    db.flush()
    result = list_user_roles(db, target.id)
    db.commit()
    return result
