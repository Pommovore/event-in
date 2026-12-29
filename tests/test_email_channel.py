"""Canal courriel : normalisation des adresses et comportement sans SMTP."""

import pytest

from event_in.channels.email import EmailChannel
from event_in.config import Settings


def test_normalize_identifier_valid() -> None:
    """L'adresse est normalisée (minuscules, espaces retirés)."""
    channel = EmailChannel(Settings(_env_file=None))
    assert channel.normalize_identifier(" Alice@Example.COM ") == "alice@example.com"


def test_normalize_identifier_invalid() -> None:
    """Une adresse invalide lève `ValueError`."""
    channel = EmailChannel(Settings(_env_file=None))
    with pytest.raises(ValueError):
        channel.normalize_identifier("pas-une-adresse")


async def test_send_verification_without_smtp_does_not_raise() -> None:
    """Sans SMTP configuré (dev/test), l'envoi est journalisé sans erreur."""
    channel = EmailChannel(Settings(_env_file=None))
    await channel.send_verification(
        "destinataire@exemple.fr", "http://localhost:8000/auth/verify?token=***"
    )
