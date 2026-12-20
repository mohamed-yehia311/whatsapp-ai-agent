import asyncio
import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.agent import AgentResponder
from app.agent.registry import build_tool_registry
from app.booking import service as booking
from app.config import get_settings
from app.db.models import Appointment, Business, Conversation, Customer, Message, Service
from app.db.session import get_sessionmaker
from app.llm.base import LLMResponse, ToolCall
from app.llm.fake import ScriptedLLM
from app.pipeline import PipelineDeps, handle_incoming
from app.whatsapp.client import FakeWhatsAppClient
from tests.helpers import PHONE_NUMBER_ID, incoming

CAIRO = ZoneInfo("Africa/Cairo")


def next_weekday(weekday: int, min_days_ahead: int = 2) -> date:
    """Next date with the given weekday (Mon=0) at least `min_days_ahead` days away."""
    d = datetime.now(CAIRO).date() + timedelta(days=min_days_ahead)
    return d + timedelta(days=(weekday - d.weekday()) % 7)


SATURDAY = next_weekday(5)
FRIDAY = next_weekday(4)


def at(day: date, hhmm: str) -> datetime:
    h, m = map(int, hhmm.split(":"))
    return datetime(day.year, day.month, day.day, h, m, tzinfo=CAIRO)


async def _setup(
    session: AsyncSession, owner: str | None = None
) -> tuple[Business, Customer, Service, Service]:
    settings: dict[str, Any] = {"owner_wa_id": owner} if owner else {}
    biz = Business(name="عيادة الابتسامة", wa_phone_number_id=PHONE_NUMBER_ID, settings=settings)
    session.add(biz)
    await session.flush()
    cust = Customer(business_id=biz.id, wa_id="201000000001", name="Test")
    checkup = Service(business_id=biz.id, name="كشف", duration_min=30, price=Decimal(200))
    whitening = Service(business_id=biz.id, name="تبييض", duration_min=60, price=Decimal(2500))
    session.add_all([cust, checkup, whitening])
    await session.commit()
    return biz, cust, checkup, whitening


async def test_slots_follow_opening_hours_and_bookings(session: AsyncSession) -> None:
    biz, cust, checkup, whitening = await _setup(session)
    slots = await booking.available_slots(session, biz, checkup, SATURDAY)
    assert slots[0] == at(SATURDAY, "10:00") and slots[-1] == at(SATURDAY, "19:30")
    assert len(slots) == 20
    assert await booking.available_slots(session, biz, checkup, FRIDAY) == []  # closed

    await booking.book(session, biz, cust, whitening, at(SATURDAY, "11:00"))
    await session.commit()
    after = await booking.available_slots(session, biz, checkup, SATURDAY)
    assert at(SATURDAY, "11:00") not in after and at(SATURDAY, "11:30") not in after
    assert at(SATURDAY, "10:30") in after and at(SATURDAY, "12:00") in after
    # a 60-min service cannot start at 10:30 (would overlap 11:00)
    assert at(SATURDAY, "10:30") not in await booking.available_slots(
        session, biz, whitening, SATURDAY
    )


async def test_slots_respect_minimum_notice(session: AsyncSession) -> None:
    biz, _, checkup, _ = await _setup(session)
    now = at(SATURDAY, "12:10").astimezone(UTC)
    slots = await booking.available_slots(session, biz, checkup, SATURDAY, now=now)
    assert slots[0] == at(SATURDAY, "13:30")  # 60 min notice, next 30-min step


async def test_double_booking_is_refused(session: AsyncSession) -> None:
    biz, cust, checkup, whitening = await _setup(session)
    await booking.book(session, biz, cust, checkup, at(SATURDAY, "10:00"))
    with pytest.raises(booking.SlotTaken):
        await booking.book(session, biz, cust, checkup, at(SATURDAY, "10:00"))
    with pytest.raises(booking.SlotTaken):  # overlapping, different service
        await booking.book(session, biz, cust, whitening, at(SATURDAY, "09:30"))
    with pytest.raises(booking.SlotTaken):  # off the 30-min grid
        await booking.book(session, biz, cust, checkup, at(SATURDAY, "10:10"))


