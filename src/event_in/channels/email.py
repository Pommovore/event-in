"""Canal de vérification par courriel (SMTP via aiosmtplib)."""

import logging
from email.message import EmailMessage

import aiosmtplib
from email_validator import EmailNotValidError, validate_email

from event_in.channels.base import CommunicationChannel
from event_in.config import Settings

logger = logging.getLogger(__name__)


class EmailChannel(CommunicationChannel):
    """Envoi du lien de vérification par courriel SMTP."""

    name = "email"

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def normalize_identifier(self, identifier: str) -> str:
        """Normalise et valide l'adresse courriel (minuscules, sans espaces superflus)."""
        try:
            return validate_email(identifier.strip(), check_deliverability=False).normalized.lower()
        except EmailNotValidError as exc:
            raise ValueError(f"Adresse courriel invalide : {exc}") from exc

    async def send_verification(self, identifier: str, link: str) -> None:
        """Envoie le lien ; si SMTP n'est pas configuré (dev/test), journalise proprement."""
        settings = self._settings
        if not settings.smtp_host:
            logger.warning(
                "SMTP non configuré — lien de vérification pour %s : %s", identifier, link
            )
            return

        message = EmailMessage()
        message["To"] = identifier
        message["Subject"] = f"{settings.app_name} — votre lien de connexion"
        message.set_content(
            "Bonjour,\n\n"
            "Utilisez ce lien pour vous connecter (valable 15 minutes, à usage unique) :\n\n"
            f"{link}\n\n"
            "Si vous n'êtes pas à l'origine de cette demande, ignorez ce message.\n"
        )
        await self._dispatch(message)
        logger.info("Lien de vérification envoyé à %s via %s", identifier, settings.smtp_host)

    async def send_notification(self, identifier: str, subject: str, body: str) -> None:
        """Envoie une notification (sujet + corps libres) ; journalise si SMTP absent."""
        settings = self._settings
        if not settings.smtp_host:
            logger.warning("SMTP non configuré — notification pour %s : %s", identifier, subject)
            return

        message = EmailMessage()
        message["To"] = identifier
        message["Subject"] = subject
        message.set_content(body)
        await self._dispatch(message)
        logger.info(
            "Notification envoyée à %s via %s : %s", identifier, settings.smtp_host, subject
        )

    async def _dispatch(self, message: EmailMessage) -> None:
        """Ajoute l'expéditeur et remet le message à SMTP."""
        settings = self._settings
        message["From"] = f"{settings.smtp_from_name} <{settings.smtp_from_email}>"
        mail_user, mail_secret = self._credentials(settings)
        await aiosmtplib.send(
            message,
            hostname=settings.smtp_host,
            port=settings.smtp_port,
            username=mail_user,
            password=mail_secret,
            start_tls=settings.smtp_use_tls,
        )

    @staticmethod
    def _credentials(settings: Settings) -> tuple[str | None, str | None]:
        """Retourne (utilisateur, secret) SMTP, ou (None, None) si envoi anonyme."""
        if settings.smtp_user:
            return settings.smtp_user, settings.smtp_password
        return None, None
