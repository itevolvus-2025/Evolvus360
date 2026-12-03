"""Add permission lifecycle state and explicit employee scope grants.

Revision ID: 7b3f04ce89a1
Revises: 5d24a1e09c13
"""

from collections.abc import Sequence
from uuid import uuid4

import sqlalchemy as sa

from alembic import context, op

revision: str = "7b3f04ce89a1"
down_revision: str | Sequence[str] | None = "5d24a1e09c13"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


SUPER_ADMIN_CODES = {
    "SUPER_ADMIN", "SUPERADMIN", "SUPER_ADMINISTRATOR", "SYSTEM_ADMIN", "ADMIN"
}

# These grants preserve the current API gates: the phase-one employees.manage
# mappings were based on routes whose existing HR/Super Admin dependency also
# admits the assigned User Management permission. The explicit global-scope
# links are temporary migration-parity grants, not a permanent policy derived
# from role names or JSON labels. The pre-change relation snapshot is recorded
# in docs/rbac-phase3-pre-migration-role-permissions.json.
ADDITIONAL_PERMISSIONS = {
    "employees.view": ("View employees", "employees", "Read employee administration records"),
    "departments.view": ("View departments", "departments", "Read department master data"),
    "departments.manage": ("Manage departments", "departments", "Create and update departments"),
    "designations.view": ("View designations", "designations", "Read designation master data"),
    "designations.manage": ("Manage designations", "designations", "Create and update designations"),
    "user_types.view": ("View user types", "user-types", "Read user-type master data"),
    "user_types.manage": ("Manage user types", "user-types", "Create and assign user types"),
    "master_data.view": ("View employee master data", "master-data", "Read entity and role dropdown data"),
    "employees.organization.manage": ("Manage employee organization", "employees", "Update employee designation and reporting relationships"),
    "employees.view.department": ("View department employees", "employees", "Read employees in permitted departments"),
    "employees.view.manager": ("View reporting hierarchy", "employees", "Read employees in the permitted reporting hierarchy"),
    "employees.manage.department": ("Manage department employees", "employees", "Manage employees in permitted departments"),
    "employees.manage.manager": ("Manage reporting hierarchy", "employees", "Manage employees in the permitted reporting hierarchy"),
}


