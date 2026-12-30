"""Notification des admins sur proposition d'événement + approbation/refus avec commentaire."""

from lot2_helpers import create_event, verify_user
from test_api_v1 import api_csrf, api_user

BASE = "http://localhost:8000"  # `app_base_url` par défaut des réglages de test


def _recipients(client) -> list[str]:
    return [identifier for identifier, _, _ in client.recorder.notifications]


# ------------------------------------------------- Notifications de proposition


async def test_api_proposal_notifies_admins_not_plain_users(client, db_session) -> None:
    """`POST /api/v1/events` (proposition) notifie `admin` + `super-admin`, jamais le `user`."""
    await api_user(client, db_session, "root@example.com", "super-admin")
    await api_user(client, db_session, "alice@example.com", "admin")
    bob = await api_user(client, db_session, "bob@example.com", "user")
    assert bob.global_role == "user"
    client.recorder.notifications.clear()

    csrf = await api_csrf(client)
    resp = await client.post(
        "/api/v1/events",
        json={"title": "Lecture sous les arbres"},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["status"] == "pending_approval"
    slug = body["slug"]

    assert sorted(_recipients(client)) == ["alice@example.com", "root@example.com"]
    _, subject, text = client.recorder.notifications[0]
    assert "Lecture sous les arbres" in subject
    assert "bob@example.com" in text  # auteur de la demande
    assert f"{BASE}/admin/approvals" in text  # lien vers l'interface d'administration
    assert f"{BASE}/events/{slug}" in text  # lien direct vers la fiche


async def test_html_proposal_notifies_admins(client, db_session) -> None:
    """`POST /events/new` (formulaire HTML) notifie aussi tous les administrateurs."""
    await verify_user(client, db_session, "root@example.com", "super-admin")
    await verify_user(client, db_session, "alice@example.com", "admin")
    await verify_user(client, db_session, "bob@example.com", "user")
    client.recorder.notifications.clear()

    path = await create_event(client, "Atelier couture")
    slug = path.removeprefix("/events/")

    assert sorted(_recipients(client)) == ["alice@example.com", "root@example.com"]
    assert f"{BASE}/events/{slug}" in client.recorder.notifications[0][2]


async def test_admin_creation_notifies_nobody(client, db_session) -> None:
    """Création directe par un admin (publiée) : aucune notification de proposition."""
    await api_user(client, db_session, "root@example.com", "super-admin")
    client.recorder.notifications.clear()

    csrf = await api_csrf(client)
    resp = await client.post(
        "/api/v1/events", json={"title": "Concert improvisé"}, headers={"X-CSRF-Token": csrf}
    )
    assert resp.status_code == 201
    assert resp.json()["status"] == "published"
    assert client.recorder.notifications == []


async def test_smtp_failure_does_not_block_creation(client, db_session) -> None:
    """Une erreur d'envoi (SMTP en panne) est journalisée sans bloquer la création."""
    await api_user(client, db_session, "root@example.com", "super-admin")
    await api_user(client, db_session, "bob@example.com", "user")

    async def broken_send(*args, **kwargs) -> None:
        raise RuntimeError("SMTP indisponible")

    client.recorder.send_notification = broken_send  # type: ignore[method-assign]

    csrf = await api_csrf(client)
    resp = await client.post(
        "/api/v1/events", json={"title": "Concert sous la pluie"}, headers={"X-CSRF-Token": csrf}
    )
    assert resp.status_code == 201
    assert resp.json()["status"] == "pending_approval"


# ------------------------------------------ Approbation / refus avec commentaire


async def _propose_event(client, db_session, title: str) -> str:
    """Bob (`user`) propose un événement via l'API ; retourne l'identifiant."""
    await api_user(client, db_session, "bob@example.com", "user")
    csrf = await api_csrf(client)
    resp = await client.post(
        "/api/v1/events", json={"title": title}, headers={"X-CSRF-Token": csrf}
    )
    assert resp.status_code == 201
    return str(resp.json()["id"])


async def test_approve_with_comment(client, db_session) -> None:
    """`approve` accepte `{"comment": ...}` et le trace dans la réponse."""
    await api_user(client, db_session, "root@example.com", "super-admin")
    event_id = await _propose_event(client, db_session, "Vide-grenier solidaire")

    await api_user(client, db_session, "root@example.com")  # retour en administrateur
    csrf = await api_csrf(client)
    resp = await client.post(
        f"/api/v1/admin/events/{event_id}/approve",
        json={"comment": "Rassemblement de quartier, validé"},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "published"
    assert resp.json()["decision_comment"] == "Rassemblement de quartier, validé"


async def test_reject_with_reason(client, db_session) -> None:
    """`reject` accepte `{"reason": ...}` (alias de `comment`) et le trace."""
    await api_user(client, db_session, "root@example.com", "super-admin")
    event_id = await _propose_event(client, db_session, "Soirée annulée")

    await api_user(client, db_session, "root@example.com")
    csrf = await api_csrf(client)
    resp = await client.post(
        f"/api/v1/admin/events/{event_id}/reject",
        json={"reason": "Doublon avec un autre événement"},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "rejected"
    assert resp.json()["decision_comment"] == "Doublon avec un autre événement"


async def test_approve_without_body_still_works(client, db_session) -> None:
    """Rétrocompatibilité : `approve` sans corps JSON reste accepté (commentaire None)."""
    await api_user(client, db_session, "root@example.com", "super-admin")
    event_id = await _propose_event(client, db_session, "Marché du mardi")

    await api_user(client, db_session, "root@example.com")
    csrf = await api_csrf(client)
    resp = await client.post(
        f"/api/v1/admin/events/{event_id}/approve", headers={"X-CSRF-Token": csrf}
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "published"
    assert resp.json()["decision_comment"] is None
