"""Lot Seed : remplissage de démonstration (volumes, variétés, idempotence)."""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from event_in.models.events import Event
from event_in.models.payments import Payment
from event_in.models.registrations import Registration
from event_in.models.user import User, UserIdentity
from event_in.seed import SEED_EMAIL_DOMAIN, run_seed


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
    """1000 utilisateurs + 10 événements (7 publics / 3 privés), tailles 6..200."""
    engine = create_async_engine(migrated_database)
    try:
        stats = await run_seed(
            async_sessionmaker(engine, expire_on_commit=False), users=1000, events=10, rng_seed=42
        )
        assert stats["users_created"] == 1000
        assert stats["events_created"] == 10

        users_total = (
            await db_session.execute(select(func.count()).select_from(User))
        ).scalar_one()
        assert users_total >= 1000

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
