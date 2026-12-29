"""Dépendances FastAPI partagées (session DB, utilisateur courant)."""

import uuid
from collections.abc import AsyncIterator

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from event_in.models.auth import UserSession
from event_in.models.user import User
from event_in.services import admin as admin_service
from event_in.services.auth import hash_token, utcnow


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Dépendance FastAPI : fournit une session asynchrone liée à la requête."""
    session_factory = request.app.state.session_factory
    async with session_factory() as session:
        yield session


async def get_current_user(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> User | None:
    """Utilisateur associé au cookie de session, ou None (anonyme / session expirée)."""
    raw_token = request.cookies.get(request.app.state.settings.session_cookie_name)
    if not raw_token:
        return None
    result = await session.execute(
        select(UserSession)
        .options(selectinload(UserSession.user).selectinload(User.identities))
        .where(
            UserSession.token_hash == hash_token(raw_token),
            UserSession.expires_at > utcnow(),
        )
    )
    user_session = result.scalar_one_or_none()
    return user_session.user if user_session is not None else None


async def require_user(user: User | None = Depends(get_current_user)) -> User:
    """Exige un utilisateur connecté ; 401 sinon."""
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentification requise.",
        )
    return user


async def require_admin(user: User = Depends(require_user)) -> User:
    """Exige un administrateur applicatif (`super-admin` ou `admin`) ; 403 sinon."""
    if user.global_role not in ("super-admin", "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Droits d'administration requis.",
        )
    return user


async def require_super_admin(user: User = Depends(require_user)) -> User:
    """Exige un `super-admin` ; 403 sinon."""
    if user.global_role != "super-admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Droits de super-administration requis.",
        )
    return user


async def require_console_access(
    request: Request,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_user),
) -> User:
    """Accès console : `super-admin`, `admin`, ou `event-admin` d'au moins un événement.

    Strictement refusé (403) à un `user` sans rôle `event-admin` — y compris
    `crew`, `volunteer`, `attendee` ou `invited-event-admin`.
    """
    if user.global_role in ("super-admin", "admin"):
        return user
    if await admin_service.has_event_admin_role(session, user.id):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Accès console réservé aux administrateurs.",
    )


async def require_event_admin(
    request: Request,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_console_access),
) -> User:
    """Éditeur d'un événement : `super-admin`, `admin`, ou `event-admin` de CET événement.

    L'`event_id` est lu dans les paramètres de chemin de la route appelante ; 403 sinon.
    """
    if user.global_role in ("super-admin", "admin"):
        return user
    event_id = request.path_params.get("event_id")
    try:
        event_uuid = uuid.UUID(str(event_id))
    except (ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Droits event-admin requis."
        ) from exc
    if await admin_service.is_event_admin_of(session, user.id, event_uuid):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Droits event-admin requis pour cet événement.",
    )
