"""
Patient Service — Configuration
"""

from pydantic_settings import BaseSettings


class PatientSettings(BaseSettings):
    SERVICE_NAME: str = "patient-service"
    SERVICE_PORT: int = 8002
    ENVIRONMENT: str = "development"
    DEBUG: bool = True
    LOG_LEVEL: str = "INFO"

    POSTGRES_HOST: str = "postgres"
    POSTGRES_PORT: int = 5432
    POSTGRES_USER: str = "ccip_admin"
    POSTGRES_PASSWORD: str = "ccip_dev_password"
    POSTGRES_DB: str = "ccip"

    REDIS_HOST: str = "redis"
    REDIS_PORT: int = 6379
    REDIS_PASSWORD: str = ""
    REDIS_DB: int = 0

    AUTH_SERVICE_URL: str = "http://auth-service:8001"
    OTEL_EXPORTER_OTLP_ENDPOINT: str = ""

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+asyncpg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    @property
    def redis_url(self) -> str:
        auth = f":{self.REDIS_PASSWORD}@" if self.REDIS_PASSWORD else ""
        return f"redis://{auth}{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}"

    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "ignore"


settings = PatientSettings()
