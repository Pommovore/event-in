"""Accès asynchrone à PostgreSQL (SQLAlchemy 2.0 + asyncpg)."""

import logging

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from event_in.config import get_settings

logger = logging.getLogger(__name__)


def build_engine(database_url: str | None = None) -> AsyncEngine:
    """Crée le moteur asynchrone depuis une URL (défaut : réglages applicatifs)."""
    url = database_url or get_settings().database_url
    return create_async_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=10)


def build_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Crée l'usine de sessions asynchrones liée au moteur donné."""
    return async_sessionmaker(engine, expire_on_commit=False)


async def check_database(engine: AsyncEngine) -> bool:
    """Retourne True si PostgreSQL répond à une requête de test, False sinon."""
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
        return True
    except Exception:  # noqa: BLE001 — toute erreur de connexion signifie « indisponible »
        logger.warning("Vérification PostgreSQL échouée", exc_info=True)
        return False
