"""Grant projects.view and projects.manage permissions to HR and Super Admin roles.

Revision ID: d4e5f6a7b8c9
Revises: a84f21c6d903, c3d4e5f6a7b8
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import insert as pg_insert

revision: str = "d4e5f6a7b8c9"
down_revision: str | Sequence[str] | None = ("a84f21c6d903", "c3d4e5f6a7b8")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TARGET_ROLE_CODES = {
    "HR",
    "HR_MANAGER",
    "HR_ADMIN",
    "HR_LEAD",
    "HR_GENERALIST",
    "HR_OPERATIONS",
    "SUPER_ADMIN",
    "SUPERADMIN",
    "SUPER_ADMINISTRATOR",
    "SYSTEM_ADMIN",
    "ADMIN",
}

PROJECT_PERMISSIONS = (
    ("projects.view", "View projects", "View projects, managers, and members"),
    ("projects.manage", "Manage projects", "Create projects and manage project teams"),
)


def _is_hr_or_admin(role_code: str | None, role_name: str | None) -> bool:
    code_norm = (role_code or "").strip().upper()
    name_norm = (role_name or "").strip().lower()
    return (
        code_norm in TARGET_ROLE_CODES
        or "hr" in name_norm.split()
        or "human resource" in name_norm
        or "super admin" in name_norm
        or "superadmin" in name_norm
    )


def upgrade() -> None:
    if op.get_context().as_sql:
        op.execute("""
            INSERT INTO public.permissions (id, permission_code, permission_name, module_name, description, is_active, is_deleted)
            VALUES (gen_random_uuid(),'projects.view','View projects','projects','View projects, managers, and members',true,false),
                   (gen_random_uuid(),'projects.manage','Manage projects','projects','Create projects and manage project teams',true,false)
            ON CONFLICT (permission_code) DO NOTHING
        """)
        op.execute("""
            INSERT INTO public.role_permissions (id, role_id, permission_id)
            SELECT gen_random_uuid(), r.id, p.id FROM public.roles r CROSS JOIN public.permissions p
            WHERE p.permission_code IN ('projects.view','projects.manage') AND NOT p.is_deleted
              AND r.is_active AND NOT r.is_deleted
              AND (upper(trim(r.role_code)) IN ('HR','HR_MANAGER','HR_ADMIN','HR_LEAD','HR_GENERALIST','HR_OPERATIONS','SUPER_ADMIN','SUPERADMIN','SUPER_ADMINISTRATOR','SYSTEM_ADMIN','ADMIN')
                OR lower(r.role_name) LIKE '%hr%' OR lower(r.role_name) LIKE '%human resource%' OR lower(r.role_name) LIKE '%super admin%' OR lower(r.role_name) LIKE '%superadmin%')
            ON CONFLICT (role_id, permission_id) DO NOTHING
        """)
        op.execute("UPDATE public.roles SET permissions = COALESCE(permissions, '[]'::jsonb) || '[\"Project\"]'::jsonb WHERE NOT is_deleted AND (upper(trim(role_code)) IN ('HR','HR_MANAGER','HR_ADMIN','HR_LEAD','HR_GENERALIST','HR_OPERATIONS','SUPER_ADMIN','SUPERADMIN','SUPER_ADMINISTRATOR','SYSTEM_ADMIN','ADMIN') OR lower(role_name) LIKE '%hr%' OR lower(role_name) LIKE '%human resource%' OR lower(role_name) LIKE '%super admin%' OR lower(role_name) LIKE '%superadmin%') AND NOT COALESCE(permissions, '[]'::jsonb) ? 'Project'")
        return
    bind = op.get_bind()

    permissions_table = sa.table(
        "permissions",
        sa.column("id", sa.Uuid()),
        sa.column("permission_code", sa.String(100)),
        sa.column("permission_name", sa.String(150)),
        sa.column("module_name", sa.String(100)),
        sa.column("description", sa.Text()),
        sa.column("is_active", sa.Boolean()),
        sa.column("is_deleted", sa.Boolean()),
    )

    for code, name, description in PROJECT_PERMISSIONS:
        op.execute(
            pg_insert(permissions_table)
            .values(
                id=sa.text("gen_random_uuid()"),
                permission_code=code,
                permission_name=name,
                module_name="projects",
                description=description,
                is_active=True,
                is_deleted=False,
            )
            .on_conflict_do_nothing(index_elements=["permission_code"])
        )

    perm_rows = bind.execute(
        sa.select(permissions_table.c.id, permissions_table.c.permission_code).where(
            permissions_table.c.permission_code.in_(
                [code for code, _, _ in PROJECT_PERMISSIONS]
            ),
            permissions_table.c.is_deleted.is_(False),
        )
    ).fetchall()
    perm_ids = {code: pid for pid, code in perm_rows}

    roles_table = sa.table(
        "roles",
        sa.column("id", sa.Uuid()),
        sa.column("role_code", sa.String()),
        sa.column("role_name", sa.String()),
        sa.column("permissions", postgresql.JSONB(astext_type=sa.Text())),
        sa.column("is_active", sa.Boolean()),
        sa.column("is_deleted", sa.Boolean()),
    )
    role_permissions_table = sa.table(
        "role_permissions",
        sa.column("id", sa.Uuid()),
        sa.column("role_id", sa.Uuid()),
        sa.column("permission_id", sa.Uuid()),
    )

    roles = bind.execute(
        sa.select(
            roles_table.c.id,
            roles_table.c.role_code,
            roles_table.c.role_name,
            roles_table.c.permissions,
        ).where(
            roles_table.c.is_active.is_(True),
            roles_table.c.is_deleted.is_(False),
        )
    ).fetchall()

    for role_id, role_code, role_name, legacy_perms in roles:
        if not _is_hr_or_admin(role_code, role_name):
            continue

        for code, _ in ((c, None) for c, _, _ in PROJECT_PERMISSIONS):
            pid = perm_ids.get(code)
            if pid is None:
                continue
            op.execute(
                pg_insert(role_permissions_table)
                .values(
                    id=sa.text("gen_random_uuid()"),
                    role_id=role_id,
                    permission_id=pid,
                )
                .on_conflict_do_nothing(index_elements=["role_id", "permission_id"])
            )

        perm_list = list(legacy_perms or [])
        if "Project" not in perm_list:
            perm_list.append("Project")
            bind.execute(
                roles_table.update()
                .where(roles_table.c.id == role_id)
                .values(permissions=perm_list)
            )


def downgrade() -> None:
    if op.get_context().as_sql:
        op.execute("DELETE FROM public.role_permissions rp USING public.permissions p, public.roles r WHERE rp.permission_id=p.id AND rp.role_id=r.id AND p.permission_code IN ('projects.view','projects.manage') AND (upper(trim(r.role_code)) IN ('HR','HR_MANAGER','HR_ADMIN','HR_LEAD','HR_GENERALIST','HR_OPERATIONS','SUPER_ADMIN','SUPERADMIN','SUPER_ADMINISTRATOR','SYSTEM_ADMIN','ADMIN') OR lower(r.role_name) LIKE '%hr%' OR lower(r.role_name) LIKE '%human resource%' OR lower(r.role_name) LIKE '%super admin%' OR lower(r.role_name) LIKE '%superadmin%')")
        op.execute("DELETE FROM public.permissions WHERE permission_code IN ('projects.view','projects.manage')")
        return
    bind = op.get_bind()
    permissions_table = sa.table(
        "permissions",
        sa.column("id", sa.Uuid()),
        sa.column("permission_code", sa.String(100)),
    )
    role_permissions_table = sa.table(
        "role_permissions",
        sa.column("role_id", sa.Uuid()),
        sa.column("permission_id", sa.Uuid()),
    )
    roles_table = sa.table(
        "roles",
        sa.column("id", sa.Uuid()),
        sa.column("role_code", sa.String()),
        sa.column("role_name", sa.String()),
    )

    perm_ids = [
        row[0]
        for row in bind.execute(
            sa.select(permissions_table.c.id).where(
                permissions_table.c.permission_code.in_(["projects.view", "projects.manage"])
            )
        ).fetchall()
    ]
    if not perm_ids:
        return

    roles = bind.execute(
        sa.select(roles_table.c.id, roles_table.c.role_code, roles_table.c.role_name)
    ).fetchall()
    hr_admin_ids = [
        rid for rid, code, name in roles if _is_hr_or_admin(code, name)
    ]
    if hr_admin_ids:
        bind.execute(
            role_permissions_table.delete().where(
                role_permissions_table.c.role_id.in_(hr_admin_ids),
                role_permissions_table.c.permission_id.in_(perm_ids),
            )
        )
