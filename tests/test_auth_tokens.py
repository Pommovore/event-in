"""Robustesse des jetons de vérification : expiration et usage unique."""

from datetime import timedelta

from conftest import extract_csrf
from event_in.models.auth import AuthToken
from event_in.services.auth import generate_raw_token, hash_token, utcnow


async def test_expired_token_is_rejected(client, db_session) -> None:
    """Un jeton expiré ne crée aucune session."""
    raw_token = generate_raw_token()
    db_session.add(
        AuthToken(
            channel="email",
            identifier="bob@example.com",
            token_hash=hash_token(raw_token),
            expires_at=utcnow() - timedelta(minutes=1),
        )
    )
    await db_session.commit()

    resp = await client.get(f"/auth/verify?token={raw_token}")
    assert resp.status_code == 400
    assert "invalide" in resp.text
    assert not client.cookies.get("event_in_session")


async def test_token_is_single_use(client) -> None:
    """Un jeton déjà consommé est refusé la seconde fois."""
    resp = await client.get("/auth/login")
    csrf = extract_csrf(resp.text)
    await client.post(
        "/auth/login",
        data={"channel": "email", "email": "carol@example.com", "csrf_token": csrf},
    )
    _, link = client.recorder.sends[0]
    verify_path = link.replace("http://localhost:8000", "")

    first = await client.get(verify_path, follow_redirects=False)
    assert first.status_code == 303

    second = await client.get(verify_path, follow_redirects=False)
    assert second.status_code == 400


async def test_unknown_token_is_rejected(client) -> None:
    """Un jeton inventé est refusé sans créer de session."""
    resp = await client.get("/auth/verify?token=" + "x" * 43)
    assert resp.status_code == 400
    assert not client.cookies.get("event_in_session")
