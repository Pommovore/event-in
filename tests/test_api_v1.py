"""Lot 7 : API JSON `/api/v1/*` (CSRF en-tête, auth, events, admin, concurrence, paiement)."""

import json

import httpx
from sqlalchemy import select

from event_in.models.registrations import Registration
from event_in.models.user import User, UserIdentity
from lot2_helpers import verify_user
from lot3_helpers import VALID_PNG, grant_event_role, make_event

CHECKOUT_ID = "CI-42"


async def api_csrf(client) -> str:
    """Jeton CSRF API (pose le cookie) à renvoyer dans l'en-tête `X-CSRF-Token`."""
    resp = await client.get("/api/v1/auth/csrf")
    assert resp.status_code == 200
    token = resp.json()["csrf_token"]
    assert token
    return token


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


def _mock_transport():
    """Transport httpx factice HelloAsso (OAuth2 + création/lecture d'intention)."""

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/oauth2/token":
            return httpx.Response(200, json={"access_token": "***", "expires_in": 300})
        if path == "/v5/organizations/test-org/checkout-intents" and request.method == "POST":
            body = json.loads(request.content)
            return httpx.Response(
                200,
                json={
                    "checkoutIntentId": CHECKOUT_ID,
                    "checkoutUrl": f"https://sandbox.helloasso.com/checkout/{CHECKOUT_ID}",
                    "state": "Initiated",
                    "amount": {"amount": body["totalAmount"] / 100},
                },
            )
        if path.startswith("/v5/organizations/test-org/checkout-intents/"):
            return httpx.Response(
                200,
                json={
                    "checkoutIntentId": CHECKOUT_ID,
                    "state": "Paid",
                    "amount": {"amount": 15.0},
                    "orderId": 555,
                    "paymentDetails": [{"id": 999}],
                },
            )
        return httpx.Response(404)

    return httpx.MockTransport(handler)


# ------------------------------------------------------------------------ Auth


async def test_csrf_endpoint_sets_cookie_and_returns_token(client) -> None:
    """`GET /api/v1/auth/csrf` pose le cookie et retourne le jeton signé."""
    resp = await client.get("/api/v1/auth/csrf")
    assert resp.status_code == 200
    assert resp.json()["csrf_token"]
    assert "event_in_csrf" in client.cookies


async def test_me_anonymous_returns_null_user(client) -> None:
    """`GET /api/v1/auth/me` répond 200 avec `user: null` pour un anonyme."""
    resp = await client.get("/api/v1/auth/me")
    assert resp.status_code == 200
    assert resp.json() == {"user": None}


async def test_login_without_csrf_header_is_forbidden(client) -> None:
    """Sans en-tête `X-CSRF-Token` (ni champ), la demande de lien JSON est refusée (403)."""
    resp = await client.post(
        "/api/v1/auth/login", json={"channel": "email", "identifier": "x@example.com"}
    )
    assert resp.status_code == 403


async def test_full_auth_flow_json(client) -> None:
    """Demande de lien -> vérification JSON (cookie HttpOnly) -> me -> logout -> me null."""
    user = await api_login(client, "alice@example.com")
    assert user["global_role"] == "super-admin"  # premier utilisateur
    assert "alice@example.com" in {i["identifier"] for i in user["identities"]}

    resp = await client.get("/api/v1/auth/me")
    assert resp.status_code == 200
    assert resp.json()["user"]["id"] == user["id"]

    csrf = await api_csrf(client)
    resp = await client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 200
    assert resp.json() == {"ok": True}

    resp = await client.get("/api/v1/auth/me")
    assert resp.json()["user"] is None


async def test_verify_invalid_token_is_400(client) -> None:
    """Un jeton JSON invalide est refusé (400)."""
    resp = await client.post("/api/v1/auth/verify", json={"token": "inexistant"})
    assert resp.status_code == 400


# --------------------------------------------------------------------- Events


async def test_create_event_requires_csrf(client, db_session) -> None:
    """`POST /api/v1/events` exige l'en-tête CSRF."""
    await api_user(client, db_session, "bob@example.com", "user")
    resp = await client.post("/api/v1/events", json={"title": "Sans CSRF"})
    assert resp.status_code == 403


