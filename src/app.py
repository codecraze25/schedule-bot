"""
FastAPI application factory.
"""

import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from starlette.middleware.sessions import SessionMiddleware

from src.logging_config import setup_logging
from src.database import init_db
from src.scheduler import get_scheduler, start_all_jobs
from src.auth import router as auth_router
from src.dashboard import router as dashboard_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup / shutdown hooks."""

    # ── Startup ──────────────────────────────────────────────────────────
    setup_logging()

    logger.info("=" * 60)
    logger.info("AUTO-SCHEDULING BOT — starting up")
    logger.info("=" * 60)

    logger.info("[DB] Running database migrations ...")
    init_db()
    logger.info("[DB] Migrations complete")

    logger.info("[SCHEDULER] Starting background scheduler ...")
    scheduler = get_scheduler()
    scheduler.start()
    start_all_jobs()
    logger.info("[SCHEDULER] Background scheduler is running")

    logger.info("=" * 60)
    logger.info("AUTO-SCHEDULING BOT — ready to serve requests")
    logger.info("=" * 60)

    yield

    # ── Shutdown ─────────────────────────────────────────────────────────
    logger.info("=" * 60)
    logger.info("AUTO-SCHEDULING BOT — shutting down")
    logger.info("=" * 60)

    logger.info("[SCHEDULER] Stopping background scheduler ...")
    scheduler.shutdown(wait=False)
    logger.info("[SCHEDULER] Scheduler stopped")

    logger.info("Shutdown complete. Goodbye.")


def create_app() -> FastAPI:
    app = FastAPI(
        title="Auto-Scheduling Bot",
        description="Gmail -> Google Calendar automatic meeting scheduler",
        lifespan=lifespan,
    )

    # ── Request logging middleware ────────────────────────────────────────
    @app.middleware("http")
    async def log_requests(request: Request, call_next) -> Response:
        start = time.perf_counter()
        response: Response = await call_next(request)
        elapsed_ms = (time.perf_counter() - start) * 1000
        logger.info(
            "[HTTP] %s %s -> %s (%.0f ms)",
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
        )
        return response

    # Session middleware (needed for OAuth state cookie)
    app.add_middleware(SessionMiddleware, secret_key="auto-scheduling-secret-change-me")

    # Routers
    app.include_router(auth_router)
    app.include_router(dashboard_router)

    # Root redirect
    @app.get("/")
    async def root():
        return {"message": "Auto-Scheduling Bot is running. Visit /dashboard"}

    return app
