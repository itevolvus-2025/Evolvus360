# Phase 3 RBAC migration record

## Pre-change state

Before changing any role-permission links in the configured development
database, all 73 existing rows were exported to
`rbac-phase3-pre-migration-role-permissions.json`. The export contains only
role IDs/codes, permission IDs/codes, link IDs, and link timestamps. It contains
no user or credential data. A production deployment must capture its own
snapshot immediately before applying the migration; this development snapshot
must not be substituted for another database's state.

## Migration effects

Revision `7b3f04ce89a1` adds `permissions.is_active` and
`permissions.is_deleted`, defaulting existing records to active and not
deleted. It adds stable employee, organization-master, and scope permission
codes only when their codes are absent. Existing permission IDs and codes are
not renamed or deleted.

The current `/users`, approval, role, master-data, and Phase 2 organization
routes use the existing `require_roles("HR", "SUPER_ADMIN")` gate. That gate
admits six roles through the live legacy `User Management` fallback. The
migration derives its temporary migration-parity set from the active roles
already linked to normalized `employees.manage`, then explicitly links
`employees.manage.global` and the organization management/read codes to that
same set. The source routes and dependency were inspected; role names alone
are not used to select this set. These global grants are temporary until each
endpoint has a reviewed data-scope policy and corresponding parity test.

`permissions.manage` remains linked only to active Super Admin roles. Its five
non-Super-Admin links are removed, not the permission record. Other existing
role-permission links and all `roles.permissions` JSON values are retained.
Department and manager scope codes are catalogued but are not assigned by this
migration. No project permission is created.

## Rollback

The revision is forward-only. Do not run its downgrade. A code rollback keeps
the additive schema and permission rows. Restoring grants requires a reviewed
corrective migration based on the pre-change snapshot and any grants made
afterward; it must not blindly replay the snapshot over newer role policy.
