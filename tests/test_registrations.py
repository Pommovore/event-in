"""Lot 4 : inscription dynamique, décisions manuelles et nomination co-event-admin."""

from sqlalchemy import select

from conftest import extract_csrf
from event_in.models.events import EventPricingTier, EventUserRole
from event_in.models.registrations import Registration
from lot2_helpers import verify_user
from lot3_helpers import make_event

SCHEMA = [
    {"key": "nom", "label": "Nom", "type": "text", "required": True},
    {"key": "age", "label": "Âge", "type": "number"},
    {"key": "repas", "label": "Repas", "type": "select", "options": ["Végé", "Viande"]},
]


async def _set_schema(db_session, event, schema=SCHEMA):
    event.form_schema = schema
    await db_session.commit()


async def _register(client, slug, **answers):
    tier = answers.pop("tier", None)
    page = await client.get(f"/events/{slug}")
    csrf = extract_csrf(page.text)
    data = {"csrf_token": csrf}
    data.update({f"answer_{key}": value for key, value in answers.items()})
    if tier:
        data["pricing_tier_id"] = str(tier)
    return await client.post(f"/events/{slug}/register", data=data, follow_redirects=False)


async def _get_registration(db_session, event, user):
    return (
        await db_session.execute(
            select(Registration).where(
                Registration.event_id == event.id, Registration.user_id == user.id
            )
        )
    ).scalar_one_or_none()


async def test_dynamic_registration_free_confirms(client, db_session) -> None:
    """Validation des champs ; gratuit sans validation manuelle -> `confirmed` + `attendee`."""
    root = await verify_user(client, db_session, "root@example.com", "super-admin")
    event = await make_event(db_session, root.id, "repas-gratuit")
    await _set_schema(db_session, event)
    bob = await verify_user(client, db_session, "bob@example.com", "user")

    # Champs requis manquant, select hors options, nombre invalide : 400.
    assert (await _register(client, "repas-gratuit")).status_code == 400
    assert (await _register(client, "repas-gratuit", nom="Bob", repas="Poisson")).status_code == 400
    assert (await _register(client, "repas-gratuit", nom="Bob", age="dix")).status_code == 400

    resp = await _register(client, "repas-gratuit", nom="Bob", age="34", repas="Végé")
    assert resp.status_code == 303

    registration = await _get_registration(db_session, event, bob)
    assert registration.status == "confirmed"
    assert registration.form_answers == {"nom": "Bob", "age": 34, "repas": "Végé"}
    roles = (
        (
            await db_session.execute(
                select(EventUserRole.role).where(EventUserRole.user_id == bob.id)
            )
        )
        .scalars()
        .all()
    )
    assert roles == ["attendee"]


async def test_manual_validation_gives_pending_validation(client, db_session) -> None:
    """`manual_validation_only` + gratuit -> `pending_validation`."""
    root = await verify_user(client, db_session, "root@example.com", "super-admin")
    event = await make_event(db_session, root.id, "sur-validation", manual_validation_only=True)
    await _set_schema(db_session, event)
    bob = await verify_user(client, db_session, "bob@example.com", "user")

    resp = await _register(client, "sur-validation", nom="Bob")
    assert resp.status_code == 303
    registration = await _get_registration(db_session, event, bob)
    assert registration.status == "pending_validation"

    # Reconnexion en super-admin pour les décisions d'event-admin.
    await verify_user(client, db_session, "root@example.com")
    csrf = extract_csrf((await client.get(f"/admin/events/{event.id}/registrations")).text)
    resp = await client.post(
        f"/admin/events/{event.id}/registrations/{registration.id}/decision",
        data={"csrf_token": csrf, "decision": "confirmed"},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    await db_session.refresh(registration)
    assert registration.status == "confirmed"
    assert registration.decided_by == root.id

    # Refus sur une autre inscription via le même endpoint.
    resp = await client.post(
        f"/admin/events/{event.id}/registrations/{registration.id}/decision",
        data={"csrf_token": csrf, "decision": "rejected"},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    await db_session.refresh(registration)
    assert registration.status == "rejected"


async def test_paid_registration_pending_payment(client, db_session) -> None:
    """Avec un palier payant -> `pending_payment` et montant du palier."""
    root = await verify_user(client, db_session, "root@example.com", "super-admin")
    event = await make_event(db_session, root.id, "payant")
    await _set_schema(db_session, event)
    tier = EventPricingTier(event_id=event.id, name="Plein", price_cents=1500)
    db_session.add(tier)
    await db_session.commit()
    bob = await verify_user(client, db_session, "bob@example.com", "user")

    resp = await _register(client, "payant", nom="Bob", tier=tier.id)
    assert resp.status_code == 303
    registration = await _get_registration(db_session, event, bob)
    assert registration.status == "pending_payment"
    assert registration.amount_due_cents == 1500
    assert registration.pricing_tier_id == tier.id


async def test_co_event_admin_requires_confirmed(client, db_session) -> None:
    """Nommer co-event-admin : 400 si l'inscription n'est pas `confirmed`, OK sinon."""
    root = await verify_user(client, db_session, "root@example.com", "super-admin")
    event = await make_event(db_session, root.id, "co-admin", manual_validation_only=True)
    await _set_schema(db_session, event)
    bob = await verify_user(client, db_session, "bob@example.com", "user")
    await _register(client, "co-admin", nom="Bob")
    registration = await _get_registration(db_session, event, bob)
    assert registration.status == "pending_validation"

    await verify_user(client, db_session, "root@example.com")
    csrf = extract_csrf((await client.get(f"/admin/events/{event.id}/registrations")).text)

    resp = await client.post(
        f"/admin/events/{event.id}/roles",
        data={
            "csrf_token": csrf,
            "target_user_id": str(bob.id),
            "role": "event-admin",
            "action": "add",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 400  # pas encore confirmed

    # Confirmation puis nomination acceptée.
    await client.post(
        f"/admin/events/{event.id}/registrations/{registration.id}/decision",
        data={"csrf_token": csrf, "decision": "confirmed"},
        follow_redirects=False,
    )
    resp = await client.post(
        f"/admin/events/{event.id}/roles",
        data={
            "csrf_token": csrf,
            "target_user_id": str(bob.id),
            "role": "event-admin",
            "action": "add",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 303
    roles = (
        (
            await db_session.execute(
                select(EventUserRole.role).where(EventUserRole.user_id == bob.id)
            )
        )
        .scalars()
        .all()
    )
    assert "event-admin" in roles

    # Retrait du rôle.
    resp = await client.post(
        f"/admin/events/{event.id}/roles",
        data={
            "csrf_token": csrf,
            "target_user_id": str(bob.id),
            "role": "event-admin",
            "action": "remove",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 303
    roles = (
        (
            await db_session.execute(
                select(EventUserRole.role).where(EventUserRole.user_id == bob.id)
            )
        )
        .scalars()
        .all()
    )
    assert "event-admin" not in roles