def upgrade() -> None:
    op.add_column(
        "permissions",
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        schema="public",
    )

    if context.is_offline_mode():
        _upgrade_offline_data()
        return
    op.add_column(
        "permissions",
        sa.Column("is_deleted", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        schema="public",
    )

    bind = op.get_bind()
    permissions = sa.table(
        "permissions",
        sa.column("id", sa.Uuid()),
        sa.column("permission_code", sa.String(100)),
        sa.column("permission_name", sa.String(150)),
        sa.column("module_name", sa.String(100)),
        sa.column("description", sa.Text()),
        sa.column("is_active", sa.Boolean()),
        sa.column("is_deleted", sa.Boolean()),
        schema="public",
    )
    roles = sa.table(
        "roles",
        sa.column("id", sa.Uuid()),
        sa.column("role_code", sa.String(50)),
        sa.column("is_active", sa.Boolean()),
        sa.column("is_deleted", sa.Boolean()),
        schema="public",
    )
    role_permissions = sa.table(
        "role_permissions",
        sa.column("id", sa.Uuid()),
        sa.column("role_id", sa.Uuid()),
        sa.column("permission_id", sa.Uuid()),
        schema="public",
    )

    catalog_ids = {
        code: permission_id
        for permission_id, code in bind.execute(
            sa.select(permissions.c.id, permissions.c.permission_code)
        ).all()
    }
    for code, (name, module, description) in ADDITIONAL_PERMISSIONS.items():
        if code not in catalog_ids:
            permission_id = uuid4()
            bind.execute(
                permissions.insert().values(
                    id=permission_id,
                    permission_code=code,
                    permission_name=name,
                    module_name=module,
                    description=description,
                    is_active=True,
                    is_deleted=False,
                )
            )
            catalog_ids[code] = permission_id

    active_super_admin_ids = set(
        bind.execute(
            sa.select(roles.c.id).where(
                roles.c.role_code.in_(SUPER_ADMIN_CODES),
                roles.c.is_active.is_(True),
                roles.c.is_deleted.is_(False),
            )
        ).scalars().all()
    )
    if not active_super_admin_ids:
        raise RuntimeError("RBAC migration requires an active Super Admin role")

    manage_permission_id = catalog_ids.get("permissions.manage")
    if manage_permission_id is None:
        raise RuntimeError("RBAC migration requires the existing permissions.manage code")
    existing_pairs = set(
        bind.execute(
            sa.select(role_permissions.c.role_id, role_permissions.c.permission_id)
        ).all()
    )
    for role_id in active_super_admin_ids:
        pair = (role_id, manage_permission_id)
        if pair not in existing_pairs:
            bind.execute(
                role_permissions.insert().values(
                    id=uuid4(), role_id=role_id, permission_id=manage_permission_id
                )
            )
            existing_pairs.add(pair)

    # Permission-catalog and role-permission administration are Super
    # Admin-only. Remove only the links, retaining every permission row and ID.
    bind.execute(
        role_permissions.delete().where(
            role_permissions.c.permission_id == manage_permission_id,
            role_permissions.c.role_id.not_in(active_super_admin_ids),
        )
    )

    # Derive the parity set from the pre-existing normalized employee grants,
    # not role names. The temporary global scope is separately explicit.
    parity_role_ids = set(
        bind.execute(
            sa.select(roles.c.id)
            .select_from(
                roles.join(
                    role_permissions,
                    role_permissions.c.role_id == roles.c.id,
                )
            )
            .where(
                role_permissions.c.permission_id == catalog_ids["employees.manage"],
                roles.c.is_active.is_(True),
                roles.c.is_deleted.is_(False),
            )
        ).scalars().all()
    )
    if not parity_role_ids:
        raise RuntimeError("RBAC migration found no active employee-management roles")

    to_grant = {
        catalog_ids["employees.manage.global"],
        *(
            catalog_ids[code]
            for code in (
                "employees.view",
                "departments.view",
                "departments.manage",
                "designations.view",
                "designations.manage",
                "user_types.view",
                "user_types.manage",
                "master_data.view",
                "employees.organization.manage",
            )
        ),
    }
    for role_id in parity_role_ids:
        for permission_id in to_grant:
            pair = (role_id, permission_id)
            if pair not in existing_pairs:
                bind.execute(
                    role_permissions.insert().values(
                        id=uuid4(), role_id=role_id, permission_id=permission_id
                    )
                )
                existing_pairs.add(pair)


def _sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _upgrade_offline_data() -> None:
    rows = ",\n".join(
        "(" + ", ".join(_sql_literal(value) for value in (code, *metadata)) + ")"
        for code, metadata in ADDITIONAL_PERMISSIONS.items()
    )
    op.execute(
        "INSERT INTO public.permissions "
        "(id, permission_code, permission_name, module_name, description, is_active, is_deleted) "
        "SELECT gen_random_uuid(), seed.permission_code, seed.permission_name, "
        "seed.module_name, seed.description, true, false FROM (VALUES "
        f"{rows}) AS seed(permission_code, permission_name, module_name, description) "
        "ON CONFLICT (permission_code) DO NOTHING"
    )
    super_codes = ", ".join(_sql_literal(code) for code in sorted(SUPER_ADMIN_CODES))
    op.execute(
        "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM public.roles WHERE "
        "role_code IN (" + super_codes + ") AND is_active AND NOT is_deleted) "
        "THEN RAISE EXCEPTION 'RBAC migration requires an active Super Admin role'; "
        "END IF; IF NOT EXISTS (SELECT 1 FROM public.permissions WHERE "
        "permission_code = 'permissions.manage') THEN RAISE EXCEPTION "
        "'RBAC migration requires the existing permissions.manage code'; "
        "END IF; IF NOT EXISTS (SELECT 1 FROM public.role_permissions rp "
        "JOIN public.permissions p ON p.id=rp.permission_id "
        "JOIN public.roles r ON r.id=rp.role_id WHERE p.permission_code='employees.manage' "
        "AND r.is_active AND NOT r.is_deleted) THEN RAISE EXCEPTION "
        "'RBAC migration found no active employee-management roles'; END IF; END $$"
    )
    op.execute(
        "INSERT INTO public.role_permissions (id, role_id, permission_id) "
        "SELECT gen_random_uuid(), r.id, p.id FROM public.roles r "
        "JOIN public.permissions p ON p.permission_code='permissions.manage' "
        "WHERE r.role_code IN (" + super_codes + ") AND r.is_active AND NOT r.is_deleted "
        "AND NOT EXISTS (SELECT 1 FROM public.role_permissions rp "
        "WHERE rp.role_id=r.id AND rp.permission_id=p.id) "
        "ON CONFLICT (role_id, permission_id) DO NOTHING"
    )
    op.execute(
        "DELETE FROM public.role_permissions rp USING public.permissions p "
        "WHERE rp.permission_id=p.id AND p.permission_code='permissions.manage' "
        "AND rp.role_id NOT IN (SELECT id FROM public.roles WHERE "
        "role_code IN (" + super_codes + ") AND is_active AND NOT is_deleted)"
    )
    parity_permissions = ", ".join(
        _sql_literal(code)
        for code in (
            "employees.manage.global",
            "employees.view",
            "departments.view",
            "departments.manage",
            "designations.view",
            "designations.manage",
            "user_types.view",
            "user_types.manage",
            "master_data.view",
            "employees.organization.manage",
        )
    )
    op.execute(
        "INSERT INTO public.role_permissions (id, role_id, permission_id) "
        "SELECT gen_random_uuid(), r.id, p.id FROM public.roles r "
        "JOIN public.role_permissions existing_manage ON existing_manage.role_id=r.id "
        "JOIN public.permissions manage ON manage.id=existing_manage.permission_id "
        "AND manage.permission_code='employees.manage' "
        "JOIN public.permissions p ON p.permission_code IN (" + parity_permissions + ") "
        "WHERE r.is_active AND NOT r.is_deleted "
        "AND NOT EXISTS (SELECT 1 FROM public.role_permissions rp "
        "WHERE rp.role_id=r.id AND rp.permission_id=p.id) "
        "ON CONFLICT (role_id, permission_id) DO NOTHING"
    )


def downgrade() -> None:
    raise RuntimeError(
        "This RBAC migration is forward-only: permission assignments may have "
        "changed. Roll back application code with the additive schema retained "
        "or prepare a reviewed corrective migration."
    )
