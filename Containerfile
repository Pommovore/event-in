# syntax=docker/dockerfile:1
# Event-In — image applicative multi-stage, compatible Podman rootless.

# --- Étape de construction : dépendances + paquets via uv ---
FROM python:3.12-slim AS builder

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /app

# Dépendances d'abord (couche mise en cache tant que pyproject/uv.lock sont stables).
# README.md est requis par hatchling (champ `readme` du pyproject.toml).
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-install-project --no-dev

# Source applicative ensuite
COPY src ./src
COPY alembic.ini ./
COPY migrations ./migrations
RUN uv sync --frozen --no-dev

# --- Étape finale : image d'exécution minimale, non-root ---
FROM python:3.12-slim AS runtime

# Utilisateur dédié non-root (uid/gid 10001)
RUN groupadd --gid 10001 eventin \
    && useradd --uid 10001 --gid eventin --home-dir /app --shell /usr/sbin/nologin eventin

WORKDIR /app

COPY --from=builder --chown=10001:10001 /app/.venv /app/.venv
COPY --from=builder --chown=10001:10001 /app/src /app/src
COPY --from=builder --chown=10001:10001 /app/alembic.ini /app/alembic.ini
COPY --from=builder --chown=10001:10001 /app/migrations /app/migrations

# Répertoire des médias (icônes, bannières) : writable pour le volume nommé rootless.
RUN mkdir -p /app/data/uploads && chown -R 10001:10001 /app/data

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

USER 10001:10001

EXPOSE 8000

# Sonde de santé : l'application doit répondre 200 sur /health
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import sys,urllib.request; r=urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4); sys.exit(0 if r.status==200 else 1)"]

CMD ["sh", "-c", "alembic upgrade head && exec uvicorn event_in.main:app --host 0.0.0.0 --port 8000"]
