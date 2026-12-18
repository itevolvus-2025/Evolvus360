"""Version one API router with the shared response contract."""

from fastapi import APIRouter

from app.api.v1.endpoints.approvals import router as approvals_router
from app.api.v1.endpoints.auth import router as auth_router
from app.api.v1.endpoints.attendance import router as attendance_router
from app.api.v1.endpoints.biometric_mapping import router as biometric_mapping_router
from app.api.v1.endpoints.entities import router as entities_router
from app.api.v1.endpoints.master_data import router as master_data_router
from app.api.v1.endpoints.onboarding import employee_router
from app.api.v1.endpoints.onboarding import router as onboarding_router
from app.api.v1.endpoints.organizations import router as organizations_router
from app.api.v1.endpoints.permissions import router as permissions_router
from app.api.v1.endpoints.projects import router as projects_router
from app.api.v1.endpoints.roles import router as roles_router
from app.api.v1.endpoints.timesheets import router as timesheets_router
from app.api.v1.endpoints.users import router as users_router
from app.api.v1.endpoints.work_sessions import router as work_sessions_router
from app.api.v1.endpoints.leave import router as leave_router
from app.api.v1.endpoints.notices import router as notices_router
from app.core.routing import ResponseContractRoute

api_router = APIRouter(route_class=ResponseContractRoute)
api_router.include_router(auth_router)
api_router.include_router(attendance_router)
api_router.include_router(biometric_mapping_router)
api_router.include_router(approvals_router)
api_router.include_router(entities_router)
api_router.include_router(master_data_router)
api_router.include_router(users_router)
api_router.include_router(onboarding_router)
api_router.include_router(employee_router)
api_router.include_router(organizations_router)
api_router.include_router(roles_router)
api_router.include_router(permissions_router)
api_router.include_router(projects_router)
api_router.include_router(timesheets_router)
api_router.include_router(work_sessions_router)
api_router.include_router(leave_router)
api_router.include_router(notices_router)
