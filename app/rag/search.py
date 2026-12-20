"""Semantic search over a business's knowledge base (pgvector cosine distance)."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.models import KbChunk, KbDocument
from app.llm.base import LLMClient
from app.rag.embeddings import embed_cached, embedding_namespace


@dataclass
class SearchHit:
    content: str
    title: str
    source: str
    score: float  # cosine similarity, 1 = identical


async def search_kb(
    session: AsyncSession,
    llm: LLMClient,
    settings: Settings,
    *,
    business_id: int,
    query: str,
    k: int | None = None,
) -> list[SearchHit]:
    [qvec] = await embed_cached(
        session, llm, [query], task="query", namespace=embedding_namespace(settings, llm)
    )
    distance = KbChunk.embedding.cosine_distance(qvec).label("distance")
    rows = await session.execute(
        select(KbChunk.content, KbDocument.title, KbDocument.source, distance)
        .join(KbDocument, KbDocument.id == KbChunk.document_id)
        .where(KbChunk.business_id == business_id)
        .order_by(distance)
        .limit(k or settings.kb_top_k)
    )
    hits = [
        SearchHit(content=c, title=t, source=s, score=round(1 - float(d), 4))
        for c, t, s, d in rows.all()
    ]
    return [h for h in hits if h.score >= settings.kb_min_score]
