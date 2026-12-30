"""Console d'administration : tableau de bord, utilisateurs, approbation, éditeur d'événement."""

import json
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from event_in.dependencies import (
    get_session,
    require_admin,
    require_console_access,
    require_event_admin,
)
from event_in.models.events import Event, EventPricingTier, EventUserRole
from event_in.models.registrations import Registration
from event_in.models.user import User, UserIdentity
from event_in.routers.events import _parse_datetime, _parse_price_cents
from event_in.security import CSRF_COOKIE_NAME, generate_csrf_pair, set_csrf_cookie, validate_csrf
from event_in.services import admin as admin_service
from event_in.services import auth as auth_service
from event_in.services import events as events_service
from event_in.services import invitations
from event_in.services import media as media_service
from event_in.services import registrations as registrations_service

router = APIRouter(prefix="/admin", tags=["admin"])
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent.parent / "templates"))

GLOBAL_ROLES = ("user", "admin", "super-admin")


def _check_csrf(request: Request, csrf_token: str) -> None:
    """Vérifie le jeton CSRF d'un formulaire POST ; 403 si invalide."""
    settings = request.app.state.settings
    if not validate_csrf(
        settings.app_secret_key, request.cookies.get(CSRF_COOKIE_NAME), csrf_token
    ):
        raise HTTPException(status_code=403, detail="Jeton CSRF invalide.")


def _csrf_pair(request: Request) -> tuple[str, str]:
    """Paire (raw, token) CSRF pour un nouveau formulaire."""
    return generate_csrf_pair(request.app.state.settings.app_secret_key)


# ------------------------------------------------------------------ Console


@router.get("", response_class=HTMLResponse)
async def dashboard(
    request: Request,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_console_access),
) -> HTMLResponse:
    """Tableau de bord : tous les événements pour un admin global, sinon ses événements."""
    csrf_raw, csrf_token = _csrf_pair(request)
    is_platform_admin = user.global_role in ("super-admin", "admin")
    response = templates.TemplateResponse(
        request,
        "admin/dashboard.html",
        {
            "app_name": request.app.state.settings.app_name,
            "events": await admin_service.managed_events(session, user),
            "is_platform_admin": is_platform_admin,
            "csrf_token": csrf_token,
        },
    )
    set_csrf_cookie(response, request.app.state.settings, csrf_raw)
    return response


# ------------------------------------------------------- Gestion utilisateurs


@router.get("/users", response_class=HTMLResponse)
async def users_page(
    request: Request,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_admin),
) -> HTMLResponse:
    """Liste des utilisateurs avec formulaires d'édition selon le rôle de l'acteur."""
    rows = (
        await session.execute(
            select(User, UserIdentity.identifier)
            .outerjoin(
                UserIdentity,
                and_(UserIdentity.user_id == User.id, UserIdentity.channel == "email"),
            )
            .order_by(User.created_at)
        )
    ).all()
    csrf_raw, csrf_token = _csrf_pair(request)
    response = templates.TemplateResponse(
        request,
        "admin/users.html",
        {
            "app_name": request.app.state.settings.app_name,
            "rows": rows,
            "actor": admin,
            "global_roles": GLOBAL_ROLES,
            "csrf_token": csrf_token,
        },
    )
    set_csrf_cookie(response, request.app.state.settings, csrf_raw)
    return response


