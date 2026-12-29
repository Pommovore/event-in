"""Utilitaires partagés pour les tests du Lot 2 (création d'utilisateurs et d'événements)."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from conftest import extract_csrf
from event_in.models.user import User, UserIdentity


async def verify_user(
    client, db_session: AsyncSession, email: str, global_role: str | None = None
) -> User:
    """Connecte un utilisateur via le lien mocké et ajuste éventuellement son rôle global."""
    resp = await client.get("/auth/login")
    csrf = extract_csrf(resp.text)
    await client.post("/auth/login", data={"channel": "email", "email": email, "csrf_token": csrf})
    _, link = client.recorder.sends[-1]
    resp = await client.get(link.replace("http://localhost:8000", ""), follow_redirects=False)
    assert resp.status_code == 303

    user = (
        await db_session.execute(
            select(User)
            .join(UserIdentity, UserIdentity.user_id == User.id)
            .where(UserIdentity.identifier == email)
        )
    ).scalar_one()
    if global_role is not None and user.global_role != global_role:
        user.global_role = global_role
        await db_session.commit()
    return user


async def create_event(client, title: str, visibility: str = "public") -> str:
    """Propose un événement avec le client connecté ; retourne le chemin de redirection."""
    resp = await client.get("/events/new")
    csrf = extract_csrf(resp.text)
    resp = await client.post(
        "/events/new",
        data={
            "csrf_token": csrf,
            "title": title,
            "description": "",
            "starts_at": "",
            "ends_at": "",
            "visibility": visibility,
            "tier_name": "",
            "tier_price_eur": "",
        },
    )
    assert resp.status_code == 303
    return resp.headers["location"]
