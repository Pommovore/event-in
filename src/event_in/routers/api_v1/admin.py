"""API JSON v1 — console d'administration (approbations, utilisateurs, éditeur, participants)."""

import logging
import uuid
from datetime import UTC

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response, UploadFile, status
from sqlalchemy import and_, delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from event_in.dependencies import (
    get_session,
    require_admin,
    require_console_access,
    require_event_admin,
)
from event_in.models.events import Event, EventPricingTier, EventUserRole
from event_in.models.payments import Payment
from event_in.models.registrations import Registration
from event_in.models.user import User, UserIdentity
from event_in.routers.admin import _pending_events
from event_in.routers.api_v1.deps import check_csrf
from event_in.schemas.admin import (
    AdminDashboardOut,
    AdminEventDetailOut,
    AdminUserListOut,
    AdminUserOut,
    AdminUserPatch,
    ApprovalComment,
    ApprovalDecisionOut,
    ApprovalOut,
    ApprovalsOut,
    EventAdminPatch,
    EventDeletedOut,
    EventOut,
    FormSchemaRequest,
    FormSchemaResponse,
    PricingTierOut,
    ThemeOut,
    TierCreateRequest,
    TierPatchRequest,
)
from event_in.schemas.auth import OkResponse
from event_in.schemas.registrations import (
    DecisionRequest,
    InviteOut,
    InviteRequest,
    RegistrationAdminOut,
    RegistrationDeletedOut,
    RegistrationListOut,
    RegistrationOut,
    RegistrationStats,
    RoleActionRequest,
)
from event_in.services import admin as admin_service
from event_in.services import auth as auth_service
from event_in.services import events as events_service
from event_in.services import invitations
from event_in.services import media as media_service
from event_in.services import registrations as registrations_service

router = APIRouter(prefix="/admin", tags=["api-v1-admin"])
logger = logging.getLogger(__name__)


async def _load_event(session: AsyncSession, event_id: uuid.UUID) -> Event:
    """Charge l'événement ; 404 s'il n'existe pas."""
    event = await session.get(Event, event_id)
    if event is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Événement introuvable.")
    return event


# ------------------------------------------------------------------ Tableau de bord


@router.get("/dashboard", response_model=AdminDashboardOut)
async def dashboard(
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_console_access),
) -> AdminDashboardOut:
    """Événements gérés (tous pour un admin global, sinon ses événements) + rôle de l'appelant."""
    events = await admin_service.managed_events(session, user)
    return AdminDashboardOut(
        events=[EventOut.model_validate(e) for e in events],
        is_super_admin=user.global_role == "super-admin",
        is_admin=user.global_role in ("super-admin", "admin"),
    )


# ------------------------------------------------------------- Approbations


@router.get("/approvals", response_model=ApprovalsOut)
async def approvals(
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_admin),
) -> ApprovalsOut:
    """File d'approbation des événements proposés."""
    pending = await _pending_events(session)
    return ApprovalsOut(
        pending=[
            ApprovalOut(event=EventOut.model_validate(event), creator_email=email)
            for event, email in pending
        ]
    )


@router.post("/events/{event_id}/approve", response_model=ApprovalDecisionOut)
async def approve(
    request: Request,
    event_id: uuid.UUID,
    body: ApprovalComment | None = None,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_admin),
) -> ApprovalDecisionOut:
    """Approuve un événement : publié + créateur nommé event-admin.

    Corps JSON optionnel `{"comment": "..."}` (ou `{"reason": "..."}`) : le
    commentaire est tracé dans la réponse et les journaux ; aucun corps reste
    accepté (rétrocompatibilité).
    """
    check_csrf(request)
    comment = body.resolved() if body is not None else None
    event = await _load_event(session, event_id)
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
    await session.refresh(event)
    logger.info(
        "Événement %s approuvé par %s (commentaire : %s)",
        event.id,
        admin.id,
        comment or "—",
    )
    return ApprovalDecisionOut(
        **EventOut.model_validate(event).model_dump(), decision_comment=comment
    )


