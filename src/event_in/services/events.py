"""Service événements : visibilité, rôles par événement et conversion des invitations."""

import unicodedata
import uuid

from sqlalchemy import String as _String
from sqlalchemy import cast, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from event_in.models.events import Event, EventPricingTier, EventUserRole
from event_in.models.user import User

# Rôles globaux qui administrant l'application (RBAC applicatif).
ADMIN_GLOBAL_ROLES = ("super-admin", "admin")

# Préfixe des rôles « proposition en attente d'approbation » (`wait-for-<statut>`).
WAIT_FOR_PREFIX = "wait-for-"


async def get_user_event_roles(
    session: AsyncSession, user_id: uuid.UUID, event_id: uuid.UUID
) -> list[str]:
    """Liste des rôles de l'utilisateur sur cet événement (invités inclus)."""
    rows = (
        (
            await session.execute(
                select(EventUserRole.role).where(
                    EventUserRole.event_id == event_id,
                    EventUserRole.user_id == user_id,
                )
            )
        )
        .scalars()
        .all()
    )
    return list(rows)


def is_platform_admin(user: User | None) -> bool:
    """L'utilisateur est-il administrateur applicatif (admin ou super-admin) ?"""
    return user is not None and user.global_role in ADMIN_GLOBAL_ROLES


async def is_event_admin(session: AsyncSession, user: User | None, event: Event) -> bool:
    """Droits d'administrateur de CET événement.

    Vrai uniquement pour `super-admin`, `admin` (global) ou le rôle strict
    `event-admin` sur l'événement — jamais pour `invited-event-admin`,
    `wait-for-event-admin`, `crew`, `volunteer` ou `attendee`.
    """
    if is_platform_admin(user):
        return True
    if user is None:
        return False
    count = (
        await session.execute(
            select(func.count())
            .select_from(EventUserRole)
            .where(
                EventUserRole.event_id == event.id,
                EventUserRole.user_id == user.id,
                EventUserRole.role == "event-admin",
            )
        )
    ).scalar_one()
    return count > 0


async def can_view_event(session: AsyncSession, user: User | None, event: Event) -> bool:
    """Règle de visibilité d'un événement (404 côté route si faux)."""
    if event.status == "published":
        if event.visibility == "public":
            return True
        # Événement privé : administrateurs, membres de l'événement (invités inclus)
        # ou participants inscrits (Lot 4).
        if user is None:
            return False
        if is_platform_admin(user):
            return True
        roles = await get_user_event_roles(session, user.id, event.id)
        if roles:
            return True
        return await has_registration(session, user.id, event.id)

    # pending_approval / rejected / archived : créateur, administrateurs,
    # event-admin (confirmé ou en attente d'approbation via `wait-for-event-admin`).
    if user is None:
        return False
    if is_platform_admin(user) or event.created_by == user.id:
        return True
    roles = await get_user_event_roles(session, user.id, event.id)
    return "event-admin" in roles or "wait-for-event-admin" in roles


async def has_registration(session: AsyncSession, user_id: uuid.UUID, event_id: uuid.UUID) -> bool:
    """L'utilisateur a-t-il une inscription (y compris `invited`) sur cet événement ?"""
    from event_in.models.registrations import Registration

    count = (
        await session.execute(
            select(func.count())
            .select_from(Registration)
            .where(Registration.user_id == user_id, Registration.event_id == event_id)
        )
    ).scalar_one()
    return count > 0


async def ensure_creator_confirmed_registration(session: AsyncSession, event: Event) -> None:
    """Garantit une inscription `confirmed` gratuite au créateur de l'événement (idempotent).

    Appelé à l'approbation d'une proposition et à la création directe en
    `published` (par un `admin`/`super-admin`) : si `event.created_by` n'a
    aucune inscription existante pour cet événement, il reçoit une
    `Registration` confirmée à 0 €. Aucune modification si une inscription
    existe déjà (le helper ne touche jamais aux montants ni au statut).
    """
    from event_in.models.registrations import Registration

    existing = (
        await session.execute(
            select(Registration.id).where(
                Registration.event_id == event.id,
                Registration.user_id == event.created_by,
            )
        )
    ).scalar_one_or_none()
    if existing is None:
        session.add(
            Registration(
                event_id=event.id,
                user_id=event.created_by,
                status="confirmed",
                amount_due_cents=0,
                amount_paid_cents=0,
                form_answers={},
            )
        )