async def test_database_constraint_blocks_overlap_even_without_app_checks(
    session: AsyncSession,
) -> None:
    from sqlalchemy.exc import IntegrityError

    biz, cust, checkup, _ = await _setup(session)
    start = at(SATURDAY, "15:00").astimezone(UTC)
    session.add(
        Appointment(
            business_id=biz.id,
            customer_id=cust.id,
            service_id=checkup.id,
            starts_at=start,
            ends_at=start + timedelta(minutes=30),
        )
    )
    await session.flush()
    session.add(
        Appointment(
            business_id=biz.id,
            customer_id=cust.id,
            service_id=checkup.id,
            starts_at=start + timedelta(minutes=15),
            ends_at=start + timedelta(minutes=45),
        )
    )
    with pytest.raises(IntegrityError, match="ex_appointments_no_overlap"):
        await session.flush()


async def test_concurrent_bookings_only_one_wins(session: AsyncSession) -> None:
    biz, _, checkup, _ = await _setup(session)
    customers = [Customer(business_id=biz.id, wa_id=f"20100000010{i}") for i in range(5)]
    session.add_all(customers)
    await session.commit()

    async def attempt(customer_id: int) -> str:
        async with get_sessionmaker()() as s:
            b = await s.get(Business, biz.id)
            c = await s.get(Customer, customer_id)
            svc = await s.get(Service, checkup.id)
            assert b and c and svc
            try:
                await booking.book(s, b, c, svc, at(SATURDAY, "17:00"))
                await s.commit()
                return "booked"
            except booking.SlotTaken:
                return "taken"

    results = await asyncio.gather(*(attempt(c.id) for c in customers))
    assert sorted(results) == ["booked"] + ["taken"] * 4


async def test_cancel_frees_slot_and_checks_owner(session: AsyncSession) -> None:
    biz, cust, checkup, _ = await _setup(session)
    stranger = Customer(business_id=biz.id, wa_id="201555")
    session.add(stranger)
    appt = await booking.book(session, biz, cust, checkup, at(SATURDAY, "12:00"))
    with pytest.raises(booking.BookingError):
        await booking.cancel(session, stranger, appt.id)
    await booking.cancel(session, cust, appt.id)
    with pytest.raises(booking.BookingError):
        await booking.cancel(session, cust, appt.id)
    assert at(SATURDAY, "12:00") in await booking.available_slots(session, biz, checkup, SATURDAY)
    await booking.book(session, biz, cust, checkup, at(SATURDAY, "12:00"))  # re-bookable


async def test_max_upcoming_appointments_per_customer(session: AsyncSession) -> None:
    biz, cust, checkup, _ = await _setup(session)
    for t in ("10:00", "11:00", "12:00"):
        await booking.book(session, biz, cust, checkup, at(SATURDAY, t))
    with pytest.raises(booking.BookingError, match="maximum"):
        await booking.book(session, biz, cust, checkup, at(SATURDAY, "13:00"))


# ---------------------------------------------------------------- agent tools + handoff


def _deps_with(llm: ScriptedLLM, sender: FakeWhatsAppClient) -> PipelineDeps:
    return PipelineDeps(
        get_sessionmaker(),
        sender,
        FakeWhatsAppClient(),
        AgentResponder(llm, get_settings(), tools=build_tool_registry),
    )


def _tool_result(llm: ScriptedLLM, call_index: int) -> dict[str, Any]:
    return json.loads(llm.calls[call_index][1][-1].content)


