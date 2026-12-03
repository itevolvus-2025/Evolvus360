# Phase 3 backend authorization migration

## Verified live role-permission state

This matrix was read from the configured PostgreSQL database at Alembic head
`7b3f04ce89a1` on 2026-12-01. It lists active normalized grants, not JSON
labels. The live database has eight roles; `CONSULTANT` and `EMPLOYEE` have no
active normalized role-permission links. The other six roles have this common
set:

```text
departments.manage, departments.view,
designations.manage, designations.view,
employees.approvals.documents.view, employees.approvals.email.retry,
employees.approvals.view, employees.approve, employees.credentials.regenerate,
employees.documents.manage, employees.manage, employees.manage.global,
employees.organization.manage, employees.reject, employees.view,
master_data.manage, master_data.view, roles.assign, roles.manage,
user_types.manage, user_types.view
```

| Existing role | Normalized grants beyond the common set |
|---|---|
| Consultant | None |
| Employee | None |
| FINANNCE | None |
| HR | None |
| IT | None |
| Super Admin | `permissions.manage`, `roles.assign_super_admin` |
| Testing | None |
| Vendor | None |

Only Super Admin has normalized `permissions.manage`; inactive/deleted roles
and permissions are excluded during resolution. The legacy JSON values are
unchanged. The live JSON labels `User Management` on FINANNCE, HR, IT, Testing,
Super Admin, and Vendor. The prior `require_roles("HR", "SUPER_ADMIN")`
dependency explicitly treated that JSON label as a grant, so the temporary
global scope link on those same six roles preserves observed legacy access.
This is a migration bridge, not a rule that `employees.manage` implies global
scope. Department and manager scope codes are present but currently unassigned.
Self scope is separate and is not inferred from functional permissions.

## Endpoint-to-permission mapping

Routes below are the registered FastAPI operations included by
`app/api/v1/router.py`. Permission checks are performed by the shared database
dependency. Ordinary route dependencies retain the established Super Admin
bypass. Permission catalog and role-permission administration require both
Super Admin membership and explicit normalized `permissions.manage`.

