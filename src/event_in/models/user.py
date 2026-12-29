"""Comptes utilisateurs et identités de contact vérifiées."""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, String, UniqueConstraint, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from event_in.models.base import Base, TimestampMixin, new_uuid

GLOBAL_ROLES = ("super-admin", "admin", "user")


class User(Base):
    """Compte utilisateur, indépendant du canal de contact utilisé pour se connecter."""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    global_role: Mapped[str] = mapped_column(
        Enum(*GLOBAL_ROLES, name="global_role"), nullable=False, default="user"
    )
    display_name: Mapped[str | None] = mapped_column(String(120))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    identities: Mapped[list["UserIdentity"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class UserIdentity(Base, TimestampMixin):
    """Adresse de contact (canal + identifiant) vérifiée, rattachée à un utilisateur."""

    __tablename__ = "user_identities"
    __table_args__ = (
        UniqueConstraint("channel", "identifier", name="uq_user_identities_channel_identifier"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    identifier: Mapped[str] = mapped_column(String(255), nullable=False)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    user: Mapped[User] = relationship(back_populates="identities")
