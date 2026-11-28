"""Initial Vector Service schema

Revision ID: 001
Revises:
Create Date: 2026-11-23

Creates:
  - vector_schema (PostgreSQL schema for metadata)
  - vector_records table
  - embedding_jobs table
  - search_logs table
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
    op.execute("CREATE SCHEMA IF NOT EXISTS vector_schema")

    # -----------------------------------------------------------------
    # vector_records
    # -----------------------------------------------------------------
    op.create_table(
        "vector_records",
        sa.Column("id", UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("patient_id", UUID(as_uuid=True), nullable=True),

        sa.Column("source_id", sa.String(255), nullable=False),
        sa.Column("source_service", sa.String(50), nullable=False),
        sa.Column("entity_type", sa.String(50), nullable=False),

        sa.Column("qdrant_point_id", sa.String(255), nullable=False, unique=True),
        sa.Column("collection_name", sa.String(100), nullable=False),

        sa.Column("text_content", sa.Text, nullable=False),
        sa.Column("text_hash", sa.String(64), nullable=False),
        sa.Column("text_length", sa.Integer, nullable=True),

        sa.Column("embedding_model", sa.String(100), nullable=False),
        sa.Column("embedding_dimensions", sa.Integer, nullable=False),
        sa.Column("embedding_provider", sa.String(50), nullable=False),

        sa.Column("payload", JSONB, server_default="{}"),
        sa.Column("is_active", sa.Boolean, server_default="true"),
        sa.Column("last_embedded_at", sa.DateTime(timezone=True),
                  server_default=sa.text("NOW()")),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("NOW()")),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.text("NOW()")),
        schema="vector_schema",
    )
    op.create_index("idx_vec_tenant", "vector_records", ["tenant_id"], schema="vector_schema")
    op.create_index("idx_vec_patient", "vector_records", ["patient_id"], schema="vector_schema")
    op.create_index("idx_vec_entity_type", "vector_records", ["entity_type"], schema="vector_schema")
    op.create_index("idx_vec_source", "vector_records", ["source_id"], schema="vector_schema")
    op.create_index("idx_vec_qdrant", "vector_records", ["qdrant_point_id"], schema="vector_schema")
    op.create_index("idx_vec_active", "vector_records", ["is_active"], schema="vector_schema")
    op.create_index("idx_vec_hash", "vector_records", ["text_hash"], schema="vector_schema")

    # -----------------------------------------------------------------
    # embedding_jobs
    # -----------------------------------------------------------------
    op.create_table(
        "embedding_jobs",
        sa.Column("id", UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("patient_id", UUID(as_uuid=True), nullable=True),

        sa.Column("job_type", sa.String(50), nullable=False),
        sa.Column("status", sa.String(50), server_default="pending"),

        sa.Column("total_items", sa.Integer, server_default="0"),
        sa.Column("items_processed", sa.Integer, server_default="0"),
        sa.Column("items_failed", sa.Integer, server_default="0"),
        sa.Column("vectors_created", sa.Integer, server_default="0"),

        sa.Column("error_message", sa.Text, nullable=True),
        sa.Column("error_details", JSONB, nullable=True),

        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_seconds", sa.Integer, nullable=True),

        sa.Column("metadata", JSONB, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("NOW()")),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.text("NOW()")),
        schema="vector_schema",
    )
    op.create_index("idx_job_tenant", "embedding_jobs", ["tenant_id"], schema="vector_schema")
    op.create_index("idx_job_status", "embedding_jobs", ["status"], schema="vector_schema")
    op.create_index("idx_job_type", "embedding_jobs", ["job_type"], schema="vector_schema")
    op.create_index("idx_job_created", "embedding_jobs", ["created_at"], schema="vector_schema")

    # -----------------------------------------------------------------
    # search_logs
    # -----------------------------------------------------------------
    op.create_table(
        "search_logs",
        sa.Column("id", UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("patient_id", UUID(as_uuid=True), nullable=True),
        sa.Column("user_id", UUID(as_uuid=True), nullable=True),

        sa.Column("query_text", sa.Text, nullable=False),
        sa.Column("entity_type_filter", sa.String(50), nullable=True),
        sa.Column("top_k", sa.Integer, server_default="10"),
        sa.Column("score_threshold", sa.Float, nullable=True),

        sa.Column("result_count", sa.Integer, server_default="0"),
        sa.Column("top_score", sa.Float, nullable=True),
        sa.Column("execution_time_ms", sa.Integer, nullable=True),

        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("NOW()")),
        schema="vector_schema",
    )
    op.create_index("idx_search_tenant", "search_logs", ["tenant_id"], schema="vector_schema")
    op.create_index("idx_search_patient", "search_logs", ["patient_id"], schema="vector_schema")
    op.create_index("idx_search_created", "search_logs", ["created_at"], schema="vector_schema")


def downgrade() -> None:
    op.drop_table("search_logs", schema="vector_schema")
    op.drop_table("embedding_jobs", schema="vector_schema")
    op.drop_table("vector_records", schema="vector_schema")
    op.execute("DROP SCHEMA IF EXISTS vector_schema CASCADE")

