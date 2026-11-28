"""Initial ABDM Integration Service schema

Revision ID: 001
Revises:
Create Date: 2026-11-23

Creates:
  - abdm_schema
  - abha_links table
  - consent_artifacts table
  - abdm_transactions table
  - data_transfer_jobs table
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
    op.execute("CREATE SCHEMA IF NOT EXISTS abdm_schema")

    # -----------------------------------------------------------------
    # abha_links
    # -----------------------------------------------------------------
    op.create_table(
        "abha_links",
        sa.Column("id", UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("patient_id", UUID(as_uuid=True), nullable=False),

        sa.Column("abha_number", sa.String(50), nullable=False),
        sa.Column("abha_address", sa.String(100), nullable=False),
        sa.Column("status", sa.String(50), server_default="linked"),

        sa.Column("profile_data", JSONB, server_default="{}"),
        sa.Column("linked_at", sa.DateTime(timezone=True),
                  server_default=sa.text("NOW()")),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.text("NOW()")),
        schema="abdm_schema",
    )
    op.create_index("idx_abha_tenant", "abha_links", ["tenant_id"], schema="abdm_schema")
    op.create_index("idx_abha_patient", "abha_links", ["patient_id"], schema="abdm_schema")
    op.create_index("idx_abha_number", "abha_links", ["abha_number"], schema="abdm_schema")
    op.create_index("idx_abha_address", "abha_links", ["abha_address"], schema="abdm_schema")

    # -----------------------------------------------------------------
    # consent_artifacts
    # -----------------------------------------------------------------
    op.create_table(
        "consent_artifacts",
        sa.Column("id", UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("patient_id", UUID(as_uuid=True), nullable=False),
        sa.Column("abha_address", sa.String(100), nullable=False),

        sa.Column("consent_request_id", UUID(as_uuid=True), nullable=False),
        sa.Column("consent_artifact_id", sa.String(255), nullable=True),
        sa.Column("status", sa.String(50), server_default="REQUESTED"),
        sa.Column("purpose_code", sa.String(50), server_default="CAREMGT"),
        sa.Column("hi_types", JSONB, server_default="[]"),

        sa.Column("date_range_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("date_range_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("data_erase_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),

        sa.Column("raw_artifact", JSONB, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("NOW()")),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.text("NOW()")),
        schema="abdm_schema",
    )
    op.create_index("idx_ca_tenant", "consent_artifacts", ["tenant_id"], schema="abdm_schema")
    op.create_index("idx_ca_patient", "consent_artifacts", ["patient_id"], schema="abdm_schema")
    op.create_index("idx_ca_status", "consent_artifacts", ["status"], schema="abdm_schema")
    op.create_index("idx_ca_artifact_id", "consent_artifacts", ["consent_artifact_id"], schema="abdm_schema")

    # -----------------------------------------------------------------
    # abdm_transactions
    # -----------------------------------------------------------------
    op.create_table(
        "abdm_transactions",
        sa.Column("id", UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("transaction_id", sa.String(255), nullable=False),
        sa.Column("txn_type", sa.String(100), nullable=False),
        sa.Column("status", sa.String(50), server_default="INITIATED"),

        sa.Column("request_payload", JSONB, server_default="{}"),
        sa.Column("response_payload", JSONB, server_default="{}"),
        sa.Column("error_message", sa.Text, nullable=True),

        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("NOW()")),
        schema="abdm_schema",
    )
    op.create_index("idx_txn_tenant", "abdm_transactions", ["tenant_id"], schema="abdm_schema")
    op.create_index("idx_txn_id", "abdm_transactions", ["transaction_id"], schema="abdm_schema")
    op.create_index("idx_txn_type", "abdm_transactions", ["txn_type"], schema="abdm_schema")
    op.create_index("idx_txn_created", "abdm_transactions", ["created_at"], schema="abdm_schema")

    # -----------------------------------------------------------------
    # data_transfer_jobs
    # -----------------------------------------------------------------
    op.create_table(
        "data_transfer_jobs",
        sa.Column("id", UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("consent_artifact_id", sa.String(255), nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("status", sa.String(50), server_default="INITIATED"),

        sa.Column("our_public_key", sa.Text, nullable=False),
        sa.Column("our_private_key", sa.Text, nullable=False),
        sa.Column("their_public_key", sa.Text, nullable=True),
        sa.Column("nonce", sa.Text, nullable=True),

        sa.Column("data_count", sa.Integer, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("NOW()")),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        schema="abdm_schema",
    )
    op.create_index("idx_dt_tenant", "data_transfer_jobs", ["tenant_id"], schema="abdm_schema")
    op.create_index("idx_dt_consent", "data_transfer_jobs", ["consent_artifact_id"], schema="abdm_schema")
    op.create_index("idx_dt_status", "data_transfer_jobs", ["status"], schema="abdm_schema")


def downgrade() -> None:
    op.drop_table("data_transfer_jobs", schema="abdm_schema")
    op.drop_table("abdm_transactions", schema="abdm_schema")
    op.drop_table("consent_artifacts", schema="abdm_schema")
    op.drop_table("abha_links", schema="abdm_schema")
    op.execute("DROP SCHEMA IF EXISTS abdm_schema CASCADE")

