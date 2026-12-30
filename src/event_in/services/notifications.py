"""Notifications aux administrateurs lors d'une proposition d'événement."""

import logging

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from event_in.models.events import Event
from event_in.models.user import User, UserIdentity
from event_in.services.events import ADMIN_GLOBAL_ROLES

logger = logging.getLogger(__name__)


async def notify_admins_of_pending_event(
    request: Request, session: AsyncSession, event: Event
) -> None:
    """Notifie tous les `admin`/`super-admin` actifs (identité email vérifiée)
    qu'un événement attend leur approbation.

    Envoi au mieux : toute erreur (SMTP en panne, canal absent) est journalisée
    en warning et ne bloque jamais la création de l'événement.
    """
    try:
        settings = request.app.state.settings
        channel = request.app.state.channels.get("email")
        if channel is None:
            logger.warning(
                "Canal courriel absent : notification admin ignorée pour l'événement %s",
                event.slug,
            )
            return

        recipients = (
            (
                await session.execute(
                    select(UserIdentity.identifier)
                    .join(User, User.id == UserIdentity.user_id)
                    .where(
                        User.global_role.in_(ADMIN_GLOBAL_ROLES),
                        User.is_active.is_(True),
                        UserIdentity.channel == "email",
                        UserIdentity.verified_at.is_not(None),
                    )
                    .order_by(UserIdentity.identifier)
                )
            )
            .scalars()
            .all()
        )

        creator_email = (
            (
                await session.execute(
                    select(UserIdentity.identifier).where(
                        UserIdentity.user_id == event.created_by,
                        UserIdentity.channel == "email",
                    )
                )
            )
            .scalars()
            .first()
        )
        author = creator_email or "utilisateur inconnu"

        base = settings.app_base_url.rstrip("/")
        subject = f"{settings.app_name} — événement à approuver : {event.title}"
        body = (
            "Bonjour,\n\n"
            f"Un nouvel événement vient d'être proposé et attend votre approbation.\n\n"
            f"Titre : {event.title}\n"
            f"Auteur de la demande : {author}\n\n"
            f"Interface d'administration : {base}/admin/approvals\n"
            f"Fiche de l'événement : {base}/events/{event.slug}\n"
        )

        for identifier in recipients:
            try:
                await channel.send_notification(identifier, subject, body)
            except Exception:  # noqa: BLE001 — la notification ne doit jamais bloquer la création
                logger.warning(
                    "Échec de la notification admin pour l'événement %s vers %s",
                    event.slug,
                    identifier,
                    exc_info=True,
                )
    except Exception:  # noqa: BLE001 — au mieux : journaliser, ne jamais remonter
        logger.warning(
            "Notification des administrateurs impossible pour l'événement %s",
            getattr(event, "slug", "?"),
            exc_info=True,
        )
