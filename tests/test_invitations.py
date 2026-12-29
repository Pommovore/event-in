"""Lot 4 : invitations (pré-création, montants personnalisés, bascule invited-*)."""

from urllib.parse import parse_qs, urlparse

from sqlalchemy import select

from conftest import extract_csrf
from event_in.models.events import EventUserRole
from event_in.models.registrations import Registration
from event_in.models.user import User, UserIdentity
from lot2_helpers import verify_user
from lot3_helpers import make_event


async def _invite(client, event_id, email, roles, amount="0"):
    csrf = extract_csrf((await client.get(f"/admin/events/{event_id}/registrations")).text)
    data = {"csrf_token": csrf, "email": email, "amount_eur": amount, "roles": roles}
    return await client.post(f"/admin/events/{event_id}/invite", data=data, follow_redirects=False)


async def test_invite_unknown_email_precreeates_and_confirms(client, db_session) -> None:
    """Email inconnu : pré-création `invited-crew` + 12,00 € ; la confirmation bascule en `crew`."""
    root = await verify_user(client, db_session, "root@example.com", "super-admin")
    event = await make_event(db_session, root.id, "invit-prive", visibility="private")

    resp = await _invite(client, event.id, "guest@example.com", ["crew"], "12,00")
    assert resp.status_code == 303

    identity = (
        await db_session.execute(
            select(UserIdentity).where(UserIdentity.identifier == "guest@example.com")
        )
    ).scalar_one()
    assert identity.verified_at is None
    guest = await db_session.get(User, identity.user_id)
    assert guest.global_role == "user"

    roles = (
        (
            await db_session.execute(
                select(EventUserRole.role).where(EventUserRole.user_id == guest.id)
            )
        )
        .scalars()
        .all()
    )
    assert roles == ["invited-crew"]

    registration = (
        await db_session.execute(select(Registration).where(Registration.user_id == guest.id))
    ).scalar_one()
    assert registration.status == "invited"
    assert registration.amount_due_cents == 1200
    assert registration.pricing_tier_id is None

    # Le lien magique a été envoyé (canal factice) ; sa confirmation convertit le rôle.
    _, link = client.recorder.sends[-1]
    token = parse_qs(urlparse(link).query)["token"][0]
    resp = await client.get(f"/auth/verify?token={token}", follow_redirects=False)
    assert resp.status_code == 303

    roles = (
        (
            await db_session.execute(
                select(EventUserRole.role).where(EventUserRole.user_id == guest.id)
            )
        )
        .scalars()
        .all()
    )
    assert roles == ["crew"]

    # L'invité (rôles + inscription) voit l'événement privé et le retrouve chez lui.
    await verify_user(client, db_session, "guest@example.com")
    resp = await client.get("/events/invit-prive")
    assert resp.status_code == 200
    assert "invited" in resp.text  # statut de l'inscription affiché
    resp = await client.get("/")
    assert "Mes événements" in resp.text


async def test_invite_verified_user_gets_direct_roles(client, db_session) -> None:
    """Utilisateur déjà vérifié : rôles `<statut>` posés directement, pas d'invité."""
    root = await verify_user(client, db_session, "root@example.com", "super-admin")
    event = await make_event(db_session, root.id, "invit-connu")
    await verify_user(client, db_session, "bob@example.com", "user")
    bob = (
        await db_session.execute(
            select(User)
            .join(UserIdentity, UserIdentity.user_id == User.id)
            .where(UserIdentity.identifier == "bob@example.com")
        )
    ).scalar_one()

    await verify_user(client, db_session, "root@example.com")
    resp = await _invite(client, event.id, "bob@example.com", ["attendee", "crew"])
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
    assert sorted(roles) == ["attendee", "crew"]
    registration = (
        await db_session.execute(select(Registration).where(Registration.user_id == bob.id))
    ).scalar_one()
    assert registration.status == "invited"
    assert registration.amount_due_cents == 0


async def test_invite_rejects_unknown_roles(client, db_session) -> None:
    """Un rôle hors liste est refusé (400)."""
    root = await verify_user(client, db_session, "root@example.com", "super-admin")
    event = await make_event(db_session, root.id, "invit-badrole")
    resp = await _invite(client, event.id, "x@example.com", ["super-star"])
    assert resp.status_code == 400
