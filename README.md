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
podman compose up --build     # postgres + backend + frontend SPA
                              # la stack est exposée sur ${APP_PORT:-8000} (Nginx du frontend)
curl "http://localhost:${APP_PORT:-8000}/health"
```

Le service `backend` n'expose aucun port hôte : tout le trafic public passe par
le `frontend` (Nginx unprivileged, port 8080 en interne) qui sert la SPA et
proxifie `/api/`, `/media/`, `/webhooks/`, `/health` vers le backend — même
origine, cookies First-Party, pas de CORS.

## Données de démonstration (seed)

Pour alimenter la base en données réalistes en français (tests d'interface et
de charge) :

```bash
uv run python -m event_in.seed                       # 1000 utilisateurs, 10 événements
uv run python -m event_in.seed --users 200 --events 5 --seed 7
podman exec <nom_backend> python -m event_in.seed    # dans le conteneur backend déployé
```

- **Idempotent** : relancer le script ne duplique rien (les enregistrements
  existants du domaine `@seed.event-in.local` sont réutilisés, aucun conflit
  sur les contraintes `UNIQUE`).
- **Reproductible** : même `--seed` ⇒ mêmes données (défaut `42`).
- **Généré** : utilisateurs (email `@seed.event-in.local`, noms français,
  quelques `admin` ; le 1er utilisateur d'une base vide devient `super-admin`,
  un `super-admin` existant est toujours préservé), 10 événements dont
  7 publics / 3 privés avec paliers, `form_schema` et thèmes variés, inscriptions
  de 6 à 200 participants aux statuts variés (`confirmed`, `pending_payment`,
  `pending_validation`, `invited`, `rejected`) avec réponses conformes au
  schéma, rôles d'événement et paiements HelloAsso `authorized`.
- **Sécurité** : refuse de tourner si `APP_ENV=production` sans `--force`.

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

## Durcissement & environnements (Lot 6)

### Trois environnements logiques (`APP_ENV`)

Les **mêmes images conteneurs** circulent de `test` vers `pre-production` puis
`production` : seule la configuration change, jamais le code.

| `APP_ENV` | Usage | Comportement |
|---|---|---|
| `test` | CI et stack de test locale | Docs API exposées, cookies sans `Secure` |
| `pre-production` | Recette pré-mise en production | Docs API exposées, cookies sans `Secure` |
| `production` | Production publique | `/docs`, `/redoc`, `/openapi.json` répondent `404` ; cookies de session `Secure` |

### Déploiement Podman rootless

Prérequis : Podman ≥ 4 en mode rootless + `podman-compose`. L'image
(`Containerfile` multi-stage) tourne sous l'utilisateur non-root `10001:10001` ;
les volumes `pgdata` et `uploads` sont nommés ; le port hôte est configurable
(rootless oblige, ≥ 1024).

```bash
git clone http://forgejo:3000/Pommovore/Event-in.git && cd Event-in
cp .env.example .env    # adapter POSTGRES_PASSWORD, DATABASE_URL,
                        # APP_SECRET_KEY, APP_BASE_URL, APP_ENV, VITE_BASE_PATH
podman compose up -d --build          # postgres + backend + frontend (Nginx)
podman compose ps                     # les trois services doivent être sains
curl -fsS "http://localhost:${APP_PORT:-8000}/health"   # {"status":"ok",...}
```

Le conteneur `backend` applique `alembic upgrade head` automatiquement au démarrage
(les migrations sont idempotentes). Logs et arrêt :
`podman compose logs -f backend`, `podman compose down` (les volumes survivent).

En production derrière un sous-chemin (`https://…/event-in/`), fixer
`VITE_BASE_PATH=/event-in/` dans `.env` avant le build : la SPA adapte ses
assets, son routeur et ses appels API (`/event-in/api/v1/…`) à ce préfixe.
L'exposition du sous-chemin (réécriture `/event-in/api/…` → backend) est du
ressort du proxy inverse frontal.

### Variables `.env` (voir `.env.example`, exhaustif)

