"""Routes de paiement HelloAsso : initiation, pages de retour et webhook S2S."""

import json
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from event_in.dependencies import get_session, require_user
from event_in.models.events import Event
from event_in.models.payments import Payment
from event_in.models.registrations import Registration
from event_in.models.user import User
from event_in.payments.helloasso import HelloAssoClient, HelloAssoError, HelloAssoNotConfigured
from event_in.security import CSRF_COOKIE_NAME, validate_csrf
from event_in.services import events as events_service
from event_in.services import payments as payments_service

router = APIRouter(tags=["payments"])
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent.parent / "templates"))


def _build_client(request: Request) -> HelloAssoClient:
    """Client HelloAsso de la requête ; 503 si l'intégration n'est pas configurée."""
    try:
        return HelloAssoClient(
            request.app.state.settings,
            transport=getattr(request.app.state, "http_transport", None),
        )
    except HelloAssoNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def _helloasso_unavailable(exc: Exception) -> HTTPException:
    """502 propre quand l'API HelloAsso est injoignable ou en erreur (plutôt qu'un 500).

    L'appelant chaîne la cause : `raise _helloasso_unavailable(exc) from exc`.
    """
    return HTTPException(
        status_code=502,
        detail=(
            "Le service de paiement HelloAsso est momentanément indisponible. "
            "Réessayez dans quelques instants."
        ),
    )


async def _payable_context(
    session: AsyncSession, request: Request, slug: str, user: User
) -> tuple[Event, Registration, int]:
    """Charge (événement, inscription payable, reste dû) ; 404/400 sinon."""
    event = (await session.execute(select(Event).where(Event.slug == slug))).scalar_one_or_none()
    if event is None or not await events_service.can_view_event(session, user, event):
        raise HTTPException(status_code=404, detail="Événement introuvable.")
    registration = await session.execute(
        select(Registration).where(
            Registration.event_id == event.id, Registration.user_id == user.id
        )
    )
    registration = registration.scalar_one_or_none()
    if registration is None:
        raise HTTPException(status_code=400, detail="Inscription requise avant paiement.")
    if registration.status not in ("pending_payment", "invited"):
        raise HTTPException(status_code=400, detail="Cette inscription n'attend pas de paiement.")
    remaining = registration.amount_due_cents - registration.amount_paid_cents
    if remaining <= 0:
        raise HTTPException(status_code=400, detail="Solde déjà réglé.")
    return event, registration, remaining


@router.post("/events/{slug}/pay")
async def pay(
    request: Request,
    slug: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_user),
    csrf_token: str = Form(""),
) -> RedirectResponse:
    """Crée l'intention HelloAsso du reste dû et redirige vers la page de paiement."""
    settings = request.app.state.settings
    if not validate_csrf(
        settings.app_secret_key, request.cookies.get(CSRF_COOKIE_NAME), csrf_token
    ):
        raise HTTPException(status_code=403, detail="Jeton CSRF invalide.")

    event, registration, remaining = await _payable_context(session, request, slug, user)
    client = _build_client(request)

    base = settings.app_base_url.rstrip("/")
    try:
        intent = await client.create_checkout_intent(
            remaining,
            back_url=f"{base}/events/{event.slug}/payment/back",
            error_url=f"{base}/events/{event.slug}/payment/error",
            return_url=f"{base}/events/{event.slug}/payment/return",
            metadata={
                "registration_id": str(registration.id),
                "event_id": str(event.id),
                "user_id": str(user.id),
            },
            thread_name=f"Inscription — {event.title}",
        )
    except (HelloAssoError, httpx.HTTPError) as exc:
        raise _helloasso_unavailable(exc) from exc

    payment = Payment(
        registration_id=registration.id,
        provider="helloasso",
        helloasso_checkout_id=str(intent.get("checkoutIntentId", "")),
        amount_cents=remaining,
        status="initiated",
        raw_payload=intent,
    )
    session.add(payment)
    await session.commit()

    checkout_url = intent.get("checkoutUrl")
    if not checkout_url:
        raise HTTPException(status_code=502, detail="Réponse HelloAsso sans checkoutUrl.")
    return RedirectResponse(url=checkout_url, status_code=303)


