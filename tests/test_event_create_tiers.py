"""Création d'événement avec 0, 1 ou plusieurs paliers tarifaires via `POST /api/v1/events`."""

from sqlalchemy import select

from event_in.models.events import EventPricingTier
from event_in.models.user import User, UserIdentity


async def api_csrf(client) -> str:
    """Jeton CSRF API (pose le cookie) à renvoyer dans l'en-tête `X-CSRF-Token`."""
    resp = await client.get("/api/v1/auth/csrf")
    assert resp.status_code == 200
    return resp.json()["csrf_token"]


async def api_login(client, email: str) -> dict:
    """Connexion JSON complète : demande de lien (mocké) puis vérification."""
    csrf = await api_csrf(client)
    resp = await client.post(
        "/api/v1/auth/login",
        json={"channel": "email", "identifier": email},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 200, resp.text
    _, link = client.recorder.sends[-1]
    token = link.split("token=")[1]
    resp = await client.post("/api/v1/auth/verify", json={"token": token})
    assert resp.status_code == 200, resp.text
    return resp.json()["user"]


async def api_user(client, db_session, email: str, global_role: str | None = None) -> User:
    """Connecte un utilisateur via l'API JSON et ajuste son rôle global en base."""
    await api_login(client, email)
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


async def tiers_of(db_session, event_id) -> list[EventPricingTier]:
    """Paliers de l'événement, triés par `sort_order` puis prix."""
    rows = (
        (
            await db_session.execute(
                select(EventPricingTier)
                .where(EventPricingTier.event_id == event_id)
                .order_by(EventPricingTier.sort_order, EventPricingTier.price_cents)
            )
        )
        .scalars()
        .all()
    )
    return list(rows)


async def test_create_event_zero_tier_is_free(client, db_session) -> None:
    """`pricing_tiers: []` : aucun palier créé, inscription gratuite (0 €, confirmée)."""
    await api_user(client, db_session, "root@example.com", "super-admin")
    csrf = await api_csrf(client)
    resp = await client.post(
        "/api/v1/events",
        json={"title": "Pique-nique gratuit", "pricing_tiers": []},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 201, resp.text
    event = resp.json()
    assert await tiers_of(db_session, event["id"]) == []

    # Inscription sans paiement : montant nul, statut `confirmed` direct (pas de HelloAsso).
    await api_user(client, db_session, "bob@example.com", "user")
    csrf = await api_csrf(client)
    resp = await client.post(
        f"/api/v1/events/{event['slug']}/register",
        json={"answers": {}},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 200, resp.text
    registration = resp.json()
    assert registration["amount_due_cents"] == 0
    assert registration["status"] == "confirmed"


async def test_create_event_one_tier(client, db_session) -> None:
    """`pricing_tiers` avec un seul palier : un `EventPricingTier` créé."""
    await api_user(client, db_session, "root@example.com", "super-admin")
    csrf = await api_csrf(client)
    resp = await client.post(
        "/api/v1/events",
        json={
            "title": "Concert jazz",
            "pricing_tiers": [{"name": "Plein tarif", "price_cents": 1500}],
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 201, resp.text
    event = resp.json()
    tiers = await tiers_of(db_session, event["id"])
    assert [(t.name, t.price_cents, t.sort_order) for t in tiers] == [("Plein tarif", 1500, 0)]


async def test_create_event_multiple_tiers(client, db_session) -> None:
    """Plusieurs paliers : tous créés, dans l'ordre reçu (`sort_order` croissant)."""
    await api_user(client, db_session, "root@example.com", "super-admin")
    csrf = await api_csrf(client)
    resp = await client.post(
        "/api/v1/events",
        json={
            "title": "Tournoi d'échecs",
            "pricing_tiers": [
                {"name": "Adhérent", "price_cents": 1000},
                {"name": "Plein tarif", "price_cents": 1500},
                {"name": "Sur place", "price_cents": 2000},
            ],
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 201, resp.text
    event = resp.json()
    tiers = await tiers_of(db_session, event["id"])
    assert [(t.name, t.price_cents, t.sort_order) for t in tiers] == [
        ("Adhérent", 1000, 0),
        ("Plein tarif", 1500, 1),
        ("Sur place", 2000, 2),
    ]

    # Les paliers sont visibles dans le détail JSON de l'événement.
    detail = await client.get(f"/api/v1/events/{event['slug']}")
    assert detail.status_code == 200
    assert [t["price_cents"] for t in detail.json()["pricing_tiers"]] == [1000, 1500, 2000]


async def test_create_event_legacy_single_fields_still_works(client, db_session) -> None:
    """Rétrocompatibilité : `tier_name`/`tier_price_cents` créent toujours un palier unique."""
    await api_user(client, db_session, "root@example.com", "super-admin")
    csrf = await api_csrf(client)
    resp = await client.post(
        "/api/v1/events",
        json={"title": "Vide-grenier", "tier_name": "Emplacement", "tier_price_cents": 800},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 201, resp.text
    tiers = await tiers_of(db_session, resp.json()["id"])
    assert [(t.name, t.price_cents) for t in tiers] == [("Emplacement", 800)]


async def test_create_event_pricing_tiers_primes_over_legacy_fields(client, db_session) -> None:
    """Si les deux formats sont envoyés, `pricing_tiers` prime sur `tier_name`."""
    await api_user(client, db_session, "root@example.com", "super-admin")
    csrf = await api_csrf(client)
    resp = await client.post(
        "/api/v1/events",
        json={
            "title": "Repas de quartier",
            "tier_name": "Ignoré",
            "tier_price_cents": 9999,
            "pricing_tiers": [{"name": "Adhérent", "price_cents": 500}],
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 201, resp.text
    tiers = await tiers_of(db_session, resp.json()["id"])
    assert [(t.name, t.price_cents) for t in tiers] == [("Adhérent", 500)]


async def test_create_event_rejects_invalid_tiers(client, db_session) -> None:
    """Prix négatif ou nom vide dans `pricing_tiers` : refus 422."""
    await api_user(client, db_session, "root@example.com", "super-admin")
    csrf = await api_csrf(client)

    resp = await client.post(
        "/api/v1/events",
        json={"title": "Refus prix négatif", "pricing_tiers": [{"name": "A", "price_cents": -1}]},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 422

    resp = await client.post(
        "/api/v1/events",
        json={"title": "Refus nom vide", "pricing_tiers": [{"name": "   ", "price_cents": 0}]},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 422
