"""
FHIR Service — Configuration

Environment-based settings for the FHIR microservice.
"""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Service
    SERVICE_NAME: str = "fhir-service"
    SERVICE_PORT: int = 8004
    ENVIRONMENT: str = "development"
    DEBUG: bool = True
    LOG_LEVEL: str = "INFO"

    # PostgreSQL
    POSTGRES_HOST: str = "postgres"
    POSTGRES_PORT: int = 5432
    POSTGRES_USER: str = "ccip_admin"
    POSTGRES_PASSWORD: str = "ccip_dev_password"
    POSTGRES_DB: str = "ccip"  # Shared database with fhir_schema

    # Redis
    REDIS_HOST: str = "redis"
    REDIS_PORT: int = 6379
    REDIS_PASSWORD: str | None = None
    REDIS_DB: int = 0

    # MinIO (S3-compatible storage)
    MINIO_ENDPOINT: str = "minio:9000"
    MINIO_ACCESS_KEY: str = "ccip_minio"
    MINIO_SECRET_KEY: str = "ccip_minio_dev"
    MINIO_BUCKET: str = "ccip-fhir-documents"
    MINIO_USE_SSL: bool = False

    # Service URLs
    PATIENT_SERVICE_URL: str = "http://patient-service:8002"
    ORG_SERVICE_URL: str = "http://org-service:8003"
    KG_SERVICE_URL: str = "http://kg-service:8006"
    VECTOR_SERVICE_URL: str = "http://vector-service:8007"

    @property
    def database_url(self) -> str:
        """Async PostgreSQL connection string."""
        return (
            f"postgresql+asyncpg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    @property
    def redis_url(self) -> str:
        """Redis connection URL."""
        if self.REDIS_PASSWORD:
            return f"redis://:{self.REDIS_PASSWORD}@{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}"
        return f"redis://{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}"


settings = Settings()
