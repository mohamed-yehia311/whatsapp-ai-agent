"""WhatsApp webhook: verify, validate signature, enqueue, return 200 fast.

All slow work (DB writes, LLM, sending replies) happens in the worker.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse

from app.config import get_settings, secret
from app.queue import JobQueue
from app.whatsapp.parser import parse_webhook
from app.whatsapp.signature import verify_signature

router = APIRouter(tags=["webhook"])
logger = logging.getLogger(__name__)


@router.get("/webhook", response_class=PlainTextResponse)
async def verify_webhook(
    mode: str | None = Query(default=None, alias="hub.mode"),
    token: str | None = Query(default=None, alias="hub.verify_token"),
    challenge: str | None = Query(default=None, alias="hub.challenge"),
) -> str:
    expected = secret(get_settings().whatsapp_verify_token)
    if mode == "subscribe" and expected and token == expected and challenge is not None:
        return challenge
    raise HTTPException(status_code=403, detail="verification failed")


@router.post("/webhook")
async def receive_webhook(request: Request) -> dict[str, Any]:
    settings = get_settings()
    body = await request.body()
    app_secret = secret(settings.whatsapp_app_secret)
    if app_secret:
        if not verify_signature(body, request.headers.get("x-hub-signature-256"), app_secret):
            raise HTTPException(status_code=401, detail="invalid signature")
    elif settings.app_env == "prod":
        raise HTTPException(status_code=403, detail="webhook secret not configured")

    try:
        payload = json.loads(body)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="invalid JSON") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="invalid payload")

    messages = parse_webhook(payload)
    now = time.time()
    for msg in messages:
        msg.received_at = now
    queue: JobQueue = request.app.state.queue
    enqueued = 0
    for msg in messages:
        try:
            if await queue.enqueue_incoming(msg):
                enqueued += 1
        except Exception as exc:
            # Non-200 makes Meta retry delivery later; duplicates are dropped by the worker.
            logger.exception("enqueue failed", extra={"wa_message_id": msg.wa_message_id})
            raise HTTPException(status_code=503, detail="queue unavailable") from exc
    return {"status": "ok", "received": len(messages), "enqueued": enqueued}
