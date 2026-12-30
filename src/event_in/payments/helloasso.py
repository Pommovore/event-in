"""Client HTTP de l'API HelloAsso v5 (OAuth2 client_credentials + checkout intents)."""

import logging
import time
from typing import Any

import httpx

from event_in.config import Settings

logger = logging.getLogger(__name__)


class HelloAssoError(Exception):
    """Erreur d'appel à l'API HelloAsso."""


class HelloAssoNotConfigured(HelloAssoError):
    """Identifiants HelloAsso absents de la configuration."""


class HelloAssoClient:
    """Client asynchrone HelloAsso avec cache mémoire du jeton OAuth2."""

    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        if not settings.helloasso_configured:
            raise HelloAssoNotConfigured(
                "HelloAsso non configuré : HELLOASSO_CLIENT_ID, "
                "HELLOASSO_CLIENT_SECRET et HELLOASSO_ORG_SLUG sont requis."
            )
        self._settings = settings
        self._transport = transport
        self._token: str | None = None
        self._token_expires_at: float = 0.0

    async def _client(self) -> httpx.AsyncClient:
        """Client httpx interne (transport injectable pour les tests)."""
        return httpx.AsyncClient(
            base_url=self._settings.helloasso_base_url, transport=self._transport
        )

    async def _get_token(self) -> str:
        """Jeton OAuth2 `client_credentials`, caché jusqu'à expiration proche."""
        if self._token is not None and time.time() < self._token_expires_at - 30:
            return self._token
        async with await self._client() as client:
            response = await client.post(
                "/oauth2/token",
                data={"grant_type": "client_credentials"},
                auth=(self._settings.helloasso_client_id, self._settings.helloasso_client_secret),
            )
        if response.status_code != 200:
            raise HelloAssoError(f"OAuth2 HelloAsso refusé ({response.status_code}).")
        payload = response.json()
        self._token = payload["access_token"]
        self._token_expires_at = time.time() + float(payload.get("expires_in", 300))
        return self._token

    async def _request(self, method: str, path: str, **kwargs: Any) -> dict:
        """Requête API authentifiée ; lève `HelloAssoError` en cas d'échec."""
        token = await self._get_token()
        async with await self._client() as client:
            response = await client.request(
                method, path, headers={"Authorization": f"Bearer {token}"}, **kwargs
            )
        if response.status_code >= 400:
            logger.warning(
                "HelloAsso %s %s -> HTTP %s: %s",
                method,
                path,
                response.status_code,
                response.text[:500],
            )
            raise HelloAssoError(f"HelloAsso {method} {path} : HTTP {response.status_code}.")
        if not response.content:
            return {}
        return response.json()

    @staticmethod
    def _https(url: str) -> str:
        """HelloAsso v5 rejette les URLs `http://` : on force le préfixe `https://`."""
        if url.startswith("http://"):
            return "https://" + url[len("http://") :]
        return url

    async def create_checkout_intent(
        self,
        amount_cents: int,
        *,
        back_url: str,
        error_url: str,
        return_url: str,
        metadata: dict[str, str],
        thread_name: str = "Paiement inscription",
    ) -> dict:
        """Crée une intention de paiement pour `amount_cents` ; retourne la réponse API.

        Payload conforme API v5 : `totalAmount`/`initialAmount` (centimes),
        `itemName`, `containsDonation`, URLs en `https://`. La réponse v5
        (`{"id": ..., "redirectUrl": ...}`) est normalisée en
        `{"checkoutIntentId": ..., "checkoutUrl": ...}` pour les appelants.
        """
        path = f"/v5/organizations/{self._settings.helloasso_org_slug}/checkout-intents"
        data = await self._request(
            "POST",
            path,
            json={
                "totalAmount": amount_cents,
                "initialAmount": amount_cents,
                "itemName": thread_name[:250],
                "containsDonation": False,
                "backUrl": self._https(back_url),
                "errorUrl": self._https(error_url),
                "returnUrl": self._https(return_url),
                "metadata": metadata,
            },
        )
        if "checkoutIntentId" not in data and "id" in data:
            data["checkoutIntentId"] = str(data["id"])
        if "checkoutUrl" not in data and "redirectUrl" in data:
            data["checkoutUrl"] = data["redirectUrl"]
        return data

    async def get_checkout_intent(self, checkout_id: str) -> dict:
        """Récupère une intention de paiement (vérification de secours au retour).

        La réponse v5 réelle est imbriquée :
        `{"id": ..., "order": {"id": ..., "amount": {...}, "payments": [...]}}`
        sans `state`/`paymentDetails`/`amount`/`orderId` à la racine. On remonte
        ces champs à la racine pour que les appelants (payment_status,
        payment_return) fonctionnent sans modification.
        """
        path = (
            f"/v5/organizations/{self._settings.helloasso_org_slug}/checkout-intents/{checkout_id}"
        )
        data = await self._request("GET", path)
        if isinstance(order := data.get("order"), dict):
            payments = order.get("payments")
            if (
                "state" not in data
                and isinstance(payments, list)
                and payments
                and isinstance(payments[0], dict)
                and "state" in payments[0]
            ):
                data["state"] = payments[0]["state"]
            if "paymentDetails" not in data and payments:
                data["paymentDetails"] = payments
            if "amount" not in data and "amount" in order:
                data["amount"] = order["amount"]
            if "orderId" not in data and "id" in order:
                data["orderId"] = order["id"]
        return data
