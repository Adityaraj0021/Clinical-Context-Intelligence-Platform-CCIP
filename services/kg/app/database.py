"""
Knowledge Graph Service — Database Connections

Both Neo4j (graph) and PostgreSQL (metadata) connections.
"""

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import declarative_base

from app.config import settings

# PostgreSQL for metadata tracking
engine = create_async_engine(
    settings.database_url,
    echo=settings.LOG_LEVEL == "DEBUG",
    pool_pre_ping=True,
    pool_size=10,
    max_overflow=20,
)

AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)

Base = declarative_base()


async def get_db():
    """Dependency for FastAPI routes (PostgreSQL)."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()
