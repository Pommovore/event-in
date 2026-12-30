"""Ajout de la limite d'inscrits (`events.max_registrations`).

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-29

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# Identifiants de révision, utilisés par Alembic.
revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Applique la migration."""
    op.add_column("events", sa.Column("max_registrations", sa.Integer(), nullable=True))
    op.create_check_constraint(
        "ck_events_max_registrations",
        "events",
        "max_registrations IS NULL OR max_registrations >= 1",
    )


def downgrade() -> None:
    """Annule la migration."""
    op.drop_constraint("ck_events_max_registrations", "events", type_="check")
    op.drop_column("events", "max_registrations")
