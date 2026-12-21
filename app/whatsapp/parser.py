"""Parse WAHA webhook events into flat `IncomingMessage`s.

Event shape: {"event": "message.any", "session": ..., "payload": {id, from, fromMe, body, ...}}.
Only direct messages matter: groups, statuses, channels and system notifications are ignored.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel

_PHONE_SUFFIXES = {"c.us", "s.whatsapp.net"}
_EVENTS = {"message", "message.any"}


class IncomingMessage(BaseModel):
    wa_message_id: str
    from_wa_id: str  # phone digits, or "<id>@lid" when WhatsApp hides the number
    session: str
    msg_type: str
    text: str | None = None
    profile_name: str | None = None
    timestamp: int = 0
    # The keyword was just used: begin a new conversation, with the introduction.
    starts_chat: bool = False
    # Load-test traffic: stored and answered, but the reply never reaches WhatsApp.
    simulated: bool = False
    # Wall-clock time the webhook received it (set by the API): latency includes queue wait.
    received_at: float | None = None


def normalize_sender(chat_id: str) -> str | None:
    """Stable customer id, or None for chats the bot must not answer (groups, status, ...)."""
    user, _, suffix = chat_id.partition("@")
    user = user.split(":")[0]  # drop the device part: 2010...:12@s.whatsapp.net
    if not user.isdigit():
        return None
    if suffix in _PHONE_SUFFIXES:
        return user
    if suffix == "lid":
        return f"{user}@lid"
    return None


def to_chat_id(wa_id: str) -> str:
    """Inverse of `normalize_sender`; also accepts a hand-typed number such as "+20 100 ..."."""
    if "@" in wa_id:
        return wa_id
    return re.sub(r"\D", "", wa_id) + "@c.us"


def display_id(wa_id: str) -> str:
    """For people: "+2010..." or a note that WhatsApp hides this customer's number."""
    return "hidden number" if wa_id.endswith("@lid") else f"+{wa_id}"


def _content(payload: dict[str, Any]) -> tuple[str, str | None] | None:
    """(type, text); text is None for content the bot cannot read. None = nothing to answer."""
    if payload.get("hasMedia"):
        return "media", None
    if payload.get("location"):
        return "location", None
    if payload.get("vCards"):
        return "contact", None
    body = payload.get("body")
    if isinstance(body, str) and body.strip():
        return "text", body
    return None  # system notification


def _profile_name(payload: dict[str, Any]) -> str | None:
    """The sender's public name sits in engine-specific raw data."""
    data = payload.get("_data")
    if not isinstance(data, dict):
        return None
    info = data.get("Info")
    name = (
        (info.get("PushName") if isinstance(info, dict) else None)
        or data.get("pushName")
        or data.get("notifyName")
    )
    return str(name)[:200] if name else None


def parse_webhook(event: dict[str, Any]) -> IncomingMessage | None:
    payload = event.get("payload")
    if event.get("event") not in _EVENTS or not isinstance(payload, dict) or payload.get("fromMe"):
        return None
    sender = normalize_sender(str(payload.get("from") or ""))
    content = _content(payload)
    if not payload.get("id") or sender is None or content is None:
        return None
    msg_type, text = content
    return IncomingMessage(
        wa_message_id=str(payload["id"]),
        from_wa_id=sender,
        session=str(event.get("session") or "default"),
        msg_type=msg_type,
        text=text,
        profile_name=_profile_name(payload),
        timestamp=int(payload.get("timestamp") or 0),
        simulated=event.get("simulated") is True,
    )


def _ids(payload: dict[str, Any], fields: tuple[str, ...], raw: tuple[str, ...]) -> list[str]:
    """Distinct customer ids found in the payload and in the engine's raw `Info` block."""
    data = payload.get("_data")
    info = data.get("Info") if isinstance(data, dict) else None
    values = [payload.get(f) for f in fields]
    values += [info.get(f) for f in raw] if isinstance(info, dict) else []
    ids = [normalize_sender(v) for v in values if isinstance(v, str)]
    return list(dict.fromkeys(i for i in ids if i))


def sender_ids(event: dict[str, Any]) -> list[str]:
    """WhatsApp may know one person by phone number and by hidden id: return both if given."""
    return _ids(event["payload"], ("from",), ("Chat", "Sender", "SenderAlt"))


def owner_replied_in(event: dict[str, Any]) -> list[str]:
    """Ids of the chat in which the owner typed a message on their own phone, else []."""
    payload = event.get("payload")
    if event.get("event") not in _EVENTS or not isinstance(payload, dict):
        return []
    # source is "api" for the bot's own replies.
    if payload.get("fromMe") is not True or payload.get("source") != "app":
        return []
    return _ids(payload, ("to", "from"), ("Chat", "RecipientAlt"))


def build_text_event(
    *,
    wa_message_id: str,
    from_wa_id: str,
    text: str,
    session: str = "default",
    profile_name: str = "Test Customer",
    timestamp: int = 0,
    simulated: bool = False,
) -> dict[str, Any]:
    """Build a WAHA-shaped event (used by the tests and the load test)."""
    event: dict[str, Any] = {
        "event": "message.any",
        "session": session,
        "payload": {
            "id": wa_message_id,
            "timestamp": timestamp,
            "from": to_chat_id(from_wa_id),
            "fromMe": False,
            "body": text,
            "hasMedia": False,
            "_data": {"Info": {"PushName": profile_name}},
        },
    }
    if simulated:
        event["simulated"] = True
    return event
