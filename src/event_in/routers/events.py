"""Routes événements : proposition et page dédiée."""

import uuid as uuid_module
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from event_in.dependencies import get_current_user, get_session, require_user
from event_in.models.events import Event, EventPricingTier
from event_in.models.registrations import Registration
from event_in.models.user import User
from event_in.security import CSRF_COOKIE_NAME, generate_csrf_pair, set_csrf_cookie, validate_csrf
from event_in.services import admin as admin_service
from event_in.services import events as events_service
from event_in.services import notifications as notifications_service
from event_in.services import registrations as registrations_service
from event_in.services.media import MEDIA_FILENAME_RE

router = APIRouter(prefix="/events", tags=["events"])
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent.parent / "templates"))


def _parse_datetime(value: str) -> datetime | None:
    """Analyse un champ `datetime-local` (heure supposée UTC) ; None si vide."""
    value = value.strip()
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Date invalide : {value}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def _parse_price_cents(value: str) -> int:
    """Convertit un prix saisi en euros (virgule ou point) en centimes."""
    try:
        euros = float(value.strip().replace(",", "."))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Prix invalide : {value}") from exc
    if euros < 0:
        raise HTTPException(status_code=400, detail="Le prix ne peut pas être négatif.")
    return round(euros * 100)


async def _unique_slug(session: AsyncSession, title: str) -> str:
    """Construit un slug unique à partir du titre (suffixed aléatoire en cas de collision)."""
    base = events_service.slugify(title)
    slug = base
    while (
        await session.execute(select(Event.id).where(Event.slug == slug))
    ).scalar_one_or_none() is not None:
        slug = f"{base}-{uuid_module.uuid4().hex[:6]}"
    return slug


@router.get("/new", response_class=HTMLResponse)
async def new_form(
    request: Request,
    user: User = Depends(require_user),
) -> HTMLResponse:
    """Formulaire de proposition d'événement."""
    settings = request.app.state.settings
    csrf_raw, csrf_token = generate_csrf_pair(settings.app_secret_key)
    response = templates.TemplateResponse(
        request,
        "events/new.html",
        {"app_name": settings.app_name, "csrf_token": csrf_token},
    )
    set_csrf_cookie(response, settings, csrf_raw)
    return response


@router.post("/new", response_class=HTMLResponse)
async def new_submit(
    request: Request,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_user),
    csrf_token: str = Form(""),
    title: str = Form(""),
    description: str = Form(""),
    starts_at: str = Form(""),
    ends_at: str = Form(""),
    visibility: str = Form("public"),
    tier_name: str = Form(""),
    tier_price_eur: str = Form(""),
    max_registrations: str = Form(""),
) -> RedirectResponse:
    """Enregistre la proposition : publiée direct pour un admin, sinon en attente d'approbation."""
    settings = request.app.state.settings
    if not validate_csrf(
        settings.app_secret_key, request.cookies.get(CSRF_COOKIE_NAME), csrf_token
    ):
        raise HTTPException(status_code=403, detail="Jeton CSRF invalide.")

    title = title.strip()
    if not title:
        raise HTTPException(status_code=400, detail="Le titre de l'événement est requis.")

    capacity: int | None = None
    raw_capacity = max_registrations.strip()
    if raw_capacity:
        try:
            capacity = int(raw_capacity)
        except ValueError as exc:
            raise HTTPException(
                status_code=400, detail=f"Limite d'inscrits invalide : {raw_capacity}"
            ) from exc
        if capacity < 1:
            raise HTTPException(
                status_code=400, detail="La limite d'inscrits doit être d'au moins 1."
            )

    visibility = "private" if visibility == "private" else "public"
    starts = _parse_datetime(starts_at)
    ends = _parse_datetime(ends_at)
    is_admin = events_service.is_platform_admin(user)

    event = Event(
        slug=await _unique_slug(session, title),
        title=title,
        description=description.strip() or None,
        starts_at=starts,
        ends_at=ends,
        visibility=visibility,
        status="published" if is_admin else "pending_approval",
        created_by=user.id,
        approved_by=user.id if is_admin else None,
        max_registrations=capacity,
    )
    session.add(event)
    await session.flush()

    if is_admin:
        # Le créateur administrateur devient event-admin de son événement.
        await events_service.assign_event_role(session, event.id, user.id, "event-admin", user.id)
        # Création directe en `published` : inscription `confirmed` gratuite du créateur.
        await events_service.ensure_creator_confirmed_registration(session, event)
    else:
        # Proposition en attente : le créateur porte `wait-for-event-admin`
        # (visibilité + bascule en `event-admin` à l'approbation, jamais avant).
        await events_service.assign_event_role(
            session, event.id, user.id, "wait-for-event-admin", user.id
        )

    tier_name = tier_name.strip()
    if tier_name:
        session.add(
            EventPricingTier(
                event_id=event.id,
                name=tier_name,
                price_cents=_parse_price_cents(tier_price_eur or "0"),
            )
        )

    await session.commit()
    if event.status == "pending_approval":
        await notifications_service.notify_admins_of_pending_event(request, session, event)
    return RedirectResponse(url=f"/events/{event.slug}", status_code=303)


