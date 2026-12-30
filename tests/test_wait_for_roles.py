"""Rôles `wait-for-*` : proposition → `wait-for-event-admin`, approbation → `event-admin`.

Couvre le parcours complet : un `user` simple propose un événement (il passe en
`pending_approval` et porte `wait-for-event-admin`, sans droits d'administration),
puis un `admin` approuve (l'événement passe en `published` et le rôle bascule
en `event-admin`, sans doublon).
"""

from sqlalchemy import select

from conftest import extract_csrf
from event_in.models.events import Event, EventUserRole
from event_in.models.user import User, UserIdentity
from event_in.services import events as events_service
from lot2_helpers import create_event, verify_user


async def api_csrf(client) -> str:
    """Jeton CSRF API (pose le cookie) à renvoyer dans l'en-tête `X-CSRF-Token`."""
    resp = await client.get("/api/v1/auth/csrf")
    assert resp.status_code == 200
    return resp.json()["csrf_token"]


async def api_login(client, email: str) -> None:
    """Connexion JSON complète : demande de lien (mocké) puis vérification."""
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


async def set_global_role(db_session, email: str, global_role: str) -> None:
    """Ajuste le rôle global d'un utilisateur par son email."""
    user = (
        await db_session.execute(
            select(User)
            .join(UserIdentity, UserIdentity.user_id == User.id)
            .where(UserIdentity.identifier == email)
        )
    ).scalar_one()
    user.global_role = global_role
    await db_session.commit()


async def api_login_user(client, db_session, email: str) -> None:
    """Connecte un utilisateur simple (en s'assurant que root est le premier = super-admin)."""
    await api_login(client, "root@example.com")
    await set_global_role(db_session, "root@example.com", "super-admin")
    await api_login(client, email)


async def roles_of(db_session, event_id, user_id) -> set[str]:
    """Rôles d'événement portés par cet utilisateur sur cet événement."""
    rows = (
        (
            await db_session.execute(
                select(EventUserRole.role).where(
                    EventUserRole.event_id == event_id, EventUserRole.user_id == user_id
                )
            )
        )
        .scalars()
        .all()
    )
    return set(rows)


