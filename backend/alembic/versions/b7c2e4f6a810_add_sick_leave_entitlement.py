"""add configurable sick leave entitlement"""

import sqlalchemy as sa

from alembic import op

revision = "b7c2e4f6a810"
down_revision = "a4b6c8d0e2f1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_context().as_sql:
        op.execute(
            "ALTER TABLE leave_policies ADD COLUMN IF NOT EXISTS "
            "sl_annual_entitlement NUMERIC(7, 2) DEFAULT '0' NOT NULL"
        )
        return
    existing = {
        column["name"]
        for column in sa.inspect(op.get_bind()).get_columns("leave_policies")
    }
    if "sl_annual_entitlement" not in existing:
        op.add_column(
            "leave_policies",
            sa.Column(
                "sl_annual_entitlement",
                sa.Numeric(7, 2),
                server_default="0",
                nullable=False,
            ),
        )


def downgrade() -> None:
    # Preserve the column if it predated this revision in a repaired schema.
    pass
