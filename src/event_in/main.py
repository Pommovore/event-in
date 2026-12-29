"""Point d'entrée FastAPI de l'application Event-In."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates

from event_in import __version__
from event_in.channels.email import EmailChannel
from event_in.config import Settings, get_settings
from event_in.database import build_engine, build_session_factory, check_database
from event_in.dependencies import get_current_user
from event_in.models.user import User
from event_in.routers import auth as auth_router
from event_in.security import generate_csrf_pair, set_csrf_cookie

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
    )
    app.include_router(auth_router.router)

    @app.get("/", response_class=HTMLResponse)
    async def index(
        request: Request,
        current_user: User | None = Depends(get_current_user),
    ) -> HTMLResponse:
        """Page d'accueil : état connecté (email + rôle) ou lien de connexion."""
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
