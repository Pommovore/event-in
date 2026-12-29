"""Création des tables événements : events, paliers tarifaires, rôles par événement.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-29

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

# Identifiants de révision, utilisés par Alembic.
revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Applique la migration."""
    # Les types ENUM (event_visibility, event_status, event_role) sont créés
    # automatiquement par op.create_table via les colonnes de type sa.Enum.
    op.create_table(
        "events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("slug", sa.String(length=100), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "visibility",
            sa.Enum("public", "private", name="event_visibility"),
            nullable=False,
            server_default=sa.text("'public'"),
        ),
        sa.Column(
            "status",
            sa.Enum("pending_approval", "published", "rejected", "archived", name="event_status"),
            nullable=False,
            server_default=sa.text("'pending_approval'"),
        ),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("approved_by", sa.Uuid(), nullable=True),
        sa.Column(
            "manual_validation_only", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.Column("form_schema", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("theme_config", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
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
        sa.PrimaryKeyConstraint("id", name="pk_events"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], name="fk_events_created_by"),
        sa.ForeignKeyConstraint(["approved_by"], ["users.id"], name="fk_events_approved_by"),
        sa.UniqueConstraint("slug", name="uq_events_slug"),
    )

    op.create_table(
        "event_pricing_tiers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("price_cents", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("id", name="pk_event_pricing_tiers"),
        sa.ForeignKeyConstraint(
            ["event_id"], ["events.id"], name="fk_event_pricing_tiers_event_id", ondelete="CASCADE"
        ),
        sa.CheckConstraint("price_cents >= 0", name="ck_event_pricing_tiers_price_cents"),
    )

    op.create_table(
        "event_user_roles",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "role",
            sa.Enum(
                "event-admin",
                "attendee",
                "crew",
                "volunteer",
                "invited-event-admin",
                "invited-attendee",
                "invited-crew",
                "invited-volunteer",
                name="event_role",
            ),
            nullable=False,
        ),
        sa.Column("assigned_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("event_id", "user_id", "role", name="pk_event_user_roles"),
        sa.ForeignKeyConstraint(
            ["event_id"], ["events.id"], name="fk_event_user_roles_event_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_event_user_roles_user_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["assigned_by"], ["users.id"], name="fk_event_user_roles_assigned_by"
        ),
    )


def downgrade() -> None:
    """Annule la migration."""
    op.drop_table("event_user_roles")
    op.drop_table("event_pricing_tiers")
    op.drop_table("events")
    for enum_name in ("event_role", "event_status", "event_visibility"):
        sa.Enum(name=enum_name).drop(op.get_bind(), checkfirst=True)
