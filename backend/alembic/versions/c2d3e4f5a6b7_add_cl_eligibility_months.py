"""add configurable CL service eligibility period"""

from alembic import op
import sqlalchemy as sa


revision = "c2d3e4f5a6b7"
down_revision = "f6a7b8c9d0e1"
branch_labels = None
depends_on = None


def upgrade() -> None:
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
    op.drop_column("leave_policies", "cl_eligibility_months")
