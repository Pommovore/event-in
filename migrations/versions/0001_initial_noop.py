"""Version initiale (no-op) : marqueur de base pour les migrations futures.

Revision ID: 0001
Revises:
Create Date: 2026-12-29

"""

from collections.abc import Sequence

# Identifiants de révision, utilisés par Alembic.
revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """No-op : le schéma applicatif arrivera dans les lots suivants."""


def downgrade() -> None:
    """No-op : rien à annuler."""
