"""Configuration de l'application, chargée depuis l'environnement."""

from functools import lru_cache
from pathlib import Path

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

    # --- Authentification & sessions ---
    app_base_url: str = "http://localhost:8000"
    app_secret_key: str = "dev-secret-change-me"
    session_cookie_name: str = "event_in_session"
    session_ttl_seconds: int = 604800  # 7 jours
    auth_token_ttl_minutes: int = 15

    # --- Médias (Lot 3) ---
    upload_dir: Path = Path("/app/data/uploads")
    max_upload_size_mb: int = 5

    # --- Exploitation (Lot 6) ---
    login_rate_limit_per_minute: int = 10  # 0 = limite désactivée

    # --- HelloAsso (Lot 5) ---
    helloasso_env: str = "sandbox"  # `sandbox` ou `production`
    helloasso_client_id: str = ""
    helloasso_client_secret: str = ""
    helloasso_org_slug: str = ""
    helloasso_webhook_secret: str = ""

    @property
    def helloasso_base_url(self) -> str:
        """URL de base de l'API HelloAsso selon l'environnement choisi."""
        if self.helloasso_env == "production":
            return "https://api.helloasso.com"
        return "https://api.helloasso-sandbox.com"

    @property
    def helloasso_configured(self) -> bool:
        """Le paiement HelloAsso est-il utilisable (identifiants complets) ?"""
        return bool(
            self.helloasso_client_id and self.helloasso_client_secret and self.helloasso_org_slug
        )

    # --- SMTP (laisser SMTP_HOST vide en dev/test : le lien est journalisé) ---
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_use_tls: bool = True
    smtp_from_email: str = "noreply@event-in.local"
    smtp_from_name: str = "Event-In"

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