@router.post("/events/{event_id}/reject", response_model=ApprovalDecisionOut)
async def reject(
    request: Request,
    event_id: uuid.UUID,
    body: ApprovalComment | None = None,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_admin),
) -> ApprovalDecisionOut:
    """Refuse un événement proposé.

    Corps JSON optionnel `{"reason": "..."}` (ou `{"comment": "..."}`) : le
    motif est tracé dans la réponse et les journaux ; aucun corps reste accepté.
    """
    check_csrf(request)
    comment = body.resolved() if body is not None else None
    event = await _load_event(session, event_id)
    event.status = "rejected"
    await session.commit()
    await session.refresh(event)
    logger.info(
        "Événement %s refusé par %s (motif : %s)",
        event.id,
        admin.id,
        comment or "—",
    )
    return ApprovalDecisionOut(
        **EventOut.model_validate(event).model_dump(), decision_comment=comment
    )


# ------------------------------------------------------- Gestion utilisateurs


async def _user_rows(session: AsyncSession) -> list[AdminUserOut]:
    """Utilisateurs avec leur email de contact (jointure externe)."""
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
    return [
        AdminUserOut(
            id=user.id,
            global_role=user.global_role,
            display_name=user.display_name,
            is_active=user.is_active,
            created_at=user.created_at,
            email=email,
        )
        for user, email in rows
    ]


@router.get("/users", response_model=AdminUserListOut)
async def users(
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_admin),
) -> AdminUserListOut:
    """Liste des utilisateurs."""
    return AdminUserListOut(users=await _user_rows(session))


@router.patch("/users/{user_id}", response_model=AdminUserOut)
async def update_user(
    request: Request,
    user_id: uuid.UUID,
    body: AdminUserPatch,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_admin),
) -> AdminUserOut:
    """Édite rôle/nom/activation selon les droits de l'acteur (mêmes règles que le HTML).

    - `super-admin` : tous les utilisateurs, tous les rôles ; protège le dernier
      super-admin actif (rétrogradation et désactivation refusées).
    - `admin` : uniquement les `user`, jamais de promotion (403).
    """
    check_csrf(request)
    target = await session.get(User, user_id)
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Utilisateur introuvable."
        )
    if not admin_service.admin_may_edit_target(admin, target):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Un admin ne peut modifier que des utilisateurs 'user'.",
        )

    new_role = target.global_role
    if body.global_role is not None and body.global_role != target.global_role:
        if admin.global_role != "super-admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Seul un super-admin peut attribuer admin/super-admin.",
            )
        new_role = body.global_role

    active = target.is_active if body.is_active is None else body.is_active
    if (
        target.global_role == "super-admin"
        and (new_role != "super-admin" or not active)
        and await admin_service.count_active_super_admins(session) <= 1
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Impossible de rétrograder ou désactiver le dernier super-admin actif.",
        )

    target.global_role = new_role
    target.is_active = active
    if body.display_name is not None:
        target.display_name = body.display_name.strip() or None
    await session.commit()
    await session.refresh(target)

    email = (
        (
            await session.execute(
                select(UserIdentity.identifier).where(
                    UserIdentity.user_id == target.id, UserIdentity.channel == "email"
                )
            )
        )
        .scalars()
        .first()
    )
    return AdminUserOut(
        id=target.id,
        global_role=target.global_role,
        display_name=target.display_name,
        is_active=target.is_active,
        created_at=target.created_at,
        email=email,
    )


# --------------------------------------------------------- Éditeur d'événement


async def _tiers_of(session: AsyncSession, event_id: uuid.UUID) -> list[EventPricingTier]:
    return list(
        (
            await session.execute(
                select(EventPricingTier)
                .where(EventPricingTier.event_id == event_id)
                .order_by(EventPricingTier.sort_order, EventPricingTier.price_cents)
            )
        )
        .scalars()
        .all()
    )


@router.get("/events/{event_id}", response_model=AdminEventDetailOut)
async def event_detail(
    event_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_event_admin),
) -> AdminEventDetailOut:
    """Événement complet (avec `updated_at` pour le contrôle optimiste), paliers, schéma, thème."""
    event = await _load_event(session, event_id)
    tiers = await _tiers_of(session, event.id)
    return AdminEventDetailOut(
        event=EventOut.model_validate(event),
        pricing_tiers=[PricingTierOut.model_validate(t) for t in tiers],
        form_schema=event.form_schema or [],
        theme_config=event.theme_config or {},
    )


