from httpx import AsyncClient

from app.queue import InMemoryJobQueue
from tests.helpers import signed_webhook


async def test_verify_webhook_returns_challenge(client: AsyncClient) -> None:
    params = {
        "hub.mode": "subscribe",
        "hub.verify_token": "test-verify-token",
        "hub.challenge": "12345",
    }
    resp = await client.get("/webhook", params=params)
    assert resp.status_code == 200
    assert resp.text == "12345"


async def test_verify_webhook_rejects_wrong_token(client: AsyncClient) -> None:
    params = {"hub.mode": "subscribe", "hub.verify_token": "nope", "hub.challenge": "1"}
    assert (await client.get("/webhook", params=params)).status_code == 403


async def test_post_with_valid_signature_enqueues(
    client: AsyncClient, queue: InMemoryJobQueue
) -> None:
    body, headers = signed_webhook("بكم التنظيف؟", wa_message_id="wamid.ABC")
    resp = await client.post("/webhook", content=body, headers=headers)
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "received": 1, "enqueued": 1}
    [job] = queue.jobs
    assert job["wa_message_id"] == "wamid.ABC"
    assert job["text"] == "بكم التنظيف؟"
    assert job["received_at"] is not None


async def test_post_with_bad_signature_is_rejected(
    client: AsyncClient, queue: InMemoryJobQueue
) -> None:
    body, headers = signed_webhook("hi")
    headers["X-Hub-Signature-256"] = "sha256=" + "0" * 64
    assert (await client.post("/webhook", content=body, headers=headers)).status_code == 401
    del headers["X-Hub-Signature-256"]
    assert (await client.post("/webhook", content=body, headers=headers)).status_code == 401
    assert queue.jobs == []


async def test_post_invalid_json(client: AsyncClient) -> None:
    from app.whatsapp.signature import sign

    body = b"not json"
    headers = {"X-Hub-Signature-256": sign(body, "test-app-secret")}
    assert (await client.post("/webhook", content=body, headers=headers)).status_code == 400


async def test_queue_failure_returns_503_so_meta_retries(
    client: AsyncClient, queue: InMemoryJobQueue
) -> None:
    async def boom(msg: object) -> bool:
        raise ConnectionError("redis down")

    queue.enqueue_incoming = boom  # type: ignore[method-assign]
    body, headers = signed_webhook("hi")
    assert (await client.post("/webhook", content=body, headers=headers)).status_code == 503
