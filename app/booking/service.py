"""Services, available slots, booking and cancelling appointments.

Times are stored in UTC (timestamptz) and shown in the business's timezone. Double booking is
prevented by an exclusion constraint in Postgres (see migration 0004 / decision 0008); this
module only translates that into a friendly `SlotTaken` error.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Appointment, Business, Customer, Service

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DEFAULT_HOURS: dict[str, list[list[str]]] = {
    day: ([] if day == "fri" else [["10:00", "20:00"]]) for day in WEEKDAYS
}
MAX_UPCOMING_PER_CUSTOMER = 3


class BookingError(ValueError):
    """Business-rule violation; the message is safe to show to the model / customer."""


class SlotTaken(BookingError):
    pass


@dataclass(frozen=True)
class BookingRules:
    hours: dict[str, list[list[str]]]
    step_min: int
    min_notice_min: int
    horizon_days: int

    @classmethod
    def for_business(cls, business: Business) -> BookingRules:
        s: dict[str, Any] = business.settings or {}
        return cls(
            hours=s.get("opening_hours") or DEFAULT_HOURS,
            step_min=int(s.get("slot_step_min", 30)),
            min_notice_min=int(s.get("min_notice_min", 60)),
            horizon_days=int(s.get("booking_horizon_days", 30)),
        )


def format_price(price: Decimal) -> str:
    """200.00 -> "200", 99.50 -> "99.50"."""
    return f"{price:.0f}" if price == price.to_integral_value() else f"{price:.2f}"


def _hm(value: str) -> time:
    h, m = value.split(":")
    return time(int(h), int(m))


def local_tz(business: Business) -> ZoneInfo:
    return ZoneInfo(business.timezone)


async def get_service(session: AsyncSession, business: Business, service_id: int) -> Service:
    service = await session.get(Service, service_id)
    if service is None or service.business_id != business.id or not service.active:
        raise BookingError(f"unknown service_id {service_id}")
    return service


async def list_services(session: AsyncSession, business_id: int) -> list[Service]:
    rows = await session.scalars(
        select(Service)
        .where(Service.business_id == business_id, Service.active.is_(True))
        .order_by(Service.id)
    )
    return list(rows.all())


async def _booked_between(
    session: AsyncSession, business_id: int, start: datetime, end: datetime
) -> list[tuple[datetime, datetime]]:
    rows = await session.execute(
        select(Appointment.starts_at, Appointment.ends_at).where(
            Appointment.business_id == business_id,
            Appointment.status == "booked",
            Appointment.starts_at < end,
            Appointment.ends_at > start,
        )
    )
    return [(s, e) for s, e in rows.all()]


async def available_slots(
    session: AsyncSession,
    business: Business,
    service: Service,
    day: date,
    *,
    now: datetime | None = None,
) -> list[datetime]:
    """Start times (aware, business-local) where `service` fits and nothing overlaps."""
    rules = BookingRules.for_business(business)
    tz = local_tz(business)
    now = now or datetime.now(UTC)
    if day > (now.astimezone(tz).date() + timedelta(days=rules.horizon_days)):
        return []
    earliest = now + timedelta(minutes=rules.min_notice_min)
    duration = timedelta(minutes=service.duration_min)
    step = timedelta(minutes=rules.step_min)
    windows = [
        (datetime.combine(day, _hm(a), tz), datetime.combine(day, _hm(b), tz))
        for a, b in rules.hours.get(WEEKDAYS[day.weekday()], [])
    ]
    if not windows:
        return []
    booked = await _booked_between(
        session, business.id, min(w[0] for w in windows), max(w[1] for w in windows)
    )
    slots: list[datetime] = []
    for open_at, close_at in windows:
        start = open_at
        while start + duration <= close_at:
            end = start + duration
            if start >= earliest and all(not (s < end and e > start) for s, e in booked):
                slots.append(start)
            start += step
    return slots


async def book(
    session: AsyncSession,
    business: Business,
    customer: Customer,
    service: Service,
    starts_at: datetime,
    *,
    now: datetime | None = None,
) -> Appointment:
    if starts_at.tzinfo is None:
        raise BookingError("start time must be timezone-aware")
    local = starts_at.astimezone(local_tz(business))
    upcoming = await customer_appointments(session, customer, now=now)
    if len(upcoming) >= MAX_UPCOMING_PER_CUSTOMER:
        raise BookingError("customer already has the maximum number of upcoming appointments")
    if local not in await available_slots(session, business, service, local.date(), now=now):
        raise SlotTaken(f"{local:%Y-%m-%d %H:%M} is not available for {service.name}")
    appt = Appointment(
        business_id=business.id,
        customer_id=customer.id,
        service_id=service.id,
        starts_at=starts_at.astimezone(UTC),
        ends_at=(starts_at + timedelta(minutes=service.duration_min)).astimezone(UTC),
        status="booked",
    )
    # The availability check above is only a fast path: two concurrent requests can both see
    # the slot free. The exclusion constraint decides; a SAVEPOINT keeps the outer
    # transaction usable when it fires. Two *concurrent* conflicting inserts wait on each
    # other and Postgres aborts one with a deadlock (40P01) instead of 23P01: same meaning.
    try:
        async with session.begin_nested():
            session.add(appt)
            await session.flush()
    except DBAPIError as exc:
        if _sqlstate(exc) in (EXCLUSION_VIOLATION, DEADLOCK_DETECTED):
            raise SlotTaken(f"{local:%Y-%m-%d %H:%M} was just taken") from exc
        raise
    return appt


EXCLUSION_VIOLATION = "23P01"
DEADLOCK_DETECTED = "40P01"


def _sqlstate(exc: DBAPIError) -> str | None:
    orig = exc.orig
    return getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)


async def customer_appointments(
    session: AsyncSession, customer: Customer, *, now: datetime | None = None
) -> list[Appointment]:
    rows = await session.scalars(
        select(Appointment)
        .where(
            Appointment.customer_id == customer.id,
            Appointment.status == "booked",
            Appointment.starts_at >= (now or datetime.now(UTC)),
        )
        .order_by(Appointment.starts_at)
    )
    return list(rows.all())


async def cancel(session: AsyncSession, customer: Customer, appointment_id: int) -> Appointment:
    appt = await session.scalar(
        select(Appointment).where(Appointment.id == appointment_id).with_for_update(of=Appointment)
    )
    if appt is None or appt.customer_id != customer.id:
        raise BookingError(f"no appointment {appointment_id} for this customer")
    if appt.status != "booked":
        raise BookingError(f"appointment {appointment_id} is already {appt.status}")
    appt.status = "cancelled"
    await session.flush()
    return appt
