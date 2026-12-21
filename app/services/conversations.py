"""Persistence helpers for customers, conversations and messages."""

from __future__ import annotations

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Conversation, Customer, Message


async def upsert_customer(
    session: AsyncSession,
    wa_id: str,
    name: str | None,
    *,
    simulated: bool = False,
) -> Customer:
    stmt = (
        pg_insert(Customer)
        .values(wa_id=wa_id, name=name, simulated=simulated)
        .on_conflict_do_update(
            index_elements=["wa_id"],
            set_={"name": func.coalesce(pg_insert(Customer).excluded.name, Customer.name)},
        )
        .returning(Customer.id)
    )
    customer_id = (await session.execute(stmt)).scalar_one()
    customer = await session.get(Customer, customer_id, populate_existing=True)
    assert customer is not None
    return customer


async def open_conversation(
    session: AsyncSession, customer_id: int, *, fresh: bool = False
) -> Conversation:
    """Latest non-closed conversation for the customer, or a new one (`fresh` forces a new one).

    Safe under concurrency because `upsert_customer` (ON CONFLICT DO UPDATE) row-locks the
    customer for the rest of the transaction; a partial UNIQUE index backs this up.
    """
    if fresh:
        await session.execute(
            update(Conversation)
            .where(Conversation.customer_id == customer_id, Conversation.status != "closed")
            .values(status="closed")
        )
    conv = await session.scalar(
        select(Conversation)
        .where(Conversation.customer_id == customer_id, Conversation.status != "closed")
        .order_by(Conversation.id.desc())
        .limit(1)
    )
    if conv:
        return conv
    conv = Conversation(customer_id=customer_id, status="bot")
    session.add(conv)
    await session.flush()
    return conv


async def insert_inbound(
    session: AsyncSession, conversation_id: int, wa_message_id: str, body: str
) -> int | None:
    """Insert an inbound message; returns None if this wa_message_id was already stored.

    `ON CONFLICT DO NOTHING` on the UNIQUE wa_message_id makes this atomic: two workers
    racing on the same message cannot both insert it.
    """
    stmt = (
        pg_insert(Message)
        .values(
            conversation_id=conversation_id,
            wa_message_id=wa_message_id,
            direction="in",
            sender="customer",
            body=body,
        )
        .on_conflict_do_nothing(index_elements=["wa_message_id"])
        .returning(Message.id)
    )
    inserted = (await session.execute(stmt)).scalar_one_or_none()
    if inserted is not None:
        await touch_conversation(session, conversation_id)
    return inserted


async def add_outbound(
    session: AsyncSession,
    conversation_id: int,
    body: str,
    *,
    sender: str = "bot",
    latency_ms: int | None = None,
) -> Message:
    msg = Message(
        conversation_id=conversation_id,
        direction="out",
        sender=sender,
        body=body,
        latency_ms=latency_ms,
        delivery_status="pending",
    )
    session.add(msg)
    await session.flush()
    await touch_conversation(session, conversation_id)
    return msg


async def touch_conversation(session: AsyncSession, conversation_id: int) -> None:
    await session.execute(
        update(Conversation)
        .where(Conversation.id == conversation_id)
        .values(last_message_at=func.now())
    )


async def recent_messages(session: AsyncSession, conversation_id: int, limit: int) -> list[Message]:
    rows = await session.scalars(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at.desc(), Message.id.desc())
        .limit(limit)
    )
    return list(reversed(rows.all()))
