"""Création de la table des inscriptions (registrations).

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-29

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

# Identifiants de révision, utilisés par Alembic.
revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Applique la migration."""
    # Le type ENUM registration_status est créé automatiquement par la colonne sa.Enum.
    op.create_table(
        "registrations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("pricing_tier_id", sa.Uuid(), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "invited",
                "pending_payment",
                "pending_validation",
                "confirmed",
                "rejected",
                "cancelled",
                name="registration_status",
            ),
            nullable=False,
        ),
        sa.Column("form_answers", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("amount_due_cents", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("amount_paid_cents", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("decided_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("id", name="pk_registrations"),
        sa.ForeignKeyConstraint(
            ["event_id"], ["events.id"], name="fk_registrations_event_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_registrations_user_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["pricing_tier_id"],
            ["event_pricing_tiers.id"],
            name="fk_registrations_pricing_tier_id",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["decided_by"], ["users.id"], name="fk_registrations_decided_by", ondelete="SET NULL"
        ),
        sa.UniqueConstraint("event_id", "user_id", name="uq_registrations_event_user"),
        sa.CheckConstraint("amount_due_cents >= 0", name="ck_registrations_amount_due"),
        sa.CheckConstraint("amount_paid_cents >= 0", name="ck_registrations_amount_paid"),
    )


def downgrade() -> None:
    """Annule la migration."""
    op.drop_table("registrations")
    sa.Enum(name="registration_status").drop(op.get_bind(), checkfirst=True)
