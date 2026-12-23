"""Crea la aplicación FastAPI."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from importlib.metadata import version

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import async_sessionmaker

from olt_api.api import health, v1
from olt_api.core.config import Settings, get_settings
from olt_api.core.errors import register_error_handlers
from olt_api.core.logging import configure_logging
from olt_api.core.security import CredentialCipher, TokenIssuer
from olt_api.db.engine import create_engine
from olt_api.jobs.queue import ProcrastinateQueue, create_queue_app


def create_app(settings: Settings) -> FastAPI:
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_engine(settings.database_url)
        queue_app = create_queue_app(settings.database_url)
        app.state.cipher = CredentialCipher(settings.credentials_key)
        app.state.tokens = TokenIssuer(
            settings.jwt_key, timedelta(minutes=settings.access_token_minutes)
        )
        app.state.sessions = async_sessionmaker(engine, expire_on_commit=False)
        app.state.queue = ProcrastinateQueue(queue_app)
        try:
            async with queue_app.open_async():
                yield
        finally:
            await engine.dispose()

    app = FastAPI(title="API de gestión de OLTs", version=version("olt-api"), lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
        expose_headers=["Location", "Retry-After"],
    )
    register_error_handlers(app)
    app.include_router(health.router)
    app.include_router(v1.router)
    return app


app = create_app(get_settings())
