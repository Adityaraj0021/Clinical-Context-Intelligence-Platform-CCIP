"""
Vector Service — Configuration
"""

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Service configuration loaded from environment variables."""

    # Service
    SERVICE_NAME: str = "vector-service"
    SERVICE_PORT: int = 8007
    LOG_LEVEL: str = "INFO"

    # PostgreSQL (metadata)
    POSTGRES_USER: str = "ccip_admin"
    POSTGRES_PASSWORD: str = "CHANGE_ME_POSTGRES_PASSWORD"
    POSTGRES_HOST: str = "postgres"
    POSTGRES_PORT: int = 5432
    POSTGRES_DB: str = "ccip"

    # Qdrant
    QDRANT_HOST: str = "qdrant"
    QDRANT_PORT: int = 6333
    QDRANT_GRPC_PORT: int = 6334
    QDRANT_USE_GRPC: bool = False
    QDRANT_API_KEY: str | None = None

    # Embedding providers
    # Provider: "openai" | "local" (sentence-transformers)
    EMBEDDING_PROVIDER: str = "openai"
    OPENAI_API_KEY: str | None = None
    OPENAI_EMBEDDING_MODEL: str = "text-embedding-3-small"
    LOCAL_EMBEDDING_MODEL: str = "sentence-transformers/all-MiniLM-L6-v2"

    # Embedding dimensions (must match the model)
    # text-embedding-3-small → 1536, all-MiniLM-L6-v2 → 384
    EMBEDDING_DIMENSIONS: int = 1536

    # Qdrant collection settings
    QDRANT_COLLECTION_NAME: str = "clinical_vectors"
    QDRANT_DISTANCE: str = "Cosine"  # Cosine | Dot | Euclid

    # Batch processing
    EMBEDDING_BATCH_SIZE: int = 32
    MAX_TEXT_LENGTH: int = 8192  # chars; truncate before embedding

    # Redis (caching)
    REDIS_HOST: str = "redis"
    REDIS_PORT: int = 6379
    REDIS_DB: int = 2
    REDIS_PASSWORD: str | None = None
    CACHE_TTL_SECONDS: int = 3600  # 1 hour

    # JWT
    JWT_SECRET: str = "CHANGE_ME_JWT_SECRET_KEY_MIN_32_CHARS"
    JWT_ALGORITHM: str = "HS256"

    # External services
    CLINICAL_SERVICE_URL: str = "http://clinical-service:8005"
    FHIR_SERVICE_URL: str = "http://fhir-service:8004"
    PATIENT_SERVICE_URL: str = "http://patient-service:8002"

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
    def qdrant_url(self) -> str:
        return f"http://{self.QDRANT_HOST}:{self.QDRANT_PORT}"

    @property
    def redis_url(self) -> str:
        if self.REDIS_PASSWORD:
            return f"redis://:{self.REDIS_PASSWORD}@{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}"
        return f"redis://{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}"


settings = Settings()

