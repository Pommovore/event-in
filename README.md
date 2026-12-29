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

## Authentification (Lot 1)

Connexion passwordless par lien envoyé sur un canal (email) :

- `GET /auth/login` — formulaire canal + adresse (CSRF).
- `POST /auth/login` — envoie le lien `{APP_BASE_URL}/auth/verify?token=…`
  (message générique anti-énumération).
- `GET /auth/verify` — consomme le jeton (usage unique, TTL 15 min), crée la
  session (cookie `HttpOnly`, `SameSite=Lax`, `Secure` en production).
- `POST /auth/logout` — supprime la session et le cookie.

Le **premier utilisateur** créé devient `super-admin` (verrou advisory
PostgreSQL contre les courses) ; les suivants sont `user`.

En dev/test, laisser `SMTP_HOST` vide dans `.env` : le lien est journalisé dans
les logs de l'application. Pour des envois réels en local :
`podman compose --profile mailpit up -d` puis `SMTP_HOST=mailpit`.

Le conteneur `app` applique `alembic upgrade head` automatiquement au démarrage.

## Événements, RBAC & approbation (Lot 2)

- Accueil : liste des événements `public`+`published`, « Mes événements » pour les
  connectés, lien « Administration » pour `admin`/`super-admin`.
- `GET|POST /events/new` (connecté) : proposition. Un `admin`/`super-admin` publie
  directement (et devient `event-admin`), un `user` simple crée un événement en
  `pending_approval`. Palier tarifaire initial optionnel (prix saisi en EUR,
  stocké en centimes).
- `GET /events/{slug}` : page dédiée, filtrée par `can_view_event` :
  - `public`+`published` : tous ;
  - `private`+`published` : admins ou membres de l'événement (rôles `invited-*` inclus) ;
  - autres statuts : créateur, admins globaux, `event-admin` de l'événement ;
  - sinon 404.
- `GET /admin/approvals` + `POST /admin/events/{id}/approve|reject` (`require_admin`) :
  l'approbation publie l'événement, renseigne `approved_by` et nomme le créateur
  `event-admin`.
- Rôles par événement (`event_user_roles`) : `event-admin`, `attendee`, `crew`,
  `volunteer` et leurs variantes `invited-*`. `is_event_admin` est strict :
  `invited-event-admin`, `crew`, `volunteer`, `attendee` n'ont aucun droit d'admin.
- À la confirmation d'une identité (vérification email), les pré-invitations
  `invited-<statut>` sont converties en `<statut>` (doublons évités).

## Convention

Voir `HERMES_RULES.md` (code en anglais, commentaires/docstrings/UI en français,
`uv` obligatoire, aucun secret committé).