@router.get("/events/{slug}/payment/return", response_class=HTMLResponse)
async def payment_return(
    request: Request,
    slug: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_user),
    checkoutIntentId: str = "",
) -> HTMLResponse:
    """Page de retour : vérification de secours via `get_checkout_intent` si besoin."""
    settings = request.app.state.settings
    event = (await session.execute(select(Event).where(Event.slug == slug))).scalar_one_or_none()
    if event is None or not await events_service.can_view_event(session, user, event):
        raise HTTPException(status_code=404, detail="Événement introuvable.")

    message = "Votre paiement est enregistré ; le statut sera confirmé par HelloAsso."
    if checkoutIntentId and settings.helloasso_configured:
        try:
            intent = await _build_client(request).get_checkout_intent(checkoutIntentId)
        except (HelloAssoError, httpx.HTTPError) as exc:
            raise _helloasso_unavailable(exc) from exc
        state = str(intent.get("state", ""))
        if state in ("Paid", "Authorized"):
            payment = await payments_service.find_payment_by_checkout(session, checkoutIntentId)
            if payment is not None and payment.status == "initiated":
                details = intent.get("paymentDetails") or []
                first_payment_id = None
                if details and isinstance(details[0], dict):
                    first_payment_id = details[0].get("id")
                payload = {
                    "id": first_payment_id or f"intent-{checkoutIntentId}",
                    "checkoutIntentId": checkoutIntentId,
                    "state": "Authorized",
                    "amount": intent.get("amount", {}),
                    "orderId": intent.get("orderId"),
                }
                await payments_service.process_payment_notification(session, payload)
                message = "Paiement confirmé à la vérification de retour."
        elif state in ("Refused", "Cancelled"):
            message = "Le paiement a été refusé ou annulé."

    registration = (
        await session.execute(
            select(Registration).where(
                Registration.event_id == event.id, Registration.user_id == user.id
            )
        )
    ).scalar_one_or_none()

    return templates.TemplateResponse(
        request,
        "payments/return.html",
        {
            "app_name": settings.app_name,
            "event": event,
            "registration": registration,
            "message": message,
        },
    )


@router.get("/events/{slug}/payment/back", response_class=HTMLResponse)
async def payment_back(request: Request, slug: str) -> HTMLResponse:
    """Page `backUrl` HelloAsso (retour intermédiaire)."""
    return templates.TemplateResponse(
        request,
        "payments/back.html",
        {"app_name": request.app.state.settings.app_name, "slug": slug},
    )


@router.get("/events/{slug}/payment/error", response_class=HTMLResponse)
async def payment_error(request: Request, slug: str) -> HTMLResponse:
    """Page `errorUrl` HelloAsso (échec de paiement)."""
    return templates.TemplateResponse(
        request,
        "payments/error.html",
        {"app_name": request.app.state.settings.app_name, "slug": slug},
    )


@router.post("/webhooks/helloasso")
async def helloasso_webhook(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Webhook S2S HelloAsso (`Order` / `Payment`), protégé par HMAC, idempotent."""
    settings = request.app.state.settings
    body = await request.body()
    signature = request.headers.get("X-HelloAsso-Signature")
    if not payments_service.verify_webhook_signature(
        settings.helloasso_webhook_secret, body, signature
    ):
        raise HTTPException(status_code=401, detail="Signature invalide.")

    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="Corps JSON invalide.") from exc

    notification = (
        request.headers.get("X-HelloAsso-NotificationType")
        or str(payload.get("eventType", ""))
        or str(payload.get("type", ""))
    )
    if notification == "Payment":
        result = await payments_service.process_payment_notification(session, payload)
    elif notification == "Order":
        result = await payments_service.process_order_notification(session, payload)
    else:
        result = "ignored"
    return {"result": result}
