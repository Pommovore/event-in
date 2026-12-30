"""Service paiements : initiation HelloAsso et traitement idempotent des webhooks."""

import hashlib
import hmac
import uuid
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from event_in.models.events import Event, EventUserRole
from event_in.models.payments import Payment
from event_in.models.registrations import Registration
from event_in.services import events as events_service

# États HelloAsso « paiement accepté » sur les notifications Payment.
_AUTHORIZED_STATES = {"Authorized"}
_FAILED_STATES = {"Refused", "Cancelled"}


def verify_webhook_signature(secret: str, body: bytes, signature: str | None) -> bool:
    """HMAC-SHA256 (hex) du corps brut avec `HELLOASSO_WEBHOOK_SECRET`."""
    if not secret:
        return True
    if not signature:
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def amount_to_cents(payload: dict) -> int:
    """Extrait un montant en centimes depuis un payload HelloAsso.

    Enveloppe officielle v5 : `data.amount` entier déjà en centimes ;
    enveloppe `order.amount` de la réponse GET (`{"total": 300, ...}`,
    entier en centimes) ; format plat historique : `amount.amount`
    décimal en euros.
    """
    raw = payload.get("amount")
    if isinstance(raw, dict):
        raw = raw.get("amount") if raw.get("amount") is not None else raw.get("total")
    if raw is None:
        return 0
    if isinstance(raw, int):
        return raw
    return int((Decimal(str(raw)) * 100).to_integral_value())


def normalize_notification(payload: dict) -> tuple[dict, dict]:
    """Sépare l'enveloppe HelloAsso v5 (`eventType` + `data` + `metadata`).

    Accepte aussi le format plat (données à la racine) pour rester compatible.
    """
    data = payload.get("data") or payload
    metadata = payload.get("metadata") or {}
    return data, metadata


def extract_checkout_id(data: dict, metadata: dict) -> str:
    """`checkoutIntentId` : racine de `data`, sous `data.order`, ou métadonnées."""
    order = data.get("order")
    candidates = (
        data.get("checkoutIntentId"),
        order.get("checkoutIntentId") if isinstance(order, dict) else None,
        metadata.get("checkoutIntentId"),
    )
    for candidate in candidates:
        if candidate:
            return str(candidate)
    return ""


async def find_payment_by_checkout(session: AsyncSession, checkout_id: str) -> Payment | None:
    """Paiement initié correspondant à ce `checkoutIntentId`."""
    return (
        (
            await session.execute(
                select(Payment)
                .where(Payment.helloasso_checkout_id == str(checkout_id))
                .order_by(Payment.created_at.desc())
            )
        )
        .scalars()
        .first()
    )


async def _recompute_paid(session: AsyncSession, registration: Registration) -> int:
    """`amount_paid_cents` = somme des paiements `authorized` de l'inscription."""
    total = (
        await session.execute(
            select(func.coalesce(func.sum(Payment.amount_cents), 0)).where(
                Payment.registration_id == registration.id,
                Payment.status == "authorized",
            )
        )
    ).scalar_one()
    registration.amount_paid_cents = int(total)
    return int(total)


async def _auto_validate(session: AsyncSession, registration: Registration, event: Event) -> None:
    """Solde atteint -> `confirmed` (ou `pending_validation`) + rôle `attendee` si aucun rôle."""
    if registration.status == "rejected":
        return
    if registration.amount_paid_cents < registration.amount_due_cents:
        return
    registration.status = "pending_validation" if event.manual_validation_only else "confirmed"
    roles = await events_service.get_user_event_roles(session, registration.user_id, event.id)
    if not roles:
        session.add(EventUserRole(event_id=event.id, user_id=registration.user_id, role="attendee"))


async def process_payment_notification(session: AsyncSession, payload: dict) -> str:
    """Traite une notification `Payment` HelloAsso ; idempotent par `payment_id`.

    Retourne un code de traitement pour le journal (`processed`, `duplicate`,
    `unknown_checkout`, `ignored`).
    """
    data, metadata = normalize_notification(payload)
    payment_id = str(data.get("id", ""))
    checkout_id = extract_checkout_id(data, metadata)
    state = str(data.get("state", ""))
    if not payment_id or not (checkout_id or metadata.get("registration_id")):
        return "ignored"

    # Idempotence : un paiement déjà connu n'est jamais recompté.
    existing = (
        await session.execute(select(Payment).where(Payment.helloasso_payment_id == payment_id))
    ).scalar_one_or_none()
    if existing is not None:
        return "duplicate"

    payment = await find_payment_by_checkout(session, checkout_id) if checkout_id else None
    registration = None
    if payment is not None:
        registration = await session.get(Registration, payment.registration_id)
    if registration is None:
        # Secours : l'identifiant d'inscription porté par les métadonnées de l'app.
        raw_reg_id = metadata.get("registration_id")
        if raw_reg_id:
            try:
                registration = await session.get(Registration, uuid.UUID(str(raw_reg_id)))
            except ValueError:
                registration = None
    if registration is None:
        return "unknown_checkout"
    event = await session.get(Event, registration.event_id)

    # Le placeholder `initiated` est adopté par la première notification ; les
    # notifications suivantes (paiements partiels/relances) créent leur propre ligne.
    if payment is None:
        payment = Payment(
            registration_id=registration.id,
            provider="helloasso",
            helloasso_checkout_id=checkout_id or None,
        )
        session.add(payment)
    elif payment.status != "initiated":
        payment = Payment(
            registration_id=payment.registration_id,
            provider=payment.provider,
            helloasso_checkout_id=checkout_id or payment.helloasso_checkout_id,
        )
        session.add(payment)

    order_id = data.get("orderId")
    if order_id is None and isinstance(data.get("order"), dict):
        order_id = data["order"].get("id")

    if state in _AUTHORIZED_STATES:
        payment.helloasso_payment_id = payment_id
        if order_id is not None:
            # La contrainte UNIQUE n'accepte l'orderId qu'une fois (plusieurs
            # paiements peuvent partager la même commande).
            taken = (
                await session.execute(
                    select(Payment.id).where(Payment.helloasso_order_id == str(order_id))
                )
            ).first()
            if taken is None:
                payment.helloasso_order_id = str(order_id)
        payment.amount_cents = amount_to_cents(data)
        payment.status = "authorized"
        payment.raw_payload = payload
        await _recompute_paid(session, registration)
        if event is not None:
            await _auto_validate(session, registration, event)
        await session.commit()
        return "processed"

    if state in _FAILED_STATES:
        payment.status = "failed"
        payment.helloasso_payment_id = payment_id
        payment.raw_payload = payload
        await session.commit()
        return "processed"

    return "ignored"


async def process_order_notification(session: AsyncSession, payload: dict) -> str:
    """Rattache l'`orderId` HelloAsso aux paiements connus de ce checkout (info)."""
    data, metadata = normalize_notification(payload)
    checkout_id = extract_checkout_id(data, metadata)
    order_id = data.get("id")
    if not checkout_id or order_id is None:
        return "ignored"
    payment = await find_payment_by_checkout(session, checkout_id)
    if payment is None:
        return "unknown_checkout"
    if payment.helloasso_order_id is None:
        payment.helloasso_order_id = str(order_id)
        await session.commit()
    return "processed"
