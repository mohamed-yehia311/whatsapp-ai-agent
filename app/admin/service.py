"""Queries and actions behind the admin API and dashboard. Always scoped to one business."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import Select, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.db.models import (
    Appointment,
    Conversation,
    Customer,
    KbChunk,
    KbDocument,
    Message,
)
from app.services.conversations import add_outbound
from app.whatsapp.client import FakeWhatsAppClient, WhatsAppError, WhatsAppSender


class NotFound(LookupError):
    pass


@dataclass
class ConversationRow:
    id: int
    status: str
    customer_name: str | None
    customer_wa_id: str
    last_message_at: datetime
    last_message: str | None
    handoff_reason: str | None
    tokens_used: int
    simulated: bool


def _last_message_subquery() -> Select[tuple[str]]:
    m = aliased(Message)
    return (
        select(m.body)
        .where(m.conversation_id == Conversation.id)
        .order_by(m.id.desc())
        .limit(1)
        .scalar_subquery()  # type: ignore[return-value]
    )


async def list_conversations(
    session: AsyncSession,
    business_id: int,
    *,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
    conversation_id: int | None = None,
) -> list[ConversationRow]:
    last = _last_message_subquery()
    stmt = (
        select(Conversation, Customer, last.label("last_body"))
        .join(Customer, Customer.id == Conversation.customer_id)
        .where(Conversation.business_id == business_id)
        .order_by(Conversation.last_message_at.desc())
        .limit(min(limit, 200))
        .offset(offset)
    )
    if status:
        stmt = stmt.where(Conversation.status == status)
    if conversation_id is not None:
        stmt = stmt.where(Conversation.id == conversation_id)
    rows = await session.execute(stmt)
    return [
        ConversationRow(
            id=c.id,
            status=c.status,
            customer_name=cu.name,
            customer_wa_id=cu.wa_id,
            last_message_at=c.last_message_at,
            last_message=body,
            handoff_reason=c.handoff_reason,
            tokens_used=c.tokens_used,
            simulated=cu.simulated,
        )
        for c, cu, body in rows.unique().all()
    ]


async def conversation_row(
    session: AsyncSession, business_id: int, conversation_id: int
) -> ConversationRow:
    rows = await list_conversations(session, business_id, conversation_id=conversation_id)
    if not rows:
        raise NotFound(f"conversation {conversation_id}")
    return rows[0]


async def get_conversation(
    session: AsyncSession, business_id: int, conversation_id: int
) -> Conversation:
    conv = await session.get(Conversation, conversation_id, populate_existing=True)
    if conv is None or conv.business_id != business_id:
        raise NotFound(f"conversation {conversation_id}")
    return conv


async def transcript(session: AsyncSession, conversation_id: int) -> list[Message]:
    rows = await session.scalars(
        select(Message).where(Message.conversation_id == conversation_id).order_by(Message.id)
    )
    return list(rows.all())


async def set_status(
    session: AsyncSession, business_id: int, conversation_id: int, status: str
) -> Conversation:
    if status not in ("bot", "human", "closed"):
        raise ValueError("invalid status")
    conv = await get_conversation(session, business_id, conversation_id)
    if status == "bot" and conv.status == "closed":
        raise ValueError("a closed conversation cannot be reopened")
    conv.status = status
    if status == "bot":
        conv.handoff_reason = None
    elif status == "human" and not conv.handoff_reason:
        conv.handoff_reason = "taken over by staff"
    await session.commit()
    return conv


async def manual_reply(
    session: AsyncSession,
    business_id: int,
    conversation_id: int,
    text: str,
    sender: WhatsAppSender,
) -> Message:
    """Staff reply: stored as sender=human, sent on WhatsApp, and the bot is paused."""
    text = text.strip()
    if not text:
        raise ValueError("empty reply")
    conv = await get_conversation(session, business_id, conversation_id)
    if conv.status == "closed":
        raise ValueError("conversation is closed")
    if conv.status == "bot":
        conv.status = "human"
        conv.handoff_reason = "staff replied"
    msg = await add_outbound(session, conv.id, text[:4096], sender="human")
    await session.commit()

    customer = conv.customer
    real_sender = FakeWhatsAppClient(status="simulated") if customer.simulated else sender
    try:
        result = await real_sender.send_text(customer.wa_id, msg.body)
        msg.delivery_status, msg.wa_message_id = result.status, result.wa_message_id
    except WhatsAppError as exc:
        msg.delivery_status = "failed"
        await session.commit()
        raise ValueError(f"saved, but WhatsApp refused it: {exc}") from exc
    await session.commit()
    return msg


async def list_appointments(
    session: AsyncSession, business_id: int, *, upcoming_only: bool = True, limit: int = 200
) -> list[Appointment]:
    stmt = (
        select(Appointment)
        .where(Appointment.business_id == business_id)
        .order_by(Appointment.starts_at)
        .limit(limit)
    )
    if upcoming_only:
        stmt = stmt.where(Appointment.starts_at >= datetime.now(UTC))
    return list((await session.scalars(stmt)).unique().all())


@dataclass
class KbDocumentRow:
    id: int
    title: str
    source: str
    chunks: int
    created_at: datetime


async def list_documents(session: AsyncSession, business_id: int) -> list[KbDocumentRow]:
    rows = await session.execute(
        select(KbDocument, func.count(KbChunk.id))
        .outerjoin(KbChunk, KbChunk.document_id == KbDocument.id)
        .where(KbDocument.business_id == business_id)
        .group_by(KbDocument.id)
        .order_by(KbDocument.created_at.desc())
    )
    return [KbDocumentRow(d.id, d.title, d.source, n, d.created_at) for d, n in rows.all()]


async def delete_document(session: AsyncSession, business_id: int, document_id: int) -> None:
    result = await session.execute(
        delete(KbDocument).where(
            KbDocument.id == document_id, KbDocument.business_id == business_id
        )
    )
    if result.rowcount == 0:  # type: ignore[attr-defined]
        raise NotFound(f"document {document_id}")
    await session.commit()
