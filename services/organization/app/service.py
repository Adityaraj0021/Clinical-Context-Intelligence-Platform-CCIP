"""
Organization Service — Business Logic

Handles organization, department, and staff member management.
"""

from __future__ import annotations

import logging
import uuid
from typing import List

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from shared.ccip_shared.errors import NotFoundError, ConflictError, ForbiddenError

from app.models import Organization, Department, StaffMember, OrganizationIdentifier
from app.schemas import (
    OrganizationCreate,
    OrganizationUpdate,
    OrganizationResponse,
    OrganizationIdentifierCreate,
    OrganizationIdentifierResponse,
    DepartmentCreate,
    DepartmentUpdate,
    DepartmentResponse,
    StaffMemberCreate,
    StaffMemberUpdate,
    StaffMemberResponse,
)

logger = logging.getLogger("ccip.organization.service")


class OrganizationService:
    def __init__(self, db: AsyncSession):
        self.db = db

    # ========================================================================
    # Organization CRUD
    # ========================================================================

    async def create_organization(
        self, data: OrganizationCreate, tenant_id: uuid.UUID | None = None
    ) -> OrganizationResponse:
        """Create a new organization."""
        org = Organization(
            tenant_id=data.tenant_id or tenant_id,
            name=data.name,
            organization_type=data.organization_type,
            display_name=data.display_name,
            description=data.description,
            email=data.email,
            phone=data.phone,
            website=data.website,
            address_line1=data.address_line1,
            address_line2=data.address_line2,
            city=data.city,
            state=data.state,
            postal_code=data.postal_code,
            country=data.country,
            coordinates=data.coordinates,
            operational_hours=data.operational_hours,
            services_offered=data.services_offered,
            specialties=data.specialties,
            bed_capacity=data.bed_capacity,
            icu_beds=data.icu_beds,
            emergency_beds=data.emergency_beds,
            abdm_facility_id=data.abdm_facility_id,
            is_hip=data.is_hip,
            is_hiu=data.is_hiu,
        )
        self.db.add(org)
        await self.db.commit()
        await self.db.refresh(org)
        logger.info("Organization created: %s (%s)", org.name, org.id)
        return self._to_response(org)

    async def get_organization(self, org_id: uuid.UUID) -> OrganizationResponse:
        """Get organization by ID."""
        result = await self.db.execute(
            select(Organization).where(Organization.id == org_id)
        )
        org = result.scalar_one_or_none()
        if not org:
            raise NotFoundError(f"Organization {org_id} not found")
        return self._to_response(org)

    async def list_organizations(
        self, tenant_id: uuid.UUID, skip: int = 0, limit: int = 50
    ) -> tuple[list[OrganizationResponse], int]:
        """List organizations for a tenant with pagination."""
        # Get total count
        count_result = await self.db.execute(
            select(func.count()).select_from(Organization).where(
                Organization.tenant_id == tenant_id
            )
        )
        total = count_result.scalar()

        # Get organizations
        result = await self.db.execute(
            select(Organization)
            .where(Organization.tenant_id == tenant_id)
            .order_by(Organization.created_at.desc())
            .offset(skip)
            .limit(limit)
        )
        orgs = result.scalars().all()
        return [self._to_response(org) for org in orgs], total

    async def update_organization(
        self, org_id: uuid.UUID, data: OrganizationUpdate
    ) -> OrganizationResponse:
        """Update organization details."""
        result = await self.db.execute(
            select(Organization).where(Organization.id == org_id)
        )
        org = result.scalar_one_or_none()
        if not org:
            raise NotFoundError(f"Organization {org_id} not found")

        for field, value in data.model_dump(exclude_none=True).items():
            setattr(org, field, value)

        await self.db.commit()
        await self.db.refresh(org)
        logger.info("Organization updated: %s", org_id)
        return self._to_response(org)

    async def delete_organization(self, org_id: uuid.UUID) -> None:
        """Soft delete organization (set is_active to False)."""
        result = await self.db.execute(
            select(Organization).where(Organization.id == org_id)
        )
        org = result.scalar_one_or_none()
        if not org:
            raise NotFoundError(f"Organization {org_id} not found")

        org.is_active = False
        await self.db.commit()
        logger.info("Organization deleted (soft): %s", org_id)

    # ========================================================================
    # Organization Identifiers
    # ========================================================================

    async def add_identifier(
        self, org_id: uuid.UUID, data: OrganizationIdentifierCreate
    ) -> OrganizationIdentifierResponse:
        """Add external identifier to organization."""
        # Check if organization exists
        result = await self.db.execute(
            select(Organization).where(Organization.id == org_id)
        )
        org = result.scalar_one_or_none()
        if not org:
            raise NotFoundError(f"Organization {org_id} not found")

        # Check for duplicate
        existing = await self.db.execute(
            select(OrganizationIdentifier).where(
                OrganizationIdentifier.system == data.system,
                OrganizationIdentifier.value == data.value,
            )
        )
        if existing.scalar_one_or_none():
            raise ConflictError(f"Identifier {data.system}:{data.value} already exists")

        identifier = OrganizationIdentifier(
            organization_id=org_id,
            system=data.system,
            value=data.value,
            display=data.display,
        )
        self.db.add(identifier)
        await self.db.commit()
        await self.db.refresh(identifier)
        logger.info("Identifier added to org %s: %s:%s", org_id, data.system, data.value)
        return self._identifier_to_response(identifier)

    async def list_identifiers(
        self, org_id: uuid.UUID
    ) -> list[OrganizationIdentifierResponse]:
        """List all identifiers for an organization."""
        result = await self.db.execute(
            select(OrganizationIdentifier).where(
                OrganizationIdentifier.organization_id == org_id
            )
        )
        identifiers = result.scalars().all()
        return [self._identifier_to_response(i) for i in identifiers]

    # ========================================================================
    # Department CRUD
    # ========================================================================

    async def create_department(self, data: DepartmentCreate) -> DepartmentResponse:
        """Create a department within an organization."""
        # Verify organization exists
        result = await self.db.execute(
            select(Organization).where(Organization.id == data.organization_id)
        )
        if not result.scalar_one_or_none():
            raise NotFoundError(f"Organization {data.organization_id} not found")

        dept = Department(
            organization_id=data.organization_id,
            name=data.name,
            department_type=data.department_type,
            code=data.code,
            description=data.description,
            head_of_department=data.head_of_department,
            phone=data.phone,
            email=data.email,
            location=data.location,
        )
        self.db.add(dept)
        await self.db.commit()
        await self.db.refresh(dept)
        logger.info("Department created: %s (%s)", dept.name, dept.id)
        return self._dept_to_response(dept)

    async def get_department(self, dept_id: uuid.UUID) -> DepartmentResponse:
        """Get department by ID."""
        result = await self.db.execute(
            select(Department).where(Department.id == dept_id)
        )
        dept = result.scalar_one_or_none()
        if not dept:
            raise NotFoundError(f"Department {dept_id} not found")
        return self._dept_to_response(dept)

    async def list_departments(
        self, org_id: uuid.UUID
    ) -> list[DepartmentResponse]:
        """List all departments for an organization."""
        result = await self.db.execute(
            select(Department)
            .where(Department.organization_id == org_id)
            .order_by(Department.name)
        )
        depts = result.scalars().all()
        return [self._dept_to_response(d) for d in depts]

    async def update_department(
        self, dept_id: uuid.UUID, data: DepartmentUpdate
    ) -> DepartmentResponse:
        """Update department details."""
        result = await self.db.execute(
            select(Department).where(Department.id == dept_id)
        )
        dept = result.scalar_one_or_none()
        if not dept:
            raise NotFoundError(f"Department {dept_id} not found")

        for field, value in data.model_dump(exclude_none=True).items():
            setattr(dept, field, value)

        await self.db.commit()
        await self.db.refresh(dept)
        logger.info("Department updated: %s", dept_id)
        return self._dept_to_response(dept)

    async def delete_department(self, dept_id: uuid.UUID) -> None:
        """Soft delete department."""
        result = await self.db.execute(
            select(Department).where(Department.id == dept_id)
        )
        dept = result.scalar_one_or_none()
        if not dept:
            raise NotFoundError(f"Department {dept_id} not found")

        dept.is_active = False
        await self.db.commit()
        logger.info("Department deleted (soft): %s", dept_id)

    # ========================================================================
    # Staff Member CRUD
    # ========================================================================

    async def create_staff_member(
        self, data: StaffMemberCreate
    ) -> StaffMemberResponse:
        """Add a staff member to an organization."""
        # Verify organization exists
        result = await self.db.execute(
            select(Organization).where(Organization.id == data.organization_id)
        )
        if not result.scalar_one_or_none():
            raise NotFoundError(f"Organization {data.organization_id} not found")

        # Verify department if provided
        if data.department_id:
            result = await self.db.execute(
                select(Department).where(Department.id == data.department_id)
            )
            if not result.scalar_one_or_none():
                raise NotFoundError(f"Department {data.department_id} not found")

        # Check if staff member already exists for this org
        existing = await self.db.execute(
            select(StaffMember).where(
                StaffMember.organization_id == data.organization_id,
                StaffMember.user_id == data.user_id,
            )
        )
        if existing.scalar_one_or_none():
            raise ConflictError("Staff member already exists for this organization")

        staff = StaffMember(
            organization_id=data.organization_id,
            department_id=data.department_id,
            user_id=data.user_id,
            role=data.role,
            specialization=data.specialization,
            designation=data.designation,
            license_number=data.license_number,
            joined_at=data.joined_at,
        )
        self.db.add(staff)
        await self.db.commit()
        await self.db.refresh(staff)
        logger.info("Staff member added: user %s to org %s", data.user_id, data.organization_id)
        return self._staff_to_response(staff)

    async def get_staff_member(self, staff_id: uuid.UUID) -> StaffMemberResponse:
        """Get staff member by ID."""
        result = await self.db.execute(
            select(StaffMember).where(StaffMember.id == staff_id)
        )
        staff = result.scalar_one_or_none()
        if not staff:
            raise NotFoundError(f"Staff member {staff_id} not found")
        return self._staff_to_response(staff)

    async def list_staff_members(
        self, org_id: uuid.UUID, department_id: uuid.UUID | None = None
    ) -> list[StaffMemberResponse]:
        """List staff members for an organization, optionally filtered by department."""
        query = select(StaffMember).where(StaffMember.organization_id == org_id)
        if department_id:
            query = query.where(StaffMember.department_id == department_id)
        
        result = await self.db.execute(query.order_by(StaffMember.created_at.desc()))
        staff = result.scalars().all()
        return [self._staff_to_response(s) for s in staff]

    async def update_staff_member(
        self, staff_id: uuid.UUID, data: StaffMemberUpdate
    ) -> StaffMemberResponse:
        """Update staff member details."""
        result = await self.db.execute(
            select(StaffMember).where(StaffMember.id == staff_id)
        )
        staff = result.scalar_one_or_none()
        if not staff:
            raise NotFoundError(f"Staff member {staff_id} not found")

        for field, value in data.model_dump(exclude_none=True).items():
            setattr(staff, field, value)

        await self.db.commit()
        await self.db.refresh(staff)
        logger.info("Staff member updated: %s", staff_id)
        return self._staff_to_response(staff)

    async def delete_staff_member(self, staff_id: uuid.UUID) -> None:
        """Soft delete staff member."""
        result = await self.db.execute(
            select(StaffMember).where(StaffMember.id == staff_id)
        )
        staff = result.scalar_one_or_none()
        if not staff:
            raise NotFoundError(f"Staff member {staff_id} not found")

        staff.is_active = False
        await self.db.commit()
        logger.info("Staff member deleted (soft): %s", staff_id)

    # ========================================================================
    # Helpers
    # ========================================================================

    def _to_response(self, org: Organization) -> OrganizationResponse:
        return OrganizationResponse(
            id=org.id,
            tenant_id=org.tenant_id,
            name=org.name,
            organization_type=org.organization_type,
            display_name=org.display_name,
            description=org.description,
            email=org.email,
            phone=org.phone,
            website=org.website,
            address_line1=org.address_line1,
            address_line2=org.address_line2,
            city=org.city,
            state=org.state,
            postal_code=org.postal_code,
            country=org.country,
            coordinates=org.coordinates,
            operational_hours=org.operational_hours,
            services_offered=org.services_offered or [],
            specialties=org.specialties or [],
            bed_capacity=org.bed_capacity,
            icu_beds=org.icu_beds,
            emergency_beds=org.emergency_beds,
            abdm_facility_id=org.abdm_facility_id,
            is_hip=org.is_hip,
            is_hiu=org.is_hiu,
            is_active=org.is_active,
            created_at=org.created_at,
            updated_at=org.updated_at,
            identifiers=[self._identifier_to_response(i) for i in org.identifiers],
        )

    def _identifier_to_response(self, ident: OrganizationIdentifier) -> OrganizationIdentifierResponse:
        return OrganizationIdentifierResponse(
            id=ident.id,
            organization_id=ident.organization_id,
            system=ident.system,
            value=ident.value,
            display=ident.display,
            is_active=ident.is_active,
            verified_at=ident.verified_at,
            created_at=ident.created_at,
        )

    def _dept_to_response(self, dept: Department) -> DepartmentResponse:
        return DepartmentResponse(
            id=dept.id,
            organization_id=dept.organization_id,
            name=dept.name,
            department_type=dept.department_type,
            code=dept.code,
            description=dept.description,
            head_of_department=dept.head_of_department,
            phone=dept.phone,
            email=dept.email,
            location=dept.location,
            is_active=dept.is_active,
            created_at=dept.created_at,
            updated_at=dept.updated_at,
        )

    def _staff_to_response(self, staff: StaffMember) -> StaffMemberResponse:
        return StaffMemberResponse(
            id=staff.id,
            organization_id=staff.organization_id,
            department_id=staff.department_id,
            user_id=staff.user_id,
            role=staff.role,
            specialization=staff.specialization,
            designation=staff.designation,
            license_number=staff.license_number,
            joined_at=staff.joined_at,
            is_active=staff.is_active,
            left_at=staff.left_at,
            created_at=staff.created_at,
            updated_at=staff.updated_at,
        )
