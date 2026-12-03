# HRMS User, Role, Permission, and Organizational Hierarchy Analysis

**Project:** Evolvus 360  
**Assessment date:** 27 November 2026  
**Scope:** Read-only review of backend SQLAlchemy models, Alembic history, API schemas/routes, repositories, and services. No code or database changes were made.

## 1. Executive summary

The project has a usable identity and role foundation: `users`, `roles`, `permissions`, `user_roles`, and `role_permissions` are represented in the backend model and migration history. Users can be assigned multiple roles, and employee records link to users, departments, and entities. Employee profile and onboarding data are also normalized into related tables.

The current implementation does not yet meet the requested separation of concepts end to end:

- **User type:** There is no user type table or user type foreign key. `auth_service.py` seeds `EMPLOYEE` and `CONSULTANT` as roles, conflating account category with application access. The employee creation endpoint currently creates an employee account; consultant/vendor workflow was not verified.
- **Designation:** Stored as free text in `employee_employment_details.designation`; no designation master table or FK exists.
- **Application role:** Present as `roles`, with many-to-many assignment through `user_roles`.
- **Permissions:** Both normalized permission tables and a JSON role permission array exist. The authorization dependency and role service use the JSON array; the `role_permissions` relation is not used in those paths. This is duplicate responsibility and means the normalized relationship is not currently authoritative for permission checks.
- **Organization:** Department membership is represented. Employee-to-manager reporting, department parent hierarchy, team membership, and organizational access scope are not represented in the inspected model/schema/API.

The latest migrations in the repository show multiple schema transitions and restorations. The analysis below describes the current checked-in model and migration endpoint as inferable from source. A live database connection/schema dump was not available, so the deployed database's actual Alembic revision and physical schema could not be independently verified.

## 2. Evidence and interpretation

Main sources reviewed:

- `backend/app/models/hrms.py` and `backend/app/models/__init__.py`. The inspected table classes are defined in `hrms.py`; `__init__.py` imports them so Alembic metadata includes the models. Files named `user.py`, `role.py`, `permission.py`, `organization.py`, and `employee.py` are present but do not define additional ORM table classes in the inspected contents.
- `backend/alembic/versions/`, including the initial schema, master-data conversion, relational schema restoration, role permission JSON migration, role-menu migration, and subsequent schema adjustments.
- `backend/app/core/dependencies.py`, `backend/app/services/auth_service.py`, `backend/app/services/role_service.py`, employee services, API endpoints, and request schemas.

Do not infer additional tables from the model filenames alone: the ORM table definitions inspected resolve to `hrms.py`.

## 3. Existing table inventory

Only tables relevant to user/account, employee, role, permission, department, entity, and menu-based UAM are included. “Existing” means represented by current ORM and/or migration history; deployed presence is unverified.

