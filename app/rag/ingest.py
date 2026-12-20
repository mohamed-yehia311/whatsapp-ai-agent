"""Ingest: text -> chunks -> embeddings -> kb_documents / kb_chunks."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.models import KbChunk, KbDocument
from app.llm.base import LLMClient
from app.rag.chunking import chunk_text
from app.rag.embeddings import embed_cached, embedding_namespace


@dataclass
class IngestResult:
    document_id: int
    chunks: int
    replaced: bool


async def ingest_text(
    session: AsyncSession,
    llm: LLMClient,
    settings: Settings,
    *,
    business_id: int,
    title: str,
    source: str,
    text: str,
) -> IngestResult:
    """Store a document. Re-ingesting the same `source` replaces the old version."""
    chunks = chunk_text(text)
    if not chunks:
        raise ValueError("document has no text")
    old_ids = (
        await session.scalars(
            select(KbDocument.id).where(
                KbDocument.business_id == business_id, KbDocument.source == source
            )
        )
    ).all()
    if old_ids:
        await session.execute(delete(KbDocument).where(KbDocument.id.in_(old_ids)))

    # Title is prepended for embedding only: "Prices: cleaning 300 EGP" retrieves better
    # than the bare line, while the stored content stays exactly the source text.
    vectors = await embed_cached(
        session,
        llm,
        [f"{title}\n{c}" for c in chunks],
        task="document",
        namespace=embedding_namespace(settings, llm),
    )
    doc = KbDocument(business_id=business_id, title=title, source=source)
    session.add(doc)
    await session.flush()
    session.add_all(
        KbChunk(
            document_id=doc.id,
            business_id=business_id,
            chunk_index=i,
            content=content,
            embedding=vector,
            meta={"chars": len(content)},
        )
        for i, (content, vector) in enumerate(zip(chunks, vectors, strict=True))
    )
    await session.flush()
    return IngestResult(document_id=doc.id, chunks=len(chunks), replaced=bool(old_ids))
