"""API JSON v1 — événements, inscriptions et paiement HelloAsso."""

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from event_in.dependencies import get_current_user, get_session, require_user
from event_in.models.events import Event, EventPricingTier, EventUserRole
from event_in.models.payments import Payment
from event_in.models.registrations import Registration
from event_in.models.user import User
from event_in.payments.helloasso import HelloAssoError
from event_in.routers.api_v1.deps import check_csrf
from event_in.routers.events import _unique_slug
from event_in.routers.payments import (
    _build_client,
    _helloasso_unavailable,
    _payable_context,
)
from event_in.schemas.events import (
    EventCreateRequest,
    EventDetailOut,
    EventListOut,
    EventOut,
    PricingTierOut,
)
from event_in.schemas.payments import PaymentStatusOut, PayResponse
from event_in.schemas.registrations import RegisterRequest, RegistrationOut
from event_in.services import admin as admin_service
from event_in.services import events as events_service
from event_in.services import notifications as notifications_service
from event_in.services import payments as payments_service
from event_in.services import registrations as registrations_service
from event_in.services.media import MEDIA_FILENAME_RE

router = APIRouter(prefix="/events", tags=["api-v1-events"])


def _sanitize_theme(raw: dict) -> dict:
    """Ne laisse passer que les couleurs `#RRGGBB` valides et les noms de fichiers sûrs."""
    theme = {
        key: raw[key]
        for key in ("primary_color", "bg_color", "text_color")
        if admin_service.is_valid_hex_color(str(raw.get(key, "")))
    }
    for slot in ("logo_filename", "banner_filename"):
        value = raw.get(slot)
        if isinstance(value, str) and MEDIA_FILENAME_RE.fullmatch(value):
            theme[slot] = value
    return theme


def _active_tiers(event: Event) -> list[EventPricingTier]:
    return sorted(
        (t for t in event.pricing_tiers if t.is_active),
        key=lambda t: (t.sort_order, t.price_cents),
    )


async def _event_outs(
    session: AsyncSession, events: list[Event], current_user: User | None
) -> list[EventOut]:
    """Sérialise des événements avec comptage des places actives et rôles de l'appelant."""
    counts = dict(
        (
            await session.execute(
                select(Registration.event_id, func.count())
                .where(
                    Registration.status.in_(registrations_service.ACTIVE_STATUSES),
                    Registration.event_id.in_([event.id for event in events] or [None]),
                )
                .group_by(Registration.event_id)
            )
        ).all()
    )
    # Une seule requête groupée : tous les rôles de l'appelant sur les événements retournés.
    roles_by_event: dict = {}
    if current_user is not None and events:
        for event_id, role in (
            await session.execute(
                select(EventUserRole.event_id, EventUserRole.role).where(
                    EventUserRole.user_id == current_user.id,
                    EventUserRole.event_id.in_([event.id for event in events]),
                )
            )
        ).all():
            roles_by_event.setdefault(event_id, []).append(role)
    # Une seule requête groupée : statut d'inscription de l'appelant par événement.
    status_by_event: dict = {}
    if current_user is not None and events:
        status_by_event = dict(
            (
                await session.execute(
                    select(Registration.event_id, Registration.status).where(
                        Registration.user_id == current_user.id,
                        Registration.event_id.in_([event.id for event in events]),
                    )
                )
            ).all()
        )
    results = []
    for event in events:
        out = EventOut.model_validate(event)
        out.active_registrations_count = counts.get(event.id, 0)
        my_roles = roles_by_event.get(event.id, [])
        out.my_roles = my_roles
        out.my_registration_status = status_by_event.get(event.id)
        out.is_organized_by_me = current_user is not None and (
            event.created_by == current_user.id or "event-admin" in my_roles
        )
        results.append(out)
    return results


async def _load_visible_event(
    session: AsyncSession, request: Request, slug: str
) -> tuple[Event, User | None]:
    """Charge l'événement par slug selon la règle de visibilité (404 sinon)."""
    event = (
        await session.execute(
            select(Event).options(selectinload(Event.pricing_tiers)).where(Event.slug == slug)
        )
    ).scalar_one_or_none()
    if event is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Événement introuvable.")
    user = await get_current_user(request, session)
    if not await events_service.can_view_event(session, user, event):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Événement introuvable.")
    return event, user


