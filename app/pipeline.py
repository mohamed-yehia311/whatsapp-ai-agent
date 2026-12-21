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

from app.db.models import Business, Conversation, Customer, Message
from app.ratelimit import Counter
from app.services import conversations as convs
from app.whatsapp.client import WhatsAppError, WhatsAppSender
from app.whatsapp.parser import IncomingMessage

logger = logging.getLogger(__name__)

Outcome = Literal["duplicate", "replied", "silent"]

UNSUPPORTED_TYPE_REPLY = "عذرًا، أستطيع حاليًا قراءة الرسائل النصية فقط. اكتب سؤالك من فضلك."
RATE_LIMITED_REPLY = "رسائل كثيرة في وقت قصير 🙏 من فضلك انتظر دقيقة ثم أرسل سؤالك."
COST_CAP_REPLY = "شكرًا لصبرك! سأحوّل المحادثة لأحد الموظفين ليكمل معك."


@dataclass
class TurnContext:
    business: Business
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


async def handle_incoming(msg: IncomingMessage, deps: PipelineDeps) -> Outcome:
    started = time.time()
    body = msg.text if msg.text is not None else f"[{msg.msg_type}]"

    # --- 1. dedupe + store (own short transaction, so the dedupe record is durable) ---
    async with deps.sessionmaker() as session:
        business = await convs.resolve_business(session, msg.session)
        customer = await convs.upsert_customer(
            session, business.id, msg.from_wa_id, msg.profile_name, simulated=msg.simulated
        )
        conv = await convs.open_conversation(session, business.id, customer.id)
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
        business_row = await session.get(Business, locked.business_id)
        assert business_row is not None
        history = await convs.recent_messages(session, locked.id, deps.history_messages)
        ctx = TurnContext(business_row, locked.customer, locked, msg, history)

        if locked.status != "bot":
            # A human owns this conversation: store the message, do not answer.
            await session.commit()
            logger.info("conversation is with a human: bot stays silent")
            return "silent"
        reply: str | None
        limited = await _rate_limited(deps, business_row.id, msg.from_wa_id)
        if limited == "silent":
            await session.commit()
            return "silent"
        if limited == "warn":
            reply = RATE_LIMITED_REPLY
        elif msg.text is None:
            reply = UNSUPPORTED_TYPE_REPLY
        elif locked.tokens_used >= deps.conversation_token_cap:
            # Cost guard: a runaway conversation goes to a human instead of the LLM.
            locked.status = "human"
            locked.handoff_reason = "LLM token cap reached for this conversation"
            ctx.events.append({"type": "handoff", "reason": locked.handoff_reason})
            reply = COST_CAP_REPLY
        else:
            reply = await deps.responder.respond(session, ctx)
        if reply is None:
            await session.commit()
            return "silent"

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


async def _rate_limited(deps: PipelineDeps, business_id: int, wa_id: str) -> str | None:
    """None = ok; "warn" = first message over the limit (tell them once); "silent" = drop."""
    if deps.counter is None:
        return None
    try:
        count = await deps.counter.hit(f"cust:{business_id}:{wa_id}", 60)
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
        if event.get("type") == "handoff":
            await notify_owner(deps, ctx, str(event.get("reason", "")), simulated=simulated)


async def notify_owner(
    deps: PipelineDeps, ctx: TurnContext, reason: str, *, simulated: bool
) -> None:
    owner = (ctx.business.settings or {}).get("owner_wa_id")
    if not owner:
        logger.info("handoff: no owner_wa_id configured; visible in the admin dashboard only")
        return
    who = ctx.customer.name or "عميل"
    wa_id = ctx.customer.wa_id
    contact = "الرقم مخفي" if wa_id.endswith("@lid") else f"+{wa_id}"
    text_ = (
        f"🔔 طلب تحويل لموظف\nالعميل: {who} ({contact})\nالسبب: {reason}\n"
        f"افتح لوحة التحكم للرد: /admin/conversations/{ctx.conversation.id}"
    )
    sender = deps.offline_sender if simulated else deps.sender
    try:
        await sender.send_text(str(owner), text_)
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
