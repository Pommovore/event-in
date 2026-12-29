"""Tests de la configuration (`event_in.config`)."""

from event_in.config import Settings


def test_defaults() -> None:
    """Les valeurs par défaut sont cohérentes et utilisent le pilote asyncpg."""
    settings = Settings(_env_file=None)
    assert settings.app_name == "Event-In"
    assert settings.app_port == 8000
    assert settings.database_url.startswith("postgresql+asyncpg://")


def test_plain_postgres_url_is_normalised() -> None:
    """Une URL `postgresql://` est normalisée vers `postgresql+asyncpg://`."""
    settings = Settings(_env_file=None, database_url="postgresql://user:***@db:5432/event_in")
    assert settings.database_url == "postgresql+asyncpg://user:***@db:5432/event_in"


def test_env_var_override(monkeypatch) -> None:
    """Les variables d'environnement ont la priorité sur les valeurs par défaut."""
    monkeypatch.setenv("APP_PORT", "9000")
    monkeypatch.setenv("APP_ENV", "test")
    settings = Settings(_env_file=None)
    assert settings.app_port == 9000
    assert settings.app_env == "test"
