"""add configurable sick leave entitlement"""

from alembic import op
import sqlalchemy as sa


revision = "b7c2e4f6a810"
down_revision = "a4b6c8d0e2f1"
branch_labels = None
depends_on = None


def upgrade() -> None:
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
    op.drop_column("leave_policies", "sl_annual_entitlement")
