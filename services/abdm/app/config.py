"""
ABDM Integration Service — Configuration
"""

from typing import Optional
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Service configuration loaded from environment variables."""

    # Service
    SERVICE_NAME: str = "abdm-service"
    SERVICE_PORT: int = 8009
    LOG_LEVEL: str = "INFO"

    # PostgreSQL (metadata store)
    POSTGRES_USER: str = "ccip_admin"
    POSTGRES_PASSWORD: str = "CHANGE_ME_POSTGRES_PASSWORD"
    POSTGRES_HOST: str = "postgres"
    POSTGRES_PORT: int = 5432
    POSTGRES_DB: str = "ccip"

    # Redis (caching gateway session tokens and OTP states)
    REDIS_HOST: str = "redis"
    REDIS_PORT: int = 6379
    REDIS_DB: int = 4
    REDIS_PASSWORD: Optional[str] = None

    # JWT
    JWT_SECRET: str = "CHANGE_ME_JWT_SECRET_KEY_MIN_32_CHARS"
    JWT_ALGORITHM: str = "HS256"

    # ABDM Gateway Configuration
    # Mode: "sandbox" | "production" | "mock"
    ABDM_ENV: str = "mock"
    ABDM_CLIENT_ID: Optional[str] = None
    ABDM_CLIENT_SECRET: Optional[str] = None
    ABDM_GATEWAY_BASE_URL: str = "https://dev.abdm.gov.in/gateway"
    ABDM_HIU_ID: str = "CCIP_HIU_01"
    ABDM_HIP_ID: str = "CCIP_HIP_01"

    # Callback endpoints (where ABDM Gateway notifies our service)
    CALLBACK_BASE_URL: str = "http://gateway:8000/api/v1/abdm"

    # Cryptography
    CRYPTO_CURVE: str = "X25519"  # Standard ABDM encryption curve
    KEY_ENCRYPTION_SECRET: Optional[str] = None  # Falls back to JWT_SECRET if unset

    # Internal Microservices
    PATIENT_SERVICE_URL: str = "http://patient-service:8002"
    FHIR_SERVICE_URL: str = "http://fhir-service:8004"
    CLINICAL_SERVICE_URL: str = "http://clinical-service:8005"
    AUTH_SERVICE_URL: str = "http://auth-service:8001"

    class Config:
        env_file = ".env"
        case_sensitive = False
        extra = "ignore"

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+asyncpg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    @property
    def redis_url(self) -> str:
        if self.REDIS_PASSWORD:
            return f"redis://:{self.REDIS_PASSWORD}@{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}"
        return f"redis://{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}"


settings = Settings()

