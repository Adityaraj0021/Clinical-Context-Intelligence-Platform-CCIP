"""
Clinical Service — Configuration

Environment-based settings for entity resolution and clinical data processing.
"""

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Service configuration."""
    
    # Service
    SERVICE_NAME: str = "clinical-service"
    SERVICE_PORT: int = 8005
    LOG_LEVEL: str = "INFO"
    
    # Database
    POSTGRES_USER: str = "ccip_admin"
    POSTGRES_PASSWORD: str = "CHANGE_ME_POSTGRES_PASSWORD"
    POSTGRES_HOST: str = "localhost"
    POSTGRES_PORT: int = 5432
    POSTGRES_DB: str = "ccip"
    
    # Redis (for caching and rate limiting)
    REDIS_HOST: str = "localhost"
    REDIS_PORT: int = 6379
    REDIS_DB: int = 0
    REDIS_PASSWORD: str | None = None
    
    # JWT
    JWT_SECRET: str = "CHANGE_ME_JWT_SECRET_KEY_MIN_32_CHARS"
    JWT_ALGORITHM: str = "HS256"
    
    # External Services
    FHIR_SERVICE_URL: str = "http://fhir-service:8004"
    PATIENT_SERVICE_URL: str = "http://patient-service:8002"
    ORGANIZATION_SERVICE_URL: str = "http://org-service:8003"
    NOTIFICATION_SERVICE_URL: str = "http://notification-service:8010"
    
    # Entity Resolution Settings
    FUZZY_MATCH_THRESHOLD: float = 0.85  # Similarity threshold for fuzzy matching
    MIN_CONFIDENCE_SCORE: float = 0.70   # Minimum confidence for entity linking
    DUPLICATE_THRESHOLD: float = 0.90    # Threshold for duplicate detection
    
    # Clinical Context Settings
    MAX_ENTITY_HISTORY_DAYS: int = 1825  # 5 years of clinical history
    ENABLE_ML_DEDUPLICATION: bool = False  # Future: ML-based deduplication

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
    
    class Config:
        env_file = ".env"
        case_sensitive = False
        extra = "ignore"
    
    @property
    def database_url(self) -> str:
        """Async PostgreSQL connection string."""
        return (
            f"postgresql+asyncpg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )
    
    @property
    def redis_url(self) -> str:
        """Redis connection string."""
        if self.REDIS_PASSWORD:
            return f"redis://:{self.REDIS_PASSWORD}@{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}"
        return f"redis://{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}"


settings = Settings()
