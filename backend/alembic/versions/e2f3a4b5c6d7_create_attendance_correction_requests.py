"""Create attendance_correction_requests table.

Revision ID: e2f3a4b5c6d7
Revises: d1e2f3a4b5c6
"""

from alembic import op
import sqlalchemy as sa

revision = "e2f3a4b5c6d7"
down_revision = "d1e2f3a4b5c6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "attendance_correction_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("employee_id", sa.Uuid(), nullable=False),
        sa.Column("requested_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("project_id", sa.Uuid(), nullable=True),
        sa.Column("approver_employee_id", sa.Uuid(), nullable=True),
        sa.Column("approver_user_id", sa.Uuid(), nullable=True),
        sa.Column("request_date", sa.Date(), nullable=False),
        sa.Column("requested_in_time", sa.Time(), nullable=False),
        sa.Column("requested_out_time", sa.Time(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), server_default="PENDING", nullable=False),
        sa.Column("review_remarks", sa.Text(), nullable=True),
        sa.Column("reviewed_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["employee_id"], ["employee_employment_details.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["requested_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["approver_employee_id"], ["employee_employment_details.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["approver_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["reviewed_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.CheckConstraint(
            "status IN ('PENDING','APPROVED','REJECTED','WITHDRAWN')",
            name="attendance_correction_status_valid",
        ),
        sa.CheckConstraint(
            "requested_out_time > requested_in_time",
            name="attendance_correction_times_valid",
        ),
    )
    op.create_index(
        "ix_attendance_correction_employee_date",
        "attendance_correction_requests",
        ["employee_id", "request_date"],
    )
    op.create_index(
        "ix_attendance_correction_approver_status",
        "attendance_correction_requests",
        ["approver_employee_id", "status"],
    )
    op.create_index(
        "ix_attendance_correction_status",
        "attendance_correction_requests",
        ["status"],
    )


def downgrade() -> None:
    op.drop_index("ix_attendance_correction_status", table_name="attendance_correction_requests")
    op.drop_index("ix_attendance_correction_approver_status", table_name="attendance_correction_requests")
    op.drop_index("ix_attendance_correction_employee_date", table_name="attendance_correction_requests")
    op.drop_table("attendance_correction_requests")
