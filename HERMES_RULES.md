# HERMES_RULES — Conventions de projet Event-In

Règles obligatoires pour toute contribution (agent Hermes et humains).

## Langue

- **Code en anglais** : variables, fonctions, classes, modules, tables et colonnes de base de données.
- **Commentaires, docstrings et interface utilisateur en français.**

## Outillage

- `uv` est l'unique gestionnaire de dépendances et d'environnement :
  - dépendances : `uv add` / `uv sync`
  - tests : `uv run pytest`
  - lint : `uv run ruff check .` et `uv run ruff format --check .`
- Python 3.12 minimum (épinglé dans `.python-version`).

## Secrets

- Ne commiter **aucun secret** ni fichier `.env`.
- Fournir et maintenir `.env.example` complet (toutes les variables, valeurs fictives).

## Conteneurs

- `Containerfile` multi-stage : Python 3.12 + `uv`, image finale la plus petite possible.
- L'exécution se fait sous un **utilisateur non-root (uid 10001)**.
- Compatibilité **Podman rootless** obligatoire (`compose.yaml` sans fonctionnalités
  rootful : pas de réseau `host`, pas de `privileged`, volumes nommés,
  port hôte configurable via `${APP_PORT:-8000}:8000`).
- `postgres:16-alpine` avec `healthcheck` `pg_isready` et
  `depends_on: condition: service_healthy` pour le service `app`.
