"""Règles métier de la console d'administration (cloisonnement par rôle)."""

import re
import uuid

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from event_in.models.events import Event, EventUserRole
from event_in.models.user import User

HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

FORM_FIELD_TYPES = ("text", "textarea", "number", "email", "select", "checkbox", "date")


class FormField(BaseModel):
    """Champ d'un formulaire dynamique d'événement."""

    key: str = Field(min_length=1, max_length=50, pattern=r"^[a-z][a-z0-9_]*$")
    label: str = Field(min_length=1, max_length=120)
    type: str
    required: bool = False
    options: list[str] = Field(default_factory=list, max_length=50)

    @field_validator("type")
    @classmethod
    def _known_type(cls, value: str) -> str:
        if value not in FORM_FIELD_TYPES:
            raise ValueError(f"type de champ inconnu : {value} (attendu : {FORM_FIELD_TYPES})")
        return value

    @model_validator(mode="after")
    def _select_needs_options(self) -> "FormField":
        if self.type == "select" and not self.options:
            raise ValueError("un champ select exige au moins une option")
        return self


class FormSchema(BaseModel):
    """Liste ordonnée des champs du formulaire dynamique (clés uniques)."""

    fields: list[FormField] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def _unique_keys(self) -> "FormSchema":
        keys = [field.key for field in self.fields]
        if len(keys) != len(set(keys)):
            raise ValueError("clés de champs en double")
        return self


def is_valid_hex_color(value: str) -> bool:
    """Couleur au format `#RRGGBB` (hexadécimal, dièses inclus)."""
    return bool(HEX_COLOR_RE.fullmatch(value))


async def has_event_admin_role(session: AsyncSession, user_id: uuid.UUID) -> bool:
    """L'utilisateur est-il `event-admin` sur au moins un événement ?"""
    count = (
        await session.execute(
            select(func.count())
            .select_from(EventUserRole)
            .where(EventUserRole.user_id == user_id, EventUserRole.role == "event-admin")
        )
    ).scalar_one()
    return count > 0


async def is_event_admin_of(session: AsyncSession, user_id: uuid.UUID, event_id: uuid.UUID) -> bool:
    """Rôle strict `event-admin` sur cet événement précis ?"""
    count = (
        await session.execute(
            select(func.count())
            .select_from(EventUserRole)
            .where(
                EventUserRole.user_id == user_id,
                EventUserRole.event_id == event_id,
                EventUserRole.role == "event-admin",
            )
        )
    ).scalar_one()
    return count > 0


async def managed_events(session: AsyncSession, user: User) -> list[Event]:
    """Événements visibles dans le tableau de bord selon le rôle global."""
    if user.global_role in ("super-admin", "admin"):
        return list(
            (await session.execute(select(Event).order_by(Event.created_at.desc()))).scalars().all()
        )
    return list(
        (
            await session.execute(
                select(Event)
                .join(EventUserRole, EventUserRole.event_id == Event.id)
                .where(EventUserRole.user_id == user.id, EventUserRole.role == "event-admin")
                .order_by(Event.created_at.desc())
            )
        )
        .scalars()
        .all()
    )


async def count_active_super_admins(session: AsyncSession) -> int:
    """Nombre de `super-admin` actifs (protection du dernier super-admin)."""
    return (
        await session.execute(
            select(func.count())
            .select_from(User)
            .where(User.global_role == "super-admin", User.is_active.is_(True))
        )
    ).scalar_one()


def admin_may_edit_target(actor: User, target: User) -> bool:
    """Un `admin` global ne touche que les utilisateurs `user` (jamais un pair)."""
    if actor.global_role == "super-admin":
        return True
    return target.global_role == "user"
