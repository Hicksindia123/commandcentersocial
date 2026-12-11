"""FastAPI entrypoint for HICKS Amazon 360 Command Centre."""

from contextlib import asynccontextmanager
from typing import Any, Dict

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from app.api.admin import router as admin_router
from app.api.analytics import router as analytics_router
from app.api.auth import limiter, router as auth_router
from app.api.automation import router as automation_router
from app.api.intelligence import router as intelligence_router
from app.api.system import router as system_router
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.jobs.scheduler import start_background_scheduler
from app.storage.schemas import SHEET_SCHEMAS


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    logger = configure_logging(settings.LOG_LEVEL)
    logger.info(
        "Starting %s (%s) | marketplace=%s | tabs_defined=%d",
        settings.APP_NAME,
        settings.ENVIRONMENT,
        settings.AMAZON_MARKETPLACE_ID,
        len(SHEET_SCHEMAS),
    )
    scheduler = start_background_scheduler() if settings.SCHEDULER_ENABLED else None
    yield
    if scheduler is not None:
        scheduler.shutdown(wait=False)
    logger.info("Shutting down %s", settings.APP_NAME)


def create_app() -> FastAPI:
    """Create and configure the FastAPI application instance."""
    settings = get_settings()
    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        lifespan=lifespan,
        docs_url="/docs" if settings.ENVIRONMENT != "production" else None,
        redoc_url=None,
    )

    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    app.include_router(auth_router)
    app.include_router(system_router)
    app.include_router(analytics_router)
    app.include_router(admin_router)
    app.include_router(automation_router)
    app.include_router(intelligence_router)

    @app.get("/health", tags=["system"])
    def health_check() -> Dict[str, Any]:
        """Non-sensitive service health & readiness metadata."""
        return {
            "status": "ok",
            "service": settings.APP_NAME,
            "version": settings.APP_VERSION,
            "environment": settings.ENVIRONMENT,
            "marketplace_id": settings.AMAZON_MARKETPLACE_ID,
            "sp_api_endpoint": settings.AMAZON_SP_API_ENDPOINT,
            "storage_backend": "google_sheets",
            "schema_tabs_count": len(SHEET_SCHEMAS),
            "amazon_credentials_configured": settings.amazon_configured,
            "google_sheets_configured": settings.google_sheets_configured,
        }

    return app


app = create_app()
