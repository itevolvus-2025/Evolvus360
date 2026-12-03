"""Role management endpoints restricted to Super Admin users."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.dependencies import require_permission_codes, require_super_admin_permission
from app.database.session import get_db
from app.models.hrms import User
from app.schemas.auth import ApiResponse
from app.schemas.role import RoleCreate, RoleUpdate
from app.schemas.rbac import MenuIds, PermissionIds, ReplacePermissionIds, RoleIds
from app.services import role_service
from app.services import rbac_service
from app.utils.responses import success_response

router = APIRouter(prefix="/roles", tags=["Roles"])
DbSession = Annotated[Session, Depends(get_db)]
RoleAdministrator = Annotated[User, Depends(require_permission_codes("roles.manage"))]
PermissionAdministrator = Annotated[
    User, Depends(require_super_admin_permission("permissions.manage"))
]
RoleAssigner = Annotated[User, Depends(require_permission_codes("roles.assign"))]


@router.post("", response_model=ApiResponse[dict], status_code=status.HTTP_201_CREATED)
def create_role(payload: RoleCreate, db: DbSession, admin: RoleAdministrator):
    result = role_service.create_role(db, admin.id, payload)
    return success_response("Role created", result, status.HTTP_201_CREATED)


@router.get("", response_model=ApiResponse[dict])
def list_roles(
    db: DbSession,
    _admin: RoleAdministrator,
    search: str | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 10,
):
    result = role_service.list_roles(
        db, search=search, page=page, page_size=page_size
    )
    return success_response("Roles fetched", result)


@router.get("/{role_id}", response_model=ApiResponse[dict])
def get_role(role_id: UUID, db: DbSession, _admin: RoleAdministrator):
    return success_response("Role fetched", role_service.get_role(db, role_id))


@router.put(
    "/{role_id}",
    response_model=ApiResponse[dict],
    summary="Edit a role or change its active status",
)
def update_role(
    role_id: UUID, payload: RoleUpdate, db: DbSession, admin: RoleAdministrator
):
    result = role_service.update_role(db, admin.id, role_id, payload)
    return success_response("Role updated", result)


@router.delete(
    "/{role_id}",
    response_model=ApiResponse[None],
    summary="Soft-delete or deactivate a role",
)
def delete_role(role_id: UUID, db: DbSession, admin: RoleAdministrator):
    role_service.delete_role(db, admin.id, role_id)
    return success_response("Role deleted successfully")


@router.get("/{role_id}/permissions", response_model=ApiResponse[dict])
def get_role_permissions(role_id: UUID, db: DbSession, _admin: PermissionAdministrator):
    return success_response(
        "Role permissions fetched", rbac_service.get_role_permissions(db, role_id)
    )


@router.get("/{role_id}/menus", response_model=ApiResponse[dict])
def get_role_menus(role_id: UUID, db: DbSession, _admin: PermissionAdministrator):
    return success_response("Role menus fetched", rbac_service.get_role_menus(db, role_id))


@router.put("/{role_id}/menus", response_model=ApiResponse[dict])
def assign_role_menus(
    role_id: UUID, payload: MenuIds, db: DbSession, admin: PermissionAdministrator
):
    return success_response(
        "Role menus updated",
        rbac_service.replace_role_menus(db, admin, role_id, payload.menu_ids),
    )


@router.post("/{role_id}/permissions", response_model=ApiResponse[dict])
def assign_role_permissions(
    role_id: UUID,
    payload: PermissionIds,
    db: DbSession,
    admin: PermissionAdministrator,
):
    result = rbac_service.assign_role_permissions(
        db, admin, role_id, payload.permission_ids
    )
    return success_response("Permissions assigned to role", result)


@router.put("/{role_id}/permissions", response_model=ApiResponse[dict])
def replace_role_permissions(
    role_id: UUID,
    payload: ReplacePermissionIds,
    db: DbSession,
    admin: PermissionAdministrator,
):
    return success_response(
        "Role permissions updated",
        rbac_service.replace_role_permissions(db, admin, role_id, payload.permission_ids),
    )


@router.delete(
    "/{role_id}/permissions/{permission_id}", response_model=ApiResponse[dict]
)
def remove_role_permission(
    role_id: UUID,
    permission_id: UUID,
    db: DbSession,
    admin: PermissionAdministrator,
):
    return success_response(
        "Permission removed from role",
        rbac_service.remove_role_permission(db, admin, role_id, permission_id),
    )


@router.get("/{role_id}/users", response_model=ApiResponse[dict])
def list_role_users(role_id: UUID, db: DbSession, _admin: RoleAdministrator):
    return success_response("Role users fetched", rbac_service.list_role_users(db, role_id))


@router.get("/users/{user_id}", response_model=ApiResponse[dict])
def list_user_roles(user_id: UUID, db: DbSession, _admin: RoleAdministrator):
    return success_response("User roles fetched", rbac_service.list_user_roles(db, user_id))


@router.post("/users/{user_id}/assignments", response_model=ApiResponse[dict])
def assign_user_roles(
    user_id: UUID, payload: RoleIds, db: DbSession, admin: RoleAssigner
):
    result = rbac_service.assign_user_roles(db, admin, user_id, payload.role_ids)
    return success_response("Roles assigned to user", result)


@router.delete(
    "/users/{user_id}/assignments/{role_id}", response_model=ApiResponse[dict]
)
def remove_user_role(
    user_id: UUID, role_id: UUID, db: DbSession, admin: RoleAssigner
):
    result = rbac_service.remove_user_role(db, admin, user_id, role_id)
    return success_response("Role removed from user", result)



