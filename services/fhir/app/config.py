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
    CLINICAL_SERVICE_URL: str = "http://clinical-service:8005"
    KG_SERVICE_URL: str = "http://kg-service:8006"
    VECTOR_SERVICE_URL: str = "http://vector-service:8007"

    # 3-Tier OCR & VLM Configuration
    OCR_TIER1_MIN_CHARS_PER_PAGE: int = 30
    OCR_TIER2_MIN_CONFIDENCE: float = 0.70
    OCR_TABLE_ENGINE: str = "rapidocr"  # rapidocr | docling
    PRESCRIPTION_VERIFIED_MIN_CONFIDENCE: float = 0.80
    VLM_PROVIDER: str = "ollama"  # ollama | vllm | gemini | disabled
    VLM_BASE_URL: str = "http://ollama:11434"
    VLM_MODEL: str = "qwen2.5vl:7b"

    # Terminology Services (BHTS + CLNtk v3.0)
    ENABLE_BHTS: bool = True
    BHTS_BASE_URL: str = "https://www.nrces.in/bhts/api/v1/ts/fhir"
    BHTS_API_KEY: str = ""
    ENABLE_CLNTK: bool = False
    CLNTK_BASE_URL: str = "http://localhost:8090"
    CLNTK_SEARCH_PATH: str = "/api/v1/search"
    TERMINOLOGY_TIMEOUT_SECONDS: float = 5.0
    TERMINOLOGY_CACHE_TTL_SECONDS: int = 86400
    TERMINOLOGY_MAX_RETRIES: int = 2
    TERMINOLOGY_VALIDATE_ON_INGEST: bool = False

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
