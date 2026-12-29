"""Schémas de paiement HelloAsso (API JSON)."""

from pydantic import BaseModel


class PayResponse(BaseModel):
    """Intention de paiement créée : URL de checkout HelloAsso + identifiant."""

    checkout_id: str
    checkout_url: str
    amount_cents: int


class PaymentStatusOut(BaseModel):
    """Statut d'inscription après (éventuelle) vérification de secours du checkout."""

    registration_status: str
    amount_due_cents: int
    amount_paid_cents: int
    checkout_intent_id: str | None
    payment_status: str | None
    message: str
