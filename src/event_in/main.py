"""Point d'entrée FastAPI de l'application Event-In."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession

from event_in import __version__
from event_in.config import Settings, get_settings
from event_in.database import build_engine, build_session_factory, check_database

TEMPLATES_DIR = Path(__file__).parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Dépendance FastAPI : fournit une session asynchrone liée à la requête."""
    session_factory = request.app.state.session_factory
    async with session_factory() as session:
        yield session


def create_app(settings: Settings | None = None) -> FastAPI:
    """Fabrique l'application (les réglages peuvent être injectés pour les tests)."""
    app_settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.engine = build_engine(app_settings.database_url)
        app.state.session_factory = build_session_factory(app.state.engine)
        yield
        await app.state.engine.dispose()

    app = FastAPI(
        title=app_settings.app_name,
        version=__version__,
        lifespan=lifespan,
    )

    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request) -> HTMLResponse:
        """Page d'accueil (espace réservé du Lot 0)."""
        return templates.TemplateResponse(
            request,
            "index.html",
            {"app_name": app_settings.app_name, "app_env": app_settings.app_env},
        )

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
