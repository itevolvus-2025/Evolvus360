"""Permission catalog APIs, restricted to normalized permission managers."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.dependencies import require_super_admin_permission
from app.database.session import get_db
from app.models.hrms import User
from app.schemas.auth import ApiResponse
from app.schemas.rbac import PermissionCreate, PermissionUpdate
from app.services import rbac_service
from app.utils.responses import success_response

router = APIRouter(prefix="/permissions", tags=["Permissions"])
DbSession = Annotated[Session, Depends(get_db)]
PermissionAdministrator = Annotated[
    User, Depends(require_super_admin_permission("permissions.manage"))
]


@router.get("", response_model=ApiResponse[list[dict]])
def list_permissions(db: DbSession, _admin: PermissionAdministrator):
    return success_response("Permissions fetched", rbac_service.list_permissions(db))


@router.get("/menus", response_model=ApiResponse[list[dict]])
def list_menus(db: DbSession, _admin: PermissionAdministrator):
    return success_response("Menus fetched", rbac_service.list_menus(db))


@router.get("/{permission_id}", response_model=ApiResponse[dict])
def get_permission(
    permission_id: UUID, db: DbSession, _admin: PermissionAdministrator
):
    return success_response(
        "Permission fetched", rbac_service.get_permission(db, permission_id)
    )


@router.post(
    "", response_model=ApiResponse[dict], status_code=status.HTTP_201_CREATED
)
def create_permission(
    payload: PermissionCreate, db: DbSession, _admin: PermissionAdministrator
):
    return success_response(
        "Permission created",
        rbac_service.create_permission(db, payload),
        status.HTTP_201_CREATED,
    )


@router.put("/{permission_id}", response_model=ApiResponse[dict])
def update_permission(
    permission_id: UUID,
    payload: PermissionUpdate,
    db: DbSession,
    _admin: PermissionAdministrator,
):
    return success_response(
        "Permission updated",
        rbac_service.update_permission(db, permission_id, payload),
    )


@router.delete("/{permission_id}", response_model=ApiResponse[None])
def delete_permission(
    permission_id: UUID, db: DbSession, _admin: PermissionAdministrator
):
    rbac_service.delete_permission(db, permission_id)
    return success_response("Permission deleted")