@router.get("", response_model=EventListOut)
async def list_events(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> EventListOut:
    """Accueil : événements `public`+`published`, et « Mes événements » si connecté."""
    public_events = (
        (
            await session.execute(
                select(Event)
                .where(Event.status == "published", Event.visibility == "public")
                .order_by(Event.starts_at.is_(None), Event.starts_at, Event.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    current_user = await get_current_user(request, session)
    my_events: list[Event] = []
    if current_user is not None:
        my_events = list(
            (
                await session.execute(
                    select(Event)
                    .distinct()
                    .outerjoin(EventUserRole, EventUserRole.event_id == Event.id)
                    .outerjoin(Registration, Registration.event_id == Event.id)
                    .where(
                        (EventUserRole.user_id == current_user.id)
                        | (Event.created_by == current_user.id)
                        | (Registration.user_id == current_user.id)
                    )
                    .order_by(Event.created_at.desc())
                )
            )
            .scalars()
            .all()
        )
    return EventListOut(
        public_events=await _event_outs(session, list(public_events), current_user),
        my_events=await _event_outs(session, my_events, current_user),
    )


@router.post("", response_model=EventOut, status_code=status.HTTP_201_CREATED)
async def create_event(
    request: Request,
    body: EventCreateRequest,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_user),
) -> EventOut:
    """Proposition d'événement : publié direct pour un admin, sinon `pending_approval`."""
    check_csrf(request)

    event = Event(
        slug=await _unique_slug(session, body.title),
        title=body.title,
        description=body.description.strip() or None,
        starts_at=body.starts_at,
        ends_at=body.ends_at,
        visibility=body.visibility,
        status="published" if events_service.is_platform_admin(user) else "pending_approval",
        created_by=user.id,
        approved_by=user.id if events_service.is_platform_admin(user) else None,
        max_registrations=body.max_registrations,
    )
    session.add(event)
    await session.flush()

    if events_service.is_platform_admin(user):
        await events_service.assign_event_role(session, event.id, user.id, "event-admin", user.id)
        # Création directe en `published` : inscription `confirmed` gratuite du créateur.
        await events_service.ensure_creator_confirmed_registration(session, event)
    else:
        # Proposition en attente : le créateur porte `wait-for-event-admin`
        # (visibilité + bascule en `event-admin` à l'approbation, jamais avant).
        await events_service.assign_event_role(
            session, event.id, user.id, "wait-for-event-admin", user.id
        )

    # Paliers : `pricing_tiers` (0, 1 ou plusieurs) prime ; à défaut, l'ancien champ
    # unitaire `tier_name` est rétro-traduit en palier unique. Liste vide -> gratuit.
    if body.pricing_tiers is not None:
        tiers = [(t.name, t.price_cents) for t in body.pricing_tiers]
    elif body.tier_name and body.tier_name.strip():
        tiers = [(body.tier_name.strip(), body.tier_price_cents)]
    else:
        tiers = []
    for sort_order, (tier_name, tier_price_cents) in enumerate(tiers):
        session.add(
            EventPricingTier(
                event_id=event.id,
                name=tier_name,
                price_cents=tier_price_cents,
                sort_order=sort_order,
            )
        )

    await session.commit()
    await session.refresh(event)
    if event.status == "pending_approval":
        await notifications_service.notify_admins_of_pending_event(request, session, event)
    created_out = EventOut.model_validate(event)
    created_out.is_organized_by_me = True  # l'appelant vient d'en devenir l'organisateur
    return created_out


@router.get("/{slug}", response_model=EventDetailOut)
async def event_detail(
    request: Request,
    slug: str,
    session: AsyncSession = Depends(get_session),
) -> EventDetailOut:
    """Détail filtré par `can_view_event` : paliers actifs, schéma, thème, rôles, inscription."""
    event, user = await _load_visible_event(session, request, slug)

    roles: list[str] = []
    registration = None
    if user is not None:
        roles = await events_service.get_user_event_roles(session, user.id, event.id)
        registration = await registrations_service.get_registration(session, event.id, user.id)

    event_out = EventOut.model_validate(event)
    event_out.active_registrations_count = await registrations_service.active_registrations_count(
        session, event.id
    )
    event_out.is_organized_by_me = user is not None and (
        event.created_by == user.id or "event-admin" in roles
    )

    return EventDetailOut(
        event=event_out,
        pricing_tiers=[PricingTierOut.model_validate(t) for t in _active_tiers(event)],
        form_schema=event.form_schema or [],
        theme_config=_sanitize_theme(dict(event.theme_config or {})),
        roles=roles,
        registration=RegistrationOut.model_validate(registration) if registration else None,
        amount_locked=registration is not None and registration.amount_due_cents > 0,
    )


@router.post("/{slug}/register", response_model=RegistrationOut)
async def register(
    request: Request,
    slug: str,
    body: RegisterRequest,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_user),
) -> RegistrationOut:
    """Inscription JSON : réponses validées selon `form_schema`, statut selon montant/validation."""
    check_csrf(request)

    event = (await session.execute(select(Event).where(Event.slug == slug))).scalar_one_or_none()
    if event is None or not await events_service.can_view_event(session, user, event):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Événement introuvable.")

    # Les réponses JSON {clé: valeur} sont converties au format plat attendu par le service.
    raw_answers = {
        f"answer_{key}": ("1" if value is True else "" if value is False else str(value))
        for key, value in body.answers.items()
    }
    try:
        answers = registrations_service.validate_form_answers(event.form_schema or [], raw_answers)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    registration = await registrations_service.get_registration(session, event.id, user.id)

    # Limite de places : l'inscription courante est exclue du comptage (auto-mise à jour OK).
    if event.max_registrations is not None:
        active = await registrations_service.active_registrations_count(
            session, event.id, exclude_user_id=user.id
        )
        if active >= event.max_registrations:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="Cet événement est complet."
            )

    # Montant dû : celui fixé par l'invitation prime ; sinon le palier choisi ; sinon 0.
    if registration is not None and registration.amount_due_cents > 0:
        amount_cents = registration.amount_due_cents
        tier_id = registration.pricing_tier_id
    else:
        tier_id = None
        amount_cents = 0
        if body.pricing_tier_id is not None:
            tier = (
                await session.execute(
                    select(EventPricingTier).where(
                        EventPricingTier.id == body.pricing_tier_id,
                        EventPricingTier.event_id == event.id,
                        EventPricingTier.is_active.is_(True),
                    )
                )
            ).scalar_one_or_none()
            if tier is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST, detail="Palier invalide."
                )
            amount_cents = tier.price_cents
            tier_id = tier.id

    new_status = registrations_service.compute_registration_status(
        amount_cents, event.manual_validation_only
    )
    if registration is None:
        registration = Registration(
            event_id=event.id,
            user_id=user.id,
            status=new_status,
            pricing_tier_id=tier_id,
            form_answers=answers,
            amount_due_cents=amount_cents,
        )
        session.add(registration)
    else:
        registration.status = new_status
        registration.form_answers = answers
        registration.pricing_tier_id = tier_id
        if not (
            registration.amount_due_cents > 0 and amount_cents == registration.amount_due_cents
        ):
            registration.amount_due_cents = amount_cents

    if new_status == "confirmed":
        existing_roles = await events_service.get_user_event_roles(session, user.id, event.id)
        if not existing_roles:
            await events_service.assign_event_role(session, event.id, user.id, "attendee", user.id)

    await session.commit()
    await session.refresh(registration)
    return RegistrationOut.model_validate(registration)


@router.post("/{slug}/pay", response_model=PayResponse)
async def pay(
    request: Request,
    slug: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_user),
) -> PayResponse:
    """Crée l'intention HelloAsso du reste dû et retourne l'URL de checkout (503 si non prêt)."""
    check_csrf(request)

    event, registration, remaining = await _payable_context(session, request, slug, user)
    client = _build_client(request)
    settings = request.app.state.settings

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

    checkout_id = str(intent.get("checkoutIntentId", ""))
    session.add(
        Payment(
            registration_id=registration.id,
            provider="helloasso",
            helloasso_checkout_id=checkout_id,
            amount_cents=remaining,
            status="initiated",
            raw_payload=intent,
        )
    )
    await session.commit()

    checkout_url = intent.get("checkoutUrl")
    if not checkout_url:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail="Réponse HelloAsso sans checkoutUrl."
        )
    return PayResponse(
        checkout_id=checkout_id, checkout_url=str(checkout_url), amount_cents=remaining
    )


