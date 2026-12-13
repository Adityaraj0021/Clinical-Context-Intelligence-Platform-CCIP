"""Add stigma-safe excluded_categories to abdm_schema.consent_artifacts.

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
        "consent_artifacts",
        sa.Column("excluded_categories", JSONB, server_default=sa.text("'[]'::jsonb")),
        schema="abdm_schema",
    )


def downgrade() -> None:
    op.drop_column("consent_artifacts", "excluded_categories", schema="abdm_schema")
