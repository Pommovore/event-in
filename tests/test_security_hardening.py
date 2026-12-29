"""Lot 6 : anti-brute-force sur /auth/login, en-têtes de sécurité, plan d'API masqué en prod."""

import shutil
import tempfile

import pytest
from httpx import ASGITransport, AsyncClient

from conftest import RecordingEmailChannel, extract_csrf
from event_in.config import Settings
from event_in.main import create_app


async def _post_login(client, csrf: str, email: str = "rate@example.com"):
    """Une tentative de connexion valide (CSRF OK) sur /auth/login."""
    return await client.post(
        "/auth/login", data={"channel": "email", "email": email, "csrf_token": csrf}
    )


async def test_login_rate_limit_blocks_eleventh_attempt(client) -> None:
    """Limite par défaut (10/min) : la 11e tentative (IP, adresse) reçoit 429 + Retry-After."""
    resp = await client.get("/auth/login")
    csrf = extract_csrf(resp.text)

    for attempt in range(1, 11):
        resp = await _post_login(client, csrf)
        assert resp.status_code == 200, f"tentative {attempt} refusée à tort"

    resp = await _post_login(client, csrf)
    assert resp.status_code == 429
    assert "Retry-After" in resp.headers
    assert int(resp.headers["Retry-After"]) >= 1
    # Le 11e essai est bloqué AVANT tout envoi de courriel : 10 envois seulement.
    assert len(client.recorder.sends) == 10


async def test_login_rate_limit_zero_disables_control(client) -> None:
    """`LOGIN_RATE_LIMIT_PER_MINUTE=0` désactive totalement la limite."""
    client.app.state.settings.login_rate_limit_per_minute = 0
    resp = await client.get("/auth/login")
    csrf = extract_csrf(resp.text)

    for attempt in range(1, 12):
        resp = await _post_login(client, csrf)
        assert resp.status_code == 200, f"tentative {attempt} bloquée avec limite=0"


async def test_login_rate_limit_custom_limit_and_key_isolation(migrated_database) -> None:
    """Limite configurable (2) : 429 dès la 3e tentative ; une autre adresse reste libre."""
    upload_dir = tempfile.mkdtemp(prefix="event-in-uploads-")
    settings = Settings(
        _env_file=None,
        database_url=migrated_database,
        app_secret_key="test-secret-key",
        upload_dir=upload_dir,
        login_rate_limit_per_minute=2,
    )
    app = create_app(settings)
    recorder = RecordingEmailChannel()
    try:
        async with app.router.lifespan_context(app):
            app.state.channels["email"] = recorder
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://testserver") as http:
                resp = await http.get("/auth/login")
                csrf = extract_csrf(resp.text)

                for _ in range(2):
                    assert (await _post_login(http, csrf)).status_code == 200

                blocked = await _post_login(http, csrf)
                assert blocked.status_code == 429
                assert int(blocked.headers["Retry-After"]) >= 1

                # Clé de fenêtre différente (autre adresse) : toujours autorisée.
                other = await _post_login(http, csrf, email="other@example.com")
                assert other.status_code == 200
    finally:
        shutil.rmtree(upload_dir, ignore_errors=True)


async def test_security_headers_on_every_response(client) -> None:
    """Les en-têtes de sécurité figurent sur toutes les réponses, succès comme erreurs."""
    for path, expected_status in (("/auth/login", 200), ("/page-inexistante", 404)):
        resp = await client.get(path)
        assert resp.status_code == expected_status
        assert resp.headers["x-content-type-options"] == "nosniff"
        assert resp.headers["x-frame-options"] == "DENY"
        assert resp.headers["referrer-policy"] == "strict-origin-when-cross-origin"
        assert resp.headers["permissions-policy"] == "camera=(), microphone=(), geolocation=()"


def _bare_app(app_env: str):
    """App sans lifespan (les routes docs/404 ne touchent ni base ni état)."""
    return create_app(Settings(_env_file=None, app_secret_key="test-secret-key", app_env=app_env))


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
async def test_api_docs_hidden_in_production(path: str) -> None:
    """En `APP_ENV=production`, le plan d'API n'est pas exposé (404)."""
    async with AsyncClient(
        transport=ASGITransport(app=_bare_app("production")), base_url="http://testserver"
    ) as http:
        assert (await http.get(path)).status_code == 404


@pytest.mark.parametrize("env", ["test", "pre-production"])
async def test_api_docs_visible_outside_production(env: str) -> None:
    """Hors production (test, pre-production), docs et OpenAPI restent accessibles."""
    async with AsyncClient(
        transport=ASGITransport(app=_bare_app(env)), base_url="http://testserver"
    ) as http:
        assert (await http.get("/docs")).status_code == 200
        assert (await http.get("/redoc")).status_code == 200
        assert (await http.get("/openapi.json")).status_code == 200
