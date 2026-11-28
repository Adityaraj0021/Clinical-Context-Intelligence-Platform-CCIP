"""Initial Audit Service schema

Revision ID: 001
Revises:
Create Date: 2026-11-23

Creates:
  - audit_schema
  - audit_logs table
  - compliance_reports table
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
    op.execute("CREATE SCHEMA IF NOT EXISTS audit_schema")

    # -----------------------------------------------------------------
    # audit_logs
    # -----------------------------------------------------------------
    op.create_table(
        "audit_logs",
        sa.Column("id", UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("patient_id", UUID(as_uuid=True), nullable=True),

        sa.Column("user_id", UUID(as_uuid=True), nullable=False),
        sa.Column("user_role", sa.String(50), nullable=True),

        sa.Column("action", sa.String(50), nullable=False),
        sa.Column("resource_type", sa.String(50), nullable=False),
        sa.Column("resource_id", sa.String(255), nullable=True),
        sa.Column("purpose", sa.String(50), server_default="TREATMENT"),

        sa.Column("ip_address", sa.String(45), nullable=True),
        sa.Column("user_agent", sa.Text, nullable=True),
        sa.Column("details", JSONB, server_default="{}"),

        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("NOW()")),
        schema="audit_schema",
    )
    op.create_index("idx_al_tenant", "audit_logs", ["tenant_id"], schema="audit_schema")
    op.create_index("idx_al_patient", "audit_logs", ["patient_id"], schema="audit_schema")
    op.create_index("idx_al_user", "audit_logs", ["user_id"], schema="audit_schema")
    op.create_index("idx_al_action", "audit_logs", ["action"], schema="audit_schema")
    op.create_index("idx_al_resource", "audit_logs", ["resource_type"], schema="audit_schema")
    op.create_index("idx_al_created", "audit_logs", ["created_at"], schema="audit_schema")

    # -----------------------------------------------------------------
    # compliance_reports
    # -----------------------------------------------------------------
    op.create_table(
        "compliance_reports",
        sa.Column("id", UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),

        sa.Column("report_type", sa.String(50), nullable=False),
        sa.Column("generated_by", UUID(as_uuid=True), nullable=False),
        sa.Column("date_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("date_to", sa.DateTime(timezone=True), nullable=False),

        sa.Column("total_events", sa.Integer, server_default="0"),
        sa.Column("summary_data", JSONB, server_default="{}"),

        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("NOW()")),
        schema="audit_schema",
    )
    op.create_index("idx_cr_tenant", "compliance_reports", ["tenant_id"], schema="audit_schema")
    op.create_index("idx_cr_type", "compliance_reports", ["report_type"], schema="audit_schema")
    op.create_index("idx_cr_created", "compliance_reports", ["created_at"], schema="audit_schema")


def downgrade() -> None:
    op.drop_table("compliance_reports", schema="audit_schema")
    op.drop_table("audit_logs", schema="audit_schema")
    op.execute("DROP SCHEMA IF EXISTS audit_schema CASCADE")

