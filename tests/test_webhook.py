import time

import pytest
from httpx import AsyncClient

from app.config import get_settings
from app.queue import InMemoryJobQueue
from app.whatsapp.parser import build_text_event
from app.whatsapp.signature import SIGNATURE_HEADER, sign
from tests.helpers import HMAC_KEY, signed, signed_webhook


async def test_post_with_valid_signature_enqueues(
    client: AsyncClient, queue: InMemoryJobQueue
) -> None:
    body, headers = signed_webhook("بكم التنظيف؟", wa_message_id="MSG.ABC")
    resp = await client.post("/webhook", content=body, headers=headers)
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "enqueued": True}
    [job] = queue.jobs
    assert job["wa_message_id"] == "MSG.ABC"
    assert job["text"] == "بكم التنظيف؟"
    assert job["received_at"] is not None


@pytest.mark.parametrize("header", ["0" * 128, "", "توقيع".encode()])
async def test_post_with_bad_signature_is_rejected(
    client: AsyncClient, queue: InMemoryJobQueue, header: str | bytes
) -> None:
    body, headers = signed_webhook("hi")
    bad = {**headers, SIGNATURE_HEADER: header}
    resp = await client.post("/webhook", content=body, headers=bad)  # type: ignore[arg-type]
    assert resp.status_code == 401
    del headers[SIGNATURE_HEADER]
    assert (await client.post("/webhook", content=body, headers=headers)).status_code == 401
    assert queue.jobs == []


async def test_unsigned_webhook_is_refused_in_prod(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "waha_hmac_key", None)
    monkeypatch.setattr(get_settings(), "app_env", "prod")
    body, headers = signed_webhook("hi")
    assert (await client.post("/webhook", content=body, headers=headers)).status_code == 403


@pytest.mark.parametrize("body", [b"not json", b"[]"])
async def test_post_invalid_body(client: AsyncClient, body: bytes) -> None:
    headers = {SIGNATURE_HEADER: sign(body, HMAC_KEY)}
    assert (await client.post("/webhook", content=body, headers=headers)).status_code == 400


async def test_old_and_irrelevant_events_are_ignored(
    client: AsyncClient, queue: InMemoryJobQueue
) -> None:
    old = build_text_event(
        wa_message_id="old", from_wa_id="2010", text="hi", timestamp=int(time.time()) - 7200
    )
    for event in (old, {"event": "session.status", "payload": {"status": "WORKING"}}):
        body, headers = signed(event)
        resp = await client.post("/webhook", content=body, headers=headers)
        assert resp.status_code == 200 and resp.json() == {"status": "ignored"}
    assert queue.jobs == []


async def test_queue_failure_returns_503_so_waha_retries(
    client: AsyncClient, queue: InMemoryJobQueue
) -> None:
    async def boom(msg: object) -> bool:
        raise ConnectionError("redis down")

    queue.enqueue_incoming = boom  # type: ignore[method-assign]
    body, headers = signed_webhook("hi")
    assert (await client.post("/webhook", content=body, headers=headers)).status_code == 503
