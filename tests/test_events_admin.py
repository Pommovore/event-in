"""Lot 2 : proposition d'événement, file d'approbation et RBAC administrateur."""

from sqlalchemy import select

from conftest import extract_csrf
from event_in.models.events import Event, EventUserRole
from event_in.security import CSRF_COOKIE_NAME
from lot2_helpers import create_event, verify_user


async def test_user_proposal_is_pending_approval(client, db_session) -> None:
    """Un `user` simple propose : l'événement naît en `pending_approval`."""
    await verify_user(client, db_session, "root@example.com", "super-admin")
    await verify_user(client, db_session, "bob@example.com", "user")

    path = await create_event(client, "Repas de quartier")
    slug = path.removeprefix("/events/")
    event = (await db_session.execute(select(Event).where(Event.slug == slug))).scalar_one()
    assert event.status == "pending_approval"
    assert event.approved_by is None

    # La page de l'événement reste visible pour son créateur.
    resp = await client.get(path)
    assert resp.status_code == 200
    assert "pending_approval" in resp.text


async def test_admin_creation_is_published_directly(client, db_session) -> None:
    """Un `admin` qui crée un événement : publié directement + créateur event-admin."""
    admin = await verify_user(client, db_session, "root@example.com", "super-admin")

    path = await create_event(client, "Concert privé", visibility="private")
    slug = path.removeprefix("/events/")
    event = (await db_session.execute(select(Event).where(Event.slug == slug))).scalar_one()
    assert event.status == "published"
    assert event.approved_by == admin.id

    roles = (
        (
            await db_session.execute(
                select(EventUserRole.role).where(
                    EventUserRole.event_id == event.id, EventUserRole.user_id == admin.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert "event-admin" in roles


async def test_user_cannot_open_admin_approvals(client, db_session) -> None:
    """Un `user` simple est refusé (403) sur la file d'approbation."""
    await verify_user(client, db_session, "root@example.com", "super-admin")
    await verify_user(client, db_session, "bob@example.com", "user")

    resp = await client.get("/admin/approvals")
    assert resp.status_code == 403


async def test_admin_approves_pending_event(client, db_session) -> None:
    """Approbation par un admin : publié + créateur nommé event-admin."""
    admin = await verify_user(client, db_session, "root@example.com", "super-admin")
    bob = await verify_user(client, db_session, "bob@example.com", "user")
    path = await create_event(client, "Vide-grenier")
    slug = path.removeprefix("/events/")
    event = (await db_session.execute(select(Event).where(Event.slug == slug))).scalar_one()

    # Reconnexion en admin pour approuver.
    await verify_user(client, db_session, "root@example.com")
    resp = await client.get("/admin/approvals")
    assert resp.status_code == 200
    assert "Vide-grenier" in resp.text

    csrf = extract_csrf(resp.text)
    resp = await client.post(
        f"/admin/events/{event.id}/approve",
        data={"csrf_token": csrf},
        follow_redirects=False,
    )
    assert resp.status_code == 303

    await db_session.refresh(event)
    assert event.status == "published"
    assert event.approved_by == admin.id
    creator_roles = (
        (
            await db_session.execute(
                select(EventUserRole.role).where(
                    EventUserRole.event_id == event.id, EventUserRole.user_id == bob.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert "event-admin" in creator_roles


async def test_admin_rejects_pending_event(client, db_session) -> None:
    """Refus par un admin : statut `rejected`."""
    await verify_user(client, db_session, "root@example.com", "super-admin")
    await verify_user(client, db_session, "bob@example.com", "user")
    path = await create_event(client, "Soirée annulée")
    slug = path.removeprefix("/events/")
    event = (await db_session.execute(select(Event).where(Event.slug == slug))).scalar_one()

    # Reconnexion en admin pour refuser.
    await verify_user(client, db_session, "root@example.com")
    csrf = extract_csrf((await client.get("/admin/approvals")).text)
    resp = await client.post(
        f"/admin/events/{event.id}/reject", data={"csrf_token": csrf}, follow_redirects=False
    )
    assert resp.status_code == 303
    await db_session.refresh(event)
    assert event.status == "rejected"


async def test_approve_requires_csrf(client, db_session) -> None:
    """Les POST d'approbation sont protégés par CSRF."""
    await verify_user(client, db_session, "root@example.com", "super-admin")
    resp = await client.post(
        "/admin/events/00000000-0000-0000-0000-000000000000/approve",
        data={"csrf_token": "mauvais"},
    )
    assert resp.status_code == 403
    assert CSRF_COOKIE_NAME in client.cookies
