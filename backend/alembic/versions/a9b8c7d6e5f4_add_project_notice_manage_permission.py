"""Add project-scoped notice management permission for project managers."""

from collections.abc import Sequence

from alembic import op

revision: str = "a9b8c7d6e5f4"
down_revision: str | Sequence[str] | None = "f7a8b9c0d1e2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO public.permissions
        (id, permission_code, permission_name, module_name, description, is_active, is_deleted)
        VALUES
        (
            gen_random_uuid(),
            'notices.project.manage',
            'Manage project notices',
            'notices',
            'Create, publish, monitor deliveries, and deactivate notices scoped to managed project members',
            true,
            false
        )
        ON CONFLICT (permission_code) DO NOTHING
        """
    )

    op.execute(
        """
        INSERT INTO public.role_permissions (id, role_id, permission_id)
        SELECT gen_random_uuid(), r.id, p.id
        FROM public.roles r
        JOIN public.permissions p ON p.permission_code IN ('notices.project.manage', 'notices.view')
        WHERE r.is_deleted = false
          AND r.is_active = true
          AND upper(trim(r.role_code)) IN ('MANAGER', 'PROJECT_MANAGER', 'PROJECT MANAGER')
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
          AND upper(trim(r.role_code)) IN ('MANAGER', 'PROJECT_MANAGER', 'PROJECT MANAGER')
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
                UNION SELECT 'notices.project.manage'
            ) AS merged
        )
        WHERE r.is_deleted = false
          AND r.is_active = true
          AND upper(trim(r.role_code)) IN ('MANAGER', 'PROJECT_MANAGER', 'PROJECT MANAGER')
        """
    )


def downgrade() -> None:
    op.execute(
        """
        UPDATE public.roles
        SET permissions = (
            CASE WHEN jsonb_typeof(permissions) = 'array' THEN permissions ELSE '[]'::jsonb END
        ) - 'notices.project.manage'
        """
    )
    op.execute(
        """
        DELETE FROM public.role_permissions rp
        USING public.permissions p
        WHERE rp.permission_id = p.id
          AND p.permission_code = 'notices.project.manage'
        """
    )
    op.execute(
        "DELETE FROM public.permissions WHERE permission_code = 'notices.project.manage'"
    )
