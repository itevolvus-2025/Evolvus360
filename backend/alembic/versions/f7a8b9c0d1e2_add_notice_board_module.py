"""Add Notice Board tables, permissions, and sidebar menu."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "f7a8b9c0d1e2"
down_revision: str | Sequence[str] | None = "d3e4f5a6b7c8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _missing_table(name: str) -> bool:
    if op.get_context().as_sql:
        return True
    return not sa.inspect(op.get_bind()).has_table(name)


def _missing_index(table_name: str, index_name: str) -> bool:
    if op.get_context().as_sql:
        return True
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table(table_name):
        return False
    return index_name not in {idx["name"] for idx in inspector.get_indexes(table_name)}


def upgrade() -> None:
    if _missing_table("notices"):
        op.create_table(
            "notices",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("title", sa.String(length=200), nullable=False),
            sa.Column("message", sa.Text(), nullable=False),
            sa.Column(
                "recipient_type",
                sa.String(length=30),
                server_default="ALL_ACTIVE_USERS",
                nullable=False,
            ),
            sa.Column(
                "recipient_filters",
                JSONB(astext_type=sa.Text()),
                server_default=sa.text("'{}'::jsonb"),
                nullable=False,
            ),
            sa.Column(
                "send_email",
                sa.Boolean(),
                server_default=sa.text("true"),
                nullable=False,
            ),
            sa.Column(
                "status",
                sa.String(length=20),
                server_default="DRAFT",
                nullable=False,
            ),
            sa.Column("created_by", sa.Uuid(), nullable=False),
            sa.Column("updated_by", sa.Uuid(), nullable=False),
            sa.Column("published_by", sa.Uuid(), nullable=True),
            sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("deactivated_by", sa.Uuid(), nullable=True),
            sa.Column("deactivated_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("deactivation_reason", sa.Text(), nullable=True),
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
            sa.CheckConstraint(
                "status IN ('DRAFT','ACTIVE','INACTIVE')", name="ck_notices_status_valid"
            ),
            sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["updated_by"], ["users.id"], ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["published_by"], ["users.id"], ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["deactivated_by"], ["users.id"], ondelete="RESTRICT"),
            sa.PrimaryKeyConstraint("id", name="pk_notices"),
        )
    if _missing_index("notices", "ix_notices_status_published_at"):
        op.create_index(
            "ix_notices_status_published_at", "notices", ["status", "published_at"]
        )
    if _missing_index("notices", "ix_notices_created_at"):
        op.create_index("ix_notices_created_at", "notices", ["created_at"])

    if _missing_table("notice_recipients"):
        op.create_table(
            "notice_recipients",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("notice_id", sa.Uuid(), nullable=False),
            sa.Column("user_id", sa.Uuid(), nullable=False),
            sa.Column(
                "is_read", sa.Boolean(), server_default=sa.text("false"), nullable=False
            ),
            sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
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
            sa.ForeignKeyConstraint(["notice_id"], ["notices.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id", name="pk_notice_recipients"),
            sa.UniqueConstraint(
                "notice_id", "user_id", name="uq_notice_recipients_notice_user"
            ),
        )
    if _missing_index("notice_recipients", "ix_notice_recipients_user_read"):
        op.create_index(
            "ix_notice_recipients_user_read", "notice_recipients", ["user_id", "is_read"]
        )
    if _missing_index("notice_recipients", "ix_notice_recipients_notice_id"):
        op.create_index(
            "ix_notice_recipients_notice_id", "notice_recipients", ["notice_id"]
        )

    if _missing_table("notice_attachments"):
        op.create_table(
            "notice_attachments",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("notice_id", sa.Uuid(), nullable=False),
            sa.Column("original_file_name", sa.String(length=255), nullable=False),
            sa.Column("stored_file_name", sa.String(length=255), nullable=False),
            sa.Column("storage_key", sa.Text(), nullable=False),
            sa.Column("file_extension", sa.String(length=20), nullable=False),
            sa.Column("mime_type", sa.String(length=150), nullable=False),
            sa.Column("file_size", sa.BigInteger(), nullable=False),
            sa.Column("uploaded_by", sa.Uuid(), nullable=False),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.ForeignKeyConstraint(["notice_id"], ["notices.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["uploaded_by"], ["users.id"], ondelete="RESTRICT"),
            sa.PrimaryKeyConstraint("id", name="pk_notice_attachments"),
        )
    if _missing_index("notice_attachments", "ix_notice_attachments_notice_id"):
        op.create_index(
            "ix_notice_attachments_notice_id", "notice_attachments", ["notice_id"]
        )

    if _missing_table("notice_email_logs"):
        op.create_table(
            "notice_email_logs",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("notice_recipient_id", sa.Uuid(), nullable=False),
            sa.Column("recipient_email", sa.String(length=255), nullable=False),
            sa.Column(
                "email_status",
                sa.String(length=20),
                server_default="PENDING",
                nullable=False,
            ),
            sa.Column(
                "retry_count", sa.Integer(), server_default="0", nullable=False
            ),
            sa.Column("provider_message_id", sa.String(length=255), nullable=True),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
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
            sa.CheckConstraint(
                "email_status IN ('PENDING','PROCESSING','SENT','FAILED','SKIPPED')",
                name="ck_notice_email_logs_email_status_valid",
            ),
            sa.CheckConstraint(
                "retry_count >= 0", name="ck_notice_email_logs_retry_count_nonnegative"
            ),
            sa.ForeignKeyConstraint(
                ["notice_recipient_id"], ["notice_recipients.id"], ondelete="CASCADE"
            ),
            sa.PrimaryKeyConstraint("id", name="pk_notice_email_logs"),
            sa.UniqueConstraint(
                "notice_recipient_id", name="uq_notice_email_logs_recipient"
            ),
        )
    if _missing_index("notice_email_logs", "ix_notice_email_logs_status"):
        op.create_index(
            "ix_notice_email_logs_status", "notice_email_logs", ["email_status"]
        )

    op.execute(
        """
        INSERT INTO public.permissions
        (id, permission_code, permission_name, module_name, description, is_active, is_deleted)
        VALUES
        (
            gen_random_uuid(),
            'notices.view',
            'View notices',
            'notices',
            'View assigned active notices and notifications',
            true,
            false
        ),
        (
            gen_random_uuid(),
            'notices.manage',
            'Manage notices',
            'notices',
            'Create, publish, view delivery reports, retry emails, and deactivate notices',
            true,
            false
        )
        ON CONFLICT (permission_code) DO NOTHING
        """
    )

    op.execute(
        """
        INSERT INTO public.menus (id, menu_name, menu_icon_svg, seq_no)
        VALUES (
            gen_random_uuid(),
            'Notice Board',
            '<svg viewBox="0 0 20 20" xmlns="http://www.w3.org/2000/svg"><circle cx="10" cy="10" r="7" fill="none" stroke="currentColor" stroke-width="1.5"/></svg>',
            13
        )
        ON CONFLICT (menu_name) DO UPDATE SET seq_no = EXCLUDED.seq_no
        """
    )

    op.execute(
        """
        INSERT INTO public.role_permissions (id, role_id, permission_id)
        SELECT gen_random_uuid(), r.id, p.id
        FROM public.roles r
        JOIN public.permissions p ON p.permission_code = 'notices.view'
        WHERE r.is_deleted = false
          AND r.is_active = true
        ON CONFLICT (role_id, permission_id) DO NOTHING
        """
    )

    op.execute(
        """
        INSERT INTO public.role_permissions (id, role_id, permission_id)
        SELECT gen_random_uuid(), r.id, p.id
        FROM public.roles r
        JOIN public.permissions p ON p.permission_code = 'notices.manage'
        WHERE r.is_deleted = false
          AND r.is_active = true
          AND upper(trim(r.role_code)) IN (
            'SUPER_ADMIN','SUPERADMIN','SUPER_ADMINISTRATOR','SYSTEM_ADMIN',
            'ADMIN','HR','HR_MANAGER','HR_ADMIN','HR_LEAD','HR_GENERALIST','HR_OPERATIONS'
          )
        ON CONFLICT (role_id, permission_id) DO NOTHING
        """
    )

    op.execute(
        """
        INSERT INTO public.role_menus (id, role_id, menu_id)
        SELECT gen_random_uuid(), r.id, m.id
        FROM public.roles r
        JOIN public.menus m ON lower(trim(m.menu_name)) = 'notice board'
        WHERE r.is_deleted = false
          AND r.is_active = true
        ON CONFLICT (role_id, menu_id) DO NOTHING
        """
    )

    op.execute(
        """
        UPDATE public.roles r
        SET permissions = (
            SELECT COALESCE(jsonb_agg(to_jsonb(permission_code) ORDER BY permission_code), '[]'::jsonb)
            FROM (
                SELECT DISTINCT permission_code
                FROM jsonb_array_elements_text(
                    CASE WHEN jsonb_typeof(r.permissions) = 'array' THEN r.permissions ELSE '[]'::jsonb END
                ) AS current(permission_code)
                UNION SELECT 'notices.view'
                UNION SELECT 'notices.manage'
                WHERE upper(trim(r.role_code)) IN (
                    'SUPER_ADMIN','SUPERADMIN','SUPER_ADMINISTRATOR','SYSTEM_ADMIN',
                    'ADMIN','HR','HR_MANAGER','HR_ADMIN','HR_LEAD','HR_GENERALIST','HR_OPERATIONS'
                )
            ) AS merged
        )
        WHERE r.is_deleted = false AND r.is_active = true
        """
    )


def downgrade() -> None:
    op.execute(
        """
        UPDATE public.roles
        SET permissions = (
            CASE WHEN jsonb_typeof(permissions) = 'array' THEN permissions ELSE '[]'::jsonb END
        ) - 'notices.view' - 'notices.manage'
        """
    )
    op.execute(
        """
        DELETE FROM public.role_menus rm
        USING public.menus m
        WHERE rm.menu_id = m.id
          AND lower(trim(m.menu_name)) = 'notice board'
        """
    )
    op.execute(
        """
        DELETE FROM public.role_permissions rp
        USING public.permissions p
        WHERE rp.permission_id = p.id
          AND p.permission_code IN ('notices.view', 'notices.manage')
        """
    )
    op.execute("DELETE FROM public.menus WHERE lower(trim(menu_name)) = 'notice board'")
    op.execute(
        "DELETE FROM public.permissions WHERE permission_code IN ('notices.view', 'notices.manage')"
    )
    op.drop_index("ix_notice_email_logs_status", table_name="notice_email_logs")
    op.drop_table("notice_email_logs")
    op.drop_index("ix_notice_attachments_notice_id", table_name="notice_attachments")
    op.drop_table("notice_attachments")
    op.drop_index("ix_notice_recipients_notice_id", table_name="notice_recipients")
    op.drop_index("ix_notice_recipients_user_read", table_name="notice_recipients")
    op.drop_table("notice_recipients")
    op.drop_index("ix_notices_created_at", table_name="notices")
    op.drop_index("ix_notices_status_published_at", table_name="notices")
    op.drop_table("notices")
