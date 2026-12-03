"""Backfill normalized permissions for existing HRMS endpoint access.

Revision ID: 9a6c2f81d4b0
Revises: fbc93a10e662
"""

from collections.abc import Sequence
from uuid import uuid4

import sqlalchemy as sa

from alembic import context, op

revision: str = "9a6c2f81d4b0"
down_revision: str | Sequence[str] | None = "fbc93a10e662"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


PERMISSIONS = {
    # Existing stable codes are reused; no duplicate permission rows are made.
    "employees.manage": ("Manage employees", "employees", "Employee administration"),
    "employees.approve": ("Approve employee profiles", "employees", "Approve employee profiles"),
    "master_data.manage": ("Manage master data", "master-data", "Read employee administration master data"),
    "roles.manage": ("Manage roles", "roles", "Create, update, view, and deactivate application roles"),
    "roles.assign_super_admin": ("Assign Super Admin role", "roles", "Assign the Super Admin role"),
    "employees.approvals.view": ("View employee approvals", "employees", "View approval queues and details"),
    "employees.approvals.documents.view": ("View approval documents", "employees", "View sensitive employee documents during review"),
    "employees.approvals.email.retry": ("Retry approval email delivery", "employees", "Retry onboarding and approval email delivery"),
    "employees.credentials.regenerate": ("Regenerate employee credentials", "employees", "Regenerate temporary employee credentials"),
    "employees.documents.manage": ("Manage employee documents", "employees", "Replace employee identity and banking documents"),
    "employees.reject": ("Reject employee profiles", "employees", "Reject employee profiles"),
    "roles.assign": ("Assign application roles", "roles", "Assign and remove non-Super Admin roles"),
    "permissions.manage": ("Manage permissions", "permissions", "Create permission metadata and change role permission assignments"),
}

LEGACY_ADMIN_CODES = {
    "SUPER_ADMIN", "SUPERADMIN", "SUPER_ADMINISTRATOR", "SYSTEM_ADMIN", "ADMIN",
    "HR", "HR_MANAGER", "HR_ADMIN", "HR_LEAD", "HR_GENERALIST", "HR_OPERATIONS",
}
SUPER_ADMIN_CODES = {
    "SUPER_ADMIN", "SUPERADMIN", "SUPER_ADMINISTRATOR", "SYSTEM_ADMIN", "ADMIN",
}
USER_MANAGEMENT_LABELS = {
    "user management", "usermgmt", "user_management", "users", "all", "*",
}


def _current_endpoint_administrator(role_code: str, role_name: str, legacy: object) -> bool:
    code = role_code.strip().upper()
    name = role_name.strip().upper()
    if code in LEGACY_ADMIN_CODES or "HR" in name:
        return True
    if not isinstance(legacy, list):
        return False
    values = {
        item.strip().casefold().replace(" ", "_")
        for item in legacy
        if isinstance(item, str)
    }
    normalized = {value.replace("_", " ") for value in values}
    return bool(values.intersection(USER_MANAGEMENT_LABELS) or normalized.intersection(USER_MANAGEMENT_LABELS))


def _sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _upgrade_offline() -> None:
    """Emit the same idempotent permission and grant backfill as executable SQL."""
    rows = ",\n".join(
        "(" + ", ".join(_sql_literal(value) for value in (code, *metadata)) + ")"
        for code, metadata in PERMISSIONS.items()
    )
    op.execute(
        "INSERT INTO public.permissions "
        "(id, permission_code, permission_name, module_name, description) "
        "SELECT gen_random_uuid(), seed.permission_code, seed.permission_name, "
        "seed.module_name, seed.description FROM (VALUES "
        f"{rows}) AS seed(permission_code, permission_name, module_name, description) "
        "ON CONFLICT (permission_code) DO NOTHING"
    )
    role_codes = ", ".join(_sql_literal(code) for code in sorted(LEGACY_ADMIN_CODES))
    legacy_labels = ", ".join(_sql_literal(code) for code in sorted(USER_MANAGEMENT_LABELS))
    assigned = ", ".join(_sql_literal(code) for code in sorted(
        PERMISSIONS.keys() - {"roles.assign_super_admin"}
    ))
    op.execute(
        "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM public.roles WHERE "
        "role_code IN ('SUPER_ADMIN','SUPERADMIN','SUPER_ADMINISTRATOR',"
        "'SYSTEM_ADMIN','ADMIN') AND is_active AND NOT is_deleted) THEN "
        "RAISE EXCEPTION 'RBAC migration requires an active Super Admin role'; "
        "END IF; IF NOT EXISTS (SELECT 1 FROM public.permissions WHERE "
        "permission_code = 'permissions.manage') THEN RAISE EXCEPTION "
        "'RBAC migration requires permissions.manage'; END IF; END $$"
    )
    op.execute(
        "INSERT INTO public.role_permissions (id, role_id, permission_id) "
        "SELECT gen_random_uuid(), r.id, p.id FROM public.roles r "
        "JOIN public.permissions p ON p.permission_code IN (" + assigned + ") "
        "WHERE r.is_active AND NOT r.is_deleted AND ("
        "r.role_code IN (" + role_codes + ") OR upper(r.role_name) LIKE '%HR%' "
        "OR (jsonb_typeof(r.permissions) = 'array' AND EXISTS ("
        "SELECT 1 FROM jsonb_array_elements_text(r.permissions) legacy(value) "
        "WHERE lower(trim(legacy.value)) IN (" + legacy_labels + ") OR "
        "replace(lower(trim(legacy.value)), '_', ' ') IN (" + legacy_labels + ")))) "
        "AND NOT EXISTS (SELECT 1 FROM public.role_permissions rp WHERE "
        "rp.role_id = r.id AND rp.permission_id = p.id) "
        "ON CONFLICT (role_id, permission_id) DO NOTHING"
    )
    op.execute(
        "INSERT INTO public.role_permissions (id, role_id, permission_id) "
        "SELECT gen_random_uuid(), r.id, p.id FROM public.roles r "
        "JOIN public.permissions p ON p.permission_code = 'roles.assign_super_admin' "
        "WHERE r.role_code IN ('SUPER_ADMIN','SUPERADMIN','SUPER_ADMINISTRATOR',"
        "'SYSTEM_ADMIN','ADMIN') AND r.is_active AND NOT r.is_deleted "
        "AND NOT EXISTS (SELECT 1 FROM public.role_permissions rp WHERE "
        "rp.role_id = r.id AND rp.permission_id = p.id) "
        "ON CONFLICT (role_id, permission_id) DO NOTHING"
    )


