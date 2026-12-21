import asyncio

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Conversation, Customer, Message
from app.pipeline import UNSUPPORTED_TYPE_REPLY, PipelineDeps, handle_incoming
from app.profile import load_profile
from app.whatsapp.client import FakeWhatsAppClient, SendResult, WhatsAppError
from app.worker.main import process_incoming_message
from tests.helpers import incoming


async def test_echo_reply_is_stored_and_sent(
    deps: PipelineDeps, fake_sender: FakeWhatsAppClient, session: AsyncSession
) -> None:
    msg = incoming("أهلاً")
    msg.received_at = None
    assert await handle_incoming(msg, deps) == "replied"
    assert fake_sender.sent == [("201000000001", "وصلتني رسالتك: أهلاً")]

    rows = (await session.scalars(select(Message).order_by(Message.id))).all()
    assert [(m.direction, m.sender, m.body) for m in rows] == [
        ("in", "customer", "أهلاً"),
        ("out", "bot", "وصلتني رسالتك: أهلاً"),
    ]
    assert rows[1].latency_ms is not None and rows[1].latency_ms >= 0
    assert rows[1].delivery_status == "sent"
    customer = await session.scalar(select(Customer))
    assert customer is not None and customer.wa_id == "201000000001"


async def test_duplicate_message_is_processed_once(
    deps: PipelineDeps, fake_sender: FakeWhatsAppClient, session: AsyncSession
) -> None:
    msg = incoming("hi", wa_message_id="wamid.DUP")
    assert await handle_incoming(msg, deps) == "replied"
    assert await handle_incoming(msg, deps) == "duplicate"
    assert len(fake_sender.sent) == 1
    assert await session.scalar(select(func.count()).select_from(Message)) == 2


async def test_concurrent_duplicates_only_one_wins(
    deps: PipelineDeps, fake_sender: FakeWhatsAppClient
) -> None:
    msg = incoming("race", wa_message_id="wamid.RACE")
    outcomes = await asyncio.gather(*(handle_incoming(msg, deps) for _ in range(5)))
    assert sorted(outcomes) == ["duplicate"] * 4 + ["replied"]
    assert len(fake_sender.sent) == 1


async def test_same_customer_reuses_open_conversation(
    deps: PipelineDeps, session: AsyncSession
) -> None:
    await handle_incoming(incoming("1"), deps)
    await handle_incoming(incoming("2"), deps)
    await handle_incoming(incoming("3", from_wa_id="201999"), deps)
    assert await session.scalar(select(func.count()).select_from(Conversation)) == 2


async def test_simulated_messages_never_use_real_sender(
    deps: PipelineDeps,
    fake_sender: FakeWhatsAppClient,
    sim_sender: FakeWhatsAppClient,
    session: AsyncSession,
) -> None:
    await handle_incoming(incoming("sim", simulated=True), deps)
    assert fake_sender.sent == []
    assert len(sim_sender.sent) == 1
    out = await session.scalar(select(Message).where(Message.direction == "out"))
    assert out is not None and out.delivery_status == "simulated"


async def test_non_text_message_gets_polite_reply(
    deps: PipelineDeps, fake_sender: FakeWhatsAppClient
) -> None:
    await handle_incoming(incoming(None, msg_type="audio"), deps)
    assert fake_sender.sent[0][1] == UNSUPPORTED_TYPE_REPLY


async def test_send_failure_is_recorded(deps: PipelineDeps, session: AsyncSession) -> None:
    class Failing:
        async def send_text(self, to: str, body: str) -> SendResult:
            raise WhatsAppError(401, "OAuthException code=190: invalid token")

    deps.sender = Failing()
    assert await handle_incoming(incoming("x"), deps) == "replied"
    out = await session.scalar(select(Message).where(Message.direction == "out"))
    assert out is not None and out.delivery_status == "failed"


async def test_worker_task_entrypoint(deps: PipelineDeps) -> None:
    payload = incoming("from arq").model_dump(mode="json")
    assert await process_incoming_message({"deps": deps}, payload) == "replied"


async def test_optional_intro_opens_every_new_chat(
    deps: PipelineDeps, fake_sender: FakeWhatsAppClient, session: AsyncSession
) -> None:
    intro = {"English": "Hi, assistant here.", "Arabic": "أهلاً، المساعد معاك."}
    deps.profile = load_profile().model_copy(update={"intro": intro})
    await handle_incoming(incoming("hello", starts_chat=True), deps)
    await handle_incoming(incoming("and Docker?"), deps)
    await handle_incoming(incoming("ازيك", starts_chat=True), deps)
    replies = [body for _, body in fake_sender.sent]
    assert replies[0].startswith("Hi, assistant here.")
    assert "assistant here" not in replies[1]
    assert replies[2].startswith("أهلاً، المساعد معاك.")
    statuses = (await session.scalars(select(Conversation.status).order_by(Conversation.id))).all()
    assert statuses == ["closed", "bot"]


async def test_default_profile_has_no_intro(
    deps: PipelineDeps, fake_sender: FakeWhatsAppClient
) -> None:
    deps.profile = load_profile()
    await handle_incoming(incoming("hello", starts_chat=True), deps)
    assert fake_sender.sent[0][1] == "وصلتني رسالتك: hello"
