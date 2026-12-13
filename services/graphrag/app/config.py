"""
GraphRAG Service — Configuration
"""

from typing import Optional
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Service configuration loaded from environment variables."""

    # Service
    SERVICE_NAME: str = "graphrag-service"
    SERVICE_PORT: int = 8008
    ENVIRONMENT: str = "development"
    LOG_LEVEL: str = "INFO"

    # PostgreSQL (metadata store)
    POSTGRES_USER: str = "ccip_admin"
    POSTGRES_PASSWORD: str = "CHANGE_ME_POSTGRES_PASSWORD"
    POSTGRES_HOST: str = "postgres"
    POSTGRES_PORT: int = 5432
    POSTGRES_DB: str = "ccip"

    # Redis (caching)
    REDIS_HOST: str = "redis"
    REDIS_PORT: int = 6379
    REDIS_DB: int = 3
    REDIS_PASSWORD: Optional[str] = None
    CACHE_TTL_SECONDS: int = 1800  # 30 minutes

    # JWT
    JWT_SECRET: str = "CHANGE_ME_JWT_SECRET_KEY_MIN_32_CHARS"
    JWT_ALGORITHM: str = "HS256"

    # LLM Configuration
    # Provider: "openai" | "anthropic" | "mock"
    LLM_PROVIDER: str = "openai"
    OPENAI_API_KEY: Optional[str] = None
    OPENAI_MODEL: str = "gpt-4o-mini"
    ANTHROPIC_API_KEY: Optional[str] = None
    ANTHROPIC_MODEL: str = "claude-3-5-sonnet-20241022"
    LLM_TEMPERATURE: float = 0.1
    MAX_TOKENS: int = 2048

    # Downstream Microservices
    KG_SERVICE_URL: str = "http://kg-service:8006"
    VECTOR_SERVICE_URL: str = "http://vector-service:8007"
    CLINICAL_SERVICE_URL: str = "http://clinical-service:8005"
    PATIENT_SERVICE_URL: str = "http://patient-service:8002"
    FHIR_SERVICE_URL: str = "http://fhir-service:8004"
    NOTIFICATION_SERVICE_URL: str = "http://notification-service:8010"

    # Retrieval parameters
    MAX_GRAPH_DEPTH: int = 2
    VECTOR_TOP_K: int = 8
    VECTOR_MIN_SCORE: float = 0.55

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

