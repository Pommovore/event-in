"""Client HelloAsso v5 : payload de création et normalisation de la réponse."""

import json
import logging

import httpx
import pytest

from event_in.config import Settings
from event_in.payments.helloasso import HelloAssoClient, HelloAssoError
from event_in.services.payments import amount_to_cents


def _settings() -> Settings:
    return Settings(
        _env_file=None,
        helloasso_client_id="test-client-id",
        helloasso_client_secret="test-client-secret",
        helloasso_org_slug="test-org",
    )


def _transport(calls: list, create_response: dict) -> httpx.MockTransport:
    """Transport factice : OAuth2 + création de checkout intent (réponse paramétrée)."""

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/oauth2/token":
            return httpx.Response(200, json={"access_token": "***", "expires_in": 300})
        if path == "/v5/organizations/test-org/checkout-intents" and request.method == "POST":
            calls.append(json.loads(request.content))
            return httpx.Response(200, json=create_response)
        return httpx.Response(404)

    return httpx.MockTransport(handler)


async def _create(client: HelloAssoClient, **overrides) -> dict:
    kwargs = {
        "back_url": "http://localhost:8000/events/x/payment/back",
        "error_url": "http://localhost:8000/events/x/payment/error",
        "return_url": "http://localhost:8000/events/x/payment/return",
        "metadata": {"registration_id": "reg-1"},
    }
    kwargs.update(overrides)
    return await client.create_checkout_intent(1500, **kwargs)


async def test_create_checkout_intent_sends_v5_payload() -> None:
    """Payload v5 exact : totalAmount/initialAmount/itemName/containsDonation, URLs https."""
    calls: list = []
    client = HelloAssoClient(_settings(), transport=_transport(calls, {"id": 1}))
    await _create(client, thread_name="Inscription Event")

    assert len(calls) == 1
    body = calls[0]
    assert body["totalAmount"] == 1500
    assert body["initialAmount"] == 1500
    assert body["itemName"] == "Inscription Event"
    assert body["containsDonation"] is False
    assert body["backUrl"] == "https://localhost:8000/events/x/payment/back"
    assert body["errorUrl"] == "https://localhost:8000/events/x/payment/error"
    assert body["returnUrl"] == "https://localhost:8000/events/x/payment/return"
    assert body["metadata"] == {"registration_id": "reg-1"}
    # Les champs de l'ancien payload ne doivent plus être envoyés.
    assert "amount" not in body
    assert "threadName" not in body
    assert "externalReferences" not in body


async def test_create_checkout_intent_truncates_item_name() -> None:
    """`itemName` est tronqué à 250 caractères (limite API v5)."""
    calls: list = []
    client = HelloAssoClient(_settings(), transport=_transport(calls, {"id": 1}))
    await _create(client, thread_name="x" * 400)
    assert calls[0]["itemName"] == "x" * 250


async def test_create_checkout_intent_keeps_https_urls() -> None:
    """Les URLs déjà en `https://` sont laissées telles quelles."""
    calls: list = []
    client = HelloAssoClient(_settings(), transport=_transport(calls, {"id": 1}))
    await _create(
        client,
        back_url="https://example.org/back",
        error_url="https://example.org/error",
        return_url="https://example.org/return",
    )
    assert calls[0]["backUrl"] == "https://example.org/back"
    assert calls[0]["errorUrl"] == "https://example.org/error"
    assert calls[0]["returnUrl"] == "https://example.org/return"


async def test_create_checkout_intent_normalizes_v5_response() -> None:
    """Réponse v5 réelle `{"id": 332325, "redirectUrl": ...}` -> checkoutIntentId/checkoutUrl."""
    client = HelloAssoClient(
        _settings(),
        transport=_transport(
            [],
            {
                "id": 332325,
                "redirectUrl": "https://www.helloasso-sandbox.com/compagnons/checkout?id=332325",
                "state": "Initiated",
            },
        ),
    )
    data = await _create(client)
    assert data["checkoutIntentId"] == "332325"
    assert data["checkoutUrl"] == "https://www.helloasso-sandbox.com/compagnons/checkout?id=332325"
    assert data["state"] == "Initiated"


async def test_create_checkout_intent_keeps_legacy_response() -> None:
    """Une réponse déjà au format `checkoutIntentId`/`checkoutUrl` est inchangée."""
    client = HelloAssoClient(
        _settings(),
        transport=_transport(
            [],
            {"checkoutIntentId": "CI-7", "checkoutUrl": "https://x.test/checkout/CI-7"},
        ),
    )
    data = await _create(client)
    assert data["checkoutIntentId"] == "CI-7"
    assert data["checkoutUrl"] == "https://x.test/checkout/CI-7"


