"""store the selected shift for half-day leave requests"""

from alembic import op
import sqlalchemy as sa


revision = "a4b6c8d0e2f1"
down_revision = "e1f2a3b4c5d6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("leave_requests", sa.Column("half_day_shift", sa.String(length=20), nullable=True))


def downgrade() -> None:
    op.drop_column("leave_requests", "half_day_shift")
