"""ensure leave-policy accrual columns exist on upgraded and drifted schemas"""

import sqlalchemy as sa

from alembic import op

revision = "d3e4f5a6b7c8"
down_revision = "c2d3e4f5a6b7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_context().as_sql:
        op.execute(
            "ALTER TABLE leave_policies ADD COLUMN IF NOT EXISTS "
            "sl_annual_entitlement NUMERIC(7, 2) DEFAULT '0' NOT NULL"
        )
        op.execute(
            "ALTER TABLE leave_policies ADD COLUMN IF NOT EXISTS "
            "cl_eligibility_months INTEGER DEFAULT '3' NOT NULL"
        )
        return
    bind = op.get_bind()
    existing = {
        column["name"] for column in sa.inspect(bind).get_columns("leave_policies")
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
    if "cl_eligibility_months" not in existing:
        op.add_column(
            "leave_policies",
            sa.Column(
                "cl_eligibility_months",
                sa.Integer(),
                server_default="3",
                nullable=False,
            ),
        )


def downgrade() -> None:
    # This repair is intentionally forward-only. We cannot know whether a
    # column existed before upgrade, so dropping it could destroy live data.
    pass
