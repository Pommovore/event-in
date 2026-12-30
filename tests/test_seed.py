"""Lot Seed : remplissage de démonstration (volumes, variétés, idempotence)."""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from event_in.models.events import Event, EventUserRole
from event_in.models.payments import Payment
from event_in.models.registrations import Registration
from event_in.models.user import User, UserIdentity
from event_in.seed import (
    JACQUES_DISPLAY_NAME,
    JACQUES_EMAIL,
    JACQUES_EVENT_ROLES,
    SEED_EMAIL_DOMAIN,
    run_seed,
)


async def _counts(engine) -> dict:
    """Compteurs globaux pour comparer avant/après une seconde exécution."""
    async with engine.connect() as connection:
        return {
            "users": (
                await connection.execute(select(func.count()).select_from(User))
            ).scalar_one(),
            "seed_identities": (
                await connection.execute(
                    select(func.count())
                    .select_from(UserIdentity)
                    .where(UserIdentity.identifier.like(f"%{SEED_EMAIL_DOMAIN}"))
                )
            ).scalar_one(),
            "events": (
                await connection.execute(select(func.count()).select_from(Event))
            ).scalar_one(),
            "registrations": (
                await connection.execute(select(func.count()).select_from(Registration))
            ).scalar_one(),
            "payments": (
                await connection.execute(select(func.count()).select_from(Payment))
            ).scalar_one(),
        }


async def test_seed_default_volumes(migrated_database, db_session) -> None:
    """1000 utilisateurs générés + Jacques, 10 événements (7 publics / 3 privés), tailles 6..200."""
    engine = create_async_engine(migrated_database)
    try:
        stats = await run_seed(
            async_sessionmaker(engine, expire_on_commit=False), users=1000, events=10, rng_seed=42
        )
        assert stats["users_created"] == 1001  # 1000 générés + Jacques
        assert stats["events_created"] == 10

        users_total = (
            await db_session.execute(select(func.count()).select_from(User))
        ).scalar_one()
        assert users_total >= 1001

        public_events = (
            await db_session.execute(
                select(func.count()).select_from(Event).where(Event.visibility == "public")
            )
        ).scalar_one()
        private_events = (
            await db_session.execute(
                select(func.count()).select_from(Event).where(Event.visibility == "private")
            )
        ).scalar_one()
        assert (public_events, private_events) == (7, 3)

        # Tailles d'inscrits : minimum 6, maximum 200.
        sizes = (
            await db_session.execute(
                select(Registration.event_id, func.count().label("n")).group_by(
                    Registration.event_id
                )
            )
        ).all()
        assert min(n for _, n in sizes) == 6
        assert max(n for _, n in sizes) == 200

        # Variétés : statuts d'inscription et paiements `authorized` présents.
        statuses = set(
            (
                await db_session.execute(
                    select(Registration.status).distinct().order_by(Registration.status)
                )
            ).scalars()
        )
        assert {"confirmed", "pending_payment", "invited"} <= statuses
        authorized = (
            await db_session.execute(
                select(func.count()).select_from(Payment).where(Payment.status == "authorized")
            )
        ).scalar_one()
        assert authorized > 0

        # Les identités seed sont vérifiées et les `display_name` non vides.
        unverified = (
            await db_session.execute(
                select(func.count())
                .select_from(UserIdentity)
                .where(
                    UserIdentity.identifier.like(f"%{SEED_EMAIL_DOMAIN}"),
                    UserIdentity.verified_at.is_(None),
                )
            )
        ).scalar_one()
        assert unverified == 0

        # Base vide au départ : le premier utilisateur seed est super-admin (unique).
        super_admins = (
            await db_session.execute(
                select(func.count()).select_from(User).where(User.global_role == "super-admin")
            )
        ).scalar_one()
        assert super_admins == 1
    finally:
        await engine.dispose()


async def test_seed_idempotent(migrated_database, db_session) -> None:
    """Un second appel ne duplique rien (contraintes UNIQUE préservées)."""
    engine = create_async_engine(migrated_database)
    try:
        factory = async_sessionmaker(engine, expire_on_commit=False)
        first = await run_seed(factory, users=1000, events=10, rng_seed=42)
        before = await _counts(engine)
        second = await run_seed(factory, users=1000, events=10, rng_seed=42)
        after = await _counts(engine)

        assert second["users_created"] == 0
        assert second["events_created"] == 0
        assert second["registrations_created"] == 0
        assert first["users_total"] == after["users"]
        assert before == after
    finally:
        await engine.dispose()