# ---------------------------------------------------------------- Lecture (GET)

V5_GET_INTENT = {
    "id": 332333,
    "order": {
        "id": 106927,
        "amount": {"total": 300, "vat": 0, "discount": 0},
        "payments": [{"id": 79636, "amount": 300, "state": "Authorized"}],
    },
}


def _get_transport(response: dict) -> httpx.MockTransport:
    """Transport factice : OAuth2 + GET d'une intention (réponse paramétrée)."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/oauth2/token":
            return httpx.Response(200, json={"access_token": "***", "expires_in": 300})
        if request.url.path == "/v5/organizations/test-org/checkout-intents/332333":
            return httpx.Response(200, json=response)
        return httpx.Response(404)

    return httpx.MockTransport(handler)


async def test_get_checkout_intent_normalizes_v5_nested_order() -> None:
    """Réponse v5 réelle imbriquée : state/paymentDetails/amount/orderId remontés à la racine."""
    client = HelloAssoClient(_settings(), transport=_get_transport(V5_GET_INTENT))
    data = await client.get_checkout_intent("332333")

    assert data["id"] == 332333
    assert data["state"] == "Authorized"
    assert data["paymentDetails"] == [{"id": 79636, "amount": 300, "state": "Authorized"}]
    assert data["amount"] == {"total": 300, "vat": 0, "discount": 0}
    assert data["orderId"] == 106927


async def test_get_checkout_intent_keeps_flat_response() -> None:
    """Une réponse déjà plate (avec `state` à la racine, sans `order`) est inchangée."""
    flat = {
        "id": 1,
        "state": "Paid",
        "amount": {"amount": 15.0},
        "orderId": 555,
        "paymentDetails": [{"id": 999}],
    }
    client = HelloAssoClient(_settings(), transport=_get_transport(flat))
    data = await client.get_checkout_intent("332333")
    assert data == flat


async def test_get_checkout_intent_does_not_overwrite_existing_state() -> None:
    """Un `state` déjà présent à la racine n'est jamais écrasé par celui du paiement."""
    response = {
        "id": 332333,
        "state": "Paid",
        "order": {
            "id": 1,
            "amount": {"total": 300},
            "payments": [{"id": 7, "state": "Authorized"}],
        },
    }
    client = HelloAssoClient(_settings(), transport=_get_transport(response))
    data = await client.get_checkout_intent("332333")
    assert data["state"] == "Paid"
    assert data["orderId"] == 1


async def test_get_checkout_intent_order_without_payments() -> None:
    """Un `order` sans `payments` ne lève rien : pas de `state`/`paymentDetails` inventés."""
    response = {"id": 332333, "order": {"id": 42, "amount": {"total": 300}}}
    client = HelloAssoClient(_settings(), transport=_get_transport(response))
    data = await client.get_checkout_intent("332333")
    assert "state" not in data
    assert "paymentDetails" not in data
    assert data["amount"] == {"total": 300}
    assert data["orderId"] == 42


def test_amount_to_cents_v5_envelopes() -> None:
    """`amount_to_cents` accepte l'entier v5, l'enveloppe `order.amount.total` et le plat euros."""
    assert amount_to_cents({"amount": 1500}) == 1500
    assert amount_to_cents({"amount": {"total": 300, "vat": 0, "discount": 0}}) == 300
    assert amount_to_cents({"amount": {"amount": 15.0}}) == 1500
    assert amount_to_cents({}) == 0


async def test_request_logs_warning_on_http_error(caplog) -> None:
    """Une réponse 4xx est journalisée (corps tronqué) avant `HelloAssoError`."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/oauth2/token":
            return httpx.Response(200, json={"access_token": "***", "expires_in": 300})
        return httpx.Response(
            400,
            json={"errors": {"itemName": ["The ItemName field is required."]}},
        )

    client = HelloAssoClient(_settings(), transport=httpx.MockTransport(handler))
    with (
        caplog.at_level(logging.WARNING, logger="event_in.payments.helloasso"),
        pytest.raises(HelloAssoError),
    ):
        await _create(client)
    assert "HTTP 400" in caplog.text
    assert "The ItemName field is required." in caplog.text
