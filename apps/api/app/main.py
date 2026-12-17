from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.routing import APIRoute

from app.api.v1 import (
    assistant,
    auth,
    claims,
    found_items,
    health,
    items,
    lost_reports,
    notifications,
    suggestions,
    supervisor,
    transfers,
)
from app.deps import lifespan_resources
from app.middleware.logging import RequestLoggingMiddleware
from core.config import get_settings

DESCRIPTION = "Backend for the lost and found service at metro and railway station counters."

TAGS = [
    {"name": "health", "description": "Liveness check for load balancers and uptime monitors."},
    {"name": "auth", "description": "Staff and passenger sign-in, and sessions."},
    {"name": "items", "description": "Public search, item pages and the counter list."},
    {"name": "staff", "description": "Logging found items and the staff home screen."},
    {"name": "claims", "description": "Passengers claiming an item and answering its questions."},
    {"name": "assistant", "description": "The chat that helps a passenger describe a loss."},
]


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with lifespan_resources(app):
        yield


def _operation_id(route: APIRoute) -> str:
    """Readable operation IDs (`health-health`) instead of FastAPI's path-based default."""
    return f"{route.tags[0]}-{route.name}" if route.tags else route.name


def create_app() -> FastAPI:
    settings = get_settings()
    docs = settings.enable_docs
    app = FastAPI(
        title="Lost and Found API",
        version="0.1.0",
        description=DESCRIPTION,
        openapi_tags=TAGS,
        docs_url="/docs" if docs else None,
        redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None,
        generate_unique_id_function=_operation_id,
        lifespan=lifespan,
    )

    app.add_middleware(RequestLoggingMiddleware)

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(items.router)
    app.include_router(found_items.router)
    app.include_router(claims.router)
    app.include_router(transfers.router)
    app.include_router(supervisor.router)
    app.include_router(lost_reports.router)
    app.include_router(notifications.router)
    app.include_router(suggestions.router)
    app.include_router(assistant.router)
    return app


app = create_app()
