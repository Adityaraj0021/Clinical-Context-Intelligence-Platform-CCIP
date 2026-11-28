"""Initial GraphRAG Service schema

Revision ID: 001
Revises:
Create Date: 2026-11-23

Creates:
  - graphrag_schema
  - query_history table
  - clinical_summaries table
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
    op.execute("CREATE SCHEMA IF NOT EXISTS graphrag_schema")

    # -----------------------------------------------------------------
    # query_history
    # -----------------------------------------------------------------
    op.create_table(
        "query_history",
        sa.Column("id", UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("patient_id", UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", UUID(as_uuid=True), nullable=True),

        sa.Column("query_text", sa.Text, nullable=False),
        sa.Column("query_type", sa.String(50), server_default="qa"),
        sa.Column("specialty", sa.String(50), nullable=True),

        sa.Column("answer", sa.Text, nullable=False),
        sa.Column("confidence_score", sa.Float, nullable=True),

        sa.Column("graph_context", JSONB, server_default="{}"),
        sa.Column("vector_context", JSONB, server_default="[]"),
        sa.Column("citations", JSONB, server_default="[]"),
        sa.Column("uncertainties", JSONB, server_default="[]"),
        sa.Column("conflicts_detected", JSONB, server_default="[]"),

        sa.Column("llm_model", sa.String(100), nullable=False),
        sa.Column("latency_ms", sa.Integer, nullable=True),
        sa.Column("tokens_used", sa.Integer, nullable=True),

        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("NOW()")),
        schema="graphrag_schema",
    )
    op.create_index("idx_qh_tenant", "query_history", ["tenant_id"], schema="graphrag_schema")
    op.create_index("idx_qh_patient", "query_history", ["patient_id"], schema="graphrag_schema")
    op.create_index("idx_qh_user", "query_history", ["user_id"], schema="graphrag_schema")
    op.create_index("idx_qh_created", "query_history", ["created_at"], schema="graphrag_schema")

    # -----------------------------------------------------------------
    # clinical_summaries
    # -----------------------------------------------------------------
    op.create_table(
        "clinical_summaries",
        sa.Column("id", UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("patient_id", UUID(as_uuid=True), nullable=False),

        sa.Column("specialty", sa.String(50), server_default="general"),
        sa.Column("summary_text", sa.Text, nullable=False),
        sa.Column("key_findings", JSONB, server_default="[]"),
        sa.Column("active_conditions", JSONB, server_default="[]"),
        sa.Column("current_medications", JSONB, server_default="[]"),
        sa.Column("risk_factors", JSONB, server_default="[]"),
        sa.Column("missing_data_alerts", JSONB, server_default="[]"),

        sa.Column("citations", JSONB, server_default="[]"),
        sa.Column("llm_model", sa.String(100), nullable=False),

        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("NOW()")),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.text("NOW()")),
        schema="graphrag_schema",
    )
    op.create_index("idx_cs_tenant", "clinical_summaries", ["tenant_id"], schema="graphrag_schema")
    op.create_index("idx_cs_patient", "clinical_summaries", ["patient_id"], schema="graphrag_schema")
    op.create_index("idx_cs_specialty", "clinical_summaries", ["specialty"], schema="graphrag_schema")
    op.create_index("idx_cs_created", "clinical_summaries", ["created_at"], schema="graphrag_schema")


def downgrade() -> None:
    op.drop_table("clinical_summaries", schema="graphrag_schema")
    op.drop_table("query_history", schema="graphrag_schema")
    op.execute("DROP SCHEMA IF EXISTS graphrag_schema CASCADE")

