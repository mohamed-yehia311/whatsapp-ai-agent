"""WhatsApp webhook (called by WAHA): validate signature, enqueue, return 200 fast.

All slow work (DB writes, LLM, sending replies) happens in the worker.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from app.config import get_settings, secret
from app.queue import JobQueue
from app.whatsapp.parser import parse_webhook
from app.whatsapp.signature import SIGNATURE_HEADER, verify_signature

router = APIRouter(tags=["webhook"])
logger = logging.getLogger(__name__)


@router.post("/webhook")
async def receive_webhook(request: Request) -> dict[str, Any]:
    settings = get_settings()
    body = await request.body()
    hmac_key = secret(settings.waha_hmac_key)
    if hmac_key:
        if not verify_signature(body, request.headers.get(SIGNATURE_HEADER), hmac_key):
            raise HTTPException(status_code=401, detail="invalid signature")
    elif settings.app_env == "prod":
        raise HTTPException(status_code=403, detail="webhook key not configured")

    try:
        event = json.loads(body)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="invalid JSON") from exc
    if not isinstance(event, dict):
        raise HTTPException(status_code=400, detail="invalid payload")

    msg = parse_webhook(event)
    if msg is None:
        return {"status": "ignored"}
    now = time.time()
    if msg.timestamp and now - msg.timestamp > settings.waha_max_message_age_s:
        # After a long disconnect WhatsApp delivers the backlog: do not answer old chats.
        logger.info("old message ignored", extra={"wa_message_id": msg.wa_message_id})
        return {"status": "ignored"}
    msg.received_at = now
    queue: JobQueue = request.app.state.queue
    try:
        enqueued = await queue.enqueue_incoming(msg)
    except Exception as exc:
        # Non-200 makes WAHA retry delivery later; duplicates are dropped by the worker.
        logger.exception("enqueue failed", extra={"wa_message_id": msg.wa_message_id})
        raise HTTPException(status_code=503, detail="queue unavailable") from exc
    return {"status": "ok", "enqueued": enqueued}
