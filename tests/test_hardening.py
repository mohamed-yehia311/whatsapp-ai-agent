from fakeredis import FakeAsyncRedis
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Conversation
from app.pipeline import COST_CAP_REPLY, RATE_LIMITED_REPLY, PipelineDeps, handle_incoming
from app.ratelimit import RedisCounter
from app.whatsapp.client import FakeWhatsAppClient
from tests.helpers import incoming


def counter() -> RedisCounter:
    return RedisCounter(FakeAsyncRedis())


async def test_redis_counter_windows() -> None:
    c = counter()
    assert [await c.hit("k", 60) for _ in range(3)] == [1, 2, 3]
    assert await c.hit("k", 60, amount=10) == 13


async def test_rate_limit_warns_once_then_drops(
    deps: PipelineDeps, fake_sender: FakeWhatsAppClient
) -> None:
    deps.counter = counter()
    deps.rate_limit_per_minute = 2
    outcomes = [await handle_incoming(incoming(f"m{i}"), deps) for i in range(5)]
    assert outcomes == ["replied", "replied", "replied", "silent", "silent"]
    assert fake_sender.sent[2][1] == RATE_LIMITED_REPLY
    # another customer is not affected
    assert await handle_incoming(incoming("hi", from_wa_id="20155"), deps) == "replied"


async def test_rate_limiter_failure_does_not_block_replies(deps: PipelineDeps) -> None:
    class Broken:
        async def hit(self, key: str, window_s: int, amount: int = 1) -> int:
            raise ConnectionError("redis down")

    deps.counter = Broken()
    assert await handle_incoming(incoming("x"), deps) == "replied"


async def test_token_cap_stops_using_the_llm(
    deps: PipelineDeps, fake_sender: FakeWhatsAppClient, session: AsyncSession
) -> None:
    await handle_incoming(incoming("first"), deps)
    await session.execute(update(Conversation).values(tokens_used=10**6))
    await session.commit()
    assert await handle_incoming(incoming("second"), deps) == "replied"
    assert fake_sender.sent[-1][1] == COST_CAP_REPLY
