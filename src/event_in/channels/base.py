"""Abstraction des canaux de communication."""

from abc import ABC, abstractmethod


class CommunicationChannel(ABC):
    """Canal permettant d'envoyer un lien de vérification à un destinataire."""

    name: str = ""

    @abstractmethod
    def normalize_identifier(self, identifier: str) -> str:
        """Normalise un identifiant de canal ; lève `ValueError` si l'identifiant est invalide."""

    @abstractmethod
    async def send_verification(self, identifier: str, link: str) -> None:
        """Envoie le lien de vérification sur ce canal."""

    async def send_notification(self, identifier: str, subject: str, body: str) -> None:
        """Envoie une notification libre sur ce canal (optionnel selon les canaux)."""
        raise NotImplementedError(f"Le canal {self.name!r} ne sait pas envoyer de notification.")
