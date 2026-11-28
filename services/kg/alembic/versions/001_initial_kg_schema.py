"""Initial Knowledge Graph Service schema

Revision ID: 001
Revises:
Create Date: 2026-11-23

Creates:
  - kg_schema (PostgreSQL schema for metadata)
  - graph_sync_jobs table
  - graph_queries table
  - graph_nodes table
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
    # Create schema
    op.execute("CREATE SCHEMA IF NOT EXISTS kg_schema")

    # -----------------------------------------------------------------
    # graph_sync_jobs
    # -----------------------------------------------------------------
    op.create_table(
        "graph_sync_jobs",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("patient_id", UUID(as_uuid=True), nullable=True),

        sa.Column("job_type", sa.String(50), nullable=False),
        sa.Column("status", sa.String(50), server_default="pending"),

        sa.Column("entities_processed", sa.Integer, server_default="0"),
        sa.Column("nodes_created", sa.Integer, server_default="0"),
        sa.Column("nodes_updated", sa.Integer, server_default="0"),
        sa.Column("relationships_created", sa.Integer, server_default="0"),

        sa.Column("error_message", sa.Text, nullable=True),
        sa.Column("error_details", JSONB, nullable=True),

        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_seconds", sa.Integer, nullable=True),

        sa.Column("metadata", JSONB, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("NOW()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("NOW()"), onupdate=sa.text("NOW()")),
        schema="kg_schema",
    )
    op.create_index("idx_sync_tenant", "graph_sync_jobs", ["tenant_id"], schema="kg_schema")
    op.create_index("idx_sync_patient", "graph_sync_jobs", ["patient_id"], schema="kg_schema")
    op.create_index("idx_sync_status", "graph_sync_jobs", ["status"], schema="kg_schema")
    op.create_index("idx_sync_created", "graph_sync_jobs", ["created_at"], schema="kg_schema")

    # -----------------------------------------------------------------
    # graph_queries
    # -----------------------------------------------------------------
    op.create_table(
        "graph_queries",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),

        sa.Column("query_type", sa.String(50), nullable=False),
        sa.Column("query_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("cypher_query", sa.Text, nullable=False),
        sa.Column("parameters", JSONB, nullable=True),

        sa.Column("execution_count", sa.Integer, server_default="0"),
        sa.Column("avg_execution_time_ms", sa.Integer, nullable=True),
        sa.Column("last_execution_time_ms", sa.Integer, nullable=True),

        sa.Column("is_cached", sa.Boolean, server_default="false"),
        sa.Column("cache_key", sa.String(255), nullable=True),
        sa.Column("cache_ttl_seconds", sa.Integer, nullable=True),

        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("NOW()")),
        sa.Column("last_executed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("NOW()")),
        schema="kg_schema",
    )
    op.create_index("idx_query_tenant", "graph_queries", ["tenant_id"], schema="kg_schema")
    op.create_index("idx_query_type", "graph_queries", ["query_type"], schema="kg_schema")
    op.create_index("idx_query_cached", "graph_queries", ["is_cached"], schema="kg_schema")

    # -----------------------------------------------------------------
    # graph_nodes
    # -----------------------------------------------------------------
    op.create_table(
        "graph_nodes",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),

        sa.Column("neo4j_element_id", sa.String(255), nullable=False, unique=True),
        sa.Column("node_type", sa.String(50), nullable=False),
        sa.Column("labels", JSONB, nullable=True),

        sa.Column("source_entity_id", UUID(as_uuid=True), nullable=True),
        sa.Column("source_service", sa.String(50), nullable=True),

        sa.Column("is_active", sa.Boolean, server_default="true"),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), server_default=sa.text("NOW()")),

        sa.Column("properties_summary", JSONB, nullable=True),
        sa.Column("metadata", JSONB, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("NOW()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("NOW()")),
        schema="kg_schema",
    )
    op.create_index("idx_node_tenant", "graph_nodes", ["tenant_id"], schema="kg_schema")
    op.create_index("idx_node_neo4j", "graph_nodes", ["neo4j_element_id"], schema="kg_schema")
    op.create_index("idx_node_type", "graph_nodes", ["node_type"], schema="kg_schema")
    op.create_index("idx_node_source", "graph_nodes", ["source_entity_id"], schema="kg_schema")


def downgrade() -> None:
    op.drop_table("graph_nodes", schema="kg_schema")
    op.drop_table("graph_queries", schema="kg_schema")
    op.drop_table("graph_sync_jobs", schema="kg_schema")
    op.execute("DROP SCHEMA IF EXISTS kg_schema CASCADE")

