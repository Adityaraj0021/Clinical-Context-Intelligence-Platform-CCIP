"""
Knowledge Graph Service — Configuration

Environment-based settings for Neo4j and graph operations.
"""

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Service configuration."""
    
    # Service
    SERVICE_NAME: str = "kg-service"
    SERVICE_PORT: int = 8006
    LOG_LEVEL: str = "INFO"
    
    # PostgreSQL (for metadata tracking)
    POSTGRES_USER: str = "ccip_admin"
    POSTGRES_PASSWORD: str = "CHANGE_ME_POSTGRES_PASSWORD"
    POSTGRES_HOST: str = "localhost"
    POSTGRES_PORT: int = 5432
    POSTGRES_DB: str = "ccip"
    
    # Neo4j
    NEO4J_URI: str = "bolt://localhost:7687"
    NEO4J_USER: str = "neo4j"
    NEO4J_PASSWORD: str = "CHANGE_ME_NEO4J_PASSWORD"
    NEO4J_DATABASE: str = "neo4j"  # Default database
    
    # Redis (for caching)
    REDIS_HOST: str = "localhost"
    REDIS_PORT: int = 6379
    REDIS_DB: int = 0
    REDIS_PASSWORD: str | None = None
    
    # JWT
    JWT_SECRET: str = "CHANGE_ME_JWT_SECRET_KEY_MIN_32_CHARS"
    JWT_ALGORITHM: str = "HS256"
    
    # External Services
    CLINICAL_SERVICE_URL: str = "http://clinical-service:8005"
    PATIENT_SERVICE_URL: str = "http://patient-service:8002"
    FHIR_SERVICE_URL: str = "http://fhir-service:8004"
    
    # Graph Settings
    MAX_GRAPH_DEPTH: int = 5  # Maximum depth for graph traversal
    DEFAULT_PAGE_SIZE: int = 50
    MAX_NODES_PER_QUERY: int = 1000  # Limit for large queries
    ENABLE_GRAPH_CACHING: bool = True
    CACHE_TTL_SECONDS: int = 300  # 5 minutes
    
    # Entity Types
    SUPPORTED_NODE_TYPES: list[str] = [
        "Patient",
        "Condition",
        "Medication",
        "Procedure",
        "Observation",
        "Encounter",
        "Organization"
    ]
    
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