| Variable | Rôle |
|---|---|
| `APP_ENV` | `test` \| `pre-production` \| `production` (masquage des docs en prod) |
| `APP_BASE_URL` | URL publique (liens de vérification par courriel) |
| `APP_PORT` | Port HTTP exposé sur l'hôte (rootless : ≥ 1024) |
| `APP_SECRET_KEY` | Secret de signature CSRF — aléatoire et unique par environnement |
| `POSTGRES_USER/PASSWORD/DB`, `DATABASE_URL` | Base PostgreSQL (`postgres:5432` en conteneurs) |
| `SESSION_COOKIE_NAME`, `SESSION_TTL_SECONDS`, `AUTH_TOKEN_TTL_MINUTES` | Sessions et jetons de connexion |
| `UPLOAD_DIR`, `MAX_UPLOAD_SIZE_MB` | Médias (icônes/bannières) |
| `LOGIN_RATE_LIMIT_PER_MINUTE` | Tentatives de connexion / minute / (IP, adresse) ; `0` désactive |
| `VITE_BASE_PATH` | Sous-chemin public de la SPA : `/` (dev/test/pré-prod), `/event-in/` (prod) |
| `VITE_DEFAULT_SKIN` | Skin CSS par défaut de la SPA (`dark` ou `light`) |
| `HELLOASSO_*` | Paiement (voir ci-dessous) |
| `SMTP_*` | Envoi des liens de vérification (vide = journalisé dans les logs) |

### HelloAsso Sandbox / Production

`HELLOASSO_ENV` sélectionne l'API : `sandbox` → `https://sandbox.helloasso.com`
(recette), `production` → `https://api.helloasso.com`. Les identifiants
(`HELLOASSO_CLIENT_ID`, `_SECRET`, `_ORG_SLUG`) proviennent du back-office
HelloAsso de l'organisation correspondante — ne jamais mélanger les paires
sandbox/prod. `HELLOASSO_WEBHOOK_SECRET` (secret HMAC-SHA256 commun à saisir
dans la configuration du webhook côté HelloAsso, URL `POST /webhooks/helloasso`)
doit être défini partout où des paiements réels circulent. Laisser
`CLIENT_ID`/`SECRET`/`ORG_SLUG` vides désactive le paiement (`/pay` répond 503).

### Première connexion : le `super-admin`

Le **tout premier utilisateur** qui se connecte (lien vérifié par courriel)
devient automatiquement `super-admin` — verrou advisory PostgreSQL contre les
courses si deux demandes arrivent simultanément ; les suivants sont `user`.
En production, le premier compte doit donc être revendiqué par l'exploitant **avant**
d'ouvrir l'instance au public : c'est le seul compte `super-admin` initial, et il
gère ensuite les rôles depuis `/admin/users` (le dernier `super-admin` actif ne
peut être ni rétrogradé ni désactivé).

### Anti-brute-force & en-têtes de sécurité

- `POST /auth/login` est limité par fenêtre glissante de 60 s, clé
  `(IP client, adresse)` : au-delà de `LOGIN_RATE_LIMIT_PER_MINUTE` (défaut 10),
  réponse `429` avec en-tête `Retry-After` (le contrôle s'exerce **après** la
  vérification CSRF et **avant** tout envoi de courriel). L'IP est lue depuis
  `X-Forwarded-For` si présent (proxy inverse), sinon la connexion directe.
- Toutes les réponses portent `X-Content-Type-Options: nosniff`,
  `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`
  et `Permissions-Policy: camera=(), microphone=(), geolocation=()`.
- Toutes les routes `POST` de l'application valident un jeton CSRF
  (`validate_csrf` / `_check_csrf`), à l'exception unique de
  `POST /webhooks/helloasso`, authentifiée par signature HMAC-SHA256
  (server-to-server, sans session ni cookie).

## Front-end SPA (Lot 8)

Le front est une **SPA React 18 + Vite 6 + TypeScript + Tailwind CSS 4**
(`frontend/`, routage `react-router-dom`, icônes `lucide-react`). Il ne consomme
que l'API JSON `/api/v1/*` (contrat OpenAPI du Lot 7) ; les routes HTML de
l'API v1 historique restent servies par le backend mais ne sont plus utilisées.

