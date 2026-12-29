"""Schémas d'authentification et de session (API JSON)."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class IdentityOut(BaseModel):
    """Identité de contact rattachée à un utilisateur."""

    channel: str
    identifier: str
    verified_at: datetime | None


class UserOut(BaseModel):
    """Utilisateur tel qu'exposé par l'API (jamais de secret)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    global_role: str
    display_name: str | None
    is_active: bool
    created_at: datetime
    identities: list[IdentityOut] = Field(default_factory=list)


class CsrfTokenResponse(BaseModel):
    """Jeton CSRF signé à renvoyer dans l'en-tête `X-CSRF-Token`."""

    csrf_token: str


class LoginRequest(BaseModel):
    """Demande de lien de vérification sur un canal."""

    channel: str = "email"
    identifier: str


class VerifyRequest(BaseModel):
    """Consommation du jeton de vérification reçu par courriel."""

    token: str


class MessageResponse(BaseModel):
    """Message générique (réponse anti-énumération après demande de lien)."""

    message: str


class UserResponse(BaseModel):
    """Utilisateur courant, ou `null` si anonyme."""

    user: UserOut | None


class OkResponse(BaseModel):
    """Acquittement simple."""

    ok: bool = True
