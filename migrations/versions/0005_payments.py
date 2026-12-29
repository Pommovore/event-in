"""Création de la table des paiements (payments).

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-29

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

# Identifiants de révision, utilisés par Alembic.
revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Applique la migration."""
    # Le type ENUM payment_status est créé automatiquement par la colonne sa.Enum.
    op.create_table(
        "payments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("registration_id", sa.Uuid(), nullable=False),
        sa.Column(
            "provider",
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'helloasso'"),
        ),
        sa.Column("helloasso_checkout_id", sa.String(length=128), nullable=True),
        sa.Column("helloasso_order_id", sa.String(length=128), nullable=True),
        sa.Column("helloasso_payment_id", sa.String(length=128), nullable=True),
        sa.Column("amount_cents", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "status",
            sa.Enum(
                "initiated",
                "authorized",
                "refunded",
                "failed",
                name="payment_status",
            ),
            nullable=False,
            server_default=sa.text("'initiated'"),
        ),
        sa.Column("raw_payload", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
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
        sa.PrimaryKeyConstraint("id", name="pk_payments"),
        sa.ForeignKeyConstraint(
            ["registration_id"],
            ["registrations.id"],
            name="fk_payments_registration_id",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("amount_cents >= 0", name="ck_payments_amount_cents"),
        sa.UniqueConstraint("helloasso_order_id", name="uq_payments_helloasso_order_id"),
        sa.UniqueConstraint("helloasso_payment_id", name="uq_payments_helloasso_payment_id"),
    )
    op.create_index("ix_payments_helloasso_checkout_id", "payments", ["helloasso_checkout_id"])


def downgrade() -> None:
    """Annule la migration."""
    op.drop_index("ix_payments_helloasso_checkout_id", table_name="payments")
    op.drop_table("payments")
    sa.Enum(name="payment_status").drop(op.get_bind(), checkfirst=True)