@router.post("/users/{user_id}")
async def update_user(
    request: Request,
    user_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_admin),
    csrf_token: str = Form(""),
    global_role: str = Form("user"),
    display_name: str = Form(""),
    is_active: str | None = Form(None),
) -> RedirectResponse:
    """Édite rôle global / nom / activation d'un utilisateur, selon les droits de l'acteur.

    - `super-admin` : tous les utilisateurs, tous les rôles ; protège le dernier
      super-admin actif contre rétrogradation et désactivation.
    - `admin` : uniquement les utilisateurs `user`, et uniquement nom/activation ;
      toute tentative de toucher un pair ou de promouvoir retourne 403.
    """
    _check_csrf(request, csrf_token)
    target = await session.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable.")

    if not admin_service.admin_may_edit_target(admin, target):
        raise HTTPException(
            status_code=403, detail="Un admin ne peut modifier que des utilisateurs 'user'."
        )

    active = is_active is not None
    if admin.global_role != "super-admin":
        if global_role != "user":
            raise HTTPException(
                status_code=403, detail="Seul un super-admin peut attribuer admin/super-admin."
            )
        new_role = "user"
    else:
        if global_role not in GLOBAL_ROLES:
            raise HTTPException(status_code=400, detail=f"Rôle global invalide : {global_role}")
        new_role = global_role

    if (
        target.global_role == "super-admin"
        and (new_role != "super-admin" or not active)
        and await admin_service.count_active_super_admins(session) <= 1
    ):
        raise HTTPException(
            status_code=400,
            detail="Impossible de rétrograder ou désactiver le dernier super-admin actif.",
        )

    target.global_role = new_role
    target.is_active = active
    target.display_name = display_name.strip() or None
    await session.commit()
    return RedirectResponse(url="/admin/users", status_code=303)


# ------------------------------------------------------------- Approbations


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
    csrf_raw, csrf_token = _csrf_pair(request)
    response = templates.TemplateResponse(
        request,
        "admin/approvals.html",
        {
            "app_name": request.app.state.settings.app_name,
            "pending": await _pending_events(session),
            "csrf_token": csrf_token,
        },
    )
    set_csrf_cookie(response, request.app.state.settings, csrf_raw)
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
    _check_csrf(request, csrf_token)
    event = await session.get(Event, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Événement introuvable.")

    event.status = "published"
    event.approved_by = admin.id
    # Les rôles `wait-for-*` de l'événement deviennent les rôles définitifs
    # (`wait-for-event-admin` -> `event-admin`, sans doublon si déjà présent).
    await events_service.convert_wait_for_roles_for_event(session, event.id)
    await events_service.assign_event_role(
        session, event.id, event.created_by, "event-admin", admin.id
    )
    # Le créateur obtient une inscription `confirmed` gratuite (idempotent).
    await events_service.ensure_creator_confirmed_registration(session, event)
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
    _check_csrf(request, csrf_token)
    event = await session.get(Event, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Événement introuvable.")

    event.status = "rejected"
    await session.commit()
    return RedirectResponse(url="/admin/approvals", status_code=303)


# --------------------------------------------------------- Éditeur d'événement


async def _load_editable_event(session: AsyncSession, event_id: uuid.UUID) -> Event:
    """Charge l'événement éditable ; 404 s'il n'existe pas."""
    event = await session.get(Event, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Événement introuvable.")
    return event


@router.get("/events/{event_id}/edit", response_class=HTMLResponse)
async def event_edit_form(
    request: Request,
    event_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_event_admin),
) -> HTMLResponse:
    """Éditeur : infos, paliers, formulaire dynamique et décoration."""
    event = await _load_editable_event(session, event_id)
    tiers = (
        (
            await session.execute(
                select(EventPricingTier)
                .where(EventPricingTier.event_id == event.id)
                .order_by(EventPricingTier.sort_order, EventPricingTier.price_cents)
            )
        )
        .scalars()
        .all()
    )
    csrf_raw, csrf_token = _csrf_pair(request)
    response = templates.TemplateResponse(
        request,
        "admin/event_edit.html",
        {
            "app_name": request.app.state.settings.app_name,
            "event": event,
            "tiers": tiers,
            "theme": event.theme_config or {},
            "schema_json": json.dumps(
                {"fields": event.form_schema or []}, indent=2, ensure_ascii=False
            ),
            "csrf_token": csrf_token,
        },
    )
    set_csrf_cookie(response, request.app.state.settings, csrf_raw)
    return response


@router.post("/events/{event_id}/info")
async def event_edit_info(
    request: Request,
    event_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_event_admin),
    csrf_token: str = Form(""),
    title: str = Form(""),
    description: str = Form(""),
    visibility: str = Form("public"),
    starts_at: str = Form(""),
    ends_at: str = Form(""),
    manual_validation_only: str | None = Form(None),
    max_registrations: str = Form(""),
) -> RedirectResponse:
    """Met à jour les informations générales de l'événement."""
    _check_csrf(request, csrf_token)
    event = await _load_editable_event(session, event_id)
    title = title.strip()
    if not title:
        raise HTTPException(status_code=400, detail="Le titre est requis.")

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

    event.title = title
    event.description = description.strip() or None
    event.visibility = "private" if visibility == "private" else "public"
    event.starts_at = _parse_datetime(starts_at)
    event.ends_at = _parse_datetime(ends_at)
    event.manual_validation_only = manual_validation_only is not None
    event.max_registrations = capacity
    await session.commit()
    return RedirectResponse(url=f"/admin/events/{event.id}/edit", status_code=303)


@router.post("/events/{event_id}/tiers")
async def tier_add(
    request: Request,
    event_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_event_admin),
    csrf_token: str = Form(""),
    name: str = Form(""),
    price_eur: str = Form("0"),
    sort_order: int = Form(0),
) -> RedirectResponse:
    """Ajoute un palier tarifaire."""
    _check_csrf(request, csrf_token)
    event = await _load_editable_event(session, event_id)
    name = name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Le nom du palier est requis.")
    session.add(
        EventPricingTier(
            event_id=event.id,
            name=name,
            price_cents=_parse_price_cents(price_eur),
            sort_order=sort_order,
        )
    )
    await session.commit()
    return RedirectResponse(url=f"/admin/events/{event.id}/edit", status_code=303)


