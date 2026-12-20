import io
import json
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.agent import AgentResponder
from app.agent.registry import build_tool_registry
from app.config import get_settings
from app.db.models import Business, EmbeddingCache, KbChunk, Message
from app.llm.base import LLMResponse, ToolCall
from app.llm.fake import OfflineLLM, ScriptedLLM
from app.pipeline import PipelineDeps, handle_incoming
from app.rag.chunking import chunk_text
from app.rag.ingest import ingest_text
from app.rag.loaders import UnsupportedDocument, load_bytes, load_docx, load_pdf, load_url
from app.rag.search import search_kb
from tests.helpers import PHONE_NUMBER_ID, incoming

KB = Path(__file__).resolve().parents[1] / "data" / "demo" / "clinic_kb.md"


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


def test_docx_and_text_loaders() -> None:
    import docx

    d = docx.Document()
    d.add_paragraph("سعر الكشف 200 جنيه")
    table = d.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "تبييض"
    table.rows[0].cells[1].text = "2500"
    buf = io.BytesIO()
    d.save(buf)
    text = load_docx(buf.getvalue())
    assert "سعر الكشف 200 جنيه" in text and "تبييض | 2500" in text
    assert load_bytes("x.md", "نص".encode()) == "نص"
    with pytest.raises(UnsupportedDocument):
        load_bytes("x.exe", b"")


def _tiny_pdf(text: str) -> bytes:
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for i, obj in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + obj + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return out


def test_pdf_loader() -> None:
    assert "Cleaning costs 400 EGP" in load_pdf(_tiny_pdf("Cleaning costs 400 EGP"))


async def test_url_loader_strips_html_noise() -> None:
    html = (
        "<html><head><title>FAQ</title><script>x()</script></head>"
        "<body><nav>menu</nav><p>نعمل يوميا</p><footer>c</footer></body></html>"
    )

    def handle(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, html=html)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        title, text = await load_url("https://clinic.example/faq", http)
    assert title == "FAQ" and text == "نعمل يوميا"
    with pytest.raises(UnsupportedDocument):
        await load_url("file:///etc/passwd")


async def _business(
    session: AsyncSession, name: str = "عيادة", pnid: str = PHONE_NUMBER_ID
) -> Business:
    b = Business(name=name, wa_phone_number_id=pnid, settings={})
    session.add(b)
    await session.flush()
    return b


async def test_ingest_and_search_arabic_kb(session: AsyncSession) -> None:
    llm = ScriptedLLM()
    settings = get_settings()
    biz = await _business(session)
    other = await _business(session, "other", "999")
    res = await ingest_text(
        session,
        llm,
        settings,
        business_id=biz.id,
        title="عيادة الابتسامة",
        source="clinic_kb.md",
        text=KB.read_text(),
    )
    await ingest_text(
        session,
        llm,
        settings,
        business_id=other.id,
        title="x",
        source="o",
        text="تنظيف الأسنان مجاني تماما",
    )
    await session.commit()
    assert res.chunks >= 2 and not res.replaced

    hits = await search_kb(
        session, llm, settings, business_id=biz.id, query="تنظيف وإزالة الجير بكم؟", k=2
    )
    assert hits and "400 جنيه" in hits[0].content
    assert all("مجاني" not in h.content for h in hits)  # other business never leaks

    hits = await search_kb(
        session, llm, settings, business_id=biz.id, query="امتى مواعيد العمل؟ يوم الجمعة", k=1
    )
    assert "الجمعة" in hits[0].content


async def test_reingest_replaces_and_uses_embedding_cache(session: AsyncSession) -> None:
    llm = ScriptedLLM()
    settings = get_settings()
    biz = await _business(session)
    text = KB.read_text()
    await ingest_text(session, llm, settings, business_id=biz.id, title="t", source="s", text=text)
    first_calls = llm.embed_calls
    cached = await session.scalar(select(func.count()).select_from(EmbeddingCache))
    again = await ingest_text(
        session, llm, settings, business_id=biz.id, title="t", source="s", text=text
    )
    assert again.replaced
    assert llm.embed_calls == first_calls  # every chunk came from the cache
    assert await session.scalar(select(func.count()).select_from(KbChunk)) == again.chunks
    assert await session.scalar(select(func.count()).select_from(EmbeddingCache)) == cached


async def _seed_kb() -> None:
    from app.db.session import get_sessionmaker

    async with get_sessionmaker()() as s:
        biz = await _business(s)
        await ingest_text(
            s,
            ScriptedLLM(),
            get_settings(),
            business_id=biz.id,
            title="عيادة الابتسامة",
            source="kb",
            text=KB.read_text(),
        )
        await s.commit()


async def test_agent_answers_from_search_kb(deps: PipelineDeps) -> None:
    await _seed_kb()
    llm = ScriptedLLM(
        [
            LLMResponse(
                text=None, tool_calls=[ToolCall("1", "search_kb", {"query": "سعر تنظيف الأسنان"})]
            ),
            LLMResponse(text="تنظيف الأسنان بـ 400 جنيه"),
        ]
    )
    deps.responder = AgentResponder(llm, get_settings(), tools=build_tool_registry)
    await handle_incoming(incoming("بكم تنظيف الأسنان؟"), deps)
    system, msgs, tools = llm.calls[1]
    assert "search_kb" in system and tools and tools[0].name == "search_kb"
    result = json.loads(msgs[-1].content)
    assert "400 جنيه" in result["results"][0]["content"]


async def test_offline_llm_end_to_end_answers_from_kb(
    deps: PipelineDeps, session: AsyncSession
) -> None:
    await _seed_kb()
    deps.responder = AgentResponder(OfflineLLM(), get_settings(), tools=build_tool_registry)
    await handle_incoming(incoming("هل تقبلون التأمين؟"), deps)
    out = await session.scalar(select(Message).where(Message.direction == "out"))
    assert out is not None and "مصر للتأمين" in out.body
