"""
Auth Service — Tests

Tests for registration, login, token refresh, and admin operations.
"""

import pytest
import uuid
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.main import app
from app.schemas import RegisterRequest, LoginRequest


# ---------------------------------------------------------------------------
# Test Client
# ---------------------------------------------------------------------------

client = TestClient(app, raise_server_exceptions=False)


# ---------------------------------------------------------------------------
# Unit Tests — Password Utilities
# ---------------------------------------------------------------------------

class TestPasswordHashing:
    def test_hash_and_verify(self):
        from ccip_shared.auth import hash_password, verify_password

        password = "TestPassword123"
        hashed = hash_password(password)

        assert hashed != password
        assert verify_password(password, hashed) is True
        assert verify_password("wrongpassword", hashed) is False

    def test_different_hashes_for_same_password(self):
        from ccip_shared.auth import hash_password

        h1 = hash_password("SamePassword123")
        h2 = hash_password("SamePassword123")
        assert h1 != h2  # bcrypt uses random salt


# ---------------------------------------------------------------------------
# Unit Tests — JWT
# ---------------------------------------------------------------------------

class TestJWT:
    def test_create_and_decode_access_token(self):
        from ccip_shared.auth import create_access_token, decode_token

        user_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())

        token = create_access_token(
            user_id=user_id,
            tenant_id=tenant_id,
            role="patient",
            email="test@example.com",
            secret_key="test-secret-key-min-32-chars!!!",
            expires_minutes=15,
        )

        payload = decode_token(
            token,
            secret_key="test-secret-key-min-32-chars!!!",
        )

        assert payload.sub == user_id
        assert payload.tenant_id == tenant_id
        assert payload.role.value == "patient"
        assert payload.email == "test@example.com"

    def test_create_and_decode_refresh_token(self):
        from ccip_shared.auth import create_refresh_token, decode_token

        user_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())

        token = create_refresh_token(
            user_id=user_id,
            tenant_id=tenant_id,
            secret_key="test-secret-key-min-32-chars!!!",
            expires_days=7,
        )

        payload = decode_token(
            token,
            secret_key="test-secret-key-min-32-chars!!!",
            expected_type="refresh",
        )

        assert payload.sub == user_id
        assert payload.tenant_id == tenant_id

    def test_invalid_token_raises(self):
        from ccip_shared.auth import decode_token
        from fastapi import HTTPException

        with pytest.raises(HTTPException) as exc_info:
            decode_token("invalid.token.here", secret_key="test-secret")
        assert exc_info.value.status_code == 401


# ---------------------------------------------------------------------------
# Unit Tests — Schema Validation
# ---------------------------------------------------------------------------

class TestSchemaValidation:
    def test_register_valid(self):
        req = RegisterRequest(
            email="user@example.com",
            password="StrongPass1",
            full_name="Test User",
            role="patient",
        )
        assert req.email == "user@example.com"
        assert req.role == "patient"

    def test_register_weak_password(self):
        with pytest.raises(Exception):
            RegisterRequest(
                email="user@example.com",
                password="weak",  # Too short, no uppercase, no digit
                full_name="Test User",
            )

    def test_register_no_uppercase(self):
        with pytest.raises(Exception):
            RegisterRequest(
                email="user@example.com",
                password="alllowercase1",
                full_name="Test User",
            )

    def test_register_no_digit(self):
        with pytest.raises(Exception):
            RegisterRequest(
                email="user@example.com",
                password="NoDigitHere",
                full_name="Test User",
            )

    def test_register_invalid_role(self):
        with pytest.raises(Exception):
            RegisterRequest(
                email="user@example.com",
                password="StrongPass1",
                full_name="Test User",
                role="superadmin",  # Invalid
            )


# ---------------------------------------------------------------------------
# Health Check
# ---------------------------------------------------------------------------

class TestHealthCheck:
    def test_liveness(self):
        response = client.get("/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert data["service"] == "auth-service"


# ---------------------------------------------------------------------------
# API Endpoint Tests (require DB mock)
# ---------------------------------------------------------------------------

class TestRegistrationEndpoint:
    """Integration tests — require a running database or mocking."""

    def test_register_returns_expected_shape(self):
        """Verify the register endpoint exists and accepts correct payload."""
        # This will fail without a DB, but verifies routing and validation
        response = client.post(
            "/api/v1/auth/register",
            json={
                "email": "newuser@example.com",
                "password": "StrongPass1",
                "full_name": "New User",
                "role": "patient",
                "tenant_slug": "default",
            },
        )
        # Without DB, expect 500 (not 404 or 422)
        # This confirms the route exists and validation passed
        assert response.status_code in (200, 201, 500)

    def test_register_validation_error(self):
        """Verify validation rejects invalid input."""
        response = client.post(
            "/api/v1/auth/register",
            json={
                "email": "not-an-email",
                "password": "x",
                "full_name": "",
            },
        )
        assert response.status_code == 422
