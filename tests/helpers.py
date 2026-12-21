"""Shared test helpers."""

from __future__ import annotations

import itertools
import json
from typing import Any

from app.whatsapp.parser import IncomingMessage, build_text_event
from app.whatsapp.signature import SIGNATURE_HEADER, sign

HMAC_KEY = "test-hmac-key"
WAHA_SESSION = "test-session"
_counter = itertools.count(1)


def incoming(
    text: str | None = "مرحبا",
    *,
    from_wa_id: str = "201000000001",
    wa_message_id: str | None = None,
    simulated: bool = False,
    msg_type: str = "text",
    starts_chat: bool = False,
) -> IncomingMessage:
    return IncomingMessage(
        wa_message_id=wa_message_id or f"MSG.TEST.{next(_counter)}",
        from_wa_id=from_wa_id,
        session=WAHA_SESSION,
        msg_type=msg_type,
        text=text,
        profile_name="Test",
        simulated=simulated,
        starts_chat=starts_chat,
    )


def signed_webhook(text: str, wa_message_id: str = "MSG.X") -> tuple[bytes, dict[str, str]]:
    event = build_text_event(
        wa_message_id=wa_message_id,
        from_wa_id="201000000001",
        text=text,
        session=WAHA_SESSION,
    )
    return signed(event)


def signed(event: dict[str, Any]) -> tuple[bytes, dict[str, str]]:
    body = json.dumps(event, ensure_ascii=False).encode()
    return body, {"Content-Type": "application/json", SIGNATURE_HEADER: sign(body, HMAC_KEY)}
