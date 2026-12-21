import asyncio
import json
from typing import Any

import httpx
import pytest

from app.config import Settings
from app.retry import RetryableError, backoff_delay, retry_async
from app.whatsapp.client import (
    WahaClient,
    WhatsAppError,
    build_whatsapp_sender,
    typing_seconds,
)
from app.whatsapp.guard import SendGuard


def _settings(**kw: object) -> Settings:
    base: dict[str, object] = {
        "waha_url": "http://waha:3000/",
        "waha_api_key": "SECRET-KEY-123",
        "waha_session": "default",
        "waha_max_retries": 3,
    }
    base.update(kw)
    return Settings(_env_file=None, **base)  # type: ignore[arg-type]


async def _no_wait(_: float) -> None: ...


def _client(handler: httpx.MockTransport, **kw: Any) -> WahaClient:
    """Read receipts and typing always succeed; `handler` answers sendText."""

    def route(request: httpx.Request) -> httpx.Response:
        if request.url.path != "/api/sendText":
            return httpx.Response(200)
        return handler.handler(request)  # type: ignore[return-value]

    kw.setdefault("sleep", _no_wait)
    http = httpx.AsyncClient(transport=httpx.MockTransport(route))
    return WahaClient(_settings(), http=http, base_delay=0, **kw)


@pytest.mark.parametrize(
    "answer", [{"id": "true_2010@c.us_OUT"}, {"id": {"_serialized": "true_2010@c.us_OUT"}}]
)
async def test_send_text_success(answer: dict[str, object]) -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(201, json=answer)

    result = await _client(httpx.MockTransport(handle)).send_text("2010", "مرحبا")
    assert result.wa_message_id == "true_2010@c.us_OUT" and result.status == "sent"
    req = seen[0]
    assert str(req.url) == "http://waha:3000/api/sendText"
    assert req.headers["x-api-key"] == "SECRET-KEY-123"
    assert json.loads(req.content) == {
        "session": "default",
        "chatId": "2010@c.us",
        "text": "مرحبا",
        "linkPreview": False,
    }


async def test_retries_on_429_then_succeeds() -> None:
    calls = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls < 3:
            return httpx.Response(429, json={"error": {"message": "rate"}})
        return httpx.Response(200, json={"id": "ok"})

    assert (await _client(httpx.MockTransport(handle)).send_text("1", "x")).wa_message_id == "ok"
    assert calls == 3


@pytest.mark.parametrize("status", [401, 422, 500])
async def test_does_not_retry_when_a_retry_cannot_help_or_could_duplicate(status: int) -> None:
    calls = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status, json={"message": "session is not connected"})

    with pytest.raises(WhatsAppError, match="session is not connected") as info:
        await _client(httpx.MockTransport(handle)).send_text("1", "x")
    assert calls == 1
    assert info.value.status_code == status
    assert "SECRET-KEY-123" not in str(info.value)


async def test_read_timeout_is_not_retried_to_avoid_sending_twice() -> None:
    calls = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ReadTimeout("slow")

    with pytest.raises(WhatsAppError):
        await _client(httpx.MockTransport(handle)).send_text("1", "x")
    assert calls == 1


async def test_gives_up_after_retries_on_503_and_network_errors() -> None:
    calls = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls % 2:
            raise httpx.ConnectError("boom")
        return httpx.Response(503)

    with pytest.raises(WhatsAppError):
        await _client(httpx.MockTransport(handle)).send_text("1", "x")
    assert calls == 4  # 1 try + 3 retries


def test_build_sender_falls_back_to_fake_without_key() -> None:
    sender = build_whatsapp_sender(_settings(waha_api_key=None))
    assert type(sender).__name__ == "FakeWhatsAppClient"


def test_backoff_is_bounded_and_jittered() -> None:
    for attempt in range(10):
        assert 0 <= backoff_delay(attempt, base=0.5, cap=8) <= 8


async def test_retry_honours_retry_after() -> None:
    delays: list[float] = []

    async def fake_sleep(d: float) -> None:
        delays.append(d)

    attempts = 0

    async def flaky() -> str:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RetryableError("429", retry_after=3)
        return "ok"

    assert await retry_async(flaky, retries=2, base_delay=0.01, sleep=fake_sleep) == "ok"
    assert delays and delays[0] >= 3


async def test_writes_like_a_person_one_message_at_a_time() -> None:
    steps: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        steps.append(request.url.path.removeprefix("/api/"))
        return httpx.Response(200, json={"id": "x"})

    async def sleep(seconds: float) -> None:
        steps.append("wait")
        await asyncio.sleep(0)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    client = WahaClient(_settings(), http=http, sleep=sleep)
    await asyncio.gather(client.send_text("1", "a"), client.send_text("2", "b"))
    assert steps == ["sendSeen", "startTyping", "wait", "stopTyping", "sendText"] * 2


def test_typing_time_grows_with_the_text_and_varies() -> None:
    short, long = [typing_seconds("ok") for _ in range(20)], typing_seconds("x" * 1000)
    assert len(set(short)) > 1 and max(short) < 3 < long < 10


async def test_failed_typing_indicator_does_not_block_the_reply() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path != "/api/sendText":
            raise httpx.ConnectError("no")
        return httpx.Response(200, json={"id": "sent"})

    http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    result = await WahaClient(_settings(), http=http, sleep=_no_wait).send_text("1", "a")
    assert result.wa_message_id == "sent"


async def test_daily_message_limit(guard: SendGuard) -> None:
    sent = httpx.MockTransport(lambda _: httpx.Response(200, json={"id": "x"}))
    client = _client(sent, guard=guard)
    for _ in range(5):
        await client.send_text("1", "a")
    with pytest.raises(WhatsAppError, match="daily message limit"):
        await client.send_text("1", "a")


@pytest.mark.parametrize("code", [463, 475])
async def test_first_restriction_pauses_everything(guard: SendGuard, code: int) -> None:
    calls = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(500, json={"message": f"server returned error {code}"})

    client = _client(httpx.MockTransport(handle), guard=guard)
    with pytest.raises(WhatsAppError):
        await client.send_text("1", "a")
    with pytest.raises(WhatsAppError, match="paused"):
        await client.send_text("2", "b")
    assert calls == 1 and await guard.paused()
