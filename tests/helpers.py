"""Shared test helpers."""

from __future__ import annotations

import itertools
import json

from app.whatsapp.parser import IncomingMessage, build_text_payload
from app.whatsapp.signature import sign

APP_SECRET = "test-app-secret"
PHONE_NUMBER_ID = "100200300"
_counter = itertools.count(1)


def incoming(
    text: str | None = "مرحبا",
    *,
    from_wa_id: str = "201000000001",
    wa_message_id: str | None = None,
    simulated: bool = False,
    msg_type: str = "text",
) -> IncomingMessage:
    return IncomingMessage(
        wa_message_id=wa_message_id or f"wamid.TEST.{next(_counter)}",
        from_wa_id=from_wa_id,
        phone_number_id=PHONE_NUMBER_ID,
        msg_type=msg_type,
        text=text,
        profile_name="Test",
        simulated=simulated,
    )


def signed_webhook(
    text: str, wa_message_id: str = "wamid.X", entry_id: str = "123"
) -> tuple[bytes, dict[str, str]]:
    payload = build_text_payload(
        wa_message_id=wa_message_id,
        from_wa_id="201000000001",
        text=text,
        phone_number_id=PHONE_NUMBER_ID,
        entry_id=entry_id,
    )
    body = json.dumps(payload, ensure_ascii=False).encode()
    return body, {"Content-Type": "application/json", "X-Hub-Signature-256": sign(body, APP_SECRET)}
