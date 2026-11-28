"""
Auth Service — FastAPI Router

Exposes authentication endpoints:
- POST /api/v1/auth/register
- POST /api/v1/auth/login
- POST /api/v1/auth/refresh
- POST /api/v1/auth/logout
- GET  /api/v1/auth/me
- POST /api/v1/auth/password/change
- GET  /api/v1/admin/users
- POST /api/v1/admin/tenants
- GET  /api/v1/admin/tenants
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from shared.ccip_shared.auth import get_current_user, require_role
from shared.ccip_shared.schemas import StandardResponse, PaginatedResponse, UserContext, UserRole

from app.database import get_db
from app.schemas import (
    RegisterRequest,
    LoginRequest,
    RefreshRequest,
    TenantCreateRequest,
    PasswordChangeRequest,
    UserUpdateRequest,
)
from app.service import AuthService

auth_router = APIRouter(prefix="/api/v1/auth", tags=["Authentication"])
admin_router = APIRouter(prefix="/api/v1/admin", tags=["Administration"])


# ---------------------------------------------------------------------------
# Auth Endpoints
# ---------------------------------------------------------------------------

@auth_router.post("/register", response_model=StandardResponse)
async def register(
    req: RegisterRequest,
    db: AsyncSession = Depends(get_db),
):
    """Register a new user account."""
    service = AuthService(db)
    result = await service.register(req)
    return StandardResponse(
        message="Registration successful",
        data=result.model_dump(mode="json"),
    )


@auth_router.post("/login", response_model=StandardResponse)
async def login(
    req: LoginRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Authenticate and receive a JWT token pair."""
    service = AuthService(db)
    ip = request.client.host if request.client else None
    ua = request.headers.get("User-Agent")
    result = await service.login(req, ip_address=ip, user_agent=ua)
    return StandardResponse(
        message="Login successful",
        data=result.model_dump(mode="json"),
    )


@auth_router.post("/refresh", response_model=StandardResponse)
async def refresh(
    req: RefreshRequest,
    db: AsyncSession = Depends(get_db),
):
    """Refresh an access token using a valid refresh token."""
    service = AuthService(db)
    result = await service.refresh_token(req.refresh_token)
    return StandardResponse(
        message="Token refreshed",
        data=result.model_dump(mode="json"),
    )


@auth_router.post("/logout", response_model=StandardResponse)
async def logout(
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Invalidate all active sessions for the current user."""
    service = AuthService(db)
    await service.logout(user.user_id)
    return StandardResponse(message="Logged out successfully")


@auth_router.get("/me", response_model=StandardResponse)
async def get_me(
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get the current authenticated user's profile."""
    service = AuthService(db)
    result = await service.get_user_by_id(user.user_id)
    return StandardResponse(data=result.model_dump(mode="json"))


@auth_router.post("/password/change", response_model=StandardResponse)
async def change_password(
    req: PasswordChangeRequest,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Change the current user's password."""
    service = AuthService(db)
    await service.change_password(
        user_id=user.user_id,
        current_password=req.current_password,
        new_password=req.new_password,
    )
    return StandardResponse(message="Password changed successfully")


# ---------------------------------------------------------------------------
# Admin Endpoints
# ---------------------------------------------------------------------------

@admin_router.get("/users", response_model=StandardResponse)
async def list_users(
    page: int = 1,
    page_size: int = 20,
    role: str | None = None,
    user: UserContext = Depends(require_role(UserRole.ADMIN, UserRole.HOSPITAL_ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """List users in the current tenant (admin only)."""
    service = AuthService(db)
    users, total = await service.list_users(
        tenant_id=user.tenant_id,
        page=page,
        page_size=page_size,
        role=role,
    )
    total_pages = (total + page_size - 1) // page_size
    return StandardResponse(
        data={
            "users": [u.model_dump(mode="json") for u in users],
            "total": total,
            "page": page,
            "page_size": page_size,
            "total_pages": total_pages,
        }
    )


@admin_router.put("/users/{user_id}", response_model=StandardResponse)
async def update_user(
    user_id: uuid.UUID,
    req: UserUpdateRequest,
    user: UserContext = Depends(require_role(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Update a user's profile (admin only)."""
    service = AuthService(db)
    result = await service.update_user(
        user_id,
        **req.model_dump(exclude_none=True),
    )
    return StandardResponse(
        message="User updated",
        data=result.model_dump(mode="json"),
    )


@admin_router.post("/tenants", response_model=StandardResponse)
async def create_tenant(
    req: TenantCreateRequest,
    user: UserContext = Depends(require_role(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Create a new tenant (admin only)."""
    service = AuthService(db)
    result = await service.create_tenant(req)
    return StandardResponse(
        message="Tenant created",
        data=result.model_dump(mode="json"),
    )


@admin_router.get("/tenants", response_model=StandardResponse)
async def list_tenants(
    user: UserContext = Depends(require_role(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """List all tenants (admin only)."""
    service = AuthService(db)
    tenants = await service.list_tenants()
    return StandardResponse(
        data=[t.model_dump(mode="json") for t in tenants],
    )
