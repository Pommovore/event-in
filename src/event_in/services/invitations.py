"""Service d'invitation : pré-création d'utilisateurs et rôles `invited-<statut>`."""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from event_in.config import Settings
from event_in.models.events import EventUserRole
from event_in.models.registrations import Registration
from event_in.models.user import User, UserIdentity

# Rôles d'événement directement attribuables par invitation (statuts de base).
INVITABLE_ROLES = ("event-admin", "attendee", "crew", "volunteer")


async def find_user_by_email(session: AsyncSession, identifier: str) -> UserIdentity | None:
    """Identité email correspondant à cet identifiant normalisé, ou None."""
    return (
        await session.execute(
            select(UserIdentity).where(
                UserIdentity.channel == "email", UserIdentity.identifier == identifier
            )
        )
    ).scalar_one_or_none()


async def invite_user(
    session: AsyncSession,
    settings: Settings,
    event_id: uuid.UUID,
    identifier: str,
    roles: list[str],
    amount_cents: int,
    assigned_by: uuid.UUID,
) -> tuple[User, bool]:
    """Invite un utilisateur sur un événement ; retourne (utilisateur, nouveau_compte).

    - Email inconnu : pré-création d'un `User` (`user`) + `UserIdentity` non vérifiée,
      rôles `invited-<statut>` (bascule en `<statut>` à la confirmation du lien).
    - Utilisateur vérifié : attribution directe des rôles `<statut>`.
    - Inscription (Registration) créée en `invited` avec le montant dû personnalisé ;
      mise à jour du montant seulement si l'inscription est encore `invited`.
    """
    identity = await find_user_by_email(session, identifier)
    is_new_user = identity is None

    if identity is None:
        user = User(global_role="user")
        session.add(user)
        await session.flush()
        session.add(
            UserIdentity(user_id=user.id, channel="email", identifier=identifier, verified_at=None)
        )
    else:
        user = await session.get(User, identity.user_id)
        assert user is not None

    verified = identity is not None and identity.verified_at is not None
    for role in roles:
        stored_role = role if verified else f"invited-{role}"
        exists = (
            await session.execute(
                select(EventUserRole).where(
                    EventUserRole.event_id == event_id,
                    EventUserRole.user_id == user.id,
                    EventUserRole.role == stored_role,
                )
            )
        ).scalar_one_or_none()
        if exists is None:
            session.add(
                EventUserRole(
                    event_id=event_id,
                    user_id=user.id,
                    role=stored_role,
                    assigned_by=assigned_by,
                )
            )

    registration = (
        await session.execute(
            select(Registration).where(
                Registration.event_id == event_id, Registration.user_id == user.id
            )
        )
    ).scalar_one_or_none()
    if registration is None:
        session.add(
            Registration(
                event_id=event_id,
                user_id=user.id,
                status="invited",
                pricing_tier_id=None,
                amount_due_cents=amount_cents,
            )
        )
    elif registration.status == "invited":
        registration.amount_due_cents = amount_cents

    await session.commit()
    return user, is_new_user
