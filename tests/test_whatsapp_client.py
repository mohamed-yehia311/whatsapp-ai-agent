import json

import httpx
import pytest

from app.config import Settings
from app.retry import RetryableError, backoff_delay, retry_async
from app.whatsapp.client import WhatsAppClient, WhatsAppError, build_whatsapp_sender


def _settings(**kw: object) -> Settings:
    base: dict[str, object] = {
        "whatsapp_access_token": "SECRET-TOKEN-123",
        "whatsapp_phone_number_id": "555",
        "whatsapp_max_retries": 3,
    }
    base.update(kw)
    return Settings(_env_file=None, **base)  # type: ignore[arg-type]


def _client(handler: httpx.MockTransport) -> WhatsAppClient:
    return WhatsAppClient(_settings(), http=httpx.AsyncClient(transport=handler), base_delay=0)


async def test_send_text_success() -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"messages": [{"id": "wamid.OUT"}]})

    result = await _client(httpx.MockTransport(handle)).send_text("2010", "مرحبا")
    assert result.wa_message_id == "wamid.OUT" and result.status == "sent"
    req = seen[0]
    assert req.url.path == "/v23.0/555/messages"
    assert req.headers["authorization"] == "Bearer SECRET-TOKEN-123"
    sent = json.loads(req.content)
    assert sent["to"] == "2010" and sent["text"]["body"] == "مرحبا"


async def test_retries_on_429_then_succeeds() -> None:
    calls = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls < 3:
            return httpx.Response(429, json={"error": {"message": "rate"}})
        return httpx.Response(200, json={"messages": [{"id": "ok"}]})

    assert (await _client(httpx.MockTransport(handle)).send_text("1", "x")).wa_message_id == "ok"
    assert calls == 3


async def test_does_not_retry_client_errors() -> None:
    calls = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            401,
            json={
                "error": {
                    "type": "OAuthException",
                    "code": 190,
                    "message": "Invalid OAuth access token",
                }
            },
        )

    with pytest.raises(WhatsAppError) as info:
        await _client(httpx.MockTransport(handle)).send_text("1", "x")
    assert calls == 1
    assert info.value.status_code == 401
    assert "SECRET-TOKEN-123" not in str(info.value)


async def test_gives_up_after_retries_on_5xx_and_network_errors() -> None:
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


def test_build_sender_falls_back_to_fake_without_token() -> None:
    sender = build_whatsapp_sender(_settings(whatsapp_access_token=None))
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
