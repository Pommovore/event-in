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
from event_in.models.user import User
from event_in.security import CSRF_COOKIE_NAME, generate_csrf_pair, set_csrf_cookie, validate_csrf
from event_in.services import admin as admin_service
from event_in.services import events as events_service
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
    )
    session.add(event)
    await session.flush()

    if is_admin:
        # Le créateur administrateur devient event-admin de son événement.
        await events_service.assign_event_role(session, event.id, user.id, "event-admin", user.id)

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

    return templates.TemplateResponse(
        request,
        "events/detail.html",
        {
            "app_name": request.app.state.settings.app_name,
            "event": event,
            "theme": theme,
            "tiers": sorted(
                (t for t in event.pricing_tiers if t.is_active),
                key=lambda t: (t.sort_order, t.price_cents),
            ),
            "roles": roles,
        },
    )
