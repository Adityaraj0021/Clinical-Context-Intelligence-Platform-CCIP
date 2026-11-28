"""
ABDM Integration Service — Unit Tests

Tests for:
1. ABDM Cryptography: X25519 key generation, ECDH key agreement, AES-GCM encryption/decryption round-trip
2. ABDM Gateway Client: session token generation, Aadhaar OTP requests, verification
3. ABDM Service Logic: OTP handling, ABHA linking, Consent Artifact generation
"""

import uuid
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.crypto import ABDMCrypto
from app.gateway_client import ABDMGatewayClient
from app.schemas import (
    GenerateAadhaarOtpRequest,
    VerifyOtpRequest,
    LinkABHARequest,
    ConsentRequestCreate,
    DateRange,
    PurposeInfo,
)
from app.service import ABDMService

TENANT_ID = uuid.uuid4()
PATIENT_ID = uuid.uuid4()
USER_ID = uuid.uuid4()


# ---------------------------------------------------------------------------
# Cryptography Tests (ABDM Spec)
# ---------------------------------------------------------------------------

class TestABDMCrypto:
    def test_key_pair_generation(self):
        priv_b64, pub_b64 = ABDMCrypto.generate_key_pair()
        assert priv_b64 is not None
        assert pub_b64 is not None
        assert len(priv_b64) > 20
        assert len(pub_b64) > 20

    def test_encryption_decryption_round_trip(self):
        """
        Tests full end-to-end ECDH + AES-GCM encryption & decryption
        simulating HIP (sender) to HIU (receiver).
        """
        # HIP generates key pair
        hip_priv, hip_pub = ABDMCrypto.generate_key_pair()
        # HIU generates key pair
        hiu_priv, hiu_pub = ABDMCrypto.generate_key_pair()

        sample_fhir_payload = '{"resourceType": "Bundle", "id": "diagnostic-report-bundle-01"}'

        # HIP encrypts data using HIP Private Key + HIU Public Key
        encrypted_bundle = ABDMCrypto.encrypt_health_data(
            data_str=sample_fhir_payload,
            sender_private_key_b64=hip_priv,
            recipient_public_key_b64=hiu_pub,
        )

        assert "encrypted_data" in encrypted_bundle
        assert "nonce" in encrypted_bundle
        assert "iv" in encrypted_bundle

        # HIU decrypts data using HIU Private Key + HIP Public Key
        decrypted_payload = ABDMCrypto.decrypt_health_data(
            encrypted_data_b64=encrypted_bundle["encrypted_data"],
            nonce_b64=encrypted_bundle["nonce"],
            iv_b64=encrypted_bundle["iv"],
            recipient_private_key_b64=hiu_priv,
            sender_public_key_b64=hip_pub,
        )

        assert decrypted_payload == sample_fhir_payload


# ---------------------------------------------------------------------------
# Gateway Client Mock Tests
# ---------------------------------------------------------------------------

class TestGatewayClient:
    @pytest.mark.asyncio
    async def test_session_token_mock(self):
        client = ABDMGatewayClient()
        client.env = "mock"
        token = await client.get_session_token()
        assert token == "mock_abdm_gateway_session_token"

    @pytest.mark.asyncio
    async def test_generate_aadhaar_otp_mock(self):
        client = ABDMGatewayClient()
        client.env = "mock"
        res = await client.generate_aadhaar_otp("123456789012")
        assert "transaction_id" in res
        assert "OTP sent" in res["message"]

    @pytest.mark.asyncio
    async def test_verify_aadhaar_otp_mock(self):
        client = ABDMGatewayClient()
        client.env = "mock"
        res = await client.verify_aadhaar_otp("txn_123", "123456")
        assert res["abha_number"].startswith("91-")
        assert "@abdm" in res["abha_address"]


# ---------------------------------------------------------------------------
# ABDM Service Business Logic Tests
# ---------------------------------------------------------------------------

