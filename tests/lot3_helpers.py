"""Utilitaires Lot 3 : création directe d'événements et de rôles pour les tests."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from event_in.models.events import Event, EventUserRole


async def make_event(db_session: AsyncSession, creator_id: uuid.UUID, slug: str, **kwargs) -> Event:
    """Insère un événement en base (statut `published` par défaut)."""
    event = Event(
        slug=slug,
        title=kwargs.pop("title", f"Événement {slug}"),
        created_by=creator_id,
        status=kwargs.pop("status", "published"),
        **kwargs,
    )
    db_session.add(event)
    await db_session.commit()
    return event


async def grant_event_role(
    db_session: AsyncSession, event_id: uuid.UUID, user_id: uuid.UUID, role: str
) -> None:
    """Atttribue un rôle sur un événement."""
    db_session.add(EventUserRole(event_id=event_id, user_id=user_id, role=role))
    await db_session.commit()


# PNG minimal : seule la signature (8 premiers octets) est contrôlée par le service.
VALID_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40
FAKE_PNG = b"ceci n'est pas un fichier PNG, juste du texte"
