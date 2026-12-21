"""Processing of one incoming WhatsApp message (runs in the worker).

1. dedupe: store the inbound message; UNIQUE wa_message_id => duplicates stop here
2. load conversation + history (serialized per conversation with an advisory lock)
3. ask the responder (echo in Phase 1, the LLM agent later) for a reply
4. store the reply, then send it (retries + backoff inside the WhatsApp client)
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import Conversation, Customer, Message
from app.language import detect_language
from app.profile import Profile
from app.ratelimit import Counter
from app.services import conversations as convs
from app.whatsapp.client import WhatsAppError, WhatsAppSender
from app.whatsapp.parser import IncomingMessage, display_id

logger = logging.getLogger(__name__)

Outcome = Literal["duplicate", "replied", "silent"]

UNSUPPORTED_TYPE_REPLY = (
    "أقرأ الرسائل النصية فقط، اكتب سؤالك من فضلك.\nI can only read text messages."
)
RATE_LIMITED_REPLY = (
    "رسائل كثيرة في وقت قصير 🙏 انتظر دقيقة من فضلك.\nToo many messages, please wait a minute."
)
COST_CAP_REPLY = (
    "وصلنا للحد الأقصى لهذه المحادثة 🙏 هرد عليك هنا بنفسي.\n"
    "This chat reached its limit. I will reply here myself."
)


@dataclass
class TurnContext:
    customer: Customer
    conversation: Conversation
    inbound: IncomingMessage
    history: list[Message]
    # Side effects requested during the turn (e.g. notify the owner), run after commit.
    events: list[dict[str, Any]] = field(default_factory=list)


class Responder(Protocol):
    async def respond(self, session: AsyncSession, ctx: TurnContext) -> str | None:
        """Return the reply text, or None to stay silent."""
        ...


class EchoResponder:
    async def respond(self, session: AsyncSession, ctx: TurnContext) -> str | None:
        return f"وصلتني رسالتك: {ctx.inbound.text}"


@dataclass
class PipelineDeps:
    sessionmaker: async_sessionmaker[AsyncSession]
    sender: WhatsAppSender
    offline_sender: WhatsAppSender
    responder: Responder
    history_messages: int = 10
    counter: Counter | None = None  # Redis counters; None disables rate limiting
    rate_limit_per_minute: int = 10
    conversation_token_cap: int = 60_000
    profile: Profile | None = None  # its optional intro opens every new chat
    owner_phone: str = ""  # who `notify_owner` writes to


async def handle_incoming(msg: IncomingMessage, deps: PipelineDeps) -> Outcome:
    started = time.time()
    body = msg.text if msg.text is not None else f"[{msg.msg_type}]"

    # --- 1. dedupe + store (own short transaction, so the dedupe record is durable) ---
    async with deps.sessionmaker() as session:
        customer = await convs.upsert_customer(
            session, msg.from_wa_id, msg.profile_name, simulated=msg.simulated
        )
        conv = await convs.open_conversation(session, customer.id, fresh=msg.starts_chat)
        inserted = await convs.insert_inbound(session, conv.id, msg.wa_message_id, body)
        if inserted is None:
            await session.rollback()
            logger.info("duplicate message dropped")
            return "duplicate"
        await session.commit()
        conversation_id = conv.id

    # --- 2/3. build the reply, one conversation at a time ---
    async with deps.sessionmaker() as session:
        # Transaction-scoped advisory lock: two messages of the same conversation are
        # answered in order, never in parallel (released automatically on commit).
        await session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": conversation_id})
        locked = await session.scalar(
            select(Conversation).where(Conversation.id == conversation_id)
        )
        assert locked is not None
        history = await convs.recent_messages(session, locked.id, deps.history_messages)
        ctx = TurnContext(locked.customer, locked, msg, history)

        reply: str | None
        limited = await _rate_limited(deps, msg.from_wa_id)
        if limited == "silent":
            await session.commit()
            return "silent"
        if limited == "warn":
            reply = RATE_LIMITED_REPLY
        elif msg.text is None:
            reply = UNSUPPORTED_TYPE_REPLY
        elif locked.tokens_used >= deps.conversation_token_cap:
            # Cost guard: a runaway conversation stops using the LLM.
            reply = COST_CAP_REPLY
        else:
            reply = await deps.responder.respond(session, ctx)
        if reply is None:
            await session.commit()
            return "silent"

        intros = deps.profile.intro if deps.profile else {}
        if intros and len(history) == 1:  # first message of a chat
            lang = detect_language(msg.text) or "English"
            if intro := intros.get(lang) or next(iter(intros.values())):
                reply = f"{intro}\n\n{reply}"
        received = msg.received_at or started
        latency_ms = max(0, int((time.time() - received) * 1000))
        out = await convs.add_outbound(session, locked.id, reply, latency_ms=latency_ms)
        await session.commit()
        out_id = out.id

    # --- 4. send outside the transaction ---
    await deliver(deps, msg.from_wa_id, reply, out_id, simulated=msg.simulated)
    await run_events(deps, ctx, simulated=msg.simulated)
    logger.info("replied", extra={"latency_ms": latency_ms})
    return "replied"


async def _rate_limited(deps: PipelineDeps, wa_id: str) -> str | None:
    """None = ok; "warn" = first message over the limit (tell them once); "silent" = drop."""
    if deps.counter is None:
        return None
    try:
        count = await deps.counter.hit(f"cust:{wa_id}", 60)
    except Exception:  # Redis trouble must not take the bot down
        logger.exception("rate limiter unavailable")
        return None
    if count <= deps.rate_limit_per_minute:
        return None
    logger.warning("rate limited", extra={"count": count})
    return "warn" if count == deps.rate_limit_per_minute + 1 else "silent"


async def run_events(deps: PipelineDeps, ctx: TurnContext, *, simulated: bool) -> None:
    """Side effects requested by tools, run after the turn is committed."""
    for event in ctx.events:
        if event.get("type") == "notify_owner":
            await notify_owner(deps, ctx, str(event.get("summary", "")), simulated=simulated)


async def notify_owner(
    deps: PipelineDeps, ctx: TurnContext, summary: str, *, simulated: bool
) -> None:
    if not deps.owner_phone:
        logger.warning("OWNER_PHONE not set: nobody was notified")
        return
    who = ctx.customer.name or "Someone"
    text_ = f"🔔 {who} ({display_id(ctx.customer.wa_id)}) is waiting for you\n{summary}"
    sender = deps.offline_sender if simulated else deps.sender
    try:
        await sender.send_text(deps.owner_phone, text_)
    except WhatsAppError as exc:
        logger.error("owner notification failed: %s", exc)


async def deliver(
    deps: PipelineDeps, to: str, body: str, message_id: int, *, simulated: bool = False
) -> None:
    """Send a stored outbound message and record its delivery status."""
    sender = deps.offline_sender if simulated else deps.sender
    wa_id: str | None = None
    try:
        result = await sender.send_text(to, body)
        status, wa_id = result.status, result.wa_message_id
    except WhatsAppError as exc:
        logger.error("send failed: %s", exc)
        status = "failed"
    async with deps.sessionmaker() as session:
        msg = await session.get(Message, message_id)
        if msg is not None:
            msg.delivery_status = status
            msg.wa_message_id = wa_id
            await session.commit()
