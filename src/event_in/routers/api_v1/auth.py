"""API JSON v1 — authentification passwordless (CSRF par en-tête `X-CSRF-Token`)."""

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from event_in.dependencies import get_current_user, get_session
from event_in.routers.api_v1.deps import check_csrf, client_ip, user_out
from event_in.schemas.auth import (
    CsrfTokenResponse,
    LoginRequest,
    MessageResponse,
    OkResponse,
    UserResponse,
    VerifyRequest,
)
from event_in.security import generate_csrf_pair, set_csrf_cookie
from event_in.services import auth as auth_service

router = APIRouter(prefix="/auth", tags=["api-v1-auth"])


@router.get("/csrf", response_model=CsrfTokenResponse)
async def csrf_token(request: Request, response: Response) -> CsrfTokenResponse:
    """Pose le cookie CSRF et retourne le jeton signé à renvoyer dans `X-CSRF-Token`."""
    settings = request.app.state.settings
    raw, token = generate_csrf_pair(settings.app_secret_key)
    set_csrf_cookie(response, settings, raw)
    return CsrfTokenResponse(csrf_token=token)


@router.get("/me", response_model=UserResponse)
async def me(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> UserResponse:
    """Utilisateur connecté, ou `{"user": null}` (toujours 200)."""
    user = await get_current_user(request, session)
    if user is None:
        return UserResponse(user=None)
    return UserResponse(user=await user_out(session, user))


@router.post("/login", response_model=MessageResponse)
async def login(
    request: Request,
    body: LoginRequest,
    session: AsyncSession = Depends(get_session),
) -> MessageResponse:
    """Envoie un lien de vérification ; anti-brute-force par (IP, identifiant)."""
    settings = request.app.state.settings
    check_csrf(request)

    channel_obj = request.app.state.channels.get(body.channel)
    if channel_obj is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Canal inconnu.")
    try:
        identifier = channel_obj.normalize_identifier(body.identifier)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Identifiant invalide."
        ) from exc

    limiter = request.app.state.login_rate_limiter
    rate_key = f"{client_ip(request)}:{identifier}"
    if not limiter.allow(rate_key, settings.login_rate_limit_per_minute):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Trop de tentatives de connexion. Réessayez plus tard.",
            headers={"Retry-After": str(limiter.retry_after_seconds(rate_key))},
        )

    raw_token = await auth_service.create_auth_token(
        session, channel_obj.name, identifier, settings
    )
    link = f"{settings.app_base_url}/auth/verify?token={raw_token}"
    await channel_obj.send_verification(identifier, link)
    return MessageResponse(
        message="Un lien de vérification a été envoyé ; il est à usage unique et expire vite."
    )


@router.post("/verify", response_model=UserResponse)
async def verify(
    request: Request,
    body: VerifyRequest,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> UserResponse:
    """Consomme le jeton reçu, crée la session et dépose le cookie de connexion."""
    settings = request.app.state.settings
    auth_token = await auth_service.consume_auth_token(session, body.token)
    if auth_token is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Jeton invalide, déjà utilisé ou expiré.",
        )
    user = await auth_service.verify_identity_and_get_user(
        session, auth_token.channel, auth_token.identifier
    )
    raw_session = await auth_service.create_user_session(session, user, settings)
    response.set_cookie(
        settings.session_cookie_name,
        raw_session,
        max_age=settings.session_ttl_seconds,
        httponly=True,
        samesite="lax",
        secure=settings.app_env == "production",
    )
    return UserResponse(user=await user_out(session, user))


@router.post("/logout", response_model=OkResponse)
async def logout(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> OkResponse:
    """Supprime la session en base et retire le cookie de connexion."""
    settings = request.app.state.settings
    check_csrf(request)
    raw_session = request.cookies.get(settings.session_cookie_name)
    if raw_session:
        await auth_service.delete_user_session(session, raw_session)
    response.delete_cookie(settings.session_cookie_name)
    return OkResponse(ok=True)