@router.get("/{slug}/payment/status", response_model=PaymentStatusOut)
async def payment_status(
    request: Request,
    slug: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_user),
    checkout_intent_id: str | None = None,
) -> PaymentStatusOut:
    """Statut d'inscription JSON ; vérification de secours du checkout si `checkout_intent_id`."""
    settings = request.app.state.settings
    event = (await session.execute(select(Event).where(Event.slug == slug))).scalar_one_or_none()
    if event is None or not await events_service.can_view_event(session, user, event):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Événement introuvable.")

    registration = await registrations_service.get_registration(session, event.id, user.id)
    if registration is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Aucune inscription pour cet événement."
        )

    message = "Le statut sera confirmé par HelloAsso (webhook)."
    payment_status_value: str | None = None
    if checkout_intent_id and settings.helloasso_configured:
        try:
            intent = await _build_client(request).get_checkout_intent(checkout_intent_id)
        except (HelloAssoError, httpx.HTTPError) as exc:
            raise _helloasso_unavailable(exc) from exc
        state = str(intent.get("state", ""))
        payment = await payments_service.find_payment_by_checkout(session, checkout_intent_id)
        payment_status_value = payment.status if payment is not None else None
        paid_state = state in ("Paid", "Authorized")
        if paid_state and payment is not None and payment.status == "initiated":
            details = intent.get("paymentDetails") or []
            first_payment_id = None
            if details and isinstance(details[0], dict):
                first_payment_id = details[0].get("id")
            payload = {
                "id": first_payment_id or f"intent-{checkout_intent_id}",
                "checkoutIntentId": checkout_intent_id,
                "state": "Authorized",
                "amount": intent.get("amount", {}),
                "orderId": intent.get("orderId"),
            }
            await payments_service.process_payment_notification(session, payload)
            await session.refresh(registration)
            payment_status_value = "authorized"
            message = "Paiement confirmé à la vérification de secours."
        elif state in ("Refused", "Cancelled"):
            message = "Le paiement a été refusé ou annulé."

    return PaymentStatusOut(
        registration_status=registration.status,
        amount_due_cents=registration.amount_due_cents,
        amount_paid_cents=registration.amount_paid_cents,
        checkout_intent_id=checkout_intent_id,
        payment_status=payment_status_value,
        message=message,
    )