@router.post("/events/{event_id}/tiers/{tier_id}")
async def tier_update(
    request: Request,
    event_id: uuid.UUID,
    tier_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_event_admin),
    csrf_token: str = Form(""),
    name: str = Form(""),
    price_eur: str = Form("0"),
    sort_order: int = Form(0),
    is_active: str | None = Form(None),
) -> RedirectResponse:
    """Met à jour un palier (nom, prix, ordre, activation)."""
    _check_csrf(request, csrf_token)
    event = await _load_editable_event(session, event_id)
    tier = (
        await session.execute(
            select(EventPricingTier).where(
                EventPricingTier.id == tier_id, EventPricingTier.event_id == event.id
            )
        )
    ).scalar_one_or_none()
    if tier is None:
        raise HTTPException(status_code=404, detail="Palier introuvable.")
    name = name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Le nom du palier est requis.")

    tier.name = name
    tier.price_cents = _parse_price_cents(price_eur)
    tier.sort_order = sort_order
    tier.is_active = is_active is not None
    await session.commit()
    return RedirectResponse(url=f"/admin/events/{event.id}/edit", status_code=303)


@router.post("/events/{event_id}/form-schema")
async def form_schema_save(
    request: Request,
    event_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_event_admin),
    csrf_token: str = Form(""),
    fields_json: str = Form("", alias="schema_json"),
) -> RedirectResponse:
    """Valide (Pydantic) et enregistre le formulaire dynamique ; l'ordre du tableau fait l'ordre."""
    _check_csrf(request, csrf_token)
    event = await _load_editable_event(session, event_id)
    try:
        payload = json.loads(fields_json)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail=f"JSON invalide : {exc}") from exc
    if isinstance(payload, dict):
        payload = payload.get("fields", [])
    try:
        schema = admin_service.FormSchema(fields=payload)
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=f"Formulaire invalide : {exc}") from exc

    event.form_schema = [field.model_dump() for field in schema.fields]
    await session.commit()
    return RedirectResponse(url=f"/admin/events/{event.id}/edit", status_code=303)


@router.post("/events/{event_id}/theme")
async def theme_save(
    request: Request,
    event_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_event_admin),
    csrf_token: str = Form(""),
    primary_color: str = Form(""),
    bg_color: str = Form(""),
    text_color: str = Form(""),
    icon: UploadFile | None = None,
    banner: UploadFile | None = None,
) -> RedirectResponse:
    """Décoration : couleurs hex validées + upload sûr d'icône et de bannière (jamais de SVG)."""
    _check_csrf(request, csrf_token)
    event = await _load_editable_event(session, event_id)
    settings = request.app.state.settings

    theme = dict(event.theme_config or {})
    for field_name, value in (
        ("primary_color", primary_color.strip()),
        ("bg_color", bg_color.strip()),
        ("text_color", text_color.strip()),
    ):
        if not value:
            continue
        if not admin_service.is_valid_hex_color(value):
            raise HTTPException(
                status_code=400, detail=f"Couleur invalide pour {field_name} : {value} (#RRGGBB)"
            )
        theme[field_name] = value.lower()

    for slot, upload in (("logo_filename", icon), ("banner_filename", banner)):
        if upload is not None and upload.filename:
            try:
                theme[slot] = await media_service.save_image_upload(
                    upload, settings.upload_dir, event.id, settings.max_upload_size_mb
                )
            except media_service.MediaError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

    event.theme_config = theme
    await session.commit()
    return RedirectResponse(url=f"/admin/events/{event.id}/edit", status_code=303)


