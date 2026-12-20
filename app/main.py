"""FastAPI application factory."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import health
from app.config import get_settings, missing_config_warnings
from app.db.session import dispose_engine
from app.logging import configure_logging

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    for warning in missing_config_warnings(settings):
        logger.warning("config: %s", warning)
    yield
    await dispose_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    app = FastAPI(title="WhatsApp AI Agent", version="0.1.0", lifespan=lifespan)
    app.include_router(health.router)
    return app


app = create_app()
