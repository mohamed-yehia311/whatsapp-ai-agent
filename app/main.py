"""FastAPI application factory."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from app.api import admin_api, dashboard, demo, health, metrics, webhook
from app.api.templating import STATIC_DIR
from app.config import get_settings, missing_config_warnings
from app.db.session import dispose_engine
from app.llm.base import LLMClient
from app.llm.factory import build_llm
from app.logging import configure_logging
from app.middleware import request_logging
from app.queue import ArqJobQueue, JobQueue
from app.whatsapp.client import WhatsAppSender, build_whatsapp_sender

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    for warning in missing_config_warnings(settings):
        logger.warning("config: %s", warning)
    yield
    await app.state.queue.close()
    await dispose_engine()


def create_app(
    queue: JobQueue | None = None,
    sender: WhatsAppSender | None = None,
    llm: LLMClient | None = None,
) -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    app = FastAPI(title="WhatsApp AI Agent", version="0.1.0", lifespan=lifespan)
    app.state.queue = queue or ArqJobQueue(settings.redis_url)
    app.state.sender = sender or build_whatsapp_sender(settings)  # staff replies
    app.state.llm = llm or build_llm(settings)  # KB uploads (embeddings)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    app.include_router(health.router)
    app.include_router(webhook.router)
    app.include_router(admin_api.router)
    app.include_router(dashboard.router)
    app.include_router(metrics.router)
    app.include_router(demo.router)  # 404 unless DEMO_MODE=true
    app.middleware("http")(request_logging)

    @app.exception_handler(dashboard.LoginRequired)
    async def _to_login(request: Request, exc: dashboard.LoginRequired) -> Response:
        return RedirectResponse("/admin/login", status_code=303)

    return app


app = create_app()