| Sr. No. | Existing Table Name | Purpose | Related Concept | Existing Relationships | Status |
|---:|---|---|---|---|---|
| 1 | `users` | Login identity, account state, credentials, contact name | User and Employee Details | Referenced by `employee_employment_details.user_id`; one-to-many to `user_roles`; referenced for audit/approval/upload actors | Reuse. No user type FK. |
| 2 | `employee_employment_details` | Employee employment, onboarding, status, organization placement | User and Employee Details; Organizational Hierarchy | Optional unique `user_id` FK to `users`; optional `department_id` and `entity_id` FKs; actor FKs to users | Reuse; add designation FK and reporting relation; see modifications. |
| 3 | `departments` | Department master | Organizational Hierarchy | One department to many employee employment records | Reuse. No parent department or manager relation. |
| 4 | `entities` | Organization/entity master used for employee grouping and employee-code prefix | Organizational Hierarchy | One entity to many employee employment records | Reuse if it remains a business grouping; semantics are entity/company-like, not department hierarchy. |
| 5 | `roles` | Named application role with active/system/deletion state and audit actors | Application Roles | Many-to-many to users through `user_roles`; many-to-many to permissions through `role_permissions`; has JSON `permissions` too | Reuse; make one permission representation authoritative. |
| 6 | `permissions` | Permission catalog (`permission_code`, name, module, description) | Permissions | Many-to-many to roles through `role_permissions` | Reuse. Confirm catalog population and code stability. |
| 7 | `user_roles` | Assigns one or more roles to a user | Mapping Tables | FK to `users` and `roles`; unique `(user_id, role_id)` | Reuse as user-role mapping. |
| 8 | `role_permissions` | Maps roles to permission catalog entries | Mapping Tables | FK to `roles` and `permissions`; unique `(role_id, permission_id)` | Reuse as canonical role-permission mapping once authorization is switched to it. |
| 9 | `menus` | Navigation/menu catalog | Application UAM support | Many-to-many to roles through `role_menus` | Existing by migration, but no ORM model was found in the inspected model file. Distinct from permissions. |
| 10 | `role_menus` | Maps roles to visible menu entries | Mapping Tables | FK to `roles` and `menus`; unique `(role_id, menu_id)` | Existing by migration, but not part of the inspected model/service permission enforcement. Keep its purpose distinct from permissions. |
| 11 | `employee_personal_details` | Personal/compliance data extension | User and Employee Details | One-to-one via unique FK `employee_id` | Reuse; unrelated to access design. |
| 12 | `employee_contact_details` | Contact and emergency contact extension | User and Employee Details | One-to-one via unique FK `employee_id` | Reuse; unrelated to access design. |
| 13 | `employee_bank_details` | Bank details extension | User and Employee Details | One-to-one via unique FK `employee_id` | Reuse; unrelated to access design. |
| 14 | `employee_documents` | Employee document metadata and storage references | User and Employee Details | Many documents to one employee; optional uploader/verifier FKs to users | Reuse; unrelated to access design. |
| 15 | `employee_skills_and_interests` | Skills and interests extension | User and Employee Details | One-to-one via unique FK `employee_id` | Reuse; unrelated to access design. |
| 16 | `onboarding_invitations` | Employee invitation and onboarding token state | User and Employee Details | One-to-one to employee through unique FK `employee_id` | Reuse; unrelated to access design. |
| 17 | `employee_approval_decisions` | Append-only employee profile approval history | User and Employee Details | Many decisions to employee; actor FK to user | Reuse; unrelated to hierarchy. |

Authentication support tables (`refresh_token_sessions`, `password_reset_tokens`) and `email_dispatch_outbox` exist but are operational security/delivery tables, not part of the requested core architecture, so are excluded from the inventory above.

## 4. Current relationships and implementation findings

| Relationship | Current state | Cardinality and evidence |
|---|---|---|
| User Type → Users | Missing as a distinct relationship | No `user_types` table or `users.user_type_id` is present in inspected ORM definitions. `SYSTEM_ROLES` seeds `EMPLOYEE` and `CONSULTANT` roles instead. |
| User → Employee Details | Present | `employee_employment_details.user_id` is nullable and unique: each employee record maps to zero/one user; a user maps to zero/one employee record. A user can exist without an employee record (e.g. super admin). |
| Employee → Designation | Partially represented as text | `employee_employment_details.designation` is a required string. No normalized designation table/FK. |
| User → Application Roles | Present | Many-to-many through `user_roles`; unique `(user_id, role_id)`. Role assignment uses one row per assignment. |
| Application Role → Permissions | Present in schema, inconsistent in runtime | `role_permissions` gives many-to-many. Separately, `roles.permissions` JSON stores permission strings. `require_permissions`, `_permission_codes`, role CRUD, and login payload read the JSON. `RolePermission` relations are declared but the reviewed authorization code does not use them. |
| Employee → Organizational Hierarchy | Partial | Employee references a department and entity. No employee-to-team, parent department, or hierarchy node is modeled. |
| Employee → Reporting Manager | Missing | No manager FK or reporting table/relationship found in `EmployeeEmploymentDetails`. |
| Department → Employees | Present | `employee_employment_details.department_id` is nullable FK to `departments.id`; one department has many employee records. `department_name` duplicates department label for snapshot/legacy compatibility. |
| Organizational access scope | Missing | No role/user/team scope assignment or policy table is present. `require_roles` and `require_permissions` gate by identity/permission only; they do not filter employee records to a reporting tree/team. |

