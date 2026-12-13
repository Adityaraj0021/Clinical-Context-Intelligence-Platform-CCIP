"""Add open-loop follow-up, sourceTrust, review_state, and sensitivity columns to clinical_schema.

Revision ID: 002_clinical_open_loops
Revises: 001_clinical_init
Create Date: 2026-12-13
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "002_clinical_open_loops"
down_revision: Union[str, None] = "001_clinical_init"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "resolved_entities",
        sa.Column("source_trust", sa.String(50), server_default=sa.text("'hospital_verified'")),
        schema="clinical_schema",
    )
    op.add_column(
        "resolved_entities",
        sa.Column("review_state", sa.String(50), server_default=sa.text("'verified'")),
        schema="clinical_schema",
    )
    op.add_column(
        "resolved_entities",
        sa.Column("sensitivity_category", sa.String(50), nullable=True),
        schema="clinical_schema",
    )
    op.create_index("idx_resolved_review_state", "resolved_entities", ["review_state"], schema="clinical_schema")
    op.create_index("idx_resolved_sensitivity", "resolved_entities", ["sensitivity_category"], schema="clinical_schema")

    op.add_column(
        "missing_data_alerts",
        sa.Column("normalized_code", sa.String(100), nullable=True),
        schema="clinical_schema",
    )
    op.add_column(
        "missing_data_alerts",
        sa.Column("code_system", sa.String(50), nullable=True),
        schema="clinical_schema",
    )
    op.add_column(
        "missing_data_alerts",
        sa.Column("risk_tier", sa.String(30), server_default=sa.text("'routine'")),
        schema="clinical_schema",
    )
    op.add_column(
        "missing_data_alerts",
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        schema="clinical_schema",
    )
    op.add_column(
        "missing_data_alerts",
        sa.Column("order_resource_id", postgresql.UUID(as_uuid=True), nullable=True),
        schema="clinical_schema",
    )
    op.add_column(
        "missing_data_alerts",
        sa.Column("nudge_count", sa.Integer, server_default=sa.text("0")),
        schema="clinical_schema",
    )
    op.add_column(
        "missing_data_alerts",
        sa.Column("last_nudged_at", sa.DateTime(timezone=True), nullable=True),
        schema="clinical_schema",
    )
    op.create_index("idx_missing_code", "missing_data_alerts", ["normalized_code"], schema="clinical_schema")
    op.create_index("idx_missing_due_at", "missing_data_alerts", ["due_at"], schema="clinical_schema")


def downgrade() -> None:
    op.drop_index("idx_missing_due_at", table_name="missing_data_alerts", schema="clinical_schema")
    op.drop_index("idx_missing_code", table_name="missing_data_alerts", schema="clinical_schema")
    op.drop_column("missing_data_alerts", "last_nudged_at", schema="clinical_schema")
    op.drop_column("missing_data_alerts", "nudge_count", schema="clinical_schema")
    op.drop_column("missing_data_alerts", "order_resource_id", schema="clinical_schema")
    op.drop_column("missing_data_alerts", "due_at", schema="clinical_schema")
    op.drop_column("missing_data_alerts", "risk_tier", schema="clinical_schema")
    op.drop_column("missing_data_alerts", "code_system", schema="clinical_schema")
    op.drop_column("missing_data_alerts", "normalized_code", schema="clinical_schema")

    op.drop_index("idx_resolved_sensitivity", table_name="resolved_entities", schema="clinical_schema")
    op.drop_index("idx_resolved_review_state", table_name="resolved_entities", schema="clinical_schema")
    op.drop_column("resolved_entities", "sensitivity_category", schema="clinical_schema")
    op.drop_column("resolved_entities", "review_state", schema="clinical_schema")
    op.drop_column("resolved_entities", "source_trust", schema="clinical_schema")