async def test_agent_lists_slots_books_lists_and_cancels(session: AsyncSession) -> None:
    _, _, checkup, _ = await _setup(session)
    sat, fri = SATURDAY.isoformat(), FRIDAY.isoformat()
    llm = ScriptedLLM(
        [
            LLMResponse(
                None,
                [ToolCall("1", "list_available_slots", {"service_id": checkup.id, "date": fri})],
            ),
            LLMResponse("متاح السبت 10:00"),
            LLMResponse(
                None,
                [
                    ToolCall(
                        "2",
                        "book_appointment",
                        {"service_id": checkup.id, "date": sat, "time": "10:00"},
                    )
                ],
            ),
            LLMResponse("تم الحجز ✅"),
            LLMResponse(None, [ToolCall("3", "list_my_appointments", {})]),
            LLMResponse(None, [ToolCall("4", "cancel_appointment", {"appointment_id": 1})]),
            LLMResponse("تم الإلغاء"),
        ]
    )
    deps = _deps_with(llm, FakeWhatsAppClient())
    await handle_incoming(incoming("عايز أحجز كشف يوم الجمعة"), deps)
    slots = _tool_result(llm, 1)
    assert slots["slots"] == [] and slots["next_available"]["date"] == sat
    assert "1: كشف (30 min, 200 EGP)" in llm.calls[0][0]  # services in the system prompt

    await handle_incoming(incoming("تمام السبت الساعة 10"), deps)
    booked = _tool_result(llm, 3)
    assert booked["ok"] and booked["appointment_id"] == 1 and "10:00" in booked["starts_at"]

    await handle_incoming(incoming("الغي الحجز"), deps)
    assert _tool_result(llm, 5)["appointments"][0]["appointment_id"] == 1
    assert _tool_result(llm, 6) == {"ok": True, "appointment_id": 1, "status": "cancelled"}
    appt = await session.scalar(select(Appointment).execution_options(populate_existing=True))
    assert appt is not None and appt.status == "cancelled"


async def test_agent_booking_taken_slot_returns_error_to_model(session: AsyncSession) -> None:
    biz, cust, checkup, _ = await _setup(session)
    await booking.book(session, biz, cust, checkup, at(SATURDAY, "10:00"))
    await session.commit()
    llm = ScriptedLLM(
        [
            LLMResponse(
                None,
                [
                    ToolCall(
                        "1",
                        "book_appointment",
                        {"service_id": checkup.id, "date": SATURDAY.isoformat(), "time": "10:00"},
                    )
                ],
            ),
            LLMResponse("الموعد محجوز"),
        ]
    )
    await handle_incoming(
        incoming("احجز", from_wa_id="20111"), _deps_with(llm, FakeWhatsAppClient())
    )
    result = _tool_result(llm, 1)
    assert result["ok"] is False and "not available" in result["error"]


async def test_bad_tool_arguments_become_errors(session: AsyncSession) -> None:
    await _setup(session)
    llm = ScriptedLLM(
        [
            LLMResponse(
                None,
                [
                    ToolCall("1", "list_available_slots", {"service_id": 999, "date": "x"}),
                    ToolCall("2", "book_appointment", {"service_id": "a"}),
                    ToolCall("3", "cancel_appointment", {}),
                ],
            ),
            LLMResponse("sorry"),
        ]
    )
    await handle_incoming(incoming("x"), _deps_with(llm, FakeWhatsAppClient()))
    msgs = llm.calls[1][1]
    errors = [json.loads(m.content).get("error") for m in msgs[-3:]]
    assert errors[0] == "unknown service_id 999"
    assert "service_id" in errors[1] and "appointment_id" in errors[2]


async def test_handoff_notifies_owner_and_bot_goes_silent(session: AsyncSession) -> None:
    await _setup(session, owner="201999999999")
    sender = FakeWhatsAppClient()
    llm = ScriptedLLM(
        [
            LLMResponse(None, [ToolCall("1", "handoff_to_human", {"reason": "شكوى من التأخير"})]),
            LLMResponse("حاضر، هحولك لحد من الفريق حالًا 🙏"),
        ]
    )
    deps = _deps_with(llm, sender)
    assert await handle_incoming(incoming("عايز أكلم حد مسؤول، عندي شكوى"), deps) == "replied"
    to_customer, to_owner = sender.sent
    assert to_customer == ("201000000001", "حاضر، هحولك لحد من الفريق حالًا 🙏")
    assert to_owner[0] == "201999999999" and "شكوى من التأخير" in to_owner[1]

    conv = await session.scalar(select(Conversation).execution_options(populate_existing=True))
    assert conv is not None and conv.status == "human" and conv.handoff_reason == "شكوى من التأخير"

    assert await handle_incoming(incoming("انتو فين؟"), deps) == "silent"
    assert len(sender.sent) == 2 and len(llm.calls) == 2  # no LLM call, no reply
    last = await session.scalar(select(Message).order_by(Message.id.desc()).limit(1))
    assert last is not None and last.body == "انتو فين؟" and last.direction == "in"
