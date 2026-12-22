"""Crea la aplicación FastAPI."""

from importlib.metadata import version

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from olt_api.api import health, v1
from olt_api.core.config import Settings, get_settings
from olt_api.core.errors import register_error_handlers
from olt_api.core.logging import configure_logging


def create_app(settings: Settings) -> FastAPI:
    configure_logging(settings.log_level)
    app = FastAPI(title="API de gestión de OLTs", version=version("olt-api"))
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
        expose_headers=["Location"],
    )
    register_error_handlers(app)
    app.include_router(health.router)
    app.include_router(v1.router)
    return app


app = create_app(get_settings())