### Authorization path today

The application loads current role assignments from the database during authentication and does not treat JWT role claims as authoritative. Active, non-deleted role codes drive `require_roles`; permission strings are collected from `roles.permissions` JSON by `require_permissions` and included in login payloads. This is useful existing UAM functionality to preserve, but it currently bypasses the relational `permissions` and `role_permissions` catalog/mapping. Some endpoints gate access through role code checks instead of individual permission checks. Therefore, having normalized mapping tables in schema does not by itself mean all application authorization uses them.

### Migration history note

Alembic history shows a conversion of roles/permissions/departments/entities into a generic `master_data` representation, followed by migration(s) restoring relational tables. The restore migration explicitly restores `roles`, `permissions`, departments/entities, and re-points foreign keys. `f731c2d89a04` adds `roles.permissions` JSONB, while `c61d82f0a4b1` adds `menus` and `role_menus`. Later migrations remove company/tenant fields. This history makes the repository migration head important when reviewing a deployed database. The current model declares `roles`, `permissions`, `user_roles`, `role_permissions`, `departments`, and `entities` as separate tables, consistent with the restored design.

## 5. Tables that need modification

| Existing Table | Current Structure | Required Modification | Reason |
|---|---|---|---|
| `users` | Identity and credentials; no category/type FK | Add nullable `user_type_id` FK to a proposed `user_types` table, migrate/backfill intentionally, then enforce requiredness only if business rules require it | Separate account category (Employee, Consultant, Vendor) from application role. Nullable migration first avoids breaking non-employee administrators and existing accounts. |
| `employee_employment_details` | Department/entity FKs; designation text; no manager relation | Replace or phase out free-text designation in favor of `designation_id` FK; add nullable self-FK `reporting_manager_employee_id` to this table (or equivalent manager employee FK) | Normalize professional designation and represent employee reporting. Self-reference is simplest for a single direct manager. Preserve text during backfill/cutover. |
| `roles` | Role metadata plus JSON `permissions` | Treat `role_permissions` as the authoritative relation and deprecate JSON only after data comparison, migration, and application cutover; alternatively, retain JSON only as a documented cache/compatibility field | Avoid two permission sources drifting. Current runtime still reads JSON. Preserve compatibility during transition. |
| `departments` | Flat department master with employees | Reuse unchanged if hierarchy means direct department membership and employee reporting. Add `parent_department_id` self-FK only if department/subdepartment hierarchy is a confirmed requirement | Current schema meets department-to-employee membership but not nested department structure. Avoid adding unused hierarchy columns. |
| `user_roles` | User-role join table; role assignment only | Reuse unchanged for role assignment. Add assignment metadata (e.g. effective dates/assigner constraints) only if required by policy | It already supports one or many roles per user. |
| `role_permissions` | Normalized role-permission join table | Reuse unchanged; update authorization/service read/write paths to use it and seed/validate permission IDs | Existing schema provides the desired relationship; runtime currently ignores it. |
| `menus`, `role_menus` | Role-to-navigation mapping (migration only in inspected model) | Keep separate and clarify that menu visibility is not an authorization permission; add ORM/service support only if this feature is currently used | Avoid treating navigation assignment as access control. |

`department_name` (and `entity_name`) duplicates a master label. These may remain as historical snapshots, but live filtering/updates should use the FK. Their purpose and synchronization policy should be documented; avoid a broad rewrite solely to remove snapshots.

## 6. Genuinely missing tables

| Proposed Table Name | Purpose | Important Columns | Foreign Key Relationships | Reason for Creation |
|---|---|---|---|---|
| `user_types` | Controlled account category, e.g. Employee, Consultant, Vendor | `id` PK, `type_code` unique, `type_name`, `description`, `is_active`, timestamps | Referenced by `users.user_type_id` | No distinct type/category catalog exists. Existing seeded `EMPLOYEE` and `CONSULTANT` application roles overlap this concept but should not be silently repurposed. |
| `designations` | Controlled professional position/title catalog | `id` PK, `designation_code` unique, `designation_name`, optional description/active state, timestamps | Referenced by `employee_employment_details.designation_id` | Designation is currently unvalidated free text. Normalize only if designation is intended to be administered as a master list as required. |

