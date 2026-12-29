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

## Console d'administration & médias (Lot 3)

- `GET /admin` (`require_console_access` : `super-admin`, `admin` ou `event-admin`
  d'au moins un événement ; 403 strict pour `user`, `crew`, `volunteer`, `attendee`,
  `invited-event-admin`). Les admins globaux voient tous les événements + liens
  Approbations/Utilisateurs ; un `event-admin` ne voit que ses événements.
- `GET /admin/users` + `POST /admin/users/{id}` (`require_admin`) : le `super-admin`
  gère rôle/nom/activation de tous (le dernier `super-admin` actif ne peut être
  rétrogradé ni désactivé) ; l'`admin` ne touche que les `user` (nom/activation,
  403 sur toute promotion ou édition d'un pair).
- `GET /admin/events/{id}/edit` + POSTs `info`, `tiers`, `tiers/{tier_id}`,
  `form-schema`, `theme` (`require_event_admin` : globaux ou `event-admin` de CET
  événement) : paliers (prix EUR → centimes, ordre, activation), formulaire
  dynamique JSON validé par Pydantic (types text/textarea/number/email/select/
  checkbox/date, options pour select, clés uniques, ordre du tableau = affichage),
  couleurs `#RRGGBB` et uploads images.
- Uploads : extensions `.png/.jpg/.jpeg/.webp` uniquement (SVG exclu), magic bytes
  vérifiés, taille max `MAX_UPLOAD_SIZE_MB`, stockage `UPLOAD_DIR/{event_id}/` ;
  lecture par `GET /media/{event_id}/{filename}` (nom validé, anti path traversal).
- `GET /events/{slug}` applique la décoration (variables CSS `--event-primary`,
  `--event-bg`, `--event-text`), logo/bannière et l'aperçu du formulaire dynamique.

## Inscriptions, invitations & export CSV (Lot 4)

- Table `registrations` (unique par `(event_id, user_id)`) : statuts `invited`,
  `pending_payment`, `pending_validation`, `confirmed`, `rejected`, `cancelled` ;
  montants en centimes (`amount_due_cents`/`amount_paid_cents`), réponses au
  formulaire en JSONB, décideur `decided_by`.
- Une inscription (même `invited`) donne accès à un événement privé et l'ajoute
  à « Mes événements ».
- `POST /admin/events/{id}/invite` (`require_event_admin`) : email inconnu ->
  pré-création `User`+`UserIdentity` non vérifiée, rôles `invited-<statut>` et
  lien magique ; utilisateur vérifié -> rôles `<statut>` directs. Le montant
  (EUR -> centimes) est fixé sur l'inscription et prime sur les paliers.
- `POST /events/{slug}/register` : formulaire dynamique (paliers + champs
  `form_schema`, réponses validées : requis, nombre, email, options du select,
  date). Gratuit -> `confirmed` (ou `pending_validation` si
  `manual_validation_only`) + rôle `attendee` si aucun rôle ; payant ->
  `pending_payment` (HelloAsso au Lot 5).
- `/admin/events/{id}/registrations` : liste (email, rôles cumulés, statut,
  montants, réponses), décisions `confirmed`/`rejected` (avec `decided_by`),
  attribution/retrait de rôles. Nommer un co-`event-admin` exige une inscription
  `confirmed` (400 sinon).
- `GET /admin/events/{id}/export.csv` : UTF-8 avec BOM, `Content-Disposition`
  `inscrits-{slug}.csv`, colonnes fixes + une colonne par champ du formulaire,
  cellules `= + - @ tab CR` neutralisées (apostrophe anti-injection CSV).

## Paiement HelloAsso (Lot 5)

- Table `payments` : `provider` (`helloasso`), `helloasso_checkout_id` (index),
  `helloasso_order_id`/`helloasso_payment_id` (UNIQUE), `amount_cents` (CHECK ≥ 0),
  statut ENUM `initiated|authorized|refunded|failed`, `raw_payload` JSONB.
- Client API v5 (`payments/helloasso.py`) : OAuth2 `client_credentials` avec cache
  mémoire du jeton, création/lecture de `checkout-intents`. Sans
  `HELLOASSO_CLIENT_ID`/`_SECRET`/`_ORG_SLUG`, `/pay` répond 503.
- `POST /events/{slug}/pay` (CSRF) : crée l'intention du reste dû
  (`amount_due_cents - amount_paid_cents`), enregistre `Payment(initiated)` et
  redirige 303 vers `checkoutUrl`. Pages `payment/return` (vérification de secours
  via `get_checkout_intent`), `payment/back`, `payment/error`.
- Webhook S2S `POST /webhooks/helloasso` : HMAC-SHA256 du corps brut contre
  `HELLOASSO_WEBHOOK_SECRET` (401 si invalide/absent quand le secret est défini),
  idempotence sur `helloasso_payment_id`, recalcul de `amount_paid_cents`
  (somme des paiements `authorized`), auto-validation : solde atteint ->
  `confirmed` (ou `pending_validation` si `manual_validation_only`) + rôle
  `attendee` si aucun rôle ; jamais de confirmation d'une inscription `rejected`.
- Config : `HELLOASSO_ENV` (`sandbox`/`production`), `HELLOASSO_CLIENT_ID`,
  `HELLOASSO_CLIENT_SECRET`, `HELLOASSO_ORG_SLUG`, `HELLOASSO_WEBHOOK_SECRET`.

## Convention

Voir `HERMES_RULES.md` (code en anglais, commentaires/docstrings/UI en français,
`uv` obligatoire, aucun secret committé).

