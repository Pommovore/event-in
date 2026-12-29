"""Protection CSRF : double-submit signé HMAC-SHA256 (sans état serveur)."""

import hashlib
import hmac
import secrets

from fastapi import Request, Response

from event_in.config import Settings

CSRF_COOKIE_NAME = "event_in_csrf"
CSRF_COOKIE_MAX_AGE_SECONDS = 3600
# En-tête alternatif pour les clients JSON (SPA) : même valeur que le champ caché.
CSRF_HEADER_NAME = "X-CSRF-Token"


def _sign(secret_key: str, raw: str) -> str:
    """Signature HMAC-SHA256 de la valeur brute du cookie CSRF."""
    return hmac.new(secret_key.encode(), raw.encode(), hashlib.sha256).hexdigest()


def generate_csrf_pair(secret_key: str) -> tuple[str, str]:
    """Retourne `(brut, signé)` : le brut va dans le cookie, le signé dans le formulaire."""
    raw = secrets.token_urlsafe(32)
    return raw, _sign(secret_key, raw)


def validate_csrf(secret_key: str, raw: str | None, token: str | None) -> bool:
    """Vérifie la correspondance cookie brut / jeton de formulaire (temps constant)."""
    if not raw or not token:
        return False
    return hmac.compare_digest(_sign(secret_key, raw), token)


def extract_csrf_token(request: Request, form_token: str | None = None) -> str | None:
    """Jeton CSRF porté par la requête : en-tête `X-CSRF-Token` (SPA), sinon champ de formulaire."""
    header = request.headers.get(CSRF_HEADER_NAME.lower())
    if header:
        return header
    return form_token or None


def set_csrf_cookie(response: Response, settings: Settings, raw: str) -> None:
    """Dépose le cookie CSRF (complément du champ caché de formulaire)."""
    response.set_cookie(
        CSRF_COOKIE_NAME,
        raw,
        max_age=CSRF_COOKIE_MAX_AGE_SECONDS,
        httponly=True,
        samesite="lax",
        secure=settings.app_env == "production",
    )
