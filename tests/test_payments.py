"""Lot 5 : intégration HelloAsso (OAuth2, checkout, webhook idempotent, auto-validation)."""

import hashlib
import hmac
import json

import httpx
from sqlalchemy import select

from conftest import extract_csrf
from event_in.config import Settings
from event_in.models.events import EventPricingTier, EventUserRole
from event_in.models.payments import Payment
from event_in.models.registrations import Registration
from lot2_helpers import verify_user
from lot3_helpers import make_event

CHECKOUT_ID = "CI-42"


def _mock_transport(calls):
    """Transport httpx factice : OAuth2 + création/lecture de checkout intents."""

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/oauth2/token":
            calls.append(("oauth", None))
            return httpx.Response(200, json={"access_token": "***", "expires_in": 300})
        if path == "/v5/organizations/test-org/checkout-intents" and request.method == "POST":
            body = json.loads(request.content)
            calls.append(("create", body))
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
            calls.append(("get", path))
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


async def _setup_pending_payment(client, db_session):
    """Événement + palier 15 € + bob inscrit en `pending_payment`."""
    root = await verify_user(client, db_session, "root@example.com", "super-admin")
    event = await make_event(db_session, root.id, "pay-event")
    tier = EventPricingTier(event_id=event.id, name="Plein", price_cents=1500)
    db_session.add(tier)
    await db_session.commit()
    bob = await verify_user(client, db_session, "bob@example.com", "user")

    csrf = extract_csrf((await client.get("/events/pay-event")).text)
    resp = await client.post(
        "/events/pay-event/register",
        data={"csrf_token": csrf, "pricing_tier_id": str(tier.id)},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    registration = (
        await db_session.execute(
            select(Registration).where(
                Registration.event_id == event.id, Registration.user_id == bob.id
            )
        )
    ).scalar_one()
    assert registration.status == "pending_payment"
    return event, bob, registration


async def _pay(client):
    csrf = extract_csrf((await client.get("/events/pay-event")).text)
    return await client.post(
        "/events/pay-event/pay", data={"csrf_token": csrf}, follow_redirects=False
    )


async def _webhook(client, payload, signature=None, headers=None):
    body = json.dumps(payload).encode()
    all_headers = {"content-type": "application/json"}
    if signature:
        all_headers["X-HelloAsso-Signature"] = signature
    if headers:
        all_headers.update(headers)
    return await client.post("/webhooks/helloasso", content=body, headers=all_headers)


def _payment_payload(payment_id, amount_eur, state="Authorized"):
    return {
        "type": "Payment",
        "id": payment_id,
        "checkoutIntentId": CHECKOUT_ID,
        "state": state,
        "amount": {"amount": amount_eur},
        "orderId": 555,
    }


async def _get_registration(db_session, registration):
    await db_session.refresh(registration)
    return registration


async def test_pay_creates_payment_and_redirects(client, db_session) -> None:
    """OAuth2 + Checkout Intent -> 303 vers HelloAsso + `Payment(initiated)` en base."""
    await _setup_pending_payment(client, db_session)
    calls: list = []
    client.app.state.http_transport = _mock_transport(calls)

    resp = await _pay(client)
    assert resp.status_code == 303
    assert resp.headers["location"] == f"https://sandbox.helloasso.com/checkout/{CHECKOUT_ID}"

    kinds = [kind for kind, _ in calls]
    assert kinds == ["oauth", "create"]
    create_body = next(body for kind, body in calls if kind == "create")
    # Payload API v5 : montants en centimes, itemName, containsDonation, URLs https.
    assert create_body["totalAmount"] == 1500
    assert create_body["initialAmount"] == 1500
    assert create_body["itemName"]
    assert create_body["containsDonation"] is False
    for key in ("backUrl", "errorUrl", "returnUrl"):
        assert create_body[key].startswith("https://")
    assert "amount" not in create_body
    assert "threadName" not in create_body
    assert "externalReferences" not in create_body
    assert create_body["metadata"]["event_id"]

    payment = (await db_session.execute(select(Payment))).scalar_one()
    assert payment.status == "initiated"
    assert payment.amount_cents == 1500
    assert payment.helloasso_checkout_id == CHECKOUT_ID


def test_helloasso_sandbox_base_url_is_official() -> None:
    """Sandbox officiel : `api.helloasso-sandbox.com` (l'autre n'existe pas en DNS)."""
    assert (
        Settings(_env_file=None, helloasso_env="sandbox").helloasso_base_url
        == "https://api.helloasso-sandbox.com"
    )
    assert (
        Settings(_env_file=None, helloasso_env="production").helloasso_base_url
        == "https://api.helloasso.com"
    )


async def test_pay_returns_502_when_helloasso_unreachable(client, db_session) -> None:
    """HelloAsso injoignable (DNS/connexion) -> 502 propre et message clair, pas de 500."""
    await _setup_pending_payment(client, db_session)

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("No address associated with hostname", request=request)

    client.app.state.http_transport = httpx.MockTransport(refuse)
    resp = await _pay(client)
    assert resp.status_code == 502
    assert "HelloAsso" in resp.text


async def test_pay_unconfigured_returns_503(client, db_session) -> None:
    """Sans identifiants HelloAsso, `/pay` répond 503 avec un message clair."""
    await _setup_pending_payment(client, db_session)
    client.app.state.settings.helloasso_client_id = ""
    resp = await _pay(client)
    assert resp.status_code == 503


async def test_webhook_authorized_autovalidates(client, db_session) -> None:
    """Webhook `Payment Authorized` -> payé 1500 -> `confirmed` + rôle `attendee`."""
    event, bob, registration = await _setup_pending_payment(client, db_session)
    client.app.state.http_transport = _mock_transport([])
    assert (await _pay(client)).status_code == 303

    resp = await _webhook(client, _payment_payload(777, 15.0))
    assert resp.status_code == 200
    assert resp.json() == {"result": "processed"}

    await _get_registration(db_session, registration)
    assert registration.amount_paid_cents == 1500
    assert registration.status == "confirmed"
    roles = (
        (
            await db_session.execute(
                select(EventUserRole.role).where(EventUserRole.user_id == bob.id)
            )
        )
        .scalars()
        .all()
    )
    assert roles == ["attendee"]
    payment = (await db_session.execute(select(Payment))).scalar_one()
    assert payment.status == "authorized"
    assert payment.helloasso_payment_id == "777"
    assert payment.helloasso_order_id == "555"


async def test_webhook_partial_then_complete(client, db_session) -> None:
    """Paiements partiels 500 + 1000 sur 1500 : confirmation seulement au solde."""
    _, _, registration = await _setup_pending_payment(client, db_session)
    client.app.state.http_transport = _mock_transport([])
    await _pay(client)

    await _webhook(client, _payment_payload(101, 5.0))
    await _get_registration(db_session, registration)
    assert registration.amount_paid_cents == 500
    assert registration.status == "pending_payment"

    await _webhook(client, _payment_payload(102, 10.0))
    await _get_registration(db_session, registration)
    assert registration.amount_paid_cents == 1500
    assert registration.status == "confirmed"


async def test_webhook_idempotent(client, db_session) -> None:
    """Un doublon de webhook ne recompte pas le paiement."""
    _, _, registration = await _setup_pending_payment(client, db_session)
    client.app.state.http_transport = _mock_transport([])
    await _pay(client)

    assert (await _webhook(client, _payment_payload(201, 15.0))).json()["result"] == "processed"
    resp = await _webhook(client, _payment_payload(201, 15.0))
    assert resp.json()["result"] == "duplicate"
    await _get_registration(db_session, registration)
    assert registration.amount_paid_cents == 1500


async def test_webhook_does_not_confirm_rejected(client, db_session) -> None:
    """Une inscription `rejected` n'est jamais auto-confirmée, même soldée."""
    _, _, registration = await _setup_pending_payment(client, db_session)
    client.app.state.http_transport = _mock_transport([])
    await _pay(client)
    registration.status = "rejected"
    await db_session.commit()

    await _webhook(client, _payment_payload(301, 15.0))
    await _get_registration(db_session, registration)
    assert registration.amount_paid_cents == 1500
    assert registration.status == "rejected"


async def test_webhook_signature_enforced(client, db_session) -> None:
    """Avec secret configuré : signature absente/invalide -> 401, valide -> 200."""
    _, _, registration = await _setup_pending_payment(client, db_session)
    client.app.state.http_transport = _mock_transport([])
    await _pay(client)
    client.app.state.settings.helloasso_webhook_secret = "whsec-test"

    payload = _payment_payload(401, 15.0)
    assert (await _webhook(client, payload)).status_code == 401

    body = json.dumps(payload).encode()
    good = hmac.new(b"whsec-test", body, hashlib.sha256).hexdigest()
    resp = await _webhook(client, payload, signature=good)
    assert resp.status_code == 200
    await _get_registration(db_session, registration)
    assert registration.status == "confirmed"


async def test_payment_return_fallback(client, db_session) -> None:
    """`/payment/return` avec `checkoutIntentId` : vérification de secours via l'API."""
    _, _, registration = await _setup_pending_payment(client, db_session)
    calls: list = []
    client.app.state.http_transport = _mock_transport(calls)
    await _pay(client)

    resp = await client.get(f"/events/pay-event/payment/return?checkoutIntentId={CHECKOUT_ID}")
    assert resp.status_code == 200
    assert ("get", f"/v5/organizations/test-org/checkout-intents/{CHECKOUT_ID}") in calls
    await _get_registration(db_session, registration)
    assert registration.amount_paid_cents == 1500
    assert registration.status == "confirmed"
    assert "Payé : 15.00" in resp.text


async def test_webhook_official_v5_envelope(client, db_session) -> None:
    """Format officiel v5 : `eventType` + `data` (+ `order.checkoutIntentId`, centimes)."""
    _, bob, registration = await _setup_pending_payment(client, db_session)
    client.app.state.http_transport = _mock_transport([])
    await _pay(client)

    payload = {
        "eventType": "Payment",
        "data": {
            "id": 999001,
            "amount": 1500,
            "state": "Authorized",
            "order": {"id": 888001, "checkoutIntentId": CHECKOUT_ID},
        },
        "metadata": {"registration_id": str(registration.id)},
    }
    resp = await _webhook(client, payload)
    assert resp.status_code == 200
    assert resp.json() == {"result": "processed"}

    await _get_registration(db_session, registration)
    assert registration.amount_paid_cents == 1500
    assert registration.status == "confirmed"
    roles = (
        (
            await db_session.execute(
                select(EventUserRole.role).where(EventUserRole.user_id == bob.id)
            )
        )
        .scalars()
        .all()
    )
    assert roles == ["attendee"]
    payment = (
        await db_session.execute(select(Payment).where(Payment.helloasso_payment_id == "999001"))
    ).scalar_one()
    assert payment.helloasso_order_id == "888001"
    assert payment.helloasso_checkout_id == CHECKOUT_ID


async def test_webhook_official_v5_metadata_registration_fallback(client, db_session) -> None:
    """Enveloppe v5 avec `checkoutIntentId` inconnu : résolution par `metadata.registration_id`."""
    _, _, registration = await _setup_pending_payment(client, db_session)
    client.app.state.http_transport = _mock_transport([])
    await _pay(client)

    payload = {
        "eventType": "Payment",
        "data": {
            "id": 999002,
            "amount": 1500,
            "state": "Authorized",
            "order": {"id": 888002, "checkoutIntentId": "CI-QA-UNKNOWN"},
        },
        "metadata": {"registration_id": str(registration.id)},
    }
    resp = await _webhook(client, payload)
    assert resp.status_code == 200
    assert resp.json() == {"result": "processed"}

    await _get_registration(db_session, registration)
    assert registration.amount_paid_cents == 1500
    assert registration.status == "confirmed"
