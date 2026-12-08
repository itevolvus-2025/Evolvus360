"""Create attendance_upload_logs table for tracking Excel attendance imports.

Revision ID: d1e2f3a4b5c6
Revises: c9d0e1f2a3b4
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "d1e2f3a4b5c6"
down_revision = "c9d0e1f2a3b4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "attendance_upload_logs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("total_employees_present", sa.Integer(), server_default="0", nullable=False),
        sa.Column("attendance_date", sa.Date(), nullable=True),
        sa.Column(
            "attendance_dates",
            sa.JSON().with_variant(postgresql.JSONB(), "postgresql"),
            server_default=sa.text("'[]'"),
            nullable=False,
        ),
        sa.Column(
            "uploaded_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("uploaded_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("upload_source", sa.String(30), server_default="hr_portal", nullable=False),
        sa.Column("total_rows_scanned", sa.Integer(), server_default="0", nullable=False),
        sa.Column("total_records_imported", sa.Integer(), server_default="0", nullable=False),
        sa.Column("unmatched_count", sa.Integer(), server_default="0", nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["uploaded_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.CheckConstraint(
            "total_employees_present >= 0",
            name="attendance_upload_present_nonnegative",
        ),
        sa.CheckConstraint(
            "total_records_imported >= 0",
            name="attendance_upload_imported_nonnegative",
        ),
    )
    op.create_index(
        "ix_attendance_upload_logs_attendance_date",
        "attendance_upload_logs",
        ["attendance_date"],
    )
    op.create_index(
        "ix_attendance_upload_logs_uploaded_at",
        "attendance_upload_logs",
        ["uploaded_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_attendance_upload_logs_uploaded_at", table_name="attendance_upload_logs")
    op.drop_index("ix_attendance_upload_logs_attendance_date", table_name="attendance_upload_logs")
    op.drop_table("attendance_upload_logs")
