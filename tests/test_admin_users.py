"""Lot 3 : gestion des utilisateurs — cloisonnement admin vs super-admin."""

from conftest import extract_csrf
from lot2_helpers import verify_user


async def _post_user(client, target_id, **data) -> int:
    """POST /admin/users/{id} avec le CSRF de la page /admin/users."""
    csrf = extract_csrf((await client.get("/admin/users")).text)
    payload = {"global_role": "user", "display_name": "", "csrf_token": csrf}
    payload.update(data)
    resp = await client.post(f"/admin/users/{target_id}", data=payload, follow_redirects=False)
    return resp.status_code


async def test_super_admin_can_change_roles(client, db_session) -> None:
    """Un super-admin promeut un `user` en `admin`."""
    await verify_user(client, db_session, "root@example.com", "super-admin")
    bob = await verify_user(client, db_session, "bob@example.com", "user")
    await verify_user(client, db_session, "root@example.com")  # reconnexion en super-admin

    assert await _post_user(client, bob.id, global_role="admin") == 303
    await db_session.refresh(bob)
    assert bob.global_role == "admin"


async def test_last_super_admin_is_protected(client, db_session) -> None:
    """Impossible de rétrograder ou désactiver le dernier super-admin actif."""
    root = await verify_user(client, db_session, "root@example.com", "super-admin")

    # Rétrogradation (il reste seul super-admin) :
    assert await _post_user(client, root.id, global_role="user") == 400
    # Désactivation :
    payload_csrf = extract_csrf((await client.get("/admin/users")).text)
    resp = await client.post(
        f"/admin/users/{root.id}",
        data={"global_role": "super-admin", "display_name": "", "csrf_token": payload_csrf},
        follow_redirects=False,
    )
    assert resp.status_code == 400
    await db_session.refresh(root)
    assert root.global_role == "super-admin" and root.is_active


async def test_admin_cannot_edit_peer_or_super_admin(client, db_session) -> None:
    """Un `admin` ne peut pas toucher un autre `admin` ni un `super-admin` (403)."""
    root = await verify_user(client, db_session, "root@example.com", "super-admin")
    await verify_user(client, db_session, "adm@example.com", "admin")

    # Le client est connecté en adm (dernière connexion) : tentative sur root.
    assert await _post_user(client, root.id) == 403


async def test_admin_can_only_edit_plain_users_and_cannot_promote(client, db_session) -> None:
    """Un `admin` gère nom/activation des `user`, mais ne peut pas promouvoir (403)."""
    await verify_user(client, db_session, "root@example.com", "super-admin")
    bob = await verify_user(client, db_session, "bob@example.com", "user")
    await verify_user(client, db_session, "adm@example.com", "admin")

    # Promotion refusée :
    assert await _post_user(client, bob.id, global_role="admin") == 403
    # Nom + activation autorisés :
    assert await _post_user(client, bob.id, display_name="Bob Le Bricoleur") == 303
    await db_session.refresh(bob)
    assert bob.display_name == "Bob Le Bricoleur"
    assert bob.global_role == "user"
    assert bob.is_active is False  # case « actif » décochée (champ absent)

    # La liste des utilisateurs est bien visible pour un admin global.
    resp = await client.get("/admin/users")
    assert resp.status_code == 200
    assert "Bob Le Bricoleur" in resp.text
