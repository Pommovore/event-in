"""Ajout des rôles d'événement `wait-for-*` (proposition en attente d'approbation).

L'extension d'un type ENUM PostgreSQL ne peut pas être annulée proprement
(`DROP VALUE` n'existe pas avant PostgreSQL 16 et dépend des données présentes) :
le `downgrade` laisse donc le type tel quel.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-30

"""

from collections.abc import Sequence

from alembic import op

# Identifiants de révision, utilisés par Alembic.
revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Rôles `wait-for-<statut>` ajoutés au type ENUM `event_role`.
NEW_ROLES = (
    "wait-for-event-admin",
    "wait-for-attendee",
    "wait-for-crew",
    "wait-for-volunteer",
)


def upgrade() -> None:
    """Ajoute les valeurs `wait-for-*` au type ENUM `event_role`."""
    for role in NEW_ROLES:
        op.execute(f"ALTER TYPE event_role ADD VALUE IF NOT EXISTS '{role}'")


def downgrade() -> None:
    """No-op : un ENUM PostgreSQL ne se rétracte pas valeur par valeur."""
