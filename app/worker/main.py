"""ARQ worker entrypoint: `arq app.worker.main.WorkerSettings`."""

from __future__ import annotations

import logging
from typing import Any, ClassVar

from arq import cron
from arq.connections import RedisSettings
from redis.asyncio import Redis

from app.agent.agent import AgentResponder
from app.agent.registry import build_tool_registry
from app.config import get_settings, missing_config_warnings
from app.db.session import dispose_engine, get_sessionmaker
from app.demo import DemoPolicy, purge_old_conversations
from app.llm.factory import build_llm
from app.logging import bind_log_context, configure_logging, reset_log_context
from app.pipeline import PipelineDeps, handle_incoming
from app.queue import PROCESS_INCOMING
from app.ratelimit import RedisCounter
from app.whatsapp.client import FakeWhatsAppClient, build_whatsapp_sender
from app.whatsapp.parser import IncomingMessage

logger = logging.getLogger(__name__)


def build_deps() -> PipelineDeps:
    settings = get_settings()
    counter = RedisCounter(Redis.from_url(settings.redis_url))
    demo = (
        DemoPolicy(
            counter,
            daily_messages_per_number=settings.demo_daily_messages_per_number,
            daily_token_cap=settings.demo_daily_token_cap,
        )
        if settings.demo_mode
        else None
    )
    return PipelineDeps(
        sessionmaker=get_sessionmaker(),
        sender=build_whatsapp_sender(settings),
        simulator_sender=FakeWhatsAppClient(status="simulated"),
        responder=AgentResponder(build_llm(settings), settings, tools=build_tool_registry),
        history_messages=settings.history_messages,
        counter=counter,
        rate_limit_per_minute=settings.rate_limit_per_minute,
        conversation_token_cap=settings.conversation_token_cap,
        demo=demo,
    )


async def process_incoming_message(ctx: dict[str, Any], payload: dict[str, Any]) -> str:
    msg = IncomingMessage.model_validate(payload)
    token = bind_log_context(wa_message_id=msg.wa_message_id, job="process_incoming")
    try:
        return await handle_incoming(msg, ctx["deps"])
    finally:
        reset_log_context(token)


async def purge_demo_data(ctx: dict[str, Any]) -> int:
    """Cron (every 30 min): demo mode deletes conversations older than the retention window."""
    settings = get_settings()
    if not settings.demo_mode:
        return 0
    async with get_sessionmaker()() as session:
        return await purge_old_conversations(session, settings.demo_retention_hours)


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
    cron_jobs: ClassVar[list[Any]] = [
        cron(purge_demo_data, minute={0, 30}, run_at_startup=True, unique=True)
    ]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    max_jobs = 20
    job_timeout = 120
    max_tries = 1  # at-most-once: a crashed job is not re-run (see decision 0003)
    keep_result = 3600
