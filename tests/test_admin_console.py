"""Lot 3 : accès à la console /admin selon le rôle et cloisonnement event-admin."""

from lot2_helpers import verify_user
from lot3_helpers import grant_event_role, make_event


async def test_console_open_to_platform_admins(client, db_session) -> None:
    """`super-admin` et `admin` accèdent au tableau de bord avec tous les liens."""
    root = await verify_user(client, db_session, "root@example.com", "super-admin")
    await make_event(db_session, root.id, "console-alpha")

    await verify_user(client, db_session, "adm@example.com", "admin")
    resp = await client.get("/admin")
    assert resp.status_code == 200
    assert "console-alpha" in resp.text
    assert "Gestion des utilisateurs" in resp.text
    assert "Approbations" in resp.text


async def test_console_event_admin_sees_only_his_events(client, db_session) -> None:
    """Un `event-admin` ne voit que ses événements, sans liens admin globaux."""
    root = await verify_user(client, db_session, "root@example.com", "super-admin")
    event_a = await make_event(db_session, root.id, "console-a", title="Alpha")
    await make_event(db_session, root.id, "console-b", title="Bravo")

    eve = await verify_user(client, db_session, "eve@example.com", "user")
    await grant_event_role(db_session, event_a.id, eve.id, "event-admin")

    resp = await client.get("/admin")
    assert resp.status_code == 200
    assert "Alpha" in resp.text
    assert "Bravo" not in resp.text
    assert "Gestion des utilisateurs" not in resp.text
    assert "Approbations" not in resp.text


async def test_console_forbids_user_crew_and_volunteer(client, db_session) -> None:
    """`user` sans rôle, `crew` et `volunteer` : 403 strict sur /admin."""
    root = await verify_user(client, db_session, "root@example.com", "super-admin")
    event = await make_event(db_session, root.id, "console-x")

    await verify_user(client, db_session, "plain@example.com", "user")
    assert (await client.get("/admin")).status_code == 403

    for role in ("crew", "volunteer", "attendee", "invited-event-admin"):
        email = f"{role.replace('-', '_')}@example.com"
        user = await verify_user(client, db_session, email, "user")
        await grant_event_role(db_session, event.id, user.id, role)
        assert (await client.get("/admin")).status_code == 403, (
            f"rôle {role} ne doit pas ouvrir /admin"
        )


async def test_event_admin_cannot_edit_foreign_event(client, db_session) -> None:
    """`require_event_admin` : 200 sur SON événement, 403 sur celui d'un autre."""
    root = await verify_user(client, db_session, "root@example.com", "super-admin")
    event_a = await make_event(db_session, root.id, "mine")
    event_b = await make_event(db_session, root.id, "theirs")

    eve = await verify_user(client, db_session, "eve@example.com", "user")
    await grant_event_role(db_session, event_a.id, eve.id, "event-admin")

    assert (await client.get(f"/admin/events/{event_a.id}/edit")).status_code == 200
    assert (await client.get(f"/admin/events/{event_b.id}/edit")).status_code == 403


async def test_event_admin_cannot_open_approvals_or_users(client, db_session) -> None:
    """Les pages réservées aux admins globaux restent fermées aux simples `event-admin`."""
    root = await verify_user(client, db_session, "root@example.com", "super-admin")
    event = await make_event(db_session, root.id, "scope")
    eve = await verify_user(client, db_session, "eve@example.com", "user")
    await grant_event_role(db_session, event.id, eve.id, "event-admin")

    assert (await client.get("/admin/approvals")).status_code == 403
    assert (await client.get("/admin/users")).status_code == 403
