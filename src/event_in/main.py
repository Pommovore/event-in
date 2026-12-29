"""Point d'entrée FastAPI de l'application Event-In."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from event_in import __version__
from event_in.channels.email import EmailChannel
from event_in.config import Settings, get_settings
from event_in.database import build_engine, build_session_factory, check_database
from event_in.dependencies import get_current_user, get_session
from event_in.models.events import Event, EventUserRole
from event_in.models.registrations import Registration
from event_in.models.user import User
from event_in.routers import admin as admin_router
from event_in.routers import api_v1
from event_in.routers import auth as auth_router
from event_in.routers import events as events_router
from event_in.routers import payments as payments_router
from event_in.security import generate_csrf_pair, set_csrf_cookie
from event_in.services.media import register_media_route
from event_in.services.rate_limit import SlidingWindowRateLimiter

TEMPLATES_DIR = Path(__file__).parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def create_app(settings: Settings | None = None) -> FastAPI:
    """Fabrique l'application (les réglages peuvent être injectés pour les tests)."""
    app_settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = app_settings
        app.state.engine = build_engine(app_settings.database_url)
        app.state.session_factory = build_session_factory(app.state.engine)
        app.state.channels = {"email": EmailChannel(app_settings)}
        yield
        await app.state.engine.dispose()

    app = FastAPI(
        title=app_settings.app_name,
        version=__version__,
        lifespan=lifespan,
        # En production, aucune exposition publique du plan d'API (OpenAPI/Docs).
        docs_url=None if app_settings.app_env == "production" else "/docs",
        redoc_url=None if app_settings.app_env == "production" else "/redoc",
        openapi_url=None if app_settings.app_env == "production" else "/openapi.json",
    )
    app.state.login_rate_limiter = SlidingWindowRateLimiter()

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        """En-têtes de sécurité HTTP sur toutes les réponses."""
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
        )
        return response

    app.include_router(auth_router.router)
    app.include_router(events_router.router)
    app.include_router(admin_router.router)
    app.include_router(payments_router.router)
    app.include_router(api_v1.router)
    register_media_route(app)

    @app.get("/", response_class=HTMLResponse)
    async def index(
        request: Request,
        session: AsyncSession = Depends(get_session),
        current_user: User | None = Depends(get_current_user),
    ) -> HTMLResponse:
        """Accueil : événements publics publiés, événements personnels, administration."""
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

        my_events = []
        is_admin = False
        if current_user is not None:
            is_admin = current_user.global_role in ("super-admin", "admin")
            my_events = (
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

        user_email = None
        if current_user is not None:
            user_email = next(
                (i.identifier for i in current_user.identities if i.channel == "email"),
                None,
            )
        csrf_raw, csrf_token = generate_csrf_pair(app_settings.app_secret_key)
        response = templates.TemplateResponse(
            request,
            "index.html",
            {
                "app_name": app_settings.app_name,
                "app_env": app_settings.app_env,
                "current_user": current_user,
                "user_email": user_email,
                "csrf_token": csrf_token,
                "public_events": public_events,
                "my_events": my_events,
                "is_admin": is_admin,
            },
        )
        set_csrf_cookie(response, app_settings, csrf_raw)
        return response

    @app.get("/health")
    async def health(request: Request) -> JSONResponse:
        """Vérification de vie : répond 200 si PostgreSQL est joignable, 503 sinon."""
        db_up = await check_database(request.app.state.engine)
        return JSONResponse(
            status_code=200 if db_up else 503,
            content={
                "status": "ok" if db_up else "degraded",
                "database": "up" if db_up else "down",
            },
        )

    return app


app = create_app()
