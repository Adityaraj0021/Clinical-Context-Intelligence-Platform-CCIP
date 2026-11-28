"""
Audit Service — Configuration
"""

from typing import Optional
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Service configuration loaded from environment variables."""

    # Service
    SERVICE_NAME: str = "audit-service"
    SERVICE_PORT: int = 8011
    LOG_LEVEL: str = "INFO"

    # PostgreSQL (metadata store)
    POSTGRES_USER: str = "ccip_admin"
    POSTGRES_PASSWORD: str = "CHANGE_ME_POSTGRES_PASSWORD"
    POSTGRES_HOST: str = "postgres"
    POSTGRES_PORT: int = 5432
    POSTGRES_DB: str = "ccip"

    # Redis
    REDIS_HOST: str = "redis"
    REDIS_PORT: int = 6379
    REDIS_DB: int = 6
    REDIS_PASSWORD: Optional[str] = None

    # JWT
    JWT_SECRET: str = "CHANGE_ME_JWT_SECRET_KEY_MIN_32_CHARS"
    JWT_ALGORITHM: str = "HS256"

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

