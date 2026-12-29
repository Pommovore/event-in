"""Protection CSRF des formulaires POST et réponse anti-énumération."""

from conftest import extract_csrf


async def test_login_post_without_csrf_is_forbidden(client) -> None:
    """Un POST sans jeton CSRF valide est rejeté (403)."""
    resp = await client.post(
        "/auth/login",
        data={"channel": "email", "email": "x@example.com", "csrf_token": "mauvais"},
    )
    assert resp.status_code == 403


async def test_login_post_with_tampered_csrf_is_forbidden(client) -> None:
    """Un jeton CSRF qui ne correspond pas au cookie est rejeté (403)."""
    await client.get("/auth/login")  # dépose le cookie CSRF
    resp = await client.post(
        "/auth/login",
        data={"channel": "email", "email": "x@example.com", "csrf_token": "a" * 64},
    )
    assert resp.status_code == 403


async def test_logout_without_csrf_is_forbidden(client) -> None:
    """La déconnexion exige aussi un jeton CSRF valide."""
    resp = await client.post("/auth/logout", data={"csrf_token": "mauvais"})
    assert resp.status_code == 403


async def test_login_invalid_email_keeps_generic_response(client) -> None:
    """Adresse invalide : même message générique, aucun envoi (anti-énumération)."""
    resp = await client.get("/auth/login")
    csrf = extract_csrf(resp.text)
    resp = await client.post(
        "/auth/login", data={"channel": "email", "email": "pas-une-adresse", "csrf_token": csrf}
    )
    assert resp.status_code == 200
    assert "boîte courriel" in resp.text
    assert client.recorder.sends == []
