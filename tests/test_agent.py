from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.agent import GAVE_UP_REPLY, LLM_ERROR_REPLY, AgentResponder, history_to_chat
from app.agent.tools import Tool, ToolContext, ToolRegistry
from app.config import get_settings
from app.db.models import Conversation, Message
from app.llm.base import ChatMessage, LLMError, LLMResponse, ToolCall, ToolSpec
from app.llm.fake import ScriptedLLM
from app.pipeline import PipelineDeps, handle_incoming
from app.profile import load_profile
from tests.helpers import incoming


def _agent(llm: Any, tools: ToolRegistry | None = None) -> AgentResponder:
    return AgentResponder(llm, get_settings(), load_profile(), tools=tools)


async def test_agent_reply_uses_history_and_counts_tokens(
    deps: PipelineDeps, session: AsyncSession
) -> None:
    llm = ScriptedLLM(
        [
            LLMResponse(text="أهلاً بك!", input_tokens=30, output_tokens=5),
            LLMResponse(text="العيادة تفتح 10 صباحًا", input_tokens=40, output_tokens=8),
        ]
    )
    deps.responder = _agent(llm)
    await handle_incoming(incoming("السلام عليكم"), deps)
    await handle_incoming(incoming("امتى بتفتحوا؟"), deps)

    system, msgs, tools = llm.calls[1]
    assert "answer Mohamed Yehia's WhatsApp" in system and "+201000000099" in system
    assert [(m.role, m.content) for m in msgs] == [
        ("user", "السلام عليكم"),
        ("assistant", "أهلاً بك!"),
        ("user", "امتى بتفتحوا؟"),
    ]
    assert tools is None
    conv = await session.scalar(select(Conversation))
    assert conv is not None and conv.tokens_used == 83
    out = (await session.scalars(select(Message).where(Message.direction == "out"))).all()
    assert [m.body for m in out] == ["أهلاً بك!", "العيادة تفتح 10 صباحًا"]
    assert all(m.latency_ms is not None for m in out)


async def test_agent_runs_tool_loop() -> None:
    seen: list[dict[str, Any]] = []

    async def echo_tool(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        seen.append(args)
        return {"answer": 42}

    registry = ToolRegistry([Tool(ToolSpec("lookup", "d", {"type": "object"}), echo_tool)])
    llm = ScriptedLLM(
        [
            LLMResponse(
                text=None,
                tool_calls=[ToolCall("1", "lookup", {"q": "x"}), ToolCall("2", "missing", {})],
            ),
            LLMResponse(text="the answer is 42"),
        ]
    )
    reply = await _run_agent(_agent(llm, registry))
    assert reply == "the answer is 42"
    assert seen == [{"q": "x"}]
    _, msgs, tools = llm.calls[1]
    assert tools is not None and tools[0].name == "lookup"
    assert [m.role for m in msgs[-3:]] == ["assistant", "tool", "tool"]
    assert msgs[-2].content == '{"answer": 42}'
    assert "unknown tool" in msgs[-1].content


async def test_agent_tool_exception_becomes_error_result() -> None:
    async def broken(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError("db exploded")

    registry = ToolRegistry([Tool(ToolSpec("broken", "d", {"type": "object"}), broken)])
    llm = ScriptedLLM(
        [
            LLMResponse(text=None, tool_calls=[ToolCall("1", "broken", {})]),
            LLMResponse(text="sorry"),
        ]
    )
    assert await _run_agent(_agent(llm, registry)) == "sorry"
    assert "internal error" in llm.calls[1][1][-1].content


async def test_agent_gives_up_after_max_steps() -> None:
    async def noop(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        return {}

    registry = ToolRegistry([Tool(ToolSpec("noop", "d", {"type": "object"}), noop)])
    loop = LLMResponse(text=None, tool_calls=[ToolCall("1", "noop", {})])
    llm = ScriptedLLM([loop] * 10)
    assert await _run_agent(_agent(llm, registry)) == GAVE_UP_REPLY
    assert len(llm.calls) == get_settings().agent_max_steps


async def test_agent_llm_error_gives_polite_reply() -> None:
    class Down(ScriptedLLM):
        async def chat(
            self, system: str, messages: list[ChatMessage], tools: list[ToolSpec] | None = None
        ) -> LLMResponse:
            raise LLMError("gemini gave up", 429)

    assert await _run_agent(_agent(Down())) == LLM_ERROR_REPLY


def test_history_drops_leading_assistant_and_system() -> None:
    msgs = [
        Message(direction="out", sender="bot", body="welcome"),
        Message(direction="in", sender="customer", body="hi"),
        Message(direction="out", sender="system", body="note"),
        Message(direction="out", sender="human", body="staff here"),
    ]
    assert [(m.role, m.content) for m in history_to_chat(msgs)] == [
        ("user", "hi"),
        ("assistant", "staff here"),
    ]


async def _run_agent(agent: AgentResponder) -> str | None:
    """Run one turn through the real pipeline and return the stored reply."""
    from app.db.session import get_sessionmaker
    from app.whatsapp.client import FakeWhatsAppClient

    deps = PipelineDeps(get_sessionmaker(), FakeWhatsAppClient(), FakeWhatsAppClient(), agent)
    await handle_incoming(incoming("q"), deps)
    async with get_sessionmaker()() as s:
        out = await s.scalar(select(Message).where(Message.direction == "out"))
        return out.body if out else None


def test_detect_language() -> None:
    from app.language import detect_language

    assert detect_language("Can I speak to a person?") == "English"
    assert detect_language("عايز أكلم حد") == "Arabic"
    assert detect_language("ok تمام يا باشا") == "Arabic"
    assert detect_language("123 ؟!") is None and detect_language(None) is None
