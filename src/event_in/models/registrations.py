"""Inscriptions des participants à un événement."""

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from event_in.models.base import Base, new_uuid

REGISTRATION_STATUSES = (
    "invited",
    "pending_payment",
    "pending_validation",
    "confirmed",
    "rejected",
    "cancelled",
)


class Registration(Base):
    """Inscription (ou invitation) d'un utilisateur à un événement."""

    __tablename__ = "registrations"
    __table_args__ = (
        UniqueConstraint("event_id", "user_id", name="uq_registrations_event_user"),
        CheckConstraint("amount_due_cents >= 0", name="ck_registrations_amount_due"),
        CheckConstraint("amount_paid_cents >= 0", name="ck_registrations_amount_paid"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    event_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("events.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    pricing_tier_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("event_pricing_tiers.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(
        Enum(*REGISTRATION_STATUSES, name="registration_status"), nullable=False
    )
    form_answers: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    amount_due_cents: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    amount_paid_cents: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    decided_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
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
