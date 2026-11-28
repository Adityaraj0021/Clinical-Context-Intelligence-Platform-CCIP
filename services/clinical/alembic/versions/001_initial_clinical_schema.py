"""Initial clinical schema

Revision ID: 001_clinical_init
Revises: 
Create Date: 2026-11-02

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '001_clinical_init'
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Create schema
    op.execute("CREATE SCHEMA IF NOT EXISTS clinical_schema")

    # Create resolved_entities table
    op.create_table(
        'resolved_entities',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('patient_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('entity_type', sa.String(50), nullable=False),
        sa.Column('standard_code', sa.String(100)),
        sa.Column('standard_system', sa.String(100)),
        sa.Column('display_name', sa.String(500), nullable=False),
        sa.Column('normalized_data', postgresql.JSONB, nullable=False),
        sa.Column('confidence_score', sa.Float, default=1.0),
        sa.Column('source_count', sa.Integer, default=1),
        sa.Column('onset_date', sa.DateTime(timezone=True)),
        sa.Column('resolved_date', sa.DateTime(timezone=True)),
        sa.Column('status', sa.String(50), default='active'),
        sa.Column('severity', sa.String(50)),
        sa.Column('has_conflicts', sa.Boolean, default=False),
        sa.Column('has_missing_data', sa.Boolean, default=False),
        sa.Column('uncertainty_score', sa.Float),
        sa.Column('last_resolved_at', sa.DateTime(timezone=True)),
        sa.Column('resolved_by', sa.String(100)),
        sa.Column('metadata', postgresql.JSONB, default=sa.text("'{}'")),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        schema='clinical_schema'
    )

    # Indexes for resolved_entities
    op.create_index('idx_resolved_tenant', 'resolved_entities', ['tenant_id'], schema='clinical_schema')
    op.create_index('idx_resolved_patient', 'resolved_entities', ['patient_id'], schema='clinical_schema')
    op.create_index('idx_resolved_type', 'resolved_entities', ['entity_type'], schema='clinical_schema')
    op.create_index('idx_resolved_code', 'resolved_entities', ['standard_code'], schema='clinical_schema')
    op.create_index('idx_resolved_status', 'resolved_entities', ['status'], schema='clinical_schema')

    # Create entity_links table
    op.create_table(
        'entity_links',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('resolved_entity_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('source_resource_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('source_resource_type', sa.String(50), nullable=False),
        sa.Column('source_organization_id', postgresql.UUID(as_uuid=True)),
        sa.Column('source_organization_name', sa.String(255)),
        sa.Column('confidence_score', sa.Float, nullable=False),
        sa.Column('match_method', sa.String(50)),
        sa.Column('match_reason', sa.Text),
        sa.Column('is_primary', sa.Boolean, default=False),
        sa.Column('status', sa.String(50), default='active'),
        sa.Column('linked_at', sa.DateTime(timezone=True)),
        sa.Column('linked_by', sa.String(100)),
        sa.Column('metadata', postgresql.JSONB, default=sa.text("'{}'")),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        sa.ForeignKeyConstraint(['resolved_entity_id'], ['clinical_schema.resolved_entities.id']),
        schema='clinical_schema'
    )

    # Indexes for entity_links
    op.create_index('idx_link_resolved', 'entity_links', ['resolved_entity_id'], schema='clinical_schema')
    op.create_index('idx_link_source', 'entity_links', ['source_resource_id'], schema='clinical_schema')
    op.create_index('idx_link_confidence', 'entity_links', ['confidence_score'], schema='clinical_schema')
    op.create_unique_constraint('uq_resolved_source', 'entity_links', 
                                ['resolved_entity_id', 'source_resource_id'], schema='clinical_schema')

    # Create duplicates table
    op.create_table(
        'duplicates',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('patient_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('resource_1_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('resource_2_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('resource_type', sa.String(50), nullable=False),
        sa.Column('org_1_id', postgresql.UUID(as_uuid=True)),
        sa.Column('org_2_id', postgresql.UUID(as_uuid=True)),
        sa.Column('is_cross_hospital', sa.Boolean, default=False),
        sa.Column('similarity_score', sa.Float, nullable=False),
        sa.Column('similarity_method', sa.String(50)),
        sa.Column('matching_fields', postgresql.ARRAY(sa.String)),
        sa.Column('differing_fields', postgresql.ARRAY(sa.String)),
        sa.Column('comparison_data', postgresql.JSONB),
        sa.Column('status', sa.String(50), default='pending'),
        sa.Column('resolution_action', sa.String(50)),
        sa.Column('resolved_by', postgresql.UUID(as_uuid=True)),
        sa.Column('resolved_at', sa.DateTime(timezone=True)),
        sa.Column('resolution_notes', sa.Text),
        sa.Column('detected_at', sa.DateTime(timezone=True)),
        sa.Column('detection_algorithm', sa.String(100)),
        sa.Column('metadata', postgresql.JSONB, default=sa.text("'{}'")),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        schema='clinical_schema'
    )

    # Indexes for duplicates
    op.create_index('idx_dup_tenant', 'duplicates', ['tenant_id'], schema='clinical_schema')
    op.create_index('idx_dup_patient', 'duplicates', ['patient_id'], schema='clinical_schema')
    op.create_index('idx_dup_status', 'duplicates', ['status'], schema='clinical_schema')
    op.create_index('idx_dup_similarity', 'duplicates', ['similarity_score'], schema='clinical_schema')

    # Create conflicts table
    op.create_table(
        'conflicts',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('patient_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('resolved_entity_id', postgresql.UUID(as_uuid=True)),
        sa.Column('conflict_type', sa.String(50), nullable=False),
        sa.Column('field_name', sa.String(100), nullable=False),
        sa.Column('conflicting_values', postgresql.JSONB, nullable=False),
        sa.Column('severity', sa.String(50), default='medium'),
        sa.Column('clinical_impact', sa.String(50)),
        sa.Column('description', sa.Text),
        sa.Column('recommendation', sa.Text),
        sa.Column('status', sa.String(50), default='open'),
        sa.Column('resolved_value', postgresql.JSONB),
        sa.Column('resolved_by', postgresql.UUID(as_uuid=True)),
        sa.Column('resolved_at', sa.DateTime(timezone=True)),
        sa.Column('resolution_notes', sa.Text),
        sa.Column('detected_at', sa.DateTime(timezone=True)),
        sa.Column('detection_algorithm', sa.String(100)),
        sa.Column('requires_human_review', sa.Boolean, default=True),
        sa.Column('metadata', postgresql.JSONB, default=sa.text("'{}'")),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        sa.ForeignKeyConstraint(['resolved_entity_id'], ['clinical_schema.resolved_entities.id']),
        schema='clinical_schema'
    )

    # Indexes for conflicts
    op.create_index('idx_conflict_tenant', 'conflicts', ['tenant_id'], schema='clinical_schema')
    op.create_index('idx_conflict_patient', 'conflicts', ['patient_id'], schema='clinical_schema')
    op.create_index('idx_conflict_entity', 'conflicts', ['resolved_entity_id'], schema='clinical_schema')
    op.create_index('idx_conflict_status', 'conflicts', ['status'], schema='clinical_schema')
    op.create_index('idx_conflict_severity', 'conflicts', ['severity'], schema='clinical_schema')

    # Create missing_data_alerts table
    op.create_table(
        'missing_data_alerts',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('patient_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('data_type', sa.String(50), nullable=False),
        sa.Column('expected_field', sa.String(100)),
        sa.Column('context', sa.String(500)),
        sa.Column('priority', sa.String(50), default='medium'),
        sa.Column('clinical_impact', sa.Text),
        sa.Column('detected_reason', sa.Text),
        sa.Column('detection_method', sa.String(100)),
        sa.Column('expected_date_range_start', sa.DateTime(timezone=True)),
        sa.Column('expected_date_range_end', sa.DateTime(timezone=True)),
        sa.Column('last_known_date', sa.DateTime(timezone=True)),
        sa.Column('status', sa.String(50), default='open'),
        sa.Column('resolved_by', postgresql.UUID(as_uuid=True)),
        sa.Column('resolved_at', sa.DateTime(timezone=True)),
        sa.Column('resolution_notes', sa.Text),
        sa.Column('found_resource_id', postgresql.UUID(as_uuid=True)),
        sa.Column('detected_at', sa.DateTime(timezone=True)),
        sa.Column('metadata', postgresql.JSONB, default=sa.text("'{}'")),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        schema='clinical_schema'
    )

    # Indexes for missing_data_alerts
    op.create_index('idx_missing_tenant', 'missing_data_alerts', ['tenant_id'], schema='clinical_schema')
    op.create_index('idx_missing_patient', 'missing_data_alerts', ['patient_id'], schema='clinical_schema')
    op.create_index('idx_missing_type', 'missing_data_alerts', ['data_type'], schema='clinical_schema')
    op.create_index('idx_missing_priority', 'missing_data_alerts', ['priority'], schema='clinical_schema')
    op.create_index('idx_missing_status', 'missing_data_alerts', ['status'], schema='clinical_schema')


def downgrade() -> None:
    op.drop_table('missing_data_alerts', schema='clinical_schema')
    op.drop_table('conflicts', schema='clinical_schema')
    op.drop_table('duplicates', schema='clinical_schema')
    op.drop_table('entity_links', schema='clinical_schema')
    op.drop_table('resolved_entities', schema='clinical_schema')
    op.execute("DROP SCHEMA IF EXISTS clinical_schema CASCADE")