@router.patch("/events/{event_id}", response_model=EventOut)
async def update_event(
    request: Request,
    event_id: uuid.UUID,
    body: EventAdminPatch,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_event_admin),
) -> EventOut:
    """Édite un événement avec contrôle de concurrence optimiste.

    Si `expected_updated_at` est fourni et diffère de l'`updated_at` courant en base,
    la modification est refusée par un `409 Conflict` (un autre éditeur a gagné).
    """
    check_csrf(request)
    event = await _load_event(session, event_id)

    if body.expected_updated_at is not None:
        expected = body.expected_updated_at
        if expected.tzinfo is None:
            expected = expected.replace(tzinfo=UTC)
        current = event.updated_at
        if current.tzinfo is None:
            current = current.replace(tzinfo=UTC)
        if expected != current:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "L'événement a été modifié entre-temps "
                    f"(expected_updated_at={expected.isoformat()}, "
                    f"updated_at={current.isoformat()}). Recharger avant de renvoyer."
                ),
            )

    if body.title is not None:
        title = body.title.strip()
        if not title:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="Le titre est requis."
            )
        event.title = title
    if body.description is not None:
        event.description = body.description.strip() or None
    if body.visibility is not None:
        event.visibility = body.visibility
    if body.starts_at is not None:
        event.starts_at = body.starts_at
    if body.ends_at is not None:
        event.ends_at = body.ends_at
    if body.manual_validation_only is not None:
        event.manual_validation_only = body.manual_validation_only
    if "max_registrations" in body.model_fields_set:
        # `null` explicite = limite supprimée ; champ absent = inchangé.
        event.max_registrations = body.max_registrations

    await session.commit()
    await session.refresh(event)
    return EventOut.model_validate(event)


@router.delete("/events/{event_id}", response_model=EventDeletedOut)
async def delete_event(
    request: Request,
    event_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_event_admin),
) -> EventDeletedOut:
    """Supprime définitivement un événement et toutes ses données liées.

    Réservé à `super-admin`, `admin` ou `event-admin` de CET événement
    (`require_event_admin`) ; 404 si l'événement n'existe pas. Sont supprimés
    dans une seule transaction : paiements, inscriptions, paliers, rôles, puis
    l'événement lui-même. Le dossier média sur disque est nettoyé ensuite.
    """
    check_csrf(request)
    await _load_event(session, event_id)
    title = await events_service.delete_event_cascade(session, event_id)
    settings = request.app.state.settings
    media_removed = media_service.delete_event_media(settings.upload_dir, event_id)
    logger.info(
        "Événement %s (%s) supprimé par %s (médias retirés : %s)",
        event_id,
        title,
        user.id,
        media_removed,
    )
    return EventDeletedOut(ok=True, deleted_event_id=event_id, title=title)


@router.post("/events/{event_id}/tiers", response_model=PricingTierOut, status_code=201)
async def tier_add(
    request: Request,
    event_id: uuid.UUID,
    body: TierCreateRequest,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_event_admin),
) -> PricingTierOut:
    """Ajoute un palier tarifaire."""
    check_csrf(request)
    event = await _load_event(session, event_id)
    tier = EventPricingTier(
        event_id=event.id,
        name=body.name.strip(),
        description=body.description,
        price_cents=body.price_cents,
        sort_order=body.sort_order,
    )
    session.add(tier)
    await session.commit()
    await session.refresh(tier)
    return PricingTierOut.model_validate(tier)


@router.patch("/events/{event_id}/tiers/{tier_id}", response_model=PricingTierOut)
async def tier_update(
    request: Request,
    event_id: uuid.UUID,
    tier_id: uuid.UUID,
    body: TierPatchRequest,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_event_admin),
) -> PricingTierOut:
    """Met à jour un palier (nom, prix, ordre, activation)."""
    check_csrf(request)
    event = await _load_event(session, event_id)
    tier = (
        await session.execute(
            select(EventPricingTier).where(
                EventPricingTier.id == tier_id, EventPricingTier.event_id == event.id
            )
        )
    ).scalar_one_or_none()
    if tier is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Palier introuvable.")

    if body.name is not None:
        tier.name = body.name.strip()
    if body.price_cents is not None:
        tier.price_cents = body.price_cents
    if body.sort_order is not None:
        tier.sort_order = body.sort_order
    if body.is_active is not None:
        tier.is_active = body.is_active
    await session.commit()
    await session.refresh(tier)
    return PricingTierOut.model_validate(tier)


