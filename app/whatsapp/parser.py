"""Parse WhatsApp Cloud API webhook payloads into flat `IncomingMessage`s.

Payload shape: entry[].changes[].value.{metadata, contacts[], messages[], statuses[]}.
Only `messages` matter here; delivery `statuses` are ignored.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

# The local simulator sends entry.id == SIMULATOR_ENTRY_ID; replies to it are never sent
# to Meta (see docs/decisions/0003-idempotency-and-webhook.md).
SIMULATOR_ENTRY_ID = "SIMULATOR"


class IncomingMessage(BaseModel):
    wa_message_id: str
    from_wa_id: str
    phone_number_id: str
    msg_type: str
    text: str | None = None
    profile_name: str | None = None
    timestamp: int = 0
    simulated: bool = False
    # Wall-clock time the webhook received it (set by the API): latency includes queue wait.
    received_at: float | None = None


def _text_of(msg: dict[str, Any]) -> str | None:
    kind = msg.get("type")
    if kind == "text":
        body = (msg.get("text") or {}).get("body")
        return str(body) if body is not None else None
    if kind == "button":
        return str((msg.get("button") or {}).get("text") or "") or None
    if kind == "interactive":
        inter = msg.get("interactive") or {}
        reply = inter.get("button_reply") or inter.get("list_reply") or {}
        return str(reply.get("title") or "") or None
    return None


def parse_webhook(payload: dict[str, Any]) -> list[IncomingMessage]:
    out: list[IncomingMessage] = []
    if payload.get("object") != "whatsapp_business_account":
        return out
    for entry in payload.get("entry") or []:
        simulated = entry.get("id") == SIMULATOR_ENTRY_ID
        for change in entry.get("changes") or []:
            value = change.get("value") or {}
            phone_number_id = str((value.get("metadata") or {}).get("phone_number_id") or "")
            names = {
                c.get("wa_id"): (c.get("profile") or {}).get("name")
                for c in value.get("contacts") or []
            }
            for msg in value.get("messages") or []:
                if "id" not in msg or "from" not in msg:
                    continue
                out.append(
                    IncomingMessage(
                        wa_message_id=str(msg["id"]),
                        from_wa_id=str(msg["from"]),
                        phone_number_id=phone_number_id,
                        msg_type=str(msg.get("type") or "unknown"),
                        text=_text_of(msg),
                        profile_name=names.get(msg["from"]),
                        timestamp=int(msg.get("timestamp") or 0),
                        simulated=simulated,
                    )
                )
    return out


def build_text_payload(
    *,
    wa_message_id: str,
    from_wa_id: str,
    text: str,
    phone_number_id: str,
    profile_name: str = "Test Customer",
    timestamp: int = 0,
    entry_id: str = SIMULATOR_ENTRY_ID,
) -> dict[str, Any]:
    """Build a Meta-shaped webhook payload (used by the simulator, tests and load test)."""
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": entry_id,
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": "0000",
                                "phone_number_id": phone_number_id,
                            },
                            "contacts": [{"profile": {"name": profile_name}, "wa_id": from_wa_id}],
                            "messages": [
                                {
                                    "from": from_wa_id,
                                    "id": wa_message_id,
                                    "timestamp": str(timestamp),
                                    "type": "text",
                                    "text": {"body": text},
                                }
                            ],
                        },
                    }
                ],
            }
        ],
    }
