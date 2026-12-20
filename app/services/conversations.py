"""Persistence helpers for businesses, customers, conversations and messages."""

from __future__ import annotations

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Business, Conversation, Customer, Message


async def resolve_business(session: AsyncSession, phone_number_id: str) -> Business:
    """Business owning this WhatsApp number; else the oldest business; else create one.

    Creation uses INSERT .. ON CONFLICT DO NOTHING so concurrent first messages are safe.
    """
    key = phone_number_id or "unknown"
    found = await session.scalar(select(Business).where(Business.wa_phone_number_id == key))
    if found:
        return found
    oldest = await session.scalar(select(Business).order_by(Business.id).limit(1))
    if oldest:
        return oldest
    await session.execute(
        pg_insert(Business)
        .values(name="My Business", wa_phone_number_id=key, settings={})
        .on_conflict_do_nothing(index_elements=["wa_phone_number_id"])
    )
    created = await session.scalar(select(Business).where(Business.wa_phone_number_id == key))
    assert created is not None
    return created


async def upsert_customer(
    session: AsyncSession,
    business_id: int,
    wa_id: str,
    name: str | None,
    *,
    simulated: bool = False,
) -> Customer:
    stmt = (
        pg_insert(Customer)
        .values(business_id=business_id, wa_id=wa_id, name=name, simulated=simulated)
        .on_conflict_do_update(
            constraint="uq_customers_business_wa",
            set_={"name": func.coalesce(pg_insert(Customer).excluded.name, Customer.name)},
        )
        .returning(Customer.id)
    )
    customer_id = (await session.execute(stmt)).scalar_one()
    customer = await session.get(Customer, customer_id, populate_existing=True)
    assert customer is not None
    return customer


async def open_conversation(
    session: AsyncSession, business_id: int, customer_id: int
) -> Conversation:
    """Latest non-closed conversation for the customer, or a new one.

    Safe under concurrency because `upsert_customer` (ON CONFLICT DO UPDATE) row-locks the
    customer for the rest of the transaction; a partial UNIQUE index backs this up.
    """
    conv = await session.scalar(
        select(Conversation)
        .where(Conversation.customer_id == customer_id, Conversation.status != "closed")
        .order_by(Conversation.id.desc())
        .limit(1)
    )
    if conv:
        return conv
    conv = Conversation(business_id=business_id, customer_id=customer_id, status="bot")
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
