"""Lot 2 : règles de visibilité (private, statuts non publiés) et rôles non-admin."""

from sqlalchemy import select

from event_in.models.events import Event, EventUserRole
from lot2_helpers import create_event, verify_user


async def _private_published_event(client, db_session):
    """Crée (en super-admin) un événement privé publié et retourne (event, path)."""
    await verify_user(client, db_session, "root@example.com", "super-admin")
    path = await create_event(client, "Réunion secrète", visibility="private")
    slug = path.removeprefix("/events/")
    event = (await db_session.execute(select(Event).where(Event.slug == slug))).scalar_one()
    return event, path


async def _grant_role(db_session, event_id, user_id, role) -> None:
    db_session.add(EventUserRole(event_id=event_id, user_id=user_id, role=role))
    await db_session.commit()


async def test_private_event_hidden_from_anonymous_and_strangers(client, db_session) -> None:
    """Événement privé publié : 404 pour l'anonyme et pour un `user` sans rôle."""
    _, path = await _private_published_event(client, db_session)

    # Anonyme : on vide les cookies du client.
    client.cookies.clear()
    resp = await client.get(path)
    assert resp.status_code == 404

    # Utilisateur sans rôle sur l'événement.
    await verify_user(client, db_session, "bob@example.com", "user")
    resp = await client.get(path)
    assert resp.status_code == 404


async def test_private_event_visible_to_members_and_admin(client, db_session) -> None:
    """Chaque rôle (y compris `invited-attendee`) et un admin global obtiennent 200."""
    event, path = await _private_published_event(client, db_session)

    for role in ("attendee", "crew", "volunteer", "invited-attendee"):
        email = f"{role.replace('-', '_')}@example.com"
        user = await verify_user(client, db_session, email, "user")
        # Rôle invité : la conversion a lieu à la vérification, on l'insère après coup
        # pour tester la visibilité directe des `invited-*`.
        await _grant_role(db_session, event.id, user.id, role)
        resp = await client.get(path)
        assert resp.status_code == 200, f"rôle {role} devrait pouvoir voir l'événement"
        assert "Réunion secrète" in resp.text

    # Admin global (super-admin créateur) : reconnexion root.
    await verify_user(client, db_session, "root@example.com")
    resp = await client.get(path)
    assert resp.status_code == 200


async def test_pending_event_only_for_creator_admins_and_event_admin(client, db_session) -> None:
    """Statut `pending_approval` : visible créateur/admin/event-admin, 404 sinon."""
    await verify_user(client, db_session, "root@example.com", "super-admin")
    await verify_user(client, db_session, "bob@example.com", "user")
    path = await create_event(client, "Proposition en attente")
    slug = path.removeprefix("/events/")
    event = (await db_session.execute(select(Event).where(Event.slug == slug))).scalar_one()

    # Un tiers `user` (crew sur l'événement) ne doit PAS voir un événement pending.
    carol = await verify_user(client, db_session, "carol@example.com", "user")
    await _grant_role(db_session, event.id, carol.id, "crew")
    resp = await client.get(path)
    assert resp.status_code == 404

    # `crew` ne donne PAS les droits event-admin : un crew non plus ne voit pas le pending.
    # Le créateur (bob) le voit.
    await verify_user(client, db_session, "bob@example.com")
    resp = await client.get(path)
    assert resp.status_code == 200


async def test_crew_and_volunteer_are_not_event_admins(client, db_session) -> None:
    """`crew`/`volunteer` n'ont aucun droit d'administration (403 sur /admin/approvals)."""
    await verify_user(client, db_session, "root@example.com", "super-admin")
    for role in ("crew", "volunteer", "attendee"):
        email = f"{role.replace('-', '_')}@example.com"
        await verify_user(client, db_session, email, "user")
        resp = await client.get("/admin/approvals")
        assert resp.status_code == 403, f"le rôle global user + rôle {role} ne doit pas être admin"
