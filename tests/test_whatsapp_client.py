import json

import httpx
import pytest

from app.config import Settings
from app.retry import RetryableError, backoff_delay, retry_async
from app.whatsapp.client import WahaClient, WhatsAppError, build_whatsapp_sender


def _settings(**kw: object) -> Settings:
    base: dict[str, object] = {
        "waha_url": "http://waha:3000/",
        "waha_api_key": "SECRET-KEY-123",
        "waha_session": "default",
        "waha_max_retries": 3,
    }
    base.update(kw)
    return Settings(_env_file=None, **base)  # type: ignore[arg-type]


def _client(handler: httpx.MockTransport) -> WahaClient:
    return WahaClient(_settings(), http=httpx.AsyncClient(transport=handler), base_delay=0)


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
