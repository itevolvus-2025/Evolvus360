"""grant Session Management permission to all existing roles

Revision ID: a1b2c3d4e5f6
Revises: fbc93a10e662
Create Date: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a1b2c3d4e5f6"
down_revision: str | Sequence[str] | None = "fbc93a10e662"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if op.get_context().as_sql:
        # Data migrations cannot inspect rows while producing offline SQL. Emit
        # equivalent PostgreSQL set-based SQL so offline scripts remain usable.
        op.execute("""
            UPDATE public.roles
            SET permissions = COALESCE(permissions, '[]'::jsonb) || '[\"Session Management\"]'::jsonb
            WHERE NOT is_deleted
              AND NOT COALESCE(permissions, '[]'::jsonb) ? 'Session Management'
        """)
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
        if "Session Management" not in perm_list:
            perm_list.append("Session Management")
            bind.execute(
                roles_table.update()
                .where(roles_table.c.id == role_id)
                .values(permissions=perm_list)
            )


def downgrade() -> None:
    if op.get_context().as_sql:
        op.execute("""
            UPDATE public.roles
            SET permissions = COALESCE(permissions, '[]'::jsonb) - 'Session Management'
        """)
        return
    bind = op.get_bind()
    roles_table = sa.table(
        "roles",
        sa.column("id", sa.Uuid()),
        sa.column("permissions", postgresql.JSONB(astext_type=sa.Text())),
    )
    rows = bind.execute(sa.select(roles_table.c.id, roles_table.c.permissions)).fetchall()
    for role_id, perms in rows:
        perm_list = [p for p in (perms or []) if p != "Session Management"]
        bind.execute(
            roles_table.update()
            .where(roles_table.c.id == role_id)
            .values(permissions=perm_list)
        )
