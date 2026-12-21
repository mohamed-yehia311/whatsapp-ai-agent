"""ARQ worker entrypoint: `arq app.worker.main.WorkerSettings`."""

from __future__ import annotations

import logging
from typing import Any, ClassVar

from arq.connections import RedisSettings
from redis.asyncio import Redis

from app.agent.agent import AgentResponder
from app.agent.registry import build_tool_registry
from app.config import get_settings, missing_config_warnings
from app.db.session import dispose_engine, get_sessionmaker
from app.llm.factory import build_llm
from app.logging import bind_log_context, configure_logging, reset_log_context
from app.pipeline import PipelineDeps, handle_incoming
from app.profile import load_profile
from app.queue import PROCESS_INCOMING
from app.ratelimit import RedisCounter
from app.whatsapp.client import FakeWhatsAppClient, build_whatsapp_sender
from app.whatsapp.guard import build_guard
from app.whatsapp.parser import IncomingMessage

logger = logging.getLogger(__name__)


def build_deps() -> PipelineDeps:
    settings = get_settings()
    profile = load_profile()
    redis = Redis.from_url(settings.redis_url)
    counter = RedisCounter(redis)
    return PipelineDeps(
        sessionmaker=get_sessionmaker(),
        sender=build_whatsapp_sender(settings, build_guard(settings, redis)),
        offline_sender=FakeWhatsAppClient(status="simulated"),
        responder=AgentResponder(build_llm(settings), settings, profile, tools=build_tool_registry),
        history_messages=settings.history_messages,
        counter=counter,
        rate_limit_per_minute=settings.rate_limit_per_minute,
        conversation_token_cap=settings.conversation_token_cap,
        profile=profile,
        owner_phone=settings.owner_phone,
    )


async def process_incoming_message(ctx: dict[str, Any], payload: dict[str, Any]) -> str:
    msg = IncomingMessage.model_validate(payload)
    token = bind_log_context(wa_message_id=msg.wa_message_id, job="process_incoming")
    try:
        return await handle_incoming(msg, ctx["deps"])
    finally:
        reset_log_context(token)


async def startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    for warning in missing_config_warnings(settings):
        logger.warning("config: %s", warning)
    ctx["deps"] = build_deps()


async def shutdown(ctx: dict[str, Any]) -> None:
    await dispose_engine()


process_incoming_message.__name__ = PROCESS_INCOMING


class WorkerSettings:
    functions: ClassVar[list[Any]] = [process_incoming_message]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    max_jobs = 20
    job_timeout = 120
    max_tries = 1  # at-most-once: a crashed job is not re-run (see decision 0003)
    keep_result = 3600
