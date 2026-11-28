"""Initial Notification Service schema

Revision ID: 001
Revises:
Create Date: 2026-11-23

Creates:
  - notif_schema
  - notifications table
  - notification_templates table
  - user_preferences table
  - delivery_logs table
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA IF NOT EXISTS notif_schema")

    # -----------------------------------------------------------------
    # notifications
    # -----------------------------------------------------------------
    op.create_table(
        "notifications",
        sa.Column("id", UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("recipient_id", UUID(as_uuid=True), nullable=True),

        sa.Column("channel", sa.String(50), nullable=False),
        sa.Column("recipient_address", sa.String(255), nullable=False),
        sa.Column("priority", sa.String(20), server_default="normal"),
        sa.Column("status", sa.String(50), server_default="PENDING"),

        sa.Column("template_code", sa.String(100), nullable=True),
        sa.Column("subject", sa.String(255), nullable=True),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column("template_data", JSONB, server_default="{}"),

        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_message", sa.Text, nullable=True),

        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("NOW()")),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.text("NOW()")),
        schema="notif_schema",
    )
    op.create_index("idx_notif_tenant", "notifications", ["tenant_id"], schema="notif_schema")
    op.create_index("idx_notif_recipient", "notifications", ["recipient_id"], schema="notif_schema")
    op.create_index("idx_notif_channel", "notifications", ["channel"], schema="notif_schema")
    op.create_index("idx_notif_status", "notifications", ["status"], schema="notif_schema")
    op.create_index("idx_notif_created", "notifications", ["created_at"], schema="notif_schema")

    # -----------------------------------------------------------------
    # notification_templates
    # -----------------------------------------------------------------
    op.create_table(
        "notification_templates",
        sa.Column("id", UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),

        sa.Column("template_code", sa.String(100), nullable=False, unique=True),
        sa.Column("channel", sa.String(50), nullable=False),
        sa.Column("subject_template", sa.String(255), nullable=True),
        sa.Column("body_template", sa.Text, nullable=False),
        sa.Column("description", sa.Text, nullable=True),

        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("NOW()")),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.text("NOW()")),
        schema="notif_schema",
    )
    op.create_index("idx_tmpl_tenant", "notification_templates", ["tenant_id"], schema="notif_schema")
    op.create_index("idx_tmpl_code", "notification_templates", ["template_code"], schema="notif_schema")

    # -----------------------------------------------------------------
    # user_preferences
    # -----------------------------------------------------------------
    op.create_table(
        "user_preferences",
        sa.Column("id", UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", UUID(as_uuid=True), nullable=False, unique=True),

        sa.Column("email_enabled", sa.Boolean, server_default="true"),
        sa.Column("sms_enabled", sa.Boolean, server_default="true"),
        sa.Column("push_enabled", sa.Boolean, server_default="true"),
        sa.Column("clinical_alerts_enabled", sa.Boolean, server_default="true"),
        sa.Column("consent_notices_enabled", sa.Boolean, server_default="true"),
        sa.Column("digest_frequency", sa.String(20), server_default="immediate"),

        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("NOW()")),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.text("NOW()")),
        schema="notif_schema",
    )
    op.create_index("idx_pref_tenant", "user_preferences", ["tenant_id"], schema="notif_schema")
    op.create_index("idx_pref_user", "user_preferences", ["user_id"], schema="notif_schema")

    # -----------------------------------------------------------------
    # delivery_logs
    # -----------------------------------------------------------------
    op.create_table(
        "delivery_logs",
        sa.Column("id", UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("notification_id", UUID(as_uuid=True), nullable=False),

        sa.Column("channel", sa.String(50), nullable=False),
        sa.Column("recipient", sa.String(255), nullable=False),
        sa.Column("status", sa.String(50), nullable=False),
        sa.Column("provider_response", JSONB, server_default="{}"),

        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("NOW()")),
        schema="notif_schema",
    )
    op.create_index("idx_log_tenant", "delivery_logs", ["tenant_id"], schema="notif_schema")
    op.create_index("idx_log_notif", "delivery_logs", ["notification_id"], schema="notif_schema")
    op.create_index("idx_log_status", "delivery_logs", ["status"], schema="notif_schema")


def downgrade() -> None:
    op.drop_table("delivery_logs", schema="notif_schema")
    op.drop_table("user_preferences", schema="notif_schema")
    op.drop_table("notification_templates", schema="notif_schema")
    op.drop_table("notifications", schema="notif_schema")
    op.execute("DROP SCHEMA IF EXISTS notif_schema CASCADE")

