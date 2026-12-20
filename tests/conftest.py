"""Test fixtures.

Tests run against a real PostgreSQL (+pgvector) database `agent_test`, migrated with Alembic
once per session and truncated after every test. LLM, WhatsApp and Redis are always fakes:
no network calls.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from collections.abc import AsyncIterator

os.environ["APP_ENV"] = "test"
os.environ.setdefault(
    "TEST_DATABASE_URL", "postgresql+asyncpg://agent:agent@localhost:5433/agent_test"
)
os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
os.environ["LLM_PROVIDER"] = "fake"
os.environ["WHATSAPP_APP_SECRET"] = "test-app-secret"
os.environ["WHATSAPP_VERIFY_TOKEN"] = "test-verify-token"
os.environ["WHATSAPP_ACCESS_TOKEN"] = "test-access-token"
os.environ["WHATSAPP_PHONE_NUMBER_ID"] = "100200300"
os.environ["JWT_SECRET"] = "test-jwt-secret-with-enough-length-0123456789"
os.environ["LOG_JSON"] = "false"

import asyncpg
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import reset_settings_cache
from app.db.base import Base
from app.db.session import dispose_engine, get_sessionmaker
from app.pipeline import EchoResponder, PipelineDeps
from app.queue import InMemoryJobQueue
from app.whatsapp.client import FakeWhatsAppClient

reset_settings_cache()


def _plain_dsn(url: str) -> str:
    return url.replace("postgresql+asyncpg://", "postgresql://")


@pytest.fixture(scope="session", autouse=True)
async def _database() -> AsyncIterator[None]:
    url = os.environ["DATABASE_URL"]
    dsn = _plain_dsn(url)
    base_dsn, db_name = dsn.rsplit("/", 1)
    admin = await asyncpg.connect(f"{base_dsn}/postgres")
    try:
        await admin.execute(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)')
        await admin.execute(f'CREATE DATABASE "{db_name}"')
    finally:
        await admin.close()
    # Run the real migrations: this also tests them.
    await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        check=True,
        env={**os.environ, "DATABASE_URL": url},
    )
    yield
    await dispose_engine()


@pytest.fixture(autouse=True)
async def _clean_tables() -> AsyncIterator[None]:
    yield
    tables = [t.name for t in reversed(Base.metadata.sorted_tables)]
    if tables:
        async with get_sessionmaker()() as session:
            await session.execute(text(f"TRUNCATE {', '.join(tables)} RESTART IDENTITY CASCADE"))
            await session.commit()


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    async with get_sessionmaker()() as s:
        yield s


@pytest.fixture
def queue() -> InMemoryJobQueue:
    return InMemoryJobQueue()


@pytest.fixture
async def client(
    queue: InMemoryJobQueue, fake_sender: FakeWhatsAppClient
) -> AsyncIterator[AsyncClient]:
    from app.llm.fake import ScriptedLLM
    from app.main import create_app

    app = create_app(queue=queue, sender=fake_sender, llm=ScriptedLLM())
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.fixture
def fake_sender() -> FakeWhatsAppClient:
    return FakeWhatsAppClient(status="sent")


@pytest.fixture
def sim_sender() -> FakeWhatsAppClient:
    return FakeWhatsAppClient(status="simulated")


@pytest.fixture
def deps(fake_sender: FakeWhatsAppClient, sim_sender: FakeWhatsAppClient) -> PipelineDeps:
    return PipelineDeps(
        sessionmaker=get_sessionmaker(),
        sender=fake_sender,
        simulator_sender=sim_sender,
        responder=EchoResponder(),
    )
