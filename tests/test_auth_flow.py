"""Parcours complet d'authentification : demande de lien, vérification, session, déconnexion."""

from sqlalchemy import func, select

from conftest import extract_csrf
from event_in.models.auth import UserSession


async def test_full_login_verify_logout_flow(client, db_session) -> None:
    """Login -> email mocké -> verify -> cookie -> accueil -> logout -> session supprimée."""
    # 1. Formulaire de connexion (dépose le cookie CSRF).
    resp = await client.get("/auth/login")
    assert resp.status_code == 200
    csrf = extract_csrf(resp.text)

    # 2. Demande de lien : l'adresse est normalisée, message générique renvoyé.
    resp = await client.post(
        "/auth/login",
        data={"channel": "email", "email": " Alice@Example.COM ", "csrf_token": csrf},
    )
    assert resp.status_code == 200
    assert "boîte courriel" in resp.text
    assert len(client.recorder.sends) == 1
    identifier, link = client.recorder.sends[0]
    assert identifier == "alice@example.com"
    verify_path = link.replace("http://localhost:8000", "")

    # 3. Suivi du lien : redirection et cookie de session déposé.
    resp = await client.get(verify_path, follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/"
    assert client.cookies.get("event_in_session")

    # 4. L'accueil affiche l'état connecté (email + rôle).
    resp = await client.get("/")
    assert "alice@example.com" in resp.text
    assert "super-admin" in resp.text

    # 5. Déconnexion : session retirée de la base et cookie effacé.
    csrf_logout = extract_csrf(resp.text)
    resp = await client.post(
        "/auth/logout", data={"csrf_token": csrf_logout}, follow_redirects=False
    )
    assert resp.status_code == 303
    assert not client.cookies.get("event_in_session")

    remaining = (
        await db_session.execute(select(func.count()).select_from(UserSession))
    ).scalar_one()
    assert remaining == 0
