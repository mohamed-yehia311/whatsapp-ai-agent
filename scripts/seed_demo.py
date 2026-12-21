"""Seed the fictional demo business "عيادة الابتسامة" (idempotent).

    make seed-demo

Creates/updates the business (bound to WHATSAPP_PHONE_NUMBER_ID), opening hours, services,
and indexes data/demo/clinic_kb.md. All data is fictional (safe for the Gemini free tier).
"""

from __future__ import annotations

import asyncio
import os
import sys
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select

from app.config import get_settings
from app.db.models import Business, Service
from app.db.session import dispose_engine, get_sessionmaker
from app.llm.factory import build_llm
from app.rag.ingest import ingest_text

KB_FILE = Path(__file__).resolve().parents[1] / "data" / "demo" / "clinic_kb.md"
NAME = "عيادة الابتسامة"
HOURS = {
    "sat": [["10:00", "20:00"]],
    "sun": [["10:00", "20:00"]],
    "mon": [["10:00", "20:00"]],
    "tue": [["10:00", "20:00"]],
    "wed": [["10:00", "20:00"]],
    "thu": [["10:00", "20:00"]],
    "fri": [],
}
SERVICES = [
    ("كشف وفحص شامل", 30, 200),
    ("تنظيف الأسنان وإزالة الجير", 45, 400),
    ("حشو تجميلي", 30, 500),
    ("حشو عصب (علاج جذور)", 60, 1500),
    ("تبييض الأسنان بالليزر", 60, 2500),
    ("خلع سن", 30, 300),
]


async def seed() -> str:
    settings = get_settings()
    phone_id = settings.whatsapp_phone_number_id or "DEMO"
    async with get_sessionmaker()() as session:
        business = await session.scalar(
            select(Business).where(Business.wa_phone_number_id == phone_id)
        ) or await session.scalar(select(Business).where(Business.name == NAME))
        if business is None:
            business = Business(name=NAME, wa_phone_number_id=phone_id)
            session.add(business)
        business.name = NAME
        business.timezone = "Africa/Cairo"
        business.settings = {
            **(business.settings or {}),
            "opening_hours": HOURS,
            "slot_step_min": 30,
            "min_notice_min": 60,
            "booking_horizon_days": 30,
            # Optional: the owner's WhatsApp number gets handoff notifications.
            **(
                {"owner_wa_id": os.environ["DEMO_OWNER_WA_ID"]}
                if os.environ.get("DEMO_OWNER_WA_ID")
                else {}
            ),
        }
        await session.flush()
        existing = {
            s.name: s
            for s in (
                await session.scalars(select(Service).where(Service.business_id == business.id))
            ).all()
        }
        for name, minutes, price in SERVICES:
            svc = existing.get(name) or Service(business_id=business.id, name=name)
            svc.duration_min, svc.price, svc.active = minutes, Decimal(price), True
            session.add(svc)
        await session.flush()
        result = await ingest_text(
            session,
            build_llm(settings),
            settings,
            business_id=business.id,
            title=NAME,
            source="data/demo/clinic_kb.md",
            text=KB_FILE.read_text("utf-8"),
        )
        await session.commit()
        return (
            f"business #{business.id} {NAME}: {len(SERVICES)} services, KB {result.chunks} chunks"
        )


async def main() -> int:
    try:
        print(await seed())
    finally:
        await dispose_engine()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
