"""
Notification Service — Multi-channel Providers

Pluggable delivery backends for Email, SMS, and Push.
Defaults to Console logging provider in development.
"""

from typing import Dict, Any, Optional
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

from app.config import settings
from shared.ccip_shared.logging import get_logger

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# Email Providers
# ---------------------------------------------------------------------------

class BaseEmailProvider:
    async def send(self, recipient: str, subject: str, body: str) -> Dict[str, Any]:
        raise NotImplementedError


class ConsoleEmailProvider(BaseEmailProvider):
    async def send(self, recipient: str, subject: str, body: str) -> Dict[str, Any]:
        logger.info(f"\n[EMAIL DISPATCH - CONSOLE]\nTo: {recipient}\nSubject: {subject}\nBody:\n{body}\n")
        return {"status": "DELIVERED", "provider": "console"}


class SMTPEmailProvider(BaseEmailProvider):
    async def send(self, recipient: str, subject: str, body: str) -> Dict[str, Any]:
        try:
            msg = MIMEMultipart()
            msg["From"] = settings.DEFAULT_FROM_EMAIL
            msg["To"] = recipient
            msg["Subject"] = subject
            msg.attach(MIMEText(body, "html" if "<html" in body.lower() else "plain"))

            with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT) as server:
                if settings.SMTP_TLS:
                    server.starttls()
                if settings.SMTP_USER and settings.SMTP_PASSWORD:
                    server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
                server.send_message(msg)

            return {"status": "DELIVERED", "provider": "smtp"}
        except Exception as e:
            logger.error(f"SMTP send failed: {e}")
            return {"status": "FAILED", "error": str(e), "provider": "smtp"}


# ---------------------------------------------------------------------------
# SMS Providers
# ---------------------------------------------------------------------------

class BaseSMSProvider:
    async def send(self, phone_number: str, message: str) -> Dict[str, Any]:
        raise NotImplementedError


class ConsoleSMSProvider(BaseSMSProvider):
    async def send(self, phone_number: str, message: str) -> Dict[str, Any]:
        logger.info(f"\n[SMS DISPATCH - CONSOLE]\nTo: {phone_number}\nMessage:\n{message}\n")
        return {"status": "DELIVERED", "provider": "console"}


class TwilioSMSProvider(BaseSMSProvider):
    async def send(self, phone_number: str, message: str) -> Dict[str, Any]:
        # Production Twilio delivery stub
        logger.info(f"[TWILIO SMS] Sending to {phone_number}")
        return {"status": "DELIVERED", "provider": "twilio"}


# ---------------------------------------------------------------------------
# Push Providers
# ---------------------------------------------------------------------------

class BasePushProvider:
    async def send(self, device_token: str, title: str, body: str) -> Dict[str, Any]:
        raise NotImplementedError


class ConsolePushProvider(BasePushProvider):
    async def send(self, device_token: str, title: str, body: str) -> Dict[str, Any]:
        logger.info(f"\n[PUSH DISPATCH - CONSOLE]\nToken: {device_token[:10]}...\nTitle: {title}\nBody: {body}\n")
        return {"status": "DELIVERED", "provider": "console"}


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

def get_email_provider() -> BaseEmailProvider:
    if settings.EMAIL_PROVIDER.lower() == "smtp":
        return SMTPEmailProvider()
    return ConsoleEmailProvider()


def get_sms_provider() -> BaseSMSProvider:
    if settings.SMS_PROVIDER.lower() == "twilio" and settings.TWILIO_ACCOUNT_SID:
        return TwilioSMSProvider()
    return ConsoleSMSProvider()


def get_push_provider() -> BasePushProvider:
    return ConsolePushProvider()

