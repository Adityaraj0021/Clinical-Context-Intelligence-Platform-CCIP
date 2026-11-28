"""initial patient schema

Revision ID: 001
Revises: None
Create Date: 2026-11-01
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID, JSONB, ARRAY

revision: str = "001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Create schema
    op.execute("CREATE SCHEMA IF NOT EXISTS patient_schema")

    # Patient profiles table
    op.create_table(
        "patient_profiles",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("user_id", UUID(as_uuid=True), nullable=False, unique=True),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("abha_number", sa.String(50)),
        sa.Column("abha_address", sa.String(255)),
        sa.Column("first_name", sa.String(100), nullable=False),
        sa.Column("last_name", sa.String(100)),
        sa.Column("date_of_birth", sa.DateTime()),
        sa.Column("gender", sa.String(20)),
        sa.Column("blood_group", sa.String(10)),
        sa.Column("contact_phone", sa.String(20)),
        sa.Column("contact_email", sa.String(255)),
        sa.Column("address", JSONB),
        sa.Column("emergency_contacts", JSONB, server_default=sa.text("'[]'::jsonb")),
        sa.Column("metadata", JSONB, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        schema="patient_schema",
    )
    op.create_index("idx_patient_abha", "patient_profiles", ["abha_number"], schema="patient_schema")
    op.create_index("idx_patient_tenant", "patient_profiles", ["tenant_id"], schema="patient_schema")
    op.create_index("idx_patient_user", "patient_profiles", ["user_id"], schema="patient_schema")

    # Consents table
    op.create_table(
        "consents",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("patient_id", UUID(as_uuid=True), sa.ForeignKey("patient_schema.patient_profiles.id"), nullable=False),
        sa.Column("granted_to_user_id", UUID(as_uuid=True)),
        sa.Column("granted_to_org_id", UUID(as_uuid=True)),
        sa.Column("consent_type", sa.String(50), nullable=False),
        sa.Column("purpose", sa.String(100)),
        sa.Column("hi_types", ARRAY(sa.String)),
        sa.Column("date_range_from", sa.DateTime(timezone=True)),
        sa.Column("date_range_to", sa.DateTime(timezone=True)),
        sa.Column("expiry_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(30), server_default=sa.text("'requested'")),
        sa.Column("abdm_consent_id", sa.String(255)),
        sa.Column("abdm_consent_artifact", JSONB),
        sa.Column("metadata", JSONB, server_default=sa.text("'{}'::jsonb")),
        sa.Column("granted_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        schema="patient_schema",
    )
    op.create_index("idx_consent_patient", "consents", ["patient_id"], schema="patient_schema")
    op.create_index("idx_consent_status", "consents", ["status"], schema="patient_schema")


def downgrade() -> None:
    op.drop_table("consents", schema="patient_schema")
    op.drop_table("patient_profiles", schema="patient_schema")
    op.execute("DROP SCHEMA IF EXISTS patient_schema CASCADE")

