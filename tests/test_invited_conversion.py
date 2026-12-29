"""Lot 2 : conversion des pré-invitations `invited-*` en rôles définitifs à la vérification."""

from datetime import timedelta

from sqlalchemy import select

from event_in.models.auth import AuthToken
from event_in.models.events import Event, EventUserRole
from event_in.models.user import User, UserIdentity
from event_in.services.auth import generate_raw_token, hash_token, utcnow


async def _make_event(db_session, creator_id, slug):
    event = Event(slug=slug, title=f"Événement {slug}", created_by=creator_id, status="published")
    db_session.add(event)
    await db_session.commit()
    return event


async def _make_unverified_user(db_session, email):
    """Utilisateur avec identité NON vérifiée (verified_at NULL) + jeton de vérification."""
    user = User(global_role="user")
    db_session.add(user)
    await db_session.flush()
    db_session.add(
        UserIdentity(user_id=user.id, channel="email", identifier=email, verified_at=None)
    )
    raw_token = generate_raw_token()
    db_session.add(
        AuthToken(
            channel="email",
            identifier=email,
            token_hash=hash_token(raw_token),
            expires_at=utcnow() + timedelta(minutes=5),
        )
    )
    await db_session.commit()
    return user, raw_token


async def test_invited_roles_converted_on_verification(client, db_session) -> None:
    """À la confirmation, `invited-attendee` devient `attendee` (l'invité est retiré)."""
    root = (
        await db_session.execute(
            select(User)
            .join(UserIdentity, UserIdentity.user_id == User.id)
            .where(UserIdentity.identifier == "root@example.com")
        )
    ).scalar_one_or_none()
    if root is None:
        # Créer un créateur de secours si la base est vide de root.
        root = User(global_role="admin")
        db_session.add(root)
        await db_session.commit()

    event = await _make_event(db_session, root.id, "conv-simple")
    user, raw_token = await _make_unverified_user(db_session, "guest@example.com")
    db_session.add(EventUserRole(event_id=event.id, user_id=user.id, role="invited-attendee"))
    await db_session.commit()

    resp = await client.get(f"/auth/verify?token={raw_token}", follow_redirects=False)
    assert resp.status_code == 303

    roles = (
        (
            await db_session.execute(
                select(EventUserRole.role).where(EventUserRole.user_id == user.id)
            )
        )
        .scalars()
        .all()
    )
    assert sorted(roles) == ["attendee"]


async def test_invited_conversion_skips_existing_role(client, db_session) -> None:
    """Si `<statut>` existe déjà, pas de doublé : l'invité est simplement retiré."""
    root = User(global_role="admin")
    db_session.add(root)
    await db_session.commit()

    event = await _make_event(db_session, root.id, "conv-doublon")
    user, raw_token = await _make_unverified_user(db_session, "dup@example.com")
    db_session.add(EventUserRole(event_id=event.id, user_id=user.id, role="attendee"))
    db_session.add(EventUserRole(event_id=event.id, user_id=user.id, role="invited-attendee"))
    await db_session.commit()

    resp = await client.get(f"/auth/verify?token={raw_token}", follow_redirects=False)
    assert resp.status_code == 303

    roles = (
        (
            await db_session.execute(
                select(EventUserRole.role).where(EventUserRole.user_id == user.id)
            )
        )
        .scalars()
        .all()
    )
    assert sorted(roles) == ["attendee"]
