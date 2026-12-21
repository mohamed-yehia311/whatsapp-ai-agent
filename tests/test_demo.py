from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fakeredis import FakeAsyncRedis
from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.agent import AgentResponder
from app.config import get_settings
from app.db.models import Business, Conversation, Customer, KbChunk, Message, Service
from app.demo import (
    BUDGET_REPLY,
    DAILY_LIMIT_REPLY,
    RESET_REPLY,
    WELCOME,
    DemoPolicy,
    is_reset,
    purge_old_conversations,
)
from app.llm.base import LLMResponse
from app.llm.fake import ScriptedLLM
from app.pipeline import PipelineDeps, handle_incoming
from app.ratelimit import RedisCounter
from app.whatsapp.client import FakeWhatsAppClient
from app.worker.main import purge_demo_data
from scripts.qr import main as qr_main
from scripts.qr import wa_link
from scripts.seed_demo import SERVICES, seed
from tests.helpers import incoming


def _demo(deps: PipelineDeps, daily: int = 40, budget: int = 10**9) -> DemoPolicy:
    policy = DemoPolicy(
        RedisCounter(FakeAsyncRedis()), daily_messages_per_number=daily, daily_token_cap=budget
    )
    deps.demo = policy
    return policy


async def test_seed_demo_is_idempotent(session: AsyncSession) -> None:
    first = await seed()
    second = await seed()
    assert "عيادة الابتسامة" in first and first == second
    assert await session.scalar(select(func.count()).select_from(Business)) == 1
    assert await session.scalar(select(func.count()).select_from(Service)) == len(SERVICES)
    assert (await session.scalar(select(func.count()).select_from(KbChunk)) or 0) > 3
    biz = await session.scalar(select(Business))
    assert biz is not None and biz.wa_phone_number_id == get_settings().whatsapp_phone_number_id
    assert biz.settings["opening_hours"]["fri"] == []


async def test_welcome_is_sent_first_and_kept_out_of_llm_history(
    deps: PipelineDeps, fake_sender: FakeWhatsAppClient, session: AsyncSession
) -> None:
    _demo(deps)
    llm = ScriptedLLM([LLMResponse("أهلاً!"), LLMResponse("تمام")])
    deps.responder = AgentResponder(llm, get_settings())
    await handle_incoming(incoming("السلام عليكم"), deps)
    assert [b for _, b in fake_sender.sent] == [WELCOME, "أهلاً!"]
    await handle_incoming(incoming("شكرا"), deps)
    assert [b for _, b in fake_sender.sent][2:] == ["تمام"]  # welcome only once
    roles = [(m.role, m.content) for m in llm.calls[1][1]]
    assert ("assistant", WELCOME) not in roles
    welcome = await session.scalar(select(Message).where(Message.sender == "system"))
    assert welcome is not None and welcome.body == WELCOME


async def test_reset_deletes_everything_for_that_number(
    deps: PipelineDeps, fake_sender: FakeWhatsAppClient, session: AsyncSession
) -> None:
    _demo(deps)
    await handle_incoming(incoming("hi"), deps)
    await handle_incoming(incoming("hi", from_wa_id="20177"), deps)
    assert await handle_incoming(incoming("/reset"), deps) == "replied"
    assert fake_sender.sent[-1] == ("201000000001", RESET_REPLY)
    wa_ids = (await session.scalars(select(Customer.wa_id))).all()
    assert wa_ids == ["20177"]
    await handle_incoming(incoming("again"), deps)
    assert fake_sender.sent[-2][1] == WELCOME  # fresh start


async def test_daily_quota_and_budget(deps: PipelineDeps, fake_sender: FakeWhatsAppClient) -> None:
    _demo(deps, daily=2)
    outcomes = [await handle_incoming(incoming(f"m{i}"), deps) for i in range(4)]
    assert outcomes == ["replied", "replied", "replied", "silent"]
    assert fake_sender.sent[-1][1] == DAILY_LIMIT_REPLY

    policy = _demo(deps, budget=100)
    await policy.add_tokens(150)
    await handle_incoming(incoming("x", from_wa_id="20188"), deps)
    assert fake_sender.sent[-1][1] == BUDGET_REPLY


async def test_demo_counts_llm_tokens(deps: PipelineDeps) -> None:
    policy = _demo(deps)
    deps.responder = AgentResponder(
        ScriptedLLM([LLMResponse("ok", input_tokens=70, output_tokens=5)]), get_settings()
    )
    await handle_incoming(incoming("q"), deps)
    assert await policy.counter.get("demo:tokens", 24 * 3600) == 75


async def test_purge_old_conversations(deps: PipelineDeps, session: AsyncSession) -> None:
    await handle_incoming(incoming("old"), deps)
    await handle_incoming(incoming("new", from_wa_id="20199"), deps)
    old = datetime.now(UTC) - timedelta(hours=30)
    await session.execute(
        update(Conversation)
        .where(
            Conversation.customer_id
            == select(Customer.id).where(Customer.wa_id == "201000000001").scalar_subquery()
        )
        .values(last_message_at=old)
    )
    await session.commit()
    assert await purge_old_conversations(session, 24) == 1
    assert (await session.scalars(select(Customer.wa_id))).all() == ["20199"]
    assert await purge_demo_data({}) == 0  # not in demo mode -> worker cron is a no-op


async def test_demo_admin_view_is_read_only_and_masked(
    client: AsyncClient, deps: PipelineDeps, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert (await client.get("/demo/admin")).status_code == 404  # off unless DEMO_MODE
    await handle_incoming(incoming("بكم الكشف؟", from_wa_id="201234567890"), deps)
    monkeypatch.setattr(get_settings(), "demo_mode", True)
    inbox = await client.get("/demo/admin")
    assert inbox.status_code == 200
    assert "•••••890" in inbox.text and "201234567890" not in inbox.text
    assert "Read-only demo view" in inbox.text and "Log out" not in inbox.text
    conv_id = (
        (await client.get("/demo/admin/partials/conversations"))
        .text.split("/conversations/")[1]
        .split("'")[0]
    )
    page = await client.get(f"/demo/admin/conversations/{conv_id}")
    assert (
        "بكم الكشف؟" in page.text and "<textarea" not in page.text and "Take over" not in page.text
    )
    assert (
        await client.get(f"/demo/admin/partials/conversations/{conv_id}/messages")
    ).status_code == 200
    assert (await client.get("/demo/admin/appointments")).status_code == 200
    assert (await client.get("/demo/admin/conversations/999999")).status_code == 404


def test_qr_link_and_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert wa_link("+20 100 123 4567") == "https://wa.me/201001234567"
    assert wa_link("201001234567", "السلام عليكم").startswith("https://wa.me/201001234567?text=%D8")
    with pytest.raises(ValueError):
        wa_link("123")
    out = tmp_path / "qr.png"
    monkeypatch.setattr("sys.argv", ["qr", "201001234567", "--out", str(out)])
    assert qr_main() == 0 and out.stat().st_size > 100


@pytest.mark.parametrize("text", ["/reset", " /RESET ", "\u2066/reset\u2069", "/مسح"])
def test_is_reset_accepts_copied_command(text: str) -> None:
    assert is_reset(text)


def test_welcome_keeps_reset_left_to_right() -> None:
    assert "\u2066/reset\u2069" in WELCOME
    assert not is_reset("reset please")
