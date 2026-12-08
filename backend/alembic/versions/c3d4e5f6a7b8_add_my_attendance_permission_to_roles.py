"""grant My Attendance permission to all existing active roles

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects import postgresql

revision: str = "c3d4e5f6a7b8"
down_revision: str | Sequence[str] | None = "b2c3d4e5f6a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if context.is_offline_mode():
        op.execute(
            "UPDATE public.roles "
            "SET permissions = COALESCE(permissions, '[]'::jsonb) || '[\"My Attendance\"]'::jsonb "
            "WHERE is_deleted IS false "
            "AND NOT (COALESCE(permissions, '[]'::jsonb) @> '[\"My Attendance\"]'::jsonb)"
        )
        return
    bind = op.get_bind()
    roles_table = sa.table(
        "roles",
        sa.column("id", sa.Uuid()),
        sa.column("permissions", postgresql.JSONB(astext_type=sa.Text())),
        sa.column("is_deleted", sa.Boolean()),
    )
    rows = bind.execute(
        sa.select(roles_table.c.id, roles_table.c.permissions).where(
            roles_table.c.is_deleted.is_(False)
        )
    ).fetchall()

    for role_id, perms in rows:
        perm_list = list(perms or [])
        if "My Attendance" not in perm_list:
            perm_list.append("My Attendance")
            bind.execute(
                roles_table.update()
                .where(roles_table.c.id == role_id)
                .values(permissions=perm_list)
            )


def downgrade() -> None:
    if context.is_offline_mode():
        op.execute(
            "UPDATE public.roles "
            "SET permissions = COALESCE(permissions, '[]'::jsonb) - 'My Attendance'"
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
        perm_list = [p for p in (perms or []) if p != "My Attendance"]
        bind.execute(
            roles_table.update()
            .where(roles_table.c.id == role_id)
            .values(permissions=perm_list)
        )