No new role, permission, user-role, role-permission, department, or reporting table is necessary for the base requirement: existing tables can support those concerns. A self-FK on employee employment details is enough for one direct manager per employee. If the business later requires multiple simultaneous reporting lines, effective-dated history, matrix management, or reporting relationships not constrained to employees, introduce a separate reporting relationship table then. If “assigned team” is an authorization scope independent of manager/subtree, define that requirement first; a separate team/team membership or role-scope mapping is not justified by the inspected implementation alone.

## 7. Recommended mapping architecture

```text
user_types 1 ───< users 1 ─── 0..1 employee_employment_details
                         │                    │
                         │                    ├──> 0..1 departments
                         │                    ├──> 0..1 entities
                         │                    ├──> 0..1 designations (proposed)
                         │                    └──> 0..1 reporting manager employee (self-FK, proposed)
                         │
                         └──< user_roles >── roles
                                              │
                                              ├──< role_permissions >── permissions
                                              └──< role_menus >──────── menus
```

Recommended cardinality/details:

1. **User type → users:** one type to many users; each categorized user has one type. Allow `users.user_type_id` to be null during migration and for explicitly supported non-person/service accounts if any are identified.
2. **User → employee details:** one-to-zero-or-one in current implementation. Keep this because privileged/non-employee accounts may not have employee data.
3. **Employee → designation:** one designation to many employees; each employee should have one designation if designation is mandatory. Store designation FK on employee details.
4. **User → application roles:** many-to-many through existing `user_roles`; preserve multiple-role capability.
5. **Application role → permissions:** many-to-many through existing `role_permissions`; use permission catalog IDs as canonical grants. Consolidate role writes, reads, seeds, and checks around this relationship.
6. **Employee → organizational hierarchy:** employee has one department and one entity at a time in the present shape; department/entity each relate to many employees. “Hierarchy” is not complete until reporting manager is represented.
7. **Employee → reporting manager:** zero-or-one direct manager per employee, with one manager to many direct reports, via nullable self-FK to employee details. Validate no self-management and no cycles in service/database policy.
8. **Department → employees:** one-to-many via current `department_id`. An employee's department is currently optional at schema level, despite creation requiring a department; decide whether import/admin paths justify nullable rows before changing nullability.

### Permission and record access decision

Permission answers **what action** can be performed. Organizational scope answers **which records** the action applies to. The current app has no scope implementation. A future employee list/detail query should combine permission authorization with a separately defined scope policy (e.g. self, direct reports, full department, assigned team, all employees). For a reporting-tree policy, traverse the manager relationship and apply that allowed employee ID set in the data query; do not infer scope from a designation or role name. The user request's “Assigned Team” requires an explicit team definition or manager-subtree rule before it can be enforced.

## 8. Proposed ER diagram

Legend: `Existing` means present in ORM and/or migrations; `Proposed` means recommended addition/column. Current tables and proposed changes are shown together.

