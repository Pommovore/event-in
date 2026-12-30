"""Client HelloAsso v5 : payload de création et normalisation de la réponse."""

import json
import logging

import httpx
import pytest

from event_in.config import Settings
from event_in.payments.helloasso import HelloAssoClient, HelloAssoError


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
