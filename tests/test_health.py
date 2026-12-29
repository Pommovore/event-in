"""Tests de la route /health."""

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from event_in.config import Settings
from event_in.main import create_app


async def _get_health(app: FastAPI) -> tuple[int, dict]:
    """Déclenche le cycle de vie de l'app et interroge /health."""
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            response = await client.get("/health")
    return response.status_code, response.json()


async def test_health_up_with_postgres(migrated_database: str) -> None:
    """Avec PostgreSQL joignable, /health répond 200 et database « up »."""
    app = create_app(Settings(_env_file=None, database_url=migrated_database))
    status_code, body = await _get_health(app)
    assert status_code == 200
    assert body == {"status": "ok", "database": "up"}


async def test_health_down_when_postgres_unreachable() -> None:
    """Quand PostgreSQL est injoignable, /health répond 503 et database « down »."""
    app = create_app(
        Settings(
            _env_file=None,
            database_url="postgresql+asyncpg://nobody:***@127.0.0.1:59999/event_in",
        )
    )
    status_code, body = await _get_health(app)
    assert status_code == 503
    assert body == {"status": "degraded", "database": "down"}
