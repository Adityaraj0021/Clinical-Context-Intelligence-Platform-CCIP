"""
API Gateway — Configuration
"""

from __future__ import annotations

from pydantic_settings import BaseSettings


class GatewaySettings(BaseSettings):
    """Gateway-specific configuration loaded from environment variables."""

    # Service identity
    SERVICE_NAME: str = "gateway"
    SERVICE_PORT: int = 8000
    ENVIRONMENT: str = "development"
    DEBUG: bool = True
    LOG_LEVEL: str = "INFO"

    # JWT
    JWT_SECRET_KEY: str = "CHANGE_ME_JWT_SECRET_KEY_MIN_32_CHARS"
    JWT_ALGORITHM: str = "HS256"

    # Redis (rate limiting)
    REDIS_HOST: str = "redis"
    REDIS_PORT: int = 6379
    REDIS_PASSWORD: str = ""
    REDIS_DB: int = 0

    # Rate limiting
    RATE_LIMIT_PER_MINUTE: int = 60
    RATE_LIMIT_BURST: int = 10

    # Downstream service URLs
    AUTH_SERVICE_URL: str = "http://auth-service:8001"
    PATIENT_SERVICE_URL: str = "http://patient-service:8002"
    ORG_SERVICE_URL: str = "http://org-service:8003"
    FHIR_SERVICE_URL: str = "http://fhir-service:8004"
    CLINICAL_SERVICE_URL: str = "http://clinical-service:8005"
    KG_SERVICE_URL: str = "http://kg-service:8006"
    VECTOR_SERVICE_URL: str = "http://vector-service:8007"
    GRAPHRAG_SERVICE_URL: str = "http://graphrag-service:8008"
    ABDM_SERVICE_URL: str = "http://abdm-service:8009"
    NOTIFICATION_SERVICE_URL: str = "http://notification-service:8010"
    AUDIT_SERVICE_URL: str = "http://audit-service:8011"

    # OpenTelemetry
    OTEL_EXPORTER_OTLP_ENDPOINT: str = ""

    @property
    def redis_url(self) -> str:
        auth = f":{self.REDIS_PASSWORD}@" if self.REDIS_PASSWORD else ""
        return f"redis://{auth}{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}"

    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "ignore"


settings = GatewaySettings()
