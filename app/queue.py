"""Job queue abstraction: ARQ (Redis) in production, in-memory list in tests."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from arq import create_pool
from arq.connections import ArqRedis, RedisSettings

from app.whatsapp.parser import IncomingMessage

PROCESS_INCOMING = "process_incoming_message"


class JobQueue(Protocol):
    async def enqueue_incoming(self, msg: IncomingMessage) -> bool: ...

    async def close(self) -> None: ...


class ArqJobQueue:
    def __init__(self, redis_url: str) -> None:
        self._settings = RedisSettings.from_dsn(redis_url)
        self._pool: ArqRedis | None = None

    async def _get_pool(self) -> ArqRedis:
        if self._pool is None:
            self._pool = await create_pool(self._settings)
        return self._pool

    async def enqueue_incoming(self, msg: IncomingMessage) -> bool:
        pool = await self._get_pool()
        # _job_id = WhatsApp message id: ARQ refuses a second job with the same id while the
        # first is queued or its result is kept. First (cheap) dedupe layer; the DB UNIQUE
        # constraint is the real guarantee.
        job = await pool.enqueue_job(
            PROCESS_INCOMING, msg.model_dump(mode="json"), _job_id=f"wa:{msg.wa_message_id}"
        )
        return job is not None

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.aclose()
            self._pool = None


@dataclass
class InMemoryJobQueue:
    jobs: list[dict[str, Any]] = field(default_factory=list)

    async def enqueue_incoming(self, msg: IncomingMessage) -> bool:
        self.jobs.append(msg.model_dump(mode="json"))
        return True

    async def close(self) -> None:
        return None