@router.get("/{slug}", response_class=HTMLResponse)
async def detail(
    request: Request,
    slug: str,
    session: AsyncSession = Depends(get_session),
) -> HTMLResponse:
    """Page dédiée d'un événement, filtrée par la règle de visibilité."""
    event = (
        await session.execute(
            select(Event).options(selectinload(Event.pricing_tiers)).where(Event.slug == slug)
        )
    ).scalar_one_or_none()
    if event is None:
        raise HTTPException(status_code=404, detail="Événement introuvable.")

    user = await get_current_user(request, session)
    if not await events_service.can_view_event(session, user, event):
        raise HTTPException(status_code=404, detail="Événement introuvable.")

    roles: list[str] = []
    if user is not None:
        roles = await events_service.get_user_event_roles(session, user.id, event.id)

    registration = None
    if user is not None:
        registration = await registrations_service.get_registration(session, event.id, user.id)
    active_tiers = sorted(
        (t for t in event.pricing_tiers if t.is_active),
        key=lambda t: (t.sort_order, t.price_cents),
    )
    # Montant fixé par une invitation : le choix de palier est alors masqué.
    amount_locked = registration is not None and registration.amount_due_cents > 0

    # Décoration : seules les couleurs #RRGGBB validées traversent vers le gabarit.
    raw_theme = dict(event.theme_config or {})
    theme: dict = {
        key: raw_theme[key]
        for key in ("primary_color", "bg_color", "text_color")
        if admin_service.is_valid_hex_color(str(raw_theme.get(key, "")))
    }
    for slot in ("logo_filename", "banner_filename"):
        value = raw_theme.get(slot)
        if isinstance(value, str) and MEDIA_FILENAME_RE.fullmatch(value):
            theme[slot] = value

    csrf_raw, csrf_token = generate_csrf_pair(request.app.state.settings.app_secret_key)
    response = templates.TemplateResponse(
        request,
        "events/detail.html",
        {
            "app_name": request.app.state.settings.app_name,
            "event": event,
            "current_user": user,
            "theme": theme,
            "tiers": active_tiers,
            "registration": registration,
            "amount_locked": amount_locked,
            "form_schema": event.form_schema or [],
            "csrf_token": csrf_token,
            "roles": roles,
        },
    )
    set_csrf_cookie(response, request.app.state.settings, csrf_raw)
    return response


@router.post("/{slug}/register")
async def register(
    request: Request,
    slug: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_user),
    csrf_token: str = Form(""),
    pricing_tier_id: str = Form(""),
) -> RedirectResponse:
    """Inscription dynamique : réponses validées selon `form_schema`, statut selon montant."""
    settings = request.app.state.settings
    if not validate_csrf(
        settings.app_secret_key, request.cookies.get(CSRF_COOKIE_NAME), csrf_token
    ):
        raise HTTPException(status_code=403, detail="Jeton CSRF invalide.")

    event = (await session.execute(select(Event).where(Event.slug == slug))).scalar_one_or_none()
    if event is None or not await events_service.can_view_event(session, user, event):
        raise HTTPException(status_code=404, detail="Événement introuvable.")

    answers_raw = dict((await request.form()).items())
    try:
        answers = registrations_service.validate_form_answers(event.form_schema or [], answers_raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    registration = await registrations_service.get_registration(session, event.id, user.id)

    # Limite de places : l'inscription courante est exclue du comptage (auto-mise à jour OK).
    if event.max_registrations is not None:
        active = await registrations_service.active_registrations_count(
            session, event.id, exclude_user_id=user.id
        )
        if active >= event.max_registrations:
            raise HTTPException(status_code=400, detail="Cet événement est complet.")

    # Montant dû : celui fixé par l'invitation prime ; sinon le palier choisi ; sinon 0.
    if registration is not None and registration.amount_due_cents > 0:
        amount_cents = registration.amount_due_cents
        tier_id = registration.pricing_tier_id
    else:
        tier_id = None
        amount_cents = 0
        pricing_tier_id = pricing_tier_id.strip()
        if pricing_tier_id:
            try:
                tier_uuid = uuid_module.UUID(pricing_tier_id)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail="Palier invalide.") from exc
            tier = (
                await session.execute(
                    select(EventPricingTier).where(
                        EventPricingTier.id == tier_uuid,
                        EventPricingTier.event_id == event.id,
                        EventPricingTier.is_active.is_(True),
                    )
                )
            ).scalar_one_or_none()
            if tier is None:
                raise HTTPException(status_code=400, detail="Palier invalide.")
            amount_cents = tier.price_cents
            tier_id = tier.id

    status = registrations_service.compute_registration_status(
        amount_cents, event.manual_validation_only
    )
    if registration is None:
        registration = Registration(
            event_id=event.id,
            user_id=user.id,
            status=status,
            pricing_tier_id=tier_id,
            form_answers=answers,
            amount_due_cents=amount_cents,
        )
        session.add(registration)
    else:
        registration.status = status
        registration.form_answers = answers
        registration.pricing_tier_id = tier_id
        if not (
            registration.amount_due_cents > 0 and amount_cents == registration.amount_due_cents
        ):
            registration.amount_due_cents = amount_cents

    if status == "confirmed":
        # Adhésion implicite : `attendee` seulement si aucun rôle n'est déjà porté.
        existing_roles = await events_service.get_user_event_roles(session, user.id, event.id)
        if not existing_roles:
            await events_service.assign_event_role(session, event.id, user.id, "attendee", user.id)

    await session.commit()
    return RedirectResponse(url=f"/events/{event.slug}", status_code=303)