@router.put("/events/{event_id}/form-schema", response_model=FormSchemaResponse)
async def form_schema_save(
    request: Request,
    event_id: uuid.UUID,
    body: FormSchemaRequest,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_event_admin),
) -> FormSchemaResponse:
    """Valide (Pydantic) et enregistre le formulaire dynamique ; l'ordre du tableau fait l'ordre."""
    check_csrf(request)
    event = await _load_event(session, event_id)
    event.form_schema = [field.model_dump() for field in body.fields]
    await session.commit()
    return FormSchemaResponse(fields=event.form_schema)


@router.post("/events/{event_id}/theme", response_model=ThemeOut)
async def theme_save(
    request: Request,
    event_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_event_admin),
    primary_color: str = Form(""),
    bg_color: str = Form(""),
    text_color: str = Form(""),
    icon: UploadFile | None = None,
    banner: UploadFile | None = None,
) -> ThemeOut:
    """Décoration en `multipart/form-data` (CSRF par l'en-tête) : couleurs hex + images sûres."""
    check_csrf(request)
    event = await _load_event(session, event_id)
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
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Couleur invalide pour {field_name} : {value} (#RRGGBB)",
            )
        theme[field_name] = value.lower()

    for slot, upload in (("logo_filename", icon), ("banner_filename", banner)):
        if upload is not None and upload.filename:
            try:
                theme[slot] = await media_service.save_image_upload(
                    upload, settings.upload_dir, event.id, settings.max_upload_size_mb
                )
            except media_service.MediaError as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
                ) from exc

    event.theme_config = theme
    await session.commit()
    return ThemeOut.model_validate(theme)


# ------------------------------------------- Invitations, participants & export


async def _registration_rows(session: AsyncSession, event_id: uuid.UUID) -> list[dict]:
    """Lignes participants : inscription + email + nom affiché + rôles cumulés."""
    registrations = (
        (
            await session.execute(
                select(Registration)
                .where(Registration.event_id == event_id)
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
                        EventUserRole.event_id == event_id,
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
                "email": email,
                "display_name": participant.display_name if participant else None,
                "roles": sorted(roles),
            }
        )
    return rows


@router.get("/events/{event_id}/registrations", response_model=RegistrationListOut)
async def registrations_list(
    event_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_event_admin),
) -> RegistrationListOut:
    """Liste des participants/invités : rôles cumulés, statuts, montants, réponses.

    La réponse inclut un objet `stats` agrégé (total, confirmés, somme et moyenne
    versées en centimes) pour l'écran Statistiques.
    """
    await _load_event(session, event_id)
    rows = await _registration_rows(session, event_id)
    return RegistrationListOut(
        registrations=[
            RegistrationAdminOut(
                **RegistrationOut.model_validate(row["registration"]).model_dump(),
                email=row["email"],
                display_name=row["display_name"],
                roles=row["roles"],
            )
            for row in rows
        ],
        stats=RegistrationStats(
            **await registrations_service.registration_stats(session, event_id)
        ),
    )


@router.delete(
    "/events/{event_id}/registrations/{registration_id}",
    response_model=RegistrationDeletedOut,
)
async def delete_registration(
    request: Request,
    event_id: uuid.UUID,
    registration_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_event_admin),
) -> RegistrationDeletedOut:
    """Supprime un participant de l'événement.

    Réservé à `super-admin`, `admin` ou `event-admin` de CET événement
    (`require_event_admin`, CSRF par en-tête). Sont supprimés dans une seule
    transaction : les `payments` rattachés, la `Registration`, puis les
    `EventUserRole` de cet utilisateur pour cet événement. L'utilisateur
    lui-même est conservé.
    """
    check_csrf(request)
    event = await _load_event(session, event_id)
    registration = await session.get(Registration, registration_id)
    if registration is None or registration.event_id != event.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Inscription introuvable."
        )
    participant_id = registration.user_id
    await session.execute(delete(Payment).where(Payment.registration_id == registration.id))
    await session.delete(registration)
    await session.execute(
        delete(EventUserRole).where(
            EventUserRole.event_id == event.id,
            EventUserRole.user_id == participant_id,
        )
    )
    await session.commit()
    logger.info(
        "Participant %s (inscription %s) retiré de l'événement %s par %s",
        participant_id,
        registration_id,
        event.id,
        user.id,
    )
    return RegistrationDeletedOut(
        ok=True, deleted_registration_id=registration_id, user_id=participant_id
    )


