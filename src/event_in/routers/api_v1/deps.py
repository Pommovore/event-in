"""Utilitaires partagés de l'API JSON `/api/v1/*` (CSRF en-tête, sérialisation)."""

from fastapi import HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from event_in.models.user import User, UserIdentity
from event_in.schemas.auth import IdentityOut, UserOut
from event_in.security import (
    CSRF_COOKIE_NAME,
    extract_csrf_token,
    validate_csrf,
)


def check_csrf(request: Request, form_token: str | None = None) -> None:
    """CSRF API : jeton lu dans `X-CSRF-Token` (priorité) ou le champ de formulaire."""
    settings = request.app.state.settings
    token = extract_csrf_token(request, form_token)
    if not validate_csrf(settings.app_secret_key, request.cookies.get(CSRF_COOKIE_NAME), token):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Jeton CSRF invalide.")


def client_ip(request: Request) -> str:
    """IP cliente : première entrée `X-Forwarded-For` (proxy inverse), sinon connexion directe."""
    return request.headers.get("x-forwarded-for", "").split(",")[0].strip() or (
        request.client.host if request.client else "unknown"
    )


async def user_out(session: AsyncSession, user: User) -> UserOut:
    """Sérialise un utilisateur avec ses identités (requête explicite, pas de lazy-load)."""
    identities = (
        (await session.execute(select(UserIdentity).where(UserIdentity.user_id == user.id)))
        .scalars()
        .all()
    )
    return UserOut(
        id=user.id,
        global_role=user.global_role,
        display_name=user.display_name,
        is_active=user.is_active,
        created_at=user.created_at,
        identities=[
            IdentityOut(
                channel=identity.channel,
                identifier=identity.identifier,
                verified_at=identity.verified_at,
            )
            for identity in identities
        ],
    )
