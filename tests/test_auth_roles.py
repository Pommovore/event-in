"""Attribution des rôles : premier utilisateur super-admin, suivants user, y compris en concurrence."""  # noqa: E501

import asyncio
from datetime import timedelta

from sqlalchemy import select

from conftest import extract_csrf
from event_in.models.auth import AuthToken
from event_in.models.user import User, UserIdentity
from event_in.services.auth import generate_raw_token, hash_token, utcnow


async def _login_and_verify(client, email: str) -> None:
    """Demande un lien puis le consomme (via le canal factice)."""
    resp = await client.get("/auth/login")
    csrf = extract_csrf(resp.text)
    await client.post("/auth/login", data={"channel": "email", "email": email, "csrf_token": csrf})
    _, link = client.recorder.sends[-1]
    resp = await client.get(link.replace("http://localhost:8000", ""), follow_redirects=False)
    assert resp.status_code == 303


async def test_first_user_is_super_admin_second_is_user(client, db_session) -> None:
    """Le tout premier compte vérifié obtient `super-admin`, le suivant `user`."""
    await _login_and_verify(client, "first@example.com")
    await _login_and_verify(client, "second@example.com")

    rows = (
        await db_session.execute(
            select(UserIdentity.identifier, User.global_role).join(
                User, User.id == UserIdentity.user_id
            )
        )
    ).all()
    assert dict(rows) == {
        "first@example.com": "super-admin",
        "second@example.com": "user",
    }


async def test_concurrent_first_users_yield_single_super_admin(client, db_session) -> None:
    """Deux premières vérifications simultanées : un seul super-admin (verrou advisory)."""
    raw_a, raw_b = generate_raw_token(), generate_raw_token()
    for identifier, raw in (("a@example.com", raw_a), ("b@example.com", raw_b)):
        db_session.add(
            AuthToken(
                channel="email",
                identifier=identifier,
                token_hash=hash_token(raw),
                expires_at=utcnow() + timedelta(minutes=5),
            )
        )
    await db_session.commit()

    resp_a, resp_b = await asyncio.gather(
        client.get(f"/auth/verify?token={raw_a}", follow_redirects=False),
        client.get(f"/auth/verify?token={raw_b}", follow_redirects=False),
    )
    assert resp_a.status_code == 303
    assert resp_b.status_code == 303

    roles = sorted((await db_session.execute(select(User.global_role))).scalars().all())
    assert roles == ["super-admin", "user"]
