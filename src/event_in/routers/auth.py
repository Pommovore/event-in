"""Routes d'authentification passwordless (lien de vérification par courriel)."""

from pathlib import Path

from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession

from event_in.config import Settings
from event_in.dependencies import get_session
from event_in.security import (
    CSRF_COOKIE_NAME,
    generate_csrf_pair,
    set_csrf_cookie,
    validate_csrf,
)
from event_in.services import auth as auth_service

router = APIRouter(prefix="/auth", tags=["auth"])
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent.parent / "templates"))


def _settings(request: Request) -> Settings:
    """Réglages applicatifs portés par l'app (injectables en test)."""
    return request.app.state.settings


@router.get("/login", response_class=HTMLResponse)
async def login_form(request: Request) -> HTMLResponse:
    """Formulaire de connexion (choix du canal + adresse)."""
    settings = _settings(request)
    csrf_raw, csrf_token = generate_csrf_pair(settings.app_secret_key)
    response = templates.TemplateResponse(
        request,
        "auth/login.html",
        {"app_name": settings.app_name, "csrf_token": csrf_token},
    )
    set_csrf_cookie(response, settings, csrf_raw)
    return response


@router.post("/login", response_class=HTMLResponse)
async def login_submit(
    request: Request,
    session: AsyncSession = Depends(get_session),
    channel: str = Form("email"),
    email: str = Form(""),
    csrf_token: str = Form(""),
) -> HTMLResponse:
    """Envoie un lien de vérification ; réponse toujours identique (anti-énumération)."""
    settings = _settings(request)
    if not validate_csrf(
        settings.app_secret_key, request.cookies.get(CSRF_COOKIE_NAME), csrf_token
    ):
        raise HTTPException(status_code=403, detail="Jeton CSRF invalide.")

    channel_obj = request.app.state.channels.get(channel)
    identifier = ""
    if channel_obj is not None:
        try:
            identifier = channel_obj.normalize_identifier(email)
        except ValueError:
            identifier = ""

    # Anti-brute-force : fenêtre glissante par (IP, adresse) ; 0 = désactivé.
    client_ip = request.headers.get("x-forwarded-for", "").split(",")[0].strip() or (
        request.client.host if request.client else "unknown"
    )
    limiter = request.app.state.login_rate_limiter
    rate_key = f"{client_ip}:{identifier or email}"
    if not limiter.allow(rate_key, settings.login_rate_limit_per_minute):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Trop de tentatives de connexion. Réessayez plus tard.",
            headers={"Retry-After": str(limiter.retry_after_seconds(rate_key))},
        )

    if channel_obj is not None and identifier:
        raw_token = await auth_service.create_auth_token(
            session, channel_obj.name, identifier, settings
        )
        link = f"{settings.app_base_url}/auth/verify?token={raw_token}"
        await channel_obj.send_verification(identifier, link)

    # Message générique : ne révèle jamais si l'adresse est connue ou non.
    return templates.TemplateResponse(
        request,
        "auth/sent.html",
        {"app_name": settings.app_name},
    )


@router.get("/verify")
async def verify(
    request: Request,
    token: str,
    session: AsyncSession = Depends(get_session),
) -> RedirectResponse:
    """Valide le jeton reçu, crée la session et dépose le cookie de connexion."""
    settings = _settings(request)
    auth_token = await auth_service.consume_auth_token(session, token)
    if auth_token is None:
        return templates.TemplateResponse(
            request,
            "auth/invalid_token.html",
            {"app_name": settings.app_name},
            status_code=400,
        )

    user = await auth_service.verify_identity_and_get_user(
        session, auth_token.channel, auth_token.identifier
    )
    raw_session = await auth_service.create_user_session(session, user, settings)

    response = RedirectResponse(url="/", status_code=303)
    response.set_cookie(
        settings.session_cookie_name,
        raw_session,
        max_age=settings.session_ttl_seconds,
        httponly=True,
        samesite="lax",
        secure=settings.app_env == "production",
    )
    return response


@router.post("/logout")
async def logout(
    request: Request,
    session: AsyncSession = Depends(get_session),
    csrf_token: str = Form(""),
) -> RedirectResponse:
    """Supprime la session en base et retire le cookie de connexion."""
    settings = _settings(request)
    if not validate_csrf(
        settings.app_secret_key, request.cookies.get(CSRF_COOKIE_NAME), csrf_token
    ):
        raise HTTPException(status_code=403, detail="Jeton CSRF invalide.")

    raw_session = request.cookies.get(settings.session_cookie_name)
    if raw_session:
        await auth_service.delete_user_session(session, raw_session)

    response = RedirectResponse(url="/", status_code=303)
    response.delete_cookie(settings.session_cookie_name)
    return response
