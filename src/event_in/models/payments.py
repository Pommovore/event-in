"""Paiements HelloAsso (API v5) : intentions de paiement par inscription."""

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from event_in.models.base import Base, new_uuid

PAYMENT_STATUSES = ("initiated", "authorized", "refunded", "failed")


class Payment(Base):
    """Tentative de paiement rattachée à une inscription."""

    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint("amount_cents >= 0", name="ck_payments_amount_cents"),
        UniqueConstraint("helloasso_order_id", name="uq_payments_helloasso_order_id"),
        UniqueConstraint("helloasso_payment_id", name="uq_payments_helloasso_payment_id"),
        Index("ix_payments_helloasso_checkout_id", "helloasso_checkout_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    registration_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("registrations.id", ondelete="CASCADE"), nullable=False
    )
    provider: Mapped[str] = mapped_column(
        String(32), nullable=False, default="helloasso", server_default="helloasso"
    )
    helloasso_checkout_id: Mapped[str | None] = mapped_column(String(128))
    helloasso_order_id: Mapped[str | None] = mapped_column(String(128))
    helloasso_payment_id: Mapped[str | None] = mapped_column(String(128))
    amount_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(
        Enum(*PAYMENT_STATUSES, name="payment_status"),
        nullable=False,
        default="initiated",
    )
    raw_payload: Mapped[dict] = mapped_column(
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
