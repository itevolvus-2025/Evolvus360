"""grant Employee Attendance permission to HR and Super Admin roles

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects import postgresql

revision: str = "b2c3d4e5f6a7"
down_revision: str | Sequence[str] | None = "a1b2c3d4e5f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TARGET_ROLE_CODES = {"SUPER_ADMIN", "HR", "HR_MANAGER"}
TARGET_ROLE_NAMES = {"super admin", "hr", "hr manager"}


def upgrade() -> None:
    if context.is_offline_mode():
        op.execute(
            "UPDATE public.roles "
            "SET permissions = COALESCE(permissions, '[]'::jsonb) || '[\"Employee Attendance\"]'::jsonb "
            "WHERE is_deleted IS false "
            "AND (upper(trim(coalesce(role_code, ''))) IN ('SUPER_ADMIN', 'HR', 'HR_MANAGER') "
            "OR lower(trim(coalesce(role_name, ''))) IN ('super admin', 'hr', 'hr manager')) "
            "AND NOT (COALESCE(permissions, '[]'::jsonb) @> '[\"Employee Attendance\"]'::jsonb)"
        )
        return
    bind = op.get_bind()
    roles_table = sa.table(
        "roles",
        sa.column("id", sa.Uuid()),
        sa.column("role_code", sa.String()),
        sa.column("role_name", sa.String()),
        sa.column("permissions", postgresql.JSONB(astext_type=sa.Text())),
        sa.column("is_deleted", sa.Boolean()),
    )
    rows = bind.execute(
        sa.select(
            roles_table.c.id,
            roles_table.c.role_code,
            roles_table.c.role_name,
            roles_table.c.permissions,
        ).where(roles_table.c.is_deleted.is_(False))
    ).fetchall()

    for role_id, role_code, role_name, perms in rows:
        code_norm = (role_code or "").strip().upper()
        name_norm = (role_name or "").strip().lower()
        if code_norm in TARGET_ROLE_CODES or name_norm in TARGET_ROLE_NAMES:
            perm_list = list(perms or [])
            if "Employee Attendance" not in perm_list:
                perm_list.append("Employee Attendance")
                bind.execute(
                    roles_table.update()
                    .where(roles_table.c.id == role_id)
                    .values(permissions=perm_list)
                )


def downgrade() -> None:
    if context.is_offline_mode():
        op.execute(
            "UPDATE public.roles "
            "SET permissions = COALESCE(permissions, '[]'::jsonb) - 'Employee Attendance'"
        )
        return
    bind = op.get_bind()
    roles_table = sa.table(
        "roles",
        sa.column("id", sa.Uuid()),
        sa.column("permissions", postgresql.JSONB(astext_type=sa.Text())),
    )
    rows = bind.execute(sa.select(roles_table.c.id, roles_table.c.permissions)).fetchall()
    for role_id, perms in rows:
        perm_list = [p for p in (perms or []) if p != "Employee Attendance"]
        bind.execute(
            roles_table.update()
            .where(roles_table.c.id == role_id)
            .values(permissions=perm_list)
        )
