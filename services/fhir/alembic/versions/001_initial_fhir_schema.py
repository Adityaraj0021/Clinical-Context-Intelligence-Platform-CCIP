"""Initial FHIR schema

Revision ID: 001_fhir_init
Revises: 
Create Date: 2026-11-01

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '001_fhir_init'
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Create schema
    op.execute("CREATE SCHEMA IF NOT EXISTS fhir_schema")

    # Create fhir_bundles table
    op.create_table(
        'fhir_bundles',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('bundle_type', sa.String(50), nullable=False),
        sa.Column('bundle_id', sa.String(100)),
        sa.Column('timestamp', sa.DateTime(timezone=True)),
        sa.Column('patient_id', postgresql.UUID(as_uuid=True)),
        sa.Column('organization_id', postgresql.UUID(as_uuid=True)),
        sa.Column('resource_count', sa.Integer, default=0),
        sa.Column('minio_path', sa.String(500)),
        sa.Column('status', sa.String(20), default='ingested'),
        sa.Column('metadata', postgresql.JSONB, default=sa.text("'{}'")),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        schema='fhir_schema'
    )

    # Create indexes for fhir_bundles
    op.create_index('idx_bundle_tenant', 'fhir_bundles', ['tenant_id'], schema='fhir_schema')
    op.create_index('idx_bundle_type', 'fhir_bundles', ['bundle_type'], schema='fhir_schema')
    op.create_index('idx_bundle_patient', 'fhir_bundles', ['patient_id'], schema='fhir_schema')
    op.create_index('idx_bundle_org', 'fhir_bundles', ['organization_id'], schema='fhir_schema')
    op.create_index('idx_bundle_status', 'fhir_bundles', ['status'], schema='fhir_schema')
    op.create_index('idx_bundle_created', 'fhir_bundles', ['created_at'], schema='fhir_schema')

    # Create fhir_resources table
    op.create_table(
        'fhir_resources',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('bundle_id', postgresql.UUID(as_uuid=True)),
        sa.Column('resource_type', sa.String(50), nullable=False),
        sa.Column('resource_id', sa.String(100)),
        sa.Column('patient_id', postgresql.UUID(as_uuid=True)),
        sa.Column('organization_id', postgresql.UUID(as_uuid=True)),
        sa.Column('encounter_id', sa.String(100)),
        sa.Column('recorded_date', sa.DateTime(timezone=True)),
        sa.Column('resource_data', postgresql.JSONB, nullable=False),
        sa.Column('status', sa.String(20)),
        sa.Column('metadata', postgresql.JSONB, default=sa.text("'{}'")),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        sa.ForeignKeyConstraint(['bundle_id'], ['fhir_schema.fhir_bundles.id']),
        schema='fhir_schema'
    )

    # Create indexes for fhir_resources
    op.create_index('idx_resource_tenant', 'fhir_resources', ['tenant_id'], schema='fhir_schema')
    op.create_index('idx_resource_bundle', 'fhir_resources', ['bundle_id'], schema='fhir_schema')
    op.create_index('idx_resource_type', 'fhir_resources', ['resource_type'], schema='fhir_schema')
    op.create_index('idx_resource_patient', 'fhir_resources', ['patient_id'], schema='fhir_schema')
    op.create_index('idx_resource_org', 'fhir_resources', ['organization_id'], schema='fhir_schema')
    op.create_index('idx_resource_encounter', 'fhir_resources', ['encounter_id'], schema='fhir_schema')
    op.create_index('idx_resource_date', 'fhir_resources', ['recorded_date'], schema='fhir_schema')
    op.create_index('idx_resource_created', 'fhir_resources', ['created_at'], schema='fhir_schema')

    # Create GIN index for JSONB resource_data full-text search
    op.execute("""
        CREATE INDEX idx_resource_data_gin 
        ON fhir_schema.fhir_resources 
        USING gin (resource_data jsonb_path_ops)
    """)


def downgrade() -> None:
    op.drop_table('fhir_resources', schema='fhir_schema')
    op.drop_table('fhir_bundles', schema='fhir_schema')
    op.execute("DROP SCHEMA IF EXISTS fhir_schema CASCADE")