### Développement local

```bash
cd frontend
npm ci
npm run dev            # Vite sur 5173, proxy /api, /media, /webhooks → 127.0.0.1:8000
npm run build          # tsc --noEmit + vite build → dist/
```

### Support sous-chemin

- `vite.config.ts` : `base: process.env.VITE_BASE_PATH || '/'`.
- `BrowserRouter` : `basename` dérivé de `import.meta.env.BASE_URL`
  (`/` en dev/test/pré-prod, `/event-in` en prod).
- `src/api/client.ts` : base `${import.meta.env.BASE_URL}api/v1`,
  `credentials: 'include'`, jeton CSRF récupéré via `GET /api/v1/auth/csrf` et
  renvoyé dans `X-CSRF-Token` (rafraîchi automatiquement sur 403).

### Skins CSS (contrat pour le webdesigner)

Chaque skin est **un seul fichier CSS** déposé dans `frontend/public/skins/`
et chargé dynamiquement (`<link id="ei-skin">`), choisi dans la barre de
navigation et persisté en `localStorage` (défaut : `VITE_DEFAULT_SKIN`).

Fournis : `dark.css` (*Sombre* — défaut, référence : coins arrondis, accents
émeraude/indigo) et `light.css` (*Clair* — mêmes géométries et mise en page que
`dark.css`, couleurs claires contrastées WCAG AA ≥ 4,5:1). Le choix du thème
se fait via le switch Lune / Soleil dans la barre de navigation.

Un skin doit définir les variables CSS :

```
--ei-bg, --ei-surface, --ei-surface-2, --ei-text, --ei-muted,
--ei-primary, --ei-primary-text, --ei-accent, --ei-border,
--ei-radius, --ei-font, --ei-shadow
```

et habiller les classes sémantiques stables :

```
.ei-page .ei-nav .ei-brand .ei-nav-links .ei-nav-actions
.ei-card .ei-card-title .ei-section-title
.ei-event-row .ei-event-symbol .ei-symbol-ok .ei-symbol-mine .ei-symbol-public .ei-symbol-invited .ei-symbol-rejected .ei-symbol-warn (signalétique échecs : vert = participation validée, orange = invité, ambre/doré = paiement en attente, rouge = refusé, blanc = non inscrit)
.ei-btn-primary .ei-btn-secondary .ei-btn-danger .ei-input .ei-label
.ei-badge .ei-badge-ok .ei-badge-warn .ei-badge-danger .ei-badge-muted
.ei-error .ei-success .ei-muted .ei-table
```

Pour ajouter un skin : créer `public/skins/<id>.css`, l'ajouter à la liste
`SKINS` dans `src/skins.ts`. La page événement peut surcharger localement
`--ei-primary`/`--ei-bg`/`--ei-text` avec la décoration saisie par l'organisateur.

### Pages

Accueil (`/`), connexion/vérification (`/auth/login`, `/auth/verify`),
proposition (`/events/new`), événement décoré avec formulaire dynamique et
paiement HelloAsso (`/events/:slug`), retours de paiement (`/payment/return`,
`/back`, `/error`), console (`/admin`), approbations (`/admin/approvals`),
utilisateurs (`/admin/users`), éditeur d'événement avec contrôle de concurrence
(`409` géré, `/admin/events/:id/edit`), participants/invitations/rôles/export
CSV (`/admin/events/:id/registrations`).

### Conteneurs

`frontend/Containerfile` : build `node:22-alpine` (`npm ci && npm run build`,
`ARG VITE_BASE_PATH`, `ARG VITE_DEFAULT_SKIN`) puis exécution sur
`nginxinc/nginx-unprivileged:1.27-alpine` (non-root, port 8080).
`frontend/nginx.conf` proxifie `/api/`, `/media/`, `/webhooks/`, `/health`,
`/openapi.json` vers `http://backend:8000` et sert la SPA
(`try_files $uri $uri/ /index.html`).

## Convention

Voir `HERMES_RULES.md` (code en anglais, commentaires/docstrings/UI en français,
`uv` obligatoire, aucun secret committé).

