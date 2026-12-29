"""Schémas d'événements, paliers et inscriptions publiques (API JSON)."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, field_validator

from event_in.schemas.registrations import RegistrationOut


class PricingTierOut(BaseModel):
    """Palier tarifaire."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    description: str | None
    price_cents: int
    is_active: bool
    sort_order: int


class EventOut(BaseModel):
    """Événement (contrat complet, `updated_at` inclus pour le contrôle optimiste)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    slug: str
    title: str
    description: str | None
    starts_at: datetime | None
    ends_at: datetime | None
    visibility: str
    status: str
    created_by: UUID
    approved_by: UUID | None
    manual_validation_only: bool
    created_at: datetime
    updated_at: datetime


class EventListOut(BaseModel):
    """Accueil : événements publics publiés + événements de l'utilisateur connecté."""

    public_events: list[EventOut]
    my_events: list[EventOut]


class EventCreateRequest(BaseModel):
    """Proposition d'événement (JSON). Prix de palier en centimes."""

    title: str
    description: str = ""
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    visibility: str = "public"
    tier_name: str | None = None
    tier_price_cents: int = 0

    @field_validator("title")
    @classmethod
    def _title_required(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("le titre de l'événement est requis")
        return value

    @field_validator("visibility")
    @classmethod
    def _visibility_known(cls, value: str) -> str:
        return "private" if value == "private" else "public"

    @field_validator("starts_at", "ends_at")
    @classmethod
    def _assume_utc(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value

    @field_validator("tier_price_cents")
    @classmethod
    def _price_non_negative(cls, value: int) -> int:
        if value < 0:
            raise ValueError("le prix ne peut pas être négatif")
        return value


class EventDetailOut(BaseModel):
    """Page événement : détail filtré, paliers actifs, formulaire dynamique, décoration,
    rôles de l'appelant et son inscription courante."""

    event: EventOut
    pricing_tiers: list[PricingTierOut]
    form_schema: list[dict[str, Any]]
    theme_config: dict[str, Any]
    roles: list[str]
    registration: RegistrationOut | None
    amount_locked: bool
