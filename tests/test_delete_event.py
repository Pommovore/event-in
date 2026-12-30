"""Suppression complète d'un événement via `DELETE /api/v1/admin/events/{id}`.

Vérifie le cascade en base (paiements, inscriptions, paliers, rôles), le
nettoyage du dossier média sur disque, et le refus (403) pour un simple `user`.
"""

import uuid
from pathlib import Path

from sqlalchemy import func, select

from event_in.models.events import Event, EventPricingTier, EventUserRole
from event_in.models.payments import Payment
from event_in.models.registrations import Registration
from event_in.models.user import User, UserIdentity
from lot3_helpers import grant_event_role, make_event


async def api_csrf(client) -> str:
    """Jeton CSRF API (pose le cookie) à renvoyer dans l'en-tête `X-CSRF-Token`."""
    resp = await client.get("/api/v1/auth/csrf")
    assert resp.status_code == 200
    token = resp.json()["csrf_token"]
    assert token
    return token


async def api_login(client, db_session, email: str) -> User:
    """Connecte un utilisateur via l'API JSON et retourne sa ligne en base."""
    csrf = await api_csrf(client)
    resp = await client.post(
        "/api/v1/auth/login",
        json={"channel": "email", "identifier": email},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 200, resp.text
    _, link = client.recorder.sends[-1]
    token = link.split("token=")[1]
    resp = await client.post("/api/v1/auth/verify", json={"token": token})
    assert resp.status_code == 200, resp.text
    return (
        await db_session.execute(
            select(User)
            .join(UserIdentity, UserIdentity.user_id == User.id)
            .where(UserIdentity.identifier == email)
        )
    ).scalar_one()


async def _count(db_session, model) -> int:
    return (await db_session.execute(select(func.count()).select_from(model))).scalar_one()


async def test_event_admin_deletes_event_with_all_related_data(client, db_session) -> None:
    """`event-admin` supprime son événement : plus aucune ligne liée, médias retirés."""
    root = await api_login(client, db_session, "root@example.com")  # 1er utilisateur = super-admin
    event = await make_event(db_session, root.id, "a-supprimer", title="Tournoi à supprimer")

    organizer = await api_login(client, db_session, "organisateur@example.com")
    participant = await api_login(client, db_session, "participant@example.com")

    # Données liées : rôle, palier, inscription confirmée, paiement, média sur disque.
    await grant_event_role(db_session, event.id, organizer.id, "event-admin")
    tier = EventPricingTier(event_id=event.id, name="Tarif normal", price_cents=1500)
    db_session.add(tier)
    await db_session.commit()
    registration = Registration(
        event_id=event.id,
        user_id=participant.id,
        pricing_tier_id=tier.id,
        status="confirmed",
        amount_due_cents=1500,
        amount_paid_cents=1500,
    )
    db_session.add(registration)
    await db_session.commit()
    db_session.add(
        Payment(
            registration_id=registration.id,
            amount_cents=1500,
            status="authorized",
            helloasso_order_id="111",
            helloasso_payment_id="222",
        )
    )
    await db_session.commit()

    media_dir = Path(client.app.state.settings.upload_dir) / str(event.id)
    media_dir.mkdir(parents=True)
    (media_dir / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)

    # Suppression par l'event-admin de cet événement.
    await api_login(client, db_session, "organisateur@example.com")
    csrf = await api_csrf(client)
    resp = await client.delete(f"/api/v1/admin/events/{event.id}", headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 200, resp.text
    assert resp.json() == {
        "ok": True,
        "deleted_event_id": str(event.id),
        "title": "Tournoi à supprimer",
    }

    # Plus aucune ligne dans les tables liées ni dans `events`.
    assert await _count(db_session, Event) == 0
    assert await _count(db_session, EventPricingTier) == 0
    assert await _count(db_session, EventUserRole) == 0
    assert await _count(db_session, Registration) == 0
    assert await _count(db_session, Payment) == 0
    # Dossier média supprimé, utilisateurs conservés.
    assert not media_dir.exists()
    assert await _count(db_session, User) == 3


async def test_plain_user_cannot_delete_event(client, db_session) -> None:
    """Un `user` sans rôle sur l'événement est refusé (403) et rien n'est supprimé."""
    root = await api_login(client, db_session, "root@example.com")
    event = await make_event(db_session, root.id, "interdit")

    await api_login(client, db_session, "curieux@example.com")  # simple `user`
    csrf = await api_csrf(client)
    resp = await client.delete(f"/api/v1/admin/events/{event.id}", headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 403
    assert await _count(db_session, Event) == 1


async def test_delete_unknown_event_returns_404(client, db_session) -> None:
    """Un super-admin qui supprime un identifiant inconnu reçoit 404."""
    await api_login(client, db_session, "root@example.com")
    csrf = await api_csrf(client)
    resp = await client.delete(
        f"/api/v1/admin/events/{uuid.uuid4()}", headers={"X-CSRF-Token": csrf}
    )
    assert resp.status_code == 404
