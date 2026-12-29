"""Routes d'administration : file d'approbation des événements."""

import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from event_in.dependencies import get_session, require_admin
from event_in.models.events import Event
from event_in.models.user import User, UserIdentity
from event_in.security import CSRF_COOKIE_NAME, generate_csrf_pair, set_csrf_cookie, validate_csrf
from event_in.services import events as events_service

router = APIRouter(prefix="/admin", tags=["admin"])
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent.parent / "templates"))


async def _pending_events(session: AsyncSession) -> list[tuple[Event, str | None]]:
    """Événements en attente d'approbation, avec l'email du créateur si connu."""
    rows = (
        await session.execute(
            select(Event, UserIdentity.identifier)
            .outerjoin(
                UserIdentity,
                and_(
                    UserIdentity.user_id == Event.created_by,
                    UserIdentity.channel == "email",
                ),
            )
            .where(Event.status == "pending_approval")
            .order_by(Event.created_at)
        )
    ).all()
    return [(event, email) for event, email in rows]


@router.get("/approvals", response_class=HTMLResponse)
async def approvals(
    request: Request,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_admin),
) -> HTMLResponse:
    """File d'approbation des événements proposés."""
    settings = request.app.state.settings
    csrf_raw, csrf_token = generate_csrf_pair(settings.app_secret_key)
    response = templates.TemplateResponse(
        request,
        "admin/approvals.html",
        {
            "app_name": settings.app_name,
            "pending": await _pending_events(session),
            "csrf_token": csrf_token,
        },
    )
    set_csrf_cookie(response, settings, csrf_raw)
    return response


@router.post("/events/{event_id}/approve")
async def approve(
    request: Request,
    event_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_admin),
    csrf_token: str = Form(""),
) -> RedirectResponse:
    """Approuve un événement : publié + créateur nommé event-admin."""
    settings = request.app.state.settings
    if not validate_csrf(
        settings.app_secret_key, request.cookies.get(CSRF_COOKIE_NAME), csrf_token
    ):
        raise HTTPException(status_code=403, detail="Jeton CSRF invalide.")

    event = await session.get(Event, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Événement introuvable.")

    event.status = "published"
    event.approved_by = admin.id
    await events_service.assign_event_role(
        session, event.id, event.created_by, "event-admin", admin.id
    )
    await session.commit()
    return RedirectResponse(url="/admin/approvals", status_code=303)


@router.post("/events/{event_id}/reject")
async def reject(
    request: Request,
    event_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_admin),
    csrf_token: str = Form(""),
) -> RedirectResponse:
    """Refuse un événement proposé."""
    settings = request.app.state.settings
    if not validate_csrf(
        settings.app_secret_key, request.cookies.get(CSRF_COOKIE_NAME), csrf_token
    ):
        raise HTTPException(status_code=403, detail="Jeton CSRF invalide.")

    event = await session.get(Event, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Événement introuvable.")

    event.status = "rejected"
    await session.commit()
    return RedirectResponse(url="/admin/approvals", status_code=303)
