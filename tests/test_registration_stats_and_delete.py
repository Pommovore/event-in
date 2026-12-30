"""Statistiques d'inscrits, export CSV (event-admin inclus) et suppression d'un participant.

Couvre :
- `GET /api/v1/admin/events/{id}/registrations` → objet `stats` agrégé ;
- `GET /api/v1/admin/events/{id}/export.csv` → l'`event-admin` de l'événement
  figure bien parmi les lignes exportées ;
- `DELETE /api/v1/admin/events/{id}/registrations/{registration_id}` → supprime
  paiements, inscription et rôles d'événement du participant (refus 403 pour un
  simple `user`, 404 si l'inscription appartient à un autre événement).
"""

import csv
import io

from sqlalchemy import func, select

from event_in.models.events import EventUserRole
from event_in.models.payments import Payment
from event_in.models.registrations import Registration
from event_in.models.user import User
from lot3_helpers import grant_event_role, make_event
from test_delete_event import api_csrf, api_login


async def _count(db_session, model) -> int:
    return (await db_session.execute(select(func.count()).select_from(model))).scalar_one()


async def test_registrations_stats(client, db_session) -> None:
    """`stats` agrège total, confirmés, somme et moyenne versées (centimes)."""
    root = await api_login(client, db_session, "root@example.com")
    event = await make_event(db_session, root.id, "stats-event", title="Championnat")

    alice = await api_login(client, db_session, "alice@example.com")
    bob = await api_login(client, db_session, "bob@example.com")
    carol = await api_login(client, db_session, "carol@example.com")
    db_session.add_all(
        [
            Registration(
                event_id=event.id,
                user_id=alice.id,
                status="confirmed",
                amount_due_cents=1500,
                amount_paid_cents=1500,
            ),
            Registration(
                event_id=event.id,
                user_id=bob.id,
                status="pending_payment",
                amount_due_cents=2000,
                amount_paid_cents=1000,
            ),
            Registration(
                event_id=event.id,
                user_id=carol.id,
                status="rejected",
                amount_due_cents=500,
                amount_paid_cents=0,
            ),
        ]
    )
    await db_session.commit()

    # Reconnexion en root : les `api_login` suivants ont changé la session HTTP.
    await api_login(client, db_session, "root@example.com")
    resp = await client.get(f"/api/v1/admin/events/{event.id}/registrations")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert len(body["registrations"]) == 3
    assert body["stats"] == {
        "total_registrations": 3,
        "confirmed_count": 1,
        "total_paid_cents": 2500,
        "average_paid_cents": round(2500 / 3),  # 833
    }


async def test_registrations_stats_empty_event(client, db_session) -> None:
    """Aucun inscrit : total 0 et moyenne 0 (pas de division par zéro)."""
    root = await api_login(client, db_session, "root@example.com")
    event = await make_event(db_session, root.id, "stats-vide")

    resp = await client.get(f"/api/v1/admin/events/{event.id}/registrations")
    assert resp.status_code == 200, resp.text
    assert resp.json()["stats"] == {
        "total_registrations": 0,
        "confirmed_count": 0,
        "total_paid_cents": 0,
        "average_paid_cents": 0,
    }


async def test_export_csv_includes_event_admin(client, db_session) -> None:
    """L'export CSV contient tous les participants, `event-admin` compris."""
    root = await api_login(client, db_session, "root@example.com")
    event = await make_event(db_session, root.id, "export-admin")

    organizer = await api_login(client, db_session, "organisateur@example.com")
    db_session.add(
        Registration(
            event_id=event.id,
            user_id=organizer.id,
            status="confirmed",
            amount_due_cents=0,
            amount_paid_cents=0,
        )
    )
    await db_session.commit()
    await grant_event_role(db_session, event.id, organizer.id, "event-admin")

    resp = await client.get(f"/api/v1/admin/events/{event.id}/export.csv")
    assert resp.status_code == 200
    rows = list(csv.reader(io.StringIO(resp.content.decode("utf-8-sig"))))
    assert len(rows) == 2  # en-tête + l'event-admin
    assert rows[1][1] == "organisateur@example.com"
    assert rows[1][3] == "event-admin"
    assert rows[1][4] == "confirmed"