class TestABDMService:
    @pytest.fixture
    def mock_db(self):
        db = AsyncMock()
        db.add = MagicMock()
        db.commit = AsyncMock()
        db.refresh = AsyncMock()
        db.execute = AsyncMock()
        return db

    @pytest.fixture
    def mock_gateway(self):
        gw = AsyncMock()
        gw.generate_aadhaar_otp = AsyncMock(
            return_value={"transaction_id": "mock_txn_1", "message": "OTP sent"}
        )
        gw.verify_aadhaar_otp = AsyncMock(
            return_value={
                "abha_number": "91-1234-5678-9012",
                "abha_address": "patient@abdm",
                "name": "Jane Doe",
                "gender": "F",
                "date_of_birth": "1990-01-01",
                "mobile": "9999999999",
            }
        )
        gw.send_consent_request = AsyncMock(
            return_value={"consent_request_id": str(uuid.uuid4()), "status": "REQUESTED"}
        )
        return gw

    @pytest.mark.asyncio
    async def test_generate_aadhaar_otp(self, mock_db, mock_gateway):
        svc = ABDMService(db=mock_db, tenant_id=TENANT_ID, gateway=mock_gateway)
        req = GenerateAadhaarOtpRequest(aadhaar_number="123456789012")
        res = await svc.generate_aadhaar_otp(req)

        assert res["transaction_id"] == "mock_txn_1"
        mock_gateway.generate_aadhaar_otp.assert_called_once_with("123456789012")
        mock_db.add.assert_called_once()
        mock_db.commit.assert_called_once()

    @pytest.mark.asyncio
    async def test_verify_aadhaar_otp(self, mock_db, mock_gateway):
        svc = ABDMService(db=mock_db, tenant_id=TENANT_ID, gateway=mock_gateway)
        req = VerifyOtpRequest(transaction_id="mock_txn_1", otp="123456")
        profile = await svc.verify_aadhaar_otp(req)

        assert profile.abha_number == "91-1234-5678-9012"
        assert profile.abha_address == "patient@abdm"
        mock_gateway.verify_aadhaar_otp.assert_called_once_with("mock_txn_1", "123456")

    @pytest.mark.asyncio
    async def test_link_abha_to_patient(self, mock_db, mock_gateway):
        svc = ABDMService(db=mock_db, tenant_id=TENANT_ID, gateway=mock_gateway)
        mock_res = MagicMock()
        mock_res.scalar_one_or_none = MagicMock(return_value=None)
        mock_db.execute = AsyncMock(return_value=mock_res)

        req = LinkABHARequest(
            patient_id=PATIENT_ID,
            abha_number="91-1234-5678-9012",
            abha_address="patient@abdm",
        )
        link = await svc.link_abha_to_patient(req)

        assert link.patient_id == PATIENT_ID
        assert link.abha_number == "91-1234-5678-9012"
        mock_db.add.assert_called_once()
        mock_db.commit.assert_called_once()

    @pytest.mark.asyncio
    async def test_create_consent_request(self, mock_db, mock_gateway):
        svc = ABDMService(db=mock_db, tenant_id=TENANT_ID, gateway=mock_gateway)
        req = ConsentRequestCreate(
            patient_id=PATIENT_ID,
            abha_address="patient@abdm",
            purpose=PurposeInfo(code="CAREMGT", text="Care Management"),
            hi_types=["DiagnosticReport", "Prescription"],
            date_range=DateRange(
                from_date=datetime.now(timezone.utc) - timedelta(days=365),
                to_date=datetime.now(timezone.utc),
            ),
            data_erase_at=datetime.now(timezone.utc) + timedelta(days=30),
        )

        artifact = await svc.create_consent_request(req)

        assert artifact.patient_id == PATIENT_ID
        assert artifact.status == "REQUESTED"
        mock_gateway.send_consent_request.assert_called_once()
        mock_db.add.assert_called_once()
        mock_db.commit.assert_called_once()

    def test_private_key_encryption_at_rest(self):
        """ABDM-01: Private keys are encrypted before storage and decrypted on retrieval."""
        priv, _ = ABDMCrypto.generate_key_pair()
        secret = "test-abdm-encryption-secret"
        encrypted = ABDMCrypto.encrypt_private_key(priv, secret)
        assert encrypted != priv
        decrypted = ABDMCrypto.decrypt_private_key(encrypted, secret)
        assert decrypted == priv

    def test_aadhaar_validation_rejects_non_digits(self):
        """ABDM-02: Non-digit Aadhaar numbers should fail validation."""
        with pytest.raises(Exception):
            GenerateAadhaarOtpRequest(aadhaar_number="12345678901a")

