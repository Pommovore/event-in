"""Schémas d'inscriptions et de participants (API JSON)."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class RegistrationOut(BaseModel):
    """Inscription telle qu'exposée par l'API."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    event_id: UUID
    user_id: UUID
    pricing_tier_id: UUID | None
    status: str
    form_answers: dict[str, Any]
    amount_due_cents: int
    amount_paid_cents: int
    decided_by: UUID | None
    created_at: datetime
    updated_at: datetime


class RegisterRequest(BaseModel):
    """Inscription JSON : palier choisi + réponses au formulaire dynamique `{clé: valeur}`."""

    pricing_tier_id: UUID | None = None
    answers: dict[str, Any] = Field(default_factory=dict)


class RegistrationAdminOut(RegistrationOut):
    """Inscription enrichie (vue administrateur) : email, rôles cumulés, nom affiché."""

    email: str | None
    display_name: str | None
    roles: list[str] = Field(default_factory=list)


class RegistrationListOut(BaseModel):
    """Liste des participants/invités d'un événement."""

    registrations: list[RegistrationAdminOut]


class DecisionRequest(BaseModel):
    """Décision d'inscription (`confirmed` / `rejected`)."""

    decision: str


class RoleActionRequest(BaseModel):
    """Attribution (`add`) ou retrait (`remove`) d'un rôle d'événement."""

    target_user_id: UUID
    role: str
    action: str = "add"


class InviteRequest(BaseModel):
    """Invitation d'un participant (pré-création de compte si email inconnu)."""

    email: str
    roles: list[str]
    amount_cents: int = 0


class InviteOut(BaseModel):
    """Résultat d'une invitation."""

    user_id: UUID
    email: str
    is_new_user: bool
    registration_status: str
