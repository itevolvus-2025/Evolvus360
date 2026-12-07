"""Add a unique optional Smart Office employee code to employment details."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "a6e5b1c2d3f4"
down_revision = "f1a2b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("employee_employment_details", sa.Column("biometric_employee_code", sa.String(100), nullable=True))
    op.add_column("employee_employment_details", sa.Column("biometric_mapping_history", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=False, server_default=sa.text("'[]'")))
    op.create_index("uq_employee_biometric_code", "employee_employment_details", ["biometric_employee_code"], unique=True,
                    postgresql_where=sa.text("biometric_employee_code IS NOT NULL"))


def downgrade():
    op.drop_index("uq_employee_biometric_code", table_name="employee_employment_details")
    op.drop_column("employee_employment_details", "biometric_employee_code")
    op.drop_column("employee_employment_details", "biometric_mapping_history")