def upgrade() -> None:
    if context.is_offline_mode():
        _upgrade_offline()
        return
    bind = op.get_bind()
    permissions = sa.table(
        "permissions",
        sa.column("id", sa.Uuid()),
        sa.column("permission_code", sa.String(100)),
        sa.column("permission_name", sa.String(150)),
        sa.column("module_name", sa.String(100)),
        sa.column("description", sa.Text()),
        schema="public",
    )
    roles = sa.table(
        "roles",
        sa.column("id", sa.Uuid()),
        sa.column("role_code", sa.String(50)),
        sa.column("role_name", sa.String(100)),
        sa.column("is_active", sa.Boolean()),
        sa.column("is_deleted", sa.Boolean()),
        sa.column("permissions", sa.JSON()),
        schema="public",
    )
    user_roles = sa.table(
        "role_permissions",
        sa.column("id", sa.Uuid()),
        sa.column("role_id", sa.Uuid()),
        sa.column("permission_id", sa.Uuid()),
        schema="public",
    )

    permission_ids: dict[str, object] = {
        code: permission_id
        for permission_id, code in bind.execute(
            sa.select(permissions.c.id, permissions.c.permission_code)
        ).all()
    }
    for code, (name, module, description) in PERMISSIONS.items():
        if code not in permission_ids:
            permission_id = uuid4()
            bind.execute(
                permissions.insert().values(
                    id=permission_id,
                    permission_code=code,
                    permission_name=name,
                    module_name=module,
                    description=description,
                )
            )
            permission_ids[code] = permission_id

    assigned_codes = {
        "employees.manage",
        "employees.approve",
        "master_data.manage",
        "roles.manage",
        "employees.approvals.view",
        "employees.approvals.documents.view",
        "employees.approvals.email.retry",
        "employees.credentials.regenerate",
        "employees.documents.manage",
        "employees.reject",
        "roles.assign",
        "permissions.manage",
    }
    existing_links = {
        (role_id, permission_id)
        for role_id, permission_id in bind.execute(
            sa.select(user_roles.c.role_id, user_roles.c.permission_id)
        ).all()
    }
    active_roles = bind.execute(
        sa.select(
            roles.c.id,
            roles.c.role_code,
            roles.c.role_name,
            roles.c.permissions,
        ).where(roles.c.is_active.is_(True), roles.c.is_deleted.is_(False))
    ).all()
    for role_id, role_code, role_name, legacy in active_roles:
        if not _current_endpoint_administrator(role_code, role_name, legacy):
            continue
        role_permissions = set(assigned_codes)
        if role_code.strip().upper() in SUPER_ADMIN_CODES:
            role_permissions.add("roles.assign_super_admin")
        for code in role_permissions:
            pair = (role_id, permission_ids[code])
            if pair not in existing_links:
                bind.execute(
                    user_roles.insert().values(
                        id=uuid4(), role_id=pair[0], permission_id=pair[1]
                    )
                )
                existing_links.add(pair)


def downgrade() -> None:
    raise RuntimeError(
        "This data migration is forward-only: normalized permissions may have "
        "been edited since upgrade. Keep the legacy JSON column for rollback."
    )
