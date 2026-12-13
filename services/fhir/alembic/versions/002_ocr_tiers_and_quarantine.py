"""Add 3-tier OCR provenance, quarantine review_state, and sensitivity columns to fhir_resources.

Revision ID: 002_fhir_ocr_quarantine
Revises: 001_fhir_init
Create Date: 2026-12-13
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "002_fhir_ocr_quarantine"
down_revision: Union[str, None] = "001_fhir_init"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "fhir_resources",
        sa.Column("source_trust", sa.String(50), server_default=sa.text("'hospital_verified'")),
        schema="fhir_schema",
    )
    op.add_column(
        "fhir_resources",
        sa.Column("review_state", sa.String(50), server_default=sa.text("'verified'")),
        schema="fhir_schema",
    )
    op.add_column(
        "fhir_resources",
        sa.Column("extraction_tier", sa.String(30), nullable=True),
        schema="fhir_schema",
    )
    op.add_column(
        "fhir_resources",
        sa.Column("extraction_confidence", sa.Float, nullable=True),
        schema="fhir_schema",
    )
    op.add_column(
        "fhir_resources",
        sa.Column("sensitivity_category", sa.String(50), nullable=True),
        schema="fhir_schema",
    )
    op.add_column(
        "fhir_resources",
        sa.Column("clinical_recorded_at", sa.DateTime(timezone=True), nullable=True),
        schema="fhir_schema",
    )
    op.create_index("idx_resource_review_state", "fhir_resources", ["review_state"], schema="fhir_schema")
    op.create_index("idx_resource_sensitivity", "fhir_resources", ["sensitivity_category"], schema="fhir_schema")


def downgrade() -> None:
    op.drop_index("idx_resource_sensitivity", table_name="fhir_resources", schema="fhir_schema")
    op.drop_index("idx_resource_review_state", table_name="fhir_resources", schema="fhir_schema")
    op.drop_column("fhir_resources", "clinical_recorded_at", schema="fhir_schema")
    op.drop_column("fhir_resources", "sensitivity_category", schema="fhir_schema")
    op.drop_column("fhir_resources", "extraction_confidence", schema="fhir_schema")
    op.drop_column("fhir_resources", "extraction_tier", schema="fhir_schema")
    op.drop_column("fhir_resources", "review_state", schema="fhir_schema")
    op.drop_column("fhir_resources", "source_trust", schema="fhir_schema")
