"""Seed NOTICE_BOARD_PUBLISHED email template.

Revision ID: 0006_notice_board_template
Revises: 0005_employee_invitation_copy
"""

import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_notice_board_template"
down_revision: str | Sequence[str] | None = "0005_employee_invitation_copy"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    from app.commands.seed_templates import DEFAULT_TEMPLATES

    template = next(
        item
        for item in DEFAULT_TEMPLATES
        if item["template_key"] == "NOTICE_BOARD_PUBLISHED"
    )
    op.execute(
        sa.text(
            """
            INSERT INTO email_templates
            (id, template_key, name, subject, body_html, body_text, description,
             required_variables, allow_custom_subject, is_active, created_at, updated_at)
            VALUES (
                gen_random_uuid(),
                :template_key,
                :name,
                :subject,
                :body_html,
                :body_text,
                :description,
                CAST(:required_variables AS jsonb),
                :allow_custom_subject,
                true,
                now(),
                now()
            )
            ON CONFLICT (template_key) DO UPDATE SET
                name = EXCLUDED.name,
                subject = EXCLUDED.subject,
                body_html = EXCLUDED.body_html,
                body_text = EXCLUDED.body_text,
                description = EXCLUDED.description,
                required_variables = EXCLUDED.required_variables,
                allow_custom_subject = EXCLUDED.allow_custom_subject,
                is_active = true,
                updated_at = now()
            """
        ).bindparams(
            template_key=template["template_key"],
            name=template["name"],
            subject=template["subject"],
            body_html=template["body_html"],
            body_text=template["body_text"],
            description=template["description"],
            required_variables=json.dumps(template["required_variables"]),
            allow_custom_subject=template.get("allow_custom_subject", True),
        )
    )


def downgrade() -> None:
    op.execute(
        "DELETE FROM email_templates WHERE template_key = 'NOTICE_BOARD_PUBLISHED'"
    )
