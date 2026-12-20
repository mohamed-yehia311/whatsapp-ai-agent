from fakeredis import FakeAsyncRedis
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.auth import hash_password
from app.db.models import AdminUser, Business, Conversation, Message
from app.pipeline import COST_CAP_REPLY, RATE_LIMITED_REPLY, PipelineDeps, handle_incoming
from app.ratelimit import RedisCounter
from app.whatsapp.client import FakeWhatsAppClient
from tests.helpers import incoming


def counter() -> RedisCounter:
    return RedisCounter(FakeAsyncRedis())


async def test_redis_counter_windows() -> None:
    c = counter()
    assert [await c.hit("k", 60) for _ in range(3)] == [1, 2, 3]
    assert await c.get("k", 60) == 3
    assert await c.hit("k", 60, amount=10) == 13
    assert await c.get("other", 60) == 0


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

        async def get(self, key: str, window_s: int) -> int:
            return 0

    deps.counter = Broken()
    assert await handle_incoming(incoming("x"), deps) == "replied"


async def test_token_cap_hands_off_to_human(
    deps: PipelineDeps, fake_sender: FakeWhatsAppClient, session: AsyncSession
) -> None:
    await handle_incoming(incoming("first"), deps)
    await session.execute(update(Conversation).values(tokens_used=10**6))
    await session.commit()
    assert await handle_incoming(incoming("second"), deps) == "replied"
    assert fake_sender.sent[-1][1] == COST_CAP_REPLY
    conv = await session.scalar(select(Conversation).execution_options(populate_existing=True))
    assert (
        conv is not None and conv.status == "human" and "token cap" in (conv.handoff_reason or "")
    )


async def test_metrics_endpoint(
    client: AsyncClient, deps: PipelineDeps, session: AsyncSession
) -> None:
    for i in range(4):
        await handle_incoming(incoming(f"q{i}"), deps)
    biz = await session.scalar(select(Business))
    assert biz is not None
    session.add(
        AdminUser(business_id=biz.id, email="m@x.test", password_hash=hash_password("pw-123456789"))
    )
    await session.execute(update(Message).where(Message.direction == "out").values(latency_ms=100))
    await session.commit()
    assert (await client.get("/admin/api/metrics")).status_code == 401
    tok = (
        await client.post(
            "/admin/api/login", json={"email": "m@x.test", "password": "pw-123456789"}
        )
    ).json()
    resp = await client.get(
        "/admin/api/metrics", headers={"Authorization": f"Bearer {tok['access_token']}"}
    )
    data = resp.json()
    assert data["last_hour"]["inbound_messages"] == 4 and data["last_hour"]["bot_replies"] == 4
    assert data["last_hour"]["reply_latency_ms"]["p50"] == 100
    assert data["last_5_min"]["jobs_per_min"] == 0.8
    assert data["totals"]["conversations"] == 1


async def test_request_id_header(client: AsyncClient) -> None:
    resp = await client.get("/health", headers={"x-request-id": "abc123"})
    assert resp.headers["x-request-id"] == "abc123"
    assert len((await client.get("/health")).headers["x-request-id"]) == 16
