"""Service d'authentification passwordless : jetons de vérification et sessions."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from event_in.config import Settings
from event_in.models.auth import AuthToken, UserSession
from event_in.models.user import User, UserIdentity
from event_in.services.events import convert_invited_roles_for_user

# Clé fixe du verrou advisory PostgreSQL protégeant l'attribution du premier utilisateur.
_FIRST_USER_LOCK_KEY = 20261229


def utcnow() -> datetime:
    """Horodatage UTC courant (fuseau explicite pour PostgreSQL TIMESTAMPTZ)."""
    return datetime.now(UTC)


def generate_raw_token() -> str:
    """Génère un jeton aléatoire brut de 32 octets (encodage base64url)."""
    return secrets.token_urlsafe(32)


def hash_token(raw_token: str) -> str:
    """Hash SHA-256 (hexadécimal, 64 caractères) d'un jeton brut."""
    return hashlib.sha256(raw_token.encode()).hexdigest()


async def create_auth_token(
    session: AsyncSession, channel: str, identifier: str, settings: Settings
) -> str:
    """Crée un jeton de vérification et retourne le jeton brut (seul exposé par lien)."""
    raw_token = generate_raw_token()
    token = AuthToken(
        channel=channel,
        identifier=identifier,
        token_hash=hash_token(raw_token),
        expires_at=utcnow() + timedelta(minutes=settings.auth_token_ttl_minutes),
    )
    session.add(token)
    await session.commit()
    return raw_token


async def consume_auth_token(session: AsyncSession, raw_token: str) -> AuthToken | None:
    """Consomme un jeton de façon atomique (usage unique, non expiré) ; None si invalide."""
    result = await session.execute(
        update(AuthToken)
        .where(
            AuthToken.token_hash == hash_token(raw_token),
            AuthToken.used_at.is_(None),
            AuthToken.expires_at > utcnow(),
        )
        .values(used_at=utcnow())
        .returning(AuthToken.id)
    )
    row = result.first()
    if row is None:
        return None
    await session.commit()
    return await session.get(AuthToken, row.id)


async def verify_identity_and_get_user(
    session: AsyncSession, channel: str, identifier: str
) -> User:
    """Rattache une identité vérifiée à un utilisateur.

    Le premier utilisateur de l'instance devient `super-admin` : l'attribution est
    sérialisée par un verrou advisory transactionnel PostgreSQL (`pg_advisory_xact_lock`)
    pour éviter toute course entre deux premières connexions simultanées.
    """
    await session.execute(
        text("SELECT pg_advisory_xact_lock(:lock_key)"), {"lock_key": _FIRST_USER_LOCK_KEY}
    )

    identity = (
        await session.execute(
            select(UserIdentity).where(
                UserIdentity.channel == channel,
                UserIdentity.identifier == identifier,
            )
        )
    ).scalar_one_or_none()

    if identity is not None:
        if identity.verified_at is None:
            identity.verified_at = utcnow()
            # Lot 2 : les pré-invitations `invited-*` deviennent des rôles définitifs
            # au moment où l'identité est confirmée.
            await convert_invited_roles_for_user(session, identity.user_id)
        user = await session.get(User, identity.user_id)
        await session.commit()
        assert user is not None
        return user

    existing_users = (await session.execute(select(func.count()).select_from(User))).scalar_one()
    role = "user" if existing_users else "super-admin"

    user = User(global_role=role)
    session.add(user)
    await session.flush()
    session.add(
        UserIdentity(
            user_id=user.id,
            channel=channel,
            identifier=identifier,
            verified_at=utcnow(),
        )
    )
    await session.commit()
    return user


async def create_user_session(session: AsyncSession, user: User, settings: Settings) -> str:
    """Crée une session persistée et retourne le jeton brut à stocker dans le cookie."""
    raw_token = generate_raw_token()
    user_session = UserSession(
        user_id=user.id,
        token_hash=hash_token(raw_token),
        expires_at=utcnow() + timedelta(seconds=settings.session_ttl_seconds),
    )
    session.add(user_session)
    await session.commit()
    return raw_token


async def delete_user_session(session: AsyncSession, raw_token: str) -> None:
    """Supprime la session correspondant au jeton brut (déconnexion)."""
    await session.execute(
        delete(UserSession).where(UserSession.token_hash == hash_token(raw_token))
    )
    await session.commit()
