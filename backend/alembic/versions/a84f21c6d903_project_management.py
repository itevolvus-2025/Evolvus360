"""Add project management tables and normalized permissions.

Revision ID: a84f21c6d903
Revises: 7b3f04ce89a1
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert

from alembic import op

revision: str = "a84f21c6d903"
down_revision: str | Sequence[str] | None = "7b3f04ce89a1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "projects",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("start_date", sa.Date()),
        sa.Column("end_date", sa.Date()),
        sa.Column("status", sa.String(30), server_default="ACTIVE", nullable=False),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=False),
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
        sa.ForeignKeyConstraint(
            ["created_by_user_id"], ["users.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "project_managers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("manager_employee_id", sa.Uuid(), nullable=False),
        sa.Column("assigned_by_user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "assigned_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["manager_employee_id"],
            ["employee_employment_details.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["assigned_by_user_id"], ["users.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_project_managers_active",
        "project_managers",
        ["project_id", "manager_employee_id"],
        unique=True,
        postgresql_where=sa.text("is_active"),
    )
    op.create_index("ix_project_managers_project", "project_managers", ["project_id"])
    op.create_table(
        "project_members",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("employee_id", sa.Uuid(), nullable=False),
        sa.Column("assigned_by_user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "assigned_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("released_at", sa.DateTime(timezone=True)),
        sa.Column(
            "is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["employee_id"], ["employee_employment_details.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["assigned_by_user_id"], ["users.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_project_members_active_employee",
        "project_members",
        ["employee_id"],
        unique=True,
        postgresql_where=sa.text("is_active"),
    )
    op.create_index(
        "uq_project_members_active_pair",
        "project_members",
        ["project_id", "employee_id"],
        unique=True,
        postgresql_where=sa.text("is_active"),
    )
    op.create_index("ix_project_members_project", "project_members", ["project_id"])
    op.create_table(
        "project_assignment_history",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("employee_id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(20), nullable=False),
        sa.Column("previous_project_id", sa.Uuid()),
        sa.Column("performed_by_user_id", sa.Uuid(), nullable=False),
        sa.Column("reason", sa.Text()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["previous_project_id"], ["projects.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["employee_id"], ["employee_employment_details.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["performed_by_user_id"], ["users.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_project_assignment_history_employee_created",
        "project_assignment_history",
        ["employee_id", "created_at"],
    )

    permissions = sa.table(
        "permissions",
        sa.column("id", sa.Uuid()),
        sa.column("permission_code", sa.String(100)),
        sa.column("permission_name", sa.String(150)),
        sa.column("module_name", sa.String(100)),
        sa.column("description", sa.Text()),
        sa.column("is_active", sa.Boolean()),
        sa.column("is_deleted", sa.Boolean()),
    )
    for code, name, description in (
        ("projects.view", "View projects", "View projects, managers, and members"),
        (
            "projects.manage",
            "Manage projects",
            "Create projects and manage project teams",
        ),
    ):
        op.execute(
            pg_insert(permissions)
            .values(
                id=sa.text("gen_random_uuid()"),
                permission_code=code,
                permission_name=name,
                module_name="projects",
                description=description,
                is_active=True,
                is_deleted=False,
            )
            .on_conflict_do_nothing(index_elements=["permission_code"])
        )


def downgrade() -> None:
    # Permission rows may have been granted after upgrade, so retain the RBAC
    # catalog entries when reversing the project tables.
    op.drop_index(
        "ix_project_assignment_history_employee_created",
        table_name="project_assignment_history",
    )
    op.drop_table("project_assignment_history")
    op.drop_index("ix_project_members_project", table_name="project_members")
    op.drop_index("uq_project_members_active_pair", table_name="project_members")
    op.drop_index("uq_project_members_active_employee", table_name="project_members")
    op.drop_table("project_members")
    op.drop_index("ix_project_managers_project", table_name="project_managers")
    op.drop_index("uq_project_managers_active", table_name="project_managers")
    op.drop_table("project_managers")
    op.drop_table("projects")
