# Evolvus360 HRMS – Leave Management Handover & Audit

**Audit Date**: 2026-12-08  
**Mode**: Read-only repository & database audit (no code, schema, or data modified)

---

## 1. Verified Architecture

- **Backend**: FastAPI (`backend/app/main.py`, `backend/app/api/v1/router.py`), Python, SQLAlchemy ORM, Alembic migrations, PostgreSQL (`psycopg`).
- **Frontend**: Angular 21 (`frontend/`), standalone components + signals, Vitest (`ng test`).
- **Authentication & RBAC**: Existing JWT + normalized DB-driven RBAC (`users`, `roles`, `permissions`, `user_roles`, `role_permissions`). No Keycloak or external auth.
- **Email Notifications**: Independent `email-service/` consuming from `email_dispatch_outbox`.
- **Scheduler**: `backend/app/services/leave_scheduler.py` (PostgreSQL-coordinated hourly/periodic jobs for expiry, accrual, year-end).

---

## 2. Verified Completed Work

### Backend
- **Models (`backend/app/models/leave.py`)**: `LeavePolicy`, `LeaveBalance`, `LeaveApplication`, `LeaveTransaction`, `LeaveWorkflowLevel`, `LeaveStatusHistory`, `WfhApplication`, `WfhStatusHistory`, `WfhAttendance`.
- **Migrations**:
  - `1f0a7c9d2e31_leave_management.py` (core leave tables)
  - `2a4c6e8f0b12_wfh_and_leave_half_day.py` (WFH tables + half-day support)
  - **Live DB `alembic_version`**: `2a4c6e8f0b12` (single head, both migrations applied).
- **APIs (`backend/app/api/v1/endpoints/leave.py`)**:
  - Employee: `GET /policies`, `GET /summary`, `GET /holidays`, `GET /balances`, `POST /applications`, `GET /applications`, `POST /applications/{id}/cancel`
  - Manager: `GET /approvals`, `POST /applications/{id}/approve`, `POST /applications/{id}/reject`
  - WFH: `POST /wfh/applications`, `GET /wfh/applications`, `GET /wfh/approvals`, `POST /wfh/applications/{id}/cancel`, `POST /wfh/applications/{id}/approve`, `POST /wfh/applications/{id}/reject`, `GET /admin/wfh/applications`, `GET /admin/wfh/attendance`, `GET /admin/wfh/reports/export`
  - HR/Admin: `GET /admin/policies`, `POST /policies`, `PUT /policies/{id}`, `POST /policies/{id}/publish`, `POST /policies/{id}/versions`, `POST /policies/{id}/archive`, `GET/POST/PUT/DELETE /workflow-levels`, `GET /admin/summary`, `GET /admin/applications`, `GET /admin/balances`, `GET /admin/transactions`, `GET /admin/reports`, `GET /admin/reports/export`, `POST /adjustments`, `POST /jobs/expire-overdue`, `POST /jobs/accrue`, `POST /jobs/year-end`.

### Frontend (`frontend/src/app/features/leave/`)
- `leave.routes.ts`, `data-access/leave.service.ts` (+ `leave.service.spec.ts`), `pages/leave/`, `pages/leave-apply/`, `pages/leave-request/`, `pages/leave-admin/` (+ `leave-admin.component.spec.ts`).
- `employee-attendance/` updated for WFH attendance display.

---

## 3. Test & Verification Inventory

- **Backend (`test_leave_management.py`, `test_database_migrations.py`, `test_hrms_models.py`)**: **54 passed, 1 failed**.
  - Only failure: `test_database_migrations.py::test_alembic_offline_upgrade_uses_environment_database_url` fails in `a1b2c3d4e5f6_add_session_management_permission_to_roles.py:32` (`AttributeError: 'NoneType' object has no attribute 'fetchall'`) during offline SQL generation.
- **Frontend TypeScript (`npx tsc --noEmit`)**: **Passed** (0 errors).
- **Frontend Unit Tests (`ng test --watch=false`)**: **15 passed** (`leave.service.spec.ts`: 9, `leave-admin.component.spec.ts`: 6).

---

## 4. Known Bugs, Risks & Pending Work

1. **Offline Migration Failure**: `a1b2c3d4e5f6_add_session_management_permission_to_roles.py:32` calls `.fetchall()` without checking `context.is_offline_mode()`, breaking `alembic upgrade head --sql`.
2. **Uncommitted Working Tree**: 22 modified files and 11 untracked files/directories in `git status -s` are uncommitted.
3. **Management Policy Decisions Still Required**:
   - WFH eligibility rules & quotas/limits.
   - Whether advance WFH approval is mandatory.
   - Half-day/full-day WFH attendance hour/status treatment.
   - Holiday & weekly-off behavior for WFH.

---

## 5. Test Commands

- **Backend Leave/Model/Migration**: `cd backend; .\.venv\Scripts\python.exe -m pytest app/tests/test_leave_management.py app/tests/test_database_migrations.py app/tests/test_hrms_models.py -q --tb=short`
- **Frontend Typecheck**: `cd frontend; npx tsc --noEmit`
- **Frontend Tests**: `cd frontend; npm test -- --watch=false`
