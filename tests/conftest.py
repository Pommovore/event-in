"""Fixtures partagées : instance PostgreSQL de test et utilitaires."""

import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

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
