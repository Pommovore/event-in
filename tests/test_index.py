"""Tests de la page d'accueil."""

from httpx import ASGITransport, AsyncClient

from event_in.config import Settings
from event_in.main import create_app


async def test_index_rend_french_page(migrated_database: str) -> None:
    """La page d'accueil s'affiche en français avec le nom de l'application."""
    app = create_app(Settings(_env_file=None, database_url=migrated_database))
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            response = await client.get("/")
    assert response.status_code == 200
    assert 'lang="fr"' in response.text
    assert "Event-In" in response.text
    assert "hx-get" in response.text  # HTMX présent pour le widget de santé