async def test_proposal_assigns_wait_for_event_admin(client, db_session) -> None:
    """`POST /api/v1/events` par un `user` : `pending_approval` + `wait-for-event-admin`."""
    await api_login_user(client, db_session, "bob@example.com")
    csrf = await api_csrf(client)
    resp = await client.post(
        "/api/v1/events",
        json={"title": "Repas de quartier", "visibility": "private"},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 201, resp.text
    event = resp.json()
    assert event["status"] == "pending_approval"

    bob_roles = await roles_of(db_session, event["id"], event["created_by"])
    assert bob_roles == {"wait-for-event-admin"}

    # Le détail expose le rôle à son créateur.
    resp = await client.get(f"/api/v1/events/{event['slug']}")
    assert resp.status_code == 200
    assert "wait-for-event-admin" in resp.json()["roles"]

    # L'événement proposé figure dans « Mes événements » de son créateur.
    resp = await client.get("/api/v1/events", headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 200
    mine = {e["id"]: e for e in resp.json()["my_events"]}
    assert event["id"] in mine
    assert "wait-for-event-admin" in mine[event["id"]]["my_roles"]


async def test_wait_for_event_admin_grants_no_admin_rights(client, db_session) -> None:
    """`wait-for-event-admin` ne donne PAS les droits `event-admin` avant approbation."""
    await api_login_user(client, db_session, "bob@example.com")
    csrf = await api_csrf(client)
    resp = await client.post(
        "/api/v1/events",
        json={"title": "Assemblée générale", "visibility": "private"},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 201, resp.text
    event = resp.json()

    # Console d'administration refusée (ni tableau de bord, ni édition).
    assert (await client.get("/api/v1/admin/dashboard")).status_code == 403
    resp = await client.patch(
        f"/api/v1/admin/events/{event['id']}",
        json={"title": "Titre modifié"},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 403

    # La page publique de l'événement reste visible pour son créateur.
    resp = await client.get(f"/api/v1/events/{event['slug']}")
    assert resp.status_code == 200
    assert "wait-for-event-admin" in resp.json()["roles"]


async def test_approval_converts_wait_for_to_event_admin(client, db_session) -> None:
    """Approbation par un `admin` : `published` + bascule `wait-for-event-admin` → `event-admin`."""
    await api_login_user(client, db_session, "bob@example.com")
    csrf = await api_csrf(client)
    resp = await client.post(
        "/api/v1/events",
        json={"title": "Vide-grenier", "visibility": "private"},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 201, resp.text
    event = resp.json()
    assert await roles_of(db_session, event["id"], event["created_by"]) == {"wait-for-event-admin"}

    # Reconnexion en admin pour approuver.
    await api_login(client, "root@example.com")
    await set_global_role(db_session, "root@example.com", "admin")
    csrf = await api_csrf(client)
    resp = await client.post(
        f"/api/v1/admin/events/{event['id']}/approve",
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "published"

    event_row = (
        await db_session.execute(select(Event).where(Event.id == event["id"]))
    ).scalar_one()
    assert event_row.status == "published"
    bob_roles = await roles_of(db_session, event["id"], event["created_by"])
    assert bob_roles == {"event-admin"}  # converti, sans doublon ni reliquat wait-for


async def test_approval_no_duplicate_when_event_admin_already_present(client, db_session) -> None:
    """Approbation avec `event-admin` déjà présent : conversion sans doublon."""
    await api_login_user(client, db_session, "bob@example.com")
    csrf = await api_csrf(client)
    resp = await client.post(
        "/api/v1/events",
        json={"title": "Nettoyage de printemps"},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 201, resp.text
    event = resp.json()

    # On nomme déjà le créateur `event-admin` en base (cas limite anti-doublon).
    db_session.add(
        EventUserRole(
            event_id=event["id"], user_id=event["created_by"], role="event-admin", assigned_by=None
        )
    )
    await db_session.commit()

    await api_login(client, "root@example.com")
    await set_global_role(db_session, "root@example.com", "admin")
    csrf = await api_csrf(client)
    resp = await client.post(
        f"/api/v1/admin/events/{event['id']}/approve",
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 200, resp.text
    assert await roles_of(db_session, event["id"], event["created_by"]) == {"event-admin"}


async def test_admin_creation_is_event_admin_directly(client, db_session) -> None:
    """Création directe par un admin/super-admin : `published` + `event-admin` (pas de wait-for)."""
    await api_login(client, "root@example.com")
    await set_global_role(db_session, "root@example.com", "super-admin")
    csrf = await api_csrf(client)
    resp = await client.post(
        "/api/v1/events",
        json={"title": "Concert jazz"},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 201, resp.text
    event = resp.json()
    assert event["status"] == "published"
    assert await roles_of(db_session, event["id"], event["created_by"]) == {"event-admin"}


async def test_wait_for_event_admin_grants_visibility_of_pending_event(client, db_session) -> None:
    """`can_view_event` accepte `wait-for-event-admin` ; `is_event_admin` refuse."""
    alice = await verify_user(client, db_session, "alice@example.com", "user")
    path = await create_event(client, "Réunion secrète", visibility="private")
    slug = path.removeprefix("/events/")
    event = (await db_session.execute(select(Event).where(Event.slug == slug))).scalar_one()
    bob = await verify_user(client, db_session, "bob@example.com", "user")
    # Bob n'est ni créateur ni admin : invisible tant qu'il n'a aucun rôle.
    assert not await events_service.can_view_event(db_session, bob, event)

    db_session.add(EventUserRole(event_id=event.id, user_id=bob.id, role="wait-for-event-admin"))
    await db_session.commit()

    assert await events_service.can_view_event(db_session, bob, event)
    assert not await events_service.is_event_admin(db_session, bob, event)
    assert await events_service.is_event_admin(db_session, alice, event) is False
    # Un admin global, lui, voit et administre tout.
    root = await verify_user(client, db_session, "root@example.com", "super-admin")
    assert await events_service.can_view_event(db_session, root, event)
    assert await events_service.is_event_admin(db_session, root, event)


async def test_html_flow_proposal_then_approval(client, db_session) -> None:
    """Parcours HTML : `POST /events/new` pose wait-for, `POST /admin/.../approve` convertit."""
    bob = await verify_user(client, db_session, "bob@example.com", "user")
    path = await create_event(client, "Loto associatif")
    slug = path.removeprefix("/events/")
    event = (await db_session.execute(select(Event).where(Event.slug == slug))).scalar_one()
    assert event.status == "pending_approval"
    assert await roles_of(db_session, event.id, bob.id) == {"wait-for-event-admin"}

    await verify_user(client, db_session, "root@example.com", "admin")
    resp = await client.get("/admin/approvals")
    assert resp.status_code == 200
    csrf = extract_csrf(resp.text)
    resp = await client.post(
        f"/admin/events/{event.id}/approve",
        data={"csrf_token": csrf},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    await db_session.refresh(event)
    assert event.status == "published"
    assert await roles_of(db_session, event.id, bob.id) == {"event-admin"}
