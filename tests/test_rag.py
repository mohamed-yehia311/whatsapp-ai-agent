import json
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.agent import AgentResponder
from app.agent.registry import build_tool_registry
from app.config import get_settings
from app.db.models import EmbeddingCache, KbChunk, KbDocument, Message
from app.llm.base import LLMResponse, ToolCall
from app.llm.fake import OfflineLLM, ScriptedLLM
from app.pipeline import PipelineDeps, handle_incoming
from app.profile import load_profile
from app.rag.chunking import chunk_text
from app.rag.ingest import ingest_text
from app.rag.search import search_kb
from app.whatsapp.client import FakeWhatsAppClient
from scripts.load_profile import load
from tests.helpers import incoming

KB = Path(__file__).resolve().parents[1] / "data" / "knowledge.md"


def test_chunking_respects_size_and_overlaps() -> None:
    text = "\n\n".join(f"فقرة رقم {i}. " + "كلمة " * 60 for i in range(12))
    chunks = chunk_text(text, max_chars=400, overlap=80)
    assert len(chunks) > 3
    assert all(len(c) <= 400 for c in chunks)
    # the start of each chunk repeats the end of the previous one
    assert chunks[1].split("\n")[0] in chunks[0]


def test_chunking_keeps_short_text_whole_and_splits_arabic_sentences() -> None:
    assert chunk_text("مرحبا بكم") == ["مرحبا بكم"]
    long_para = "هل يوجد تقسيط؟ " * 80
    chunks = chunk_text(long_para, max_chars=200, overlap=0)
    assert all(c.endswith("؟") for c in chunks)
    assert chunk_text("   \n\n  ") == []


async def _load(session: AsyncSession, llm: ScriptedLLM, text: str, source: str = "s") -> Any:
    result = await ingest_text(session, llm, get_settings(), title="t", source=source, text=text)
    await session.commit()
    return result


async def test_ingest_and_search(session: AsyncSession) -> None:
    llm = ScriptedLLM()
    result = await _load(session, llm, KB.read_text())
    assert result.chunks >= 10 and not result.replaced
    for query, answer in (
        ("LayoutLMv3 invoice extraction F1 score", "95.8%"),
        ("URL shortener ClickHouse analytics redirects", "URL_Shortner"),
        ("CGPA education E-JUST", "3.76"),
    ):
        hits = await search_kb(session, llm, get_settings(), query=query, k=3)
        assert any(answer in h.content for h in hits), query


async def test_reingest_replaces_and_uses_embedding_cache(session: AsyncSession) -> None:
    llm = ScriptedLLM()
    text = KB.read_text()
    await _load(session, llm, text)
    first_calls = llm.embed_calls
    cached = await session.scalar(select(func.count()).select_from(EmbeddingCache))
    again = await _load(session, llm, text)
    assert again.replaced
    assert llm.embed_calls == first_calls  # every chunk came from the cache
    assert await session.scalar(select(func.count()).select_from(KbChunk)) == again.chunks
    assert await session.scalar(select(func.count()).select_from(EmbeddingCache)) == cached


async def test_load_profile_removes_old_documents(session: AsyncSession) -> None:
    await _load(session, ScriptedLLM(), "أسعار العيادة", source="old.md")
    assert "Mohamed Yehia" in await load()
    sources = (await session.scalars(select(KbDocument.source))).all()
    assert sources == ["data/knowledge.md"]


async def test_agent_answers_from_search_kb(deps: PipelineDeps, session: AsyncSession) -> None:
    await _load(session, ScriptedLLM(), KB.read_text())
    call = ToolCall("1", "search_kb", {"query": "call bot phone agent Twilio"})
    llm = ScriptedLLM(
        [LLMResponse(text=None, tool_calls=[call]), LLMResponse(text="I built Call Bot")]
    )
    deps.responder = AgentResponder(llm, get_settings(), load_profile(), tools=build_tool_registry)
    await handle_incoming(incoming("هل اشتغلت على voice؟"), deps)
    system, msgs, tools = llm.calls[1]
    assert "search_kb" in system and tools and tools[0].name == "search_kb"
    assert "Twilio" in json.dumps(json.loads(msgs[-1].content)["results"])


async def test_offline_llm_end_to_end(deps: PipelineDeps, session: AsyncSession) -> None:
    await _load(session, ScriptedLLM(), KB.read_text())
    deps.responder = AgentResponder(
        OfflineLLM(), get_settings(), load_profile(), tools=build_tool_registry
    )
    await handle_incoming(incoming("CheckMate Flutter Firebase app"), deps)
    out = await session.scalar(select(Message).where(Message.direction == "out"))
    assert out is not None and "Flutter" in out.body


async def test_interested_person_reaches_the_owner(
    deps: PipelineDeps, fake_sender: FakeWhatsAppClient
) -> None:
    summary = "Sara from Acme offers a backend internship"
    llm = ScriptedLLM(
        [
            LLMResponse(None, [ToolCall("1", "notify_owner", {"summary": summary})]),
            LLMResponse("Thanks, I will reply here myself."),
        ]
    )
    deps.responder = AgentResponder(llm, get_settings(), load_profile(), tools=build_tool_registry)
    deps.owner_phone = "201000000099"
    await handle_incoming(incoming("We want to interview you", from_wa_id="55@lid"), deps)
    (to_visitor, _), (to_owner, note) = fake_sender.sent
    assert (to_visitor, to_owner) == ("55@lid", "201000000099")
    assert summary in note and "hidden number" in note
