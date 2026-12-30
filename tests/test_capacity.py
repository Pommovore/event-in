"""Limite d'inscrits (`max_registrations`) : création, blocage, édition, champs calculés."""

from test_api_v1 import api_csrf, api_login, api_user


async def _create(client, title, **extra):
    csrf = await api_csrf(client)
    resp = await client.post(
        "/api/v1/events",
        json={"title": title, "visibility": "public", **extra},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _register(client, slug):
    csrf = await api_csrf(client)
    return await client.post(
        f"/api/v1/events/{slug}/register",
        json={"answers": {}},
        headers={"X-CSRF-Token": csrf},
    )


async def test_create_with_and_without_capacity(client, db_session) -> None:
    """`max_registrations` accepté à la création (null = illimité), `< 1` refusé (422)."""
    await api_user(client, db_session, "root@example.com", "super-admin")

    with_cap = await _create(client, "Concert jauge", max_registrations=5)
    assert with_cap["max_registrations"] == 5
    # Défaut neutre : le comptage n'est renseigné que par les routes liste/détail.
    assert with_cap["active_registrations_count"] == 0
    assert with_cap["is_organized_by_me"] is True

    without_cap = await _create(client, "Bal sans jauge")
    assert without_cap["max_registrations"] is None

    csrf = await api_csrf(client)
    resp = await client.post(
        "/api/v1/events",
        json={"title": "Jauge nulle", "max_registrations": 0},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 422


async def test_capacity_blocks_next_registration(client, db_session) -> None:
    """La N+1ème inscription est refusée (409) ; la mise à jour de sa propre inscription passe.

    Jauge de 3 : le créateur (auto-inscrit `confirmed`) occupe déjà une place.
    """
    await api_user(client, db_session, "root@example.com", "super-admin")
    created = await _create(client, "Atelier cuisine", max_registrations=3)
    slug = created["slug"]

    await api_user(client, db_session, "bob@example.com", "user")
    assert (await _register(client, slug)).status_code == 200

    await api_user(client, db_session, "alice@example.com", "user")
    assert (await _register(client, slug)).status_code == 200

    # Événement complet (créateur + Bob + Alice) : un quatrième candidat est refusé (409).
    await api_user(client, db_session, "carol@example.com", "user")
    resp = await _register(client, slug)
    assert resp.status_code == 409
    assert resp.json()["detail"] == "Cet événement est complet."

    # Bob (déjà actif) peut mettre à jour sa propre inscription malgré la jauge.
    await api_login(client, "bob@example.com")
    assert (await _register(client, slug)).status_code == 200


async def test_rejected_registration_frees_a_place(client, db_session) -> None:
    """Une inscription `rejected` n'est plus comptée : la place est libérée.

    Jauge de 2 : le créateur (auto-inscrit `confirmed`) occupe déjà une place.
    """
    await api_user(client, db_session, "root@example.com", "super-admin")
    created = await _create(client, "Randonnée", max_registrations=2)
    slug, event_id = created["slug"], created["id"]

    await api_user(client, db_session, "bob@example.com", "user")
    registration = (await _register(client, slug)).json()

    # L'admin refuse Bob, puis Alice peut s'inscrire.
    await api_login(client, "root@example.com")
    csrf = await api_csrf(client)
    resp = await client.post(
        f"/api/v1/admin/events/{event_id}/registrations/{registration['id']}/decision",
        json={"decision": "rejected"},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 200

    await api_user(client, db_session, "alice@example.com", "user")
    assert (await _register(client, slug)).status_code == 200


async def test_editor_updates_capacity(client, db_session) -> None:
    """L'éditeur pose, retire (null explicite) et préserve (champ absent) la limite."""
    await api_user(client, db_session, "root@example.com", "super-admin")
    created = await _create(client, "Tournoi belote")
    event_id = created["id"]
    csrf = await api_csrf(client)

    resp = await client.patch(
        f"/api/v1/admin/events/{event_id}",
        json={"max_registrations": 3},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 200
    assert resp.json()["max_registrations"] == 3

    # Champ absent => inchangé.
    resp = await client.patch(
        f"/api/v1/admin/events/{event_id}",
        json={"title": "Tournoi belote (amendé)"},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 200
    detail = await client.get(f"/api/v1/admin/events/{event_id}")
    assert detail.json()["event"]["max_registrations"] == 3

    # null explicite => limite supprimée.
    resp = await client.patch(
        f"/api/v1/admin/events/{event_id}",
        json={"max_registrations": None},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 200
    assert resp.json()["max_registrations"] is None

    # Valeur < 1 refusée.
    resp = await client.patch(
        f"/api/v1/admin/events/{event_id}",
        json={"max_registrations": 0},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 422


async def test_computed_fields_list_and_detail(client, db_session) -> None:
    """`active_registrations_count` et `is_organized_by_me` dans la liste et le détail."""
    await api_user(client, db_session, "root@example.com", "super-admin")
    created = await _create(client, "Marché bio")
    slug = created["slug"]

    await api_user(client, db_session, "bob@example.com", "user")
    assert (await _register(client, slug)).status_code == 200

    # Bob (inscrit, non organisateur) : compté, mais pas `is_organized_by_me`.
    # Compteur = créateur auto-inscrit `confirmed` + Bob = 2.
    listing = (await client.get("/api/v1/events")).json()
    row = next(e for e in listing["public_events"] if e["slug"] == slug)
    assert row["active_registrations_count"] == 2
    assert row["is_organized_by_me"] is False

    detail = (await client.get(f"/api/v1/events/{slug}")).json()["event"]
    assert detail["active_registrations_count"] == 2
    assert detail["is_organized_by_me"] is False

    # Root (organisateur) : `is_organized_by_me` vrai, dans la liste et le détail.
    await api_login(client, "root@example.com")
    listing = (await client.get("/api/v1/events")).json()
    row = next(e for e in listing["public_events"] if e["slug"] == slug)
    assert row["is_organized_by_me"] is True
    mine = next(e for e in listing["my_events"] if e["slug"] == slug)
    assert mine["is_organized_by_me"] is True
    detail = (await client.get(f"/api/v1/events/{slug}")).json()["event"]
    assert detail["is_organized_by_me"] is True
