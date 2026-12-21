import time
from collections.abc import AsyncIterator

import pytest
from fakeredis import FakeAsyncRedis
from httpx import ASGITransport, AsyncClient

from app.config import get_settings
from app.queue import InMemoryJobQueue
from app.whatsapp.gate import ChatGate
from app.whatsapp.guard import PAUSE_KEY, SendGuard
from app.whatsapp.parser import build_text_event
from app.whatsapp.signature import SIGNATURE_HEADER, sign
from tests.helpers import HMAC_KEY, signed, signed_webhook


async def test_post_with_valid_signature_enqueues(
    client: AsyncClient, queue: InMemoryJobQueue
) -> None:
    body, headers = signed_webhook("Portfolio من فضلك", wa_message_id="MSG.ABC")
    resp = await client.post("/webhook", content=body, headers=headers)
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "enqueued": True}
    [job] = queue.jobs
    assert job["wa_message_id"] == "MSG.ABC"
    assert job["text"] == "Portfolio من فضلك"
    assert job["received_at"] is not None and job["starts_chat"] is True


@pytest.mark.parametrize("header", ["0" * 128, "", "توقيع".encode()])
async def test_post_with_bad_signature_is_rejected(
    client: AsyncClient, queue: InMemoryJobQueue, header: str | bytes
) -> None:
    body, headers = signed_webhook("portfolio")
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
    body, headers = signed_webhook("portfolio")
    assert (await client.post("/webhook", content=body, headers=headers)).status_code == 403


@pytest.mark.parametrize("body", [b"not json", b"[]"])
async def test_post_invalid_body(client: AsyncClient, body: bytes) -> None:
    headers = {SIGNATURE_HEADER: sign(body, HMAC_KEY)}
    assert (await client.post("/webhook", content=body, headers=headers)).status_code == 400


async def test_old_and_irrelevant_events_are_ignored(
    client: AsyncClient, queue: InMemoryJobQueue
) -> None:
    old = build_text_event(
        wa_message_id="old", from_wa_id="2010", text="portfolio", timestamp=int(time.time()) - 7200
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

    works = queue.enqueue_incoming
    queue.enqueue_incoming = boom  # type: ignore[method-assign]
    body, headers = signed_webhook("portfolio")
    assert (await client.post("/webhook", content=body, headers=headers)).status_code == 503
    queue.enqueue_incoming = works  # type: ignore[method-assign]
    assert (await client.post("/webhook", content=body, headers=headers)).status_code == 200
    assert queue.jobs[0]["starts_chat"] is True  # the retry still introduces the bot


async def _say(client: AsyncClient, text: str, sender: str = "2010", **payload: object) -> str:
    event = build_text_event(wa_message_id=f"{sender}-{text}", from_wa_id=sender, text=text)
    event["payload"].update(payload)
    body, headers = signed(event)
    resp = await client.post("/webhook", content=body, headers=headers)
    assert resp.status_code == 200
    return str(resp.json()["status"])


async def test_friends_are_never_answered_queued_or_stored(
    client: AsyncClient, queue: InMemoryJobQueue
) -> None:
    assert await _say(client, "عامل ايه يا محمد؟", sender="2011") == "ignored"
    assert await _say(client, "photo", sender="2011", hasMedia=True, body="") == "ignored"
    assert queue.jobs == []


async def test_chat_runs_from_the_keyword_until_stop(
    client: AsyncClient, queue: InMemoryJobQueue
) -> None:
    assert await _say(client, "Hi, I'd like to see your Portfolio") == "ok"
    assert await _say(client, "what about Docker?") == "ok"
    assert [j["starts_chat"] for j in queue.jobs] == [True, False]
    assert await _say(client, "Stop") == "ignored"
    assert await _say(client, "are you there?") == "ignored"
    assert len(queue.jobs) == 2


async def test_bot_steps_out_when_the_owner_answers(
    client: AsyncClient, queue: InMemoryJobQueue
) -> None:
    lid = "777777777777777@lid"
    info = {"PushName": "R", "Sender": lid, "SenderAlt": "2010@s.whatsapp.net"}
    assert await _say(client, "portfolio", sender=lid, _data={"Info": info}) == "ok"
    # The bot's own reply is echoed as source=api: it must not silence the bot.
    await _say(client, "my reply", sender="999", fromMe=True, source="api", to=lid)
    assert await _say(client, "tell me more", sender=lid) == "ok"
    # The owner types on the phone; WhatsApp reports the chat by phone number this time.
    await _say(client, "Hi, Mohamed here", sender="999", fromMe=True, source="app", to="2010@c.us")
    assert await _say(client, "nice to meet you", sender=lid) == "ignored"
    assert len(queue.jobs) == 2


async def test_daily_limit_of_new_chats_and_pause(
    client: AsyncClient, queue: InMemoryJobQueue, redis: FakeAsyncRedis
) -> None:
    said = [await _say(client, "portfolio", sender=f"20{i}") for i in range(4)]
    assert said == ["ok", "ok", "ok", "ignored"]
    await redis.set(PAUSE_KEY, "1")
    assert await _say(client, "more", sender="200") == "ignored"


@pytest.fixture
async def everyone(
    redis: FakeAsyncRedis, guard: SendGuard, queue: InMemoryJobQueue
) -> AsyncIterator[AsyncClient]:
    """The default profile: no keywords, so every direct chat is answered."""
    from app.main import create_app

    gate = ChatGate(redis, [], active_s=3600, guard=guard, owner_ids=["201000000099"])
    app = create_app(queue=queue, gate=gate)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def test_without_keywords_everyone_is_answered_except_the_owner(
    everyone: AsyncClient, queue: InMemoryJobQueue
) -> None:
    assert await _say(everyone, "عامل ايه يا صاحبي؟", sender="2011") == "ok"
    assert await _say(everyone, "تمام؟", sender="2011") == "ok"
    assert [j["starts_chat"] for j in queue.jobs] == [True, False]
    assert await _say(everyone, "note to self", sender="201000000099") == "ignored"


async def test_owner_reply_keeps_the_bot_out_even_of_quiet_chats(
    everyone: AsyncClient, queue: InMemoryJobQueue
) -> None:
    await _say(everyone, "hi", sender="999", fromMe=True, source="app", to="2012@c.us")
    assert await _say(everyone, "hi Mohamed", sender="2012") == "ignored"
    assert await _say(everyone, "وقف", sender="2013") == "ignored"
    assert await _say(everyone, "still there?", sender="2013") == "ignored"
    assert queue.jobs == []
