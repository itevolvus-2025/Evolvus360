"""Add optional user types, normalized designations, and reporting links.

Revision ID: 5d24a1e09c13
Revises: 9a6c2f81d4b0
"""

from collections.abc import Sequence
from uuid import uuid4

import sqlalchemy as sa

from alembic import context, op

revision: str = "5d24a1e09c13"
down_revision: str | Sequence[str] | None = "9a6c2f81d4b0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if context.is_offline_mode():
        op.execute(
            "DO $$ BEGIN IF EXISTS (SELECT 1 FROM "
            "public.employee_employment_details GROUP BY lower(trim(designation)) "
            "HAVING count(DISTINCT designation) > 1) THEN RAISE EXCEPTION "
            "'Cannot normalize designations with case/whitespace collisions'; "
            "END IF; END $$"
        )
        _create_organizational_schema()
        op.execute(
            "INSERT INTO public.user_types (id, type_name) "
            "SELECT gen_random_uuid(), seed.type_name FROM "
            "(VALUES ('Employee'), ('Consultant'), ('Vendor')) AS seed(type_name) "
            "WHERE NOT EXISTS (SELECT 1 FROM public.user_types existing WHERE "
            "lower(existing.type_name) = lower(seed.type_name))"
        )
        op.execute(
            "UPDATE public.users u SET user_type_id = t.id "
            "FROM public.employee_employment_details e, public.user_types t "
            "WHERE e.user_id = u.id AND lower(t.type_name) = 'employee'"
        )
        op.execute(
            "INSERT INTO public.designations (id, designation_name) "
            "SELECT gen_random_uuid(), e.designation "
            "FROM (SELECT DISTINCT designation FROM "
            "public.employee_employment_details) e "
            "WHERE NOT EXISTS (SELECT 1 FROM public.designations d "
            "WHERE d.designation_name = e.designation)"
        )
        op.execute(
            "UPDATE public.employee_employment_details e "
            "SET designation_id = d.id FROM public.designations d "
            "WHERE lower(trim(e.designation)) = lower(trim(d.designation_name))"
        )
        return

    _check_designation_collisions()
    _create_organizational_schema()
    _upgrade_organizational_data()


def _check_designation_collisions() -> None:
    bind = op.get_bind()
    designation_collisions = bind.execute(
        sa.text(
            "SELECT lower(trim(designation)) FROM public.employee_employment_details "
            "GROUP BY lower(trim(designation)) "
            "HAVING count(DISTINCT designation) > 1"
        )
    ).scalars().all()
    if designation_collisions:
        raise RuntimeError(
            "Cannot normalize designations with case/whitespace collisions: "
            + ", ".join(designation_collisions)
        )

def _create_organizational_schema() -> None:
    op.create_table(
        "user_types",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("type_name", sa.String(length=100), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_types")),
        schema="public",
    )
    op.create_index(
        "uq_user_types_name_lower",
        "user_types",
        [sa.text("lower(type_name)")],
        unique=True,
        schema="public",
    )
    op.create_table(
        "designations",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("designation_name", sa.String(length=150), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_designations")),
        schema="public",
    )
    op.create_index(
        "uq_designations_name_lower",
        "designations",
        [sa.text("lower(designation_name)")],
        unique=True,
        schema="public",
    )

    op.add_column("users", sa.Column("user_type_id", sa.Uuid(), nullable=True), schema="public")
    op.create_foreign_key(
        "fk_users_user_type_id_user_types",
        "users",
        "user_types",
        ["user_type_id"],
        ["id"],
        ondelete="RESTRICT",
        source_schema="public",
        referent_schema="public",
    )
    op.add_column(
        "employee_employment_details",
        sa.Column("designation_id", sa.Uuid(), nullable=True),
        schema="public",
    )
    op.add_column(
        "employee_employment_details",
        sa.Column("reporting_manager_employee_id", sa.Uuid(), nullable=True),
        schema="public",
    )
    op.create_foreign_key(
        "fk_employee_employment_details_designation_id_designations",
        "employee_employment_details",
        "designations",
        ["designation_id"],
        ["id"],
        ondelete="RESTRICT",
        source_schema="public",
        referent_schema="public",
    )
    op.create_foreign_key(
        "fk_employee_reporting_manager",
        "employee_employment_details",
        "employee_employment_details",
        ["reporting_manager_employee_id"],
        ["id"],
        ondelete="SET NULL",
        source_schema="public",
        referent_schema="public",
    )
    op.create_index(
        "ix_employee_employment_reporting_manager",
        "employee_employment_details",
        ["reporting_manager_employee_id"],
        unique=False,
        schema="public",
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

def _upgrade_organizational_data() -> None:
    bind = op.get_bind()
    type_ids: dict[str, object] = {}
    for label in ("Employee", "Consultant", "Vendor"):
        type_id = uuid4()
        bind.execute(
            sa.text(
                "INSERT INTO public.user_types (id, type_name) "
                "VALUES (:id, :type_name)"
            ),
            {"id": type_id, "type_name": label},
        )
        type_ids[label] = type_id

    # A linked employee record is evidence of Employee user type. Other users
    # remain NULL; application role names are deliberately not used to classify.
    bind.execute(
        sa.text(
            "UPDATE public.users AS u SET user_type_id=:employee_type "
            "FROM public.employee_employment_details AS e "
            "WHERE e.user_id=u.id"
        ),
        {"employee_type": type_ids["Employee"]},
    )

    designation_names = bind.execute(
        sa.text(
            "SELECT DISTINCT designation FROM public.employee_employment_details "
            "ORDER BY designation"
        )
    ).scalars().all()
    designation_ids: dict[str, object] = {}
    for name in designation_names:
        designation_id = uuid4()
        bind.execute(
            sa.text(
                "INSERT INTO public.designations (id, designation_name) "
                "VALUES (:id, :name)"
            ),
            {"id": designation_id, "name": name},
        )
        designation_ids[name.casefold().strip()] = designation_id
    for normalized_name, designation_id in designation_ids.items():
        bind.execute(
            sa.text(
                "UPDATE public.employee_employment_details "
                "SET designation_id=:designation_id "
                "WHERE lower(trim(designation))=:designation_name"
            ),
            {"designation_id": designation_id, "designation_name": normalized_name},
        )


def downgrade() -> None:
    raise RuntimeError(
        "This organizational data migration is forward-only: user-type assignments "
        "and designation master records may have been edited since upgrade."
    )
