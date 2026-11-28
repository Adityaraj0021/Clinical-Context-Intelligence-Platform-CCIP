"""
ABDM Integration Service — Business Logic

Implements ABHA onboarding, M3 consent request management,
and encrypted HIU/HIP health data workflows.
"""

import uuid
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.crypto import ABDMCrypto
from app.gateway_client import ABDMGatewayClient, abdm_gateway_client
from app.models import ABHALink, ConsentArtifact, ABDMTransaction, DataTransferJob
from app.schemas import (
    GenerateAadhaarOtpRequest,
    GenerateMobileOtpRequest,
    VerifyOtpRequest,
    ABHAProfile,
    LinkABHARequest,
    ConsentRequestCreate,
    HIUDataRequest,
)
from shared.ccip_shared.logging import get_logger

logger = get_logger(__name__)


class ABDMService:
    def __init__(
        self,
        db: AsyncSession,
        tenant_id: UUID,
        user_id: Optional[UUID] = None,
        gateway: Optional[ABDMGatewayClient] = None,
    ):
        self.db = db
        self.tenant_id = tenant_id
        self.user_id = user_id
        self.gateway = gateway or abdm_gateway_client

    # =========================================================================
    # ABHA Onboarding & Verification
    # =========================================================================

    async def generate_aadhaar_otp(self, req: GenerateAadhaarOtpRequest) -> Dict[str, Any]:
        """Initiates Aadhaar OTP flow via ABDM Gateway."""
        res = await self.gateway.generate_aadhaar_otp(req.aadhaar_number)
        txn = ABDMTransaction(
            tenant_id=self.tenant_id,
            transaction_id=res["transaction_id"],
            txn_type="AADHAAR_OTP_GENERATE",
            status="INITIATED",
            request_payload={"aadhaar_masked": f"{req.aadhaar_number[:4]}****"},
            response_payload=res,
        )
        self.db.add(txn)
        await self.db.commit()
        return res

    async def verify_aadhaar_otp(self, req: VerifyOtpRequest) -> ABHAProfile:
        """Verifies Aadhaar OTP and retrieves/creates ABHA Profile."""
        res = await self.gateway.verify_aadhaar_otp(req.transaction_id, req.otp)

        txn = ABDMTransaction(
            tenant_id=self.tenant_id,
            transaction_id=req.transaction_id,
            txn_type="AADHAAR_OTP_VERIFY",
            status="SUCCESS",
            response_payload=res,
        )
        self.db.add(txn)
        await self.db.commit()

        return ABHAProfile(**res)

    async def link_abha_to_patient(self, req: LinkABHARequest) -> ABHALink:
        """Links an ABHA Number and Address to the local patient record."""
        # Check if already linked
        stmt = select(ABHALink).where(
            ABHALink.tenant_id == self.tenant_id,
            ABHALink.patient_id == req.patient_id,
        )
        result = await self.db.execute(stmt)
        existing = result.scalar_one_or_none()

        if existing:
            existing.abha_number = req.abha_number
            existing.abha_address = req.abha_address
            existing.status = "linked"
            existing.linked_at = datetime.now(timezone.utc)
            await self.db.commit()
            return existing

        link = ABHALink(
            tenant_id=self.tenant_id,
            patient_id=req.patient_id,
            abha_number=req.abha_number,
            abha_address=req.abha_address,
            status="linked",
        )
        self.db.add(link)
        await self.db.commit()
        await self.db.refresh(link)
        return link

    async def get_patient_abha_link(self, patient_id: UUID) -> Optional[ABHALink]:
        """Fetches the linked ABHA record for a patient."""
        stmt = select(ABHALink).where(
            ABHALink.tenant_id == self.tenant_id,
            ABHALink.patient_id == patient_id,
        )
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    # =========================================================================
    # M3 Consent Management
    # =========================================================================

    async def create_consent_request(self, req: ConsentRequestCreate) -> ConsentArtifact:
        """
        Creates an ABDM Consent Request and dispatches to ABDM Gateway.
        """
        consent_req_id = uuid.uuid4()
        consent_payload = {
            "consent": {
                "purpose": req.purpose.dict(),
                "patient": {"id": req.abha_address},
                "hiu": {"id": settings.ABDM_HIU_ID},
                "requester": {
                    "name": "CCIP Clinical Platform",
                    "identifier": {"type": "REGNO", "value": "CCIP-CARE"},
                },
                "hiTypes": req.hi_types,
                "permission": {
                    "accessMode": "VIEW",
                    "dateRange": {
                        "from": req.date_range.from_date.isoformat(),
                        "to": req.date_range.to_date.isoformat(),
                    },
                    "dataEraseAt": req.data_erase_at.isoformat(),
                    "frequency": {"unit": "HOUR", "value": 1, "repeats": 0},
                },
            }
        }

        # Dispatch via gateway
        gw_response = await self.gateway.send_consent_request(consent_payload)

        # Persist consent artifact in database
        artifact = ConsentArtifact(
            tenant_id=self.tenant_id,
            patient_id=req.patient_id,
            abha_address=req.abha_address,
            consent_request_id=consent_req_id,
            status="REQUESTED",
            purpose_code=req.purpose.code,
            hi_types=req.hi_types,
            date_range_from=req.date_range.from_date,
            date_range_to=req.date_range.to_date,
            data_erase_at=req.data_erase_at,
            expires_at=datetime.now(timezone.utc) + timedelta(days=30),
            raw_artifact=consent_payload,
        )
        self.db.add(artifact)
        await self.db.commit()
        await self.db.refresh(artifact)
        return artifact

    async def handle_consent_grant_callback(
        self, consent_request_id: UUID, consent_artifact_id: str, status: str = "GRANTED"
    ) -> bool:
        """
        Handles gateway webhook callback when a patient grants/revokes consent on ABHA app.
        """
        stmt = (
            update(ConsentArtifact)
            .where(ConsentArtifact.consent_request_id == consent_request_id)
            .values(
                consent_artifact_id=consent_artifact_id,
                status=status,
                updated_at=datetime.now(timezone.utc),
            )
        )
        await self.db.execute(stmt)
        await self.db.commit()
        logger.info(f"Consent {consent_request_id} updated with artifact {consent_artifact_id} -> {status}")
        return True

    async def list_consents(
        self, patient_id: Optional[UUID] = None, include_expired: bool = False
    ) -> List[ConsentArtifact]:
        """Lists consent artifacts for a patient or entire tenant."""
        stmt = select(ConsentArtifact).where(ConsentArtifact.tenant_id == self.tenant_id)
        if patient_id:
            stmt = stmt.where(ConsentArtifact.patient_id == patient_id)
        if not include_expired:
            now = datetime.now(timezone.utc)
            stmt = stmt.where(
                (ConsentArtifact.expires_at.is_(None)) | (ConsentArtifact.expires_at > now)
            )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    # =========================================================================
    # HIU / HIP Health Data Transfer Flow
    # =========================================================================

    async def initiate_hiu_data_request(self, req: HIUDataRequest) -> Dict[str, Any]:
        """
        HIU Data Flow:
        1. Generates ephemeral ECDH Key Pair
        2. Sends data request notification to HIP with our public key
        3. Awaits encrypted data push from HIP
        """
        # Generate X25519 key pair for this transfer session
        priv_key_b64, pub_key_b64 = ABDMCrypto.generate_key_pair()
        enc_secret = settings.KEY_ENCRYPTION_SECRET or settings.JWT_SECRET
        encrypted_priv_key = ABDMCrypto.encrypt_private_key(priv_key_b64, enc_secret)

        job = DataTransferJob(
            tenant_id=self.tenant_id,
            consent_artifact_id=req.consent_artifact_id,
            role="HIU",
            status="INITIATED",
            our_private_key=encrypted_priv_key,
            our_public_key=pub_key_b64,
        )
        self.db.add(job)
        await self.db.commit()

        # Notify HIP via ABDM Gateway
        payload = {
            "hiRequest": {
                "consent": {"id": req.consent_artifact_id},
                "keyMaterial": {
                    "cryptoAlg": "ECDH",
                    "curve": settings.CRYPTO_CURVE,
                    "dhPublicKey": {
                        "expiry": (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat(),
                        "parameters": "Curve25519/32byte",
                        "keyValue": pub_key_b64,
                    },
                },
            }
        }
        await self.gateway.notify_hip_data_transfer(payload)

        return {
            "transfer_job_id": str(job.id),
            "consent_artifact_id": req.consent_artifact_id,
            "status": "INITIATED",
            "message": "Ephemeral key material generated and dispatched to HIP",
        }

    async def process_incoming_encrypted_data(
        self,
        transfer_job_id: UUID,
        encrypted_data_b64: str,
        nonce_b64: str,
        iv_b64: str,
        hip_public_key_b64: str,
    ) -> str:
        """
        Decrypts incoming FHIR payload from HIP using ABDM AES-GCM-256 specification.
        """
        stmt = select(DataTransferJob).where(
            DataTransferJob.id == transfer_job_id,
            DataTransferJob.tenant_id == self.tenant_id,
        )
        result = await self.db.execute(stmt)
        job = result.scalar_one_or_none()
        if not job:
            raise ValueError(f"Transfer job {transfer_job_id} not found")

        enc_secret = settings.KEY_ENCRYPTION_SECRET or settings.JWT_SECRET
        priv_key_b64 = ABDMCrypto.decrypt_private_key(job.our_private_key, enc_secret)

        decrypted_fhir_json = ABDMCrypto.decrypt_health_data(
            encrypted_data_b64=encrypted_data_b64,
            nonce_b64=nonce_b64,
            iv_b64=iv_b64,
            recipient_private_key_b64=priv_key_b64,
            sender_public_key_b64=hip_public_key_b64,
        )

        job.status = "DECRYPTED"
        job.completed_at = datetime.now(timezone.utc)
        await self.db.commit()

        logger.info(f"Successfully decrypted ABDM health data for job {transfer_job_id}")
        return decrypted_fhir_json

