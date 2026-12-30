"""Événements, paliers tarifaires et rôles par événement."""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from event_in.models.base import Base, TimestampMixin, new_uuid

EVENT_VISIBILITIES = ("public", "private")
EVENT_STATUSES = ("pending_approval", "published", "rejected", "archived")
EVENT_ROLES = (
    "event-admin",
    "attendee",
    "crew",
    "volunteer",
    "invited-event-admin",
    "invited-attendee",
    "invited-crew",
    "invited-volunteer",
    "wait-for-event-admin",
    "wait-for-attendee",
    "wait-for-crew",
    "wait-for-volunteer",
)


class Event(Base):
    """Événement géré par l'application (proposé, approuvé puis publié)."""

    __tablename__ = "events"
    __table_args__ = (
        CheckConstraint(
            "max_registrations IS NULL OR max_registrations >= 1",
            name="ck_events_max_registrations",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    slug: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    max_registrations: Mapped[int | None] = mapped_column(Integer, nullable=True)
    visibility: Mapped[str] = mapped_column(
        Enum(*EVENT_VISIBILITIES, name="event_visibility"), nullable=False, default="public"
    )
    status: Mapped[str] = mapped_column(
        Enum(*EVENT_STATUSES, name="event_status"),
        nullable=False,
        default="pending_approval",
    )
    created_by: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id"))
    manual_validation_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    form_schema: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    theme_config: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    pricing_tiers: Mapped[list["EventPricingTier"]] = relationship(
        back_populates="event", cascade="all, delete-orphan"
    )


class EventPricingTier(Base, TimestampMixin):
    """Palier tarifaire proposé pour un événement."""

    __tablename__ = "event_pricing_tiers"
    __table_args__ = (
        CheckConstraint("price_cents >= 0", name="ck_event_pricing_tiers_price_cents"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    event_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("events.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    price_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    event: Mapped[Event] = relationship(back_populates="pricing_tiers")


class EventUserRole(Base):
    """Rôle d'un utilisateur sur un événement (rôles `invited-*` = pré-invitations)."""

    __tablename__ = "event_user_roles"

    event_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("events.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    role: Mapped[str] = mapped_column(Enum(*EVENT_ROLES, name="event_role"), primary_key=True)
    assigned_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