| Operation | Required functional permission | Data scope |
|---|---|---|
| `POST /users`; `POST /users/{user_id}/invite`; `POST /users/{user_id}/invite/retry`; `PUT /users/{user_id}`; `POST /users/{user_id}/deactivate` | `employees.manage` | Global, department, or manager scope is checked separately on affected employee records. New employee placement must be in actor department, be a direct report, or have explicit global scope. |
| `GET /users`; `GET /users/{user_id}` | `employees.view` | Employee list predicates intersect client filters with authorized scope. Details reject out-of-scope records. |
| `PUT /users/{user_id}/documents` | `employees.documents.manage` | Target employee must be in authorized scope. |
| `POST /users/{user_id}/approve`; `POST /approvals/employees/{employee_id}/approve` | `employees.approve` | Target employee must be in authorized scope. |
| `GET /approvals/employees`; `GET /approvals/employees/{employee_id}` | `employees.approvals.view` | Queue is scoped in SQL; detail checks the employee or linked user ID. |
| `GET /approvals/employees/{employee_id}/documents/{document_id}` | `employees.approvals.documents.view` | Target employee must be in authorized scope. |
| `POST /approvals/employees/{employee_id}/reject` | `employees.reject` | Target employee must be in authorized scope. |
| `POST /approvals/employees/{employee_id}/emails/{event}/retry` | `employees.approvals.email.retry` | Target employee must be in authorized scope. |
| `POST /approvals/employees/{employee_id}/credentials/regenerate` | `employees.credentials.regenerate` | Target employee must be in authorized scope. |
| `GET /master-data/departments`, `/master-data/entities`, `/master-data/roles`, `GET /entities` | `master_data.view` | Application master data; no employee record scope. |
| `GET /departments`, `GET /departments/{department_id}` | `departments.view` | Department master data. |
| `POST /departments`, `PUT /departments/{department_id}`, `DELETE /departments/{department_id}` | `departments.manage` | Department master data. |
| `GET /departments/{department_id}/employees` | `employees.view` | Employee scope is intersected with requested department. |
| `GET /designations`, `GET /designations/{designation_id}` | `designations.view` | Designation master data. |
| `POST /designations`, `PUT /designations/{designation_id}`, `DELETE /designations/{designation_id}` | `designations.manage` | Designation master data. |
| `GET /user-types` | `user_types.view` | User-type master data. |
| `POST /user-types`, `PUT /user-types/{user_type_id}`, `DELETE /user-types/{user_type_id}`, `PUT /users/{user_id}/user-type` | `user_types.manage` | User-type master data and assignment. |
| `GET /employees/{employee_id}/organization`, `GET /employees/{employee_id}/manager`, `GET /employees/{manager_id}/direct-reports` | `employees.view` | Subject and returned employee records are constrained by employee scope. |
| `PUT /employees/{employee_id}/organization` | `employees.organization.manage` | Subject must be in authorized employee scope; department changes are separately checked. |
| Role CRUD under `/roles` excluding permission and assignment subroutes | `roles.manage` | Global role administration. Legacy JSON edits additionally require explicit Super Admin `permissions.manage`. |
| `GET /roles/{role_id}/permissions`, `POST /roles/{role_id}/permissions`, `DELETE /roles/{role_id}/permissions/{permission_id}` | `permissions.manage` plus Super Admin role | Global permission administration. |
| `/permissions` catalog GET/POST/PUT/DELETE | `permissions.manage` plus Super Admin role | Global permission administration. |
| `GET /roles/{role_id}/users`, `GET /roles/users/{user_id}` | `roles.manage` | Global role administration. |
| `POST /roles/users/{user_id}/assignments`, `DELETE /roles/users/{user_id}/assignments/{role_id}` | `roles.assign` | Global role assignment; Super Admin changes additionally require `roles.assign_super_admin`. |

Login, refresh, `/auth/me`, password recovery/change, invitation validation,
onboarding draft/submission, and health behavior keep their existing
authentication or token contracts. This backend revision registers no Project,
Leave, Attendance, Payroll, or other project-workflow API routers; their JSON
labels were not converted into grants.

## Runtime and compatibility behavior

- Effective permissions use one distinct SQL query joining `user_roles`,
  `roles`, `role_permissions`, and `permissions`; grants union across active
  roles. No process cache is used, so revocations apply on the next request.
- Inactive or soft-deleted roles and permissions do not grant access.
- Functional permissions and employee data scopes are independent checks.
  Client-supplied employee and department filters only narrow the already
  scoped query.
- The employee reporting graph uses a recursive `UNION` query for manager
  scope. Hierarchy writers lock employee rows in stable ID order before
  changing a reporting edge, then validate active-manager status, self-links,
  and cycles in the same transaction.
- Legacy JSON permission arrays and the ordinary Super Admin bypass remain.
  Migrated routes now use normalized permissions, not JSON labels; JSON stays
  available for auth-response compatibility and reviewed rollback.
- Scope codes currently unassigned in the configured database are
  `employees.view.department`, `employees.view.manager`,
  `employees.manage.department`, and `employees.manage.manager`.

## Rollback and verification

No Phase 3 endpoint change adds a database schema requirement. The applied
permission lifecycle/scope migration is additive and forward-only. Roll back
application code while retaining the additive schema and permission data. Any
grant correction must be a separate reviewed migration; do not replay the
pre-change snapshot over grants created later. No Angular files were changed.

The focused RBAC, model, scope, and approval workflow tests pass. The broad
legacy suite still has unrelated existing failures in password-recovery test
stubs/contracts, two onboarding validation expectations, and three role tests;
these are recorded separately and were not changed as part of this endpoint
migration.
