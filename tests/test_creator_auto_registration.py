"""Inscription automatique `confirmed` du créateur (idempotente).

À l'approbation d'une proposition et à la création directe en `published`
(par un `admin`/`super-admin`), le créateur reçoit une `Registration`
`confirmed` à 0 € si aucune inscription n'existe déjà pour lui sur cet
événement. Le helper `ensure_creator_confirmed_registration` ne crée jamais
de doublon et ne modifie pas une inscription existante.
"""

from sqlalchemy import select

from conftest import extract_csrf
from event_in.models.events import Event
from event_in.models.registrations import Registration
from lot2_helpers import create_event, verify_user


async def registrations_of(db_session, event_id, user_id) -> list[Registration]:
    """Toutes les inscriptions de cet utilisateur sur cet événement."""
    return list(
        (
            await db_session.execute(
                select(Registration).where(
                    Registration.event_id == event_id, Registration.user_id == user_id
                )
            )
        )
        .scalars()
        .all()
    )


async def api_csrf(client) -> str:
    """Jeton CSRF API (pose le cookie) à renvoyer dans l'en-tête `X-CSRF-Token`."""
    resp = await client.get("/api/v1/auth/csrf")
    assert resp.status_code == 200
    return resp.json()["csrf_token"]


async def api_login(client, email: str) -> None:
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


async def api_login_plain_user(client, email: str) -> None:
    """Connecte un utilisateur simple (root connecté d'abord : le 1er utilisateur = super-admin)."""
    await api_login(client, "root@example.com")
    await api_login(client, email)


async def set_global_role(db_session, email: str, global_role: str) -> None:
    """Ajuste le rôle global d'un utilisateur par son email."""
    from event_in.models.user import User, UserIdentity

    user = (
        await db_session.execute(
            select(User)
            .join(UserIdentity, UserIdentity.user_id == User.id)
            .where(UserIdentity.identifier == email)
        )
    ).scalar_one()
    user.global_role = global_role
    await db_session.commit()


async def test_api_approval_creates_confirmed_registration(client, db_session) -> None:
    """Approbation API v1 : le créateur obtient une `Registration` confirmed à 0 €."""
    await api_login_plain_user(client, "bob@example.com")
    csrf = await api_csrf(client)
    resp = await client.post(
        "/api/v1/events",
        json={"title": "Bourse aux vêtements", "visibility": "private"},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 201, resp.text
    event = resp.json()
    # Avant approbation : aucune inscription pour le créateur.
    assert await registrations_of(db_session, event["id"], event["created_by"]) == []

    await api_login(client, "root@example.com")
    await set_global_role(db_session, "root@example.com", "admin")
    csrf = await api_csrf(client)
    resp = await client.post(
        f"/api/v1/admin/events/{event['id']}/approve",
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 200, resp.text

    regs = await registrations_of(db_session, event["id"], event["created_by"])
    assert len(regs) == 1
    assert regs[0].status == "confirmed"
    assert regs[0].amount_due_cents == 0
    assert regs[0].amount_paid_cents == 0
    assert regs[0].form_answers == {}


async def test_api_approval_is_idempotent(client, db_session) -> None:
    """Double approbation : toujours une seule inscription `confirmed` du créateur."""
    await api_login_plain_user(client, "bob@example.com")
    csrf = await api_csrf(client)
    resp = await client.post(
        "/api/v1/events",
        json={"title": "Atelier vélo", "visibility": "private"},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 201, resp.text
    event = resp.json()

    await api_login(client, "root@example.com")
    await set_global_role(db_session, "root@example.com", "admin")
    csrf = await api_csrf(client)
    for _ in range(2):
        resp = await client.post(
            f"/api/v1/admin/events/{event['id']}/approve",
            headers={"X-CSRF-Token": csrf},
        )
        assert resp.status_code == 200, resp.text

    regs = await registrations_of(db_session, event["id"], event["created_by"])
    assert len(regs) == 1
    assert regs[0].status == "confirmed"
    assert regs[0].amount_due_cents == 0


async def test_api_approval_keeps_existing_registration_untouched(client, db_session) -> None:
    """Inscription existante (payante) : l'approbation ne la duplique ni ne la modifie."""
    await api_login_plain_user(client, "bob@example.com")
    csrf = await api_csrf(client)
    resp = await client.post(
        "/api/v1/events",
        json={"title": "Concert solidaire", "visibility": "private"},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 201, resp.text
    event = resp.json()

    db_session.add(
        Registration(
            event_id=event["id"],
            user_id=event["created_by"],
            status="pending_payment",
            amount_due_cents=1500,
            amount_paid_cents=0,
            form_answers={},
        )
    )
    await db_session.commit()

    await api_login(client, "root@example.com")
    await set_global_role(db_session, "root@example.com", "admin")
    csrf = await api_csrf(client)
    resp = await client.post(
        f"/api/v1/admin/events/{event['id']}/approve",
        headers={
            "X-CSRF-Token": csrf,
        },
    )
    assert resp.status_code == 200, resp.text

    regs = await registrations_of(db_session, event["id"], event["created_by"])
    assert len(regs) == 1
    assert regs[0].status == "pending_payment"
    assert regs[0].amount_due_cents == 1500


async def test_api_direct_published_creation_confirms_creator(client, db_session) -> None:
    """Création directe `published` par un admin (API v1) : créateur inscrit confirmed."""
    await api_login(client, "root@example.com")
    await set_global_role(db_session, "root@example.com", "super-admin")
    csrf = await api_csrf(client)
    resp = await client.post(
        "/api/v1/events",
        json={"title": "Gala de l'association"},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 201, resp.text
    event = resp.json()
    assert event["status"] == "published"

    regs = await registrations_of(db_session, event["id"], event["created_by"])
    assert len(regs) == 1
    assert regs[0].status == "confirmed"
    assert regs[0].amount_due_cents == 0


async def test_html_approval_creates_confirmed_registration(client, db_session) -> None:
    """Parcours HTML : `POST /admin/events/{id}/approve` inscrit le créateur confirmed."""
    bob = await verify_user(client, db_session, "bob@example.com", "user")
    path = await create_event(client, "Thé dansant")
    slug = path.removeprefix("/events/")
    event = (await db_session.execute(select(Event).where(Event.slug == slug))).scalar_one()
    assert event.status == "pending_approval"
    assert await registrations_of(db_session, event.id, bob.id) == []

    await verify_user(client, db_session, "root@example.com", "admin")
    resp = await client.get("/admin/approvals")
    assert resp.status_code == 200
    csrf = extract_csrf(resp.text)
    resp = await client.post(
        f"/admin/events/{event.id}/approve",
        data={"csrf_token": csrf},
        follow_redirects=False,
    )
    assert resp.status_code == 303

    regs = await registrations_of(db_session, event.id, bob.id)
    assert len(regs) == 1
    assert regs[0].status == "confirmed"
    assert regs[0].amount_due_cents == 0


async def test_html_direct_published_creation_confirms_creator(client, db_session) -> None:
    """Création directe `published` par un admin (formulaire HTML) : créateur confirmed."""
    root = await verify_user(client, db_session, "root@example.com", "admin")
    path = await create_event(client, "Forum associatif")
    slug = path.removeprefix("/events/")
    event = (await db_session.execute(select(Event).where(Event.slug == slug))).scalar_one()
    assert event.status == "published"

    regs = await registrations_of(db_session, event.id, root.id)
    assert len(regs) == 1
    assert regs[0].status == "confirmed"
    assert regs[0].amount_due_cents == 0
