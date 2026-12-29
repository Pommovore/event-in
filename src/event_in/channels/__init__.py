"""Canaux de communication disponibles."""

from event_in.channels.base import CommunicationChannel
from event_in.channels.email import EmailChannel

__all__ = ["CommunicationChannel", "EmailChannel"]
