"""Base déclarative et mixins communs aux modèles SQLAlchemy."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Classe de base pour tous les modèles ORM."""


def new_uuid() -> uuid.UUID:
    """Génère un identifiant UUID neuf côté application."""
    return uuid.uuid4()


class TimestampMixin:
    """Colonne `created_at` horodatée par PostgreSQL."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
