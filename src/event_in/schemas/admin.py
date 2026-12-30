"""Schémas de la console d'administration (API JSON)."""

from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from event_in.schemas.events import EventOut, PricingTierOut
from event_in.services.admin import FormField


class AdminUserOut(BaseModel):
    """Utilisateur (vue administrateur) avec son email de contact."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    global_role: str
    display_name: str | None
    is_active: bool
    created_at: datetime
    email: str | None


class AdminUserListOut(BaseModel):
    users: list[AdminUserOut]


class AdminUserPatch(BaseModel):
    """Édition d'un utilisateur ; seuls les champs fournis sont appliqués."""

    global_role: Literal["user", "admin", "super-admin"] | None = None
    display_name: str | None = None
    is_active: bool | None = None


class AdminDashboardOut(BaseModel):
    """Tableau de bord : événements gérés + rôle global de l'appelant."""

    events: list[EventOut]
    is_super_admin: bool
    is_admin: bool


class ApprovalOut(BaseModel):
    """Événement en attente d'approbation + email du créateur si connu."""

    event: EventOut
    creator_email: str | None


class ApprovalsOut(BaseModel):
    pending: list[ApprovalOut]


class ApprovalComment(BaseModel):
    """Commentaire/motif optionnel joint à une approbation ou un refus.

    Les deux clés sont acceptées (`comment` ou `reason`) ; le corps peut aussi
    être totalement absent (rétrocompatibilité avec les clients existants).
    """

    comment: str | None = None
    reason: str | None = None

    def resolved(self) -> str | None:
        """Texte effectif du commentaire (clé `comment` prioritaire), ou None."""
        text = (self.comment or self.reason or "").strip()
        return text or None


class ApprovalDecisionOut(EventOut):
    """Événement après décision d'approbation, avec le commentaire tracé."""

    decision_comment: str | None = None


class EventDeletedOut(BaseModel):
    """Acquittement de suppression d'événement (titre conservé pour l'affichage)."""

    ok: bool = True
    deleted_event_id: UUID
    title: str


class EventAdminPatch(BaseModel):
    """Édition d'événement avec contrôle de concurrence optimiste.

    `expected_updated_at` : horodatage `updated_at` lu lors du GET ; s'il diffère
    de l'état courant en base, la modification est refusée (409 Conflict).
    """

    title: str | None = None
    description: str | None = None
    visibility: Literal["public", "private"] | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    manual_validation_only: bool | None = None
    max_registrations: int | None = None
    expected_updated_at: datetime | None = None

    @field_validator("max_registrations")
    @classmethod
    def _capacity_positive(cls, value: int | None) -> int | None:
        if value is not None and value < 1:
            raise ValueError("la limite d'inscrits doit être d'au moins 1 (vide = illimité)")
        return value

    @field_validator("starts_at", "ends_at", "expected_updated_at")
    @classmethod
    def _assume_utc(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value


class AdminEventDetailOut(BaseModel):
    """Événement complet côté admin : paliers (actifs et inactifs), schéma, thème."""

    event: EventOut
    pricing_tiers: list[PricingTierOut]
    form_schema: list[dict[str, Any]]
    theme_config: dict[str, Any]


class TierCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = None
    price_cents: int = Field(ge=0)
    sort_order: int = 0


class TierPatchRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    price_cents: int | None = Field(default=None, ge=0)
    sort_order: int | None = None
    is_active: bool | None = None


class FormSchemaRequest(BaseModel):
    """Formulaire dynamique : l'ordre du tableau fait l'ordre d'affichage."""

    fields: list[FormField] = Field(default_factory=list)


class FormSchemaResponse(BaseModel):
    fields: list[dict[str, Any]]


class ThemeRequest(BaseModel):
    """Décoration (parties JSON d'un `multipart/form-data`)."""

    primary_color: str | None = None
    bg_color: str | None = None
    text_color: str | None = None


class ThemeOut(BaseModel):
    primary_color: str | None = None
    bg_color: str | None = None
    text_color: str | None = None
    logo_filename: str | None = None
    banner_filename: str | None = None
