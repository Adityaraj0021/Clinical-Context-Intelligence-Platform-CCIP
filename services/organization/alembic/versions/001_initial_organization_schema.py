"""Initial organization schema

Revision ID: 001_org_init
Revises: 
Create Date: 2026-11-01

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '001_org_init'
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Create schema
    op.execute("CREATE SCHEMA IF NOT EXISTS organization_schema")

    # Create organizations table
    op.create_table(
        'organizations',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('organization_type', sa.String(50), nullable=False),
        sa.Column('display_name', sa.String(255)),
        sa.Column('description', sa.Text),
        sa.Column('email', sa.String(255)),
        sa.Column('phone', sa.String(20)),
        sa.Column('website', sa.String(255)),
        sa.Column('address_line1', sa.String(255)),
        sa.Column('address_line2', sa.String(255)),
        sa.Column('city', sa.String(100)),
        sa.Column('state', sa.String(100)),
        sa.Column('postal_code', sa.String(20)),
        sa.Column('country', sa.String(100), default='India'),
        sa.Column('coordinates', postgresql.JSONB),
        sa.Column('is_active', sa.Boolean, default=True),
        sa.Column('operational_hours', postgresql.JSONB),
        sa.Column('services_offered', postgresql.JSONB, default=sa.text("'[]'")),
        sa.Column('specialties', postgresql.JSONB, default=sa.text("'[]'")),
        sa.Column('bed_capacity', sa.Integer),
        sa.Column('icu_beds', sa.Integer),
        sa.Column('emergency_beds', sa.Integer),
        sa.Column('abdm_facility_id', sa.String(100)),
        sa.Column('is_hip', sa.Boolean, default=False),
        sa.Column('is_hiu', sa.Boolean, default=False),
        sa.Column('metadata', postgresql.JSONB, default=sa.text("'{}'")),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        schema='organization_schema'
    )

    # Create indexes for organizations
    op.create_index('idx_org_tenant', 'organizations', ['tenant_id'], schema='organization_schema')
    op.create_index('idx_org_type', 'organizations', ['organization_type'], schema='organization_schema')
    op.create_index('idx_org_status', 'organizations', ['is_active'], schema='organization_schema')

    # Create departments table
    op.create_table(
        'departments',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('organization_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('department_type', sa.String(50)),
        sa.Column('code', sa.String(50)),
        sa.Column('description', sa.Text),
        sa.Column('head_of_department', sa.String(255)),
        sa.Column('phone', sa.String(20)),
        sa.Column('email', sa.String(255)),
        sa.Column('location', sa.String(255)),
        sa.Column('is_active', sa.Boolean, default=True),
        sa.Column('metadata', postgresql.JSONB, default=sa.text("'{}'")),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        sa.ForeignKeyConstraint(['organization_id'], ['organization_schema.organizations.id']),
        schema='organization_schema'
    )

    # Create indexes for departments
    op.create_index('idx_dept_org', 'departments', ['organization_id'], schema='organization_schema')
    op.create_index('idx_dept_active', 'departments', ['is_active'], schema='organization_schema')

    # Create staff_members table
    op.create_table(
        'staff_members',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('organization_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('department_id', postgresql.UUID(as_uuid=True)),
        sa.Column('user_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('role', sa.String(50), nullable=False),
        sa.Column('specialization', sa.String(100)),
        sa.Column('designation', sa.String(100)),
        sa.Column('license_number', sa.String(100)),
        sa.Column('is_active', sa.Boolean, default=True),
        sa.Column('joined_at', sa.DateTime(timezone=True)),
        sa.Column('left_at', sa.DateTime(timezone=True)),
        sa.Column('metadata', postgresql.JSONB, default=sa.text("'{}'")),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        sa.ForeignKeyConstraint(['organization_id'], ['organization_schema.organizations.id']),
        sa.ForeignKeyConstraint(['department_id'], ['organization_schema.departments.id']),
        schema='organization_schema'
    )

    # Create indexes and constraints for staff_members
    op.create_index('idx_staff_org', 'staff_members', ['organization_id'], schema='organization_schema')
    op.create_index('idx_staff_dept', 'staff_members', ['department_id'], schema='organization_schema')
    op.create_index('idx_staff_user', 'staff_members', ['user_id'], schema='organization_schema')
    op.create_index('idx_staff_active', 'staff_members', ['is_active'], schema='organization_schema')
    op.create_unique_constraint('uq_org_user', 'staff_members', ['organization_id', 'user_id'], schema='organization_schema')

    # Create organization_identifiers table
    op.create_table(
        'organization_identifiers',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('organization_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('system', sa.String(100), nullable=False),
        sa.Column('value', sa.String(255), nullable=False),
        sa.Column('display', sa.String(255)),
        sa.Column('is_active', sa.Boolean, default=True),
        sa.Column('verified_at', sa.DateTime(timezone=True)),
        sa.Column('metadata', postgresql.JSONB, default=sa.text("'{}'")),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        sa.ForeignKeyConstraint(['organization_id'], ['organization_schema.organizations.id']),
        schema='organization_schema'
    )

    # Create indexes and constraints for organization_identifiers
    op.create_index('idx_org_ident_org', 'organization_identifiers', ['organization_id'], schema='organization_schema')
    op.create_unique_constraint('uq_system_value', 'organization_identifiers', ['system', 'value'], schema='organization_schema')


def downgrade() -> None:
    op.drop_table('organization_identifiers', schema='organization_schema')
    op.drop_table('staff_members', schema='organization_schema')
    op.drop_table('departments', schema='organization_schema')
    op.drop_table('organizations', schema='organization_schema')
    op.execute("DROP SCHEMA IF EXISTS organization_schema CASCADE")
