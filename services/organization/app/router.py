"""
Organization Service — FastAPI Router

Endpoints for organization, department, and staff management.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from shared.ccip_shared.auth import get_current_user, require_role
from shared.ccip_shared.schemas import StandardResponse, UserContext, UserRole

from app.database import get_db
from app.schemas import (
    OrganizationCreate,
    OrganizationUpdate,
    OrganizationListResponse,
    OrganizationIdentifierCreate,
    DepartmentCreate,
    DepartmentUpdate,
    DepartmentListResponse,
    StaffMemberCreate,
    StaffMemberUpdate,
    StaffMemberListResponse,
)
from app.service import OrganizationService

router = APIRouter(prefix="/api/v1/organizations", tags=["Organizations"])

# ============================================================================
# Organization Endpoints
# ============================================================================

@router.post("", response_model=StandardResponse)
async def create_organization(
    data: OrganizationCreate,
    user: UserContext = Depends(require_role(UserRole.HOSPITAL_ADMIN, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Create a new healthcare organization."""
    service = OrganizationService(db)
    result = await service.create_organization(data, tenant_id=user.tenant_id)
    return StandardResponse(message="Organization created", data=result.model_dump(mode="json"))


@router.get("", response_model=StandardResponse)
async def list_organizations(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List all organizations for the current tenant."""
    service = OrganizationService(db)
    orgs, total = await service.list_organizations(user.tenant_id, skip, limit)
    response = OrganizationListResponse(
        organizations=orgs,
        total=total,
        page=skip // limit + 1,
        page_size=limit,
    )
    return StandardResponse(data=response.model_dump(mode="json"))


@router.get("/{org_id}", response_model=StandardResponse)
async def get_organization(
    org_id: uuid.UUID,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get organization by ID."""
    service = OrganizationService(db)
    result = await service.get_organization(org_id)
    return StandardResponse(data=result.model_dump(mode="json"))


@router.put("/{org_id}", response_model=StandardResponse)
async def update_organization(
    org_id: uuid.UUID,
    data: OrganizationUpdate,
    user: UserContext = Depends(require_role(UserRole.HOSPITAL_ADMIN, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Update organization details."""
    service = OrganizationService(db)
    result = await service.update_organization(org_id, data)
    return StandardResponse(message="Organization updated", data=result.model_dump(mode="json"))


@router.delete("/{org_id}", response_model=StandardResponse)
async def delete_organization(
    org_id: uuid.UUID,
    user: UserContext = Depends(require_role(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Delete (soft) an organization."""
    service = OrganizationService(db)
    await service.delete_organization(org_id)
    return StandardResponse(message="Organization deleted")


# ============================================================================
# Organization Identifiers
# ============================================================================

@router.post("/{org_id}/identifiers", response_model=StandardResponse)
async def add_identifier(
    org_id: uuid.UUID,
    data: OrganizationIdentifierCreate,
    user: UserContext = Depends(require_role(UserRole.HOSPITAL_ADMIN, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Add an external identifier to organization (e.g., ABDM facility ID)."""
    service = OrganizationService(db)
    result = await service.add_identifier(org_id, data)
    return StandardResponse(message="Identifier added", data=result.model_dump(mode="json"))


@router.get("/{org_id}/identifiers", response_model=StandardResponse)
async def list_identifiers(
    org_id: uuid.UUID,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List all identifiers for an organization."""
    service = OrganizationService(db)
    result = await service.list_identifiers(org_id)
    return StandardResponse(data=[i.model_dump(mode="json") for i in result])


# ============================================================================
# Department Endpoints
# ============================================================================

@router.post("/{org_id}/departments", response_model=StandardResponse)
async def create_department(
    org_id: uuid.UUID,
    data: DepartmentCreate,
    user: UserContext = Depends(require_role(UserRole.HOSPITAL_ADMIN, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Create a department within an organization."""
    # Ensure org_id from path matches org_id in body
    data.organization_id = org_id
    service = OrganizationService(db)
    result = await service.create_department(data)
    return StandardResponse(message="Department created", data=result.model_dump(mode="json"))


@router.get("/{org_id}/departments", response_model=StandardResponse)
async def list_departments(
    org_id: uuid.UUID,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List all departments for an organization."""
    service = OrganizationService(db)
    result = await service.list_departments(org_id)
    response = DepartmentListResponse(departments=result, total=len(result))
    return StandardResponse(data=response.model_dump(mode="json"))


@router.get("/departments/{dept_id}", response_model=StandardResponse)
async def get_department(
    dept_id: uuid.UUID,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get department by ID."""
    service = OrganizationService(db)
    result = await service.get_department(dept_id)
    return StandardResponse(data=result.model_dump(mode="json"))


@router.put("/departments/{dept_id}", response_model=StandardResponse)
async def update_department(
    dept_id: uuid.UUID,
    data: DepartmentUpdate,
    user: UserContext = Depends(require_role(UserRole.HOSPITAL_ADMIN, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Update department details."""
    service = OrganizationService(db)
    result = await service.update_department(dept_id, data)
    return StandardResponse(message="Department updated", data=result.model_dump(mode="json"))


@router.delete("/departments/{dept_id}", response_model=StandardResponse)
async def delete_department(
    dept_id: uuid.UUID,
    user: UserContext = Depends(require_role(UserRole.HOSPITAL_ADMIN, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Delete (soft) a department."""
    service = OrganizationService(db)
    await service.delete_department(dept_id)
    return StandardResponse(message="Department deleted")


# ============================================================================
# Staff Member Endpoints
# ============================================================================

@router.post("/{org_id}/staff", response_model=StandardResponse)
async def create_staff_member(
    org_id: uuid.UUID,
    data: StaffMemberCreate,
    user: UserContext = Depends(require_role(UserRole.HOSPITAL_ADMIN, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Add a staff member to an organization."""
    # Ensure org_id from path matches org_id in body
    data.organization_id = org_id
    service = OrganizationService(db)
    result = await service.create_staff_member(data)
    return StandardResponse(message="Staff member added", data=result.model_dump(mode="json"))


@router.get("/{org_id}/staff", response_model=StandardResponse)
async def list_staff_members(
    org_id: uuid.UUID,
    department_id: uuid.UUID | None = Query(None),
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List staff members for an organization, optionally filtered by department."""
    service = OrganizationService(db)
    result = await service.list_staff_members(org_id, department_id)
    response = StaffMemberListResponse(staff_members=result, total=len(result))
    return StandardResponse(data=response.model_dump(mode="json"))


@router.get("/staff/{staff_id}", response_model=StandardResponse)
async def get_staff_member(
    staff_id: uuid.UUID,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get staff member by ID."""
    service = OrganizationService(db)
    result = await service.get_staff_member(staff_id)
    return StandardResponse(data=result.model_dump(mode="json"))


@router.put("/staff/{staff_id}", response_model=StandardResponse)
async def update_staff_member(
    staff_id: uuid.UUID,
    data: StaffMemberUpdate,
    user: UserContext = Depends(require_role(UserRole.HOSPITAL_ADMIN, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Update staff member details."""
    service = OrganizationService(db)
    result = await service.update_staff_member(staff_id, data)
    return StandardResponse(message="Staff member updated", data=result.model_dump(mode="json"))


@router.delete("/staff/{staff_id}", response_model=StandardResponse)
async def delete_staff_member(
    staff_id: uuid.UUID,
    user: UserContext = Depends(require_role(UserRole.HOSPITAL_ADMIN, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Delete (soft) a staff member."""
    service = OrganizationService(db)
    await service.delete_staff_member(staff_id)
    return StandardResponse(message="Staff member deleted")
