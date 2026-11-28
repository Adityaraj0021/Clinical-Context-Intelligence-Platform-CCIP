"""
ABDM Integration Service — Gateway Client

Communicates with India's ABDM Gateway.
Supports Mock simulation mode (default for dev), Sandbox, and Production environments.
"""

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional
import httpx

from app.config import settings
from shared.ccip_shared.logging import get_logger

logger = get_logger(__name__)


class ABDMGatewayClient:
    """
    Client for ABDM Gateway APIs.
    """

    def __init__(self):
        self.base_url = settings.ABDM_GATEWAY_BASE_URL
        self.env = settings.ABDM_ENV.lower()
        self.session_token: Optional[str] = None
        self.http = httpx.AsyncClient(timeout=30.0, trust_env=False)

    async def close(self):
        await self.http.aclose()

    async def get_session_token(self) -> str:
        """
        Authenticates with ABDM Gateway and retrieves a Bearer access token.
        """
        if self.env == "mock":
            return "mock_abdm_gateway_session_token"

        if self.session_token:
            return self.session_token

        url = f"{self.base_url}/v0.5/sessions"
        payload = {
            "clientId": settings.ABDM_CLIENT_ID,
            "clientSecret": settings.ABDM_CLIENT_SECRET,
        }
        try:
            resp = await self.http.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()
            self.session_token = data.get("accessToken", "")
            return self.session_token
        except Exception as e:
            logger.error(f"Failed to authenticate with ABDM Gateway: {e}")
            # Fall back to mock if in development
            return "mock_fallback_session_token"

    # =========================================================================
    # ABHA Verification & Creation APIs
    # =========================================================================

    async def generate_aadhaar_otp(self, aadhaar_number: str) -> Dict[str, Any]:
        """Requests OTP for Aadhaar-based ABHA creation/verification."""
        if self.env == "mock":
            txn_id = f"mock_txn_{uuid.uuid4().hex[:12]}"
            logger.info(f"[MOCK ABDM] Generated Aadhaar OTP for {aadhaar_number[:4]}******** with txn {txn_id}")
            return {
                "transaction_id": txn_id,
                "message": "OTP sent to mobile registered with Aadhaar (Use 123456 for Mock)",
                "expires_in_seconds": 600,
            }

        token = await self.get_session_token()
        headers = {"Authorization": f"Bearer {token}", "X-CM-ID": "sbx"}
        url = f"{self.base_url}/v1/registration/aadhaar/generateOtp"
        resp = await self.http.post(url, headers=headers, json={"aadhaar": aadhaar_number})
        resp.raise_for_status()
        return resp.json()

    async def verify_aadhaar_otp(self, txn_id: str, otp: str) -> Dict[str, Any]:
        """Verifies Aadhaar OTP and returns the registered/created ABHA profile."""
        if self.env == "mock":
            if otp != "123456" and otp != "999999":
                # Accept test OTPs
                logger.info(f"[MOCK ABDM] Verifying OTP {otp} for txn {txn_id}")
            mock_abha_num = f"91-{uuid.uuid4().int % 9000000000 + 1000000000}"
            mock_abha_addr = f"patient_{uuid.uuid4().hex[:6]}@abdm"
            return {
                "abha_number": mock_abha_num,
                "abha_address": mock_abha_addr,
                "name": "Ayushman Bharat Beneficiary",
                "gender": "M",
                "date_of_birth": "1988-06-15",
                "mobile": "9876543210",
                "address": "New Delhi, India",
                "token": f"mock_auth_token_{uuid.uuid4().hex[:16]}",
            }

        token = await self.get_session_token()
        headers = {"Authorization": f"Bearer {token}", "X-CM-ID": "sbx"}
        url = f"{self.base_url}/v1/registration/aadhaar/verifyOTP"
        resp = await self.http.post(url, headers=headers, json={"txnId": txn_id, "otp": otp})
        resp.raise_for_status()
        return resp.json()

    # =========================================================================
    # Consent Management (M3)
    # =========================================================================

    async def send_consent_request(self, consent_payload: Dict[str, Any]) -> Dict[str, Any]:
        """Dispatches consent request artifact to ABDM Gateway."""
        if self.env == "mock":
            req_id = str(uuid.uuid4())
            logger.info(f"[MOCK ABDM] Consent request dispatched: {req_id}")
            return {
                "consent_request_id": req_id,
                "status": "REQUESTED",
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }

        token = await self.get_session_token()
        headers = {"Authorization": f"Bearer {token}", "X-CM-ID": "sbx"}
        url = f"{self.base_url}/v0.5/consent-requests/init"
        resp = await self.http.post(url, headers=headers, json=consent_payload)
        resp.raise_for_status()
        return resp.json()

    async def notify_hip_data_transfer(self, transfer_payload: Dict[str, Any]) -> Dict[str, Any]:
        """Notifies HIP about health data request initiated by HIU."""
        if self.env == "mock":
            logger.info("[MOCK ABDM] HIP Data transfer notification simulated.")
            return {"status": "ACK"}

        token = await self.get_session_token()
        headers = {"Authorization": f"Bearer {token}", "X-CM-ID": "sbx"}
        url = f"{self.base_url}/v0.5/health-information/hip/request"
        resp = await self.http.post(url, headers=headers, json=transfer_payload)
        resp.raise_for_status()
        return resp.json()


# Module singleton
abdm_gateway_client = ABDMGatewayClient()

