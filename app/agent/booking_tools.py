"""Booking + handoff tools exposed to the agent."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

from app.agent.tools import Tool, ToolContext, ToolInputError
from app.booking import service as booking
from app.llm.base import ToolSpec

MAX_SLOTS_SHOWN = 12
LOOKAHEAD_DAYS = 14


def _parse_date(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise ToolInputError("date must be YYYY-MM-DD") from exc


def _parse_local(ctx: ToolContext, day: Any, hhmm: Any) -> datetime:
    d = _parse_date(day)
    try:
        h, m = str(hhmm).strip().split(":")[:2]
        tz = booking.local_tz(ctx.business)
        return datetime(d.year, d.month, d.day, int(h), int(m), tzinfo=tz)
    except ValueError as exc:
        raise ToolInputError("time must be HH:MM (24h, local time)") from exc


def _service_id(args: dict[str, Any]) -> int:
    try:
        return int(args["service_id"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ToolInputError("service_id (integer) is required") from exc


async def _list_slots(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    try:
        service = await booking.get_service(ctx.session, ctx.business, _service_id(args))
    except booking.BookingError as exc:
        raise ToolInputError(str(exc)) from exc
    day = _parse_date(args.get("date"))
    slots = await booking.available_slots(ctx.session, ctx.business, service, day)
    result: dict[str, Any] = {
        "service": service.name,
        "date": day.isoformat(),
        "weekday": f"{day:%A}",
        "slots": [f"{s:%H:%M}" for s in slots[:MAX_SLOTS_SHOWN]],
    }
    if not slots:
        for offset in range(1, LOOKAHEAD_DAYS + 1):
            nxt = date.fromordinal(day.toordinal() + offset)
            later = await booking.available_slots(ctx.session, ctx.business, service, nxt)
            if later:
                result["next_available"] = {
                    "date": nxt.isoformat(),
                    "weekday": f"{nxt:%A}",
                    "slots": [f"{s:%H:%M}" for s in later[:MAX_SLOTS_SHOWN]],
                }
                break
    return result


async def _book(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    try:
        service = await booking.get_service(ctx.session, ctx.business, _service_id(args))
        starts = _parse_local(ctx, args.get("date"), args.get("time"))
        appt = await booking.book(ctx.session, ctx.business, ctx.customer, service, starts)
    except booking.SlotTaken as exc:
        return {"ok": False, "error": str(exc), "hint": "call list_available_slots again"}
    except booking.BookingError as exc:
        return {"ok": False, "error": str(exc)}
    local = appt.starts_at.astimezone(booking.local_tz(ctx.business))
    ctx.events.append({"type": "booked", "appointment_id": appt.id})
    return {
        "ok": True,
        "appointment_id": appt.id,
        "service": service.name,
        "starts_at": f"{local:%A %Y-%m-%d %H:%M}",
        "duration_min": service.duration_min,
        "price": booking.format_price(service.price) if service.price is not None else None,
    }


async def _my_appointments(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    tz = booking.local_tz(ctx.business)
    appts = await booking.customer_appointments(ctx.session, ctx.customer)
    return {
        "appointments": [
            {
                "appointment_id": a.id,
                "service": a.service.name,
                "starts_at": f"{a.starts_at.astimezone(tz):%A %Y-%m-%d %H:%M}",
            }
            for a in appts
        ]
    }


async def _cancel(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    try:
        appointment_id = int(args["appointment_id"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ToolInputError("appointment_id (integer) is required") from exc
    try:
        appt = await booking.cancel(ctx.session, ctx.customer, appointment_id)
    except booking.BookingError as exc:
        return {"ok": False, "error": str(exc)}
    ctx.events.append({"type": "cancelled", "appointment_id": appt.id})
    return {"ok": True, "appointment_id": appt.id, "status": appt.status}


async def _handoff(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    reason = str(args.get("reason") or "customer asked for a human")[:500]
    ctx.conversation.status = "human"
    ctx.conversation.handoff_reason = reason
    ctx.events.append({"type": "handoff", "reason": reason, "at": datetime.now(UTC).isoformat()})
    return {
        "ok": True,
        "message": "Conversation handed to staff. Tell the customer a team member will reply "
        "here soon. Do not promise an exact time.",
    }


_SERVICE_ID = {"type": "integer", "description": "Service id from the services list."}

list_slots_tool = Tool(
    ToolSpec(
        "list_available_slots",
        "Free start times for a service on a date (business local time). If the day is full "
        "or closed, also returns the next available day.",
        {
            "type": "object",
            "properties": {
                "service_id": _SERVICE_ID,
                "date": {"type": "string", "description": "YYYY-MM-DD"},
            },
            "required": ["service_id", "date"],
        },
    ),
    _list_slots,
)
book_tool = Tool(
    ToolSpec(
        "book_appointment",
        "Book a service at a free slot, after the customer confirmed service, date and time.",
        {
            "type": "object",
            "properties": {
                "service_id": _SERVICE_ID,
                "date": {"type": "string", "description": "YYYY-MM-DD"},
                "time": {"type": "string", "description": "HH:MM, 24h local time"},
            },
            "required": ["service_id", "date", "time"],
        },
    ),
    _book,
)
my_appointments_tool = Tool(
    ToolSpec(
        "list_my_appointments",
        "The customer's upcoming booked appointments (ids, service, local time).",
        {"type": "object", "properties": {}},
    ),
    _my_appointments,
)
cancel_tool = Tool(
    ToolSpec(
        "cancel_appointment",
        "Cancel one of the customer's appointments by id (get ids from list_my_appointments).",
        {
            "type": "object",
            "properties": {"appointment_id": {"type": "integer"}},
            "required": ["appointment_id"],
        },
    ),
    _cancel,
)
handoff_tool = Tool(
    ToolSpec(
        "handoff_to_human",
        "Hand the conversation to a human staff member (customer asks for a person, complains, "
        "or you cannot help). The bot stops replying in this conversation.",
        {
            "type": "object",
            "properties": {"reason": {"type": "string", "description": "Short reason."}},
            "required": ["reason"],
        },
    ),
    _handoff,
)

BOOKING_TOOLS = [list_slots_tool, book_tool, my_appointments_tool, cancel_tool]
