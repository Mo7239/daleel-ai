"""The FastAPI application.

Run it:   uvicorn daleel.api.app:create_app --factory --reload --port 8000
Everything lives under /api/v1. The chat also needs the 5 MCP servers running (python -m scripts.run_mcp <name>);
if the agent can't start (Redis without JSON + Search, no OpenAI key) the API still runs and /chat answers 503.
Unit photos and videos are served at /media (settings.media), outside /api/v1.
CORS allows only API__ALLOWED_ORIGINS, with credentials (the refresh cookie).
/api/docs exists only locally (never in staging/production).
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import PurePosixPath

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.types import Scope

from daleel.agent.chat import ChatService
from daleel.agent.wiring import SHUTDOWN_DRAIN_S, open_agent
from daleel.api.container import Container, build_container
from daleel.api.cookies import API_PREFIX
from daleel.api.deps import CAPTCHA_HEADER
from daleel.api.errors import install_error_handlers
from daleel.api.middleware import REQUEST_ID_HEADER, RequestContext
from daleel.api.routes import (
    auth,
    bookings,
    chat,
    customers_desk,
    docs_desk,
    health,
    insights,
    lead_score,
    masterplan,
    me,
    offers_desk,
    prices_desk,
    projects,
    recommendations,
    requests_desk,
    staff_auth,
    support,
    team,
    tours,
    units,
    units_desk,
    viewings_board,
)
from daleel.core.config import Environment, Settings, get_settings
from daleel.core.logging import configure_logging, get_logger
from daleel.services.lead_score import LeadScoreRunner
from daleel.services.media import LocalMediaStore

log = get_logger(__name__)


def create_app(settings: Settings | None = None, container: Container | None = None,
               chat_service: ChatService | None = None) -> FastAPI:
    """`container` and `chat_service` are for tests (already wired to the test DB / Redis / a scripted model);
    production builds both at startup."""
    settings = settings or get_settings()
    public_docs = settings.api.docs and settings.app.env not in (Environment.STAGING, Environment.PRODUCTION)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if container is not None:
            yield
            return
        configure_logging(settings)
        built = build_container(settings)
        await built.db.ping()                                   # fail at startup, not on the first customer
        app.state.container = built
        async with AsyncExitStack() as stack:                   # closed in reverse: chat, agent, then the container
            stack.push_async_callback(built.close)
            scorer = LeadScoreRunner(built.lead_score, settings.lead_score.every_minutes)   # the hourly lead score
            scorer.start()
            stack.push_async_callback(scorer.stop)
            app.state.chat = await _start_chat(stack, settings, built)
            log.info("api_started", env=settings.app.env.value, chat=app.state.chat is not None)
            yield

    app = FastAPI(title="Daleel AI", version="1", lifespan=lifespan, redoc_url=None,
                  docs_url="/api/docs" if public_docs else None,
                  openapi_url="/api/openapi.json" if public_docs else None)
    if container is not None:
        app.state.container = container
        app.state.chat = chat_service
    app.add_middleware(RequestContext)
    app.add_middleware(CORSMiddleware, allow_origins=settings.api.allowed_origins, allow_credentials=True,
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                       allow_headers=["Authorization", "Content-Type", REQUEST_ID_HEADER, CAPTCHA_HEADER],
                       expose_headers=[REQUEST_ID_HEADER, "Retry-After"])
    install_error_handlers(app)
    for router in (health.router, auth.router, staff_auth.router, chat.router, units.router, bookings.router,
                   me.router, recommendations.router, team.router, requests_desk.router,
                   viewings_board.router, customers_desk.customers, customers_desk.reminders,
                   units_desk.router, prices_desk.router, offers_desk.router, offers_desk.public, docs_desk.router,
                   support.customer, support.staff, projects.router, tours.staff, tours.public,
                   masterplan.public, masterplan.staff, insights.router,
                   lead_score.router):
        app.include_router(router, prefix=API_PREFIX)
    media_dir = LocalMediaStore(settings.media).ensure_root()
    app.mount(settings.media.public_path, MediaFiles(directory=media_dir), name="media")
    return app


async def _start_chat(stack: AsyncExitStack, settings: Settings, c: Container) -> ChatService | None:
    """The agent + the chat service, closed with the app (turns in flight get time to finish and be saved)."""
    try:
        runner = await stack.enter_async_context(open_agent(settings, c.db))
    except Exception:
        log.exception("chat_not_started")
        return None
    service = ChatService(runner, c.cards, c.db, c.redis)
    stack.push_async_callback(service.drain, SHUTDOWN_DRAIN_S)
    return service


MEDIA_TYPES = {".webp": "image/webp", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
               ".mp4": "video/mp4", ".glb": "model/gltf-binary", ".json": "application/json"}
GZIPPED = {".glb", ".json"}             # stored with a ready ".gz" next to them (the live 3D model, batch M3)


class MediaFiles(StaticFiles):
    """Unit photos / videos (settings.media.local_dir). A file's name comes from its content, so it never changes:
    browsers may keep it for a year. Video seeking works (HTTP Range: 206 Partial Content).

    The content type is set here, not guessed: the guess comes from the operating system, and a Windows machine that
    doesn't know .webp serves the photos as "application/octet-stream".

    A live 3D model's .glb / .json files are stored with a compressed copy beside them (".gz", made once at upload):
    a browser that accepts gzip gets that one — about half the download — and unpacks it itself."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await self._gzipped(path, scope) or await super().get_response(path, scope)
        if response.status_code in (200, 206):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
            kind = MEDIA_TYPES.get(PurePosixPath(path).suffix.lower())
            if kind:
                response.headers["Content-Type"] = kind
                response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    async def _gzipped(self, path: str, scope: Scope) -> Response | None:
        if PurePosixPath(path).suffix.lower() not in GZIPPED:
            return None
        accepts = b"".join(v for k, v in scope.get("headers", []) if k == b"accept-encoding")
        if b"gzip" not in accepts:
            return None
        try:
            response = await super().get_response(path + ".gz", scope)
        except HTTPException:
            return None
        if response.status_code not in (200, 304):
            return None
        response.headers["Content-Encoding"] = "gzip"
        response.headers["Vary"] = "Accept-Encoding"
        return response