async def assign_event_role(
    session: AsyncSession,
    event_id: uuid.UUID,
    user_id: uuid.UUID,
    role: str,
    assigned_by: uuid.UUID | None = None,
) -> None:
    """Ajoute un rôle sur l'événement s'il n'existe pas déjà (idempotent)."""
    existing = (
        await session.execute(
            select(EventUserRole).where(
                EventUserRole.event_id == event_id,
                EventUserRole.user_id == user_id,
                EventUserRole.role == role,
            )
        )
    ).scalar_one_or_none()
    if existing is None:
        session.add(
            EventUserRole(event_id=event_id, user_id=user_id, role=role, assigned_by=assigned_by)
        )


async def convert_invited_roles_for_user(session: AsyncSession, user_id: uuid.UUID) -> None:
    """Convertit les rôles `invited-<statut>` en `<statut>` à la vérification de l'identité.

    Appelé quand une identité passe de `verified_at IS NULL` à vérifiée :
    chaque pré-invitation devient un rôle définitif, en sautant la conversion
    si le rôle définitif existe déjà (le rôle invité est alors simplement retiré).
    """
    rows = (
        (
            await session.execute(
                select(EventUserRole).where(
                    EventUserRole.user_id == user_id,
                    cast(EventUserRole.role, _String).like("invited-%"),
                )
            )
        )
        .scalars()
        .all()
    )
    if not rows:
        return

    current = {
        (r.event_id, r.role)
        for r in (
            await session.execute(select(EventUserRole).where(EventUserRole.user_id == user_id))
        )
        .scalars()
        .all()
    }
    for invited in rows:
        base_role = invited.role.removeprefix("invited-")
        if (invited.event_id, base_role) not in current:
            session.add(
                EventUserRole(
                    event_id=invited.event_id,
                    user_id=user_id,
                    role=base_role,
                    assigned_by=invited.assigned_by,
                )
            )
            current.add((invited.event_id, base_role))
        await session.delete(invited)


async def convert_wait_for_roles_for_event(session: AsyncSession, event_id: uuid.UUID) -> None:
    """Convertit les rôles `wait-for-<statut>` d'un événement en `<statut>` à l'approbation.

    Appelé quand un `admin`/`super-admin` approuve un événement proposé :
    chaque rôle en attente devient le rôle définitif, en sautant l'ajout si
    le rôle définitif existe déjà (le rôle `wait-for-` est alors simplement retiré).
    """
    rows = (
        (
            await session.execute(
                select(EventUserRole).where(
                    EventUserRole.event_id == event_id,
                    cast(EventUserRole.role, _String).like(f"{WAIT_FOR_PREFIX}%"),
                )
            )
        )
        .scalars()
        .all()
    )
    if not rows:
        return

    current = {
        (r.user_id, r.role)
        for r in (
            await session.execute(select(EventUserRole).where(EventUserRole.event_id == event_id))
        )
        .scalars()
        .all()
    }
    for pending in rows:
        base_role = pending.role.removeprefix(WAIT_FOR_PREFIX)
        if (pending.user_id, base_role) not in current:
            session.add(
                EventUserRole(
                    event_id=event_id,
                    user_id=pending.user_id,
                    role=base_role,
                    assigned_by=pending.assigned_by,
                )
            )
            current.add((pending.user_id, base_role))
        await session.delete(pending)


async def delete_event_cascade(session: AsyncSession, event_id: uuid.UUID) -> str:
    """Supprime l'événement et toutes ses données liées dans une seule transaction.

    Ordre : `payments` (rattachés aux inscriptions de l'événement), puis
    `registrations`, `event_pricing_tiers`, `event_user_roles`, puis l'événement.
    Les suppressions sont explicites (et non laissées au seul `ON DELETE CASCADE`)
    afin de rester correcte même si un modèle déclarait la contrainte en retard.
    Retourne le titre de l'événement supprimé.
    """
    from event_in.models.payments import Payment
    from event_in.models.registrations import Registration

    event = await session.get(Event, event_id)
    if event is None:
        raise LookupError(f"Événement {event_id} introuvable.")
    title = event.title

    registration_ids = select(Registration.id).where(Registration.event_id == event_id)
    await session.execute(delete(Payment).where(Payment.registration_id.in_(registration_ids)))
    await session.execute(delete(Registration).where(Registration.event_id == event_id))
    await session.execute(delete(EventPricingTier).where(EventPricingTier.event_id == event_id))
    await session.execute(delete(EventUserRole).where(EventUserRole.event_id == event_id))
    await session.execute(delete(Event).where(Event.id == event_id))
    await session.commit()
    return title


def slugify(title: str) -> str:
    """Construit un slug URL-safe à partir d'un titre (sans accents, minuscules)."""
    normalized = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    words = "".join(c if c.isalnum() else "-" for c in normalized.lower()).split("-")
    slug = "-".join(word for word in words if word)
    return slug[:90] or "evenement"