@router.post("/events/{event_id}/invite", response_model=InviteOut)
async def invite_participant(
    request: Request,
    event_id: uuid.UUID,
    body: InviteRequest,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_event_admin),
) -> InviteOut:
    """Invite un participant : pré-crée le compte si l'email est inconnu (rôles `invited-*`)."""
    check_csrf(request)
    event = await _load_event(session, event_id)
    settings = request.app.state.settings

    channel = request.app.state.channels.get("email")
    if channel is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Canal courriel non configuré.",
        )
    try:
        identifier = channel.normalize_identifier(body.email)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Adresse courriel invalide : {body.email}",
        ) from exc

    roles = sorted(set(body.roles))
    if not roles or not set(roles) <= set(invitations.INVITABLE_ROLES):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Rôles invalides : choisir parmi {invitations.INVITABLE_ROLES}.",
        )
    if body.amount_cents < 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Le montant ne peut pas être négatif."
        )

    invited_user, is_new_user = await invitations.invite_user(
        session, settings, event.id, identifier, roles, body.amount_cents, user.id
    )
    if is_new_user:
        raw_token = await auth_service.create_auth_token(session, "email", identifier, settings)
        link = f"{settings.app_base_url}/auth/verify?token={raw_token}"
        await channel.send_verification(identifier, link)

    registration = await registrations_service.get_registration(session, event.id, invited_user.id)
    return InviteOut(
        user_id=invited_user.id,
        email=identifier,
        is_new_user=is_new_user,
        registration_status=registration.status if registration else "invited",
    )


@router.post(
    "/events/{event_id}/registrations/{registration_id}/decision", response_model=RegistrationOut
)
async def registration_decision(
    request: Request,
    event_id: uuid.UUID,
    registration_id: uuid.UUID,
    body: DecisionRequest,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_event_admin),
) -> RegistrationOut:
    """Valide (`confirmed`) ou refuse (`rejected`) une inscription ; renseigne `decided_by`."""
    check_csrf(request)
    event = await _load_event(session, event_id)
    if body.decision not in ("confirmed", "rejected"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Décision invalide.")
    registration = await session.get(Registration, registration_id)
    if registration is None or registration.event_id != event.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Inscription introuvable."
        )
    registration.status = body.decision
    registration.decided_by = user.id
    await session.commit()
    await session.refresh(registration)
    return RegistrationOut.model_validate(registration)


@router.post("/events/{event_id}/roles", response_model=OkResponse)
async def manage_roles(
    request: Request,
    event_id: uuid.UUID,
    body: RoleActionRequest,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_event_admin),
) -> OkResponse:
    """Attribue ou retire un rôle d'événement.

    Règle stricte : nommer un co-`event-admin` exige que son inscription soit
    `confirmed` (400 sinon).
    """
    check_csrf(request)
    event = await _load_event(session, event_id)
    if body.role not in invitations.INVITABLE_ROLES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=f"Rôle invalide : {body.role}."
        )
    if body.action not in ("add", "remove"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Action invalide.")
    if await session.get(User, body.target_user_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Utilisateur introuvable."
        )

    if body.action == "add" and body.role == "event-admin":
        registration = await registrations_service.get_registration(
            session, event.id, body.target_user_id
        )
        if registration is None or registration.status != "confirmed":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Un co-event-admin doit avoir une inscription confirmée.",
            )

    if body.action == "add":
        await events_service.assign_event_role(
            session, event.id, body.target_user_id, body.role, user.id
        )
    else:
        existing = (
            await session.execute(
                select(EventUserRole).where(
                    EventUserRole.event_id == event.id,
                    EventUserRole.user_id == body.target_user_id,
                    EventUserRole.role == body.role,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            await session.delete(existing)
    await session.commit()
    return OkResponse(ok=True)


@router.get("/events/{event_id}/export.csv")
async def export_csv(
    event_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_event_admin),
) -> Response:
    """Export CSV `utf-8-sig` des inscrits, colonnes dynamiques et anti-injection."""
    event = await _load_event(session, event_id)
    rows = []
    for row in await _registration_rows(session, event.id):
        registration = row["registration"]
        rows.append(
            {
                "user_id": registration.user_id,
                "email": row["email"] or "",
                "nom_affiche": row["display_name"] or "",
                "roles_evenement": "+".join(row["roles"]),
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
