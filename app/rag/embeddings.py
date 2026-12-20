"""Embedding with a Postgres-backed cache (free-tier quota is precious)."""

from __future__ import annotations

import hashlib

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.models import EmbeddingCache
from app.llm.base import EmbedTask, LLMClient


def embedding_namespace(settings: Settings, llm: LLMClient) -> str:
    model = {
        "gemini": settings.gemini_embedding_model,
        "openai": settings.openai_embedding_model,
    }.get(llm.name, llm.name)
    return f"{llm.name}:{model}:{settings.embedding_dim}"


def _key(namespace: str, task: EmbedTask, text: str) -> bytes:
    return hashlib.sha256(f"{namespace}\x00{task}\x00{text}".encode()).digest()


async def embed_cached(
    session: AsyncSession,
    llm: LLMClient,
    texts: list[str],
    *,
    task: EmbedTask,
    namespace: str,
) -> list[list[float]]:
    keys = [_key(namespace, task, t) for t in texts]
    rows = await session.execute(
        select(EmbeddingCache.key, EmbeddingCache.embedding).where(EmbeddingCache.key.in_(keys))
    )
    found: dict[bytes, list[float]] = {k: list(v) for k, v in rows.all()}
    missing = [i for i, k in enumerate(keys) if k not in found]
    if missing:
        vectors = await llm.embed([texts[i] for i in missing], task=task)
        if len(vectors) != len(missing):
            raise ValueError("embedding provider returned the wrong number of vectors")
        for i, vec in zip(missing, vectors, strict=True):
            found[keys[i]] = vec
        await session.execute(
            pg_insert(EmbeddingCache)
            .values([{"key": keys[i], "embedding": found[keys[i]]} for i in missing])
            .on_conflict_do_nothing(index_elements=["key"])
        )
    return [found[k] for k in keys]