async def test_seed_preserves_existing_super_admin(migrated_database, db_session) -> None:
    """Un super-admin existant est préservé ; le seed n'en crée pas un second."""
    import uuid as uuid_module

    existing = User(
        id=uuid_module.uuid4(), global_role="super-admin", display_name="Boss Historique"
    )
    db_session.add(existing)
    await db_session.commit()

    engine = create_async_engine(migrated_database)
    try:
        await run_seed(
            async_sessionmaker(engine, expire_on_commit=False), users=50, events=3, rng_seed=7
        )
        roles = (
            (
                await db_session.execute(
                    select(User.global_role).where(User.global_role == "super-admin")
                )
            )
            .scalars()
            .all()
        )
        assert len(roles) == 1
        boss = (
            await db_session.execute(select(User).where(User.global_role == "super-admin"))
        ).scalar_one()
        assert boss.id == existing.id
    finally:
        await engine.dispose()


async def _seeded_events_by_index(db_session) -> list[Event]:
    """Événements seed triés dans l'ordre du plan (suffixe numérique du slug)."""
    events = (
        (await db_session.execute(select(Event).where(Event.slug.like("seed-%")))).scalars().all()
    )
    return sorted(events, key=lambda event: int(event.slug.rsplit("-", 1)[1]))


async def test_seed_jacques_roles(migrated_database, db_session) -> None:
    """Jacques : pré-créé non vérifié (`user`), rôles fixes sur les 7 premiers événements."""
    engine = create_async_engine(migrated_database)
    try:
        await run_seed(
            async_sessionmaker(engine, expire_on_commit=False), users=1000, events=10, rng_seed=42
        )

        jacques = (
            await db_session.execute(
                select(User).join(UserIdentity).where(UserIdentity.identifier == JACQUES_EMAIL)
            )
        ).scalar_one()
        assert jacques.global_role == "user"
        assert jacques.display_name == JACQUES_DISPLAY_NAME
        identity = (
            await db_session.execute(
                select(UserIdentity).where(UserIdentity.identifier == JACQUES_EMAIL)
            )
        ).scalar_one()
        assert identity.verified_at is None  # bascule attendue à la connexion par lien magique

        events = await _seeded_events_by_index(db_session)
        assert events[0].visibility == "private"
        assert events[0].created_by == jacques.id  # organisateur du 1er (privé)
        assert events[1].visibility == "public"

        expected_statuses = ["confirmed"] * 6 + ["invited"]
        for position, expected_role in enumerate(JACQUES_EVENT_ROLES):
            event = events[position]
            roles = (
                (
                    await db_session.execute(
                        select(EventUserRole.role).where(
                            EventUserRole.event_id == event.id,
                            EventUserRole.user_id == jacques.id,
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert roles == [expected_role]  # rôle unique (dédoublonné avec le créateur)
            status = (
                await db_session.execute(
                    select(Registration.status).where(
                        Registration.event_id == event.id,
                        Registration.user_id == jacques.id,
                    )
                )
            ).scalar_one()
            assert status == expected_statuses[position]
    finally:
        await engine.dispose()


async def test_seed_reuses_existing_jacques_without_overwrite(
    migrated_database, db_session
) -> None:
    """Jacques déjà présent : réutilisé sans écrasement, mais associations quand même créées."""
    existing = User(id=uuid4(), global_role="user", display_name="Jacques Déjà Là")
    db_session.add(existing)
    db_session.add(
        UserIdentity(
            id=uuid4(),
            user_id=existing.id,
            channel="email",
            identifier=JACQUES_EMAIL,
            verified_at=datetime(2020, 1, 1, tzinfo=UTC),
        )
    )
    await db_session.commit()

    engine = create_async_engine(migrated_database)
    try:
        stats = await run_seed(
            async_sessionmaker(engine, expire_on_commit=False), users=100, events=10, rng_seed=42
        )
        assert stats["users_created"] == 100  # uniquement les générés

        user = (await db_session.execute(select(User).where(User.id == existing.id))).scalar_one()
        assert user.display_name == "Jacques Déjà Là"  # pas d'écrasement
        identity = (
            await db_session.execute(
                select(UserIdentity).where(UserIdentity.identifier == JACQUES_EMAIL)
            )
        ).scalar_one()
        assert identity.user_id == existing.id
        assert identity.verified_at == datetime(2020, 1, 1, tzinfo=UTC)  # conservée

        events = await _seeded_events_by_index(db_session)
        assert events[0].created_by == existing.id
        for position, expected_role in enumerate(JACQUES_EVENT_ROLES):
            role_count = (
                await db_session.execute(
                    select(func.count())
                    .select_from(EventUserRole)
                    .where(
                        EventUserRole.event_id == events[position].id,
                        EventUserRole.user_id == existing.id,
                        EventUserRole.role == expected_role,
                    )
                )
            ).scalar_one()
            assert role_count == 1
    finally:
        await engine.dispose()
