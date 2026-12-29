"""Configuration de l'application, chargée depuis l'environnement."""

from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Réglages applicatifs lus depuis les variables d'environnement (ou `.env`)."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Event-In"
    app_env: str = "dev"
    host: str = "127.0.0.1"
    app_port: int = 8000
    database_url: str = "postgresql+asyncpg://event_in:***@localhost:5432/event_in"

    @field_validator("database_url")
    @classmethod
    def _force_asyncpg_driver(cls, value: str) -> str:
        """Normalise l'URL PostgreSQL vers le pilote asyncpg (SQLAlchemy 2.0 asynchrone)."""
        if value.startswith("postgresql://"):
            return value.replace("postgresql://", "postgresql+asyncpg://", 1)
        if value.startswith("postgres://"):
            return value.replace("postgres://", "postgresql+asyncpg://", 1)
        return value


@lru_cache
def get_settings() -> Settings:
    """Retourne les réglages applicatifs (lus une seule fois, puis mis en cache)."""
    return Settings()