```mermaid
erDiagram
    USER_TYPES ||--o{ USERS : categorizes
    USERS ||--o| EMPLOYEE_EMPLOYMENT_DETAILS : profile
    DEPARTMENTS o|--o{ EMPLOYEE_EMPLOYMENT_DETAILS : department_membership
    ENTITIES o|--o{ EMPLOYEE_EMPLOYMENT_DETAILS : entity_membership
    DESIGNATIONS ||--o{ EMPLOYEE_EMPLOYMENT_DETAILS : professional_title
    EMPLOYEE_EMPLOYMENT_DETAILS o|--o{ EMPLOYEE_EMPLOYMENT_DETAILS : manages
    USERS ||--o{ USER_ROLES : has_assignments
    ROLES ||--o{ USER_ROLES : assigned_role
    ROLES ||--o{ ROLE_PERMISSIONS : grants
    PERMISSIONS ||--o{ ROLE_PERMISSIONS : granted_permission
    ROLES ||--o{ ROLE_MENUS : menu_assignments
    MENUS ||--o{ ROLE_MENUS : visible_menu

    USER_TYPES {
        uuid id PK "Proposed"
        string type_code UK "Proposed"
        string type_name "Proposed"
    }
    USERS {
        uuid id PK "Existing"
        uuid user_type_id FK "Proposed"
        string email "Existing"
        string account_status "Existing"
    }
    EMPLOYEE_EMPLOYMENT_DETAILS {
        uuid id PK "Existing"
        uuid user_id FK "Existing, unique nullable"
        uuid department_id FK "Existing nullable"
        uuid entity_id FK "Existing nullable"
        uuid designation_id FK "Proposed"
        uuid reporting_manager_employee_id FK "Proposed nullable self-reference"
        string designation "Existing legacy text"
    }
    DEPARTMENTS {
        uuid id PK "Existing"
        string code "Existing"
        string name "Existing"
    }
    ENTITIES {
        uuid id PK "Existing"
        string code "Existing"
        string name "Existing"
    }
    DESIGNATIONS {
        uuid id PK "Proposed"
        string designation_code UK "Proposed"
        string designation_name "Proposed"
    }
    USER_ROLES {
        uuid id PK "Existing"
        uuid user_id FK "Existing"
        uuid role_id FK "Existing"
    }
    ROLES {
        uuid id PK "Existing"
        string role_code UK "Existing"
        string role_name "Existing"
        json permissions "Existing; transition/deprecate"
    }
    ROLE_PERMISSIONS {
        uuid id PK "Existing"
        uuid role_id FK "Existing"
        uuid permission_id FK "Existing"
    }
    PERMISSIONS {
        uuid id PK "Existing"
        string permission_code UK "Existing"
        string permission_name "Existing"
        string module_name "Existing"
    }
    MENUS {
        uuid id PK "Migration-existing"
        string menu_name "Migration-existing"
    }
    ROLE_MENUS {
        uuid id PK "Migration-existing"
        uuid role_id FK "Migration-existing"
        uuid menu_id FK "Migration-existing"
    }
```

The ER diagram omits employee profile extension tables and security token tables to keep the requested architecture readable. They remain part of the existing application and are not proposed for removal.

## 9. Example: Rahul

Assume Rahul is a Development Team Lead, reports to the Department Manager, and has a team-level employee scope.

1. Create/find a `user_types` row such as `EMPLOYEE`; set Rahul's `users.user_type_id` to it.
2. Create Rahul's `users` account and one `employee_employment_details` row linked through its unique `user_id`.
3. Set employee `department_id` to Development and `designation_id` to Team Lead. Set `reporting_manager_employee_id` to the Department Manager's employee record.
4. Assign one or more application roles through `user_roles`; for example, `TEAM_LEAD` or a narrower `TIMESHEET_APPROVER` role. Do not derive role from the Team Lead designation.
5. Grant `EMPLOYEE_VIEW`, `LEAVE_APPROVE`, and `TIMESHEET_APPROVE` to the applicable role(s) through `role_permissions` referencing catalog rows in `permissions`.
6. Resolve Rahul's effective permissions as the union of active permissions granted through his active roles. Apply a separate scope policy when executing employee queries. If “Assigned Team” means all descendants of Rahul in the manager tree, filter to Rahul plus approved descendants. If it means an independently curated group, the project needs a confirmed team membership concept before implementing this behavior.

At present, step 1 is unsupported; step 3 only supports department and free-text designation; step 4 works through `user_roles`; step 5's relationship exists but the current authorization path reads the JSON role array; and step 6's record scope is not implemented. These are the actual gaps, not merely schema naming differences.

## 10. Management gap analysis

