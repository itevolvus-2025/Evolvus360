"""Relational dropdown data used by employee administration screens."""

from typing import Annotated
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.dependencies import require_permission_codes
from app.database.session import get_db
from app.models.hrms import User
from app.schemas.auth import ApiResponse
from app.schemas.employee import MasterDataItem, RoleItem
from app.services import employee_service
from app.utils.responses import success_response

router = APIRouter(prefix="/master-data", tags=["Employee master data"])
DbSession = Annotated[Session, Depends(get_db)]
MasterDataReader = Annotated[User, Depends(require_permission_codes("master_data.view"))]


@router.get("/departments", response_model=ApiResponse[list[MasterDataItem]])
def departments(
    db: DbSession,
    user: MasterDataReader,
):
    rows = employee_service.list_departments(db, user)
    return success_response(
        "Departments fetched successfully",
        [MasterDataItem(id=row.id, name=row.name, code=row.code) for row in rows],
    )


@router.get("/entities", response_model=ApiResponse[list[MasterDataItem]])
def entities(db: DbSession, _user: MasterDataReader):
    rows = employee_service.list_entities(db)
    return success_response(
        "Entities fetched successfully",
        [MasterDataItem(id=row.id, name=row.name, code=row.code) for row in rows],
    )


@router.get("/roles", response_model=ApiResponse[list[RoleItem]])
def roles(db: DbSession, _user: MasterDataReader):
    rows = employee_service.list_roles(db)
    return success_response(
        "Roles fetched successfully",
        [RoleItem(id=row.id, name=row.role_name, code=row.role_code) for row in rows],
    )


@router.get(
    "/reporting-managers", response_model=ApiResponse[list[MasterDataItem]]
)
def reporting_managers(db: DbSession, _user: MasterDataReader):
    rows = employee_service.list_reporting_managers(db)
    return success_response(
        "Reporting managers fetched successfully",
        [
            MasterDataItem(
                id=row.id,
                name=f"{row.first_name} {row.last_name}".strip(),
                code=row.employee_code,
            )
            for row in rows
        ],
    )
