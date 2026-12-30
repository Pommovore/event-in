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
    """Événement (contrat complet, `updated_at` inclus pour le contrôle optimiste).

    Champs calculés (renseignés par les routes, défauts neutres sinon) :
    `active_registrations_count` (inscriptions `confirmed`/`pending_payment`/
    `pending_validation`), `is_organized_by_me` (créateur ou `event-admin`),
    `my_roles` (rôles `event_user_roles` de l'appelant sur l'événement, vide si anonyme)
    et `my_registration_status` (statut de l'inscription de l'appelant, `None` si
    anonyme ou non inscrit).
    """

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
    max_registrations: int | None = None
    active_registrations_count: int = 0
    is_organized_by_me: bool = False
    my_roles: list[str] = []
    my_registration_status: str | None = None


class EventListOut(BaseModel):
    """Accueil : événements publics publiés + événements de l'utilisateur connecté."""

    public_events: list[EventOut]
    my_events: list[EventOut]


class PricingTierCreate(BaseModel):
    """Palier tarifaire fourni à la création d'événement. Prix en centimes."""

    name: str
    price_cents: int = 0

    @field_validator("name")
    @classmethod
    def _name_required(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("le nom du palier est requis")
        return value

    @field_validator("price_cents")
    @classmethod
    def _price_non_negative(cls, value: int) -> int:
        if value < 0:
            raise ValueError("le prix ne peut pas être négatif")
        return value


class EventCreateRequest(BaseModel):
    """Proposition d'événement (JSON). Prix de palier en centimes.

    `pricing_tiers` (0, 1 ou plusieurs paliers) prime sur les champs unitaires
    hérités `tier_name`/`tier_price_cents`, conservés pour la rétrocompatibilité.
    Liste vide (ou absence de palier) : événement gratuit, aucun palier créé.
    """

    title: str
    description: str = ""
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    visibility: str = "public"
    tier_name: str | None = None
    tier_price_cents: int = 0
    max_registrations: int | None = None
    pricing_tiers: list[PricingTierCreate] | None = None

    @field_validator("title")
    @classmethod
    def _title_required(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("le titre de l'événement est requis")
        return value

    @field_validator("max_registrations")
    @classmethod
    def _capacity_positive(cls, value: int | None) -> int | None:
        if value is not None and value < 1:
            raise ValueError("la limite d'inscrits doit être d'au moins 1 (vide = illimité)")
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
