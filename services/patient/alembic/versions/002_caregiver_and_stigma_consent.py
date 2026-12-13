"""Add caregiver_permissions and stigma-safe excluded_categories columns to patient_schema.consents.

Revision ID: 002
Revises: 001
Create Date: 2026-12-13
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "consents",
        sa.Column("excluded_categories", JSONB, server_default=sa.text("'[]'::jsonb")),
        schema="patient_schema",
    )
    op.add_column(
        "consents",
        sa.Column("caregiver_permissions", JSONB, server_default=sa.text("'{}'::jsonb")),
        schema="patient_schema",
    )


def downgrade() -> None:
    op.drop_column("consents", "caregiver_permissions", schema="patient_schema")
    op.drop_column("consents", "excluded_categories", schema="patient_schema")
