# Phase 1 RBAC Foundation

## Permission mapping from registered FastAPI operations

This mapping is based on routers currently included by `app/api/v1/router.py`.
Leave, Attendance, Project, Payroll, and similar frontend features do not have
registered HRMS API routers in this backend revision, so their legacy JSON
labels are retained but are not converted into new backend permission grants.

| Registered operation | Normalized permission |
|---|---|
| `POST /users`; invite and retry invite; list and detail users; update and deactivate user | `employees.manage` (existing) |
| `PUT /users/{user_id}/documents` | `employees.documents.manage` (new; sensitive employee documents) |
| `POST /users/{user_id}/approve`; `POST /approvals/employees/{employee_id}/approve` | `employees.approve` (existing) |
| `GET /approvals/employees`; `GET /approvals/employees/{employee_id}` | `employees.approvals.view` (new) |
| `GET /approvals/employees/{employee_id}/documents/{document_id}` | `employees.approvals.documents.view` (new; sensitive records) |
| `POST /approvals/employees/{employee_id}/reject` | `employees.reject` (new) |
| `POST /approvals/employees/{employee_id}/emails/{event}/retry` | `employees.approvals.email.retry` (new; operational action) |
| `POST /approvals/employees/{employee_id}/credentials/regenerate` | `employees.credentials.regenerate` (new; credential-sensitive) |
| `GET /master-data/departments`, `/master-data/entities`, `/master-data/roles`, and `GET /entities` | `master_data.manage` (existing) |
| Existing role list/create/read/update/soft-delete operations under `/roles` | `roles.manage` (existing) |
| `GET /permissions`, permission metadata create/read/update/delete, and role-permission list/add/remove | `permissions.manage` (new) |
| List, add, or remove a user’s role assignments | `roles.assign` (new) |
| Assign a role whose code identifies Super Admin | `roles.assign_super_admin` (existing; sensitive, Super Admin-only grant) |

The existing `employees.manage` permission is broad and is reused for the
currently unified employee-administration endpoints rather than creating
equivalent view/create/edit/delete records. Sensitive document and credential
operations have separate codes. Self-onboarding routes continue to use their
existing bearer-token or single-use invitation authentication, not these admin
permissions.

## Existing access preserved by the data migration

The legacy `require_roles("HR", "SUPER_ADMIN")` dependency also grants access
to any assigned active role whose JSON permissions contain `User Management`
(or its existing aliases). The live database has this label on FINANNCE, HR,
IT, Super Admin, Testing, and Vendor. All six therefore receive the normalized
permissions needed to preserve access to the existing shared admin gates.
Consultant and Employee do not receive these admin grants. Their JSON values
remain unchanged and are still returned by the auth response during the
compatibility period.

This records current effective access; it does not endorse the breadth of the
legacy fallback. Tightening module or record scope belongs in the later
module-authorization phase and must be an explicit access-policy change.

The Super Admin role also receives `roles.assign_super_admin`. No other role
does. The new assignment endpoint rejects self-assignment, requires the
sensitive permission for Super Admin assignment/removal, and prevents removal
of the last active Super Admin.

## Migration behavior

Alembic revision `9a6c2f81d4b0` reuses existing permission codes and inserts
only missing catalog rows. It inserts the active role-permission links needed
by the mapping above, without changing role IDs, user IDs, user-role links, or
the `roles.permissions` JSON values. The migration is data-additive and its
downgrade intentionally fails closed because permission assignments may have
been edited after deployment; the JSON column remains available for rollback
compatibility.

## Compatibility boundaries

- New role and permission administration APIs use normalized permission
  dependencies. The current Super Admin bypass in `require_roles` remains.
- Existing endpoint gates outside role administration are not migrated in
  Phase 1; Phase 3 will move them in reviewed groups.
- `/auth/me`, login, and refresh responses union normalized codes with legacy
  JSON labels so existing Angular behavior continues to work.
- `roles.assign_super_admin` is not granted through the role assignment API
  merely because the actor can manage roles. The older employee update route
  still accepts a `role_id` as before and will need explicit target-role
  protection when that route migrates to the common permission dependency.
