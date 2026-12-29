# Event-in

Gestion d'inscriptions à un évènement.

Environnements: test -> preprod -> prod (images conteneurs).

## Stack

Python 3.12 + `uv`, FastAPI + Uvicorn, PostgreSQL 16 (SQLAlchemy 2.0 async +
asyncpg + Alembic), Jinja2 + HTMX + Tailwind CSS. Conteneurs Podman rootless.

## Développement local

```bash
uv sync                       # installe Python 3.12 (épinglé) + dépendances
cp .env.example .env          # puis adapter POSTGRES_PASSWORD / DATABASE_URL
uv run alembic upgrade head   # applique les migrations
uv run uvicorn event_in.main:app --reload
```

## Qualité

```bash
uv run pytest                 # tests (PostgreSQL embarqué via pgserver,
                              # ou TEST_DATABASE_URL pour une instance dédiée)
uv run ruff check .           # lint
uv run ruff format --check .  # format
```

## Stack de test (Podman rootless)

```bash
cp .env.example .env          # adapter les valeurs
podman compose up --build     # app sur ${APP_PORT:-8000}, postgres:16-alpine
curl "http://localhost:${APP_PORT:-8000}/health"
```

## Convention

Voir `HERMES_RULES.md` (code en anglais, commentaires/docstrings/UI en français,
`uv` obligatoire, aucun secret committé).

