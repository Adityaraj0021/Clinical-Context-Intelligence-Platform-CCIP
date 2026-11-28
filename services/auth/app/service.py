"""
Auth Service — Business Logic

Handles user registration, login, token refresh, session management,
MFA setup, and tenant management.
"""

from __future__ import annotations

import hashlib
import uuid
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from shared.ccip_shared.auth import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from shared.ccip_shared.errors import (
    ConflictError,
    NotFoundError,
    UnauthorizedError,
    ForbiddenError,
)

from app.config import settings
from app.models import Tenant, User, Session
from app.schemas import (
    RegisterRequest,
    RegisterResponse,
    LoginRequest,
    TokenResponse,
    UserInfo,
    UserListItem,
    TenantCreateRequest,
    TenantResponse,
)

logger = logging.getLogger("ccip.auth.service")


def _hash_token(token: str) -> str:
    """SHA-256 hash of a token for secure storage."""
    return hashlib.sha256(token.encode()).hexdigest()


class AuthService:
    """Core authentication business logic."""

    def __init__(self, db: AsyncSession):
        self.db = db

    # ------------------------------------------------------------------
    # Tenant Management
    # ------------------------------------------------------------------

    async def get_or_create_default_tenant(self) -> Tenant:
        """Ensure a default tenant exists."""
        result = await self.db.execute(
            select(Tenant).where(Tenant.slug == "default")
        )
        tenant = result.scalar_one_or_none()
        if tenant:
            return tenant

        tenant = Tenant(
            name="Default Organization",
            slug="default",
            settings={},
        )
        self.db.add(tenant)
        await self.db.commit()
        await self.db.refresh(tenant)
        return tenant

    async def create_tenant(self, req: TenantCreateRequest) -> TenantResponse:
        """Create a new tenant."""
        # Check for duplicate slug
        existing = await self.db.execute(
            select(Tenant).where(Tenant.slug == req.slug)
        )
        if existing.scalar_one_or_none():
            raise ConflictError(f"Tenant with slug '{req.slug}' already exists")

        tenant = Tenant(name=req.name, slug=req.slug, settings=req.settings)
        self.db.add(tenant)
        await self.db.commit()
        await self.db.refresh(tenant)
        return TenantResponse(
            id=tenant.id,
            name=tenant.name,
            slug=tenant.slug,
            is_active=tenant.is_active,
            settings=tenant.settings or {},
            created_at=tenant.created_at,
        )

    async def list_tenants(self) -> list[TenantResponse]:
        """List all tenants."""
        result = await self.db.execute(select(Tenant).order_by(Tenant.created_at))
        return [
            TenantResponse(
                id=t.id,
                name=t.name,
                slug=t.slug,
                is_active=t.is_active,
                settings=t.settings or {},
                created_at=t.created_at,
            )
            for t in result.scalars().all()
        ]

    # ------------------------------------------------------------------
    # Registration
    # ------------------------------------------------------------------

    async def register(self, req: RegisterRequest) -> RegisterResponse:
        """Register a new user."""
        # Resolve tenant
        result = await self.db.execute(
            select(Tenant).where(Tenant.slug == req.tenant_slug)
        )
        tenant = result.scalar_one_or_none()
        if not tenant:
            tenant = await self.get_or_create_default_tenant()

        # Check duplicate email within tenant
        result = await self.db.execute(
            select(User).where(
                User.tenant_id == tenant.id,
                User.email == req.email,
            )
        )
        if result.scalar_one_or_none():
            raise ConflictError(
                f"User with email '{req.email}' already exists in this organization"
            )

        user = User(
            tenant_id=tenant.id,
            email=req.email,
            password_hash=hash_password(req.password),
            full_name=req.full_name,
            phone=req.phone,
            role=req.role,
            is_active=True,
            is_verified=False,
        )
        self.db.add(user)
        await self.db.commit()
        await self.db.refresh(user)

        logger.info("User registered: %s (%s) in tenant %s", req.email, req.role, tenant.slug)
        return RegisterResponse(
            user_id=user.id,
            email=user.email,
            full_name=user.full_name,
            role=user.role,
            tenant_id=tenant.id,
            created_at=user.created_at,
        )

    # ------------------------------------------------------------------
    # Login
    # ------------------------------------------------------------------

    async def login(
        self,
        req: LoginRequest,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> TokenResponse:
        """Authenticate user and return token pair."""
        # Resolve tenant
        result = await self.db.execute(
            select(Tenant).where(Tenant.slug == req.tenant_slug)
        )
        tenant = result.scalar_one_or_none()
        if not tenant:
            raise UnauthorizedError("Invalid credentials")

        # Find user
        result = await self.db.execute(
            select(User).where(
                User.tenant_id == tenant.id,
                User.email == req.email,
            )
        )
        user = result.scalar_one_or_none()

        if not user or not verify_password(req.password, user.password_hash):
            raise UnauthorizedError("Invalid credentials")

        if not user.is_active:
            raise ForbiddenError("Account is deactivated")

        # Generate tokens
        access_token = create_access_token(
            user_id=str(user.id),
            tenant_id=str(user.tenant_id),
            role=user.role,
            email=user.email,
            secret_key=settings.JWT_SECRET_KEY,
            algorithm=settings.JWT_ALGORITHM,
            expires_minutes=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES,
        )

        refresh_token = create_refresh_token(
            user_id=str(user.id),
            tenant_id=str(user.tenant_id),
            secret_key=settings.JWT_SECRET_KEY,
            algorithm=settings.JWT_ALGORITHM,
            expires_days=settings.JWT_REFRESH_TOKEN_EXPIRE_DAYS,
        )

        # Store session
        session = Session(
            user_id=user.id,
            token_hash=_hash_token(access_token),
            refresh_token_hash=_hash_token(refresh_token),
            ip_address=ip_address,
            user_agent=user_agent,
            expires_at=datetime.now(timezone.utc)
            + timedelta(days=settings.JWT_REFRESH_TOKEN_EXPIRE_DAYS),
        )
        self.db.add(session)

        # Update last login
        user.last_login_at = datetime.now(timezone.utc)
        await self.db.commit()

        logger.info("User logged in: %s", user.email)
        return TokenResponse(
            access_token=access_token,
            refresh_token=refresh_token,
            expires_in=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60,
            user=UserInfo(
                id=user.id,
                email=user.email,
                full_name=user.full_name,
                role=user.role,
                tenant_id=user.tenant_id,
                is_verified=user.is_verified,
                mfa_enabled=user.mfa_enabled,
                last_login_at=user.last_login_at,
            ),
        )

    # ------------------------------------------------------------------
    # Token Refresh
    # ------------------------------------------------------------------

    async def refresh_token(self, refresh_token: str) -> TokenResponse:
        """Issue a new access token using a valid refresh token."""
        payload = decode_token(
            refresh_token,
            settings.JWT_SECRET_KEY,
            settings.JWT_ALGORITHM,
            expected_type="refresh",
        )

        # Verify the refresh token session exists and is not revoked
        token_hash = _hash_token(refresh_token)
        result = await self.db.execute(
            select(Session).where(
                Session.refresh_token_hash == token_hash,
                Session.is_revoked == False,
            )
        )
        session = result.scalar_one_or_none()
        if not session:
            raise UnauthorizedError("Invalid or revoked refresh token")

        if session.expires_at < datetime.now(timezone.utc):
            raise UnauthorizedError("Refresh token expired")

        # Load user
        result = await self.db.execute(
            select(User).where(User.id == session.user_id)
        )
        user = result.scalar_one_or_none()
        if not user or not user.is_active:
            raise UnauthorizedError("User not found or inactive")

        # Generate new access token
        access_token = create_access_token(
            user_id=str(user.id),
            tenant_id=str(user.tenant_id),
            role=user.role,
            email=user.email,
            secret_key=settings.JWT_SECRET_KEY,
            algorithm=settings.JWT_ALGORITHM,
            expires_minutes=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES,
        )

        # Update session with new token hash
        session.token_hash = _hash_token(access_token)
        await self.db.commit()

        return TokenResponse(
            access_token=access_token,
            refresh_token=refresh_token,
            expires_in=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60,
            user=UserInfo(
                id=user.id,
                email=user.email,
                full_name=user.full_name,
                role=user.role,
                tenant_id=user.tenant_id,
                is_verified=user.is_verified,
                mfa_enabled=user.mfa_enabled,
                last_login_at=user.last_login_at,
            ),
        )

    # ------------------------------------------------------------------
    # Logout
    # ------------------------------------------------------------------

    async def logout(self, user_id: uuid.UUID) -> None:
        """Revoke all sessions for a user and mark access tokens revoked in Redis."""
        result = await self.db.execute(
            select(Session).where(
                Session.user_id == user_id,
                Session.is_revoked == False,
            )
        )
        sessions = result.scalars().all()
        for session in sessions:
            session.is_revoked = True
        await self.db.commit()

        try:
            import time
            import redis.asyncio as aioredis

            redis = aioredis.from_url(settings.redis_url, decode_responses=True)
            try:
                ttl = max(60, settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60)
                await redis.set(f"revoked_user_before:{user_id}", str(int(time.time())), ex=ttl)
            finally:
                await redis.aclose()
        except Exception as exc:
            logger.warning("Could not write revocation marker to Redis for user %s: %s", user_id, exc)

        logger.info("All sessions revoked for user %s", user_id)

    # ------------------------------------------------------------------
    # User Profile
    # ------------------------------------------------------------------

    async def get_user_by_id(self, user_id: uuid.UUID) -> UserInfo:
        """Get user info by ID."""
        result = await self.db.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        if not user:
            raise NotFoundError("User not found")

        return UserInfo(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            role=user.role,
            tenant_id=user.tenant_id,
            is_verified=user.is_verified,
            mfa_enabled=user.mfa_enabled,
            last_login_at=user.last_login_at,
        )

    # ------------------------------------------------------------------
    # User Management (Admin)
    # ------------------------------------------------------------------

    async def list_users(
        self,
        tenant_id: uuid.UUID,
        page: int = 1,
        page_size: int = 20,
        role: str | None = None,
    ) -> tuple[list[UserListItem], int]:
        """List users in a tenant with pagination."""
        query = select(User).where(User.tenant_id == tenant_id)
        count_query = select(func.count(User.id)).where(User.tenant_id == tenant_id)

        if role:
            query = query.where(User.role == role)
            count_query = count_query.where(User.role == role)

        # Count
        total = (await self.db.execute(count_query)).scalar() or 0

        # Paginate
        query = (
            query.order_by(User.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        result = await self.db.execute(query)
        users = [
            UserListItem(
                id=u.id,
                email=u.email,
                full_name=u.full_name,
                role=u.role,
                is_active=u.is_active,
                is_verified=u.is_verified,
                created_at=u.created_at,
                last_login_at=u.last_login_at,
            )
            for u in result.scalars().all()
        ]
        return users, total

    async def update_user(
        self, user_id: uuid.UUID, **kwargs
    ) -> UserInfo:
        """Update user fields (admin operation)."""
        result = await self.db.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        if not user:
            raise NotFoundError("User not found")

        for key, value in kwargs.items():
            if value is not None and hasattr(user, key):
                setattr(user, key, value)

        await self.db.commit()
        await self.db.refresh(user)
        return UserInfo(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            role=user.role,
            tenant_id=user.tenant_id,
            is_verified=user.is_verified,
            mfa_enabled=user.mfa_enabled,
            last_login_at=user.last_login_at,
        )

    async def change_password(
        self,
        user_id: uuid.UUID,
        current_password: str,
        new_password: str,
    ) -> None:
        """Change user password after verifying current password."""
        result = await self.db.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        if not user:
            raise NotFoundError("User not found")

        if not verify_password(current_password, user.password_hash):
            raise UnauthorizedError("Current password is incorrect")

        user.password_hash = hash_password(new_password)
        await self.db.commit()
        logger.info("Password changed for user %s", user_id)