| Area | Existing Implementation | Required Changes | Action |
|---|---|---|---|
| User Types | No user type catalog/FK; `EMPLOYEE` and `CONSULTANT` currently seeded as roles | Add category catalog and link users; audit system/consultant/vendor account rules | Create `user_types`; phased FK/backfill; keep type distinct from role. |
| Designations | Employee free-text `designation` | Controlled designation master and employee FK | Create `designations`; map existing text values before making FK mandatory. |
| Application Roles | `roles` plus `user_roles`; multiple roles supported | Retain; review role codes and avoid using role as user category | Reuse as-is for basic assignments. |
| Permissions | `permissions` and `role_permissions` exist, plus parallel `roles.permissions` JSON | Pick one canonical source; relational schema is the clearer target, migrate runtime and seed paths safely | Reuse catalog/join tables; phase out JSON only after compatibility/data reconciliation. |
| Organizational Hierarchy | Department/entity membership exists; no manager/reporting/team scope | Add direct manager FK; decide whether team scope means manager subtree or explicit team; secure list/detail queries by scope | Modify employee table; do not add a generic hierarchy framework without business need. |
| Mapping Tables | `user_roles`, `role_permissions`, migration-only `role_menus` | Keep separate responsibilities; ensure role-permission mapping is read/write authoritative | Reuse existing maps; menu mapping remains for navigation only. |

### What exists and can be reused

- `users`, `roles`, `permissions`, `user_roles`, and `role_permissions` cover identity, role assignment, permission catalog, and the desired mapping shape.
- `employee_employment_details`, `departments`, and `entities` cover employee records and current organizational membership.
- Employee personal/contact/bank/document/skills/onboarding tables can remain unchanged for this architecture task.
- `menus` and `role_menus` support navigation configuration, distinct from permission grants.

### What needs modification or creation

- Create `user_types` and `designations` only to represent the distinct requirements currently absent.
- Add `users.user_type_id`, `employee_employment_details.designation_id`, and `employee_employment_details.reporting_manager_employee_id` through a phased, backfill-aware change.
- Reconcile JSON role permissions with `role_permissions`; migrate code and data before retiring any compatibility field.
- Enforce record-level scope in query/service paths after stakeholders define the scope semantics.

### Duplicate or overlapping responsibilities

- `roles.permissions` JSON overlaps `permissions` + `role_permissions`; this is the most significant UAM duplication.
- `EMPLOYEE`/`CONSULTANT` role seeds overlap user type semantics. Existing data and usage must be assessed before separating them; do not delete these roles or assignments as a cleanup shortcut.
- `department_name` and `entity_name` duplicate labels available through master FKs, likely useful as snapshots/legacy values. Establish source-of-truth behavior.
- `role_menus` expresses navigation visibility and must not be treated as permission enforcement.

### Recommended implementation sequence

1. Confirm deployed Alembic revision and inspect deployed schema/data; capture counts and existing role JSON vs `role_permissions` differences.
2. Decide user type codes, whether non-employee user accounts are supported, and designation governance. Map existing role seeds to account types without changing current access assignments.
3. Add user type/designation catalogs and nullable FKs; backfill using reviewed mappings, retaining current text and role assignments during transition.
4. Add and backfill direct manager links; define cycle validation, termination/reassignment behavior, and whether department managers can report across departments.
5. Reconcile permission strings to `permissions.permission_code`; seed any missing catalog rows and populate/verify `role_permissions` while retaining legacy JSON for compatibility.
6. Change role administration, login permission response, dependencies, and endpoint authorization to use the canonical relational grants. Preserve super-admin behavior and existing endpoints during the cutover.
7. Define record scope and apply it consistently to employee list, detail, export, and mutation queries; verify that permission to act and scope to target are both checked.
8. After verified migration and rollout, consider making appropriate FKs required and deprecating the JSON array. Remove or alter legacy fields only in a later, separately reviewed migration.

## 11. Verification limits

- No production/development database connection or schema introspection was used. Physical deployed tables, constraints, nullability, row counts, and current migration revision are **not verified**.
- Migration history contains corrective and restoration migrations, so confirm Alembic head in each environment before implementation.
- The static repository review found no separate department hierarchy or manager/team-scope implementation in the inspected backend models, API schemas, or service authorization path. Frontend mock data may show organization concepts without corresponding backend persistence; this was not treated as database implementation.
- User type distinctions for vendor/consultant are examples in the request. The reviewed backend seeds employee/consultant role codes but does not establish complete consultant/vendor lifecycle requirements. Confirm account categories before populating a catalog.