async def test_event_admin_deletes_participant(client, db_session) -> None:
    """`event-admin` supprime un participant : paiements, inscription et rôles retirés."""
    root = await api_login(client, db_session, "root@example.com")
    event = await make_event(db_session, root.id, "retirer-participant")

    organizer = await api_login(client, db_session, "organisateur@example.com")
    participant = await api_login(client, db_session, "participant@example.com")
    bystander = await api_login(client, db_session, "temoin@example.com")
    await grant_event_role(db_session, event.id, organizer.id, "event-admin")
    await grant_event_role(db_session, event.id, participant.id, "attendee")
    await grant_event_role(db_session, event.id, participant.id, "crew")

    registration = Registration(
        event_id=event.id,
        user_id=participant.id,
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
            helloasso_order_id="9001",
            helloasso_payment_id="9002",
        )
    )
    other = Registration(
        event_id=event.id, user_id=bystander.id, status="confirmed", amount_paid_cents=0
    )
    db_session.add(other)
    await db_session.commit()

    await api_login(client, db_session, "organisateur@example.com")
    csrf = await api_csrf(client)
    resp = await client.delete(
        f"/api/v1/admin/events/{event.id}/registrations/{registration.id}",
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == {
        "ok": True,
        "deleted_registration_id": str(registration.id),
        "user_id": str(participant.id),
    }

    # Inscription, paiements et rôles du participant retirés ; le reste intact.
    assert await _count(db_session, Registration) == 1
    assert await _count(db_session, Payment) == 0
    roles = (
        (
            await db_session.execute(
                select(EventUserRole.user_id).where(EventUserRole.event_id == event.id)
            )
        )
        .scalars()
        .all()
    )
    assert organizer.id in roles and participant.id not in roles
    # L'utilisateur supprimé existe toujours (seulement retiré de l'événement).
    assert await session_user_exists(db_session, participant.id)


async def test_plain_user_cannot_delete_participant(client, db_session) -> None:
    """Un simple `user` est refusé (403) et l'inscription survit."""
    root = await api_login(client, db_session, "root@example.com")
    event = await make_event(db_session, root.id, "delete-interdit")

    guest = await api_login(client, db_session, "curieux@example.com")
    registration = Registration(event_id=event.id, user_id=guest.id, status="confirmed")
    db_session.add(registration)
    await db_session.commit()

    csrf = await api_csrf(client)
    resp = await client.delete(
        f"/api/v1/admin/events/{event.id}/registrations/{registration.id}",
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 403
    assert await _count(db_session, Registration) == 1


async def test_delete_registration_of_other_event_returns_404(client, db_session) -> None:
    """Une inscription qui appartient à un autre événement n'est pas trouvable (404)."""
    root = await api_login(client, db_session, "root@example.com")
    event_a = await make_event(db_session, root.id, "evenement-a")
    event_b = await make_event(db_session, root.id, "evenement-b")
    alice = await api_login(client, db_session, "alice@example.com")
    registration = Registration(event_id=event_b.id, user_id=alice.id, status="confirmed")
    db_session.add(registration)
    await db_session.commit()

    # Reconnexion en root (la session HTTP portait `alice`, simple `user`).
    await api_login(client, db_session, "root@example.com")
    csrf = await api_csrf(client)
    resp = await client.delete(
        f"/api/v1/admin/events/{event_a.id}/registrations/{registration.id}",
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 404
    assert await _count(db_session, Registration) == 1


async def session_user_exists(db_session, user_id) -> bool:
    return (
        await db_session.execute(select(User.id).where(User.id == user_id))
    ).scalar_one_or_none() is not None
