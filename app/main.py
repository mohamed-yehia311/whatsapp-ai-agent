"""FastAPI application factory."""

from __future__ import annotations

import logging
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from redis.asyncio import Redis

from app.api import health, webhook
from app.config import Settings, get_settings, missing_config_warnings
from app.db.session import dispose_engine
from app.logging import configure_logging
from app.middleware import request_logging
from app.profile import load_profile
from app.queue import ArqJobQueue, JobQueue
from app.whatsapp.gate import ChatGate
from app.whatsapp.guard import build_guard

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    for warning in missing_config_warnings(get_settings()):
        logger.warning("config: %s", warning)
    yield
    await app.state.queue.close()
    await app.state.gate.aclose()
    await dispose_engine()


def _build_gate(settings: Settings) -> ChatGate:
    redis = Redis.from_url(settings.redis_url)
    return ChatGate(
        redis,
        load_profile().keywords,
        active_s=settings.chat_active_hours * 3600,
        guard=build_guard(settings, redis),
        owner_ids=[re.sub(r"\D", "", settings.owner_phone)],
    )


def create_app(queue: JobQueue | None = None, gate: ChatGate | None = None) -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    app = FastAPI(title="WhatsApp AI Agent", version="0.2.0", lifespan=lifespan)
    app.state.queue = queue or ArqJobQueue(settings.redis_url)
    app.state.gate = gate or _build_gate(settings)
    app.include_router(health.router)
    app.include_router(webhook.router)
    app.middleware("http")(request_logging)
    return app


app = create_app()
