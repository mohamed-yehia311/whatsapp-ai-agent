"""Create or update the business the bot answers for (idempotent).

    make setup-business

Reads data/business.json (name, opening hours, services) and data/knowledge.md (everything
else the bot may answer from). Edit those two files, then run it again.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
from decimal import Decimal
from pathlib import Path

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.config import get_settings
from app.db.models import Business, Service
from app.db.session import dispose_engine, get_sessionmaker
from app.llm.factory import build_llm
from app.rag.ingest import ingest_text

DATA = Path(__file__).resolve().parents[1] / "data"


class ServiceConfig(BaseModel):
    name: str
    duration_min: int = Field(gt=0)
    price: Decimal = Field(ge=0)


class BusinessConfig(BaseModel):
    name: str
    timezone: str = "Africa/Cairo"
    opening_hours: dict[str, list[tuple[str, str]]]
    slot_step_min: int = 30
    min_notice_min: int = 60
    booking_horizon_days: int = 30
    services: list[ServiceConfig]


async def setup(data_dir: Path = DATA) -> str:
    settings = get_settings()
    config = BusinessConfig.model_validate(json.loads((data_dir / "business.json").read_text()))
    knowledge = (data_dir / "knowledge.md").read_text("utf-8")
    async with get_sessionmaker()() as session:
        business = await session.scalar(
            select(Business).where(Business.wa_session == settings.waha_session)
        ) or await session.scalar(select(Business).order_by(Business.id).limit(1))
        if business is None:
            business = Business(name=config.name)
            session.add(business)
        business.name = config.name
        business.wa_session = settings.waha_session
        business.timezone = config.timezone
        business.settings = {
            **(business.settings or {}),
            **config.model_dump(
                mode="json",
                include={
                    "opening_hours",
                    "slot_step_min",
                    "min_notice_min",
                    "booking_horizon_days",
                },
            ),
            "owner_wa_id": re.sub(r"\D", "", settings.owner_whatsapp_number),
        }
        await session.flush()
        existing = {
            s.name: s
            for s in await session.scalars(
                select(Service).where(Service.business_id == business.id)
            )
        }
        for item in config.services:
            svc = existing.pop(item.name, None) or Service(business_id=business.id, name=item.name)
            svc.duration_min, svc.price, svc.active = item.duration_min, item.price, True
            session.add(svc)
        for removed in existing.values():
            removed.active = False  # keep the row: old bookings point to it
        await session.flush()
        result = await ingest_text(
            session,
            build_llm(settings),
            settings,
            business_id=business.id,
            title=config.name,
            source="data/knowledge.md",
            text=knowledge,
        )
        await session.commit()
        return (
            f"business #{business.id} {config.name}: {len(config.services)} services, "
            f"{result.chunks} knowledge chunks"
        )


async def main() -> int:
    try:
        print(await setup())
    finally:
        await dispose_engine()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