async def test_create_event_pending_then_approve(client, db_session) -> None:
    """Un `user` crée en `pending_approval` ; l'admin approuve via l'API -> publié."""
    bob = await api_user(client, db_session, "bob@example.com", "user")
    csrf = await api_csrf(client)
    resp = await client.post(
        "/api/v1/events",
        json={"title": "Repas solidaire", "visibility": "public"},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 201, resp.text
    created = resp.json()
    assert created["status"] == "pending_approval"
    assert created["slug"] == "repas-solidaire"

    await api_user(client, db_session, "root@example.com", "super-admin")
    csrf = await api_csrf(client)
    resp = await client.get("/api/v1/admin/approvals")
    assert resp.status_code == 200
    pending = resp.json()["pending"]
    assert [p["event"]["id"] for p in pending] == [created["id"]]
    assert pending[0]["creator_email"] == "bob@example.com"

    resp = await client.post(
        f"/api/v1/admin/events/{created['id']}/approve", headers={"X-CSRF-Token": csrf}
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "published"

    roles = (
        (
            await db_session.execute(
                select(UserIdentity.identifier).where(UserIdentity.user_id == bob.id)
            )
        )
        .scalars()
        .all()
    )
    assert "bob@example.com" in roles


async def test_create_event_by_admin_is_published(client, db_session) -> None:
    """Un admin crée un événement directement publié (201)."""
    await api_user(client, db_session, "root@example.com", "super-admin")
    csrf = await api_csrf(client)
    resp = await client.post(
        "/api/v1/events",
        json={"title": "Concert", "tier_name": "Place", "tier_price_cents": 1500},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 201
    assert resp.json()["status"] == "published"


async def test_list_events_exposes_my_roles(client, db_session) -> None:
    """`GET /api/v1/events` renseigne `my_roles` et `my_registration_status`, vides si anonyme."""
    bob = await api_user(client, db_session, "bob@example.com", "user")
    with_roles = await make_event(db_session, bob.id, "avec-roles")
    await make_event(db_session, bob.id, "sans-roles")
    await grant_event_role(db_session, with_roles.id, bob.id, "crew")
    await grant_event_role(db_session, with_roles.id, bob.id, "volunteer")
    db_session.add(
        Registration(
            event_id=with_roles.id,
            user_id=bob.id,
            status="pending_payment",
            form_answers={},
            amount_due_cents=800,
            amount_paid_cents=0,
        )
    )
    await db_session.commit()

    resp = await client.get("/api/v1/events")
    assert resp.status_code == 200
    by_slug = {e["slug"]: e for e in resp.json()["public_events"]}
    assert sorted(by_slug["avec-roles"]["my_roles"]) == ["crew", "volunteer"]
    assert by_slug["avec-roles"]["my_registration_status"] == "pending_payment"
    assert by_slug["sans-roles"]["my_roles"] == []
    assert by_slug["sans-roles"]["my_registration_status"] is None

    # Anonyme (déconnexion) : la liste reste publique, champs vides partout.
    csrf = await api_csrf(client)
    assert (
        await client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    ).status_code == 200
    resp = await client.get("/api/v1/events")
    assert resp.status_code == 200
    assert all(event["my_roles"] == [] for event in resp.json()["public_events"])
    assert all(event["my_registration_status"] is None for event in resp.json()["public_events"])


async def test_event_detail_json(client, db_session) -> None:
    """Détail JSON : paliers actifs, `form_schema`, thème assaini, inscription nulle si anonyme."""
    from event_in.models.events import EventPricingTier

    root = await verify_user(client, db_session, "root@example.com", "super-admin")
    event = await make_event(
        db_session,
        root.id,
        "detail-json",
        form_schema=[{"key": "nom", "label": "Nom", "type": "text", "required": True}],
        theme_config={"primary_color": "#112233", "evil": "<script>"},
    )
    db_session.add(EventPricingTier(event_id=event.id, name="Plein", price_cents=1000))
    await db_session.commit()

    resp = await client.get("/api/v1/events/detail-json")
    assert resp.status_code == 200
    data = resp.json()
    assert data["event"]["slug"] == "detail-json"
    assert data["event"]["created_by"] == str(root.id)
    assert [t["price_cents"] for t in data["pricing_tiers"]] == [1000]
    assert data["form_schema"][0]["key"] == "nom"
    assert data["theme_config"] == {"primary_color": "#112233"}
    assert data["registration"] is None
    assert data["roles"] == []


async def test_register_json_free_and_validation(client, db_session) -> None:
    """Inscription JSON : réponse requise validée (400 sinon), gratuit -> `confirmed`."""
    root = await verify_user(client, db_session, "root@example.com", "super-admin")
    await make_event(
        db_session,
        root.id,
        "gratuit-json",
        form_schema=[{"key": "nom", "label": "Nom", "type": "text", "required": True}],
    )
    await api_user(client, db_session, "bob@example.com", "user")
    csrf = await api_csrf(client)

    resp = await client.post(
        "/api/v1/events/gratuit-json/register",
        json={"answers": {}},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 400
    assert "obligatoire" in resp.json()["detail"]

    resp = await client.post(
        "/api/v1/events/gratuit-json/register",
        json={"answers": {"nom": "Bob"}},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 200
    registration = resp.json()
    assert registration["status"] == "confirmed"
    assert registration["form_answers"] == {"nom": "Bob"}

    resp = await client.get("/api/v1/events")
    assert [e["slug"] for e in resp.json()["my_events"]] == ["gratuit-json"]


async def test_register_requires_csrf(client, db_session) -> None:
    """`POST /api/v1/events/{slug}/register` exige l'en-tête CSRF."""
    root = await verify_user(client, db_session, "root@example.com", "super-admin")
    await make_event(db_session, root.id, "csrf-register")
    await api_user(client, db_session, "bob@example.com", "user")
    resp = await client.post("/api/v1/events/csrf-register/register", json={"answers": {}})
    assert resp.status_code == 403


# -------------------------------------------------------------------- Paiement


async def test_pay_and_payment_status_json(client, db_session) -> None:
    """`/pay` JSON retourne l'URL de checkout ; le statut de secours confirme l'inscription."""
    from event_in.models.events import EventPricingTier

    root = await verify_user(client, db_session, "root@example.com", "super-admin")
    event = await make_event(db_session, root.id, "pay-json")
    tier = EventPricingTier(event_id=event.id, name="Plein", price_cents=1500)
    db_session.add(tier)
    await db_session.commit()

    await api_user(client, db_session, "bob@example.com", "user")
    csrf = await api_csrf(client)
    resp = await client.post(
        "/api/v1/events/pay-json/register",
        json={"pricing_tier_id": str(tier.id), "answers": {}},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "pending_payment"

    client.app.state.http_transport = _mock_transport()
    resp = await client.post("/api/v1/events/pay-json/pay", headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["checkout_id"] == CHECKOUT_ID
    assert payload["checkout_url"] == f"https://sandbox.helloasso.com/checkout/{CHECKOUT_ID}"
    assert payload["amount_cents"] == 1500

    resp = await client.get(
        "/api/v1/events/pay-json/payment/status", params={"checkout_intent_id": CHECKOUT_ID}
    )
    assert resp.status_code == 200
    status = resp.json()
    assert status["registration_status"] == "confirmed"
    assert status["payment_status"] == "authorized"
    assert status["amount_paid_cents"] == 1500


async def test_payment_status_confirms_v5_nested_intent(client, db_session) -> None:
    """Réponse GET v5 réelle (imbriquée sous `order`) : la vérification de secours confirme.

    Payload exact observé en Sandbox sur `GET .../checkout-intents/332333` :
    ni `state`, ni `paymentDetails`, ni `amount`, ni `orderId` à la racine.
    """
    from event_in.models.events import EventPricingTier

    root = await verify_user(client, db_session, "root@example.com", "super-admin")
    event = await make_event(db_session, root.id, "pay-v5")
    tier = EventPricingTier(event_id=event.id, name="Plein", price_cents=300)
    db_session.add(tier)
    await db_session.commit()

    await api_user(client, db_session, "bob@example.com", "user")
    csrf = await api_csrf(client)
    resp = await client.post(
        "/api/v1/events/pay-v5/register",
        json={"pricing_tier_id": str(tier.id), "answers": {}},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "pending_payment"

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/oauth2/token":
            return httpx.Response(200, json={"access_token": "***", "expires_in": 300})
        if path == "/v5/organizations/test-org/checkout-intents" and request.method == "POST":
            return httpx.Response(
                200,
                json={
                    "id": 332333,
                    "redirectUrl": "https://www.helloasso-sandbox.com/compagnons/checkout?id=332333",
                },
            )
        if path == "/v5/organizations/test-org/checkout-intents/332333":
            return httpx.Response(
                200,
                json={
                    "id": 332333,
                    "order": {
                        "id": 106927,
                        "amount": {"total": 300, "vat": 0, "discount": 0},
                        "payments": [{"id": 79636, "amount": 300, "state": "Authorized"}],
                    },
                },
            )
        return httpx.Response(404)

    client.app.state.http_transport = httpx.MockTransport(handler)
    resp = await client.post("/api/v1/events/pay-v5/pay", headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 200
    assert resp.json()["checkout_id"] == "332333"

    resp = await client.get(
        "/api/v1/events/pay-v5/payment/status", params={"checkout_intent_id": "332333"}
    )
    assert resp.status_code == 200
    status = resp.json()
    assert status["registration_status"] == "confirmed"
    assert status["payment_status"] == "authorized"
    assert status["amount_paid_cents"] == 300


async def test_pay_json_returns_502_when_helloasso_unreachable(client, db_session) -> None:
    """`POST /api/v1/events/{slug}/pay` avec HelloAsso injoignable -> 502 propre (pas de 500)."""
    from event_in.models.events import EventPricingTier

    root = await verify_user(client, db_session, "root@example.com", "super-admin")
    event = await make_event(db_session, root.id, "pay-502")
    tier = EventPricingTier(event_id=event.id, name="Plein", price_cents=1500)
    db_session.add(tier)
    await db_session.commit()

    await api_user(client, db_session, "bob@example.com", "user")
    csrf = await api_csrf(client)
    resp = await client.post(
        "/api/v1/events/pay-502/register",
        json={"pricing_tier_id": str(tier.id), "answers": {}},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 200

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("No address associated with hostname", request=request)

    client.app.state.http_transport = httpx.MockTransport(refuse)
    resp = await client.post("/api/v1/events/pay-502/pay", headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 502
    assert "HelloAsso" in resp.json()["detail"]


async def test_pay_not_configured_is_503(client, db_session) -> None:
    """Sans identifiants HelloAsso, `/pay` répond 503."""
    root = await verify_user(client, db_session, "root@example.com", "super-admin")
    event = await make_event(db_session, root.id, "nopay-json")
    from event_in.models.events import EventPricingTier
    from event_in.models.registrations import Registration

    db_session.add(EventPricingTier(event_id=event.id, name="Plein", price_cents=500))
    bob = await verify_user(client, db_session, "bob@example.com", "user")
    db_session.add(
        Registration(
            event_id=event.id,
            user_id=bob.id,
            status="pending_payment",
            amount_due_cents=500,
        )
    )
    await db_session.commit()
    client.app.state.settings.helloasso_client_id = ""
    csrf = await api_csrf(client)
    resp = await client.post("/api/v1/events/nopay-json/pay", headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 503


# ----------------------------------------------------------------------- Admin


async def test_admin_dashboard_flags(client, db_session) -> None:
    """`GET /api/v1/admin/dashboard` : événements gérés + flags de rôle."""
    root = await api_user(client, db_session, "root@example.com", "super-admin")
    await make_event(db_session, root.id, "dash-json")
    resp = await client.get("/api/v1/admin/dashboard")
    assert resp.status_code == 200
    data = resp.json()
    assert data["is_super_admin"] is True
    assert data["is_admin"] is True
    assert [e["slug"] for e in data["events"]] == ["dash-json"]


async def test_admin_users_patch_rules(client, db_session) -> None:
    """PATCH utilisateurs : renommage OK, promotion par un `admin` refusée (403),
    rétrogradation du dernier `super-admin` refusée (400)."""
    root = await api_user(client, db_session, "root@example.com", "super-admin")
    bob = await api_user(client, db_session, "bob@example.com", "user")

    # Le client est connecté en tant que bob ; on se reconnecte en root pour éditer.
    await api_login(client, "root@example.com")
    csrf = await api_csrf(client)
    resp = await client.patch(
        f"/api/v1/admin/users/{bob.id}",
        json={"display_name": "Bob Le Bricoleur"},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 200
    assert resp.json()["display_name"] == "Bob Le Bricoleur"
    assert resp.json()["email"] == "bob@example.com"

    # Promotion refusée pour un simple `admin` : bob devient admin puis tente de se promouvoir.
    bob_row = await db_session.get(User, bob.id)
    bob_row.global_role = "admin"
    await db_session.commit()
    await api_login(client, "bob@example.com")
    csrf = await api_csrf(client)
    resp = await client.patch(
        f"/api/v1/admin/users/{bob.id}",
        json={"global_role": "super-admin"},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 403

    # Dernier super-admin actif : rétrogradation refusée (400).
    await api_login(client, "root@example.com")
    csrf = await api_csrf(client)
    resp = await client.patch(
        f"/api/v1/admin/users/{root.id}",
        json={"global_role": "user"},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 400


async def test_optimistic_concurrency_on_event_patch(client, db_session) -> None:
    """`PATCH /api/v1/admin/events/{id}` : `expected_updated_at` obsolète -> 409 Conflict."""
    root = await api_user(client, db_session, "root@example.com", "super-admin")
    event = await make_event(db_session, root.id, "concurrence")
    csrf = await api_csrf(client)

    resp = await client.get(f"/api/v1/admin/events/{event.id}")
    assert resp.status_code == 200
    fresh = resp.json()["event"]["updated_at"]

    # Première édition avec l'horodatage frais : acceptée, `updated_at` change.
    resp = await client.patch(
        f"/api/v1/admin/events/{event.id}",
        json={"title": "Titre v2", "expected_updated_at": fresh},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 200
    assert resp.json()["title"] == "Titre v2"
    assert resp.json()["updated_at"] != fresh

    # Seconde édition avec l'horodatage périmé : 409 Conflict.
    resp = await client.patch(
        f"/api/v1/admin/events/{event.id}",
        json={"title": "Titre v3", "expected_updated_at": fresh},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 409

    # Sans `expected_updated_at`, l'édition passe toujours.
    resp = await client.patch(
        f"/api/v1/admin/events/{event.id}",
        json={"title": "Titre sans verrou"},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 200


async def test_editor_tiers_form_schema_theme(client, db_session) -> None:
    """Éditeur JSON : paliers (POST/PATCH), `form-schema` (PUT), thème (multipart + en-tête)."""
    root = await api_user(client, db_session, "root@example.com", "super-admin")
    event = await make_event(db_session, root.id, "editeur")
    csrf = await api_csrf(client)
    headers = {"X-CSRF-Token": csrf}

    resp = await client.post(
        f"/api/v1/admin/events/{event.id}/tiers",
        json={"name": "Tardif", "price_cents": 2000, "sort_order": 1},
        headers=headers,
    )
    assert resp.status_code == 201
    tier_id = resp.json()["id"]

    resp = await client.patch(
        f"/api/v1/admin/events/{event.id}/tiers/{tier_id}",
        json={"price_cents": 2500, "is_active": False},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["price_cents"] == 2500
    assert resp.json()["is_active"] is False

    resp = await client.put(
        f"/api/v1/admin/events/{event.id}/form-schema",
        json={"fields": [{"key": "regime", "label": "Régime", "type": "select", "options": ["V"]}]},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["fields"][0]["key"] == "regime"

    resp = await client.put(
        f"/api/v1/admin/events/{event.id}/form-schema",
        json={"fields": [{"key": "X", "label": "Invalide", "type": "unknown"}]},
        headers=headers,
    )
    assert resp.status_code in (400, 422)

    resp = await client.post(
        f"/api/v1/admin/events/{event.id}/theme",
        data={"primary_color": "#FF00AA"},
        files={"icon": ("icon.png", VALID_PNG, "image/png")},
        headers=headers,
    )
    assert resp.status_code == 200
    theme = resp.json()
    assert theme["primary_color"] == "#ff00aa"
    assert theme["logo_filename"]

    detail = await client.get(f"/api/v1/admin/events/{event.id}")
    assert detail.json()["theme_config"]["primary_color"] == "#ff00aa"


async def test_participants_invite_roles_export(client, db_session) -> None:
    """Participants : invitation JSON, décision, règle co-`event-admin`, export CSV."""
    root = await api_user(client, db_session, "root@example.com", "super-admin")
    event = await make_event(db_session, root.id, "participants")
    csrf = await api_csrf(client)
    headers = {"X-CSRF-Token": csrf}

    resp = await client.post(
        f"/api/v1/admin/events/{event.id}/invite",
        json={"email": "carol@example.com", "roles": ["attendee"], "amount_cents": 800},
        headers=headers,
    )
    assert resp.status_code == 200
    invite = resp.json()
    assert invite["is_new_user"] is True
    assert invite["registration_status"] == "invited"
    assert len(client.recorder.sends) >= 1  # lien magique envoyé au pré-invité

    resp = await client.get(f"/api/v1/admin/events/{event.id}/registrations")
    assert resp.status_code == 200
    rows = resp.json()["registrations"]
    assert len(rows) == 1
    assert rows[0]["email"] == "carol@example.com"
    assert rows[0]["roles"] == ["invited-attendee"]
    assert rows[0]["amount_due_cents"] == 800
    reg_id, carol_id = rows[0]["id"], rows[0]["user_id"]

    # Règle stricte : pas co-event-admin sans inscription confirmée.
    resp = await client.post(
        f"/api/v1/admin/events/{event.id}/roles",
        json={"target_user_id": carol_id, "role": "event-admin", "action": "add"},
        headers=headers,
    )
    assert resp.status_code == 400

    resp = await client.post(
        f"/api/v1/admin/events/{event.id}/registrations/{reg_id}/decision",
        json={"decision": "confirmed"},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "confirmed"

    resp = await client.post(
        f"/api/v1/admin/events/{event.id}/roles",
        json={"target_user_id": carol_id, "role": "event-admin", "action": "add"},
        headers=headers,
    )
    assert resp.status_code == 200

    resp = await client.get(f"/api/v1/admin/events/{event.id}/export.csv")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/csv")
    assert "inscrits-participants.csv" in resp.headers["content-disposition"]
    body = resp.content.decode("utf-8-sig")
    assert "carol@example.com" in body
    assert "statut_inscription" in body


async def test_admin_routes_require_roles(client, db_session) -> None:
    """Cloisonnement : un `user` simple est refusé (403) des routes admin JSON."""
    await api_user(client, db_session, "bob@example.com", "user")
    assert (await client.get("/api/v1/admin/dashboard")).status_code == 403
    assert (await client.get("/api/v1/admin/users")).status_code == 403
    assert (await client.get("/api/v1/admin/approvals")).status_code == 403


async def test_event_admin_scope_is_strict(client, db_session) -> None:
    """Un `event-admin` d'un événement n'a pas accès à l'éditeur d'un autre (403)."""
    root = await verify_user(client, db_session, "root@example.com", "super-admin")
    mine = await make_event(db_session, root.id, "mon-evenement")
    other = await make_event(db_session, root.id, "autre-evenement")
    alice = await api_user(client, db_session, "alice@example.com", "user")
    await grant_event_role(db_session, mine.id, alice.id, "event-admin")

    assert (await client.get(f"/api/v1/admin/events/{mine.id}")).status_code == 200
    assert (await client.get(f"/api/v1/admin/events/{other.id}")).status_code == 403