# ------------------------------------------- Invitations, participants & export


@router.post("/events/{event_id}/invite")
async def invite_participant(
    request: Request,
    event_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_event_admin),
    csrf_token: str = Form(""),
    email: str = Form(""),
    roles: list[str] = Form(default=[]),
    amount_eur: str = Form("0"),
) -> RedirectResponse:
    """Invite un participant : pré-crée le compte si l'email est inconnu.

    Les rôles demandés sont posés en `invited-<statut>` pour un compte non vérifié
    (bascule automatique en `<statut>` à la confirmation du lien), en `<statut>`
    direct pour un utilisateur déjà vérifié.
    """
    _check_csrf(request, csrf_token)
    event = await _load_editable_event(session, event_id)
    settings = request.app.state.settings

    channel = request.app.state.channels.get("email")
    if channel is None:
        raise HTTPException(status_code=500, detail="Canal courriel non configuré.")
    try:
        identifier = channel.normalize_identifier(email)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Adresse courriel invalide : {email}") from exc

    roles = sorted(set(roles))
    if not roles or not set(roles) <= set(invitations.INVITABLE_ROLES):
        raise HTTPException(
            status_code=400,
            detail=f"Rôles invalides : choisir parmi {invitations.INVITABLE_ROLES}.",
        )
    amount_cents = _parse_price_cents(amount_eur or "0")

    invited_user, is_new_user = await invitations.invite_user(
        session, settings, event.id, identifier, roles, amount_cents, user.id
    )

    if is_new_user:
        raw_token = await auth_service.create_auth_token(session, "email", identifier, settings)
        link = f"{settings.app_base_url}/auth/verify?token={raw_token}"
        await channel.send_verification(identifier, link)

    return RedirectResponse(url=f"/admin/events/{event.id}/registrations", status_code=303)


@router.get("/events/{event_id}/registrations", response_class=HTMLResponse)
async def registrations_page(
    request: Request,
    event_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_event_admin),
) -> HTMLResponse:
    """Liste des participants/invités : rôles cumulés, statuts, montants, réponses."""
    event = await _load_editable_event(session, event_id)
    registrations = (
        (
            await session.execute(
                select(Registration)
                .where(Registration.event_id == event.id)
                .order_by(Registration.created_at)
            )
        )
        .scalars()
        .all()
    )
    rows = []
    for registration in registrations:
        participant = await session.get(User, registration.user_id)
        email = (
            (
                await session.execute(
                    select(UserIdentity.identifier).where(
                        UserIdentity.user_id == registration.user_id,
                        UserIdentity.channel == "email",
                    )
                )
            )
            .scalars()
            .first()
        )
        roles = (
            (
                await session.execute(
                    select(EventUserRole.role).where(
                        EventUserRole.event_id == event.id,
                        EventUserRole.user_id == registration.user_id,
                    )
                )
            )
            .scalars()
            .all()
        )
        rows.append(
            {
                "registration": registration,
                "participant": participant,
                "email": email,
                "roles": sorted(roles),
            }
        )

    csrf_raw, csrf_token = _csrf_pair(request)
    response = templates.TemplateResponse(
        request,
        "admin/registrations.html",
        {
            "app_name": request.app.state.settings.app_name,
            "event": event,
            "rows": rows,
            "assignable_roles": invitations.INVITABLE_ROLES,
            "csrf_token": csrf_token,
        },
    )
    set_csrf_cookie(response, request.app.state.settings, csrf_raw)
    return response


