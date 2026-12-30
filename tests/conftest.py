"""Fixtures partagées : instance PostgreSQL de test et utilitaires."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from event_in.channels.email import EmailChannel
from event_in.config import Settings
from event_in.main import create_app

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _to_asyncpg_url(url: str) -> str:
    """Convertit une URL PostgreSQL classique en URL asyncpg (SQLAlchemy)."""
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+asyncpg://", 1)
    return url


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    """URL PostgreSQL de test : `TEST_DATABASE_URL` si fourni, sinon instance embarquée."""
    env_url = os.environ.get("TEST_DATABASE_URL")
    if env_url:
        yield _to_asyncpg_url(env_url)
        return

    pgserver = pytest.importorskip(
        "pgserver", reason="pgserver absent et TEST_DATABASE_URL non défini"
    )
    data_dir = tempfile.mkdtemp(prefix="event-in-pg-")
    server = pgserver.get_server(data_dir)
    try:
        yield _to_asyncpg_url(server.get_uri())
    finally:
        server.cleanup()
        shutil.rmtree(data_dir, ignore_errors=True)


@pytest.fixture(scope="session")
def migrated_database(database_url: str) -> str:
    """Applique les migrations Alembic sur la base de test et retourne son URL."""
    env = {**os.environ, "DATABASE_URL": database_url}
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=PROJECT_ROOT,
        env=env,
        check=True,
    )
    return database_url


def extract_csrf(html: str) -> str:
    """Récupère la valeur du champ caché CSRF dans une page HTML."""
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match is not None, "champ caché csrf_token introuvable dans la page"
    return match.group(1)


class RecordingEmailChannel(EmailChannel):
    """Canal courriel factice : enregistre les envois au lieu d'envoyer."""

    def __init__(self) -> None:
        super().__init__(Settings(_env_file=None))
        self.sends: list[tuple[str, str]] = []
        self.notifications: list[tuple[str, str, str]] = []

    async def send_verification(self, identifier: str, link: str) -> None:
        self.sends.append((identifier, link))

    async def send_notification(self, identifier: str, subject: str, body: str) -> None:
        self.notifications.append((identifier, subject, body))


@pytest.fixture()
async def db_session(database_url: str) -> AsyncIterator[AsyncSession]:
    """Session SQL directe pour inspecter la base ; tables purgées après chaque test."""
    engine = create_async_engine(database_url)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with session_factory() as session:
            yield session
    finally:
        async with engine.begin() as connection:
            await connection.execute(
                text(
                    "TRUNCATE users, user_identities, auth_tokens, sessions, "
                    "events, event_pricing_tiers, event_user_roles, registrations, payments CASCADE"
                )
            )
        await engine.dispose()


@pytest.fixture()
async def client(migrated_database: str, db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    """Client HTTP asynchrone sur l'app de test, avec canal courriel factice."""
    upload_dir = tempfile.mkdtemp(prefix="event-in-uploads-")
    settings = Settings(
        _env_file=None,
        database_url=migrated_database,
        app_secret_key="test-secret-key",
        upload_dir=upload_dir,
        helloasso_client_id="test-client-id",
        helloasso_client_secret="test-client-secret",
        helloasso_org_slug="test-org",
    )
    app = create_app(settings)
    recorder = RecordingEmailChannel()
    try:
        async with app.router.lifespan_context(app):
            app.state.channels["email"] = recorder
            transport = ASGITransport(app=app)
            async with AsyncClient(
                transport=transport, base_url="http://testserver"
            ) as http_client:
                http_client.recorder = recorder  # type: ignore[attr-defined]
                http_client.app = app  # type: ignore[attr-defined]
                yield http_client
    finally:
        shutil.rmtree(upload_dir, ignore_errors=True)
