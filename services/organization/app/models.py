"""
Organization Service — SQLAlchemy Models

Tables in organization_schema:
- organizations: Hospitals, clinics, diagnostic centers
- departments: Departments/wards within organizations
- staff_members: Healthcare staff linked to organizations
- organization_identifiers: External identifiers (ABDM facility ID, ROHINI, etc.)
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean, Column, DateTime, ForeignKey, Index, Integer,
    String, Text, UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship

from app.database import Base


def utcnow():
    return datetime.now(timezone.utc)


class Organization(Base):
    """Healthcare organizations (hospitals, clinics, diagnostic centers)."""
    
    __tablename__ = "organizations"
    __table_args__ = (
        Index("idx_org_tenant", "tenant_id"),
        Index("idx_org_type", "organization_type"),
        Index("idx_org_status", "is_active"),
        {"schema": "organization_schema"},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False)
    
    # Organization details
    name = Column(String(255), nullable=False)
    organization_type = Column(String(50), nullable=False)  # hospital, clinic, diagnostic_center, pharmacy
    display_name = Column(String(255))
    description = Column(Text)
    
    # Contact information
    email = Column(String(255))
    phone = Column(String(20))
    website = Column(String(255))
    
    # Address
    address_line1 = Column(String(255))
    address_line2 = Column(String(255))
    city = Column(String(100))
    state = Column(String(100))
    postal_code = Column(String(20))
    country = Column(String(100), default="India")
    coordinates = Column(JSONB)  # {"latitude": float, "longitude": float}
    
    # Operational details
    is_active = Column(Boolean, default=True)
    operational_hours = Column(JSONB)  # {"monday": {"open": "09:00", "close": "17:00"}, ...}
    services_offered = Column(JSONB, default=list)  # ["emergency", "outpatient", "inpatient", ...]
    specialties = Column(JSONB, default=list)  # ["cardiology", "neurology", ...]
    
    # Capacity
    bed_capacity = Column(Integer)
    icu_beds = Column(Integer)
    emergency_beds = Column(Integer)
    
    # ABDM Integration
    abdm_facility_id = Column(String(100))  # HFR (Health Facility Registry) ID
    is_hip = Column(Boolean, default=False)  # Health Information Provider
    is_hiu = Column(Boolean, default=False)  # Health Information User
    
    # Metadata
    metadata_ = Column("metadata", JSONB, default=dict)
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    
    # Relationships
    departments = relationship("Department", back_populates="organization", lazy="selectin")
    staff_members = relationship("StaffMember", back_populates="organization", lazy="selectin")
    identifiers = relationship("OrganizationIdentifier", back_populates="organization", lazy="selectin")


class Department(Base):
    """Departments or wards within an organization."""
    
    __tablename__ = "departments"
    __table_args__ = (
        Index("idx_dept_org", "organization_id"),
        Index("idx_dept_active", "is_active"),
        {"schema": "organization_schema"},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organization_schema.organizations.id"),
        nullable=False
    )
    
    name = Column(String(255), nullable=False)
    department_type = Column(String(50))  # ward, outpatient, emergency, icu, diagnostics
    code = Column(String(50))  # Internal department code
    description = Column(Text)
    
    # Contact
    head_of_department = Column(String(255))
    phone = Column(String(20))
    email = Column(String(255))
    location = Column(String(255))  # Building/Floor/Wing
    
    # Status
    is_active = Column(Boolean, default=True)
    
    # Metadata
    metadata_ = Column("metadata", JSONB, default=dict)
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    
    # Relationships
    organization = relationship("Organization", back_populates="departments")
    staff_members = relationship("StaffMember", back_populates="department", lazy="selectin")


class StaffMember(Base):
    """Healthcare staff linked to organizations and departments."""
    
    __tablename__ = "staff_members"
    __table_args__ = (
        Index("idx_staff_org", "organization_id"),
        Index("idx_staff_dept", "department_id"),
        Index("idx_staff_user", "user_id"),
        Index("idx_staff_active", "is_active"),
        UniqueConstraint("organization_id", "user_id", name="uq_org_user"),
        {"schema": "organization_schema"},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organization_schema.organizations.id"),
        nullable=False
    )
    department_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organization_schema.departments.id"),
        nullable=True
    )
    user_id = Column(UUID(as_uuid=True), nullable=False)  # Links to auth service user
    
    # Staff details
    role = Column(String(50), nullable=False)  # physician, nurse, admin, technician, pharmacist
    specialization = Column(String(100))
    designation = Column(String(100))  # Senior Consultant, Resident, etc.
    license_number = Column(String(100))  # Medical license, nursing license, etc.
    
    # Status
    is_active = Column(Boolean, default=True)
    joined_at = Column(DateTime(timezone=True))
    left_at = Column(DateTime(timezone=True))
    
    # Metadata
    metadata_ = Column("metadata", JSONB, default=dict)
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    
    # Relationships
    organization = relationship("Organization", back_populates="staff_members")
    department = relationship("Department", back_populates="staff_members")


class OrganizationIdentifier(Base):
    """External identifiers for organizations (ABDM facility ID, ROHINI, etc.)."""
    
    __tablename__ = "organization_identifiers"
    __table_args__ = (
        Index("idx_org_ident_org", "organization_id"),
        UniqueConstraint("system", "value", name="uq_system_value"),
        {"schema": "organization_schema"},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organization_schema.organizations.id"),
        nullable=False
    )
    
    system = Column(String(100), nullable=False)  # "abdm_hfr", "rohini", "local_mrn_prefix"
    value = Column(String(255), nullable=False)
    display = Column(String(255))
    
    is_active = Column(Boolean, default=True)
    verified_at = Column(DateTime(timezone=True))
    
    metadata_ = Column("metadata", JSONB, default=dict)
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    
    # Relationships
    organization = relationship("Organization", back_populates="identifiers")
