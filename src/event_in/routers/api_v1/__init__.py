"""API JSON v1 (`/api/v1/*`) — contrat typé pour le futur front SPA (Lot 8).

Les routes HTML restent en place pendant le Lot 7 ; la SPA ne consomme que ce
paquet. CSRF : jeton fourni par `GET /api/v1/auth/csrf`, renvoyé dans
l'en-tête `X-CSRF-Token`.
"""

from fastapi import APIRouter

from event_in.routers.api_v1 import admin, auth, events

router = APIRouter(prefix="/api/v1")
router.include_router(auth.router)
router.include_router(events.router)
router.include_router(admin.router)