@router.post("/events/{event_id}/registrations/{registration_id}/decision")
async def registration_decision(
    request: Request,
    event_id: uuid.UUID,
    registration_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_event_admin),
    csrf_token: str = Form(""),
    decision: str = Form(""),
) -> RedirectResponse:
    """Valide (`confirmed`) ou refuse (`rejected`) une inscription ; renseigne `decided_by`."""
    _check_csrf(request, csrf_token)
    event = await _load_editable_event(session, event_id)
    if decision not in ("confirmed", "rejected"):
        raise HTTPException(status_code=400, detail="Décision invalide.")
    registration = await session.get(Registration, registration_id)
    if registration is None or registration.event_id != event.id:
        raise HTTPException(status_code=404, detail="Inscription introuvable.")

    registration.status = decision
    registration.decided_by = user.id
    await session.commit()
    return RedirectResponse(url=f"/admin/events/{event.id}/registrations", status_code=303)


@router.post("/events/{event_id}/roles")
async def manage_roles(
    request: Request,
    event_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_event_admin),
    csrf_token: str = Form(""),
    target_user_id: uuid.UUID = Form(...),
    role: str = Form(...),
    action: str = Form("add"),
) -> RedirectResponse:
    """Attribue ou retire un rôle d'événement.

    Règle stricte : nommer un co-`event-admin` exige que son inscription soit
    `confirmed` (400 sinon).
    """
    _check_csrf(request, csrf_token)
    event = await _load_editable_event(session, event_id)
    if role not in invitations.INVITABLE_ROLES:
        raise HTTPException(status_code=400, detail=f"Rôle invalide : {role}.")
    if action not in ("add", "remove"):
        raise HTTPException(status_code=400, detail="Action invalide.")
    if await session.get(User, target_user_id) is None:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable.")

    if action == "add" and role == "event-admin":
        registration = await registrations_service.get_registration(
            session, event.id, target_user_id
        )
        if registration is None or registration.status != "confirmed":
            raise HTTPException(
                status_code=400,
                detail="Un co-event-admin doit avoir une inscription confirmée.",
            )

    if action == "add":
        await events_service.assign_event_role(session, event.id, target_user_id, role, user.id)
    else:
        existing = (
            await session.execute(
                select(EventUserRole).where(
                    EventUserRole.event_id == event.id,
                    EventUserRole.user_id == target_user_id,
                    EventUserRole.role == role,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            await session.delete(existing)
    await session.commit()
    return RedirectResponse(url=f"/admin/events/{event.id}/registrations", status_code=303)


@router.get("/events/{event_id}/export.csv")
async def export_csv(
    request: Request,
    event_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_event_admin),
) -> Response:
    """Export CSV `utf-8-sig` des inscrits, colonnes dynamiques et anti-injection."""
    event = await _load_editable_event(session, event_id)
    registrations = (
        (
            await session.execute(
                select(Registration)
                .where(Registration.event_id == event.id)
                .order_by(Registration.created_at)
            )
        )
        .scalars()
        .all()
    )
    rows = []
    for registration in registrations:
        participant = await session.get(User, registration.user_id)
        email = (
            (
                await session.execute(
                    select(UserIdentity.identifier).where(
                        UserIdentity.user_id == registration.user_id,
                        UserIdentity.channel == "email",
                    )
                )
            )
            .scalars()
            .first()
        )
        roles = (
            (
                await session.execute(
                    select(EventUserRole.role).where(
                        EventUserRole.event_id == event.id,
                        EventUserRole.user_id == registration.user_id,
                    )
                )
            )
            .scalars()
            .all()
        )
        rows.append(
            {
                "user_id": registration.user_id,
                "email": email or "",
                "nom_affiche": (participant.display_name if participant else "") or "",
                "roles_evenement": "+".join(sorted(roles)),
                "statut_inscription": registration.status,
                "montant_du_eur": f"{registration.amount_due_cents / 100:.2f}",
                "montant_paye_eur": f"{registration.amount_paid_cents / 100:.2f}",
                "date_inscription": registration.created_at.strftime("%Y-%m-%d %H:%M"),
                "form_answers": registration.form_answers or {},
            }
        )

    csv_text = registrations_service.build_registrations_csv(event.form_schema or [], rows)
    return Response(
        content=csv_text.encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="inscrits-{event.slug}.csv"',
        },
    )
